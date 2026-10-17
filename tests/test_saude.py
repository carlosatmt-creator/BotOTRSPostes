"""Saúde do sistema: disco, sinal de vida do executor e alerta.

Dois pontos cegos que estes testes cobrem, ambos com histórico:

- o disco encheu uma vez e derrubou **outros serviços do host**;
- se o executor morre, nenhum agendamento dispara e ninguém fica sabendo —
  a tela segue aceitando pedidos e eles simplesmente não saem.
"""
from datetime import timedelta

import pytest

from conftest import obra_futura


@pytest.fixture
def saude_mod(core):
    from core import saude
    return saude


@pytest.fixture
def disco_em(saude_mod, monkeypatch):
    """Finge um disco em N% de uso."""
    def _ajustar(percentual):
        total = 100 * 1024**3
        usado = int(total * percentual / 100)
        monkeypatch.setattr(saude_mod.shutil, "disk_usage",
                            lambda _c: (total, usado, total - usado))
    return _ajustar


class Enviados(list):
    def __call__(self, numero, texto):
        self.append((numero, texto))


@pytest.fixture
def enviados(saude_mod, monkeypatch, core):
    """Captura o que seria mandado por WhatsApp, com destino já configurado."""
    monkeypatch.setattr(saude_mod, "destino_de_alertas", lambda: "5534999999999")
    return Enviados()


# --------------------------------------------------------------------------
# Sinal de vida do executor
# --------------------------------------------------------------------------
def test_sem_sinal_o_sistema_esta_doente(core):
    """Executor morto é o pior desfecho: silencioso e total."""
    diag = core.diagnostico()
    assert diag["ok"] is False
    assert any("nunca deu sinal" in p for p in diag["problemas"])
    assert diag["executor"]["ultimo_sinal"] is None


def test_sinal_recente_deixa_o_sistema_saudavel(core, backup_recente):
    core.registrar_heartbeat()
    diag = core.diagnostico()
    assert diag["ok"] is True, diag["problemas"]
    assert diag["executor"]["ha_segundos"] < 5


def test_sinal_velho_e_problema(core, saude_mod, monkeypatch):
    core.registrar_heartbeat()
    futuro = core.agora_br() + timedelta(seconds=saude_mod.HEARTBEAT_MAX_S + 60)
    monkeypatch.setattr(saude_mod, "agora_br", lambda: futuro)

    diag = core.diagnostico()
    assert diag["ok"] is False
    assert any("sem dar sinal" in p for p in diag["problemas"])


def test_execucao_longa_nao_gera_alarme_falso(core, saude_mod, backup_recente, monkeypatch):
    """Uma execução real segura o laço por 2-4 min sem passar pelo carimbo.

    Se o limite fosse apertado, todo chamado criado dispararia "executor
    morto" — e alerta que grita à toa é alerta que se aprende a ignorar.
    """
    core.registrar_heartbeat()
    depois = core.agora_br() + timedelta(minutes=4)
    monkeypatch.setattr(saude_mod, "agora_br", lambda: depois)
    assert core.diagnostico()["ok"] is True


def test_heartbeat_ilegivel_conta_como_sem_sinal(core, saude_mod):
    with open(saude_mod.HEARTBEAT_FILE, "w", encoding="utf-8") as f:
        f.write("nao é json")
    assert core.ultimo_heartbeat() is None
    assert core.diagnostico()["ok"] is False


def test_gravar_heartbeat_nunca_levanta(core, saude_mod, monkeypatch):
    """O trabalho do executor é abrir chamado, não se reportar."""
    monkeypatch.setattr(saude_mod, "HEARTBEAT_FILE", "/caminho/que/nao/existe/hb.json")
    core.registrar_heartbeat()   # não pode explodir


# --------------------------------------------------------------------------
# Disco
# --------------------------------------------------------------------------
def test_disco_folgado_nao_e_problema(core, disco_em, backup_recente):
    core.registrar_heartbeat()
    disco_em(50)
    diag = core.diagnostico()
    assert diag["ok"] is True
    assert diag["disco"]["percentual"] == 50


def test_disco_acima_do_limiar_e_problema(core, disco_em, saude_mod):
    core.registrar_heartbeat()
    disco_em(saude_mod.LIMIAR_DISCO_ALERTA + 3)
    diag = core.diagnostico()
    assert diag["ok"] is False
    assert any("Disco em" in p for p in diag["problemas"])


def test_medida_do_disco_que_falha_nao_derruba_o_diagnostico(core, saude_mod,
                                                             backup_recente, monkeypatch):
    """`shutil.disk_usage` estoura quando o mount some ou a permissão muda.

    Era a única das sete leituras de `diagnostico()` sem rede de proteção junto
    com a da rota. Sem ela o `/saude` devolvia 500 SEM CORPO — e o Uptime Kuma
    só sabe repassar "status code": quem carrega o PORQUÊ é este dicionário.
    Um mount sumido apagaria o aviso de executor morto, de fila travada, de
    backup vencido: tudo junto, por causa do disco.
    """
    def sem_mount(_caminho):
        raise OSError("[Errno 2] No such file or directory: '/logs'")

    monkeypatch.setattr(saude_mod.shutil, "disk_usage", sem_mount)
    core.registrar_heartbeat()

    diag = core.diagnostico()          # o que importa: não levanta

    # Degrada como as outras cinco: valor neutro, não medição inventada.
    assert diag["disco"]["percentual"] is None
    assert diag["disco"]["limite_percentual"] == saude_mod.LIMIAR_DISCO_ALERTA
    # E o resto do retrato continua chegando em quem lê.
    assert diag["executor"]["ultimo_sinal"] is not None
    assert diag["ok"] is True, diag["problemas"]


def test_disco_ilegivel_nao_inventa_alarme_de_disco(core, saude_mod, backup_recente,
                                                    monkeypatch):
    """Não medir não é o mesmo que estar cheio: `None >= 90` nem compara."""
    monkeypatch.setattr(saude_mod.shutil, "disk_usage",
                        lambda _c: (_ for _ in ()).throw(PermissionError("negado")))
    core.registrar_heartbeat()
    assert not any("Disco em" in p for p in core.diagnostico()["problemas"])


def test_alerta_sai_quando_o_disco_enche(core, disco_em, saude_mod, enviados):
    disco_em(95)
    msg = core.alertar_se_preciso(config=None, enviar=enviados)
    assert msg is not None
    assert len(enviados) == 1
    assert "95%" in enviados[0][1]


def test_alerta_respeita_o_cooldown(core, disco_em, enviados):
    """Um disco cheio geraria uma mensagem a cada 15s sem isto."""
    disco_em(95)
    core.alertar_se_preciso(config=None, enviar=enviados)
    for _ in range(5):
        core.alertar_se_preciso(config=None, enviar=enviados)
    assert len(enviados) == 1


def test_alerta_volta_a_sair_depois_do_cooldown(core, disco_em, saude_mod,
                                                enviados, monkeypatch):
    disco_em(95)
    core.alertar_se_preciso(config=None, enviar=enviados)

    futuro = core.agora_br() + timedelta(hours=saude_mod.ALERTA_COOLDOWN_H + 1)
    monkeypatch.setattr(saude_mod, "agora_br", lambda: futuro)
    core.alertar_se_preciso(config=None, enviar=enviados)
    assert len(enviados) == 2


def test_disco_normalizado_zera_o_cooldown(core, disco_em, enviados):
    """Depois de normalizar, a próxima subida avisa na hora — não em 6h."""
    disco_em(95)
    core.alertar_se_preciso(config=None, enviar=enviados)

    disco_em(50)
    assert core.alertar_se_preciso(config=None, enviar=enviados) is None

    disco_em(95)
    core.alertar_se_preciso(config=None, enviar=enviados)
    assert len(enviados) == 2, "sem esquecer o cooldown, a nova subida ficaria muda"


def test_disco_normal_nao_alerta(core, disco_em, enviados):
    disco_em(60)
    assert core.alertar_se_preciso(config=None, enviar=enviados) is None
    assert enviados == []


def test_falha_no_envio_nao_derruba_o_executor(core, disco_em, saude_mod):
    """Best-effort, como todo o resto do WhatsApp neste projeto."""
    disco_em(95)

    def explodir(*_a, **_k):
        raise RuntimeError("Evolution fora do ar")

    assert core.alertar_se_preciso(config=None, enviar=explodir) is None


def test_sem_destino_configurado_nao_explode(core, disco_em, saude_mod, monkeypatch):
    monkeypatch.setattr(saude_mod, "destino_de_alertas", lambda: "")
    disco_em(95)
    assert core.alertar_se_preciso(config=None, enviar=lambda *a: None) is None


def test_destino_vem_da_copia_fixa(core, saude_mod):
    """Reaproveita o número de quem administra o bot, já configurado e testado.

    `normalizar_numero_whatsapp` só tira os não-dígitos — não acrescenta o
    código do país. O 55 tem que vir de quem cadastrou, como no resto do
    sistema.
    """
    core.salvar_notificacoes({
        "enviar_supervisor": False, "supervisores": {},
        "por_regional": {}, "por_cidade": {},
        "copia_fixa": {"ativo": True, "nome": "Carlos", "numero": "55 (34) 99916-2531"},
    })
    assert core.destino_de_alertas() == "5534999162531"


# --------------------------------------------------------------------------
# Fila travada
# --------------------------------------------------------------------------
def test_agendamento_muito_atrasado_e_problema(core, agendar, saude_mod):
    """Pega o executor vivo mas emperrado, que o heartbeat sozinho não vê."""
    core.registrar_heartbeat()
    agendar(dias_para_executar=-1, dias_ate_a_obra=5)

    diag = core.diagnostico()
    assert diag["ok"] is False
    assert any("vencido há" in p for p in diag["problemas"])
    assert diag["fila"]["maior_atraso_min"] > saude_mod.ATRASO_MAX_MIN


def test_atraso_pequeno_nao_alarma(core, agendar, saude_mod, backup_recente):
    """Durante uma execução os outros itens esperam de propósito."""
    core.registrar_heartbeat()
    from datetime import timedelta as _td
    obra = obra_futura()
    dados = {"empresa": "OnNet", "assunto": f"Troca de postes {obra} - Patos de Minas",
             "texto": "", "localizacao": "x", "cidade": "Patos de Minas",
             "regiao": "Alto Paranaíba", "data": obra, "qtd_postes": "1",
             "horario": "08:00"}
    core.criar_agendamento(core.agora_br() - _td(minutes=2), dados, [], False, obra)
    assert core.diagnostico()["ok"] is True


# --------------------------------------------------------------------------
# A rota
# --------------------------------------------------------------------------
def test_rota_saude_responde_503_quando_doente(core, backup_recente, monkeypatch):
    """É o ponto da mudança: um monitor externo alarma pelo código HTTP.

    Antes a rota devolvia sempre 200, o que só provava que o processo da API
    estava de pé — justamente o que nunca deu problema.
    """
    fastapi_testclient = pytest.importorskip("fastapi.testclient")
    monkeypatch.setenv("OTRS_API_TOKEN", "token-de-teste")
    import api
    c = fastapi_testclient.TestClient(api.app)

    r = c.get("/saude")           # sem heartbeat: doente
    assert r.status_code == 503
    assert r.json()["ok"] is False

    core.registrar_heartbeat()
    r = c.get("/saude")
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert "disco" in r.json()


# --------------------------------------------------------------------------
# Execução que falhou (v1.39.0)
# --------------------------------------------------------------------------
# Era o ponto cego mais grave: o chamado NÃO foi aberto, o erro ficava só no
# banco e ninguém era avisado. Num sistema que existe para não perder chamado,
# justamente o caso que ele existe para evitar.
def _agendamento_que_falhou(core, ha_horas, erro="Selenium: elemento não encontrado",
                            obra=None):
    """Um agendamento que terminou em erro há `ha_horas`.

    `obra` é parâmetro porque desde a correção da véspera ela decide tanto
    quanto a idade da falha: obra por vir mantém o alarme aceso, obra passada
    deixa a janela apagá-lo.
    """
    from datetime import timedelta as _td

    obra = obra or obra_futura()
    dados = {"empresa": "OnNet", "assunto": f"Troca de postes {obra} - Patos de Minas",
             "texto": "", "localizacao": "x", "cidade": "Patos de Minas",
             "regiao": "Alto Paranaíba", "data": obra, "qtd_postes": "1",
             "horario": "08:00"}
    ag_id = core.criar_agendamento(core.agora_br() - _td(hours=ha_horas + 1),
                                   dados, [], False, obra)
    core._finalizar_agendamento(ag_id, core.AG_ERRO, erro=erro)
    # `_finalizar_agendamento` carimba `executado_em` com o agora; envelhecer o
    # carimbo é o que permite testar a janela sem esperar horas.
    import sqlite3
    from core import banco as _b
    quando = (core.agora_br() - _td(hours=ha_horas)).isoformat(timespec="seconds")
    with sqlite3.connect(_b.HISTORICO_DB_PATH) as conn:
        conn.execute("UPDATE agendamentos SET executado_em = ? WHERE id = ?", (quando, ag_id))
    return ag_id


def test_agendamento_que_falhou_deixa_o_sistema_doente(core, backup_recente):
    """O chamado não foi aberto: isso tem que chegar em alguém."""
    ag_id = _agendamento_que_falhou(core, ha_horas=1)

    diag = core.diagnostico()
    assert diag["ok"] is False
    assert any("NÃO foi aberto" in p for p in diag["problemas"]), diag["problemas"]
    assert any(f"#{ag_id}" in p for p in diag["problemas"]), "sem o id ninguém acha o agendamento"
    assert any("elemento não encontrado" in p for p in diag["problemas"]), \
        "o motivo do erro é o que evita abrir o log para descobrir"
    assert diag["agendamentos_com_erro"]["quantidade"] == 1
    assert diag["agendamentos_com_erro"]["ids"] == [ag_id]


def test_erro_antigo_de_obra_que_JA_PASSOU_para_de_alarmar(core, backup_recente, saude_mod):
    """A janela é o que faz o alarme se apagar sozinho.

    Sem ela, um chamado que falhou no mês passado deixaria o `/saude` em 503
    para sempre — e um monitor sempre vermelho é um monitor que ninguém lê.

    A obra PASSADA é o que torna este caso inofensivo: não há mais chamado a
    abrir, então calar é o certo. Com obra por vir a resposta é a oposta — ver
    o teste seguinte.
    """
    core.registrar_heartbeat()
    _agendamento_que_falhou(core, ha_horas=saude_mod.AG_ERRO_JANELA_H + 2,
                            obra="01/01/2020")

    diag = core.diagnostico()
    assert diag["ok"] is True, diag["problemas"]
    assert diag["agendamentos_com_erro"]["quantidade"] == 0


def test_erro_antigo_com_obra_POR_VIR_continua_alarmando(core, backup_recente, saude_mod):
    """Regressão do caso real #124, e a razão desta correção existir.

    Em produção: falhou em 06/10/2026 com obra marcada para 09/10. O alerta
    de 24h apagou em 07/10 e **nada avisou no dia 08**, a véspera — o sistema
    ficou calado exatamente enquanto a obra se aproximava, que é o oposto do
    que um alarme deve fazer. Enquanto a obra não ocorreu o chamado ainda
    precisa ser aberto, e a idade da falha não muda isso.
    """
    core.registrar_heartbeat()
    obra = obra_futura()
    ag_id = _agendamento_que_falhou(core, ha_horas=saude_mod.AG_ERRO_JANELA_H + 48,
                                    obra=obra)

    diag = core.diagnostico()
    assert diag["ok"] is False, "obra por vir e chamado não aberto não pode ficar calado"
    assert diag["agendamentos_com_erro"]["quantidade"] == 1
    assert diag["agendamentos_com_erro"]["ids"] == [ag_id]
    # A DATA, não a palavra "obra": ela já aparece em "ou obra ainda por vir",
    # e afirmar a palavra deixava o teste passar com a data removida da
    # mensagem — mutação pegou isso.
    assert any(obra in p for p in diag["problemas"]), \
        f"a mensagem precisa trazer a data da obra ({obra}): é ela que dá o prazo"


def test_mensagem_do_alerta_nao_promete_24h_para_erro_antigo(core, backup_recente, saude_mod):
    """A mensagem antiga afirmava 'falharam nas últimas 24h'.

    Com o braço da obra isso passou a ser mentira em metade dos casos, e
    mensagem de alerta que mente é pior que alerta nenhum: quem lê descarta o
    aviso por achar que é de outro dia.
    """
    core.registrar_heartbeat()
    _agendamento_que_falhou(core, ha_horas=saude_mod.AG_ERRO_JANELA_H + 48,
                            obra=obra_futura())

    (problema,) = [p for p in core.diagnostico()["problemas"] if "NÃO foi aberto" in p]
    assert "nas últimas 24h e o" not in problema, \
        "não pode afirmar que a falha foi nas últimas 24h — esta tem 3 dias"


def test_agendamento_pendente_nao_conta_como_erro(core, backup_recente, agendar):
    """Só `erro` é notícia: pendente é o funcionamento normal da fila."""
    core.registrar_heartbeat()
    agendar(dias_para_executar=2, dias_ate_a_obra=5)
    assert core.diagnostico()["ok"] is True


# --------------------------------------------------------------------------
# Backup atrasado (v1.39.0)
# --------------------------------------------------------------------------
def test_sem_backup_o_sistema_esta_doente(core):
    """Antes disso o backup era fé: o container podia morrer sem ninguém notar."""
    core.registrar_heartbeat()

    diag = core.diagnostico()
    assert diag["ok"] is False
    assert any("Nunca houve backup" in p for p in diag["problemas"])
    assert diag["backup"]["quando"] is None


def test_backup_velho_e_problema(core, saude_mod):
    """Um backup de três dias atrás não é backup diário — é sorte."""
    import json
    from datetime import timedelta as _td

    core.registrar_heartbeat()
    velho = core.agora_br() - _td(hours=saude_mod.BACKUP_MAX_H + 5)
    with open(saude_mod.BACKUP_MARCADOR, "w", encoding="utf-8") as fh:
        json.dump({"quando": velho.isoformat(timespec="seconds"), "chamados": 7}, fh)

    diag = core.diagnostico()
    assert diag["ok"] is False
    assert any("último backup" in p for p in diag["problemas"]), diag["problemas"]
    assert diag["backup"]["ha_horas"] > saude_mod.BACKUP_MAX_H


def test_marcador_ilegivel_conta_como_sem_backup(core, saude_mod):
    """JSON corrompido não pode passar por 'backup em dia' — na dúvida, reclama."""
    core.registrar_heartbeat()
    with open(saude_mod.BACKUP_MARCADOR, "w", encoding="utf-8") as fh:
        fh.write("{isto não é json")

    assert core.ultimo_backup() is None
    assert core.diagnostico()["ok"] is False


def test_backup_em_dia_nao_reclama(core, backup_recente):
    core.registrar_heartbeat()
    diag = core.diagnostico()
    assert diag["ok"] is True, diag["problemas"]
    assert diag["backup"]["ha_horas"] < 1
    assert diag["backup"]["limite_horas"] == core.BACKUP_MAX_H


def test_alerta_de_execucao_vai_por_whatsapp(core, backup_recente, enviados):
    """O 503 chega em quem monitora o servidor; o WhatsApp, em quem resolve.

    São públicos diferentes: o Telegram do Kuma avisa que o sistema está
    doente, mas é o operador que precisa abrir o chamado à mão antes da obra.
    """
    ag_id = _agendamento_que_falhou(core, ha_horas=0, erro="Fila ROT não mapeada")

    msg = core.alertar_execucoes_que_falharam(None, enviar=enviados)

    assert len(enviados) == 1, "tinha que sair exatamente um aviso"
    assert f"#{ag_id}" in msg and "Fila ROT não mapeada" in msg
    assert "NÃO foi aberto" in msg
    assert "Patos de Minas" in msg, "sem a cidade o operador não sabe qual obra é"


def test_alerta_de_execucao_respeita_cooldown(core, backup_recente, enviados):
    """Aviso a cada 15s viraria ruído — o cooldown é o que o mantém legível."""
    _agendamento_que_falhou(core, ha_horas=0)

    core.alertar_execucoes_que_falharam(None, enviar=enviados)
    core.alertar_execucoes_que_falharam(None, enviar=enviados)

    assert len(enviados) == 1, "a segunda chamada tinha que ficar calada"


def test_cooldown_do_disco_nao_cala_o_de_execucao(core, disco_em, backup_recente, enviados):
    """São problemas diferentes; o arquivo de estado é que era um só.

    Sem cooldown por motivo, um disco cheio (que alerta a cada 6h) engoliria o
    aviso de chamado não aberto — o mais urgente dos dois.
    """
    disco_em(97)
    _agendamento_que_falhou(core, ha_horas=0)

    core.alertar_se_preciso(None, enviar=enviados)
    core.alertar_execucoes_que_falharam(None, enviar=enviados)

    assert len(enviados) == 2, "cada motivo tem o seu cooldown"
    textos = [t for _n, t in enviados]
    assert any("alerta de disco" in t for t in textos)
    assert any("NÃO foi aberto" in t for t in textos)


def test_sem_erro_nenhum_o_alerta_de_execucao_fica_calado(core, backup_recente, enviados):
    assert core.alertar_execucoes_que_falharam(None, enviar=enviados) is None
    assert len(enviados) == 0


def test_disco_normal_nao_apaga_o_cooldown_da_execucao(core, disco_em, backup_recente, enviados):
    """O bug real da v1.39.0: 57 mensagens de WhatsApp em 15 minutos.

    `alertar_se_preciso()` roda ANTES no laço do executor e, com disco normal,
    "esquecia o cooldown" removendo o arquivo de estado — que até a v1.39.0 era
    exclusivo do disco e passou a guardar TODOS os motivos. Resultado: a cada
    ciclo de 15s o cooldown da execução era apagado e o aviso de "chamado não
    aberto" saía de novo, para sempre.

    Reproduz a ordem exata do laço, duas voltas.
    """
    disco_em(50)                       # normal: é o caminho que apagava o arquivo
    _agendamento_que_falhou(core, ha_horas=0)

    for _ in range(2):
        core.alertar_se_preciso(None, enviar=enviados)
        core.alertar_execucoes_que_falharam(None, enviar=enviados)

    assert len(enviados) == 1, \
        f"a execução tinha que alertar UMA vez; saíram {len(enviados)}"


def test_disco_normalizado_ainda_esquece_o_cooldown_do_disco(core, disco_em, enviados):
    """A limpeza continua existindo — só deixou de ser um `rm` no arquivo todo.

    Sem isto, um disco que enche, normaliza e enche de novo esperaria as seis
    horas do primeiro aviso para reclamar do segundo.
    """
    core.registrar_heartbeat()
    disco_em(95)
    core.alertar_se_preciso(None, enviar=enviados)
    assert len(enviados) == 1

    disco_em(50)                       # normalizou: esquece o cooldown do disco
    core.alertar_se_preciso(None, enviar=enviados)

    disco_em(95)                       # encheu de novo: avisa na hora
    core.alertar_se_preciso(None, enviar=enviados)
    assert len(enviados) == 2, "o segundo enchimento tinha que avisar na hora"


def test_falha_nova_fura_o_cooldown_da_anterior(core, backup_recente, enviados):
    """O cooldown é para não REPETIR o aviso, não para calar o seguinte: o #10
    alertava às 8h e o #11, falhando às 10h, não chegava a ninguém."""
    _agendamento_que_falhou(core, ha_horas=0)
    core.alertar_execucoes_que_falharam(None, enviar=enviados)

    segundo = _agendamento_que_falhou(core, ha_horas=0)
    core.alertar_execucoes_que_falharam(None, enviar=enviados)

    assert len(enviados) == 2
    assert f"#{segundo}" in enviados[1][1]


def test_o_texto_do_alerta_conta_o_que_a_lista_conta(core, backup_recente, enviados):
    """A lista inclui falha antiga com obra por vir; "nas últimas 24h" mentia."""
    _agendamento_que_falhou(core, ha_horas=0)
    msg = core.alertar_execucoes_que_falharam(None, enviar=enviados)

    assert "ou obra ainda por vir" in msg


def test_alerta_nao_vai_para_numero_invalido(core, saude_mod, monkeypatch):
    """Um número inválido na cópia fixa escondia o WHATSAPP_DESTINO."""
    core.salvar_notificacoes({
        "enviar_supervisor": True, "supervisores": {}, "por_regional": {},
        "por_cidade": {}, "copia_fixa": {"ativo": True, "numero": "349999"},
    })
    monkeypatch.setenv("WHATSAPP_DESTINO", "5534988887777")

    assert saude_mod.destino_de_alertas() == "5534988887777"


def test_heartbeat_nunca_e_lido_pela_metade(core, saude_mod):
    """O `/saude` lê o heartbeat de OUTRO container. Com `open(..., "w")` o
    arquivo ficava vazio por um instante a cada 15s, e quem lesse ali via
    "executor sem sinal" — 503."""
    import json
    import threading
    core.registrar_heartbeat()
    parar, vazios = threading.Event(), []

    def ler():
        while not parar.is_set():
            try:
                with open(saude_mod.HEARTBEAT_FILE, encoding="utf-8") as f:
                    json.loads(f.read())
            except json.JSONDecodeError:
                vazios.append(1)
            except OSError:
                pass   # no Windows, abrir durante o `os.replace` pode falhar

    leitor = threading.Thread(target=ler)
    leitor.start()
    for _ in range(400):
        core.registrar_heartbeat()
    parar.set()
    leitor.join()

    assert vazios == []


def test_reaberto_que_falha_de_novo_tambem_avisa(core, backup_recente, enviados):
    """Reabrir mantém o id. Comparar só o id calaria a segunda falha do mesmo
    agendamento — que é outro chamado não aberto, tanto quanto o de outro."""
    ag_id = _agendamento_que_falhou(core, ha_horas=1)
    core.alertar_execucoes_que_falharam(None, enviar=enviados)

    core.reabrir_agendamento(ag_id)
    core._finalizar_agendamento(ag_id, core.AG_ERRO, erro="falhou de novo")
    core.alertar_execucoes_que_falharam(None, enviar=enviados)

    assert len(enviados) == 2


def test_falha_nova_no_mesmo_segundo_tambem_avisa(core, backup_recente, enviados):
    """`executado_em` tem resolução de segundo. Sem o `id` de desempate, duas
    falhas no mesmo segundo trocavam de "última" ao acaso, e o cooldown —
    que compara justamente a última — podia calar a nova."""
    import sqlite3
    from core import banco as _b
    primeiro = _agendamento_que_falhou(core, ha_horas=0)
    core.alertar_execucoes_que_falharam(None, enviar=enviados)
    segundo = _agendamento_que_falhou(core, ha_horas=0)
    with sqlite3.connect(_b.HISTORICO_DB_PATH) as conn:
        conn.execute("UPDATE agendamentos SET executado_em ="
                     " (SELECT executado_em FROM agendamentos WHERE id = ?) WHERE id = ?",
                     (primeiro, segundo))

    core.alertar_execucoes_que_falharam(None, enviar=enviados)

    assert len(enviados) == 2 and f"#{segundo}" in enviados[1][1]
