"""Senha do painel, bloqueio por tentativas e trava de execução única."""
import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
from datetime import datetime, timedelta

from core.config import BASE_DIR, LOG_DIR, agora_br

logger = logging.getLogger(__name__)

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

# --- BLOQUEIO DE TENTATIVAS DO PAINEL ADMIN (persistido em disco) ---
# Contador em memória não funciona como trava: um F5 no navegador cria uma
# sessão nova e o zera. Persistindo em arquivo, o bloqueio sobrevive a reloads
# da página e a reinícios do processo — e vale para os dois processos que
# atendem HTTP, porque a senha é a mesma.
# --- TRAVA DE EXECUÇÃO ÚNICA DA AUTOMAÇÃO ---
# Cada execução abre um Chrome inteiro. Dois operadores clicando "Iniciar" ao
# mesmo tempo levantavam dois navegadores no servidor (que é compartilhado com
# vários outros serviços) e ainda usavam a mesma sessão do OTRS em paralelo.
# A trava é um arquivo porque precisa valer entre PROCESSOS - estado em
# memória seria por processo e não serviria.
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

def automacao_em_andamento():
    """Info da automação rodando AGORA, ou None. Somente leitura.

    Existe porque "não há pedido pendente" não é o mesmo que "não há nada
    rodando": o pedido é consumido no início da consulta, que ainda leva ~1
    min. Sem poder distinguir os dois, a tela reabilitava o botão no meio do
    trabalho, o operador achava que o clique não pegou e clicava de novo —
    cada clique custando uma sessão inteira do OTRS.

    Respeita o mesmo timeout de expiração de `adquirir_lock_automacao()`: uma
    trava órfã de execução que morreu não pode deixar a tela travada.
    """
    if not os.path.exists(AUTOMACAO_LOCK_FILE):
        return None
    atual = _ler_lock_automacao()
    if not atual:
        return None
    try:
        inicio = datetime.fromisoformat(atual.get("inicio", ""))
    except (ValueError, TypeError):
        return None
    if agora_br() - inicio >= timedelta(minutes=AUTOMACAO_LOCK_TIMEOUT_MIN):
        return None
    return atual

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
    # `os.replace` em vez de truncar `LOCKOUT_FILE` direto: um crash entre o
    # open("w") e o dump antigo deixava o arquivo vazio, e `_ler_lockout` já
    # trata "vazio/corrompido" como "sem bloqueio" - destravaria o painel
    # sozinho bem no meio de um ataque de força bruta. Grava num temporário e
    # troca de uma vez; mesmo padrão do `ConfigManager.save()`.
    tmp_path = f"{LOCKOUT_FILE}.tmp{os.getpid()}"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(estado, f)
    os.replace(tmp_path, LOCKOUT_FILE)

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
