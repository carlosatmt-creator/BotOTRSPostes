"""Backup do histórico.

O que estes testes protegem, e por quê: um backup que ninguém abre é fé, não
backup. Aqui a cópia é sempre aberta e lida — é o mesmo que o script faz antes
de considerar o backup bom.
"""
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import backup_historico as bkp  # noqa: E402


@pytest.fixture
def banco(tmp_path):
    """Um `historico.db` de mentira, com a tabela que o script confere."""
    caminho = tmp_path / "historico.db"
    with sqlite3.connect(caminho) as conn:
        conn.execute("CREATE TABLE chamados (id INTEGER PRIMARY KEY, assunto TEXT)")
        conn.executemany("INSERT INTO chamados (assunto) VALUES (?)",
                         [(f"Troca de postes {n}",) for n in range(7)])
    return caminho


def test_a_copia_abre_e_traz_os_mesmos_dados(banco, tmp_path):
    destino = tmp_path / "backups"
    resumo = bkp.fazer_backup(str(banco), str(destino))

    copia = destino / resumo["arquivo"]
    assert copia.is_file()
    assert resumo["chamados"] == 7

    with sqlite3.connect(copia) as conn:
        assert conn.execute("SELECT COUNT(*) FROM chamados").fetchone()[0] == 7


def test_backup_com_escrita_em_curso_nao_sai_pela_metade(banco, tmp_path):
    """É o motivo de usar a API de backup do SQLite em vez de `cp`.

    São três processos escrevendo no mesmo arquivo em produção. Com uma
    transação aberta no meio, a cópia tem que refletir o último estado
    CONFIRMADO — nunca a escrita pela metade.
    """
    conn = sqlite3.connect(banco)
    conn.execute("BEGIN")
    conn.execute("INSERT INTO chamados (assunto) VALUES ('nao confirmado')")
    try:
        resumo = bkp.fazer_backup(str(banco), str(tmp_path / "backups"))
    finally:
        conn.rollback()
        conn.close()

    assert resumo["chamados"] == 7, "a linha não confirmada não podia entrar"


def test_rotacao_deixa_so_os_mais_recentes(banco, tmp_path):
    destino = tmp_path / "backups"
    destino.mkdir()
    # Backups velhos, com nomes que ordenam como os de verdade (carimbo ISO).
    for dia in range(1, 6):
        (destino / f"{bkp.PREFIXO}2026010{dia}-030000{bkp.SUFIXO}").write_bytes(b"x")

    resumo = bkp.fazer_backup(str(banco), str(destino), manter=3)

    restantes = sorted(f for f in os.listdir(destino) if f.startswith(bkp.PREFIXO))
    assert len(restantes) == 3
    assert resumo["arquivo"] in restantes, "o backup recém-criado nunca pode ser o apagado"
    assert restantes[0] == f"{bkp.PREFIXO}20260104-030000{bkp.SUFIXO}", "apagou do mais velho"


def test_copia_ruim_e_descartada_e_nao_dispara_rotacao(banco, tmp_path, monkeypatch):
    """O caso que separa backup de teatro de backup.

    Se a verificação falhar, o pior desfecho possível é a rotação rodar assim
    mesmo: os backups BONS de ontem seriam apagados para dar lugar ao arquivo
    ruim de hoje. Aqui a falha tem que deixar tudo como estava.
    """
    destino = tmp_path / "backups"
    destino.mkdir()
    bom = destino / f"{bkp.PREFIXO}20260101-030000{bkp.SUFIXO}"
    bom.write_bytes(b"backup bom de ontem")

    monkeypatch.setattr(bkp, "conferir", lambda _c: (False, "banco corrompido", 0))
    with pytest.raises(RuntimeError, match="verificação"):
        bkp.fazer_backup(str(banco), str(destino), manter=1)

    assert bom.is_file(), "o backup bom não podia ser apagado por causa de um ruim"
    assert not [f for f in os.listdir(destino) if f.endswith(".parcial")], \
        "o arquivo parcial tinha que ser removido"
    assert len(os.listdir(destino)) == 1, "nenhum arquivo novo podia sobrar"


def test_sem_banco_de_origem_falha_alto(tmp_path):
    """Silêncio aqui viraria 'o backup roda todo dia' com pasta vazia."""
    with pytest.raises(FileNotFoundError):
        bkp.fazer_backup(str(tmp_path / "nao-existe.db"), str(tmp_path / "backups"))


def test_marcador_diz_quando_foi_o_ultimo(banco, tmp_path):
    """Carimbo que um `/saude` pode ler depois para alarmar backup atrasado."""
    import json

    destino = tmp_path / "backups"
    bkp.fazer_backup(str(banco), str(destino))

    marcador = json.loads((destino / bkp.MARCADOR).read_text(encoding="utf-8"))
    assert marcador["chamados"] == 7
    assert marcador["quando"].startswith("20")
    assert marcador["arquivo"].startswith(bkp.PREFIXO)


# ---------------------------------------------------------------- retenção
@pytest.fixture
def banco_com_idades(tmp_path):
    """Histórico com registros de várias épocas, fechados e abertos."""
    from datetime import timedelta

    caminho = tmp_path / "historico.db"
    hoje = bkp._agora().date()
    linhas = [
        # (assunto, dias atrás, status_pai, status_filho)
        ("recente fechado", 10, "Fechado", "Fechado"),
        ("antigo fechado", 40 * 30, "Fechado", "Fechado"),
        ("antigo ainda aberto", 40 * 30, "Fechado", "Aberto"),
        ("antiquissimo fechado", 60 * 30, "Fechado", "Fechado"),
    ]
    with sqlite3.connect(caminho) as conn:
        conn.execute(
            "CREATE TABLE chamados (id INTEGER PRIMARY KEY, data_criacao TEXT,"
            " assunto TEXT, chamado_pai TEXT, chamado_filho TEXT,"
            " status_pai TEXT, status_filho TEXT)"
        )
        for assunto, dias, pai, filho in linhas:
            data = (hoje - timedelta(days=dias)).strftime("%d/%m/%Y") + " 09:00:00"
            conn.execute(
                "INSERT INTO chamados (data_criacao, assunto, chamado_pai,"
                " chamado_filho, status_pai, status_filho) VALUES (?,?,?,?,?,?)",
                (data, assunto, "111", "222", pai, filho))
    return caminho


def _assuntos(caminho):
    with sqlite3.connect(caminho) as conn:
        return sorted(a for (a,) in conn.execute("SELECT assunto FROM chamados"))


def test_poda_arquiva_antes_de_apagar(banco_com_idades, tmp_path):
    """Nada é apagado sem estar no arquivo morto — é o que torna a poda segura."""
    import json

    destino = tmp_path / "backups"
    destino.mkdir()

    arquivados = bkp.podar_historico(str(banco_com_idades), str(destino), meses=36)

    assert arquivados == 2, "os dois fechados com mais de 36 meses"
    assert _assuntos(banco_com_idades) == ["antigo ainda aberto", "recente fechado"]

    linhas = [json.loads(l) for l in
              (destino / bkp.ARQUIVO_MORTO).read_text(encoding="utf-8").splitlines()]
    assert sorted(l["assunto"] for l in linhas) == ["antigo fechado", "antiquissimo fechado"]
    assert all(l["arquivado_em"] for l in linhas), "sem carimbo não dá para auditar"


def test_poda_nunca_toca_chamado_aberto(banco_com_idades, tmp_path):
    """Um chamado aberto some da consulta de status se sair do banco.

    É falha silenciosa: ninguém percebe uma verificação que deixou de
    acontecer. Por isso a idade sozinha nunca basta para apagar.
    """
    destino = tmp_path / "backups"
    destino.mkdir()

    bkp.podar_historico(str(banco_com_idades), str(destino), meses=1)

    assert "antigo ainda aberto" in _assuntos(banco_com_idades)


def test_poda_desligada_nao_apaga_nada(banco_com_idades, tmp_path):
    destino = tmp_path / "backups"
    destino.mkdir()

    assert bkp.podar_historico(str(banco_com_idades), str(destino), meses=0) == 0
    assert len(_assuntos(banco_com_idades)) == 4


def test_o_script_de_backup_so_usa_a_biblioteca_padrao():
    """O container `otrs_backup` NÃO roda `pip install` — ver docker-compose.yml.

    É o único serviço sem instalação de dependências no arranque, de propósito:
    a rotina que protege o dado insubstituível não pode depender do PyPI estar
    de pé. O preço é que qualquer `import` de terceiro aqui só falha em
    produção, no arranque do container, e em silêncio para quem não olha o
    `docker logs` — o backup simplesmente para de acontecer, e a única pista
    aparece 24h depois, quando o `/saude` reclama do marcador velho.

    O job `dependencias-de-producao` do CI não cobre este caso: ele importa os
    três pontos de entrada dos serviços que instalam requisitos, e o backup não
    é um deles.
    """
    import ast
    import os
    import sys

    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    caminho = os.path.join(raiz, "scripts", "backup_historico.py")
    with open(caminho, encoding="utf-8") as fh:
        arvore = ast.parse(fh.read())

    importados = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            importados.update(a.name.split(".")[0] for a in no.names)
        elif isinstance(no, ast.ImportFrom) and no.module and no.level == 0:
            importados.add(no.module.split(".")[0])

    assert importados, "a leitura do script não achou import nenhum — varredura quebrada"
    de_fora = importados - sys.stdlib_module_names
    assert not de_fora, (
        f"scripts/backup_historico.py passou a importar {sorted(de_fora)}, que o container "
        "otrs_backup não instala: o backup diário pararia sem ninguém notar."
    )


def test_carimbo_ilegivel_fica_no_banco(tmp_path):
    """Na dúvida sobre a data, não apaga — o registro é insubstituível."""
    caminho = tmp_path / "historico.db"
    with sqlite3.connect(caminho) as conn:
        conn.execute(
            "CREATE TABLE chamados (id INTEGER PRIMARY KEY, data_criacao TEXT,"
            " assunto TEXT, chamado_pai TEXT, chamado_filho TEXT,"
            " status_pai TEXT, status_filho TEXT)")
        conn.execute("INSERT INTO chamados (data_criacao, assunto, chamado_pai, chamado_filho,"
                     " status_pai, status_filho) VALUES ('data estranha', 'sem data',"
                     " '1', '2', 'Fechado', 'Fechado')")

    destino = tmp_path / "backups"
    destino.mkdir()
    assert bkp.podar_historico(str(caminho), str(destino), meses=1) == 0
    assert _assuntos(caminho) == ["sem data"]


def test_poda_so_leva_o_que_esta_fechado_dos_dois_lados(tmp_path):
    """"Diferente de Aberto" podava `Desconhecido` (leitura que falhou) e NULL,
    que `numeros_para_verificar()` ainda consulta — sumiriam calados."""
    caminho = tmp_path / "historico.db"
    with sqlite3.connect(caminho) as conn:
        conn.execute(
            "CREATE TABLE chamados (id INTEGER PRIMARY KEY, data_criacao TEXT,"
            " assunto TEXT, chamado_pai TEXT, chamado_filho TEXT,"
            " status_pai TEXT, status_filho TEXT)")
        velho = "01/01/2020 10:00:00"
        conn.executemany(
            "INSERT INTO chamados (data_criacao, assunto, chamado_pai, chamado_filho,"
            " status_pai, status_filho) VALUES (?, ?, ?, ?, ?, ?)", [
                (velho, "fechado", "1", "2", "Fechado", "Fechado"),
                (velho, "sem filho", "3", None, "Fechado", None),
                (velho, "desconhecido", "4", "5", "Fechado", "Desconhecido"),
                (velho, "nunca lido", "6", "7", None, None),
            ])
    destino = tmp_path / "backups"
    destino.mkdir()

    assert bkp.podar_historico(str(caminho), str(destino), meses=1) == 2
    assert sorted(_assuntos(caminho)) == ["desconhecido", "nunca lido"]
