"""Atualização periódica do status dos chamados no OTRS.

Antes só acontecia quando alguém clicava no botão do Histórico, o que na
prática significava quase nunca — em produção o último dado tinha 4 dias.
Agora o executor cuida disso, e o botão apenas registra um pedido.

A consulta é somente leitura, mas abre um Chrome: o que estes testes mais
verificam é que ela **cede lugar** para a criação de chamado.
"""
from datetime import datetime

import pytest

from core.banco import classificar_estado_otrs
from core.config import FUSO_BRASIL


def _em(ano, mes, dia, hora, minuto=0):
    return datetime(ano, mes, dia, hora, minuto, tzinfo=FUSO_BRASIL)


# 10/08/2026 é uma SEGUNDA; 15/08 é sábado e 16/08 domingo. Datas fixas em vez
# de "agora + N horas": a agenda depende do DIA DA SEMANA, então um teste
# relativo passaria ou falharia conforme o dia em que a suíte rodasse.
SEG_0730 = _em(2026, 8, 10, 7, 30)
SEG_0830 = _em(2026, 8, 10, 8, 30)
SEG_0930 = _em(2026, 8, 10, 9, 30)
SEG_1030 = _em(2026, 8, 10, 10, 30)
SEG_1830 = _em(2026, 8, 10, 18, 30)
SAB_0830 = _em(2026, 8, 15, 8, 30)
SAB_1430 = _em(2026, 8, 15, 14, 30)
DOM_1030 = _em(2026, 8, 16, 10, 30)


@pytest.fixture
def relogio(executor_mod, monkeypatch):
    """Congela o relógio do executor E do banco no mesmo instante.

    Os dois precisam andar juntos: o executor decide SE consulta, e é o banco
    que carimba `status_verificado_em` — a próxima decisão compara com esse
    carimbo. Congelar só um faria o teste medir uma diferença que não existe
    em produção.
    """
    from core import banco

    def definir(momento):
        monkeypatch.setattr(executor_mod, "agora_br", lambda: momento)
        monkeypatch.setattr(banco, "agora_br", lambda: momento)
        # O carimbo do login recusado também é gravado por `core.saude`: fora
        # daqui ele ficaria no relógio real, "no futuro" da data simulada.
        from core import saude
        monkeypatch.setattr(saude, "agora_br", lambda: momento)
        return momento

    return definir


class RoboConsulta:
    """Dublê do OTRSRobot para a consulta de status."""

    consultas = []
    estados = {}
    explode = False
    # Imita o robô real com a senha errada: devolve `{}` e marca o atributo.
    recusa_login = False
    # O conjunto que o executor mandou na última consulta. Guardado para que o
    # teste possa exigir que ele SEJA passado: sem o conjunto, o robô real
    # manda todo chamado para a tela e a consulta volta a custar ~4s cada.
    precisaram_ticket_id = None

    def __init__(self, config, status_callback=None):
        pass

    def consultar_status_chamados(self, numeros, ao_progredir=None,
                                  precisam_ticket_id=None):
        RoboConsulta.consultas.append(list(numeros))
        RoboConsulta.precisaram_ticket_id = precisam_ticket_id
        if RoboConsulta.explode:
            raise RuntimeError("OTRS fora do ar")
        if RoboConsulta.recusa_login:
            self.login_recusado = True
            return {}
        # Exercita o callback como o robô real faz: um por chamado, ANTES de
        # ler cada um. Sem isto o caminho do progresso ficaria sem teste.
        for pos, _ in enumerate(numeros, start=1):
            if ao_progredir:
                ao_progredir(pos, len(numeros))
        return {n: RoboConsulta.estados.get(n, "fechado com êxito") for n in numeros}


@pytest.fixture
def robo_consulta(executor_mod, monkeypatch):
    RoboConsulta.consultas = []
    RoboConsulta.estados = {}
    RoboConsulta.explode = False
    RoboConsulta.recusa_login = False
    monkeypatch.setattr(executor_mod, "OTRSRobot", RoboConsulta)
    return RoboConsulta


@pytest.fixture
def com_chamados(core):
    """Histórico com dois chamados abertos, prontos para verificar."""
    core.salvar_chamado_historico("Troca de postes A", "2026080100001", "2026080100002")
    core.salvar_chamado_historico("Troca de postes B", "2026080100003", None)
    return core


# ==========================================================================
# `classificar_estado_otrs` — o texto do OTRS vira Aberto/Fechado/Desconhecido
# ==========================================================================
# Ficou sem teste NENHUM até aqui, e é ela que decide se um chamado continua
# sendo consultado: `numeros_para_verificar()` pula o que já consta "Fechado".
#
# Os dois erros não custam o mesmo. Classificar um chamado ABERTO como fechado é
# o desfecho caro e CALADO — ele some da fila de verificação e ninguém percebe.
# Classificar um fechado como aberto só gasta um carregamento de página a mais.
# Por isso a regra é conservadora: só o que claramente encerra vira "Fechado", e
# qualquer outra coisa (inclusive estado customizado que este código nunca viu)
# fica "Aberto".
#
# CÓPIA da tupla de `core/banco.py`. Não é para reimplementar a regra — é para
# os testes abaixo poderem PROVAR que os casos que escolheram discriminam de
# fato entre `startswith` e `in`. Se a tupla de produção mudar e esta ficar para
# trás, são as próprias asserções-guarda que acusam.
ENCERRADOS_NA_REGRA = ("fechado", "closed", "mesclado", "agrupado", "merged",
                       "removido", "removed", "cancelad")


@pytest.mark.parametrize("texto", [None, "", "   ", "\t\n"])
def test_estado_ausente_vira_desconhecido_e_nao_aberto_nem_fechado(texto):
    """Sem texto não se sabe nada — e há um terceiro valor exatamente para isso.

    "Fechado" tiraria da fila de verificação um chamado cuja leitura FALHOU, que
    é o desfecho caro. "Aberto" seria uma afirmação que o OTRS não fez. Só
    "Desconhecido" diz a verdade, e como não é "Fechado" o chamado segue sendo
    consultado na próxima rodada.
    """
    assert classificar_estado_otrs(texto) == "Desconhecido"


# Estados reais do Znuny, nas duas línguas: a instalação pode estar em qualquer
# uma, e o robô lê o selo exatamente como ele aparece na tela.
ENCERRADOS_REAIS = [
    "fechado com êxito",
    "fechado sem êxito",
    "mesclado",
    # Tradução do "merged" na instalação da OnNet/Sempre: o filho
    # 2026110362000596 foi agrupado em outro e ficou "Aberto" por três dias.
    "agrupado",
    "removido",
    "cancelado",
    # A tupla traz "cancelad" truncado de propósito: o gênero acompanha o
    # substantivo que o instalador escolheu ("solicitação cancelada").
    "cancelada",
    "closed successful",
    "closed unsuccessful",
    "merged",
    "removed",
]


@pytest.mark.parametrize("texto", ENCERRADOS_REAIS)
def test_estado_que_encerra_o_chamado_vira_fechado(texto):
    assert classificar_estado_otrs(texto) == "Fechado"


@pytest.mark.parametrize("texto", (
    [t.upper() for t in ENCERRADOS_REAIS]
    + [f"  {t}  " for t in ENCERRADOS_REAIS]
    + ["\tFechado Com Êxito\n", "Closed Successful"]
))
def test_caixa_e_espaco_em_volta_nao_mudam_a_classificacao(texto):
    """O selo vem com a capitalização da instalação e espaço em volta do texto.

    Tirar o `.strip()` ou o `.lower()` faria TODO chamado encerrado voltar a
    ser consultado para sempre — o erro barato, mas em cima de todo o histórico.
    """
    assert classificar_estado_otrs(texto) == "Fechado"


@pytest.mark.parametrize("texto", [
    "novo", "aberto", "em atendimento",
    "pendente lembrete", "pendente fechamento automático",
    "new", "open", "pending reminder", "pending auto close+",
])
def test_estado_que_nao_encerra_continua_aberto(texto):
    assert classificar_estado_otrs(texto) == "Aberto"


@pytest.mark.parametrize("texto", [
    "Em análise pelo jurídico",
    "Aguardando material",
    "Escalado para o N2",
])
def test_estado_customizado_desconhecido_cai_no_padrao_aberto(texto):
    """A lista de estados do Znuny é configurável POR INSTALAÇÃO.

    É a razão de o padrão ser "Aberto" e não "Fechado": um estado que este
    código nunca viu tem que continuar aparecendo na tela do que precisa de
    atenção, não sumir dela.
    """
    assert classificar_estado_otrs(texto) == "Aberto"


# O caso que fixa a DECISÃO DE DESENHO: a palavra de encerramento aparece no
# texto, mas não no começo dele. `startswith` diz Aberto; `in` diria Fechado —
# e Fechado aqui é o erro caro e calado.
@pytest.mark.parametrize("texto", [
    "aguardando ser fechado pelo cliente",
    "não cancelado",
    "reaberto depois de fechado",
    "waiting to be closed",
])
def test_palavra_de_encerramento_no_MEIO_do_texto_nao_fecha_o_chamado(texto):
    """`startswith`, não `in`: o estado precisa COMEÇAR pela palavra que encerra.

    Um estado customizado que apenas MENCIONA o encerramento ("aguardando ser
    fechado pelo cliente") descreve um chamado que continua aberto. Sob a regra
    do `in` ele seria marcado Fechado, sairia de `numeros_para_verificar()` e
    nunca mais seria consultado — sem erro, sem log, sem ninguém notar.
    """
    assert classificar_estado_otrs(texto) == "Aberto", (
        f"'{texto}' não começa por palavra de encerramento; classificá-lo como "
        "Fechado tira o chamado da fila de verificação em silêncio"
    )
    # Guarda: se o texto escolhido não contivesse nenhuma palavra da regra,
    # trocar `startswith` por `in` não mudaria nada e o caso acima não estaria
    # fixando decisão de desenho nenhuma — seria um teste decorativo.
    assert any(p in texto.lower() for p in ENCERRADOS_NA_REGRA), (
        f"caso mal escolhido: '{texto}' não contém palavra de encerramento, "
        "então não distingue `startswith` de `in`"
    )


def test_a_regra_e_prefixo_e_nao_igualdade_porque_o_znuny_qualifica_o_estado():
    """Igualdade exata não serviria: o Znuny acrescenta o desfecho ao estado.

    "fechado com êxito" é o estado mais comum de um chamado encerrado de
    verdade, e não é igual a "fechado". Trocar `startswith` por `==` deixaria
    todo o histórico encerrado sendo reconsultado para sempre — o erro barato
    dos dois, mas exatamente o que a tupla de PREFIXOS existe para evitar.
    """
    qualificados = ["fechado com êxito", "fechado sem êxito",
                    "closed successful", "closed unsuccessful", "cancelada"]
    for texto in qualificados:
        assert classificar_estado_otrs(texto) == "Fechado"
    # Guarda: nenhum deles é IGUAL a um item da tupla, senão a igualdade
    # decidiria o mesmo que o prefixo e o teste não provaria nada.
    assert not any(t in ENCERRADOS_NA_REGRA for t in qualificados), (
        "casos mal escolhidos: sob `==` estes textos decidiriam igual"
    )


def test_so_o_que_e_classificado_como_fechado_sai_da_fila_de_verificacao(core, com_chamados):
    """O efeito da classificação medido onde ele custa: a fila do que consultar.

    É o elo que torna a classificação errada CARA. Os três chamados passam por
    `atualizar_status_no_historico`, e só o que encerrou de verdade some da
    lista — o que apenas menciona "fechado" e o que não pôde ser lido continuam
    sendo perguntados ao OTRS.
    """
    core.atualizar_status_no_historico({
        "2026080100001": "fechado com êxito",                     # encerrou mesmo
        "2026080100002": "aguardando ser fechado pelo cliente",   # só menciona
        "2026080100003": "",                                      # leitura falhou
    })

    assert core.numeros_para_verificar() == ["2026080100002", "2026080100003"], (
        "chamado que não encerrou não pode sair da fila de verificação"
    )


@pytest.mark.parametrize("estado_do_filho, na_fila", [
    ("pendente lembrete", ["2026080100002"]),                    # aberto: o pai fica de fora
    ("fechado com êxito", ["2026080100001"]),                    # fechado: só o pai falta ver
    ("", ["2026080100001", "2026080100002"]),                    # ilegível: não prova nada
])
def test_filho_aberto_dispensa_a_consulta_do_pai(core, estado_do_filho, na_fila):
    """v1.62.0: o filho nasce dividido do pai, então filho aberto => pai aberto.

    Poupa um chamado por registro em cada rodada. O que NÃO pode acontecer é
    dispensar o pai quando o filho não está comprovadamente aberto — pai que
    some da fila fica aberto no histórico para sempre, e ninguém percebe.
    """
    core.salvar_chamado_historico("Troca de postes", "2026080100001", "2026080100002")
    core.atualizar_status_no_historico({"2026080100002": estado_do_filho})
    assert core.numeros_para_verificar() == na_fila


def test_filho_aberto_so_dispensa_o_pai_na_consulta_pendente(core):
    """Pedir TUDO (`somente_pendentes=False`) é pedir tudo: a regra não vale."""
    core.salvar_chamado_historico("Troca de postes", "2026080100001", "2026080100002")
    assert core.numeros_para_verificar(somente_pendentes=False) == \
        ["2026080100001", "2026080100002"]


def test_pai_sem_filho_continua_sendo_consultado(core):
    """Sem filho não há o que dispense o pai."""
    core.salvar_chamado_historico("Só o pai", "2026080100001", None)
    core.salvar_chamado_historico("Filho vazio", "2026080100005", "  ")
    assert core.numeros_para_verificar() == ["2026080100001", "2026080100005"]


# --------------------------------------------------------------------------
# Quando roda
# --------------------------------------------------------------------------
def test_o_executor_diz_ao_robo_quem_ainda_nao_tem_ticket_id(
        core, com_chamados, robo_consulta, executor_mod):
    """A fiação que faz a otimização existir — e que some sem deixar rastro.

    O robô só manda um chamado para a BUSCA quando sabe que ele já tem o
    `TicketID`; sem o conjunto, o padrão é a tela, e a consulta volta a custar
    ~4s por chamado em vez de 0,28s (medido em produção em 14/10/2026). Nada
    quebra, nenhum teste de resultado falha, nenhum log reclama: fica só lento,
    e lento ninguém atribui a um parâmetro que deixou de ser passado.

    Por isso este teste olha o ARGUMENTO, e não o resultado. Foi a mutação que
    cobrou: tirar `precisam_ticket_id=` da chamada do executor passava em toda
    a suíte de status, verde do começo ao fim.
    """
    core.registrar_ticket_ids({"2026080100001": "77001"})  # só o pai de A tem ID
    robo_consulta.precisaram_ticket_id = None

    executor_mod._ciclo_status(config=None)

    enviado = robo_consulta.precisaram_ticket_id
    assert enviado is not None, (
        "o executor não passou `precisam_ticket_id`: o robô manda TODO chamado "
        "para a tela e a otimização deixa de existir, em silêncio"
    )
    assert "2026080100001" not in enviado, "esse já tem ID; devia ir pela busca"
    for sem_id in ("2026080100002", "2026080100003"):
        assert sem_id in enviado, "%s não tem ID e precisa abrir a tela" % sem_id


def test_consulta_e_grava_o_resultado(core, com_chamados, robo_consulta, executor_mod):
    """Cada chamado recebe O SEU estado — texto cru e classificação — e a fila encolhe.

    Os estados são DIFERENTES entre si de propósito. Com o padrão do dublê
    ("fechado com êxito" para todo mundo) a versão anterior deste teste passaria
    igual se o código gravasse "Fechado" fixo, ignorando o que o OTRS respondeu;
    e como só olhava `status_pai`, também passaria se o ramo que atualiza o
    FILHO sumisse — e o filho é metade dos chamados que o robô abre.
    """
    robo_consulta.estados = {
        "2026080100002": "pendente lembrete",        # filho de A: segue aberto
        "2026080100003": "Em análise pelo jurídico",  # pai de B: estado customizado
    }

    lidos = executor_mod._ciclo_status(config=None)
    assert lidos == 2, "o filho de A e o pai de B: o pai de A é dispensado pelo filho aberto"
    assert robo_consulta.consultas == [["2026080100002", "2026080100003"]]

    registros = core.listar_chamados_historico()
    assert len(registros) == 2, "sem isto o `all()` abaixo passaria no vazio"
    por_pai = {r["chamado_pai"]: r for r in registros}

    a = por_pai["2026080100001"]
    assert (a["status_pai"], a["estado_pai"]) == ("Aberto", None), \
        "o pai de A não foi lido: segue Aberto, sem texto de estado"
    assert (a["status_filho"], a["estado_filho"]) == ("Aberto", "pendente lembrete"), \
        "o estado do FILHO precisa ser gravado no registro dele, não o do pai"

    b = por_pai["2026080100003"]
    assert (b["status_pai"], b["estado_pai"]) == ("Aberto", "Em análise pelo jurídico"), \
        "estado customizado desconhecido conta como aberto, e o texto cru fica visível"
    assert b["status_filho"] is None, "o registro B não tem filho para ter estado"

    assert core.verificacao_mais_recente() is not None
    assert all(r["status_verificado_em"] for r in registros), "todo registro lido é carimbado"
    assert core.numeros_para_verificar() == ["2026080100002", "2026080100003"], \
        "só o que encerrou de verdade deixa de ser consultado"


def test_sem_limite_o_historico_vem_inteiro(core, com_chamados):
    """`numeros_para_verificar()` varre o histórico TODO — e precisa continuar.

    A paginação da v1.33.0 pôs `limite`/`deslocamento` em
    `listar_chamados_historico()` para a tela do Histórico. O padrão tem que
    seguir sendo "tudo": um teto aqui faria os chamados mais antigos pararem de
    ser verificados calados, e ninguém olha uma consulta que não acontece.

    São 300 registros de propósito. Com meia dúzia o teste passaria mesmo se
    alguém pusesse um teto padrão de 50 ou 200 — que é justamente o engano
    provável, já que 200 é o tamanho de lote que a tela pede.
    """
    for n in range(298):
        core.salvar_chamado_historico(f"Troca de postes {n}", f"9{n:06d}", None)

    assert len(core.listar_chamados_historico()) == 300
    assert len(core.listar_chamados_historico(limite=2)) == 2
    assert len(core.numeros_para_verificar()) == 300, \
        "o filho de A, o pai de B e os 298 novos (o pai de A é dispensado pelo filho aberto)"


def test_nao_repete_antes_do_intervalo(core, com_chamados, robo_consulta, executor_mod):
    """Sem isto o executor abriria um Chrome a cada 15 segundos.

    Os chamados precisam continuar ABERTOS: se o dublê os fechasse, a segunda
    rodada pararia por não ter o que verificar, e o teste passaria sem exercitar
    o intervalo — foi o que aconteceu na primeira versão deste teste.
    """
    robo_consulta.estados = {n: "aberto" for n in core.numeros_para_verificar()}
    executor_mod._ciclo_status(config=None)
    assert len(robo_consulta.consultas) == 1
    assert core.numeros_para_verificar(), "os chamados têm que seguir abertos"

    executor_mod._ciclo_status(config=None)
    assert len(robo_consulta.consultas) == 1, "o intervalo ainda não passou"


def test_volta_a_consultar_no_proximo_horario(core, com_chamados, robo_consulta,
                                              executor_mod, relogio):
    # Deixa um chamado aberto, senão não sobra nada para verificar na 2ª rodada.
    robo_consulta.estados = {"2026080100001": "aberto", "2026080100002": "aberto",
                             "2026080100003": "aberto"}
    relogio(SEG_0830)
    executor_mod._ciclo_status(config=None)
    assert len(robo_consulta.consultas) == 1

    relogio(SEG_0930)
    executor_mod._ciclo_status(config=None)
    assert len(robo_consulta.consultas) == 1, "09:30 não é horário previsto"

    relogio(SEG_1030)
    executor_mod._ciclo_status(config=None)
    assert len(robo_consulta.consultas) == 2, "passou das 10h: consulta de novo"


def test_nao_consulta_quando_esta_tudo_fechado(core, com_chamados, robo_consulta,
                                               executor_mod, relogio):
    relogio(SEG_0830)
    executor_mod._ciclo_status(config=None)          # o dublê fecha o que lhe perguntam
    assert robo_consulta.consultas == [["2026080100002", "2026080100003"]]

    # O filho de A fechou, então agora o pai dele vale a pergunta — era a única
    # coisa que faltava, e é a regra funcionando, não uma consulta repetida.
    relogio(SEG_1030)
    executor_mod._ciclo_status(config=None)
    assert robo_consulta.consultas[-1] == ["2026080100001"]

    relogio(_em(2026, 8, 10, 14, 30))
    executor_mod._ciclo_status(config=None)
    assert len(robo_consulta.consultas) == 2, "sem chamado aberto, não há o que consultar"


def test_respeita_o_teto_por_rodada(core, robo_consulta, executor_mod, monkeypatch):
    """O tempo segurando a trava precisa ser previsível mesmo com histórico grande."""
    monkeypatch.setattr(executor_mod, "STATUS_MAX_POR_RODADA", 5)
    for i in range(20):
        core.salvar_chamado_historico(f"Chamado {i}", f"20260801{i:05d}", None)

    executor_mod._ciclo_status(config=None)
    assert len(robo_consulta.consultas[0]) == 5


# --------------------------------------------------------------------------
# Cede lugar para a criação de chamado
# --------------------------------------------------------------------------
def test_desiste_quando_a_trava_esta_ocupada(core, com_chamados, robo_consulta, executor_mod):
    """Uma consulta atrasada não custa nada; um chamado atrasado custa."""
    obtida, _ = core.adquirir_lock_automacao(quem="agendamento #1")
    assert obtida

    assert executor_mod._ciclo_status(config=None) == 0
    assert robo_consulta.consultas == [], "não podia nem abrir o navegador"
    assert core.verificacao_mais_recente() is None


def test_libera_a_trava_no_fim(core, com_chamados, robo_consulta, executor_mod):
    executor_mod._ciclo_status(config=None)
    obtida, _ = core.adquirir_lock_automacao(quem="agendamento seguinte")
    assert obtida, "a trava ficou presa depois da consulta"


def test_libera_a_trava_mesmo_falhando(core, com_chamados, robo_consulta, executor_mod):
    robo_consulta.explode = True
    assert executor_mod._ciclo_status(config=None) == 0

    obtida, _ = core.adquirir_lock_automacao(quem="agendamento seguinte")
    assert obtida, "falha na consulta não pode travar a fila de criação"


def test_falha_na_consulta_nao_derruba_o_laco(core, com_chamados, robo_consulta, executor_mod):
    """Consulta é informativa: não pode parar o que abre chamado."""
    robo_consulta.explode = True
    executor_mod._ciclo_status(config=None)          # não levanta

    robo_consulta.explode = False
    assert executor_mod._ciclo_status(config=None) > 0, "a próxima rodada tem que funcionar"


def test_o_laco_nao_consulta_status_enquanto_ha_fila(core, agendar, robo, robo_consulta,
                                                     executor_mod):
    """Havendo agendamento vencido, o ciclo executa e NÃO gasta a trava consultando."""
    core.salvar_chamado_historico("Antigo", "2026080100009", None)
    agendar(dias_para_executar=-1, dias_ate_a_obra=5)

    executados, _ = executor_mod._ciclo_executor(config=None)
    assert executados == 1
    # É a condição do laço: só consulta quando não houve trabalho de criação.
    assert robo_consulta.consultas == []


# --------------------------------------------------------------------------
# O pedido de "atualizar agora"
# --------------------------------------------------------------------------
def test_pedido_forca_a_consulta_antes_do_intervalo(core, com_chamados, robo_consulta,
                                                    executor_mod):
    """É o que o botão do Histórico faz — sem rodar o robô na sessão."""
    robo_consulta.estados = {n: "aberto" for n in core.numeros_para_verificar()}
    executor_mod._ciclo_status(config=None)
    assert len(robo_consulta.consultas) == 1

    assert core.pedir_atualizacao_de_status(quem="teste") is True
    assert executor_mod._consumir_pedido_de_status() is True
    executor_mod._ciclo_status(config=None, forcado=True)
    assert len(robo_consulta.consultas) == 2, "o pedido tem que furar o intervalo"


def test_pedido_e_consumido_uma_vez_so(core, executor_mod):
    core.pedir_atualizacao_de_status(quem="teste")
    assert executor_mod._consumir_pedido_de_status() is True
    assert executor_mod._consumir_pedido_de_status() is False


def test_clicar_de_novo_nao_empilha_pedido(core, executor_mod):
    """Aconteceu em produção: quatro consultas do mesmo dado em doze minutos.

    A tela não dava retorno depois do clique, o operador clicou de novo, e cada
    clique virou uma sessão inteira do OTRS. O pedido é idempotente enquanto
    está pendente — dois cliques não consultam duas vezes, consultam a mesma
    coisa duas vezes.
    """
    assert core.pedir_atualizacao_de_status(quem="1º clique") is True
    primeiro = core.pedido_de_status_pendente()

    for _ in range(3):
        assert core.pedir_atualizacao_de_status(quem="clique repetido") is True
    assert core.pedido_de_status_pendente() == primeiro, "o pedido original tinha que ser mantido"

    assert executor_mod._consumir_pedido_de_status() is True
    assert executor_mod._consumir_pedido_de_status() is False, \
        "quatro cliques não podem virar quatro consultas"


def test_pendente_informa_a_tela(core, executor_mod):
    """É o que a tela usa para mostrar o estado e desabilitar o botão."""
    assert core.pedido_de_status_pendente() is None

    core.pedir_atualizacao_de_status(quem="teste")
    pendente = core.pedido_de_status_pendente()
    assert pendente is not None
    assert abs((core.agora_br() - pendente).total_seconds()) < 5

    executor_mod._consumir_pedido_de_status()
    assert core.pedido_de_status_pendente() is None


def test_pedido_corrompido_nao_quebra_a_tela(core, executor_mod):
    """Arquivo ilegível vira "sem pedido", não exceção na aba Histórico."""
    with open(executor_mod.PEDIDO_STATUS_FILE, "w", encoding="utf-8") as f:
        f.write("{isto não é json")
    assert core.pedido_de_status_pendente() is None
    # E o executor ainda consegue limpá-lo, para não ficar preso para sempre.
    assert executor_mod._consumir_pedido_de_status() is True


def test_pedido_some_mesmo_se_a_consulta_falhar(core, com_chamados, robo_consulta,
                                                executor_mod):
    """Apagar antes de rodar evita o pedido ressuscitar a cada ciclo.

    Se a consulta falha e o pedido continuasse lá, o executor tentaria abrir o
    Chrome de 15 em 15 segundos até dar certo. O periódico cobre o caso.
    """
    core.pedir_atualizacao_de_status(quem="teste")
    robo_consulta.explode = True

    assert executor_mod._consumir_pedido_de_status() is True
    executor_mod._ciclo_status(config=None, forcado=True)
    assert executor_mod._consumir_pedido_de_status() is False


# --------------------------------------------------------------------------
# Login recusado não vira martelada
# --------------------------------------------------------------------------
# 27/10/2026: a senha do robô foi trocada no OTRS. O login falho devolvia `{}`,
# nada era carimbado, e o ciclo seguinte (~15-30s depois) achava que o horário
# continuava descoberto — dezenas de logins recusados seguidos, na conta que
# também abre chamado.
def test_login_recusado_espera_o_proximo_horario(core, com_chamados, robo_consulta,
                                                 executor_mod, relogio):
    """Dois ciclos seguidos com login falho fazem UMA tentativa só."""
    robo_consulta.recusa_login = True
    relogio(SEG_0830)
    assert executor_mod._ciclo_status(config=None) == 0
    assert len(robo_consulta.consultas) == 1
    assert core.verificacao_mais_recente() is None, \
        "nada foi lido: sem isto o teste não exercitaria o defeito de 27/10"

    relogio(_em(2026, 8, 10, 8, 31))
    executor_mod._ciclo_status(config=None)
    relogio(SEG_0930)
    executor_mod._ciclo_status(config=None)
    assert len(robo_consulta.consultas) == 1, \
        "login recusado repetido a cada ciclo é o caminho para bloquear a conta"

    # A espera acaba: no próximo horário previsto tenta de novo — senão uma
    # senha corrigida deixaria o status parado para sempre.
    robo_consulta.recusa_login = False
    robo_consulta.estados = {n: "aberto" for n in core.numeros_para_verificar()}
    relogio(SEG_1030)
    assert executor_mod._ciclo_status(config=None) == 2, "o filho de A e o pai de B"
    assert len(robo_consulta.consultas) == 2


def test_pedido_manual_fura_a_espera_do_login_recusado(core, com_chamados,
                                                      robo_consulta, executor_mod,
                                                      relogio):
    """Quem acabou de corrigir a senha clica "Atualizar agora" e quer ver já."""
    robo_consulta.recusa_login = True
    relogio(SEG_0830)
    executor_mod._ciclo_status(config=None)
    assert len(robo_consulta.consultas) == 1

    robo_consulta.recusa_login = False
    relogio(_em(2026, 8, 10, 8, 40))
    core.pedir_atualizacao_de_status(quem="teste")
    # Como o laço chama: forçado só porque há pedido pendente.
    executor_mod._ciclo_status(
        config=None, forcado=core.pedido_de_status_pendente() is not None)
    assert len(robo_consulta.consultas) == 2, "o pedido manual tem que furar a espera"
    assert core.pedido_de_status_pendente() is None


def test_login_recusado_na_consulta_nao_segura_a_criacao(core, agendar, robo,
                                                         executor_mod):
    """A espera é da CONSULTA. Chamado agendado sai mesmo com ela em curso."""
    executor_mod._registrar_login_recusado()
    assert executor_mod._login_recusado_em() is not None
    agendar(dias_para_executar=-1, dias_ate_a_obra=5)

    executados, _ = executor_mod._ciclo_executor(config=None)
    assert executados == 1
    assert len(robo.chamadas) == 1


def test_sem_pedido_nao_forca_nada(core, executor_mod):
    assert executor_mod._consumir_pedido_de_status() is False


# --------------------------------------------------------------------------
# A interface não abre navegador
# --------------------------------------------------------------------------
def test_a_interface_nao_instancia_mais_o_robo():
    """Nenhum ponto de entrada de interface pode citar o OTRSRobot.

    A consulta de status foi o último ponto em que a tela dirigia o Selenium
    direto. Devolver essa chamada para cá faz a requisição ficar presa por
    minutos e o trabalho morrer se o operador fechar o navegador — quem abre
    navegador é o executor, sempre.

    Vale para os dois processos que servem HTTP hoje. Até a v1.33.0 o mesmo
    teste mirava o `app.py`, que saiu do repositório na v1.34.0.
    """
    import os
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for arquivo in ("api.py", "web_server.py"):
        fonte = open(os.path.join(raiz, arquivo), encoding="utf-8").read()
        assert "OTRSRobot" not in fonte, f"{arquivo} voltou a citar o robô"


# --------------------------------------------------------------------------
# A agenda de horário comercial (v1.44.0)
# --------------------------------------------------------------------------
# Antes era "de 6 em 6 horas" contado a partir da última verificação. Dois
# defeitos: o relógio ANDAVA (uma consulta manual às 11h empurrava a automática
# para as 17h) e boa parte das rodadas caía de madrugada, sem ninguém para ver.
@pytest.mark.parametrize("momento, esperado, porque", [
    (SEG_0730, True,  "antes das 8h de segunda, mas o sábado 10h já passou e nada foi verificado"),
    (SEG_0830, True,  "passou das 8h"),
    (SEG_1830, True,  "passou das 17h"),
    (SAB_0830, True,  "sábado tem 8h"),
    (DOM_1030, True,  "domingo não tem horário, mas o de sábado 10h continua valendo"),
])
def test_deve_consultar_sem_verificacao_anterior(executor_mod, momento, esperado, porque):
    """Sem nenhuma verificação no histórico, consulta no primeiro horário que já passou."""
    assert executor_mod.deve_consultar_status(None, agora=momento) is esperado, porque


def test_nao_repete_dentro_da_mesma_janela(executor_mod):
    """Verificado às 8h05: não consulta de novo às 9h30 — 9h não é horário previsto."""
    ultima = _em(2026, 8, 10, 8, 5)
    assert executor_mod.deve_consultar_status(ultima, agora=SEG_0930) is False
    assert executor_mod.deve_consultar_status(ultima, agora=SEG_1030) is True


def test_consulta_manual_nao_empurra_a_automatica(executor_mod):
    """O bug do intervalo móvel: clicar às 9h59 não podia cancelar a das 10h.

    Com "de 6 em 6 horas" contado da última verificação, uma consulta manual
    logo antes do horário adiava a automática por mais 6 horas. Comparar com o
    HORÁRIO, e não com o tempo decorrido, é o que corrige isso.
    """
    manual = _em(2026, 8, 10, 9, 59)
    assert executor_mod.deve_consultar_status(manual, agora=SEG_1030) is True


def test_domingo_nao_tem_horario_proprio(executor_mod):
    """Verificado no sábado à tarde: o domingo inteiro não dispara nada."""
    sabado_tarde = _em(2026, 8, 15, 14, 0)
    assert executor_mod.deve_consultar_status(sabado_tarde, agora=DOM_1030) is False
    # E na segunda às 8h volta a rodar.
    assert executor_mod.deve_consultar_status(sabado_tarde, agora=_em(2026, 8, 17, 8, 30)) is True


def test_sabado_so_tem_dois_horarios(executor_mod):
    """Sábado tem 8h e 10h; as 14h/16h/17h são só de segunda a sexta."""
    apos_as_dez = _em(2026, 8, 15, 10, 5)
    assert executor_mod.deve_consultar_status(apos_as_dez, agora=SAB_1430) is False
    assert executor_mod.horarios_previstos(SAB_0830) == (8, 10)
    assert executor_mod.horarios_previstos(DOM_1030) == ()
    assert executor_mod.horarios_previstos(SEG_0830) == (8, 10, 14, 16, 17)


def test_executor_parado_recupera_a_janela_perdida(executor_mod):
    """Container fora do ar por dias: ao voltar, consulta UMA vez.

    Mesma lógica da recuperação de agendamentos vencidos — o que passou não
    pode ficar esperando o próximo horário para ser notado.
    """
    ha_uma_semana = _em(2026, 8, 3, 8, 30)
    assert executor_mod.deve_consultar_status(ha_uma_semana, agora=SEG_1030) is True


def test_horario_invalido_no_env_nao_derruba_o_modulo(executor_mod, monkeypatch):
    """Um typo no `.env` não pode impedir o executor inteiro de subir."""
    monkeypatch.setenv("OTRS_STATUS_HORARIOS_TESTE", "8, xx, 99, 17, ")
    assert executor_mod._ler_horarios("OTRS_STATUS_HORARIOS_TESTE", "") == (8, 17)
    assert executor_mod._ler_horarios("NAO_EXISTE_NO_AMBIENTE", "10,10,8") == (8, 10)


# --------------------------------------------------------------------------
# O clique que "não ia" (v1.44.0)
# --------------------------------------------------------------------------
def test_pedido_sobrevive_a_trava_ocupada(core, com_chamados, robo_consulta, executor_mod):
    """Trava ocupada não pode ENGOLIR o pedido do operador.

    O pedido era consumido antes de tentar a trava: com ela ocupada, o ciclo
    desistia e o clique sumia em silêncio — o aviso sumia da tela, nada
    acontecia, e o automático só viria horas depois.
    """
    core.pedir_atualizacao_de_status(quem="teste")
    obtida, _ = core.adquirir_lock_automacao(quem="agendamento #1")
    assert obtida

    assert executor_mod._ciclo_status(config=None, forcado=True) == 0
    assert robo_consulta.consultas == []
    assert core.pedido_de_status_pendente() is not None, \
        "o pedido tinha que continuar de pé para a próxima rodada"

    # Liberada a trava, a rodada seguinte atende o mesmo pedido.
    core.liberar_lock_automacao()
    executor_mod._ciclo_status(config=None, forcado=True)
    assert len(robo_consulta.consultas) == 1
    assert core.pedido_de_status_pendente() is None


def test_pedido_morre_quando_nao_ha_nada_para_consultar(core, executor_mod):
    """Sem chamado aberto, o pedido não pode ficar pendente para sempre.

    A tela mostraria "consultando" eternamente, esperando um trabalho que
    nunca vai existir.
    """
    core.pedir_atualizacao_de_status(quem="teste")
    assert executor_mod._ciclo_status(config=None, forcado=True) == 0
    assert core.pedido_de_status_pendente() is None


def test_a_tela_enxerga_a_consulta_em_andamento(core, executor_mod):
    """A causa do clique repetido: a espera tem duas fases e a tela via uma só.

    Entre consumir o pedido e terminar a consulta passa ~1 min (medido em
    produção: 45-63s). Nessa janela `pedido_pendente_em` já é None, e sem um
    segundo sinal a tela reabilitava o botão no meio do trabalho.
    """
    assert core.consulta_de_status_em_andamento() is False

    obtida, _ = core.adquirir_lock_automacao(quem=executor_mod.QUEM_STATUS)
    assert obtida
    assert core.consulta_de_status_em_andamento() is True, \
        "com a trava de STATUS na mão, a tela precisa saber que há consulta rodando"

    core.liberar_lock_automacao()
    assert core.consulta_de_status_em_andamento() is False


def test_criar_chamado_nao_conta_como_consulta_de_status(core):
    """São esperas diferentes: abrir chamado leva minutos, consultar leva ~1 min.

    Sinalizar "consultando status" durante uma criação faria a tela do
    Histórico mentir sobre o que está acontecendo.
    """
    obtida, _ = core.adquirir_lock_automacao(quem="agendamento #7")
    assert obtida
    assert core.consulta_de_status_em_andamento() is False


# --------------------------------------------------------------------------
# Progresso da consulta (v1.48.0)
# --------------------------------------------------------------------------
# A tela mostrava "consultando…" sem fim. O robô já contava (pos/total)
# internamente e mandava para o LOG; faltava o número chegar à interface.
def test_progresso_e_limpo_no_fim_da_consulta(core, com_chamados, robo_consulta,
                                              executor_mod):
    """Arquivo de progresso não pode sobreviver à consulta.

    Sobrevivendo, a tela mostraria "12 de 12" pendurado — pior que não mostrar
    nada, porque parece uma consulta viva que já morreu.
    """
    assert executor_mod.progresso_da_consulta() is None
    assert executor_mod._ciclo_status(config=None) == 2
    assert executor_mod.progresso_da_consulta() is None, "o arquivo ficou para trás"


def test_progresso_e_limpo_mesmo_falhando(core, com_chamados, robo_consulta,
                                          executor_mod):
    """Falha no meio não pode deixar progresso pendurado."""
    robo_consulta.explode = True
    executor_mod._ciclo_status(config=None)
    assert executor_mod.progresso_da_consulta() is None


def test_progresso_e_legivel_durante_a_consulta(core, executor_mod):
    """O que a API lê enquanto a consulta roda."""
    executor_mod.registrar_progresso_da_consulta(4, 12)
    assert executor_mod.progresso_da_consulta() == {"lidos": 4, "total": 12}

    executor_mod.limpar_progresso_da_consulta()
    assert executor_mod.progresso_da_consulta() is None


def test_arquivo_de_progresso_corrompido_nao_derruba(core, executor_mod):
    """Ler progresso é enfeite de tela: não pode virar exceção em ninguém."""
    import pathlib
    pathlib.Path(executor_mod.PROGRESSO_STATUS_FILE).write_text("{lixo", encoding="utf-8")
    assert executor_mod.progresso_da_consulta() is None


def test_o_teto_por_rodada_nao_esquece_ninguem(core, robo_consulta, executor_mod,
                                               monkeypatch, relogio):
    """Starvation: com o teto e a ordem pelo número, quem estava além do 30º
    nunca era consultado enquanto os 30 primeiros seguissem abertos.

    O cenário é o que derrubava também a correção ingênua (ordenar só pelo
    carimbo): pares pai+filho e um teto ÍMPAR. O corte cai no meio de um
    registro, o pai é lido e carimba o registro inteiro — e sem o "não partir
    registro" o mesmo filho ficava de fora em toda rodada.
    """
    monkeypatch.setattr(executor_mod, "STATUS_MAX_POR_RODADA", 5)
    pares = [(f"2026080100{i:02d}1", f"2026080100{i:02d}2") for i in range(3)]
    for pai, filho in pares:
        core.salvar_chamado_historico(f"Chamado {pai}", pai, filho)
        # Filho com leitura que falhou ("Desconhecido"): não prova nada sobre o
        # pai, que continua na lista junto com ele. Com o filho "Aberto" o pai
        # sairia (v1.62.0) e o cenário do corte no meio do registro deixaria de
        # existir — o teste passaria sem exercitar o que ele existe para provar.
        core.atualizar_status_no_historico({filho: ""})
    todos = {n for par in pares for n in par}
    robo_consulta.estados = {n: "aberto" for n in todos}

    vistos = set()
    for rodada in range(3):
        relogio(_em(2026, 8, 10, 8 + rodada, 30))
        executor_mod._ciclo_status(config=None, forcado=True)
        vistos.update(robo_consulta.consultas[-1])

    assert vistos == todos, f"nunca consultados: {sorted(todos - vistos)}"
    assert all(len(c) <= 5 for c in robo_consulta.consultas), "o teto deixou de valer"


def test_quem_nunca_foi_verificado_vem_primeiro(core):
    """Chamado recém-criado não pode esperar a fila inteira dar a volta."""
    core.salvar_chamado_historico("Antigo", "2026080100001", None)
    core.atualizar_status_no_historico({"2026080100001": "aberto"})
    core.salvar_chamado_historico("Novo", "2026080100009", None)

    assert core.numeros_para_verificar() == ["2026080100009", "2026080100001"]
