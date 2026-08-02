"""Configuração comum dos testes.

Regra de ouro desta suíte: **nada aqui pode encostar em dados de produção nem
no OTRS**. Todo teste roda contra um banco SQLite e diretórios temporários,
criados e destruídos por teste, e o robô Selenium é sempre substituído por um
dublê nos testes que precisam dele.

Desde a extração do `core/`, os testes importam a lógica diretamente — sem
passar pelo `app.py` nem pelo Streamlit. Importar `core` não tem efeito
colateral: não cria log, não sobe thread, não escreve em disco.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core as _core  # noqa: E402  (precisa vir depois do ajuste de sys.path)
from core import arquivos as _arquivos  # noqa: E402
from core import banco as _banco  # noqa: E402
from core import executor as _executor  # noqa: E402
from core import seguranca as _seguranca  # noqa: E402

# Os caminhos são redirecionados no módulo que os DEFINE, não no pacote `core`:
# as funções leem o global do próprio módulo em tempo de chamada, então patchar
# `core.HISTORICO_DB_PATH` (o reexport) não teria efeito nenhum.
_CAMINHOS = [
    (_banco, "HISTORICO_DB_PATH", "historico.db"),
    (_banco, "AGENDAMENTOS_ANEXOS_DIR", "agendamentos_anexos"),
    (_arquivos, "TEMP_UPLOADS_DIR", "temp_uploads"),
    (_seguranca, "AUTOMACAO_LOCK_FILE", ".automacao.json"),
]


@pytest.fixture
def core(tmp_path, monkeypatch):
    """O núcleo com todo o estado em disco redirecionado para um diretório temporário."""
    uploads = tmp_path / "temp_uploads"
    uploads.mkdir()

    for modulo, atributo, nome in _CAMINHOS:
        monkeypatch.setattr(modulo, atributo, str(tmp_path / nome))

    # Trava de segurança: se algum caminho escapar para a pasta real do
    # projeto, o teste falha aqui em vez de mexer em dado de produção.
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for modulo, atributo, _nome in _CAMINHOS:
        caminho = getattr(modulo, atributo)
        assert str(tmp_path) in caminho, f"{atributo} não foi isolado: {caminho}"
        assert os.path.join(raiz, "logs") not in caminho

    return _core


@pytest.fixture
def temp_uploads(core):
    """Caminho da pasta de uploads temporários já isolada."""
    return _arquivos.TEMP_UPLOADS_DIR


@pytest.fixture
def anexos_dir(core):
    """Pasta de anexos de agendamento já isolada.

    Precisa vir daqui, e não de `core.AGENDAMENTOS_ANEXOS_DIR`: o reexport do
    pacote guarda o valor original e não acompanha o monkeypatch do módulo.
    """
    return _banco.AGENDAMENTOS_ANEXOS_DIR


@pytest.fixture
def banco_mod(core):
    """Módulo de persistência — para quem precisa redirecionar o banco."""
    return _banco


@pytest.fixture
def executor_mod(core):
    """Módulo do executor — é nele que os dublês devem ser instalados.

    Patchar `core.robo.OTRSRobot` não teria efeito: o executor já importou o
    nome para o próprio namespace. A regra é sempre substituir onde o nome é
    USADO, não onde é definido.
    """
    return _executor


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
