# -*- coding: utf-8 -*-
"""Restaura o `historico.db` de um backup — com ENSAIO por padrão.

Existia o backup e não existia o caminho de volta: o `deploy.sh` mandava
"RESTAURE o backup" sem dizer como, e o teste do backup usava um schema de
brinquedo. Restaurar na hora errada (com o executor vivo) ressuscita
agendamentos que estavam `executando` e abre chamado DUPLICADO, que não tem
desfazer — por isso o executor vivo é RECUSA, não aviso.

    python scripts/restaurar_backup.py                          # lista os backups
    python scripts/restaurar_backup.py historico-20261105-0859.db    # ENSAIO: só mostra
    python scripts/restaurar_backup.py historico-20261105-0859.db --aplicar
    python scripts/restaurar_backup.py ARQ --aplicar --com-complemento

Dentro do container de backup (que enxerga `/app` e `/backups`):

    docker stop otrs_executor                # obrigatório; o script recusa sem isso
    docker exec otrs_backup python scripts/restaurar_backup.py ARQ --aplicar
    docker start otrs_executor

O que `--aplicar` faz, nesta ordem, parando no primeiro problema:

1. confere a cópia (`integrity_check` e contagens) e RECUSA a `.suspeito`;
2. recusa se o executor está vivo ou há automação em andamento;
3. guarda o banco ATUAL como `historico.db.antes-restauracao-<carimbo>`, conferido;
4. restaura pela API de backup do SQLite (não `cp`: o arquivo pode ter dado
   confirmado ainda fora dele) e confere que as contagens batem com as da cópia;
5. com `--com-complemento`, devolve configs e fotos do `arquivos-<carimbo>.tar.gz`
   correspondente: o que já existe vira `.antes-restauracao-<carimbo>` (config)
   ou é mantido (foto), e nada que o pacote traga escapa da lista conhecida.

Aceita qualquer arquivo SQLite, inclusive o `historico.db.bak-v…` que o deploy faz.
"""
import argparse
import json
import os
import sqlite3
import tarfile
from datetime import datetime, timedelta, timezone

try:                                   # importado pelos testes
    from scripts import backup_historico as bkp
except ImportError:                    # rodado como `python scripts/restaurar_backup.py`
    import backup_historico as bkp

FUSO_BRASIL = timezone(timedelta(hours=-3))

ORIGEM = os.getenv("OTRS_BACKUP_ORIGEM", "/app/logs/historico.db")
DESTINO = os.getenv("OTRS_BACKUP_DESTINO", "/backups")

# O heartbeat é gravado a cada ciclo (~15s). Meio minuto de folga seria curto
# demais para um ciclo lento; dois minutos é "claramente vivo".
EXECUTOR_VIVO_S = 120
# Mesmo prazo de `AUTOMACAO_LOCK_TIMEOUT_MIN` em `core/seguranca.py`.
AUTOMACAO_VIVA_MIN = 15
ANEXOS = "agendamentos_anexos"
# Os nomes que o `core` grava em `logs/`. Escritos aqui porque o script roda solto,
# sem importar o `core` — e por isso há teste comparando com o código-fonte dele:
# renomear lá sem renomear aqui faria o script deixar de ver o executor vivo.
HEARTBEAT_ARQ = ".executor_heartbeat.json"
TRAVA_ARQ = ".automacao_em_andamento.json"


def _agora():
    return datetime.now(FUSO_BRASIL)


def _ler_json(caminho):
    try:
        with open(caminho, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def impedimentos(pasta_logs, agora=None):
    """Por que NÃO se pode restaurar agora (lista vazia = pode)."""
    agora = agora or _agora()
    motivos = []
    batida = _ler_json(os.path.join(pasta_logs, HEARTBEAT_ARQ)) or {}
    try:
        em = datetime.fromisoformat(batida["em"])
        em = em if em.tzinfo else em.replace(tzinfo=FUSO_BRASIL)
        if (agora - em).total_seconds() < EXECUTOR_VIVO_S:
            motivos.append("o executor está vivo (deu sinal há menos de "
                           f"{EXECUTOR_VIVO_S}s). Pare-o: docker stop otrs_executor")
    except (KeyError, ValueError, TypeError):
        pass
    trava = _ler_json(os.path.join(pasta_logs, TRAVA_ARQ)) or {}
    try:
        inicio = datetime.fromisoformat(trava["inicio"])
        inicio = inicio if inicio.tzinfo else inicio.replace(tzinfo=FUSO_BRASIL)
        if agora - inicio < timedelta(minutes=AUTOMACAO_VIVA_MIN):
            motivos.append(f"há automação em andamento ({trava.get('quem', '?')}): "
                           "um navegador está dirigindo o OTRS agora")
    except (KeyError, ValueError, TypeError):
        pass
    return motivos


def localizar(arquivo, destino_dir=DESTINO, pasta_logs=None):
    """O caminho do backup: como dado, ou pelo nome na pasta de backups/do banco."""
    candidatos = [arquivo]
    if not os.path.dirname(arquivo):
        candidatos += [os.path.join(destino_dir, arquivo)]
        if pasta_logs:
            candidatos += [os.path.join(pasta_logs, arquivo)]
    for c in candidatos:
        if os.path.isfile(c):
            return c
    raise FileNotFoundError(f"não achei {arquivo!r} (procurei em: {', '.join(candidatos)})")


def _carimbo(caminho):
    """`20261105-085939` de `historico-20261105-085939.db`, ou None."""
    nome = os.path.basename(caminho)
    if nome.startswith(bkp.PREFIXO) and nome.endswith(bkp.SUFIXO):
        return nome[len(bkp.PREFIXO):-len(bkp.SUFIXO)]
    return None


def avaliar(copia, db_atual):
    """O que o ensaio mostra: se a cópia serve e o que se perde ao trocar."""
    if copia.endswith(bkp.SUSPEITO):
        return {"ok": False, "motivo": "esta cópia foi marcada SUSPEITA (o banco encolheu "
                "demais quando foi feita); restaurá-la é trocar dados por menos dados"}
    ok, motivo, _ = bkp.conferir(copia)
    if not ok:
        return {"ok": False, "motivo": f"a cópia não passa na verificação: {motivo}"}
    da_copia = bkp.contar_tabelas(copia)
    atual = bkp.contar_tabelas(db_atual) if os.path.isfile(db_atual) else {}
    perdas = [f"{t}: {atual[t]} → {n} linhas" for t, n in da_copia.items()
              if t in atual and n < atual[t]]
    return {"ok": True, "copia": da_copia, "atual": atual, "perdas": perdas}


def extrair_complemento(pacote, base, carimbo):
    """Devolve configs e fotos. Só entra o que está na lista conhecida.

    Nome de membro que não seja uma das configs ou `agendamentos_anexos/<arquivo>`
    é IGNORADO e reportado — um pacote adulterado não escreve onde quiser.
    """
    escritos, mantidos, ignorados = [], [], []
    with tarfile.open(pacote, "r:gz") as tar:
        for membro in tar:
            nome = membro.name
            if not membro.isfile():
                ignorados.append(nome)
                continue
            dados = tar.extractfile(membro).read()
            if nome in bkp.CONFIGS_DO_COMPLEMENTO:
                destino = os.path.join(base, nome)
                if os.path.exists(destino):
                    os.replace(destino, f"{destino}.antes-restauracao-{carimbo}")
                with open(destino, "wb") as fh:
                    fh.write(dados)
                escritos.append(nome)
                continue
            prefixo = ANEXOS + "/"
            resto = nome[len(prefixo):] if nome.startswith(prefixo) else ""
            if resto and "/" not in resto and "\\" not in resto and resto not in (".", ".."):
                destino = os.path.join(base, ANEXOS, resto)
                if os.path.exists(destino):
                    mantidos.append(nome)      # não sobrescreve foto que já está lá
                    continue
                os.makedirs(os.path.dirname(destino), exist_ok=True)
                with open(destino, "wb") as fh:
                    fh.write(dados)
                escritos.append(nome)
                continue
            ignorados.append(nome)
    return {"escritos": escritos, "mantidos": mantidos, "ignorados": ignorados}


def restaurar(copia, db_atual, base, com_complemento=False, destino_dir=DESTINO, agora=None):
    """Executa a restauração. Levanta `RuntimeError` no primeiro problema."""
    agora = agora or _agora()
    carimbo = agora.strftime("%Y%m%d-%H%M%S")
    pasta_logs = os.path.dirname(os.path.abspath(db_atual))

    juizo = avaliar(copia, db_atual)
    if not juizo["ok"]:
        raise RuntimeError(juizo["motivo"])
    parados = impedimentos(pasta_logs, agora)
    if parados:
        raise RuntimeError("; ".join(parados))

    guardado = None
    if os.path.isfile(db_atual):
        guardado = f"{db_atual}.antes-restauracao-{carimbo}"
        bkp.copiar(db_atual, guardado)
        ok, motivo, _ = bkp.conferir(guardado)
        if not ok:
            os.remove(guardado)
            raise RuntimeError(f"não consegui guardar o banco atual ({motivo}); nada foi tocado")

    fonte = sqlite3.connect(f"file:{copia}?mode=ro", uri=True)
    try:
        alvo = sqlite3.connect(db_atual)
        try:
            fonte.backup(alvo)
        finally:
            alvo.close()
    finally:
        fonte.close()

    ok, motivo, _ = bkp.conferir(db_atual)
    depois = bkp.contar_tabelas(db_atual)
    if not ok or depois != juizo["copia"]:
        raise RuntimeError(
            f"o banco restaurado não confere com a cópia ({motivo}; {depois} ≠ {juizo['copia']}). "
            f"O estado anterior está em {guardado}.")

    resumo = {"restaurado": copia, "guardado": guardado, "tabelas": depois, "complemento": None}
    if com_complemento:
        pacote = None
        c = _carimbo(copia)
        if c:
            candidato = os.path.join(os.path.dirname(os.path.abspath(copia)),
                                     f"{bkp.COMPLEMENTO_PREFIXO}{c}{bkp.COMPLEMENTO_SUFIXO}")
            pacote = candidato if os.path.isfile(candidato) else None
        resumo["complemento"] = (extrair_complemento(pacote, base, carimbo) if pacote
                                 else {"ausente": "não há arquivos-<carimbo>.tar.gz desta cópia"})
    return resumo


def _listar(destino_dir):
    if not os.path.isdir(destino_dir):
        print(f"(pasta de backups {destino_dir} não existe)")
        return 1
    nomes = sorted((f for f in os.listdir(destino_dir)
                    if f.startswith(bkp.PREFIXO) and (f.endswith(bkp.SUFIXO) or f.endswith(bkp.SUSPEITO))),
                   reverse=True)
    print(f"Backups em {destino_dir} (mais novo primeiro):")
    for nome in nomes:
        caminho = os.path.join(destino_dir, nome)
        try:
            n = bkp.contar_tabelas(caminho)
            resumo = ", ".join(f"{t}={v}" for t, v in n.items())
        except sqlite3.Error:
            resumo = "ILEGÍVEL"
        marca = "  [SUSPEITO]" if nome.endswith(bkp.SUSPEITO) else ""
        print(f"  {nome}  {os.path.getsize(caminho) // 1024} KB  {resumo}{marca}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Restaura o historico.db de um backup (ensaio por padrão).")
    ap.add_argument("arquivo", nargs="?", help="backup a restaurar; sem ele, lista os backups")
    ap.add_argument("--aplicar", action="store_true", help="de fato restaura (sem isto é só ensaio)")
    ap.add_argument("--com-complemento", action="store_true",
                    help="devolve também configs e fotos do arquivos-<carimbo>.tar.gz")
    args = ap.parse_args(argv)

    if not args.arquivo:
        return _listar(DESTINO)
    pasta_logs = os.path.dirname(os.path.abspath(ORIGEM))
    base = os.path.dirname(pasta_logs)
    try:
        copia = localizar(args.arquivo, DESTINO, pasta_logs)
    except FileNotFoundError as e:
        print(f"ERRO: {e}")
        return 1

    juizo = avaliar(copia, ORIGEM)
    print(f"Cópia: {copia}")
    if not juizo["ok"]:
        print(f"RECUSADA: {juizo['motivo']}")
        return 1
    print(f"  conteúdo: {juizo['copia']}")
    print(f"  banco atual: {juizo['atual'] or '(não existe)'}")
    for perda in juizo["perdas"]:
        print(f"  ATENÇÃO — trocar o banco atual por esta cópia PERDE: {perda}")
    parados = impedimentos(pasta_logs)

    if not args.aplicar:
        print("\nENSAIO: nada foi alterado. Para restaurar de verdade:")
        print("  1. docker stop otrs_executor        (e, de preferência, otrs_api otrs_web)")
        print(f"  2. python scripts/restaurar_backup.py {args.arquivo} --aplicar"
              + (" --com-complemento" if args.com_complemento else ""))
        print("  3. docker start otrs_executor otrs_api otrs_web")
        for p in parados:
            print(f"  (agora, NÃO daria: {p})")
        return 0

    try:
        resumo = restaurar(copia, ORIGEM, base, com_complemento=args.com_complemento)
    except RuntimeError as e:
        print(f"RECUSADO/FALHOU: {e}")
        return 1
    print(f"RESTAURADO. Banco anterior guardado em: {resumo['guardado']}")
    print(f"  tabelas: {resumo['tabelas']}")
    if resumo["complemento"] is not None:
        print(f"  complemento: {resumo['complemento']}")
    print("Agora: docker start otrs_executor otrs_api otrs_web — e abra a página.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
