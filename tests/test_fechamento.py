"""Aba Fechamento (v1.63.0): fechar o chamado PAI depois que o filho fechou.

É a segunda ESCRITA do robô no OTRS (a primeira é criar chamado). Por isso o que
mais importa aqui não é o caminho feliz, e sim as barreiras: quem pode entrar na
lista, um pedido ativo por pai, execução interrompida que NÃO se repete sozinha,
e o formulário relido antes do Enviar.
"""
from datetime import datetime

import pytest

import core.fechamento as fe
from core.robo import divergencias_do_formulario

PAI, FILHO = "2026110662000241", "2026110662000251"
ASSUNTO = "Troca de Postes 06/11/2026 - Patos de Minas - Necassrio retirar HFC"


def _par(core, pai=PAI, filho=FILHO, assunto=ASSUNTO, estado_filho="fechado com êxito",
         estado_pai="aberto", ids=True, tipo=None):
    """Um registro do histórico do jeito que a consulta de status o deixa."""
    import core.banco as banco
    core.salvar_chamado_historico(assunto, pai, filho)
    if ids:
        core.registrar_ticket_ids({pai: "323289", filho: "323290"} if pai == PAI
                                  else {pai: pai[-6:], filho: filho[-6:]})
    estados = {pai: estado_pai}
    if filho:
        estados[filho] = estado_filho
    core.atualizar_status_no_historico(estados)
    if tipo is not None:
        with banco._conexao_agendamentos() as conn:
            conn.execute("INSERT INTO agendamentos (criado_em, executar_em, status, dados_json,"
                         " chamado_pai, tipo_servico) VALUES ('x', 'x', 'executado', '{}', ?, ?)",
                         (pai, tipo))


def _pais(lista):
    return [r["chamado_pai"] for r in lista]


# ------------------------------------------------------------------ quem entra na lista
def test_pai_aberto_com_filho_fechado_entra(core):
    _par(core)
    assert _pais(fe.candidatos_a_fechamento()) == [PAI]


@pytest.mark.parametrize("estado_filho", ["aberto", ""])
def test_filho_aberto_ou_ilegivel_NAO_entra(core, estado_filho):
    """"" = leitura que falhou ("Desconhecido"): não prova que o filho fechou."""
    _par(core, estado_filho=estado_filho)
    assert fe.candidatos_a_fechamento() == []


def test_pai_ja_fechado_nao_entra(core):
    _par(core, estado_pai="fechado com êxito")
    assert fe.candidatos_a_fechamento() == []


def test_so_troca_de_postes_entra(core):
    """Decisão de 06/11/2026: notificação e mutirão ficam de fora por enquanto,
    porque a Causa raiz deles não é "(PEM) Troca de Poste"."""
    _par(core, tipo="troca_postes")
    _par(core, pai="2026110462000727", filho="2026110462000736", tipo="notificacao")
    _par(core, pai="2026110362000265", filho="2026110362000274", tipo="mutirao")
    _par(core, pai="2026110562001555", filho="2026110562001564")     # sem agendamento
    assert sorted(_pais(fe.candidatos_a_fechamento())) == sorted([PAI, "2026110562001555"]), \
        "tipo vazio (sem agendamento) é troca de postes, a regra de sempre"


# ------------------------------------------------------------------ texto
def test_assunto_e_texto_do_modo_automatico(core):
    quando = datetime(2026, 11, 6, 12, 0)
    assert fe.assunto_de_fechamento(ASSUNTO) == "Fechamento " + ASSUNTO
    assert fe.texto_de_fechamento(ASSUNTO, quando) == (
        "Fechamento " + ASSUNTO + "\n"
        "Fechamento do chamado pai hoje 06/11/2026 as 12:00 apos validação do "
        "fechamento do chamado filho.\n"
        "Detalhes adicionais do acompanhamento no chamado filho.")


def test_prefixo_nao_dobra(core):
    assert fe.assunto_de_fechamento("Fechamento X") == "Fechamento X"


# ------------------------------------------------------------------ pedido
def test_automatico_gera_o_texto_com_a_hora_da_aprovacao(core):
    _par(core)
    quando = datetime(2026, 11, 6, 14, 37)
    fe_id = fe.pedir_fechamento(PAI, "automatico", "carlos", quando=quando)
    (p,) = fe.fechamentos_pendentes()
    assert p["id"] == fe_id and p["ticket_id_pai"] == "323289"
    assert p["assunto"] == "Fechamento " + ASSUNTO
    assert "hoje 06/11/2026 as 14:37" in p["texto"]
    assert p["pedido_por"] == "carlos"


def test_manual_usa_o_texto_do_operador_e_exige_os_dois(core):
    _par(core)
    with pytest.raises(fe.FechamentoRecusado):
        fe.pedir_fechamento(PAI, "manual", "carlos", assunto="Fechamento X", texto="  ")
    fe.pedir_fechamento(PAI, "manual", "carlos", assunto=" Fechamento X ", texto="Texto meu")
    (p,) = fe.fechamentos_pendentes()
    assert (p["assunto"], p["texto"], p["modo"]) == ("Fechamento X", "Texto meu", "manual")


def test_recusa_chamado_fora_da_lista(core):
    _par(core, estado_filho="aberto")
    with pytest.raises(fe.FechamentoRecusado):
        fe.pedir_fechamento(PAI, "automatico", "carlos")


def test_recusa_sem_ticket_id_do_pai(core):
    """A tela de Fechar do OTRS pede o TicketID; sem ele não há o que abrir."""
    _par(core, ids=False)
    with pytest.raises(fe.FechamentoRecusado, match="TicketID"):
        fe.pedir_fechamento(PAI, "automatico", "carlos")


def test_um_pedido_ativo_por_pai(core):
    """Dois cliques não podem virar dois artigos de fechamento no OTRS."""
    _par(core)
    fe.pedir_fechamento(PAI, "automatico", "carlos")
    with pytest.raises(fe.FechamentoRecusado, match="Já existe"):
        fe.pedir_fechamento(PAI, "automatico", "outra pessoa")
    assert len(fe.fechamentos_pendentes()) == 1


def test_a_garantia_e_do_banco_e_nao_do_select(core):
    """O índice único parcial recusa mesmo um INSERT que pule a função."""
    import sqlite3
    _par(core)
    fe.pedir_fechamento(PAI, "automatico", "carlos")
    with pytest.raises(sqlite3.IntegrityError):
        with fe._conexao() as conn:
            conn.execute("INSERT INTO fechamentos (chamado_pai, modo, assunto, texto, pedido_em,"
                         " status) VALUES (?, 'manual', 'a', 'b', 'x', 'executando')", (PAI,))


def test_cancelado_ou_com_erro_libera_novo_pedido(core):
    _par(core)
    primeiro = fe.pedir_fechamento(PAI, "automatico", "carlos")
    assert fe.cancelar_fechamento(primeiro)
    segundo = fe.pedir_fechamento(PAI, "automatico", "carlos")
    assert fe.reivindicar_fechamento(segundo)
    fe.falhar_fechamento(segundo, "deu ruim")
    fe.pedir_fechamento(PAI, "automatico", "carlos")


def test_em_execucao_nao_cancela(core):
    _par(core)
    fe_id = fe.pedir_fechamento(PAI, "automatico", "carlos")
    assert fe.reivindicar_fechamento(fe_id)
    assert not fe.cancelar_fechamento(fe_id)


def test_reivindicar_e_de_quem_chega_primeiro(core):
    _par(core)
    fe_id = fe.pedir_fechamento(PAI, "automatico", "carlos")
    assert fe.reivindicar_fechamento(fe_id)
    assert not fe.reivindicar_fechamento(fe_id)


def test_execucao_interrompida_vira_ERRO_e_nao_pendente(core):
    """O robô pode ter clicado em Enviar antes de morrer: repetir sozinho
    poria um segundo artigo de fechamento no chamado."""
    _par(core)
    fe_id = fe.pedir_fechamento(PAI, "automatico", "carlos")
    fe.reivindicar_fechamento(fe_id)
    assert fe.destravar_fechamentos_interrompidos() == 1
    assert fe.fechamentos_pendentes() == []
    (r,) = fe.fechamentos_recentes()
    assert r["status"] == "erro" and "Confira no OTRS" in r["erro"]


def test_leitura_interrompida_volta_para_a_fila(core):
    """Ler é só ler: repetir não custa nada."""
    _par(core)
    fe.pedir_respostas_do_filho(PAI, "carlos")
    assert fe.reivindicar_leitura(FILHO)
    fe.destravar_fechamentos_interrompidos()
    assert [l["chamado_filho"] for l in fe.leituras_pendentes()] == [FILHO]


def test_pedido_de_leitura_e_idempotente(core):
    _par(core)
    assert fe.pedir_respostas_do_filho(PAI, "carlos") is True
    assert fe.pedir_respostas_do_filho(PAI, "carlos") is False
    assert len(fe.leituras_pendentes()) == 1


# ------------------------------------------------------------------ executor
class RoboFechamento:
    chamadas = []
    resultado = None
    explode = False
    recusa_login = False

    def __init__(self, config, status_callback=None):
        self.motivo_falha = None

    def trabalhar_fechamento(self, leituras, fechamentos):
        RoboFechamento.chamadas.append((list(leituras), list(fechamentos)))
        if RoboFechamento.explode:
            raise RuntimeError("navegador morreu")
        if RoboFechamento.recusa_login:
            self.motivo_falha = "Certificado do OTRS vencido."
            return {"leituras": {}, "fechamentos": {}}
        if RoboFechamento.resultado is not None:
            return RoboFechamento.resultado(leituras, fechamentos)
        return {
            "leituras": {l["chamado_filho"]: ("ok", [{"numero": "2", "remetente": "Rafael",
                                                      "texto": "Poste trocado."}])
                         for l in leituras},
            "fechamentos": {f["id"]: {"ok": True, "estado": "fechado com êxito",
                                      "ja_estava": False, "erro": None} for f in fechamentos},
        }


@pytest.fixture
def robo_fe(executor_mod, monkeypatch):
    RoboFechamento.chamadas = []
    RoboFechamento.resultado = None
    RoboFechamento.explode = False
    RoboFechamento.recusa_login = False
    monkeypatch.setattr(executor_mod, "OTRSRobot", RoboFechamento)
    monkeypatch.setattr(executor_mod, "_recarregar_config", lambda config: None)
    return RoboFechamento


def test_ciclo_fecha_e_tira_o_pai_da_lista(core, executor_mod, robo_fe):
    _par(core)
    fe.pedir_fechamento(PAI, "automatico", "carlos")
    assert executor_mod._ciclo_fechamento(config=None) == 1

    (r,) = fe.fechamentos_recentes()
    assert (r["status"], r["estado_lido"]) == ("concluido", "fechado com êxito")
    reg = core.listar_chamados_historico()[0]
    assert reg["status_pai"] == "Fechado", "o histórico reflete o fechamento na hora"
    assert fe.candidatos_a_fechamento() == []


B_PAI, B_FILHO = "2026110562001555", "2026110562001564"
C_PAI, C_FILHO = "2026110462000727", "2026110462000736"


def test_ler_todos_pede_cada_filho_e_diz_o_que_ficou_de_fora(core):
    _par(core)                                         # pede
    _par(core, pai=B_PAI, filho=B_FILHO)               # já pedido antes
    _par(core, pai=C_PAI, filho=C_FILHO, ids=False)    # sem TicketID: não dá para ler
    fe.pedir_respostas_do_filho(B_PAI, "carlos")

    resumo = fe.pedir_respostas_de_todos("carlos")
    assert resumo == {"pedidos": 1, "ja_pedidos": 1, "sem_ticket_id": [C_PAI]}
    assert sorted(l["chamado_filho"] for l in fe.leituras_pendentes()) == sorted([FILHO, B_FILHO])


def test_ler_todos_rele_quem_ja_foi_lido(core):
    """"Atualizar todas": filho lido antes volta para a fila, para trazer a
    resposta nova se alguém escreveu depois."""
    _par(core)
    fe.pedir_respostas_do_filho(PAI, "carlos")
    fe.reivindicar_leitura(FILHO)
    fe.gravar_respostas(FILHO, [])
    assert fe.pedir_respostas_de_todos("carlos")["pedidos"] == 1


def test_ler_todos_sem_candidato_recusa(core):
    with pytest.raises(fe.FechamentoRecusado):
        fe.pedir_respostas_de_todos("carlos")


def test_ler_todos_e_UMA_sessao_do_otrs(core, executor_mod, robo_fe):
    """O motivo do botão: todos os filhos no mesmo ciclo, com um login só."""
    _par(core)
    _par(core, pai=B_PAI, filho=B_FILHO)
    fe.pedir_respostas_de_todos("carlos")
    executor_mod._ciclo_fechamento(config=None)
    assert len(robo_fe.chamadas) == 1, "uma chamada ao robô = um login"
    assert sorted(l["chamado_filho"] for l in robo_fe.chamadas[0][0]) == sorted([FILHO, B_FILHO])


def test_ciclo_le_as_respostas_do_filho(core, executor_mod, robo_fe):
    _par(core)
    fe.pedir_respostas_do_filho(PAI, "carlos")
    executor_mod._ciclo_fechamento(config=None)
    (c,) = fe.visao_de_fechamento()["candidatos"]
    assert c["respostas"]["status"] == "ok"
    assert c["respostas"]["artigos"][0]["texto"] == "Poste trocado."


def test_falha_do_robo_vira_erro_com_o_motivo(core, executor_mod, robo_fe):
    _par(core)
    fe.pedir_fechamento(PAI, "automatico", "carlos")
    robo_fe.resultado = lambda l, f: {"leituras": {}, "fechamentos": {
        f[0]["id"]: {"ok": False, "estado": "aberto", "ja_estava": False,
                     "erro": "O OTRS não aceitou."}}}
    executor_mod._ciclo_fechamento(config=None)
    (r,) = fe.fechamentos_recentes()
    assert (r["status"], r["erro"]) == ("erro", "O OTRS não aceitou.")
    assert core.listar_chamados_historico()[0]["status_pai"] == "Aberto"


def test_login_recusado_nao_fica_tentando(core, executor_mod, robo_fe):
    """Repetir a cada 15s abriria um Chromium atrás do outro sem resolver nada."""
    _par(core)
    fe.pedir_fechamento(PAI, "automatico", "carlos")
    fe.pedir_respostas_do_filho(PAI, "carlos")
    robo_fe.recusa_login = True
    executor_mod._ciclo_fechamento(config=None)
    (r,) = fe.fechamentos_recentes()
    assert r["status"] == "erro" and "Certificado" in r["erro"]
    assert fe.leituras_pendentes() == []
    executor_mod._ciclo_fechamento(config=None)
    assert len(robo_fe.chamadas) == 1, "nada pendente: não abre navegador de novo"


def test_robo_que_explode_nao_deixa_nada_em_executando(core, executor_mod, robo_fe):
    _par(core)
    fe.pedir_fechamento(PAI, "automatico", "carlos")
    robo_fe.explode = True
    executor_mod._ciclo_fechamento(config=None)
    (r,) = fe.fechamentos_recentes()
    assert r["status"] == "erro" and "Confira no OTRS" in r["erro"]


def test_trava_ocupada_nao_reivindica_nada(core, executor_mod, robo_fe):
    """Ocupada pela criação de chamado: o pedido espera, intacto."""
    _par(core)
    fe.pedir_fechamento(PAI, "automatico", "carlos")
    ok, _ = core.adquirir_lock_automacao(quem="outro")
    assert ok
    try:
        assert executor_mod._ciclo_fechamento(config=None) == 0
    finally:
        core.liberar_lock_automacao(quem="outro")
    assert len(fe.fechamentos_pendentes()) == 1
    assert robo_fe.chamadas == []


def test_sem_pedido_nao_abre_navegador(core, executor_mod, robo_fe):
    _par(core)
    assert executor_mod._ciclo_fechamento(config=None) == 0
    assert robo_fe.chamadas == []


# ------------------------------------------------------------------ formulário
ESPERADO = {"estado": "fechado com êxito", "causa": "(PEM) Troca de Poste",
            "assunto": "Fechamento " + ASSUNTO,
            "texto": fe.texto_de_fechamento(ASSUNTO, datetime(2026, 11, 6, 12, 0))}


def _lido(**mudar):
    base = {"estado": "fechado com êxito", "causa": "(PEM) Troca de Poste",
            "assunto": "Fechamento " + ASSUNTO,
            "texto": "<p>" + ESPERADO["texto"].replace("\n", "<br />\n") + "</p>"}
    base.update(mudar)
    return base


def test_formulario_certo_pode_enviar():
    assert divergencias_do_formulario(_lido(), ESPERADO) == []


def test_causa_raiz_que_ficou_no_padrao_do_otrs_bloqueia():
    """O formulário ABRE com "(PEM SE) Cancelado" (medido em 06/11/2026)."""
    problemas = divergencias_do_formulario(_lido(causa="(PEM SE) Cancelado"), ESPERADO)
    assert problemas and "Causa raiz" in problemas[0]


def test_estado_ou_assunto_errado_bloqueia():
    assert divergencias_do_formulario(_lido(estado="pendente lembrete"), ESPERADO)
    assert divergencias_do_formulario(_lido(assunto=""), ESPERADO)


def test_texto_que_nao_entrou_no_editor_bloqueia():
    assert divergencias_do_formulario(_lido(texto="<p></p>"), ESPERADO)
    assert divergencias_do_formulario(_lido(texto=None), ESPERADO)


def test_entidades_html_do_editor_nao_sao_divergencia():
    """O CKEditor devolve "&ccedil;" e "&ecirc;"; comparar cru recusaria todo envio."""
    html = ESPERADO["texto"].replace("ç", "&ccedil;").replace("ã", "&atilde;")
    assert divergencias_do_formulario(_lido(texto=f"<p>{html}</p>"), ESPERADO) == []


# ------------------------------------------------------------------ logout
def test_logout_volta_ao_painel_quando_a_tela_nao_tem_o_link(core):
    """A tela de Fechar é popup e não tem o link de sair (medido em 06/11/2026)."""
    from core.robo import OTRSRobot

    class Link:
        pass

    class Driver:
        def __init__(self):
            self.url = "https://x/index.pl?Action=AgentTicketClose;TicketID=1"
            self.visitas = []
            self.clicou = False

        def find_elements(self, by, sel):
            if "Logout" in sel:
                return [] if "AgentTicketClose" in self.url else [Link()]
            return [Link()] if self.clicou else []

        def get(self, url):
            self.visitas.append(url)
            self.url = url

        def execute_script(self, js, *args):
            self.clicou = True

    r = OTRSRobot(config_manager=None)
    r.driver = Driver()
    r.base_index = "https://x/index.pl"
    r._fazer_logout()
    assert r.driver.visitas == ["https://x/index.pl?Action=AgentDashboard"]
    assert r.driver.clicou, "o link do painel foi clicado"
