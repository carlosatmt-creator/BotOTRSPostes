"""Saúde do sistema: disco, sinal de vida do executor e alerta.

Dois pontos cegos que estes testes cobrem, ambos com histórico:

- o disco encheu uma vez e derrubou **outros serviços do host**;
- se o executor morre, nenhum agendamento dispara e ninguém fica sabendo —
  a tela segue aceitando pedidos e eles simplesmente não saem.
"""
from datetime import timedelta

import pytest


@pytest.fixture
def saude_mod(core):
    from core import saude
    return saude


@pytest.fixture
def disco_em(saude_mod, monkeypatch):
    """Finge um disco em N% de uso."""
    def _ajustar(percentual):
        total = 100 * 1024**3
        usado = int(total * percentual / 100)
        monkeypatch.setattr(saude_mod.shutil, "disk_usage",
                            lambda _c: (total, usado, total - usado))
    return _ajustar


class Enviados(list):
    def __call__(self, numero, texto):
        self.append((numero, texto))


@pytest.fixture
def enviados(saude_mod, monkeypatch, core):
    """Captura o que seria mandado por WhatsApp, com destino já configurado."""
    monkeypatch.setattr(saude_mod, "destino_de_alertas", lambda: "5534999999999")
    return Enviados()


# --------------------------------------------------------------------------
# Sinal de vida do executor
# --------------------------------------------------------------------------
def test_sem_sinal_o_sistema_esta_doente(core):
    """Executor morto é o pior desfecho: silencioso e total."""
    diag = core.diagnostico()
    assert diag["ok"] is False
    assert any("nunca deu sinal" in p for p in diag["problemas"])
    assert diag["executor"]["ultimo_sinal"] is None


def test_sinal_recente_deixa_o_sistema_saudavel(core):
    core.registrar_heartbeat()
    diag = core.diagnostico()
    assert diag["ok"] is True, diag["problemas"]
    assert diag["executor"]["ha_segundos"] < 5


def test_sinal_velho_e_problema(core, saude_mod, monkeypatch):
    core.registrar_heartbeat()
    futuro = core.agora_br() + timedelta(seconds=saude_mod.HEARTBEAT_MAX_S + 60)
    monkeypatch.setattr(saude_mod, "agora_br", lambda: futuro)

    diag = core.diagnostico()
    assert diag["ok"] is False
    assert any("sem dar sinal" in p for p in diag["problemas"])


def test_execucao_longa_nao_gera_alarme_falso(core, saude_mod, monkeypatch):
    """Uma execução real segura o laço por 2-4 min sem passar pelo carimbo.

    Se o limite fosse apertado, todo chamado criado dispararia "executor
    morto" — e alerta que grita à toa é alerta que se aprende a ignorar.
    """
    core.registrar_heartbeat()
    depois = core.agora_br() + timedelta(minutes=4)
    monkeypatch.setattr(saude_mod, "agora_br", lambda: depois)
    assert core.diagnostico()["ok"] is True


def test_heartbeat_ilegivel_conta_como_sem_sinal(core, saude_mod):
    with open(saude_mod.HEARTBEAT_FILE, "w", encoding="utf-8") as f:
        f.write("nao é json")
    assert core.ultimo_heartbeat() is None
    assert core.diagnostico()["ok"] is False


def test_gravar_heartbeat_nunca_levanta(core, saude_mod, monkeypatch):
    """O trabalho do executor é abrir chamado, não se reportar."""
    monkeypatch.setattr(saude_mod, "HEARTBEAT_FILE", "/caminho/que/nao/existe/hb.json")
    core.registrar_heartbeat()   # não pode explodir


# --------------------------------------------------------------------------
# Disco
# --------------------------------------------------------------------------
def test_disco_folgado_nao_e_problema(core, disco_em):
    core.registrar_heartbeat()
    disco_em(50)
    diag = core.diagnostico()
    assert diag["ok"] is True
    assert diag["disco"]["percentual"] == 50


def test_disco_acima_do_limiar_e_problema(core, disco_em, saude_mod):
    core.registrar_heartbeat()
    disco_em(saude_mod.LIMIAR_DISCO_ALERTA + 3)
    diag = core.diagnostico()
    assert diag["ok"] is False
    assert any("Disco em" in p for p in diag["problemas"])


def test_alerta_sai_quando_o_disco_enche(core, disco_em, saude_mod, enviados):
    disco_em(95)
    msg = core.alertar_se_preciso(config=None, enviar=enviados)
    assert msg is not None
    assert len(enviados) == 1
    assert "95%" in enviados[0][1]


def test_alerta_respeita_o_cooldown(core, disco_em, enviados):
    """Um disco cheio geraria uma mensagem a cada 15s sem isto."""
    disco_em(95)
    core.alertar_se_preciso(config=None, enviar=enviados)
    for _ in range(5):
        core.alertar_se_preciso(config=None, enviar=enviados)
    assert len(enviados) == 1


def test_alerta_volta_a_sair_depois_do_cooldown(core, disco_em, saude_mod,
                                                enviados, monkeypatch):
    disco_em(95)
    core.alertar_se_preciso(config=None, enviar=enviados)

    futuro = core.agora_br() + timedelta(hours=saude_mod.ALERTA_COOLDOWN_H + 1)
    monkeypatch.setattr(saude_mod, "agora_br", lambda: futuro)
    core.alertar_se_preciso(config=None, enviar=enviados)
    assert len(enviados) == 2


def test_disco_normalizado_zera_o_cooldown(core, disco_em, enviados):
    """Depois de normalizar, a próxima subida avisa na hora — não em 6h."""
    disco_em(95)
    core.alertar_se_preciso(config=None, enviar=enviados)

    disco_em(50)
    assert core.alertar_se_preciso(config=None, enviar=enviados) is None

    disco_em(95)
    core.alertar_se_preciso(config=None, enviar=enviados)
    assert len(enviados) == 2, "sem esquecer o cooldown, a nova subida ficaria muda"


def test_disco_normal_nao_alerta(core, disco_em, enviados):
    disco_em(60)
    assert core.alertar_se_preciso(config=None, enviar=enviados) is None
    assert enviados == []


def test_falha_no_envio_nao_derruba_o_executor(core, disco_em, saude_mod):
    """Best-effort, como todo o resto do WhatsApp neste projeto."""
    disco_em(95)

    def explodir(*_a, **_k):
        raise RuntimeError("Evolution fora do ar")

    assert core.alertar_se_preciso(config=None, enviar=explodir) is None


def test_sem_destino_configurado_nao_explode(core, disco_em, saude_mod, monkeypatch):
    monkeypatch.setattr(saude_mod, "destino_de_alertas", lambda: "")
    disco_em(95)
    assert core.alertar_se_preciso(config=None, enviar=lambda *a: None) is None


def test_destino_vem_da_copia_fixa(core, saude_mod):
    """Reaproveita o número de quem administra o bot, já configurado e testado.

    `normalizar_numero_whatsapp` só tira os não-dígitos — não acrescenta o
    código do país. O 55 tem que vir de quem cadastrou, como no resto do
    sistema.
    """
    core.salvar_notificacoes({
        "enviar_supervisor": False, "supervisores": {},
        "por_regional": {}, "por_cidade": {},
        "copia_fixa": {"ativo": True, "nome": "Carlos", "numero": "55 (34) 99916-2531"},
    })
    assert core.destino_de_alertas() == "5534999162531"


# --------------------------------------------------------------------------
# Fila travada
# --------------------------------------------------------------------------
def test_agendamento_muito_atrasado_e_problema(core, agendar, saude_mod):
    """Pega o executor vivo mas emperrado, que o heartbeat sozinho não vê."""
    core.registrar_heartbeat()
    agendar(dias_para_executar=-1, dias_ate_a_obra=5)

    diag = core.diagnostico()
    assert diag["ok"] is False
    assert any("vencido há" in p for p in diag["problemas"])
    assert diag["fila"]["maior_atraso_min"] > saude_mod.ATRASO_MAX_MIN


def test_atraso_pequeno_nao_alarma(core, agendar, saude_mod):
    """Durante uma execução os outros itens esperam de propósito."""
    core.registrar_heartbeat()
    from datetime import timedelta as _td
    dados = {"empresa": "OnNet", "assunto": "Troca de postes 20/08/2026 - Patos de Minas",
             "texto": "", "localizacao": "x", "cidade": "Patos de Minas",
             "regiao": "Alto Paranaíba", "data": "20/08/2026", "qtd_postes": "1",
             "horario": "08:00"}
    core.criar_agendamento(core.agora_br() - _td(minutes=2), dados, [], False, "20/08/2026")
    assert core.diagnostico()["ok"] is True


# --------------------------------------------------------------------------
# A rota
# --------------------------------------------------------------------------
def test_rota_saude_responde_503_quando_doente(core, monkeypatch):
    """É o ponto da mudança: um monitor externo alarma pelo código HTTP.

    Antes a rota devolvia sempre 200, o que só provava que o processo da API
    estava de pé — justamente o que nunca deu problema.
    """
    fastapi_testclient = pytest.importorskip("fastapi.testclient")
    monkeypatch.setenv("OTRS_API_TOKEN", "token-de-teste")
    import api
    c = fastapi_testclient.TestClient(api.app)

    r = c.get("/saude")           # sem heartbeat: doente
    assert r.status_code == 503
    assert r.json()["ok"] is False

    core.registrar_heartbeat()
    r = c.get("/saude")
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert "disco" in r.json()
