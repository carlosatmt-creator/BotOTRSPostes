"""Registro das notificações de WhatsApp enviadas.

O resultado do envio existia só no arquivo de log, que rotaciona a 20 MB —
não dava para responder "o supervisor de Patos foi avisado do chamado X?"
alguns dias depois. É a última coisa que acontece no fluxo e era a única sem
rastro no banco.

Regra que atravessa todos estes testes: o registro é parte do caminho
best-effort do WhatsApp. O chamado JÁ foi criado com sucesso quando isto roda,
então nada aqui pode levantar exceção nem mudar o resultado.
"""
import pytest


@pytest.fixture
def whats_mod(core):
    from core import whatsapp
    return whatsapp


@pytest.fixture
def config_falso():
    class C:
        def get(self, chave, padrao=None):
            return {"EVOLUTION_API_URL": "http://x", "EVOLUTION_API_KEY": "k",
                    "OTRS_URL_CHAMADO": "http://otrs/{numero}"}.get(chave, padrao)
    return C()


@pytest.fixture
def dois_destinos(core):
    core.salvar_notificacoes({
        "enviar_supervisor": True,
        "supervisores": {"Fulano": {"numero": "5534911111111", "ativo": True}},
        "por_regional": {"Alto Paranaíba": "Fulano"},
        "por_cidade": {},
        "copia_fixa": {"ativo": True, "nome": "Carlos", "numero": "5534922222222"},
    })


class ClienteFalso:
    """Substitui a Evolution GO. Pode falhar só para números escolhidos."""

    def __init__(self, config):
        self.enviados = []

    falhar_para = ()

    def enviar_texto(self, numero, texto):
        if numero in ClienteFalso.falhar_para:
            raise RuntimeError("numero invalido")
        self.enviados.append(numero)

    def enviar_midia(self, numero, caminho, legenda):
        return "image"


@pytest.fixture
def cliente_falso(whats_mod, monkeypatch):
    ClienteFalso.falhar_para = ()
    monkeypatch.setattr(whats_mod, "EvolutionWhatsApp", ClienteFalso)
    return ClienteFalso


# --------------------------------------------------------------------------
# Gravação
# --------------------------------------------------------------------------
def test_grava_uma_linha_por_destinatario(core, dados_validos, dois_destinos,
                                          cliente_falso, config_falso):
    core.notificar_supervisor_whatsapp(config_falso, dados_validos, "2026080100001", [])

    envios = core.listar_notificacoes()
    assert len(envios) == 2, "dois destinos, dois registros"
    assert {e["numero"] for e in envios} == {"5534911111111", "5534922222222"}
    assert all(e["sucesso"] == 1 for e in envios)
    assert all(e["chamado"] == "2026080100001" for e in envios)
    assert all(e["cidade"] == "Patos de Minas" for e in envios)


def test_falha_de_um_destino_nao_apaga_o_sucesso_do_outro(core, dados_validos,
                                                          dois_destinos, cliente_falso,
                                                          config_falso):
    """O agregado por chamado esconderia justamente quem ficou sem o aviso."""
    cliente_falso.falhar_para = ("5534911111111",)
    core.notificar_supervisor_whatsapp(config_falso, dados_validos, "2026080100002", [])

    envios = {e["numero"]: e for e in core.listar_notificacoes()}
    assert envios["5534911111111"]["sucesso"] == 0
    assert "numero invalido" in envios["5534911111111"]["erro"]
    assert envios["5534922222222"]["sucesso"] == 1
    assert envios["5534922222222"]["erro"] is None


def test_registra_se_havia_anexo(core, dados_validos, dois_destinos, cliente_falso,
                                 config_falso, temp_uploads):
    import os
    foto = os.path.join(temp_uploads, "local.png")
    with open(foto, "wb") as f:
        f.write(b"\x89PNG")

    core.notificar_supervisor_whatsapp(config_falso, dados_validos, "2026080100003", [foto])
    assert all(e["com_anexo"] == 1 for e in core.listar_notificacoes())


@pytest.fixture
def sem_nenhum_destino(core):
    """A configuração que hoje só existiria se alguém desligasse a cópia fixa.

    É o cenário real das 130 cidades da Sempre: nenhuma tem supervisor
    cadastrado, todas resolvem destinatário APENAS pela cópia fixa.
    """
    core.salvar_notificacoes({
        "enviar_supervisor": False, "supervisores": {}, "por_regional": {},
        "por_cidade": {}, "copia_fixa": {"ativo": False, "nome": "", "numero": ""},
    })


def test_sem_destinatario_grava_a_linha_de_ninguem_avisado(core, dados_validos,
                                                           sem_nenhum_destino,
                                                           cliente_falso, config_falso):
    """Antes esta saída não gravava NADA — e era esse o ponto cego.

    O argumento antigo ("é ausência de configuração, não falha de envio") descreve
    bem a causa, mas não muda o desfecho: o operador pediu o aviso, o chamado foi
    criado, e ninguém soube da obra. Sem linha nenhuma, `chamados_sem_aviso()`
    — que agrupa por chamado e cobra `SUM(sucesso) = 0` — não tem o que agrupar,
    e o chamado fica INVISÍVEL para o alarme.
    """
    core.notificar_supervisor_whatsapp(config_falso, dados_validos, "2026080100004", [])

    envios = core.listar_notificacoes()
    assert len(envios) == 1
    assert envios[0]["chamado"] == "2026080100004"
    assert envios[0]["sucesso"] == 0
    assert envios[0]["numero"] is None
    # A linha aparece no Histórico para um humano ler: precisa dizer o que houve.
    assert "ninguém foi avisado" in envios[0]["erro"]
    assert envios[0]["cidade"] == "Patos de Minas"
    # `manual = 0`: é o robô relatando, não reconhecimento humano.
    assert envios[0]["manual"] == 0


def test_sem_destinatario_acende_o_alarme_de_chamado_sem_aviso(core, dados_validos,
                                                               sem_nenhum_destino,
                                                               cliente_falso, config_falso):
    """A prova que importa: a linha gravada é uma que o ALARME enxerga.

    Gravar não basta — o carimbo tem que estar no formato de exibição que
    `chamados_sem_aviso()` lê com `strptime`, senão a linha é descartada em
    silêncio e o alarme segue cego.
    """
    from datetime import timedelta

    core.notificar_supervisor_whatsapp(config_falso, dados_validos, "2026080100009", [])

    janela = core.agora_br() - timedelta(hours=core.WHATS_SEM_AVISO_JANELA_H)
    sem_aviso = core.chamados_sem_aviso(janela)
    assert [c["chamado"] for c in sem_aviso] == ["2026080100009"]

    diag = core.diagnostico()
    assert diag["chamados_sem_aviso"]["quantidade"] == 1
    assert any("NÃO avisaram nenhum supervisor" in p for p in diag["problemas"])


def test_falha_antes_do_laco_tambem_deixa_rastro(core, dados_validos, dois_destinos,
                                                 whats_mod, config_falso, monkeypatch):
    """O outro caminho sem laço: o `except` externo.

    Se `resolver_destinos_whatsapp` (ou montar a mensagem, ou criar o cliente)
    estoura, nenhum destinatário é tentado e nenhuma linha era gravada — mesmo
    ponto cego, outra porta.
    """
    from datetime import timedelta

    def quebrado(*_a, **_k):
        raise RuntimeError("notificacoes.json corrompido")

    monkeypatch.setattr(whats_mod, "resolver_destinos_whatsapp", quebrado)
    assert core.notificar_supervisor_whatsapp(
        config_falso, dados_validos, "2026080100010", []) is False

    envios = core.listar_notificacoes()
    assert len(envios) == 1
    assert envios[0]["sucesso"] == 0
    assert "notificacoes.json corrompido" in envios[0]["erro"]

    janela = core.agora_br() - timedelta(hours=core.WHATS_SEM_AVISO_JANELA_H)
    assert [c["chamado"] for c in core.chamados_sem_aviso(janela)] == ["2026080100010"]


def test_rastro_e_gravado_mesmo_quando_dados_veio_estranho(core, config_falso):
    """O `except` externo também pega `dados` inesperado — e é aí que ele mais dói.

    Se o helper lesse `dados.get(...)` sem guarda, ele estouraria pelo MESMO
    motivo que derrubou o caminho feliz, o `except` interno engoliria, e nenhuma
    linha seria gravada: o chamado voltaria a ficar invisível para o alarme
    justamente no caso em que o sistema menos entende o que aconteceu.
    """
    from datetime import timedelta

    assert core.notificar_supervisor_whatsapp(
        config_falso, "isto não é um dicionário", "2026080100011", []) is False

    envios = core.listar_notificacoes()
    assert len(envios) == 1
    assert envios[0]["chamado"] == "2026080100011"
    assert envios[0]["sucesso"] == 0
    assert envios[0]["cidade"] is None, "não dá para inventar cidade de um `dados` quebrado"

    janela = core.agora_br() - timedelta(hours=core.WHATS_SEM_AVISO_JANELA_H)
    assert [c["chamado"] for c in core.chamados_sem_aviso(janela)] == ["2026080100011"]


def test_gravar_o_rastro_nunca_levanta(core, dados_validos, sem_nenhum_destino,
                                       whats_mod, config_falso, monkeypatch):
    """A regra inviolável: nada aqui pode escapar para quem chama.

    O chamado JÁ está criado no OTRS quando isto roda. Uma exceção que subisse
    daqui chegaria em `executar_agendamento`, que marcaria AG_ERRO — a fila
    diria "chamado NÃO foi aberto", e o operador abriria um DUPLICADO. Rastro
    para o alarme não vale esse preço: se não dá para gravar, engole.
    """
    def registro_quebrado(*_a, **_k):
        raise RuntimeError("registrar_notificacao levantou o impensável")

    monkeypatch.setattr(whats_mod, "registrar_notificacao", registro_quebrado)
    assert core.notificar_supervisor_whatsapp(
        config_falso, dados_validos, "2026080100012", []) is False


# --------------------------------------------------------------------------
# Consulta
# --------------------------------------------------------------------------
def test_filtra_por_chamado(core, dados_validos, dois_destinos, cliente_falso, config_falso):
    """É a pergunta que motivou o registro."""
    core.notificar_supervisor_whatsapp(config_falso, dados_validos, "2026080100005", [])
    core.notificar_supervisor_whatsapp(config_falso, dados_validos, "2026080100006", [])

    so_um = core.listar_notificacoes(chamado="2026080100005")
    assert len(so_um) == 2
    assert all(e["chamado"] == "2026080100005" for e in so_um)


def test_resumo_conta_sucesso_e_falha(core, dados_validos, dois_destinos,
                                      cliente_falso, config_falso):
    cliente_falso.falhar_para = ("5534911111111",)
    core.notificar_supervisor_whatsapp(config_falso, dados_validos, "2026080100007", [])

    resumo = core.resumo_de_notificacoes(["2026080100007"])
    assert resumo["2026080100007"] == {"ok": 1, "falhas": 1}


def test_resumo_ignora_chamado_sem_notificacao(core):
    assert core.resumo_de_notificacoes(["nao-existe"]) == {}
    assert core.resumo_de_notificacoes([]) == {}


def test_mais_recente_primeiro(core, dados_validos, dois_destinos, cliente_falso,
                              config_falso):
    core.notificar_supervisor_whatsapp(config_falso, dados_validos, "AAA", [])
    core.notificar_supervisor_whatsapp(config_falso, dados_validos, "BBB", [])
    assert core.listar_notificacoes()[0]["chamado"] == "BBB"


# --------------------------------------------------------------------------
# Best-effort
# --------------------------------------------------------------------------
def test_falha_ao_gravar_nao_derruba_o_envio(core, dados_validos, dois_destinos,
                                             cliente_falso, config_falso,
                                             banco_mod, monkeypatch):
    """O chamado já foi criado quando isto roda; auditoria não pode reverter isso."""
    def banco_quebrado(*_a, **_k):
        raise RuntimeError("disco cheio")

    monkeypatch.setattr(banco_mod, "_conexao_notificacoes", banco_quebrado)
    assert core.notificar_supervisor_whatsapp(
        config_falso, dados_validos, "2026080100008", []) is True


def test_registrar_direto_nunca_levanta(core, banco_mod, monkeypatch):
    def banco_quebrado(*_a, **_k):
        raise RuntimeError("disco cheio")

    monkeypatch.setattr(banco_mod, "_conexao_notificacoes", banco_quebrado)
    core.registrar_notificacao("X", "Y", "Z", "Fulano", "55", sucesso=True)


def test_tabela_nasce_em_banco_que_ja_existia(core, banco_mod):
    """Banco de produção não tem a tabela; ela precisa nascer sozinha.

    Mesmo espírito do `ALTER TABLE` condicional das outras: nunca recriar, só
    acrescentar o que falta.
    """
    core.salvar_chamado_historico("Chamado antigo", "111", "222")   # cria o .db sem a tabela
    assert core.listar_notificacoes() == []
    core.registrar_notificacao("222", "Patos de Minas", "Alto Paranaíba",
                               "Fulano", "5534911111111", sucesso=True)
    assert len(core.listar_notificacoes()) == 1


def test_anexo_que_falha_nao_desfaz_o_texto_entregue(core, dados_validos, dois_destinos,
                                                     cliente_falso, config_falso,
                                                     temp_uploads, monkeypatch):
    """O texto é o aviso (cidade, data, link). Com os dois no mesmo `try`, um
    anexo recusado gravava o supervisor como NÃO avisado e, com um só
    destinatário, o `/saude` acusava "ninguém foi avisado" sobre quem leu."""
    import os
    foto = os.path.join(temp_uploads, "local.png")
    with open(foto, "wb") as f:
        f.write(b"\x89PNG")

    def midia_quebrada(self, numero, caminho, legenda):
        raise RuntimeError("413 arquivo grande demais")

    monkeypatch.setattr(cliente_falso, "enviar_midia", midia_quebrada)

    assert core.notificar_supervisor_whatsapp(config_falso, dados_validos,
                                              "2026080100009", [foto]) is True
    envios = core.listar_notificacoes()
    assert all(e["sucesso"] == 1 and e["com_anexo"] == 0 for e in envios)
    assert all("Texto entregue" in (e["erro"] or "") for e in envios)
    from datetime import timedelta
    assert core.chamados_sem_aviso(core.agora_br() - timedelta(hours=1)) == []


def test_numero_da_copia_fixa_invalido_e_recusado(core):
    """A cópia fixa recebe os ALERTAS do servidor, e era a única sem a regra
    de 55 + DDD que os supervisores já tinham."""
    erros = core.validar_notificacoes({
        "enviar_supervisor": True, "supervisores": {}, "por_regional": {},
        "por_cidade": {}, "copia_fixa": {"ativo": False, "numero": "34 9999-1234"},
    })

    assert any("cópia fixa" in e and "inválido" in e for e in erros), erros
