"""Leitura do horário informado na notificação da troca de postes."""
import re
from datetime import datetime, timedelta

# --- LEITURA DO HORÁRIO INFORMADO NA NOTIFICAÇÃO ---
# O campo "Horário" é texto livre de propósito: a notificação da troca de postes
# chega em formatos que variam muito ("12:00 às 17:00", "08h", "Não informado",
# vazio). Para sugerir a hora do agendamento precisamos extrair daí um horário
# utilizável, sem nunca falhar - na pior hipótese cai no padrão.
HORARIO_AGENDAMENTO_PADRAO = "07:00"

# 1) Horário com separador explícito: "12:00", "08h", "17h30", "8:5", "14hs".
#    Três travas, todas medidas em texto que dava errado até 17/10/2026:
#    - nada de DÍGITO antes: em "OS 1014: 08:00" o "14:" casava, e com o
#      ":" sem minuto obrigatório saía 14:08;
#    - `:` exige o minuto, pelo mesmo motivo;
#    - `h` não pode vir colado a uma letra: "4 horas (13:00 às 17:00)" dava
#      04:00, e "2 horas a partir das 9h" dava 02:00. `hs`/`hrs` continuam
#      valendo, porque aqui querem dizer hora ("14hs").
_RE_HORA_COM_SEPARADOR = re.compile(
    r"(?<!\d)(\d{1,2})\s*(?::\s*(\d{1,2})|h(?:r?s)?(?![a-zà-ú])\s*(\d{1,2})?)",
    re.IGNORECASE)
# 2) Hora "crua", sem separador, aceita SÓ quando colada a um marcador de
#    intervalo ("Das 8 às 17"). Exigir o marcador é o que impede casar com
#    quantidade de postes ou pedaço de data, que também são números soltos.
#    O lookbehind evita pegar o "00" de "12:00 às 17:00" como se fosse a hora.
_RE_HORA_EM_INTERVALO = re.compile(
    r"(?<![\d:h])(\d{1,2})\s*(?:às|as|até|ate|[-–—])\s*\d{1,2}", re.IGNORECASE
)

def extrair_primeiro_horario(texto, padrao=HORARIO_AGENDAMENTO_PADRAO):
    """Extrai o PRIMEIRO horário válido de um texto livre, normalizado em HH:MM.

    "Primeiro" é por posição no texto, não por ordem dos padrões: em
    "Das 8 às 17h" o horário que interessa é o 8, mesmo o "17h" sendo o que
    casa com o padrão mais confiável. Hora fora de 0-23 (ou minuto fora de
    0-59) é descartada e a busca continua, então "25:00 e 12:00" devolve 12:00.
    Sem nada aproveitável, devolve `padrao` em vez de levantar erro - quem
    chama está apenas sugerindo um valor que o usuário ainda pode editar.
    """
    t = (texto or "").strip()
    if not t:
        return padrao
    candidatos = []
    for m in _RE_HORA_COM_SEPARADOR.finditer(t):
        candidatos.append((m.start(), int(m.group(1)), int(m.group(2) or m.group(3) or 0)))
    for m in _RE_HORA_EM_INTERVALO.finditer(t):
        candidatos.append((m.start(), int(m.group(1)), 0))
    for _pos, hora, minuto in sorted(candidatos):
        if 0 <= hora <= 23 and 0 <= minuto <= 59:
            return f"{hora:02d}:{minuto:02d}"
    return padrao

def sugerir_agendamento(data_obra, horario_texto):
    """Sugere quando criar o chamado: D-1 da obra, na hora lida da notificação.

    Devolve `(data, hora, horario_lido)`. `horario_lido` é None quando não deu
    para extrair nada do texto e a hora veio do padrão - a tela usa isso para
    avisar que o valor é um chute, não algo que estava na notificação.
    """
    lido = extrair_primeiro_horario(horario_texto, padrao=None)
    hora = datetime.strptime(lido or HORARIO_AGENDAMENTO_PADRAO, "%H:%M").time()
    return data_obra - timedelta(days=1), hora, lido

def descrever_distancia_da_obra(data_agendamento, data_obra):
    """'D-1', 'D-3', 'no mesmo dia' ou 'D+2' — para o resumo não mentir.

    O padrão sugerido é D-1, mas o campo é editável; escrever "D-1" fixo no
    resumo estaria errado assim que o usuário mudasse a data.
    """
    dias = (data_obra - data_agendamento).days
    if dias > 0:
        return f"D-{dias}"
    if dias == 0:
        return "no mesmo dia"
    return f"D+{abs(dias)}"
