# -*- coding: utf-8 -*-
"""A janela entre "o chamado foi criado" e "o banco soube disso".

Se o Selenium estoura DEPOIS de submeter o chamado pai e ANTES de ler o número
dele, o chamado existe no OTRS e o `agendamentos.chamado_pai` fica vazio. O
`reabrir_agendamento()` então libera — o guarda dele é exatamente "não tem
chamado_pai" —, e a reabertura abre o SEGUNDO chamado, numa fila que equipe de
campo atende.

Era caro conferir isso antes: custava um `AgentTicketZoom` por tentativa.
Com a busca CSV da v1.54.0 custa **1,2s** (medido em 15/10/2026 contra o OTRS
de produção: `Title` exato acha, e título inexistente devolve zero linhas em
0,8s — o negativo funciona, que é o que importa num guarda).

A regra que estes testes guardam é a mais importante do desenho: **em caso de
dúvida o sistema não decide**. Nem abre o segundo, nem atribui o encontrado.
Atribuir seria pior que duplicar, porque um homônimo legítimo faria o sistema
deixar de abrir um chamado necessário — e em silêncio.
"""
import io
from pathlib import Path

import pytest

import core.robo as robo_mod
from core.robo import ChamadoJaExiste

RAIZ = Path(__file__).resolve().parent.parent
ROBO = io.open(RAIZ / "core" / "robo.py", encoding="utf-8").read()


# ---------------------------------------------------------------------------
# A fiação: o executor tem de LIGAR o guarda, e só na retentativa
# ---------------------------------------------------------------------------
def test_a_primeira_tentativa_nao_paga_a_busca(core, robo, agendar):
    """Na primeira execução não há o que duplicar.

    Cobrar 1,2s em todo chamado seria pagar sempre por um risco que só nasce
    depois de uma falha — e o caminho de criação é o que menos pode engordar.
    """
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)

    core.executar_agendamento(None, core.obter_agendamento(ag_id))

    assert robo.conferiu_duplicata is False, (
        "o guarda ligou na primeira tentativa; ele é para retentativa")


def test_a_retentativa_liga_o_guarda(core, robo, agendar):
    """`tentativas > 0` é o sinal, e não `status == AG_ERRO`.

    Um agendamento reaberto pela tela volta a `pendente`, então o status já não
    lembra que ele rodou. O contador lembra — e é por isso que ele é a
    condição.
    """
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    ag = dict(core.obter_agendamento(ag_id), tentativas=1)

    core.executar_agendamento(None, ag)

    assert robo.conferiu_duplicata is True, (
        "o executor não ligou o guarda numa retentativa: a reabertura de um "
        "agendamento que falhou depois de criar o pai abriria o segundo")


# ---------------------------------------------------------------------------
# O desfecho quando acha: recusa e CONTA, nunca decide
# ---------------------------------------------------------------------------
def test_quando_ja_existe_nao_abre_o_segundo(core, robo, historico_real, agendar):
    """O ponto inteiro: não criar."""
    robo.ja_existe = ["2026101562000306"]
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    ag = dict(core.obter_agendamento(ag_id), tentativas=1)

    sucesso, pai, filho = core.executar_agendamento(None, ag)

    assert sucesso is False
    assert pai is None and filho is None, (
        "atribuiu sozinho o chamado encontrado; isso faria um homônimo "
        "legítimo suprimir um chamado necessário, em silêncio")
    # Com `historico_real`: sem ele a fixture `robo` anula o
    # `salvar_chamado_historico`, e esta asserção passaria sempre -- foi
    # exatamente assim que ela nasceu, vácua, na v1.55.0.
    assert not core.listar_chamados_historico(), (
        "gravou no histórico um chamado que ele não criou")


def test_a_mensagem_de_erro_traz_o_numero_encontrado(core, robo, agendar):
    """Sem o número, quem lê o erro não tem como decidir nada.

    O agendamento vira `AG_ERRO`, entra em `agendamentos_com_erro` (503 no
    `/api/saude`) e dispara WhatsApp como qualquer falha — então alguém olha
    em minutos. Mas só consegue agir se a mensagem disser QUAL chamado já
    existe.
    """
    robo.ja_existe = ["2026101562000306", "2026101562000324"]
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    ag = dict(core.obter_agendamento(ag_id), tentativas=2)

    core.executar_agendamento(None, ag)

    registro = core.obter_agendamento(ag_id)
    assert registro["status"] == core.AG_ERRO
    erro = registro.get("ultimo_erro") or ""
    for numero in robo.ja_existe:
        assert numero in erro, (
            "o número %s não aparece no erro; sem ele ninguém decide" % numero)


# ---------------------------------------------------------------------------
# O GUARDA DE VERDADE, exercitado sozinho
# ---------------------------------------------------------------------------
# Até a extração de `_conferir_duplicata` ele morava inline num `executar()` de
# 300 linhas, e NÃO TINHA TESTE NENHUM: todo teste do fluxo usa dublê do robô
# inteiro, então quebrar a decisão passava verde. Foi a mutação que mostrou.
# Decisão que não se consegue exercitar sozinha é decisão sem rede.
class SessaoFalsa:
    """Uma `requests.Session` só no que importa aqui: ser usada com `with`.

    O código fecha a sessão com `with` desde 16/10/2026; um dublê que não
    aceitasse isso faria o guarda cair no ramo de "não consegui perguntar" e
    todos os testes dele passariam pelo motivo errado.
    """

    def __enter__(self):
        return self

    fechada = False

    def __exit__(self, *a):
        self.fechada = True
        return False


class RoboParaGuarda(robo_mod.OTRSRobot):
    """Só o necessário para rodar `_conferir_duplicata` sem navegador."""

    def __init__(self, achados=None, estoura=None):
        self.config = {}
        self._achados = achados or []
        self._estoura = estoura
        self.avisos = []
        self.perguntou = []

    def log_status(self, msg):
        self.avisos.append(msg)

    def _sessao_http_do_navegador(self):
        if isinstance(self._estoura, str) and self._estoura == "sessao":
            raise RuntimeError("sem cookies")
        return SessaoFalsa()

    def procurar_por_assunto(self, http, base_index, assunto):
        self.perguntou.append(assunto)
        if self._estoura == "busca":
            raise RuntimeError("a busca caiu")
        return list(self._achados)


def test_guarda_levanta_quando_acha():
    """O ponto inteiro, agora exercitado no código que roda em produção."""
    robo = RoboParaGuarda(achados=["2026101562000306"])

    with pytest.raises(ChamadoJaExiste) as e:
        robo._conferir_duplicata("https://otrs/index.pl", "NS 1 - Troca")

    assert e.value.numeros == ["2026101562000306"]
    assert any("2026101562000306" in a for a in robo.avisos), (
        "não avisou na tela qual chamado já existe")


def test_guarda_segue_quando_nao_acha():
    """O caso comum não pode custar nada além da pergunta."""
    robo = RoboParaGuarda(achados=[])

    robo._conferir_duplicata("https://otrs/index.pl", "NS 1 - Troca")

    assert robo.perguntou == ["NS 1 - Troca"]


@pytest.mark.parametrize("onde", ["sessao", "busca"])
def test_falha_ao_perguntar_nao_vira_autorizacao_nem_bloqueio(onde, caplog):
    """Não conseguir perguntar não é "não existe", e também não pode travar.

    Tratar o erro da busca como "não existe" transformaria uma falha de rede
    em autorização para duplicar. Tratar como "existe" pararia toda
    retentativa por causa de uma consulta auxiliar. Seguir registrando alto é
    o único dos três que não troca um risco raro por um dano garantido.
    """
    robo = RoboParaGuarda(achados=["111"], estoura=onde)

    with caplog.at_level("WARNING"):
        robo._conferir_duplicata("https://otrs/index.pl", "NS 1 - Troca")

    assert any("duplicata" in r.message for r in caplog.records), (
        "a falha do guarda passou calada (%s)" % onde)


def test_assunto_vazio_nao_pergunta_nada():
    """Buscar por título vazio traria o OTRS inteiro — e demoraria.

    Medido: `Fulltext` amplo leva 17s e varre chamado de terceiros. Título
    vazio é caso degenerado e sai antes de gastar a requisição.
    """
    robo = RoboParaGuarda(achados=["111"])

    robo._conferir_duplicata("https://otrs/index.pl", "   ")

    assert robo.perguntou == [], "perguntou com assunto vazio"


# ---------------------------------------------------------------------------
# A fiação e a ordem, que o teste de comportamento não alcança
# ---------------------------------------------------------------------------
def test_o_executar_chama_o_guarda():
    """Extrair para um método só ajuda se ele continuar sendo chamado.

    O teste mira a CHAMADA (`self._conferir_duplicata(`), não a definição —
    erro que já custou uma rodada no `tests/test_kuma_template.py`.
    """
    corpo = ROBO[ROBO.index("def executar(self, dados, conferir_duplicata"):]
    assert "self._conferir_duplicata(base_index, dados.get(" in corpo, (
        "o executar() deixou de chamar o guarda")


def test_o_guarda_roda_antes_de_preencher_qualquer_coisa():
    """Depois de preencher, metade do estrago já aconteceu.

    O ganho de descobrir a duplicata é não submeter — e para isso a
    conferência tem de vir logo após o login, antes da navegação.
    """
    pos_guarda = ROBO.index("self._conferir_duplicata(base_index")
    pos_nav = ROBO.index("Navegando para Novo Ticket")
    assert pos_guarda < pos_nav, (
        "o guarda roda depois de a navegação começar; tem de vir antes")


def test_a_excecao_escapa_do_catch_all():
    """O `except Exception` do fim chamaria isto de "erro crítico".

    E perderia os números, que são a única coisa útil da exceção.
    """
    corpo = ROBO[ROBO.index("def executar(self, dados, conferir_duplicata"):]
    pos_especifico = corpo.index("except ChamadoJaExiste:")
    pos_generico = corpo.rindex("except Exception as e:")
    assert pos_especifico < pos_generico, (
        "o catch-all vem antes e engoliria a exceção")


def test_a_excecao_carrega_os_numeros():
    """Sem eles ela não serve para nada — quem trata precisa dizer quais são."""
    e = ChamadoJaExiste(["111", "222"])
    assert e.numeros == ["111", "222"]
    assert "111" in str(e) and "222" in str(e)


# ---------------------------------------------------------------------------
# A busca de verdade, com o CSV que o OTRS devolve de verdade
# ---------------------------------------------------------------------------
# As linhas abaixo reproduzem o que foi MEDIDO em 16/10/2026 contra o OTRS de
# produção, para um par real (pai ...733, filho ...742). O detalhe que importa:
# a coluna "Assunto" é o assunto de um ARTIGO, não o título — e no pai ela vem
# com o prefixo `[Ticket#...]`. É exatamente o que tornaria perigoso filtrar o
# guarda por ela.
import csv as _csv
import io as _io

TITULO = "Troca de Postes 16/10/2026 - Três Marias"
CABECALHO = ["Número do Chamado", "Idade", "Criado", "Estado", "Fila", "Assunto"]


def _csv_de(*linhas):
    saida = _io.StringIO()
    escritor = _csv.writer(saida, delimiter=";", quoting=_csv.QUOTE_ALL)
    escritor.writerow(CABECALHO)
    for numero, assunto in linhas:
        escritor.writerow([numero, "1 h", "2026-10-16 10:00:00", "aberto", "X", assunto])
    return saida.getvalue()


PAI = ("2026101662000733", "[Ticket#2026101662000733] " + TITULO)
FILHO = ("2026101662000742", TITULO)


class _Resp:
    def __init__(self, texto):
        self.text = texto
        self.headers = {"Content-Type": "text/csv; charset=utf-8"}


class _SessaoComBusca(SessaoFalsa):
    def __init__(self, texto=None, estoura=False):
        self.texto, self.estoura = texto, estoura

    def get(self, *a, **k):
        if self.estoura:
            raise RuntimeError("rede caiu")
        return _Resp(self.texto)


class _RoboBusca(robo_mod.OTRSRobot):
    def __init__(self, sessao):
        self.config = {}
        self._sessao = sessao

    def _sessao_http_do_navegador(self):
        return self._sessao


def test_o_guarda_ve_o_pai_mesmo_com_o_prefixo_de_artigo():
    """A regressão que a auditoria quase introduziu.

    Ela mandava aceitar só a linha cujo "Assunto" fosse igual ao título. No pai
    essa coluna vem como `[Ticket#...] título`: a linha seria rejeitada, e no
    cenário mais comum de crash — pai criado, filho não — o guarda concluiria
    "não existe" e abriria o SEGUNDO pai.
    """
    sessao = _SessaoComBusca(_csv_de(PAI))
    robo = _RoboBusca(sessao)

    assert robo.procurar_por_assunto(sessao, "https://otrs/index.pl", TITULO) == [PAI[0]]


def test_o_guarda_e_permissivo_com_homonimo_de_proposito():
    """`Title` é substring (medido). Para o guarda, homônimo é falso positivo
    — `AG_ERRO` e alguém confere —, que é a direção SEGURA. Não filtrar aqui é
    decisão, não descuido."""
    homonimo = ("2026101662000999", TITULO + " - Rua Sete")
    sessao = _SessaoComBusca(_csv_de(homonimo))

    achados = _RoboBusca(sessao).procurar_por_assunto(sessao, "u", TITULO)

    assert achados == [homonimo[0]]


def test_recupera_o_filho_do_par_real():
    robo = _RoboBusca(_SessaoComBusca(_csv_de(FILHO, PAI)))

    assert robo._recuperar_filho("u", TITULO, PAI[0]) == FILHO[0]


def test_so_o_pai_existe_entao_nao_ha_filho():
    """O filho não nasceu: a busca só devolve o pai, e isso tem de virar None
    — que o `executar()` transforma em falha com o pai preservado."""
    robo = _RoboBusca(_SessaoComBusca(_csv_de(PAI)))

    assert robo._recuperar_filho("u", TITULO, PAI[0]) is None


def test_homonimo_nao_vira_filho():
    """Aqui falso positivo grava NÚMERO ERRADO no histórico e no WhatsApp —
    então, ao contrário do guarda, o filtro é estrito: título igual no
    "Assunto", que no filho recém-dividido é o próprio título."""
    homonimo = ("2026101662000999", TITULO + " - Rua Sete")
    robo = _RoboBusca(_SessaoComBusca(_csv_de(PAI, homonimo)))

    assert robo._recuperar_filho("u", TITULO, PAI[0]) is None


def test_dois_candidatos_e_ambiguidade():
    """Ambiguidade não se resolve sozinho."""
    outro = ("2026101662000750", TITULO)
    robo = _RoboBusca(_SessaoComBusca(_csv_de(PAI, FILHO, outro)))

    assert robo._recuperar_filho("u", TITULO, PAI[0]) is None


def test_numero_anterior_ao_pai_nao_e_filho():
    """O filho nasce depois do pai, e o OTRS numera em sequência."""
    antigo = ("2026101662000100", TITULO)
    robo = _RoboBusca(_SessaoComBusca(_csv_de(PAI, antigo)))

    assert robo._recuperar_filho("u", TITULO, PAI[0]) is None


def test_busca_que_falha_nao_inventa_filho():
    robo = _RoboBusca(_SessaoComBusca(estoura=True))

    assert robo._recuperar_filho("u", TITULO, PAI[0]) is None


@pytest.mark.parametrize("quem", ["guarda", "recuperar_filho"])
def test_as_duas_buscas_fecham_a_sessao_que_abriram(quem):
    """A `requests.Session` segura um pool de conexões com o OTRS. Sem
    fechar, ele só some quando o coletor decidir — e o executor é um
    processo que não reinicia por semanas."""
    sessao = _SessaoComBusca(_csv_de(FILHO, PAI))
    robo = _RoboBusca(sessao)
    robo.log_status = lambda *_a, **_k: None

    if quem == "guarda":
        with pytest.raises(robo_mod.ChamadoJaExiste):
            robo._conferir_duplicata("u", TITULO)
    else:
        robo._recuperar_filho("u", TITULO, PAI[0])

    assert sessao.fechada, f"{quem}: a sessão HTTP ficou aberta"
