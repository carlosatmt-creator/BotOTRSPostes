"""Executor em segundo plano dos chamados agendados.

Nenhum destes testes fala com o OTRS: o robô é sempre um dublê que apenas
registra que foi chamado. É isso que permite exercitar a política de atraso, a
proteção contra chamado duplicado e a recuperação de execução interrompida sem
abrir chamado nenhum.
"""
import json
import os
import threading


# --------------------------------------------------------------------------
# Política de atraso
# --------------------------------------------------------------------------
def test_vencido_com_obra_futura_e_executado(core, agendar):
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    executar, revisar = core.agendamentos_a_executar()
    assert [a["id"] for a in executar] == [ag_id]
    assert revisar == []


def test_vencido_com_obra_passada_vai_para_revisao(core, agendar):
    """Abrir chamado de obra já realizada só polui a fila da equipe.

    Por isso o corte é a data da obra, e não um prazo em horas: o valor do
    chamado expira junto com a obra.
    """
    ag_id = agendar(dias_para_executar=-5, dias_ate_a_obra=-2)
    executar, revisar = core.agendamentos_a_executar()
    assert [a["id"] for a in revisar] == [ag_id]
    assert executar == []


def test_agendamento_futuro_nao_e_tocado(core, agendar):
    ag_id = agendar(dias_para_executar=3, dias_ate_a_obra=4)
    executar, revisar = core.agendamentos_a_executar()
    assert ag_id not in [a["id"] for a in executar + revisar]


# --------------------------------------------------------------------------
# Ciclo do executor
# --------------------------------------------------------------------------
def test_ciclo_executa_revisa_e_deixa_o_futuro(core, executor_mod, agendar, robo):
    vencido = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    expirado = agendar(dias_para_executar=-5, dias_ate_a_obra=-2)
    futuro = agendar(dias_para_executar=3, dias_ate_a_obra=4)

    executados, revisados = executor_mod._ciclo_executor(config=None)

    assert (executados, revisados) == (1, 1)
    assert len(robo.chamadas) == 1
    assert core.obter_agendamento(vencido)["status"] == core.AG_EXECUTADO
    assert core.obter_agendamento(vencido)["chamado_pai"] == "PAI001"
    assert core.obter_agendamento(expirado)["status"] == core.AG_REVISAO
    assert "já passou" in core.obter_agendamento(expirado)["ultimo_erro"]
    assert core.obter_agendamento(futuro)["status"] == core.AG_PENDENTE


def test_ciclos_seguintes_nao_repetem_o_que_ja_saiu(core, executor_mod, agendar, robo):
    """Se repetisse, cada ciclo de 60s abriria o chamado de novo."""
    agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    executor_mod._ciclo_executor(config=None)
    executor_mod._ciclo_executor(config=None)
    executor_mod._ciclo_executor(config=None)
    assert len(robo.chamadas) == 1


def test_revisao_nao_executa_sozinha(core, executor_mod, agendar, robo):
    """Uma vez em revisão, só sai por decisão humana ("criar agora")."""
    agendar(dias_para_executar=-5, dias_ate_a_obra=-2)
    executor_mod._ciclo_executor(config=None)
    executor_mod._ciclo_executor(config=None)
    assert robo.chamadas == []


# --------------------------------------------------------------------------
# Proteção contra chamado duplicado
# --------------------------------------------------------------------------
def test_duas_threads_no_mesmo_agendamento_abrem_um_chamado_so(core, executor_mod, agendar, robo):
    """O cenário que a reivindicação atômica existe para impedir.

    A trava de automação apenas serializa: sem a reivindicação, a segunda
    thread esperaria a primeira terminar e abriria o chamado outra vez.
    """
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    ag = core.obter_agendamento(ag_id)
    robo.lentidao = 0.4          # segura a execução para as threads se sobreporem

    resultados = []
    threads = [threading.Thread(target=lambda: resultados.append(
        core.executar_agendamento(None, ag))) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(robo.chamadas) == 1, "o robô não pode ter sido chamado duas vezes"
    assert sum(1 for sucesso, _, _ in resultados if sucesso) == 1
    assert core.obter_agendamento(ag_id)["status"] == core.AG_EXECUTADO


def test_reivindicar_duas_vezes_so_da_certo_uma(core, agendar):
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    assert core.reivindicar_agendamento(ag_id) is True
    assert core.reivindicar_agendamento(ag_id) is False


# --------------------------------------------------------------------------
# Convivência com a automação manual
# --------------------------------------------------------------------------
def test_trava_ocupada_adia_em_vez_de_marcar_erro(core, executor_mod, agendar, robo):
    """Marcar erro aqui perderia o chamado: ninguém mais tentaria."""
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    core.adquirir_lock_automacao(quem="operador na tela")

    sucesso, _, _ = core.executar_agendamento(None, core.obter_agendamento(ag_id))

    assert sucesso is False
    assert robo.chamadas == []
    assert core.obter_agendamento(ag_id)["status"] == core.AG_PENDENTE, \
        "tem que voltar para pendente, não ficar preso em 'executando'"


def test_com_a_trava_livre_o_ciclo_seguinte_executa(core, executor_mod, agendar, robo):
    agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    core.adquirir_lock_automacao(quem="operador na tela")
    executor_mod._ciclo_executor(config=None)
    assert robo.chamadas == []

    core.liberar_lock_automacao()
    executor_mod._ciclo_executor(config=None)
    assert len(robo.chamadas) == 1


# --------------------------------------------------------------------------
# Recuperação e validação
# --------------------------------------------------------------------------
def test_execucao_interrompida_e_destravada_na_subida(core, executor_mod, agendar, robo):
    """Processo morto no meio deixa o registro presoem 'executando'."""
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    core.reivindicar_agendamento(ag_id)
    assert core.obter_agendamento(ag_id)["status"] == core.AG_EXECUTANDO

    assert core.destravar_execucoes_interrompidas() == 1
    assert core.obter_agendamento(ag_id)["status"] == core.AG_PENDENTE

    executor_mod._ciclo_executor(config=None)
    assert core.obter_agendamento(ag_id)["status"] == core.AG_EXECUTADO


def test_valida_de_novo_na_hora_de_executar(core, executor_mod, agendar, robo):
    """Entre agendar e executar, a cidade pode ter sido removida do cidades.json
    pela aba Configurações. Sem revalidar, o chamado iria para a fila errada.
    """
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3, cidade="Cidade Que Nao Existe")

    sucesso, _, _ = core.executar_agendamento(None, core.obter_agendamento(ag_id))

    assert sucesso is False
    assert robo.chamadas == []
    assert core.obter_agendamento(ag_id)["status"] == core.AG_ERRO
    assert "Valida" in core.obter_agendamento(ag_id)["ultimo_erro"]


# --------------------------------------------------------------------------
# Quando o ROBÔ falha: os dois desfechos de erro de `executar_agendamento`
# --------------------------------------------------------------------------
# Até aqui a suíte inteira usava um dublê que SEMPRE devolvia sucesso, e todo
# teste de "erro" chamava `_finalizar_agendamento(..., AG_ERRO)` à mão — ou
# seja, simulava o RESULTADO. Os dois ramos abaixo do `if sucesso:` em
# `executar_agendamento` nunca rodavam: trocar `elif chamado_pai:` por
# `elif False:` não quebrava um único teste.
#
# O ramo do pai órfão é literalmente o desfecho do bug da regional sem fila ROT
# (o robô criava o pai e abortava). Ele precisa de prova própria, porque é o
# único caminho em que um chamado JÁ EXISTE no OTRS e a execução mesmo assim
# terminou em erro — se ele parar de gravar o histórico, o chamado fica aberto
# lá e invisível aqui, e ninguém descobre até alguém tropeçar nele.
def test_falha_depois_de_criar_o_pai_registra_o_orfao_no_historico(
        core, executor_mod, agendar, robo, historico_real, dados_validos):
    """O executor SOZINHO tem que registrar o pai órfão e encerrar como erro.

    Nada aqui chama `_finalizar_agendamento` nem `salvar_chamado_historico`: o
    único estímulo é o robô devolver `(False, "PAI001", None)`.
    """
    robo.desfecho = (False, "PAI001", None)
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)

    avisos = []
    sucesso, pai, filho = core.executar_agendamento(
        None, core.obter_agendamento(ag_id), status_cb=avisos.append)

    assert (sucesso, pai, filho) == (False, "PAI001", None)
    assert robo.chamadas == ["Patos de Minas"], "o robô precisa ter sido chamado de verdade"

    # O chamado que ficou aberto no OTRS aparece no Histórico, sem filho.
    historico = core.listar_chamados_historico()
    assert len(historico) == 1, "o pai órfão TEM que estar no histórico"
    assert historico[0]["chamado_pai"] == "PAI001"
    assert historico[0]["chamado_filho"] is None
    assert historico[0]["assunto"] == dados_validos["assunto"]
    assert historico[0]["status_pai"] == "Aberto"
    assert historico[0]["status_filho"] is None

    ag = core.obter_agendamento(ag_id)
    assert ag["status"] == core.AG_ERRO
    assert ag["chamado_pai"] == "PAI001"
    assert ag["chamado_filho"] is None
    assert ag["ultimo_erro"] == "Falhou após criar o chamado pai (sem filho)"

    # E avisa quem estiver acompanhando, citando o número do pai — sem isso o
    # operador não tem como saber QUAL chamado ficou aberto lá.
    assert any("PAI001" in m for m in avisos), avisos
    assert "PAI001" in (ag["progresso"] or "")


def test_falha_sem_criar_nada_nao_inventa_registro_no_historico(
        core, executor_mod, agendar, robo, historico_real):
    """Falha antes de criar qualquer chamado: erro no agendamento e histórico vazio.

    A metade que importa é o histórico VAZIO. Gravar uma linha aqui criaria um
    chamado fantasma que a varredura de status tentaria consultar para sempre.
    """
    robo.desfecho = (False, None, None)
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)

    avisos = []
    sucesso, pai, filho = core.executar_agendamento(
        None, core.obter_agendamento(ag_id), status_cb=avisos.append)

    assert (sucesso, pai, filho) == (False, None, None)
    assert robo.chamadas == ["Patos de Minas"]
    assert core.listar_chamados_historico() == []

    ag = core.obter_agendamento(ag_id)
    assert ag["status"] == core.AG_ERRO
    assert ag["chamado_pai"] is None
    assert ag["chamado_filho"] is None
    assert ag["ultimo_erro"] == "A automação falhou (ver log)"
    assert any("falhou" in m.lower() for m in avisos), avisos


# --------------------------------------------------------------------------
# cidades.json editado por OUTRO processo (bug real de produção, v1.41.2)
# --------------------------------------------------------------------------
# `CIDADES_POR_EMPRESA` é carregado uma vez, no import de `core.cidades` — e
# cada container (API, front, executor) é um processo Python separado, cada um
# com a própria cópia em memória. Quem grava uma cidade pela aba Configurações
# é sempre o processo da API; o comentário em `salvar_cidades_por_empresa()` já
# avisava que isso "vale só para o processo que gravou" — mas até aqui não
# havia nenhuma correção, só o aviso. Na prática: cadastrar uma cidade não
# chegava ao executor, que continuava recusando um cadastro que já existia no
# arquivo, sem o operador ter como corrigir sem reiniciar o container à mão.
def test_cidade_cadastrada_por_outro_processo_e_aceita_na_execucao(core, executor_mod, agendar, robo):
    """Reproduz os DOIS processos: um grava o arquivo, o outro executa.

    `core.salvar_cidades_por_empresa()` NÃO serve para simular o "outro
    processo" aqui: ela atualiza `CIDADES_POR_EMPRESA` no mesmo dicionário em
    memória que este teste (e o executor) já compartilham, o que mascararia o
    próprio bug que este teste existe para pegar. A simulação real é escrever
    o arquivo por fora — com `json.dump` puro — sem tocar na cópia em memória
    deste processo, exatamente como a API grava o arquivo e o executor, sendo
    outro processo, só vê pelo `mtime`.
    """
    import json

    import core.cidades as cidades_mod

    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3, cidade="Cidade Nova do Painel")

    # Ainda não existe: falha exatamente como falharia em produção.
    sucesso, _, _ = core.executar_agendamento(None, core.obter_agendamento(ag_id))
    assert sucesso is False
    assert core.obter_agendamento(ag_id)["status"] == core.AG_ERRO

    # "Outro processo" grava o arquivo — sem passar pela atualização em memória.
    mapa = json.loads(json.dumps(core.CIDADES_POR_EMPRESA))  # cópia funda
    mapa["OnNet"]["Cidade Nova do Painel"] = "Alto Paranaíba"
    with open(cidades_mod.CIDADES_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(mapa, f, ensure_ascii=False)
    assert "Cidade Nova do Painel" not in core.CIDADES_POR_EMPRESA["OnNet"], \
        "a escrita não pode ter tocado a memória deste processo — senão não simula nada"

    # Reagenda a mesma cidade e executa de novo — sem reiniciar processo nenhum.
    ag_id_2 = agendar(dias_para_executar=-1, dias_ate_a_obra=3, cidade="Cidade Nova do Painel")
    sucesso, _, _ = core.executar_agendamento(None, core.obter_agendamento(ag_id_2))

    assert sucesso is True, core.obter_agendamento(ag_id_2)["ultimo_erro"]
    assert robo.chamadas == ["Cidade Nova do Painel"]


def test_nao_recarrega_se_o_arquivo_nao_mudou(core, monkeypatch):
    """`mtime` igual não deve reler o arquivo — o `stat()` é barato, mas ler
    o JSON de novo sem necessidade é trabalho à toa a cada execução.

    Precisa do arquivo existindo e do `_MTIME_LIDO` sincronizado com ele ANTES
    do teste — senão a chamada real cai no ramo "arquivo não existe ainda"
    (`OSError`, também devolve `False`) e a asserção passaria mesmo sem a
    checagem de `mtime` existir, sem provar nada.
    """
    import json
    import os

    import core.cidades as cidades_mod

    with open(cidades_mod.CIDADES_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump({"OnNet": {}, "Sempre": {}}, f)
    cidades_mod._MTIME_LIDO = os.path.getmtime(cidades_mod.CIDADES_JSON_PATH)

    chamadas = []
    original = cidades_mod.carregar_cidades_por_empresa
    monkeypatch.setattr(cidades_mod, "carregar_cidades_por_empresa",
                        lambda: (chamadas.append(1), original())[1])

    assert core.recarregar_cidades_se_mudou() is False
    assert chamadas == []


def test_arquivo_invalido_mantem_o_mapa_anterior(core, monkeypatch):
    """cidades.json quebrado no meio de uma escrita não pode esvaziar o mapa
    — continuar validando contra o que já se sabia é mais seguro que recusar
    tudo por um arquivo temporariamente inválido."""
    import core.cidades as cidades_mod

    antes = dict(core.CIDADES_POR_EMPRESA)
    with open(cidades_mod.CIDADES_JSON_PATH, "w", encoding="utf-8") as f:
        f.write("{ isto não é json")

    assert core.recarregar_cidades_se_mudou() is False
    assert core.CIDADES_POR_EMPRESA == antes


# --------------------------------------------------------------------------
# Sucesso gravado não pode ser reescrito como erro
# --------------------------------------------------------------------------
def test_falha_DEPOIS_do_sucesso_nao_transforma_execucao_boa_em_erro(
        core, executor_mod, robo, agendar, monkeypatch):
    """O caminho de sucesso grava AG_EXECUTADO e SÓ DEPOIS limpa os anexos.

    `_remover_anexos_agendamento()` lê o banco e apaga arquivo — pode falhar. Sem
    guarda, a exceção caía no `except` externo, que reescrevia o registro como
    AG_ERRO: um par de chamados criado COM SUCESSO no OTRS passava a constar como
    falha, acendia o 503, disparava o WhatsApp de "execução falhou" e convidava
    alguém a executar de novo — abrindo um SEGUNDO par real.
    """
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)

    def limpeza_que_falha(*_a, **_k):
        raise OSError("disco sumiu na hora de apagar o anexo")
    monkeypatch.setattr(executor_mod, "_remover_anexos_agendamento", limpeza_que_falha)

    # Sem reivindicar aqui: `executar_agendamento()` reivindica por dentro, e
    # uma reivindicação prévia faria a interna falhar e a função sair cedo.
    ag = core.obter_agendamento(ag_id)
    executor_mod.executar_agendamento(config=None, ag=ag)

    depois = core.obter_agendamento(ag_id)
    assert depois["status"] == core.AG_EXECUTADO, \
        "a falha na limpeza não pode apagar o sucesso já gravado"
    assert depois["chamado_pai"] and depois["chamado_filho"], \
        "os números dos chamados criados precisam sobreviver"


def test_finalizar_nao_sobrescreve_executado(core, dados_validos):
    """A guarda, no nível da função: EXECUTADO é terminal."""
    from datetime import timedelta
    ag_id = core.criar_agendamento(core.agora_br() + timedelta(days=1),
                                   dados_validos, [], False, dados_validos["data"])

    assert core._finalizar_agendamento(ag_id, core.AG_EXECUTADO, "PAI1", "FILHO1") is True
    assert core._finalizar_agendamento(ag_id, core.AG_ERRO, erro="tarde demais") is False

    ag = core.obter_agendamento(ag_id)
    assert ag["status"] == core.AG_EXECUTADO
    assert ag["chamado_pai"] == "PAI1" and ag["ultimo_erro"] is None


def test_a_regional_sai_do_cidades_json_da_hora_de_executar(core, executor_mod, robo,
                                                             dados_validos, monkeypatch):
    """É pela regional que o robô escolhe a fila do FILHO. Corrigir a regional
    de uma cidade pela aba Configurações não alcançava o que já estava
    agendado: o chamado ia para a equipe da regional antiga."""
    vistas = []

    class RoboQueOlhaARegional(robo):
        def executar(self, dados, conferir_duplicata=False):
            vistas.append(dados.get("regiao"))
            return super().executar(dados, conferir_duplicata)

    monkeypatch.setattr(executor_mod, "OTRSRobot", RoboQueOlhaARegional)
    obra = dados_validos["data"]
    ag_id = core.criar_agendamento(core.agora_br(), dict(dados_validos, regiao="REGIONAL ANTIGA"),
                                   [], False, obra)

    core.executar_agendamento(None, core.obter_agendamento(ag_id))

    assert vistas == [core.obter_regiao_cidade("OnNet", dados_validos["cidade"])]
    assert vistas[0] and vistas[0] != "REGIONAL ANTIGA"


def test_falha_depois_do_pai_libera_os_anexos(core, executor_mod, robo, dados_validos,
                                              tmp_path):
    """Com pai, o agendamento não se reabre: a foto já está no corpo do pai no
    OTRS, e deixá-la em `agendamentos_anexos/` era lixo que só crescia."""
    foto = tmp_path / "temp_uploads" / "foto.png"
    foto.write_bytes(b"x")
    ag_id = core.criar_agendamento(core.agora_br(), dados_validos, [str(foto)], False,
                                   dados_validos["data"])
    guardado = json.loads(core.obter_agendamento(ag_id)["arquivos_json"])[0]
    robo.desfecho = (False, "PAI001", None)

    core.executar_agendamento(None, core.obter_agendamento(ag_id))

    assert not os.path.exists(guardado)
