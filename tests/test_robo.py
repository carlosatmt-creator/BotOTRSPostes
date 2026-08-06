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
