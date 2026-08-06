"""Atualização periódica do status dos chamados no OTRS.

Antes só acontecia quando alguém clicava no botão do Histórico, o que na
prática significava quase nunca — em produção o último dado tinha 4 dias.
Agora o executor cuida disso, e o botão apenas registra um pedido.

A consulta é somente leitura, mas abre um Chrome: o que estes testes mais
verificam é que ela **cede lugar** para a criação de chamado.
"""
from datetime import timedelta

import pytest


class RoboConsulta:
    """Dublê do OTRSRobot para a consulta de status."""

    consultas = []
    estados = {}
    explode = False

    def __init__(self, config, status_callback=None):
        pass

    def consultar_status_chamados(self, numeros):
        RoboConsulta.consultas.append(list(numeros))
        if RoboConsulta.explode:
            raise RuntimeError("OTRS fora do ar")
        return {n: RoboConsulta.estados.get(n, "fechado com êxito") for n in numeros}


@pytest.fixture
def robo_consulta(executor_mod, monkeypatch):
    RoboConsulta.consultas = []
    RoboConsulta.estados = {}
    RoboConsulta.explode = False
    monkeypatch.setattr(executor_mod, "OTRSRobot", RoboConsulta)
    return RoboConsulta


@pytest.fixture
def com_chamados(core):
    """Histórico com dois chamados abertos, prontos para verificar."""
    core.salvar_chamado_historico("Troca de postes A", "2026080100001", "2026080100002")
    core.salvar_chamado_historico("Troca de postes B", "2026080100003", None)
    return core


# --------------------------------------------------------------------------
# Quando roda
# --------------------------------------------------------------------------
def test_consulta_e_grava_o_resultado(core, com_chamados, robo_consulta, executor_mod):
    lidos = executor_mod._ciclo_status(config=None)
    assert lidos == 3, "dois pais e um filho"

    registros = core.listar_chamados_historico()
    assert all(r["status_pai"] == "Fechado" for r in registros)
    assert core.verificacao_mais_recente() is not None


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
    assert len(core.numeros_para_verificar()) == 301, "dois pais, um filho e os 298 novos"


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


def test_volta_a_consultar_depois_do_intervalo(core, com_chamados, robo_consulta,
                                               executor_mod, monkeypatch):
    # Deixa um chamado aberto, senão não sobra nada para verificar na 2ª rodada.
    robo_consulta.estados = {"2026080100001": "aberto", "2026080100002": "aberto",
                             "2026080100003": "aberto"}
    executor_mod._ciclo_status(config=None)

    envelhecido = core.agora_br() + timedelta(hours=executor_mod.STATUS_INTERVALO_H + 1)
    monkeypatch.setattr(executor_mod, "agora_br", lambda: envelhecido)
    executor_mod._ciclo_status(config=None)
    assert len(robo_consulta.consultas) == 2


def test_nao_consulta_quando_esta_tudo_fechado(core, com_chamados, robo_consulta,
                                               executor_mod, monkeypatch):
    executor_mod._ciclo_status(config=None)          # fecha todos
    envelhecido = core.agora_br() + timedelta(hours=executor_mod.STATUS_INTERVALO_H + 1)
    monkeypatch.setattr(executor_mod, "agora_br", lambda: envelhecido)

    executor_mod._ciclo_status(config=None)
    assert len(robo_consulta.consultas) == 1, "sem chamado aberto, não há o que consultar"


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
