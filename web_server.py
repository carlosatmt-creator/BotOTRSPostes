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

- a senha do painel trafega do navegador até aqui em HTTP na LAN. É motivo
  para não publicar estas portas fora da rede local sem TLS;
- o bloqueio por tentativas do painel é **compartilhado** com a API, porque
  mora em disco: cinco erros trancam os dois processos. É o comportamento
  certo — é a mesma senha, e a proteção não pode depender da porta usada.

O token da API continua sendo injetado aqui e nunca chega ao navegador; os dois
segredos têm ciclos de vida diferentes de propósito.
"""
import logging
import os
import re

import httpx
from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders
from pydantic import BaseModel, Field

from urllib.parse import unquote

from core import (BASE_DIR, ConfigManager, TAMANHO_MAXIMO_ANEXO_BYTES, VERSAO,
                  configurar_logging)
from core import usuarios as u

configurar_logging(console=True)
logger = logging.getLogger(__name__)

API_INTERNA = os.getenv("OTRS_API_INTERNA", "http://127.0.0.1:4600")
DIST = os.path.join(BASE_DIR, "web", "dist")

COOKIE = "otrs_sessao"
# `Secure` manda o cookie só por HTTPS. Em produção o site é HTTPS (Cloudflare),
# mas o desenvolvimento roda em `http://localhost` — e com `Secure` ligado o
# navegador simplesmente não guardaria o cookie ali, quebrando o login local sem
# mensagem de erro. Daí a variável, com o padrão SEGURO.
COOKIE_SECURE = (os.getenv("OTRS_COOKIE_SECURE", "true").strip().lower()
                 not in ("0", "false", "nao", "não"))

# Rotas da API que dispensam sessão. Só o healthcheck: é o que o Uptime Kuma
# consome de fora, sem cookie nenhum, e exigir sessão aqui derrubaria o monitor
# — que passaria a alarmar justamente quando o sistema está bem.
ROTAS_LIVRES = ("saude",)

# Teto do corpo que o proxy aceita ler. Um anexo por requisição (é o que o
# `api.enviarAnexo` do front manda) mais folga para o envelope multipart. Sem
# teto, `await request.body()` punha na RAM o que viesse -- e o corpo era lido
# DEPOIS da checagem de sessão só para as rotas fechadas: a rota livre lia
# qualquer tamanho sem login nenhum.
TETO_CORPO_PROXY = TAMANHO_MAXIMO_ANEXO_BYTES + 1024 * 1024

# O que não pode existir num caminho depois de decodificado. `?` e `#`
# mudariam o parse da URL no `httpx` (viram query e fragmento), `\` é
# separador em alguns servidores, e caractere de controle não tem uso
# legítimo em rota nenhuma desta API.
_PROIBIDOS_NO_CAMINHO = frozenset("?#\\")


class CaminhoInvalido(ValueError):
    """Caminho que não se consegue normalizar com segurança. Vira 400."""

# Rotas que exigem ADMINISTRADOR. É a tradução literal do pedido: o usuário
# normal não alcança os Parâmetros do .env — onde mora a senha do OTRS. Desde a
# v1.65.0 isto é só a mensagem mais clara para as raízes mais sensíveis: quem
# decide o que o usuário comum alcança é a lista fechada `ROTAS_DO_OPERADOR`.
#
# `reconhecimentos` entra aqui porque tirar um chamado do alerta de "criado sem
# avisar ninguém" é decisão de quem responde pelo sistema: o alarme existe para
# forçar o aviso manual quando o WhatsApp falha, e qualquer usuário podendo
# apagá-lo esvaziaria a função dele. É também por isso que a rota tem raiz
# própria em vez de morar sob `/notificacoes` — a checagem abaixo casa pelo
# PRIMEIRO segmento, e reaproveitar aquela raiz trancaria a aba inteira, hoje
# liberada para todo mundo que entrou.
PREFIXOS_ADMIN = ("config", "reconhecimentos")

# O QUE O USUÁRIO COMUM ALCANÇA (v1.65.0): as abas Troca de Postes, Agendados e
# Histórico, e nada mais. É uma lista FECHADA de (método, caminho) de propósito:
# rota nova da API nasce proibida para ele, em vez de nascer aberta esperando
# alguém lembrar de bloquear — o mesmo defeito que deixou a API exposta até a
# v1.41.3. Esconder abas no React é cortesia; quem recusa é este portão.
#
# O que fica de fora, e por quê:
#   - PUT/DELETE em `agendamentos/{id}`: ele não remarca nem cancela direto,
#     PEDE (`agendamentos/{id}/pedidos`), e um admin aprova;
#   - aprovar/recusar pedido: só admin;
#   - `fechamentos`, `notificacoes`, `cidades/{empresa}`, `changelog`: abas de
#     admin. `notificacoes/enviadas` traz telefone, e a aba Histórico já trata
#     a recusa como "não disponível".
_ID = r"\d+"
ROTAS_DO_OPERADOR = (
    ("GET", "cidades"),
    # A Uai Telecom no formulário (v1.67.0): para onde vai cada empresa e a
    # lista de responsáveis do FlowISP. As duas só leem.
    ("GET", "destinos"),
    ("GET", "flowisp/responsaveis"),
    ("GET", "horario/leitura"),
    ("POST", "anexos"),
    ("POST", "execucoes"),
    ("GET", "execucoes"),
    ("GET", rf"execucoes/{_ID}"),
    ("GET", "agendamentos"),
    ("POST", "agendamentos"),
    ("GET", rf"agendamentos/{_ID}"),
    ("POST", rf"agendamentos/{_ID}/executar"),
    ("POST", rf"agendamentos/{_ID}/reabrir"),
    ("POST", rf"agendamentos/{_ID}/pedidos"),
    ("GET", "pedidos-de-alteracao"),
    ("GET", "status"),
    ("POST", "status/atualizar"),
    ("GET", "historico"),
)


def operador_alcanca(metodo, caminho):
    """O caminho JÁ NORMALIZADO casa inteiro com alguma rota da lista?"""
    return any(m == metodo and re.fullmatch(p, caminho) for m, p in ROTAS_DO_OPERADOR)


def normalizar_caminho(caminho):
    """Colapsa `.`, `..` e barras repetidas ANTES de decidir a permissão.

    Sem isto, a decisão de segurança olhava um caminho e a requisição ia para
    OUTRO. O `httpx` normaliza os segmentos de ponto ao montar a URL final
    (medido: `/saude/../config` sai como `/config`), então
    `GET /api/saude/../config` era classificado por `saude` — rota LIVRE — e
    chegava em `/config` **sem sessão nenhuma**, com o `X-API-Key` e o
    `X-Painel-Token` já injetados. Valia para escrita também:
    `POST /api/saude/../execucoes` abria chamado real no OTRS para qualquer
    visitante, que é exatamente a exposição que o portão da v1.42.0 fechou.
    A variante `%2e%2e` chega aqui já decodificada pelo servidor ASGI, então
    filtrar a string crua não bastaria.

    Duas outras formas do mesmo furo: `/api//config` (segmento vazio) fazia
    `raiz` virar `""`, escapando da checagem de admin, e `/api/x/../config`
    dava a um operador comum o caminho para os Parâmetros do `.env`.

    Normalizar (em vez de recusar) mantém o comportamento de sempre para
    caminho legítimo: é a MESMA regra do RFC 3986 que o `httpx` aplicaria
    adiante, só que agora quem autoriza e quem envia olham o mesmo caminho.

    CODIFICAÇÃO DUPLA (16/10/2026). O ASGI decodifica UMA vez, então
    `%252e%252e` chegava aqui como o texto `%2e%2e` -- que o laço abaixo não
    reconhece como `..`. A raiz ficava `saude`, a rota era tratada como livre
    e os dois segredos iam junto. Medido: a API devolve 404 para
    `/saude/%2e%2e/config`, porque o Starlette não colapsa `..` depois de
    decodificar -- então hoje isso não alcança `/config`. Mas isso é SORTE,
    não desenho: bastaria uma rota com `{path}` ou um proxy reverso que
    normalize para virar comprometimento total. Decodificar até estabilizar
    fecha a classe inteira, e não só a instância medida.
    """
    for _ in range(3):
        decodificado = unquote(caminho)
        if decodificado == caminho:
            break
        caminho = decodificado
    else:
        if unquote(caminho) != caminho:
            # Três camadas de codificação não têm uso legítimo aqui.
            raise CaminhoInvalido("codificação aninhada demais")
    if any(c in _PROIBIDOS_NO_CAMINHO or ord(c) < 32 or ord(c) == 127
           for c in caminho):
        raise CaminhoInvalido("caractere proibido no caminho")
    partes = []
    for parte in caminho.split("/"):
        if parte in ("", "."):
            continue
        if parte == "..":
            if partes:
                partes.pop()      # ".." antes da raiz não sobe: some, como no RFC
            continue
        partes.append(parte)
    normalizado = "/".join(partes)
    # Barra final é significativa para o roteador da API (redirect_slashes):
    # preservá-la mantém a resposta igual à de antes desta correção.
    if normalizado and caminho.endswith(("/", "/.", "/..")):
        normalizado += "/"
    return normalizado

app = FastAPI(
    title="BotOTRSPostes — front",
    description="Serve o React, autentica a sessão e faz proxy para a API interna.",
    version=VERSAO,
)


# CABEÇALHOS DE SEGURANÇA (v1.61.0). O site é público e tem telas de admin
# (configuração, usuários), e não mandava nenhum: sem `frame-ancestors`, outra
# página podia embutir o painel e coletar cliques (clickjacking); sem CSP, um
# único XSS leria a tela inteira.
#
# A CSP é estrita porque o bundle CABE nela, verificado: nenhum script inline,
# nenhuma fonte, imagem ou API externa (só strings de namespace SVG e um link do
# Maps que é `href`, não requisição). `style-src 'unsafe-inline'` é o único
# afrouxamento: o React escreve `style="width: 40%"` na barra de progresso, e
# atributo de estilo inline cai nessa diretiva.
_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
# O Swagger carrega o JS de uma CDN, e a CSP o deixaria em branco. As telas de
# documentação ficam de fora SÓ da CSP — os demais cabeçalhos valem nelas.
_SEM_CSP = ("/docs", "/redoc", "/api/docs", "/api/redoc")


def _cabecalhos_de_seguranca(caminho):
    cabecalhos = {
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "same-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
        "X-Frame-Options": "DENY",   # o `frame-ancestors` acima, para navegador antigo
    }
    if not caminho.startswith(_SEM_CSP):
        cabecalhos["Content-Security-Policy"] = _CSP
    # HSTS só com o cookie `Secure` ligado: é o sinal de que o acesso É por
    # https. Sem `includeSubDomains`, de propósito — o domínio hospeda outros
    # serviços (o Kuma, entre eles), e um HSTS que alcance irmãos é difícil de
    # desfazer.
    if COOKIE_SECURE:
        cabecalhos["Strict-Transport-Security"] = "max-age=15552000"
    return cabecalhos


class CabecalhosDeSeguranca:
    """Middleware ASGI PURO, e não `BaseHTTPMiddleware`: este último reembrulha o
    corpo da requisição, e o proxy lê o corpo em fluxo para impor o teto de
    tamanho. Acrescentar cabeçalho na resposta não precisa disso."""

    def __init__(self, aplicacao):
        self.aplicacao = aplicacao

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.aplicacao(scope, receive, send)
            return
        caminho = scope.get("path", "")

        async def enviar(mensagem):
            if mensagem["type"] == "http.response.start":
                cabecalhos = MutableHeaders(scope=mensagem)
                for nome, valor in _cabecalhos_de_seguranca(caminho).items():
                    # Não sobrescreve o que a rota definiu de propósito.
                    if nome not in cabecalhos:
                        cabecalhos[nome] = valor
            await send(mensagem)

        await self.aplicacao(scope, receive, enviar)


app.add_middleware(CabecalhosDeSeguranca)


def _token():
    return (os.getenv("OTRS_API_TOKEN") or "").strip()


def _painel_token():
    """Segredo de máquina que o proxy injeta no lugar da senha digitada.

    Até a v1.42.0 as rotas de configuração exigiam a senha do painel DIGITADA a
    cada sessão de navegador — uma segunda senha, além do login. Com papéis, quem
    decide se pode configurar é o papel do usuário autenticado, verificado aqui;
    o segundo segredo continua existindo (a convenção do `CLAUDE.md` de nunca
    juntar os dois níveis segue valendo), só deixou de ser humano.

    Mesma assimetria do `X-API-Key`: injetado aqui, nunca sai do servidor.
    """
    return (ConfigManager().get("OTRS_PAINEL_TOKEN") or "").strip()


def sessao_atual(request: Request):
    """Usuário da sessão, ou None. Lê o cookie e valida no BANCO.

    Validar no banco a cada requisição é o que dá revogação real: excluir um
    usuário ou fazer logout derruba o acesso na hora, sem esperar o cookie
    vencer.
    """
    return u.validar_sessao(request.cookies.get(COOKIE))


def exigir_sessao(request: Request):
    usuario = sessao_atual(request)
    if not usuario:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Faça login para continuar.")
    return usuario


def exigir_admin(request: Request):
    usuario = exigir_sessao(request)
    if usuario["papel"] != u.PAPEL_ADMIN:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Só um administrador pode fazer isso.",
        )
    return usuario


@app.api_route("/api/{caminho:path}",
               methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def proxy(caminho: str, request: Request):
    """Repassa para a API interna, injetando o token — SE houver sessão válida.

    Este `if` é a proteção inteira do sistema, e o motivo de o login ficar aqui
    em vez de só na tela do React. O proxy injeta o `X-API-Key`; enquanto isso
    era feito para qualquer requisição que chegasse, ele funcionava como um
    injetor de token universal — e depois que o sistema foi publicado na
    internet, isso significava que qualquer pessoa abria chamado real no OTRS.
    Verificado de fora antes desta mudança: `POST /api/agendamentos` respondia
    201. Esconder botões no front não resolveria nada: `curl` não vê botão.
    """
    # Normaliza ANTES de qualquer decisão: quem autoriza e quem envia têm que
    # olhar exatamente o mesmo caminho — ver `normalizar_caminho`.
    try:
        caminho = normalizar_caminho(caminho)
    except CaminhoInvalido as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Caminho inválido: {e}.")
    raiz = caminho.split("/")[0]
    # LIVRE É EXATO E SÓ LEITURA. Antes bastava o primeiro segmento ser
    # `saude`, em qualquer método -- e é a raiz que a travessia por ponto
    # sequestrava. O Kuma faz um GET em `/api/saude` e nada mais; tudo que
    # não for exatamente isso passa pelo portão.
    livre = caminho in ROTAS_LIVRES and request.method == "GET"
    if not livre:
        usuario = exigir_sessao(request)
        if raiz in PREFIXOS_ADMIN and usuario["papel"] != u.PAPEL_ADMIN:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Só um administrador pode alterar os parâmetros do sistema.",
            )
        if (usuario["papel"] != u.PAPEL_ADMIN
                and not operador_alcanca(request.method, caminho)):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Seu usuário não tem acesso a isto. Fale com um administrador.",
            )

    destino = f"/{caminho}"

    # Só o essencial é repassado: `host` quebraria o roteamento e
    # `content-length` fica errado se o corpo for reconstruído.
    cabecalhos = {
        k: v for k, v in request.headers.items()
        if k.lower() in ("content-type", "accept")
    }
    # OS SEGREDOS SÓ VÃO COM SESSÃO. A rota livre não precisa de nenhum dos
    # dois (a API responde `/saude` sem token), e injetá-los em requisição
    # anônima fazia a segurança depender de nenhuma rota da API colapsar
    # `..` -- ver `normalizar_caminho`.
    if not livre:
        # QUEM está agindo, para a API registrar. Escrito AQUI, depois do
        # portão, com o nome que o banco devolveu para a sessão: o navegador
        # não o escolhe (só `content-type` e `accept` passam do que ele manda).
        cabecalhos["X-Usuario-Sessao"] = usuario["usuario"]
        # E o PAPEL, pela mesma via: a API usa como segunda camada (operador
        # não remarca direto, não abre notificação). Vem do banco, não do
        # navegador.
        cabecalhos["X-Usuario-Papel"] = usuario["papel"]
        if _token():
            cabecalhos["X-API-Key"] = _token()
        # O segundo segredo das rotas de configuração, injetado como o token:
        # só chega aqui quem já passou pelo portão acima.
        if _painel_token():
            cabecalhos["X-Painel-Token"] = _painel_token()

    # Corpo lido em pedaços e com teto, DEPOIS do portão: sem sessão, a
    # requisição já morreu com 401 sem ter posto um byte na RAM.
    declarado = request.headers.get("content-length", "")
    if declarado.isdigit() and int(declarado) > TETO_CORPO_PROXY:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            "Corpo maior que o limite aceito.")
    pedacos, lidos = [], 0
    async for pedaco in request.stream():
        lidos += len(pedaco)
        if lidos > TETO_CORPO_PROXY:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                                "Corpo maior que o limite aceito.")
        pedacos.append(pedaco)
    corpo = b"".join(pedacos)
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


# ============================================================ sessão e login
#
# Estas rotas vivem AQUI, e não na `api.py`, de propósito: a API escuta em
# 127.0.0.1 e se autentica por token, para integrações; sessão de navegador é
# assunto do front. É a mesma separação que já existia — API = token, front =
# sessão — só que agora a sessão existe de verdade.
class Credenciais(BaseModel):
    usuario: str
    senha: str
    lembrar: bool = False


class NovoUsuario(BaseModel):
    usuario: str
    senha: str
    papel: str = u.PAPEL_OPERADOR


class NovaSenha(BaseModel):
    senha: str = Field(min_length=8)


def _por_cookie(resposta, token, expira):
    """Grava o cookie de sessão com as três proteções que importam.

    `httponly` é a que mais vale: sem ela, um XSS leria o token com uma linha de
    JavaScript. `samesite=lax` corta CSRF de outros sites. `secure` restringe a
    HTTPS — ver `COOKIE_SECURE` para o porquê de ser configurável.
    """
    resposta.set_cookie(
        COOKIE, token, httponly=True, samesite="lax", secure=COOKIE_SECURE,
        max_age=int((expira - u.agora_br()).total_seconds()), path="/",
    )
    return resposta


@app.post("/auth/login", tags=["sessão"])
def login(dados: Credenciais):
    try:
        usuario = u.autenticar(dados.usuario, dados.senha)
    except u.UsuarioBloqueado as e:
        # 429 e não 401: a tela precisa saber que é bloqueio, senão a pessoa
        # fica tentando às cegas com a senha certa.
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            f"Tentativas demais. Tente de novo após {e.ate[11:16]}.")
    if not usuario:
        # Mensagem única para senha errada E usuário inexistente: dizer qual dos
        # dois falhou entrega metade da credencial a quem está tentando.
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuário ou senha incorretos.")

    token, expira = u.criar_sessao(usuario["id"], lembrar=dados.lembrar)
    logger.info(f"[auth] '{usuario['usuario']}' entrou (lembrar={dados.lembrar}).")
    return _por_cookie(
        JSONResponse({"usuario": usuario["usuario"], "papel": usuario["papel"]}),
        token, expira,
    )


@app.post("/auth/logout", tags=["sessão"])
def logout(request: Request):
    """Encerra no SERVIDOR, não só apaga o cookie — senão o token copiado
    continuaria valendo até vencer."""
    u.encerrar_sessao(request.cookies.get(COOKIE))
    resposta = JSONResponse({"ok": True})
    resposta.delete_cookie(COOKIE, path="/")
    return resposta


@app.get("/auth/eu", tags=["sessão"])
def quem_sou(request: Request):
    """Quem está logado. É o que a tela chama no arranque para decidir entre
    mostrar o login ou o sistema — e o que faz o "lembrar-me" funcionar."""
    usuario = sessao_atual(request)
    if not usuario:
        # 200 com `autenticado: false` em vez de 401: esta rota é a PERGUNTA
        # "estou logado?", e um 401 aqui viraria erro no console a cada carga
        # de página de quem ainda não entrou.
        return {"autenticado": False, "ha_usuarios": u.contar_usuarios() > 0}
    return {
        "autenticado": True, "usuario": usuario["usuario"], "papel": usuario["papel"],
        "admin": usuario["papel"] == u.PAPEL_ADMIN, "ha_usuarios": True,
    }


@app.post("/auth/senha", tags=["sessão"])
def trocar_minha_senha(dados: NovaSenha, request: Request):
    """Qualquer um troca a PRÓPRIA senha. Derruba as sessões, inclusive esta."""
    usuario = exigir_sessao(request)
    try:
        u.trocar_senha(usuario["id"], dados.senha)
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    resposta = JSONResponse({"ok": True, "reentrar": True})
    resposta.delete_cookie(COOKIE, path="/")
    return resposta


@app.get("/auth/usuarios", tags=["sessão"])
def listar_usuarios(request: Request):
    exigir_admin(request)
    return u.listar_usuarios()


@app.post("/auth/usuarios", status_code=status.HTTP_201_CREATED, tags=["sessão"])
def criar_usuario(dados: NovoUsuario, request: Request):
    quem = exigir_admin(request)
    try:
        ident = u.criar_usuario(dados.usuario, dados.senha, dados.papel)
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    logger.info(f"[auth] '{quem['usuario']}' criou o usuário '{dados.usuario}'.")
    return u.obter_usuario(ident)


@app.delete("/auth/usuarios/{usuario_id}", tags=["sessão"])
def excluir_usuario(usuario_id: int, request: Request):
    quem = exigir_admin(request)
    try:
        u.excluir_usuario(usuario_id)
    except ValueError as e:
        # 409: não é erro de digitação do cliente, é uma regra do sistema
        # ("é o último administrador") que a tela precisa mostrar como está.
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    logger.info(f"[auth] '{quem['usuario']}' excluiu o usuário #{usuario_id}.")
    return {"ok": True}


@app.post("/auth/usuarios/{usuario_id}/senha", tags=["sessão"])
def redefinir_senha(usuario_id: int, dados: NovaSenha, request: Request):
    """Admin redefine a senha de outro — o caminho para quem esqueceu a sua."""
    quem = exigir_admin(request)
    try:
        u.trocar_senha(usuario_id, dados.senha)
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    logger.info(f"[auth] '{quem['usuario']}' redefiniu a senha do usuário #{usuario_id}.")
    return {"ok": True}


@app.get("/saude-front")
def saude_front():
    """Health check DESTE processo — não confundir com o /saude do sistema."""
    return {"ok": True, "dist_presente": os.path.isdir(DIST), "api_interna": API_INTERNA}


class AssetsComCache(StaticFiles):
    """`/assets` com cache longo — os nomes têm hash, então é seguro.

    O Vite gera `index-<hash>.js`: mudou o conteúdo, mudou o nome. Isso torna
    `immutable` correto, e não otimista — o navegador nunca precisa revalidar,
    porque um arquivo com aquele nome jamais muda. Sem isto, cada visita
    revalida o bundle inteiro à toa.

    NÃO vale para o `index.html`, que mantém o nome entre versões: ele fica de
    fora deste mount e continua sem cache longo, senão um deploy novo não
    chegaria ao navegador de ninguém.
    """

    def file_response(self, *args, **kwargs):
        resposta = super().file_response(*args, **kwargs)
        resposta.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resposta


ROBOTS = "User-agent: *\nDisallow: /\n"


if os.path.isdir(DIST):
    app.mount("/assets", AssetsComCache(directory=os.path.join(DIST, "assets")), name="assets")

    @app.get("/robots.txt", include_in_schema=False)
    def robots():
        """Ferramenta interna: nada aqui deve ser indexado.

        Sem esta rota o SPA respondia o `index.html` para `/robots.txt` — um
        HTML onde o rastreador espera texto, que é o que o Lighthouse acusava
        como "robots.txt inválido, 13 erros". O `Disallow` é a intenção real:
        a nota de SEO baixa aqui é o comportamento CERTO.
        """
        return Response(content=ROBOTS, media_type="text/plain")

    _DIST_REAL = os.path.realpath(DIST)

    @app.get("/{caminho:path}")
    def spa(caminho: str):
        """Devolve o index.html para qualquer rota — é uma página só.

        Arquivo real (favicon, etc.) é servido direto; o resto cai no index,
        senão recarregar numa sub-rota daria 404.

        `caminho` vem direto da URL, então pode trazer `..` (literal ou
        percent-encoded, tipo `%2e%2e`) tentando escapar de `web/dist/` e ler
        qualquer arquivo do servidor — inclusive o `.env` com as credenciais do
        OTRS. `os.path.join` sozinho não impede isso; por isso o `realpath`
        seguido de conferir que o resultado continua DENTRO de `DIST`, o mesmo
        padrão de contenção que `core/arquivos.py` usa para anexo.
        """
        arquivo = os.path.realpath(os.path.join(DIST, caminho))
        dentro_do_dist = arquivo == _DIST_REAL or arquivo.startswith(_DIST_REAL + os.sep)
        if caminho and dentro_do_dist and os.path.isfile(arquivo):
            return FileResponse(arquivo)
        # `no-cache` no index: ele guarda os nomes com hash dos assets, então um
        # index velho em cache apontaria para o bundle antigo e o deploy não
        # chegaria ao navegador — exatamente o problema que a v1.38.0 passou a
        # denunciar na tela.
        return FileResponse(os.path.join(DIST, "index.html"),
                            headers={"Cache-Control": "no-cache"})
else:
    logger.warning(f"[web] {DIST} não existe — rode `npm run build` em web/ e envie o dist/.")
