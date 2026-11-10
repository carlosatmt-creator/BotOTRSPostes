"""Pedidos de alteração de agendamento que esperam um admin (v1.65.0).

O usuário comum (papel `operador`) não remarca nem cancela um agendamento
direto: ele PEDE, e o pedido fica pendente até um admin aprovar ou recusar.
Decisões de 10/11/2026, do dono do sistema:

- só remarcar e cancelar passam por aprovação. "Criar agora" e reabrir um
  agendamento que deu erro continuam livres: reabrir é urgente (chamado não
  aberto com obra marcada) e esperar o admin poderia perder o prazo;
- enquanto o pedido espera, VALE O ORIGINAL. Se a hora chegar antes da
  aprovação, o executor abre o chamado normalmente e o pedido perde o efeito.
  Nunca se deixa de abrir chamado por falta de aprovação;
- o aviso ao admin é só na tela.

Aprovar aplica pelas MESMAS funções que o admin usa direto
(`atualizar_datahora_agendamento`, `cancelar_agendamento`), e portanto herda
as mesmas barreiras: nada alcança um agendamento `executando`.
"""
import contextlib
import logging
import sqlite3
from datetime import datetime

import core.banco as _banco
from core.config import agora_br, FUSO_BRASIL

logger = logging.getLogger("OTRSRobot")

TIPO_REMARCAR = "remarcar"
TIPO_CANCELAR = "cancelar"
TIPOS = (TIPO_REMARCAR, TIPO_CANCELAR)

PA_PENDENTE = "pendente"
PA_APROVADO = "aprovado"
PA_RECUSADO = "recusado"
# O agendamento mudou antes da decisão (executou, deu erro, foi cancelado por
# outro caminho) e o pedido não tem mais sobre o que agir.
PA_SEM_EFEITO = "sem_efeito"

MOTIVO_MAX = 300


class AlteracaoRecusada(Exception):
    """Pedido ou decisão que não pode ser aceito; a mensagem vai para a tela."""

    def __init__(self, mensagem, codigo=409):
        super().__init__(mensagem)
        self.codigo = codigo


@contextlib.contextmanager
def _conexao():
    """Mesmo banco do resto, lido na hora (convenção 23), tabela própria."""
    conn = sqlite3.connect(_banco.HISTORICO_DB_PATH, timeout=_banco._SQLITE_TIMEOUT_S)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS pedidos_alteracao (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ag_id INTEGER NOT NULL,
                tipo TEXT NOT NULL,
                executar_em_novo TEXT,
                pedido_por TEXT,
                pedido_em TEXT NOT NULL,
                status TEXT NOT NULL,
                decidido_por TEXT,
                decidido_em TEXT,
                motivo TEXT
            )
        """)
        # Um pedido pendente por agendamento, garantido pelo BANCO: um SELECT
        # antes do INSERT deixaria dois cliques simultâneos passarem.
        conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS pedido_pendente_por_agendamento
            ON pedidos_alteracao(ag_id) WHERE status = 'pendente'
        """)
        conn.row_factory = sqlite3.Row
        with conn:
            yield conn
    finally:
        conn.close()


def _agora():
    return _banco._iso_br(agora_br())


def _no_fuso(dt):
    return dt.replace(tzinfo=FUSO_BRASIL) if dt.tzinfo is None else dt


# ------------------------------------------------------------------ pedir
def pedir_alteracao(ag_id, tipo, quem, executar_em=None):
    """Registra o pedido. Devolve o id. Não muda nada no agendamento."""
    if tipo not in TIPOS:
        raise AlteracaoRecusada(f"Tipo de pedido inválido: {tipo!r}.", 422)
    ag = _banco.obter_agendamento(ag_id)
    if not ag:
        raise AlteracaoRecusada(f"Agendamento {ag_id} não existe.", 404)

    novo_iso = None
    if tipo == TIPO_REMARCAR:
        if executar_em is None:
            raise AlteracaoRecusada("Informe a nova data e hora.", 422)
        quando = _no_fuso(executar_em)
        if quando <= agora_br():
            raise AlteracaoRecusada("A nova data/hora precisa ser no futuro.", 422)
        if ag["status"] not in _banco.AG_STATUS_EDITAVEIS:
            raise AlteracaoRecusada(
                f"Agendamento {ag_id} não pode mais ser remarcado (status '{ag['status']}').")
        novo_iso = _banco._iso_br(quando)
    else:
        if executar_em is not None:
            raise AlteracaoRecusada("Pedido de cancelamento não leva data.", 422)
        if ag["status"] not in _banco.AG_STATUS_CANCELAVEIS:
            raise AlteracaoRecusada(
                f"Agendamento {ag_id} não pode mais ser cancelado (status '{ag['status']}').")

    try:
        with _conexao() as conn:
            cur = conn.execute(
                "INSERT INTO pedidos_alteracao (ag_id, tipo, executar_em_novo, pedido_por,"
                " pedido_em, status) VALUES (?, ?, ?, ?, ?, ?)",
                (ag_id, tipo, novo_iso, quem, _agora(), PA_PENDENTE))
            pedido_id = cur.lastrowid
    except sqlite3.IntegrityError:
        raise AlteracaoRecusada(
            f"Já há um pedido aguardando aprovação para o agendamento {ag_id}.")
    logger.info(f"[pedidos] #{pedido_id}: {tipo} do agendamento #{ag_id} pedido por {quem}")
    return pedido_id


# ------------------------------------------------------------------ decidir
def _pedido(conn, pedido_id):
    linha = conn.execute("SELECT * FROM pedidos_alteracao WHERE id = ?",
                         (pedido_id,)).fetchone()
    return dict(linha) if linha else None


def _encerrar(pedido_id, status, quem, motivo=None):
    """Tira o pedido de `pendente` por UPDATE condicional. True se foi este."""
    with _conexao() as conn:
        cur = conn.execute(
            "UPDATE pedidos_alteracao SET status = ?, decidido_por = ?, decidido_em = ?,"
            " motivo = ? WHERE id = ? AND status = ?",
            (status, quem, _agora(), (motivo or None) and str(motivo)[:MOTIVO_MAX],
             pedido_id, PA_PENDENTE))
        return cur.rowcount > 0


def _carregar_pendente(pedido_id):
    with _conexao() as conn:
        p = _pedido(conn, pedido_id)
    if not p:
        raise AlteracaoRecusada(f"Pedido {pedido_id} não existe.", 404)
    if p["status"] != PA_PENDENTE:
        raise AlteracaoRecusada(f"Pedido {pedido_id} já foi decidido ({p['status']}).")
    return p


def aprovar(pedido_id, quem):
    """Aplica o pedido. Devolve o status final (`aprovado` ou `sem_efeito`).

    A ordem importa: primeiro o pedido sai de `pendente` (UPDATE condicional),
    DEPOIS o agendamento muda. Assim dois admins aprovando ao mesmo tempo
    aplicam uma vez só. As duas escritas não cabem numa transação porque as
    funções de agendamento abrem conexão própria; se a aplicação falhar, o
    pedido é corrigido para `sem_efeito`, que é o que de fato aconteceu.
    """
    p = _carregar_pendente(pedido_id)
    if p["tipo"] == TIPO_REMARCAR:
        novo = datetime.fromisoformat(p["executar_em_novo"])
        if novo <= agora_br():
            # Aprovar uma data que já passou devolveria o agendamento para a
            # fila com hora vencida — o executor o pegaria na hora, que é o
            # contrário do que se pediu. Fica para o admin recusar.
            raise AlteracaoRecusada(
                "A data pedida já passou. Recuse este pedido; quem pediu pode pedir de novo.")
    if not _encerrar(pedido_id, PA_APROVADO, quem):
        raise AlteracaoRecusada(f"Pedido {pedido_id} já foi decidido por outra pessoa.")

    if p["tipo"] == TIPO_REMARCAR:
        aplicou = _banco.atualizar_datahora_agendamento(p["ag_id"], novo)
    else:
        aplicou = _banco.cancelar_agendamento(p["ag_id"])
    if not aplicou:
        ag = _banco.obter_agendamento(p["ag_id"]) or {}
        motivo = f"o agendamento já estava '{ag.get('status', '?')}' na hora da aprovação"
        with _conexao() as conn:
            conn.execute("UPDATE pedidos_alteracao SET status = ?, motivo = ? WHERE id = ?",
                         (PA_SEM_EFEITO, motivo, pedido_id))
        logger.info(f"[pedidos] #{pedido_id} aprovado por {quem}, mas sem efeito: {motivo}")
        return PA_SEM_EFEITO
    logger.info(f"[pedidos] #{pedido_id} ({p['tipo']} do agendamento #{p['ag_id']}) "
                f"aprovado por {quem}")
    return PA_APROVADO


def recusar(pedido_id, quem, motivo=None):
    _carregar_pendente(pedido_id)
    if not _encerrar(pedido_id, PA_RECUSADO, quem, motivo):
        raise AlteracaoRecusada(f"Pedido {pedido_id} já foi decidido por outra pessoa.")
    logger.info(f"[pedidos] #{pedido_id} recusado por {quem}")


# ------------------------------------------------------------------ ler
def _expirar_sem_efeito():
    """Pendente cujo agendamento já não aceita a alteração vira `sem_efeito`.

    É o "vale o original": o executor seguiu a vida, e o pedido não tem mais
    sobre o que agir. Fazer isso na leitura evita mexer no executor — que é o
    caminho que abre chamado de verdade — por causa de uma tela.
    """
    with _conexao() as conn:
        pendentes = [dict(l) for l in conn.execute(
            "SELECT id, ag_id, tipo FROM pedidos_alteracao WHERE status = ?", (PA_PENDENTE,))]
    for p in pendentes:
        ag = _banco.obter_agendamento(p["ag_id"])
        aceitos = (_banco.AG_STATUS_EDITAVEIS if p["tipo"] == TIPO_REMARCAR
                   else _banco.AG_STATUS_CANCELAVEIS)
        if ag and ag["status"] in aceitos:
            continue
        motivo = (f"o agendamento ficou '{ag['status']}' antes da decisão" if ag
                  else "o agendamento não existe mais")
        with _conexao() as conn:
            conn.execute(
                "UPDATE pedidos_alteracao SET status = ?, decidido_em = ?, motivo = ?"
                " WHERE id = ? AND status = ?",
                (PA_SEM_EFEITO, _agora(), motivo, p["id"], PA_PENDENTE))


def listar_pedidos(recentes=30):
    """{pendentes: [...], recentes: [...]} — os decididos mais novos primeiro."""
    _expirar_sem_efeito()
    with _conexao() as conn:
        pend = [dict(l) for l in conn.execute(
            "SELECT * FROM pedidos_alteracao WHERE status = ? ORDER BY id", (PA_PENDENTE,))]
        dec = [dict(l) for l in conn.execute(
            "SELECT * FROM pedidos_alteracao WHERE status != ? ORDER BY id DESC LIMIT ?",
            (PA_PENDENTE, recentes))]
    return {"pendentes": pend, "recentes": dec}
