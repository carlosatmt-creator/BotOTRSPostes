# -*- coding: utf-8 -*-
"""`limpar_logs_antigos()` só pode apagar o que é DESCARTÁVEL pelo nome.

Até 16/10/2026 ela apagava qualquer arquivo de `logs/` com mais de 30 dias —
e o `historico.db` mora lá. Em produção ele escapava por ser escrito o tempo
todo. O servidor de ROLLBACK, porém, está parado desde o corte de 11/10: o
primeiro processo a subir lá depois de 10/11 rodaria `configurar_logging()`,
apagaria o banco, e `_conexao_historico()` criaria um vazio no lugar — sem
erro nenhum. Perda silenciosa justamente do dado que existe para o dia ruim.
"""
import os
import time

import pytest

import core.config as config_mod

SESSENTA_DIAS = 60 * 24 * 3600


def _criar(pasta, nome, idade_s):
    caminho = os.path.join(pasta, nome)
    with open(caminho, "w") as fh:
        fh.write("x")
    quando = time.time() - idade_s
    os.utime(caminho, (quando, quando))
    return caminho


@pytest.fixture
def pasta_logs(tmp_path, monkeypatch):
    # Patch no módulo que USA o nome (convenção do projeto): a função lê
    # `LOG_DIR` do próprio `core.config`.
    monkeypatch.setattr(config_mod, "LOG_DIR", str(tmp_path))
    return str(tmp_path)


@pytest.mark.parametrize("nome", [
    "historico.db",
    "ultimo-backup.json",
    ".executor_heartbeat.json",
    ".alerta_disco.json",
    ".automacao_em_andamento.json",
    ".pedido_status.json",
    "qualquer-coisa-nova-que-alguem-ponha-aqui.json",
])
def test_estado_do_sistema_nunca_e_apagado_mesmo_velho(pasta_logs, nome):
    """O banco e os marcadores sobrevivem a qualquer idade.

    O último caso é o que justifica lista de PERMISSÃO em vez de exclusão: o
    próximo arquivo que alguém puser em `logs/` não pode morrer por não estar
    numa lista que ninguém lembrou de atualizar.
    """
    caminho = _criar(pasta_logs, nome, SESSENTA_DIAS)

    config_mod.limpar_logs_antigos(dias=30)

    assert os.path.exists(caminho), "%s foi apagado — é estado do sistema" % nome


@pytest.mark.parametrize("nome", [
    "bot_20250101_000000.log",
    "bot_20250101_000000.log.1",
    "historico.db.bak-v1.53.1-20261011-135549",
])
def test_o_descartavel_velho_sai(pasta_logs, nome):
    """Log e cópia de deploy com mais de 30 dias vão embora.

    O `.bak` já saía pela regra antiga — por acidente. Continua saindo, agora
    de propósito: sem isto as cópias do deploy acumulariam para sempre.
    """
    caminho = _criar(pasta_logs, nome, SESSENTA_DIAS)

    config_mod.limpar_logs_antigos(dias=30)

    assert not os.path.exists(caminho), "%s devia ter saído" % nome


def test_o_descartavel_recente_fica(pasta_logs):
    """Idade continua sendo critério: só o velho sai."""
    caminho = _criar(pasta_logs, "bot_20261016_000000.log", 3600)

    config_mod.limpar_logs_antigos(dias=30)

    assert os.path.exists(caminho)


def test_um_arquivo_que_falha_nao_impede_os_outros(pasta_logs, monkeypatch):
    """Antes, um `try` em volta do laço inteiro abandonava a limpeza no
    primeiro arquivo que desse erro — permissão, ou sumiu no meio."""
    primeiro = _criar(pasta_logs, "bot_a.log", SESSENTA_DIAS)
    segundo = _criar(pasta_logs, "bot_b.log", SESSENTA_DIAS)
    remover_de_verdade = os.remove

    def remover(caminho):
        if caminho == primeiro:
            raise PermissionError("em uso")
        remover_de_verdade(caminho)

    monkeypatch.setattr(config_mod.os, "remove", remover)

    config_mod.limpar_logs_antigos(dias=30)

    assert not os.path.exists(segundo), "a falha no primeiro abandonou o resto"
