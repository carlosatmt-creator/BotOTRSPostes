"""Cliente do FlowISP (Uai Telecom, v1.67.0), contra uma API simulada.

As rotas e os formatos imitam o que o front do FlowISP faz (lido em
02/12/2026). O que se prova aqui são as duas regras que não podem cair: time e
tipo escolhidos pelo NOME, e nada levanta depois que a tarefa existe.
"""
import json

import pytest
import requests

import core.flowisp as fl

INFRA, TECNICA = "t-infra", "t-tecnica"
TIPO_POSTE, TIPO_POSTE_GLOBAL = "tp-poste", "tp-poste-global"
DOUGLAS, CARLOS, OUTRO = "u-douglas", "u-carlos", "u-de-fora"


class Resp:
    def __init__(self, status=200, corpo=None):
        self.status_code = status
        self._corpo = corpo
        self.content = b"" if corpo is None else json.dumps(corpo).encode()
        self.text = self.content.decode()

    def json(self):
        if self._corpo is None:
            raise ValueError("sem corpo")
        return self._corpo


class SessaoFalsa:
    """Responde como o FlowISP. `falhas[(metodo, rota)]` troca a resposta por
    um status ou por uma exceção, para provar cada caminho de erro."""

    def __init__(self, falhas=None, corpo_login=None):
        self.chamadas = []
        self.headers = {}
        self.falhas = falhas or {}
        self.corpo_login = corpo_login
        self.fechada = False

    def close(self):
        self.fechada = True

    def request(self, metodo, url, timeout=None, **kw):
        rota = url.replace("https://flowisp.teste", "")
        self.chamadas.append((metodo, rota, kw))
        falha = self.falhas.get((metodo, rota))
        if isinstance(falha, Exception):
            raise falha
        if isinstance(falha, int):
            return Resp(falha, {"message": "falhou de propósito"})
        if (metodo, rota) == ("POST", "/auth/login"):
            return Resp(200, self.corpo_login if self.corpo_login is not None else {"ok": True})
        if (metodo, rota) == ("GET", "/teams"):
            # INFRA em segundo: escolher pela POSIÇÃO pegaria o time errado.
            return Resp(200, [{"id": TECNICA, "name": "TÉCNICA/INSTALAÇÃO"},
                              {"id": INFRA, "name": "INFRA"}])
        if (metodo, rota) == ("GET", "/sla/types"):
            assert kw.get("params") == {"teamId": INFRA}
            # O "Global" antes: um `startswith`/`in` pegaria o errado.
            return Resp(200, [{"id": TIPO_POSTE_GLOBAL, "name": "Troca de Poste Global"},
                              {"id": TIPO_POSTE, "name": "Troca de Poste"}])
        if (metodo, rota) == ("GET", f"/teams/{INFRA}/members"):
            return Resp(200, [{"id": DOUGLAS, "name": "Douglas Batista", "email": "d@x"},
                              {"id": CARLOS, "name": "Carlos Matias", "email": "c@x"}])
        if (metodo, rota) == ("POST", "/tasks"):
            return Resp(201, {"id": "tarefa-1", **kw["json"]})
        if metodo == "POST" and rota.startswith("/tasks/tarefa-1/assignees"):
            return Resp(201, {"id": "a1"})
        if (metodo, rota) == ("POST", "/attachments/upload"):
            return Resp(201, {"id": "anexo-1"})
        if (metodo, rota) == ("GET", "/tasks"):
            return Resp(200, [
                {"id": "x1", "title": "Troca A", "status": "todo", "archivedAt": None},
                {"id": "x2", "title": "Troca A", "status": "canceled", "archivedAt": None},
                {"id": "x3", "title": "Troca A", "status": "done", "archivedAt": "2026-01-01"},
                {"id": "x4", "title": "Outra", "status": "todo", "archivedAt": None},
            ])
        return Resp(404, {"message": f"rota inesperada {metodo} {rota}"})

    def rotas(self):
        return [(m, r) for m, r, _ in self.chamadas]

    def corpo(self, metodo, rota):
        return next(kw for m, r, kw in self.chamadas if (m, r) == (metodo, rota))


def _cliente(sessao, email="carlos@uai", senha="segredo"):
    return fl.ClienteFlowISP("https://flowisp.teste/", email, senha, sessao=sessao)


@pytest.fixture
def foto(tmp_path):
    caminho = tmp_path / "poste.jpg"
    caminho.write_bytes(b"\xff\xd8\xff foto")
    return str(caminho)


# ------------------------------------------------------------------ caminho feliz
def test_cria_tarefa_com_time_tipo_e_responsaveis_pelo_nome(foto):
    s = SessaoFalsa()
    res = _cliente(s).criar_tarefa("Troca de Postes 15/12/2026 - Patos", "corpo", "15/12/2026",
                                   [DOUGLAS, CARLOS], [foto])
    assert res == {"id": "tarefa-1", "titulo": "Troca de Postes 15/12/2026 - Patos", "avisos": []}

    corpo = s.corpo("POST", "/tasks")["json"]
    assert corpo == {"title": "Troca de Postes 15/12/2026 - Patos", "description": "corpo",
                     "teamId": INFRA, "typeId": TIPO_POSTE, "priority": "normal",
                     "dueDate": "2026-12-15", "source": "internal"}
    assert "projectId" not in corpo, "sem projeto"
    responsaveis = [kw["json"]["userId"] for m, r, kw in s.chamadas
                    if r == "/tasks/tarefa-1/assignees"]
    assert responsaveis == [DOUGLAS, CARLOS]
    upload = s.corpo("POST", "/attachments/upload")
    assert upload["params"] == {"taskId": "tarefa-1"}
    assert upload["files"]["file"][0] == "poste.jpg"


def test_login_vai_com_email_e_password_uma_vez(foto):
    s = SessaoFalsa()
    _cliente(s).criar_tarefa("Titulo ok", "c", "15/12/2026", [DOUGLAS], [])
    assert s.rotas().count(("POST", "/auth/login")) == 1
    assert s.corpo("POST", "/auth/login")["json"] == {"email": "carlos@uai", "password": "segredo"}


def test_token_no_corpo_do_login_vira_cabecalho():
    s = SessaoFalsa(corpo_login={"accessToken": "abc"})
    _cliente(s).entrar()
    assert s.headers["Authorization"] == "Bearer abc"


def test_with_fecha_a_sessao():
    s = SessaoFalsa()
    with _cliente(s):
        pass
    assert s.fechada


# ------------------------------------------------------------------ antes de criar
def test_sem_responsavel_nem_chama_a_api():
    s = SessaoFalsa()
    with pytest.raises(fl.ErroFlowISP, match="responsável"):
        _cliente(s).criar_tarefa("Titulo ok", "c", "15/12/2026", [])
    assert s.chamadas == []


def test_responsavel_fora_do_time_e_recusado_antes_de_criar():
    s = SessaoFalsa()
    with pytest.raises(fl.ErroFlowISP, match="fora do time"):
        _cliente(s).criar_tarefa("Titulo ok", "c", "15/12/2026", [DOUGLAS, OUTRO])
    assert ("POST", "/tasks") not in s.rotas(), "tarefa sem dono não pode nascer"


def test_time_ou_tipo_inexistente_e_erro_com_o_nome():
    s = SessaoFalsa()
    with pytest.raises(fl.ErroFlowISP, match="'REDES'"):
        _cliente(s).criar_tarefa("Titulo ok", "c", "15/12/2026", [DOUGLAS], time="REDES")
    with pytest.raises(fl.ErroFlowISP, match="'Troca de Postes'"):
        _cliente(SessaoFalsa()).criar_tarefa("Titulo ok", "c", "15/12/2026", [DOUGLAS],
                                             tipo="Troca de Postes")


def test_sem_credenciais_nem_tenta_entrar():
    s = SessaoFalsa()
    with pytest.raises(fl.LoginRecusado, match="Configurações"):
        _cliente(s, email="", senha="").entrar()
    assert s.chamadas == []


@pytest.mark.parametrize("status, trecho", [(401, "e-mail ou a senha"), (404, "404")])
def test_login_recusado_diz_o_motivo(status, trecho):
    """404 é a rota de login diferente da esperada — o único ponto do contrato
    não visto; a mensagem precisa dizer isso, não "senha errada"."""
    s = SessaoFalsa(falhas={("POST", "/auth/login"): status})
    with pytest.raises(fl.LoginRecusado, match=trecho):
        _cliente(s).entrar()


# ------------------------------------------------------------------ o POST que cria
@pytest.mark.parametrize("falha", [requests.Timeout("lento"), requests.ConnectionError("caiu"), 502])
def test_post_sem_resposta_ou_5xx_e_talvez_criou(falha):
    s = SessaoFalsa(falhas={("POST", "/tasks"): falha})
    with pytest.raises(fl.TalvezCriou, match="confira no FlowISP"):
        _cliente(s).criar_tarefa("Titulo ok", "c", "15/12/2026", [DOUGLAS])


def test_post_recusado_4xx_e_erro_comum_reabrir_e_seguro():
    s = SessaoFalsa(falhas={("POST", "/tasks"): 400})
    with pytest.raises(fl.ErroFlowISP) as e:
        _cliente(s).criar_tarefa("Titulo ok", "c", "15/12/2026", [DOUGLAS])
    assert not isinstance(e.value, fl.TalvezCriou)


def test_talvez_criou_nao_e_erro_comum():
    """Quem trata "reabrir é seguro" (`except ErroFlowISP`) não pode pegar este."""
    assert not issubclass(fl.TalvezCriou, fl.ErroFlowISP)


# ------------------------------------------------------------------ depois de criar
def test_depois_de_criar_nada_levanta(foto):
    s = SessaoFalsa(falhas={("POST", "/tasks/tarefa-1/assignees"): 500,
                            ("POST", "/attachments/upload"): requests.Timeout("lento")})
    res = _cliente(s).criar_tarefa("Titulo ok", "c", "15/12/2026", [DOUGLAS], [foto])
    assert res["id"] == "tarefa-1"
    assert len(res["avisos"]) == 2
    assert "responsável" in res["avisos"][0] and "anexo poste.jpg" in res["avisos"][1]


def test_anexo_que_sumiu_do_disco_vira_aviso(tmp_path):
    s = SessaoFalsa()
    res = _cliente(s).criar_tarefa("Titulo ok", "c", "15/12/2026", [DOUGLAS],
                                   [str(tmp_path / "nao-existe.jpg")])
    assert res["id"] == "tarefa-1" and "nao-existe.jpg" in res["avisos"][0]


# ------------------------------------------------------------------ apoio
def test_membros_e_tarefas_com_titulo():
    c = _cliente(SessaoFalsa())
    assert c.membros(INFRA) == [{"id": DOUGLAS, "nome": "Douglas Batista"},
                                {"id": CARLOS, "nome": "Carlos Matias"}]
    assert c.tarefas_com_titulo(" Troca A ") == ["x1"], "arquivada e cancelada não contam"


def test_prazo_iso():
    assert fl.prazo_iso("05/01/2027") == "2027-01-05"
    with pytest.raises(ValueError):
        fl.prazo_iso("2027-01-05")


# ------------------------------------------------------------------ responsáveis (fase 2)
class ConfigFalsa(dict):
    def get(self, chave, padrao=None):
        return super().get(chave, padrao)


def _config(email="carlos@uai"):
    return ConfigFalsa(FLOWISP_URL="https://flowisp.teste", FLOWISP_EMAIL=email,
                       FLOWISP_SENHA="segredo")


@pytest.fixture
def sem_cache():
    fl.limpar_cache_de_responsaveis()
    yield
    fl.limpar_cache_de_responsaveis()


def test_responsaveis_trazem_o_padrao_marcado_pelo_nome(sem_cache):
    r = fl.responsaveis_do_time(_config(), sessao=SessaoFalsa())
    assert r == {"time": "INFRA",
                 "responsaveis": [{"id": DOUGLAS, "nome": "Douglas Batista"},
                                  {"id": CARLOS, "nome": "Carlos Matias"}],
                 "padrao": [DOUGLAS]}


def test_responsaveis_ficam_em_cache_ate_expirar(sem_cache):
    """Sem o cache, cada formulário aberto seria um login com a conta do dono."""
    relogio = [1000.0]
    fl.responsaveis_do_time(_config(), sessao=SessaoFalsa(), agora=lambda: relogio[0])
    s = SessaoFalsa()
    relogio[0] += fl.CACHE_RESPONSAVEIS_S - 1
    fl.responsaveis_do_time(_config(), sessao=s, agora=lambda: relogio[0])
    assert s.chamadas == [], "dentro da validade não pode entrar de novo"
    relogio[0] += 2
    fl.responsaveis_do_time(_config(), sessao=s, agora=lambda: relogio[0])
    assert ("POST", "/auth/login") in s.rotas(), "vencido, relê"


def test_conta_trocada_nao_herda_a_lista_da_antiga(sem_cache):
    fl.responsaveis_do_time(_config("a@uai"), sessao=SessaoFalsa())
    s = SessaoFalsa()
    fl.responsaveis_do_time(_config("b@uai"), sessao=s)
    assert s.chamadas, "outra conta pode enxergar outro time"
    fl.limpar_cache_de_responsaveis()
    s = SessaoFalsa()
    fl.responsaveis_do_time(_config("b@uai"), sessao=s)
    assert s.chamadas, "limpar o cache obriga a reler"


def test_erro_nao_fica_guardado(sem_cache):
    with pytest.raises(fl.LoginRecusado):
        fl.responsaveis_do_time(_config(),
                                sessao=SessaoFalsa(falhas={("POST", "/auth/login"): 401}))
    s = SessaoFalsa()
    fl.responsaveis_do_time(_config(), sessao=s)
    assert s.chamadas, "uma senha corrigida tem de valer na próxima abertura"
