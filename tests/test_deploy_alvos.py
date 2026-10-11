# -*- coding: utf-8 -*-
"""O `scripts/deploy.sh` serve DOIS hosts, e isso só é seguro se o que varia
estiver todo preso no bloco de perfil.

Por que testar um shell script daqui, em vez de confiar na leitura: este script
instala código em produção, e os dois defeitos que ele já teve (a v1.52.1, em
que `docker restart` não trocava a imagem, e a v1.52.2, em que serviço novo não
nascia do restart) tinham a mesma forma — o script dizia "Pronto" sobre algo
que não aconteceu. Um alvo errado é a versão mais cara desse mesmo defeito:
instalaria o compose de um host no outro, trocando rede, portas e QUEM EXECUTA.

Nenhum destes testes roda o script. Eles leem a FONTE, como o
`tests/test_robo.py` já faz para a ordem das chamadas e o
`tests/test_kuma_template.py` para o guarda — precedente do repositório.
"""
import io
import re
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parent.parent / "scripts" / "deploy.sh"
FONTE = io.open(DEPLOY, encoding="utf-8").read()

ALVOS = ("vps", "zimaos")


def _bloco_do_perfil():
    """O trecho entre `case "$ALVO" in` e o `esac` que o fecha."""
    i = FONTE.index('case "$ALVO" in')
    j = FONTE.index("\nesac", i)
    return FONTE[i:j]


def _ramos():
    """{alvo: texto do ramo} — o que cada perfil declara, sem o resto."""
    bloco = _bloco_do_perfil()
    cortes = {}
    for alvo in ALVOS:
        cortes[alvo] = bloco.index("\n  %s)" % alvo)
    # cada ramo vai do próprio cabeçalho até o `;;` que o encerra
    saida = {}
    for alvo, inicio in cortes.items():
        fim = bloco.index("\n    ;;", inicio)
        saida[alvo] = bloco[inicio:fim]
    return saida


def _atribuicoes(texto):
    """Os nomes de variável que um ramo define (indentação de 4 espaços)."""
    return set(re.findall(r"^    ([A-Z_]+)=", texto, re.M))


# ---------------------------------------------------------------------------
# O invariante que sustenta o desenho inteiro.
# ---------------------------------------------------------------------------
def test_os_dois_perfis_definem_exatamente_as_mesmas_variaveis():
    """Variável que existe num ramo e falta no outro MORRE no meio do deploy.

    O script roda com `set -u`, então a falta não é um valor vazio: é um
    `unbound variable` — e ele estoura no passo em que a variável é usada, que
    pode ser DEPOIS de os arquivos já terem sido copiados. Por isso a conferência
    é de conjunto, não de presença: acrescentar um parâmetro de host sem dar o
    equivalente ao outro alvo é o erro que este teste existe para pegar.
    """
    ramos = _ramos()
    vps = _atribuicoes(ramos["vps"])
    zimaos = _atribuicoes(ramos["zimaos"])

    assert vps, "nao achei atribuicao nenhuma no ramo da vps"
    faltando_na_vps = zimaos - vps
    faltando_no_zimaos = vps - zimaos
    assert not faltando_na_vps, "o ramo vps nao define: %s" % sorted(faltando_na_vps)
    assert not faltando_no_zimaos, "o ramo zimaos nao define: %s" % sorted(
        faltando_no_zimaos
    )


@pytest.mark.parametrize(
    "alvo,compose",
    [("vps", "docker-compose.vps.yml"), ("zimaos", "docker-compose.yml")],
)
def test_cada_alvo_instala_o_compose_do_proprio_host(alvo, compose):
    """O compose é o único arquivo que troca de nome no caminho.

    Instalar o do host errado não quebra nada na hora: o `cp` passa, o script
    diz "ok". O estrago aparece no restart, com a rede, as portas publicadas e
    o `profiles` do executor trocados — e é o executor que abre chamado.
    """
    ramo = _ramos()[alvo]
    achado = re.search(r'^    COMPOSE_FONTE="([^"]+)"', ramo, re.M)
    assert achado, "o ramo %s nao declara COMPOSE_FONTE" % alvo
    assert achado.group(1) == compose


def test_o_alvo_padrao_e_a_vps():
    """Quem serve `bototrs.mapfiber.com.br` desde 11/10/2026 é a VPS.

    Um padrão apontado para a máquina parada faria `scripts/deploy.sh` sem
    argumento instalar código onde ninguém acessa — e o script terminaria
    dizendo "Pronto", porque os containers do ZimaOS sobem e respondem.
    """
    assert re.search(r'^ALVO="vps"', FONTE, re.M), "o padrao de ALVO nao e vps"


# ---------------------------------------------------------------------------
# Nada específico de host pode vazar do bloco de perfil para o corpo.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "marca,porque",
    [
        ("localhost:4600", "a API da VPS nao publica porta: la isso devolve 000"),
        ("/DATA", "caminho que so existe no ZimaOS"),
        ("cli-plugins", "o plugin pelo caminho absoluto so e preciso no ZimaOS"),
        ("10.10.10.10", "endereco do ZimaOS"),
        ("64.181.186.81", "endereco da VPS"),
        ("/home/ubuntu", "caminho que so existe na VPS"),
    ],
)
def test_o_corpo_do_script_nao_conhece_o_host(marca, porque):
    """O corpo lê variáveis; endereço e caminho moram no perfil.

    Esta é a regra que faz uma correção de passo valer para os dois hosts de
    uma vez. Quando ela cai, o sintoma é pior do que um erro: o passo funciona
    num alvo e mente no outro — exatamente o que o `curl localhost:4600`
    faria aqui, devolvendo vazio e deixando a contagem do histórico em zero
    nos DOIS lados da comparação, que então "bate".
    """
    bloco = _bloco_do_perfil()
    corpo = FONTE.replace(bloco, "")
    # Comentário é prosa: ele explica o perfil e pode citar o host sem que isso
    # seja dependência. O que importa é CÓDIGO.
    codigo = "\n".join(
        l for l in corpo.split("\n") if not l.lstrip().startswith("#")
    )
    assert marca not in codigo, "%s aparece no corpo do script (%s)" % (marca, porque)


def test_o_compose_sai_da_remessa_generica_e_vai_renomeado():
    """Se o compose fosse no lote genérico, a VPS receberia o arquivo do ZimaOS.

    O lote é a lista de DESTINOS (`ARQUIVOS_RAIZ`), e nela o nome é sempre
    `docker-compose.yml`. Mandar essa lista inteira por `scp` copiaria o
    compose do ZimaOS para qualquer alvo — por isso ele é filtrado para fora e
    enviado numa linha própria, a partir de `$COMPOSE_FONTE`.
    """
    assert "docker-compose.yml" in FONTE.split("ARQUIVOS_RAIZ=")[1].split("\n")[0]
    assert re.search(
        r"ENVIAR_RAIZ=.*grep -v '\^docker-compose\.yml\$'", FONTE
    ), "o compose nao e filtrado para fora do lote generico"
    assert re.search(
        r'scp [^\n]*"\$RAIZ/\$COMPOSE_FONTE" "\$SERVIDOR:\$STAGING/docker-compose\.yml"',
        FONTE,
    ), "o compose do alvo nao e enviado com o nome de destino"


def test_o_md5_do_compose_e_conferido_contra_o_nome_de_origem():
    """O loop de md5 compara caminhos iguais e não alcança arquivo renomeado.

    Sem esta conferência própria, o compose seria o ÚNICO arquivo do deploy a
    chegar sem prova — e é o que decide quem executa.
    """
    assert re.search(
        r'md5sum "\$RAIZ/\$COMPOSE_FONTE"', FONTE
    ), "o md5 do compose nao e conferido contra o arquivo de origem"


def test_a_senha_do_sudo_so_e_pedida_onde_existe():
    """Na VPS os arquivos são do `ubuntu` que entra pelo SSH: não há sudo.

    Pedir senha ali prenderia o deploy num prompt que não tem resposta certa.
    """
    assert re.search(
        r'if \[ "\$DRY_RUN" = "0" \] && \[ "\$PRECISA_SUDO" = "1" \]', FONTE
    ), "o prompt de senha nao esta condicionado ao PRECISA_SUDO"
    assert re.search(
        r'if \[ "\$PRECISA_SUDO" = "0" \]', FONTE
    ), "raiz_remota() nao tem o caminho sem sudo"
