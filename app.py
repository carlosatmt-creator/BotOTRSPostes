import sys
import logging
from logging.handlers import RotatingFileHandler
import time
import json
import os
import re
import sqlite3
import threading
import uuid
import base64
import hashlib
import hmac
import secrets
import mimetypes
from datetime import datetime, timedelta, timezone
from functools import wraps
from urllib.parse import urljoin
import streamlit as st

# --- BLOCO DE IMPORTS SEGUROS ---
try:
    from dotenv import load_dotenv
    import requests

    # Imports do Selenium
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.common.keys import Keys
    from selenium.common.exceptions import TimeoutException, NoSuchElementException, StaleElementReferenceException
    from webdriver_manager.chrome import ChromeDriverManager
    
except ImportError as e:
    st.error(f"Erro de biblioteca faltando: {e}. Certifique-se de que o requirements.txt foi instalado.")
    sys.exit()

# ==============================================================================
# 0. CONFIGURAÇÕES, LOGGING E FUNÇÕES AUXILIARES
# ==============================================================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)

# Carrega o .env cedo (antes do logging) só para saber se MODO_DEBUG está ligado.
# O ConfigManager, mais abaixo, faz o carregamento "oficial" usado pelo resto do app.
_env_path = os.path.join(BASE_DIR, ".env")
if os.path.exists(_env_path):
    load_dotenv(_env_path, override=True)
_modo_debug = os.getenv("MODO_DEBUG", "True").strip().lower() in ("true", "1", "yes", "sim")

# Fuso de Brasília fixo (UTC-3, sem horário de verão desde 2019). O container
# roda em UTC por padrão, então sem isso os horários mostrados na tela e
# gravados no histórico ficavam 3h à frente do horário real (ex: 14:16 virava
# 17:16 no formulário e no chamado do OTRS).
FUSO_BRASIL = timezone(timedelta(hours=-3))

def agora_br():
    return datetime.now(FUSO_BRASIL)

def limpar_logs_antigos(dias=30):
    """Remove arquivos de log com mais de `dias` dias para não acumular disco no servidor."""
    limite = datetime.now() - timedelta(days=dias)
    try:
        for nome in os.listdir(LOG_DIR):
            caminho = os.path.join(LOG_DIR, nome)
            if os.path.isfile(caminho) and datetime.fromtimestamp(os.path.getmtime(caminho)) < limite:
                os.remove(caminho)
    except Exception:
        pass  # limpeza de log nunca deve impedir o app de iniciar

# As imagens anexadas são gravadas em temp_uploads/ e apagadas no fim de cada
# automação - mas só quando ela termina. Se falhar no meio (ou o container
# reiniciar), os arquivos ficam para sempre: o servidor já tinha 65 arquivos /
# 57MB acumulados. Como só servem durante a execução, qualquer coisa com mais
# de algumas horas é resíduo garantido.
TEMP_UPLOADS_DIR = os.path.join(BASE_DIR, "temp_uploads")

def limpar_uploads_antigos(horas=24):
    """Remove anexos temporários órfãos, deixados por execuções interrompidas."""
    limite = datetime.now() - timedelta(hours=horas)
    removidos = 0
    try:
        if not os.path.isdir(TEMP_UPLOADS_DIR):
            return 0
        for nome in os.listdir(TEMP_UPLOADS_DIR):
            caminho = os.path.join(TEMP_UPLOADS_DIR, nome)
            try:
                if os.path.isfile(caminho) and datetime.fromtimestamp(os.path.getmtime(caminho)) < limite:
                    os.remove(caminho)
                    removidos += 1
            except OSError:
                continue  # arquivo em uso por outra execução: deixa para a próxima
    except Exception:
        pass  # limpeza nunca pode impedir o app de iniciar
    return removidos

root_logger = logging.getLogger()
# Definido fora do if: o bloco abaixo só roda na 1ª execução do processo, mas o
# Streamlit reexecuta o script inteiro a cada interação e a variável precisa
# existir sempre (senão os reruns quebram com NameError).
_uploads_removidos = 0
if not root_logger.handlers:
    # Streamlit reexecuta o script inteiro a cada interação do usuário. Sem essa
    # checagem, cada rerun criava um arquivo de log novo (vazio) e vazava o
    # handler anterior, nunca fechado. Configurando só na 1ª vez do processo,
    # fica 1 log por execução do app - evita acumular lixo em disco no servidor.
    limpar_logs_antigos()
    _uploads_removidos = limpar_uploads_antigos()
    log_file = os.path.join(LOG_DIR, f"bot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")
    # RotatingFileHandler com teto de tamanho: um log verboso descontrolado já
    # gerou um arquivo de >18GB e lotou o disco do servidor (100% cheio,
    # derrubando outros serviços no mesmo host). Isso trava o crescimento.
    file_handler = RotatingFileHandler(log_file, maxBytes=20 * 1024 * 1024, backupCount=3, encoding='utf-8')
    file_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
    root_logger.addHandler(file_handler)
    # O logger raiz fica em INFO mesmo com MODO_DEBUG=True: colocar o root em
    # DEBUG também liga o log ultra-verboso de bibliotecas de terceiros
    # (Selenium despeja cada request/response HTTP com o navegador em DEBUG) -
    # foi exatamente isso que causou o arquivo de 18GB acima. Só o NOSSO
    # logger, abaixo, sobe para DEBUG quando solicitado.
    root_logger.setLevel(logging.INFO)
    for _lib_barulhenta in ("selenium", "urllib3", "webdriver_manager", "watchdog"):
        logging.getLogger(_lib_barulhenta).setLevel(logging.WARNING)

logger = logging.getLogger(__name__)
logger.setLevel(logging.DEBUG if _modo_debug else logging.INFO)

# A limpeza roda antes do logger existir, então o resultado é registrado aqui.
if _uploads_removidos:
    logger.info(f"🧹 {_uploads_removidos} anexo(s) temporário(s) órfão(s) removido(s) de temp_uploads/.")

# --- CARREGAMENTO DE CIDADES (arquivo externo cidades.json) ---
# As listas de cidades por empresa ficam em cidades.json, na mesma pasta deste
# script. Isso facilita adicionar/remover cidades sem precisar mexer no código
# (antes eram ~100 linhas de dicionário direto no app.py).
CIDADES_JSON_PATH = os.path.join(BASE_DIR, "cidades.json")

def carregar_cidades_por_empresa():
    try:
        with open(CIDADES_JSON_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        logger.error(f"❌ Arquivo cidades.json não encontrado em {CIDADES_JSON_PATH}")
        st.error(
            "⚠️ Arquivo `cidades.json` não encontrado. Ele precisa estar na mesma pasta "
            "do `app.py`. O app não pode continuar sem essa lista de cidades."
        )
        st.stop()
    except json.JSONDecodeError as e:
        logger.error(f"❌ cidades.json inválido: {e}")
        st.error(f"⚠️ O arquivo `cidades.json` está com um erro de formatação: {e}")
        st.stop()

CIDADES_POR_EMPRESA = carregar_cidades_por_empresa()

def salvar_cidades_por_empresa(dados):
    """Grava o cidades.json com segurança: backup antes, escrita atômica depois.

    Vale o cuidado extra porque um cidades.json truncado no meio de uma escrita
    derruba o app INTEIRO na próxima carga - `carregar_cidades_por_empresa()`
    chama `st.stop()` quando o JSON está inválido. Escrevendo num temporário e
    usando os.replace (troca atômica), o arquivo bom nunca fica pela metade.
    """
    if not isinstance(dados, dict) or not dados:
        raise ValueError("Estrutura de cidades vazia ou inválida; nada foi gravado.")

    if os.path.exists(CIDADES_JSON_PATH):
        try:
            with open(CIDADES_JSON_PATH, "rb") as origem:
                conteudo = origem.read()
            with open(CIDADES_JSON_PATH + ".bak", "wb") as destino:
                destino.write(conteudo)
        except OSError as e:
            logger.warning(f"⚠️ Não foi possível fazer backup do cidades.json: {e}")

    temporario = CIDADES_JSON_PATH + ".tmp"
    with open(temporario, "w", encoding="utf-8") as f:
        # ensure_ascii=False preserva os acentos ("Patrocínio", não "Patrocínio")
        json.dump(dados, f, ensure_ascii=False, indent=2, sort_keys=True)
    os.replace(temporario, CIDADES_JSON_PATH)
    logger.info(f"cidades.json atualizado ({sum(len(v) for v in dados.values())} cidades).")

# --- NOTIFICAÇÕES DE WHATSAPP (supervisores por regional/cidade) ---
# Antes existia um único destino fixo (WHATSAPP_DESTINO). Agora cada regional
# pode ter seu supervisor, com exceções por cidade - necessário porque uma mesma
# regional pode ser dividida entre dois supervisores (é o caso de Noroeste de
# Minas, onde parte das cidades é de um e parte de outro).
NOTIFICACOES_JSON_PATH = os.path.join(BASE_DIR, "notificacoes.json")

def _config_notificacoes_padrao():
    """Padrão que reproduz o comportamento antigo: manda só para o número fixo."""
    return {
        "enviar_supervisor": False,
        "copia_fixa": {"ativo": True, "nome": "Fixo", "numero": os.getenv("WHATSAPP_DESTINO", "")},
        "supervisores": {},   # nome -> {"numero": str, "ativo": bool}
        "por_regional": {},   # regional -> nome do supervisor
        "por_cidade": {},     # cidade   -> nome do supervisor (exceção)
    }

def normalizar_numero_whatsapp(numero):
    """Deixa só os dígitos. '(34) 91234-5678' e '5534912345678' viram o mesmo."""
    return re.sub(r"\D", "", numero or "")

def carregar_notificacoes():
    """Lê notificacoes.json. Se não existir, devolve o padrão (comportamento antigo)."""
    padrao = _config_notificacoes_padrao()
    try:
        with open(NOTIFICACOES_JSON_PATH, "r", encoding="utf-8") as f:
            dados = json.load(f)
    except FileNotFoundError:
        return padrao
    except json.JSONDecodeError as e:
        # Diferente do cidades.json, aqui NÃO derrubamos o app: sem notificação
        # o chamado continua sendo criado normalmente.
        logger.error(f"❌ notificacoes.json inválido ({e}); usando a configuração padrão.")
        return padrao
    if not isinstance(dados, dict):
        return padrao
    for chave, valor in padrao.items():
        dados.setdefault(chave, valor)
    return dados

def salvar_notificacoes(dados):
    """Grava notificacoes.json com backup e escrita atômica (mesmo cuidado do cidades.json)."""
    if not isinstance(dados, dict):
        raise ValueError("Configuração de notificações inválida; nada foi gravado.")
    if os.path.exists(NOTIFICACOES_JSON_PATH):
        try:
            with open(NOTIFICACOES_JSON_PATH, "rb") as origem, \
                 open(NOTIFICACOES_JSON_PATH + ".bak", "wb") as destino:
                destino.write(origem.read())
        except OSError as e:
            logger.warning(f"⚠️ Não foi possível fazer backup do notificacoes.json: {e}")
    temporario = NOTIFICACOES_JSON_PATH + ".tmp"
    with open(temporario, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2, sort_keys=True)
    os.replace(temporario, NOTIFICACOES_JSON_PATH)
    logger.info("notificacoes.json atualizado.")

def resolver_destinos_whatsapp(cidade, regional, notif=None):
    """Quem recebe a notificação deste chamado.

    Ordem: exceção da cidade > supervisor da regional. A cópia fixa, se ligada,
    é somada a isso (não substitui). Devolve [(rotulo, numero)] sem repetidos.
    """
    notif = notif or carregar_notificacoes()
    destinos, ja_vistos = [], set()

    def acrescentar(rotulo, numero):
        num = normalizar_numero_whatsapp(numero)
        if num and num not in ja_vistos:
            ja_vistos.add(num)
            destinos.append((rotulo, num))

    if notif.get("enviar_supervisor"):
        supervisores = notif.get("supervisores") or {}
        nome = (notif.get("por_cidade") or {}).get(cidade) \
            or (notif.get("por_regional") or {}).get(regional)
        if nome:
            dados_sup = supervisores.get(nome) or {}
            if dados_sup.get("ativo", True):
                acrescentar(f"Supervisor {nome}", dados_sup.get("numero"))
            else:
                logger.info(f"Supervisor '{nome}' está desativado; não será notificado.")
        else:
            logger.info(f"Sem supervisor definido para cidade='{cidade}' / regional='{regional}'.")

    copia = notif.get("copia_fixa") or {}
    if copia.get("ativo"):
        acrescentar(copia.get("nome") or "Cópia fixa", copia.get("numero"))

    return destinos

# --- CHANGELOG (exibido na aba própria) ---
# --- TIPOS DE ANEXO ---
# O formulário aceita imagem e PDF, mas eles têm destinos diferentes: imagem é
# embutida no corpo do chamado (e vai no WhatsApp), PDF só é anexado. Embutir um
# PDF como <img> geraria uma figura quebrada no chamado.
EXTENSOES_IMAGEM = (".png", ".jpg", ".jpeg")

def eh_imagem(caminho):
    return os.path.splitext(caminho or "")[1].lower() in EXTENSOES_IMAGEM

# --- LEITURA DO HORÁRIO INFORMADO NA NOTIFICAÇÃO ---
# O campo "Horário" é texto livre de propósito: a notificação da troca de postes
# chega em formatos que variam muito ("12:00 às 17:00", "08h", "Não informado",
# vazio). Para sugerir a hora do agendamento precisamos extrair daí um horário
# utilizável, sem nunca falhar - na pior hipótese cai no padrão.
HORARIO_AGENDAMENTO_PADRAO = "07:00"

# 1) Horário com separador explícito: "12:00", "08h", "17h30", "8:5".
_RE_HORA_COM_SEPARADOR = re.compile(r"(\d{1,2})\s*(?::|h)\s*(\d{1,2})?", re.IGNORECASE)
# 2) Hora "crua", sem separador, aceita SÓ quando colada a um marcador de
#    intervalo ("Das 8 às 17"). Exigir o marcador é o que impede casar com
#    quantidade de postes ou pedaço de data, que também são números soltos.
#    O lookbehind evita pegar o "00" de "12:00 às 17:00" como se fosse a hora.
_RE_HORA_EM_INTERVALO = re.compile(
    r"(?<![\d:h])(\d{1,2})\s*(?:às|as|até|ate|[-–—])\s*\d{1,2}", re.IGNORECASE
)

def extrair_primeiro_horario(texto, padrao=HORARIO_AGENDAMENTO_PADRAO):
    """Extrai o PRIMEIRO horário válido de um texto livre, normalizado em HH:MM.

    "Primeiro" é por posição no texto, não por ordem dos padrões: em
    "Das 8 às 17h" o horário que interessa é o 8, mesmo o "17h" sendo o que
    casa com o padrão mais confiável. Hora fora de 0-23 (ou minuto fora de
    0-59) é descartada e a busca continua, então "25:00 e 12:00" devolve 12:00.
    Sem nada aproveitável, devolve `padrao` em vez de levantar erro - quem
    chama está apenas sugerindo um valor que o usuário ainda pode editar.
    """
    t = (texto or "").strip()
    if not t:
        return padrao
    candidatos = []
    for m in _RE_HORA_COM_SEPARADOR.finditer(t):
        candidatos.append((m.start(), int(m.group(1)), int(m.group(2) or 0)))
    for m in _RE_HORA_EM_INTERVALO.finditer(t):
        candidatos.append((m.start(), int(m.group(1)), 0))
    for _pos, hora, minuto in sorted(candidatos):
        if 0 <= hora <= 23 and 0 <= minuto <= 59:
            return f"{hora:02d}:{minuto:02d}"
    return padrao

def sugerir_agendamento(data_obra, horario_texto):
    """Sugere quando criar o chamado: D-1 da obra, na hora lida da notificação.

    Devolve `(data, hora, horario_lido)`. `horario_lido` é None quando não deu
    para extrair nada do texto e a hora veio do padrão - a tela usa isso para
    avisar que o valor é um chute, não algo que estava na notificação.
    """
    lido = extrair_primeiro_horario(horario_texto, padrao=None)
    hora = datetime.strptime(lido or HORARIO_AGENDAMENTO_PADRAO, "%H:%M").time()
    return data_obra - timedelta(days=1), hora, lido

def descrever_distancia_da_obra(data_agendamento, data_obra):
    """'D-1', 'D-3', 'no mesmo dia' ou 'D+2' — para o resumo não mentir.

    O padrão sugerido é D-1, mas o campo é editável; escrever "D-1" fixo no
    resumo estaria errado assim que o usuário mudasse a data.
    """
    dias = (data_obra - data_agendamento).days
    if dias > 0:
        return f"D-{dias}"
    if dias == 0:
        return "no mesmo dia"
    return f"D+{abs(dias)}"

# Rótulos do seletor "quando criar". Ficam como constantes porque o texto é
# comparado para decidir o fluxo - literal repetido aqui viraria bug silencioso.
MODO_CRIAR_AGORA = "▶️ Criar chamado agora"
MODO_AGENDAR = "🗓️ Agendar chamado"

CHANGELOG_PATH = os.path.join(BASE_DIR, "CHANGELOG.md")

def carregar_changelog():
    try:
        with open(CHANGELOG_PATH, "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return None

def obter_cidades_empresa(empresa):
    return sorted(CIDADES_POR_EMPRESA.get(empresa, {}).keys())

def obter_regiao_cidade(empresa, city):
    return CIDADES_POR_EMPRESA.get(empresa, {}).get(city, "")

# Navegadores e drivers instalados pelo próprio sistema operacional. A ordem
# importa: onde existe google-chrome (produção x86 atual) nada muda, porque ele
# vem primeiro e o Selenium já o encontra sozinho. O Chromium só entra em cena
# onde o Chrome não existe - caso do ARM64, para o qual o Google não publica
# build do Chrome (validado em hardware Ampere: Chromium 151 roda o fluxo todo).
NAVEGADORES_DO_SISTEMA = ("/usr/bin/google-chrome", "/usr/bin/google-chrome-stable",
                          "/usr/bin/chromium", "/usr/bin/chromium-browser")
DRIVERS_DO_SISTEMA = ("/usr/bin/chromedriver", "/usr/lib/chromium/chromedriver",
                      "/usr/lib/chromium-browser/chromedriver")

def _primeiro_executavel(caminhos):
    """Primeiro caminho da lista que existe e é executável (None se nenhum)."""
    for caminho in caminhos:
        if os.path.isfile(caminho) and os.access(caminho, os.X_OK):
            return caminho
    return None

@st.cache_resource(show_spinner=False)
def obter_caminho_chromedriver():
    # Cacheado por processo (st.cache_resource) para não checar/baixar o driver
    # de novo a cada clique em "Iniciar Automação" - importante em ambientes
    # Docker/ZimaOS onde a saída de rede pode ser restrita ou lenta.
    #
    # O driver do sistema tem prioridade porque, quando existe, veio do mesmo
    # pacote do navegador e as versões batem por construção. O webdriver_manager
    # baixa por fora e pode dessincronizar do browser instalado - foi assim que
    # o robô quebrou num ambiente novo. Onde não há driver de sistema (produção
    # x86 hoje, e Windows local), o comportamento continua exatamente o de antes.
    driver_do_sistema = _primeiro_executavel(DRIVERS_DO_SISTEMA)
    if driver_do_sistema:
        logger.info(f"Usando chromedriver do sistema: {driver_do_sistema}")
        return driver_do_sistema
    return ChromeDriverManager().install()

# --- SENHA DO PAINEL ADMIN: HASH EM VEZ DE TEXTO PURO ---
# Guardar a senha em claro no .env significa que qualquer um com acesso ao
# servidor (ou a um backup do arquivo) a lê direto. Com PBKDF2 só fica o
# derivado, que não permite recuperar a senha original.
# Separador ":" de propósito: o python-dotenv expande padrões tipo "$nome", e
# como base64 usa letras/números, um "$" antes do salt poderia ser tratado como
# variável e sumir na leitura.
_PBKDF2_ALGO = "pbkdf2_sha256"
_PBKDF2_ITERACOES = 200_000

def gerar_hash_senha(senha, salt=None):
    """Devolve 'pbkdf2_sha256:<iteracoes>:<salt_b64>:<hash_b64>'."""
    salt = salt or secrets.token_bytes(16)
    derivado = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), salt, _PBKDF2_ITERACOES)
    return ":".join([
        _PBKDF2_ALGO, str(_PBKDF2_ITERACOES),
        base64.b64encode(salt).decode(), base64.b64encode(derivado).decode(),
    ])

def verificar_hash_senha(senha, hash_guardado):
    try:
        algo, iteracoes, salt_b64, esperado_b64 = (hash_guardado or "").split(":")
        if algo != _PBKDF2_ALGO:
            return False
        calculado = hashlib.pbkdf2_hmac(
            "sha256", senha.encode("utf-8"), base64.b64decode(salt_b64), int(iteracoes)
        )
        return hmac.compare_digest(calculado, base64.b64decode(esperado_b64))
    except Exception:
        return False  # hash malformado nunca deve liberar acesso

def senha_painel_confere(digitada, config):
    """Valida a senha do painel. Aceita hash (preferido) ou texto puro (legado).

    O modo texto puro continua funcionando de propósito: trocar direto para
    hash trancaria o painel de quem já tem `.env` em produção. A tela avisa
    para migrar. A comparação usa compare_digest para não vazar informação
    pelo tempo de resposta.
    """
    if not digitada:
        return False
    hash_configurado = (config.get("SENHA_PAINEL_ADMIN_HASH") or "").strip()
    if hash_configurado:
        return verificar_hash_senha(digitada, hash_configurado)
    texto_puro = config.get("SENHA_PAINEL_ADMIN") or ""
    if not texto_puro:
        return False
    return hmac.compare_digest(digitada, texto_puro)

def painel_usa_senha_em_texto_puro(config):
    return not (config.get("SENHA_PAINEL_ADMIN_HASH") or "").strip() and bool(config.get("SENHA_PAINEL_ADMIN"))

class ItemNaoEncontrado(Exception):
    """O item pedido não existe na lista do OTRS (fila, serviço, cliente...).

    Fica de fora dos tipos que o `retry` repete de propósito: se a opção não
    está no dropdown, tentar de novo não muda nada - só multiplica o tempo até
    o operador ver o erro. Diferente de um timeout, que costuma ser transitório.
    """

def retry(max_attempts=None, delay=None):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            instancia_robo = args[0] if args else None
            attempts = max_attempts
            wait_time = delay
            
            if attempts is None:
                attempts = int(instancia_robo.config.get("NUMERO_TENTATIVAS", "3")) if instancia_robo and hasattr(instancia_robo, 'config') else 3
            if wait_time is None:
                wait_time = int(instancia_robo.config.get("DELAY_ENTRE_TENTATIVAS", "2")) if instancia_robo and hasattr(instancia_robo, 'config') else 2

            for tentativa in range(1, attempts + 1):
                try:
                    return func(*args, **kwargs)
                except (TimeoutException, StaleElementReferenceException, NoSuchElementException) as e:
                    if tentativa == attempts:
                        logger.error(f"❌ {func.__name__} falhou após {attempts} tentativas: {e}")
                        raise
                    logger.warning(f"⚠️ {func.__name__} falhou (tentativa {tentativa}/{attempts}). Aguardando {wait_time}s...")
                    time.sleep(wait_time)
        return wrapper
    return decorator

def validar_dados(dados):
    erros = []
    assunto = dados.get('assunto', '') or ''
    if not assunto.strip():
        erros.append("Assunto é obrigatório")
    if not dados.get('localizacao') or len(dados['localizacao'].strip()) == 0:
        erros.append("Localização é obrigatória")
    
    empresa = dados.get('empresa', 'OnNet')
    city = dados.get('cidade', '').strip()
    if not city:
        erros.append("Cidade deve ser selecionada")
    else:
        cidades_validas = CIDADES_POR_EMPRESA.get(empresa, CIDADES_POR_EMPRESA.get("OnNet", {}))
        if city not in cidades_validas:
            erros.append(f"A cidade '{city}' não é válida para a empresa '{empresa}'.")

    if len(assunto) < 5:
        erros.append("Assunto deve ter no mínimo 5 caracteres")
    if len(assunto) > 200:
        erros.append("Assunto não pode exceder 200 caracteres")
    return erros

# --- BLOQUEIO DE TENTATIVAS DO PAINEL ADMIN (persistido em disco) ---
# Usar apenas st.session_state não funciona como trava: um F5 no navegador
# cria uma sessão nova e zera o contador. Persistindo em arquivo, o bloqueio
# sobrevive a reloads da página e a reinícios do processo do Streamlit.
# --- TRAVA DE EXECUÇÃO ÚNICA DA AUTOMAÇÃO ---
# Cada execução abre um Chrome inteiro. Dois operadores clicando "Iniciar" ao
# mesmo tempo levantavam dois navegadores no servidor (que é compartilhado com
# vários outros serviços) e ainda usavam a mesma sessão do OTRS em paralelo.
# A trava é um arquivo porque precisa valer entre sessões diferentes do
# Streamlit - `session_state` é por usuário e não serviria.
AUTOMACAO_LOCK_FILE = os.path.join(LOG_DIR, ".automacao_em_andamento.json")
# Uma execução normal leva ~2-4 min. Passou disso, presumimos que morreu (queda
# do container, erro fatal) e liberamos - senão uma falha travaria o app para
# sempre, o que seria pior que o problema original.
AUTOMACAO_LOCK_TIMEOUT_MIN = 15

def _ler_lock_automacao():
    try:
        with open(AUTOMACAO_LOCK_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None

def adquirir_lock_automacao(quem="operador"):
    """Tenta reservar a automação. Devolve (conseguiu, info_do_dono_atual)."""
    if os.path.exists(AUTOMACAO_LOCK_FILE):
        atual = _ler_lock_automacao()
        obsoleta = True
        if atual:
            try:
                inicio = datetime.fromisoformat(atual.get("inicio", ""))
                if agora_br() - inicio < timedelta(minutes=AUTOMACAO_LOCK_TIMEOUT_MIN):
                    return False, atual  # execução de verdade em andamento
                logger.warning("⚠️ Trava de automação expirada (execução anterior não terminou); liberando.")
            except (ValueError, TypeError):
                logger.warning("⚠️ Trava de automação com data inválida; liberando.")
        else:
            logger.warning("⚠️ Trava de automação ilegível/corrompida; liberando.")
        if obsoleta:
            # Precisa apagar de fato: o O_EXCL abaixo falha se o arquivo existir,
            # e sem isso uma execução que morreu travaria o app até o timeout.
            liberar_lock_automacao()

    try:
        # O_EXCL torna a criação atômica: se dois cliques chegarem juntos, só um
        # cria o arquivo e o outro recebe FileExistsError.
        fd = os.open(AUTOMACAO_LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"inicio": agora_br().isoformat(), "quem": quem}, f)
        return True, None
    except FileExistsError:
        return False, _ler_lock_automacao()
    except OSError as e:
        # Não conseguir criar a trava não pode impedir o trabalho de acontecer.
        logger.warning(f"⚠️ Não foi possível criar a trava de automação ({e}); seguindo sem ela.")
        return True, None

def liberar_lock_automacao():
    try:
        os.remove(AUTOMACAO_LOCK_FILE)
    except FileNotFoundError:
        pass
    except OSError as e:
        logger.warning(f"⚠️ Não foi possível remover a trava de automação: {e}")

LOCKOUT_FILE = os.path.join(BASE_DIR, ".painel_lockout.json")
LOCKOUT_MAX_TENTATIVAS = 5
LOCKOUT_DURACAO_MINUTOS = 15

def _ler_lockout():
    try:
        with open(LOCKOUT_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"tentativas": 0, "bloqueado_ate": None}

def _salvar_lockout(estado):
    with open(LOCKOUT_FILE, "w", encoding="utf-8") as f:
        json.dump(estado, f)

def _registrar_tentativa_falha_painel():
    estado = _ler_lockout()
    estado["tentativas"] = estado.get("tentativas", 0) + 1
    if estado["tentativas"] >= LOCKOUT_MAX_TENTATIVAS:
        estado["bloqueado_ate"] = (agora_br() + timedelta(minutes=LOCKOUT_DURACAO_MINUTOS)).isoformat()
    _salvar_lockout(estado)

def _resetar_lockout_painel():
    _salvar_lockout({"tentativas": 0, "bloqueado_ate": None})

def _painel_esta_bloqueado():
    bloqueado_ate = _ler_lockout().get("bloqueado_ate")
    if bloqueado_ate:
        try:
            data_limite = datetime.fromisoformat(bloqueado_ate)
            if agora_br() < data_limite:
                return True, data_limite
        except (ValueError, TypeError):
            # TypeError cobre um `bloqueado_ate` naive salvo por uma versão
            # anterior do código (antes do fuso fixo) - melhor destravar do
            # que quebrar a aba inteira comparando aware com naive.
            pass
    return False, None

# --- HISTÓRICO DE CHAMADOS (SQLite) ---
# O banco fica dentro de LOG_DIR de propósito: essa pasta já é montada como
# volume no docker-compose (./logs:/app/logs), então o histórico sobrevive a
# reinícios/rebuilds do container sem precisar mexer no compose.
HISTORICO_DB_PATH = os.path.join(LOG_DIR, "historico.db")

# Colunas de status acrescentadas depois da criação original da tabela. Como já
# existe banco em produção com o schema antigo (4 colunas), a migração é feita
# com ALTER TABLE condicional a cada abertura de conexão - barato e idempotente.
_COLUNAS_STATUS = {
    "status_pai": "TEXT",          # "Aberto" / "Fechado" / "Desconhecido"
    "estado_pai": "TEXT",          # texto cru do OTRS, ex. "fechado com êxito"
    "status_filho": "TEXT",
    "estado_filho": "TEXT",
    "status_verificado_em": "TEXT",
}

def _conexao_historico():
    conn = sqlite3.connect(HISTORICO_DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS chamados (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            data_criacao TEXT NOT NULL,
            assunto TEXT NOT NULL,
            chamado_pai TEXT,
            chamado_filho TEXT
        )
    """)
    existentes = {linha[1] for linha in conn.execute("PRAGMA table_info(chamados)")}
    for coluna, tipo in _COLUNAS_STATUS.items():
        if coluna not in existentes:
            conn.execute(f"ALTER TABLE chamados ADD COLUMN {coluna} {tipo}")
    return conn

def classificar_estado_otrs(texto_estado):
    """Converte o estado do OTRS (texto livre, configurável) em Aberto/Fechado.

    A lista de estados do Znuny é configurável por instalação, então em vez de
    depender do StateID numérico classificamos pelo texto. Só é considerado
    fechado o que claramente encerra o chamado; qualquer outra coisa (novo,
    aberto, pendente, ou um estado customizado desconhecido) conta como Aberto,
    que é o padrão seguro para uma tela de "o que ainda precisa de atenção".
    """
    t = (texto_estado or "").strip().lower()
    if not t:
        return "Desconhecido"
    encerrados = ("fechado", "closed", "mesclado", "merged", "removido", "removed", "cancelad")
    return "Fechado" if t.startswith(encerrados) else "Aberto"

def salvar_chamado_historico(assunto, chamado_pai, chamado_filho):
    with _conexao_historico() as conn:
        conn.execute(
            "INSERT INTO chamados (data_criacao, assunto, chamado_pai, chamado_filho,"
            " status_pai, status_filho) VALUES (?, ?, ?, ?, ?, ?)",
            (agora_br().strftime("%d/%m/%Y %H:%M:%S"), assunto, chamado_pai, chamado_filho,
             # Recém-criado no OTRS nasce aberto; a verificação real vem depois.
             "Aberto" if chamado_pai else None,
             "Aberto" if chamado_filho else None),
        )

def listar_chamados_historico():
    with _conexao_historico() as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.execute(
            "SELECT data_criacao, assunto, chamado_pai, chamado_filho, status_pai, estado_pai,"
            " status_filho, estado_filho, status_verificado_em FROM chamados ORDER BY id DESC"
        )
        return [dict(row) for row in cursor.fetchall()]

def numeros_para_verificar(somente_pendentes=True):
    """Números de chamado que precisam ter o status consultado no OTRS.

    Por padrão pula os que já constam como Fechado: chamado encerrado raramente
    reabre e cada consulta custa um carregamento de página no OTRS.
    """
    numeros = set()
    for reg in listar_chamados_historico():
        for campo_num, campo_status in (("chamado_pai", "status_pai"), ("chamado_filho", "status_filho")):
            num = (reg.get(campo_num) or "").strip()
            if not num:
                continue
            if somente_pendentes and reg.get(campo_status) == "Fechado":
                continue
            numeros.add(num)
    return sorted(numeros)

def atualizar_status_no_historico(mapa_estados):
    """Grava os estados consultados. `mapa_estados` = {numero_chamado: texto_estado}."""
    if not mapa_estados:
        return 0
    carimbo = agora_br().strftime("%d/%m/%Y %H:%M:%S")
    alterados = 0
    with _conexao_historico() as conn:
        for numero, texto_estado in mapa_estados.items():
            simples = classificar_estado_otrs(texto_estado)
            for campo_num, campo_status, campo_estado in (
                ("chamado_pai", "status_pai", "estado_pai"),
                ("chamado_filho", "status_filho", "estado_filho"),
            ):
                cur = conn.execute(
                    f"UPDATE chamados SET {campo_status} = ?, {campo_estado} = ?,"
                    f" status_verificado_em = ? WHERE {campo_num} = ?",
                    (simples, texto_estado, carimbo, numero),
                )
                alterados += cur.rowcount
    return alterados

# --- AGENDAMENTO DE CHAMADOS ---
# A notificação da troca chega com dias de antecedência, mas o chamado só faz
# sentido perto da obra. Aqui ficam a persistência do agendamento e a execução
# de um agendamento já gravado. Mora no MESMO banco do histórico (logs/, que é
# o diretório do bind mount e portanto sobrevive a restart do container).
#
# `_conexao_agendamentos()` é separada de `_conexao_historico()` de propósito:
# são tabelas independentes e não vale a pena mexer numa função que já roda em
# produção com dados reais. As duas abrem o mesmo arquivo .db, o que o SQLite
# resolve sem problema.
AGENDAMENTOS_ANEXOS_DIR = os.path.join(BASE_DIR, "agendamentos_anexos")

# Diretório PRÓPRIO, fora de temp_uploads/: aquele é varrido a cada 24h
# (limpar_uploads_antigos) e um agendamento para daqui a 10 dias perderia a
# foto da localização - exatamente o bug que a v1.14.0 corrigiu, ressuscitado
# por outro caminho. Aqui os anexos só somem quando o agendamento termina.
AG_PENDENTE = "pendente"
AG_EXECUTANDO = "executando"    # reivindicado por alguém; ninguém mais pega
AG_EXECUTADO = "executado"
AG_ERRO = "erro"
AG_CANCELADO = "cancelado"
AG_REVISAO = "revisao"          # venceu depois da obra: não executa sozinho
AG_STATUS_ABERTOS = (AG_PENDENTE, AG_REVISAO, AG_EXECUTANDO)

def _conexao_agendamentos():
    conn = sqlite3.connect(HISTORICO_DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS agendamentos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            criado_em TEXT NOT NULL,
            executar_em TEXT NOT NULL,
            status TEXT NOT NULL,
            dados_json TEXT NOT NULL,
            arquivos_json TEXT,
            enviar_whats INTEGER DEFAULT 0,
            data_obra TEXT,
            tentativas INTEGER DEFAULT 0,
            ultimo_erro TEXT,
            executado_em TEXT,
            chamado_pai TEXT,
            chamado_filho TEXT
        )
    """)
    return conn

def _iso_br(dt):
    """Carimbo ISO-8601 com offset fixo -03:00, ordenável como texto.

    O histórico grava "DD/MM/YYYY HH:MM:SS", que é formato de exibição e não
    serve para comparar/ordenar. Como o offset é sempre o mesmo, comparação
    lexicográfica de string equivale a comparação cronológica.
    """
    return dt.astimezone(FUSO_BRASIL).isoformat(timespec="seconds")

def criar_agendamento(executar_em, dados, arquivos, enviar_whats, data_obra):
    """Grava um agendamento pendente. Devolve o id criado.

    Os anexos são MOVIDOS de temp_uploads/ para agendamentos_anexos/ - se
    ficassem no temporário, a varredura de 24h os apagaria antes da hora.
    """
    os.makedirs(AGENDAMENTOS_ANEXOS_DIR, exist_ok=True)
    guardados = []
    for origem in (arquivos or []):
        try:
            destino = os.path.join(AGENDAMENTOS_ANEXOS_DIR, os.path.basename(origem))
            os.replace(origem, destino)   # mesmo filesystem (ambos sob BASE_DIR)
            guardados.append(destino)
        except OSError as e:
            logger.warning(f"Não consegui guardar o anexo {origem} do agendamento: {e}")

    dados_sem_arquivos = {k: v for k, v in dados.items() if k != "arquivos"}
    with _conexao_agendamentos() as conn:
        cur = conn.execute(
            "INSERT INTO agendamentos (criado_em, executar_em, status, dados_json,"
            " arquivos_json, enviar_whats, data_obra) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (_iso_br(agora_br()), _iso_br(executar_em), AG_PENDENTE,
             json.dumps(dados_sem_arquivos, ensure_ascii=False),
             json.dumps(guardados, ensure_ascii=False), 1 if enviar_whats else 0, data_obra),
        )
        novo_id = cur.lastrowid
    logger.info(
        f"Agendamento #{novo_id} criado para {executar_em.strftime('%d/%m/%Y %H:%M')} "
        f"({dados.get('cidade')}/{dados.get('empresa')}, obra em {data_obra}, "
        f"{len(guardados)} anexo(s))"
    )
    return novo_id

def listar_agendamentos(somente_abertos=False):
    with _conexao_agendamentos() as conn:
        conn.row_factory = sqlite3.Row
        sql = "SELECT * FROM agendamentos"
        if somente_abertos:
            marcadores = ",".join("?" * len(AG_STATUS_ABERTOS))
            sql += f" WHERE status IN ({marcadores})"
        sql += " ORDER BY executar_em ASC"
        cur = conn.execute(sql, AG_STATUS_ABERTOS if somente_abertos else ())
        return [dict(r) for r in cur.fetchall()]

def obter_agendamento(ag_id):
    with _conexao_agendamentos() as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.execute("SELECT * FROM agendamentos WHERE id = ?", (ag_id,))
        linha = cur.fetchone()
        return dict(linha) if linha else None

def atualizar_datahora_agendamento(ag_id, novo_dt):
    """Reagenda. Só mexe no que ainda está em aberto, para não 'ressuscitar'
    um agendamento já executado ou cancelado."""
    marcadores = ",".join("?" * len(AG_STATUS_ABERTOS))
    with _conexao_agendamentos() as conn:
        cur = conn.execute(
            f"UPDATE agendamentos SET executar_em = ?, status = ? WHERE id = ?"
            f" AND status IN ({marcadores})",
            (_iso_br(novo_dt), AG_PENDENTE, ag_id, *AG_STATUS_ABERTOS),
        )
        return cur.rowcount > 0

def cancelar_agendamento(ag_id):
    marcadores = ",".join("?" * len(AG_STATUS_ABERTOS))
    with _conexao_agendamentos() as conn:
        cur = conn.execute(
            f"UPDATE agendamentos SET status = ? WHERE id = ? AND status IN ({marcadores})",
            (AG_CANCELADO, ag_id, *AG_STATUS_ABERTOS),
        )
        cancelou = cur.rowcount > 0
    if cancelou:
        _remover_anexos_agendamento(ag_id)
        logger.info(f"Agendamento #{ag_id} cancelado.")
    return cancelou

def _finalizar_agendamento(ag_id, status, chamado_pai=None, chamado_filho=None, erro=None):
    with _conexao_agendamentos() as conn:
        conn.execute(
            "UPDATE agendamentos SET status = ?, executado_em = ?, chamado_pai = ?,"
            " chamado_filho = ?, ultimo_erro = ?, tentativas = tentativas + 1 WHERE id = ?",
            (status, _iso_br(agora_br()), chamado_pai, chamado_filho, erro, ag_id),
        )

def _remover_anexos_agendamento(ag_id):
    """Apaga os arquivos de um agendamento encerrado (executado/cancelado)."""
    ag = obter_agendamento(ag_id)
    if not ag:
        return
    for caminho in json.loads(ag.get("arquivos_json") or "[]"):
        try:
            if os.path.isfile(caminho):
                os.remove(caminho)
        except OSError:
            pass

def _fim_do_dia_obra(data_obra_txt):
    """Último instante da data da obra ('DD/MM/YYYY'). None se não der para ler."""
    try:
        d = datetime.strptime(data_obra_txt, "%d/%m/%Y").date()
    except (ValueError, TypeError):
        return None
    return datetime.combine(d, datetime.max.time()).replace(tzinfo=FUSO_BRASIL)

def agendamentos_a_executar(agora=None):
    """Separa os vencidos em (executar, revisar), aplicando a política de atraso.

    O bot pode estar parado na hora marcada (container reiniciado, servidor
    desligado), então na volta é preciso decidir o que fazer com o que passou:

    - venceu mas a OBRA ainda não passou -> executa, registrando o atraso. O
      chamado continua útil para a equipe de campo.
    - venceu e a obra JÁ passou -> não executa sozinho; vira "pendente de
      revisão". Abrir chamado de troca de poste para obra que já aconteceu
      gera trabalho inútil na fila da equipe, o que é pior que não abrir.

    Quando a data da obra não é legível, o critério de desempate é executar -
    é o comportamento que o operador pediu ao agendar.
    """
    agora = agora or agora_br()
    executar, revisar = [], []
    for ag in listar_agendamentos(somente_abertos=True):
        if ag["status"] != AG_PENDENTE:
            continue  # já está em revisão, aguardando decisão humana
        try:
            if datetime.fromisoformat(ag["executar_em"]) > agora:
                continue  # ainda não chegou a hora
        except (ValueError, TypeError):
            logger.warning(f"Agendamento #{ag['id']} com executar_em inválido; mandando para revisão.")
            revisar.append(ag)
            continue
        limite = _fim_do_dia_obra(ag.get("data_obra"))
        (revisar if (limite and agora > limite) else executar).append(ag)
    return executar, revisar

def reivindicar_agendamento(ag_id):
    """Marca como 'executando' e devolve True só para quem conseguiu primeiro.

    Sem isso haveria janela para chamado DUPLICADO: dois ciclos do executor (ou
    o executor e o botão "criar agora") podem ler o mesmo agendamento pendente
    antes de qualquer um terminar. A trava de automação só serializa - o
    segundo esperaria e abriria o chamado de novo. O UPDATE condicional resolve
    porque o SQLite garante atomicidade dele.

    Aceita sair de 'revisao' também: ali é o operador forçando de propósito.
    """
    with _conexao_agendamentos() as conn:
        cur = conn.execute(
            "UPDATE agendamentos SET status = ? WHERE id = ? AND status IN (?, ?)",
            (AG_EXECUTANDO, ag_id, AG_PENDENTE, AG_REVISAO),
        )
        return cur.rowcount > 0

def devolver_agendamento_para_pendente(ag_id):
    """Desfaz a reivindicação quando a execução não chegou a começar."""
    with _conexao_agendamentos() as conn:
        conn.execute(
            "UPDATE agendamentos SET status = ? WHERE id = ? AND status = ?",
            (AG_PENDENTE, ag_id, AG_EXECUTANDO),
        )

def destravar_execucoes_interrompidas():
    """Devolve para 'pendente' o que ficou preso em 'executando'.

    Roda uma vez, na subida do processo: se há registro em 'executando' nesse
    momento, é porque o processo anterior morreu no meio (container reiniciado,
    queda do servidor) - não existe execução de verdade em andamento. Vale
    porque só há um container do app; com mais de um, isto precisaria de dono
    e expiração, como a trava de automação.
    """
    with _conexao_agendamentos() as conn:
        cur = conn.execute(
            "UPDATE agendamentos SET status = ? WHERE status = ?", (AG_PENDENTE, AG_EXECUTANDO)
        )
        if cur.rowcount:
            logger.warning(
                f"{cur.rowcount} agendamento(s) presos em '{AG_EXECUTANDO}' de uma execução "
                f"interrompida foram devolvidos para '{AG_PENDENTE}'."
            )
        return cur.rowcount

def marcar_para_revisao(ag_id, motivo):
    with _conexao_agendamentos() as conn:
        conn.execute(
            "UPDATE agendamentos SET status = ?, ultimo_erro = ? WHERE id = ? AND status = ?",
            (AG_REVISAO, motivo, ag_id, AG_PENDENTE),
        )
    logger.warning(f"Agendamento #{ag_id} marcado para revisão: {motivo}")

def limpar_anexos_agendamentos_orfaos():
    """Remove arquivos de agendamentos_anexos/ que ninguém mais referencia.

    Rede de segurança para restos de agendamento encerrado cuja limpeza falhou.
    Só apaga o que NÃO está referenciado por agendamento em aberto - por isso
    não tem prazo em horas, diferente da varredura de temp_uploads/.
    """
    removidos = 0
    try:
        if not os.path.isdir(AGENDAMENTOS_ANEXOS_DIR):
            return 0
        em_uso = set()
        for ag in listar_agendamentos(somente_abertos=True):
            for caminho in json.loads(ag.get("arquivos_json") or "[]"):
                em_uso.add(os.path.basename(caminho))
        for nome in os.listdir(AGENDAMENTOS_ANEXOS_DIR):
            if nome in em_uso:
                continue
            try:
                caminho = os.path.join(AGENDAMENTOS_ANEXOS_DIR, nome)
                if os.path.isfile(caminho):
                    os.remove(caminho)
                    removidos += 1
            except OSError:
                continue
    except Exception:
        pass  # limpeza nunca pode impedir o app de iniciar
    return removidos

# --- NOTIFICAÇÃO VIA WHATSAPP (Evolution GO) ---
# Recurso experimental (checkbox "Enviar chamado via Whatsapp"): avisa um
# supervisor regional por WhatsApp depois que o chamado é criado com sucesso.
# A Evolution GO roda no mesmo servidor ZimaOS (network_mode: host no
# docker-compose, então "127.0.0.1:4100" já alcança). A API usa rotas
# /send/text e /send/media (não o padrão /message/sendText/{instance} do
# Evolution Node) e autentica com o header "apikey" = token da instância.
def saudacao_por_horario(agora=None):
    """06:00-11:59 Bom dia | 12:00-17:59 Boa tarde | 18:00-05:59 Boa noite."""
    hora = (agora or agora_br()).hour
    if 6 <= hora < 12:
        return "Bom dia"
    if 12 <= hora < 18:
        return "Boa tarde"
    return "Boa noite"

def montar_mensagem_whatsapp(dados, chamado_filho, url_chamado, agora=None):
    agora = agora or agora_br()
    return (
        f"{saudacao_por_horario(agora)}!\n"
        f"Foi criado o chamado \"{dados['assunto']}\" com número \"{chamado_filho or '?'}\"\n"
        f"\n"
        f"Data: {agora.strftime('%d/%m/%Y')}\n"
        # Horário do CHAMADO (digitado no formulário), não o horário de envio -
        # o campo aceita texto livre (ex. "7:00 as 16:00", "manhã"), diferente
        # do horário em que a mensagem de WhatsApp é efetivamente disparada.
        f"Horario: {dados['horario']}\n"
        f"Cidade: {dados['cidade']}\n"
        f"Regional: {dados['regiao']}\n"
        f"Quantidade de Postes: {dados['qtd_postes']}\n"
        f"Localização: {dados['localizacao']}\n"
        f"\n"
        f"Para mais detalhes acessar o chamado no OTRS pelo Link {url_chamado}"
    )

class EvolutionWhatsApp:
    """Cliente mínimo da Evolution GO. Cada chamada tem timeout curto e não
    deixa exceção de rede escapar - quem decide o que fazer com falha é
    quem chama (aqui, sempre `notificar_supervisor_whatsapp`, que é best-effort)."""

    def __init__(self, config):
        self.base_url = (config.get("EVOLUTION_API_URL") or "").rstrip("/")
        self.api_key = config.get("EVOLUTION_API_KEY", "")

    def _post(self, rota, payload):
        resp = requests.post(
            f"{self.base_url}{rota}",
            json=payload,
            headers={"apikey": self.api_key, "Content-Type": "application/json"},
            timeout=(5, 20),
        )
        resp.raise_for_status()
        return resp

    def enviar_texto(self, numero, texto):
        self._post("/send/text", {"number": numero, "text": texto})

    def enviar_midia(self, numero, caminho_arquivo, legenda):
        """Envia imagem ou documento, conforme a extensão. Devolve o tipo usado.

        `type` "image" para foto e "document" para o resto (PDF) - ambos
        confirmados por envio real. Mandar PDF como "image" geraria mídia
        quebrada no WhatsApp.
        """
        tipo = "image" if eh_imagem(caminho_arquivo) else "document"
        with open(caminho_arquivo, "rb") as f:
            # A Evolution GO quer base64 "puro" no campo `url` - um prefixo
            # data:<mime>;base64, (comum em outras APIs) faz ela responder
            # 400 "invalid base64 encoding". Confirmado por teste real.
            b64 = base64.b64encode(f.read()).decode("utf-8")
        self._post("/send/media", {
            "number": numero,
            "type": tipo,
            "url": b64,
            "caption": legenda,
            # No documento é o filename que o WhatsApp mostra para quem recebe,
            # então a extensão precisa vir junto.
            "filename": os.path.basename(caminho_arquivo),
        })
        return tipo

def notificar_supervisor_whatsapp(config, dados, chamado_filho, caminhos_imagens, status_cb=None):
    """Best-effort: qualquer falha aqui é logada e engolida - o WhatsApp é um
    aviso extra, nunca pode derrubar o resultado de sucesso da criação do
    chamado no OTRS (que já aconteceu antes desta função ser chamada)."""
    def avisar(msg):
        logger.info(msg)
        if status_cb:
            status_cb(msg)

    try:
        destinos = resolver_destinos_whatsapp(dados.get("cidade"), dados.get("regiao"))
        if not destinos:
            avisar("⚠️ WhatsApp: nenhum destinatário configurado para esta cidade/regional - notificação pulada.")
            return False

        url_template = config.get("OTRS_URL_CHAMADO", "")
        url_chamado = url_template.format(numero=chamado_filho or "") if chamado_filho else url_template.format(numero="")
        texto = montar_mensagem_whatsapp(dados, chamado_filho, url_chamado)

        cliente = EvolutionWhatsApp(config)
        # Um anexo por notificação: imagem tem preferência (é o que a equipe de
        # campo precisa bater o olho); não havendo, vai o PDF como documento.
        disponiveis = [a for a in (caminhos_imagens or []) if os.path.exists(a)]
        anexo = next((a for a in disponiveis if eh_imagem(a)), None) or (disponiveis[0] if disponiveis else None)
        if not anexo and caminhos_imagens:
            logger.info("Nenhum anexo acessível; o WhatsApp vai só com o texto.")

        # Cada destinatário é independente: uma falha (número inválido, por
        # exemplo) não pode impedir que os outros recebam.
        enviados = 0
        for rotulo, numero in destinos:
            try:
                avisar(f"📲 Enviando WhatsApp para {rotulo}...")
                cliente.enviar_texto(numero, texto)
                if anexo:
                    tipo = cliente.enviar_midia(numero, anexo, f"Anexo {chamado_filho or '?'}")
                    logger.info(f"Anexo enviado a {rotulo} como {tipo}: {os.path.basename(anexo)}")
                enviados += 1
                avisar(f"✅ WhatsApp enviado para {rotulo}.")
            except Exception as e:
                logger.warning(f"⚠️ Falha ao enviar WhatsApp para {rotulo}: {e}", exc_info=True)
                avisar(f"⚠️ Falha ao enviar para {rotulo}: {e}")

        avisar(f"📲 WhatsApp: {enviados} de {len(destinos)} destinatário(s) notificado(s).")
        return enviados > 0
    except Exception as e:
        logger.warning(f"⚠️ Falha ao notificar via WhatsApp (chamado seguiu criado normalmente): {e}", exc_info=True)
        if status_cb:
            status_cb(f"⚠️ Falha ao notificar via WhatsApp: {e}")
        return False

# ==============================================================================
# 1. GERENCIADOR DE CONFIGURAÇÃO (.env)
# ==============================================================================
class ConfigManager:
    def __init__(self, filepath=".env"):
        diretorio_do_script = os.path.dirname(os.path.abspath(__file__))
        self.filepath = os.path.join(diretorio_do_script, filepath)
        
        self.config = {
            "USUARIO": "", "SENHA": "", "TIMEOUT_PADRAO": "20",
            "TIMEOUT_LOGIN": "15", "TIMEOUT_NAVEGACAO": "10",
            "MODO_HEADLESS": "True", "MODO_DEBUG": "True",
            "NUMERO_TENTATIVAS": "3", "DELAY_ENTRE_TENTATIVAS": "2",
            "URL_SISTEMA": "https://atende.sempre.net.br/",
            "SENHA_PAINEL_ADMIN": "",  # legado, em texto puro; prefira o _HASH abaixo
            "SENHA_PAINEL_ADMIN_HASH": "",  # PBKDF2 gerado pelo próprio painel
            # Notificação via WhatsApp (Evolution GO) - opcional, ver README/CLAUDE.md
            "EVOLUTION_API_URL": "http://127.0.0.1:4100",
            "EVOLUTION_API_KEY": "",  # token da instância; nunca versionar
            "WHATSAPP_DESTINO": "",
            "OTRS_URL_CHAMADO": "https://atende.sempre.net.br/znuny/index.pl?Action=AgentTicketZoom;TicketNumber={numero}",
        }
        self.load()

    def load(self):
        if os.path.exists(self.filepath):
            load_dotenv(self.filepath, override=True)
        for key in self.config:
            val = os.getenv(key)
            if val is not None:
                self.config[key] = val

    def get(self, key, default=None):
        return self.config.get(key, default)

    def set(self, key, value):
        self.config[key] = str(value)

    def save(self):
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
                    new_lines.append(f"{key}={self.config[key]}\n")
                    written_keys.add(key)
                    continue
            new_lines.append(line)

        for key, val in self.config.items():
            if key not in written_keys:
                if new_lines and not new_lines[-1].endswith("\n"):
                    new_lines.append("\n")
                new_lines.append(f"{key}={val}\n")
        
        with open(self.filepath, "w", encoding="utf-8") as f:
            f.writelines(new_lines)
        os.environ.update(self.config)

# ==============================================================================
# 2. O ROBÔ (BACKEND - Selenium Headless Otimizado para Docker)
# ==============================================================================

# --- IDENTIDADE DOS ITENS SELECIONADOS NO OTRS ---
# Antes o robô escolhia os itens por POSIÇÃO (contando setas para baixo no
# dropdown). Isso falhava de um jeito perigoso: se o OTRS ganhasse uma fila
# nova antes da esperada, a contagem apontava para OUTRO item e o chamado era
# criado sem erro nenhum, só que na equipe errada. Agora tudo é escolhido pelo
# NOME; se o item não existir, o robô para com erro claro em vez de chutar.
#
# Os valores das <option> de fila vêm no formato "<id>||<caminho>" (ex.
# "314||DSO::PROJETOS OnNET::CEMIG OnNET"). Casamos só pelo caminho, porque o
# id numérico pode variar entre instalações do OTRS.
FILA_POR_EMPRESA = {
    "OnNet": "DSO::PROJETOS OnNET::CEMIG OnNET",
    "Sempre": "DSO::PROJETOS::CEMIG",
}

# Regional (como vem do cidades.json) -> fila ROT do chamado filho.
# Conferido item a item contra a ordem real do dropdown: o mapa antigo de
# setas apontava exatamente para estas filas.
FILA_ROT_POR_REGIONAL = {
    "Alto Paranaíba": "DSO::ROT::ALTO PARANAIBA",
    "Central Mineira": "DSO::ROT::CENTRAL MINEIRA",
    "Centro Oeste": "DSO::ROT::CENTRO OESTE",
    "Grande BH": "DSO::ROT::GRANDE BH",
    "Metropolitana 2 - Intersete": "DSO::ROT::METROPOLITANA 2 - INTERSETE",
    "Metrop. Sub 1": "DSO::ROT::METROPOLITANA SUB 1",
    "Metrop. Sub 2": "DSO::ROT::METROPOLITANA SUB 2",
    "Metrop. Sub 3": "DSO::ROT::METROPOLITANA SUB 3",
    "Noroeste de Minas": "DSO::ROT::NOROESTE DE MINAS",
    "Oeste de Minas": "DSO::ROT::OESTE DE MINAS",
    "Sul de Minas": "DSO::ROT::SUL",
}
# Antes, regional sem fila mapeada (ex. "São Paulo", das cidades Barueri/Cotia/
# Maravilhas) caía silenciosamente em NOROESTE DE MINAS - o chamado ia para a
# equipe errada sem ninguém perceber. Agora o robô para e avisa: é melhor o
# operador saber na hora do que descobrir depois que o chamado sumiu na fila
# errada. Para liberar uma regional nova, basta mapeá-la acima.

CLIENTE_BUSCA = "carlos"
CLIENTE_ESPERADO = "CARLOS AUGUSTO MATIAS"

# Cada fila tem seu próprio catálogo de serviços, e os nomes NÃO são iguais
# entre as empresas: na OnNet é "Troca de Postes" (plural) e na Sempre é
# "Troca de Poste" (singular). O código antigo não percebia isso porque
# buscava só por "troca" e contava setas.
SERVICO_PAI_POR_EMPRESA = {
    "OnNet": "Troca de Postes",
    "Sempre": "Troca de Poste",
}
SERVICO_FILHO = "Acompanhamento de Manutenção de Postes"
TIPO_CHAMADO = "Interno"
SLA_CHAMADO = "5 dias"
CONTRATO_BUSCA = "dso"

# JS que seleciona uma <option> e avisa o OTRS. O disparo tem que ser via
# jQuery: os campos "Modernize" do OTRS escondem o <select> real e as
# atualizações em cascata (Fila -> Serviço -> SLA) escutam o change do jQuery.
# --- ESCOLHA DO ARTIGO PARA A DIVISÃO ---
# O chamado pai nem sempre tem um artigo só: nas filas da Sempre o OTRS
# acrescenta notificações automáticas ("Ticket criado: ..."), e é a ÚLTIMA delas
# que fica aberta na tela. Como o link "Dividir" pertence ao artigo aberto, a
# divisão saía de uma notificação sem anexo - e o chamado filho nascia sem a
# imagem da localização, que é justamente o que a equipe de campo precisa ver.
# Nas filas da OnNet o problema não aparecia porque só existe um artigo.
_PREFIXO_NOTIFICACAO_AUTOMATICA = "ticket criado:"

_JS_LISTAR_ARTIGOS = r"""
const out = [];
document.querySelectorAll('#ArticleTableBody tr[id^="Row"]').forEach(tr => {
  // Coluna do clipe: <a class="Attachment">2</a> quando há anexo,
  // <span class="NoContent"></span> quando não há.
  const tdAnexo = tr.querySelector('td.Attachments');
  const linkAnexo = tdAnexo ? tdAnexo.querySelector('a.Attachment') : null;
  let anexos = 0;
  if (linkAnexo) {
    const n = parseInt((linkAnexo.textContent || '').trim(), 10);
    anexos = Number.isNaN(n) ? 1 : n;
  }
  // Cada linha carrega exatamente um ArticleID no HTML (conferido no OTRS real).
  // Se aparecer mais de um, deixamos nulo em vez de arriscar o artigo errado.
  const ids = [...new Set([...tr.outerHTML.matchAll(/ArticleID=(\d+)/g)].map(m => m[1]))];
  out.push({
    numero: parseInt(((tr.querySelector('td.No') || {}).innerText || '0').trim(), 10) || 0,
    assunto: ((tr.querySelector('td.Subject') || {}).innerText || '').trim(),
    anexos: anexos,
    article_id: ids.length === 1 ? ids[0] : null,
    ativo: /\bActive\b/.test(tr.className)
  });
});
return out;
"""

def escolher_artigo_para_dividir(artigos):
    """Decide de qual artigo sair a divisão. Devolve (artigo, motivo).

    Cascata, do critério mais forte para o mais fraco:
      1. artigos que têm anexo (é o e-mail original, o único que carrega a imagem);
      2. havendo empate, descarta as notificações automáticas do OTRS;
      3. persistindo, fica com o de menor número - o mais antigo.

    Nunca escolhe por posição fixa: a quantidade de artigos muda conforme a fila
    (1 na OnNet, 3 na Sempre) e pode mudar de novo.
    """
    candidatos = [a for a in (artigos or []) if a.get("article_id")]
    if not candidatos:
        return None, "nenhum artigo com ArticleID identificável"

    com_anexo = [a for a in candidatos if (a.get("anexos") or 0) >= 1]
    if com_anexo:
        escolhidos, motivo = com_anexo, "tem anexo"
    else:
        # Chamado aberto sem imagem: o formulário permite. Aqui NÃO abortamos -
        # seguimos pelos outros critérios, senão deixaríamos de criar o filho de
        # um chamado legítimo. O log registra que foi por falta de anexo.
        escolhidos, motivo = candidatos, "nenhum artigo tem anexo; usando os demais critérios"

    if len(escolhidos) > 1:
        sem_notificacao = [
            a for a in escolhidos
            if not (a.get("assunto") or "").strip().lower().startswith(_PREFIXO_NOTIFICACAO_AUTOMATICA)
        ]
        if sem_notificacao:
            escolhidos = sem_notificacao
            motivo += " + fora as notificações automáticas"

    escolhido = min(escolhidos, key=lambda a: a.get("numero") or 0)
    if len(escolhidos) > 1:
        motivo += " + o mais antigo"
    return escolhido, motivo

_JS_SELECIONAR_OPTION = """
const sel = document.querySelector(arguments[0]);
if (!sel) return {ok: false, erro: 'campo nao encontrado'};
const alvo = (arguments[1] || '').trim().toLowerCase();
// Alguns campos (o Serviço do chamado filho) fazem o OTRS abrir um confirm()
// nativo — "vai sobrescrever o texto, continuar?" — dentro do próprio evento
// de mudança. Esperar o alerta depois vira corrida: ele aparece no meio da
// chamada e derruba o Selenium. Respondendo aqui, de forma determinística,
// o diálogo nem chega a existir. `false` = "Cancelar", que é exatamente o que
// o robô respondia antes (mantém o texto que já montamos).
if (arguments[2]) { window.confirm = function () { return false; }; }
const opcoes = Array.from(sel.options);
// 1) casa pelo caminho depois de "||" (formato das filas), 2) pelo texto exato,
// 3) por texto contido - nessa ordem, do mais específico para o mais genérico.
let op = opcoes.find(o => (o.value || '').split('||').pop().trim().toLowerCase() === alvo)
      || opcoes.find(o => (o.text  || '').trim().toLowerCase() === alvo)
      || opcoes.find(o => (o.text  || '').trim().toLowerCase().includes(alvo));
if (!op) {
    return {ok: false, erro: 'item nao encontrado',
            disponiveis: opcoes.map(o => (o.text || '').trim()).filter(Boolean).slice(0, 40)};
}
sel.value = op.value;
if (window.jQuery) { window.jQuery(sel).trigger('change'); }
else { sel.dispatchEvent(new Event('change', {bubbles: true})); }
return {ok: true, texto: (op.text || '').trim(), valor: op.value};
"""

class OTRSRobot:
    def __init__(self, config_manager, status_callback=None):
        self.config = config_manager
        self.status_callback = status_callback
        self.driver = None
        # URL base do index.pl, capturada no login e usada depois para o logout.
        self.base_index = None

    def _fazer_logout(self):
        """Encerra a sessão no OTRS. Best-effort - nunca atrapalha o encerramento.

        Fechar só o navegador NÃO derruba a sessão: ela fica pendurada no
        servidor até expirar por inatividade. Como o OTRS limita sessões
        simultâneas por usuário, acumular sessões acaba fazendo os próximos
        logins serem recusados com "Limite de sessão por usuário atingido".
        """
        if not self.driver or not self.base_index:
            return
        try:
            # Precisa CLICAR no link da página, não montar a URL na mão: o Znuny
            # exige um ChallengeToken na querystring e recusa o logout sem ele
            # ("Ocorreu um erro"), deixando a sessão pendurada assim mesmo.
            # Procurado pelo href (e não pelo texto "Sair") para não depender
            # do idioma configurado no OTRS.
            links = self.driver.find_elements(By.CSS_SELECTOR, 'a[href*="Action=Logout"]')
            if not links:
                logger.warning("⚠️ Link de logout não encontrado; a sessão vai expirar sozinha.")
                return
            self.driver.execute_script("arguments[0].click();", links[0])
            WebDriverWait(self.driver, 10).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, "#User"))
            )
            logger.info("Sessão do OTRS encerrada (logout explícito).")
        except Exception as e:
            logger.warning(f"⚠️ Não foi possível encerrar a sessão do OTRS: {e}")

    def log_status(self, msg):
        if self.status_callback:
            self.status_callback(msg)
        logger.info(msg)

    def esperar_ajax(self, timeout=15):
        try:
            wait_ajax = WebDriverWait(self.driver, timeout)
            wait_ajax.until(lambda d: d.execute_script("return typeof jQuery === 'undefined' || jQuery.active === 0"))
            time.sleep(0.5)
        except Exception as e:
            logger.warning(f"⚠️ Tempo limite do AJAX atingido ({type(e).__name__}).")

    @retry()
    def selecionar_item(self, nome_campo, seletor_select, texto_alvo, wait_obj=None,
                        timeout_opcoes=20, suprimir_confirm=False):
        """Seleciona um item de um campo do OTRS pelo NOME (não por posição).

        `seletor_select` é o <select> real por trás do campo (ex. "#Dest"), não
        o input "_Search" que aparece na tela. Campos que dependem de AJAX
        (Serviço só carrega depois da Fila, SLA depois do Serviço) começam
        vazios, então esperamos as opções aparecerem antes de tentar casar.
        """
        self.log_status(f"📌 Preenchendo {nome_campo}...")
        try:
            wait_obj.until(EC.presence_of_element_located((By.CSS_SELECTOR, seletor_select)))

            # Espera o campo ter opções de verdade (mais que o "-" vazio).
            try:
                WebDriverWait(self.driver, timeout_opcoes).until(
                    lambda d: d.execute_script(
                        "const s=document.querySelector(arguments[0]);"
                        "return s ? Array.from(s.options).filter(o=>(o.value||'').trim()).length : 0;",
                        seletor_select) > 0
                )
            except TimeoutException:
                logger.warning(f"⚠️ {nome_campo}: nenhuma opção carregou em {timeout_opcoes}s; tentando mesmo assim.")

            resultado = self.driver.execute_script(
                _JS_SELECIONAR_OPTION, seletor_select, texto_alvo, suprimir_confirm)
            if not resultado or not resultado.get("ok"):
                disponiveis = (resultado or {}).get("disponiveis") or []
                raise ItemNaoEncontrado(
                    f"{nome_campo}: não achei '{texto_alvo}' em {seletor_select}. "
                    f"Opções disponíveis: {disponiveis}"
                )

            self.log_status(f"✅ OK ({nome_campo}: {resultado.get('texto')})")
            return resultado.get("texto")
        except Exception as e:
            logger.error(f"❌ ERRO em {nome_campo}: {e}")
            raise

    @retry()
    def selecionar_cliente(self, texto_busca, nome_esperado, wait_obj):
        """Escolhe o cliente no autocomplete pelo NOME, não pela posição na lista.

        O campo de cliente não é um <select> - é um autocomplete do jQuery UI,
        então aqui digitamos e clicamos no item certo da lista suspensa.
        """
        self.log_status("📌 Preenchendo CLIENTE...")
        try:
            campo = wait_obj.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "#ToCustomer")))
            campo.click()
            time.sleep(0.3)
            campo.send_keys(Keys.CONTROL + "a")
            campo.send_keys(Keys.BACKSPACE)
            campo.send_keys(texto_busca)

            # Espera a lista do autocomplete aparecer com algum item.
            WebDriverWait(self.driver, 20).until(
                lambda d: d.execute_script(
                    "return document.querySelectorAll('ul.ui-autocomplete li').length;") > 0
            )
            time.sleep(0.8)  # deixa a lista terminar de montar

            clicado = self.driver.execute_script("""
                const alvo = (arguments[0] || '').trim().toLowerCase();
                const itens = Array.from(document.querySelectorAll('ul.ui-autocomplete li'));
                const achado = itens.find(li => (li.textContent || '').toLowerCase().includes(alvo));
                if (!achado) {
                    return {ok: false, disponiveis: itens.map(li => (li.textContent||'').trim().slice(0,60)).slice(0, 25)};
                }
                achado.click();
                return {ok: true, texto: (achado.textContent || '').trim().slice(0, 80)};
            """, nome_esperado)

            if not clicado or not clicado.get("ok"):
                raise ItemNaoEncontrado(
                    f"CLIENTE: não achei '{nome_esperado}' no autocomplete. "
                    f"Opções: {(clicado or {}).get('disponiveis')}"
                )
            self.log_status(f"✅ OK (CLIENTE: {clicado.get('texto')})")
            return clicado.get("texto")
        except Exception as e:
            logger.error(f"❌ ERRO em CLIENTE: {e}")
            raise

    def _criar_driver(self, headless):
        """Cria o Chrome com as opções usadas tanto na automação quanto na consulta de status."""
        options = webdriver.ChromeOptions()
        # "normal" já é o padrão do Selenium; declarar explicitamente é inofensivo e
        # evita um bug de ambiente: em Python 3.14/3.15 o str-enum do Selenium é
        # serializado como "PageLoadStrategy.normal" e o chromedriver rejeita a
        # sessão. Em produção (Python 3.11) não muda nada.
        options.set_capability("pageLoadStrategy", "normal")
        # Em servidores/Docker/ZimaOS sem monitor, headless precisa ficar ligado -
        # sem isso o Chrome não consegue abrir e o robô quebra. Só desligue via
        # MODO_HEADLESS=False se estiver rodando localmente com ambiente gráfico.
        if headless:
            options.add_argument("--headless=new")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-gpu")
        options.add_argument("--window-size=1920,1080")
        # Só apontamos o binário quando o navegador do sistema NÃO é o Chrome:
        # nesse caso o Selenium procuraria "google-chrome", não acharia, e falharia.
        # Onde há Chrome (produção atual e Windows local) deixamos o Selenium
        # resolver sozinho, como sempre fez.
        navegador = _primeiro_executavel(NAVEGADORES_DO_SISTEMA)
        if navegador and "chromium" in navegador:
            logger.info(f"Google Chrome ausente; usando Chromium do sistema: {navegador}")
            options.binary_location = navegador
        return webdriver.Chrome(service=Service(obter_caminho_chromedriver()), options=options)

    def _fazer_login(self, wait_login, url_sistema, usuario, senha):
        """Login no OTRS. Retorna a URL base do index.pl (varia por instalação)."""
        self.driver.get(url_sistema)
        wait_login.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#User"))).send_keys(usuario)
        self.driver.find_element(By.CSS_SELECTOR, "#Password").send_keys(senha)
        self.driver.find_element(By.CSS_SELECTOR, "#LoginButton").click()
        wait_login.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#nav-Tickets")))
        self.base_index = self.driver.current_url.split("?")[0]
        return self.base_index

    def consultar_status_chamados(self, numeros):
        """Consulta o estado atual de cada chamado no OTRS. SOMENTE LEITURA.

        Abre a tela de detalhes (AgentTicketZoom aceita TicketNumber na URL) e lê
        o "selo" de estado do chamado. Não altera estado, fila, dono nem nada -
        apenas visualiza, então é seguro rodar quantas vezes quiser.

        Retorna {numero: texto_do_estado}. Números não encontrados ficam de fora.
        """
        resultados = {}
        if not numeros:
            return resultados

        timeout_login = int(self.config.get("TIMEOUT_LOGIN", "15"))
        timeout_navegacao = int(self.config.get("TIMEOUT_NAVEGACAO", "10"))
        url_sistema = self.config.get("URL_SISTEMA", "https://atende.sempre.net.br/")
        usuario = self.config.get("USUARIO", "")
        senha = self.config.get("SENHA", "")
        headless = str(self.config.get("MODO_HEADLESS", "True")).strip().lower() in ("true", "1", "yes", "sim")

        self.driver = None
        try:
            self.log_status(f"🔎 Consultando status de {len(numeros)} chamado(s) no OTRS...")
            self.driver = self._criar_driver(headless)
            wait_login = WebDriverWait(self.driver, timeout_login)
            wait_estado = WebDriverWait(self.driver, timeout_navegacao)

            try:
                base_index = self._fazer_login(wait_login, url_sistema, usuario, senha)
            except TimeoutException:
                self.log_status("❌ Falha no login ao consultar status. Verifique as credenciais.")
                return resultados

            for pos, numero in enumerate(numeros, start=1):
                self.log_status(f"🔎 ({pos}/{len(numeros)}) Chamado {numero}...")
                try:
                    self.driver.get(f"{base_index}?Action=AgentTicketZoom;TicketNumber={numero}")
                    # O estado aparece num selo com classe "StateID-<n>" na coluna lateral.
                    selo = wait_estado.until(EC.presence_of_element_located(
                        (By.CSS_SELECTOR, 'span.Value.pill[class*="StateID-"]')
                    ))
                    texto = (selo.text or "").strip()
                    if texto:
                        resultados[numero] = texto
                        logger.info(f"Status do chamado {numero}: {texto}")
                    else:
                        logger.warning(f"⚠️ Selo de estado vazio para o chamado {numero}.")
                except Exception as e:
                    # Chamado inexistente/sem permissão/tela diferente: registra e segue
                    # em frente, para um chamado problemático não abortar a atualização toda.
                    logger.warning(f"⚠️ Não foi possível ler o status do chamado {numero}: {type(e).__name__}")

            self.log_status(f"✅ Status atualizado para {len(resultados)} de {len(numeros)} chamado(s).")
            return resultados
        except Exception as e:
            logger.error(f"❌ Erro ao consultar status: {e}", exc_info=True)
            self.log_status(f"❌ Erro ao consultar status: {e}")
            return resultados
        finally:
            self._fazer_logout()
            if self.driver:
                try:
                    self.driver.quit()
                except Exception:
                    pass

    def executar(self, dados):
        self.driver = None
        timeout_padrao = int(self.config.get("TIMEOUT_PADRAO", "20"))
        timeout_login = int(self.config.get("TIMEOUT_LOGIN", "15"))
        timeout_navegacao = int(self.config.get("TIMEOUT_NAVEGACAO", "10"))
        url_sistema = self.config.get("URL_SISTEMA", "https://atende.sempre.net.br/")
        usuario = self.config.get("USUARIO", "")
        senha = self.config.get("SENHA", "")
        headless = str(self.config.get("MODO_HEADLESS", "True")).strip().lower() in ("true", "1", "yes", "sim")

        # Guardado fora do try: se algo estourar depois do chamado pai já ter
        # sido criado, precisamos devolver o número dele mesmo assim. Caso
        # contrário o chamado existe no OTRS e ninguém fica sabendo - foi o que
        # gerou chamados órfãos, criados e invisíveis para o histórico.
        num_chamado = None

        try:
            erros = validar_dados(dados)
            if erros:
                self.log_status(f"❌ Validação falhou: {', '.join(erros)}")
                return False, None, None
            
            modo_desc = "headless (sem interface gráfica)" if headless else "com interface gráfica"
            self.log_status(f"📱 Abrindo Chrome em modo {modo_desc} para [{dados['empresa']}]...")
            
            self.driver = self._criar_driver(headless)
            wait = WebDriverWait(self.driver, timeout_padrao)
            wait_login = WebDriverWait(self.driver, timeout_login)
            wait_nav = WebDriverWait(self.driver, timeout_navegacao)
            
            # --- A. LOGIN ---
            self.log_status(f"🔐 Acessando {url_sistema}...")
            self.driver.get(url_sistema)
            
            try:
                wait_login.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#User"))).send_keys(usuario)
                self.driver.find_element(By.CSS_SELECTOR, "#Password").send_keys(senha)
                self.driver.find_element(By.CSS_SELECTOR, "#LoginButton").click()
                wait_login.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#nav-Tickets")))
                self.base_index = self.driver.current_url.split("?")[0]
                self.log_status("✅ Login efetuado com sucesso!")
            except TimeoutException:
                self.log_status("❌ Falha no Login. Verifique as credenciais.")
                return False, None, None
            
            # --- B. NAVEGAÇÃO ---
            self.log_status("📋 Navegando para Novo Ticket...")
            wait_nav.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "#nav-Tickets > a > span"))).click()
            wait_nav.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "#nav-Tickets-Newemailticket > a"))).click()
            
            # --- C. PREENCHIMENTO DOS CAMPOS ---
            self.log_status("📋 Preenchendo campos dinâmicos do formulário...")
            self.selecionar_cliente(CLIENTE_BUSCA, CLIENTE_ESPERADO, wait_obj=wait)
            self.esperar_ajax()

            fila_empresa = FILA_POR_EMPRESA.get(dados["empresa"])
            if not fila_empresa:
                raise ItemNaoEncontrado(
                    f"Empresa '{dados['empresa']}' não tem fila mapeada em FILA_POR_EMPRESA."
                )
            self.selecionar_item("FILA", "#Dest", fila_empresa, wait_obj=wait)
            self.esperar_ajax()

            servico_pai = SERVICO_PAI_POR_EMPRESA.get(dados["empresa"])
            if not servico_pai:
                raise ItemNaoEncontrado(
                    f"Empresa '{dados['empresa']}' não tem serviço mapeado em SERVICO_PAI_POR_EMPRESA."
                )
            self.selecionar_item("SERVIÇO", "#ServiceID", servico_pai, wait_obj=wait)
            self.esperar_ajax()

            self.selecionar_item("TIPO", "#TypeID", TIPO_CHAMADO, wait_obj=wait)
            self.esperar_ajax()

            self.selecionar_item("SLA", "#SLAID", SLA_CHAMADO, wait_obj=wait)
            self.esperar_ajax()

            self.selecionar_item("CONTRATO", "#DynamicField_CustomerContract", CONTRATO_BUSCA, wait_obj=wait)
            self.esperar_ajax()
            
            # --- D. ASSUNTO E TEXTO ---
            self.log_status("📝 Preenchendo assunto e corpo...")
            campo_assunto = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#Subject")))
            campo_assunto.clear()
            campo_assunto.send_keys(dados['assunto'])
            
            div_bar = "=" * 50
            texto_final = (f"{div_bar}\n"
                           f"Cidade: {dados['cidade']}\n"
                           f"Regional: {dados['regiao']}\n"
                           f"Localização: {dados['localizacao']}\n"
                           f"Data da troca de Postes: {dados['data']}\n"
                           f"Quantidade de Postes: {dados['qtd_postes']}\n"
                           f"Horário: {dados['horario']}\n"
                           f"{div_bar}\n\n"
                           f"{dados['texto']}\n\n"
                           f"{div_bar}")
            
            try:
                iframe = self.driver.find_element(By.CSS_SELECTOR, "iframe.cke_wysiwyg_frame")
                self.driver.switch_to.frame(iframe)
                corpo = self.driver.find_element(By.CSS_SELECTOR, "body")
                corpo.click()
                self.driver.execute_script("arguments[0].innerText = arguments[1];", corpo, texto_final)
                
                if dados['arquivos']:
                    existentes = [a for a in dados['arquivos'] if os.path.exists(a)]
                    imagens = [a for a in existentes if eh_imagem(a)]
                    outros = [a for a in existentes if not eh_imagem(a)]

                    html_anexos = "<br/><br/>"
                    if imagens:
                        self.log_status(f"🖼️ Embutindo {len(imagens)} imagem(ns) no documento...")
                        html_anexos += "<div style='display: block; width: 100%;'>"
                        for idx, arq in enumerate(imagens):
                            mime_type, _ = mimetypes.guess_type(arq) or ("image/png", None)
                            with open(arq, "rb") as img_file:
                                b64_data = base64.b64encode(img_file.read()).decode('utf-8')
                            html_anexos += (
                                f'<img src="data:{mime_type};base64,{b64_data}" width="200" '
                                f'style="margin-right: 15px; margin-bottom: 15px; display: inline-block; vertical-align: top;"/>'
                            )
                            if (idx + 1) % 3 == 0:
                                html_anexos += "<br/>"
                        html_anexos += "</div><br/>"

                    if outros:
                        # PDF não pode virar <img> (ficaria uma figura quebrada).
                        # Ele segue como anexo do chamado; aqui só citamos o nome
                        # para quem lê o chamado saber que existe.
                        nomes = ", ".join(os.path.basename(a) for a in outros)
                        self.log_status(f"📄 {len(outros)} arquivo(s) não-imagem seguem só como anexo.")
                        html_anexos += f"<p>Arquivos anexados: {nomes}</p><br/>"

                    self.driver.execute_script(
                        "var div = document.createElement('div'); div.innerHTML = arguments[0]; "
                        "while (div.firstChild) { document.body.appendChild(div.firstChild); }", html_anexos
                    )
                self.driver.switch_to.default_content()
            except Exception as e:
                logger.warning(f"⚠️ Editor rich-text (iframe) não encontrado, usando campo de texto simples como fallback: {e}")
                self.driver.switch_to.default_content()
                campo_simples = self.driver.find_element(By.CSS_SELECTOR, "#RichText")
                campo_simples.clear()
                self.driver.execute_script("arguments[0].value = arguments[1];", campo_simples, texto_final)
            
            # --- E. UPLOAD DE ARQUIVOS ---
            if dados['arquivos']:
                self.log_status(f"📎 Anexando {len(dados['arquivos'])} arquivo(s)...")
                try:
                    input_file = self.driver.find_element(By.CSS_SELECTOR, "input[type='file']")
                    for arq in dados['arquivos']:
                        if os.path.exists(arq):
                            input_file.send_keys(arq)
                            time.sleep(0.8)
                except Exception as e:
                    logger.warning(f"⚠️ Erro no upload: {e}")

            # --- F. ENVIO E CAPTURA ---
            self.log_status("🚀 Enviando o chamado principal...")
            wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "#submitRichText"))).click()
            
            link_notificacao = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, ".MessageBox.Notice p a")))
            num_chamado = "".join(re.findall(r"\d+", link_notificacao.text))
            self.log_status(f"🎉 Chamado {num_chamado} criado com sucesso!")
            
            link_notificacao.click()
            self.esperar_ajax()

            # --- G. OPÇÃO DIVIDIR ---
            # Procurado pela ESTRUTURA do link, não pelo texto: "Dividir" vira
            # "Split" se o idioma do agente no OTRS mudar, e o robô quebrava no
            # meio (deixando o pai criado e órfão). O link de divisão é o único
            # que aponta para AgentTicketPhone carregando LinkTicketID.
            self.log_status("✂️ Escolhendo o artigo de origem da divisão...")

            # O link "Dividir" da página pertence ao artigo que está ABERTO, e o
            # OTRS abre o último por padrão. Em vez de clicar nele, descobrimos
            # qual artigo é o original e trocamos o ArticleID na própria URL do
            # link - clicar na linha da tabela não troca o artigo (testado).
            wait_nav.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#ArticleTableBody")))
            artigos = self.driver.execute_script(_JS_LISTAR_ARTIGOS) or []
            escolhido, motivo = escolher_artigo_para_dividir(artigos)

            if not escolhido:
                resumo = " | ".join(
                    f"#{a.get('numero')} anexos={a.get('anexos')} {str(a.get('assunto'))[:50]!r}"
                    for a in artigos
                )
                logger.error(
                    f"❌ Nenhum artigo utilizável para dividir no chamado {num_chamado}. "
                    f"{len(artigos)} artigo(s) encontrado(s): {resumo or '(nenhum)'}"
                )
                raise ItemNaoEncontrado(
                    f"Não identifiquei o artigo original do chamado {num_chamado} para dividir "
                    f"({len(artigos)} artigo(s) na lista). O chamado filho não foi criado para "
                    f"não sair sem a imagem da localização."
                )

            logger.info(
                f"Artigo escolhido para dividir no chamado {num_chamado}: #{escolhido['numero']} "
                f"(ArticleID={escolhido['article_id']}, anexos={escolhido['anexos']}, "
                f"motivo={motivo}) assunto={escolhido['assunto'][:70]!r}"
            )
            self.log_status(
                f"✂️ Dividindo a partir do artigo #{escolhido['numero']} "
                f"({escolhido['anexos']} anexo(s)) — {motivo}."
            )

            link_dividir = wait_nav.until(EC.presence_of_element_located(
                (By.CSS_SELECTOR, 'a[href*="Action=AgentTicketPhone"][href*="LinkTicketID="]')
            ))
            href_dividir = link_dividir.get_attribute("href") or ""
            url_dividir = re.sub(r"ArticleID=\d+", f"ArticleID={escolhido['article_id']}", href_dividir)
            if "ArticleID=" not in url_dividir:
                # URL sem ArticleID (versão diferente do OTRS): usa o link como está.
                logger.warning("⚠️ Link de dividir sem ArticleID; seguindo com o artigo aberto.")
                link_dividir.click()
            else:
                self.driver.get(urljoin(self.driver.current_url, url_dividir))
            self.esperar_ajax()

            # --- H. CONFIRMAR DIVISÃO (modal só existe no caminho do clique) ---
            # Indo pela URL, o OTRS já entrega o formulário do chamado filho
            # direto - o modal com #SplitSubmit só aparece quando a divisão é
            # feita clicando no link. Por isso a etapa é condicional: se o botão
            # estiver lá (caminho antigo/reserva), clicamos; se não, já estamos
            # no formulário e seguir em frente é o correto.
            if self.driver.find_elements(By.CSS_SELECTOR, "#SplitSubmit"):
                self.log_status("💥 Confirmando a divisão do chamado no modal...")
                self.driver.execute_script("document.querySelector('#SplitSubmit').click();")
                try:
                    WebDriverWait(self.driver, timeout_padrao).until(
                        EC.presence_of_element_located((By.CSS_SELECTOR, "#Dest"))
                    )
                except TimeoutException:
                    logger.warning("⚠️ Formulário do chamado filho demorou a aparecer; seguindo mesmo assim.")
            else:
                logger.info("Divisão feita pela URL do artigo escolhido; formulário do filho já aberto.")
                try:
                    WebDriverWait(self.driver, timeout_padrao).until(
                        EC.presence_of_element_located((By.CSS_SELECTOR, "#Dest"))
                    )
                except TimeoutException:
                    raise ItemNaoEncontrado(
                        "Após a divisão, o formulário do chamado filho não carregou (campo de fila ausente)."
                    )
            self.esperar_ajax()

            # --- I. FILA DO CHAMADO FILHO ---
            self.log_status("📋 Selecionando a Fila do Chamado Filho...")
            regional_atual = dados.get('regiao', '')
            fila_filho = FILA_ROT_POR_REGIONAL.get(regional_atual)
            if not fila_filho:
                raise ItemNaoEncontrado(
                    f"A regional '{regional_atual}' não tem fila ROT mapeada, então o chamado "
                    f"filho iria para a equipe errada. O chamado pai já foi criado. "
                    f"Mapeie essa regional em FILA_ROT_POR_REGIONAL. "
                    f"Regionais disponíveis: {sorted(FILA_ROT_POR_REGIONAL)}"
                )

            self.selecionar_item("FILA", "#Dest", fila_filho, wait_obj=wait)
            self.esperar_ajax()

            # --- J. CAMPOS CHAMADO FILHO ---
            self.log_status("📋 Preenchendo campos do Chamado Filho...")
            # suprimir_confirm: aqui o OTRS abre o confirm() de "sobrescrever o
            # texto". Respondemos "não" dentro do próprio JS (ver comentário em
            # _JS_SELECIONAR_OPTION), então nenhum alerta nativo chega a abrir.
            self.selecionar_item("SERVIÇO", "#ServiceID", SERVICO_FILHO,
                                 wait_obj=wait, suprimir_confirm=True)
            self.esperar_ajax()

            # Rede de segurança: se em alguma versão do OTRS o alerta ainda
            # escapar, tratamos aqui em vez de deixar quebrar a execução.
            try:
                WebDriverWait(self.driver, 3).until(EC.alert_is_present())
                self.driver.switch_to.alert.dismiss()
                self.esperar_ajax()
            except TimeoutException:
                pass

            self.selecionar_item("SLA", "#SLAID", SLA_CHAMADO, wait_obj=wait)
            self.esperar_ajax()

            # --- K. FINALIZAR E ENVIAR ---
            # O sleep(5) fixo daqui existia para "deixar o formulário assentar".
            # A condição real é o botão de envio estar clicável e não haver AJAX
            # pendente - com o sleep fixo, num dia lento 5s não bastava e num dia
            # normal eram 5s jogados fora em toda execução.
            self.log_status("⏳ Aguardando o formulário do filho ficar pronto...")
            self.esperar_ajax()
            btn_enviar_filho = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "#submitRichText")))
            self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", btn_enviar_filho)
            time.sleep(0.5)
            btn_enviar_filho.click()
            self.esperar_ajax()

            num_chamado_filho = None
            try:
                link_notificacao_filho = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, ".MessageBox.Notice p a")))
                num_chamado_filho = "".join(re.findall(r"\d+", link_notificacao_filho.text))
                self.log_status(f"🎉 Chamado filho {num_chamado_filho} criado com sucesso!")
            except Exception as e:
                logger.warning(f"⚠️ Não foi possível capturar o número do chamado filho: {e}")

            self.log_status("🎉 [SUCESSO] Processo concluído de ponta a ponta com sucesso!")
            return True, num_chamado, num_chamado_filho

        except Exception as e:
            logger.error(f"❌ Erro crítico: {str(e)}", exc_info=True)
            self.log_status(f"❌ Erro crítico na execução: {str(e)}")
            if num_chamado:
                # O pai chegou a ser criado antes da falha: devolvemos o número
                # para quem chamou registrar no histórico. Sem isso o chamado
                # fica existindo no OTRS sem ninguém saber.
                logger.warning(f"⚠️ Chamado pai {num_chamado} foi criado, mas o processo falhou depois.")
                self.log_status(f"⚠️ Atenção: o chamado pai {num_chamado} JÁ FOI CRIADO no OTRS.")
            return False, num_chamado, None
        finally:
            self._fazer_logout()
            if self.driver:
                try: self.driver.quit()
                except Exception: pass

def executar_agendamento(config, ag, status_cb=None):
    """Roda o robô para um agendamento já gravado. Devolve (sucesso, pai, filho).

    Deliberadamente SEM nenhum `st.*`: além do botão "criar agora", quem vai
    chamar isto é o executor em segundo plano (etapa 3), que roda numa thread
    sem contexto de sessão do Streamlit - qualquer chamada de UI aqui quebraria.
    Erros são capturados e viram status no banco, nunca exceção para quem chama.
    """
    def avisar(msg):
        logger.info(f"[agendamento #{ag['id']}] {msg}")
        if status_cb:
            try:
                status_cb(msg)
            except Exception:
                pass

    # Reivindica ANTES de qualquer coisa: é o que impede o executor e o botão
    # "criar agora" de abrirem o mesmo chamado duas vezes.
    if not reivindicar_agendamento(ag["id"]):
        avisar("⏭️ Já foi reivindicado por outra execução; ignorando.")
        return False, None, None

    dados = json.loads(ag["dados_json"])
    dados["arquivos"] = [c for c in json.loads(ag.get("arquivos_json") or "[]") if os.path.isfile(c)]

    faltando = len(json.loads(ag.get("arquivos_json") or "[]")) - len(dados["arquivos"])
    if faltando:
        # Não aborta: chamado sem foto ainda é melhor que chamado nenhum, mas
        # tem que ficar registrado - a equipe de campo depende da localização.
        avisar(f"⚠️ {faltando} anexo(s) do agendamento não estão mais em disco; seguindo sem eles.")

    # Revalida AGORA, não só na hora de agendar: entre o cadastro e a execução
    # a cidade pode ter sido removida do cidades.json pela aba Configurações, e
    # aí o chamado iria para a fila errada (ou falharia no meio do caminho).
    erros = validar_dados(dados)
    if erros:
        msg = "; ".join(erros)
        avisar(f"❌ Validação falhou na hora de executar: {msg}")
        _finalizar_agendamento(ag["id"], AG_ERRO, erro=f"Validação: {msg}")
        return False, None, None

    lock_obtido, dono = adquirir_lock_automacao(quem=f"agendamento #{ag['id']}")
    if not lock_obtido:
        # Não é erro: outra automação está rodando. Fica pendente e tenta
        # de novo no próximo ciclo - marcar como erro aqui perderia o chamado.
        quem_esta = (dono or {}).get("quem", "desconhecido")
        avisar(f"⏳ Outra automação em andamento ({quem_esta}); adiando este agendamento.")
        # Volta para pendente: a execução nem começou, e sem isso o agendamento
        # ficaria preso em "executando" até o próximo restart do processo.
        devolver_agendamento_para_pendente(ag["id"])
        return False, None, None

    try:
        robot = OTRSRobot(config, status_callback=avisar)
        sucesso, chamado_pai, chamado_filho = robot.executar(dados)

        if sucesso:
            salvar_chamado_historico(dados.get("assunto"), chamado_pai, chamado_filho)
            if ag.get("enviar_whats"):
                # Antes de apagar os anexos: é a única janela em que os
                # arquivos ainda existem em disco. Best-effort, como sempre.
                notificar_supervisor_whatsapp(
                    config, dados, chamado_filho, dados["arquivos"], status_cb=avisar,
                )
            _finalizar_agendamento(ag["id"], AG_EXECUTADO, chamado_pai, chamado_filho)
            _remover_anexos_agendamento(ag["id"])
            avisar(f"✅ Chamados criados — pai {chamado_pai}, filho {chamado_filho}.")
        elif chamado_pai:
            # Falhou DEPOIS de criar o pai: o chamado existe no OTRS e não pode
            # ficar invisível (mesma regra do fluxo manual, v1.8.0).
            salvar_chamado_historico(dados.get("assunto"), chamado_pai, None)
            _finalizar_agendamento(ag["id"], AG_ERRO, chamado_pai, None,
                                   erro="Falhou após criar o chamado pai (sem filho)")
            avisar(f"❌ Falhou após criar o pai {chamado_pai}; registrado no histórico sem filho.")
        else:
            _finalizar_agendamento(ag["id"], AG_ERRO, erro="A automação falhou (ver log)")
            avisar("❌ A automação falhou.")
        return sucesso, chamado_pai, chamado_filho
    except Exception as e:
        logger.exception(f"[agendamento #{ag['id']}] erro inesperado")
        _finalizar_agendamento(ag["id"], AG_ERRO, erro=f"{type(e).__name__}: {e}")
        return False, None, None
    finally:
        liberar_lock_automacao()

# --- EXECUTOR EM SEGUNDO PLANO ---
# Thread daemon dentro do próprio processo do Streamlit. Escolhida em vez de
# cron/systemd porque importar este arquivo de fora dispara a UI inteira
# (st.set_page_config, construção das abas) já no import: um agendador externo
# exigiria antes quebrar o monólito em módulos, refatoração grande e arriscada.
# O processo do Streamlit fica de pé continuamente (é o comando principal do
# container), então a thread vive junto.
#
# O preço é depender do container estar rodando: se ele cair, nada dispara até
# subir de novo - por isso a recuperação de vencidos no arranque. Vale conferir
# que a política de restart do container é `unless-stopped`.
EXECUTOR_INTERVALO_S = 60
EXECUTOR_NOME_THREAD = "executor-agendamentos"

def _ciclo_executor(config):
    """Um passo: manda para revisão o que expirou e executa o que está na hora."""
    executar, revisar = agendamentos_a_executar()

    for ag in revisar:
        marcar_para_revisao(
            ag["id"],
            f"Venceu em {ag['executar_em']} e a obra ({ag.get('data_obra')}) já passou.",
        )

    for ag in executar:
        previsto = datetime.fromisoformat(ag["executar_em"])
        inicio = agora_br()
        atraso_min = int((inicio - previsto).total_seconds() // 60)
        sucesso, pai, filho = executar_agendamento(config, ag)
        # Log de auditoria numa linha só: previsto, real, atraso e desfecho.
        # É por aqui que se investiga um agendamento que não saiu como esperado.
        atual = obter_agendamento(ag["id"]) or {}
        resultado = "OK" if sucesso else f"FALHOU ({atual.get('ultimo_erro') or 'adiado'})"
        logger.info(
            f"[executor] agendamento #{ag['id']} | previsto {previsto.strftime('%d/%m/%Y %H:%M')} "
            f"| real {inicio.strftime('%d/%m/%Y %H:%M')} | atraso {atraso_min}min "
            f"| resultado {resultado} | pai {pai or '-'} | filho {filho or '-'}"
        )
    return len(executar), len(revisar)

def _loop_executor(config):
    logger.info(f"Executor de agendamentos iniciado (ciclo de {EXECUTOR_INTERVALO_S}s).")
    while True:
        try:
            _ciclo_executor(config)
        except Exception:
            # Nunca deixar a thread morrer: se ela cair, os agendamentos param
            # de disparar silenciosamente, que é o pior desfecho possível.
            logger.exception("[executor] erro no ciclo; seguindo para o próximo.")
        time.sleep(EXECUTOR_INTERVALO_S)

@st.cache_resource(show_spinner=False)
def iniciar_executor_agendamentos(_config):
    """Sobe a thread do executor uma única vez por processo.

    `cache_resource` é o que garante o "uma vez": o Streamlit reexecuta este
    arquivo inteiro a cada interação, então uma flag de módulo seria zerada a
    cada rerun. O parâmetro vai com underscore porque o ConfigManager não é
    hasheável e o Streamlit não deve tentar usá-lo como chave de cache.

    A checagem por nome é rede de segurança: limpar o cache pelo menu do
    Streamlit reexecutaria esta função, e duas threads dobrariam as execuções.
    """
    if any(t.name == EXECUTOR_NOME_THREAD and t.is_alive() for t in threading.enumerate()):
        logger.info("Executor de agendamentos já estava rodando; não subi outro.")
        return None

    destravar_execucoes_interrompidas()

    t = threading.Thread(
        target=_loop_executor, args=(_config,), name=EXECUTOR_NOME_THREAD, daemon=True
    )
    t.start()
    return t

# ==============================================================================
# 3. INTERFACE WEB INTERATIVA (STREAMLIT NATIVO)
# ==============================================================================
st.set_page_config(page_title="Automação OTRS - Postes", page_icon="🔧", layout="centered")

# Inicia o gerenciador de configurações
if "config_mgr" not in st.session_state:
    st.session_state.config_mgr = ConfigManager()

config_mgr = st.session_state.config_mgr

# Reset do formulário após uma automação concluída com sucesso.
# Importante: só remover a chave do session_state NÃO é suficiente - o
# Streamlit/React não força a reaplicação do valor padrão num widget que o
# usuário já editou, porque o id do elemento no frontend continua o mesmo.
# A forma que funciona de verdade é versionar a `key` de cada widget
# (form_versao_N): ao incrementar a versão, cada widget vira um elemento
# novo aos olhos do frontend, e aí sim volta limpo para o valor padrão.
_form_versao = st.session_state.get("_form_versao", 0)
if st.session_state.get("_resetar_formulario"):
    st.session_state["_form_versao"] = _form_versao + 1
    _form_versao += 1
    st.session_state.pop("_empresa_anterior", None)
    st.session_state["_resetar_formulario"] = False

if st.session_state.get("_ultimo_sucesso_msg"):
    st.toast(st.session_state.pop("_ultimo_sucesso_msg"), icon="🎉")

st.title("🔧 SOLICITAÇÃO DE POSTES")
st.caption("Automação OTRS — Postes v1.18.0")

# Rede de segurança para anexos de agendamentos encerrados cuja limpeza falhou.
# Não pode entrar no bloco de inicialização lá do topo (o `if not
# root_logger.handlers`), porque naquele ponto estas funções ainda não existem.
# `cache_resource` garante 1x por processo, e não a cada rerun do Streamlit.
@st.cache_resource(show_spinner=False)
def _limpeza_inicial_agendamentos():
    removidos = limpar_anexos_agendamentos_orfaos()
    if removidos:
        logger.info(f"🧹 {removidos} anexo(s) órfão(s) de agendamento removido(s).")
    return removidos

_limpeza_inicial_agendamentos()

# Sobe o executor em segundo plano. Precisa vir depois do config_mgr existir e,
# como é `cache_resource`, roda uma vez por processo mesmo com os reruns.
#
# A variável de escape existe porque este arquivo é um monólito: qualquer
# `import app` (suíte de testes, script pontual) executa o corpo do módulo e
# subiria um executor apontando para o banco real - que abriria chamado de
# verdade. Deixa de ser necessária quando o executor virar processo próprio,
# em vez de nascer de um import.
if os.getenv("OTRS_BOT_SEM_EXECUTOR", "").strip().lower() not in ("1", "true", "sim"):
    iniciar_executor_agendamentos(config_mgr)
else:
    logger.info("OTRS_BOT_SEM_EXECUTOR ativo: executor de agendamentos não foi iniciado.")

_qtd_agendados = len(listar_agendamentos(somente_abertos=True))
tab_solicitacao, tab_agendados, tab_historico, tab_config, tab_changelog = st.tabs(
    ["📝 Formulário de Solicitação",
     f"🗓️ Agendados ({_qtd_agendados})" if _qtd_agendados else "🗓️ Agendados",
     "📜 Histórico", "⚙️ Configurações", "🗒️ Changelog"]
)

with tab_solicitacao:
    # Card Empresa
    st.markdown("### 🏢 Empresa alvo")
    empresa_sel = st.selectbox("Selecione a Empresa:", ["OnNet", "Sempre"], key=f"empresa_sel_{_form_versao}")

    st.markdown("---")
    st.markdown("### 📅 Data e Localização")

    col1, col2 = st.columns(2)
    with col1:
        data_input = st.date_input("Data da troca de Postes:", agora_br(), format="DD/MM/YYYY", key=f"data_input_{_form_versao}")
        data_sel = data_input.strftime("%d/%m/%Y")
    with col2:
        # `key` versionada é essencial aqui: sem ela, como o valor padrão (hora
        # atual) muda a cada rerun do Streamlit, o widget é tratado como "novo"
        # a cada interação em qualquer outro campo do formulário e o texto
        # digitado pelo usuário era descartado, revertendo para a hora do
        # rerun mais recente (era isso que aparecia errado no chamado do OTRS).
        horario_sel = st.text_input("Horário:", agora_br().strftime("%H:%M"), key=f"horario_input_{_form_versao}")

    col3, col4 = st.columns([1, 2])
    with col3:
        qtd_nao_informada = st.checkbox("Qtd. Não Informada", value=False, key=f"qtd_nao_informada_{_form_versao}")
    with col4:
        if qtd_nao_informada:
            st.text_input("Quantidade de Postes:", value="Não informada", disabled=True)
            qtd_postes_sel = "Não informada"
        else:
            qtd_postes_sel = str(st.number_input("Quantidade de Postes:", min_value=1, step=1, value=1, key=f"qtd_postes_input_{_form_versao}"))

    # Autocomplete Nativo Inteligente com Selectbox pesquisável.
    # Como "cidade_sel" agora tem `key` fixa dentro de cada versão do form
    # (necessário para o reset pós-sucesso), é preciso limpá-la manualmente
    # sempre que a empresa mudar - senão a cidade selecionada para a empresa
    # anterior pode não existir na lista da nova empresa, e o Streamlit
    # lançaria um erro (valor fora das opções).
    if st.session_state.get("_empresa_anterior") != empresa_sel:
        st.session_state.pop(f"cidade_sel_{_form_versao}", None)
        st.session_state["_empresa_anterior"] = empresa_sel

    lista_cidades = obter_cidades_empresa(empresa_sel)
    cidade_sel = st.selectbox("Selecione a Cidade:", lista_cidades, key=f"cidade_sel_{_form_versao}")

    # Busca a região em tempo real baseado no dicionário original
    regiao_sel = obter_regiao_cidade(empresa_sel, cidade_sel)
    st.text_input("Região identificada pelo sistema:", value=regiao_sel, disabled=True)

    st.markdown("---")
    st.markdown("### 📱 Detalhes do Chamado")

    # --- QUANDO CRIAR: agora (comportamento de sempre) ou agendado ---
    # A notificação da troca costuma chegar com dias de antecedência, mas o
    # chamado só faz sentido perto da obra. Agendar evita abrir cedo demais.
    modo_criacao = st.radio(
        "Quando criar o chamado:",
        [MODO_CRIAR_AGORA, MODO_AGENDAR],
        horizontal=True,
        key=f"modo_criacao_{_form_versao}",
    )
    agendar = modo_criacao == MODO_AGENDAR
    agendamento_dt, agendamento_valido = None, False

    if agendar:
        data_obra = data_input
        sug_data, sug_hora, horario_lido = sugerir_agendamento(data_obra, horario_sel)

        # A `key` carrega uma assinatura da ORIGEM da sugestão (data da obra +
        # campo Horário). Enquanto essas duas não mudam, a key é estável e o
        # que o usuário digitar aqui permanece. Se ele voltar e alterar a data
        # da obra ou o horário, a key muda, o widget nasce de novo e a sugestão
        # é recalculada - que é o esperado, já que ela deriva desses campos.
        # (Mesmo mecanismo de key versionada usado no reset do formulário.)
        _assin = hashlib.md5(f"{data_sel}|{horario_sel}".encode()).hexdigest()[:8]

        col_ag1, col_ag2 = st.columns(2)
        with col_ag1:
            data_ag = st.date_input(
                "Data do agendamento:", sug_data, format="DD/MM/YYYY",
                key=f"agendar_data_{_form_versao}_{_assin}",
            )
        with col_ag2:
            # step de 1 minuto: o padrão do Streamlit é 15 min e impediria
            # gravar horários como 12:29, que aparecem nas notificações.
            hora_ag = st.time_input(
                "Hora do agendamento:", sug_hora, step=timedelta(minutes=1),
                key=f"agendar_hora_{_form_versao}_{_assin}",
            )

        if horario_lido:
            st.caption(f"⏰ Hora sugerida a partir do campo **Horário** (“{horario_sel}” → {horario_lido}).")
        else:
            st.caption(
                f"⏰ Não foi possível ler um horário em “{horario_sel}” — "
                f"sugerindo o padrão **{HORARIO_AGENDAMENTO_PADRAO}**. Ajuste se precisar."
            )

        agendamento_dt = datetime.combine(data_ag, hora_ag).replace(tzinfo=FUSO_BRASIL)
        distancia = descrever_distancia_da_obra(data_ag, data_obra)

        if agendamento_dt <= agora_br():
            st.error(
                f"⛔ O agendamento está no passado ({agendamento_dt.strftime('%d/%m/%Y às %H:%M')}). "
                f"Escolha uma data e hora futuras — agora são {agora_br().strftime('%d/%m/%Y %H:%M')}."
            )
        else:
            agendamento_valido = True
            if data_ag > data_obra:
                st.warning(
                    f"⚠️ O agendamento ({data_ag.strftime('%d/%m/%Y')}) cai **depois** da troca de "
                    f"postes ({data_obra.strftime('%d/%m/%Y')}). Dá para continuar, mas o chamado "
                    f"nasceria com a obra já realizada."
                )
            st.info(
                f"📅 Chamado será criado em **{agendamento_dt.strftime('%d/%m/%Y')} às "
                f"{agendamento_dt.strftime('%H:%M')}** ({distancia} da troca de postes em "
                f"{data_obra.strftime('%d/%m/%Y')})."
            )

    origem_sel = st.radio("Origem da Solicitação:", ["💬 Grupo WhatsApp", "📧 E-mail"], horizontal=True, key=f"origem_sel_{_form_versao}")

    # Atualiza o padrão do assunto dinamicamente igual ao comportamento antigo.
    # Sem `key` aqui de propósito: como o valor padrão é recalculado a partir de
    # data_sel/cidade_sel/origem_sel (que já são "estáveis" entre reruns não
    # relacionados), o Streamlit só troca o texto quando esses campos realmente
    # mudam - e como no reset pós-sucesso eles voltam ao padrão, o assunto
    # acompanha automaticamente, sem precisar de uma chave própria para limpar.
    assunto_padrao = f"Troca de postes {data_sel} - {cidade_sel}" if "WhatsApp" in origem_sel else ""
    assunto_sel = st.text_input("Assunto do Ticket:", value=assunto_padrao)

    texto_sel = st.text_area("Detalhes adicionais da solicitação:", placeholder="Digite aqui os detalhes adicionais...", key=f"texto_input_{_form_versao}")
    local_sel = st.text_input("Link ou Geolocalização:", key=f"local_input_{_form_versao}")

    # Tratamento de Anexos Nativo do Streamlit - mesma versão do form: ao
    # resetar, vira um uploader novo e a lista de arquivos anexados some.
    arquivos_carregados = st.file_uploader(
        "📎 Adicione arquivos (Imagens ou PDFs):", accept_multiple_files=True,
        type=["png", "jpg", "jpeg", "pdf"],
        key=f"uploader_{_form_versao}"
    )
    st.caption(
        "Imagens aparecem no corpo do chamado; PDFs vão como anexo. "
        "A notificação por WhatsApp envia um anexo: a imagem, ou o PDF se não houver imagem."
    )

    caminhos_temporarios = []
    if arquivos_carregados:
        temp_dir = os.path.join(BASE_DIR, "temp_uploads")
        os.makedirs(temp_dir, exist_ok=True)
        for arq in arquivos_carregados:
            # Gera um nome de arquivo seguro (evita usar o nome original direto no
            # disco, que poderia conter caracteres estranhos ou path traversal).
            extensao = os.path.splitext(arq.name)[1].lower()
            nome_seguro = f"{uuid.uuid4().hex}{extensao}"
            p_completo = os.path.join(temp_dir, nome_seguro)
            with open(p_completo, "wb") as f:
                f.write(arq.getbuffer())
            caminhos_temporarios.append(p_completo)

    st.markdown("**Informar Supervisor Regional (Experimental):**")
    enviar_whats = st.checkbox(
        "Enviar chamado via Whatsapp",
        value=False,
        key=f"enviar_whats_{_form_versao}",
    )
    st.caption("⚠️ OBS: Somente funcionando em testes na OnNet")

    st.markdown("<br/>", unsafe_allow_html=True)
    
    # Caixa dinâmica de log em tempo real
    status_container = st.empty()
    
    if st.button("🗓️ AGENDAR CHAMADO" if agendar else "▶ INICIAR AUTOMAÇÃO",
                 type="primary", width="stretch"):
        dados_input = {
            "empresa": empresa_sel, "assunto": assunto_sel, "texto": texto_sel,
            "localizacao": local_sel, "cidade": cidade_sel, "regiao": regiao_sel,
            "data": data_sel, "qtd_postes": qtd_postes_sel, "horario": horario_sel,
            "arquivos": caminhos_temporarios
        }

        erros_validacao = validar_dados(dados_input)
        lock_obtido, dono_atual, sucesso = False, None, False
        if erros_validacao:
            st.error(f"Por favor, corrija os erros de validação antes de prosseguir:\n\n" + "\n".join([f"- {e}" for e in erros_validacao]))
        elif agendar:
            if not agendamento_valido:
                st.error("⛔ Corrija a data/hora do agendamento antes de continuar.")
            else:
                novo_id = criar_agendamento(
                    agendamento_dt, dados_input, caminhos_temporarios,
                    enviar_whats, dados_input["data"],
                )
                st.session_state["_resetar_formulario"] = True
                st.session_state["_ultimo_sucesso_msg"] = (
                    f"Agendamento #{novo_id} salvo para "
                    f"{agendamento_dt.strftime('%d/%m/%Y às %H:%M')}"
                )
                st.rerun()
        else:
            # Só uma automação por vez: cada execução sobe um Chrome inteiro e
            # usa a mesma sessão do OTRS. Dois operadores clicando junto
            # derrubariam o servidor ou embaralhariam os chamados.
            lock_obtido, dono_atual = adquirir_lock_automacao()

        if not erros_validacao and not agendar and not lock_obtido:
            desde = ""
            try:
                desde = datetime.fromisoformat(dono_atual["inicio"]).strftime("%H:%M:%S")
            except Exception:
                pass
            sucesso = False
            st.warning(
                f"⏳ **Já existe uma automação em andamento**"
                + (f" (iniciada às {desde})" if desde else "")
                + ".\n\nEspere ela terminar antes de iniciar outra — o robô abre um navegador "
                  "por execução e duas ao mesmo tempo atrapalham uma à outra."
            )
        elif not erros_validacao and not agendar:
            try:
                with st.spinner("Executando robô OTRS... Acompanhe o log abaixo:"):
                    # Passa a caixinha de log diretamente como callback
                    def render_status(mensagem):
                        status_container.code(f"🤖 [STATUS BOT]: {mensagem}")

                    robot = OTRSRobot(config_mgr, status_callback=render_status)
                    sucesso, chamado_pai, chamado_filho = robot.executar(dados_input)

                    if sucesso:
                        salvar_chamado_historico(dados_input["assunto"], chamado_pai, chamado_filho)
                        if enviar_whats:
                            # Precisa rodar ANTES da limpeza dos temporários (abaixo) -
                            # é a única janela em que os arquivos anexados ainda existem
                            # em disco. Best-effort: falha aqui não muda o "sucesso".
                            notificar_supervisor_whatsapp(
                                config_mgr, dados_input, chamado_filho, caminhos_temporarios,
                                status_cb=render_status,
                            )
                        st.success("🎉 Processo concluído com êxito! Os chamados foram abertos e divididos corretamentes no OTRS.")
                    elif chamado_pai:
                        # Falhou DEPOIS de criar o pai. O chamado existe no OTRS, então
                        # registramos assim mesmo (sem filho) - senão vira um chamado
                        # órfão, aberto de verdade e invisível para o histórico.
                        salvar_chamado_historico(dados_input["assunto"], chamado_pai, None)
                        st.error(
                            f"❌ A automação falhou **depois** de criar o chamado pai.\n\n"
                            f"⚠️ O chamado **{chamado_pai}** JÁ EXISTE no OTRS e ficou **sem o chamado filho** — "
                            f"registrei no Histórico para não se perder. Conclua ou cancele ele manualmente."
                        )
                    else:
                        st.error("❌ A automação falhou. Verifique os logs gerados na tela para identificar o ponto crítico.")

                # Limpa arquivos temporários após o processamento
                for cp in caminhos_temporarios:
                    if os.path.exists(cp):
                        os.remove(cp)
            finally:
                # `finally` para a trava sair mesmo se algo estourar aqui - senão
                # o app ficaria bloqueado até o timeout de 15 min.
                liberar_lock_automacao()

            if sucesso:
                # Prepara o reset do formulário para a próxima solicitação e
                # reexecuta o script - o toast com o resumo aparece após o rerun.
                st.session_state["_resetar_formulario"] = True
                st.session_state["_ultimo_sucesso_msg"] = (
                    f"Chamados criados! Pai: {chamado_pai or '?'} / Filho: {chamado_filho or '?'}"
                )
                st.rerun()

with tab_agendados:
    st.markdown("### 🗓️ Chamados Agendados")

    _ROTULO_STATUS = {
        AG_PENDENTE: "⏳ Pendente", AG_EXECUTANDO: "🤖 Executando agora",
        AG_EXECUTADO: "✅ Executado", AG_ERRO: "❌ Erro",
        AG_CANCELADO: "🚫 Cancelado", AG_REVISAO: "⚠️ Pendente de revisão",
    }

    def _fmt_dt(iso):
        try:
            return datetime.fromisoformat(iso).strftime("%d/%m/%Y %H:%M")
        except (ValueError, TypeError):
            return iso or "—"

    abertos = listar_agendamentos(somente_abertos=True)

    if not abertos:
        st.info(
            "Nenhum chamado agendado no momento. Para criar um, use o **Formulário de "
            "Solicitação** e escolha *🗓️ Agendar chamado* em “Quando criar o chamado”."
        )
    else:
        st.caption(f"{len(abertos)} agendamento(s) aguardando execução.")

    for ag in abertos:
        dados = json.loads(ag["dados_json"])
        anexos = json.loads(ag.get("arquivos_json") or "[]")
        quando = datetime.fromisoformat(ag["executar_em"])
        atrasado = quando < agora_br()

        titulo = (
            f"{'🔴' if atrasado else '⏳'} #{ag['id']} — {_fmt_dt(ag['executar_em'])} — "
            f"{dados.get('cidade', '?')} ({dados.get('empresa', '?')}) — obra em {ag.get('data_obra', '?')}"
        )
        with st.expander(titulo, expanded=atrasado):
            if atrasado:
                st.warning(
                    f"⚠️ Este agendamento já venceu (era para "
                    f"{_fmt_dt(ag['executar_em'])}) e ainda não foi executado."
                )
            if ag["status"] == AG_REVISAO:
                st.error(
                    "⚠️ **Pendente de revisão**: venceu depois da data da obra, então não foi "
                    "criado automaticamente. Abrir chamado de obra já realizada só polui a fila "
                    "da equipe — confira se ainda faz sentido antes de forçar a criação."
                )

            col_a, col_b = st.columns(2)
            with col_a:
                st.markdown(
                    f"**Assunto:** {dados.get('assunto', '—')}  \n"
                    f"**Região:** {dados.get('regiao', '—')}  \n"
                    f"**Postes:** {dados.get('qtd_postes', '—')}  \n"
                    f"**Horário na notificação:** {dados.get('horario', '—')}"
                )
            with col_b:
                presentes = sum(1 for c in anexos if os.path.isfile(c))
                aviso_anexo = "" if presentes == len(anexos) else f" ⚠️ {len(anexos) - presentes} sumiu(ram)"
                st.markdown(
                    f"**Status:** {_ROTULO_STATUS.get(ag['status'], ag['status'])}  \n"
                    f"**Anexos:** {presentes}/{len(anexos)}{aviso_anexo}  \n"
                    f"**WhatsApp:** {'sim' if ag.get('enviar_whats') else 'não'}  \n"
                    f"**Criado em:** {_fmt_dt(ag['criado_em'])}"
                )
            if dados.get("localizacao"):
                st.markdown(f"**Localização:** {dados['localizacao']}")

            st.markdown("---")
            col_d, col_h, col_btn = st.columns([2, 2, 3])
            with col_d:
                nova_data = st.date_input(
                    "Nova data:", quando.date(), format="DD/MM/YYYY", key=f"ag_data_{ag['id']}"
                )
            with col_h:
                nova_hora = st.time_input(
                    "Nova hora:", quando.time(), step=timedelta(minutes=1), key=f"ag_hora_{ag['id']}"
                )
            with col_btn:
                st.markdown("<br/>", unsafe_allow_html=True)
                b1, b2, b3 = st.columns(3)
                if b1.button("💾 Salvar", key=f"ag_salvar_{ag['id']}", width="stretch"):
                    novo_dt = datetime.combine(nova_data, nova_hora).replace(tzinfo=FUSO_BRASIL)
                    if novo_dt <= agora_br():
                        st.error("⛔ A nova data/hora precisa ser no futuro.")
                    elif atualizar_datahora_agendamento(ag["id"], novo_dt):
                        st.session_state["_ultimo_sucesso_msg"] = (
                            f"Agendamento #{ag['id']} remarcado para {novo_dt.strftime('%d/%m/%Y às %H:%M')}"
                        )
                        st.rerun()
                    else:
                        st.error("Não foi possível remarcar (o agendamento já foi encerrado).")
                if b2.button("🚫 Cancelar", key=f"ag_cancelar_{ag['id']}", width="stretch"):
                    if cancelar_agendamento(ag["id"]):
                        st.session_state["_ultimo_sucesso_msg"] = f"Agendamento #{ag['id']} cancelado"
                        st.rerun()
                    else:
                        st.error("Não foi possível cancelar (o agendamento já foi encerrado).")
                if b3.button("▶ Criar agora", key=f"ag_agora_{ag['id']}", type="primary", width="stretch"):
                    caixa = st.empty()
                    with st.spinner(f"Executando o agendamento #{ag['id']}..."):
                        ok, pai, filho = executar_agendamento(
                            config_mgr, ag,
                            status_cb=lambda m: caixa.code(f"🤖 [STATUS BOT]: {m}"),
                        )
                    if ok:
                        st.session_state["_ultimo_sucesso_msg"] = (
                            f"Agendamento #{ag['id']} executado! Pai: {pai or '?'} / Filho: {filho or '?'}"
                        )
                        st.rerun()
                    else:
                        st.error(
                            "❌ Não foi criado. Veja o log acima — se outra automação estava "
                            "em andamento, o agendamento continua pendente e pode ser tentado de novo."
                        )

    # --- encerrados ---
    encerrados = [a for a in listar_agendamentos() if a["status"] not in AG_STATUS_ABERTOS]
    if encerrados:
        with st.expander(f"📁 Agendamentos encerrados ({len(encerrados)})"):
            st.dataframe(
                [{
                    "#": a["id"],
                    "Previsto para": _fmt_dt(a["executar_em"]),
                    "Executado em": _fmt_dt(a["executado_em"]) if a["executado_em"] else "—",
                    "Cidade": json.loads(a["dados_json"]).get("cidade", "—"),
                    "Status": _ROTULO_STATUS.get(a["status"], a["status"]),
                    "Pai": a["chamado_pai"] or "—",
                    "Filho": a["chamado_filho"] or "—",
                    "Erro": (a["ultimo_erro"] or "")[:80],
                } for a in reversed(encerrados)],
                width="stretch", hide_index=True,
            )

with tab_historico:
    st.markdown("### 📜 Histórico de Chamados Abertos")
    registros = listar_chamados_historico()

    if not registros:
        st.info("Nenhum chamado registrado ainda. Ele aparece aqui automaticamente após uma automação concluída com sucesso.")
    else:
        _SELO_STATUS = {"Aberto": "🟢 Aberto", "Fechado": "🔴 Fechado"}

        def _selo(status):
            return _SELO_STATUS.get(status, "⚪ —")

        def _situacao_linha(reg):
            """Resume a solicitação (que tem 2 chamados) numa única situação.

            Só considera os chamados que existem: se o filho não foi capturado,
            a linha é julgada apenas pelo pai.
            """
            existentes = [
                reg.get(campo_status)
                for campo_num, campo_status in (("chamado_pai", "status_pai"), ("chamado_filho", "status_filho"))
                if (reg.get(campo_num) or "").strip()
            ]
            if any(s is None for s in existentes) or not existentes:
                return "nao_verificado"
            if "Aberto" in existentes:
                return "aberto"
            return "fechado" if all(s == "Fechado" for s in existentes) else "nao_verificado"

        # Contadores globais (por chamado, não por linha) - não mudam com o filtro,
        # para continuarem servindo de visão geral do total.
        abertos = sum(1 for r in registros for k in ("status_pai", "status_filho") if r.get(k) == "Aberto")
        fechados = sum(1 for r in registros for k in ("status_pai", "status_filho") if r.get(k) == "Fechado")

        col_m1, col_m2, col_m3 = st.columns(3)
        col_m1.metric("🟢 Abertos", abertos)
        col_m2.metric("🔴 Fechados", fechados)
        col_m3.metric("📋 Solicitações", len(registros))

        # --- Filtros de visualização ---
        _OPCOES_FILTRO = {
            "Todos": None,
            "🟢 Com chamado aberto": "aberto",
            "🔴 Totalmente fechados": "fechado",
            "⚪ Não verificados": "nao_verificado",
        }
        col_f1, col_f2 = st.columns([1, 1])
        with col_f1:
            filtro_rotulo = st.selectbox("Mostrar:", list(_OPCOES_FILTRO.keys()), key="filtro_status_hist")
        with col_f2:
            busca = st.text_input(
                "Buscar:", key="busca_hist", placeholder="assunto ou número do chamado",
            ).strip().lower()

        mostrar_estado_detalhado = st.checkbox(
            "Mostrar estado detalhado do OTRS",
            value=False,
            key="detalhe_estado_hist",
            help="Exibe o texto original do estado (ex. 'fechado com êxito' x 'fechado sem êxito'), "
                 "que a coluna de status resume como apenas Aberto/Fechado.",
        )

        filtro_alvo = _OPCOES_FILTRO[filtro_rotulo]
        registros_filtrados = []
        for reg in registros:
            if filtro_alvo and _situacao_linha(reg) != filtro_alvo:
                continue
            if busca:
                alvo_busca = " ".join(str(reg.get(c) or "") for c in ("assunto", "chamado_pai", "chamado_filho")).lower()
                if busca not in alvo_busca:
                    continue
            registros_filtrados.append(reg)

        # Link para abrir o chamado direto no OTRS. Se o template não estiver
        # configurado no .env, as colunas caem para texto simples (sem link).
        _url_template = config_mgr.get("OTRS_URL_CHAMADO", "") or ""
        _tem_link = "{numero}" in _url_template

        def _celula_chamado(numero):
            numero = (numero or "").strip()
            if not numero:
                return None
            return _url_template.format(numero=numero) if _tem_link else numero

        linhas = []
        for reg in registros_filtrados:
            linha = {
                "Data de Criação": reg.get("data_criacao"),
                "Assunto": reg.get("assunto"),
                "Chamado Pai": _celula_chamado(reg.get("chamado_pai")),
                "Status Pai": _selo(reg.get("status_pai")),
                "Chamado Filho": _celula_chamado(reg.get("chamado_filho")),
                "Status Filho": _selo(reg.get("status_filho")),
            }
            if mostrar_estado_detalhado:
                linha["Estado Pai (OTRS)"] = reg.get("estado_pai") or "—"
                linha["Estado Filho (OTRS)"] = reg.get("estado_filho") or "—"
            linhas.append(linha)

        config_colunas = {}
        if _tem_link:
            # display_text extrai o número do fim da URL, para a célula mostrar
            # "2026...1234" em vez do link inteiro.
            for coluna in ("Chamado Pai", "Chamado Filho"):
                config_colunas[coluna] = st.column_config.LinkColumn(coluna, display_text=r"(\d+)$")

        # A "última verificação" é a mais recente entre todos os registros -
        # pegar simplesmente a primeira não vazia daria uma data desatualizada
        # quando um registro novo ainda não foi verificado.
        def _parse_carimbo(texto):
            try:
                return datetime.strptime(texto, "%d/%m/%Y %H:%M:%S")
            except (TypeError, ValueError):
                return None

        carimbos = [c for c in (_parse_carimbo(r.get("status_verificado_em")) for r in registros) if c]
        ultima_verificacao = max(carimbos).strftime("%d/%m/%Y %H:%M:%S") if carimbos else None
        col_b1, col_b2 = st.columns([2, 3])
        with col_b1:
            reverificar_tudo = st.checkbox(
                "Reverificar também os fechados",
                value=False,
                help="Por padrão os chamados já fechados são pulados, para a consulta ser mais rápida.",
            )
        with col_b2:
            st.caption(
                f"Última verificação: {ultima_verificacao}" if ultima_verificacao
                else "Status ainda não verificado no OTRS — clique no botão abaixo."
            )

        status_hist_container = st.empty()

        if st.button("🔄 Atualizar status no OTRS", width="stretch"):
            numeros = numeros_para_verificar(somente_pendentes=not reverificar_tudo)
            if not numeros:
                st.info("Nada a verificar: todos os chamados registrados já constam como fechados.")
            else:
                with st.spinner(f"Consultando {len(numeros)} chamado(s) no OTRS..."):
                    def _render_status_hist(msg):
                        status_hist_container.code(f"🤖 [STATUS BOT]: {msg}")

                    robo_status = OTRSRobot(config_mgr, status_callback=_render_status_hist)
                    estados = robo_status.consultar_status_chamados(numeros)

                if estados:
                    atualizar_status_no_historico(estados)
                    st.session_state["_msg_status_hist"] = f"Status atualizado para {len(estados)} chamado(s)."
                    st.rerun()
                else:
                    st.error(
                        "Não foi possível ler o status de nenhum chamado. "
                        "Verifique as credenciais do OTRS na aba de parâmetros e os logs."
                    )

        if st.session_state.get("_msg_status_hist"):
            st.success(st.session_state.pop("_msg_status_hist"))

        if not linhas:
            st.info("Nenhuma solicitação corresponde ao filtro/busca atual.")
        else:
            if len(linhas) != len(registros):
                st.caption(f"Exibindo {len(linhas)} de {len(registros)} solicitações.")
            st.dataframe(
                linhas,
                column_config=config_colunas or None,
                hide_index=True,
                width="stretch",
            )

with tab_config:
    st.markdown("### 🔒 Acesso Restrito")

    # Aceita hash (preferido) ou o texto puro legado - ver senha_painel_confere().
    ha_senha_configurada = bool(
        (config_mgr.get("SENHA_PAINEL_ADMIN_HASH") or "").strip()
        or config_mgr.get("SENHA_PAINEL_ADMIN")
    )

    if not ha_senha_configurada:
        st.warning(
            "⚠️ Nenhuma senha de administrador foi configurada ainda, então esta aba "
            "está bloqueada por padrão. Para liberar o acesso, adicione a linha "
            "`SENHA_PAINEL_ADMIN=sua_senha_aqui` no arquivo `.env` (na mesma pasta do "
            "`app.py`) e reinicie o app."
        )
    else:
        bloqueado, bloqueado_ate = _painel_esta_bloqueado()
        if bloqueado:
            st.error(
                f"❌ Muitas tentativas incorretas. Painel bloqueado até "
                f"{bloqueado_ate.strftime('%d/%m/%Y %H:%M:%S')}."
            )
        else:
            senha_master_digitada = st.text_input(
                "Digite a senha de administrador para acessar as configurações:",
                type="password",
                key="senha_master_painel"
            )

            if senha_painel_confere(senha_master_digitada, config_mgr):
                _resetar_lockout_painel()
                st.success("🔓 Acesso liberado!")

                if painel_usa_senha_em_texto_puro(config_mgr):
                    st.warning(
                        "🔓 **A senha deste painel está guardada em texto puro no `.env`.** "
                        "Qualquer pessoa com acesso ao servidor (ou a um backup do arquivo) "
                        "consegue lê-la. Use o botão abaixo para convertê-la em hash — a senha "
                        "de acesso continua exatamente a mesma."
                    )
                    if st.button("🔐 Proteger a senha atual com hash", type="secondary"):
                        # Gera o hash da senha que o usuário ACABOU de digitar (a
                        # correta, já validada acima) e apaga o texto puro do .env.
                        config_mgr.set("SENHA_PAINEL_ADMIN_HASH", gerar_hash_senha(senha_master_digitada))
                        config_mgr.set("SENHA_PAINEL_ADMIN", "")
                        config_mgr.save()
                        st.success(
                            "✅ Senha convertida para hash e removida em texto puro do `.env`. "
                            "Continue usando a mesma senha para entrar aqui."
                        )

                st.markdown("---")

                # Sub-abas dentro de Configurações (todas já protegidas pela
                # senha, que é validada no nível da aba).
                sub_parametros, sub_cidades, sub_notif = st.tabs(
                    ["🔧 Parâmetros do .env", "🏙️ Cidades", "📱 Notificações WhatsApp"]
                )

                with sub_parametros:
                    st.markdown("### 🔐 Credenciais do OTRS")
                    u_env = st.text_input("Usuário:", value=config_mgr.get("USUARIO", ""))
                    s_env = st.text_input(
                        "Nova senha do OTRS:", value="", type="password",
                        help="Deixe em branco para manter a senha atual sem alterações. "
                             "O valor salvo não é reexibido aqui por segurança."
                    )
                    url_env = st.text_input("URL do OTRS:", value=config_mgr.get("URL_SISTEMA", ""))

                    st.markdown("### ⏳ Controle de Fluxo e Timeouts")
                    col_t1, col_t2, col_t3 = st.columns(3)
                    with col_t1:
                        t_padrao = st.text_input("Timeout Padrão:", value=config_mgr.get("TIMEOUT_PADRAO", "20"))
                    with col_t2:
                        t_login = st.text_input("Timeout Login:", value=config_mgr.get("TIMEOUT_LOGIN", "15"))
                    with col_t3:
                        t_nav = st.text_input("Timeout Navegação:", value=config_mgr.get("TIMEOUT_NAVEGACAO", "10"))

                    col_r1, col_r2 = st.columns(2)
                    with col_r1:
                        n_tentativas = st.text_input("Nº Max de Retentativas:", value=config_mgr.get("NUMERO_TENTATIVAS", "3"))
                    with col_r2:
                        d_tentativas = st.text_input("Delay entre Retries (s):", value=config_mgr.get("DELAY_ENTRE_TENTATIVAS", "2"))

                    modo_headless_atual = str(config_mgr.get("MODO_HEADLESS", "True")).strip().lower() in ("true", "1", "yes", "sim")
                    headless_novo = st.checkbox(
                        "Executar Chrome em modo headless (sem interface gráfica)",
                        value=modo_headless_atual,
                        help="Mantenha LIGADO em servidores/Docker/ZimaOS sem monitor - sem isso o "
                             "Chrome não abre. Só desligue se estiver rodando localmente com ambiente gráfico."
                    )

                    if st.button("💾 Gravar alterações no .env", type="secondary"):
                        config_mgr.set("USUARIO", u_env)
                        if s_env:  # só sobrescreve a senha se algo novo foi digitado
                            config_mgr.set("SENHA", s_env)
                        config_mgr.set("URL_SISTEMA", url_env)
                        config_mgr.set("TIMEOUT_PADRAO", t_padrao)
                        config_mgr.set("TIMEOUT_LOGIN", t_login)
                        config_mgr.set("TIMEOUT_NAVEGACAO", t_nav)
                        config_mgr.set("NUMERO_TENTATIVAS", n_tentativas)
                        config_mgr.set("DELAY_ENTRE_TENTATIVAS", d_tentativas)
                        config_mgr.set("MODO_HEADLESS", str(headless_novo))
                        config_mgr.save()
                        st.success("Configurações atualizadas no arquivo físico `.env` com sucesso!")

                with sub_cidades:
                    st.markdown("### 🏙️ Cidades por empresa")
                    st.caption(
                        "Cada cidade precisa de uma **regional**, que decide para qual fila ROT "
                        "o chamado filho vai. Regional sem fila mapeada faz a automação parar "
                        "depois de criar o chamado pai — por isso a coluna é uma lista fechada."
                    )

                    empresa_cid = st.selectbox(
                        "Empresa:", sorted(CIDADES_POR_EMPRESA.keys()), key="cidades_empresa"
                    )
                    cidades_empresa = CIDADES_POR_EMPRESA.get(empresa_cid, {})

                    # Opções da coluna Regional: as que têm fila ROT mapeada +
                    # as que já estão em uso (para não perder dado existente que
                    # ainda não foi mapeado, como "São Paulo").
                    regionais_mapeadas = set(FILA_ROT_POR_REGIONAL)
                    regionais_em_uso = {r for r in cidades_empresa.values() if r}
                    opcoes_regional = sorted(regionais_mapeadas | regionais_em_uso)

                    sem_fila = sorted(regionais_em_uso - regionais_mapeadas)
                    if sem_fila:
                        st.warning(
                            f"⚠️ Regional sem fila ROT mapeada em uso nesta empresa: **{', '.join(sem_fila)}**. "
                            "Chamados dessas cidades vão falhar depois de criar o chamado pai. "
                            "Mapeie a fila em `FILA_ROT_POR_REGIONAL` (no código) ou troque a regional dessas cidades."
                        )

                    col_c1, col_c2 = st.columns(2)
                    col_c1.metric("Cidades nesta empresa", len(cidades_empresa))
                    col_c2.metric("Regionais disponíveis", len(regionais_mapeadas))

                    st.markdown(
                        "Edite direto na tabela: altere a regional, acrescente linhas no fim "
                        "ou selecione uma linha e aperte *delete* para remover."
                    )
                    linhas_cidades = [
                        {"Cidade": c, "Regional": r} for c, r in sorted(cidades_empresa.items())
                    ]
                    editado = st.data_editor(
                        linhas_cidades,
                        num_rows="dynamic",
                        width="stretch",
                        hide_index=True,
                        column_config={
                            "Cidade": st.column_config.TextColumn("Cidade", required=True),
                            "Regional": st.column_config.SelectboxColumn(
                                "Regional", options=opcoes_regional, required=True
                            ),
                        },
                        key=f"editor_cidades_{empresa_cid}",
                    )

                    if st.button("💾 Salvar cidades", type="primary", key="btn_salvar_cidades"):
                        # st.data_editor devolve list[dict] ou DataFrame conforme
                        # a versão/entrada; normalizamos antes de validar.
                        registros = editado if isinstance(editado, list) else editado.to_dict("records")

                        novo_mapa, vazias, duplicadas = {}, 0, []
                        for reg in registros:
                            cidade = (reg.get("Cidade") or "").strip()
                            regional = (reg.get("Regional") or "").strip()
                            if not cidade or not regional:
                                vazias += 1
                                continue
                            if cidade in novo_mapa:
                                duplicadas.append(cidade)
                                continue
                            novo_mapa[cidade] = regional

                        if not novo_mapa:
                            st.error("❌ Nada foi salvo: a lista ficaria vazia.")
                        elif duplicadas:
                            st.error(
                                f"❌ Nada foi salvo: cidade repetida — **{', '.join(sorted(set(duplicadas)))}**. "
                                "Cada cidade só pode aparecer uma vez por empresa."
                            )
                        else:
                            try:
                                completo = dict(CIDADES_POR_EMPRESA)
                                completo[empresa_cid] = novo_mapa
                                salvar_cidades_por_empresa(completo)
                                msg = f"✅ {len(novo_mapa)} cidade(s) salva(s) em `cidades.json` para **{empresa_cid}**."
                                if vazias:
                                    msg += f" ({vazias} linha(s) incompleta(s) foram ignoradas.)"
                                st.session_state["_msg_cidades"] = msg
                                st.rerun()
                            except Exception as e:
                                logger.error(f"❌ Erro ao salvar cidades.json: {e}", exc_info=True)
                                st.error(f"❌ Não foi possível salvar: {e}")

                    if st.session_state.get("_msg_cidades"):
                        st.success(st.session_state.pop("_msg_cidades"))

                with sub_notif:
                    st.markdown("### 📱 Gerenciamento de Notificações WhatsApp")
                    notif = carregar_notificacoes()

                    todas_regionais = sorted({r for m in CIDADES_POR_EMPRESA.values() for r in m.values() if r})
                    todas_cidades = sorted({c for m in CIDADES_POR_EMPRESA.values() for c in m})

                    enviar_sup = st.checkbox(
                        "Enviar notificação para o supervisor da regional/cidade",
                        value=bool(notif.get("enviar_supervisor")),
                        key="notif_enviar_sup",
                        help="Desligado, só a cópia fixa (abaixo) recebe — que é o comportamento antigo.",
                    )

                    # ---------- 1. Supervisores ----------
                    st.markdown("#### 👤 Supervisores")
                    st.caption(
                        "O número precisa do código do país: **55** + DDD + número "
                        "(ex.: 5534912345678). Desmarcar *Ativo* suspende as notificações "
                        "dessa pessoa sem perder as atribuições."
                    )
                    linhas_sup = [
                        {"Supervisor": nome, "Número (55+DDD)": (d or {}).get("numero", ""),
                         "Ativo": bool((d or {}).get("ativo", True))}
                        for nome, d in sorted((notif.get("supervisores") or {}).items())
                    ]
                    # Uma linha em branco quando não há ninguém cadastrado: com a
                    # lista vazia o st.data_editor não consegue descobrir quais são
                    # as colunas e renderiza uma grade inútil, sem nem o "+" para
                    # acrescentar linha. Linhas totalmente vazias são descartadas
                    # na hora de salvar, então isso não cria supervisor fantasma.
                    if not linhas_sup:
                        linhas_sup = [{"Supervisor": "", "Número (55+DDD)": "", "Ativo": True}]
                    sup_editado = st.data_editor(
                        linhas_sup, num_rows="dynamic", width="stretch", hide_index=True,
                        column_config={
                            "Supervisor": st.column_config.TextColumn("Supervisor"),
                            "Número (55+DDD)": st.column_config.TextColumn("Número (55+DDD)"),
                            "Ativo": st.column_config.CheckboxColumn("Ativo", default=True),
                        },
                        key="editor_supervisores",
                    )
                    regs_sup = sup_editado if isinstance(sup_editado, list) else sup_editado.to_dict("records")
                    nomes_sup = sorted({(r.get("Supervisor") or "").strip() for r in regs_sup if (r.get("Supervisor") or "").strip()})

                    # ---------- 2. Supervisor por regional ----------
                    st.markdown("#### 🗺️ Supervisor de cada regional")
                    st.caption("Vale para todas as cidades da regional, exceto as listadas como exceção abaixo.")
                    por_reg_atual = notif.get("por_regional") or {}
                    linhas_reg = [
                        {"Regional": r, "Supervisor": por_reg_atual.get(r, "")} for r in todas_regionais
                    ]
                    reg_editado = st.data_editor(
                        linhas_reg, width="stretch", hide_index=True, num_rows="fixed",
                        column_config={
                            "Regional": st.column_config.TextColumn("Regional", disabled=True),
                            "Supervisor": st.column_config.SelectboxColumn(
                                "Supervisor", options=[""] + nomes_sup,
                                help="Deixe em branco para não notificar supervisor nessa regional.",
                            ),
                        },
                        key="editor_por_regional",
                    )
                    regs_reg = reg_editado if isinstance(reg_editado, list) else reg_editado.to_dict("records")

                    # ---------- 3. Exceções por cidade ----------
                    st.markdown("#### 🏙️ Exceções por cidade")
                    st.caption(
                        "Para quando uma regional é dividida entre supervisores — é o caso de "
                        "**Noroeste de Minas**, onde parte das cidades é de um e parte de outro. "
                        "O que estiver aqui tem prioridade sobre a regional."
                    )
                    por_cid_atual = notif.get("por_cidade") or {}
                    linhas_exc = [
                        {"Cidade": c, "Supervisor": s} for c, s in sorted(por_cid_atual.items())
                    ]
                    # Mesmo motivo do editor de supervisores: lista vazia impede o
                    # st.data_editor de montar as colunas.
                    if not linhas_exc:
                        linhas_exc = [{"Cidade": "", "Supervisor": ""}]
                    exc_editado = st.data_editor(
                        linhas_exc, num_rows="dynamic", width="stretch", hide_index=True,
                        column_config={
                            "Cidade": st.column_config.SelectboxColumn("Cidade", options=[""] + todas_cidades),
                            "Supervisor": st.column_config.SelectboxColumn("Supervisor", options=[""] + nomes_sup),
                        },
                        key="editor_excecoes",
                    )
                    regs_exc = exc_editado if isinstance(exc_editado, list) else exc_editado.to_dict("records")

                    # ---------- 4. Cópia fixa ----------
                    st.markdown("#### 📋 Cópia fixa (opcional)")
                    copia = notif.get("copia_fixa") or {}
                    col_cf1, col_cf2, col_cf3 = st.columns([1, 1, 1.4])
                    with col_cf1:
                        copia_ativo = st.checkbox("Enviar sempre também para:", value=bool(copia.get("ativo")), key="notif_copia_ativo")
                    with col_cf2:
                        copia_nome = st.text_input("Nome:", value=copia.get("nome", ""), key="notif_copia_nome")
                    with col_cf3:
                        copia_num = st.text_input("Número (55+DDD):", value=copia.get("numero", ""), key="notif_copia_num")
                    st.caption("É assim que todas as mensagens são enviadas hoje. Pode desligar quando os supervisores assumirem.")

                    # ---------- 5. Salvar ----------
                    if st.button("💾 Salvar notificações", type="primary", key="btn_salvar_notif"):
                        supervisores, erros, vistos = {}, [], set()
                        for r in regs_sup:
                            nome = (r.get("Supervisor") or "").strip()
                            num = normalizar_numero_whatsapp(r.get("Número (55+DDD)"))
                            if not nome and not num:
                                continue
                            if not nome or not num:
                                erros.append("Há supervisor sem nome ou sem número.")
                                continue
                            if nome in vistos:
                                erros.append(f"Supervisor repetido: **{nome}**.")
                                continue
                            if not (12 <= len(num) <= 13) or not num.startswith("55"):
                                erros.append(
                                    f"Número de **{nome}** parece inválido (`{num}`): use 55 + DDD + número."
                                )
                                continue
                            vistos.add(nome)
                            supervisores[nome] = {"numero": num, "ativo": bool(r.get("Ativo", True))}

                        por_regional = {
                            (r.get("Regional") or "").strip(): (r.get("Supervisor") or "").strip()
                            for r in regs_reg
                            if (r.get("Supervisor") or "").strip()
                        }
                        por_cidade, cidades_vistas = {}, set()
                        for r in regs_exc:
                            cidade = (r.get("Cidade") or "").strip()
                            sup = (r.get("Supervisor") or "").strip()
                            if not cidade or not sup:
                                continue
                            if cidade in cidades_vistas:
                                erros.append(f"Cidade repetida nas exceções: **{cidade}**.")
                                continue
                            cidades_vistas.add(cidade)
                            por_cidade[cidade] = sup

                        # Atribuição apontando para supervisor que não existe mais
                        orfaos = sorted(
                            {s for s in list(por_regional.values()) + list(por_cidade.values()) if s not in supervisores}
                        )
                        if orfaos:
                            erros.append(f"Atribuição para supervisor inexistente: **{', '.join(orfaos)}**.")

                        copia_num_norm = normalizar_numero_whatsapp(copia_num)
                        if copia_ativo and not copia_num_norm:
                            erros.append("A cópia fixa está ligada mas sem número.")

                        if erros:
                            st.error("❌ Nada foi salvo:\n\n" + "\n".join(f"- {e}" for e in dict.fromkeys(erros)))
                        else:
                            try:
                                salvar_notificacoes({
                                    "enviar_supervisor": bool(enviar_sup),
                                    "supervisores": supervisores,
                                    "por_regional": por_regional,
                                    "por_cidade": por_cidade,
                                    "copia_fixa": {
                                        "ativo": bool(copia_ativo),
                                        "nome": (copia_nome or "Cópia fixa").strip(),
                                        "numero": copia_num_norm,
                                    },
                                })
                                st.session_state["_msg_notif"] = (
                                    f"✅ Salvo: {len(supervisores)} supervisor(es), "
                                    f"{len(por_regional)} regional(is) e {len(por_cidade)} exceção(ões) por cidade."
                                )
                                st.rerun()
                            except Exception as e:
                                logger.error(f"❌ Erro ao salvar notificacoes.json: {e}", exc_info=True)
                                st.error(f"❌ Não foi possível salvar: {e}")

                    if st.session_state.get("_msg_notif"):
                        st.success(st.session_state.pop("_msg_notif"))

                    # ---------- 6. Simulador ----------
                    st.markdown("---")
                    st.markdown("#### 🔎 Quem receberia?")
                    st.caption("Confere a configuração **salva** — salve antes para testar o que acabou de mudar.")
                    cidade_sim = st.selectbox("Simular para a cidade:", todas_cidades, key="notif_sim_cidade")
                    regional_sim = next(
                        (m[cidade_sim] for m in CIDADES_POR_EMPRESA.values() if cidade_sim in m), ""
                    )
                    destinos_sim = resolver_destinos_whatsapp(cidade_sim, regional_sim)
                    if destinos_sim:
                        st.success(
                            f"**{cidade_sim}** (regional *{regional_sim}*) notificaria: "
                            + ", ".join(f"**{r}** (`{n}`)" for r, n in destinos_sim)
                        )
                    else:
                        st.warning(f"**{cidade_sim}** (regional *{regional_sim}*) não notificaria ninguém.")

                    # ---------- 7. Cobertura ----------
                    notif_salvo = carregar_notificacoes()
                    if notif_salvo.get("enviar_supervisor"):
                        sem_cobertura = sorted({
                            r for r in todas_regionais
                            if not (notif_salvo.get("por_regional") or {}).get(r)
                        })
                        if sem_cobertura:
                            cidades_descobertas = sorted({
                                c for m in CIDADES_POR_EMPRESA.values() for c, r in m.items()
                                if r in sem_cobertura and c not in (notif_salvo.get("por_cidade") or {})
                            })
                            st.info(
                                f"ℹ️ **{len(sem_cobertura)} regional(is) sem supervisor**: "
                                f"{', '.join(sem_cobertura)} — {len(cidades_descobertas)} cidade(s) "
                                "cairiam só na cópia fixa."
                            )

            elif senha_master_digitada:
                _registrar_tentativa_falha_painel()
                st.error("❌ Senha incorreta! Acesso negado às configurações do sistema.")

with tab_changelog:
    st.markdown("### 🗒️ Changelog")
    conteudo_changelog = carregar_changelog()
    if conteudo_changelog is None:
        st.info(
            "⚠️ Arquivo `CHANGELOG.md` não encontrado nesta instalação. "
            "Ele precisa estar na mesma pasta do `app.py`."
        )
    else:
        st.markdown(conteudo_changelog)