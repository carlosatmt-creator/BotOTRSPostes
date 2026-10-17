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

# Retenção do histórico. 36 meses medindo o volume real de agosto/2026: ~60
# solicitações por mês, ou seja, o banco guarda ~2.200 e o arquivo morto fica
# com o resto. NÃO é para economizar disco — 5.000 registros dão 3,4 MB, e
# SQLite não sente isso: é para a tela, que carrega o histórico inteiro para os
# contadores e os filtros valerem sobre tudo.
#
# `0` desliga a poda. Quem aumentar o número não perde nada; quem diminuir
# também não, porque nada é apagado sem antes ir para o arquivo morto.
HISTORICO_MESES = int(os.getenv("OTRS_HISTORICO_MESES", "36"))

PREFIXO = "historico-"
SUFIXO = ".db"
PARCIAL = ".parcial"
MARCADOR = "ultimo-backup.json"
ARQUIVO_MORTO = "historico-arquivado.jsonl"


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
    """Deixa só os `manter` backups mais recentes. Devolve quantos apagou.

    Só enxerga arquivo terminado em `.db`: o `.parcial` de uma cópia em
    andamento não pode contar como backup bom nem ser apagado por engano.
    Quem limpa parcial abandonado é `_limpar_parciais()`.
    """
    arquivos = sorted(
        f for f in os.listdir(destino_dir)
        if f.startswith(PREFIXO) and f.endswith(SUFIXO)
    )
    sobrando = arquivos[:-manter] if manter > 0 else []
    for f in sobrando:
        os.remove(os.path.join(destino_dir, f))
    return len(sobrando)


def _limpar_parciais(destino_dir):
    """Apaga `.parcial` deixados por rodadas que morreram no meio da cópia.

    Existe porque o `.parcial` era um vazamento de disco silencioso: se
    `copiar()` levantasse (disco do backup cheio, banco de origem travado, o
    container morto no meio), o arquivo ficava lá — do TAMANHO DO BANCO
    INTEIRO — e nunca era removido, porque `rotacionar()` só olha para `.db`.
    Uma rodada por dia, um resto por dia, para sempre.

    Num projeto cuja história começa com "um log encheu o disco e derrubou os
    outros serviços do host", deixar o processo de backup ser a próxima causa
    de disco cheio seria uma ironia cara. Nunca levanta: o backup de hoje é
    mais importante que a faxina.
    """
    removidos = 0
    try:
        for nome in os.listdir(destino_dir):
            if not (nome.startswith(PREFIXO) and nome.endswith(PARCIAL)):
                continue
            try:
                os.remove(os.path.join(destino_dir, nome))
                removidos += 1
            except OSError:
                continue
    except OSError:
        return 0
    if removidos:
        logger.warning(
            f"[backup] {removidos} cópia(s) parcial(is) de rodadas anteriores "
            f"removida(s) de {destino_dir}"
        )
    return removidos


def _data_do_registro(data_criacao):
    """`31/07/2026 09:12:00` → date. Devolve None se o carimbo não servir.

    O histórico grava a data em formato de EXIBIÇÃO. Comparar como texto daria
    errado ("31/07" > "04/08"), então a conversão é linha a linha — a mesma
    razão de `verificacao_mais_recente()` fazer assim no núcleo.
    """
    try:
        return datetime.strptime((data_criacao or "").strip()[:10], "%d/%m/%Y").date()
    except ValueError:
        return None


def _gravar_json_atomico(caminho, dados):
    """Temporário único + fsync + `os.replace`.

    O marcador é lido pelo `/saude` de OUTRO container; gravado com
    `open(..., "w")` ele ficava vazio por um instante, e quem lesse ali via
    "backup ilegível" — 503 por backup atrasado logo depois de um backup bom.
    Local, e não o `core.arquivos`, porque este script roda solto, sem `core`
    no caminho de import.
    """
    temporario = f"{caminho}.{os.getpid()}.{time.time_ns()}.tmp"
    try:
        with open(temporario, "w", encoding="utf-8") as fh:
            json.dump(dados, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temporario, caminho)
    except Exception:
        try:
            os.remove(temporario)
        except OSError:
            pass
        raise


def podar_historico(origem, destino_dir, meses=HISTORICO_MESES):
    """Move solicitações antigas do banco para um arquivo morto em JSONL.

    Três regras, e cada uma existe por um motivo:

    - **Roda depois de um backup verificado**, nunca antes. Apagar linha sem ter
      a cópia do dia conferida é apostar.
    - **Escreve o arquivo morto ANTES de apagar**, com `flush` + `fsync`. O
      JSONL fica no disco dos backups e é `append`: nada some, nem numa queda
      no meio da operação (no pior caso um registro aparece duas vezes lá).
    - **Nunca poda solicitação com chamado ainda ABERTO**, por mais velha que
      seja. Um chamado aberto continua sendo consultado no OTRS pelo executor;
      tirá-lo do banco o faria parar de ser verificado calado — que é
      exatamente o tipo de falha silenciosa que este projeto evita.

    Devolve o número de solicitações arquivadas.
    """
    if meses <= 0:
        return 0

    limite = _agora().date() - timedelta(days=int(meses * 30.44))
    conn = sqlite3.connect(origem)
    try:
        conn.row_factory = sqlite3.Row
        candidatos = [
            dict(linha) for linha in conn.execute(
                # Cada lado: sem número, ou FECHADO. Até 17/10/2026 era
                # "diferente de Aberto", e isso podava `Desconhecido` (leitura
                # que falhou) e NULL — chamados que `numeros_para_verificar()`
                # ainda consulta, e que deixariam de ser vistos calados.
                "SELECT rowid AS _rowid, * FROM chamados"
                " WHERE (COALESCE(chamado_pai,'') = '' OR status_pai = 'Fechado')"
                "   AND (COALESCE(chamado_filho,'') = '' OR status_filho = 'Fechado')"
            )
        ]
        velhos = []
        for reg in candidatos:
            data = _data_do_registro(reg.get("data_criacao"))
            # Carimbo ilegível fica no banco: na dúvida, não apaga.
            if data is not None and data < limite:
                velhos.append(reg)
        if not velhos:
            return 0

        caminho = os.path.join(destino_dir, ARQUIVO_MORTO)
        with open(caminho, "a", encoding="utf-8") as fh:
            for reg in velhos:
                registro = {k: v for k, v in reg.items() if k != "_rowid"}
                registro["arquivado_em"] = _agora().isoformat(timespec="seconds")
                fh.write(json.dumps(registro, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())

        conn.executemany("DELETE FROM chamados WHERE rowid = ?",
                         [(reg["_rowid"],) for reg in velhos])
        conn.commit()
        return len(velhos)
    finally:
        conn.close()


def fazer_backup(origem=ORIGEM, destino_dir=DESTINO, manter=MANTER):
    """Um backup completo: copia, confere, rotaciona e carimba.

    Levanta exceção quando não dá para confiar no resultado — quem chama decide
    se registra e segue (o laço) ou se falha (um teste).
    """
    if not os.path.isfile(origem):
        raise FileNotFoundError(f"banco de origem não existe: {origem}")
    os.makedirs(destino_dir, exist_ok=True)

    # Antes de escrever mais um: resto de rodada anterior não pode acumular.
    _limpar_parciais(destino_dir)

    carimbo = _agora().strftime("%Y%m%d-%H%M%S")
    # `.parcial` até estar verificado: assim uma queda no meio nunca deixa um
    # arquivo com nome de backup bom, que a rotação depois preservaria.
    parcial = os.path.join(destino_dir, f"{PREFIXO}{carimbo}{SUFIXO}{PARCIAL}")
    final = os.path.join(destino_dir, f"{PREFIXO}{carimbo}{SUFIXO}")

    # O `try` cobre a CÓPIA também, não só a verificação: antes, uma falha
    # dentro de `copiar()` (o caso mais provável — é ela que escreve os
    # megabytes) escapava sem apagar nada e deixava o parcial no disco.
    try:
        copiar(origem, parcial)
        ok, motivo, chamados = conferir(parcial)
        if not ok:
            raise RuntimeError(f"a cópia não passou na verificação ({motivo})")
    except Exception:
        try:
            os.remove(parcial)
        except OSError:
            pass
        raise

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
    # O marcador é gravado em DOIS lugares, e não é redundância: a pasta dos
    # backups é para quem olha o disco, e a pasta do banco é a única que os
    # outros containers veem — é de lá que o `/saude` lê para alarmar backup
    # atrasado. O disco dos backups só é montado neste container.
    for pasta in {destino_dir, os.path.dirname(os.path.abspath(origem))}:
        try:
            _gravar_json_atomico(os.path.join(pasta, MARCADOR), resumo)
        except OSError:
            logger.warning(f"[backup] não consegui gravar o marcador em {pasta}")
    return resumo


def _uma_vez():
    try:
        r = fazer_backup()
        logger.info(
            f"[backup] {r['arquivo']} · {r['chamados']} chamados · "
            f"{r['bytes'] / 1024:.0f} KB · {r['antigos_removidos']} antigos removidos"
        )
    except Exception:
        # Não propaga: no laço, uma falha de hoje não pode matar o backup de
        # amanhã. O traceback vai para o `docker logs otrs_backup`.
        logger.exception("[backup] FALHOU")
        return False

    # A poda vem DEPOIS, e só com o backup do dia já verificado: se ela falhar,
    # o pior que acontece é o banco seguir com registro velho.
    #
    # Em `try` PRÓPRIO porque era isso que a frase acima prometia e o código
    # não fazia: com as duas no mesmo bloco, uma poda que falhasse era logada
    # como "[backup] FALHOU" — e quem lesse `docker logs otrs_backup` iria
    # caçar um problema de backup que não existe, com a cópia do dia já
    # gravada e verificada em disco. O `/saude`, que lê o marcador, diria (com
    # razão) que o backup está em dia, e os dois pareceriam discordar.
    try:
        arquivados = podar_historico(ORIGEM, DESTINO)
        if arquivados:
            logger.info(
                f"[backup] {arquivados} solicitações com mais de "
                f"{HISTORICO_MESES} meses foram para {ARQUIVO_MORTO}"
            )
    except Exception:
        logger.exception("[backup] a PODA falhou (o backup do dia está gravado e verificado)")
    return True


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
