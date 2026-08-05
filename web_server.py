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

**Sobre o `X-Painel-Senha`** (desde a v1.28.0): o proxy repassa esse cabeçalho
quando ele vem, para a aba Configurações do front funcionar. Duas coisas que
isso implica, e que são decisão consciente:

- a senha do painel passa a trafegar do navegador até aqui. É o mesmo que já
  acontece no Streamlit, cujo campo de senha também viaja em HTTP na LAN — não
  é exposição nova, mas continua sendo motivo para não publicar estas portas
  fora da rede local sem TLS;
- o bloqueio por tentativas do painel vale igual, e é **compartilhado** com o
  Streamlit: cinco erros aqui trancam os dois. É o comportamento certo — é a
  mesma senha, e a proteção não pode depender da porta usada.

O token da API continua sendo injetado aqui e nunca chega ao navegador; os dois
segredos têm ciclos de vida diferentes de propósito.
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

app = FastAPI(
    title="BotOTRSPostes — front",
    description="Serve o React e faz proxy para a API interna.",
    version="1.32.0",
)


def _token():
    return (os.getenv("OTRS_API_TOKEN") or "").strip()


@app.api_route("/api/{caminho:path}",
               methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def proxy(caminho: str, request: Request):
    """Repassa para a API interna, injetando o token nas escritas."""
    destino = f"/{caminho}"

    # Só o essencial é repassado: `host` quebraria o roteamento e
    # `content-length` fica errado se o corpo for reconstruído.
    #
    # `x-painel-senha` entra na lista porque a aba Configurações do front
    # precisa dele. Note a assimetria com o token: aquele é INJETADO aqui e
    # nunca sai do servidor; este é REPASSADO, porque só o usuário sabe a
    # senha. Guardá-la aqui transformaria o front num segundo lugar de onde
    # alguém poderia configurar sem saber a senha.
    cabecalhos = {
        k: v for k, v in request.headers.items()
        if k.lower() in ("content-type", "accept", "x-painel-senha")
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
