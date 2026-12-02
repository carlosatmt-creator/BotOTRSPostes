"""Configuração, fuso, logging e leitura do .env.

Nada aqui conhece interface: é o módulo que todo o resto do `core` pode usar.
"""
import io
import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler
from datetime import datetime, timedelta, timezone

from dotenv import dotenv_values, load_dotenv

logger = logging.getLogger(__name__)

# Raiz do PROJETO, não da pasta `core/`: os arquivos de apoio (.env, cidades.json,
# notificacoes.json, logs/) ficam na raiz, como sempre estiveram.
# Sem o `dirname` a mais, tudo passaria a apontar para dentro de core/.
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(BASE_DIR, "logs")

# A versão do sistema mora num arquivo só, e todo mundo lê dele: a API, o
# servidor do front e o `vite.config.js`, que a carimba dentro do bundle. É o
# que permite a tela comparar a versão do BUNDLE com a da API e perceber que
# alguém esqueceu o `npm run build` num deploy — antes disso o cabeçalho
# mostrava a versão da API e parecia certo com o front velho na tela.
VERSAO_PATH = os.path.join(BASE_DIR, "VERSION")

def _ler_versao():
    try:
        with open(VERSAO_PATH, encoding="utf-8") as fh:
            return fh.read().strip() or "0.0.0"
    except OSError:
        # Um deploy que esqueça o arquivo não pode derrubar a API; "0.0.0" é
        # visivelmente errado na tela, que é o comportamento desejado.
        return "0.0.0"

VERSAO = _ler_versao()
os.makedirs(LOG_DIR, exist_ok=True)

# Carrega o .env cedo (antes do logging) só para saber se MODO_DEBUG está ligado.
# O ConfigManager, mais abaixo, faz o carregamento "oficial" usado pelo resto do app.
_env_path = os.path.join(BASE_DIR, ".env")
if os.path.exists(_env_path):
    load_dotenv(_env_path, override=True, interpolate=False)
_modo_debug = os.getenv("MODO_DEBUG", "True").strip().lower() in ("true", "1", "yes", "sim")

# Fuso de Brasília fixo (UTC-3, sem horário de verão desde 2019). O container
# roda em UTC por padrão, então sem isso os horários mostrados na tela e
# gravados no histórico ficavam 3h à frente do horário real (ex: 14:16 virava
# 17:16 no formulário e no chamado do OTRS).
FUSO_BRASIL = timezone(timedelta(hours=-3))

def agora_br():
    return datetime.now(FUSO_BRASIL)

def _eh_descartavel(nome):
    """Só o que é descartável PELO NOME. Lista de permissão, nunca de exclusão.

    `LOG_DIR` não guarda só log: guarda o `historico.db`, os marcadores de
    saúde e de backup, a trava de automação e o progresso da consulta (ver o
    docstring de `core/__init__.py`). Uma lista de EXCLUSÃO ("apague tudo,
    menos X") esquece o próximo arquivo que alguém puser aqui; uma de
    PERMISSÃO só apaga o que alguém declarou que pode ir.

    - `bot_*.log*`: os logs, inclusive os `.log.1`/`.log.2` do
      `RotatingFileHandler`.
    - `historico.db.bak-*`: as cópias que o `scripts/deploy.sh` deixa no passo
      3. Elas já eram apagadas aos 30 dias -- por ACIDENTE, pela regra antiga.
      Ficam com a mesma retenção, agora de propósito: o backup de verdade é o
      do container `otrs_backup` (14 dias, verificado) e a cópia fora do site,
      e sem isto essas cópias passariam a acumular para sempre.
    """
    return (nome.startswith("bot_") and ".log" in nome) or nome.startswith("historico.db.bak-")


def limpar_logs_antigos(dias=30):
    """Remove arquivos DESCARTÁVEIS de `LOG_DIR` com mais de `dias` dias.

    ATÉ 16/10/2026 ISTO APAGAVA O BANCO. A regra era "qualquer arquivo com
    mais de 30 dias", e o `historico.db` mora aqui. Em produção ele escapava
    por ser escrito o tempo todo -- mas o servidor de ROLLBACK (o ZimaOS) está
    parado desde o corte de 11/10, e o primeiro processo a subir lá depois de
    10/11 rodaria `configurar_logging()`, apagaria o banco e o
    `_conexao_historico()` criaria um vazio no lugar, sem erro nenhum. O mesmo
    valia para backup restaurado com `mtime` preservado.

    O `try` é POR ARQUIVO: um que falhe (permissão, sumiu no meio) não pode
    impedir a limpeza dos outros, e nada aqui pode impedir o app de subir.
    """
    limite = datetime.now() - timedelta(days=dias)
    try:
        nomes = os.listdir(LOG_DIR)
    except OSError:
        return
    for nome in nomes:
        if not _eh_descartavel(nome):
            continue
        caminho = os.path.join(LOG_DIR, nome)
        try:
            if os.path.isfile(caminho) and datetime.fromtimestamp(os.path.getmtime(caminho)) < limite:
                os.remove(caminho)
        except OSError:
            pass



def configurar_logging(console=False):
    """Prepara o logging do processo. Chamada pelo ponto de entrada, nunca no import.

    `console=True` também manda tudo para o stdout. É o que os pontos de entrada
    que rodam como serviço (executor, API, front) usam: sem isso, `docker logs`
    mostra só a saída do pip e quem opera fica sem enxergar o que o processo faz.

    Antes isso rodava no corpo do módulo, o que fazia qualquer `import` (teste,
    script) criar arquivo de log e apagar logs/uploads antigos como efeito
    colateral. Sendo função explícita, importar o núcleo não mexe em disco.

    É idempotente pela checagem de handlers: chamar duas vezes no mesmo processo
    criaria um log novo (vazio) e vazaria o handler anterior, nunca fechado.
    """
    from core.arquivos import limpar_uploads_antigos

    root_logger = logging.getLogger()
    if root_logger.handlers:
        return 0

    limpar_logs_antigos()
    uploads_removidos = limpar_uploads_antigos()
    # Import local: `core.banco` importa este módulo.
    from core.banco import limpar_anexos_agendamentos_orfaos
    limpar_anexos_agendamentos_orfaos()
    log_file = os.path.join(LOG_DIR, f"bot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")
    # RotatingFileHandler com teto de tamanho: um log verboso descontrolado já
    # gerou um arquivo de >18GB e lotou o disco do servidor (100% cheio,
    # derrubando outros serviços no mesmo host). Isso trava o crescimento.
    formato = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
    file_handler = RotatingFileHandler(log_file, maxBytes=20 * 1024 * 1024, backupCount=3, encoding='utf-8')
    file_handler.setFormatter(formato)
    root_logger.addHandler(file_handler)

    if console:
        # stdout, não stderr: é o canal que o Docker trata como saída normal.
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(formato)
        root_logger.addHandler(console_handler)
    # O logger raiz fica em INFO mesmo com MODO_DEBUG=True: colocar o root em
    # DEBUG também liga o log ultra-verboso de bibliotecas de terceiros
    # (Selenium despeja cada request/response HTTP com o navegador em DEBUG) -
    # foi exatamente isso que causou o arquivo de 18GB acima. Só o NOSSO
    # logger sobe para DEBUG quando solicitado.
    root_logger.setLevel(logging.INFO)
    for _lib_barulhenta in ("selenium", "urllib3", "webdriver_manager", "watchdog"):
        logging.getLogger(_lib_barulhenta).setLevel(logging.WARNING)

    logging.getLogger("core").setLevel(logging.DEBUG if _modo_debug else logging.INFO)
    logging.getLogger("app").setLevel(logging.DEBUG if _modo_debug else logging.INFO)

    if uploads_removidos:
        logger.info(f"🧹 {uploads_removidos} anexo(s) temporário(s) órfão(s) removido(s) de temp_uploads/.")
    return uploads_removidos

# Chaves do .env que o painel pode gravar, e o tipo de cada uma. É uma lista
# FECHADA de propósito: quem escreve pela API não pode alcançar `OTRS_API_TOKEN`
# (poderia fixar um valor conhecido e se autorizar sozinho) nem
# `SENHA_PAINEL_ADMIN`, que gravaria a senha em texto puro e desfaria o hash.
# Espelha exatamente o que a aba Configurações edita.
CHAVES_EDITAVEIS_PAINEL = {
    "USUARIO": "texto",
    "SENHA": "segredo",          # nunca é devolvido na leitura
    "URL_SISTEMA": "texto",
    "TIMEOUT_PADRAO": "inteiro",
    "TIMEOUT_LOGIN": "inteiro",
    "TIMEOUT_NAVEGACAO": "inteiro",
    "TIMEOUT_PAGE_LOAD": "inteiro",   # teto do PROTOCOLO (driver.get), não de elemento
    "TIMEOUT_SCRIPT": "inteiro",
    "NUMERO_TENTATIVAS": "inteiro",
    "DELAY_ENTRE_TENTATIVAS": "inteiro",
    "MODO_HEADLESS": "booleano",
    # A conta do FlowISP (Uai Telecom, v1.67.0), a mesma lógica da do OTRS. A
    # URL do FlowISP NÃO entra: é nela que a senha viaja, e a do OTRS precisou
    # de lista de hosts permitidos justamente por isso (`erro_da_url_do_otrs`).
    # Fora do painel, ela só muda pelo `.env` do servidor.
    # "texto_opcional": em branco é aceito. Diferente do `USUARIO` do OTRS,
    # sem o qual o robô não anda, o FlowISP só é usado pela Uai — e o `.env`
    # nasce sem esta chave. Exigir preenchimento faria o ciclo mais óbvio de
    # quem usa a API (ler, mudar um campo, devolver tudo) responder 422.
    "FLOWISP_EMAIL": "texto_opcional",
    "FLOWISP_SENHA": "segredo",
}

def _relido_do_env(chave, texto):
    """O que o python-dotenv devolve para a linha `chave=texto`."""
    return dotenv_values(stream=io.StringIO(f"{chave}={texto}\n"),
                         interpolate=False).get(chave)


def _valor_para_env(chave, valor):
    """O valor como ele vai para o `.env` — entre aspas só se precisar, e
    CONFERIDO pelo próprio parser antes de ir.

    Medido em 16/10/2026 com o python-dotenv 1.2.2: gravado cru, `x #y` volta
    como `x` (o ` #` é comentário) e `a${HOME}b` volta com o HOME expandido.
    A senha do OTRS é digitada pelo painel; qualquer uma das duas a trocaria
    em silêncio, e o robô passaria a errar o login sem que nada apontasse a
    causa.

    A ordem dos candidatos não é arbitrária: o `docker compose` também lê
    este arquivo (é o `.env` do diretório do projeto) e INTERPOLA valores sem
    aspas e entre aspas duplas — aspas simples são literais para ele. Por isso
    um `$` já pula o candidato cru, e as duplas são o último recurso (só para
    o valor que tem aspa simples E precisa de aspas).
    """
    candidatos = [] if "$" in valor else [valor]
    candidatos.append(f"'{valor}'")
    candidatos.append('"' + valor.replace("\\", "\\\\").replace('"', '\\"') + '"')
    for texto in candidatos:
        if _relido_do_env(chave, texto) == valor:
            return texto
    raise ValueError(
        f"Valor de '{chave}' não sobrevive à releitura do .env em nenhum formato.")


# Um `save()` por vez NESTE processo. A API roda as rotas síncronas num pool
# de threads, e o `save()` é ler-modificar-gravar: duas gravações simultâneas
# liam o mesmo `.env`, e a segunda a terminar apagava a mudança da primeira.
_TRAVA_SAVE = threading.Lock()


def _tem_quebra_de_linha(valor):
    """True se o valor puder virar uma LINHA NOVA no `.env`.

    A lista fechada `CHAVES_EDITAVEIS_PAINEL` existe para que ninguém grave
    `OTRS_API_TOKEN` nem `SENHA_PAINEL_ADMIN` pela API — mas o `.env` é um
    arquivo de uma chave por linha, e um valor com `\\n` dentro escapa da lista
    inteira: `URL_SISTEMA=http://x\\nOTRS_API_TOKEN=escolhido-por-mim` grava
    DUAS chaves, e a segunda é justamente a que autoriza escrever na API. O
    mesmo truque regravaria `SENHA_PAINEL_ADMIN_HASH`.

    Recusa `\\r` junto: sozinho ele não quebra linha no `.env`, mas o
    `python-dotenv` normaliza fim de linha e o valor lido deixaria de ser o
    gravado — melhor recusar do que gravar algo que ninguém consegue prever.
    """
    return any(c in str(valor) for c in ("\n", "\r", "\x00"))


def erro_da_url_do_otrs(valor):
    """Por que esta `URL_SISTEMA` não pode ser gravada, ou None se pode.

    É nela que o robô DIGITA a senha do OTRS (a conta pessoal do operador). O
    painel a deixava editável como texto livre: um admin comprometido — ou um
    engano — a trocava por um clone e a senha ia embora no próximo login. Por
    isso: só https, sem usuário na URL, e o host precisa estar na lista que o
    SERVIDOR define em `OTRS_URL_HOSTS_PERMITIDOS` (padrão `atende.sempre.net.br`).
    A lista mora no ambiente, e não no `.env` editável pelo painel, justamente
    para o painel não conseguir ampliá-la.

    Lida na hora da chamada, não no import, para a mudança valer sem reiniciar
    e os testes poderem fixá-la.
    """
    from urllib.parse import urlsplit
    permitidos = [h.strip().lower().rstrip(".") for h in
                  (os.getenv("OTRS_URL_HOSTS_PERMITIDOS") or "atende.sempre.net.br").split(",")
                  if h.strip()]
    try:
        partes = urlsplit(str(valor).strip())
        host = (partes.hostname or "").lower().rstrip(".")
        partes.port   # levanta ValueError se a porta for lixo
    except ValueError:
        return "'URL_SISTEMA' não é um endereço válido."
    if partes.scheme != "https":
        return "'URL_SISTEMA' precisa começar com https:// — a senha do OTRS viaja nela."
    if partes.username or partes.password:
        return "'URL_SISTEMA' não pode levar usuário nem senha dentro do endereço."
    if host not in permitidos:
        return (f"O endereço '{host or '?'}' não está na lista de hosts permitidos do "
                f"servidor ({', '.join(permitidos)}). Para trocar de OTRS, ajuste "
                "OTRS_URL_HOSTS_PERMITIDOS no ambiente do servidor.")
    return None


def validar_config_painel(valores):
    """Confere os valores antes de gravar no .env. Devolve lista de erros.

    A tela aceita texto livre nos timeouts porque tem um humano olhando; pela
    API não tem. Um `TIMEOUT_PADRAO=abc` só apareceria como falha do robô no
    meio de uma execução, longe da causa.
    """
    erros = []
    for chave, valor in (valores or {}).items():
        tipo = CHAVES_EDITAVEIS_PAINEL.get(chave)
        if tipo is None:
            erros.append(f"'{chave}' não é uma configuração editável pelo painel.")
        elif _tem_quebra_de_linha(valor):
            # Não repete o valor na mensagem: seria eco de conteúdo escolhido
            # por quem chamou, e `SENHA` passa por aqui.
            erros.append(f"'{chave}' não pode conter quebra de linha.")
        elif chave == "URL_SISTEMA":
            # Depois da quebra de linha, de propósito: aquela checagem tem teste
            # próprio, e a regra nova não pode mascará-la.
            erro_url = erro_da_url_do_otrs(valor)
            if erro_url:
                erros.append(erro_url)
        elif tipo == "inteiro":
            try:
                if int(str(valor)) <= 0:
                    erros.append(f"'{chave}' precisa ser maior que zero (recebido: {valor!r}).")
            except (TypeError, ValueError):
                erros.append(f"'{chave}' precisa ser um número inteiro (recebido: {valor!r}).")
        elif tipo in ("texto", "segredo") and not str(valor).strip():
            erros.append(f"'{chave}' não pode ficar em branco.")
    return erros

CHANGELOG_PATH = os.path.join(BASE_DIR, "CHANGELOG.md")

def carregar_changelog():
    try:
        with open(CHANGELOG_PATH, "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return None

# ==============================================================================
# 1. GERENCIADOR DE CONFIGURAÇÃO (.env)
# ==============================================================================
class ConfigManager:
    def __init__(self, filepath=".env"):
        # BASE_DIR, não `__file__`: este módulo agora vive em core/, e usar o
        # diretório do arquivo faria o app procurar core/.env - não encontraria
        # as credenciais e o login no OTRS falharia sem explicação.
        self.filepath = os.path.join(BASE_DIR, filepath)
        
        self.config = {
            "USUARIO": "", "SENHA": "", "TIMEOUT_PADRAO": "20",
            "TIMEOUT_LOGIN": "15", "TIMEOUT_NAVEGACAO": "10",
            "TIMEOUT_PAGE_LOAD": "60", "TIMEOUT_SCRIPT": "30",
            "MODO_HEADLESS": "True", "MODO_DEBUG": "True",
            "NUMERO_TENTATIVAS": "3", "DELAY_ENTRE_TENTATIVAS": "2",
            "URL_SISTEMA": "https://atende.sempre.net.br/",
            "SENHA_PAINEL_ADMIN": "",  # legado, em texto puro; prefira o _HASH abaixo
            "SENHA_PAINEL_ADMIN_HASH": "",  # PBKDF2 gerado pelo próprio painel
            # Segredo de MÁQUINA que o `web_server.py` injeta como
            # `X-Painel-Token` depois de conferir que a sessão é de admin. Fica
            # FORA de CHAVES_EDITAVEIS_PAINEL pelo mesmo motivo do
            # OTRS_API_TOKEN: quem gravasse pela API poderia fixar um valor
            # conhecido e se autorizar sozinho nas rotas de configuração.
            "OTRS_PAINEL_TOKEN": "",
            # Notificação via WhatsApp (Evolution GO) - opcional, ver README/CLAUDE.md
            "EVOLUTION_API_URL": "http://127.0.0.1:4100",
            "EVOLUTION_API_KEY": "",  # token da instância; nunca versionar
            "WHATSAPP_DESTINO": "",
            "OTRS_URL_CHAMADO": "https://atende.sempre.net.br/znuny/index.pl?Action=AgentTicketZoom;TicketNumber={numero}",
            # Preferido quando o TicketID é conhecido: o OTRS não deriva o
            # TicketID a partir do TicketNumber na URL, e sem ele o assistente
            # de IA (por onde a equipe fecha chamado) abre em modo genérico.
            # Vazio desliga o recurso e tudo volta a sair por {numero}.
            "OTRS_URL_CHAMADO_ID": "https://atende.sempre.net.br/znuny/index.pl?Action=AgentTicketZoom;TicketID={id}",
            # Interruptor geral da automação (v1.66.0). Ver `automacao_pausada()`.
            "OTRS_AUTOMACAO_PAUSADA": "False",
            # FlowISP, o sistema de tarefas da Uai Telecom (v1.67.0). A conta é a
            # do dono do sistema, como a do OTRS; a senha nunca é versionada.
            "FLOWISP_URL": "https://flowisp.uaitelecom.com.br",
            "FLOWISP_EMAIL": "",
            "FLOWISP_SENHA": "",
        }
        self.load()

    def load(self):
        if os.path.exists(self.filepath):
            # `interpolate=False`: um `${...}` dentro de uma senha é texto, não
            # variável. Ver `_valor_para_env`.
            load_dotenv(self.filepath, override=True, interpolate=False)
        for key in self.config:
            val = os.getenv(key)
            if val is not None:
                self.config[key] = val

    def get(self, key, default=None):
        return self.config.get(key, default)

    def set(self, key, value):
        self.config[key] = str(value)

    def save(self):
        # Última barreira antes do disco: um valor com quebra de linha vira uma
        # CHAVE NOVA no `.env` e escapa da lista fechada `CHAVES_EDITAVEIS_PAINEL`
        # (ver `_tem_quebra_de_linha`). A rota da API já recusa isso com 422; aqui
        # é o backstop para qualquer outro caminho que chegue ao `set()`, e por
        # isso levanta em vez de "consertar" calado — corrigir o valor gravaria
        # algo diferente do que se pediu, e o `.env` guarda credencial.
        for chave, valor in self.config.items():
            if _tem_quebra_de_linha(valor):
                raise ValueError(
                    f"Valor de '{chave}' contém quebra de linha e não pode ir para o .env."
                )

        # Antes da trava e do disco: um valor irrepresentável levanta aqui e
        # o `.env` nem é aberto.
        formatados = {k: _valor_para_env(k, v) for k, v in self.config.items()}
        # Import local: `core.arquivos` importa este módulo.
        from core.arquivos import _escrever_atomico

        with _TRAVA_SAVE:
            self._gravar(formatados, _escrever_atomico)
        os.environ.update(self.config)

    def _gravar(self, formatados, escrever):
        lines = []
        written_keys = set()
        if os.path.exists(self.filepath):
            with open(self.filepath, "r", encoding="utf-8") as f:
                lines = f.readlines()
        
        new_lines = []
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                parts = stripped.split("=", 1)
                key = parts[0].strip()
                if key in self.config:
                    new_lines.append(f"{key}={formatados[key]}\n")
                    written_keys.add(key)
                    continue
            new_lines.append(line)

        for key in self.config:
            if key not in written_keys:
                if new_lines and not new_lines[-1].endswith("\n"):
                    new_lines.append("\n")
                new_lines.append(f"{key}={formatados[key]}\n")

        # Grava num arquivo temporário e troca com `os.replace` (atômico no
        # mesmo filesystem) em vez de truncar `self.filepath` direto com "w".
        # O jeito antigo apagava o `.env` no instante em que abria o arquivo -
        # se o processo morresse (kill, queda do container) entre o open() e o
        # writelines(), o `.env` ficava truncado ou vazio, e com ele a senha e
        # a URL do OTRS. `os.replace` só troca o conteúdo depois que o arquivo
        # novo está inteiro no disco; um crash no meio deixa o `.env` antigo
        # intacto.
        #
        # Pelo `_escrever_atomico` desde 16/10/2026. O temporário daqui era
        # `.tmp<pid>`, IGUAL para todas as threads da API: duas gravações
        # simultâneas escreviam no mesmo arquivo e o `os.replace` de uma
        # publicava o conteúdo pela metade da outra. E não havia `fsync`, então
        # uma queda de energia podia publicar um `.env` vazio — com ele, a
        # senha do OTRS.
        escrever(self.filepath, "".join(new_lines).encode("utf-8"))


# ==============================================================================
# 2. PAUSA DA AUTOMAÇÃO (v1.66.0)
# ==============================================================================
_VERDADEIROS = ("1", "true", "sim", "yes", "on")


def automacao_pausada(config=None):
    """A automação do OTRS está pausada? (`OTRS_AUTOMACAO_PAUSADA` no `.env`)

    Em 16/11/2026 o acesso ao OTRS deixou de existir (login recusado desde
    13/11) e o dono do sistema pediu para PARAR as tentativas: cada horário de
    consulta e cada agendamento abriria um Chromium só para ouvir "login
    recusado", e insistir numa conta revogada não é inofensivo.

    Pausado, o executor continua de pé e dando sinal de vida (o `/saude` não
    vira alarme falso), mas não abre navegador para nada. Quem pausa e
    despausa é o `.env`, sem deploy: `OTRS_AUTOMACAO_PAUSADA=True`/`False`.
    Despausar com `False`, não apagando a linha: o `load_dotenv` não remove
    do ambiente uma chave que sumiu do arquivo, e o processo seguiria pausado.

    Lê o `.env` na hora quando não recebe `config` — é o que faz a API e o
    `/saude`, que não guardam um `ConfigManager` vivo.
    """
    cfg = config if config is not None else ConfigManager()
    return str(cfg.get("OTRS_AUTOMACAO_PAUSADA", "False")).strip().lower() in _VERDADEIROS
