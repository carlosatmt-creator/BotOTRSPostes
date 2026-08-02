"""Configuração comum dos testes.

Regra de ouro desta suíte: **nada aqui pode encostar em dados de produção nem
no OTRS**. Todo teste roda contra um banco SQLite e diretórios temporários,
criados e destruídos por teste, e o robô Selenium é sempre substituído por um
dublê nos testes que precisam dele.

Nota sobre o estado atual do código: `app.py` é um monólito onde o import
executa também a interface Streamlit. Por isso o import abaixo é feito em
"bare mode" (sem `streamlit run`), no qual as chamadas de UI viram no-op. Isso
funciona, mas gera ruído e um arquivo de log a cada execução — some quando a
lógica for extraída para um módulo próprio, sem Streamlit.
"""
import logging
import os
import sys

import pytest

# Precisa vir ANTES de qualquer import do Streamlit: é assim que ele decide o
# nível dos próprios loggers, na inicialização. Sem isso, cada teste despeja
# dezenas de "missing ScriptRunContext" — esperados fora do `streamlit run`,
# mas que escondem o resultado real da suíte.
os.environ.setdefault("STREAMLIT_LOGGER_LEVEL", "error")
os.environ.setdefault("STREAMLIT_GLOBAL_DEVELOPMENT_MODE", "false")

# CRÍTICO: `import app` executa o corpo do módulo, que inclui a subida do
# executor de agendamentos. Sem esta variável, rodar a suíte ligaria uma thread
# apontando para o banco REAL - e ela abriria chamado no OTRS se houvesse
# agendamento vencido. Os testes do executor chamam a função explicitamente.
os.environ["OTRS_BOT_SEM_EXECUTOR"] = "1"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Rede de segurança para os loggers que já tenham sido criados antes daqui.
for _nome, _lg in list(logging.Logger.manager.loggerDict.items()):
    if _nome.startswith("streamlit") and isinstance(_lg, logging.Logger):
        _lg.setLevel(logging.ERROR)

import app as _app  # noqa: E402  (precisa vir depois do ajuste de sys.path)


@pytest.fixture
def app(tmp_path, monkeypatch):
    """`app` com todo o estado em disco redirecionado para um diretório temporário.

    Redireciona os quatro caminhos que as funções leem do módulo em tempo de
    chamada — banco, anexos de agendamento, uploads temporários e a trava de
    automação. Como são lidos na hora do uso (e não capturados na definição),
    o monkeypatch do atributo do módulo basta.
    """
    banco = tmp_path / "historico.db"
    anexos = tmp_path / "agendamentos_anexos"
    uploads = tmp_path / "temp_uploads"
    uploads.mkdir()

    monkeypatch.setattr(_app, "HISTORICO_DB_PATH", str(banco))
    monkeypatch.setattr(_app, "AGENDAMENTOS_ANEXOS_DIR", str(anexos))
    monkeypatch.setattr(_app, "TEMP_UPLOADS_DIR", str(uploads))
    monkeypatch.setattr(_app, "AUTOMACAO_LOCK_FILE", str(tmp_path / ".lock.json"))

    # Trava de segurança: se algum caminho escapar para a pasta real do
    # projeto, o teste falha aqui em vez de mexer em dado de produção.
    real = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for atributo in ("HISTORICO_DB_PATH", "AGENDAMENTOS_ANEXOS_DIR",
                     "TEMP_UPLOADS_DIR", "AUTOMACAO_LOCK_FILE"):
        caminho = getattr(_app, atributo)
        assert str(tmp_path) in caminho, f"{atributo} não foi isolado: {caminho}"
        assert os.path.join(real, "logs") not in caminho

    return _app


@pytest.fixture
def temp_uploads(app):
    """Caminho da pasta de uploads temporários já isolada."""
    return app.TEMP_UPLOADS_DIR


@pytest.fixture
def dados_validos():
    """Formulário preenchido com cidade que existe de verdade no cidades.json.

    Usar cidade inexistente aqui faria `validar_dados()` barrar antes do que se
    quer testar — foi assim que quatro testes do executor falharam por engano
    quando escritos com "Rio Paranaiba" (sem acento) em vez de uma cidade real.
    """
    return {
        "empresa": "OnNet",
        "assunto": "Troca de postes 20/08/2026 - Patos de Minas",
        "texto": "detalhes da solicitação",
        "localizacao": "https://maps.google.com/?q=-18.57,-46.51",
        "cidade": "Patos de Minas",
        "regiao": "Alto Paranaíba",
        "data": "20/08/2026",
        "qtd_postes": "3",
        "horario": "08:00 às 17:00",
    }
