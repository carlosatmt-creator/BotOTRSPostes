"""Serve o front React e faz proxy para a API. Quarto ponto de entrada.

    uvicorn web_server:app --host 0.0.0.0 --port 4700

Por que existe, em vez de o navegador falar direto com a API:

- **A API escuta só em 127.0.0.1.** Mantê-la assim é a escolha certa: ela tem
  rotas que gravam o `.env`. Quem fala com ela aqui é este processo, não o
  navegador.
- **O `X-API-Key` não vai para o navegador.** Ele é injetado aqui, no servidor.
  Colocá-lo no bundle do React o entregaria a qualquer um com o devtools
  aberto — e não adianta "esconder": tudo que o navegador manda, o usuário vê.
- **Não há CORS.** Página e API na mesma origem, então o assunto nem existe.

O que NÃO é feito de propósito: o proxy não repassa `X-Painel-Senha`. As rotas
de configuração continuam exclusivas do Streamlit, que pede a senha de verdade.
Um front que quisesse configurá-las precisaria pedir a senha ao usuário e
mandá-la a cada requisição — desenho que merece decisão própria, não um
efeito colateral deste proxy.
"""
import logging
import os

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from core import BASE_DIR, configurar_logging

configurar_logging(console=True)
logger = logging.getLogger(__name__)

API_INTERNA = os.getenv("OTRS_API_INTERNA", "http://127.0.0.1:4600")
DIST = os.path.join(BASE_DIR, "web", "dist")

# Rotas de configuração não são alcançáveis por aqui. É uma lista de PREFIXOS,
# conferida no caminho já normalizado — não numa string vinda do cliente.
PREFIXOS_BLOQUEADOS = ("/config", "/notificacoes", "/cidades/")

app = FastAPI(
    title="BotOTRSPostes — front",
    description="Serve o React e faz proxy para a API interna.",
    version="1.27.0",
)


def _token():
    return (os.getenv("OTRS_API_TOKEN") or "").strip()


@app.api_route("/api/{caminho:path}",
               methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def proxy(caminho: str, request: Request):
    """Repassa para a API interna, injetando o token nas escritas."""
    destino = f"/{caminho}"
    if any(destino.startswith(p) for p in PREFIXOS_BLOQUEADOS):
        return Response(
            content='{"detail":"Configuração só pela interface Streamlit (porta 4500)."}',
            status_code=403, media_type="application/json",
        )

    # Só o essencial é repassado: `host` quebraria o roteamento e
    # `content-length` fica errado se o corpo for reconstruído.
    cabecalhos = {
        k: v for k, v in request.headers.items()
        if k.lower() in ("content-type", "accept")
    }
    if _token():
        cabecalhos["X-API-Key"] = _token()

    corpo = await request.body()
    async with httpx.AsyncClient(base_url=API_INTERNA, timeout=60) as cliente:
        try:
            resposta = await cliente.request(
                request.method, destino, params=request.query_params,
                content=corpo, headers=cabecalhos,
            )
        except httpx.RequestError as e:
            logger.warning(f"[web] API interna inacessível: {e}")
            return Response(
                content='{"detail":"A API interna não respondeu. Confira o container otrs_api."}',
                status_code=503, media_type="application/json",
            )

    return Response(
        content=resposta.content,
        status_code=resposta.status_code,
        media_type=resposta.headers.get("content-type"),
    )


@app.get("/saude-front")
def saude_front():
    """Health check DESTE processo — não confundir com o /saude do sistema."""
    return {"ok": True, "dist_presente": os.path.isdir(DIST), "api_interna": API_INTERNA}


if os.path.isdir(DIST):
    app.mount("/assets", StaticFiles(directory=os.path.join(DIST, "assets")), name="assets")

    @app.get("/{caminho:path}")
    def spa(caminho: str):
        """Devolve o index.html para qualquer rota — é uma página só.

        Arquivo real (favicon, etc.) é servido direto; o resto cai no index,
        senão recarregar numa sub-rota daria 404.
        """
        arquivo = os.path.join(DIST, caminho)
        if caminho and os.path.isfile(arquivo):
            return FileResponse(arquivo)
        return FileResponse(os.path.join(DIST, "index.html"))
else:
    logger.warning(f"[web] {DIST} não existe — rode `npm run build` em web/ e envie o dist/.")
