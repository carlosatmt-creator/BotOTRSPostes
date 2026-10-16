"""Usuários, senhas e sessões de navegador.

Existe porque o sistema foi publicado na internet (`bototrs.mapfiber.com.br`) e
até a v1.42.0 **não tinha autenticação nenhuma**: `GET /api/historico` devolvia
o histórico inteiro e `POST /api/agendamentos` respondia 201 para qualquer um.
A causa não era um defeito — o proxy INJETA o `X-API-Key` para o token não ir ao
navegador, o que estava certo enquanto o sistema era de rede local. Publicado, o
proxy virou um injetor de token universal.

Duas decisões que sustentam este módulo:

- **Sessão é token opaco no banco, não JWT nem cookie assinado.** Guardamos só o
  `sha256` do token: quem ler o banco não consegue forjar um cookie. E dá
  REVOGAÇÃO de verdade — logout e exclusão de usuário derrubam a sessão na hora,
  o que um JWT autocontido não permitiria sem lista de bloqueio. De quebra, não
  entra dependência nova: o `itsdangerous` até existe no ambiente, mas de
  carona, e o `CLAUDE.md` guarda o incidente da v1.32.0, quando o
  `python-multipart` sumiu por ser transitivo e derrubou a API.
- **A senha usa o PBKDF2 que já existe** em `core/seguranca.py`, o mesmo da
  senha do painel. O token de sessão NÃO precisa disso: PBKDF2 existe para
  senhas de baixa entropia, e um `token_urlsafe(32)` já tem 256 bits aleatórios
  — `sha256` basta e é rápido, o que importa numa checagem por requisição.
"""
import contextlib
import hashlib
import logging
import secrets
import sqlite3
from datetime import timedelta

from core import banco as _banco
from core.banco import _garantir_colunas, _iso_br
from core.config import agora_br
from core.seguranca import gerar_hash_senha, verificar_hash_senha

logger = logging.getLogger(__name__)

PAPEL_ADMIN = "admin"
PAPEL_OPERADOR = "operador"
PAPEIS = (PAPEL_ADMIN, PAPEL_OPERADOR)

# Duração da sessão. "Lembrar-me" existe porque o operador entra todo dia e a
# fricção diária é o que faz alguém desistir de uma proteção; 7 dias foi a
# escolha do dono do sistema. Sem marcar, 12h: cobre um turno inteiro e expira
# antes do dia seguinte.
SESSAO_HORAS = 12
SESSAO_LEMBRAR_DIAS = 7

# Bloqueio por tentativa é POR USUÁRIO, não global. O lockout do painel
# (`core/seguranca.py`) é global porque lá existe uma senha só; aqui, global
# deixaria qualquer um trancar todo mundo errando de propósito.
MAX_TENTATIVAS = 5
BLOQUEIO_MINUTOS = 15

_COLUNAS_USUARIOS = {}      # migrações futuras entram aqui, como em core/banco.py
_COLUNAS_SESSOES = {}


@contextlib.contextmanager
def _conexao():
    """Mesmo arquivo SQLite do resto — entra no backup diário verificado.

    Guardar usuários num JSON ao lado de `cidades.json` seria o outro padrão do
    projeto, mas aquele arquivo NÃO é copiado pelo backup automático: só o
    `.db` é. Perder a lista de usuários e ficar sem ninguém que entra no
    sistema é um estrago que não vale economizar.

    O caminho é lido de `_banco.HISTORICO_DB_PATH` em tempo de CHAMADA, não
    importado para cá. É a regra que o `CLAUDE.md` registra: quem faz
    `from core.banco import HISTORICO_DB_PATH` congela o valor no import, e o
    monkeypatch da suíte (que redireciona o banco para um diretório temporário)
    não alcançaria este módulo — os testes rodariam contra o banco de verdade.

    Transação e fechamento no mesmo `with`, como `_banco._conexao_historico`
    (ver lá o porquê). Aqui pesa mais: `validar_sessao()` abre uma conexão
    por requisição do front.
    """
    conn = sqlite3.connect(_banco.HISTORICO_DB_PATH, timeout=_banco._SQLITE_TIMEOUT_S)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS usuarios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                -- COLLATE NOCASE: "Carlos" e "carlos" são a MESMA pessoa. Sem isto
                -- daria para criar dois usuários que ninguém distingue na tela.
                usuario TEXT NOT NULL UNIQUE COLLATE NOCASE,
                senha_hash TEXT NOT NULL,
                papel TEXT NOT NULL,
                ativo INTEGER NOT NULL DEFAULT 1,
                criado_em TEXT NOT NULL,
                ultimo_acesso TEXT,
                tentativas INTEGER NOT NULL DEFAULT 0,
                bloqueado_ate TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sessoes (
                token_hash TEXT PRIMARY KEY,
                usuario_id INTEGER NOT NULL,
                criada_em TEXT NOT NULL,
                expira_em TEXT NOT NULL,
                lembrar INTEGER NOT NULL DEFAULT 0
            )
        """)
        _garantir_colunas(conn, "usuarios", _COLUNAS_USUARIOS)
        _garantir_colunas(conn, "sessoes", _COLUNAS_SESSOES)
        with conn:          # a TRANSAÇÃO: commit no fim, rollback na exceção
            yield conn
    finally:
        conn.close()        # o fechamento, que o `with conn` NÃO faz


def _hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _sem_senha(linha):
    """Converte a linha para dict SEM o hash da senha.

    Toda saída deste módulo passa por aqui: o hash não tem por que atravessar a
    API e aparecer num JSON, num log de erro ou no devtools de alguém.
    """
    dados = dict(linha)
    dados.pop("senha_hash", None)
    dados["ativo"] = bool(dados.get("ativo", 1))
    return dados


# --------------------------------------------------------------- usuários
def contar_usuarios():
    with _conexao() as conn:
        return conn.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0]


def listar_usuarios():
    with _conexao() as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.execute("SELECT * FROM usuarios ORDER BY usuario COLLATE NOCASE")
        return [_sem_senha(l) for l in cur.fetchall()]


def obter_usuario(usuario_id):
    with _conexao() as conn:
        conn.row_factory = sqlite3.Row
        linha = conn.execute("SELECT * FROM usuarios WHERE id = ?", (usuario_id,)).fetchone()
        return _sem_senha(linha) if linha else None


def criar_usuario(usuario, senha, papel=PAPEL_OPERADOR):
    """Cria um usuário. Levanta ValueError com motivo legível para a tela."""
    usuario = (usuario or "").strip()
    if not usuario:
        raise ValueError("O nome de usuário não pode ficar em branco.")
    if len(senha or "") < 8:
        raise ValueError("A senha precisa ter ao menos 8 caracteres.")
    if papel not in PAPEIS:
        raise ValueError(f"Papel inválido: {papel!r}. Use {' ou '.join(PAPEIS)}.")

    with _conexao() as conn:
        try:
            cur = conn.execute(
                "INSERT INTO usuarios (usuario, senha_hash, papel, criado_em)"
                " VALUES (?, ?, ?, ?)",
                (usuario, gerar_hash_senha(senha), papel, _iso_br(agora_br())),
            )
        except sqlite3.IntegrityError:
            raise ValueError(f"Já existe um usuário chamado '{usuario}'.")
        novo_id = cur.lastrowid
    logger.info(f"[usuarios] '{usuario}' criado como {papel}.")
    return novo_id


def excluir_usuario(usuario_id):
    """Exclui e derruba as sessões. Levanta ValueError se for o último admin.

    O guard do último admin não é zelo: sem ele, excluir o único administrador
    deixa o sistema sem ninguém que alcance as Configurações nem a gestão de
    usuários — e sem caminho de volta pela tela, só pelo script no servidor.
    """
    with _conexao() as conn:
        conn.row_factory = sqlite3.Row
        alvo = conn.execute("SELECT * FROM usuarios WHERE id = ?", (usuario_id,)).fetchone()
        if not alvo:
            raise ValueError("Usuário não encontrado.")
        if alvo["papel"] == PAPEL_ADMIN:
            outros = conn.execute(
                "SELECT COUNT(*) FROM usuarios WHERE papel = ? AND ativo = 1 AND id != ?",
                (PAPEL_ADMIN, usuario_id),
            ).fetchone()[0]
            if outros == 0:
                raise ValueError(
                    "Este é o único administrador. Crie outro antes de excluí-lo, "
                    "senão ninguém mais consegue configurar o sistema."
                )
        # Sessões primeiro: quem estiver logado neste usuário cai AGORA, não no
        # fim das 12h/7 dias. Excluir sem revogar seria exclusão de fachada.
        conn.execute("DELETE FROM sessoes WHERE usuario_id = ?", (usuario_id,))
        conn.execute("DELETE FROM usuarios WHERE id = ?", (usuario_id,))
    logger.info(f"[usuarios] '{alvo['usuario']}' excluído; sessões derrubadas.")
    return True


def trocar_senha(usuario_id, nova_senha, encerrar_sessoes=True):
    """Troca a senha. Por padrão derruba as sessões — inclusive a de quem trocou.

    É o comportamento certo quando a troca acontece porque a senha vazou: manter
    as sessões vivas deixaria o invasor dentro do sistema com a senha antiga já
    substituída.
    """
    if len(nova_senha or "") < 8:
        raise ValueError("A senha precisa ter ao menos 8 caracteres.")
    with _conexao() as conn:
        cur = conn.execute(
            "UPDATE usuarios SET senha_hash = ?, tentativas = 0, bloqueado_ate = NULL"
            " WHERE id = ?",
            (gerar_hash_senha(nova_senha), usuario_id),
        )
        if cur.rowcount == 0:
            raise ValueError("Usuário não encontrado.")
        if encerrar_sessoes:
            conn.execute("DELETE FROM sessoes WHERE usuario_id = ?", (usuario_id,))
    return True


# ----------------------------------------------------------- autenticação
# Hash de mentira, com o MESMO custo do real (mesmo algoritmo e mesmas 200k
# iterações). Não é segredo nem credencial: existe só para gastar tempo.
# Calculado na primeira falha, não no import — `core` não pode ficar mais lento
# só por ser importado.
_HASH_DE_MENTIRA = None


def _gastar_o_tempo_de_uma_senha(senha):
    """Confere a senha contra um hash descartável, e joga o resultado fora.

    A mensagem única para "senha errada" e "usuário inexistente" (regra 22 do
    `CLAUDE.md`) escondia a diferença do texto, mas não do RELÓGIO: usuário que
    existe custava as ~200k iterações do PBKDF2, usuário que não existe voltava
    na hora. A diferença é de ordens de grandeza e mensurável de fora — dá para
    varrer uma lista de nomes e descobrir quais são reais, que é exatamente a
    metade da credencial que a mensagem única recusa entregar.
    """
    global _HASH_DE_MENTIRA
    if _HASH_DE_MENTIRA is None:
        _HASH_DE_MENTIRA = gerar_hash_senha("nenhuma-senha-vale-contra-este-hash")
    verificar_hash_senha(senha or "", _HASH_DE_MENTIRA)


def autenticar(usuario, senha):
    """Confere usuário e senha. Devolve o dict do usuário, ou None.

    Devolve o MESMO None para senha errada e usuário inexistente — dizer qual
    dos dois falhou entrega metade da credencial a quem está tentando.

    Levanta `UsuarioBloqueado` quando as tentativas estouraram, porque aí a tela
    precisa dizer quanto falta: sem isso a pessoa fica tentando às cegas com a
    senha certa.
    """
    with _conexao() as conn:
        conn.row_factory = sqlite3.Row
        linha = conn.execute(
            "SELECT * FROM usuarios WHERE usuario = ? COLLATE NOCASE",
            ((usuario or "").strip(),),
        ).fetchone()

        if linha and linha["bloqueado_ate"]:
            if _iso_br(agora_br()) < linha["bloqueado_ate"]:
                raise UsuarioBloqueado(linha["bloqueado_ate"])
            conn.execute(
                "UPDATE usuarios SET tentativas = 0, bloqueado_ate = NULL WHERE id = ?",
                (linha["id"],),
            )

        if not linha or not linha["ativo"]:
            # Não há hash para conferir, mas é preciso gastar o mesmo tempo:
            # ver `_gastar_o_tempo_de_uma_senha`.
            _gastar_o_tempo_de_uma_senha(senha)
            if linha:
                _registrar_falha(conn, linha)
            return None

        if not verificar_hash_senha(senha or "", linha["senha_hash"]):
            _registrar_falha(conn, linha)
            return None

        conn.execute(
            "UPDATE usuarios SET tentativas = 0, bloqueado_ate = NULL, ultimo_acesso = ?"
            " WHERE id = ?",
            (_iso_br(agora_br()), linha["id"]),
        )
        return _sem_senha(linha)


class UsuarioBloqueado(Exception):
    """Tentativas demais. `.ate` é o carimbo ISO de quando destrava."""

    def __init__(self, ate):
        super().__init__(f"Usuário bloqueado até {ate}.")
        self.ate = ate


def _registrar_falha(conn, linha):
    """Incrementa as tentativas do usuário e bloqueia se estourar o limite.

    O incremento é feito em SQL (`tentativas = tentativas + 1`), não a partir do
    valor já lido em `linha` (carregado antes desta chamada, por `autenticar`):
    duas tentativas erradas simultâneas contra o mesmo usuário — duas
    requisições concorrentes, cada uma com sua própria conexão — leriam o
    mesmo `tentativas` antigo, e a segunda escrita perderia o incremento da
    primeira ("lost update"). Isso deixava a trava de força bruta contar menos
    tentativas do que realmente aconteceram, alargando a janela de tentativas
    de senha na prática. Somar em SQL é atômico: o UPDATE lê e escreve dentro
    da mesma operação, contra o valor que está no banco no momento em que a
    trava de escrita do SQLite libera esta conexão, não o que estava em
    memória quando a função foi chamada.
    """
    conn.execute(
        "UPDATE usuarios SET tentativas = tentativas + 1, bloqueado_ate = NULL WHERE id = ?",
        (linha["id"],),
    )
    tentativas = conn.execute(
        "SELECT tentativas FROM usuarios WHERE id = ?", (linha["id"],)
    ).fetchone()[0]
    if tentativas >= MAX_TENTATIVAS:
        bloqueado_ate = _iso_br(agora_br() + timedelta(minutes=BLOQUEIO_MINUTOS))
        conn.execute(
            "UPDATE usuarios SET bloqueado_ate = ? WHERE id = ?",
            (bloqueado_ate, linha["id"]),
        )
        logger.warning(
            f"[usuarios] '{linha['usuario']}' bloqueado por {BLOQUEIO_MINUTOS} min "
            f"após {tentativas} tentativas."
        )


# ---------------------------------------------------------------- sessões
def criar_sessao(usuario_id, lembrar=False):
    """Cria a sessão e devolve o token EM CLARO — a única vez que ele existe.

    O banco guarda só o `sha256`. Quem ler o banco não consegue montar um cookie
    válido a partir dele.
    """
    token = secrets.token_urlsafe(32)
    agora = agora_br()
    expira = agora + (timedelta(days=SESSAO_LEMBRAR_DIAS) if lembrar
                      else timedelta(hours=SESSAO_HORAS))
    with _conexao() as conn:
        # Aproveita para varrer as vencidas: é barato e evita a tabela crescer
        # para sempre sem nenhuma rotina dedicada.
        conn.execute("DELETE FROM sessoes WHERE expira_em < ?", (_iso_br(agora),))
        conn.execute(
            "INSERT INTO sessoes (token_hash, usuario_id, criada_em, expira_em, lembrar)"
            " VALUES (?, ?, ?, ?, ?)",
            (_hash_token(token), usuario_id, _iso_br(agora), _iso_br(expira), int(bool(lembrar))),
        )
    return token, expira


def validar_sessao(token):
    """Devolve o usuário dono da sessão, ou None. Roda a cada requisição.

    O JOIN com `usuarios` é o que faz um usuário excluído ou desativado perder
    acesso na hora: a sessão pode até existir, mas sem dono válido não vale.
    """
    if not token:
        return None
    with _conexao() as conn:
        conn.row_factory = sqlite3.Row
        linha = conn.execute(
            "SELECT u.* FROM sessoes s JOIN usuarios u ON u.id = s.usuario_id"
            " WHERE s.token_hash = ? AND s.expira_em > ? AND u.ativo = 1",
            (_hash_token(token), _iso_br(agora_br())),
        ).fetchone()
        return _sem_senha(linha) if linha else None


def encerrar_sessao(token):
    """Logout de verdade: apaga no SERVIDOR, não só o cookie no navegador."""
    if not token:
        return False
    with _conexao() as conn:
        cur = conn.execute("DELETE FROM sessoes WHERE token_hash = ?", (_hash_token(token),))
        return cur.rowcount > 0


def contar_sessoes(usuario_id=None):
    """Sessões vivas. Existe para os testes provarem revogação de verdade."""
    with _conexao() as conn:
        if usuario_id is None:
            return conn.execute(
                "SELECT COUNT(*) FROM sessoes WHERE expira_em > ?",
                (_iso_br(agora_br()),)).fetchone()[0]
        return conn.execute(
            "SELECT COUNT(*) FROM sessoes WHERE usuario_id = ? AND expira_em > ?",
            (usuario_id, _iso_br(agora_br()))).fetchone()[0]
