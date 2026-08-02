"""API HTTP do BotOTRSPostes (FastAPI).

Terceiro ponto de entrada do sistema, ao lado do `app.py` (Streamlit) e do
`executor_main.py`. Todos consomem o mesmo `core/`, então não existe lógica
duplicada aqui — esta camada só traduz HTTP para chamadas do núcleo.

    uvicorn api:app --host 127.0.0.1 --port 4600

Serve de base para um front em React e para integrações (por exemplo, criar um
agendamento a partir do e-mail da CEMIG, sem digitação).

**Segurança**: as rotas que ESCREVEM exigem `OTRS_API_TOKEN` configurado no
`.env` e o cabeçalho `X-API-Key` batendo. Sem token, escrita fica desligada —
melhor recusar do que abrir por omissão. Leitura é livre, então suba escutando
em `127.0.0.1` enquanto não houver necessidade de expor.
"""
import hmac
import logging
import os
from datetime import date, datetime
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Header, status
from pydantic import BaseModel, Field

from core import (CIDADES_POR_EMPRESA, FUSO_BRASIL, agora_br,
                  cancelar_agendamento, configurar_logging, criar_agendamento,
                  extrair_primeiro_horario, listar_agendamentos,
                  listar_chamados_historico, obter_agendamento,
                  obter_regiao_cidade, sugerir_agendamento, validar_dados)

configurar_logging(console=True)   # para `docker logs otrs_api` ser útil
logger = logging.getLogger(__name__)

app = FastAPI(
    title="BotOTRSPostes",
    description="Abertura e agendamento de chamados de troca de postes no OTRS.",
    version="1.20.0",
)


# ---------------------------------------------------------------- segurança
def exigir_permissao_de_escrita(x_api_key: Optional[str] = Header(default=None)):
    """Protege as rotas que alteram estado: token obrigatório, sem exceção.

    A primeira versão liberava escrita quando a origem fosse localhost. Isso é
    falsa segurança: atrás de um proxy reverso — que é como este sistema é
    publicado — `request.client.host` mostra o IP do PROXY, e todo mundo
    passaria a ser "localhost". Exigir o token sempre é simples e não depende
    de como a requisição chegou.

    Sem `OTRS_API_TOKEN` configurado, escrita fica desligada e a resposta diz o
    que fazer — melhor que abrir por omissão.
    """
    token = (os.getenv("OTRS_API_TOKEN") or "").strip()
    if not token:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Escrita desabilitada: configure OTRS_API_TOKEN no .env para liberar.",
        )
    if not x_api_key or not hmac.compare_digest(x_api_key, token):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "X-API-Key ausente ou inválido.")


# ---------------------------------------------------------------- modelos
class NovoAgendamento(BaseModel):
    empresa: str = Field(examples=["OnNet"])
    cidade: str = Field(examples=["Patos de Minas"])
    data_obra: date = Field(description="Data da troca de postes")
    assunto: str = Field(min_length=5, max_length=200)
    localizacao: str = Field(description="Link ou coordenadas", min_length=1)
    horario: str = Field(default="", description="Texto livre da notificação, ex. '08:00 às 17:00'")
    qtd_postes: str = Field(default="Não informada")
    texto: str = Field(default="")
    executar_em: Optional[datetime] = Field(
        default=None,
        description="Quando criar o chamado. Omitido = D-1 da obra, na hora lida do horário.",
    )
    enviar_whatsapp: bool = False


class RespostaAgendamento(BaseModel):
    id: int
    status: str
    executar_em: datetime
    data_obra: Optional[str]
    empresa: Optional[str]
    cidade: Optional[str]
    regiao: Optional[str]
    assunto: Optional[str]
    anexos: int
    enviar_whatsapp: bool
    chamado_pai: Optional[str] = None
    chamado_filho: Optional[str] = None
    ultimo_erro: Optional[str] = None


def _para_resposta(ag: dict) -> RespostaAgendamento:
    import json
    dados = json.loads(ag["dados_json"])
    return RespostaAgendamento(
        id=ag["id"],
        status=ag["status"],
        executar_em=datetime.fromisoformat(ag["executar_em"]),
        data_obra=ag.get("data_obra"),
        empresa=dados.get("empresa"),
        cidade=dados.get("cidade"),
        regiao=dados.get("regiao"),
        assunto=dados.get("assunto"),
        anexos=len(json.loads(ag.get("arquivos_json") or "[]")),
        enviar_whatsapp=bool(ag.get("enviar_whats")),
        chamado_pai=ag.get("chamado_pai"),
        chamado_filho=ag.get("chamado_filho"),
        ultimo_erro=ag.get("ultimo_erro"),
    )


# ---------------------------------------------------------------- leitura
@app.get("/saude", tags=["infra"])
def saude():
    """Health check — serve para o Uptime Kuma apontar aqui."""
    abertos = listar_agendamentos(somente_abertos=True)
    vencidos = [a for a in abertos
                if datetime.fromisoformat(a["executar_em"]) < agora_br()]
    return {
        "ok": True,
        "agora": agora_br().isoformat(timespec="seconds"),
        "agendamentos_abertos": len(abertos),
        "agendamentos_vencidos": len(vencidos),
    }


@app.get("/cidades", tags=["dados de apoio"])
def cidades(empresa: Optional[str] = None):
    """Mapa cidade → regional. Um front precisa disso para montar o formulário."""
    if empresa:
        if empresa not in CIDADES_POR_EMPRESA:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Empresa '{empresa}' não existe.")
        return {empresa: CIDADES_POR_EMPRESA[empresa]}
    return CIDADES_POR_EMPRESA


@app.get("/horario/leitura", tags=["dados de apoio"])
def leitura_de_horario(texto: str):
    """Expõe o parsing do horário livre — útil para pré-visualizar no front."""
    lido = extrair_primeiro_horario(texto, padrao=None)
    return {"texto": texto, "horario_lido": lido,
            "usado": lido or extrair_primeiro_horario(texto)}


@app.get("/agendamentos", response_model=list[RespostaAgendamento], tags=["agendamentos"])
def listar(somente_abertos: bool = True):
    return [_para_resposta(a) for a in listar_agendamentos(somente_abertos=somente_abertos)]


@app.get("/agendamentos/{ag_id}", response_model=RespostaAgendamento, tags=["agendamentos"])
def obter(ag_id: int):
    ag = obter_agendamento(ag_id)
    if not ag:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Agendamento {ag_id} não existe.")
    return _para_resposta(ag)


@app.get("/historico", tags=["histórico"])
def historico(limite: int = 50):
    return listar_chamados_historico()[:limite]


# ---------------------------------------------------------------- escrita
@app.post("/agendamentos", response_model=RespostaAgendamento,
          status_code=status.HTTP_201_CREATED, tags=["agendamentos"],
          dependencies=[Depends(exigir_permissao_de_escrita)])
def agendar(novo: NovoAgendamento):
    """Cria um agendamento. Sem `executar_em`, sugere D-1 da obra.

    Não abre chamado na hora: quem dispara é o executor, quando chegar a data.
    Criar imediatamente levaria 2-4 minutos de Selenium e não cabe numa
    requisição HTTP — por isso não existe rota para isso.
    """
    regiao = obter_regiao_cidade(novo.empresa, novo.cidade)
    dados = {
        "empresa": novo.empresa, "cidade": novo.cidade, "regiao": regiao,
        "data": novo.data_obra.strftime("%d/%m/%Y"), "assunto": novo.assunto,
        "localizacao": novo.localizacao, "horario": novo.horario,
        "qtd_postes": novo.qtd_postes, "texto": novo.texto,
    }

    erros = validar_dados(dados)
    if erros:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "; ".join(erros))

    quando = novo.executar_em
    if quando is None:
        data_sug, hora_sug, _ = sugerir_agendamento(novo.data_obra, novo.horario)
        quando = datetime.combine(data_sug, hora_sug)
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=FUSO_BRASIL)

    if quando <= agora_br():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"executar_em precisa ser no futuro (recebido {quando.isoformat()}, "
            f"agora {agora_br().isoformat(timespec='seconds')}).",
        )

    ag_id = criar_agendamento(quando, dados, [], novo.enviar_whatsapp, dados["data"])
    logger.info(f"[api] agendamento #{ag_id} criado para {novo.cidade} ({novo.empresa})")
    return _para_resposta(obter_agendamento(ag_id))


@app.delete("/agendamentos/{ag_id}", tags=["agendamentos"],
            dependencies=[Depends(exigir_permissao_de_escrita)])
def cancelar(ag_id: int):
    ag = obter_agendamento(ag_id)
    if not ag:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Agendamento {ag_id} não existe.")
    if not cancelar_agendamento(ag_id):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Agendamento {ag_id} já está encerrado (status '{ag['status']}').",
        )
    logger.info(f"[api] agendamento #{ag_id} cancelado")
    return {"id": ag_id, "status": "cancelado"}
