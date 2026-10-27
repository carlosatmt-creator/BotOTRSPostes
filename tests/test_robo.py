"""`core/robo.py` sem navegador nenhum: configuração do WebDriver, coerência
dos mapas de fila e as funções PURAS do módulo (`_config_int`, `retry`,
`_texto_para_html`, `escolher_artigo_para_dividir`).

Não é teste de fluxo do OTRS — não precisa do aviso de "criar chamado real"
do CLAUDE.md, porque nada aqui interage com o Znuny. É configuração pura do
Selenium, inteiramente dublável, e lógica que roda em milissegundos.
"""
import json
import os
import shutil
import subprocess
import tempfile

import pytest
from selenium.webdriver.support.ui import WebDriverWait

import core.robo as robo_mod


class DriverFalso:
    """Registra o que `_criar_driver` chamou, sem abrir Chrome nenhum."""

    def __init__(self):
        self.chamadas = []

    def set_page_load_timeout(self, segundos):
        self.chamadas.append(("page_load", segundos))

    def set_script_timeout(self, segundos):
        self.chamadas.append(("script", segundos))


def _driver_dublado(monkeypatch):
    driver = DriverFalso()
    monkeypatch.setattr(robo_mod, "obter_caminho_chromedriver", lambda: "/fake/chromedriver")
    monkeypatch.setattr(robo_mod, "Service", lambda *_a, **_k: object())
    monkeypatch.setattr(robo_mod.webdriver, "Chrome", lambda *_a, **_k: driver)
    return driver


def test_criar_driver_aplica_teto_de_protocolo_por_padrao(core, monkeypatch):
    """Sem `.env` configurado, os padrões (60s/30s) valem.

    É o que fecha a brecha de `driver.get()` travado por rede oscilando: sem
    este teto, a chamada não tem prazo — nem o `WebDriverWait` ao redor roda,
    porque o comando síncrono nunca retorna.
    """
    driver = _driver_dublado(monkeypatch)
    robo = robo_mod.OTRSRobot(core.ConfigManager())

    resultado = robo._criar_driver(headless=True)

    assert resultado is driver
    assert ("page_load", 60) in driver.chamadas
    assert ("script", 30) in driver.chamadas


def test_criar_driver_respeita_timeout_configurado(core, monkeypatch, tmp_path):
    """O painel Configurações edita isto como edita os outros TIMEOUT_*."""
    driver = _driver_dublado(monkeypatch)
    config = core.ConfigManager()
    config.set("TIMEOUT_PAGE_LOAD", "120")
    config.set("TIMEOUT_SCRIPT", "45")

    robo_mod.OTRSRobot(config)._criar_driver(headless=True)

    assert ("page_load", 120) in driver.chamadas
    assert ("script", 45) in driver.chamadas


def test_timeouts_de_protocolo_sao_editaveis_pelo_painel(core, monkeypatch):
    """A lista fechada é a ÚNICA porta do painel para estes dois timeouts.

    Não é redundante com os dois testes acima, ainda que pareça: eles chegam ao
    valor por `config.set()`, que escreve direto e **não passa pela lista**.
    Tirar as duas chaves de `CHAVES_EDITAVEIS_PAINEL` deixaria os dois VERDES e
    o painel sem conseguir editar o teto de protocolo — `PUT /config` responde
    422 "não é uma configuração editável pelo painel", e a brecha de
    `driver.get()` sem prazo volta a ser inajustável em produção sem editar o
    `.env` na mão dentro do container.

    Mas afirmar que a chave existe no dicionário, e com o valor "inteiro",
    provava pouco: era a lista falando sobre si mesma. Aqui o valor entra pela
    porta do painel (`validar_config_painel`, que é quem transforma "inteiro"
    em regra: recusa vazio, texto e zero) e o teste segue até o driver, que é
    onde o número finalmente vale alguma coisa.
    """
    driver = _driver_dublado(monkeypatch)
    pedido = {"TIMEOUT_PAGE_LOAD": "90", "TIMEOUT_SCRIPT": "25"}

    assert core.validar_config_painel(pedido) == [], (
        "o painel deixou de aceitar os timeouts de protocolo — provavelmente "
        "saíram de CHAVES_EDITAVEIS_PAINEL"
    )
    # E "inteiro" tem que ser mesmo "inteiro": um teto de protocolo em branco,
    # zero ou "30s" só apareceria como robô travado no meio de uma execução.
    for ruim in ({"TIMEOUT_PAGE_LOAD": "0"}, {"TIMEOUT_PAGE_LOAD": "30s"},
                 {"TIMEOUT_SCRIPT": ""}, {"TIMEOUT_SCRIPT": "-5"}):
        assert core.validar_config_painel(ruim), f"o painel aceitou {ruim}"

    config = core.ConfigManager()
    for chave, valor in pedido.items():
        config.set(chave, valor)
    robo_mod.OTRSRobot(config)._criar_driver(headless=True)

    assert ("page_load", 90) in driver.chamadas
    assert ("script", 25) in driver.chamadas


# --------------------------------------------------------------------------
# Coerência entre cidades.json e os mapas de fila — teste de DADOS
# --------------------------------------------------------------------------
# Roda em milissegundos, sem navegador, e pega no CI o erro de configuração que
# hoje só apareceria no OTRS, com o chamado pai já aberto.
#
# A regional "São Paulo" é uma divergência CONHECIDA e ainda não resolvida: são
# 4 cidades (Barueri, Cotia, Maravilhas, São Paulo — empresa Sempre) sem fila
# ROT mapeada. Resolver exige decisão humana: ou mapear a fila que atende essas
# cidades, ou removê-las do cidades.json se foram cadastradas por engano (três
# delas ficam fora de Minas, onde o sistema opera).
#
# Por isso o teste NÃO exige zero divergências — exige que a divergência seja
# EXATAMENTE a conhecida. Assim ele não fica vermelho para sempre (alarme a que
# as pessoas se acostumam deixa de ser alarme), mas falha na hora se aparecer
# uma regional nova sem fila, e falha também quando "São Paulo" for resolvida,
# lembrando de tirá-la desta lista.
DIVERGENCIAS_CONHECIDAS = {"São Paulo"}


def _regionais_usadas():
    from core.cidades import carregar_cidades_por_empresa
    usadas = set()
    for mapa in carregar_cidades_por_empresa().values():
        usadas.update((r or "").strip() for r in mapa.values() if (r or "").strip())
    return usadas


def test_toda_regional_cadastrada_tem_fila_rot():
    """Regional sem fila ROT faz o chamado do filho ir para a equipe errada."""
    sem_fila = _regionais_usadas() - set(robo_mod.FILA_ROT_POR_REGIONAL)

    assert sem_fila == DIVERGENCIAS_CONHECIDAS, (
        f"divergência mudou: sem fila ROT = {sorted(sem_fila)}, "
        f"conhecidas = {sorted(DIVERGENCIAS_CONHECIDAS)}. "
        "Se resolveu 'São Paulo', tire da lista. Se apareceu regional nova, "
        "mapeie em FILA_ROT_POR_REGIONAL antes que um chamado caia nela."
    )


def test_a_fila_do_filho_e_conferida_ANTES_de_criar_o_pai():
    """A ordem é o que separa 'falhou sem custo' de 'pai órfão no OTRS'.

    As duas checagens de fila são consulta a dicionário sobre dados que já estão
    em mãos — nenhuma precisa do navegador. Mas a da regional ficava DEPOIS do
    `#submitRichText` que cria o pai, então uma regional sem fila abria um
    chamado de verdade e só então abortava, deixando pai sem filho e sem
    ninguém para fechá-lo além de um humano.

    Teste de ORDEM NO FONTE de propósito: provar isso pelo comportamento exigiria
    dirigir o `executar()` inteiro com um driver falso, e o que precisa ser
    protegido aqui é justamente a posição da checagem.
    """
    import inspect
    linhas = inspect.getsource(robo_mod.OTRSRobot.executar).splitlines()

    def primeira(trecho):
        # Ignora COMENTÁRIO: a primeira versão deste teste casou com o próprio
        # comentário que explica a correção (ele cita "#submitRichText" no
        # texto) e acusou regressão onde não havia. Só linha de código conta.
        return next(i for i, l in enumerate(linhas)
                    if trecho in l and not l.strip().startswith("#"))

    confere_fila_rot = primeira("FILA_ROT_POR_REGIONAL.get(")
    cria_o_pai = primeira("#submitRichText")

    assert confere_fila_rot < cria_o_pai, (
        "a fila ROT voltou a ser conferida depois do submit que cria o chamado "
        "pai — regional sem fila passaria a deixar pai órfão no OTRS de novo"
    )


# ==========================================================================
# As funções PURAS do módulo — sem navegador, sem disco, em milissegundos
# ==========================================================================
# Nada daqui para baixo instancia o `OTRSRobot` de verdade nem usa a fixture
# `core`: são funções que só olham para os argumentos que recebem. O que elas
# guardam, porém, é a diferença entre "o robô falhou" e "o robô abriu o chamado
# errado calado" — o segundo desfecho é o que estes testes existem para impedir.


class RoboFalso:
    """Só o que `_config_int`/`retry` olham na instância: `self.config.get`.

    Um `dict` já satisfaz o `.get(chave, padrao)` do `ConfigManager`, então não
    é preciso `.env`, disco nem a fixture `core` para exercitar isto.
    """

    def __init__(self, **config):
        self.config = config


class RoboSemConfig:
    """A instância existe, mas não tem `config` — `getattr` devolve None."""


class ConfigSemGet:
    """Objeto qualquer no lugar do ConfigManager: não tem `.get`."""


# --------------------------------------------------------------------------
# _config_int — inteiro da config tolerando ausência e valor inválido
# --------------------------------------------------------------------------

def test_config_int_converte_o_valor_da_config():
    """O caminho feliz: string do `.env` vira int, com espaços em volta ou não."""
    robo = RoboFalso(NUMERO_TENTATIVAS="  5  ")

    assert robo_mod._config_int(robo, "NUMERO_TENTATIVAS", 3) == 5


@pytest.mark.parametrize("bruto", ["", "   ", "30s", "abc", None, "3.5", "1,5"])
def test_config_int_cai_no_padrao_quando_o_valor_nao_e_inteiro(bruto):
    """`NUMERO_TENTATIVAS=` (vazio) ou `TIMEOUT_...=30s` derrubava a conversão
    DENTRO do decorator — erro que não se parece nada com a causa e que só
    aparecia na hora de abrir chamado. Aqui vira o padrão, com aviso no log.
    """
    robo = RoboFalso(NUMERO_TENTATIVAS=bruto)

    assert robo_mod._config_int(robo, "NUMERO_TENTATIVAS", 3) == 3


def test_config_int_usa_o_padrao_quando_a_chave_nao_existe():
    assert robo_mod._config_int(RoboFalso(), "NUMERO_TENTATIVAS", 7) == 7


def test_config_int_sobrevive_a_instancia_sem_config_utilizavel():
    """O `retry` decora funções que podem ser chamadas sem `self` (args vazio):
    `instancia` chega None e nem por isso o decorator pode explodir. O mesmo
    vale para uma instância sem `.config` e para um `config` sem `.get`.
    """
    sem_get = RoboSemConfig()
    sem_get.config = ConfigSemGet()

    for instancia in (None, RoboSemConfig(), sem_get):
        assert robo_mod._config_int(instancia, "DELAY_ENTRE_TENTATIVAS", 2) == 2


def test_config_int_aceita_inteiro_negativo():
    """Converter é uma coisa; o PISO é do `retry`, e é lá que ele é testado."""
    assert robo_mod._config_int(RoboFalso(NUMERO_TENTATIVAS="-3"),
                                "NUMERO_TENTATIVAS", 3) == -3


# --------------------------------------------------------------------------
# retry — o piso de uma tentativa e as exceções que valem repetir
# --------------------------------------------------------------------------

@pytest.mark.parametrize("tentativas", ["0", "-3", 0])
def test_retry_com_numero_tentativas_zero_ainda_roda_a_funcao(tentativas, esperas):
    """O BUG que o piso `max(1, attempts)` fecha.

    Com `NUMERO_TENTATIVAS=0` no `.env` o `range(1, 1)` era vazio: a função
    decorada NÃO RODAVA e o wrapper devolvia None SEM ERRO. Em `selecionar_item`
    isso é o campo do OTRS ficando no valor padrão e o chamado nascendo na FILA
    ERRADA, calado — o desfecho mais caro que este módulo tem.
    """
    robo = RoboFalso(NUMERO_TENTATIVAS=tentativas)
    chamadas = []

    @robo_mod.retry()
    def selecionar_fila(self):
        chamadas.append("rodou")
        return "DSO::PROJETOS OnNET::CEMIG OnNET"

    assert selecionar_fila(robo) == "DSO::PROJETOS OnNET::CEMIG OnNET"
    assert chamadas == ["rodou"], "a função decorada não chegou a rodar"


@pytest.mark.parametrize("excecao", [robo_mod.TimeoutException,
                                     robo_mod.StaleElementReferenceException,
                                     robo_mod.NoSuchElementException])
def test_retry_repete_nas_excecoes_do_selenium_e_relevanta_na_ultima(excecao, esperas):
    """As três são transitórias: a página ainda está montando, o elemento foi
    trocado por baixo. Repetir resolve — e a última tem que ESTOURAR, não
    devolver None.
    """
    robo = RoboFalso(NUMERO_TENTATIVAS="3", DELAY_ENTRE_TENTATIVAS="0")
    chamadas = []

    @robo_mod.retry()
    def sempre_falha(self):
        chamadas.append(len(chamadas) + 1)
        raise excecao("elemento sumiu")

    with pytest.raises(excecao):
        sempre_falha(robo)
    assert chamadas == [1, 2, 3]


def test_retry_devolve_o_resultado_assim_que_uma_tentativa_da_certo(esperas):
    robo = RoboFalso(NUMERO_TENTATIVAS="3", DELAY_ENTRE_TENTATIVAS="0")
    chamadas = []

    @robo_mod.retry()
    def falha_uma_vez(self):
        chamadas.append(len(chamadas) + 1)
        if len(chamadas) == 1:
            raise robo_mod.StaleElementReferenceException("trocou embaixo")
        return "ok"

    assert falha_uma_vez(robo) == "ok"
    assert chamadas == [1, 2], "repetiu depois de já ter dado certo"


def test_retry_nao_repete_excecao_de_outro_tipo(esperas):
    """`ItemNaoEncontrado` fica de fora de propósito: se a opção não está no
    dropdown, tentar de novo não muda nada — só atrasa o erro que o operador
    precisa ver.
    """
    robo = RoboFalso(NUMERO_TENTATIVAS="3", DELAY_ENTRE_TENTATIVAS="0")
    chamadas = []

    @robo_mod.retry()
    def item_inexistente(self):
        chamadas.append(len(chamadas) + 1)
        raise robo_mod.ItemNaoEncontrado("fila 'Fantasma' não existe")

    with pytest.raises(robo_mod.ItemNaoEncontrado):
        item_inexistente(robo)
    assert chamadas == [1], "repetiu uma exceção que não é transitória"


def test_retry_respeita_max_attempts_explicito_ignorando_a_config(esperas):
    """Quem passa o número no decorator manda — a config não sobrepõe."""
    robo = RoboFalso(NUMERO_TENTATIVAS="3", DELAY_ENTRE_TENTATIVAS="0")
    chamadas = []

    @robo_mod.retry(max_attempts=5, delay=0)
    def sempre_falha(self):
        chamadas.append(len(chamadas) + 1)
        raise robo_mod.TimeoutException("nada carregou")

    with pytest.raises(robo_mod.TimeoutException):
        sempre_falha(robo)
    assert chamadas == [1, 2, 3, 4, 5]


def test_retry_espera_o_delay_configurado_entre_as_tentativas(esperas):
    robo = RoboFalso(NUMERO_TENTATIVAS="3", DELAY_ENTRE_TENTATIVAS="7")

    @robo_mod.retry()
    def sempre_falha(self):
        raise robo_mod.TimeoutException("nada carregou")

    with pytest.raises(robo_mod.TimeoutException):
        sempre_falha(robo)
    assert esperas == [7, 7], "espera só entre tentativas, nunca depois da última"


def test_retry_nao_dorme_tempo_negativo(esperas):
    """`DELAY_ENTRE_TENTATIVAS=-5` no `.env` faria `time.sleep(-5)` levantar
    ValueError DENTRO do tratamento de erro — a falha transitória viraria uma
    falha de tipo completamente diferente.
    """
    robo = RoboFalso(NUMERO_TENTATIVAS="2", DELAY_ENTRE_TENTATIVAS="-5")

    @robo_mod.retry()
    def sempre_falha(self):
        raise robo_mod.NoSuchElementException("sumiu")

    with pytest.raises(robo_mod.NoSuchElementException):
        sempre_falha(robo)
    assert esperas == [0]


def test_retry_preserva_a_identidade_da_funcao_decorada():
    """O log de erro do `retry` imprime `func.__name__`; sem o `@wraps` toda
    falha do robô sairia como "wrapper falhou após N tentativas".
    """
    @robo_mod.retry()
    def selecionar_item(self):
        return None

    assert selecionar_item.__name__ == "selecionar_item"


# --------------------------------------------------------------------------
# _texto_para_html — o que entra no CKEditor
# --------------------------------------------------------------------------

def test_texto_para_html_escapa_o_texto_livre_do_operador():
    """O escape é OBRIGATÓRIO: o texto livre do operador entra aqui e vai para
    dentro de um editor HTML.
    """
    html = robo_mod._texto_para_html("<script>alert(1)</script> A & B")

    assert "<script>" not in html
    assert html == "&lt;script&gt;alert(1)&lt;/script&gt; A &amp; B"


def test_texto_para_html_preserva_as_quebras_de_linha():
    """Sem o `<br/>` o cabeçalho do chamado (cidade, regional, localização,
    data) vira um parágrafo ilegível no chamado que a equipe de campo lê.
    """
    html = robo_mod._texto_para_html("Cidade: Patos de Minas\nRegional: Alto Paranaíba\n")

    assert html == "Cidade: Patos de Minas<br/>Regional: Alto Paranaíba<br/>"
    assert "\n" not in html


def test_texto_para_html_escapa_antes_de_quebrar():
    """A ordem importa: escapar DEPOIS transformaria os `<br/>` em `&lt;br/&gt;`."""
    assert robo_mod._texto_para_html("a<b\nc") == "a&lt;b<br/>c"


@pytest.mark.parametrize("vazio", ["", None])
def test_texto_para_html_aceita_texto_vazio(vazio):
    """Observação do operador em branco é normal — não pode virar "None"."""
    assert robo_mod._texto_para_html(vazio) == ""


# --------------------------------------------------------------------------
# escolher_artigo_para_dividir — de qual artigo sai o chamado filho
# --------------------------------------------------------------------------
# Errar aqui não dá erro nenhum: dá um chamado FILHO sem a foto da localização,
# que é exatamente o que a equipe de campo precisa ver. Cada teste abaixo prende
# um degrau da cascata (anexo -> fora as notificações -> menor número) ou um
# empate entre dois degraus.

_AUTO = object()


def _artigo(numero, assunto="Fwd: Poste avariado", anexos=0, article_id=_AUTO):
    """Uma linha de `#ArticleTableBody` como o `_JS_LISTAR_ARTIGOS` a devolve.

    `article_id=None` é o caso real de linha ambígua (mais de um ArticleID no
    HTML), que o JS marca como nulo de propósito — por isso o padrão é o
    sentinela `_AUTO`, e não None.
    """
    return {"numero": numero, "assunto": assunto, "anexos": anexos,
            "article_id": str(1000 + numero) if article_id is _AUTO else article_id,
            "ativo": False}


NOTIFICACAO = "Ticket criado: [Ticket#2026010112345678] Poste avariado"


@pytest.mark.parametrize("artigos", [[], None])
def test_escolher_artigo_sem_artigos_devolve_none_com_motivo(artigos):
    escolhido, motivo = robo_mod.escolher_artigo_para_dividir(artigos)

    assert escolhido is None
    assert "ArticleID" in motivo


def test_escolher_artigo_ignora_quem_nao_tem_article_id():
    """Sem ArticleID não dá para montar o link "Dividir" — o artigo não é
    candidato, mesmo tendo anexo.
    """
    escolhido, _ = robo_mod.escolher_artigo_para_dividir([
        _artigo(1, anexos=2, article_id=None),
        _artigo(2, anexos=0),
    ])

    assert escolhido["numero"] == 2


def test_escolher_artigo_sem_nenhum_article_id_devolve_none():
    escolhido, motivo = robo_mod.escolher_artigo_para_dividir([
        _artigo(1, anexos=2, article_id=""),
        _artigo(2, article_id=None),
    ])

    assert escolhido is None
    assert "ArticleID" in motivo


def test_escolher_artigo_unico_artigo_e_o_escolhido():
    """Caso das filas OnNet: existe um artigo só, e é ele — mesmo sem anexo."""
    escolhido, motivo = robo_mod.escolher_artigo_para_dividir([_artigo(1)])

    assert escolhido["numero"] == 1
    assert "nenhum artigo tem anexo" in motivo


def test_escolher_artigo_1o_degrau_o_anexo_vence_o_numero_menor():
    """Nada distingue os dois além do anexo: se o critério do anexo sumir, a
    escolha cai no mais antigo — que aqui é o artigo sem a foto.
    """
    escolhido, motivo = robo_mod.escolher_artigo_para_dividir([
        _artigo(1, anexos=0),
        _artigo(2, anexos=1),
    ])

    assert escolhido["numero"] == 2
    assert motivo == "tem anexo"


def test_escolher_artigo_2o_degrau_desempata_descartando_a_notificacao():
    """Empate no anexo (o OTRS anexa a mesma imagem na notificação): aí a
    notificação automática sai, mesmo sendo a de MENOR número.
    """
    escolhido, motivo = robo_mod.escolher_artigo_para_dividir([
        _artigo(1, assunto=NOTIFICACAO, anexos=1),
        _artigo(3, assunto="Fwd: Poste avariado - foto anexa", anexos=1),
    ])

    assert escolhido["numero"] == 3
    assert "tem anexo" in motivo
    assert "notifica" in motivo


def test_escolher_artigo_sem_anexo_nenhum_ainda_escolhe_pelos_demais_criterios():
    """Chamado aberto sem imagem: o formulário permite. Aqui NÃO se aborta —
    deixar de criar o filho de um chamado legítimo seria pior.
    """
    escolhido, motivo = robo_mod.escolher_artigo_para_dividir([
        _artigo(1, assunto=NOTIFICACAO),
        _artigo(2, assunto="Fwd: Poste avariado"),
    ])

    assert escolhido["numero"] == 2
    assert "nenhum artigo tem anexo" in motivo
    assert "notifica" in motivo


def test_escolher_artigo_3o_degrau_desempata_pelo_mais_antigo():
    """Dois e-mails de verdade, os dois com anexo: fica o de menor número."""
    escolhido, motivo = robo_mod.escolher_artigo_para_dividir([
        _artigo(4, anexos=1),
        _artigo(2, anexos=3),
        _artigo(9, anexos=1),
    ])

    assert escolhido["numero"] == 2
    assert "mais antigo" in motivo


def test_escolher_artigo_so_notificacoes_nao_descarta_todo_mundo():
    """Se TODOS forem notificação automática, o filtro do 2º degrau esvaziaria a
    lista e o `min()` estouraria. O guarda existe para isto: sobra o mais antigo.
    """
    escolhido, motivo = robo_mod.escolher_artigo_para_dividir([
        _artigo(2, assunto=NOTIFICACAO),
        _artigo(1, assunto=NOTIFICACAO),
    ])

    assert escolhido["numero"] == 1
    assert "mais antigo" in motivo


def test_escolher_artigo_reconhece_a_notificacao_em_maiuscula_e_com_espaco():
    """O assunto vem do `innerText` da tabela do OTRS: caixa e espaço em volta
    não são estáveis, e o prefixo tem que ser reconhecido mesmo assim.
    """
    escolhido, _ = robo_mod.escolher_artigo_para_dividir([
        _artigo(1, assunto="   TICKET CRIADO: [Ticket#123] Poste", anexos=1),
        _artigo(2, anexos=1),
    ])

    assert escolhido["numero"] == 2


def test_escolher_artigo_o_ativo_na_tela_nao_influencia():
    """O link "Dividir" pertence ao artigo ABERTO, e o aberto é a última
    notificação. Foi assim que o filho nasceu sem foto — a escolha não pode
    olhar para `ativo`.
    """
    artigos = [
        _artigo(1, assunto="Fwd: Poste avariado - foto anexa", anexos=1),
        _artigo(3, assunto=NOTIFICACAO),
    ]
    artigos[1]["ativo"] = True

    escolhido, _ = robo_mod.escolher_artigo_para_dividir(artigos)

    assert escolhido["numero"] == 1


# ==========================================================================
# O que precisa de um DRIVER FALSO
# ==========================================================================
# Daqui para baixo o alvo são os métodos do `OTRSRobot` que só rodam com um
# `self.driver` na mão. Nenhum deles abre navegador aqui: o driver é um objeto
# de teste que responde `find_element`/`execute_script`/`quit` do jeito que o
# método espera. O que estes testes prendem é o mesmo de sempre — o robô
# falhando CALADO: escolher o item errado do dropdown, deixar o chromedriver
# zumbi, ou abortar a varredura de status inteira por causa de um chamado ruim.


# --------------------------------------------------------------------------
# O JS de seleção, executado de VERDADE
# --------------------------------------------------------------------------
# `_JS_SELECIONAR_OPTION` é o coração do módulo: é ele que decide QUAL <option>
# do OTRS será escolhida, e a regra 3 ("texto contido") é a única que pode casar
# com mais de uma — nesse caso fica com `parciais[0]`, isto é, com a POSIÇÃO no
# dropdown, exatamente o critério que este módulo existe para não usar.
#
# Dublar o retorno de `execute_script` provaria só a decisão do Python e deixaria
# as três regras de casamento sem teste nenhum — mexer nelas continuaria de graça.
# Por isso os testes abaixo EXECUTAM o JS real, o mesmo objeto string que o robô
# manda para o Selenium (casado por identidade no dublê), num Node com um <select>
# de mentira no lugar do DOM. Não é porte nem paráfrase: é o fonte de produção
# rodando. Sem `node` no PATH eles pulam (visível como `s` no pytest) e a decisão
# do Python segue coberta pelos testes de retorno dublado mais abaixo.
NODE = shutil.which("node")

precisa_de_node = pytest.mark.skipif(
    NODE is None,
    reason="sem `node` no PATH não dá para executar o _JS_SELECIONAR_OPTION real",
)

# DOM mínimo: só o que o JS de produção toca. `document.querySelector` devolve o
# <select> de mentira (ou null, para provar o ramo 'campo nao encontrado'), e os
# disparos de `change` ficam registrados para o teste conferir qual caminho foi
# usado — jQuery quando existe (é o que as cascatas Fila->Serviço->SLA escutam),
# evento nativo quando não.
_HARNESS_JS = r"""
const fs = require('fs');
const p = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const eventos = [];
const sel = {
  options: p.opcoes.map(o => ({text: o.text, value: o.value})),
  value: '<nada selecionado>',
  dispatchEvent(e) { eventos.push('nativo:' + e.type); return true; }
};
globalThis.document = {
  querySelector: (s) => (p.campo_existe && s === p.seletor) ? sel : null
};
globalThis.window = {confirm: () => 'confirm original'};
if (p.com_jquery) {
  globalThis.window.jQuery = (alvo) => ({
    trigger: (t) => { eventos.push('jquery:' + t + (alvo === sel ? '' : ' (elemento errado)')); }
  });
}
globalThis.Event = class {
  constructor(tipo, opts) { this.type = tipo; this.bubbles = !!(opts && opts.bubbles); }
};
const fn = new Function(p.script);
const resultado = fn(p.seletor, p.alvo, p.suprimir);
console.log(JSON.stringify({
  resultado: resultado === undefined ? null : resultado,
  eventos: eventos,
  valor_final: sel.value,
  confirm_apos: globalThis.window.confirm()
}));
"""


def _rodar_js_selecionar(opcoes, alvo, seletor="#Dest", suprimir=False,
                         com_jquery=True, campo_existe=True):
    """Roda `robo_mod._JS_SELECIONAR_OPTION` no Node contra um <select> falso."""
    payload = {
        "script": robo_mod._JS_SELECIONAR_OPTION,
        "opcoes": [dict(o) for o in opcoes],
        "alvo": alvo,
        "seletor": seletor,
        "suprimir": suprimir,
        "com_jquery": com_jquery,
        "campo_existe": campo_existe,
    }
    with tempfile.TemporaryDirectory() as dir_tmp:
        caminho_js = os.path.join(dir_tmp, "harness.js")
        caminho_dados = os.path.join(dir_tmp, "payload.json")
        with open(caminho_js, "w", encoding="utf-8") as fh:
            fh.write(_HARNESS_JS)
        with open(caminho_dados, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        saida = subprocess.run([NODE, caminho_js, caminho_dados],
                               capture_output=True, text=True,
                               encoding="utf-8", timeout=60)
    assert saida.returncode == 0, f"o JS estourou no Node:\n{saida.stderr}"
    return json.loads(saida.stdout)


def _opcao(texto, valor=""):
    """Uma <option> do OTRS: o texto é o que aparece, o value é o que vai no POST.

    Nas filas o value vem como "<id>||<caminho>" e é por ele que a regra 1 casa;
    nos demais campos o value é um id numérico qualquer e o casamento é pelo texto.
    """
    return {"text": texto, "value": valor}


class DriverDeDropdown:
    """Driver falso cujo `execute_script` roda o JS REAL do módulo.

    Reconhece os dois scripts que `selecionar_item` manda: o que conta as opções
    já carregadas (AJAX) e o `_JS_SELECIONAR_OPTION`, casado por IDENTIDADE — se
    alguém trocar o script que o método envia, o dublê acusa em vez de fingir.
    """

    def __init__(self, opcoes, com_jquery=True):
        self.opcoes = [dict(o) for o in opcoes]
        self.com_jquery = com_jquery
        self.execucoes = []          # (seletor, alvo, suprimir_confirm)
        self.ultima_saida = None     # o dicionário completo do harness

    def find_element(self, by, seletor):
        return f"<select {seletor}>"

    def execute_script(self, script, *args):
        if script is robo_mod._JS_SELECIONAR_OPTION:
            self.execucoes.append(tuple(args))
            self.ultima_saida = _rodar_js_selecionar(
                self.opcoes, alvo=args[1], seletor=args[0], suprimir=args[2],
                com_jquery=self.com_jquery)
            return self.ultima_saida["resultado"]
        if "const s=document.querySelector" in script:
            return len([o for o in self.opcoes if (o["value"] or "").strip()])
        raise AssertionError(f"script inesperado no dublê: {script[:60]!r}")


class DriverDeRetornoFixo:
    """Driver falso que devolve um resultado pronto — para a decisão do Python.

    Serve aos ramos que não dependem do JS (o que fazer com `ok: false`, com
    `ambiguas`, com um retorno nulo) e continuam cobertos mesmo sem Node.
    """

    def __init__(self, resultado):
        self.resultado = resultado

    def find_element(self, by, seletor):
        return f"<select {seletor}>"

    def execute_script(self, script, *args):
        if "const s=document.querySelector" in script:
            return 3
        return self.resultado


def _robo(driver=None, status=None, **config):
    """Um `OTRSRobot` com config de dicionário e o driver já no lugar.

    O `ConfigManager` real não é necessário: tudo que o robô lê da config passa
    por `.get(chave, padrao)`, que um `dict` já satisfaz — e assim nada toca o
    disco nem o `.env`.
    """
    robo = robo_mod.OTRSRobot(dict(config), status_callback=status)
    robo.driver = driver
    return robo


# --- as três regras de casamento -------------------------------------------

@precisa_de_node
def test_selecionar_item_casa_a_fila_pelo_caminho_depois_das_barras():
    """Regra 1: nas filas o que identifica é o caminho no `value`, não o texto.

    O texto visível da <option> é só a última parte ("CEMIG OnNET"); o id antes
    do "||" varia entre instalações do OTRS. Casar pelo caminho é o que faz o
    mapa `FILA_POR_EMPRESA` valer em qualquer instalação.
    """
    driver = DriverDeDropdown([
        _opcao("-", ""),
        _opcao("CEMIG", "22||DSO::PROJETOS::CEMIG"),
        _opcao("CEMIG OnNET", "314||DSO::PROJETOS OnNET::CEMIG OnNET"),
    ])
    robo = _robo(driver)

    escolhido = robo.selecionar_item("Fila", "#Dest",
                                     robo_mod.FILA_POR_EMPRESA["OnNet"])

    assert escolhido == "CEMIG OnNET"
    assert driver.ultima_saida["resultado"]["regra"] == "caminho"
    assert driver.ultima_saida["valor_final"] == "314||DSO::PROJETOS OnNET::CEMIG OnNET"


@precisa_de_node
def test_selecionar_item_prefere_o_texto_exato_ao_texto_contido():
    """Regra 2 antes da 3 — o caso REAL que quebrava o robô.

    Na OnNet o serviço é "Troca de Postes" (plural) e na Sempre "Troca de Poste"
    (singular). Os dois convivem no mesmo catálogo, e o plural vem ANTES. Se a
    regra do texto contido rodasse primeiro, pedir o singular traria o plural —
    chamado aberto no serviço errado, sem erro nenhum.
    """
    driver = DriverDeDropdown([
        _opcao("-", ""),
        _opcao("Troca de Postes", "55"),
        _opcao("Troca de Poste", "56"),
    ])
    robo = _robo(driver)

    escolhido = robo.selecionar_item("Serviço", "#ServiceID",
                                     robo_mod.SERVICO_PAI_POR_EMPRESA["Sempre"])

    assert escolhido == "Troca de Poste"
    assert driver.ultima_saida["resultado"]["regra"] == "texto exato"
    assert driver.ultima_saida["valor_final"] == "56"


@precisa_de_node
def test_selecionar_item_casa_por_texto_contido_quando_ha_um_candidato_so():
    """Regra 3: o SLA aparece como "5 dias" dentro de um rótulo maior."""
    driver = DriverDeDropdown([
        _opcao("-", ""),
        _opcao("SLA - 5 dias úteis", "9"),
        _opcao("SLA - 30 dias corridos", "10"),
    ])
    robo = _robo(driver)

    escolhido = robo.selecionar_item("SLA", "#SLAID", robo_mod.SLA_CHAMADO)

    assert escolhido == "SLA - 5 dias úteis"
    assert driver.ultima_saida["resultado"]["regra"] == "texto contido"
    assert not driver.ultima_saida["resultado"]["ambiguas"]


@precisa_de_node
def test_selecionar_item_ABORTA_quando_o_texto_contido_casa_em_varias(esperas):
    """Ambiguidade PARA o robô por padrão — não escolhe pela posição e segue.

    Duas opções contêm o alvo: a "escolhida" seria `parciais[0]`, a primeira do
    dropdown, isto é, POSIÇÃO — o critério que este módulo inteiro existe para
    não usar. Até esta versão isso só virava `logger.warning`, e ninguém lê esse
    log: o chamado nascia com o campo errado, calado, e no CONTRATO isso é
    faturamento errado descoberto semanas depois.

    Nos campos do chamado PAI (é o caso deste teste) parar não custa nada: nada
    foi criado ainda. Mesma escolha que o módulo já faz com regional sem fila
    mapeada — melhor o operador saber na hora.
    """
    opcoes = [_opcao("Troca de Postes - Emergencial", "1"),
              _opcao("Troca de Postes - Programada", "2")]
    driver = DriverDeDropdown(opcoes)

    with pytest.raises(robo_mod.ItemAmbiguo) as erro:
        _robo(driver).selecionar_item("Serviço", "#ServiceID", "Troca de Postes")

    msg = str(erro.value)
    assert "Troca de Postes - Emergencial" in msg and "Troca de Postes - Programada" in msg, \
        "a mensagem precisa listar as candidatas; sem elas ninguém consegue corrigir o mapa"
    assert "Nada foi criado no OTRS" in msg
    assert len(driver.execucoes) == 1, \
        "tentou de novo um erro que não é transitório: o dropdown não perde a 2ª opção"
    assert isinstance(erro.value, robo_mod.ItemNaoEncontrado), \
        "quem já tratava ItemNaoEncontrado precisa continuar tratando este caso"


@precisa_de_node
def test_o_contrato_e_o_caso_real_da_ambiguidade_que_este_aborto_protege():
    """`CONTRATO_BUSCA` = "dso" é PEDAÇO de palavra: sempre cai na regra 3.

    Nunca será texto exato e o value do contrato não tem "||", então o contrato
    é o único campo do chamado pai que depende SEMPRE da regra mais frouxa. Hoje
    há um contrato só com "dso" no nome e tudo funciona; no dia em que o OTRS
    ganhar o segundo, o chamado passaria a nascer com o contrato errado — e
    contrato errado é faturamento errado. Aqui os dois cenários, lado a lado.

    O valor buscado NÃO é escolha do robô: qual contrato é o certo é
    conhecimento do OTRS. Por isso a correção é parar, não chutar melhor.
    """
    um_contrato_so = DriverDeDropdown([_opcao("-", ""),
                                       _opcao("DSO - CEMIG", "40"),
                                       _opcao("Contrato Avulso", "41")])
    assert _robo(um_contrato_so).selecionar_item(
        "CONTRATO", "#DynamicField_CustomerContract",
        robo_mod.CONTRATO_BUSCA) == "DSO - CEMIG"

    dois_contratos = DriverDeDropdown([_opcao("-", ""),
                                       _opcao("DSO - CEMIG", "40"),
                                       _opcao("DSO - CEMIG 2026", "42")])
    with pytest.raises(robo_mod.ItemAmbiguo) as erro:
        _robo(dois_contratos).selecionar_item(
            "CONTRATO", "#DynamicField_CustomerContract", robo_mod.CONTRATO_BUSCA)

    assert "DSO - CEMIG 2026" in str(erro.value)


@precisa_de_node
def test_selecionar_item_tolerante_segue_mas_grita_na_TELA(caplog):
    """`ambiguidade_tolerada=True`: segue com a primeira e AVISA onde se vê.

    É o modo dos campos do chamado FILHO, preenchidos com o pai JÁ CRIADO no
    OTRS: abortar ali deixaria um chamado de verdade aberto e órfão. Mas seguir
    calado é o defeito original, então o aviso vai para o `log_status` — que
    aparece na TELA de quem acompanha — e não só para o log do container.

    A segunda metade inverte a ordem das <option> e mostra o destino do chamado
    mudando sem que nada no robô tenha mudado: é por isso que o aviso precisa
    citar as candidatas.
    """
    # O SLA do filho é buscado por "5 dias" (SLA_CHAMADO), que é pedaço de
    # rótulo: um catálogo com "úteis" e "corridos" torna a escolha ambígua.
    opcoes = [_opcao("SLA - 5 dias úteis", "9"),
              _opcao("SLA - 5 dias corridos", "10")]
    mensagens = []
    driver = DriverDeDropdown(opcoes)

    with caplog.at_level("WARNING", logger=robo_mod.__name__):
        escolhido = _robo(driver, status=mensagens.append).selecionar_item(
            "SLA", "#SLAID", robo_mod.SLA_CHAMADO, ambiguidade_tolerada=True)

    assert escolhido == "SLA - 5 dias úteis"
    na_tela = "\n".join(mensagens)
    assert "AMBÍGUO" in na_tela, "o operador só vê o log_status; o logger não aparece na tela"
    assert "SLA - 5 dias corridos" in na_tela, \
        "sem as candidatas na tela ninguém consegue conferir o chamado no OTRS"
    assert "texto contido" in "\n".join(r.getMessage() for r in caplog.records)

    invertido = DriverDeDropdown(list(reversed(opcoes)))
    assert _robo(invertido).selecionar_item(
        "SLA", "#SLAID", robo_mod.SLA_CHAMADO,
        ambiguidade_tolerada=True) == "SLA - 5 dias corridos", \
        "a escolha tolerada depende da ORDEM do dropdown — é o que o aviso denuncia"


def test_ambiguidade_vira_ItemAmbiguo_mesmo_sem_node(esperas):
    """A decisão do Python, com o retorno do JS dublado — cobre sem `node`."""
    driver = DriverDeRetornoFixo({"ok": True, "texto": "DSO - CEMIG", "regra": "texto contido",
                                  "ambiguas": ["DSO - CEMIG", "DSO - CEMIG 2026"]})

    with pytest.raises(robo_mod.ItemAmbiguo):
        _robo(driver).selecionar_item("CONTRATO", "#DynamicField_CustomerContract", "dso")


def test_o_pai_e_estrito_e_so_o_filho_tolera_ambiguidade():
    """Onde cada política vale — e é a ORDEM no `executar()` que decide.

    Teste de FONTE, como o da fila do filho e pelo mesmo motivo: o que precisa
    ser protegido é a POSIÇÃO das chamadas em relação ao `#submitRichText` que
    cria o pai. Provar pelo comportamento exigiria dirigir as 400 linhas do
    `executar()` com um driver falso.

    Antes do submit, ambiguidade custa zero: nada existe ainda, então o padrão
    estrito vale. Depois do submit, abortar deixaria pai órfão — pior que um
    campo talvez errado num filho que ainda pode ser conferido.
    """
    import inspect
    linhas = inspect.getsource(robo_mod.OTRSRobot.executar).splitlines()
    cria_o_pai = next(i for i, l in enumerate(linhas)
                      if "#submitRichText" in l and not l.strip().startswith("#"))

    tolerantes = [i for i, l in enumerate(linhas)
                  if "ambiguidade_tolerada=True" in l and not l.strip().startswith("#")]

    assert len(tolerantes) == 3, (
        "são exatamente 3 os campos preenchidos com o pai já criado (FILA, SERVIÇO "
        f"e SLA do filho); achei {len(tolerantes)} chamadas tolerantes"
    )
    assert all(i > cria_o_pai for i in tolerantes), (
        "um campo do chamado PAI passou a tolerar ambiguidade — ali parar não custa "
        "nada, e seguir faz o chamado nascer com o campo escolhido por posição"
    )


@precisa_de_node
def test_selecionar_item_levanta_quando_o_item_nao_existe(esperas):
    """Item inexistente PARA o robô — nunca chuta o vizinho.

    A mensagem carrega as opções disponíveis porque é ela que o operador lê para
    descobrir que o catálogo do OTRS mudou. E o erro não é repetido pelo
    `retry`: o dropdown não vai ganhar a opção nas próximas tentativas.
    """
    driver = DriverDeDropdown([_opcao("CEMIG", "22||DSO::PROJETOS::CEMIG")])
    robo = _robo(driver)

    with pytest.raises(robo_mod.ItemNaoEncontrado) as erro:
        robo.selecionar_item("Fila", "#Dest", "DSO::ROT::FANTASMA")

    assert "DSO::ROT::FANTASMA" in str(erro.value)
    assert "CEMIG" in str(erro.value)
    assert len(driver.execucoes) == 1, "tentou de novo um erro que não é transitório"


@precisa_de_node
def test_o_js_avisa_quando_o_campo_nem_existe_na_pagina():
    """O `<select>` pode não estar na tela (formulário diferente, AJAX que não
    veio). O JS tem que DEVOLVER o erro; estourar dentro do `execute_script`
    viraria uma JavascriptException genérica, que o `retry` não repete e que no
    log não diz qual campo faltou.
    """
    saida = _rodar_js_selecionar([_opcao("CEMIG", "22||DSO::PROJETOS::CEMIG")],
                                 "DSO::PROJETOS::CEMIG", campo_existe=False)

    assert saida["resultado"] == {"ok": False, "erro": "campo nao encontrado"}


@precisa_de_node
def test_selecionar_item_dispara_o_change_pelo_jquery_quando_ele_existe():
    """Sem o `change` do jQuery a cascata do OTRS não roda.

    Fila -> Serviço -> SLA são carregados por AJAX que escuta o evento do
    jQuery; um `dispatchEvent` nativo não acorda esses handlers e os campos
    seguintes ficariam vazios. O evento nativo é só o plano B.
    """
    com = _rodar_js_selecionar([_opcao("CEMIG", "22||DSO::PROJETOS::CEMIG")],
                               "DSO::PROJETOS::CEMIG", com_jquery=True)
    sem = _rodar_js_selecionar([_opcao("CEMIG", "22||DSO::PROJETOS::CEMIG")],
                               "DSO::PROJETOS::CEMIG", com_jquery=False)

    assert com["eventos"] == ["jquery:change"]
    assert sem["eventos"] == ["nativo:change"]


@precisa_de_node
@pytest.mark.parametrize("suprimir, esperado", [(True, False), (False, "confirm original")])
def test_selecionar_item_so_neutraliza_o_confirm_quando_pedido(suprimir, esperado):
    """O `confirm()` do OTRS respondido ANTES de existir, e só onde é preciso.

    O campo Serviço do chamado filho abre um confirm nativo dentro do próprio
    evento de mudança ("vai sobrescrever o texto, continuar?"); esperar o alerta
    depois é corrida, e ele derruba o Selenium. A resposta é `false`
    ("Cancelar"), que preserva o texto já montado. Nos outros campos o
    `window.confirm` não pode ser tocado.
    """
    saida = _rodar_js_selecionar([_opcao("Exploração em Campo", "77")],
                                 "Exploração em Campo", suprimir=suprimir)

    assert saida["confirm_apos"] == esperado


@precisa_de_node
def test_selecionar_item_segue_mesmo_se_as_opcoes_nao_carregarem(esperas, caplog):
    """Campo que depende de AJAX pode não carregar no prazo — e ainda assim
    a seleção é TENTADA. Desistir aqui deixaria o campo no valor padrão.
    """
    # value vazio = o "-" que o OTRS deixa enquanto o AJAX não responde; a
    # contagem de opções carregadas dá zero e a espera estoura.
    driver = DriverDeDropdown([_opcao("Acompanhamento de Manutenção de Postes", "")])
    robo = _robo(driver)

    with caplog.at_level("WARNING", logger=robo_mod.__name__):
        escolhido = robo.selecionar_item("Serviço filho", "#ServiceID",
                                         robo_mod.SERVICO_FILHO, timeout_opcoes=0)

    assert escolhido == "Acompanhamento de Manutenção de Postes"
    assert "nenhuma opção carregou" in "\n".join(r.getMessage() for r in caplog.records)


# --- a decisão do Python, com o retorno do JS dublado ----------------------

def _espiar_waits(monkeypatch):
    """Registra cada `WebDriverWait(driver, timeout)` montado dentro do módulo."""
    construcoes = []
    real = robo_mod.WebDriverWait

    def espiao(driver, timeout, *a, **k):
        construcoes.append((driver, timeout))
        return real(driver, timeout, *a, **k)

    monkeypatch.setattr(robo_mod, "WebDriverWait", espiao)
    return construcoes


def test_selecionar_item_sem_wait_obj_monta_o_proprio(monkeypatch):
    """Chamar sem `wait_obj` levantava AttributeError — que o `retry` NÃO repete
    e que no log não se parece com nada da causa real.
    """
    driver = DriverDeRetornoFixo({"ok": True, "texto": "CEMIG OnNET", "regra": "caminho"})
    construcoes = _espiar_waits(monkeypatch)

    assert _robo(driver).selecionar_item("Fila", "#Dest", "seja o que for",
                                         timeout_opcoes=7) == "CEMIG OnNET"
    # Duas esperas: a do <select> aparecer (a que faltava) e a das opções
    # carregarem por AJAX, ambas com o timeout pedido.
    assert construcoes == [(driver, 7), (driver, 7)], \
        "não montou a espera do <select> quando o chamador não passou uma"


def test_selecionar_item_com_wait_obj_recebido_nao_monta_outro(monkeypatch):
    """Quem já tem um wait passa o dele — é o que o `executar()` faz."""
    driver = DriverDeRetornoFixo({"ok": True, "texto": "Interno"})
    espera_do_chamador = WebDriverWait(driver, 20)
    construcoes = _espiar_waits(monkeypatch)

    _robo(driver).selecionar_item("Tipo", "#TypeID", "Interno",
                                  wait_obj=espera_do_chamador, timeout_opcoes=7)

    assert construcoes == [(driver, 7)], "montou uma espera a mais em vez de usar a recebida"


@pytest.mark.parametrize("resultado", [
    None,                                                   # o script não devolveu nada
    {"ok": False, "erro": "campo nao encontrado"},           # o <select> nem existe na página
    {"ok": False, "erro": "item nao encontrado", "disponiveis": ["A", "B"]},
])
def test_selecionar_item_qualquer_retorno_sem_ok_vira_ItemNaoEncontrado(resultado, esperas):
    """Nenhum retorno estranho pode virar "seguiu em frente".

    Um `None` (script que não devolveu nada) chegava a `resultado.get` e viraria
    AttributeError; um `ok: false` sem `disponiveis` não pode quebrar a
    montagem da mensagem. Os três desfechos são o mesmo erro claro.
    """
    with pytest.raises(robo_mod.ItemNaoEncontrado):
        _robo(DriverDeRetornoFixo(resultado)).selecionar_item("Fila", "#Dest", "X")


def test_selecionar_item_nao_avisa_quando_o_casamento_foi_unico(caplog):
    """O aviso de ambiguidade é o alarme do módulo: se ele tocar no caminho
    normal, as pessoas param de olhar para ele.
    """
    driver = DriverDeRetornoFixo({"ok": True, "texto": "CEMIG OnNET",
                                  "regra": "caminho", "ambiguas": []})

    with caplog.at_level("WARNING", logger=robo_mod.__name__):
        _robo(driver).selecionar_item("Fila", "#Dest", "DSO::PROJETOS OnNET::CEMIG OnNET")

    assert [r.getMessage() for r in caplog.records] == []


def test_selecionar_item_anuncia_o_texto_realmente_escolhido(caplog):
    """O `log_status` mostra o que ENTROU no campo, não o que foi pedido.

    É o que o operador vê na tela do painel; ecoar o alvo esconderia justamente
    a diferença entre o pedido e o escolhido, que é o que se quer conferir.
    """
    mensagens = []
    driver = DriverDeRetornoFixo({"ok": True, "texto": "Troca de Postes"})

    _robo(driver, status=mensagens.append).selecionar_item(
        "Serviço", "#ServiceID", "Troca de Poste")

    assert any("Troca de Postes" in m for m in mensagens)


# --------------------------------------------------------------------------
# O NÚMERO DO CHAMADO — um número lido, nunca um número montado
# --------------------------------------------------------------------------
# O texto do aviso de criação do OTRS nem sempre é só o número. O código antigo
# fazia `"".join(re.findall(r"\d+", texto))`, que CONCATENA todas as sequências
# de dígitos: de "Chamado 2026081700123 criado em 17/08" saía "20260817001231708",
# um número que não existe. Ele passava em todas as checagens seguintes (só
# string vazia era recusada) e ia para o histórico e para o WhatsApp — link que
# não abre nada, registro "Aberto" para sempre, chamado real órfão no OTRS.


def test_extrair_numero_do_chamado_nao_COLA_sequencias_de_digitos():
    """O caso exato do defeito, com o número colado escrito por extenso."""
    texto = "Chamado 2026081700123 criado em 17/08"

    assert robo_mod.extrair_numero_chamado(texto) == "2026081700123"
    assert robo_mod.extrair_numero_chamado(texto) != "20260817001231708", \
        "voltou a grudar a data no número do chamado"


@pytest.mark.parametrize("texto, esperado", [
    ("2026081700123", "2026081700123"),                    # o caminho de sempre
    ("  2026081700123  ", "2026081700123"),
    ("Ticket#2026081700123", "2026081700123"),
    ("Chamado 2026081700123 criado em 17/08 às 09:30", "2026081700123"),
    ("[Ticket#2026081700123] 3 anexos", "2026081700123"),
    ("criado em 17/08 às 09:30", None),                    # só números curtos
    ("nenhum número aqui", None),
    ("", None),
    (None, None),
])
def test_extrair_numero_do_chamado_le_uma_sequencia_so(texto, esperado):
    """16 dígitos quando existem; nada quando só há algarismos soltos.

    Devolver None é o certo no último caso: o robô já tem um caminho para
    "chamado criado, número ilegível" (avisa na tela e não repete a execução).
    Devolver "1708" seria inventar um chamado.
    """
    assert robo_mod.extrair_numero_chamado(texto) == esperado


def test_extrair_numero_do_chamado_prefere_o_do_tamanho_do_otrs():
    """Havendo mais de uma sequência longa, vence a do TAMANHO do OTRS.

    Os dados deste teste são o número REAL de um chamado de produção
    (`2026082862000046`, criado em 28/08/2026): 16 dígitos, AAAAMMDD + 8 do
    sequencial. A primeira versão daqui usava 13, número que não veio de
    medição nenhuma — os 132 chamados do histórico têm 16, sem exceção. Com a
    constante errada, TODO chamado criado saía com um WARNING de "tamanho fora
    do esperado" ao lado do número certo.
    """
    assert robo_mod.TAMANHO_NUMERO_CHAMADO == 16
    assert robo_mod.extrair_numero_chamado(
        "Ref 987654321 — Chamado 2026082862000046") == "2026082862000046"


def test_o_aviso_real_do_otrs_nao_gera_alarme(caplog):
    """O texto que o OTRS devolve de verdade tem que passar CALADO.

    `Chamado "2026082862000046" criado!` é o aviso real, copiado do log de
    produção. Se ele acender o alarme de tamanho, o alarme toca em toda
    execução — e alarme que toca sempre deixa de ser lido, que é justamente
    como um aviso de verdade se perde no meio.
    """
    with caplog.at_level("WARNING", logger=robo_mod.__name__):
        lido = robo_mod.extrair_numero_chamado('Chamado "2026082862000046" criado!')

    assert lido == "2026082862000046"
    assert not caplog.records,         f"o aviso real do OTRS não pode gerar alarme: {[r.getMessage() for r in caplog.records]}"


def test_extrair_numero_com_tamanho_estranho_passa_mas_avisa(caplog):
    """Instalação com outro gerador de número não pode travar o robô.

    Aqui o chamado JÁ existe no OTRS: recusar o número seria perdê-lo. Segue,
    com aviso — o que não se aceita é a COLAGEM, que inventa um número novo.
    """
    with caplog.at_level("WARNING", logger=robo_mod.__name__):
        assert robo_mod.extrair_numero_chamado("Chamado 123456789 criado") == "123456789"

    assert "tamanho fora do esperado" in "\n".join(r.getMessage() for r in caplog.records)


class DriverDeAviso:
    """Só o `.MessageBox.Notice p` que a segunda fonte do número procura."""

    class _P:
        def __init__(self, texto):
            self.text = texto

    def __init__(self, texto=None, erro=None):
        self.texto = texto
        self.erro = erro

    def find_element(self, by, seletor):
        assert seletor == ".MessageBox.Notice p", f"seletor inesperado: {seletor}"
        if self.erro:
            raise self.erro
        return self._P(self.texto)


def test_numero_do_texto_do_aviso_le_o_paragrafo_inteiro():
    """Segunda fonte: o link pode vir rotulado "aqui", o parágrafo traz o número."""
    robo = _robo(DriverDeAviso("Chamado 2026081700123 criado em 17/08."))

    numero, texto = robo._numero_do_texto_do_aviso()

    assert numero == "2026081700123"
    assert "17/08" in texto, "o texto lido volta junto porque é ele que entra no log"


@pytest.mark.parametrize("driver", [
    DriverDeAviso(erro=Exception("elemento sumiu")),
    DriverDeAviso(texto=None),
    DriverDeAviso(texto="Seu chamado foi criado."),
])
def test_numero_do_texto_do_aviso_nunca_levanta(driver):
    """Chega a ser chamada com o chamado JÁ criado: estourar aqui seria perdê-lo."""
    numero, texto = _robo(driver)._numero_do_texto_do_aviso()

    assert numero is None
    assert isinstance(texto, str)


def _fonte_do_executar():
    import inspect
    return inspect.getsource(robo_mod.OTRSRobot.executar)


def _bloco_do_filho():
    """Só a captura do número do filho.

    Termina no "[SUCESSO]" final e NÃO no `return`: o anúncio de conclusão vem
    entre os dois e é um `log_status`, que contaria como se fosse o aviso de um
    desfecho ruim e deixaria a remoção do aviso de verdade passar batida.
    """
    corpo = _fonte_do_executar().split("num_chamado_filho = None", 1)[1]
    # O corte inclui a CHAMADA inteira do anúncio, e não só o emoji: cortando no
    # meio da string sobrava um `self.log_status(` solto no fim do bloco, que
    # contava como aviso e deixava a remoção do aviso de verdade passar batida.
    return corpo.split('self.log_status("🎉 [SUCESSO]', 1)[0]


def test_o_executar_nao_cola_digitos_em_lugar_nenhum():
    """Nem para o pai nem para o filho — a `join` não pode voltar por nenhum lado."""
    fonte = _fonte_do_executar()

    assert 're.findall(r"\\d+"' not in fonte, \
        "voltou a concatenar todas as sequências de dígitos do texto do link"
    assert fonte.count("extrair_numero_chamado(") == 2, \
        "pai e filho precisam ler o número pelo mesmo caminho seguro"


def test_o_filho_tem_a_MESMA_rede_de_seguranca_do_pai():
    """O filho não tinha nada: nem extração segura, nem segunda fonte, nem recado.

    O número do filho é o que vai no WhatsApp do supervisor — é o que ele abre.
    Um número inventado ali manda o supervisor para um link morto e deixa o
    registro "Aberto" para sempre na consulta periódica de status.
    """
    bloco = _bloco_do_filho()

    assert "extrair_numero_chamado(" in bloco, "o filho ficou sem a extração segura"
    assert "_numero_do_texto_do_aviso()" in bloco, "o filho ficou sem a segunda fonte"

    # Os DOIS desfechos ruins precisam de recado na TELA, e por isso a conta é
    # feita nos dois lados do `except` em vez de somar o bloco inteiro: o aviso
    # de sucesso sozinho já satisfaria um total, e a captura que estoura ficaria
    # de novo só com o `logger.warning` que ninguém lê.
    fora_do_except, _, dentro_do_except = bloco.partition("except Exception as e:")
    assert fora_do_except.count("self.log_status(") >= 2, (
        "faltou o recado na tela para o filho criado com número ilegível — o "
        "operador precisa anotá-lo no OTRS, porque o WhatsApp sai sem ele"
    )
    assert "self.log_status(" in dentro_do_except, (
        "a captura do número do filho que estoura voltou a avisar só no log, e a "
        "execução termina anunciando 'concluído de ponta a ponta'"
    )


def test_filho_sem_numero_ainda_termina_como_SUCESSO():
    """Decisão deliberada, e o oposto do que parece à primeira vista.

    O aviso de criação está na tela: o filho EXISTE no OTRS. Virar erro aqui
    faria o executor gravar "falhou após criar o pai (sem filho)" e convidaria
    alguém a mandar executar de novo — abrindo um SEGUNDO par de chamados de
    verdade, que é bem pior que um número faltando no histórico. O que faltava
    era o operador SABER, e isso agora vai para a tela.

    O recorte é SÓ o caminho em que o aviso apareceu (o corpo do `try`). Até
    16/10/2026 ele cobria também o `except` — o caso em que o aviso NUNCA
    apareceu e o filho pode não existir —, e com isso protegia como decisão
    certa um sucesso falso: agendamento EXECUTADO, anexos apagados, WhatsApp
    com "?", sem filho nenhum. Aquele ramo tem regra própria, no teste abaixo.
    """
    bloco = _bloco_do_filho().split("except Exception as e:", 1)[0]

    assert "return False" not in bloco, (
        "o bloco do filho passou a abortar a execução; um filho sem número lido "
        "não é um filho inexistente, e a repetição duplica chamado real"
    )


# --------------------------------------------------------------------------
# TicketID — conveniência de link, nunca motivo para abortar
# --------------------------------------------------------------------------
# Os três métodos abaixo NUNCA levantam de propósito: o TicketID só serve para
# montar links diretos, e a rede de segurança é a varredura de status, que
# preenche depois o que faltar. Uma exceção aqui derrubaria a criação de um
# chamado que já está aberto no OTRS.


class LinkFalso:
    """Um `<a>` do OTRS: só o `get_attribute`, que é tudo que o método usa."""

    def __init__(self, href=None, erro=None):
        self.href = href
        self.erro = erro

    def get_attribute(self, nome):
        if self.erro:
            raise self.erro
        return self.href if nome == "href" else None


@pytest.mark.parametrize("href, esperado", [
    ("index.pl?Action=AgentTicketZoom;TicketID=12345", "12345"),
    ("https://otrs/index.pl?Action=AgentTicketZoom;TicketID=98;ArticleID=7", "98"),
    ("index.pl?Action=AgentTicketZoom;TicketNumber=2026010112345678", None),
    ("index.pl?Action=AgentDashboard", None),
    ("index.pl?TicketID=abc", None),
    ("", None),
    (None, None),
])
def test_ticket_id_do_link_le_o_href_e_nao_reclama_quando_nao_da(href, esperado):
    """`TicketNumber` NÃO é `TicketID`: o número é o do protocolo (18 dígitos,
    o que o operador vê) e o ID é a chave interna. Confundir os dois monta um
    link que abre o chamado errado.
    """
    assert _robo()._ticket_id_do_link(LinkFalso(href)) == esperado


def test_ticket_id_do_link_engole_o_elemento_que_estourou():
    """Elemento trocado por baixo (a tela do OTRS recarrega sozinha) não pode
    derrubar a criação do chamado por causa de um link de conveniência.
    """
    elemento = LinkFalso(erro=robo_mod.StaleElementReferenceException("sumiu"))

    assert _robo()._ticket_id_do_link(elemento) is None


def test_anotar_ticket_id_guarda_o_par_com_as_chaves_em_texto():
    """O par vai para `ticket_ids_lidos`, de onde o executor o persiste.

    Chave e valor em texto de propósito: o número do chamado tem 18 dígitos e
    vem ora como str (da tela), ora como int (de quem o converteu) — o banco
    guarda texto, e uma chave int não casaria com o registro.
    """
    robo = _robo()
    robo.ticket_ids_lidos = {}

    robo._anotar_ticket_id(2026010112345678, 4321, "pai")

    assert robo.ticket_ids_lidos == {"2026010112345678": "4321"}


@pytest.mark.parametrize("numero, ticket_id", [
    (None, "4321"),        # a criação não devolveu o número
    ("2026010112345678", None),   # o link não trazia TicketID
    ("", ""),
])
def test_anotar_ticket_id_ignora_o_par_incompleto_sem_levantar(numero, ticket_id):
    """Meia informação não vai para o banco — e a falta dela não interrompe nada."""
    robo = _robo()
    robo.ticket_ids_lidos = {}

    robo._anotar_ticket_id(numero, ticket_id, "filho")

    assert robo.ticket_ids_lidos == {}


class DriverDeTicketID:
    """A tela de detalhes do chamado, com as duas fontes do TicketID.

    `page_source` estoura de propósito: ler o ID varrendo o HTML da página
    acertaria quase sempre e erraria calado de vez em quando — a mesma tela cita
    o ID de chamados VINCULADOS (medido: 2 IDs distintos numa página real).
    """

    def __init__(self, valor_input=None, valor_js="", erro_js=None):
        self.valor_input = valor_input
        self.valor_js = valor_js
        self.erro_js = erro_js
        self.scripts = 0

    @property
    def page_source(self):
        raise AssertionError("o TicketID não pode sair de varredura do HTML da página")

    def find_element(self, by, seletor):
        if self.valor_input is None:
            raise robo_mod.NoSuchElementException(seletor)
        return LinkValorFalso(self.valor_input)

    def execute_script(self, script, *args):
        self.scripts += 1
        if self.erro_js:
            raise self.erro_js
        return self.valor_js


class LinkValorFalso:
    def __init__(self, valor):
        self.valor = valor

    def get_attribute(self, nome):
        return self.valor if nome == "value" else None


def test_ler_ticket_id_da_pagina_prefere_o_campo_escondido():
    """Fonte 1: o `<input name="TicketID">` que o próprio formulário do OTRS
    traz. Sendo o campo do chamado ABERTO, não há como confundir com vinculado.
    """
    driver = DriverDeTicketID(valor_input=" 4321 ", valor_js="999")

    assert _robo(driver)._ler_ticket_id_da_pagina() == "4321"
    assert driver.scripts == 0, "consultou o Core.Config tendo o campo na mão"


@pytest.mark.parametrize("valor_input", [None, "", "   ", "não-numérico", "12a"])
def test_ler_ticket_id_da_pagina_cai_para_o_core_config(valor_input):
    """Fonte 2: a config que o próprio OTRS publica em JS. Vale quando o campo
    não existe naquela tela ou veio vazio/estragado.
    """
    driver = DriverDeTicketID(valor_input=valor_input, valor_js=" 4321 ")

    assert _robo(driver)._ler_ticket_id_da_pagina() == "4321"


@pytest.mark.parametrize("erro_js", [None, robo_mod.TimeoutException("script travou")])
def test_ler_ticket_id_da_pagina_devolve_none_quando_nenhuma_fonte_serve(erro_js, caplog):
    """Nem levanta nem inventa: devolve None e registra. Quem chama segue sem o
    ID, e a varredura de status o preenche depois.
    """
    driver = DriverDeTicketID(valor_input=None, valor_js="", erro_js=erro_js)

    with caplog.at_level("WARNING", logger=robo_mod.__name__):
        assert _robo(driver)._ler_ticket_id_da_pagina() is None

    assert "TicketID não encontrado" in "\n".join(r.getMessage() for r in caplog.records)


# --------------------------------------------------------------------------
# Encerramento: o `quit()` tem que acontecer SEMPRE
# --------------------------------------------------------------------------
# Sem o `quit()`, o chromedriver e o Chrome ficam vivos depois que o processo do
# executor morre — e ninguém mais tem a referência para encerrá-los. Em Docker,
# onde o executor leva SIGTERM a cada restart, isso são zumbis acumulando a cada
# reinício, cada um segurando memória e uma sessão pendurada no OTRS.


class DriverDeEncerramento:
    """Registra logout e quit; qualquer um dos dois pode ser mandado a falhar."""

    def __init__(self, erro_no_logout=None, erro_no_quit=None, links=None):
        self.erro_no_logout = erro_no_logout
        self.erro_no_quit = erro_no_quit
        self.links = [] if links is None else links
        self.eventos = []

    def find_elements(self, by, seletor):
        self.eventos.append(("find_elements", seletor))
        if self.erro_no_logout:
            raise self.erro_no_logout
        return self.links

    def find_element(self, by, seletor):
        self.eventos.append(("find_element", seletor))
        return "<#User>"

    def execute_script(self, script, *args):
        self.eventos.append(("click", args[0] if args else None))

    def quit(self):
        self.eventos.append(("quit", None))
        if self.erro_no_quit:
            raise self.erro_no_quit

    @property
    def quits(self):
        return [e for e in self.eventos if e[0] == "quit"]


def test_encerrar_navegador_faz_logout_e_quit_nessa_ordem():
    """A ordem importa: fechar o navegador antes derruba a sessão sem avisar o
    OTRS, e ela fica pendurada até expirar — o servidor limita sessões
    simultâneas por usuário e recusa os próximos logins.
    """
    driver = DriverDeEncerramento(links=["<a Logout>"])
    robo = _robo(driver)
    robo.base_index = "https://otrs/index.pl"

    robo._encerrar_navegador()

    tipos = [e[0] for e in driver.eventos]
    assert tipos.index("click") < tipos.index("quit")
    assert ("click", "<a Logout>") in driver.eventos
    assert robo.driver is None and robo.base_index is None


def test_fazer_logout_procura_o_link_pelo_href_e_clica_por_js():
    """Duas exigências do Znuny, as duas fáceis de quebrar sem perceber:

    - o link é procurado pelo `href`, não pelo texto "Sair": o rótulo muda com o
      idioma configurado no OTRS;
    - o clique é no elemento (via JS), não uma URL montada na mão: sem o
      ChallengeToken da querystring o Znuny recusa o logout e a sessão fica
      pendurada assim mesmo.
    """
    driver = DriverDeEncerramento(links=["<a Logout>"])
    robo = _robo(driver)
    robo.base_index = "https://otrs/index.pl"

    robo._fazer_logout()

    assert ("find_elements", 'a[href*="Action=Logout"]') in driver.eventos
    assert ("click", "<a Logout>") in driver.eventos


def test_fazer_logout_sem_link_na_pagina_apenas_avisa(caplog):
    """Sessão já expirada, tela diferente: não há o que clicar, e isso não é erro."""
    driver = DriverDeEncerramento(links=[])
    robo = _robo(driver)
    robo.base_index = "https://otrs/index.pl"

    with caplog.at_level("WARNING", logger=robo_mod.__name__):
        robo._fazer_logout()

    assert "logout não encontrado" in "\n".join(r.getMessage() for r in caplog.records)
    assert ("click", None) not in driver.eventos


def test_fazer_logout_sem_driver_ou_sem_base_index_nao_faz_nada():
    """`_encerrar_navegador` roda em `finally` — inclusive quando o login nem
    chegou a acontecer e não há URL base nenhuma.
    """
    driver = DriverDeEncerramento()
    sem_base = _robo(driver)
    sem_base.base_index = None
    sem_driver = _robo(None)
    sem_driver.base_index = "https://otrs/index.pl"

    sem_base._fazer_logout()
    sem_driver._fazer_logout()

    assert driver.eventos == []


def test_encerrar_navegador_ainda_da_quit_quando_o_logout_estoura():
    """Logout best-effort: falhar nele não pode custar o encerramento do Chrome."""
    driver = DriverDeEncerramento(erro_no_logout=robo_mod.TimeoutException("sem rede"))
    robo = _robo(driver)
    robo.base_index = "https://otrs/index.pl"

    robo._encerrar_navegador()

    assert len(driver.quits) == 1
    assert robo.driver is None


@pytest.mark.parametrize("interrupcao", [KeyboardInterrupt, SystemExit])
def test_encerrar_navegador_da_quit_mesmo_com_sinal_de_encerramento(interrupcao):
    """O caso que o `try/finally` existe para cobrir, e que `except Exception`
    NÃO pega: o SIGTERM que o Docker manda a cada restart chega como
    KeyboardInterrupt/SystemExit no meio do logout. Sem o `finally`, o
    chromedriver sobrevive ao processo que o criou.
    """
    driver = DriverDeEncerramento(erro_no_logout=interrupcao())
    robo = _robo(driver)
    robo.base_index = "https://otrs/index.pl"

    with pytest.raises(interrupcao):
        robo._encerrar_navegador()

    assert len(driver.quits) == 1, "o chromedriver ficaria zumbi"
    assert robo.driver is None


def test_encerrar_navegador_engole_a_falha_do_proprio_quit():
    """Chrome que já morreu sozinho faz o `quit()` estourar. Isso não pode virar
    a exceção que o chamador vê — ele está num `finally`, encerrando outra coisa.
    """
    driver = DriverDeEncerramento(erro_no_quit=OSError("conexão com o chromedriver caiu"))
    robo = _robo(driver)
    robo.base_index = "https://otrs/index.pl"

    robo._encerrar_navegador()

    assert robo.driver is None, "sem zerar, a próxima chamada tentaria encerrar de novo"


def test_encerrar_navegador_duas_vezes_nao_da_erro():
    """Acontece de verdade: o `finally` de `executar()` encerra, e o `finally`
    de quem o chamou encerra de novo.
    """
    driver = DriverDeEncerramento(links=["<a Logout>"])
    robo = _robo(driver)
    robo.base_index = "https://otrs/index.pl"

    robo._encerrar_navegador()
    robo._encerrar_navegador()

    assert len(driver.quits) == 1, "tentou encerrar uma sessão que já morreu"


def test_encerrar_navegador_sem_driver_nenhum_nao_tenta_nada(caplog):
    """`executar()` põe `self.driver = None` na primeira linha: se a criação do
    driver falhar, o `finally` chega aqui com None.

    Não basta "não explodir" — o `except Exception` do `quit()` já garantiria
    isso, engolindo um AttributeError e deixando "⚠️ Falha ao encerrar o
    navegador" no log de TODA execução que nem chegou a abrir navegador. Aviso
    que aparece sem haver problema é aviso que ninguém lê.
    """
    with caplog.at_level("WARNING", logger=robo_mod.__name__):
        _robo(None)._encerrar_navegador()

    assert [r.getMessage() for r in caplog.records] == []


# --------------------------------------------------------------------------
# consultar_status_chamados — SOMENTE LEITURA
# --------------------------------------------------------------------------
# A varredura não abre chamado nenhum: abre a tela de detalhes e lê o selo de
# estado. Os testes abaixo dublam o driver E o login (que é código de outro
# método), porque o que precisa ser provado é o LAÇO: um chamado ruim não pode
# abortar os outros, o progresso tem que chegar à tela, e a rodada tem que ter
# teto de tempo.


class SeloFalso:
    def __init__(self, texto):
        self.text = texto


class DriverDeConsulta:
    """Uma página do OTRS por número consultado.

    `estados` e `ticket_ids` são indexados pelo número do chamado; número que
    não está no mapa vira "elemento não existe nessa tela".
    """

    def __init__(self, estados=None, ticket_ids=None, quebrar_em=(),
                 relogio=None, custo_s=0.0):
        self.estados = dict(estados or {})
        self.ticket_ids = dict(ticket_ids or {})
        self.quebrar_em = set(quebrar_em)
        self.relogio = relogio
        self.custo_s = custo_s
        self.visitados = []
        self.eventos = []
        self.quits = 0

    def get(self, url):
        assert "AgentTicketZoom" in url, "a consulta não pode abrir tela de edição"
        numero = url.split("TicketNumber=")[-1]
        self.visitados.append(numero)
        self.eventos.append(("abriu", numero))
        if self.relogio is not None:
            self.relogio["t"] += self.custo_s
        if numero in self.quebrar_em:
            raise robo_mod.TimeoutException("a página não carregou")

    @property
    def _atual(self):
        return self.visitados[-1] if self.visitados else None

    def find_element(self, by, seletor):
        if "StateID" in seletor:
            texto = self.estados.get(self._atual)
            if texto is None:
                raise robo_mod.NoSuchElementException(seletor)
            return SeloFalso(texto)
        if 'name="TicketID"' in seletor:
            tid = self.ticket_ids.get(self._atual)
            if tid is None:
                raise robo_mod.NoSuchElementException(seletor)
            return LinkValorFalso(tid)
        raise robo_mod.NoSuchElementException(seletor)

    def find_elements(self, by, seletor):
        return []

    def execute_script(self, script, *args):
        return ""

    def quit(self):
        self.quits += 1


def _robo_de_consulta(monkeypatch, driver, status=None, **config):
    """Robô com driver e login dublados — o resto do método roda de verdade."""
    config.setdefault("TIMEOUT_NAVEGACAO", "0")
    robo = _robo(status=status, **config)
    monkeypatch.setattr(robo, "_criar_driver", lambda headless: driver)
    monkeypatch.setattr(robo, "_fazer_login",
                        lambda wait, url, usuario, senha: "https://otrs/index.pl")
    return robo


def test_consultar_status_le_o_selo_de_cada_chamado(monkeypatch, esperas):
    driver = DriverDeConsulta(estados={"111": "Aberto", "222": "Fechado com sucesso"},
                              ticket_ids={"111": "4321"})
    robo = _robo_de_consulta(monkeypatch, driver)

    resultados = robo.consultar_status_chamados(["111", "222"])

    assert resultados == {"111": "Aberto", "222": "Fechado com sucesso"}
    assert robo.ticket_ids_lidos == {"111": "4321"}, \
        "o TicketID é colhido de graça na mesma página; sem ele o link direto não existe"
    assert driver.quits == 1, "a consulta precisa encerrar o navegador que abriu"
    assert robo.login_recusado is False, "login que passou não pode adiar a próxima consulta"


def test_consultar_status_um_chamado_ruim_nao_aborta_a_varredura(monkeypatch, esperas):
    """Chamado inexistente, sem permissão ou com tela diferente é o caso comum —
    números velhos saem do OTRS. Um `try` por número é o que impede que o
    primeiro problema deixe TODOS os outros sem atualizar.
    """
    driver = DriverDeConsulta(estados={"111": "Aberto", "333": "Fechado"},
                              quebrar_em=["222"])
    robo = _robo_de_consulta(monkeypatch, driver)

    resultados = robo.consultar_status_chamados(["111", "222", "333"])

    assert resultados == {"111": "Aberto", "333": "Fechado"}
    assert driver.visitados == ["111", "222", "333"], "parou no chamado problemático"


def test_consultar_status_ignora_o_selo_vazio(monkeypatch, esperas):
    """Selo presente mas sem texto = leitura duvidosa. Gravar "" no histórico
    apagaria o último estado conhecido do chamado.
    """
    driver = DriverDeConsulta(estados={"111": "   ", "222": "Aberto"})
    robo = _robo_de_consulta(monkeypatch, driver)

    assert robo.consultar_status_chamados(["111", "222"]) == {"222": "Aberto"}


def test_consultar_status_avisa_o_progresso_antes_de_cada_chamado(monkeypatch, esperas):
    """A tela precisa saber qual chamado está sendo lido AGORA — avisar depois
    de ler mostraria o anterior, com a página do OTRS inteira de atraso.
    """
    driver = DriverDeConsulta(estados={"111": "Aberto", "222": "Aberto", "333": "Aberto"})
    robo = _robo_de_consulta(monkeypatch, driver)

    def ao_progredir(pos, total):
        driver.eventos.append(("progresso", pos, total))

    robo.consultar_status_chamados(["111", "222", "333"], ao_progredir=ao_progredir)

    assert [e for e in driver.eventos if e[0] == "progresso"] == [
        ("progresso", 1, 3), ("progresso", 2, 3), ("progresso", 3, 3)]
    assert driver.eventos[0] == ("progresso", 1, 3), \
        "avisou depois de abrir a página; a tela mostraria o chamado anterior"


def test_consultar_status_sobrevive_ao_callback_que_estoura(monkeypatch, esperas):
    """O progresso é enfeite: quem o escreve em disco pode falhar, e nem por isso
    a consulta (que é o trabalho de verdade) pode parar.
    """
    driver = DriverDeConsulta(estados={"111": "Aberto", "222": "Aberto"})
    robo = _robo_de_consulta(monkeypatch, driver)

    def ao_progredir(pos, total):
        raise OSError("disco cheio")

    assert robo.consultar_status_chamados(["111", "222"], ao_progredir=ao_progredir) == \
        {"111": "Aberto", "222": "Aberto"}


def test_consultar_status_para_ao_estourar_o_teto_da_rodada(monkeypatch, esperas):
    """O teto que impede a trava de automação de ser considerada órfã.

    A trava vale 15 minutos (`AUTOMACAO_LOCK_TIMEOUT_MIN`); 30 chamados lentos
    passam disso, e aí outro processo libera a trava com este navegador ainda
    dirigindo o OTRS. Parar antes é de graça: a consulta é somente leitura e o
    que sobrou entra na rodada seguinte.
    """
    relogio = {"t": 0.0}
    monkeypatch.setattr(robo_mod.time, "monotonic", lambda: relogio["t"])
    driver = DriverDeConsulta(estados={n: "Aberto" for n in ("111", "222", "333")},
                              relogio=relogio, custo_s=10.0)
    mensagens = []
    robo = _robo_de_consulta(monkeypatch, driver, status=mensagens.append,
                             TIMEOUT_CONSULTA_STATUS_S="15")

    resultados = robo.consultar_status_chamados(["111", "222", "333"])

    assert driver.visitados == ["111", "222"], "não parou no teto de tempo da rodada"
    assert resultados == {"111": "Aberto", "222": "Aberto"}, \
        "o que já foi lido tem que ser devolvido; a rodada seguinte pega o resto"
    assert any("1 chamado(s)" in m for m in mensagens), \
        "o operador precisa saber quantos ficaram para a próxima"
    assert driver.quits == 1


def test_consultar_status_sem_numeros_nao_abre_navegador(monkeypatch):
    """Nada a consultar: não vale subir um Chrome (nem uma sessão no OTRS)."""
    robo = _robo()
    monkeypatch.setattr(robo, "_criar_driver",
                        lambda headless: pytest.fail("abriu navegador à toa"))

    assert robo.consultar_status_chamados([]) == {}
    assert robo.ticket_ids_lidos == {}


def test_consultar_status_com_login_falho_devolve_vazio_e_encerra(monkeypatch, esperas):
    """Credencial errada/OTRS fora do ar: a consulta desiste — mas não sem
    fechar o navegador que já subiu.
    """
    driver = DriverDeConsulta()
    robo = _robo_de_consulta(monkeypatch, driver, status=None)

    def login_falho(wait, url, usuario, senha):
        raise robo_mod.TimeoutException("a tela de login não respondeu")

    monkeypatch.setattr(robo, "_fazer_login", login_falho)

    assert robo.consultar_status_chamados(["111"]) == {}
    assert driver.visitados == []
    assert driver.quits == 1, "o Chrome ficaria zumbi depois de um login falho"
    # É o que deixa o executor separar "senha errada" de "nada achado" e
    # esperar o próximo horário em vez de tentar logar a cada ciclo.
    assert robo.login_recusado is True


def test_filho_que_nunca_apareceu_so_falha_depois_de_perguntar():
    """O aviso de criação não apareceu: o filho PODE não existir.

    Devolver sucesso aqui gravava EXECUTADO sobre um filho talvez inexistente —
    e o filho é o chamado que a equipe de campo atende. Mas falhar sem
    perguntar também seria errado: se ele nasceu, perder o número vira
    trabalho manual à toa. Então o `except` pergunta à busca ANTES, e só
    devolve falha (com o pai, para o executor registrar) se ela não confirmar.
    """
    ramo = _bloco_do_filho().split("except Exception as e:", 1)[1]

    pos_recuperar = ramo.find("self._recuperar_filho(")
    pos_falha = ramo.find("return False, num_chamado, None")
    assert pos_recuperar != -1, "o ramo do aviso ausente não pergunta à busca"
    assert pos_falha != -1, (
        "o ramo do aviso ausente voltou a devolver sucesso sem saber se o "
        "filho existe")
    assert pos_recuperar < pos_falha, "falha antes de tentar recuperar"


class DriverQueCarregaTarde(DriverDeDropdown):
    """As opções só existem depois da primeira tentativa: AJAX lento."""

    def __init__(self, opcoes):
        super().__init__(opcoes)
        self._todas = self.opcoes
        self.opcoes = []

    def execute_script(self, script, *args):
        resultado = super().execute_script(script, *args)
        if script is robo_mod._JS_SELECIONAR_OPTION:
            self.opcoes = self._todas   # na próxima tentativa, a lista carregou
        return resultado


@precisa_de_node
def test_lista_que_nao_carregou_e_repetida_e_nao_vira_item_inexistente(esperas):
    """Lentidão de AJAX não pode virar falha definitiva.

    `ItemNaoEncontrado` fica fora do `retry` de propósito — o dropdown não
    ganha a opção na próxima tentativa. Mas quando a LISTA nem carregou, o
    erro levantado era esse mesmo, com "Opções disponíveis: []": a criação
    morria numa lentidão passageira, e a mensagem mandava procurar o problema
    no catálogo do OTRS. Agora é transitório, e a segunda tentativa acha.
    """
    driver = DriverQueCarregaTarde([_opcao("CEMIG", "22||DSO::PROJETOS::CEMIG")])
    robo = _robo(driver, NUMERO_TENTATIVAS="3", DELAY_ENTRE_TENTATIVAS="0")

    robo.selecionar_item("Fila", "#Dest", "DSO::PROJETOS::CEMIG", timeout_opcoes=0.1)

    assert len(driver.execucoes) == 2, (
        "a lista vazia não foi repetida: virou item inexistente na 1ª tentativa")


@pytest.mark.parametrize("chave, chamada, padrao", [
    ("TIMEOUT_PAGE_LOAD", "page_load", 60),
    ("TIMEOUT_SCRIPT", "script", 30),
])
def test_timeout_invalido_no_env_nao_impede_o_driver(core, monkeypatch, chave, chamada, padrao):
    """Um `30s` à mão no `.env` virava `ValueError` dentro do `_criar_driver`
    e impedia o chamado de ser aberto. O painel recusa esse valor, mas o
    `.env` também se edita direto no container."""
    driver = _driver_dublado(monkeypatch)
    config = core.ConfigManager()
    config.set(chave, "30s")

    robo_mod.OTRSRobot(config)._criar_driver(headless=True)

    assert (chamada, padrao) in driver.chamadas
