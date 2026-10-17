"""Validação dos dados do formulário de solicitação."""
from core.cidades import CIDADES_POR_EMPRESA
from core.tipos_servico import normalizar_tipo

def validar_dados(dados):
    erros = []
    # Vazio = troca de postes, que é o que todo registro anterior à v1.45.0 é.
    # Um tipo DESCONHECIDO, porém, é recusado: cair no padrão silenciosamente
    # mandaria o chamado para a fila errada sem ninguém perceber — o mesmo
    # erro que "São Paulo" causava no mapa de regionais.
    if normalizar_tipo(dados.get("tipo_servico")) is None:
        erros.append(f"Tipo de serviço '{dados.get('tipo_servico')}' é inválido.")
    assunto = dados.get('assunto', '') or ''
    if not assunto.strip():
        erros.append("Assunto é obrigatório")
    if not dados.get('localizacao') or len(dados['localizacao'].strip()) == 0:
        erros.append("Localização é obrigatória")
    
    # Empresa desconhecida é recusada AQUI. Até 17/10/2026 ela caía calada nas
    # cidades da OnNet: com uma cidade de mesmo nome passava, e o robô só a
    # recusava depois de logar no OTRS (`FILA_POR_EMPRESA`), com o agendamento
    # já consumido. Vazio também: o robô lê `dados["empresa"]` direto.
    empresa = (dados.get('empresa') or '').strip()
    if empresa not in CIDADES_POR_EMPRESA:
        erros.append(f"Empresa '{empresa}' é inválida.")
    # `or ''` antes do strip, não `.get('cidade', '')`: o default do `.get` só
    # entra em jogo quando a CHAVE não existe. Um `dados` com `cidade=None`
    # explícito (chave presente, valor nulo) faz `.get` devolver None mesmo
    # com o default, e `.strip()` num None derruba a validação inteira com
    # AttributeError em vez de reportar "cidade inválida" - o mesmo cuidado
    # que `assunto` e `localizacao` já tomam duas linhas abaixo.
    city = (dados.get('cidade') or '').strip()
    if not city:
        erros.append("Cidade deve ser selecionada")
    else:
        if empresa in CIDADES_POR_EMPRESA and city not in CIDADES_POR_EMPRESA[empresa]:
            erros.append(f"A cidade '{city}' não é válida para a empresa '{empresa}'.")

    # Sem os espaços: "  ab   " tinha 7 caracteres e passava.
    if len(assunto.strip()) < 5:
        erros.append("Assunto deve ter no mínimo 5 caracteres")
    if len(assunto) > 200:
        erros.append("Assunto não pode exceder 200 caracteres")
    return erros
