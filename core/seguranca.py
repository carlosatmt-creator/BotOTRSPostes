"""Senha do painel, bloqueio por tentativas e trava de execução única."""
import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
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
# Trava ilegível mais nova que isto é a de alguém que acabou de criá-la e ainda
# está escrevendo — ver `adquirir_lock_automacao`.
AUTOMACAO_LOCK_ILEGIVEL_IDADE_S = 5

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
            # Ilegível pode ser só RECÉM-CRIADA: o `O_EXCL` lá embaixo cria o
            # arquivo e só depois escreve o JSON. Quem lesse nesse intervalo
            # via um arquivo vazio, apagava a trava do outro e adquiria também
            # — dois donos, o que a trava existe para impedir. Arquivo novo
            # demais é tratado como ocupado; corrompido de verdade envelhece.
            try:
                idade = time.time() - os.path.getmtime(AUTOMACAO_LOCK_FILE)
            except OSError:
                idade = None
            if idade is not None and idade < AUTOMACAO_LOCK_ILEGIVEL_IDADE_S:
                return False, None
            logger.warning("⚠️ Trava de automação ilegível/corrompida; liberando.")
        if obsoleta:
            # Precisa apagar de fato: o O_EXCL abaixo falha se o arquivo existir,
            # e sem isso uma execução que morreu travaria o app até o timeout.
            #
            # SEM `quem` de propósito: este é o caminho da trava ÓRFÃ, e o dono
            # registrado nela é justamente quem nunca mais vai soltá-la (processo
            # morto, container reiniciado). Passar `quem` aqui faria a expiração
            # recusar-se a limpar a trava alheia — e uma trava órfã travaria o
            # sistema para sempre, que é pior que o problema original.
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

def liberar_lock_automacao(quem=None):
    """Solta a trava. Com `quem`, só solta se a trava for MESMO desse dono.

    A trava guarda QUEM a tomou (`adquirir_lock_automacao(quem=...)`), e sem
    conferir isso qualquer processo apagava a trava de outro. O caminho real
    para isso não é hipotético: basta uma execução passar dos
    `AUTOMACAO_LOCK_TIMEOUT_MIN` minutos para que o dono seguinte assuma a
    trava e o `finally` do primeiro a derrube ao terminar — deixando dois
    Chromes na mesma sessão do OTRS, que é exatamente o que esta trava existe
    para impedir. Quem solta passa o mesmo rótulo com que a pediu.

    `quem=None` continua apagando SEM conferir, e isso não é descuido: é o
    caminho da trava órfã em `adquirir_lock_automacao()`, onde o dono
    registrado é quem já morreu. Ver o comentário lá.

    Devolve True se a trava não está mais lá (removida agora ou já ausente) e
    False se foi preservada por ser de outro dono, ou se o `os.remove` falhou.

    A conferência é ler-e-apagar, não atômica: entre a leitura e o `remove` a
    trava pode expirar e trocar de dono. A janela é a mesma que a expiração já
    aceita, e o desfecho continua sendo melhor que o de hoje — hoje TODA
    liberação apaga a trava alheia, com ou sem janela.
    """
    if quem is not None:
        dono = _ler_lock_automacao()
        if dono and dono.get("quem") != quem:
            logger.warning(
                f"⚠️ A trava de automação é de {dono.get('quem')!r}, não de {quem!r}; "
                f"não vou soltá-la."
            )
            return False
    try:
        os.remove(AUTOMACAO_LOCK_FILE)
        return True
    except FileNotFoundError:
        return True
    except OSError as e:
        logger.warning(f"⚠️ Não foi possível remover a trava de automação: {e}")
        return False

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
    #
    # O nome do temporário leva um sufixo ALEATÓRIO além do pid: só com o pid,
    # duas gravações simultâneas do MESMO processo (o registro de falha numa
    # thread e o reset noutra - o FastAPI atende dependência síncrona em
    # threadpool) escreviam no mesmo arquivo, e o `os.replace` publicava a
    # mistura das duas. JSON meio escrito é lido como "sem bloqueio", que é
    # justamente o desfecho que este arquivo existe para impedir.
    tmp_path = f"{LOCKOUT_FILE}.tmp{os.getpid()}-{secrets.token_hex(4)}"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(estado, f)
        os.replace(tmp_path, LOCKOUT_FILE)
    except OSError:
        # Não deixa o temporário para trás quando a troca falha (disco cheio,
        # permissão): eles se acumulariam ao lado do arquivo real sem que nada
        # os varra.
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise

# Serializa o ler-somar-gravar do contador. FastAPI atende dependência SÍNCRONA
# (é o caso de `exigir_senha_do_painel`) numa THREADPOOL: várias tentativas
# erradas chegando juntas rodavam `_registrar_tentativa_falha_painel` em
# paralelo, liam o mesmo `tentativas` e a última gravação apagava o incremento
# das outras ("lost update") — o mesmo defeito que `_registrar_falha` em
# `core/usuarios.py` resolve somando dentro do SQL. Aqui não há SQL: o estado é
# um JSON, então quem serializa é esta trava.
#
# Ela vale por PROCESSO. Entre a API e o `web_server`, que compartilham o
# arquivo, a corrida continua possível em teoria — e continua barata: o pior
# caso é o atacante ganhar algumas tentativas a mais antes de as cinco
# fecharem, nunca escapar do bloqueio, porque toda gravação só aumenta o
# contador e a que vence ainda assim o aumenta.
# `threading.Lock()`, e não um `nullcontext()`: a trava precisa de fato
# excluir, senão os `with` abaixo viram enfeite e o comentário acima passa a
# mentir. Ela também serializa o `os.replace` do `_salvar_lockout`, que no
# Windows levanta PermissionError quando duas threads trocam o mesmo destino
# ao mesmo tempo.
_LOCKOUT_TRAVA = threading.Lock()


def _registrar_tentativa_falha_painel():
    with _LOCKOUT_TRAVA:
        estado = _ler_lockout()
        # Bloqueio que já venceu zera a conta. Sem isto o contador ficava em 5
        # depois dos 15 minutos, e UM erro de digitação trancava de novo por
        # mais 15 — o operador nunca voltava a ter as cinco tentativas.
        if estado.get("bloqueado_ate") and not _painel_esta_bloqueado()[0]:
            estado["tentativas"] = 0
            estado["bloqueado_ate"] = None
        estado["tentativas"] = estado.get("tentativas", 0) + 1
        if estado["tentativas"] >= LOCKOUT_MAX_TENTATIVAS:
            estado["bloqueado_ate"] = (agora_br() + timedelta(minutes=LOCKOUT_DURACAO_MINUTOS)).isoformat()
        _salvar_lockout(estado)

def _resetar_lockout_painel():
    with _LOCKOUT_TRAVA:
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
