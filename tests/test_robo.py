"""`_criar_driver()`: só a configuração do WebDriver, sem tocar navegador.

Não é teste de fluxo do OTRS — não precisa do aviso de "criar chamado real"
do CLAUDE.md, porque nada aqui interage com o Znuny. É configuração pura do
Selenium, inteiramente dublável.
"""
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
