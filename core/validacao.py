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
    
    empresa = dados.get('empresa', 'OnNet')
    city = dados.get('cidade', '').strip()
    if not city:
        erros.append("Cidade deve ser selecionada")
    else:
        cidades_validas = CIDADES_POR_EMPRESA.get(empresa, CIDADES_POR_EMPRESA.get("OnNet", {}))
        if city not in cidades_validas:
            erros.append(f"A cidade '{city}' não é válida para a empresa '{empresa}'.")

    if len(assunto) < 5:
        erros.append("Assunto deve ter no mínimo 5 caracteres")
    if len(assunto) > 200:
        erros.append("Assunto não pode exceder 200 caracteres")
    return erros
