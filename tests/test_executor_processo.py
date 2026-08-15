"""Executor rodando como processo próprio (`executor_main.py`).

O que importa aqui é o que difere do executor-thread: laço em primeiro plano,
encerramento com ordem pelo Event, e a recuperação de execuções interrompidas
acontecendo na subida.
"""
import threading
import time

import pytest


@pytest.fixture
def executor_mod_isolado(core):
    from core import executor
    return executor


def test_rodar_executor_destrava_interrompidos_na_subida(core, executor_mod, agendar, robo):
    """Processo anterior morto deixa registro preso em 'executando'.

    Como só existe um executor, se há algo nesse estado na subida é porque o
    processo morreu no meio — não há execução real em curso.
    """
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    core.reivindicar_agendamento(ag_id)
    assert core.obter_agendamento(ag_id)["status"] == core.AG_EXECUTANDO

    parar = threading.Event()
    parar.set()                       # encerra logo após o primeiro ciclo
    core.rodar_executor(None, parar=parar)

    assert core.obter_agendamento(ag_id)["status"] == core.AG_PENDENTE, \
        "a subida tem que destravar o que ficou preso"


def test_laco_encerra_quando_o_event_e_acionado(core, executor_mod, agendar, robo):
    """SIGTERM no restart do container aciona o Event; o laço tem que sair.

    Sem isso o processo só morreria no SIGKILL, no meio de uma execução.
    """
    agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    parar = threading.Event()

    t = threading.Thread(target=core.rodar_executor, args=(None,), kwargs={"parar": parar})
    t.start()
    time.sleep(0.5)                   # deixa o primeiro ciclo acontecer
    parar.set()
    t.join(timeout=5)

    assert not t.is_alive(), "o laço não encerrou depois do sinal"
    assert len(robo.chamadas) == 1, "o ciclo que já estava rodando deve concluir"


def test_erro_no_ciclo_nao_derruba_o_laco(core, executor_mod, monkeypatch):
    """Se o laço morresse, os agendamentos parariam de disparar em silêncio."""
    chamadas = {"n": 0}

    def ciclo_que_explode(config):
        chamadas["n"] += 1
        raise RuntimeError("falha simulada no ciclo")

    monkeypatch.setattr(executor_mod, "_ciclo_executor", ciclo_que_explode)
    monkeypatch.setattr(executor_mod, "EXECUTOR_INTERVALO_S", 0.05)

    parar = threading.Event()
    t = threading.Thread(target=core.rodar_executor, args=(None,), kwargs={"parar": parar})
    t.start()
    time.sleep(0.4)
    parar.set()
    t.join(timeout=5)

    assert not t.is_alive()
    assert chamadas["n"] > 1, "o laço tem que continuar depois do erro"


def test_ponto_de_entrada_nao_importa_interface():
    """`executor_main` existe justamente para rodar sem interface nenhuma.

    Ele sobe com o container e não pode depender de servidor web de espécie
    alguma: se um import desses aparecer aqui, o executor volta a herdar as
    falhas da camada que só serve tela.
    """
    import ast
    import os

    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    arvore = ast.parse(open(os.path.join(raiz, "executor_main.py"), encoding="utf-8").read())
    importados = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            importados.update(a.name.split(".")[0] for a in no.names)
        elif isinstance(no, ast.ImportFrom) and no.module:
            importados.add(no.module.split(".")[0])

    assert not importados & {"streamlit", "fastapi", "uvicorn", "httpx"}
    assert "core" in importados


# --------------------------------------------------------------------------
# As cadeias de dependência que os containers instalam
# --------------------------------------------------------------------------
# Espelha localmente o job `dependencias-de-producao` do CI. Aquele job é o
# certo (instala num ambiente LIMPO, que é o único jeito de pegar dependência
# transitiva que sumiu), mas só roda depois do push, no GitHub. Isto aqui
# reprova antes, na mesma rodada de `pytest` que a pessoa já ia rodar.
#
# O incidente que originou a regra: ao encolher a cadeia (v1.32.0), o Streamlit
# saiu e levou junto sete pacotes que ninguém importava — e um deles, o
# `python-multipart`, era necessário ao `POST /anexos`. O contrário também já
# custou caro: a cadeia dos três serviços carregava pandas/numpy/pyarrow
# baixados a cada arranque de container sem nunca serem usados.
_PACOTES_DE_INTERFACE = {"streamlit", "pandas", "numpy", "altair", "pyarrow"}


def _pacotes_do_requisito(nome, vistos=None):
    """Lê um requirements.txt seguindo os `-r` que ele inclui."""
    import os
    import re

    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    vistos = vistos if vistos is not None else set()
    if nome in vistos:
        return set()
    vistos.add(nome)

    pacotes = set()
    with open(os.path.join(raiz, nome), encoding="utf-8") as fh:
        for linha in fh:
            linha = linha.split("#")[0].strip()
            if not linha:
                continue
            if linha.startswith("-r "):
                pacotes |= _pacotes_do_requisito(linha[3:].strip(), vistos)
                continue
            # "uvicorn[standard]>=0.30,<1.0" -> "uvicorn"
            pacotes.add(re.split(r"[\[<>=!;\s]", linha, maxsplit=1)[0].lower())
    return pacotes


@pytest.mark.parametrize("requisitos", ["requirements-core.txt", "requirements-api.txt",
                                        "requirements-web.txt"])
def test_cadeia_de_producao_nao_traz_pacote_de_interface(requisitos):
    """Nenhum dos três containers pode ganhar peso de camada de tela."""
    intrusos = _pacotes_do_requisito(requisitos) & _PACOTES_DE_INTERFACE
    assert not intrusos, f"{requisitos} voltou a arrastar interface: {sorted(intrusos)}"


def test_a_api_continua_declarando_o_python_multipart():
    """A dependência que sumiu de carona e derrubou a API na v1.32.0.

    `POST /anexos` é multipart; sem este pacote o FastAPI falha na VALIDAÇÃO DA
    ROTA, no import — a API entra em loop de reinício e nada do painel funciona.
    Declarada por nome porque foi assim que ela desapareceu: vinha junto de um
    pacote maior que saiu.
    """
    assert "python-multipart" in _pacotes_do_requisito("requirements-api.txt")


def test_a_suite_nao_entra_em_container_nenhum():
    """`pytest` e afins moram só no `requirements-dev.txt`.

    Container que instalasse a cadeia de teste baixaria ferramenta inútil a
    cada arranque — e, pior, esconderia a falta de uma dependência de runtime
    que só o dev tem.
    """
    de_dev = _pacotes_do_requisito("requirements-dev.txt")
    assert {"pytest", "pyflakes"} <= de_dev
    for requisitos in ("requirements-core.txt", "requirements-api.txt", "requirements-web.txt"):
        assert "pytest" not in _pacotes_do_requisito(requisitos), \
            f"{requisitos} não pode instalar a suíte de testes em produção"


def test_logging_com_console_manda_para_stdout(tmp_path, monkeypatch, capsys):
    """`docker logs` de um container precisa mostrar o que o processo faz.

    Sem o handler de stdout, `docker logs otrs_executor` mostrava só a saída do
    pip — o processo rodava às cegas para quem opera.
    """
    import logging

    from core import arquivos, config

    # `configurar_logging()` não só escreve o log: antes disso ele CHAMA
    # `limpar_logs_antigos()` (apaga em LOG_DIR o que tem mais de 30 dias) e
    # `limpar_uploads_antigos()` (apaga em TEMP_UPLOADS_DIR o que tem mais de
    # 24h). Os dois diretórios precisam estar isolados aqui — este teste não
    # pede a fixture `core`, e sem isto ele apagaria arquivo de verdade em
    # `logs/` e `temp_uploads/` da máquina de quem roda a suíte.
    monkeypatch.setattr(config, "LOG_DIR", str(tmp_path))
    monkeypatch.setattr(arquivos, "TEMP_UPLOADS_DIR", str(tmp_path / "uploads"))
    raiz = logging.getLogger()
    handlers_originais = raiz.handlers[:]
    raiz.handlers.clear()
    try:
        config.configurar_logging(console=True)
        tipos = [type(h).__name__ for h in raiz.handlers]
        assert "StreamHandler" in tipos, "faltou o handler de console"
        assert "RotatingFileHandler" in tipos, "o arquivo de log continua obrigatório"

        logging.getLogger("core.teste").warning("mensagem de verificacao")
        assert "mensagem de verificacao" in capsys.readouterr().out
    finally:
        for h in raiz.handlers:
            h.close()
        raiz.handlers[:] = handlers_originais


def test_logging_sem_console_nao_polui_a_saida(tmp_path, monkeypatch):
    """Sem `console=True`, o log fica só no arquivo — nada de eco na saída."""
    import logging

    from core import arquivos, config

    # Mesmo motivo do teste acima: `configurar_logging()` apaga em LOG_DIR e em
    # TEMP_UPLOADS_DIR antes de instalar o handler.
    monkeypatch.setattr(config, "LOG_DIR", str(tmp_path))
    monkeypatch.setattr(arquivos, "TEMP_UPLOADS_DIR", str(tmp_path / "uploads"))
    raiz = logging.getLogger()
    handlers_originais = raiz.handlers[:]
    raiz.handlers.clear()
    try:
        config.configurar_logging()
        assert "StreamHandler" not in [type(h).__name__ for h in raiz.handlers]
    finally:
        for h in raiz.handlers:
            h.close()
        raiz.handlers[:] = handlers_originais
