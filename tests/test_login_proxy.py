"""O portão: sessão e papel decidindo o que passa pelo proxy.

Estes testes existem por causa de um fato verificado em produção antes da
v1.42.0: o sistema estava publicado na internet e `POST /api/agendamentos`
respondia **201** para qualquer um — porque o proxy injetava o `X-API-Key` em
toda requisição que chegasse. Uma tela de login que só esconde botões não
resolveria nada: `curl` não vê botão. É por isso que o que se testa aqui é o
PROXY, não a interface.
"""
import pytest

fastapi_testclient = pytest.importorskip("fastapi.testclient")

from tests.test_web_server import ClienteFalso  # noqa: E402  (reusa o dublê da API)


@pytest.fixture
def web(core, monkeypatch):
    """App do front com a API dublada e o cookie liberado em http (teste)."""
    monkeypatch.setenv("OTRS_API_TOKEN", "token-de-teste")
    monkeypatch.setenv("OTRS_COOKIE_SECURE", "false")
    import web_server
    monkeypatch.setattr(web_server, "COOKIE_SECURE", False)
    monkeypatch.setattr(web_server.httpx, "AsyncClient", ClienteFalso)
    ClienteFalso.ultima = {}
    return web_server


@pytest.fixture
def cliente(web):
    return fastapi_testclient.TestClient(web.app)


@pytest.fixture
def contas(core):
    from core import usuarios as u
    return {
        "admin": u.criar_usuario("chefe", "senha-forte-123", u.PAPEL_ADMIN),
        "operador": u.criar_usuario("joao", "senha-forte-456", u.PAPEL_OPERADOR),
    }


def _entrar(cliente, usuario, senha, lembrar=False):
    return cliente.post("/auth/login",
                        json={"usuario": usuario, "senha": senha, "lembrar": lembrar})


# ------------------------------------------------------------- o portão
def test_sem_sessao_a_api_fica_fechada(cliente, contas):
    """O 201 que a internet inteira recebia. Agora tem que ser 401."""
    assert cliente.post("/api/agendamentos", json={}).status_code == 401
    assert cliente.get("/api/historico").status_code == 401
    assert cliente.get("/api/agendamentos").status_code == 401


def test_sem_sessao_o_token_da_api_nunca_e_injetado(cliente, contas):
    """A prova de que o portão fecha ANTES de falar com a API — e não que a
    API é quem recusa. Se o token fosse injetado e só a API recusasse, uma
    rota nova sem proteção estaria aberta sem ninguém notar."""
    ClienteFalso.ultima = {}
    cliente.post("/api/agendamentos", json={})

    assert ClienteFalso.ultima == {}, "a requisição não pode ter chegado na API"


def test_saude_continua_livre_para_o_kuma(cliente, contas):
    """Contrato com o Uptime Kuma, que monitora de fora e sem cookie.

    Exigir sessão aqui derrubaria o monitor — que passaria a alarmar
    justamente quando o sistema está saudável.
    """
    assert cliente.get("/api/saude").status_code == 200


def test_cookie_invalido_nao_vale(cliente, contas):
    cliente.cookies.set("otrs_sessao", "inventado-por-mim")
    assert cliente.get("/api/historico").status_code == 401


# ------------------------------------------- o portão x segmentos de ponto
# A rota livre `saude` era um buraco: o `httpx` normaliza `..` ao montar a URL
# final (medido: `/saude/../config` chega em `/config`), então quem classificava
# a permissão pelo primeiro segmento CRU liberava sem sessão uma requisição que
# ia parar em outra rota — com o `X-API-Key` e o `X-Painel-Token` já injetados.
# O `%2e%2e` é a forma que atravessa o cliente HTTP sem ser normalizada antes de
# chegar aqui; o servidor ASGI a decodifica, então filtrar a string crua não
# bastaria.
def test_ponto_ponto_por_rota_livre_nao_abre_a_api(cliente, contas):
    """O 201 da internet inteira, de volta por outra porta. Tem que ser 401."""
    ClienteFalso.ultima = {}

    r = cliente.post("/api/saude/%2e%2e/execucoes", json={})

    assert r.status_code == 401, "sem sessão não se abre chamado, por caminho nenhum"
    assert ClienteFalso.ultima == {}, "a requisição não pode ter chegado na API"


def test_ponto_ponto_nao_leva_os_segredos_para_a_configuracao(cliente, contas):
    ClienteFalso.ultima = {}

    r = cliente.get("/api/saude/%2e%2e/config")

    assert r.status_code == 401
    assert ClienteFalso.ultima == {}, "o X-Painel-Token não pode ter sido injetado"


def test_operador_nao_chega_na_configuracao_por_desvio(cliente, contas):
    """Mesmo furo, um degrau acima: sessão de operador escapando do papel."""
    _entrar(cliente, "joao", "senha-forte-456")

    assert cliente.get("/api/x/%2e%2e/config").status_code == 403
    assert cliente.get("/api//config").status_code == 403, \
        "segmento vazio fazia a raiz virar '' e pular a checagem de admin"


def test_caminho_normal_continua_chegando_igual(cliente, contas):
    """A normalização não pode mudar o caminho de quem nunca abusou dele."""
    _entrar(cliente, "chefe", "senha-forte-123")

    cliente.get("/api/agendamentos/7")

    assert ClienteFalso.ultima["destino"] == "/agendamentos/7"


# ---------------------------------------------------------------- login
def test_login_abre_a_api(cliente, contas):
    r = _entrar(cliente, "chefe", "senha-forte-123")

    assert r.status_code == 200
    assert r.json() == {"usuario": "chefe", "papel": "admin"}
    assert cliente.get("/api/historico").status_code == 200


def test_cookie_e_httponly(cliente, contas):
    """Sem `HttpOnly`, um XSS lê o token de sessão com uma linha de JS."""
    r = _entrar(cliente, "chefe", "senha-forte-123")

    bruto = r.headers["set-cookie"].lower()
    assert "httponly" in bruto
    assert "samesite=lax" in bruto


def test_senha_errada_e_usuario_inexistente_dao_a_mesma_resposta(cliente, contas):
    a = _entrar(cliente, "chefe", "errada")
    b = _entrar(cliente, "ninguem", "errada")

    assert a.status_code == b.status_code == 401
    assert a.json()["detail"] == b.json()["detail"], \
        "mensagens diferentes revelam quais usuários existem"


def test_bloqueio_responde_429_com_o_horario(cliente, contas, web):
    from core import usuarios as u

    for _ in range(u.MAX_TENTATIVAS):
        _entrar(cliente, "chefe", "errada")

    r = _entrar(cliente, "chefe", "senha-forte-123")
    assert r.status_code == 429, "a tela precisa distinguir bloqueio de senha errada"


def test_logout_encerra_no_servidor(cliente, contas):
    _entrar(cliente, "chefe", "senha-forte-123")
    assert cliente.get("/api/historico").status_code == 200

    cliente.post("/auth/logout")

    assert cliente.get("/api/historico").status_code == 401


def test_eu_diz_quem_esta_logado(cliente, contas):
    antes = cliente.get("/auth/eu").json()
    assert antes == {"autenticado": False, "ha_usuarios": True}, \
        "200 e não 401: esta rota é a pergunta 'estou logado?'"

    _entrar(cliente, "joao", "senha-forte-456")
    depois = cliente.get("/auth/eu").json()

    assert depois["autenticado"] is True
    assert depois["usuario"] == "joao"
    assert depois["admin"] is False


# ---------------------------------------------------------------- papéis
def test_operador_nao_alcanca_os_parametros_do_env(cliente, contas):
    """O pedido literal: usuário normal não acessa Parâmetros do .env — onde
    mora a senha do OTRS. E o bloqueio é do SERVIDOR: não adianta o front
    esconder a aba se `curl` continua passando."""
    _entrar(cliente, "joao", "senha-forte-456")

    assert cliente.get("/api/config").status_code == 403
    assert cliente.put("/api/config", json={"USUARIO": "x"}).status_code == 403


def test_admin_alcanca_os_parametros(cliente, contas):
    _entrar(cliente, "chefe", "senha-forte-123")
    assert cliente.get("/api/config").status_code == 200


# ------------------------------------------- o usuário comum (v1.65.0)
# Pedido de 10/11/2026: o usuário comum vê só Troca de Postes, Agendados e
# Histórico. Até a v1.64.1 ele alcançava Cidades e Notificações (havia teste
# exigindo isso); a decisão mudou, e o teste mudou junto.
ROTAS_DAS_TRES_ABAS = [
    ("get", "/api/cidades"), ("get", "/api/horario/leitura"), ("post", "/api/anexos"),
    ("post", "/api/execucoes"), ("get", "/api/execucoes"), ("get", "/api/execucoes/7"),
    ("get", "/api/agendamentos"), ("post", "/api/agendamentos"),
    ("get", "/api/agendamentos/7"), ("post", "/api/agendamentos/7/executar"),
    ("post", "/api/agendamentos/7/reabrir"), ("post", "/api/agendamentos/7/pedidos"),
    ("get", "/api/pedidos-de-alteracao"), ("get", "/api/status"),
    ("post", "/api/status/atualizar"), ("get", "/api/historico"),
    # O formulário da Uai Telecom (v1.67.0) é da aba Troca de Postes.
    ("get", "/api/destinos"), ("get", "/api/flowisp/responsaveis"),
]


@pytest.mark.parametrize("metodo,rota", ROTAS_DAS_TRES_ABAS)
def test_operador_alcanca_as_tres_abas(cliente, contas, metodo, rota):
    _entrar(cliente, "joao", "senha-forte-456")
    ClienteFalso.ultima = {}
    assert getattr(cliente, metodo)(rota).status_code == 200
    assert ClienteFalso.ultima["headers"]["X-Usuario-Papel"] == "operador"


@pytest.mark.parametrize("metodo,rota", [
    ("get", "/api/notificacoes"), ("put", "/api/notificacoes"),
    ("put", "/api/cidades/OnNet"), ("get", "/api/notificacoes/enviadas"),
    ("get", "/api/fechamentos"), ("post", "/api/fechamentos"),
    ("get", "/api/changelog"),
    # Remarcar e cancelar só por pedido; decidir o pedido é do admin.
    ("put", "/api/agendamentos/7"), ("delete", "/api/agendamentos/7"),
    ("post", "/api/pedidos-de-alteracao/3/aprovar"),
    ("post", "/api/pedidos-de-alteracao/3/recusar"),
    # Rota que ainda não existe nasce PROIBIDA: é o motivo da lista fechada.
    ("get", "/api/rota-que-alguem-vai-criar-amanha"),
    # Variações que tentam casar por prefixo ou atravessar.
    ("put", "/api/agendamentos/7/pedidos/../../7"),
    ("get", "/api/agendamentos/7/pedidos/x"),
    ("get", "/api/historicox"),
])
def test_operador_fica_fora_do_resto(cliente, contas, metodo, rota):
    _entrar(cliente, "joao", "senha-forte-456")
    ClienteFalso.ultima = {}
    assert getattr(cliente, metodo)(rota).status_code == 403
    assert ClienteFalso.ultima == {}, "recusado ANTES de falar com a API"


def test_admin_alcanca_o_que_o_operador_nao(cliente, contas):
    _entrar(cliente, "chefe", "senha-forte-123")
    for metodo, rota in [("get", "/api/fechamentos"), ("put", "/api/agendamentos/7"),
                         ("delete", "/api/agendamentos/7"),
                         ("post", "/api/pedidos-de-alteracao/3/aprovar"),
                         ("get", "/api/notificacoes")]:
        assert getattr(cliente, metodo)(rota).status_code == 200, rota
    assert ClienteFalso.ultima["headers"]["X-Usuario-Papel"] == "admin"


def test_papel_mandado_pelo_navegador_nao_passa(cliente, contas):
    """Quem decide o papel é o banco. Um `X-Usuario-Papel: admin` forjado no
    navegador não pode chegar à API, nem trocar o que o proxy escreveu."""
    _entrar(cliente, "joao", "senha-forte-456")
    cliente.get("/api/agendamentos", headers={"X-Usuario-Papel": "admin"})
    assert ClienteFalso.ultima["headers"]["X-Usuario-Papel"] == "operador"


def test_gestao_de_usuarios_e_so_do_admin(cliente, contas):
    _entrar(cliente, "joao", "senha-forte-456")
    assert cliente.get("/auth/usuarios").status_code == 403
    assert cliente.post("/auth/usuarios",
                        json={"usuario": "x", "senha": "senha-forte-000"}).status_code == 403

    cliente.post("/auth/logout")
    _entrar(cliente, "chefe", "senha-forte-123")
    assert cliente.get("/auth/usuarios").status_code == 200


# ------------------------------------------------- o segredo de máquina
def test_o_painel_token_e_injetado_pelo_proxy(cliente, contas, monkeypatch):
    """O que permite o admin não digitar uma segunda senha: o proxy injeta o
    segundo segredo, como já fazia com o `X-API-Key`.

    O token vai pelo ambiente porque é assim que o `ConfigManager` o lê em
    produção — `set()` numa instância só mudaria aquele objeto em memória, e
    `_painel_token()` cria a sua a cada chamada.
    """
    monkeypatch.setenv("OTRS_PAINEL_TOKEN", "segredo-de-maquina")
    _entrar(cliente, "chefe", "senha-forte-123")

    cliente.get("/api/config")

    assert ClienteFalso.ultima["headers"]["X-Painel-Token"] == "segredo-de-maquina"
    assert ClienteFalso.ultima["headers"]["X-API-Key"] == "token-de-teste"


def test_a_senha_do_painel_do_navegador_nunca_e_repassada(cliente, contas):
    """Desde a v1.42.0 quem decide é a SESSÃO. Repassar um cabeçalho vindo do
    navegador daria a quem o forjasse um caminho paralelo ao papel."""
    _entrar(cliente, "joao", "senha-forte-456")

    cliente.get("/api/historico", headers={"X-Painel-Senha": "tentativa"})

    assert "X-Painel-Senha" not in ClienteFalso.ultima["headers"]


# -------------------------------------------- gestão de usuários pela API
def test_admin_cria_e_exclui_usuario(cliente, contas):
    _entrar(cliente, "chefe", "senha-forte-123")

    novo = cliente.post("/auth/usuarios",
                        json={"usuario": "maria", "senha": "senha-forte-789"})
    assert novo.status_code == 201
    assert "senha_hash" not in novo.json(), "o hash não pode sair na resposta"

    assert cliente.delete(f"/auth/usuarios/{novo.json()['id']}").status_code == 200


def test_nao_exclui_o_ultimo_admin_pela_api(cliente, contas):
    """Regra do sistema, não erro de digitação — daí 409 e não 422."""
    _entrar(cliente, "chefe", "senha-forte-123")

    r = cliente.delete(f"/auth/usuarios/{contas['admin']}")

    assert r.status_code == 409
    assert "único administrador" in r.json()["detail"]


def test_excluir_usuario_derruba_a_sessao_dele(cliente, web, contas):
    """Prova de ponta a ponta da revogação: o operador está logado num
    navegador e perde o acesso na hora, sem esperar o cookie vencer."""
    outro = fastapi_testclient.TestClient(web.app)
    _entrar(outro, "joao", "senha-forte-456")
    assert outro.get("/api/historico").status_code == 200

    _entrar(cliente, "chefe", "senha-forte-123")
    cliente.delete(f"/auth/usuarios/{contas['operador']}")

    assert outro.get("/api/historico").status_code == 401


# ------------------------------------------- codificação dupla e rota livre
# O ASGI decodifica UMA vez. `%252e%252e` chegava ao proxy como o texto
# `%2e%2e`, que a normalização não reconhecia como `..`: a raiz ficava `saude`,
# a rota era tratada como livre e os DOIS segredos seguiam junto. Medido em
# 16/10/2026: a API devolve 404 para `/saude/%2e%2e/config` — o Starlette não
# colapsa `..` depois de decodificar —, então hoje não se alcança `/config`.
# Mas isso é sorte, não desenho, e o teste exige o desenho: requisição anônima
# fora de `GET /api/saude` não leva segredo nenhum para lugar nenhum.
def test_codificacao_dupla_nao_leva_os_segredos(cliente, contas):
    """Prova a ROTA LIVRE EXATA, não o laço de decodificação.

    O `TestClient` usa `httpx` como cliente, e o `httpx` normaliza a URL antes
    de enviar: `%252e%252e` chega ao proxy já como `..`. Então este teste não
    alcança o laço — quem o exercita é `test_normalizar_decodifica_ate_
    estabilizar`, com a entrada que o uvicorn entrega de verdade.
    """
    ClienteFalso.ultima = {}

    r = cliente.get("/api/saude/%252e%252e/config")

    assert r.status_code in (400, 401), r.status_code
    assert ClienteFalso.ultima == {}, (
        "a requisição anônima chegou na API — com o X-API-Key e o "
        "X-Painel-Token injetados")


def test_rota_livre_e_so_leitura(cliente, contas):
    """O Kuma faz GET em `/api/saude` e nada mais.

    Antes, qualquer método em qualquer caminho começado por `saude` passava
    sem sessão — e lia o corpo inteiro na RAM antes de a API recusar.
    """
    ClienteFalso.ultima = {}

    r = cliente.post("/api/saude", content=b"x" * 1000)

    assert r.status_code == 401
    assert ClienteFalso.ultima == {}, "o POST anônimo chegou na API"


def test_a_rota_livre_nao_carrega_segredo(cliente, contas):
    """`/saude` responde sem token; injetá-lo ali não servia para nada além
    de fazer a segurança depender de nenhuma rota colapsar `..`."""
    ClienteFalso.ultima = {}

    assert cliente.get("/api/saude").status_code == 200

    enviados = ClienteFalso.ultima.get("headers") or {}
    assert "X-API-Key" not in enviados, "a rota livre levou o X-API-Key"
    assert "X-Painel-Token" not in enviados, "a rota livre levou o X-Painel-Token"


@pytest.mark.parametrize("caminho", ["/api/historico%3fx=1", "/api/historico%23x",
                                     "/api/historico%5c..%5cconfig"])
def test_caractere_que_muda_o_parse_e_recusado(cliente, contas, caminho):
    """`?` e `#` decodificados virariam query e fragmento no `httpx`, e a barra invertida
    é separador em alguns servidores: o que a API receberia não seria o que
    o portão autorizou."""
    _entrar(cliente, "chefe", "senha-forte-123")
    ClienteFalso.ultima = {}

    assert cliente.get(caminho).status_code == 400
    assert ClienteFalso.ultima == {}


def test_corpo_acima_do_teto_e_recusado(web, cliente, contas, monkeypatch):
    """Sem teto, `await request.body()` punha na RAM o que viesse."""
    monkeypatch.setattr(web, "TETO_CORPO_PROXY", 100)
    _entrar(cliente, "chefe", "senha-forte-123")
    ClienteFalso.ultima = {}

    r = cliente.post("/api/agendamentos", content=b"x" * 500,
                     headers={"content-type": "application/octet-stream"})

    assert r.status_code == 413
    assert ClienteFalso.ultima == {}, "o corpo gigante foi repassado à API"


def test_corpo_sem_content_length_tambem_tem_teto(web, cliente, contas, monkeypatch):
    """A camada que importa é a leitura em pedaços, não o cabeçalho.

    O `content-length` é declarado pelo cliente: pode mentir, e com
    `Transfer-Encoding: chunked` nem existe. A checagem dele só poupa ler o
    corpo; quem garante o teto é a contagem dos pedaços.
    """
    monkeypatch.setattr(web, "TETO_CORPO_PROXY", 100)
    _entrar(cliente, "chefe", "senha-forte-123")
    ClienteFalso.ultima = {}

    def em_pedacos():
        for _ in range(10):
            yield b"x" * 50

    r = cliente.post("/api/agendamentos", content=em_pedacos(),
                     headers={"content-type": "application/octet-stream"})

    assert r.status_code == 413
    assert ClienteFalso.ultima == {}


# ------------------------------------------------ o laço de decodificação
# Testado DIRETO na função, e não pelo cliente HTTP, por um motivo medido em
# 16/10/2026: o `TestClient` pré-decodifica a URL (o proxy recebe `x/../config`
# tanto para `%2e%2e` quanto para `%252e%252e`), então nenhum teste de
# integração exercita o laço — a mutação provou, deixando dois testes verdes
# sem ele. Sob uvicorn de verdade o ASGI decodifica UMA vez: com um escopo cru
# montado como o uvicorn monta, o proxy recebeu o texto literal
# `x/%2e%2e/config`. É essa a entrada que importa, e é ela que vai aqui.
@pytest.mark.parametrize("como_chega,esperado", [
    ("x/%2e%2e/config", "config"),          # codificação dupla, já decodificada 1x
    ("saude/%2e%2e/config", "config"),      # o caso da rota livre
    ("saude/%2E%2E/execucoes", "execucoes"),
    ("a/%252e%252e/b", "b"),                # tripla
])
def test_normalizar_decodifica_ate_estabilizar(como_chega, esperado):
    from web_server import normalizar_caminho

    assert normalizar_caminho(como_chega) == esperado, (
        "%r saiu como %r: o `..` codificado passou intacto pela "
        "normalização, e a raiz classificada não é a rota de destino"
        % (como_chega, normalizar_caminho(como_chega)))


def test_codificacao_aninhada_demais_e_recusada():
    """Quatro camadas não têm uso legítimo nesta API — e um limite fixo de
    passadas, sem recusa, deixaria a última camada passar codificada."""
    import web_server

    with pytest.raises(web_server.CaminhoInvalido):
        web_server.normalizar_caminho("a/%2525252e%2525252e/b")
