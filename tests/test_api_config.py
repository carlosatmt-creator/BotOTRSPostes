"""Rotas de configuração da API — a aba "Configurações" pela porta HTTP.

Estas rotas alcançam o `.env`, onde mora a senha do OTRS. Por isso a maior
parte dos testes aqui é sobre o que elas **recusam**, não sobre o que gravam.

O isolamento vem da fixture `core`, que desde a v1.24.0 também redireciona
`.env`, `cidades.json`, `notificacoes.json` e o arquivo de lockout — sem isso
um teste destes reescreveria os arquivos reais do projeto.
"""
import json
import os

import pytest

fastapi_testclient = pytest.importorskip("fastapi.testclient")

SENHA = "senha-do-painel"


@pytest.fixture
def cliente(core, tmp_path, monkeypatch):
    """TestClient com token de API e senha de painel já configurados."""
    # `.env` do diretório temporário: é dele que o ConfigManager vai ler.
    (tmp_path / ".env").write_text(
        "USUARIO=robo.teste\n"
        "SENHA=senha-do-otrs\n"
        "URL_SISTEMA=https://otrs.exemplo/\n"
        "TIMEOUT_PADRAO=20\n"
        f"SENHA_PAINEL_ADMIN={SENHA}\n",
        encoding="utf-8",
    )
    # O ConfigManager lê do os.environ depois do load_dotenv; sem limpar, o
    # ambiente da máquina que roda os testes vazaria para dentro do teste.
    for chave in ("USUARIO", "SENHA", "URL_SISTEMA", "SENHA_PAINEL_ADMIN",
                  "SENHA_PAINEL_ADMIN_HASH", "TIMEOUT_PADRAO"):
        monkeypatch.delenv(chave, raising=False)
    monkeypatch.setenv("OTRS_API_TOKEN", "token-de-teste")
    # O `.env` desta fixture usa um OTRS de mentira; sem isto a validação da
    # URL (v1.61.0) recusaria devolver a configuração lida.
    monkeypatch.setenv("OTRS_URL_HOSTS_PERMITIDOS", "otrs.exemplo")

    import api
    c = fastapi_testclient.TestClient(api.app)
    c.headers.update({"X-API-Key": "token-de-teste", "X-Painel-Senha": SENHA})
    return c


def _env(tmp_path):
    return (tmp_path / ".env").read_text(encoding="utf-8")


# --------------------------------------------------------------------------
# Os dois níveis de segredo
# --------------------------------------------------------------------------
def test_configuracao_exige_os_dois_segredos(cliente):
    """Token de API sozinho não abre a configuração.

    O `X-API-Key` autoriza abrir chamado. Estas rotas alcançam a senha do OTRS —
    privilégio maior. Com um segredo só, qualquer front que guardasse o token
    para criar chamados poderia reescrever as credenciais do robô.
    """
    assert cliente.get("/config", headers={"X-Painel-Senha": ""}).status_code == 401
    assert cliente.get("/config", headers={"X-Painel-Senha": "errada"}).status_code == 401
    assert cliente.put("/config", json={"USUARIO": "x"},
                       headers={"X-Painel-Senha": "errada"}).status_code == 401
    # E a senha do painel sozinha também não basta.
    assert cliente.get("/config", headers={"X-API-Key": "errado"}).status_code == 401


def test_senha_errada_bloqueia_depois_de_cinco_tentativas(cliente, core):
    """O bloqueio é o mesmo da aba: a proteção não pode depender da porta usada."""
    for _ in range(core.LOCKOUT_MAX_TENTATIVAS):
        cliente.get("/config", headers={"X-Painel-Senha": "chute"})

    bloqueado, _ate = core._painel_esta_bloqueado()
    assert bloqueado, "cinco erros deveriam bloquear o painel"
    # E aí nem a senha CERTA passa — é o que "bloqueado" significa.
    r = cliente.get("/config")
    assert r.status_code == 429
    assert "bloqueado" in r.json()["detail"].lower()


def test_acesso_reporta_bloqueio_para_a_tela_de_login(cliente, core):
    """`/config/acesso` diz até quando está bloqueado; as outras só dão 401."""
    assert cliente.post("/config/acesso").json()["ok"] is True

    for _ in range(core.LOCKOUT_MAX_TENTATIVAS):
        cliente.post("/config/acesso", headers={"X-Painel-Senha": "chute"})
    r = cliente.post("/config/acesso")
    assert r.status_code == 429


def test_tentativas_simultaneas_nao_perdem_incremento(core):
    """Cinco erros trancam o painel — mas só se os cinco forem CONTADOS.

    O contador vive num JSON, e o ler-somar-gravar rodava sem trava nenhuma. O
    FastAPI atende dependência síncrona numa threadpool, então tentativas
    chegando juntas liam o mesmo valor e a última gravação apagava o
    incremento das outras. Na prática isso alarga a janela de chutes contra a
    senha do painel: quem erra em paralelo conta menos do que erra em fila.
    """
    import threading

    from core import seguranca as s   # o módulo DONO do caminho já isolado

    erros = []

    def errar():
        try:
            s._registrar_tentativa_falha_painel()
        except Exception as e:      # pragma: no cover - só para o assert falar
            erros.append(e)

    fios = [threading.Thread(target=errar) for _ in range(20)]
    for f in fios:
        f.start()
    for f in fios:
        f.join()

    assert not erros
    assert s._ler_lockout()["tentativas"] == 20, \
        "toda tentativa errada precisa ser contada, mesmo chegando junto"


def test_acerto_zera_o_contador(cliente, core):
    for _ in range(core.LOCKOUT_MAX_TENTATIVAS - 1):
        cliente.get("/config", headers={"X-Painel-Senha": "chute"})
    assert cliente.get("/config").status_code == 200

    # Depois do acerto, o contador recomeça: mais uma errada não bloqueia.
    cliente.get("/config", headers={"X-Painel-Senha": "chute"})
    assert core._painel_esta_bloqueado()[0] is False


# --------------------------------------------------------------------------
# Leitura
# --------------------------------------------------------------------------
def test_leitura_nunca_devolve_a_senha_do_otrs(cliente):
    """A senha só entra, nunca sai — a resposta diz apenas se está definida."""
    corpo = cliente.get("/config").json()
    assert corpo["SENHA"] is None
    assert corpo["senha_configurada"] is True
    assert "senha-do-otrs" not in json.dumps(corpo)


def test_leitura_nao_expoe_a_senha_do_painel(cliente):
    """Nem a do painel, nem o hash dela: não estão na lista de chaves editáveis."""
    corpo = json.dumps(cliente.get("/config").json())
    assert SENHA not in corpo
    assert "SENHA_PAINEL_ADMIN" not in corpo


def test_leitura_devolve_tipos_uteis_para_um_front(cliente):
    corpo = cliente.get("/config").json()
    assert corpo["USUARIO"] == "robo.teste"
    assert corpo["TIMEOUT_PADRAO"] == 20            # número, não "20"
    assert isinstance(corpo["MODO_HEADLESS"], bool)


# --------------------------------------------------------------------------
# Escrita: a lista fechada
# --------------------------------------------------------------------------
def test_recusa_chave_fora_da_lista(cliente, tmp_path):
    """Gravar `.env` arbitrário seria escalada de privilégio.

    Com chave livre dava para fixar `OTRS_API_TOKEN` num valor conhecido (e se
    autorizar sozinho) ou regravar `SENHA_PAINEL_ADMIN` em texto puro, desfazendo
    o hash. O `extra="forbid"` do modelo recusa antes de chegar ao arquivo.
    """
    antes = _env(tmp_path)
    for chave, valor in [("OTRS_API_TOKEN", "meu-token"),
                         ("SENHA_PAINEL_ADMIN", "nova"),
                         ("SENHA_PAINEL_ADMIN_HASH", "x"),
                         ("EVOLUTION_API_KEY", "y")]:
        r = cliente.put("/config", json={chave: valor})
        assert r.status_code == 422, f"'{chave}' não podia ser aceita"
    assert _env(tmp_path) == antes, "nenhuma dessas tentativas podia tocar no .env"


def test_chave_proibida_junto_com_uma_valida_recusa_tudo(cliente, tmp_path):
    """Sem `extra="forbid"` o Pydantic IGNORA o campo desconhecido em silêncio.

    O `.env` ficaria a salvo de qualquer forma — o código só grava o que está na
    lista —, mas a resposta seria 200 e quem chamou sairia achando que mudou o
    token. Recusar o pedido inteiro é a única resposta honesta.
    """
    antes = _env(tmp_path)
    r = cliente.put("/config", json={"USUARIO": "valido", "OTRS_API_TOKEN": "invasor"})
    assert r.status_code == 422
    assert _env(tmp_path) == antes, "nem o campo válido podia ser gravado"


def test_o_que_a_leitura_publica_a_escrita_aceita(cliente):
    """`GET /config` e `PUT /config` precisam falar da MESMA lista fechada.

    O modelo de escrita é `extra="forbid"`, então uma chave que a leitura
    publica e o modelo não declara faz o round-trip mais óbvio (ler, mudar um
    campo, devolver o objeto inteiro) responder 422 sem gravar nada. Foi o que
    aconteceu com `TIMEOUT_PAGE_LOAD`/`TIMEOUT_SCRIPT`, acrescentados à lista
    na v1.40.0 e esquecidos aqui.
    """
    import api
    from core import CHAVES_EDITAVEIS_PAINEL

    faltando = set(CHAVES_EDITAVEIS_PAINEL) - set(api.ConfigPainel.model_fields)
    assert not faltando, f"editáveis que o PUT /config recusa: {sorted(faltando)}"

    lido = cliente.get("/config").json()
    devolver = {k: v for k, v in lido.items()
                if k in CHAVES_EDITAVEIS_PAINEL and v is not None}
    assert cliente.put("/config", json=devolver).status_code == 200, \
        "devolver o que a leitura entregou tem que ser aceito"


def test_quebra_de_linha_no_valor_nao_cria_chave_nova(cliente, tmp_path):
    """A lista fechada é por CHAVE; o `.env` é por LINHA.

    Um valor com `\\n` dentro escapava da lista inteira: o arquivo é uma chave
    por linha, então `URL_SISTEMA=http://x\\nOTRS_API_TOKEN=escolhido` gravava
    DUAS chaves — e a segunda é justamente a que autoriza escrever na API. Era
    o mesmo `test_recusa_chave_fora_da_lista` acima, por dentro de um campo
    aceito.
    """
    antes = _env(tmp_path)
    for chave, valor in [
        ("URL_SISTEMA", "https://otrs.exemplo/\nOTRS_API_TOKEN=escolhido-por-mim"),
        ("USUARIO", "robo\nSENHA_PAINEL_ADMIN=minha-senha"),
        ("SENHA", "x\rOTRS_PAINEL_TOKEN=meu"),
    ]:
        r = cliente.put("/config", json={chave: valor})
        assert r.status_code == 422, f"'{chave}' com quebra de linha não podia passar"

    env = _env(tmp_path)
    assert env == antes, "nenhuma dessas tentativas podia tocar no .env"
    assert "OTRS_API_TOKEN" not in env
    assert "OTRS_PAINEL_TOKEN" not in env


def test_grava_so_o_que_foi_enviado(cliente, tmp_path):
    r = cliente.put("/config", json={"USUARIO": "novo.usuario", "TIMEOUT_LOGIN": 30})
    assert r.status_code == 200
    assert r.json()["alteradas"] == ["TIMEOUT_LOGIN", "USUARIO"]

    env = _env(tmp_path)
    assert "USUARIO=novo.usuario" in env
    assert "TIMEOUT_LOGIN=30" in env
    assert "URL_SISTEMA=https://otrs.exemplo/" in env, "o que não foi enviado fica como estava"


def test_senha_em_branco_mantem_a_atual(cliente, tmp_path):
    """Campo vazio significa "manter", como na aba.

    Apagar a credencial por omissão deixaria o robô sem login, e o erro só
    apareceria na próxima execução — longe de quem mexeu na configuração.

    O status importa tanto quanto o arquivo: sem o descarte do campo vazio, a
    validação recusa com 422 e o `.env` fica igual do mesmo jeito — o teste
    passaria sem que o comportamento fosse o certo.
    """
    r = cliente.put("/config", json={"USUARIO": "outro", "SENHA": ""})
    assert r.status_code == 200, "senha em branco é 'manter', não erro"
    assert "SENHA" not in r.json()["alteradas"]

    env = _env(tmp_path)
    assert "SENHA=senha-do-otrs" in env
    assert "USUARIO=outro" in env, "o resto do pedido tinha que ser gravado"


def test_troca_a_senha_quando_vem_preenchida(cliente, tmp_path):
    assert cliente.put("/config", json={"SENHA": "senha-nova"}).status_code == 200
    assert "SENHA=senha-nova" in _env(tmp_path)


def test_recusa_timeout_que_nao_e_numero(cliente, tmp_path):
    """A tela tem um humano olhando; a API não.

    Um `TIMEOUT_PADRAO=abc` só apareceria como falha do robô no meio de uma
    execução, longe da causa.
    """
    antes = _env(tmp_path)
    assert cliente.put("/config", json={"TIMEOUT_PADRAO": "abc"}).status_code == 422
    assert cliente.put("/config", json={"TIMEOUT_PADRAO": 0}).status_code == 422
    assert cliente.put("/config", json={"NUMERO_TENTATIVAS": -1}).status_code == 422
    assert _env(tmp_path) == antes


def test_recusa_corpo_vazio(cliente):
    assert cliente.put("/config", json={}).status_code == 422


# --------------------------------------------------------------------------
# Conversão da senha do painel para hash
# --------------------------------------------------------------------------
def test_converte_senha_do_painel_para_hash(cliente, tmp_path, core):
    r = cliente.post("/config/senha/proteger")
    assert r.status_code == 200 and r.json()["convertida"] is True

    env = _env(tmp_path)
    assert f"SENHA_PAINEL_ADMIN={SENHA}" not in env, "o texto puro tem que sumir"
    assert "SENHA_PAINEL_ADMIN_HASH=pbkdf2_sha256:" in env
    # E a mesma senha continua entrando.
    assert cliente.post("/config/acesso").json()["ok"] is True


def test_converter_e_idempotente(cliente):
    cliente.post("/config/senha/proteger")
    r = cliente.post("/config/senha/proteger")
    assert r.status_code == 200 and r.json()["convertida"] is False


def test_converter_exige_a_senha_atual(cliente, tmp_path):
    """A rota não aceita senha nova — não pode virar um jeito de trocar a senha
    do painel sem saber a atual."""
    antes = _env(tmp_path)
    assert cliente.post("/config/senha/proteger",
                        headers={"X-Painel-Senha": "outra"}).status_code == 401
    assert _env(tmp_path) == antes


def test_converter_funciona_pelo_token_do_painel(cliente, tmp_path, core,
                                                 monkeypatch):
    """Quem entra pela tela desde a v1.42.0 é um admin autenticado por SESSÃO e
    não digita senha nenhuma — o proxy injeta o `X-Painel-Token`.

    Enquanto a rota hasheava o valor do CABEÇALHO, este caminho gravava o hash
    de `None` e o admin ficava trancado para fora com a senha certa. Por isso a
    conversão lê o texto puro do `.env`: é a mesma senha que o cabeçalho teria
    de casar, e é a única que o admin da tela consegue provar.
    """
    monkeypatch.setenv("OTRS_PAINEL_TOKEN", "token-de-maquina-bem-longo")
    # Sem isto o teste seria teatro: o fixture põe `X-Painel-Senha` em TODA
    # requisição, então a rota acharia a senha no cabeçalho e passaria mesmo
    # com o caminho do token quebrado. O front de verdade não manda esse
    # cabeçalho — ninguém digitou senha nenhuma.
    del cliente.headers["X-Painel-Senha"]

    r = cliente.post("/config/senha/proteger",
                     headers={"X-Painel-Token": "token-de-maquina-bem-longo"})
    assert r.status_code == 200 and r.json()["convertida"] is True

    env = _env(tmp_path)
    assert f"SENHA_PAINEL_ADMIN={SENHA}" not in env
    assert "SENHA_PAINEL_ADMIN_HASH=pbkdf2_sha256:" in env
    # O que prova que hasheou a senha CERTA, e não o cabeçalho ausente.
    assert cliente.post("/config/acesso",
                        headers={"X-Painel-Senha": SENHA}).json()["ok"] is True


# --------------------------------------------------------------------------
# Cidades
# --------------------------------------------------------------------------
def test_grava_cidades_e_atualiza_o_mapa_em_memoria(cliente, core, tmp_path):
    r = cliente.put("/cidades/OnNet", json={"Patos de Minas": "Alto Paranaíba",
                                            "Cidade Nova": "Alto Paranaíba"})
    assert r.status_code == 200 and r.json()["cidades"] == 2

    gravado = json.loads((tmp_path / "cidades.json").read_text(encoding="utf-8"))
    assert gravado["OnNet"] == {"Patos de Minas": "Alto Paranaíba",
                                "Cidade Nova": "Alto Paranaíba"}
    # Sem a atualização em memória, a cidade nova só apareceria no formulário
    # depois de reiniciar o processo.
    assert "Cidade Nova" in core.obter_cidades_empresa("OnNet")


def test_cidades_substitui_em_vez_de_mesclar(cliente, core):
    """A grade inteira é o estado desejado — mesclar impediria remover cidade."""
    cliente.put("/cidades/OnNet", json={"Patos de Minas": "Alto Paranaíba"})
    assert core.obter_cidades_empresa("OnNet") == ["Patos de Minas"]


def test_recusa_lista_de_cidades_vazia(cliente, core, tmp_path):
    """cidades.json vazio derruba o app inteiro na próxima carga."""
    antes = dict(core.CIDADES_POR_EMPRESA["OnNet"])
    assert cliente.put("/cidades/OnNet", json={}).status_code == 422
    assert core.CIDADES_POR_EMPRESA["OnNet"] == antes
    assert not (tmp_path / "cidades.json").exists()


def test_recusa_cidade_sem_regional(cliente):
    r = cliente.put("/cidades/OnNet", json={"Patos de Minas": "Alto Paranaíba",
                                            "Sem Regional": ""})
    assert r.status_code == 422
    assert "Sem Regional" in r.json()["detail"]


def test_recusa_empresa_desconhecida(cliente):
    assert cliente.put("/cidades/Inexistente", json={"X": "Y"}).status_code == 404


def test_gravar_cidades_exige_a_senha_do_painel(cliente, core):
    """Diferente de `/config`, esta rota depende só da lista de dependências.

    `GET|PUT /config` recebem o ConfigManager por `Depends(exigir_senha_do_painel)`
    no próprio parâmetro, então continuariam protegidas mesmo se alguém tirasse
    a dependência da lista. Aqui não há essa segunda amarra — e um cidades.json
    reescrito por quem só tem o token derruba o app inteiro na próxima carga.
    """
    antes = dict(core.CIDADES_POR_EMPRESA["OnNet"])
    r = cliente.put("/cidades/OnNet", json={"Só Essa": "Alto Paranaíba"},
                    headers={"X-Painel-Senha": "errada"})
    assert r.status_code == 401
    assert core.CIDADES_POR_EMPRESA["OnNet"] == antes


def test_avisa_sobre_regional_sem_fila_mas_grava(cliente, core, tmp_path):
    """Regional sem fila ROT é aviso, não erro — e a gravação acontece MESMO ASSIM.

    O dado existente já pode estar assim (foi o caso de "São Paulo"), e recusar
    tudo impediria de corrigir o resto. Mas quem chamou precisa saber: chamado
    dessas cidades **falha antes de criar qualquer coisa no OTRS**. Não é só
    detalhe de redação — o docstring daqui dizia "falha depois de criar o pai",
    que era verdade até a fila do filho ser conferida junto com a da empresa,
    antes do `#submitRichText` (ver
    `test_a_fila_do_filho_e_conferida_ANTES_de_criar_o_pai`, em test_robo.py).
    Pai órfão era exatamente o que aquela mudança eliminou.

    O nome do teste promete duas coisas e a versão anterior só conferia uma:
    que a palavra "Regional Fantasma" aparecia em algum aviso. Nada exigia que
    a lista tivesse sido GRAVADA — a rota podia devolver 200, avisar bonito e
    descartar o mapa, e o teste seguiria verde. Nem que o aviso dissesse do QUE
    se trata, nem que a regional que TEM fila ficasse de fora dele.
    """
    novo_mapa = {"Patos de Minas": "Alto Paranaíba", "Cidade X": "Regional Fantasma"}
    r = cliente.put("/cidades/OnNet", json=novo_mapa)
    assert r.status_code == 200

    avisos = r.json()["avisos"]
    assert any("Regional Fantasma" in a and "fila ROT" in a for a in avisos), (
        f"o aviso precisa nomear a regional E o motivo; veio: {avisos}"
    )
    assert not any("Alto Paranaíba" in a for a in avisos), (
        "regional COM fila ROT mapeada não pode entrar no aviso: avisar sobre "
        "todas é o mesmo que não avisar sobre nenhuma"
    )

    # A metade "mas grava", que não tinha asserção nenhuma. Tem que valer nos
    # dois lugares: no mapa em memória (é dele que o formulário se serve) e no
    # cidades.json (é dele que o processo se serve ao reiniciar).
    assert core.CIDADES_POR_EMPRESA["OnNet"] == novo_mapa
    do_disco = json.loads((tmp_path / "cidades.json").read_text(encoding="utf-8"))
    assert do_disco["OnNet"] == novo_mapa
    assert "Sempre" in do_disco, "gravar uma empresa não pode apagar as outras"


# --------------------------------------------------------------------------
# Notificações de WhatsApp
# --------------------------------------------------------------------------
@pytest.fixture
def notif_valida():
    return {
        "enviar_supervisor": True,
        "supervisores": {"Fulano": {"numero": "5534912345678", "ativo": True}},
        "por_regional": {"Alto Paranaíba": "Fulano"},
        "por_cidade": {},
        "copia_fixa": {"ativo": False, "nome": "Fixo", "numero": ""},
    }


def test_grava_e_le_notificacoes(cliente, notif_valida, tmp_path):
    assert cliente.put("/notificacoes", json=notif_valida).status_code == 200
    assert (tmp_path / "notificacoes.json").exists()

    lido = cliente.get("/notificacoes").json()
    assert lido["supervisores"]["Fulano"]["numero"] == "5534912345678"
    assert lido["por_regional"]["Alto Paranaíba"] == "Fulano"


def test_notificacoes_exige_a_senha_do_painel(cliente):
    """O arquivo tem telefone de gente — a leitura também é protegida."""
    assert cliente.get("/notificacoes", headers={"X-Painel-Senha": "errada"}).status_code == 401


def test_recusa_atribuicao_para_supervisor_que_nao_existe(cliente, notif_valida):
    """É o erro que falha em SILÊNCIO: a cidade simplesmente deixa de notificar."""
    ruim = dict(notif_valida, por_regional={"Alto Paranaíba": "Sicrano"})
    r = cliente.put("/notificacoes", json=ruim)
    assert r.status_code == 422
    assert "Sicrano" in r.json()["detail"]


def test_recusa_numero_mal_formado(cliente, notif_valida):
    ruim = dict(notif_valida,
                supervisores={"Fulano": {"numero": "912345678", "ativo": True}})
    r = cliente.put("/notificacoes", json=ruim)
    assert r.status_code == 422
    assert "55" in r.json()["detail"]


def test_recusa_copia_fixa_ligada_sem_numero(cliente, notif_valida):
    ruim = dict(notif_valida, copia_fixa={"ativo": True, "nome": "Fixo", "numero": ""})
    assert cliente.put("/notificacoes", json=ruim).status_code == 422


def test_simulador_mostra_quem_receberia(cliente, notif_valida):
    cliente.put("/notificacoes", json=notif_valida)
    r = cliente.get("/notificacoes/simular", params={"cidade": "Patos de Minas"})
    assert r.status_code == 200

    corpo = r.json()
    assert corpo["regional"] == "Alto Paranaíba"
    assert corpo["destinos"] == [{"rotulo": "Supervisor Fulano", "numero": "5534912345678"}]


def test_simulador_recusa_cidade_desconhecida(cliente):
    assert cliente.get("/notificacoes/simular",
                       params={"cidade": "Narnia"}).status_code == 404


def test_supervisor_desativado_nao_recebe(cliente, notif_valida):
    """Desmarcar "Ativo" suspende sem perder as atribuições."""
    notif_valida["supervisores"]["Fulano"]["ativo"] = False
    cliente.put("/notificacoes", json=notif_valida)
    r = cliente.get("/notificacoes/simular", params={"cidade": "Patos de Minas"})
    assert r.json()["destinos"] == []


# --------------------------------------------------------------------------
# O que estas rotas NÃO fazem
# --------------------------------------------------------------------------
def test_nenhuma_rota_de_configuracao_aciona_o_robo(cliente, monkeypatch):
    """Atualizar o status do Histórico ficou de fora de propósito.

    É a única operação da tela que não tem rota: ela abre uma página do OTRS por
    chamado e não cabe numa requisição HTTP. Para existir aqui precisaria virar
    um tipo novo de trabalho na fila — a de hoje só sabe criar chamado. Este
    teste falha se alguém resolver o problema pelo caminho errado.
    """
    import core.robo

    def explodir(*_a, **_k):
        raise AssertionError("rota de configuração não pode instanciar o robô")

    monkeypatch.setattr(core.robo, "OTRSRobot", explodir)

    cliente.get("/config")
    cliente.put("/config", json={"USUARIO": "x"})
    cliente.get("/notificacoes")
    cliente.get("/notificacoes/simular", params={"cidade": "Patos de Minas"})
    cliente.put("/cidades/OnNet", json={"Patos de Minas": "Alto Paranaíba"})


def test_o_env_real_do_projeto_nunca_e_tocado(cliente, tmp_path):
    """Guarda-corpo do próprio teste: se o isolamento do .env falhar, falha aqui.

    Sem isto, um erro na fixture faria a suíte reescrever o `.env` de quem
    roda os testes — com as credenciais reais do OTRS dentro.
    """
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    real = os.path.join(raiz, ".env")
    antes = open(real, "rb").read() if os.path.exists(real) else None

    cliente.put("/config", json={"USUARIO": "escrita-de-teste"})

    depois = open(real, "rb").read() if os.path.exists(real) else None
    assert depois == antes, "a suíte escreveu no .env real do projeto"
    assert "escrita-de-teste" in _env(tmp_path), "a escrita foi para o .env temporário"


def test_url_de_outro_host_nao_e_gravada(cliente, tmp_path):
    """É na `URL_SISTEMA` que o robô digita a senha do OTRS. Pela rota, e com o
    status E o conteúdo do `.env` conferidos (um só dos dois já enganou antes)."""
    antes = _env(tmp_path)

    for url in ("https://evil.com/", "http://otrs.exemplo/", "https://otrs.exemplo.evil.com/"):
        r = cliente.put("/config", json={"URL_SISTEMA": url})
        assert r.status_code == 422, url

    assert _env(tmp_path) == antes
    assert cliente.put("/config", json={"URL_SISTEMA": "https://otrs.exemplo/novo"}).status_code == 200


# --------------------------------------------------------------------------
# Uai Telecom / FlowISP (v1.67.0)
# --------------------------------------------------------------------------
def test_credenciais_do_flowisp_pelo_painel(cliente, tmp_path, monkeypatch):
    for chave in ("FLOWISP_EMAIL", "FLOWISP_SENHA"):
        monkeypatch.delenv(chave, raising=False)
    lido = cliente.get("/config").json()
    assert lido["FLOWISP_SENHA"] is None and lido["flowisp_senha_configurada"] is False

    r = cliente.put("/config", json={"FLOWISP_EMAIL": "carlos@uai", "FLOWISP_SENHA": "s3nh@"})
    assert r.status_code == 200, r.text
    assert "FLOWISP_EMAIL=carlos@uai" in _env(tmp_path)
    lido = cliente.get("/config").json()
    assert lido["flowisp_senha_configurada"] is True
    assert "s3nh@" not in json.dumps(lido), "segredo nunca sai na leitura"

    # Em branco = manter, igual à senha do OTRS.
    assert cliente.put("/config", json={"FLOWISP_SENHA": "  "}).status_code == 200
    assert "s3nh@" in _env(tmp_path)


def test_trocar_a_conta_do_flowisp_esquece_os_responsaveis(cliente, monkeypatch):
    import api
    chamadas = []
    monkeypatch.setattr(api, "limpar_cache_de_responsaveis", lambda: chamadas.append(1))
    cliente.put("/config", json={"TIMEOUT_PADRAO": 25})
    assert chamadas == [], "mudar outra coisa não precisa reler o FlowISP"
    cliente.put("/config", json={"FLOWISP_EMAIL": "outro@uai"})
    assert chamadas == [1]


def test_uai_ganha_cidades_pela_aba_sem_aviso_de_fila(cliente, core):
    """A Uai nasce sem cidade nenhuma; sem isto a primeira não teria como entrar.
    E ela não tem fila no OTRS, então o aviso de 'fila ROT' seria mentira."""
    from core import CIDADES_POR_EMPRESA
    assert "Uai Telecom" not in CIDADES_POR_EMPRESA
    r = cliente.put("/cidades/Uai Telecom", json={"Paracatu": "Noroeste"})
    assert r.status_code == 200, r.text
    assert r.json()["avisos"] == []
    assert CIDADES_POR_EMPRESA["Uai Telecom"] == {"Paracatu": "Noroeste"}
    # Empresa inventada continua recusada.
    assert cliente.put("/cidades/Inventada", json={"X": "Y"}).status_code == 404
