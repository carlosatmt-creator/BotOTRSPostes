"""Destinatários das notificações de WhatsApp (notificacoes.json)."""
import json
import logging
import os
import re

from core.arquivos import gravar_json_atomico
from core.config import BASE_DIR

logger = logging.getLogger(__name__)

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

def numero_whatsapp_valido(numero):
    """55 + DDD + número (12 ou 13 dígitos), já normalizado — ou "".

    A mesma regra que a validação já aplicava aos supervisores; a cópia fixa
    ficava de fora, e é ela que recebe os ALERTAS do servidor.
    """
    num = normalizar_numero_whatsapp(numero)
    return num if num.startswith("55") and 12 <= len(num) <= 13 else ""

def carregar_notificacoes():
    """Lê notificacoes.json. Se não existir, devolve o padrão (comportamento antigo)."""
    padrao = _config_notificacoes_padrao()
    try:
        with open(NOTIFICACOES_JSON_PATH, "r", encoding="utf-8") as f:
            dados = json.load(f)
    except FileNotFoundError:
        return padrao
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as e:
        # Diferente do cidades.json, aqui NÃO derrubamos o app: sem notificação
        # o chamado continua sendo criado normalmente.
        #
        # A lista cobre mais que `JSONDecodeError` porque os dois chamadores
        # desta função estão em caminhos que não podem quebrar: o WhatsApp
        # best-effort (`resolver_destinos_whatsapp`) e — pior — o
        # `destino_de_alertas()` da saúde. Uma leitura que falhasse por
        # permissão ou byte inválido deixaria o sistema SEM PARA QUEM alertar
        # justamente na hora em que há o que alertar.
        logger.error(f"❌ notificacoes.json ilegível ({e}); usando a configuração padrão.")
        return padrao
    if not isinstance(dados, dict):
        return padrao
    for chave, valor in padrao.items():
        dados.setdefault(chave, valor)
    return dados

def salvar_notificacoes(dados):
    """Grava notificacoes.json com backup e escrita atômica (mesmo cuidado do cidades.json).

    O "mesmo cuidado" passou a ser literalmente o mesmo código:
    `gravar_json_atomico()`. Antes as duas cópias haviam divergido do que
    prometiam — temporário de nome FIXO (`<arquivo>.tmp`), que duas gravações
    simultâneas pelas rotas síncronas do FastAPI truncam uma para a outra, e
    sem `fsync`, então o `os.replace` podia publicar um arquivo ainda vazio se
    a máquina caísse no intervalo.

    Devolve o aviso do `.bak` (string) quando a cópia de recuperação não pôde
    ser atualizada, e None quando tudo correu bem.
    """
    if not isinstance(dados, dict):
        raise ValueError("Configuração de notificações inválida; nada foi gravado.")
    aviso_backup = gravar_json_atomico(NOTIFICACOES_JSON_PATH, dados)
    logger.info("notificacoes.json atualizado.")
    # Mesmo contrato do `salvar_cidades_por_empresa()`: o aviso do `.bak` sobe
    # para a resposta da rota em vez de ficar só no log.
    return aviso_backup

def validar_notificacoes(dados):
    """Confere a configuração antes de gravar. Devolve lista de erros.

    Mora aqui, e não em quem chama, porque a validação tem de valer para
    qualquer ponto de entrada que grave o arquivo — e a regra que mais
    importa não é de formulário: uma atribuição apontando para supervisor que
    não existe mais faz a cidade deixar de notificar em silêncio.
    """
    erros = []
    if not isinstance(dados, dict):
        return ["Configuração de notificações inválida."]

    supervisores = dados.get("supervisores") or {}
    for nome, info in supervisores.items():
        if not (nome or "").strip():
            erros.append("Há supervisor sem nome.")
            continue
        num = normalizar_numero_whatsapp((info or {}).get("numero"))
        if not num:
            erros.append(f"Supervisor '{nome}' está sem número.")
        elif not num.startswith("55") or not (12 <= len(num) <= 13):
            erros.append(
                f"Número de '{nome}' parece inválido ({num}): use 55 + DDD + número."
            )

    atribuicoes = list((dados.get("por_regional") or {}).values()) \
        + list((dados.get("por_cidade") or {}).values())
    orfaos = sorted({s for s in atribuicoes if s and s not in supervisores})
    if orfaos:
        erros.append(f"Atribuição para supervisor inexistente: {', '.join(orfaos)}.")

    copia = dados.get("copia_fixa") or {}
    num_copia = normalizar_numero_whatsapp(copia.get("numero"))
    if copia.get("ativo") and not num_copia:
        erros.append("A cópia fixa está ligada mas sem número.")
    elif num_copia and not numero_whatsapp_valido(num_copia):
        # Mesmo desligada: `destino_de_alertas()` usa este número para os
        # alertas do servidor, e um número errado ali faz o alerta de "chamado
        # NÃO foi aberto" sumir no vazio.
        erros.append(
            f"Número da cópia fixa parece inválido ({num_copia}): use 55 + DDD + número.")

    return list(dict.fromkeys(erros))   # sem repetir a mesma queixa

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
