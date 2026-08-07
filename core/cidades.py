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
# (antes eram ~100 linhas de dicionário direto no código da tela).
CIDADES_JSON_PATH = os.path.join(BASE_DIR, "cidades.json")

def carregar_cidades_por_empresa():
    try:
        with open(CIDADES_JSON_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        logger.error(f"❌ Arquivo cidades.json não encontrado em {CIDADES_JSON_PATH}")
        raise CidadesIndisponiveis(
            "Arquivo `cidades.json` não encontrado. Ele precisa estar na raiz do "
            "projeto. O sistema não pode continuar sem essa lista de cidades."
        )
    except json.JSONDecodeError as e:
        logger.error(f"❌ cidades.json inválido: {e}")
        raise CidadesIndisponiveis(
            f"O arquivo `cidades.json` está com um erro de formatação: {e}"
        )

CIDADES_POR_EMPRESA = carregar_cidades_por_empresa()

# `mtime` do `cidades.json` no momento em que ESTE processo o leu por último —
# seja no import acima, seja na última chamada de `recarregar_cidades_se_mudou()`.
_MTIME_LIDO = None
try:
    _MTIME_LIDO = os.path.getmtime(CIDADES_JSON_PATH)
except OSError:
    pass

def recarregar_cidades_se_mudou():
    """Relê `cidades.json` se outro PROCESSO o alterou desde a última leitura.

    O comentário em `salvar_cidades_por_empresa()` já avisava: a atualização em
    memória vale só para quem gravou, e "os outros dois containers seguem com
    a versão que leram no arranque até serem reiniciados" — mas isso ficou como
    aviso, sem correção. Na prática: cadastrar cidade pela aba Configurações
    (processo da API) não chegava ao `otrs_executor`, que validava contra o
    mapa velho e recusava um cadastro que já existia no arquivo — sem qualquer
    jeito de o operador corrigir isso a não ser reiniciar o container à mão.

    Comparar `mtime` é o suficiente e é barato (um `stat()`, chamado uma vez
    por execução): edição de cidade é rara, e um `stat()` a cada agendamento
    não pesa perto dos 2-4 minutos que a automação já leva.
    """
    global _MTIME_LIDO
    try:
        atual = os.path.getmtime(CIDADES_JSON_PATH)
    except OSError:
        return False
    if atual == _MTIME_LIDO:
        return False
    try:
        novo = carregar_cidades_por_empresa()
    except CidadesIndisponiveis:
        # Arquivo temporariamente inválido (troca não terminou de propagar,
        # por exemplo). Mantém o mapa velho em memória em vez de esvaziar —
        # continuar validando contra o que já se sabia é mais seguro que
        # recusar tudo por um arquivo que só está sendo escrito agora.
        logger.exception("[cidades] cidades.json mudou mas está inválido; mantendo o mapa anterior.")
        return False
    CIDADES_POR_EMPRESA.clear()
    CIDADES_POR_EMPRESA.update(novo)
    _MTIME_LIDO = atual
    logger.info("[cidades] cidades.json recarregado — outro processo o alterou.")
    return True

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

    # Atualiza o mapa em memória NO LUGAR (clear/update, não rebind): quem fez
    # `from core import CIDADES_POR_EMPRESA` segurou uma referência ao objeto, e
    # trocar o nome do módulo não alcançaria essas cópias. Sem isto, a cidade
    # recém-cadastrada só aparecia no formulário depois de reiniciar o processo.
    # Vale apenas para o processo que gravou - os outros dois containers seguem
    # com a versão que leram no arranque até serem reiniciados.
    CIDADES_POR_EMPRESA.clear()
    CIDADES_POR_EMPRESA.update(dados)
    # Sincroniza o `mtime` conhecido também aqui: sem isto, o PRÓPRIO processo
    # que gravou acharia, na próxima checagem, que "outro processo mudou o
    # arquivo" e recarregaria à toa o que já tem fresco em memória.
    global _MTIME_LIDO
    try:
        _MTIME_LIDO = os.path.getmtime(CIDADES_JSON_PATH)
    except OSError:
        pass
    logger.info(f"cidades.json atualizado ({sum(len(v) for v in dados.values())} cidades).")

def validar_mapa_cidades(mapa):
    """Confere um mapa {cidade: regional} de UMA empresa. Devolve (erros, avisos).

    Erro impede a gravação; aviso não. Regional sem fila ROT mapeada é aviso
    porque o dado já existente pode estar assim (o caso de "São Paulo") e
    recusar tudo impediria de corrigir o resto — mas quem chama precisa saber,
    porque chamado dessas cidades falha depois de criar o pai.
    """
    from core.robo import FILA_ROT_POR_REGIONAL

    erros, vistas = [], set()
    if not isinstance(mapa, dict) or not mapa:
        return (["A lista de cidades não pode ficar vazia."], [])
    for cidade, regional in mapa.items():
        nome = (cidade or "").strip()
        reg = (regional or "").strip()
        if not nome:
            erros.append("Há cidade sem nome.")
        elif not reg:
            erros.append(f"'{nome}' está sem regional.")
        elif nome.lower() in vistas:
            erros.append(f"Cidade repetida: '{nome}'.")
        vistas.add(nome.lower())

    sem_fila = sorted({
        (r or "").strip() for r in mapa.values()
        if (r or "").strip() and (r or "").strip() not in FILA_ROT_POR_REGIONAL
    })
    avisos = [
        f"Regional sem fila ROT mapeada: {', '.join(sem_fila)}. Chamados dessas "
        f"cidades vão falhar depois de criar o chamado pai."
    ] if sem_fila else []
    return (erros, avisos)

def obter_cidades_empresa(empresa):
    return sorted(CIDADES_POR_EMPRESA.get(empresa, {}).keys())

def obter_regiao_cidade(empresa, city):
    return CIDADES_POR_EMPRESA.get(empresa, {}).get(city, "")
