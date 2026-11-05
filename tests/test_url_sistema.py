# -*- coding: utf-8 -*-
"""A `URL_SISTEMA` é onde o robô digita a senha do OTRS; não é texto livre.

O painel a deixava editável sem validar nada: um admin comprometido (ou um
engano) a trocava por um clone e a senha ia no próximo login.
"""
import pytest

from core.config import erro_da_url_do_otrs, validar_config_painel


@pytest.mark.parametrize("url", [
    "https://atende.sempre.net.br/",
    "https://atende.sempre.net.br/znuny/index.pl",
    "https://ATENDE.SEMPRE.NET.BR/",
    "https://atende.sempre.net.br:443/",
    "https://atende.sempre.net.br./",
])
def test_o_endereco_certo_passa(url):
    assert erro_da_url_do_otrs(url) is None


@pytest.mark.parametrize("url, trecho", [
    ("http://atende.sempre.net.br/", "https"),
    ("https://atende-sempre.net.br/", "lista de hosts"),
    ("https://atende.sempre.net.br.evil.com/", "lista de hosts"),
    ("https://evil.com/atende.sempre.net.br/", "lista de hosts"),
    ("https://atende.sempre.net.br@evil.com/", "usuário"),
    ("https://usuario:senha@atende.sempre.net.br/", "usuário"),
    ("javascript:alert(1)", "https"),
    ("//atende.sempre.net.br/", "https"),
    ("atende.sempre.net.br", "https"),
    ("https://xn--tende-sempre-fkb.net.br/", "lista de hosts"),
    ("https://atende.sempre.net.br:porta/", "válido"),
    ("", "https"),
    ("https://", "lista de hosts"),
])
def test_o_que_nao_e_o_otrs_e_recusado(url, trecho):
    erro = erro_da_url_do_otrs(url)

    assert erro and trecho in erro, erro


def test_a_lista_vem_do_ambiente_e_aceita_varios(monkeypatch):
    monkeypatch.setenv("OTRS_URL_HOSTS_PERMITIDOS", "otrs.a.com, otrs.b.com")

    assert erro_da_url_do_otrs("https://otrs.b.com/") is None
    assert erro_da_url_do_otrs("https://atende.sempre.net.br/") is not None


def test_o_erro_nao_ecoa_o_valor_recebido():
    """O valor pode ser qualquer coisa que quem chamou escolheu."""
    assert "evil-segredo" not in validar_config_painel(
        {"URL_SISTEMA": "https://usuario:evil-segredo@atende.sempre.net.br/"})[0]


def test_a_validacao_do_painel_chama_a_regra():
    assert validar_config_painel({"URL_SISTEMA": "https://atende.sempre.net.br/"}) == []
    assert validar_config_painel({"URL_SISTEMA": "https://evil.com/"})


def test_a_quebra_de_linha_continua_sendo_recusada_por_ela_mesma():
    """A regra nova vem DEPOIS da checagem de quebra de linha: aquela tem teste
    próprio, e esta não pode mascará-la com outra mensagem."""
    erros = validar_config_painel({"URL_SISTEMA": "https://atende.sempre.net.br/\nX=1"})

    assert erros == ["'URL_SISTEMA' não pode conter quebra de linha."]
