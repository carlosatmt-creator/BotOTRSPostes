"""A suíte não pode encostar em dado de produção — e isto TESTA a fixture.

O `conftest.py` redireciona, um a um, os caminhos que o `core/` escreve. A
lista é escrita à mão, e a falha dela é silenciosa por natureza: quem esquece
de acrescentar a constante nova não vê nada quebrar. O teste passa, verde, e o
que ele grava vai para o `logs/` de verdade — o MESMO diretório do bind mount
de produção, onde moram o `historico.db` e os arquivos de coordenação entre os
três containers.

Foi exatamente o que aconteceu com `PROGRESSO_STATUS_FILE`: entrou no
`core/executor.py` sem entrar na lista, e a suíte passou a deixar
`logs/.progresso_status.json` com `{lixo` dentro (do teste do arquivo
corrompido) além de APAGAR, num outro teste, o arquivo que o executor pudesse
estar usando naquele instante.

Este arquivo fecha a lacuna pelo outro lado: varre o `core/` procurando
constante de caminho e exige que ela esteja isolada quando a fixture está
ativa. Constante nova em `core/` sem entrada em `_CAMINHOS` reprova aqui, na
hora, com o nome dela na mensagem.
"""
import importlib
import os
import pkgutil
import re

import core as core_pkg

# Nomes que, por convenção, guardam caminho de arquivo/diretório no `core/`.
_PARECE_CAMINHO = re.compile(r"(_FILE|_PATH|_DIR|MARCADOR)$")

# Caminhos que APONTAM para o projeto real de propósito, e podem:
#
# - BASE_DIR/LOG_DIR são as raízes de onde os outros são derivados. `BASE_DIR` a
#   fixture já redireciona (é onde o ConfigManager acha o `.env`); `LOG_DIR` é
#   calculado no import e continua REAL, e esta exceção é a única do arquivo que
#   deixa risco em pé: `configurar_logging()` e `limpar_logs_antigos()` usam
#   `LOG_DIR` inline (não por constante derivada), e o segundo APAGA o que tem
#   mais de 30 dias. Nenhum teste que chama `configurar_logging()` pode ficar
#   sem `monkeypatch.setattr(config, "LOG_DIR", ...)` — isto aqui não pega.
# - VERSAO_PATH e CHANGELOG_PATH são somente LEITURA (o `VERSION` e o
#   `CHANGELOG.md` versionados). Ler o arquivo real é o comportamento correto.
_PODEM_SER_REAIS = {"BASE_DIR", "LOG_DIR", "VERSAO_PATH", "CHANGELOG_PATH"}


def _constantes_de_caminho():
    """(módulo, nome, valor) de tudo que parece caminho no `core/`."""
    achados = []
    for info in pkgutil.iter_modules(core_pkg.__path__):
        modulo = importlib.import_module(f"core.{info.name}")
        for nome in dir(modulo):
            if not _PARECE_CAMINHO.search(nome) or nome in _PODEM_SER_REAIS:
                continue
            valor = getattr(modulo, nome)
            if isinstance(valor, str) and valor:
                achados.append((f"core.{info.name}", nome, valor))
    return achados


def test_a_varredura_encontra_o_que_deve_encontrar():
    """Sem isto, um erro na varredura faria o teste abaixo passar vazio.

    Um teste que percorre uma lista construída por reflexão vale o que vale a
    lista: se o regex ou o `iter_modules` deixarem de achar qualquer coisa, o
    `for` roda zero vezes e o verde não significa nada.
    """
    nomes = {nome for _, nome, _ in _constantes_de_caminho()}
    assert {"HISTORICO_DB_PATH", "PEDIDO_STATUS_FILE", "PROGRESSO_STATUS_FILE",
            "TEMP_UPLOADS_DIR", "HEARTBEAT_FILE"} <= nomes, \
        f"a varredura perdeu constantes conhecidas; achou {sorted(nomes)}"


def test_nenhum_estado_em_disco_do_core_escapa_para_o_projeto_real(core, tmp_path):
    """A regra do CLAUDE.md, verificada em vez de confiada.

    Com a fixture ativa, NENHUMA constante de caminho do `core/` pode continuar
    apontando para dentro da pasta do projeto: ou está sob o `tmp_path` do
    teste, ou é uma das exceções de leitura declaradas acima.
    """
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    escaparam = []
    for modulo, nome, valor in _constantes_de_caminho():
        if str(tmp_path) in valor:
            continue
        if os.path.abspath(valor).startswith(os.path.abspath(raiz)):
            escaparam.append(f"{modulo}.{nome} = {valor}")

    assert not escaparam, (
        "estas constantes escrevem no projeto REAL durante a suíte; acrescente cada "
        "uma em `_CAMINHOS` (tests/conftest.py):\n  " + "\n  ".join(escaparam)
    )


def test_o_banco_de_producao_nunca_e_o_alvo_da_suite(core, banco_mod):
    """A trava mais explícita que existe: o `logs/historico.db` tem dados reais.

    A fixture já garante o redirecionamento, mas a afirmação vale escrita: é o
    arquivo cuja perda não tem conserto — chamado aberto, agendamento e
    notificação não estão no GitHub.
    """
    logs_reais = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs")
    alvo = os.path.abspath(banco_mod.HISTORICO_DB_PATH)
    assert not alvo.startswith(os.path.abspath(logs_reais)), \
        f"a suíte estava prestes a escrever no banco de produção: {alvo}"
