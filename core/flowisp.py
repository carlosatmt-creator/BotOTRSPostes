"""Cliente do FlowISP, o sistema de tarefas da Uai Telecom (v1.67.0).

Diferente do OTRS, o FlowISP tem uma API JSON por trás da tela (front Next.js
falando com o mesmo domínio), e por isso aqui NÃO há navegador: uma tarefa sai
em ~1-2s, contra ~70s de Selenium, e não quebra quando muda um seletor.

O contrato foi lido do próprio front em 02/12/2026, sem criar nada:

    POST /tasks                     {title, description, teamId, typeId,
                                     priority, dueDate, source}   -> {id, ...}
    POST /tasks/{id}/assignees      {userId}          (um por responsável)
    POST /attachments/upload?taskId={id}   multipart, campo "file" (um por vez)
    GET  /teams                     [{id, name}]
    GET  /sla/types?teamId={id}     [{id, name}]      (os "tipos de serviço")
    GET  /teams/{id}/members        [{id, name, email, avatarUrl}]
    GET  /tasks                     [{id, title, status, ...}]

    login: corpo {email, password} (esquema `LoginDtoSchema` do front).

**A ROTA do login não foi vista** — a página de login redireciona quem já está
logado, e não se desloga a conta de ninguém para olhar. `/auth/login` segue a
convenção do resto da API (`/auth/me` existe) e é conferida na primeira tarefa
real, com o dono acompanhando. Se estiver errada, o erro diz exatamente isso.

Duas regras que não podem cair:

- **Time e tipo de serviço são escolhidos pelo NOME**, nunca por UUID fixo no
  código. É a lição do OTRS (convenção 5): contar setas e fixar posição quebrou
  calado quando a lista mudou. Nome que não existe é erro com o nome no texto.
- **Depois que o `POST /tasks` respondeu, nada mais levanta.** A tarefa existe;
  responsável ou anexo que falhar vira AVISO no resultado. Levantar ali faria o
  executor marcar erro, alguém reabrir, e nasceria uma segunda tarefa igual — o
  chamado duplicado que o resto do sistema inteiro existe para impedir. Pelo
  mesmo motivo, se o próprio `POST /tasks` cair por rede (o servidor pode ter
  gravado e a resposta se perdido), o erro é `TalvezCriou`, que manda conferir
  no FlowISP antes de reabrir.
"""
import logging
import os
import threading
import time as _relogio
from datetime import datetime

import requests

logger = logging.getLogger("OTRSRobot")

FLOWISP_URL_PADRAO = "https://flowisp.uaitelecom.com.br"
ROTA_LOGIN = "/auth/login"            # a confirmar na primeira tarefa real

# Decisões do dono do sistema, 02/12/2026.
TIME_PADRAO = "INFRA"
TIPO_PADRAO = "Troca de Poste"        # NÃO "Troca de Poste Global": é o que as
                                      # tarefas criadas à mão até hoje usam
PRIORIDADE_PADRAO = "normal"
# Quem a tela já traz marcado. É sugestão, não regra: o operador desmarca e
# escolhe outro. Pelo NOME, como o time e o tipo — quem não estiver no time
# simplesmente não vem marcado.
RESPONSAVEIS_PADRAO = ("Douglas Batista",)

# Quanto tempo a lista de responsáveis vale na memória da API. A lista muda
# quando alguém entra ou sai do time INFRA, coisa de semanas; sem o cache, cada
# formulário aberto seria um login no FlowISP com a conta do dono.
CACHE_RESPONSAVEIS_S = 600

TIMEOUT_PADRAO_S = 20


class ErroFlowISP(Exception):
    """Falha ANTES de a tarefa existir. Reabrir é seguro."""


class LoginRecusado(ErroFlowISP):
    """E-mail ou senha recusados (ou rota de login diferente da esperada)."""


class ErroDeRede(ErroFlowISP):
    """Sem resposta (timeout, conexão) ou 5xx. Nas consultas, reabrir é seguro;
    no `POST /tasks`, vira `TalvezCriou`."""


class TalvezCriou(Exception):
    """O `POST /tasks` caiu sem resposta: a tarefa PODE existir.

    Não herda de `ErroFlowISP` de propósito: quem trata "reabrir é seguro" não
    pode pegar este junto.
    """


def prazo_iso(data_br):
    """'15/12/2026' -> '2026-12-15', que é o que o campo de data do front manda."""
    return datetime.strptime((data_br or "").strip(), "%d/%m/%Y").strftime("%Y-%m-%d")


def _lista(corpo):
    """A API devolve lista pura; aceita também um envelope `{data: [...]}`."""
    if isinstance(corpo, list):
        return corpo
    if isinstance(corpo, dict):
        for chave in ("data", "items", "results"):
            if isinstance(corpo.get(chave), list):
                return corpo[chave]
    return []


class ClienteFlowISP:
    """Uma sessão autenticada no FlowISP. Use como `with ClienteFlowISP(...)`.

    `sessao` existe para o teste injetar um dublê; em produção é uma
    `requests.Session`, que guarda o cookie do login entre as chamadas.
    """

    def __init__(self, url, email, senha, timeout=TIMEOUT_PADRAO_S, sessao=None):
        self.url = (url or FLOWISP_URL_PADRAO).rstrip("/")
        self.email = (email or "").strip()
        self._senha = senha or ""
        self.timeout = timeout
        self.sessao = sessao if sessao is not None else requests.Session()
        self.autenticado = False

    @classmethod
    def da_config(cls, config, sessao=None):
        return cls(config.get("FLOWISP_URL") or FLOWISP_URL_PADRAO,
                   config.get("FLOWISP_EMAIL"), config.get("FLOWISP_SENHA"),
                   sessao=sessao)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        try:
            self.sessao.close()
        except Exception:
            pass
        return False

    # ------------------------------------------------------------ transporte
    def _pedir(self, metodo, rota, esperado=(200, 201), **kw):
        try:
            resp = self.sessao.request(metodo, self.url + rota, timeout=self.timeout, **kw)
        except requests.RequestException as e:
            raise ErroDeRede(f"O FlowISP não respondeu em {metodo} {rota} "
                             f"({type(e).__name__}).") from None
        if resp.status_code >= 500:
            raise ErroDeRede(f"O FlowISP falhou ({resp.status_code}) em {metodo} {rota}: "
                             f"{_mensagem(resp)}")
        if resp.status_code in (401, 403):
            raise LoginRecusado(f"O FlowISP recusou o acesso ({resp.status_code}) em {rota}.")
        if resp.status_code not in esperado:
            raise ErroFlowISP(f"O FlowISP respondeu {resp.status_code} em {metodo} {rota}: "
                              f"{_mensagem(resp)}")
        if not resp.content:
            return None
        try:
            return resp.json()
        except ValueError:
            raise ErroFlowISP(f"O FlowISP respondeu algo que não é JSON em {rota}.")

    def entrar(self):
        if not self.email or not self._senha:
            raise LoginRecusado("Cadastre o e-mail e a senha do FlowISP em Configurações.")
        try:
            corpo = self._pedir("POST", ROTA_LOGIN,
                                json={"email": self.email, "password": self._senha},
                                esperado=(200, 201, 204))
        except ErroFlowISP as e:
            if isinstance(e, LoginRecusado):
                raise LoginRecusado("O FlowISP recusou o e-mail ou a senha.") from None
            raise LoginRecusado(f"Login no FlowISP falhou: {e}") from None
        # Se o login devolver um token no corpo, ele vai no cabeçalho; se a
        # sessão for por cookie, a `requests.Session` já o guardou. Os dois
        # caminhos existem porque a resposta do login só se confirma na
        # primeira tarefa real (ver o topo do módulo).
        if isinstance(corpo, dict):
            token = corpo.get("accessToken") or corpo.get("access_token") or corpo.get("token")
            if isinstance(token, str) and token:
                self.sessao.headers["Authorization"] = f"Bearer {token}"
        self.autenticado = True
        return self

    def _garantir_login(self):
        if not self.autenticado:
            self.entrar()

    # ------------------------------------------------------------ consultas
    def time_por_nome(self, nome=TIME_PADRAO):
        self._garantir_login()
        for t in _lista(self._pedir("GET", "/teams")):
            if (t.get("name") or "").strip() == nome:
                return t["id"]
        raise ErroFlowISP(f"O time '{nome}' não existe no FlowISP.")

    def tipo_por_nome(self, time_id, nome=TIPO_PADRAO):
        self._garantir_login()
        tipos = _lista(self._pedir("GET", "/sla/types", params={"teamId": time_id}))
        for t in tipos:
            if (t.get("name") or "").strip() == nome:
                return t["id"]
        raise ErroFlowISP(f"O tipo de serviço '{nome}' não existe no time do FlowISP.")

    def membros(self, time_id):
        """[{id, nome}] do time, na ordem do FlowISP — a lista da tela."""
        self._garantir_login()
        return [{"id": m["id"], "nome": m.get("name") or m.get("email") or m["id"]}
                for m in _lista(self._pedir("GET", f"/teams/{time_id}/members"))
                if m.get("id")]

    def tarefas_com_titulo(self, titulo):
        """Ids das tarefas NÃO arquivadas e não canceladas com este título."""
        self._garantir_login()
        alvo = (titulo or "").strip()
        return [t["id"] for t in _lista(self._pedir("GET", "/tasks"))
                if (t.get("title") or "").strip() == alvo
                and not t.get("archivedAt") and t.get("status") != "canceled"]

    # ------------------------------------------------------------ criar
    def criar_tarefa(self, titulo, descricao, prazo_br, responsaveis, anexos=(),
                     time=TIME_PADRAO, tipo=TIPO_PADRAO):
        """Cria a tarefa, põe os responsáveis e anexa os arquivos.

        Devolve `{"id", "titulo", "avisos"}`. Tudo o que pode dar errado ANTES
        da tarefa existir levanta `ErroFlowISP` (reabrir é seguro); depois que
        ela existe, nada levanta — ver o topo do módulo.
        """
        responsaveis = [r for r in (responsaveis or []) if r]
        if not responsaveis:
            raise ErroFlowISP("Escolha ao menos um responsável.")
        time_id = self.time_por_nome(time)
        tipo_id = self.tipo_por_nome(time_id, tipo)
        # Responsável que não é do time é recusado ANTES de criar: sem isto a
        # tarefa nasceria e só o responsável falharia, deixando-a sem dono.
        validos = {m["id"] for m in self.membros(time_id)}
        estranhos = [r for r in responsaveis if r not in validos]
        if estranhos:
            raise ErroFlowISP(f"Responsável fora do time {time}: {', '.join(estranhos)}.")

        corpo = {"title": titulo, "description": descricao, "teamId": time_id,
                 "typeId": tipo_id, "priority": PRIORIDADE_PADRAO,
                 "dueDate": prazo_iso(prazo_br), "source": "internal"}
        try:
            tarefa = self._pedir("POST", "/tasks", json=corpo)
        except ErroDeRede as e:
            # Sem resposta ou 5xx: o servidor pode ter gravado e a resposta se
            # perdido. Um 4xx, ao contrário, é recusa — aí não há tarefa e o
            # `ErroFlowISP` segue adiante (reabrir é seguro).
            raise TalvezCriou(f"{e} A tarefa pode ter sido criada: confira no FlowISP "
                              f"antes de reabrir.") from None
        if not isinstance(tarefa, dict) or not tarefa.get("id"):
            raise TalvezCriou("O FlowISP aceitou a tarefa mas não devolveu o id. "
                              "Confira no FlowISP antes de reabrir.")
        tid = tarefa["id"]

        avisos = []
        for uid in responsaveis:
            try:
                self._pedir("POST", f"/tasks/{tid}/assignees", json={"userId": uid})
            except Exception as e:
                avisos.append(f"responsável {uid} não foi atribuído ({e})")
        for caminho in anexos or ():
            nome = os.path.basename(caminho)
            try:
                with open(caminho, "rb") as f:
                    self._pedir("POST", "/attachments/upload", params={"taskId": tid},
                                files={"file": (nome, f)})
            except Exception as e:
                avisos.append(f"anexo {nome} não foi enviado ({e})")
        return {"id": tid, "titulo": titulo, "avisos": avisos}


_cache_responsaveis = {}
_trava_cache = threading.Lock()


def limpar_cache_de_responsaveis():
    """Esquece a lista guardada. A troca de credencial pelo painel chama isto:
    a conta nova pode enxergar outro time."""
    with _trava_cache:
        _cache_responsaveis.clear()


def responsaveis_do_time(config, sessao=None, agora=_relogio.monotonic):
    """A lista que o formulário mostra: `{time, responsaveis: [{id, nome}], padrao: [ids]}`.

    SÓ LEITURA, e é por isso que pode rodar dentro de uma requisição HTTP da
    API: são três GETs (~1-2s), nada é criado. Quem cria tarefa continua sendo
    o executor. Erro levanta `ErroFlowISP` para a rota traduzir; erro não é
    guardado no cache — a próxima abertura tenta de novo.
    """
    chave = ((config.get("FLOWISP_URL") or FLOWISP_URL_PADRAO).rstrip("/"),
             (config.get("FLOWISP_EMAIL") or "").strip().lower())
    with _trava_cache:
        guardado = _cache_responsaveis.get(chave)
        if guardado and agora() - guardado[0] < CACHE_RESPONSAVEIS_S:
            return guardado[1]
    with ClienteFlowISP.da_config(config, sessao=sessao) as cliente:
        membros = cliente.membros(cliente.time_por_nome(TIME_PADRAO))
    resultado = {
        "time": TIME_PADRAO,
        "responsaveis": membros,
        "padrao": [m["id"] for m in membros if m["nome"].strip() in RESPONSAVEIS_PADRAO],
    }
    with _trava_cache:
        _cache_responsaveis[chave] = (agora(), resultado)
    return resultado


def _mensagem(resp):
    try:
        corpo = resp.json()
    except ValueError:
        return (resp.text or "")[:200]
    if isinstance(corpo, dict):
        msg = corpo.get("message") or corpo.get("error") or corpo
        return (", ".join(msg) if isinstance(msg, list) else str(msg))[:200]
    return str(corpo)[:200]
