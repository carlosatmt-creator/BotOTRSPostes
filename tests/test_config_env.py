# -*- coding: utf-8 -*-
"""O `.env` grava o que se pediu, aguenta gravação simultânea e chega ao executor."""
import os
import threading

import pytest


@pytest.fixture
def ambiente(monkeypatch):
    """`load()` e `save()` escrevem no `os.environ`; sem isto, a senha de um
    teste vazaria para os outros."""
    monkeypatch.setattr(os, "environ", dict(os.environ))


# Medido com o python-dotenv 1.2.2: gravados crus, os dois primeiros voltavam
# trocados (`x #y` -> `x`, `${HOME}` expandido). Os outros cobrem cada formato.
VALORES = ["x #y", "a${HOME}b", "p#q", "q'uo\"te", " borda ", "'aspas",
           '"duplas', "barra\\invertida", "a' #b", "$PATH-z", "pbkdf2$600000$sal$hash"]


@pytest.mark.parametrize("valor", VALORES)
def test_o_valor_volta_igual_do_env(core, ambiente, valor):
    gravador = core.ConfigManager()
    gravador.set("SENHA", valor)
    gravador.save()
    os.environ.pop("SENHA", None)

    assert core.ConfigManager().get("SENHA") == valor


def test_cifrao_vai_entre_aspas_simples(core, ambiente, tmp_path):
    """O `docker compose` também lê este arquivo e interpola `$` em valor cru
    ou entre aspas duplas; aspas simples são literais para ele."""
    config = core.ConfigManager()
    config.set("SENHA", "a${HOME}b")
    config.save()

    linhas = (tmp_path / ".env").read_text(encoding="utf-8").splitlines()
    assert "SENHA='a${HOME}b'" in linhas


def test_gravacoes_simultaneas_nao_corrompem_o_env(core, ambiente, tmp_path):
    """As rotas síncronas da API rodam num pool de threads. Com o temporário
    `.tmp<pid>`, igual para todas, uma gravação publicava a outra pela metade
    — ou estourava ao achar o temporário já movido."""
    erros = []
    # Montados ANTES das threads: o `__init__` lê o `.env`, e no Windows ler
    # enquanto outra thread faz `os.replace` dá PermissionError — semântica do
    # sistema de arquivos daqui, não do código (produção é Linux). O que este
    # teste mede é a concorrência entre GRAVAÇÕES.
    gerentes = [core.ConfigManager() for _ in range(6)]

    def gravar(n):
        try:
            for i in range(15):
                gerentes[n].set("WHATSAPP_DESTINO", f"{n}-{i}")
                gerentes[n].save()
        except Exception as e:      # noqa: BLE001 - o teste quer ver qualquer uma
            erros.append(repr(e))

    threads = [threading.Thread(target=gravar, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert erros == []
    texto = (tmp_path / ".env").read_text(encoding="utf-8")
    assert texto.count("WHATSAPP_DESTINO=") == 1
    assert "USUARIO=" in texto and "URL_SISTEMA=" in texto


def test_o_executor_usa_a_senha_trocada_sem_reiniciar(core, ambiente, executor_mod,
                                                       agendar, robo, monkeypatch):
    """O executor é o único que roda o robô e montava o `ConfigManager` só no
    arranque: a senha trocada pela aba Configurações (gravada pela API, outro
    container) não chegava até alguém reiniciar o `otrs_executor`."""
    vista = []

    class RoboQueOlhaASenha(robo):
        def __init__(self, config, status_callback=None):
            vista.append(config.get("SENHA"))
            super().__init__(config, status_callback)

    monkeypatch.setattr(executor_mod, "OTRSRobot", RoboQueOlhaASenha)
    do_executor = core.ConfigManager()        # o do arranque

    pela_api = core.ConfigManager()           # outro processo grava
    pela_api.set("SENHA", "senha-nova")
    pela_api.save()
    os.environ.pop("SENHA", None)             # o executor não divide o environ da API

    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    core.executar_agendamento(do_executor, core.obter_agendamento(ag_id))

    assert vista == ["senha-nova"]
