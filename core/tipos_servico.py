"""Vocabulário dos tipos de serviço do formulário.

Módulo deliberadamente SEM importações do projeto. `core/robo.py` importa
`core/validacao.py`, então qualquer constante que os dois precisem conhecer
tem que morar fora dos dois — foi exatamente o ciclo de import que a primeira
versão desta mudança criou.

Os destinos no OTRS (fila, serviço, SLA) continuam em `core/robo.py`, junto
dos outros mapas: é lá que a convenção 5 do CLAUDE.md manda editar.
"""

# Fluxo original: abre chamado de troca de postes. É o valor implícito de todo
# registro anterior à v1.45.0 — o campo vazio no banco significa este tipo, e
# nada foi migrado.
TIPO_TROCA_POSTES = "troca_postes"

# Notificação da CEMIG com prazo para responder. Não tem horário nem
# quantidade de postes, e o chamado é criado NA HORA: a data é um prazo a
# cumprir, então adiar a criação come o prazo.
TIPO_NOTIFICACAO = "notificacao"

# Mutirão marcado para uma data. Tem horário, não tem quantidade de postes, e
# é agendável como a troca de postes (padrão D-1, editável).
TIPO_MUTIRAO = "mutirao"

TIPOS_DE_SERVICO = (TIPO_TROCA_POSTES, TIPO_NOTIFICACAO, TIPO_MUTIRAO)

# Os que a aba "Notificações e Mutirões" oferece. A troca de postes fica de
# fora porque tem aba própria, com campos que estes não têm.
TIPOS_DA_ABA_NOTIFICACOES = (TIPO_NOTIFICACAO, TIPO_MUTIRAO)

ROTULO_DO_TIPO = {
    TIPO_TROCA_POSTES: "Troca de Postes",
    TIPO_NOTIFICACAO: "Notificação",
    TIPO_MUTIRAO: "Mutirão",
}

def normalizar_tipo(valor):
    """Devolve um tipo conhecido, ou None se o valor for inválido.

    Vazio vira troca de postes (o histórico inteiro). Valor DESCONHECIDO vira
    None em vez de cair no padrão: mandar para a fila errada calado é o mesmo
    defeito que "São Paulo" causava no mapa de regionais, e quem chama precisa
    poder recusar.
    """
    texto = (valor or "").strip()
    if not texto:
        return TIPO_TROCA_POSTES
    return texto if texto in TIPOS_DE_SERVICO else None
