"""Leitura do horário informado na notificação da troca de postes.

O campo "Horário" é texto livre porque a notificação chega em formatos que
variam muito. Esta suíte fixa o comportamento esperado para os formatos reais
já vistos, mais os casos-limite que motivaram o desenho da função.
"""
import pytest


# (entrada, esperado, por que este caso existe)
CASOS = [
    # --- formatos que aparecem de verdade nas notificações ---
    ("12:00 às 17:00", "12:00", "intervalo com dois pontos"),
    ("08:00 as 18:00", "08:00", "'as' sem crase"),
    ("12:29", "12:29", "horário único, minuto quebrado"),
    ("08h às 17h", "08:00", "hora com 'h' e sem minutos"),
    ("Não informado", "07:00", "texto sem horário -> padrão"),
    ("", "07:00", "vazio -> padrão"),
    (None, "07:00", "None não pode estourar"),

    # --- hora "crua", aceita só junto de marcador de intervalo ---
    ("Das 8 às 17", "08:00", "sem separador, mas colada a 'às'"),
    ("8 as 17", "08:00", "idem, sem crase"),
    ("8 - 17", "08:00", "idem, com hífen"),
    ("das 7 até 15", "07:00", "idem, com 'até'"),

    # --- o caso que define o desenho da função ---
    # "17h" casa com o padrão mais confiável (tem separador), mas o "8" vem
    # ANTES no texto. Como o contrato é "o primeiro horário", os candidatos dos
    # dois padrões são ordenados por POSIÇÃO, não por qual padrão casou.
    ("Das 8 às 17h", "08:00", "misto: o primeiro por posição vence"),

    # --- variações de separador, caixa e espaço ---
    ("17h30", "17:30", "hora e minuto com 'h' no meio"),
    ("08H30", "08:30", "maiúscula"),
    ("  09:15  ", "09:15", "espaços em volta"),
    ("ÀS 14:00", "14:00", "acento e caixa alta"),
    ("as 6h", "06:00", "hora de um dígito"),
    ("8:5", "08:05", "minuto de um dígito"),
    ("0:00", "00:00", "meia-noite é válida"),
    ("23:59", "23:59", "limite superior"),

    # --- inválidos: descarta e CONTINUA procurando ---
    ("25:00 e 12:00", "12:00", "hora inválida não encerra a busca"),
    ("12:99 depois 13:30", "13:30", "minuto inválido não encerra a busca"),
    ("25:00", "07:00", "só inválido -> padrão"),
    ("99:99", "07:00", "idem"),

    # --- não pode confundir número solto com horário ---
    ("Não informado - 3 postes", "07:00", "hífen sem dígito antes não é intervalo"),
    ("aguardando definicao", "07:00", "texto puro"),
    ("---", "07:00", "só pontuação"),
    ("período da manhã", "07:00", "período sem hora"),

    # --- texto real bagunçado ---
    ("manhã (08:00)", "08:00", "hora entre parênteses"),
    ("previsto para 13h, sujeito a alteração", "13:00", "hora no meio da frase"),
    # --- medidos em 17/10/2026: davam a hora errada ---
    ("4 horas (13:00 às 17:00)", "13:00", "duração em horas não é horário"),
    ("2 horas a partir das 9h", "09:00", "duração antes do horário"),
    ("OS 1014: 08:00", "08:00", "fim de número de OS não é hora"),
    ("14hs", "14:00", "'hs' continua sendo hora"),
]


@pytest.mark.parametrize("entrada,esperado,motivo", CASOS,
                         ids=[c[2] for c in CASOS])
def test_extrai_horario(core, entrada, esperado, motivo):
    assert core.extrair_primeiro_horario(entrada) == esperado


def test_padrao_none_permite_saber_que_nao_leu(core):
    """Com `padrao=None` dá para distinguir 'li 07:00' de 'não li nada'.

    A tela usa isso para avisar que a hora é um chute, e não algo que estava
    escrito na notificação.
    """
    assert core.extrair_primeiro_horario("Não informado", padrao=None) is None
    assert core.extrair_primeiro_horario("07:00", padrao=None) == "07:00"


def test_sugestao_e_d_menos_1_na_hora_lida(core):
    from datetime import date
    obra = date(2026, 8, 12)
    data, hora, lido = core.sugerir_agendamento(obra, "12:00 às 17:00")
    assert data == date(2026, 8, 11), "sugestão deve ser D-1 da obra"
    assert hora.strftime("%H:%M") == "12:00"
    assert lido == "12:00", "deve informar que a hora veio da notificação"


def test_sugestao_cai_no_padrao_quando_nao_da_para_ler(core):
    from datetime import date
    data, hora, lido = core.sugerir_agendamento(date(2026, 8, 12), "Não informado")
    assert data == date(2026, 8, 11)
    assert hora.strftime("%H:%M") == core.HORARIO_AGENDAMENTO_PADRAO
    assert lido is None, "None sinaliza que a hora é padrão, não lida"


@pytest.mark.parametrize("dias,esperado", [
    (1, "D-1"), (3, "D-3"), (0, "no mesmo dia"), (-2, "D+2"),
])
def test_rotulo_de_distancia_nao_mente(core, dias, esperado):
    """O padrão sugerido é D-1, mas o campo é editável.

    Escrever "D-1" fixo no resumo seria mentira assim que o usuário mudasse a
    data — daí o rótulo ser calculado.
    """
    from datetime import date, timedelta
    obra = date(2026, 8, 12)
    assert core.descrever_distancia_da_obra(obra - timedelta(days=dias), obra) == esperado
