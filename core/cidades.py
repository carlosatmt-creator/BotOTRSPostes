"""Mapa cidade -> regional, por empresa (cidades.json).

`carregar_cidades_por_empresa()` LEVANTA exceção em vez de chamar st.stop():
quem decide como mostrar o erro é a interface, não o núcleo.
"""
import json
import logging
import os

from core.config import BASE_DIR

logger = logging.getLogger(__name__)


class CidadesIndisponiveis(Exception):
    """cidades.json ausente ou inválido — o app não pode operar sem ele."""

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
        raise CidadesIndisponiveis(
            "Arquivo `cidades.json` não encontrado. Ele precisa estar na mesma pasta "
            "do `app.py`. O app não pode continuar sem essa lista de cidades."
        )
    except json.JSONDecodeError as e:
        logger.error(f"❌ cidades.json inválido: {e}")
        raise CidadesIndisponiveis(
            f"O arquivo `cidades.json` está com um erro de formatação: {e}"
        )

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

def obter_cidades_empresa(empresa):
    return sorted(CIDADES_POR_EMPRESA.get(empresa, {}).keys())

def obter_regiao_cidade(empresa, city):
    return CIDADES_POR_EMPRESA.get(empresa, {}).get(city, "")
