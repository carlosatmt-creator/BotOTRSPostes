"""Backup do `historico.db` — o único dado do sistema que não dá para refazer.

Código está no GitHub; chamado aberto, agendamento e registro de notificação,
não. Até a v1.36.0 as únicas cópias eram as que alguém fazia à mão antes de um
deploy, e ficavam em `logs/`, no MESMO disco do banco.

Três decisões que valem explicar:

- **`sqlite3.Connection.backup()`, não `cp`.** A API de backup do SQLite tira um
  retrato consistente mesmo com outro processo escrevendo — e são três processos
  aqui. `cp` num momento infeliz copia um arquivo pela metade, e, se um dia
  alguém ligar `journal_mode=WAL`, passa a copiar sem os dados que ainda estão no
  `-wal`. É a armadilha que o `CLAUDE.md` documenta.
- **O destino fica em OUTRO DISCO FÍSICO** (`/media/HDD-Storage`, o `/dev/sda`),
  não no NVMe onde vive o banco. Backup no mesmo disco protege contra engano e
  corrupção, não contra o disco morrer — que é justamente o cenário que apaga
  tudo de uma vez.
- **A cópia é verificada antes de contar como boa**: `PRAGMA integrity_check` e a
  contagem de chamados. Backup que ninguém abre é fé, não backup. Se a
  verificação falhar, o arquivo ruim é descartado e a rotação NÃO roda — melhor
  ficar com backups velhos e um erro no log do que trocar bons por lixo.

Roda em laço no container `otrs_backup` (ver `docker-compose.yml`); nada de cron
no host, que num sistema de raiz imutável some numa atualização.

    python scripts/backup_historico.py            # uma vez
    python scripts/backup_historico.py --laco     # a cada OTRS_BACKUP_INTERVALO_H
"""
import json
import logging
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

FUSO_BRASIL = timezone(timedelta(hours=-3))

ORIGEM = os.getenv("OTRS_BACKUP_ORIGEM", "/app/logs/historico.db")
DESTINO = os.getenv("OTRS_BACKUP_DESTINO", "/backups")
MANTER = int(os.getenv("OTRS_BACKUP_MANTER", "14"))
INTERVALO_H = int(os.getenv("OTRS_BACKUP_INTERVALO_H", "24"))

PREFIXO = "historico-"
SUFIXO = ".db"
MARCADOR = "ultimo-backup.json"


def _agora():
    return datetime.now(FUSO_BRASIL)


# `with sqlite3.connect(...)` NÃO fecha a conexão — é gerenciador de TRANSAÇÃO,
# não de recurso. Sem o `close()` explícito o arquivo fica aberto, e aí o
# `os.replace` do parcial falha (no Windows, na hora; no Linux, calado, vazando
# descritor a cada rodada de um processo que vive para sempre).
def copiar(origem, destino):
    """Cópia consistente via API de backup do SQLite. Devolve o caminho gravado."""
    fonte = sqlite3.connect(f"file:{origem}?mode=ro", uri=True)
    try:
        copia = sqlite3.connect(destino)
        try:
            fonte.backup(copia)
        finally:
            copia.close()
    finally:
        fonte.close()
    return destino


def conferir(caminho):
    """Abre a cópia e prova que ela serve. Devolve (ok, mensagem, chamados)."""
    conn = None
    try:
        conn = sqlite3.connect(f"file:{caminho}?mode=ro", uri=True)
        estado = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if estado != "ok":
            return False, f"integrity_check devolveu {estado!r}", 0
        chamados = conn.execute("SELECT COUNT(*) FROM chamados").fetchone()[0]
        return True, "ok", chamados
    except Exception as e:
        return False, f"{type(e).__name__}: {e}", 0
    finally:
        if conn is not None:
            conn.close()


def rotacionar(destino_dir, manter):
    """Deixa só os `manter` backups mais recentes. Devolve quantos apagou."""
    arquivos = sorted(
        f for f in os.listdir(destino_dir)
        if f.startswith(PREFIXO) and f.endswith(SUFIXO)
    )
    sobrando = arquivos[:-manter] if manter > 0 else []
    for f in sobrando:
        os.remove(os.path.join(destino_dir, f))
    return len(sobrando)


def fazer_backup(origem=ORIGEM, destino_dir=DESTINO, manter=MANTER):
    """Um backup completo: copia, confere, rotaciona e carimba.

    Levanta exceção quando não dá para confiar no resultado — quem chama decide
    se registra e segue (o laço) ou se falha (um teste).
    """
    if not os.path.isfile(origem):
        raise FileNotFoundError(f"banco de origem não existe: {origem}")
    os.makedirs(destino_dir, exist_ok=True)

    carimbo = _agora().strftime("%Y%m%d-%H%M%S")
    # `.parcial` até estar verificado: assim uma queda no meio nunca deixa um
    # arquivo com nome de backup bom, que a rotação depois preservaria.
    parcial = os.path.join(destino_dir, f"{PREFIXO}{carimbo}{SUFIXO}.parcial")
    final = os.path.join(destino_dir, f"{PREFIXO}{carimbo}{SUFIXO}")

    copiar(origem, parcial)
    ok, motivo, chamados = conferir(parcial)
    if not ok:
        os.remove(parcial)
        raise RuntimeError(f"a cópia não passou na verificação ({motivo})")

    os.replace(parcial, final)
    removidos = rotacionar(destino_dir, manter)
    tamanho = os.path.getsize(final)

    resumo = {
        "quando": _agora().isoformat(timespec="seconds"),
        "arquivo": os.path.basename(final),
        "bytes": tamanho,
        "chamados": chamados,
        "antigos_removidos": removidos,
    }
    with open(os.path.join(destino_dir, MARCADOR), "w", encoding="utf-8") as fh:
        json.dump(resumo, fh, ensure_ascii=False, indent=2)
    return resumo


def _uma_vez():
    try:
        r = fazer_backup()
        logger.info(
            f"[backup] {r['arquivo']} · {r['chamados']} chamados · "
            f"{r['bytes'] / 1024:.0f} KB · {r['antigos_removidos']} antigos removidos"
        )
        return True
    except Exception:
        # Não propaga: no laço, uma falha de hoje não pode matar o backup de
        # amanhã. O traceback vai para o `docker logs otrs_backup`.
        logger.exception("[backup] FALHOU")
        return False


def main():
    logging.basicConfig(
        level=logging.INFO, stream=sys.stdout,
        format="%(asctime)s - %(levelname)s - %(message)s",
    )
    logger.info(
        f"[backup] origem={ORIGEM} destino={DESTINO} manter={MANTER} "
        f"intervalo={INTERVALO_H}h"
    )
    if "--laco" not in sys.argv:
        return 0 if _uma_vez() else 1
    while True:
        _uma_vez()
        time.sleep(INTERVALO_H * 3600)


if __name__ == "__main__":
    raise SystemExit(main())
