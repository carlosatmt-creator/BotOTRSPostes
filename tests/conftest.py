"""Configuração comum dos testes.

Regra de ouro desta suíte: **nada aqui pode encostar em dados de produção nem
no OTRS**. Todo teste roda contra um banco SQLite e diretórios temporários,
criados e destruídos por teste, e o robô Selenium é sempre substituído por um
dublê nos testes que precisam dele.

Desde a extração do `core/`, os testes importam a lógica diretamente — sem
passar por nenhuma interface. Importar `core` não tem efeito colateral: não
cria log, não sobe thread, não escreve em disco.
"""
import os
import sys
import time
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core as _core  # noqa: E402  (precisa vir depois do ajuste de sys.path)
from core import arquivos as _arquivos  # noqa: E402
from core import banco as _banco  # noqa: E402
from core import cidades as _cidades  # noqa: E402
from core import config as _config  # noqa: E402
from core import executor as _executor  # noqa: E402
from core import notificacoes as _notificacoes  # noqa: E402
from core import robo as _robo  # noqa: E402
from core import saude as _saude  # noqa: E402
from core import seguranca as _seguranca  # noqa: E402

# Os caminhos são redirecionados no módulo que os DEFINE, não no pacote `core`:
# as funções leem o global do próprio módulo em tempo de chamada, então patchar
# `core.HISTORICO_DB_PATH` (o reexport) não teria efeito nenhum.
#
# A lista cobre TUDO que o núcleo escreve, inclusive o que só as rotas de
# configuração tocam: sem `.env`, `cidades.json` e `notificacoes.json` aqui, um
# teste dessas rotas reescreveria os arquivos reais do projeto — com as
# credenciais do OTRS dentro.
_CAMINHOS = [
    (_banco, "HISTORICO_DB_PATH", "historico.db"),
    (_banco, "AGENDAMENTOS_ANEXOS_DIR", "agendamentos_anexos"),
    (_arquivos, "TEMP_UPLOADS_DIR", "temp_uploads"),
    (_seguranca, "AUTOMACAO_LOCK_FILE", ".automacao.json"),
    (_seguranca, "LOCKOUT_FILE", ".painel_lockout.json"),
    (_executor, "PEDIDO_STATUS_FILE", ".pedido_status.json"),
    # Faltava aqui até esta versão, e a suíte escrevia no `logs/` REAL: o teste
    # do arquivo corrompido deixava `logs/.progresso_status.json` com "{lixo"
    # dentro, e `test_progresso_e_limpo_no_fim_da_consulta` APAGAVA o arquivo de
    # uma consulta que o executor pudesse estar tocando naquele instante. É o
    # mesmo diretório do bind mount de produção — daí a regra de que todo
    # estado em disco que o `core/` escreve precisa estar nesta lista.
    (_executor, "PROGRESSO_STATUS_FILE", ".progresso_status.json"),
    (_saude, "STATUS_LOGIN_RECUSADO_FILE", ".status_login_recusado.json"),
    (_saude, "HEARTBEAT_FILE", ".executor_heartbeat.json"),
    (_saude, "ALERTA_DISCO_FILE", ".alerta_disco.json"),
    (_saude, "BACKUP_MARCADOR", "ultimo-backup.json"),
    (_saude, "BACKUP_SUSPEITO", "backup-suspeito.json"),
    (_robo, "FALHAS_DIR", "falhas"),                 # prints das falhas de login
    (_config, "BASE_DIR", "."),                      # onde o ConfigManager acha o .env
    (_cidades, "CIDADES_JSON_PATH", "cidades.json"),
    (_notificacoes, "NOTIFICACOES_JSON_PATH", "notificacoes.json"),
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

    # `salvar_cidades_por_empresa` atualiza o mapa em memória NO LUGAR, e o
    # objeto é o mesmo entre testes (module-level). Sem restaurar, um teste que
    # grava cidades deixaria os seguintes sem "Patos de Minas" e eles falhariam
    # por um motivo que não tem nada a ver com o que testam.
    mapa_original = {e: dict(m) for e, m in _cidades.CIDADES_POR_EMPRESA.items()}
    yield _core
    _cidades.CIDADES_POR_EMPRESA.clear()
    _cidades.CIDADES_POR_EMPRESA.update(mapa_original)


@pytest.fixture
def backup_recente(core):
    """Marca um backup feito agora — sistema saudável PRECISA de backup em dia.

    Desde a v1.39.0 "nunca houve backup" é problema de saúde, pela mesma razão
    que "executor nunca deu sinal" é: o dado insubstituível ficaria sem cópia e
    nada apontaria. Os testes que afirmam sistema saudável passam por aqui de
    propósito — é a forma de o leitor ver a exigência em vez de adivinhá-la.
    """
    import json

    from core import saude as _s
    with open(_s.BACKUP_MARCADOR, "w", encoding="utf-8") as fh:
        json.dump({"quando": _core.agora_br().isoformat(timespec="seconds"),
                   "arquivo": "historico-teste.db", "bytes": 4096, "chamados": 1}, fh)
    return _s.BACKUP_MARCADOR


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


class RoboDuble:
    """Substitui o OTRSRobot. Conta chamadas, pode demorar e pode FALHAR.

    O desfecho é um atributo de classe, no mesmo estilo de `lentidao`, e não um
    parâmetro de fixture: quem instancia o robô é o `core.executor`, não o
    teste, então não há por onde passar argumento — e uma fixture parametrizada
    obrigaria os ~20 testes que já pedem `robo` a dizer "quero sucesso", que é
    exatamente o padrão que eles têm hoje.

    `desfecho = None` significa "sucesso com numeração automática", que é o
    comportamento histórico deste dublê e continua sendo o padrão. Para
    exercitar os ramos de falha do executor, o teste escreve a tripla que
    `OTRSRobot.executar` devolveria:

        robo.desfecho = (False, "PAI001", None)   # falhou DEPOIS de criar o pai
        robo.desfecho = (False, None, None)       # falhou sem criar nada

    A fixture `robo` zera isto a cada teste, junto com `chamadas` e `lentidao`.
    """

    chamadas = []
    lentidao = 0.0
    desfecho = None
    # O valor de `conferir_duplicata` da última chamada, para o teste poder
    # EXIGIR que o executor o passe. Guardar sem exigir já aconteceu aqui
    # (v1.54.0, com `precisam_ticket_id`) e a mutação cobrou: o parâmetro podia
    # sumir da chamada sem nenhum teste reclamar.
    conferiu_duplicata = None
    # Quando setado, `executar` levanta ChamadoJaExiste com estes números —
    # é como se exercita o ramo sem subir navegador nenhum.
    ja_existe = None

    def __init__(self, config, status_callback=None):
        self.status_callback = status_callback

    def executar(self, dados, conferir_duplicata=False):
        RoboDuble.chamadas.append(dados.get("cidade"))
        RoboDuble.conferiu_duplicata = conferir_duplicata
        if RoboDuble.lentidao:
            time.sleep(RoboDuble.lentidao)
        if RoboDuble.ja_existe:
            from core.robo import ChamadoJaExiste
            raise ChamadoJaExiste(RoboDuble.ja_existe)
        if RoboDuble.desfecho is not None:
            return RoboDuble.desfecho
        n = len(RoboDuble.chamadas)
        return True, f"PAI{n:03d}", f"FILHO{n:03d}"


@pytest.fixture
def robo(executor_mod, monkeypatch):
    """Instala o dublê e neutraliza os efeitos colaterais externos.

    Os nomes são substituídos em `core.executor`, onde são USADOS: patchar
    `core.robo.OTRSRobot` não teria efeito, porque o executor já importou o
    nome para o próprio namespace.

    ATENÇÃO ao `salvar_chamado_historico` anulado abaixo: ele existe para os
    testes que só olham o AGENDAMENTO e não querem o banco de histórico no
    caminho. Um teste que precise PROVAR o que foi (ou não foi) gravado no
    histórico tem que desfazer isto, repondo a função real — ver
    `historico_real` — senão estaria conferindo um registro que ninguém
    escreveu. O `core` já redirecionou o banco para o tmp_path, então a função
    real aqui não encosta em dado de produção.
    """
    RoboDuble.chamadas = []
    RoboDuble.lentidao = 0.0
    RoboDuble.desfecho = None
    RoboDuble.conferiu_duplicata = None
    RoboDuble.ja_existe = None
    monkeypatch.setattr(executor_mod, "OTRSRobot", RoboDuble)
    monkeypatch.setattr(executor_mod, "salvar_chamado_historico", lambda *a, **k: None)
    monkeypatch.setattr(executor_mod, "notificar_supervisor_whatsapp", lambda *a, **k: None)
    return RoboDuble


@pytest.fixture
def historico_real(robo, executor_mod, monkeypatch):
    """Desfaz o `salvar_chamado_historico` anulado pela fixture `robo`.

    Repõe a função REAL, e não um espião que só conta chamadas: o que estes
    testes precisam provar é que o chamado órfão fica VISÍVEL no Histórico —
    com o pai preenchido, o filho vazio e o pai marcado como "Aberto". Um
    espião provaria apenas que o executor chamou alguém; a linha no banco prova
    que o operador consegue enxergar o chamado que ficou aberto no OTRS, que é
    a razão de o ramo existir.

    Seguro porque a fixture `core` já apontou `HISTORICO_DB_PATH` para o
    `tmp_path` — a checagem de isolamento lá roda antes desta linha.

    Depende de `robo` de propósito: é o que garante que este `setattr` venha
    DEPOIS do que anula a função, e não antes (aí o dublê venceria).
    """
    monkeypatch.setattr(executor_mod, "salvar_chamado_historico",
                        _banco.salvar_chamado_historico)
    return _banco


@pytest.fixture
def agendar(core, dados_validos):
    """Cria agendamento com data de execução e data de obra relativas a hoje."""
    def _agendar(dias_para_executar, dias_ate_a_obra, cidade="Patos de Minas"):
        obra = (core.agora_br() + timedelta(days=dias_ate_a_obra)).strftime("%d/%m/%Y")
        dados = dict(dados_validos, cidade=cidade, data=obra)
        quando = core.agora_br() + timedelta(days=dias_para_executar)
        return core.criar_agendamento(quando, dados, [], False, obra)
    return _agendar


def obra_futura(dias=5):
    """Data de obra SEMPRE no futuro, relativa ao dia em que o teste roda.

    Existe porque a data era fixa ("20/08/2026") e apodreceu: em 26/08/2026 a
    obra passou, `agendamentos_a_executar()` mandou o registro para o balde
    `revisar` em vez do `executar`, e dois testes de `test_agendamentos.py`
    passaram a falhar TODO DIA, para sempre.

    O estrago maior não foram as falhas — foi o teste que continuou VERDE e
    parou de testar: `test_atraso_pequeno_nao_alarma` passou a medir atraso
    ZERO (o item saiu da fila de execução), então provava que 0 < 30 em vez de
    provar que 2 min < 30 min. Ele passaria até com `ATRASO_MAX_MIN = 0`.
    Teste que não falha quando deveria é pior que teste nenhum, porque dá
    segurança sem dar cobertura.

    Só use isto onde a data ALIMENTA a decisão "a obra já passou?". Onde a data
    é apenas texto no corpo do chamado (`test_tipos_servico.py`,
    `test_whatsapp.py`), data fixa está certa e não apodrece.
    """
    return (_core.agora_br() + timedelta(days=dias)).strftime("%d/%m/%Y")


@pytest.fixture
def dados_validos():
    """Formulário preenchido com cidade que existe de verdade no cidades.json.

    Usar cidade inexistente aqui faria `validar_dados()` barrar antes do que se
    quer testar — foi assim que quatro testes do executor falharam por engano
    quando escritos com "Rio Paranaiba" (sem acento) em vez de uma cidade real.
    """
    obra = obra_futura()
    return {
        "empresa": "OnNet",
        "assunto": f"Troca de postes {obra} - Patos de Minas",
        "texto": "detalhes da solicitação",
        "localizacao": "https://maps.google.com/?q=-18.57,-46.51",
        "cidade": "Patos de Minas",
        "regiao": "Alto Paranaíba",
        "data": obra,
        "qtd_postes": "3",
        "horario": "08:00 às 17:00",
    }


@pytest.fixture
def esperas(monkeypatch):
    """Registra os `time.sleep` do `retry` do robô em vez de dormir de verdade.

    Mora aqui, e não num arquivo de teste, porque mais de um módulo precisa
    dela — e importar fixture de outro teste faz o `pyflakes` acusar nome não
    usado, que neste projeto é saída 1 no CI (ele não interpreta `# noqa`).
    """
    import core.robo as _robo
    registro = []
    monkeypatch.setattr(_robo.time, "sleep", lambda s: registro.append(s))
    return registro
