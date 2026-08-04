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


def test_sem_destinatario_nao_grava_nada(core, dados_validos, cliente_falso, config_falso):
    """Não é falha de envio: é ausência de configuração, e inventar uma linha
    de "falhou" aqui faria parecer erro do WhatsApp."""
    core.salvar_notificacoes({
        "enviar_supervisor": False, "supervisores": {}, "por_regional": {},
        "por_cidade": {}, "copia_fixa": {"ativo": False, "nome": "", "numero": ""},
    })
    core.notificar_supervisor_whatsapp(config_falso, dados_validos, "2026080100004", [])
    assert core.listar_notificacoes() == []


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
