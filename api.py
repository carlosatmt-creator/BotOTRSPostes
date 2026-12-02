"""API HTTP do BotOTRSPostes (FastAPI).

Um dos três pontos de entrada, ao lado do `executor_main.py` e do
`web_server.py`. Todos consomem o mesmo `core/`, então não existe lógica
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
import json
import logging
import os
from datetime import date, datetime, timedelta
from typing import Literal, Optional

from fastapi import (Depends, FastAPI, File, HTTPException, Header, Query,
                     Response, UploadFile, status)
from pydantic import BaseModel, ConfigDict, Field

from core import (AG_ERRO, AG_EXECUTANDO, AG_PENDENTE, AnexoInvalido,
                  CHAVES_EDITAVEIS_PAINEL, CIDADES_POR_EMPRESA, ConfigManager,
                  caminho_de_upload, gravar_upload,
                  TAMANHO_MAXIMO_ANEXO_BYTES,
                  FUSO_BRASIL, agora_br, antecipar_agendamento,
                  reabrir_agendamento,
                  cancelar_agendamento, carregar_changelog,
                  carregar_notificacoes, chamados_sem_aviso,
                  configurar_logging, criar_agendamento, diagnostico,
                  VERSAO,
                  enfileirar_execucao,
                  atualizar_datahora_agendamento, extrair_primeiro_horario,
                  gerar_hash_senha, listar_agendamentos,
                  listar_chamados_historico, listar_notificacoes,
                  obter_agendamento,
                  numeros_para_verificar, obter_regiao_cidade,
                  painel_usa_senha_em_texto_puro,
                  pedido_de_status_pendente, pedir_atualizacao_de_status,
                  posicao_na_fila, reconhecer_chamado_sem_aviso,
                  resolver_destinos_whatsapp,
                  resumo_de_notificacoes,
                  salvar_cidades_por_empresa, salvar_notificacoes,
                  senha_painel_confere, sugerir_agendamento,
                  HORARIOS_STATUS, HORARIOS_STATUS_SABADO,
                  TIPO_NOTIFICACAO, TIPO_TROCA_POSTES,
                  WHATS_SEM_AVISO_JANELA_H,
                  consulta_de_status_em_andamento, progresso_da_consulta,
                  FechamentoRecusado, cancelar_fechamento, fechamento_em_andamento,
                  pedir_fechamento, pedir_respostas_do_filho, previa_de_fechamento,
                  pedir_respostas_de_todos,
                  AlteracaoRecusada, listar_pedidos_de_alteracao, pedir_alteracao,
                  aprovar_pedido_de_alteracao, recusar_pedido_de_alteracao,
                  PAPEL_OPERADOR, automacao_pausada,
                  DESTINO_OTRS, DESTINO_POR_EMPRESA, destino_da_empresa,
                  FLOWISP_URL_PADRAO, ErroFlowISP, limpar_cache_de_responsaveis,
                  responsaveis_do_time,
                  visao_de_fechamento, _candidato_a_fechamento,
                  login_recusado_ativo, verificacao_mais_recente,
                  validar_config_painel, validar_dados, validar_mapa_cidades,
                  validar_notificacoes,
                  _painel_esta_bloqueado, _registrar_tentativa_falha_painel,
                  _resetar_lockout_painel)

configurar_logging(console=True)   # para `docker logs otrs_api` ser útil
logger = logging.getLogger(__name__)

app = FastAPI(
    title="BotOTRSPostes",
    description="Abertura e agendamento de chamados de troca de postes no OTRS.",
    version=VERSAO,
)

# Um front em React roda em outra origem (porta ou domínio diferentes), e sem
# CORS o navegador bloqueia as chamadas antes mesmo de sair. As origens vêm do
# .env, separadas por vírgula — nada de "*", que anularia a proteção.
_origens = [o.strip() for o in (os.getenv("OTRS_API_CORS_ORIGINS") or "").split(",") if o.strip()]
if _origens:
    from fastapi.middleware.cors import CORSMiddleware
    app.add_middleware(
        CORSMiddleware, allow_origins=_origens, allow_credentials=True,
        allow_methods=["*"], allow_headers=["*"],
    )
    logger.info(f"CORS liberado para: {_origens}")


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


def exigir_senha_do_painel(x_painel_senha: Optional[str] = Header(default=None),
                           x_painel_token: Optional[str] = Header(default=None)):
    """Segundo nível, exigido pelas rotas de configuração ALÉM do X-API-Key.

    Não são o mesmo privilégio: o token autoriza abrir chamado, enquanto estas
    rotas alcançam o `.env`, onde mora a **senha do OTRS**. Com um segredo só,
    qualquer front que guardasse o token para criar chamados poderia reescrever
    as credenciais do robô. A convenção de nunca juntar os dois níveis continua
    valendo — o que mudou na v1.42.0 é que o segundo segredo pode ser de
    MÁQUINA, não humano.

    Duas formas de passar, e a ordem importa:

    1. `X-Painel-Token` — injetado pelo `web_server.py` só depois de conferir
       que a sessão é de um administrador. É o caminho normal do front desde
       que existe login: o admin não digita uma segunda senha.
    2. `X-Painel-Senha` — a senha digitada, do jeito antigo. Continua valendo
       de propósito: é o que mantém `curl` e integrações funcionando, e o que
       destrava o sistema se o token do `.env` se perder.

    O bloqueio por tentativas só se aplica ao caminho da SENHA. O token não é
    adivinhável (256 bits) e errar nele não é sinal de ataque de força bruta —
    é sinal de `.env` desalinhado, e travar o painel por isso deixaria o admin
    de fora sem motivo.
    """
    config = ConfigManager()

    token_esperado = (config.get("OTRS_PAINEL_TOKEN") or "").strip()
    if x_painel_token and token_esperado:
        if hmac.compare_digest(x_painel_token, token_esperado):
            return config
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "X-Painel-Token inválido.")

    bloqueado, ate = _painel_esta_bloqueado()
    if bloqueado:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Muitas tentativas incorretas. Painel bloqueado até "
            f"{ate.strftime('%d/%m/%Y %H:%M:%S')}.",
        )
    if not senha_painel_confere(x_painel_senha or "", config):
        if x_painel_senha:
            _registrar_tentativa_falha_painel()
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "X-Painel-Senha ausente ou incorreta.",
        )
    _resetar_lockout_painel()
    return config


# ---------------------------------------------------------------- modelos
class NovoAgendamento(BaseModel):
    empresa: str = Field(examples=["OnNet"])
    cidade: str = Field(examples=["Patos de Minas"])
    # Omitido = troca de postes, que é o que toda integração existente manda.
    # Decide serviço e SLA no OTRS e quais campos o corpo do chamado traz.
    tipo_servico: str = Field(
        default=TIPO_TROCA_POSTES,
        description="troca_postes | notificacao | mutirao",
        examples=[TIPO_TROCA_POSTES],
    )
    data_obra: date = Field(
        description="Data da obra, do mutirão, ou prazo máximo da notificação",
    )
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
    anexos: list[str] = Field(
        default_factory=list,
        description="Ids devolvidos por POST /anexos. A foto da localização é o "
                    "campo que a equipe de campo mais usa.",
    )
    responsaveis: list[str] = Field(
        default_factory=list, max_length=30,
        description="Só Uai Telecom (FlowISP): ids dos membros do time INFRA que "
                    "ficam responsáveis pela tarefa. Ignorado nas empresas do OTRS.",
    )


class RespostaAgendamento(BaseModel):
    id: int
    status: str
    # Opcional: um carimbo malformado num registro derrubava `GET /agendamentos`
    # INTEIRO com 500, e a aba Agendados sumia por causa de uma linha.
    executar_em: Optional[datetime]
    data_obra: Optional[str]
    empresa: Optional[str]
    cidade: Optional[str]
    regiao: Optional[str]
    assunto: Optional[str]
    anexos: int
    enviar_whatsapp: bool
    # Só existe depois que a execução termina; a lista de encerrados usa para
    # mostrar quando o chamado saiu de fato, não quando estava previsto.
    executado_em: Optional[datetime] = None
    chamado_pai: Optional[str] = None
    chamado_filho: Optional[str] = None
    ultimo_erro: Optional[str] = None
    # Quem criou, pelo login. Nulo no que veio de antes da v1.61.0 e de quem
    # entra sem passar pelo proxy.
    criado_por: Optional[str] = None
    # "otrs" ou "flowisp" (v1.67.0). Na Uai, `chamado_pai` é o id da TAREFA
    # no FlowISP, e a tela precisa saber disso para não chamá-lo de "chamado
    # pai no OTRS" — justamente na mensagem que explica por que não reabrir.
    destino: str = DESTINO_OTRS


def _data_ou_nada(valor):
    """ISO-8601 para datetime, tolerando nulo e carimbo malformado."""
    try:
        return datetime.fromisoformat(valor) if valor else None
    except (ValueError, TypeError):
        return None


def _ja_venceu(carimbo, agora):
    """True se o carimbo ISO já passou. Ilegível NÃO conta como vencido.

    Existe para o `/saude`: comparar `datetime.fromisoformat()` direto fazia um
    único `executar_em` corrompido derrubar a rota com **500** — e o Uptime
    Kuma, que lê justamente esta rota, passaria a alarmar sem o diagnóstico no
    corpo, que é a única coisa que diz a causa. "Na dúvida, não é vencido" é o
    mesmo critério que `agendamentos_a_executar()` e `fila()` já usam.

    O fuso é completado quando falta: `_iso_br` sempre grava com offset, mas um
    registro de versão antiga (ou escrito à mão) viria ingênuo, e comparar
    ingênuo com consciente levanta `TypeError` — outro 500 pelo mesmo motivo.
    """
    quando = _data_ou_nada(carimbo)
    if quando is None:
        return False
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=FUSO_BRASIL)
    return quando < agora


def _recusar_se_otrs_pausado(empresa):
    """409 se a empresa vai para o OTRS e ele está pausado (v1.67.0).

    A pausa é do OTRS: a Uai Telecom vai para o FlowISP, por API, e continua
    saindo. Por isso as rotas de criar/antecipar/reabrir olham a EMPRESA, e só
    as que são exclusivamente do OTRS (status, fechamento) usam a dependência
    `exigir_automacao_ativa` direto.
    """
    if destino_da_empresa(empresa) == DESTINO_OTRS:
        exigir_automacao_ativa()


def _empresa_do_agendamento(ag):
    try:
        return (json.loads(ag.get("dados_json") or "{}") or {}).get("empresa")
    except (TypeError, ValueError, AttributeError):
        return None


def exigir_automacao_ativa():
    """409 enquanto a automação do OTRS estiver pausada (v1.66.0).

    Vale para tudo que pediria trabalho ao robô: abrir, agendar, antecipar,
    reabrir, consultar status, ler o filho e fechar o pai. Aceitar e deixar
    na fila seria pior do que recusar: o pedido ficaria parado sem ninguém
    saber, e dispararia sozinho no dia em que a pausa acabasse. Cancelar e
    pedir alteração seguem livres — não tocam no OTRS.
    """
    if automacao_pausada():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "A automação do OTRS está pausada: nenhum chamado é aberto, consultado "
            "ou fechado pelo sistema até ela voltar.")


def quem_agiu(x_usuario_sessao: Optional[str] = Header(default=None)) -> str:
    """O nome de quem está agindo, como o proxy o escreveu — ou "?".

    O PROXY o escreve depois do portão, com o nome que o banco devolveu para a
    sessão; o navegador não o escolhe. Aqui a API só lê, para registrar. É
    informação, não autorização: quem fala com a API direto precisa do
    `X-API-Key`, e quem o tem já pode tudo — por isso o valor é limpo (controle
    e quebra de linha viram nada, para não forjar linha de log) mas não
    verificado.
    """
    limpo = "".join(c for c in (x_usuario_sessao or "") if c.isprintable()).strip()[:64]
    return limpo or "?"


def papel_de_quem_agiu(x_usuario_papel: Optional[str] = Header(default=None)) -> Optional[str]:
    """O papel de quem está agindo, como o PROXY o escreveu — ou None.

    Mesma origem do `X-Usuario-Sessao`: o proxy o escreve depois do portão, a
    partir do banco, e o navegador não consegue mandá-lo (o proxy só repassa
    `content-type` e `accept`). None é um cliente de MÁQUINA, que fala com a
    API direto pelo `X-API-Key` — e quem tem o token já pode tudo, então não
    há restrição a aplicar. O portão de verdade é o proxy (lista fechada de
    rotas do operador); o que se checa aqui é a segunda camada.
    """
    return (x_usuario_papel or "").strip() or None


def _recusar_operador(papel, mensagem):
    if papel == PAPEL_OPERADOR:
        raise HTTPException(status.HTTP_403_FORBIDDEN, mensagem)


def _so_troca_de_postes_para_operador(papel, tipo):
    # Desde a v1.65.0 o usuário comum só vê a aba Troca de Postes: notificação
    # e mutirão são de admin. Esconder a aba não fecha o `curl`.
    if papel == PAPEL_OPERADOR and (tipo or TIPO_TROCA_POSTES) != TIPO_TROCA_POSTES:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Usuário comum só abre chamado de Troca de Postes.")


def _autor(quem):
    """O que se GRAVA como autor: o nome, ou None para "não sei" (nada de "?")."""
    return None if quem == "?" else quem


def _para_resposta(ag: dict) -> RespostaAgendamento:
    import json
    dados = json.loads(ag["dados_json"])
    return RespostaAgendamento(
        id=ag["id"],
        status=ag["status"],
        executar_em=_data_ou_nada(ag.get("executar_em")),
        data_obra=ag.get("data_obra"),
        empresa=dados.get("empresa"),
        cidade=dados.get("cidade"),
        regiao=dados.get("regiao"),
        assunto=dados.get("assunto"),
        anexos=len(json.loads(ag.get("arquivos_json") or "[]")),
        enviar_whatsapp=bool(ag.get("enviar_whats")),
        executado_em=_data_ou_nada(ag.get("executado_em")),
        chamado_pai=ag.get("chamado_pai"),
        chamado_filho=ag.get("chamado_filho"),
        ultimo_erro=ag.get("ultimo_erro"),
        criado_por=ag.get("criado_por"),
        destino=destino_da_empresa(dados.get("empresa")),
    )


def _resolver_anexos(ids):
    """Converte ids de upload em caminhos reais, recusando o que não confere.

    Recusar em vez de ignorar em silêncio: um anexo que some entre o upload e a
    criação significa chamado nascendo sem a foto da localização — e a equipe de
    campo depende dela. Melhor o operador saber na hora.
    """
    caminhos = []
    for id_anexo in ids or []:
        caminho = caminho_de_upload(id_anexo)
        if not caminho:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"Anexo '{id_anexo}' não encontrado ou inválido. Envie por "
                f"POST /anexos e use o id devolvido. Uploads não usados são "
                f"descartados após 24h.",
            )
        caminhos.append(caminho)
    return caminhos


@app.post("/anexos", status_code=status.HTTP_201_CREATED, tags=["anexos"],
          dependencies=[Depends(exigir_permissao_de_escrita)])
async def enviar_anexo(arquivo: UploadFile = File(...)):
    """Recebe um arquivo e devolve o `id` para usar ao criar execução/agendamento.

    Envio em duas etapas de propósito: um formulário React sobe o arquivo assim
    que o usuário escolhe, mostrando progresso, e só depois envia o resto em
    JSON limpo. Mandar tudo junto exigiria multipart no corpo inteiro, ou base64
    (33% a mais de tráfego e o arquivo todo em memória).

    O arquivo fica em `temp_uploads/`, que já tem varredura de órfãos de 24h:
    upload que nunca é usado se limpa sozinho. Quando é usado, a criação o MOVE
    para `agendamentos_anexos/`, fora dessa varredura — senão um agendamento
    para daqui a 10 dias perderia a foto.
    """
    async def pedacos():
        while True:
            pedaco = await arquivo.read(64 * 1024)
            if not pedaco:
                break
            yield pedaco

    # `gravar_upload` é síncrona (escreve em disco); junta os pedaços aqui.
    lidos = []
    total = 0
    async for pedaco in pedacos():
        lidos.append(pedaco)
        # Acumulado, não `sum(...)` a cada pedaço: aquilo era quadrático no
        # número de pedaços (um anexo de 15 MB são ~240 pedaços de 64 KB).
        total += len(pedaco)
        if total > TAMANHO_MAXIMO_ANEXO_BYTES:
            raise HTTPException(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                f"Arquivo maior que o limite de "
                f"{TAMANHO_MAXIMO_ANEXO_BYTES // (1024 * 1024)} MB.",
            )
    try:
        id_anexo, tamanho = gravar_upload(arquivo.filename, lidos)
    except AnexoInvalido as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))

    logger.info(f"[api] anexo {id_anexo} recebido ({tamanho} bytes)")
    return {"id": id_anexo, "nome_original": arquivo.filename, "tamanho": tamanho}


# ---------------------------------------------------------------- leitura
@app.get("/saude", tags=["infra"])
def saude(resposta: Response):
    """Health check — é aqui que o Uptime Kuma aponta.

    **Responde 503 quando há problema.** É o ponto: um monitor externo alarma
    pelo código HTTP, não lendo o corpo. Antes esta rota devolvia sempre 200,
    o que a tornava inútil como alarme — dizia apenas que o processo da API
    estava de pé, que é justamente o que nunca deu problema.

    O que faz responder 503 está em `core/saude.py`: disco acima do limiar,
    executor sem dar sinal, ou fila com agendamento muito atrasado.
    """
    diag = diagnostico()
    # Mesmo cuidado que `diagnostico()` toma com cada uma das suas consultas: um
    # banco travado ou corrompido aqui levantaria DEPOIS do diagnóstico pronto,
    # e a rota morreria com 500 SEM CORPO — levando junto o retrato que ela
    # acabou de montar. O Kuma só sabe repassar "status code"; quem explica o
    # problema é o corpo, e é justamente ele que se perderia.
    #
    # Degrada como as outras: lista vazia e log. As duas contagens abaixo saem
    # zeradas nesse caso — são informação para a tela, não o que decide o 503.
    try:
        abertos = listar_agendamentos(somente_abertos=True)
    except Exception:
        logger.exception("[api] /saude: falha ao listar os agendamentos abertos")
        abertos = []
    agora = agora_br()
    vencidos = [a for a in abertos if _ja_venceu(a.get("executar_em"), agora)]
    if not diag["ok"]:
        resposta.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        **diag,
        # A versão sai por aqui porque a tela já chama esta rota no arranque: é
        # um lugar só de verdade (o `app.version`), sem número repetido no
        # bundle do front para alguém esquecer de subir junto.
        "versao": app.version,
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


@app.get("/destinos", tags=["dados de apoio"])
def destinos():
    """Para onde vai o chamado de cada empresa (v1.67.0).

    Só as empresas com destino próprio aparecem em `por_empresa`; as demais vão
    para o `padrao` (OTRS). A tela usa isto para decidir o que mostrar — a
    lista de responsáveis só existe para a Uai — e, com o OTRS pausado, quais
    empresas ainda podem abrir chamado. A regra mora no núcleo
    (`core/destinos.py`); o front não tem cópia dela.
    """
    url = (ConfigManager().get("FLOWISP_URL", "") or FLOWISP_URL_PADRAO).rstrip("/")
    return {"padrao": DESTINO_OTRS, "por_empresa": dict(DESTINO_POR_EMPRESA),
            "url_tarefas_flowisp": f"{url}/dashboard/tasks"}


@app.get("/flowisp/responsaveis", tags=["dados de apoio"])
def responsaveis_flowisp():
    """Os membros do time INFRA no FlowISP, para o formulário da Uai Telecom.

    É a ÚNICA rota que fala com um sistema externo durante a requisição, e
    pode porque só LÊ (três GETs, ~1-2s) — quem cria tarefa continua sendo o
    executor. A lista fica 10 minutos na memória (`CACHE_RESPONSAVEIS_S`):
    sem isso, cada formulário aberto seria um login com a conta do dono.

    502, e não 500, quando o FlowISP falha: o defeito está do outro lado, e a
    mensagem diz qual (senha recusada, time inexistente, sem resposta).
    """
    try:
        return responsaveis_do_time(ConfigManager())
    except ErroFlowISP as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"FlowISP: {e}")


@app.get("/changelog", tags=["dados de apoio"])
def changelog():
    """Conteúdo do CHANGELOG.md, para a interface exibir sem ler disco.

    Leitura livre como as demais: o arquivo é público no repositório, e um
    front precisa dele para a aba de mesmo nome.
    """
    conteudo = carregar_changelog()
    if conteudo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "CHANGELOG.md não encontrado.")
    return {"conteudo": conteudo}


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


@app.get("/status", tags=["histórico"])
def status_dos_chamados():
    """Tudo que uma tela precisa para o cabeçalho do Histórico, numa chamada só.

    Inclui o `url_chamado` porque é o mesmo assunto — o endereço para abrir o
    chamado cujo estado estamos acompanhando — e evita uma rota separada só
    para um template de URL. Não é segredo: quem usa o sistema já conhece o
    endereço do OTRS.
    """
    pendente = pedido_de_status_pendente()
    em_andamento = consulta_de_status_em_andamento()
    verificado = verificacao_mais_recente()
    login = login_recusado_ativo(verificado)
    return {
        "verificado_em": verificado.isoformat(timespec="seconds") if verificado else None,
        # A última consulta NÃO conseguiu entrar no OTRS e é mais nova que a
        # última que deu certo. Sem isto o "verificado em…" acima mentia por
        # omissão: os selos estavam congelados e nada dizia por quê.
        "login_recusado_em": login["em"].isoformat(timespec="seconds") if login else None,
        "login_motivo": login["motivo"] if login else None,
        "pedido_pendente_em": pendente.isoformat(timespec="seconds") if pendente else None,
        # Os dois juntos cobrem a espera inteira: `pedido_pendente_em` vale até
        # o executor pegar o trabalho, e este daqui do momento em que ele pega
        # até terminar (~1 min). Sem o segundo, a tela dava a consulta por
        # encerrada no meio dela e o operador clicava de novo.
        "consulta_em_andamento": em_andamento,
        # Só acompanha a consulta VIVA: um arquivo esquecido depois de uma
        # queda mostraria "12 de 12" para sempre.
        "consulta_progresso": progresso_da_consulta() if em_andamento else None,
        "horarios_automaticos": {
            "semana": list(HORARIOS_STATUS),
            "sabado": list(HORARIOS_STATUS_SABADO),
        },
        "chamados_a_verificar": len(numeros_para_verificar(somente_pendentes=True)),
        "url_chamado": ConfigManager().get("OTRS_URL_CHAMADO", "") or "",
        # A tela prefere este quando o registro tem `ticket_id_*`: abrir por
        # número não popula o TicketID no OTRS, e o assistente de IA depende
        # dele. Vazio = a tela segue usando só o `url_chamado`.
        "url_chamado_id": ConfigManager().get("OTRS_URL_CHAMADO_ID", "") or "",
    }


@app.post("/status/atualizar", tags=["histórico"],
          dependencies=[Depends(exigir_permissao_de_escrita),
                        Depends(exigir_automacao_ativa)])
def atualizar_status_agora():
    """Pede ao executor que consulte o status agora, sem esperar o ciclo.

    **Não** aciona o robô aqui: grava um pedido que o executor atende no ciclo
    seguinte. É a mesma regra de sempre — quem abre navegador é o executor, um
    por vez. Idempotente: havendo pedido pendente, mantém o original, senão
    dois cliques viram duas sessões do OTRS pela mesma informação.
    """
    a_verificar = len(numeros_para_verificar(somente_pendentes=True))
    if not a_verificar:
        return {"ok": True, "pedido": False,
                "mensagem": "Nada a verificar: todos os chamados já constam como fechados."}
    if not pedir_atualizacao_de_status(quem="API"):
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR,
                            "Não foi possível registrar o pedido; veja o log.")
    pendente = pedido_de_status_pendente()
    return {
        "ok": True, "pedido": True, "chamados_a_verificar": a_verificar,
        "pedido_pendente_em": pendente.isoformat(timespec="seconds") if pendente else None,
    }


@app.get("/historico", tags=["histórico"])
def historico(limite: int = Query(200, ge=1, le=500),
              deslocamento: int = Query(0, ge=0)):
    """Chamados abertos, com o resumo das notificações de cada um.

    O resumo traz só CONTAGENS (`{"ok": n, "falhas": n}`), nunca o número de
    telefone — é o que a coluna "Avisado?" precisa, e mantém esta rota livre de
    autenticação. O detalhe, com os números, continua em
    `GET /notificacoes/enviadas`, que exige a senha do painel.

    **Paginação** (desde a v1.33.0): `limite` tem teto porque uma resposta
    ilimitada cresce com o banco e ninguém percebe até ficar lenta; o resto se
    alcança com `deslocamento`, então o teto não esconde registro nenhum. A
    resposta segue sendo uma LISTA, e não um envelope com total — mudar o
    formato quebraria o front sem necessidade, e quem pagina sabe que acabou
    quando volta menos que o `limite` pedido.
    """
    registros = listar_chamados_historico(limite=limite, deslocamento=deslocamento)
    resumo = resumo_de_notificacoes(
        [(r.get("chamado_filho") or "").strip() for r in registros
         if (r.get("chamado_filho") or "").strip()]
    )
    for r in registros:
        r["notificacoes"] = resumo.get((r.get("chamado_filho") or "").strip())
    return registros


# ---------------------------------------------------------------- fechamento
# A aba Fechamento (v1.63.0). Nenhuma destas rotas abre navegador: as de escrita
# gravam um pedido que o EXECUTOR atende, como "Iniciar Automação" e "Atualizar
# agora". Fechar chamado é escrita no OTRS, e escrita no OTRS só sai do executor.
class PedidoFechamento(BaseModel):
    # `extra="forbid"`: campo desconhecido vira 422, e não um 200 de um pedido
    # descartado pela metade.
    model_config = ConfigDict(extra="forbid")
    chamado_pai: str = Field(min_length=1, max_length=40)
    modo: Literal["automatico", "manual"]
    assunto: Optional[str] = None
    texto: Optional[str] = None


@app.get("/fechamentos", tags=["fechamento"])
def listar_fechamentos():
    """Pais prontos para fechar, com o pedido ativo e as respostas lidas do filho."""
    visao = visao_de_fechamento()
    visao["em_andamento"] = fechamento_em_andamento()
    return visao


@app.get("/fechamentos/{chamado_pai}/previa", tags=["fechamento"])
def previa_fechamento(chamado_pai: str):
    """O assunto e o texto do modo automático, com a hora de AGORA.

    É o que a tela mostra para aprovar. O pedido regera o texto no momento em
    que chega — a hora gravada é a da aprovação, não a da abertura da prévia.
    """
    reg = _candidato_a_fechamento(chamado_pai)
    if not reg:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            "Este chamado não está pronto para fechar.")
    return previa_de_fechamento(reg)


@app.post("/fechamentos/respostas", status_code=status.HTTP_202_ACCEPTED,
          tags=["fechamento"], dependencies=[Depends(exigir_permissao_de_escrita),
                        Depends(exigir_automacao_ativa)])
def pedir_respostas_todos(quem: str = Depends(quem_agiu)):
    """Pede a leitura do filho de todos os candidatos: uma sessão do OTRS só."""
    try:
        resumo = pedir_respostas_de_todos(quem)
    except FechamentoRecusado as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    logger.info(f"[api] leitura de todos os filhos pedida por {quem}: {resumo}")
    return {"ok": True, **resumo}


@app.post("/fechamentos/{chamado_pai}/respostas", status_code=status.HTTP_202_ACCEPTED,
          tags=["fechamento"], dependencies=[Depends(exigir_permissao_de_escrita),
                        Depends(exigir_automacao_ativa)])
def pedir_respostas(chamado_pai: str, quem: str = Depends(quem_agiu)):
    """Pede ao executor que leia o que responderam no filho."""
    try:
        novo = pedir_respostas_do_filho(chamado_pai, quem)
    except FechamentoRecusado as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    logger.info(f"[api] leitura das respostas do filho de {chamado_pai} pedida por {quem}")
    return {"ok": True, "pedido": novo}


@app.post("/fechamentos", status_code=status.HTTP_202_ACCEPTED, tags=["fechamento"],
          dependencies=[Depends(exigir_permissao_de_escrita),
                        Depends(exigir_automacao_ativa)])
def pedir_fechamento_do_pai(pedido: PedidoFechamento, quem: str = Depends(quem_agiu)):
    """Aprova o fechamento do pai. O executor envia em seguida.

    No modo automático assunto e texto NÃO são aceitos: quem os escreve é o
    servidor, com a hora desta aprovação. Aceitar e ignorar deixaria a tela
    achar que mandou um texto que nunca foi usado.
    """
    if pedido.modo == "automatico" and (pedido.assunto or pedido.texto):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "No modo automático o assunto e o texto são gerados pelo sistema.")
    try:
        fe_id = pedir_fechamento(pedido.chamado_pai, pedido.modo, quem,
                                 assunto=pedido.assunto, texto=pedido.texto)
    except FechamentoRecusado as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    logger.info(f"[api] fechamento #{fe_id} do pai {pedido.chamado_pai} ({pedido.modo}) "
                f"aprovado por {quem}")
    return {"ok": True, "id": fe_id}


@app.delete("/fechamentos/{fe_id}", tags=["fechamento"],
            dependencies=[Depends(exigir_permissao_de_escrita)])
def cancelar_pedido_de_fechamento(fe_id: int, quem: str = Depends(quem_agiu)):
    """Só enquanto pendente: em execução o robô pode já ter clicado em Enviar."""
    if not cancelar_fechamento(fe_id):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Só dá para cancelar um fechamento que ainda não começou.")
    logger.info(f"[api] fechamento #{fe_id} cancelado por {quem}")
    return {"ok": True}


# ---------------------------------------------------------------- escrita
@app.post("/agendamentos", response_model=RespostaAgendamento,
          status_code=status.HTTP_201_CREATED, tags=["agendamentos"],
          dependencies=[Depends(exigir_permissao_de_escrita)])
def agendar(novo: NovoAgendamento, quem: str = Depends(quem_agiu),
            papel: Optional[str] = Depends(papel_de_quem_agiu)):
    """Cria um agendamento. Sem `executar_em`, sugere D-1 da obra.

    Não abre chamado na hora: quem dispara é o executor, quando chegar a data.
    Criar imediatamente levaria ~70s de Selenium (medido) e não cabe numa
    requisição HTTP — por isso não existe rota para isso.
    """
    _so_troca_de_postes_para_operador(papel, novo.tipo_servico)
    _recusar_se_otrs_pausado(novo.empresa)
    regiao = obter_regiao_cidade(novo.empresa, novo.cidade)
    dados = {
        "empresa": novo.empresa, "cidade": novo.cidade, "regiao": regiao,
        "data": novo.data_obra.strftime("%d/%m/%Y"), "assunto": novo.assunto,
        "localizacao": novo.localizacao, "horario": novo.horario,
        "qtd_postes": novo.qtd_postes, "texto": novo.texto,
        "tipo_servico": novo.tipo_servico,
        "responsaveis": novo.responsaveis,
    }

    erros = validar_dados(dados)
    if erros:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "; ".join(erros))

    quando = novo.executar_em
    # Execução imediata é um agendamento com `executar_em = agora` — a fila não
    # é estrutura separada. O sinalizador existe só para dispensar a checagem
    # de "tem que ser no futuro" logo abaixo: entre calcular `agora` e chegar
    # lá, o relógio já andou e o próprio pedido seria recusado.
    imediato = False
    if quando is None:
        if novo.tipo_servico == TIPO_NOTIFICACAO:
            # Notificação não se agenda: a data é o PRAZO para responder, então
            # adiar a criação come justamente o prazo. Quem quiser adiar ainda
            # pode mandar `executar_em` explícito — a rota não proíbe.
            quando, imediato = agora_br(), True
        else:
            data_sug, hora_sug, _ = sugerir_agendamento(novo.data_obra, novo.horario)
            quando = datetime.combine(data_sug, hora_sug)
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=FUSO_BRASIL)

    if not imediato and quando <= agora_br():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"executar_em precisa ser no futuro (recebido {quando.isoformat()}, "
            f"agora {agora_br().isoformat(timespec='seconds')}).",
        )

    ag_id = criar_agendamento(quando, dados, _resolver_anexos(novo.anexos),
                              novo.enviar_whatsapp, dados["data"], criado_por=_autor(quem))
    logger.info(f"[api] agendamento #{ag_id} criado para {novo.cidade} ({novo.empresa}) por {quem}")
    return _para_resposta(obter_agendamento(ag_id))


class RemarcarAgendamento(BaseModel):
    executar_em: datetime = Field(description="Nova data/hora, precisa ser futura")


@app.put("/agendamentos/{ag_id}", response_model=RespostaAgendamento,
         tags=["agendamentos"], dependencies=[Depends(exigir_permissao_de_escrita)])
def remarcar(ag_id: int, novo: RemarcarAgendamento, quem: str = Depends(quem_agiu),
             papel: Optional[str] = Depends(papel_de_quem_agiu)):
    """Muda a data/hora de um agendamento que ainda não começou.

    Uma das três ações da tela de agendados, junto com cancelar e antecipar.
    Usuário comum não remarca direto: pede, e um admin aprova (v1.65.0).
    """
    _recusar_operador(papel, "Usuário comum não remarca direto: peça a remarcação, "
                             "e um admin aprova.")
    ag = obter_agendamento(ag_id)
    if not ag:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Agendamento {ag_id} não existe.")

    quando = novo.executar_em
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=FUSO_BRASIL)
    if quando <= agora_br():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"executar_em precisa ser no futuro (recebido {quando.isoformat()}).",
        )

    if not atualizar_datahora_agendamento(ag_id, quando):
        if ag["status"] == AG_EXECUTANDO:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Agendamento {ag_id} está sendo executado agora e não pode ser remarcado.",
            )
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Agendamento {ag_id} já está encerrado (status '{ag['status']}').",
        )
    logger.info(f"[api] agendamento #{ag_id} remarcado para {quando.isoformat(timespec='minutes')} por {quem}")
    return _para_resposta(obter_agendamento(ag_id))


@app.delete("/agendamentos/{ag_id}", tags=["agendamentos"],
            dependencies=[Depends(exigir_permissao_de_escrita)])
def cancelar(ag_id: int, quem: str = Depends(quem_agiu),
             papel: Optional[str] = Depends(papel_de_quem_agiu)):
    _recusar_operador(papel, "Usuário comum não cancela direto: peça o cancelamento, "
                             "e um admin aprova.")
    ag = obter_agendamento(ag_id)
    if not ag:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Agendamento {ag_id} não existe.")
    if not cancelar_agendamento(ag_id):
        if ag["status"] == AG_EXECUTANDO:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Agendamento {ag_id} está sendo executado agora e não pode ser "
                f"cancelado — o chamado já está sendo criado no OTRS. "
                f"Acompanhe por GET /execucoes/{ag_id}.",
            )
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Agendamento {ag_id} já está encerrado (status '{ag['status']}').",
        )
    logger.info(f"[api] agendamento #{ag_id} cancelado por {quem}")
    return {"id": ag_id, "status": "cancelado"}


# ---------------------------------------------------------------- pedidos de alteração
# Usuário comum remarca e cancela por PEDIDO; um admin aprova ou recusa (v1.65.0).
# Enquanto espera, vale o agendamento original — ver `core/pedidos_alteracao.py`.
class PedidoAlteracao(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tipo: Literal["remarcar", "cancelar"]
    executar_em: Optional[datetime] = None


class RecusaAlteracao(BaseModel):
    model_config = ConfigDict(extra="forbid")
    motivo: Optional[str] = Field(default=None, max_length=300)


def _http_de(e: AlteracaoRecusada):
    return HTTPException(e.codigo, str(e))


@app.post("/agendamentos/{ag_id}/pedidos", status_code=status.HTTP_202_ACCEPTED,
          tags=["agendamentos"], dependencies=[Depends(exigir_permissao_de_escrita)])
def pedir_alteracao_de_agendamento(ag_id: int, pedido: PedidoAlteracao,
                                   quem: str = Depends(quem_agiu)):
    """Registra o pedido de remarcar ou cancelar. NÃO muda o agendamento."""
    try:
        pid = pedir_alteracao(ag_id, pedido.tipo, _autor(quem), executar_em=pedido.executar_em)
    except AlteracaoRecusada as e:
        raise _http_de(e)
    return {"ok": True, "id": pid}


@app.get("/pedidos-de-alteracao", tags=["agendamentos"])
def listar_pedidos_alteracao():
    """Pendentes (o que o admin tem para decidir) e os decididos mais recentes."""
    return listar_pedidos_de_alteracao()


@app.post("/pedidos-de-alteracao/{pedido_id}/aprovar", tags=["agendamentos"],
          dependencies=[Depends(exigir_permissao_de_escrita)])
def aprovar_pedido(pedido_id: int, quem: str = Depends(quem_agiu),
                   papel: Optional[str] = Depends(papel_de_quem_agiu)):
    _recusar_operador(papel, "Só um administrador aprova pedidos.")
    try:
        final = aprovar_pedido_de_alteracao(pedido_id, _autor(quem))
    except AlteracaoRecusada as e:
        raise _http_de(e)
    return {"ok": True, "status": final}


@app.post("/pedidos-de-alteracao/{pedido_id}/recusar", tags=["agendamentos"],
          dependencies=[Depends(exigir_permissao_de_escrita)])
def recusar_pedido(pedido_id: int, recusa: Optional[RecusaAlteracao] = None,
                   quem: str = Depends(quem_agiu),
                   papel: Optional[str] = Depends(papel_de_quem_agiu)):
    _recusar_operador(papel, "Só um administrador recusa pedidos.")
    try:
        recusar_pedido_de_alteracao(pedido_id, _autor(quem),
                                    recusa.motivo if recusa else None)
    except AlteracaoRecusada as e:
        raise _http_de(e)
    return {"ok": True, "status": "recusado"}


# ---------------------------------------------------------------- execuções
# A fila NÃO é uma estrutura nova: é a própria tabela de agendamentos, com
# `executar_em` = agora. Quem consome continua sendo o executor — um robô por
# vez, serializado pela reivindicação atômica e pela trava de automação. Foi
# desenhado assim de propósito: inventar uma segunda fila significaria repetir
# (e provavelmente errar) a proteção contra chamado duplicado que já existe e
# já tem teste com duas threads disputando o mesmo registro.
#
# O contrato para um front é o clássico de trabalho demorado:
#   POST /execucoes      -> devolve id e posição na fila
#   GET  /execucoes/{id} -> devolve status e progresso, para pesquisar em laço
class NovaExecucao(BaseModel):
    """Mesmos campos de um agendamento, sem `executar_em`: é para agora."""
    empresa: str = Field(examples=["OnNet"])
    cidade: str = Field(examples=["Patos de Minas"])
    tipo_servico: str = Field(
        default=TIPO_TROCA_POSTES,
        description="troca_postes | notificacao | mutirao",
    )
    data_obra: date = Field(
        description="Data da obra, do mutirão, ou prazo máximo da notificação",
    )
    assunto: str = Field(min_length=5, max_length=200)
    localizacao: str = Field(min_length=1)
    horario: str = ""
    qtd_postes: str = "Não informada"
    texto: str = ""
    enviar_whatsapp: bool = False
    anexos: list[str] = Field(
        default_factory=list,
        description="Ids devolvidos por POST /anexos. A foto da localização é o "
                    "campo que a equipe de campo mais usa.",
    )
    responsaveis: list[str] = Field(
        default_factory=list, max_length=30,
        description="Só Uai Telecom (FlowISP): ids dos membros do time INFRA que "
                    "ficam responsáveis pela tarefa. Ignorado nas empresas do OTRS.",
    )


class EstadoExecucao(BaseModel):
    id: int
    status: str = Field(description="pendente | executando | executado | erro | cancelado")
    terminou: bool = Field(description="True quando não há mais o que esperar")
    posicao_na_fila: int = Field(description="Quantos rodam antes deste. 0 = é o próximo")
    progresso: Optional[str] = Field(default=None, description="Última mensagem do robô")
    progresso_em: Optional[datetime] = None
    iniciado_em: Optional[datetime] = None
    chamado_pai: Optional[str] = None
    chamado_filho: Optional[str] = None
    erro: Optional[str] = None


_STATUS_FINAIS = {"executado", "erro", "cancelado"}


def _estado(ag: dict) -> EstadoExecucao:
    def _dt(valor):
        try:
            return datetime.fromisoformat(valor) if valor else None
        except (ValueError, TypeError):
            return None

    return EstadoExecucao(
        id=ag["id"],
        status=ag["status"],
        terminou=ag["status"] in _STATUS_FINAIS,
        posicao_na_fila=posicao_na_fila(ag["id"]),
        progresso=ag.get("progresso"),
        progresso_em=_dt(ag.get("progresso_em")),
        iniciado_em=_dt(ag.get("iniciado_em")),
        chamado_pai=ag.get("chamado_pai"),
        chamado_filho=ag.get("chamado_filho"),
        erro=ag.get("ultimo_erro"),
    )


@app.post("/execucoes", response_model=EstadoExecucao,
          status_code=status.HTTP_202_ACCEPTED, tags=["execuções"],
          dependencies=[Depends(exigir_permissao_de_escrita)])
def iniciar_execucao(nova: NovaExecucao, quem: str = Depends(quem_agiu),
                     papel: Optional[str] = Depends(papel_de_quem_agiu)):
    """Enfileira a criação de um chamado e devolve o id para acompanhar.

    **202, não 201**: o chamado ainda não existe. A resposta diz que o pedido
    foi aceito e entrou na fila — o robô leva ~70s (medido) e não caberia numa
    requisição HTTP. Acompanhe por `GET /execucoes/{id}`.
    """
    _so_troca_de_postes_para_operador(papel, nova.tipo_servico)
    _recusar_se_otrs_pausado(nova.empresa)
    regiao = obter_regiao_cidade(nova.empresa, nova.cidade)
    dados = {
        "empresa": nova.empresa, "cidade": nova.cidade, "regiao": regiao,
        "data": nova.data_obra.strftime("%d/%m/%Y"), "assunto": nova.assunto,
        "localizacao": nova.localizacao, "horario": nova.horario,
        "qtd_postes": nova.qtd_postes, "texto": nova.texto,
        "tipo_servico": nova.tipo_servico,
        "responsaveis": nova.responsaveis,
    }
    erros = validar_dados(dados)
    if erros:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "; ".join(erros))

    ag_id = enfileirar_execucao(dados, arquivos=_resolver_anexos(nova.anexos),
                                enviar_whats=nova.enviar_whatsapp, criado_por=_autor(quem))
    estado = _estado(obter_agendamento(ag_id))
    logger.info(f"[api] execução #{ag_id} enfileirada ({nova.cidade}) por {quem} "
                f"| posição na fila: {estado.posicao_na_fila}")
    return estado


@app.get("/execucoes/{ag_id}", response_model=EstadoExecucao, tags=["execuções"])
def estado_da_execucao(ag_id: int):
    """Estado atual, para o front pesquisar em laço enquanto `terminou` for falso."""
    ag = obter_agendamento(ag_id)
    if not ag:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Execução {ag_id} não existe.")
    return _estado(ag)


@app.get("/execucoes", response_model=list[EstadoExecucao], tags=["execuções"])
def fila():
    """A fila: o que está rodando agora e o que já venceu, na ordem de execução.

    Agendamento marcado para o futuro não aparece — ele não está esperando vez,
    está esperando a data. Para vê-los, use `GET /agendamentos`.
    """
    agora = agora_br()
    na_fila = []
    for ag in listar_agendamentos(somente_abertos=True):
        if ag["status"] == AG_EXECUTANDO:
            na_fila.append(ag)
        elif ag["status"] == AG_PENDENTE:
            try:
                if datetime.fromisoformat(ag["executar_em"]) <= agora:
                    na_fila.append(ag)
            except (ValueError, TypeError):
                continue
    return [_estado(a) for a in na_fila]


@app.post("/agendamentos/{ag_id}/executar", response_model=EstadoExecucao,
          tags=["agendamentos"], summary='"Criar agora": joga um agendamento na fila',
          dependencies=[Depends(exigir_permissao_de_escrita)])
def executar_agora(ag_id: int, quem: str = Depends(quem_agiu)):
    """Antecipa um agendamento para a fila de agora, sem esperar a hora marcada.

    Não executa nada aqui — só muda a hora. Quem executa continua sendo o
    executor, um robô por vez. Acompanhe por `GET /execucoes/{ag_id}`.
    """
    ag = obter_agendamento(ag_id)
    if not ag:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Agendamento {ag_id} não existe.")
    _recusar_se_otrs_pausado(_empresa_do_agendamento(ag))
    if not antecipar_agendamento(ag_id):
        if ag["status"] == AG_EXECUTANDO:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Agendamento {ag_id} já está sendo executado agora. "
                f"Acompanhe por GET /execucoes/{ag_id}.",
            )
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Agendamento {ag_id} já está encerrado (status '{ag['status']}').",
        )
    logger.info(f"[api] agendamento #{ag_id} antecipado para a fila por {quem}")
    return _estado(obter_agendamento(ag_id))


class ReabrirAgendamento(BaseModel):
    """Pedido para devolver à fila um agendamento que falhou."""
    model_config = ConfigDict(extra="forbid")

    executar_em: Optional[datetime] = Field(
        default=None,
        description="Quando executar. Ausente = agora. Se vier, precisa ser futura.",
    )


@app.post("/agendamentos/{ag_id}/reabrir", response_model=RespostaAgendamento,
          tags=["agendamentos"], summary="Devolve à fila um agendamento que falhou",
          dependencies=[Depends(exigir_permissao_de_escrita)])
def reabrir(ag_id: int, pedido: ReabrirAgendamento, quem: str = Depends(quem_agiu)):
    """Reabre um agendamento encerrado como `erro`.

    Existe porque uma falha deixava o registro num beco: a única ação na tela
    era dispensar, e refazer o chamado significava redigitar o formulário
    inteiro — com os anexos já no servidor e os dados já no banco. Caso real,
    o #124: falhou sem criar nada e a obra era três dias depois.

    `executar_em` ausente é "abrir agora". Com valor, é remarcação, e a regra
    é a mesma do `PUT`: precisa ser futura. O seletor da tela vem
    pré-preenchido com a hora original, que normalmente JÁ PASSOU — recusar
    aqui é deliberado, para o operador escolher a hora nova em vez de a
    execução disparar na hora sem ele perceber.

    **Nunca reabre um agendamento que já tem `chamado_pai`**: ali a falha veio
    DEPOIS de o chamado nascer no OTRS, e reabrir criaria um segundo pai para
    a mesma solicitação. A recusa é atômica, no `WHERE` do UPDATE.
    """
    ag = obter_agendamento(ag_id)
    if not ag:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Agendamento {ag_id} não existe.")
    _recusar_se_otrs_pausado(_empresa_do_agendamento(ag))

    quando = pedido.executar_em
    if quando is not None:
        if quando.tzinfo is None:
            quando = quando.replace(tzinfo=FUSO_BRASIL)
        if quando <= agora_br():
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"executar_em precisa ser no futuro (recebido {quando.isoformat()}). "
                f"Para executar imediatamente, envie o pedido sem `executar_em`.",
            )

    if not reabrir_agendamento(ag_id, quando):
        if ag["status"] != AG_ERRO:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Só agendamento encerrado com erro pode ser reaberto "
                f"(o {ag_id} está como '{ag['status']}').",
            )
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Agendamento {ag_id} falhou DEPOIS de criar o chamado pai "
            f"{ag['chamado_pai']}, que já existe no OTRS. Reabrir criaria um "
            f"segundo chamado para a mesma solicitação. Confira o {ag['chamado_pai']} "
            f"no OTRS e, se o filho faltar, abra-o a partir dele.",
        )
    logger.info(f"[api] agendamento #{ag_id} reaberto por {quem}")
    return _para_resposta(obter_agendamento(ag_id))


# ============================================================== configurações
# Servem a aba "Configurações". Exigem DOIS segredos: o
# `X-API-Key` de sempre e o `X-Painel-Senha` — ver `exigir_senha_do_painel`.
#
# Fica de fora, de propósito, a atualização de status do Histórico: ela roda o
# Selenium uma página por chamado e não cabe numa requisição HTTP. Para existir
# pela API precisaria virar um tipo novo de trabalho na fila, que é desenho
# separado — a fila de hoje só sabe criar chamado.
class Reconhecimento(BaseModel):
    """Pedido para tirar um chamado do alerta de "criado sem avisar ninguém"."""
    model_config = ConfigDict(extra="forbid")

    chamado: str = Field(min_length=1, max_length=40)
    quem: str = Field(min_length=1, max_length=60)
    motivo: str = Field(default="", max_length=300)


@app.post("/reconhecimentos", status_code=status.HTTP_201_CREATED,
          tags=["saúde"], dependencies=[Depends(exigir_permissao_de_escrita)])
def reconhecer_sem_aviso(pedido: Reconhecimento):
    """Marca que um chamado sem aviso automático já foi comunicado por fora.

    Existe porque o alerta é DERIVADO do banco, não um sinalizador: enquanto
    houver chamado recente cujas tentativas de aviso falharam todas, o `/saude`
    responde 503. Quando o Evolution está fora no instante da criação, o
    supervisor acaba avisado por telefone — e sem esta porta o operador só teria
    a opção de conviver com o painel vermelho até a janela de 24h passar. Alarme
    a que as pessoas se acostumam deixa de ser alarme, e é isso que esta rota
    protege.

    Não apaga nada: grava um aviso bem-sucedido e MANUAL, então as tentativas
    que falharam continuam no histórico, com o erro, ao lado de quem atestou a
    resolução.

    **Raiz própria (`/reconhecimentos`) de propósito.** O portão de admin do
    `web_server.py` casa pelo PRIMEIRO segmento do caminho, e pendurar isto em
    `/notificacoes` obrigaria a trancar a aba inteira — hoje liberada para
    qualquer usuário logado. Raiz nova custa uma linha em `PREFIXOS_ADMIN` e não
    mexe em permissão de ninguém.
    """
    alvo = pedido.chamado.strip()
    janela = agora_br() - timedelta(hours=WHATS_SEM_AVISO_JANELA_H)
    pendentes = {c["chamado"] for c in chamados_sem_aviso(janela)}
    if alvo not in pendentes:
        # 404 e não 204: quem clicou viu o chamado na tela, então "não está na
        # lista" significa que a tela está velha (ou o alerta já caiu sozinho).
        # Responder OK a um pedido que não fez nada esconderia isso.
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"O chamado {alvo} não está entre os que aguardam aviso. "
            "A tela pode estar desatualizada — recarregue.")

    reconhecer_chamado_sem_aviso(alvo, pedido.quem, pedido.motivo)
    logger.warning(
        f"[saude] chamado {alvo} reconhecido manualmente por {pedido.quem}"
        f"{' — ' + pedido.motivo.strip() if pedido.motivo.strip() else ''}")
    restantes = len(chamados_sem_aviso(janela))
    return {"ok": True, "chamado": alvo, "restantes_sem_aviso": restantes}


_PROTEGIDO = [Depends(exigir_permissao_de_escrita), Depends(exigir_senha_do_painel)]


class ConfigPainel(BaseModel):
    """Só as chaves que o painel edita. O que não estiver aqui é recusado.

    `extra="forbid"` não é detalhe: o padrão do Pydantic é IGNORAR campo
    desconhecido, então `{"USUARIO": "x", "OTRS_API_TOKEN": "y"}` gravaria o
    usuário e descartaria o token em silêncio — o `.env` ficaria a salvo, mas
    quem chamou sairia achando que mudou algo que não mudou.
    """
    model_config = ConfigDict(extra="forbid")

    USUARIO: Optional[str] = None
    SENHA: Optional[str] = Field(default=None, description="Só envie para trocar; nunca é devolvido na leitura.")
    URL_SISTEMA: Optional[str] = None
    TIMEOUT_PADRAO: Optional[int] = None
    TIMEOUT_LOGIN: Optional[int] = None
    TIMEOUT_NAVEGACAO: Optional[int] = None
    # Os dois tetos de PROTOCOLO do Selenium (v1.40.0). Entraram em
    # `CHAVES_EDITAVEIS_PAINEL` — e portanto em `GET /config` — mas ficaram de
    # fora deste modelo, que é `extra="forbid"`: quem lesse a configuração e
    # devolvesse o mesmo objeto no `PUT` levava 422 e NÃO gravava nada, nem os
    # campos válidos. O modelo de escrita tem que cobrir a mesma lista fechada
    # que a leitura publica.
    TIMEOUT_PAGE_LOAD: Optional[int] = None
    TIMEOUT_SCRIPT: Optional[int] = None
    NUMERO_TENTATIVAS: Optional[int] = None
    DELAY_ENTRE_TENTATIVAS: Optional[int] = None
    MODO_HEADLESS: Optional[bool] = None
    FLOWISP_EMAIL: Optional[str] = None
    FLOWISP_SENHA: Optional[str] = Field(default=None, description="Só envie para trocar; nunca é devolvido na leitura.")


class Supervisor(BaseModel):
    numero: str = Field(examples=["5534912345678"], description="55 + DDD + número")
    ativo: bool = True


class CopiaFixa(BaseModel):
    ativo: bool = False
    nome: str = "Cópia fixa"
    numero: str = ""


class ConfigNotificacoes(BaseModel):
    enviar_supervisor: bool = False
    supervisores: dict[str, Supervisor] = Field(default_factory=dict)
    por_regional: dict[str, str] = Field(default_factory=dict)
    por_cidade: dict[str, str] = Field(default_factory=dict)
    copia_fixa: CopiaFixa = Field(default_factory=CopiaFixa)


@app.post("/config/acesso", tags=["configurações"],
          dependencies=[Depends(exigir_permissao_de_escrita)])
def verificar_acesso(x_painel_senha: Optional[str] = Header(default=None)):
    """Confere a senha do painel — a tela de login de um front chama esta.

    Existe separada porque as demais rotas de configuração respondem 401 sem
    dizer nada sobre o bloqueio; aqui o front precisa saber quanto falta para
    destravar, para não deixar a pessoa tentando às cegas.
    """
    bloqueado, ate = _painel_esta_bloqueado()
    if bloqueado:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Painel bloqueado até {ate.strftime('%d/%m/%Y %H:%M:%S')} "
            f"por excesso de tentativas.",
        )
    config = ConfigManager()
    if not senha_painel_confere(x_painel_senha or "", config):
        if x_painel_senha:
            _registrar_tentativa_falha_painel()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Senha do painel incorreta.")
    _resetar_lockout_painel()
    return {
        "ok": True,
        # Um front deve oferecer a conversão, como a aba faz: com a senha em
        # texto puro, quem lê o .env (ou um backup dele) entra no painel.
        "senha_em_texto_puro": painel_usa_senha_em_texto_puro(config),
    }


@app.get("/config", tags=["configurações"], dependencies=_PROTEGIDO)
def ler_config(config: ConfigManager = Depends(exigir_senha_do_painel)):
    """Devolve as chaves editáveis. Segredo nunca sai daqui — só se está definido."""
    saida = {}
    for chave, tipo in CHAVES_EDITAVEIS_PAINEL.items():
        valor = config.get(chave, "")
        if tipo == "segredo":
            saida[chave] = None
            saida[f"{chave.lower()}_configurada"] = bool((valor or "").strip())
        elif tipo == "inteiro":
            try:
                saida[chave] = int(str(valor))
            except (TypeError, ValueError):
                saida[chave] = valor
        elif tipo == "booleano":
            saida[chave] = str(valor).strip().lower() in ("true", "1", "yes", "sim")
        else:
            saida[chave] = valor
    return saida


@app.put("/config", tags=["configurações"], dependencies=_PROTEGIDO)
def gravar_config(novo: ConfigPainel, config: ConfigManager = Depends(exigir_senha_do_painel),
                  quem: str = Depends(quem_agiu)):
    """Grava no `.env`. Só as chaves enviadas mudam; as omitidas ficam como estão.

    `SENHA` em branco NÃO apaga a senha do OTRS — repete o comportamento da aba,
    onde o campo vazio significa "manter". Apagar a credencial por omissão
    deixaria o robô sem login na próxima execução.
    """
    valores = {k: v for k, v in novo.model_dump().items() if v is not None}
    if not valores:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Nada foi enviado para gravar.")

    # Segredo em branco = manter, não apagar. Vale para TODO segredo da lista
    # (a senha do OTRS e, desde a v1.67.0, a do FlowISP): apagar a credencial
    # por omissão deixaria o robô sem login na próxima execução.
    for chave, tipo in CHAVES_EDITAVEIS_PAINEL.items():
        if tipo == "segredo" and chave in valores and not str(valores[chave]).strip():
            valores.pop(chave)

    erros = validar_config_painel(valores)
    if erros:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "; ".join(erros))

    for chave, valor in valores.items():
        if CHAVES_EDITAVEIS_PAINEL[chave] == "booleano":
            valor = str(bool(valor))
        config.set(chave, str(valor))
    config.save()
    if any(c.startswith("FLOWISP_") for c in valores):
        # A lista de responsáveis guardada veio da conta ANTIGA.
        limpar_cache_de_responsaveis()

    alteradas = sorted(valores)
    # SÓ as chaves, nunca os valores: `SENHA` passa por aqui. E o autor — é o
    # único jeito de saber quem trocou a senha do OTRS (ver a de 27/10/2026).
    logger.info(f"[api] .env atualizado por {quem}: {', '.join(alteradas)}")
    return {
        "ok": True,
        "alteradas": alteradas,
        # O robô lê a configuração ao instanciar, então a próxima execução já
        # pega o valor novo — mas cada processo guarda o seu ConfigManager.
        "aviso": "As execuções seguintes já usam os valores novos. Uma tela "
                 "aberta antes disso só reflete a mudança depois de recarregar.",
    }


@app.post("/config/senha/proteger", tags=["configurações"],
          dependencies=[Depends(exigir_permissao_de_escrita)])
def proteger_senha_do_painel(x_painel_senha: Optional[str] = Header(default=None),
                             x_painel_token: Optional[str] = Header(default=None)):
    """Converte a senha do painel de texto puro para hash PBKDF2.

    A senha de acesso continua a mesma; o que muda é que o `.env` deixa de
    guardá-la legível. Nenhuma senha NOVA é aceita por aqui — esta rota não
    pode virar um jeito de trocar a senha do painel.

    Hasheia o valor que está no `.env`, não o do cabeçalho. A diferença passou
    a importar na v1.42.0: quem entra pela tela é um admin autenticado por
    sessão e não digita mais senha alguma, então ler do cabeçalho deixaria o
    botão "Proteger a senha atual" morto justo para quem deveria usá-lo. Só se
    chega aqui com `painel_usa_senha_em_texto_puro()` verdadeiro, e aí o texto
    puro do `.env` É a senha válida — é contra ele que o cabeçalho seria
    conferido de qualquer forma. Não afrouxa nada: `SENHA_PAINEL_ADMIN` está
    fora de `CHAVES_EDITAVEIS_PAINEL`, então nem por esta rota nem por
    `POST /config` um admin escolhe o valor; ele só troca de formato.
    """
    config = exigir_senha_do_painel(x_painel_senha, x_painel_token)
    if not painel_usa_senha_em_texto_puro(config):
        return {"ok": True, "convertida": False,
                "mensagem": "A senha do painel já está protegida com hash."}
    config.set("SENHA_PAINEL_ADMIN_HASH",
               gerar_hash_senha(config.get("SENHA_PAINEL_ADMIN")))
    config.set("SENHA_PAINEL_ADMIN", "")
    config.save()
    logger.info("[api] senha do painel convertida para hash")
    return {"ok": True, "convertida": True,
            "mensagem": "Senha convertida para hash e removida em texto puro do .env. "
                        "Continue usando a mesma senha."}


@app.put("/cidades/{empresa}", tags=["configurações"], dependencies=_PROTEGIDO)
def gravar_cidades(empresa: str, mapa: dict[str, str], quem: str = Depends(quem_agiu)):
    """Substitui o mapa cidade → regional de UMA empresa.

    Substitui, não mescla: é como a aba funciona (a grade inteira é o estado
    desejado), e mesclar tornaria impossível remover cidade.
    """
    # Empresa conhecida = a que já tem cidades OU a que tem destino próprio
    # (v1.67.0). A Uai Telecom nasce sem cidade nenhuma, e sem a segunda parte
    # não haveria como cadastrar a primeira pela aba.
    conhecidas = set(CIDADES_POR_EMPRESA) | set(DESTINO_POR_EMPRESA)
    if empresa not in conhecidas:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"Empresa '{empresa}' não existe. Conhecidas: {', '.join(sorted(conhecidas))}.",
        )
    limpo = {(c or "").strip(): (r or "").strip() for c, r in mapa.items()}
    erros, avisos = validar_mapa_cidades(limpo, empresa)
    if erros:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "; ".join(erros))

    completo = dict(CIDADES_POR_EMPRESA)
    completo[empresa] = limpo
    try:
        aviso_backup = salvar_cidades_por_empresa(completo)
    except (OSError, ValueError) as e:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Não foi possível gravar: {e}")
    if aviso_backup:
        # A gravação principal deu certo (é atômica); o que falhou foi a CÓPIA
        # de recuperação. Bloquear por isso deixaria o operador sem salvar
        # configuração justamente com o disco cheio, então o que se faz é
        # contar: a tela já desenha `avisos`, e o log já gritou em ERROR.
        avisos = list(avisos) + [aviso_backup]

    logger.info(f"[api] cidades de '{empresa}' atualizadas ({len(limpo)} cidades) por {quem}")
    return {"ok": True, "empresa": empresa, "cidades": len(limpo), "avisos": avisos}


@app.get("/notificacoes", tags=["configurações"], dependencies=_PROTEGIDO)
def ler_notificacoes():
    """Configuração de quem recebe WhatsApp. Protegida: o arquivo tem telefone de gente."""
    return carregar_notificacoes()


@app.put("/notificacoes", tags=["configurações"], dependencies=_PROTEGIDO)
def gravar_notificacoes(nova: ConfigNotificacoes):
    dados = nova.model_dump()
    erros = validar_notificacoes(dados)
    if erros:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "; ".join(erros))
    try:
        aviso_backup = salvar_notificacoes(dados)
    except (OSError, ValueError) as e:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Não foi possível gravar: {e}")
    logger.info(
        f"[api] notificacoes.json atualizado: {len(dados['supervisores'])} supervisor(es), "
        f"{len(dados['por_regional'])} regional(is), {len(dados['por_cidade'])} exceção(ões)"
    )
    # `avisos` no mesmo formato de `PUT /cidades/{empresa}`: hoje só carrega a
    # falha do `.bak`, que não bloqueia a gravação mas não pode ficar invisível
    # para quem acabou de salvar.
    return {"ok": True, "supervisores": len(dados["supervisores"]),
            "por_regional": len(dados["por_regional"]),
            "por_cidade": len(dados["por_cidade"]),
            "avisos": [aviso_backup] if aviso_backup else []}


@app.get("/notificacoes/simular", tags=["configurações"], dependencies=_PROTEGIDO)
def simular_notificacao(cidade: str):
    """Quem receberia o WhatsApp de um chamado nesta cidade.

    Lê a configuração SALVA — é o "Quem receberia?" da aba. Vale para conferir
    antes de confiar que um supervisor novo vai mesmo ser avisado.
    """
    regional = next(
        (m[cidade] for m in CIDADES_POR_EMPRESA.values() if cidade in m), None
    )
    if regional is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Cidade '{cidade}' não está em cidades.json.")
    destinos = resolver_destinos_whatsapp(cidade, regional)
    return {
        "cidade": cidade,
        "regional": regional,
        "destinos": [{"rotulo": r, "numero": n} for r, n in destinos],
    }


@app.get("/notificacoes/enviadas", tags=["histórico"], dependencies=_PROTEGIDO)
def notificacoes_enviadas(chamado: Optional[str] = None,
                          limite: int = Query(200, ge=1, le=500)):
    """Quem foi avisado por WhatsApp, quando, e o erro quando falhou.

    Protegida como as demais rotas de notificação: a resposta traz número de
    telefone de gente. Filtre por `chamado` para responder a pergunta que
    motivou o registro — "o supervisor foi avisado deste chamado?".

    O `limite` tem teto e piso pelo mesmo motivo de `GET /historico`, e aqui
    pesa mais: sem eles, `?limite=-1` virava `LIMIT -1` no SQLite, que é o
    "sem teto" dele — a rota despejava a tabela inteira de telefones numa
    resposta só, justo a que existe para ser consultada por chamado.
    """
    return listar_notificacoes(chamado=chamado, limite=limite)
