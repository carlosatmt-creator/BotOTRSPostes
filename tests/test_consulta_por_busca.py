# -*- coding: utf-8 -*-
"""A consulta de status pela BUSCA do OTRS, em vez de abrir cada chamado.

Medido em produção em 14/10/2026, nos 18 chamados abertos: **0,28s** por
chamado pela busca CSV contra **~4s** pelo `AgentTicketZoom`. A mesma medição
derrubou a hipótese anterior — trocar o `pageLoadStrategy` para `eager` não
muda nada (o efeito trocou de sinal entre duas execuções), porque quem demora
não é o navegador pintando, é o OTRS montando a tela do chamado. A busca não
monta tela nenhuma.

O que a busca NÃO traz é o `TicketID` interno, e a convenção 7 diz que a coleta
dele na varredura é a espinha dorsal — é a única que alcança chamado que já
existia. Daí o híbrido: busca para o estado, tela só para quem ainda não tem o
ID. Estes testes existem para que esse "só" não vire "nunca".
"""
import csv
import io

import pytest

from tests.test_robo import DriverDeConsulta, _robo_de_consulta

import core.robo as robo_mod


CABECALHO = ['Número do Chamado', 'Idade', 'Criado', 'Fechado',
             'Primeiro Bloqueio', 'Primeira Resposta', 'Estado', 'Prioridade']


def _csv(numero, estado, cabecalho=None):
    """Uma resposta do AgentTicketSearch como o Znuny a devolve: `;` e aspas."""
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=";", quoting=csv.QUOTE_ALL)
    escritor.writerow(cabecalho or CABECALHO)
    escritor.writerow([numero, "44 d 5 h ", "2026-08-31 11:53:35", "",
                       "", "", estado, "3 normal"])
    return saida.getvalue()


class RespostaFalsa:
    def __init__(self, texto, tipo="text/csv; charset=utf-8"):
        self.text = texto
        self.headers = {"Content-Type": tipo}


class HttpFalso:
    """Dublê da sessão `requests` que herda o cookie do Selenium."""

    def __init__(self, por_numero, tipo="text/csv; charset=utf-8", estoura=()):
        self.por_numero = dict(por_numero)
        self.tipo = tipo
        self.estoura = set(estoura)
        self.pedidos = []

    def get(self, url, params=None, timeout=None):
        numero = (params or {}).get("TicketNumber")
        self.pedidos.append(numero)
        assert (params or {}).get("Action") == "AgentTicketSearch", \
            "a busca não pode usar outra Action"
        assert (params or {}).get("ResultForm") == "CSV", \
            "sem ResultForm=CSV o OTRS devolve HTML da tela de busca"
        if numero in self.estoura:
            raise RuntimeError("rede caiu")
        return RespostaFalsa(self.por_numero.get(numero, ""), self.tipo)


def _robo_com_busca(monkeypatch, driver, http):
    """Robô de consulta com a sessão HTTP substituída pelo dublê."""
    robo = _robo_de_consulta(monkeypatch, driver)
    monkeypatch.setattr(robo_mod.OTRSRobot, "_sessao_http_do_navegador",
                        lambda self: http, raising=True)
    return robo


# ---------------------------------------------------------------------------
# O caminho rápido
# ---------------------------------------------------------------------------
def test_quem_ja_tem_ticket_id_nao_abre_a_tela(monkeypatch, esperas):
    """É o ganho inteiro: 0,28s em vez de ~4s por chamado.

    Se a tela for aberta mesmo assim, a otimização não existe — e o teste tem
    de dizer isso olhando o DRIVER, não o resultado, porque o estado volta
    certo pelos dois caminhos.
    """
    driver = DriverDeConsulta(estados={"111": "Aberto", "222": "Aberto"})
    http = HttpFalso({"111": _csv("111", "aberto"), "222": _csv("222", "agrupado")})
    robo = _robo_com_busca(monkeypatch, driver, http)

    resultados = robo.consultar_status_chamados(["111", "222"],
                                                precisam_ticket_id=set())

    assert resultados == {"111": "aberto", "222": "agrupado"}
    assert driver.visitados == [], "abriu a tela de um chamado que não precisava"
    assert http.pedidos == ["111", "222"]


def test_quem_nao_tem_ticket_id_ainda_abre_a_tela(monkeypatch, esperas):
    """A espinha dorsal da convenção 7 não pode virar baixa silenciosa.

    O `TicketID` só existe no `input[name="TicketID"]` da tela; a busca não o
    traz. Chamado sem ID gravado tem de pagar a página — é o único jeito de
    um chamado que já existia antes da v1.43.0 ganhar o seu.
    """
    driver = DriverDeConsulta(estados={"111": "Aberto", "222": "Aberto"},
                              ticket_ids={"222": "318888"})
    http = HttpFalso({"111": _csv("111", "aberto")})
    robo = _robo_com_busca(monkeypatch, driver, http)

    robo.consultar_status_chamados(["111", "222"], precisam_ticket_id={"222"})

    assert driver.visitados == ["222"], "só o que falta ID abre a tela"
    assert http.pedidos == ["111"], "o que já tem ID foi pela busca"
    assert robo.ticket_ids_lidos == {"222": "318888"}


def test_o_padrao_manda_todos_para_a_tela(monkeypatch, esperas):
    """Esquecer o parâmetro tem de deixar LENTO, nunca sem colher ID.

    Lento é visível no relógio; parar de colher o `TicketID` não seria visível
    em lugar nenhum — apareceria meses depois, como link que abre o assistente
    de IA em modo genérico. Por isso o padrão é o comportamento antigo.
    """
    driver = DriverDeConsulta(estados={"111": "Aberto"}, ticket_ids={"111": "999"})
    http = HttpFalso({"111": _csv("111", "aberto")})
    robo = _robo_com_busca(monkeypatch, driver, http)

    robo.consultar_status_chamados(["111"])

    assert driver.visitados == ["111"], "o padrão deixou de abrir a tela"
    assert http.pedidos == [], "o padrão não pode usar a busca"
    assert robo.ticket_ids_lidos == {"111": "999"}


# ---------------------------------------------------------------------------
# Degradação: a busca é otimização, e otimização não pode derrubar a consulta
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("nome,http_falso", [
    # A recusa por Content-Type e o `len(linhas) < 2` são camadas: para esta
    # entrada, cada uma sozinha já devolveria None. A mutação de qualquer uma
    # delas segue verde, e isso é honesto registrar — não é teste cego, é
    # defesa redundante de propósito, porque a resposta HTML de sessão
    # expirada vem com HTTP 200 e enganaria quem olhasse só o status.
    ("resposta HTML (sessão expirou)",
     HttpFalso({"111": "<html><title>Login</title></html>"}, tipo="text/html")),
    ("CSV sem a coluna Estado (idioma mudou)",
     HttpFalso({"111": _csv("111", "aberto",
                            cabecalho=["Ticket Number", "Age", "State X"])})),
    ("CSV só com cabeçalho (não achou o chamado)",
     HttpFalso({"111": '"Número do Chamado";"Estado"\r\n'})),
    ("a rede estourou", HttpFalso({}, estoura={"111"})),
])
def test_busca_que_nao_resolve_cai_na_tela(monkeypatch, esperas, nome, http_falso):
    """Qualquer tropeço da busca tem de virar a tela, não um buraco no histórico.

    Um estado que não volta não é neutro: `atualizar_status_no_historico()`
    deixa o registro como estava, e um chamado que fechou continua contando
    como aberto — o contador da tela mente e a varredura segue pagando por ele.

    O caso do idioma merece nota: NÃO se adivinha a coluna por posição. Ler a
    coluna errada gravaria um estado errado, que é pior do que ser lento.
    """
    driver = DriverDeConsulta(estados={"111": "Aberto"})
    robo = _robo_com_busca(monkeypatch, driver, http_falso)

    resultados = robo.consultar_status_chamados(["111"], precisam_ticket_id=set())

    assert resultados == {"111": "Aberto"}, "o estado tinha de vir pela tela (%s)" % nome
    assert driver.visitados == ["111"], "não caiu na tela quando a busca falhou (%s)" % nome


def test_coluna_ausente_DIZ_que_o_idioma_mudou(monkeypatch, esperas, caplog):
    """Aqui o que se exige é a MENSAGEM, não o desfecho.

    A mutação ensinou isto: tirar a checagem explícita da coluna não muda o
    resultado, porque o `except` externo absorve o `ValueError` do `.index()` e
    devolve None do mesmo jeito. Ou seja, o guarda não existe por correção —
    existe para que a causa apareça. Sem ele, um idioma trocado no usuário do
    robô viraria "a consulta ficou 14x mais lenta" sem nenhuma pista do porquê.
    """
    driver = DriverDeConsulta(estados={"111": "Aberto"})
    http = HttpFalso({"111": _csv("111", "aberto",
                                  cabecalho=["Ticket Number", "Age", "State"])})
    robo = _robo_com_busca(monkeypatch, driver, http)

    with caplog.at_level("WARNING"):
        robo.consultar_status_chamados(["111"], precisam_ticket_id=set())

    assert any("estado" in r.message.lower() for r in caplog.records),         "a coluna ausente passou sem avisar qual é a suspeita"


def test_sessao_quebrada_e_tentada_UMA_vez(monkeypatch, esperas):
    """Desistir da busca na primeira falha, e não a cada chamado.

    Sem isso o resultado continua certo — a tela resolve —, mas a sessão
    quebrada é recriada uma vez por chamado. Com 50 abertos são 50 tentativas
    inúteis antes de 50 páginas, e o modo de falha fica mais lento do que
    nunca ter otimizado nada.
    """
    driver = DriverDeConsulta(estados={"1": "Aberto", "2": "Aberto", "3": "Aberto"})
    robo = _robo_de_consulta(monkeypatch, driver)
    tentativas = []

    def estoura(self):
        tentativas.append(1)
        raise RuntimeError("sem cookies")

    monkeypatch.setattr(robo_mod.OTRSRobot, "_sessao_http_do_navegador",
                        estoura, raising=True)

    robo.consultar_status_chamados(["1", "2", "3"], precisam_ticket_id=set())

    assert len(tentativas) == 1,         "tentou herdar a sessão %d vezes; era para desistir na primeira" % len(tentativas)
    assert driver.visitados == ["1", "2", "3"]


def test_falha_ao_herdar_a_sessao_manda_a_rodada_inteira_para_a_tela(monkeypatch, esperas):
    """Sem cookie não há busca — e a consulta não pode morrer por causa disso.

    A sessão do Znuny nasce do formulário de login, então a busca depende de
    herdá-la do Selenium. Se isso falhar, o certo é ficar lento e continuar
    correto, e não derrubar a rodada de status inteira.
    """
    driver = DriverDeConsulta(estados={"111": "Aberto", "222": "Aberto"})
    robo = _robo_de_consulta(monkeypatch, driver)

    def estoura(self):
        raise RuntimeError("sem cookies")

    monkeypatch.setattr(robo_mod.OTRSRobot, "_sessao_http_do_navegador",
                        estoura, raising=True)

    resultados = robo.consultar_status_chamados(["111", "222"],
                                                precisam_ticket_id=set())

    assert resultados == {"111": "Aberto", "222": "Aberto"}
    assert driver.visitados == ["111", "222"], "a rodada toda tinha de ir pela tela"


def test_a_consulta_fecha_a_sessao_http_no_fim(monkeypatch, esperas):
    """A sessão da busca nasce dentro do laço e precisa morrer no `finally`:
    o executor roda isto cinco vezes por dia, por semanas, sem reiniciar."""
    class HttpQueFecha(HttpFalso):
        fechou = 0

        def close(self):
            self.fechou += 1

    driver = DriverDeConsulta(estados={"111": "Aberto"})
    http = HttpQueFecha({"111": _csv("111", "aberto")})
    robo = _robo_com_busca(monkeypatch, driver, http)

    robo.consultar_status_chamados(["111"], precisam_ticket_id=set())

    assert http.fechou == 1, "a sessão HTTP da busca ficou aberta"
