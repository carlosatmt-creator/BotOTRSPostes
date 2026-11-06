"""Fechamento do chamado PAI depois que o filho fechou (v1.63.0).

Até aqui o robô só ESCREVIA no OTRS para criar chamado; a consulta de status é
somente leitura. Fechar o pai é a segunda escrita, e por isso este módulo segue
as mesmas regras da criação:

* **Quem executa é o executor**, nunca a requisição HTTP. A API grava um pedido
  aqui e devolve 202; o executor reivindica (`UPDATE` condicional) e só então
  abre o navegador. É a mesma proteção de `reivindicar_agendamento()`.
* **Um pedido ativo por chamado.** Um índice único PARCIAL garante no próprio
  SQLite que não existam dois pedidos `pendente`/`executando` do mesmo pai —
  dois cliques não viram dois artigos de fechamento no OTRS.
* **Execução interrompida não é repetida sozinha.** Ao contrário da leitura das
  respostas do filho (que é só leitura e pode repetir à vontade), um fechamento
  preso em `executando` vira `erro` com o pedido de conferir no OTRS: o robô
  pode ter clicado em Enviar antes de morrer.

O que aparece na aba é o que o operador PODE fechar: pai aberto, filho fechado,
tipo Troca de Postes (vazio conta como troca, a regra de sempre — convenção 24)
e com o `TicketID` do pai conhecido, que é o que a tela de Fechar do OTRS pede.

Nada aqui importa o robô: o executor é quem junta as duas pontas.
"""
import contextlib
import json
import logging
import sqlite3

import core.banco as _banco
from core.config import agora_br
from core.tipos_servico import TIPO_TROCA_POSTES

logger = logging.getLogger(__name__)

# O que o robô escolhe no formulário de Fechar. Conferidos na tela real em
# 06/11/2026: a Causa raiz NÃO vem vazia — o formulário abre com
# "(PEM SE) Cancelado" selecionado, então esquecer de escolher fecharia o pai
# com a causa errada, calado. Por isso o robô seleciona E relê antes de enviar.
ESTADO_FECHAMENTO = "fechado com êxito"
CAUSA_RAIZ_TROCA_DE_POSTE = "(PEM) Troca de Poste"
PREFIXO_ASSUNTO = "Fechamento "

MODO_AUTOMATICO = "automatico"
MODO_MANUAL = "manual"
MODOS = (MODO_AUTOMATICO, MODO_MANUAL)

FE_PENDENTE = "pendente"
FE_EXECUTANDO = "executando"
FE_CONCLUIDO = "concluido"
FE_ERRO = "erro"
FE_CANCELADO = "cancelado"
FE_ATIVOS = (FE_PENDENTE, FE_EXECUTANDO)

LE_PENDENTE = "pendente"
LE_LENDO = "lendo"
LE_OK = "ok"
LE_ERRO = "erro"

# Teto do que se guarda de cada artigo do filho. É para LER na tela, não para
# arquivar: uma resposta com histórico de e-mail citado passaria facilmente de
# dezenas de KB, e o OTRS continua sendo a fonte.
TEXTO_MAX_POR_ARTIGO = 6000
ASSUNTO_MAX = 250
TEXTO_MAX = 10000


class FechamentoRecusado(Exception):
    """Pedido que não pode ser aceito; a mensagem vai para o operador."""


@contextlib.contextmanager
def _conexao():
    """Ver `_conexao_historico`: transação e fechamento no mesmo `with`.

    Lê `_banco.HISTORICO_DB_PATH` na hora, e não um valor importado: é o que a
    convenção 23 pede para a fixture `core` alcançar este módulo nos testes.
    """
    conn = sqlite3.connect(_banco.HISTORICO_DB_PATH, timeout=_banco._SQLITE_TIMEOUT_S)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS fechamentos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chamado_pai TEXT NOT NULL,
                ticket_id_pai TEXT,
                chamado_filho TEXT,
                modo TEXT NOT NULL,
                assunto TEXT NOT NULL,
                texto TEXT NOT NULL,
                pedido_por TEXT,
                pedido_em TEXT NOT NULL,
                status TEXT NOT NULL,
                iniciado_em TEXT,
                concluido_em TEXT,
                estado_lido TEXT,
                erro TEXT
            )
        """)
        # A garantia de "um pedido ativo por pai" mora AQUI, e não num SELECT
        # antes do INSERT: entre os dois cabe outra requisição.
        conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS fechamento_ativo_por_pai
            ON fechamentos(chamado_pai) WHERE status IN ('pendente', 'executando')
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS respostas_filho (
                chamado_filho TEXT PRIMARY KEY,
                ticket_id_filho TEXT,
                status TEXT NOT NULL,
                pedido_em TEXT,
                pedido_por TEXT,
                lido_em TEXT,
                artigos_json TEXT,
                erro TEXT
            )
        """)
        with conn:
            yield conn
    finally:
        conn.close()


def _agora():
    return _banco._iso_br(agora_br())


# ------------------------------------------------------------------ texto
def assunto_de_fechamento(assunto):
    """`Fechamento <assunto do pai>` — sem dobrar o prefixo se ele já existir."""
    base = (assunto or "").strip()
    if base.lower().startswith(PREFIXO_ASSUNTO.lower()):
        return base
    return PREFIXO_ASSUNTO + base


def texto_de_fechamento(assunto, quando):
    """O texto do modo automático, como a equipe já escrevia à mão.

    `quando` é o momento da APROVAÇÃO (decisão do operador em 06/11/2026): o
    texto aprovado é o que vai para o OTRS, e o robô envia segundos depois.
    """
    return (
        f"{assunto_de_fechamento(assunto)}\n"
        f"Fechamento do chamado pai hoje {quando.strftime('%d/%m/%Y')} as "
        f"{quando.strftime('%H:%M')} apos validação do fechamento do chamado filho.\n"
        f"Detalhes adicionais do acompanhamento no chamado filho."
    )


def previa(registro, quando=None):
    """O que o modo automático mandaria agora para este chamado."""
    quando = quando or agora_br()
    return {"assunto": assunto_de_fechamento(registro.get("assunto")),
            "texto": texto_de_fechamento(registro.get("assunto"), quando)}


# ------------------------------------------------------------------ candidatos
def _tipos_por_pai():
    """{chamado_pai: tipo_servico} de quem nasceu de um agendamento."""
    with _banco._conexao_agendamentos() as conn:
        linhas = conn.execute(
            "SELECT chamado_pai, tipo_servico FROM agendamentos"
            " WHERE chamado_pai IS NOT NULL AND chamado_pai != ''").fetchall()
    return {(p or "").strip(): (t or "").strip() for p, t in linhas}


def _eh_troca_de_postes(tipo):
    # Vazio é troca de postes (convenção 24): é o que os registros anteriores à
    # v1.45.0 são, e os do histórico que nunca passaram por agendamento.
    return tipo in ("", TIPO_TROCA_POSTES)


def candidatos_a_fechamento():
    """Pais que o operador pode fechar: pai aberto, filho FECHADO, troca de postes.

    `status_pai == "Aberto"` e `status_filho == "Fechado"` por IGUALDADE: um
    "Desconhecido" (leitura que falhou) não prova nada, e fechar um pai a partir
    de um filho que talvez esteja aberto é exatamente o erro a evitar.
    """
    tipos = _tipos_por_pai()
    saida = []
    for reg in _banco.listar_chamados_historico():
        pai = (reg.get("chamado_pai") or "").strip()
        filho = (reg.get("chamado_filho") or "").strip()
        if not pai or not filho:
            continue
        if reg.get("status_pai") != "Aberto" or reg.get("status_filho") != "Fechado":
            continue
        if not _eh_troca_de_postes(tipos.get(pai, "")):
            continue
        saida.append(reg)
    return saida


def _candidato(chamado_pai):
    alvo = (chamado_pai or "").strip()
    for reg in candidatos_a_fechamento():
        if (reg.get("chamado_pai") or "").strip() == alvo:
            return reg
    return None


# ------------------------------------------------------------------ fechamentos
def _linha_fechamento(cur, linha):
    return dict(zip([c[0] for c in cur.description], linha))


def pedir_fechamento(chamado_pai, modo, quem, assunto=None, texto=None, quando=None):
    """Grava o pedido. Devolve o id. Levanta `FechamentoRecusado` com o motivo.

    No modo AUTOMÁTICO o assunto e o texto são gerados AQUI, com a hora deste
    momento — é a hora da aprovação. No MANUAL vêm do operador, conferidos.
    """
    if modo not in MODOS:
        raise FechamentoRecusado(f"Modo desconhecido: {modo!r}.")
    reg = _candidato(chamado_pai)
    if not reg:
        raise FechamentoRecusado(
            "Este chamado não está pronto para fechar: o pai precisa estar aberto, o "
            "filho fechado e ser uma troca de postes. Atualize o status e tente de novo.")
    ticket_id = (reg.get("ticket_id_pai") or "").strip()
    if not ticket_id:
        raise FechamentoRecusado(
            "Ainda não conheço o TicketID deste pai, que é o que a tela de Fechar do OTRS "
            "pede. A próxima consulta de status o colhe; tente depois dela.")

    if modo == MODO_AUTOMATICO:
        gerado = previa(reg, quando)
        assunto, texto = gerado["assunto"], gerado["texto"]
    else:
        assunto = (assunto or "").strip()
        texto = (texto or "").strip()
        if not assunto or not texto:
            raise FechamentoRecusado("No fechamento manual, assunto e texto são obrigatórios.")
        if len(assunto) > ASSUNTO_MAX:
            raise FechamentoRecusado(f"Assunto com mais de {ASSUNTO_MAX} caracteres.")
        if len(texto) > TEXTO_MAX:
            raise FechamentoRecusado(f"Texto com mais de {TEXTO_MAX} caracteres.")

    try:
        with _conexao() as conn:
            cur = conn.execute(
                "INSERT INTO fechamentos (chamado_pai, ticket_id_pai, chamado_filho, modo,"
                " assunto, texto, pedido_por, pedido_em, status)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (reg["chamado_pai"].strip(), ticket_id, (reg.get("chamado_filho") or "").strip(),
                 modo, assunto, texto, quem, _agora(), FE_PENDENTE))
            return cur.lastrowid
    except sqlite3.IntegrityError:
        raise FechamentoRecusado("Já existe um fechamento pedido para este chamado.")


def cancelar_fechamento(fe_id):
    """Só o que ainda está `pendente`. Em execução não se desfaz (o robô já pode
    ter clicado em Enviar) — mesma regra dos agendamentos."""
    with _conexao() as conn:
        cur = conn.execute(
            "UPDATE fechamentos SET status = ?, concluido_em = ? WHERE id = ? AND status = ?",
            (FE_CANCELADO, _agora(), fe_id, FE_PENDENTE))
        return cur.rowcount > 0


def fechamentos_pendentes():
    with _conexao() as conn:
        cur = conn.execute("SELECT * FROM fechamentos WHERE status = ? ORDER BY id", (FE_PENDENTE,))
        return [_linha_fechamento(cur, l) for l in cur.fetchall()]


def reivindicar_fechamento(fe_id):
    """`pendente` → `executando`, e True só para quem conseguiu primeiro."""
    with _conexao() as conn:
        cur = conn.execute(
            "UPDATE fechamentos SET status = ?, iniciado_em = ? WHERE id = ? AND status = ?",
            (FE_EXECUTANDO, _agora(), fe_id, FE_PENDENTE))
        return cur.rowcount > 0


def devolver_fechamento(fe_id):
    """Desfaz a reivindicação quando o navegador nem chegou a abrir."""
    with _conexao() as conn:
        conn.execute("UPDATE fechamentos SET status = ?, iniciado_em = NULL"
                     " WHERE id = ? AND status = ?", (FE_PENDENTE, fe_id, FE_EXECUTANDO))


def concluir_fechamento(fe_id, estado_lido):
    with _conexao() as conn:
        conn.execute(
            "UPDATE fechamentos SET status = ?, concluido_em = ?, estado_lido = ?, erro = NULL"
            " WHERE id = ? AND status = ?", (FE_CONCLUIDO, _agora(), estado_lido, fe_id, FE_EXECUTANDO))


def falhar_fechamento(fe_id, erro, estado_lido=None):
    with _conexao() as conn:
        conn.execute(
            "UPDATE fechamentos SET status = ?, concluido_em = ?, erro = ?, estado_lido = ?"
            " WHERE id = ? AND status = ?",
            (FE_ERRO, _agora(), str(erro)[:1000], estado_lido, fe_id, FE_EXECUTANDO))


def destravar_fechamentos_interrompidos():
    """Na subida do executor: `executando` vira ERRO, nunca `pendente`.

    O processo anterior morreu no meio, e não há como saber se o Enviar foi
    clicado. Repetir sozinho poderia pôr um segundo artigo de fechamento no
    chamado; o operador confere no OTRS e pede de novo se precisar.
    """
    with _conexao() as conn:
        cur = conn.execute(
            "UPDATE fechamentos SET status = ?, concluido_em = ?, erro = ? WHERE status = ?",
            (FE_ERRO, _agora(),
             "Execução interrompida (o executor reiniciou no meio). Confira no OTRS se o "
             "pai fechou antes de pedir de novo.", FE_EXECUTANDO))
        # A leitura é só leitura: volta para a fila sem cerimônia.
        conn.execute("UPDATE respostas_filho SET status = ? WHERE status = ?",
                     (LE_PENDENTE, LE_LENDO))
        if cur.rowcount:
            logger.warning(f"{cur.rowcount} fechamento(s) interrompido(s) marcados como erro.")
        return cur.rowcount


def fechamentos_recentes(limite=20):
    with _conexao() as conn:
        cur = conn.execute("SELECT * FROM fechamentos ORDER BY id DESC LIMIT ?", (limite,))
        return [_linha_fechamento(cur, l) for l in cur.fetchall()]


def _ativos_por_pai():
    with _conexao() as conn:
        cur = conn.execute("SELECT * FROM fechamentos WHERE status IN (?, ?)", FE_ATIVOS)
        return {l["chamado_pai"]: l for l in (_linha_fechamento(cur, x) for x in cur.fetchall())}


# ------------------------------------------------------------------ respostas do filho
def pedir_respostas_do_filho(chamado_pai, quem):
    """Pede ao executor que leia os artigos do filho. Idempotente."""
    reg = _candidato(chamado_pai)
    if not reg:
        raise FechamentoRecusado("Este chamado não está na lista de fechamento.")
    filho = (reg.get("chamado_filho") or "").strip()
    tid = (reg.get("ticket_id_filho") or "").strip()
    if not tid:
        raise FechamentoRecusado(
            "Ainda não conheço o TicketID do filho; a próxima consulta de status o colhe.")
    with _conexao() as conn:
        return _marcar_leitura(conn, filho, tid, quem)


def _marcar_leitura(conn, filho, tid, quem):
    atual = conn.execute("SELECT status FROM respostas_filho WHERE chamado_filho = ?",
                         (filho,)).fetchone()
    if atual and atual[0] in (LE_PENDENTE, LE_LENDO):
        return False        # já pedido: dois cliques não viram duas sessões
    conn.execute(
        "INSERT INTO respostas_filho (chamado_filho, ticket_id_filho, status, pedido_em,"
        " pedido_por) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT(chamado_filho) DO UPDATE SET status = excluded.status,"
        " ticket_id_filho = excluded.ticket_id_filho, pedido_em = excluded.pedido_em,"
        " pedido_por = excluded.pedido_por, erro = NULL",
        (filho, tid, LE_PENDENTE, _agora(), quem))
    return True


def pedir_respostas_de_todos(quem):
    """Pede a leitura do filho de TODOS os candidatos, numa transação só.

    A transação única é o ponto: o executor só enxerga os pedidos depois do
    commit, então pega todos no mesmo ciclo e lê tudo com UM login. Pedidos
    um a um pela tela podiam cair em ciclos diferentes — o executor acorda a
    cada 15s — e cada ciclo é uma sessão nova no OTRS.

    Devolve {"pedidos", "ja_pedidos", "sem_ticket_id"} para a tela dizer o que
    aconteceu; filho sem TicketID fica de fora (a consulta de status o colhe).
    """
    candidatos = candidatos_a_fechamento()
    if not candidatos:
        raise FechamentoRecusado("Nenhum pai pronto para fechar.")
    pedidos, ja_pedidos, sem_tid = 0, 0, []
    with _conexao() as conn:
        for reg in candidatos:
            filho = (reg.get("chamado_filho") or "").strip()
            tid = (reg.get("ticket_id_filho") or "").strip()
            if not tid:
                sem_tid.append(reg["chamado_pai"].strip())
                continue
            if _marcar_leitura(conn, filho, tid, quem):
                pedidos += 1
            else:
                ja_pedidos += 1
    return {"pedidos": pedidos, "ja_pedidos": ja_pedidos, "sem_ticket_id": sem_tid}


def leituras_pendentes():
    with _conexao() as conn:
        return [{"chamado_filho": f, "ticket_id_filho": t} for f, t in conn.execute(
            "SELECT chamado_filho, ticket_id_filho FROM respostas_filho WHERE status = ?"
            " ORDER BY pedido_em", (LE_PENDENTE,)).fetchall()]


def reivindicar_leitura(chamado_filho):
    with _conexao() as conn:
        cur = conn.execute("UPDATE respostas_filho SET status = ? WHERE chamado_filho = ?"
                           " AND status = ?", (LE_LENDO, chamado_filho, LE_PENDENTE))
        return cur.rowcount > 0


def gravar_respostas(chamado_filho, artigos):
    limpos = []
    for a in artigos or []:
        limpos.append({k: (str(a.get(k) or "")[:TEXTO_MAX_POR_ARTIGO] if k == "texto"
                           else str(a.get(k) or "")[:300])
                       for k in ("numero", "remetente", "assunto", "criado", "texto")})
    with _conexao() as conn:
        conn.execute("UPDATE respostas_filho SET status = ?, lido_em = ?, artigos_json = ?,"
                     " erro = NULL WHERE chamado_filho = ?",
                     (LE_OK, _agora(), json.dumps(limpos, ensure_ascii=False), chamado_filho))


def falhar_leitura(chamado_filho, erro):
    with _conexao() as conn:
        conn.execute("UPDATE respostas_filho SET status = ?, erro = ? WHERE chamado_filho = ?",
                     (LE_ERRO, str(erro)[:500], chamado_filho))


def _respostas_por_filho():
    with _conexao() as conn:
        linhas = conn.execute("SELECT chamado_filho, status, pedido_em, lido_em, artigos_json,"
                              " erro FROM respostas_filho").fetchall()
    saida = {}
    for filho, st, pedido, lido, artigos, erro in linhas:
        try:
            lista = json.loads(artigos) if artigos else []
        except ValueError:
            lista = []
        saida[filho] = {"status": st, "pedido_em": pedido, "lido_em": lido,
                        "artigos": lista, "erro": erro}
    return saida


# ------------------------------------------------------------------ visão da tela
def trabalho_de_fechamento_pendente():
    with _conexao() as conn:
        n = conn.execute("SELECT (SELECT count(*) FROM fechamentos WHERE status = ?)"
                         " + (SELECT count(*) FROM respostas_filho WHERE status = ?)",
                         (FE_PENDENTE, LE_PENDENTE)).fetchone()[0]
    return n > 0


def visao_de_fechamento():
    """Tudo o que a aba precisa numa chamada: candidatos, pedidos e respostas."""
    ativos = _ativos_por_pai()
    respostas = _respostas_por_filho()
    candidatos = []
    for reg in candidatos_a_fechamento():
        pai = reg["chamado_pai"].strip()
        filho = (reg.get("chamado_filho") or "").strip()
        candidatos.append({
            **reg,
            "pode_fechar": bool((reg.get("ticket_id_pai") or "").strip()) and pai not in ativos,
            "fechamento": ativos.get(pai),
            "respostas": respostas.get(filho),
        })
    return {"candidatos": candidatos, "recentes": fechamentos_recentes()}
