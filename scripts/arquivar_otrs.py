"""Arquiva tudo o que passou pelo OTRS e tira das telas (02/12/2026).

Pedido do dono: o acesso ao OTRS acabou (v1.66.0), a Uai Telecom começou pelo
FlowISP (v1.67.0), e as telas deviam recomeçar do zero para ela — com o
trabalho feito para a OnNet e a Sempre SALVO, não perdido.

Por padrão é ENSAIO: conta o que sairia e não toca em nada. Com `--aplicar`:

1. faz um backup normal, verificado (o mesmo `fazer_backup()` do laço);
2. copia esse backup para `otrs-arquivado-<carimbo>.db`, FORA da rotação de 14
   dias — senão a cópia completa sumiria em duas semanas;
3. escreve o arquivo morto `otrs-arquivado-<carimbo>.jsonl` (uma linha por
   registro, com a tabela) e duas planilhas `.csv`, com `fsync`, ANTES de
   apagar qualquer coisa — a mesma ordem de `podar_historico()`;
4. apaga numa transação só: chamados, agendamentos, avisos de WhatsApp,
   fechamentos, leituras de resposta e pedidos de alteração do OTRS;
5. refaz a linha de base do backup. Sem isto, o backup da madrugada veria o
   banco encolher de ~280 para 1 chamado, guardaria a cópia como SUSPEITA e o
   `/saude` responderia 503 — o alarme existe para banco esvaziado por engano,
   e este é esvaziado de propósito. O próprio `fazer_backup()` manda fazer
   assim: apagar o marcador e rodar de novo.

Recusa se houver trabalho do OTRS em aberto (agendamento na fila ou em
execução, fechamento ou leitura de resposta pendente): arquivar um deles o
tiraria da vista sem ele ter acabado.

Roda dentro do container de backup, que é o único com o disco dos backups:

    docker exec -i -w /app otrs_backup python scripts/arquivar_otrs.py
    docker exec -i -w /app otrs_backup python scripts/arquivar_otrs.py --aplicar
"""
import argparse
import csv
import importlib.util
import json
import os
import shutil
import sqlite3
import sys

try:                                   # importado pelos testes
    from scripts import backup_historico as bkp
except ImportError:                    # rodado como `python scripts/arquivar_otrs.py`
    import backup_historico as bkp


def _carregar_destinos():
    """`core/destinos.py` SEM importar o pacote `core`.

    A regra empresa → destino mora lá e não pode ganhar cópia aqui. Importar
    `core` inteiro traria o Selenium e criaria pastas; o módulo de destinos só
    depende de `json`, então se carrega pelo caminho do arquivo.
    """
    caminho = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "core", "destinos.py")
    spec = importlib.util.spec_from_file_location("_destinos_arquivar", caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


_destinos = _carregar_destinos()

PREFIXO = "otrs-arquivado-"
# Status em que o trabalho ainda não acabou. Os valores são os do `core`
# (AG_PENDENTE/AG_REVISAO/AG_EXECUTANDO e os de fechamento/resposta).
AG_ABERTOS = ("pendente", "revisao", "executando")
PEDIDOS_ABERTOS = ("pendente", "executando")


def _linhas(conn, sql, args=()):
    return [dict(r) for r in conn.execute(sql, args)]


def _tabelas(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def selecionar(conn):
    """O que sai, por tabela: `{tabela: [registros]}`. Não altera nada."""
    conn.row_factory = sqlite3.Row
    existentes = _tabelas(conn)
    sai = {}
    sai["chamados"] = _linhas(
        conn, "SELECT * FROM chamados WHERE COALESCE(destino, '') != ?",
        (_destinos.DESTINO_FLOWISP,))
    sai["agendamentos"] = [
        a for a in _linhas(conn, "SELECT * FROM agendamentos")
        if _destinos.destino_do_agendamento(a) == _destinos.DESTINO_OTRS]
    ids_ag = {a["id"] for a in sai["agendamentos"]}
    # Avisos de WhatsApp: só existem para chamados do OTRS (a Uai não avisa),
    # mas o critério é o vínculo, não essa suposição — sai o aviso cujo
    # chamado não continua no banco.
    ficam = set()
    for c in _linhas(conn, "SELECT chamado_pai, chamado_filho FROM chamados "
                           "WHERE COALESCE(destino, '') = ?", (_destinos.DESTINO_FLOWISP,)):
        ficam.update(x for x in (c["chamado_pai"], c["chamado_filho"]) if x)
    if "notificacoes_enviadas" in existentes:
        sai["notificacoes_enviadas"] = [
            n for n in _linhas(conn, "SELECT * FROM notificacoes_enviadas")
            if (n.get("chamado") or "") not in ficam]
    # Fechamento e leitura de resposta são do OTRS por construção (v1.63.0).
    for t in ("fechamentos", "respostas_filho"):
        if t in existentes:
            sai[t] = _linhas(conn, f"SELECT * FROM {t}")
    if "pedidos_alteracao" in existentes:
        sai["pedidos_alteracao"] = [
            p for p in _linhas(conn, "SELECT * FROM pedidos_alteracao") if p["ag_id"] in ids_ag]
    return sai


def impedimentos(sai):
    """Por que NÃO arquivar agora (lista vazia = pode)."""
    motivos = []
    abertos = [a["id"] for a in sai.get("agendamentos", []) if a["status"] in AG_ABERTOS]
    if abertos:
        motivos.append(f"agendamento(s) do OTRS ainda abertos: {abertos}")
    for t in ("fechamentos", "respostas_filho", "pedidos_alteracao"):
        vivos = [r for r in sai.get(t, []) if r.get("status") in PEDIDOS_ABERTOS]
        if vivos:
            motivos.append(f"{len(vivos)} registro(s) ainda em andamento em {t}")
    return motivos


def _gravar_csv(caminho, registros, colunas):
    # `utf-8-sig` e `;`: é o que o Excel em português abre sem mexer em nada.
    with open(caminho, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(colunas)
        for r in registros:
            w.writerow([r.get(c) if r.get(c) is not None else "" for c in colunas])
        fh.flush()
        os.fsync(fh.fileno())


def _csv_agendamentos(registros):
    """Agendamentos com empresa e cidade à vista: o `dados_json` sozinho é
    ilegível numa planilha."""
    saida = []
    for a in registros:
        try:
            d = json.loads(a.get("dados_json") or "{}") or {}
        except ValueError:
            d = {}
        saida.append({**a, "empresa": d.get("empresa"), "cidade": d.get("cidade"),
                      "assunto": d.get("assunto")})
    return saida


def arquivar(db, destino_dir, aplicar=False, manter=bkp.MANTER):
    """Ensaio (padrão) ou arquivamento. Devolve um resumo; levanta se recusar."""
    conn = sqlite3.connect(db)
    try:
        sai = selecionar(conn)
    finally:
        conn.close()
    contagem = {t: len(v) for t, v in sai.items()}
    motivos = impedimentos(sai)
    if motivos:
        raise RuntimeError("Não arquivei nada: " + "; ".join(motivos))
    if not aplicar:
        return {"ensaio": True, "sairia": contagem}

    os.makedirs(destino_dir, exist_ok=True)
    # 1-2. Backup verificado, e uma cópia dele fora da rotação.
    antes = bkp.fazer_backup(db, destino_dir, manter)
    carimbo = bkp._agora().strftime("%Y%m%d-%H%M%S")
    base = os.path.join(destino_dir, f"{PREFIXO}{carimbo}")
    shutil.copy2(os.path.join(destino_dir, antes["arquivo"]), base + ".db")
    ok, motivo, _ = bkp.conferir(base + ".db")
    if not ok:
        raise RuntimeError(f"A cópia completa não passou na verificação ({motivo}); nada apagado.")

    # 3. Arquivo morto e planilhas ANTES de apagar.
    with open(base + ".jsonl", "w", encoding="utf-8") as fh:
        for tabela, registros in sai.items():
            for r in registros:
                fh.write(json.dumps({"tabela": tabela, "registro": r}, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    _gravar_csv(base + "-chamados.csv", sai["chamados"],
                ["data_criacao", "assunto", "chamado_pai", "status_pai", "chamado_filho",
                 "status_filho", "estado_pai", "estado_filho"])
    _gravar_csv(base + "-agendamentos.csv", _csv_agendamentos(sai["agendamentos"]),
                ["id", "empresa", "cidade", "assunto", "status", "executar_em",
                 "executado_em", "chamado_pai", "chamado_filho", "criado_por", "ultimo_erro"])

    # 4. Uma transação só: ou sai tudo, ou nada.
    conn = sqlite3.connect(db)
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.executemany("DELETE FROM chamados WHERE id = ?",
                             [(r["id"],) for r in sai["chamados"]])
            conn.executemany("DELETE FROM agendamentos WHERE id = ?",
                             [(r["id"],) for r in sai["agendamentos"]])
            if "notificacoes_enviadas" in sai:
                conn.executemany("DELETE FROM notificacoes_enviadas WHERE id = ?",
                                 [(r["id"],) for r in sai["notificacoes_enviadas"]])
            if "fechamentos" in sai:
                conn.executemany("DELETE FROM fechamentos WHERE id = ?",
                                 [(r["id"],) for r in sai["fechamentos"]])
            if "respostas_filho" in sai:
                conn.executemany("DELETE FROM respostas_filho WHERE chamado_filho = ?",
                                 [(r["chamado_filho"],) for r in sai["respostas_filho"]])
            if "pedidos_alteracao" in sai:
                conn.executemany("DELETE FROM pedidos_alteracao WHERE id = ?",
                                 [(r["id"],) for r in sai["pedidos_alteracao"]])
    finally:
        conn.close()

    # 5. Nova linha de base: o banco menor é o certo.
    bkp._apagar_marcador(bkp.MARCADOR, destino_dir, db)
    depois = bkp.fazer_backup(db, destino_dir, manter)
    return {"ensaio": False, "arquivado": contagem, "copia": base + ".db",
            "arquivo_morto": base + ".jsonl",
            "planilhas": [base + "-chamados.csv", base + "-agendamentos.csv"],
            "tabelas_depois": depois["tabelas"]}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--aplicar", action="store_true", help="arquiva de verdade (sem isto, só ensaia)")
    p.add_argument("--db", default=bkp.ORIGEM)
    p.add_argument("--destino", default=bkp.DESTINO)
    a = p.parse_args(argv)
    try:
        resumo = arquivar(a.db, a.destino, aplicar=a.aplicar)
    except RuntimeError as e:
        print(f"RECUSADO: {e}")
        return 1
    print(json.dumps(resumo, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
