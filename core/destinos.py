"""Para onde vai o chamado de cada empresa (v1.67.0).

Até a v1.66.0 havia um destino só: o OTRS, dirigido por Selenium. Com a Uai
Telecom entra o segundo, o FlowISP, que tem API JSON e dispensa navegador.

A regra é por EMPRESA, e a empresa que não está no mapa é OTRS: OnNet, Sempre e
todo registro gravado antes desta versão. Assim nenhum agendamento antigo muda
de caminho por acidente.

Módulo separado de `robo.py` e de `flowisp.py` porque quem precisa saber o
destino (executor, API, saúde, validação) não deve importar nenhum dos dois só
para perguntar isto.
"""
import json

DESTINO_OTRS = "otrs"
DESTINO_FLOWISP = "flowisp"

EMPRESA_UAI = "Uai Telecom"

DESTINO_POR_EMPRESA = {
    EMPRESA_UAI: DESTINO_FLOWISP,
}


def destino_da_empresa(empresa):
    """`flowisp` para a Uai; `otrs` para todo o resto, inclusive vazio."""
    return DESTINO_POR_EMPRESA.get((empresa or "").strip(), DESTINO_OTRS)


def destino_do_agendamento(ag):
    """O destino de um agendamento gravado, lendo a empresa do `dados_json`.

    JSON ilegível conta como OTRS — o caminho que existia antes. Quem decide se
    o registro é executável é a validação, que roda depois e o recusa com
    motivo; aqui só se escolhe o caminho.
    """
    try:
        dados = json.loads(ag.get("dados_json") or "{}")
    except (TypeError, ValueError):
        return DESTINO_OTRS
    return destino_da_empresa(dados.get("empresa") if isinstance(dados, dict) else None)
