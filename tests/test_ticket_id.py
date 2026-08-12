"""O TicketID interno do OTRS, guardado para os links funcionarem.

Contexto do problema, que é o que dá sentido a estes testes: o OTRS abre o
`AgentTicketZoom` por `TicketNumber`, mas **não** deriva o `TicketID` a partir
dele nem o coloca na URL (verificado contra o OTRS real). Módulos que dependem
do parâmetro — o assistente de IA, por onde a equipe fecha chamado — abrem em
modo genérico e ficam inúteis. Guardar o ID e preferir a URL por ID contorna
isso sem depender de mudança no OTRS.
"""
import pytest

from core.banco import (listar_chamados_historico, registrar_ticket_ids,
                        salvar_chamado_historico)
from core.whatsapp import montar_url_chamado


class ConfigFalsa:
    def __init__(self, **valores):
        self._v = valores

    def get(self, chave, padrao=""):
        return self._v.get(chave, padrao)


# --------------------------------------------------------------------------
# Gravação
# --------------------------------------------------------------------------
def test_grava_o_id_do_pai_e_do_filho(core):
    salvar_chamado_historico("Troca de poste", "202601", "202602")

    assert registrar_ticket_ids({"202601": "303952", "202602": "303954"}) == 2

    reg = listar_chamados_historico()[0]
    assert reg["ticket_id_pai"] == "303952"
    assert reg["ticket_id_filho"] == "303954"


def test_nao_reescreve_id_ja_conhecido(core):
    """O TicketID é chave primária no OTRS: imutável.

    A varredura de status roda de 6 em 6 horas sobre todos os chamados abertos
    e coleta o ID de novo toda vez (custa zero, a página já está aberta).
    Regravar o mesmo valor a cada rodada seria escrita à toa num banco que três
    processos compartilham — por isso o UPDATE tem `IS NULL OR = ''`.
    """
    salvar_chamado_historico("Troca de poste", "202601", None)
    registrar_ticket_ids({"202601": "303952"})

    # Segunda passada: nada a fazer.
    assert registrar_ticket_ids({"202601": "303952"}) == 0
    # E um valor divergente não sobrescreve o que já está lá.
    assert registrar_ticket_ids({"202601": "999999"}) == 0
    assert listar_chamados_historico()[0]["ticket_id_pai"] == "303952"


def test_ignora_entradas_vazias(core):
    salvar_chamado_historico("Troca de poste", "202601", None)
    assert registrar_ticket_ids({"202601": "", "202601 ": None, "": "303952"}) == 0
    assert registrar_ticket_ids({}) == 0
    assert not listar_chamados_historico()[0]["ticket_id_pai"]


def test_numero_que_nao_esta_no_historico_nao_cria_linha(core):
    salvar_chamado_historico("Troca de poste", "202601", None)
    assert registrar_ticket_ids({"999999": "303952"}) == 0
    assert len(listar_chamados_historico()) == 1


def test_o_historico_devolve_as_colunas_novas(core):
    """Se a SELECT não listar as colunas, elas nunca chegam à tela — e o bug
    reapareceria com o banco correto por baixo."""
    salvar_chamado_historico("Troca de poste", "202601", "202602")
    reg = listar_chamados_historico()[0]
    assert "ticket_id_pai" in reg and "ticket_id_filho" in reg


# --------------------------------------------------------------------------
# Montagem do link
# --------------------------------------------------------------------------
POR_NUMERO = "https://otrs.exemplo/index.pl?Action=AgentTicketZoom;TicketNumber={numero}"
POR_ID = "https://otrs.exemplo/index.pl?Action=AgentTicketZoom;TicketID={id}"


def test_prefere_o_id_quando_conhecido():
    config = ConfigFalsa(OTRS_URL_CHAMADO=POR_NUMERO, OTRS_URL_CHAMADO_ID=POR_ID)
    url = montar_url_chamado(config, "202602", "303954")
    assert url.endswith("TicketID=303954")


def test_cai_no_numero_sem_id():
    """Chamado antigo, ainda não varrido: o link tem que continuar abrindo o
    chamado. Pior que link por número é link nenhum."""
    config = ConfigFalsa(OTRS_URL_CHAMADO=POR_NUMERO, OTRS_URL_CHAMADO_ID=POR_ID)
    assert montar_url_chamado(config, "202602", None).endswith("TicketNumber=202602")


def test_cai_no_numero_sem_modelo_de_id():
    """`OTRS_URL_CHAMADO_ID` vazio desliga o recurso sem quebrar nada."""
    config = ConfigFalsa(OTRS_URL_CHAMADO=POR_NUMERO, OTRS_URL_CHAMADO_ID="")
    assert montar_url_chamado(config, "202602", "303954").endswith("TicketNumber=202602")


@pytest.mark.parametrize("numero", [None, ""])
def test_sem_numero_nao_explode(numero):
    config = ConfigFalsa(OTRS_URL_CHAMADO=POR_NUMERO)
    assert montar_url_chamado(config, numero, None) == POR_NUMERO.replace("{numero}", "")
