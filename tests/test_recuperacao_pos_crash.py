# -*- coding: utf-8 -*-
"""O que acontece quando o executor MORRE no meio de uma criação.

Era o buraco do guarda de duplicata da v1.55.0. Ele liga quando
`tentativas > 0` — mas `reivindicar_agendamento()` não conta tentativa, quem
conta é `_finalizar_agendamento()`. Um executor morto entre clicar em Enviar
e finalizar (OOM, queda de energia, SIGKILL num restart) deixava o registro
em 'executando' com `tentativas = 0`; `destravar_execucoes_interrompidas()` o
devolvia a 'pendente' assim mesmo, e a rodada seguinte via "primeira vez",
pulava o guarda e abria o SEGUNDO chamado. Exatamente o cenário que o guarda
existia para cobrir, pelo único caminho em que ele não rodava.
"""
import os
from datetime import timedelta


def _agendado(core, dados_validos, enviar_whats=False, arquivos=()):
    obra = (core.agora_br() + timedelta(days=3)).strftime("%d/%m/%Y")
    quando = core.agora_br() - timedelta(minutes=1)
    return core.criar_agendamento(quando, dict(dados_validos, data=obra),
                                  list(arquivos), enviar_whats, obra)


def test_destravar_conta_a_tentativa_interrompida(core, dados_validos):
    """O processo morreu no meio: isso FOI uma tentativa, e tem de contar."""
    ag_id = _agendado(core, dados_validos)
    assert core.reivindicar_agendamento(ag_id), "não reivindicou"
    assert core.obter_agendamento(ag_id)["tentativas"] == 0

    core.destravar_execucoes_interrompidas()

    ag = core.obter_agendamento(ag_id)
    assert ag["status"] == core.AG_PENDENTE
    assert ag["tentativas"] == 1, (
        "a tentativa interrompida não foi contada: a próxima rodada vai achar "
        "que é a primeira e pular o guarda de duplicata")


def test_a_rodada_depois_do_crash_liga_o_guarda(core, robo, dados_validos):
    """A prova de ponta a ponta: crash -> destravar -> guarda LIGADO."""
    ag_id = _agendado(core, dados_validos)
    core.reivindicar_agendamento(ag_id)
    core.destravar_execucoes_interrompidas()

    core.executar_agendamento(None, core.obter_agendamento(ag_id))

    assert robo.conferiu_duplicata is True, (
        "depois de um crash o guarda não ligou — o chamado que talvez já "
        "exista no OTRS seria aberto de novo")


def test_devolver_por_trava_ocupada_NAO_conta_tentativa(core, dados_validos):
    """O contrário também importa: trava ocupada não é tentativa.

    Ali o navegador nem abriu. Contar faria o guarda pagar 1,2s de busca à toa
    — e, pior, inflaria o contador que mede falha de verdade.
    """
    ag_id = _agendado(core, dados_validos)
    core.reivindicar_agendamento(ag_id)

    core.devolver_agendamento_para_pendente(ag_id)

    assert core.obter_agendamento(ag_id)["tentativas"] == 0


# ---------------------------------------------------------------------------
# Finalizar ANTES do WhatsApp — mas os anexos só DEPOIS
# ---------------------------------------------------------------------------
def test_finaliza_antes_do_whatsapp_e_os_anexos_ainda_existem(
        core, robo, executor_mod, monkeypatch, dados_validos, tmp_path):
    """Duas exigências, e a segunda é a que o plano de auditoria errava.

    1. O agendamento já está EXECUTADO quando o WhatsApp começa. O envio pode
       levar mais de 20s com PDF em base64; se o processo morresse ali, o
       registro ficava em 'executando', voltava a 'pendente' e rodava de novo
       — o guarda pegaria, mas como AG_ERRO, com 503 e alerta por um chamado
       que deu certo.
    2. Os ANEXOS ainda existem nesse momento. A auditoria mandava removê-los
       junto com a finalização; isso quebraria o envio da foto, que é
       justamente o que o WhatsApp faz com eles.
    """
    foto = tmp_path / "foto.jpg"
    foto.write_bytes(b"\xff\xd8\xff fake jpeg")
    ag_id = _agendado(core, dados_validos, enviar_whats=True, arquivos=[str(foto)])

    visto = {}

    def whatsapp_espiao(config, dados, chamado_filho, arquivos, **kw):
        visto["status"] = core.obter_agendamento(ag_id)["status"]
        visto["anexos_existem"] = bool(arquivos) and all(os.path.exists(a) for a in arquivos)

    monkeypatch.setattr(executor_mod, "notificar_supervisor_whatsapp", whatsapp_espiao)

    core.executar_agendamento(None, core.obter_agendamento(ag_id))

    assert visto, "o WhatsApp nem foi chamado"
    assert visto["status"] == core.AG_EXECUTADO, (
        "o WhatsApp rodou com o agendamento ainda '%s': um crash ali "
        "reexecutaria um chamado que já existe" % visto["status"])
    assert visto["anexos_existem"], (
        "os anexos sumiram antes do WhatsApp — a foto não chegaria ao supervisor")
