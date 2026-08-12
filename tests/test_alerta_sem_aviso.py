"""Chamado criado e NINGUÉM avisado (v1.46.0).

O caso que motivou: em 11/08/2026 o chamado de Nova Ponte foi criado com
sucesso, o operador marcou "avisar o supervisor", e o WhatsApp falhou para os
DOIS destinatários. A execução não falhou — então o alarme de `AG_ERRO` não
dispara — e a informação ficou só no log. O supervisor não soube da obra, e a
descoberta veio por acaso, dias depois.

Os dados já estavam em `notificacoes_enviadas` desde a v1.26.0. Faltava alguém
olhar.
"""
from datetime import timedelta

import pytest


@pytest.fixture
def registrar(core):
    """Grava tentativas de notificação de um chamado."""
    def _registrar(chamado, resultados, cidade="Nova Ponte", regiao="Alto Paranaíba"):
        for i, (rotulo, sucesso) in enumerate(resultados):
            core.registrar_notificacao(
                chamado, cidade, regiao, rotulo, f"55349900000{i}",
                sucesso=sucesso, erro=None if sucesso else "ReadTimeout: porta 4100",
            )
    return _registrar


def _janela(core):
    return core.agora_br() - timedelta(hours=core.WHATS_SEM_AVISO_JANELA_H)


# --------------------------------------------------------------------------
# O recorte: NINGUÉM avisado, não "alguma falha"
# --------------------------------------------------------------------------
def test_todos_falharam_vira_alarme(core, registrar):
    registrar("2026081162000489", [("Supervisor Rafael", False), ("Carlos", False)])
    sem_aviso = core.chamados_sem_aviso(_janela(core))

    assert len(sem_aviso) == 1
    assert sem_aviso[0]["chamado"] == "2026081162000489"
    assert sem_aviso[0]["destinatarios"] == 2
    assert "ReadTimeout" in sem_aviso[0]["erro"]


def test_um_sucesso_ja_tira_do_alarme(core, registrar):
    """Se ALGUÉM recebeu, a obra foi comunicada.

    Alarmar aqui seria ruído: a tela do Histórico já mostra a falha por
    destinatário, e o registro existe justamente para isso. O alarme é para
    quando a informação não chegou a ninguém.
    """
    registrar("2026081162000489", [("Supervisor Rafael", False), ("Carlos", True)])
    assert core.chamados_sem_aviso(_janela(core)) == []


def test_todos_receberam_nao_alarma(core, registrar):
    registrar("2026081162000489", [("Supervisor Rafael", True), ("Carlos", True)])
    assert core.chamados_sem_aviso(_janela(core)) == []


def test_chamado_sem_tentativa_nenhuma_nao_alarma(core):
    """Quem não pediu WhatsApp não pode acender alarme de WhatsApp."""
    core.salvar_chamado_historico("Troca de postes", "2026081162000471", None)
    assert core.chamados_sem_aviso(_janela(core)) == []


# --------------------------------------------------------------------------
# A janela: o alarme tem que se apagar sozinho
# --------------------------------------------------------------------------
def test_falha_antiga_sai_da_janela(core, registrar, monkeypatch):
    registrar("2026070162000001", [("Supervisor Rafael", False)])
    assert len(core.chamados_sem_aviso(_janela(core))) == 1

    # Uma semana depois, a mesma falha não pesa mais: um 503 preso por causa
    # de um envio do mês passado é como um monitor deixa de ser lido.
    futuro = core.agora_br() + timedelta(days=7)
    assert core.chamados_sem_aviso(futuro - timedelta(hours=24)) == []


def test_carimbo_ilegivel_nao_vira_alarme(core, registrar):
    """Registro corrompido não pode acender um 503 que ninguém apaga."""
    registrar("2026081162000489", [("Supervisor Rafael", False)])
    import sqlite3
    from core import banco
    with sqlite3.connect(banco.HISTORICO_DB_PATH) as conn:
        conn.execute("UPDATE notificacoes_enviadas SET enviado_em = 'nao e data'")
    assert core.chamados_sem_aviso(_janela(core)) == []


# --------------------------------------------------------------------------
# Entra no diagnóstico e no alerta
# --------------------------------------------------------------------------
def test_entra_nos_problemas_do_diagnostico(core, registrar):
    antes = core.diagnostico()
    assert not any("supervisor" in p for p in antes["problemas"])

    registrar("2026081162000489", [("Supervisor Rafael", False), ("Carlos", False)])
    depois = core.diagnostico()

    assert depois["ok"] is False, "sem isto o /saude não devolve 503 e o Kuma não alarma"
    assert any("não avisaram nenhum supervisor" in p.lower() or
               "NÃO avisaram nenhum supervisor" in p for p in depois["problemas"])
    assert depois["chamados_sem_aviso"]["quantidade"] == 1
    assert depois["chamados_sem_aviso"]["chamados"] == ["2026081162000489"]


def test_alerta_e_enviado_uma_vez_so(core, registrar, monkeypatch):
    """Cooldown por motivo: o aviso que chega demais é tão inútil quanto o que não chega."""
    monkeypatch.setattr(core, "destino_de_alertas", lambda: "5534999999999")
    from core import saude
    monkeypatch.setattr(saude, "destino_de_alertas", lambda: "5534999999999")

    registrar("2026081162000489", [("Supervisor Rafael", False), ("Carlos", False)])
    enviados = []
    enviar = lambda numero, texto: enviados.append((numero, texto))

    assert saude.alertar_chamados_sem_aviso(config=None, enviar=enviar) is not None
    assert len(enviados) == 1
    assert "supervisor NÃO foi avisado" in enviados[0][1]
    assert "2026081162000489" in enviados[0][1]
    # O chamado ESTÁ aberto — a mensagem não pode sugerir que faltou o chamado.
    assert "ESTÁ aberto no OTRS" in enviados[0][1]

    saude.alertar_chamados_sem_aviso(config=None, enviar=enviar)
    assert len(enviados) == 1, "o cooldown tinha que segurar o segundo"


def test_alerta_de_execucao_e_de_aviso_tem_cooldowns_separados(core, registrar, monkeypatch):
    """Um motivo não pode calar o outro — foi o bug de spam da v1.39.0 ao contrário."""
    from core import saude
    monkeypatch.setattr(saude, "destino_de_alertas", lambda: "5534999999999")

    registrar("2026081162000489", [("Supervisor Rafael", False)])
    enviados = []
    saude.alertar_chamados_sem_aviso(config=None,
                                     enviar=lambda n, t: enviados.append(t))
    assert len(enviados) == 1

    # O de execução usa a chave "execucao": não pode ter sido afetado.
    estado = saude._estado_do_alerta()
    assert "sem_aviso" in estado
    assert "execucao" not in estado
