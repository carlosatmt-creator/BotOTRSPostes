"""API HTTP sobre o núcleo.

Usa o TestClient do FastAPI, então nada sobe servidor de verdade nem toca o
OTRS. O isolamento do banco vem da fixture `core`, como no resto da suíte.
"""
from datetime import timedelta

import pytest

fastapi_testclient = pytest.importorskip("fastapi.testclient")


@pytest.fixture
def cliente(core, monkeypatch):
    """TestClient com o núcleo já isolado em diretório temporário.

    O `api` é importado DEPOIS da fixture `core` para que os monkeypatches de
    caminho já estejam valendo quando o módulo resolver seus imports.
    """
    monkeypatch.setenv("OTRS_API_TOKEN", "token-de-teste")
    import api
    c = fastapi_testclient.TestClient(api.app)
    c.headers.update({"X-API-Key": "token-de-teste"})
    return c


@pytest.fixture
def corpo_valido(core):
    obra = (core.agora_br() + timedelta(days=6)).date()
    return {
        "empresa": "OnNet",
        "cidade": "Patos de Minas",
        "data_obra": obra.isoformat(),
        "assunto": f"Troca de postes {obra.strftime('%d/%m/%Y')} - Patos de Minas",
        "localizacao": "https://maps.google.com/?q=-18.57,-46.51",
        "horario": "08:00 às 17:00",
    }


# ---------------------------------------------------------------- leitura
def test_saude_responde(cliente, core, backup_recente):
    """Desde a v1.26.0 o codigo HTTP e o alarme: 503 quando ha problema.

    Sem sinal de vida do executor o sistema esta doente de verdade - nenhum
    agendamento dispararia -, entao 200 ali seria mentira. Ver test_saude.py.
    """
    assert cliente.get("/saude").status_code == 503

    core.registrar_heartbeat()
    r = cliente.get("/saude")
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert "agendamentos_abertos" in r.json()


def test_saude_traz_o_que_o_cabecalho_precisa(cliente, core, backup_recente):
    """Versão e limiares saem por aqui para não virarem número repetido no front.

    O cabeçalho acende um sinal por assunto (sistema, disco, executor) e mostra
    a versão. Se o limiar do disco fosse escrito no bundle, mudar
    `OTRS_LIMIAR_DISCO_PCT` deixaria a tela verde com o disco estourado até
    alguém lembrar de atualizar os dois lados.
    """
    core.registrar_heartbeat()
    corpo = cliente.get("/saude").json()

    assert corpo["versao"], "sem isso o cabeçalho não tem o que mostrar"
    assert corpo["disco"]["limite_percentual"] == core.LIMIAR_DISCO_ALERTA
    assert corpo["executor"]["limite_segundos"] > 0


def test_saude_ainda_explica_com_o_banco_de_agendamentos_fora(cliente, core, monkeypatch):
    """O 503 só é útil porque vem com CORPO — o Kuma só repassa "status code".

    `listar_agendamentos` roda DEPOIS de `diagnostico()`: um banco travado ali
    matava a rota com 500 e vazio, levando junto o retrato que ela acabou de
    montar. Era a única rota que existe para explicar o problema morrendo sem
    explicar nada.
    """
    import api

    def banco_travado(*_a, **_k):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(api, "listar_agendamentos", banco_travado)

    r = cliente.get("/saude")
    assert r.status_code in (200, 503), "500 aqui seria a rota morrendo calada"
    corpo = r.json()
    assert "problemas" in corpo and "disco" in corpo and "executor" in corpo
    assert corpo["agendamentos_abertos"] == 0


def test_cidades_lista_e_filtra(cliente):
    todas = cliente.get("/cidades").json()
    assert "OnNet" in todas and "Sempre" in todas

    so_onnet = cliente.get("/cidades", params={"empresa": "OnNet"}).json()
    assert set(so_onnet) == {"OnNet"}
    assert cliente.get("/cidades", params={"empresa": "Inexistente"}).status_code == 404


def test_leitura_de_horario_expoe_o_parsing(cliente):
    r = cliente.get("/horario/leitura", params={"texto": "Das 8 às 17h"}).json()
    assert r["horario_lido"] == "08:00"

    r = cliente.get("/horario/leitura", params={"texto": "Não informado"}).json()
    assert r["horario_lido"] is None, "None diz que a hora é padrão, não lida"
    assert r["usado"] == "07:00"


# ---------------------------------------------------------------- criação
def test_cria_agendamento_sugerindo_d_menos_1(cliente, corpo_valido, core):
    r = cliente.post("/agendamentos", json=corpo_valido)
    assert r.status_code == 201, r.text
    corpo = r.json()

    assert corpo["status"] == core.AG_PENDENTE
    assert corpo["cidade"] == "Patos de Minas"
    assert corpo["regiao"] == "Alto Paranaíba", "a regional tem que vir do cidades.json"
    assert corpo["executar_em"].startswith(
        (core.agora_br() + timedelta(days=5)).strftime("%Y-%m-%d")), "D-1 da obra"
    assert corpo["executar_em"][11:16] == "08:00", "hora lida do texto livre"


def test_executar_em_explicito_manda_mais_que_a_sugestao(cliente, corpo_valido, core):
    escolhido = (core.agora_br() + timedelta(days=2)).replace(microsecond=0)
    corpo_valido["executar_em"] = escolhido.isoformat()
    r = cliente.post("/agendamentos", json=corpo_valido)
    assert r.status_code == 201
    assert r.json()["executar_em"].startswith(escolhido.strftime("%Y-%m-%dT%H:%M"))


def test_recusa_agendamento_no_passado(cliente, corpo_valido, core):
    corpo_valido["executar_em"] = (core.agora_br() - timedelta(hours=1)).isoformat()
    r = cliente.post("/agendamentos", json=corpo_valido)
    assert r.status_code == 422
    assert "futuro" in r.json()["detail"]


def test_recusa_cidade_que_nao_e_da_empresa(cliente, corpo_valido):
    corpo_valido["cidade"] = "Cidade Que Nao Existe"
    r = cliente.post("/agendamentos", json=corpo_valido)
    assert r.status_code == 422
    assert "não é válida" in r.json()["detail"]


def test_pydantic_barra_assunto_curto(cliente, corpo_valido):
    corpo_valido["assunto"] = "abc"
    assert cliente.post("/agendamentos", json=corpo_valido).status_code == 422


# ---------------------------------------------------------------- consulta e cancelamento
def test_lista_e_obtem_o_que_foi_criado(cliente, corpo_valido):
    ag_id = cliente.post("/agendamentos", json=corpo_valido).json()["id"]

    lista = cliente.get("/agendamentos").json()
    assert [a["id"] for a in lista] == [ag_id]
    assert cliente.get(f"/agendamentos/{ag_id}").json()["id"] == ag_id
    assert cliente.get("/agendamentos/9999").status_code == 404


def test_cancela_uma_vez_so(cliente, corpo_valido, core):
    ag_id = cliente.post("/agendamentos", json=corpo_valido).json()["id"]

    assert cliente.delete(f"/agendamentos/{ag_id}").status_code == 200
    assert core.obter_agendamento(ag_id)["status"] == core.AG_CANCELADO
    assert cliente.delete(f"/agendamentos/{ag_id}").status_code == 409, \
        "cancelar de novo tem que ser conflito, não sucesso silencioso"


def test_a_api_nao_abre_chamado_na_hora(cliente, corpo_valido, robo):
    """Criar chamado leva 2-4 min de Selenium e não cabe numa requisição HTTP.

    Quem dispara é o executor. Se algum dia surgir uma rota que abra na hora,
    este teste falha e obriga a pensar no assunto de novo.
    """
    cliente.post("/agendamentos", json=corpo_valido)
    assert robo.chamadas == [], "a API não pode acionar o robô"


# ---------------------------------------------------------------- segurança
def test_escrita_exige_o_token_certo(core, corpo_valido, monkeypatch):
    monkeypatch.setenv("OTRS_API_TOKEN", "segredo-de-teste")
    import api
    c = fastapi_testclient.TestClient(api.app)

    assert c.get("/cidades").status_code == 200, "leitura continua livre"
    assert c.post("/agendamentos", json=corpo_valido).status_code == 401
    assert c.post("/agendamentos", json=corpo_valido,
                  headers={"X-API-Key": "errado"}).status_code == 401

    r = c.post("/agendamentos", json=corpo_valido, headers={"X-API-Key": "segredo-de-teste"})
    assert r.status_code == 201


def test_sem_token_configurado_a_escrita_fica_desligada(core, corpo_valido, monkeypatch):
    """Recusar é melhor que abrir por omissão.

    A primeira versão liberava quando a origem parecia localhost — atrás de um
    proxy reverso isso valeria para qualquer um.
    """
    monkeypatch.delenv("OTRS_API_TOKEN", raising=False)
    import api
    c = fastapi_testclient.TestClient(api.app)

    assert c.get("/cidades").status_code == 200, "leitura continua livre"
    r = c.post("/agendamentos", json=corpo_valido)
    assert r.status_code == 503
    assert "OTRS_API_TOKEN" in r.json()["detail"]


# ---------------------------------------------------------------- execuções (fila)
@pytest.fixture
def corpo_execucao(corpo_valido):
    """Mesmo corpo do agendamento, sem `executar_em`: é para agora."""
    return {k: v for k, v in corpo_valido.items() if k != "executar_em"}


def test_iniciar_execucao_devolve_202_e_id(cliente, corpo_execucao, core):
    """202, não 201: o chamado ainda não existe, só entrou na fila."""
    r = cliente.post("/execucoes", json=corpo_execucao)
    assert r.status_code == 202, r.text

    corpo = r.json()
    assert corpo["status"] == core.AG_PENDENTE
    assert corpo["terminou"] is False
    assert corpo["posicao_na_fila"] == 0, "sem ninguém antes, é o próximo"
    assert corpo["chamado_pai"] is None


def test_a_rota_de_execucao_nao_roda_o_robo_na_requisicao(cliente, corpo_execucao, robo):
    """O ponto central do desenho: quem roda o robô é o executor, não o HTTP.

    Se alguém fizer a rota chamar o robô direto, a requisição passaria a
    bloquear por 2-4 minutos — e este teste falha.
    """
    cliente.post("/execucoes", json=corpo_execucao)
    assert robo.chamadas == [], "a requisição não pode acionar o robô"


def test_fila_ordena_e_conta_quem_esta_na_frente(cliente, corpo_execucao):
    """O requisito: uma janela por vez, os demais esperam a vez."""
    ids = [cliente.post("/execucoes", json=corpo_execucao).json()["id"] for _ in range(3)]

    posicoes = [cliente.get(f"/execucoes/{i}").json()["posicao_na_fila"] for i in ids]
    assert posicoes == [0, 1, 2], "cada um espera os que entraram antes"

    fila = cliente.get("/execucoes").json()
    assert [e["id"] for e in fila] == ids, "a fila sai na ordem de entrada"


def test_execucao_em_andamento_ocupa_a_vez(cliente, corpo_execucao, core):
    """Enquanto um roda, quem chega depois conta ele como estando à frente."""
    primeiro = cliente.post("/execucoes", json=corpo_execucao).json()["id"]
    segundo = cliente.post("/execucoes", json=corpo_execucao).json()["id"]

    core.reivindicar_agendamento(primeiro)          # simula o executor pegando

    estado = cliente.get(f"/execucoes/{primeiro}").json()
    assert estado["status"] == core.AG_EXECUTANDO
    assert estado["terminou"] is False
    assert estado["iniciado_em"], "reivindicar tem que marcar quando começou"

    assert cliente.get(f"/execucoes/{segundo}").json()["posicao_na_fila"] == 1


def test_progresso_do_robo_fica_visivel_para_quem_acompanha(cliente, corpo_execucao, core):
    """É o que permite uma tela mostrar o andamento sem ler o arquivo de log."""
    ag_id = cliente.post("/execucoes", json=corpo_execucao).json()["id"]
    core.reivindicar_agendamento(ag_id)
    core.registrar_progresso(ag_id, "🔐 Login efetuado com sucesso!")

    estado = cliente.get(f"/execucoes/{ag_id}").json()
    assert estado["progresso"] == "🔐 Login efetuado com sucesso!"
    assert estado["progresso_em"], "a marca de tempo diz se travou"


def test_terminou_vira_true_no_fim(cliente, corpo_execucao, core):
    """O front pesquisa em laço até `terminou`; sem isso, laço infinito."""
    ag_id = cliente.post("/execucoes", json=corpo_execucao).json()["id"]
    assert cliente.get(f"/execucoes/{ag_id}").json()["terminou"] is False

    core.reivindicar_agendamento(ag_id)
    core._finalizar_agendamento(ag_id, core.AG_EXECUTADO, "2026080100123", "2026080100124")

    final = cliente.get(f"/execucoes/{ag_id}").json()
    assert final["terminou"] is True
    assert final["chamado_pai"] == "2026080100123"
    assert final["posicao_na_fila"] == 0


def test_agendamento_futuro_nao_entra_na_fila(cliente, corpo_valido, corpo_execucao, core):
    """Quem espera DATA não está esperando VEZ — são coisas diferentes."""
    cliente.post("/agendamentos", json=corpo_valido)      # para daqui a 5 dias
    imediato = cliente.post("/execucoes", json=corpo_execucao).json()["id"]

    fila = cliente.get("/execucoes").json()
    assert [e["id"] for e in fila] == [imediato]
    assert len(cliente.get("/agendamentos").json()) == 2, "os dois aparecem em /agendamentos"


def test_execucao_exige_token(core, corpo_valido, monkeypatch):
    monkeypatch.setenv("OTRS_API_TOKEN", "segredo")
    import api
    c = fastapi_testclient.TestClient(api.app)
    corpo = {k: v for k, v in corpo_valido.items() if k != "executar_em"}

    assert c.post("/execucoes", json=corpo).status_code == 401
    assert c.get("/execucoes").status_code == 200, "ler a fila é livre"


def test_execucao_inexistente_da_404(cliente):
    assert cliente.get("/execucoes/9999").status_code == 404


def test_nao_cancela_pela_api_o_que_esta_executando(cliente, corpo_execucao, core):
    """409 com explicação, não recusa muda.

    Cancelar em voo apagaria os anexos que o WhatsApp ainda vai usar, e o
    `_finalizar_agendamento` sobrescreveria o cancelamento ao terminar — o
    operador acharia que cancelou enquanto um chamado nascia no OTRS.
    """
    ag_id = cliente.post("/execucoes", json=corpo_execucao).json()["id"]
    core.reivindicar_agendamento(ag_id)

    r = cliente.delete(f"/agendamentos/{ag_id}")
    assert r.status_code == 409
    assert "executado agora" in r.json()["detail"]
    assert core.obter_agendamento(ag_id)["status"] == core.AG_EXECUTANDO


# ---------------------------------------------------------------- remarcar
def test_remarcar_muda_a_data(cliente, corpo_valido, core):
    """Remarcar é uma das três ações que a tela precisa e a API tem de servir."""
    ag_id = cliente.post("/agendamentos", json=corpo_valido).json()["id"]
    novo = (core.agora_br() + timedelta(days=9)).replace(microsecond=0)

    r = cliente.put(f"/agendamentos/{ag_id}", json={"executar_em": novo.isoformat()})
    assert r.status_code == 200, r.text
    assert r.json()["executar_em"].startswith(novo.strftime("%Y-%m-%dT%H:%M"))


def test_remarcar_recusa_data_passada(cliente, corpo_valido, core):
    ag_id = cliente.post("/agendamentos", json=corpo_valido).json()["id"]
    passado = (core.agora_br() - timedelta(hours=2)).isoformat()

    r = cliente.put(f"/agendamentos/{ag_id}", json={"executar_em": passado})
    assert r.status_code == 422
    assert "futuro" in r.json()["detail"]


def test_remarcar_o_que_esta_executando_da_conflito(cliente, corpo_execucao, core):
    ag_id = cliente.post("/execucoes", json=corpo_execucao).json()["id"]
    core.reivindicar_agendamento(ag_id)
    futuro = (core.agora_br() + timedelta(days=2)).isoformat()

    r = cliente.put(f"/agendamentos/{ag_id}", json={"executar_em": futuro})
    assert r.status_code == 409
    assert "executado agora" in r.json()["detail"]


def test_remarcar_inexistente_da_404(cliente, core):
    futuro = (core.agora_br() + timedelta(days=2)).isoformat()
    assert cliente.put("/agendamentos/9999", json={"executar_em": futuro}).status_code == 404


def test_criar_agora_joga_o_agendamento_na_fila(cliente, corpo_valido, core):
    """POST /agendamentos/{id}/executar antecipa — não executa na requisição."""
    ag_id = cliente.post("/agendamentos", json=corpo_valido).json()["id"]

    r = cliente.post(f"/agendamentos/{ag_id}/executar")
    assert r.status_code == 200
    assert r.json()["status"] == core.AG_PENDENTE, "continua pendente; quem executa é o executor"

    executar, _ = core.agendamentos_a_executar()
    assert ag_id in [a["id"] for a in executar], "o executor tem que pegar no próximo ciclo"


def test_criar_agora_recusa_execucao_em_andamento(cliente, corpo_valido, core):
    """Rebaixar para 'pendente' o que já está no robô abriria um chamado duplicado."""
    ag_id = cliente.post("/agendamentos", json=corpo_valido).json()["id"]
    core.reivindicar_agendamento(ag_id)

    assert cliente.post(f"/agendamentos/{ag_id}/executar").status_code == 409
    assert core.obter_agendamento(ag_id)["status"] == core.AG_EXECUTANDO


def test_criar_agora_exige_token(cliente, corpo_valido):
    ag_id = cliente.post("/agendamentos", json=corpo_valido).json()["id"]
    sem_token = cliente.post(f"/agendamentos/{ag_id}/executar", headers={"X-API-Key": "errado"})
    assert sem_token.status_code == 401


def test_changelog_e_leitura_livre(cliente):
    """A aba Changelog do front consome esta rota; o arquivo é público no repo."""
    r = cliente.get("/changelog")
    assert r.status_code == 200
    assert "# Changelog" in r.json()["conteudo"]


# ---------------------------------------------------------------- status
def test_status_reune_o_que_a_tela_precisa(cliente, core):
    """Uma chamada só para o cabeçalho do Histórico: evita três requisições."""
    core.salvar_chamado_historico("Troca de postes", "111", "222")
    corpo = cliente.get("/status").json()

    # Filho aberto dispensa a consulta do pai (v1.62.0): só o filho é perguntado.
    assert corpo["chamados_a_verificar"] == 1
    assert corpo["pedido_pendente_em"] is None
    assert corpo["verificado_em"] is None
    assert "{numero}" in corpo["url_chamado"], "a tela precisa do modelo para montar o link"

    # A espera tem duas fases e a tela precisa das duas: sem `consulta_em_andamento`
    # ela dava a consulta por encerrada no meio dela (o pedido é consumido no
    # início), reabilitava o botão e o operador clicava de novo — cada clique
    # custando uma sessão inteira do OTRS.
    assert corpo["consulta_em_andamento"] is False
    assert corpo["horarios_automaticos"] == {
        "semana": list(core.HORARIOS_STATUS),
        "sabado": list(core.HORARIOS_STATUS_SABADO),
    }


def test_progresso_so_aparece_com_consulta_viva(cliente, core):
    """Arquivo de progresso sozinho não vale — a consulta tem que estar rodando.

    Sem esta amarração, um arquivo esquecido depois de uma queda do executor
    faria a tela mostrar "12 de 12" para sempre, com barra parada. Pior que
    não mostrar nada: parece uma consulta viva que já morreu.
    """
    from core import executor
    executor.registrar_progresso_da_consulta(4, 12)

    # Nada segurando a trava: a consulta NÃO está em andamento.
    corpo = cliente.get("/status").json()
    assert corpo["consulta_em_andamento"] is False
    assert corpo["consulta_progresso"] is None, "progresso vazou sem consulta viva"

    # Com a trava de STATUS na mão, aí sim.
    obtida, _ = core.adquirir_lock_automacao(quem=executor.QUEM_STATUS)
    assert obtida
    corpo = cliente.get("/status").json()
    assert corpo["consulta_em_andamento"] is True
    assert corpo["consulta_progresso"] == {"lidos": 4, "total": 12}
    core.liberar_lock_automacao()


def test_pedir_atualizacao_nao_aciona_o_robo(cliente, core, monkeypatch):
    """Grava um pedido; quem abre navegador continua sendo o executor."""
    import core.robo

    def explodir(*_a, **_k):
        raise AssertionError("a rota não pode instanciar o robô")

    monkeypatch.setattr(core.robo, "OTRSRobot", explodir)
    core.salvar_chamado_historico("Troca de postes", "111", "222")

    r = cliente.post("/status/atualizar")
    assert r.status_code == 200 and r.json()["pedido"] is True
    assert core.pedido_de_status_pendente() is not None
    assert cliente.get("/status").json()["pedido_pendente_em"] is not None


def test_pedir_duas_vezes_nao_empilha(cliente, core):
    """Dois cliques não podem virar duas sessões do OTRS pela mesma informação."""
    core.salvar_chamado_historico("Troca de postes", "111", "222")
    cliente.post("/status/atualizar")
    primeiro = core.pedido_de_status_pendente()

    cliente.post("/status/atualizar")
    assert core.pedido_de_status_pendente() == primeiro


def test_sem_chamado_aberto_nao_registra_pedido(cliente, core):
    """Abrir o navegador para não verificar nada é desperdício puro."""
    r = cliente.post("/status/atualizar")
    assert r.status_code == 200
    assert r.json()["pedido"] is False
    assert core.pedido_de_status_pendente() is None


def test_pedir_atualizacao_exige_token(cliente, core):
    core.salvar_chamado_historico("Troca de postes", "111", "222")
    assert cliente.post("/status/atualizar",
                        headers={"X-API-Key": "errado"}).status_code == 401
    assert core.pedido_de_status_pendente() is None


def test_historico_traz_resumo_das_notificacoes_sem_telefone(cliente, core):
    """A coluna "Avisado?" precisa só de contagens — e esta rota é livre.

    O detalhe, com número de telefone, fica em `GET /notificacoes/enviadas`,
    que exige a senha do painel. Se algum dia o número vazar para cá, a
    proteção daquela rota deixa de significar coisa alguma.
    """
    core.salvar_chamado_historico("Troca de postes", "111", "222")
    core.registrar_notificacao("222", "Patos de Minas", "Alto Paranaíba",
                               "Supervisor Rafael", "5534911111111", sucesso=True)
    core.registrar_notificacao("222", "Patos de Minas", "Alto Paranaíba",
                               "Carlos", "5534922222222", sucesso=False, erro="falhou")

    corpo = cliente.get("/historico").json()
    assert corpo[0]["notificacoes"] == {"ok": 1, "falhas": 1}
    assert "5534911111111" not in str(corpo), "número de telefone não pode sair por aqui"


def test_historico_pagina_por_deslocamento(cliente, core):
    """Páginas do mais recente para o mais antigo, sem sobrepor nem pular.

    É o que faz a leitura em lotes da tela terminar com a lista completa: ela
    pede o lote seguinte até vir MENOS que o limite. Se uma página repetisse ou
    engolisse registro, o Histórico mostraria um banco que não existe.
    """
    for n in range(1, 6):
        core.salvar_chamado_historico(f"Troca de postes {n}", f"pai-{n}", f"filho-{n}")

    primeira = cliente.get("/historico", params={"limite": 2}).json()
    segunda = cliente.get("/historico", params={"limite": 2, "deslocamento": 2}).json()
    ultima = cliente.get("/historico", params={"limite": 2, "deslocamento": 4}).json()

    assert [r["chamado_pai"] for r in primeira] == ["pai-5", "pai-4"]
    assert [r["chamado_pai"] for r in segunda] == ["pai-3", "pai-2"]
    assert [r["chamado_pai"] for r in ultima] == ["pai-1"], "menos que o limite: acabou"

    # Fora da faixa devolve vazio, não erro — é como o laço da tela para.
    assert cliente.get("/historico", params={"deslocamento": 99}).json() == []


def test_historico_recusa_paginacao_sem_sentido(cliente):
    """O teto do `limite` é o que impede a resposta de crescer com o banco.

    Sem ele voltaria o problema que a paginação resolve, só que escondido atrás
    de um parâmetro. Nada fica inalcançável: o resto vem por `deslocamento`.
    """
    assert cliente.get("/historico", params={"limite": 0}).status_code == 422
    assert cliente.get("/historico", params={"limite": 5000}).status_code == 422
    assert cliente.get("/historico", params={"deslocamento": -1}).status_code == 422


def test_agendamento_devolve_executado_em(cliente, core, dados_validos):
    """A lista de encerrados mostra quando o chamado saiu, não quando estava previsto."""
    from datetime import timedelta
    ag_id = core.criar_agendamento(core.agora_br() + timedelta(days=2), dados_validos,
                                   [], False, dados_validos["data"])
    assert cliente.get(f"/agendamentos/{ag_id}").json()["executado_em"] is None

    core._finalizar_agendamento(ag_id, core.AG_EXECUTADO, "111", "222")
    assert cliente.get(f"/agendamentos/{ag_id}").json()["executado_em"] is not None


def test_versao_da_api_vem_do_arquivo_VERSION(cliente):
    """Um lugar só para a versão — senão a tela compara números de origens
    diferentes e o aviso de "bundle velho" vira alarme falso.

    O `vite.config.js` lê o MESMO arquivo para carimbar o bundle.
    """
    import os

    import api
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    do_arquivo = open(os.path.join(raiz, "VERSION"), encoding="utf-8").read().strip()

    assert api.app.version == do_arquivo
    assert cliente.get("/saude").json()["versao"] == do_arquivo


# ----------------------------------------------------- reabrir o que falhou
def _agendamento_com_erro(cliente, corpo_valido, core, chamado_pai=None):
    ag_id = cliente.post("/agendamentos", json=corpo_valido).json()["id"]
    core._finalizar_agendamento(ag_id, core.AG_ERRO, chamado_pai=chamado_pai,
                                erro="Selenium: elemento nao encontrado")
    return ag_id


def test_reabrir_sem_corpo_joga_na_fila_agora(cliente, corpo_valido, core):
    """POST /agendamentos/{id}/reabrir sem `executar_em` = abrir agora."""
    ag_id = _agendamento_com_erro(cliente, corpo_valido, core)

    r = cliente.post(f"/agendamentos/{ag_id}/reabrir", json={})

    assert r.status_code == 200, r.text
    assert r.json()["status"] == core.AG_PENDENTE
    executar, _ = core.agendamentos_a_executar()
    assert ag_id in [a["id"] for a in executar]


def test_reabrir_com_hora_futura_remarca(cliente, corpo_valido, core):
    ag_id = _agendamento_com_erro(cliente, corpo_valido, core)
    quando = (core.agora_br() + timedelta(days=2)).isoformat()

    r = cliente.post(f"/agendamentos/{ag_id}/reabrir", json={"executar_em": quando})

    assert r.status_code == 200, r.text
    executar, _ = core.agendamentos_a_executar()
    assert ag_id not in [a["id"] for a in executar], "marcado para depois"


def test_reabrir_com_hora_PASSADA_e_recusado(cliente, corpo_valido, core):
    """O seletor da tela vem com a hora ORIGINAL, que quase sempre ja passou.

    Aceitar em silencio faria a execucao disparar na hora sem o operador
    perceber que escolheu isso. Recusar o obriga a decidir.
    """
    ag_id = _agendamento_com_erro(cliente, corpo_valido, core)
    passado = (core.agora_br() - timedelta(days=1)).isoformat()

    r = cliente.post(f"/agendamentos/{ag_id}/reabrir", json={"executar_em": passado})

    assert r.status_code == 422
    assert "sem `executar_em`" in r.json()["detail"], "a mensagem precisa dizer como abrir agora"
    assert core.obter_agendamento(ag_id)["status"] == core.AG_ERRO


def test_reabrir_com_chamado_pai_da_409_e_explica(cliente, corpo_valido, core):
    """A recusa que impede o chamado duplicado, vista pela API."""
    ag_id = _agendamento_com_erro(cliente, corpo_valido, core,
                                  chamado_pai="2026100962000123")

    r = cliente.post(f"/agendamentos/{ag_id}/reabrir", json={})

    assert r.status_code == 409
    assert "2026100962000123" in r.json()["detail"], \
        "sem o numero do pai o operador nao tem o que conferir no OTRS"
    assert core.obter_agendamento(ag_id)["status"] == core.AG_ERRO


def test_reabrir_o_que_nao_falhou_da_409(cliente, corpo_valido, core):
    ag_id = cliente.post("/agendamentos", json=corpo_valido).json()["id"]

    r = cliente.post(f"/agendamentos/{ag_id}/reabrir", json={})

    assert r.status_code == 409
    assert core.AG_PENDENTE in r.json()["detail"], "a mensagem diz o status atual"


def test_reabrir_inexistente_da_404(cliente):
    assert cliente.post("/agendamentos/9999/reabrir", json={}).status_code == 404


def test_reabrir_recusa_campo_desconhecido(cliente, corpo_valido, core):
    """`extra='forbid'`: sem isso um campo errado seria ignorado e a rota
    responderia 200 a um pedido que o cliente achou que tinha mandado."""
    ag_id = _agendamento_com_erro(cliente, corpo_valido, core)

    r = cliente.post(f"/agendamentos/{ag_id}/reabrir", json={"quando": "amanha"})

    assert r.status_code == 422


def test_reabrir_exige_token(cliente, corpo_valido, core):
    ag_id = _agendamento_com_erro(cliente, corpo_valido, core)
    r = cliente.post(f"/agendamentos/{ag_id}/reabrir", json={},
                     headers={"X-API-Key": "errado"})
    assert r.status_code == 401
    assert core.obter_agendamento(ag_id)["status"] == core.AG_ERRO


def test_um_carimbo_malformado_nao_derruba_a_lista_de_agendamentos(cliente, core, agendar):
    """Um registro com `executar_em` ilegível fazia `GET /agendamentos`
    inteiro responder 500, e a aba Agendados sumia por causa de uma linha."""
    bom = agendar(dias_para_executar=2, dias_ate_a_obra=5)
    ruim = agendar(dias_para_executar=3, dias_ate_a_obra=5)
    import core.banco as banco_mod
    with banco_mod._conexao_agendamentos() as conn:
        conn.execute("UPDATE agendamentos SET executar_em = 'lixo' WHERE id = ?", (ruim,))

    resposta = cliente.get("/agendamentos")

    assert resposta.status_code == 200
    por_id = {a["id"]: a for a in resposta.json()}
    assert por_id[ruim]["executar_em"] is None
    assert por_id[bom]["executar_em"]
