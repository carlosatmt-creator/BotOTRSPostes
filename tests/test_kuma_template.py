"""O guarda que impede o `kuma_template.py` de sobrescrever a notificação errada.

POR QUE ISTO EXISTE
Até 10/10/2026 o script confiava num comentário: "só existe uma notificação
neste servidor". Era verdade no ZimaOS e falso em qualquer outro lugar. No Kuma
da VPS ARM há TRÊS notificações do Telegram, todas para o mesmo chat, e o id 1
lá é o "Alerta Roteador PMS01" — rodar `aplicar` com o padrão sobrescreveria o
template do alerta do ROTEADOR com o do OTRS.

E a conferência que o script já fazia não pegaria: ela prova que o template foi
gravado e que os segredos sobreviveram, nunca que o ALVO era o certo. O estrago
é duplo e silencioso — o alerta do roteador passa a explicar causas de 503 que
não são dele, e o do OTRS continua sem template. Ninguém descobre até o dia em
que um dos dois dispara, que é o dia em que a mensagem mais importa.

Estes testes rodam sem rede e sem Kuma: `conferir_alvo` recebe o objeto que
representa o servidor, então basta um dublê com a lista de notificações.
"""
import importlib.util
import pathlib
import re
import sys

import pytest

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def _carregar(monkeypatch, **env):
    """Importa o script com o ambiente que decide o comportamento do guarda.

    Importado por caminho, e não por `import scripts.kuma_template`: o módulo lê
    as variáveis de ambiente no CORPO (NOTIFICACAO_ID, NOTIFICACAO_NOME), então
    cada caso precisa de uma importação limpa, com o ambiente já valendo.
    """
    for chave in ("KUMA_NOTIFICACAO_ID", "KUMA_NOTIFICACAO_NOME", "KUMA_URL"):
        monkeypatch.delenv(chave, raising=False)
    for chave, valor in env.items():
        monkeypatch.setenv(chave, valor)

    spec = importlib.util.spec_from_file_location(
        "kuma_template_sob_teste", RAIZ / "scripts" / "kuma_template.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    except SystemExit as e:
        pytest.skip(f"dependência do script ausente neste ambiente: {e}")
    return mod


class KumaFalso:
    """Só o que o guarda olha: o dicionário de notificações do servidor."""

    def __init__(self, notificacoes):
        self.notificacoes = notificacoes


def _alvo(id_, nome):
    return {"id": id_, "name": nome}


# --------------------------------------------------------------------------
# Sem KUMA_NOTIFICACAO_NOME: a premissa "só existe uma" vira pré-condição
# --------------------------------------------------------------------------
def test_uma_notificacao_so_segue_em_frente(monkeypatch):
    """O atalho do "só há uma" continua existindo, mas só com o nome ESVAZIADO.

    Desde 11/10/2026 `KUMA_NOTIFICACAO_NOME` tem padrão, então este ramo deixou
    de ser alcançável sem intenção — e por isso o teste esvazia a variável em
    vez de omiti-la. A mudança não é de gosto: o atalho vale "uma notificação
    significa que não há ambiguidade", o que só é verdade dentro do servidor
    certo. Depois do corte, o Kuma do ZimaOS (que não vigia mais o OTRS e ainda
    serve Evolution GO e FiberCheck) passou a ter exatamente uma.
    """
    mod = _carregar(monkeypatch, KUMA_NOTIFICACAO_NOME="")
    kuma = KumaFalso({1: _alvo(1, "Alerta Servidor Carlos PMS01")})

    mod.conferir_alvo(kuma, _alvo(1, "Alerta Servidor Carlos PMS01"))  # não levanta


def test_varias_notificacoes_sem_nome_esperado_RECUSA(monkeypatch):
    """Sem saber qual é a do OTRS, não grava. Com o nome esvaziado de propósito."""
    mod = _carregar(monkeypatch, KUMA_NOTIFICACAO_NOME="")
    kuma = KumaFalso({
        1: _alvo(1, "Alerta Roteador PMS01"),
        2: _alvo(2, "Alerta Servidor Carlos PMS01"),
        3: _alvo(3, "Alerta Portão GateKeeper"),
    })

    with pytest.raises(SystemExit) as e:
        mod.conferir_alvo(kuma, _alvo(1, "Alerta Roteador PMS01"))

    msg = str(e.value)
    assert "RECUSADO" in msg
    assert "Nada foi gravado" in msg, "quem lê o erro precisa saber que o Kuma está intacto"
    assert "Alerta Roteador PMS01" in msg, "a mensagem tem que nomear o que ia ser sobrescrito"
    assert "Alerta Portão GateKeeper" in msg, "e listar as outras, para o operador escolher"


# --------------------------------------------------------------------------
# Com KUMA_NOTIFICACAO_NOME: o nome CONFIRMA (nunca seleciona)
# --------------------------------------------------------------------------
def test_nome_que_bate_segue_em_frente(monkeypatch):
    mod = _carregar(monkeypatch, KUMA_NOTIFICACAO_ID="4",
                    KUMA_NOTIFICACAO_NOME="Alerta OTRS Postes")
    kuma = KumaFalso({1: _alvo(1, "Alerta Roteador PMS01"),
                      4: _alvo(4, "Alerta OTRS Postes")})

    mod.conferir_alvo(kuma, _alvo(4, "Alerta OTRS Postes"))  # não levanta


def test_nome_que_NAO_bate_recusa_mesmo_com_id_explicito(monkeypatch):
    """O id foi digitado à mão e está errado — é exatamente quando o nome salva.

    Sem isto, um dedo trocado no id grava o template do OTRS em cima do alerta
    do portão, e a conferência pós-gravação diria 'tudo certo'.
    """
    mod = _carregar(monkeypatch, KUMA_NOTIFICACAO_ID="3",
                    KUMA_NOTIFICACAO_NOME="Alerta OTRS Postes")
    kuma = KumaFalso({3: _alvo(3, "Alerta Portão GateKeeper")})

    with pytest.raises(SystemExit) as e:
        mod.conferir_alvo(kuma, _alvo(3, "Alerta Portão GateKeeper"))

    msg = str(e.value)
    assert "Alerta Portão GateKeeper" in msg and "Alerta OTRS Postes" in msg, \
        "a mensagem precisa mostrar o que achou E o que esperava"
    assert "Nada foi gravado" in msg


def test_nome_esperado_vale_mesmo_havendo_uma_so(monkeypatch):
    """A confirmação por nome nao pode ser enfraquecida pelo atalho do 'so uma'.

    Se o operador se deu ao trabalho de dizer qual nome espera, discordancia e
    recusa — mesmo no servidor de uma notificacao so.
    """
    mod = _carregar(monkeypatch, KUMA_NOTIFICACAO_NOME="Alerta OTRS Postes")
    kuma = KumaFalso({1: _alvo(1, "Outra Coisa Qualquer")})

    with pytest.raises(SystemExit):
        mod.conferir_alvo(kuma, _alvo(1, "Outra Coisa Qualquer"))


def test_notificacao_sem_nome_nao_quebra_o_guarda(monkeypatch):
    """Campo ausente nao pode virar TypeError no meio da checagem de seguranca."""
    mod = _carregar(monkeypatch, KUMA_NOTIFICACAO_NOME="")
    kuma = KumaFalso({1: {"id": 1}, 2: {"id": 2}})

    with pytest.raises(SystemExit) as e:
        mod.conferir_alvo(kuma, {"id": 1})

    assert "sem nome" in str(e.value)


# --------------------------------------------------------------------------
# O guarda precisa estar LIGADO, nao so existir
# --------------------------------------------------------------------------
def test_o_guarda_e_chamado_antes_de_gravar():
    """Teste de ORDEM NO FONTE, e nao de comportamento -- mesmo padrao que o
    `test_robo.py` usa para a checagem de fila do filho (v1.49.1).

    Os testes acima chamam `conferir_alvo` diretamente, e por isso nao provam
    nada sobre o `main`: apagar a chamada de la deixava todos eles VERDES.
    Mutacao pegou exatamente isso. Guarda que nao e chamado nao e guarda.

    Provar pelo comportamento exigiria um servidor socket.io de mentira so
    para este caso; o que precisa ser protegido e a POSICAO da chamada.
    """
    fonte = (pathlib.Path(RAIZ) / "scripts" / "kuma_template.py").read_text(encoding="utf-8")

    # A CHAMADA, nao a DEFINICAO: `find("conferir_alvo(kuma, alvo)")` casava
    # primeiro com a linha `def conferir_alvo(kuma, alvo):`, e por isso este
    # teste passava mesmo com a chamada apagada do `main`. Foi o teste seguinte
    # que expos isso -- e a mutacao, que ficara verde, agora fica vermelha.
    chamada = re.search(r"^\s+conferir_alvo\(kuma, alvo\)", fonte, re.M)
    pos_guarda = chamada.start() if chamada else -1
    pos_grava = fonte.find("kuma.salvar(")
    assert pos_guarda != -1, "o `main` nao chama mais `conferir_alvo` -- o guarda ficou solto"
    assert pos_grava != -1, "nao achei a gravacao; este teste precisa ser revisto"
    assert pos_guarda < pos_grava, (
        "`conferir_alvo` aparece DEPOIS de `kuma.salvar`: o guarda so rodaria "
        "com o template ja sobrescrito"
    )


def test_mostrar_e_diff_nao_passam_pelo_guarda():
    """Sao somente leitura, e sao o que o operador usa para DESCOBRIR qual id e
    o certo. Exigir o nome neles transformaria a ajuda em obstaculo -- e o
    operador cairia no `aplicar` as cegas, que e o oposto do objetivo."""
    fonte = (pathlib.Path(RAIZ) / "scripts" / "kuma_template.py").read_text(encoding="utf-8")

    chamada = re.search(r"^\s+conferir_alvo\(kuma, alvo\)", fonte, re.M)
    assert chamada, "o `main` nao chama mais `conferir_alvo`"
    pos_guarda = chamada.start()
    pos_mostrar = fonte.find('if acao == "mostrar":')
    pos_diff = fonte.find('if acao == "diff":')
    assert pos_mostrar < pos_guarda and pos_diff < pos_guarda, (
        "o guarda subiu acima do `mostrar`/`diff` e passou a barrar leitura"
    )


# --------------------------------------------------------------------------
# Para onde o script aponta quando ninguem diz nada
# --------------------------------------------------------------------------
def test_o_padrao_nao_aponta_para_o_kuma_do_zimaos(monkeypatch):
    """Rodar `aplicar` sem variavel nenhuma nao pode alcancar o servidor errado.

    O Kuma do ZimaOS nao vigia mais o OTRS desde o corte de 11/10/2026, mas
    continua vivo e servindo Evolution GO e FiberCheck pela sua UNICA
    notificacao. "Unica" e exatamente a condicao que libera o atalho de
    `conferir_alvo` — entao, com o endereco antigo no padrao, um `aplicar`
    distraido sobrescreveria o template de alertas que nao tem nada a ver com
    este projeto, e a conferencia pos-gravacao diria "tudo certo", porque ela
    prova que gravou e que os segredos sobreviveram, nao que o alvo era o certo.
    """
    mod = _carregar(monkeypatch)
    assert "10.10.10.10" not in mod.URL_KUMA, (
        "o padrao de KUMA_URL ainda aponta para o Kuma do ZimaOS: %s" % mod.URL_KUMA
    )


def test_o_nome_esperado_tem_padrao(monkeypatch):
    """Sem padrao de nome, o atalho do "so ha uma" volta a ser alcancavel sozinho.

    E esse atalho nao protege contra servidor errado, que e o engano que a
    migracao tornou possivel. Com nome padrao, apontar para o Kuma errado vira
    uma RECUSA com mensagem em vez de uma gravacao silenciosa no lugar errado.
    """
    mod = _carregar(monkeypatch)
    assert mod.NOTIFICACAO_NOME, "KUMA_NOTIFICACAO_NOME precisa de um padrao"
