# -*- coding: utf-8 -*-
"""O pull do backup não espelha uma origem esvaziada.

O `rsync --delete` espelha a rotação da VPS. Se a pasta de backups de lá for
esvaziada (volume remontado vazio, rotação com defeito), espelhar apagaria a
cópia boa do ZimaOS na rodada seguinte — justo a cópia que existe para o dia em
que a VPS some.

O script roda DE VERDADE aqui, com `rsync` e `docker` de mentira no PATH.
"""
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
SCRIPT = RAIZ / "scripts" / "pull_backup_vps.sh"
SH = shutil.which("sh")

pytestmark = pytest.mark.skipif(SH is None, reason="sem `sh` neste ambiente")

RSYNC_FALSO = """#!/bin/sh
case "$*" in
  *--list-only*)
    [ -n "$FALHAR_LISTA" ] && exit 1
    cat "$LISTA_FALSA"; exit 0 ;;
esac
echo "$*" >> "$LOG_RSYNC"
exit 0
"""
DOCKER_FALSO = "#!/bin/sh\necho '  1 arquivo(s), 0 com problema'\nexit 0\n"


def _linha(nome):
    return f"-rw-r--r--      3,145,728 2026/11/05 08:59:39 {nome}"


@pytest.fixture
def rodar(tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for nome, corpo in (("rsync", RSYNC_FALSO), ("docker", DOCKER_FALSO)):
        arquivo = bin_ / nome
        arquivo.write_text(corpo, encoding="utf-8", newline="\n")
        arquivo.chmod(arquivo.stat().st_mode | stat.S_IEXEC)

    def _rodar(na_origem, falhar_lista=False, **env_extra):
        lista = tmp_path / "lista.txt"
        lista.write_text("\n".join(
            ["drwxr-xr-x          4,096 2026/11/05 08:59:39 ."] + na_origem) + "\n",
            encoding="utf-8")
        log = tmp_path / "rsync.log"
        log.write_text("", encoding="utf-8")
        env = {
            **os.environ,
            "PATH": f"{bin_}{os.pathsep}{os.environ['PATH']}",
            "LISTA_FALSA": str(lista), "LOG_RSYNC": str(log),
            "OTRS_VPS_DESTINO": str(tmp_path / "destino"),
            "OTRS_VPS_CHAVE": "chave-falsa",
            "OTRS_PUSH_URL_ARQ": str(tmp_path / "sem-url"),
            **env_extra,
        }
        if falhar_lista:
            env["FALHAR_LISTA"] = "1"
        proc = subprocess.run([SH, str(SCRIPT)], env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace")
        return proc, log.read_text(encoding="utf-8").splitlines()

    return _rodar


def _dbs(n):
    return [_linha(f"historico-202611{i:02d}-085939.db") for i in range(1, n + 1)]


def test_origem_normal_espelha_com_delete(rodar):
    proc, chamadas = rodar(_dbs(14))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(chamadas) == 1 and "--delete" in chamadas[0]


@pytest.mark.parametrize("quantos", [0, 1, 3, 6])
def test_origem_esvaziada_nao_apaga_nada_do_destino(rodar, quantos):
    """Abaixo de metade do que a VPS guarda, o espelho NÃO apaga."""
    proc, chamadas = rodar(_dbs(quantos))

    assert all("--delete" not in c for c in chamadas), chamadas
    assert proc.returncode != 0, "a rodada tem de falhar: a origem está anormal"
    assert "NADA sera apagado" in proc.stdout
    assert "Kuma avisado" not in proc.stdout, "não pode atestar uma cópia nova"


def test_o_que_houver_de_novo_ainda_e_trazido(rodar):
    """Sem --delete não quer dizer sem copiar: o que chegou de bom é guardado."""
    _, chamadas = rodar(_dbs(3))

    assert len(chamadas) == 1, "esperava uma cópia, sem --delete"


def test_o_limite_e_configuravel(rodar):
    _, chamadas = rodar(_dbs(3), OTRS_VPS_MINIMO_NA_ORIGEM="3")

    assert "--delete" in chamadas[0]


def test_diretorio_e_resto_nao_contam_como_backup(rodar):
    """Só arquivo `.db` vale: um `.parcial` ou uma pasta não seguram o limite.

    5 reais + 3 restos = 8, acima do mínimo (7): se algum resto fosse contado,
    o espelho voltaria a apagar. Com 5 de verdade ele não pode.
    """
    lixo = [_linha("historico-20261105-085939.db.parcial"),
            _linha("historico-20261104-085939.db.parcial"),
            "drwxr-xr-x          4,096 2026/11/05 08:59:39 velhos.db",
            _linha("notas.txt")]

    _, chamadas = rodar(_dbs(5) + lixo)

    assert all("--delete" not in c for c in chamadas)


def test_sem_conseguir_listar_a_origem_nada_e_puxado(rodar):
    """Sem a lista não se sabe se é seguro apagar — e a rodada falha."""
    proc, chamadas = rodar(_dbs(14), falhar_lista=True)

    assert proc.returncode != 0
    assert chamadas == []
