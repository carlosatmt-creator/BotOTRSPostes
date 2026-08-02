"""Anexos: pasta temporária, limpeza de órfãos e tipos de arquivo."""
import logging
import os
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
