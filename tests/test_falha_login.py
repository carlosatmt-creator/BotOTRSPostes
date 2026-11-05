# -*- coding: utf-8 -*-
"""O login que falha diz POR QUE falhou.

Em 04/11/2026 o certificado TLS do OTRS venceu e o robô registrou "Falha no
Login. Verifique as credenciais." — mandando conferir uma senha que estava
certa. O diagnóstico custou várias sondagens à mão.
"""
import os

import pytest
from selenium.common.exceptions import TimeoutException

import core.robo as robo_mod
from tests.test_robo import _robo, _robo_de_consulta, DriverDeConsulta


class DriverDeLogin:
    """Uma tela onde o login parou. Só o que `_fazer_login` e a classificação leem."""

    def __init__(self, url="https://atende/portal/index.html", titulo="Login", texto="",
                 tem_formulario=True, nav=False):
        self.current_url, self.title, self.texto = url, titulo, texto
        self.tem_formulario, self.nav = tem_formulario, nav
        self.digitado = []
        self.prints = []

    def get(self, url):
        pass

    def execute_script(self, script, *args):
        return self.texto

    def find_elements(self, by, seletor):
        return [object()] if (seletor == "#User" and self.tem_formulario) else []

    def find_element(self, by, seletor):
        return self

    def send_keys(self, texto):
        self.digitado.append(texto)

    def click(self):
        pass

    def save_screenshot(self, caminho):
        with open(caminho, "wb") as f:
            f.write(b"\x89PNG")
        self.prints.append(caminho)
        return True


class EsperaQueEstoura:
    """`WebDriverWait` que estoura na N-ésima espera, como o real."""

    def __init__(self, driver, estoura_na=1):
        self.driver, self.estoura_na, self.chamadas = driver, estoura_na, 0

    def until(self, _condicao):
        self.chamadas += 1
        if self.chamadas >= self.estoura_na:
            raise TimeoutException("tempo esgotado")
        return self.driver


def _falha(driver, estoura_na=2):
    """A `FalhaDeLogin` que `_fazer_login` levanta para este driver."""
    robo = _robo(driver)
    with pytest.raises(robo_mod.FalhaDeLogin) as e:
        robo._fazer_login(EsperaQueEstoura(driver, estoura_na), "https://atende/", "u", "s")
    return e.value


# --- um teste por ramo da classificação -------------------------------------

def test_certificado_vencido_nao_manda_conferir_a_senha():
    """O incidente de 04/11: a tela é a de erro do Chromium."""
    d = DriverDeLogin(url="chrome-error://chromewebdata/", titulo="atende.sempre.net.br",
                      texto="Sua conexão não é particular\nNET::ERR_CERT_DATE_INVALID",
                      tem_formulario=False)

    falha = _falha(d, estoura_na=1)

    assert falha.tipo == "certificado"
    assert "ERR_CERT_DATE_INVALID" in falha.motivo
    assert "senha não é o problema" in falha.motivo
    assert "USUARIO" not in falha.motivo, "o texto do certificado não pode mandar mexer na senha"
    assert d.digitado == [], "a senha nem pode ter sido enviada"


def test_site_fora_do_ar_nao_e_senha_errada():
    d = DriverDeLogin(url="chrome-error://chromewebdata/",
                      texto="Não foi possível acessar o site\nERR_CONNECTION_REFUSED",
                      tem_formulario=False)

    falha = _falha(d, estoura_na=1)

    assert falha.tipo == "indisponivel"
    assert "ERR_CONNECTION_REFUSED" in falha.motivo


def test_formulario_que_nao_apareceu_nao_e_senha_errada():
    """Estourou esperando o `#User`: a senha não chegou a ser enviada."""
    falha = _falha(DriverDeLogin(url="about:blank", tem_formulario=False), estoura_na=1)

    assert falha.tipo == "indisponivel"
    assert "não foi enviada" in falha.motivo


def test_limite_de_sessoes_tem_motivo_proprio():
    """Convenção 13: o Znuny limita sessões por usuário."""
    d = DriverDeLogin(texto="Session limit reached! Please try again later.")

    assert _falha(d).tipo == "sessao"


def test_senha_recusada_volta_ao_formulario():
    d = DriverDeLogin(url="https://atende/portal/index.html?LoginFailed", tem_formulario=True)

    falha = _falha(d)

    assert falha.tipo == "credencial"
    assert "USUARIO" in falha.motivo and "SENHA" in falha.motivo
    assert d.digitado == ["u", "s"], "aqui a senha FOI enviada"


def test_tela_inesperada_depois_do_login_nao_vira_senha_errada():
    """Caso típico: o Znuny exigindo trocar a senha expirada."""
    d = DriverDeLogin(url="https://atende/znuny/index.pl", titulo="Alterar senha",
                      texto="Sua senha expirou", tem_formulario=False)

    falha = _falha(d)

    assert falha.tipo == "inesperada"
    assert "Alterar senha" in falha.motivo


def test_classificar_nunca_levanta_se_a_tela_nao_puder_ser_lida():
    """Cai no que o código sempre assumiu (credencial), o lado conservador."""
    class Quebrado:
        @property
        def current_url(self):
            raise RuntimeError("driver morreu")

    robo = _robo(Quebrado())

    assert robo._classificar_falha_de_login(enviou=True).tipo == "inesperada"
    assert robo._classificar_falha_de_login(enviou=False).tipo == "indisponivel"


def test_falha_de_login_continua_sendo_um_timeout():
    """Todo chamador e teste antigo captura `TimeoutException`."""
    assert issubclass(robo_mod.FalhaDeLogin, TimeoutException)


# --- o motivo chega ao agendamento ------------------------------------------

def test_o_robo_guarda_o_motivo_da_falha_de_criacao(monkeypatch, esperas):
    robo = _robo(DriverDeLogin(), URL_SISTEMA="https://atende/")
    monkeypatch.setattr(robo, "_criar_driver", lambda headless: robo.driver)
    monkeypatch.setattr(robo, "_encerrar_navegador", lambda: None)

    def login(*_a):
        raise robo_mod.FalhaDeLogin("certificado", "Certificado TLS do OTRS inválido (X).")

    monkeypatch.setattr(robo, "_fazer_login", login)

    resultado = robo.executar({"empresa": "OnNet", "assunto": "Troca de postes 10/11/2026 - Patos de Minas",
                               "localizacao": "x", "cidade": "Patos de Minas", "texto": "t",
                               "data": "10/11/2026", "qtd_postes": "1", "horario": "08:00"})

    assert resultado == (False, None, None)
    assert robo.motivo_falha == "Certificado TLS do OTRS inválido (X)."
    assert robo.tipo_falha == "certificado", "é o tipo que decide se vale tentar de novo"


def test_o_executor_grava_o_motivo_no_lugar_do_texto_generico(core, executor_mod, agendar,
                                                              robo, monkeypatch):
    class RoboComMotivo(robo):
        def executar(self, dados, conferir_duplicata=False):
            self.motivo_falha = "Certificado TLS do OTRS inválido (ERR_CERT_DATE_INVALID)."
            return False, None, None

    monkeypatch.setattr(executor_mod, "OTRSRobot", RoboComMotivo)
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)

    core.executar_agendamento(None, core.obter_agendamento(ag_id))

    erro = core.obter_agendamento(ag_id)["ultimo_erro"]
    assert "ERR_CERT_DATE_INVALID" in erro
    assert erro != "A automação falhou (ver log)"


def test_sem_motivo_o_executor_segue_com_o_texto_de_antes(core, agendar, robo):
    robo.desfecho = (False, None, None)
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)

    core.executar_agendamento(None, core.obter_agendamento(ag_id))

    assert core.obter_agendamento(ag_id)["ultimo_erro"] == "A automação falhou (ver log)"


def test_a_consulta_de_status_guarda_o_motivo_e_continua_adiando(monkeypatch, esperas):
    robo = _robo_de_consulta(monkeypatch, DriverDeConsulta())

    def login(*_a):
        raise robo_mod.FalhaDeLogin("certificado", "Certificado TLS do OTRS inválido (X).")

    monkeypatch.setattr(robo, "_fazer_login", login)

    assert robo.consultar_status_chamados(["111"]) == {}
    assert robo.motivo_falha == "Certificado TLS do OTRS inválido (X)."
    assert robo.login_recusado is True, "certificado/OTRS fora também esperam o próximo horário"
    assert robo.tipo_falha == "certificado"


# --- o print da tela --------------------------------------------------------

def test_diagnostico_grava_o_print_e_nunca_levanta(core):
    robo = _robo(DriverDeLogin())

    arquivo = robo._registrar_diagnostico_da_falha("motivo qualquer")

    assert arquivo and os.path.isfile(arquivo)
    assert os.path.dirname(arquivo) == robo_mod.FALHAS_DIR


def test_diagnostico_com_driver_quebrado_nao_piora_a_falha(core):
    class Morto:
        def __getattr__(self, nome):
            raise RuntimeError("driver morreu")

    assert _robo(Morto())._registrar_diagnostico_da_falha("x") is None


def test_diagnostico_mantem_so_os_ultimos_prints(core, monkeypatch):
    os.makedirs(robo_mod.FALHAS_DIR, exist_ok=True)
    for i in range(robo_mod.FALHAS_MANTER + 5):
        with open(os.path.join(robo_mod.FALHAS_DIR, f"falha-20260101-0000{i:02d}.png"), "wb") as f:
            f.write(b"x")

    _robo(DriverDeLogin())._registrar_diagnostico_da_falha("x")

    assert len([f for f in os.listdir(robo_mod.FALHAS_DIR) if f.endswith(".png")]) == robo_mod.FALHAS_MANTER


def test_a_url_do_diagnostico_sai_sem_a_query(core, caplog):
    d = DriverDeLogin(url="https://atende/index.pl?Action=Login;Token=segredo123")

    with caplog.at_level("WARNING"):
        _robo(d)._registrar_diagnostico_da_falha("x")

    assert "segredo123" not in caplog.text
