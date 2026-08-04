"""Anexos: pasta temporária, limpeza de órfãos e tipos de arquivo."""
import logging
import os
import uuid
from datetime import datetime, timedelta

from core.config import BASE_DIR

logger = logging.getLogger(__name__)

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

# --- TIPOS DE ANEXO ---
# O formulário aceita imagem e PDF, mas eles têm destinos diferentes: imagem é
# embutida no corpo do chamado (e vai no WhatsApp), PDF só é anexado. Embutir um
# PDF como <img> geraria uma figura quebrada no chamado.
EXTENSOES_IMAGEM = (".png", ".jpg", ".jpeg")

def eh_imagem(caminho):
    return os.path.splitext(caminho or "")[1].lower() in EXTENSOES_IMAGEM

# --- RECEBIMENTO DE ANEXO (usado pela API e pela interface) ---
# O cliente HTTP manda bytes e um nome de arquivo. NADA do que ele manda pode
# virar caminho em disco: o nome vira um uuid gerado aqui, e a extensão passa
# por lista fechada. Sem isso, um nome como "../../.env" escreveria fora da
# pasta de uploads.
EXTENSOES_ACEITAS = (".png", ".jpg", ".jpeg", ".pdf")

# Foto de localização tirada por celular fica em poucos MB. O teto existe para
# um cliente com defeito (ou malicioso) não encher o disco do servidor - que já
# lotou uma vez por outro motivo e derrubou os demais serviços do host.
TAMANHO_MAXIMO_ANEXO_BYTES = 15 * 1024 * 1024


class AnexoInvalido(Exception):
    """Extensão não aceita, nome perigoso ou arquivo grande demais."""


def nome_seguro_para_upload(nome_original):
    """Gera o nome com que o arquivo será gravado: `<uuid>.<ext>`.

    Descarta o nome enviado pelo cliente de propósito — ele só serve para
    descobrir a extensão. Devolver um uuid elimina de uma vez path traversal,
    colisão entre uploads e caracteres estranhos no sistema de arquivos.
    """
    extensao = os.path.splitext(nome_original or "")[1].lower()
    if extensao not in EXTENSOES_ACEITAS:
        raise AnexoInvalido(
            f"Extensão {extensao or '(nenhuma)'} não é aceita. "
            f"Use uma destas: {', '.join(EXTENSOES_ACEITAS)}."
        )
    return f"{uuid.uuid4().hex}{extensao}"


def caminho_de_upload(id_anexo):
    """Resolve o id devolvido no upload para um caminho REAL em temp_uploads.

    Devolve None se o id não existir ou não for seguro. A checagem não confia
    em inspecionar a string: monta o caminho, resolve os links e confirma que o
    resultado está mesmo DENTRO de temp_uploads. É o que barra `..`, caminho
    absoluto e link simbólico apontando para fora.
    """
    if not id_anexo or os.path.basename(id_anexo) != id_anexo:
        return None
    if os.path.splitext(id_anexo)[1].lower() not in EXTENSOES_ACEITAS:
        return None

    caminho = os.path.realpath(os.path.join(TEMP_UPLOADS_DIR, id_anexo))
    if os.path.commonpath([caminho, os.path.realpath(TEMP_UPLOADS_DIR)]) != os.path.realpath(TEMP_UPLOADS_DIR):
        return None
    return caminho if os.path.isfile(caminho) else None


def gravar_upload(nome_original, pedacos):
    """Grava um upload em temp_uploads/ e devolve `(id, tamanho)`.

    `pedacos` é um iterável de bytes, para não carregar o arquivo inteiro na
    memória. Passando do teto, o parcial é apagado e `AnexoInvalido` é levantada
    — nunca fica lixo pela metade ocupando disco.

    Fica em temp_uploads/ de propósito: um anexo enviado e nunca usado é varrido
    pela limpeza de 24h que já existe. Quando é usado, `criar_agendamento()` o
    MOVE para agendamentos_anexos/, que está fora dessa varredura.
    """
    nome = nome_seguro_para_upload(nome_original)
    os.makedirs(TEMP_UPLOADS_DIR, exist_ok=True)
    destino = os.path.join(TEMP_UPLOADS_DIR, nome)

    tamanho = 0
    try:
        with open(destino, "wb") as saida:
            for pedaco in pedacos:
                tamanho += len(pedaco)
                if tamanho > TAMANHO_MAXIMO_ANEXO_BYTES:
                    raise AnexoInvalido(
                        f"Arquivo maior que o limite de "
                        f"{TAMANHO_MAXIMO_ANEXO_BYTES // (1024 * 1024)} MB."
                    )
                saida.write(pedaco)
    except Exception:
        try:
            os.remove(destino)
        except OSError:
            pass
        raise

    if tamanho == 0:
        os.remove(destino)
        raise AnexoInvalido("Arquivo vazio.")

    logger.info(f"Anexo recebido: {nome} ({tamanho} bytes, original {nome_original!r})")
    return nome, tamanho
