"""Executor em segundo plano dos chamados agendados.

Nenhum destes testes fala com o OTRS: o robô é sempre um dublê que apenas
registra que foi chamado. É isso que permite exercitar a política de atraso, a
proteção contra chamado duplicado e a recuperação de execução interrompida sem
abrir chamado nenhum.
"""
import threading
import time
from datetime import timedelta

import pytest


class RoboDuble:
    """Substitui o OTRSRobot. Conta chamadas e pode demorar de propósito."""

    chamadas = []
    lentidao = 0.0

    def __init__(self, config, status_callback=None):
        self.status_callback = status_callback

    def executar(self, dados):
        RoboDuble.chamadas.append(dados.get("cidade"))
        if RoboDuble.lentidao:
            time.sleep(RoboDuble.lentidao)
        n = len(RoboDuble.chamadas)
        return True, f"PAI{n:03d}", f"FILHO{n:03d}"


@pytest.fixture
def robo(app, monkeypatch):
    """Instala o dublê e neutraliza os efeitos colaterais externos."""
    RoboDuble.chamadas = []
    RoboDuble.lentidao = 0.0
    monkeypatch.setattr(app, "OTRSRobot", RoboDuble)
    monkeypatch.setattr(app, "salvar_chamado_historico", lambda *a, **k: None)
    monkeypatch.setattr(app, "notificar_supervisor_whatsapp", lambda *a, **k: None)
    return RoboDuble


@pytest.fixture
def agendar(app, dados_validos):
    """Cria agendamento com data de execução e data de obra relativas a hoje."""
    def _agendar(dias_para_executar, dias_ate_a_obra, cidade="Patos de Minas"):
        obra = (app.agora_br() + timedelta(days=dias_ate_a_obra)).strftime("%d/%m/%Y")
        dados = dict(dados_validos, cidade=cidade, data=obra)
        quando = app.agora_br() + timedelta(days=dias_para_executar)
        return app.criar_agendamento(quando, dados, [], False, obra)
    return _agendar


# --------------------------------------------------------------------------
# Política de atraso
# --------------------------------------------------------------------------
def test_vencido_com_obra_futura_e_executado(app, agendar):
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    executar, revisar = app.agendamentos_a_executar()
    assert [a["id"] for a in executar] == [ag_id]
    assert revisar == []


def test_vencido_com_obra_passada_vai_para_revisao(app, agendar):
    """Abrir chamado de obra já realizada só polui a fila da equipe.

    Por isso o corte é a data da obra, e não um prazo em horas: o valor do
    chamado expira junto com a obra.
    """
    ag_id = agendar(dias_para_executar=-5, dias_ate_a_obra=-2)
    executar, revisar = app.agendamentos_a_executar()
    assert [a["id"] for a in revisar] == [ag_id]
    assert executar == []


def test_agendamento_futuro_nao_e_tocado(app, agendar):
    ag_id = agendar(dias_para_executar=3, dias_ate_a_obra=4)
    executar, revisar = app.agendamentos_a_executar()
    assert ag_id not in [a["id"] for a in executar + revisar]


# --------------------------------------------------------------------------
# Ciclo do executor
# --------------------------------------------------------------------------
def test_ciclo_executa_revisa_e_deixa_o_futuro(app, agendar, robo):
    vencido = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    expirado = agendar(dias_para_executar=-5, dias_ate_a_obra=-2)
    futuro = agendar(dias_para_executar=3, dias_ate_a_obra=4)

    executados, revisados = app._ciclo_executor(config=None)

    assert (executados, revisados) == (1, 1)
    assert len(robo.chamadas) == 1
    assert app.obter_agendamento(vencido)["status"] == app.AG_EXECUTADO
    assert app.obter_agendamento(vencido)["chamado_pai"] == "PAI001"
    assert app.obter_agendamento(expirado)["status"] == app.AG_REVISAO
    assert "já passou" in app.obter_agendamento(expirado)["ultimo_erro"]
    assert app.obter_agendamento(futuro)["status"] == app.AG_PENDENTE


def test_ciclos_seguintes_nao_repetem_o_que_ja_saiu(app, agendar, robo):
    """Se repetisse, cada ciclo de 60s abriria o chamado de novo."""
    agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    app._ciclo_executor(config=None)
    app._ciclo_executor(config=None)
    app._ciclo_executor(config=None)
    assert len(robo.chamadas) == 1


def test_revisao_nao_executa_sozinha(app, agendar, robo):
    """Uma vez em revisão, só sai por decisão humana ("criar agora")."""
    agendar(dias_para_executar=-5, dias_ate_a_obra=-2)
    app._ciclo_executor(config=None)
    app._ciclo_executor(config=None)
    assert robo.chamadas == []


# --------------------------------------------------------------------------
# Proteção contra chamado duplicado
# --------------------------------------------------------------------------
def test_duas_threads_no_mesmo_agendamento_abrem_um_chamado_so(app, agendar, robo):
    """O cenário que a reivindicação atômica existe para impedir.

    A trava de automação apenas serializa: sem a reivindicação, a segunda
    thread esperaria a primeira terminar e abriria o chamado outra vez.
    """
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    ag = app.obter_agendamento(ag_id)
    robo.lentidao = 0.4          # segura a execução para as threads se sobreporem

    resultados = []
    threads = [threading.Thread(target=lambda: resultados.append(
        app.executar_agendamento(None, ag))) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(robo.chamadas) == 1, "o robô não pode ter sido chamado duas vezes"
    assert sum(1 for sucesso, _, _ in resultados if sucesso) == 1
    assert app.obter_agendamento(ag_id)["status"] == app.AG_EXECUTADO


def test_reivindicar_duas_vezes_so_da_certo_uma(app, agendar):
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    assert app.reivindicar_agendamento(ag_id) is True
    assert app.reivindicar_agendamento(ag_id) is False


# --------------------------------------------------------------------------
# Convivência com a automação manual
# --------------------------------------------------------------------------
def test_trava_ocupada_adia_em_vez_de_marcar_erro(app, agendar, robo):
    """Marcar erro aqui perderia o chamado: ninguém mais tentaria."""
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    app.adquirir_lock_automacao(quem="operador na tela")

    sucesso, _, _ = app.executar_agendamento(None, app.obter_agendamento(ag_id))

    assert sucesso is False
    assert robo.chamadas == []
    assert app.obter_agendamento(ag_id)["status"] == app.AG_PENDENTE, \
        "tem que voltar para pendente, não ficar preso em 'executando'"


def test_com_a_trava_livre_o_ciclo_seguinte_executa(app, agendar, robo):
    agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    app.adquirir_lock_automacao(quem="operador na tela")
    app._ciclo_executor(config=None)
    assert robo.chamadas == []

    app.liberar_lock_automacao()
    app._ciclo_executor(config=None)
    assert len(robo.chamadas) == 1


# --------------------------------------------------------------------------
# Recuperação e validação
# --------------------------------------------------------------------------
def test_execucao_interrompida_e_destravada_na_subida(app, agendar, robo):
    """Processo morto no meio deixa o registro presoem 'executando'."""
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    app.reivindicar_agendamento(ag_id)
    assert app.obter_agendamento(ag_id)["status"] == app.AG_EXECUTANDO

    assert app.destravar_execucoes_interrompidas() == 1
    assert app.obter_agendamento(ag_id)["status"] == app.AG_PENDENTE

    app._ciclo_executor(config=None)
    assert app.obter_agendamento(ag_id)["status"] == app.AG_EXECUTADO


def test_valida_de_novo_na_hora_de_executar(app, agendar, robo):
    """Entre agendar e executar, a cidade pode ter sido removida do cidades.json
    pela aba Configurações. Sem revalidar, o chamado iria para a fila errada.
    """
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3, cidade="Cidade Que Nao Existe")

    sucesso, _, _ = app.executar_agendamento(None, app.obter_agendamento(ag_id))

    assert sucesso is False
    assert robo.chamadas == []
    assert app.obter_agendamento(ag_id)["status"] == app.AG_ERRO
    assert "Valida" in app.obter_agendamento(ag_id)["ultimo_erro"]


# --------------------------------------------------------------------------
# A thread
# --------------------------------------------------------------------------
def test_thread_sobe_uma_vez_so_e_e_daemon(app):
    """Duas threads dobrariam as execuções; daemon evita segurar o processo."""
    vivas = lambda: [t for t in threading.enumerate()
                     if t.name == app.EXECUTOR_NOME_THREAD and t.is_alive()]
    subir = app.iniciar_executor_agendamentos.__wrapped__

    primeira = subir(None)
    assert len(vivas()) == 1
    assert primeira.daemon

    assert subir(None) is None, "a segunda chamada não pode subir outra thread"
    assert len(vivas()) == 1
