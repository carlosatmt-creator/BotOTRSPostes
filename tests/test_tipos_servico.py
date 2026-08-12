"""Tipos de serviço: troca de postes, notificação e mutirão (v1.45.0).

O que estes testes protegem, em ordem de gravidade:

1. **Registro sem tipo continua sendo troca de postes.** São os 87 registros de
   produção, e nenhum foi migrado. Um `KeyError` ou um destino diferente aqui
   mandaria chamado antigo para a fila errada.
2. **Tipo desconhecido é RECUSADO**, não cai no padrão calado — o mesmo defeito
   que "São Paulo" causava no mapa de regionais.
3. Cada tipo leva ao serviço/SLA certos e leva no corpo só os campos que tem.
"""
import pytest

from core.robo import montar_corpo_do_chamado, perfil_do_chamado
from core.tipos_servico import (TIPO_MUTIRAO, TIPO_NOTIFICACAO,
                                TIPO_TROCA_POSTES, normalizar_tipo)
from core.validacao import validar_dados

DADOS = dict(
    empresa="OnNet", cidade="Nova Ponte", regiao="Alto Paranaíba",
    localizacao="https://maps.exemplo/x", data="20/08/2026",
    qtd_postes="3", horario="07:00 as 17:00", texto="detalhes",
    assunto="Troca de postes na rua X",
)


# --------------------------------------------------------------------------
# Compatibilidade com o que já está no banco
# --------------------------------------------------------------------------
@pytest.mark.parametrize("vazio", [None, "", "   "])
def test_registro_sem_tipo_continua_troca_de_postes(vazio):
    """O padrão não pode mudar: é o que 87 registros de produção são."""
    assert normalizar_tipo(vazio) == TIPO_TROCA_POSTES

    perfil = perfil_do_chamado(vazio, "Sempre")
    assert perfil["servico_pai"] == "Troca de Poste"      # singular, na Sempre
    assert perfil["sla_pai"] == "5 dias"
    assert perfil["servico_filho"] == "Acompanhamento de Manutenção de Postes"


def test_tipo_desconhecido_e_recusado_e_nao_cai_no_padrao():
    """Cair no padrão calado mandaria o chamado para a fila errada."""
    assert normalizar_tipo("inventado") is None
    erros = validar_dados(dict(DADOS, tipo_servico="inventado"))
    assert any("Tipo de serviço" in e for e in erros)


def test_os_tres_tipos_validos_passam_na_validacao():
    """Só o TIPO está sob teste aqui.

    A cidade é validada contra o `cidades.json`, que no ambiente de teste é
    vazio — comparar com lista vazia mediria o cadastro de cidades, não o
    tipo, e o teste quebraria por um motivo que não é o dele.
    """
    for tipo in (TIPO_TROCA_POSTES, TIPO_NOTIFICACAO, TIPO_MUTIRAO):
        erros = validar_dados(dict(DADOS, tipo_servico=tipo))
        assert not any("Tipo de serviço" in e for e in erros), tipo


# --------------------------------------------------------------------------
# Destinos no OTRS — conferidos contra as telas reais
# --------------------------------------------------------------------------
@pytest.mark.parametrize("empresa, servico_esperado", [
    ("OnNet", "Troca de Postes"),      # plural
    ("Sempre", "Troca de Poste"),      # singular
])
def test_troca_de_postes_mantem_servico_por_empresa(empresa, servico_esperado):
    """Os nomes NÃO são iguais entre as empresas, e isso precisa sobreviver."""
    assert perfil_do_chamado(TIPO_TROCA_POSTES, empresa)["servico_pai"] == servico_esperado


@pytest.mark.parametrize("tipo", [TIPO_NOTIFICACAO, TIPO_MUTIRAO])
@pytest.mark.parametrize("empresa", ["OnNet", "Sempre"])
def test_notificacao_e_mutirao_vao_para_regularizacao(tipo, empresa):
    """Diferente da troca de postes, o serviço é o MESMO nas duas empresas."""
    p = perfil_do_chamado(tipo, empresa)
    assert p["servico_pai"] == "Regularização de rede"
    assert p["sla_pai"] == "30 dias", "o pai tem SLA de 30 dias, não 5"
    assert p["servico_filho"] == "Exploração em Campo"
    assert p["sla_filho"] == "5 dias"


def test_sla_do_pai_difere_do_sla_do_filho():
    """Foi o detalhe mais fácil de errar: 30 dias no pai, 5 no filho."""
    p = perfil_do_chamado(TIPO_MUTIRAO, "OnNet")
    assert p["sla_pai"] != p["sla_filho"]


# --------------------------------------------------------------------------
# O corpo do chamado
# --------------------------------------------------------------------------
def test_corpo_da_troca_de_postes_nao_mudou():
    corpo = montar_corpo_do_chamado(dict(DADOS, tipo_servico=TIPO_TROCA_POSTES))
    assert "Data da troca de Postes: 20/08/2026" in corpo
    assert "Quantidade de Postes: 3" in corpo
    assert "Horário: 07:00 as 17:00" in corpo


def test_corpo_da_notificacao_nao_tem_horario_nem_quantidade():
    corpo = montar_corpo_do_chamado(dict(DADOS, tipo_servico=TIPO_NOTIFICACAO))
    assert "Data máxima para responder a notificação: 20/08/2026" in corpo
    # A linha tem que SUMIR, não sair vazia: "Quantidade de Postes: " passaria
    # por informação faltando em vez de campo que não existe neste tipo.
    assert "Quantidade de Postes" not in corpo
    assert "Horário" not in corpo


def test_corpo_do_mutirao_tem_horario_mas_nao_quantidade():
    corpo = montar_corpo_do_chamado(dict(DADOS, tipo_servico=TIPO_MUTIRAO))
    assert "Data do mutirão: 20/08/2026" in corpo
    assert "Horário: 07:00 as 17:00" in corpo
    assert "Quantidade de Postes" not in corpo


def test_corpo_sem_tipo_e_identico_ao_da_troca_de_postes():
    """A prova de que nada mudou para o que já estava gravado."""
    sem_tipo = montar_corpo_do_chamado({k: v for k, v in DADOS.items()})
    com_tipo = montar_corpo_do_chamado(dict(DADOS, tipo_servico=TIPO_TROCA_POSTES))
    assert sem_tipo == com_tipo


# --------------------------------------------------------------------------
# A mensagem do WhatsApp segue o mesmo perfil
# --------------------------------------------------------------------------
def test_whatsapp_omite_os_campos_que_o_tipo_nao_tem():
    from core.whatsapp import montar_mensagem_whatsapp

    notif = montar_mensagem_whatsapp(dict(DADOS, tipo_servico=TIPO_NOTIFICACAO),
                                     "2026", "http://x")
    assert "Quantidade de Postes" not in notif
    assert "Horario" not in notif

    mutirao = montar_mensagem_whatsapp(dict(DADOS, tipo_servico=TIPO_MUTIRAO),
                                       "2026", "http://x")
    assert "Horario: 07:00 as 17:00" in mutirao
    assert "Quantidade de Postes" not in mutirao

    antigo = montar_mensagem_whatsapp(dict(DADOS), "2026", "http://x")
    assert "Quantidade de Postes: 3" in antigo, "o fluxo antigo não pode mudar"
    assert "Horario: 07:00 as 17:00" in antigo


def test_whatsapp_qualifica_a_data_conforme_o_tipo():
    """"Data: 25/08" sozinha numa notificação seria lida como data de OBRA.

    O supervisor mobilizaria equipe para um dia que é, na verdade, o limite
    para responder. No corpo do chamado o rótulo já era explícito; a mensagem
    é que ficava ambígua.
    """
    from core.whatsapp import montar_mensagem_whatsapp

    notif = montar_mensagem_whatsapp(dict(DADOS, tipo_servico=TIPO_NOTIFICACAO),
                                     "2026", "http://x")
    assert "Prazo para responder: 20/08/2026" in notif
    assert "\nData: " not in notif

    mutirao = montar_mensagem_whatsapp(dict(DADOS, tipo_servico=TIPO_MUTIRAO),
                                       "2026", "http://x")
    assert "Data do mutirão: 20/08/2026" in mutirao

    # A da troca de postes NÃO muda: é a que os supervisores leem desde sempre,
    # e mexer nela sem motivo é ruído para quem já sabe o que esperar.
    antigo = montar_mensagem_whatsapp(dict(DADOS, tipo_servico=TIPO_TROCA_POSTES),
                                      "2026", "http://x")
    assert "Data: 20/08/2026" in antigo
