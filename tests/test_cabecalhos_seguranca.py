# -*- coding: utf-8 -*-
"""O front manda cabeçalhos de segurança.

O site é público e tem telas de admin. Sem `frame-ancestors`, outra página podia
embutir o painel e coletar cliques; sem CSP, um XSS leria a tela inteira.
"""
import re

import pytest

fastapi_testclient = pytest.importorskip("fastapi.testclient")

from tests.test_web_server import ClienteFalso  # noqa: E402


@pytest.fixture
def web(core, monkeypatch):
    monkeypatch.setenv("OTRS_API_TOKEN", "token-de-teste")
    import web_server
    monkeypatch.setattr(web_server.httpx, "AsyncClient", ClienteFalso)
    ClienteFalso.ultima = {}
    return web_server


@pytest.fixture
def cliente(web):
    return fastapi_testclient.TestClient(web.app)


def _diretivas(csp):
    return {p.split()[0]: p.split()[1:] for p in csp.split(";") if p.strip()}


@pytest.mark.parametrize("rota", ["/saude-front", "/auth/eu", "/api/historico", "/robots.txt", "/qualquer-rota"])
def test_toda_resposta_leva_os_cabecalhos(cliente, rota):
    """Inclusive a 401 do portão e o index do SPA."""
    r = cliente.get(rota)

    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "same-origin"
    assert "camera=()" in r.headers["permissions-policy"]
    assert "content-security-policy" in r.headers


def test_a_csp_e_estrita(cliente):
    d = _diretivas(cliente.get("/saude-front").headers["content-security-policy"])

    assert d["default-src"] == ["'self'"]
    assert d["script-src"] == ["'self'"], "nada de 'unsafe-inline' nem 'unsafe-eval' em script"
    assert d["frame-ancestors"] == ["'none'"]
    assert d["object-src"] == ["'none'"]
    assert d["base-uri"] == ["'self'"] and d["form-action"] == ["'self'"]
    assert d["connect-src"] == ["'self'"]


def test_o_unico_afrouxamento_e_o_estilo_inline(cliente):
    csp = cliente.get("/saude-front").headers["content-security-policy"]

    assert csp.count("unsafe-inline") == 1
    assert "'unsafe-inline'" in _diretivas(csp)["style-src"]
    assert "unsafe-eval" not in csp
    assert "http:" not in csp and "*" not in csp


def test_as_telas_de_documentacao_ficam_fora_da_csp_so(cliente):
    """O Swagger carrega JS de uma CDN; a CSP o deixaria em branco."""
    r = cliente.get("/docs")

    assert "content-security-policy" not in r.headers
    assert r.headers["x-frame-options"] == "DENY", "os outros cabeçalhos valem nelas"


def test_hsts_so_com_o_acesso_por_https(web, monkeypatch):
    monkeypatch.setattr(web, "COOKIE_SECURE", False)
    sem = fastapi_testclient.TestClient(web.app).get("/saude-front")
    monkeypatch.setattr(web, "COOKIE_SECURE", True)
    com = fastapi_testclient.TestClient(web.app).get("/saude-front")

    assert "strict-transport-security" not in sem.headers
    assert re.fullmatch(r"max-age=\d+", com.headers["strict-transport-security"]), \
        "sem includeSubDomains: o domínio hospeda outros serviços"


def test_cabecalho_definido_pela_rota_nao_e_sobrescrito(web):
    from fastapi.responses import JSONResponse

    @web.app.get("/_teste_cabecalho")
    def rota():
        return JSONResponse({}, headers={"X-Frame-Options": "SAMEORIGIN"})

    # Registrada depois do catch-all do SPA, ela ficaria ATRÁS dele: sobe para a frente.
    web.app.router.routes.insert(0, web.app.router.routes.pop())
    try:
        r = fastapi_testclient.TestClient(web.app).get("/_teste_cabecalho")
    finally:
        web.app.router.routes.pop(0)

    assert r.headers["x-frame-options"] == "SAMEORIGIN"


def test_o_teto_de_corpo_continua_valendo_com_o_middleware(cliente, web):
    """O motivo de ser ASGI puro: o proxy lê o corpo em fluxo para impor o teto,
    e o `BaseHTTPMiddleware` reembrulharia esse corpo."""
    from core import usuarios as u
    u.criar_usuario("chefe", "senha-forte-123", u.PAPEL_ADMIN)
    cliente.post("/auth/login", json={"usuario": "chefe", "senha": "senha-forte-123"})
    grande = b"x" * (web.TETO_CORPO_PROXY + 1)

    r = cliente.post("/api/agendamentos", content=grande,
                     headers={"content-type": "application/octet-stream"})

    assert r.status_code == 413
    assert r.headers["x-content-type-options"] == "nosniff", "a recusa também leva os cabeçalhos"


def test_o_bundle_cabe_na_csp():
    """O que torna a CSP estrita possível: nada no bundle fura ela. Se um dia o
    bundle passar a carregar fonte, script ou API de fora, este teste acusa —
    antes de a tela inteira ficar em branco em produção."""
    import os
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    dist = os.path.join(raiz, "web", "dist")
    if not os.path.isdir(dist):
        pytest.skip("web/dist não foi construído")
    index = open(os.path.join(dist, "index.html"), encoding="utf-8").read()

    scripts = re.findall(r"<script\b([^>]*)>", index)
    assert scripts and all("src=" in s for s in scripts), "há <script> inline: a CSP o bloquearia"
    assert not re.search(r"<script\b[^>]*>[^<]+</script>", index), "há código dentro de <script>"
    for url in re.findall(r'(?:src|href)="(https?://[^"]+)"', index):
        pytest.fail(f"o index carrega recurso externo: {url}")
    assert not re.search(r"on(click|load|error)=", index)
