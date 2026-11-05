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


# ---------------------------------------------------------------------------
# O abort mudo. Descoberto com `--alvo zimaos`, que e o caminho de rollback.
# ---------------------------------------------------------------------------
def _medicoes():
    """As linhas que medem estado pela API remota."""
    return [
        l for l in FONTE.split("\n")
        if re.match(r'^[A-Z_]+="\$\(remoto "curl', l)
    ]


def test_toda_medicao_pela_api_tolera_nao_haver_resposta():
    """`set -o pipefail` + `grep` sem match = morte sem mensagem.

    O script roda com `set -euo pipefail`. Com a API fora do ar o `curl` volta
    vazio, o `grep` devolve 1, e o `set -e` matava o script NA MEDICAO -- antes
    do `morrer` que existe justamente para dizer que a API nao respondeu.
    Medido: `--alvo zimaos` com os containers parados saia com codigo 1 e
    nenhuma linha, nem no stderr.

    E o pior momento possivel para ficar mudo, porque e o rollback: ali o
    destino esta fora do ar por definicao.

    O `|| true` troca o STATUS, nao a saida -- o `wc -l` ja escreveu o "0" --,
    e e esse "0" que faz o guarda explicito disparar com mensagem.
    """
    medicoes = _medicoes()
    assert len(medicoes) >= 7, "esperava as medicoes de antes e depois, achei %d" % len(
        medicoes
    )
    sem_guarda = [l.strip() for l in medicoes if not l.rstrip().endswith('|| true)"')]
    assert not sem_guarda, "medicao que mata o script calado:\n  " + "\n  ".join(
        sem_guarda
    )


def test_o_estado_antes_tem_guarda_explicito_com_o_host():
    """Tolerar a falha sem denunciar seria trocar morte muda por deploy cego.

    O `|| true` so e correto porque existe um guarda logo abaixo que recusa
    seguir com medicao vazia -- e ele nomeia o host, porque com dois alvos
    "a API nao respondeu" nao diz em qual.
    """
    assert re.search(
        r'\[ -n "\$VERSAO_ANTES" \] \|\| morrer "a API em \$SERVIDOR', FONTE
    ), "falta o guarda da versao, ou ele nao nomeia o host"
    assert re.search(
        r'\[ "\$HISTORICO_ANTES" -gt 0 \] \|\| morrer [^\n]*\$SERVIDOR', FONTE
    ), "o guarda do historico nao nomeia o host"


def test_front_fora_do_ar_nao_e_acusado_de_furo_de_autenticacao():
    """"O LOGIN NAO ESTA PROTEGENDO" e a frase mais grave deste script.

    Ela existe porque ate a v1.41.3 o sistema esteve publicado SEM autenticacao
    nenhuma. Mas o `curl` devolve 000 quando nao conecta, e sem distinguir isso
    a mensagem dispararia por front fora do ar -- mandando alguem caçar um furo
    de autenticacao que nao existe, no meio de um deploy. Falta de resposta e
    falta de prova, nao prova de falha.
    """
    i = FONTE.index('PORTAO="$(remoto')
    j = FONTE.index("O LOGIN NÃO ESTÁ PROTEGENDO", i)
    entre = FONTE[i:j]
    assert '"000"' in entre and "-z \"$PORTAO\"" in entre, (
        "entre medir o portao e acusar o furo nao ha ramo para 'nao respondeu'"
    )


# ---------------------------------------------------------------------------
# O retrato de produção tem de olhar a MESMA máquina que o deploy instala
# ---------------------------------------------------------------------------
PRODUCAO = Path(__file__).resolve().parent.parent / "scripts" / "producao.sh"


def test_o_retrato_de_producao_aponta_para_o_mesmo_host_do_deploy():
    """Dois arquivos com o endereço da produção é uma cópia que pode divergir.

    E a divergência aqui não faz barulho: o `producao.sh` só lê, então apontar
    para a máquina errada não quebra nada — devolve um retrato tranquilizador
    do lugar errado, que é pior do que não ter retrato. Se um dia o host ou a
    chave mudarem no perfil do `deploy.sh`, este teste cobra o outro arquivo na
    mesma mudança.

    A alternativa — extrair o perfil para um arquivo que os dois carregassem —
    quebraria os testes que leem o bloco DENTRO do `deploy.sh`, e o valor deles
    (garantir que os dois alvos declarem as mesmas variáveis) é maior que o
    desta duplicação de duas linhas.
    """
    ramo_vps = _ramos()["vps"]
    fonte = io.open(PRODUCAO, encoding="utf-8").read()

    for variavel in ("VPS_HOST", "VPS_CHAVE"):
        no_deploy = re.search(r'\$\{%s:-([^}]+)\}' % variavel, ramo_vps)
        no_retrato = re.search(r'\$\{%s:-([^}]+)\}' % variavel, fonte)
        assert no_deploy, "o perfil vps do deploy.sh não declara %s" % variavel
        assert no_retrato, "o producao.sh não declara %s" % variavel
        assert no_deploy.group(1) == no_retrato.group(1), (
            "%s difere entre deploy.sh (%r) e producao.sh (%r)"
            % (variavel, no_deploy.group(1), no_retrato.group(1))
        )


def test_o_retrato_de_producao_nao_altera_nada():
    """É o que torna seguro rodá-lo como primeira coisa de qualquer sessão.

    Um retrato que reinicia container, instala arquivo ou grava no banco deixa
    de ser diagnóstico e vira intervenção — e a primeira coisa que se faz numa
    sessão não pode ser uma intervenção.
    """
    codigo = "\n".join(
        l for l in io.open(PRODUCAO, encoding="utf-8").read().split("\n")
        if not l.lstrip().startswith("#")
    )
    for proibido in ("docker restart", "docker stop", "docker start",
                     "docker compose", "scp ", "rm ", "> /"):
        assert proibido not in codigo, (
            "o producao.sh tem %r: ele é somente leitura" % proibido)


# ---------------------------------------------------------------------------
# O ZimaOS é rollback: instalá-lo com a produção viva é chamado duplicado
# ---------------------------------------------------------------------------
def test_o_rollback_pergunta_se_a_vps_ainda_esta_servindo():
    """Subir os containers do ZimaOS com o executor da VPS no ar = dois executores.

    Dois `historico.db` que não se enxergam fazem `reivindicar_agendamento()` e
    `adquirir_lock_automacao()` valerem zero — as duas protegem dentro de UM
    host. O resultado é chamado duplicado numa fila que equipe de campo
    atende, e isso não tem desfazer.

    Até 15/10/2026 o que impedia era ACIDENTE: o passo 1 abortava porque a API
    do ZimaOS está parada. Pior, a mensagem daquele abort mandava subir os
    containers — apontava para o gatilho.
    """
    assert re.search(r'if \[ "\$ALVO" = "zimaos" \] && \[ "\$IGNORAR_VPS_VIVA" = "0" \]', FONTE), (
        "não há guarda condicionado ao alvo zimaos")
    guarda = FONTE[FONTE.index('if [ "$ALVO" = "zimaos" ]'):]
    guarda = guarda[:guarda.index("\n[ -f ")]
    assert "$PAINEL_VPS/api/saude" in guarda, (
        "o guarda não pergunta ao outro host se ele ainda está servindo")
    assert "ha_segundos" in guarda, (
        "o guarda não olha o SINAL do executor: container de pé não prova que "
        "o processo está vivo")


def _guarda():
    g = FONTE[FONTE.index('if [ "$ALVO" = "zimaos" ]'):]
    return g[:g.index("\n[ -f ")]


def test_o_guarda_compara_o_sinal_com_o_LIMITE_e_nao_a_presenca():
    """Presença do campo não é sinal de vida — e testar presença bloqueou o
    failover que este caminho existe para atender.

    Com o `otrs_executor` da VPS morto e o front de pé, o `/api/saude` responde
    503 e `ha_segundos` vem ALTO. A versão anterior recusava o rollback ali,
    com a frase autocontraditória "a VPS ainda está servindo: sinal há 5400s",
    e sobrava só o `--mesmo-com-a-vps-viva` — cuja mensagem manda parar um
    executor já parado. Achado por revisão, não pela mutação: o teste e o
    código concordavam na premissa errada.
    """
    guarda = _guarda()
    assert re.search(r'\[ "\$SINAL" -gt "\$LIMITE" \]', guarda), (
        "o guarda não compara o sinal com o limite; voltou a testar presença")
    assert "limite_segundos" in guarda, (
        "o limiar tem de vir da própria resposta, não ser repetido aqui")


def test_o_guarda_tem_os_tres_desfechos():
    """Sem resposta, executor mudo e executor vivo são três coisas diferentes.

    Colapsar os dois primeiros foi o defeito. E cada um precisa DIZER o que
    decidiu: silêncio no meio de um incidente parece guarda que não rodou.
    """
    guarda = _guarda()
    assert 'if [ -z "$SINAL" ]' in guarda, "falta o ramo da VPS sem resposta"
    assert "não respondeu" in guarda, "o ramo sem resposta não se anuncia"
    assert "MUDO" in guarda, "o ramo do executor mudo não se anuncia"
    assert "AINDA ESTÁ SERVINDO" in guarda, "falta a recusa"


def test_a_extracao_tolera_espaco_no_json():
    """Na direção oposta, o guarda falhava ABERTO.

    `grep -o '"ha_segundos":[0-9]*'` não casa com `"ha_segundos": 11`, e aí
    SINAL vinha vazio e o guarda liberava calado com a VPS viva. Extrair JSON
    com grep é frágil nos dois sentidos; o padrão tolerante mais o `tr -dc`
    fecham os dois.
    """
    guarda = _guarda()
    assert "[[:space:]]*" in guarda, (
        "o padrão não tolera espaço depois dos dois-pontos")
    assert "tr -dc '0-9'" in guarda, (
        "sem o tr, o valor extraído ainda carrega o nome do campo")
    assert "cut -d: -f2" not in guarda, (
        "voltou a fatiar JSON com cut, que quebra com espaço")


def test_a_recusa_ensina_a_sequencia_certa():
    """Mensagem de recusa sem o caminho de saída vira obstáculo, não proteção.

    Quem bate nela está no meio de um incidente. Ela tem de dizer o que fazer:
    parar o executor da VPS primeiro, subir aqui SEM o executor, e qual é a
    flag para quando isso já foi feito.
    """
    guarda = FONTE[FONTE.index('if [ "$ALVO" = "zimaos" ]'):]
    guarda = guarda[:guarda.index("\n[ -f ")]
    assert "docker stop otrs_executor" in guarda, "não diz como parar o da VPS"
    assert "up -d web api" in guarda, (
        "não diz para subir SEM o executor — e `up -d` sozinho o subiria")
    assert "--mesmo-com-a-vps-viva" in guarda, "não oferece o override"


def test_o_passo_1_nao_manda_mais_subir_o_executor():
    """A mensagem do abort do passo 1 apontava para o gatilho.

    Ela dizia "se o alvo está parado, suba antes: ... up -d", e `up -d` sem
    serviço nomeado sobe TUDO, inclusive o executor. Num rollback com a VPS
    viva, seguir essa instrução é exatamente o chamado duplicado.
    """
    trecho = FONTE[FONTE.index('[ -n "$VERSAO_ANTES" ]'):]
    trecho = trecho[:trecho.index("\n[ \"$HISTORICO_ANTES\"")]
    assert "up -d web api" in trecho, (
        "o passo 1 ainda manda subir tudo; tem de nomear web e api")
    assert not re.search(r'up -d"\s*$', trecho, re.M), (
        "sobrou um `up -d` sem serviço nomeado na mensagem do passo 1")


def test_o_endereco_da_vps_nao_e_duplicado():
    """Uma cópia do endereço para o perfil e outra para o guarda divergiriam.

    E a do guarda divergindo é a pior: ele passaria a perguntar a um lugar que
    não responde e liberaria SEMPRE — um guarda que parece existir e não
    protege nada.
    """
    assert re.search(r'^PAINEL_VPS="https://', FONTE, re.M), (
        "PAINEL_VPS não é constante fora do case")
    assert FONTE.count("https://bototrs.mapfiber.com.br") == 1, (
        "o endereço da VPS aparece mais de uma vez; ele tem de sair de "
        "PAINEL_VPS nos dois usos")



def _passo_6():
    return FONTE.split('azul "6. Restart"', 1)[1].split('azul "7.', 1)[0]


def test_o_executor_ocioso_e_reconferido_no_passo_6():
    """A `FILA` do passo 2 tinha minutos de idade quando o passo 6 decidia
    reiniciar o executor — e fila vazia não cobre a consulta de status, que
    segura a trava sem estar na fila."""
    passo = _passo_6()
    antes_da_decisao = passo.split("IMAGEM_ALVO=", 1)[0]

    assert 'FILA="$(remoto "curl -s \\"$URL_API/execucoes\\""' in antes_da_decisao
    assert ".automacao_em_andamento.json" in antes_da_decisao
    assert '"$FILA" = "[]"' not in passo.split("IMAGEM_ALVO=", 1)[1], (
        "o passo 6 voltou a decidir só pela fila")


def test_a_trava_e_a_mesma_que_o_nucleo_grava():
    """O nome está escrito à mão no shell; se o núcleo o trocar, o deploy
    passaria a ver trava livre para sempre."""
    import core.seguranca as seg
    assert Path(seg.AUTOMACAO_LOCK_FILE).name in _passo_6()


def test_o_template_do_kuma_vai_junto():
    assert "scripts/*.txt" in FONTE


def test_o_ci_varre_os_scripts_com_pyflakes():
    ci = (DEPLOY.parent.parent / ".github" / "workflows" / "testes.yml").read_text(encoding="utf-8")
    linha = next(l for l in ci.splitlines() if "-m pyflakes" in l)
    assert "scripts/*.py" in linha


def test_o_lembrete_final_nomeia_todas_as_abas_do_front():
    """O runbook dizia "5 abas" quando o front tinha 6, e a esquecida era
    justamente a Notificações e Mutirões. O número envelhece a cada aba nova;
    nomear e amarrar ao `App.jsx` faz o teste cobrar a lista."""
    app = (DEPLOY.parent.parent / "web" / "src" / "App.jsx").read_text(encoding="utf-8")
    rotulos = re.findall(r"rotulo: '([^']+)'", app)
    assert len(rotulos) >= 6, "não achei as abas no App.jsx — a extração quebrou"
    lembrete = next(l for l in FONTE.splitlines() if "e confira" in l and "renderiza" in l)

    faltando = [r for r in rotulos if r not in lembrete]
    assert faltando == [], f"o lembrete do deploy não cita: {faltando}"


def _passos_do_job(ci, job):
    """{nome do passo: texto do passo} de um job do workflow, sem PyYAML."""
    corpo = ci.split(f"\n  {job}:\n", 1)[1]
    corpo = re.split(r"\n  [a-z][a-z0-9-]*:\n", corpo, maxsplit=1)[0]
    passos = re.split(r"\n      (?:- name: |- uses: )", "\n" + corpo)
    return {p.split("\n", 1)[0].strip(): p for p in passos if p.strip()}


def test_o_ci_audita_as_dependencias():
    """O CI não auditava nada. As de PRODUÇÃO do front estão em zero, então ali
    o passo é ESTRITO (vermelho significa algo); desenvolvimento e `pip-audit`
    são aviso, para uma CVE preexistente não apagar o sinal que importa."""
    ci = (DEPLOY.parent.parent / ".github" / "workflows" / "testes.yml").read_text(encoding="utf-8")
    passos = _passos_do_job(ci, "auditoria-de-dependencias")

    prod = next(t for n, t in passos.items() if "produção (npm audit)" in n)
    assert "npm audit --omit=dev" in prod
    assert "continue-on-error" not in prod, "produção em zero: tem de ser estrito"
    dev = next(t for n, t in passos.items() if "desenvolvimento (npm audit)" in n)
    assert "continue-on-error: true" in dev
    pip = next(t for n, t in passos.items() if "pip-audit" in n)
    assert "continue-on-error: true" in pip
    for req in ("requirements-core.txt", "requirements-api.txt", "requirements-web.txt"):
        assert req in pip, f"o pip-audit não cobre {req}"


def test_o_ci_roda_toda_semana_sem_precisar_de_push():
    """Uma CVE nova num pacote que não mudou só seria percebida num push."""
    ci = (DEPLOY.parent.parent / ".github" / "workflows" / "testes.yml").read_text(encoding="utf-8")

    assert re.search(r"^  schedule:\n    - cron: \"[^\"]+\"", ci, re.M)
