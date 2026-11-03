# -*- coding: utf-8 -*-
"""O compose da Evolution GO na VPS — o canal de aviso por WhatsApp.

Ele entrou no repositório em 11/10/2026 porque o OTRS é seu único consumidor e
porque o arranjo anterior era "configuração que só existe numa máquina". Os
testes aqui cobrem o que, se regredir, falha em silêncio — que é a assinatura
de todo problema deste canal: o chamado abre do mesmo jeito, e ninguém avisa.
"""
import io
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
COMPOSE = RAIZ / "docker-compose.evolution-vps.yml"
FONTE = io.open(COMPOSE, encoding="utf-8").read()


def _linhas_de(chave):
    return [l.strip() for l in FONTE.split("\n")
            if re.match(r"^\s*%s:" % re.escape(chave), l)]


def test_as_imagens_tem_tag_fixa():
    """`:latest` num canal de aviso é troca de binário sem ninguém pedir.

    No ZimaOS a Evolution rodava `:latest`, que naquele momento apontava para a
    0.7.2. Uma publicação do upstream trocaria o binário no restart seguinte —
    e o restart seguinte costuma ser o de uma queda, que é quando menos se quer
    uma variável nova. Mesma disciplina já aplicada à otrsbot/py311-chromium.
    """
    imagens = [l.split("image:", 1)[1].strip() for l in _linhas_de("image")]
    assert imagens, "não achei nenhuma linha image:"
    for img in imagens:
        assert not img.endswith(":latest"), "%s está em :latest" % img
        assert ":" in img.rsplit("/", 1)[-1], "%s está sem tag nenhuma" % img


def test_imagem_construida_aqui_nunca_e_baixada():
    """`otrsbot/` é binário nosso, construído na VPS (item 6 do topo).

    Sem `pull_policy: never`, faltar a imagem vira tentativa de baixar do Hub
    uma tag que não existe lá — ou, pior, uma que alguém publique com o mesmo
    nome. E o patch que a gera tem de estar no repositório: o PR do upstream
    pode ser reescrito ou apagado, e reconstruir viraria arqueologia.
    """
    servicos = re.split(r"\n    (?=[\w-]+:\n)", FONTE[FONTE.index("services:"):FONTE.index("\nnetworks:")])
    proprias = [s for s in servicos if re.search(r"^\s+image:\s*otrsbot/", s, re.M)]
    assert proprias, "nenhum serviço usa imagem otrsbot/ — o teste ficou sem objeto"
    for bloco in proprias:
        assert re.search(r"^\s+pull_policy:\s*never\s*$", bloco, re.M), (
            "imagem construída localmente sem pull_policy: never:\n%s" % bloco[:200])
    patches = re.findall(r"docker/evolution-go/[\w.-]+\.diff", FONTE)
    assert patches, "o compose não diz mais de que patch a imagem sai"
    for patch in patches:
        assert (RAIZ / patch).is_file(), "o compose cita %s, que não existe" % patch


def test_o_idle_session_timeout_esta_declarado():
    """Sem ele, todo envio morre com ReadTimeout em ~9 dias.

    A Evolution vaza conexão de Postgres a cada reconexão (bug upstream) e
    entope o `max_connections`. No ZimaOS a mitigação era um `ALTER SYSTEM`
    gravado no `postgresql.auto.conf` DENTRO do diretório de dados: invisível
    para quem lesse o compose, e perdida em qualquer reinicialização do banco —
    que é justamente o que a migração faz, porque os dados vêm por dump lógico.

    O modo de falha é cruel: funciona por uma semana e meia, e então o canal
    que avisa para de avisar. Nada no OTRS acusa, porque o WhatsApp é
    best-effort e o chamado continua abrindo.
    """
    assert re.search(r"idle_session_timeout=\d+\w*", FONTE), (
        "o idle_session_timeout saiu do command do Postgres; sem ele o "
        "max_connections entope em ~9 dias e todo envio morre"
    )


@pytest.mark.parametrize("marca", ["GLOBAL_API_KEY", "POSTGRES_PASSWORD",
                                   "POSTGRES_AUTH_DB", "POSTGRES_USERS_DB"])
def test_nenhum_segredo_tem_valor_neste_arquivo(marca):
    """O arquivo é versionado; segredo aqui é segredo publicado.

    As duas URLs de conexão entram na lista porque EMBUTEM a senha
    (`postgresql://evogo:<senha>@postgres:5432/...`) — foi exatamente assim que
    a senha do ZimaOS escapou de uma máscara de leitura que cobria só
    `POSTGRES_PASSWORD`. Chave com valor aqui tem que ser pega na revisão, não
    no vazamento.
    """
    atribuicoes = [l for l in FONTE.split("\n")
                   if re.match(r"^\s*%s\s*:\s*\S" % marca, l)]
    assert not atribuicoes, (
        "%s aparece com valor no compose versionado: %s. Ele pertence ao "
        "env_file fora do git." % (marca, atribuicoes)
    )


def test_os_segredos_vem_de_env_file_fora_do_repositorio():
    """O env_file tem que estar fora da árvore do projeto, não só fora do git.

    Caminho relativo acabaria dentro do repositório, onde um `git add -A`
    distraído o alcança. Mesmo padrão já usado pelo cloudflared-otrs.env.
    """
    arquivos = re.findall(r"^\s*-\s*(/\S+\.env)\s*$", FONTE, re.M)
    assert arquivos, "nenhum env_file absoluto declarado"
    for caminho in arquivos:
        assert caminho.startswith("/home/ubuntu/"), (
            "%s não está no diretório do usuário da VPS" % caminho)
        assert "otrs-bot" not in caminho, (
            "%s está dentro da árvore do projeto, que é bind mount do /app" % caminho)


def test_o_banco_da_evolution_nao_fica_na_rede_do_otrs():
    """O OTRS não tem nada que fazer no banco da Evolution.

    A Evolution entra em DUAS redes (a própria e a do OTRS, para o executor
    alcançá-la por nome). O Postgres fica só na própria — se ele entrasse na
    rede compartilhada, qualquer container do OTRS passaria a alcançar o banco
    que guarda a sessão do WhatsApp.
    """
    bloco_pg = FONTE[FONTE.index("    postgres:"):FONTE.index("    evolution-go:")]
    redes = re.search(r"networks:\s*\[([^\]]*)\]", bloco_pg)
    assert redes, "o Postgres não declara networks:"
    assert "otrs" not in redes.group(1), (
        "o Postgres da Evolution entrou na rede do OTRS: %s" % redes.group(1))


def test_subir_o_container_nao_conecta_o_whatsapp():
    """Duas instâncias com a mesma sessão = o WhatsApp derruba uma.

    É o gêmeo do risco dos dois executores. `CONNECT_ON_STARTUP: "false"` é o
    que separa "o container está de pé" de "ele agarrou a sessão", e é o que
    torna o corte um passo explícito em vez de uma corrida.
    """
    # Ancorado no INÍCIO da linha indentada, não em qualquer ocorrência: o
    # comentário do topo deste compose cita a mesma chave, e um regex solto
    # casaria com a PROSA — o teste passaria com o valor trocado para "true".
    # Foi a mutação que revelou isso.
    assert re.search(r'^\s+CONNECT_ON_STARTUP:\s*"false"\s*$', FONTE, re.M), (
        "CONNECT_ON_STARTUP deixou de ser false: subir o container passaria a "
        "disputar a sessão com a instância que ainda estiver no ar"
    )
