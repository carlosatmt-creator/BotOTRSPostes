"""O processo que serve o front e faz proxy para a API.

O que importa testar aqui é o **contrato de cabeçalhos**, que é onde mora a
decisão de segurança:

- o `X-API-Key` é INJETADO no servidor e nunca sai dele — se algum dia alguém
  "simplificar" mandando o token pelo navegador, ele fica a um devtools de
  distância;
- o `X-Painel-Senha` é REPASSADO, porque só o usuário sabe a senha. Guardá-la
  aqui faria do front um segundo lugar de onde configurar sem saber a senha;
- nada mais atravessa: `host` quebraria o roteamento e `content-length` fica
  errado quando o corpo é reconstruído.
"""
import pytest

fastapi_testclient = pytest.importorskip("fastapi.testclient")


class RespostaFalsa:
    status_code = 200
    content = b'{"ok": true}'
    headers = {"content-type": "application/json"}


class ClienteFalso:
    """Substitui o httpx.AsyncClient e guarda o que o proxy tentou enviar."""

    ultima = {}

    def __init__(self, *_a, **_k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False

    async def request(self, metodo, destino, params=None, content=None, headers=None):
        ClienteFalso.ultima = {
            "metodo": metodo, "destino": destino,
            "params": dict(params or {}), "corpo": content, "headers": dict(headers or {}),
        }
        return RespostaFalsa()


@pytest.fixture
def cliente(core, monkeypatch):
    monkeypatch.setenv("OTRS_API_TOKEN", "token-de-teste")
    import web_server
    monkeypatch.setattr(web_server.httpx, "AsyncClient", ClienteFalso)
    ClienteFalso.ultima = {}
    return fastapi_testclient.TestClient(web_server.app)


def test_injeta_o_token_da_api(cliente):
    """O navegador nunca precisa conhecer o token — quem o conhece é o servidor."""
    cliente.get("/api/agendamentos")
    assert ClienteFalso.ultima["headers"]["X-API-Key"] == "token-de-teste"


def test_repassa_a_senha_do_painel(cliente):
    """Sem isto a aba Configurações do front não teria como se autenticar."""
    cliente.get("/api/config", headers={"X-Painel-Senha": "segredo"})
    assert ClienteFalso.ultima["headers"]["x-painel-senha"] == "segredo"


def test_nao_repassa_cabecalhos_alheios(cliente):
    """`host` quebraria o roteamento; `content-length` fica errado no reenvio."""
    cliente.get("/api/saude", headers={"X-Bisbilhoteiro": "xereta"})
    enviados = {k.lower() for k in ClienteFalso.ultima["headers"]}
    assert "x-bisbilhoteiro" not in enviados
    assert "host" not in enviados
    assert "content-length" not in enviados


def test_um_token_do_cliente_nao_sobrepoe_o_do_servidor(cliente):
    """Mandar o próprio X-API-Key não pode ser um jeito de escolher o token.

    A checagem é insensível a CAIXA de propósito. Os cabeçalhos chegam em
    minúsculas e o token é gravado como `X-API-Key`: se o filtro deixasse o do
    cliente passar, o dicionário teria as duas chaves e ambas iriam na
    requisição — um teste que olhasse só `headers["X-API-Key"]` passaria sem
    perceber que o valor do invasor seguiu junto.
    """
    cliente.get("/api/agendamentos", headers={"X-API-Key": "token-do-invasor"})
    valores = [v for k, v in ClienteFalso.ultima["headers"].items()
               if k.lower() == "x-api-key"]
    assert valores == ["token-de-teste"], f"esperava só o token do servidor, veio {valores}"


def test_repassa_metodo_caminho_e_query(cliente):
    cliente.put("/api/agendamentos/7?forcar=1", json={"executar_em": "x"})
    enviado = ClienteFalso.ultima
    assert enviado["metodo"] == "PUT"
    assert enviado["destino"] == "/agendamentos/7"
    assert enviado["params"] == {"forcar": "1"}
    assert b"executar_em" in enviado["corpo"]


def test_configuracao_deixou_de_ser_bloqueada(cliente):
    """Até a v1.27.0 o proxy respondia 403 nestas rotas, porque o front não
    pedia a senha. Com a aba Configurações, elas passam — mas continuam
    exigindo o `X-Painel-Senha`, que quem valida é a API."""
    for rota in ("/api/config", "/api/notificacoes", "/api/cidades/OnNet"):
        resp = cliente.get(rota, headers={"X-Painel-Senha": "segredo"})
        assert resp.status_code != 403, f"{rota} não devia mais ser bloqueada no proxy"


def test_api_fora_do_ar_vira_503_explicando(cliente, monkeypatch):
    import httpx
    import web_server

    class ClienteQueFalha(ClienteFalso):
        async def request(self, *_a, **_k):
            raise httpx.ConnectError("recusou")

    monkeypatch.setattr(web_server.httpx, "AsyncClient", ClienteQueFalha)
    resp = cliente.get("/api/saude")
    assert resp.status_code == 503
    assert "otrs_api" in resp.json()["detail"]


def test_saude_do_front_e_separada_da_do_sistema(cliente):
    """`/saude-front` diz se ESTE processo está de pé; `/api/saude` é o sistema."""
    corpo = cliente.get("/saude-front").json()
    assert corpo["ok"] is True
    assert "dist_presente" in corpo
