"""Validação dos dados do formulário de solicitação."""
from core.cidades import CIDADES_POR_EMPRESA

def validar_dados(dados):
    erros = []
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
