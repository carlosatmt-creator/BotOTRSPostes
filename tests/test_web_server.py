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
    """Cliente JÁ AUTENTICADO como admin.

    Desde a v1.42.0 o proxy exige sessão — é o portão que fechou a exposição do
    sistema na internet. Estes testes são sobre o REPASSE de cabeçalhos, que só
    acontece depois do portão; quem testa o portão em si é o
    `test_login_proxy.py`.
    """
    from core import usuarios as u

    monkeypatch.setenv("OTRS_API_TOKEN", "token-de-teste")
    monkeypatch.setenv("OTRS_COOKIE_SECURE", "false")
    import web_server
    monkeypatch.setattr(web_server, "COOKIE_SECURE", False)
    monkeypatch.setattr(web_server.httpx, "AsyncClient", ClienteFalso)

    u.criar_usuario("chefe", "senha-forte-123", u.PAPEL_ADMIN)
    c = fastapi_testclient.TestClient(web_server.app)
    c.post("/auth/login", json={"usuario": "chefe", "senha": "senha-forte-123"})
    ClienteFalso.ultima = {}
    return c


def test_injeta_o_token_da_api(cliente):
    """O navegador nunca precisa conhecer o token — quem o conhece é o servidor."""
    cliente.get("/api/agendamentos")
    assert ClienteFalso.ultima["headers"]["X-API-Key"] == "token-de-teste"


def test_nao_repassa_mais_a_senha_do_painel(cliente):
    """Inverteu na v1.42.0, e o teste antigo virou este de propósito.

    Até então o proxy REPASSAVA o `X-Painel-Senha` que vinha do navegador,
    porque a aba Configurações se autenticava com ele. Com login por papel,
    quem decide é a SESSÃO — e o segundo segredo passou a ser injetado aqui
    (`X-Painel-Token`), como o `X-API-Key` sempre foi. Continuar repassando um
    cabeçalho vindo do navegador daria a quem o forjasse um caminho paralelo
    ao papel do usuário.
    """
    cliente.get("/api/config", headers={"X-Painel-Senha": "segredo"})

    enviados = {k.lower() for k in ClienteFalso.ultima["headers"]}
    assert "x-painel-senha" not in enviados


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


# ------------------------------------------------- estático: cache e robôs
def test_robots_recusa_indexacao(cliente):
    """Ferramenta interna não deve aparecer em busca.

    Sem esta rota o SPA devolvia `index.html` para `/robots.txt` — HTML onde o
    rastreador espera texto, o "robots.txt inválido" que o Lighthouse acusava.
    A nota de SEO baixa é o comportamento CERTO aqui, não um defeito.
    """
    r = cliente.get("/robots.txt")

    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain"), "HTML aqui é o bug de origem"
    assert "Disallow: /" in r.text
    assert "<html" not in r.text.lower()


def test_index_nao_pode_ter_cache_longo(cliente, monkeypatch, tmp_path):
    """O index guarda os nomes com hash dos assets.

    Em cache longo, ele apontaria para o bundle antigo e o deploy simplesmente
    não chegaria ao navegador — o mesmo esquecimento que a v1.38.0 passou a
    denunciar na tela, só que agora causado pelo próprio servidor.
    """
    import web_server

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html><body>oi</body></html>", encoding="utf-8")
    monkeypatch.setattr(web_server, "DIST", str(dist))

    r = cliente.get("/qualquer/rota")

    assert r.status_code == 200
    assert "no-cache" in r.headers.get("cache-control", "")


def test_assets_ganham_cache_imutavel(core, monkeypatch, tmp_path):
    """Nome com hash torna `immutable` correto, não otimista.

    Mudou o conteúdo, muda o nome — então o navegador nunca precisa revalidar.
    """
    import web_server

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html></html>", encoding="utf-8")
    (dist / "assets" / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")

    app = fastapi_testclient.TestClient(
        web_server.FastAPI())  # app limpo só para montar o estático do teste
    app.app.mount("/assets", web_server.AssetsComCache(directory=str(dist / "assets")))

    r = app.get("/assets/index-abc123.js")
    assert r.status_code == 200
    assert "immutable" in r.headers.get("cache-control", "")
    assert "max-age=31536000" in r.headers.get("cache-control", "")


# --------------------------------------------------------------------------
# Reconhecer chamado sem aviso: só administrador
# --------------------------------------------------------------------------
def test_reconhecimento_exige_administrador(cliente, monkeypatch):
    """O alarme de "criado sem avisar ninguém" existe para forçar o aviso à mão.

    Se qualquer usuário logado pudesse apagá-lo, o alarme viraria decoração —
    some da tela sem que ninguém tenha avisado o supervisor da obra. Por isso
    `reconhecimentos` entra em PREFIXOS_ADMIN, e quem recusa é o PROXY:
    esconder o botão no React não impede um `curl`.
    """
    from core import usuarios as u
    import web_server

    assert "reconhecimentos" in web_server.PREFIXOS_ADMIN

    u.criar_usuario("peao", "outra-senha-123", u.PAPEL_OPERADOR)
    cliente.post("/auth/logout")
    cliente.post("/auth/login", json={"usuario": "peao", "senha": "outra-senha-123"})

    resp = cliente.post("/api/reconhecimentos",
                        json={"chamado": "2026081762000291", "quem": "peao"})
    assert resp.status_code == 403


def test_reconhecimento_passa_para_admin(cliente):
    """O admin atravessa o portão e a requisição chega à API com o token."""
    resp = cliente.post("/api/reconhecimentos",
                        json={"chamado": "2026081762000291", "quem": "chefe"})
    assert resp.status_code != 403
    assert ClienteFalso.ultima["headers"]["X-API-Key"] == "token-de-teste"


def test_reconhecimento_nao_escapa_por_ponto_ponto(cliente):
    """A mesma normalização que fechou o furo do `saude/../config`.

    Sem ela, `/api/saude/../reconhecimentos` seria classificado pela raiz
    `saude` — rota LIVRE — e chegaria à API sem sessão nenhuma.
    """
    cliente.post("/auth/logout")
    resp = cliente.post("/api/saude/../reconhecimentos",
                        json={"chamado": "2026081762000291", "quem": "ninguem"})
    assert resp.status_code == 401
