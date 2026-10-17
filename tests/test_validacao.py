# -*- coding: utf-8 -*-
"""Validação do formulário: o que passa aqui vai para o OTRS."""
import pytest


@pytest.mark.parametrize("empresa", ["Inventada", "", None, "onnet"])
def test_empresa_desconhecida_e_recusada_mesmo_com_cidade_que_existe(core, dados_validos, empresa):
    """Até 17/10/2026 ela caía calada nas cidades da OnNet: "Patos de Minas"
    passava, e o robô só recusava depois de logar no OTRS."""
    erros = core.validar_dados(dict(dados_validos, empresa=empresa))

    assert any("Empresa" in e for e in erros), erros


def test_empresa_valida_segue_passando(core, dados_validos):
    assert core.validar_dados(dados_validos) == []


def test_assunto_curto_nao_se_esconde_atras_de_espacos(core, dados_validos):
    erros = core.validar_dados(dict(dados_validos, assunto="  ab   "))

    assert any("mínimo 5" in e for e in erros), erros
