"""`core/robo.py` sem navegador nenhum: configuração do WebDriver, coerência
dos mapas de fila e as funções PURAS do módulo (`_config_int`, `retry`,
`_texto_para_html`, `escolher_artigo_para_dividir`).

Não é teste de fluxo do OTRS — não precisa do aviso de "criar chamado real"
do CLAUDE.md, porque nada aqui interage com o Znuny. É configuração pura do
Selenium, inteiramente dublável, e lógica que roda em milissegundos.
"""
import pytest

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


def test_timeouts_de_protocolo_sao_editaveis_pelo_painel(core):
    """Mesma lista fechada que já vale para TIMEOUT_PADRAO e companhia."""
    assert core.CHAVES_EDITAVEIS_PAINEL["TIMEOUT_PAGE_LOAD"] == "inteiro"
    assert core.CHAVES_EDITAVEIS_PAINEL["TIMEOUT_SCRIPT"] == "inteiro"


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


@pytest.fixture
def esperas(monkeypatch):
    """Registra os `time.sleep` do `retry` em vez de dormir de verdade."""
    registro = []
    monkeypatch.setattr(robo_mod.time, "sleep", lambda s: registro.append(s))
    return registro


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
