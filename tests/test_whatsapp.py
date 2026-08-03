"""Mensagem de notificação enviada por WhatsApp.

Quem lê a mensagem é o supervisor que vai à obra: os dados precisam ser os do
CHAMADO, nunca os do momento em que a mensagem saiu.
"""
from datetime import datetime

import pytest


@pytest.fixture
def dados_da_obra(dados_validos):
    """Formulário de uma obra marcada para 04/08/2026."""
    return dict(dados_validos, data="04/08/2026", horario="8:00 as 16:00",
                cidade="Pirapora", regiao="Alto Paranaíba", qtd_postes="2",
                assunto="Troca de postes 04/08/2026 - Pirapora",
                localizacao="https://maps.app.goo.gl/nWBi6ibsjb2Aw6pQ9")


def test_data_e_a_da_obra_e_nao_a_do_envio(core, dados_da_obra):
    """O bug real: chamado aberto em 03/08 para obra em 04/08 avisava "03/08".

    A mensagem dizia `Troca de postes 04/08/2026` no assunto e `Data: 03/08/2026`
    logo abaixo — o supervisor via duas datas diferentes para a mesma obra.
    Acontece sempre que o chamado não é criado no mesmo dia da obra, o que é a
    regra quando se agenda para D-1.
    """
    enviada_em = datetime(2026, 8, 3, 9, 44, tzinfo=core.FUSO_BRASIL)

    msg = core.montar_mensagem_whatsapp(
        dados_da_obra, "2026080362000735", "https://exemplo/chamado",
        agora=enviada_em,
    )

    assert "Data: 04/08/2026" in msg, "tem que mostrar a data da OBRA"
    assert "Data: 03/08/2026" not in msg, "não pode mostrar a data do envio"


def test_horario_e_o_texto_livre_do_formulario(core, dados_da_obra):
    """O campo aceita "8:00 as 16:00", "manhã" etc. — vai literal, sem parsing."""
    msg = core.montar_mensagem_whatsapp(dados_da_obra, "123", "url")
    assert "Horario: 8:00 as 16:00" in msg


def test_saudacao_acompanha_a_hora_do_envio(core, dados_da_obra):
    """A saudação é a única coisa que depende de QUANDO a mensagem sai."""
    manha = datetime(2026, 8, 3, 9, 0, tzinfo=core.FUSO_BRASIL)
    tarde = datetime(2026, 8, 3, 15, 0, tzinfo=core.FUSO_BRASIL)

    assert core.montar_mensagem_whatsapp(dados_da_obra, "1", "u", agora=manha).startswith("Bom dia")
    assert core.montar_mensagem_whatsapp(dados_da_obra, "1", "u", agora=tarde).startswith("Boa tarde")


def test_mensagem_leva_os_dados_do_chamado(core, dados_da_obra):
    msg = core.montar_mensagem_whatsapp(dados_da_obra, "2026080362000735", "https://exemplo/x")
    for esperado in ["Troca de postes 04/08/2026 - Pirapora", "2026080362000735",
                     "Cidade: Pirapora", "Regional: Alto Paranaíba",
                     "Quantidade de Postes: 2",
                     "https://maps.app.goo.gl/nWBi6ibsjb2Aw6pQ9", "https://exemplo/x"]:
        assert esperado in msg, f"faltou na mensagem: {esperado!r}"
