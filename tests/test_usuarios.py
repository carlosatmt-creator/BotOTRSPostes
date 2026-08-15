"""Usuários, senhas e sessões.

O que estes testes protegem não é "o login funciona" — é o conjunto de regras
que, se cair, transforma a autenticação em teatro: revogação de verdade,
bloqueio que não vira arma contra terceiros, e o guard que impede o sistema de
ficar sem nenhum administrador.
"""
from datetime import timedelta

import pytest


@pytest.fixture
def usuarios(core):
    """Módulo de usuários com o banco já isolado pela fixture `core`."""
    from core import usuarios as mod
    return mod


@pytest.fixture
def admin(usuarios):
    return usuarios.criar_usuario("carlos", "senha-forte-123", usuarios.PAPEL_ADMIN)


@pytest.fixture
def operador(usuarios):
    return usuarios.criar_usuario("joao", "outra-senha-456", usuarios.PAPEL_OPERADOR)


# ---------------------------------------------------------------- cadastro
def test_cria_e_lista_sem_vazar_o_hash(usuarios, admin):
    """O hash da senha não pode atravessar a API nem aparecer num log."""
    lista = usuarios.listar_usuarios()

    assert [u["usuario"] for u in lista] == ["carlos"]
    assert lista[0]["papel"] == usuarios.PAPEL_ADMIN
    assert "senha_hash" not in lista[0], "o hash não pode sair deste módulo"
    assert "senha_hash" not in usuarios.obter_usuario(admin)


def test_usuario_e_case_insensitive(usuarios, admin):
    """'Carlos' e 'carlos' são a MESMA pessoa — senão dá para criar dois que
    ninguém distingue na tela, e um deles seria impossível de administrar."""
    with pytest.raises(ValueError, match="Já existe"):
        usuarios.criar_usuario("CARLOS", "senha-forte-999")

    assert usuarios.autenticar("CARLOS", "senha-forte-123") is not None


def test_recusa_senha_curta_e_papel_invalido(usuarios):
    with pytest.raises(ValueError, match="8 caracteres"):
        usuarios.criar_usuario("ana", "curta")
    with pytest.raises(ValueError, match="Papel inválido"):
        usuarios.criar_usuario("ana", "senha-forte-123", "chefe")


# ------------------------------------------------------------ autenticação
def test_autentica_com_a_senha_certa(usuarios, admin):
    u = usuarios.autenticar("carlos", "senha-forte-123")

    assert u["id"] == admin
    assert u["papel"] == usuarios.PAPEL_ADMIN
    assert usuarios.obter_usuario(admin)["ultimo_acesso"], "o acesso tem que ficar registrado"


def test_senha_errada_e_usuario_inexistente_sao_indistinguiveis(usuarios, admin):
    """Dizer QUAL dos dois falhou entrega metade da credencial a quem tenta."""
    assert usuarios.autenticar("carlos", "senha-errada") is None
    assert usuarios.autenticar("ninguem", "senha-errada") is None
    assert usuarios.autenticar("ninguem", "senha-forte-123") is None


def test_usuario_inexistente_custa_o_mesmo_que_senha_errada(usuarios, admin, monkeypatch):
    """A mensagem única não adianta se o RELÓGIO responde antes dela.

    Conferir senha custa ~200k iterações de PBKDF2; não achar o usuário custava
    zero. Medir isso de fora separa os nomes que existem dos que não — a metade
    da credencial que a resposta única recusa entregar. Por isso o caminho "não
    existe" confere a senha contra um hash descartável.

    O teste conta CHAMADAS em vez de cronometrar: relógio em suíte de teste
    falha sozinho em máquina ocupada, e o que importa é o trabalho acontecer.
    """
    chamadas = []
    original = usuarios.verificar_hash_senha
    monkeypatch.setattr(usuarios, "verificar_hash_senha",
                        lambda *a, **k: (chamadas.append(1), original(*a, **k))[1])

    usuarios.autenticar("carlos", "senha-errada")
    com_usuario = len(chamadas)
    chamadas.clear()
    usuarios.autenticar("ninguem-existe-assim", "senha-errada")

    assert len(chamadas) == com_usuario == 1, \
        "usuário inexistente tem que custar o mesmo PBKDF2 de uma senha errada"


def test_usuario_inexistente_nao_e_registrado_como_tentativa(usuarios, admin):
    """Errar o NOME não pode contar contra ninguém — senão bastaria chutar
    nomes para bloquear pessoas que existem."""
    for _ in range(usuarios.MAX_TENTATIVAS + 2):
        usuarios.autenticar("ninguem", "x")

    assert usuarios.autenticar("carlos", "senha-forte-123") is not None


def test_bloqueio_e_por_usuario_nao_global(usuarios, admin, operador):
    """O lockout do painel é global porque lá há uma senha só. Aqui, global
    deixaria qualquer um trancar TODO MUNDO errando de propósito.
    """
    for _ in range(usuarios.MAX_TENTATIVAS):
        usuarios.autenticar("carlos", "errada")

    with pytest.raises(usuarios.UsuarioBloqueado):
        usuarios.autenticar("carlos", "senha-forte-123")

    assert usuarios.autenticar("joao", "outra-senha-456") is not None, \
        "o bloqueio de um usuário não pode alcançar os outros"


def test_bloqueio_expira_sozinho(usuarios, admin, monkeypatch):
    """Alarme que não se apaga vira suporte manual toda vez que alguém erra."""
    import core.usuarios as mod

    for _ in range(usuarios.MAX_TENTATIVAS):
        usuarios.autenticar("carlos", "errada")

    depois = mod.agora_br() + timedelta(minutes=mod.BLOQUEIO_MINUTOS + 1)
    monkeypatch.setattr(mod, "agora_br", lambda: depois)

    assert usuarios.autenticar("carlos", "senha-forte-123") is not None


def test_acerto_zera_o_contador(usuarios, admin):
    for _ in range(usuarios.MAX_TENTATIVAS - 1):
        usuarios.autenticar("carlos", "errada")
    usuarios.autenticar("carlos", "senha-forte-123")

    # Se o contador não tivesse zerado, mais uma falha bloquearia.
    usuarios.autenticar("carlos", "errada")
    assert usuarios.autenticar("carlos", "senha-forte-123") is not None


# ----------------------------------------------------------------- sessões
def test_sessao_valida_e_o_token_nao_fica_em_claro_no_banco(usuarios, admin):
    """O banco guarda só o sha256: quem ler o banco não forja um cookie."""
    import sqlite3

    from core import banco

    token, _ = usuarios.criar_sessao(admin)
    assert usuarios.validar_sessao(token)["id"] == admin

    with sqlite3.connect(banco.HISTORICO_DB_PATH) as conn:
        guardado = conn.execute("SELECT token_hash FROM sessoes").fetchone()[0]
    assert token not in guardado
    assert len(guardado) == 64, "sha256 em hex"


def test_token_invalido_ou_vazio_nao_vale(usuarios, admin):
    usuarios.criar_sessao(admin)
    assert usuarios.validar_sessao("inventado") is None
    assert usuarios.validar_sessao("") is None
    assert usuarios.validar_sessao(None) is None


def test_lembrar_me_dura_7_dias_e_o_padrao_12h(usuarios, admin):
    import core.usuarios as mod

    agora = mod.agora_br()
    _, expira_curta = usuarios.criar_sessao(admin, lembrar=False)
    _, expira_longa = usuarios.criar_sessao(admin, lembrar=True)

    assert abs((expira_curta - agora).total_seconds() - mod.SESSAO_HORAS * 3600) < 5
    assert abs((expira_longa - agora).days - mod.SESSAO_LEMBRAR_DIAS) <= 0


def test_sessao_expirada_nao_vale(usuarios, admin, monkeypatch):
    import core.usuarios as mod

    token, _ = usuarios.criar_sessao(admin, lembrar=False)
    depois = mod.agora_br() + timedelta(hours=mod.SESSAO_HORAS + 1)
    monkeypatch.setattr(mod, "agora_br", lambda: depois)

    assert usuarios.validar_sessao(token) is None


def test_logout_apaga_no_servidor(usuarios, admin):
    """Logout que só apaga o cookie deixa o token válido para quem o copiou."""
    token, _ = usuarios.criar_sessao(admin)

    assert usuarios.encerrar_sessao(token) is True
    assert usuarios.validar_sessao(token) is None
    assert usuarios.contar_sessoes(admin) == 0


def test_excluir_usuario_derruba_a_sessao_na_hora(usuarios, admin, operador):
    """Exclusão que deixa a sessão viva é exclusão de fachada — a pessoa
    continua dentro do sistema até o cookie vencer."""
    token, _ = usuarios.criar_sessao(operador)
    assert usuarios.validar_sessao(token) is not None

    usuarios.excluir_usuario(operador)

    assert usuarios.validar_sessao(token) is None
    assert usuarios.contar_sessoes(operador) == 0


def test_trocar_senha_derruba_as_sessoes(usuarios, admin):
    """Quando a troca acontece porque a senha vazou, manter as sessões vivas
    deixaria o invasor dentro com a senha antiga já substituída."""
    token, _ = usuarios.criar_sessao(admin)

    usuarios.trocar_senha(admin, "senha-nova-123456")

    assert usuarios.validar_sessao(token) is None
    assert usuarios.autenticar("carlos", "senha-nova-123456") is not None
    assert usuarios.autenticar("carlos", "senha-forte-123") is None


# ------------------------------------------------------------ último admin
def test_nao_exclui_o_ultimo_admin(usuarios, admin, operador):
    """Sem este guard o sistema fica sem ninguém que alcance as Configurações
    nem a gestão de usuários — e sem caminho de volta pela tela."""
    with pytest.raises(ValueError, match="único administrador"):
        usuarios.excluir_usuario(admin)

    assert usuarios.obter_usuario(admin) is not None


def test_exclui_admin_quando_ha_outro(usuarios, admin):
    outro = usuarios.criar_usuario("maria", "senha-forte-789", usuarios.PAPEL_ADMIN)

    usuarios.excluir_usuario(admin)

    assert usuarios.obter_usuario(admin) is None
    assert usuarios.obter_usuario(outro) is not None


def test_operador_nao_conta_como_admin_para_o_guard(usuarios, admin, operador):
    """Um operador não substitui o administrador — se contasse, o guard
    deixaria excluir o último admin e o sistema ficaria sem configuração."""
    with pytest.raises(ValueError, match="único administrador"):
        usuarios.excluir_usuario(admin)
