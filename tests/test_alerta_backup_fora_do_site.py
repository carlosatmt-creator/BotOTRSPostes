# -*- coding: utf-8 -*-
"""O aviso de vida da cópia de backup fora do site.

Era o último ponto de perda silenciosa do sistema. O `/api/saude` mede a idade
do backup **local** da VPS — o marcador que o container `otrs_backup` escreve
em `logs/`. A cópia puxada para o HDD-Storage do ZimaOS tem o seu próprio
marcador, e ninguém o lia: se aquela máquina caísse ou o `rsync` quebrasse, a
cópia fora do site parava em silêncio e a descoberta aconteceria no dia em que
ela fosse necessária.

O conserto é detecção por **ausência**: o `pull_backup_vps.sh` avisa o Kuma a
cada cópia verificada, e sem aviso dentro de 30h o Kuma acusa. Os testes aqui
guardam o que torna esse aviso honesto — avisar na hora errada é pior que não
avisar, porque vira carimbo de qualidade que o monitor não tem.
"""
import io
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PULL = io.open(RAIZ / "scripts" / "pull_backup_vps.sh", encoding="utf-8").read()
MONITORES = io.open(RAIZ / "scripts" / "kuma_monitores.py", encoding="utf-8").read()


def _codigo(fonte, comentario="#"):
    return "\n".join(l for l in fonte.split("\n")
                     if not l.lstrip().startswith(comentario))


# ---------------------------------------------------------------------------
# O aviso só vale para a cópia VERIFICADA
# ---------------------------------------------------------------------------
def test_o_aviso_sai_so_no_desfecho_verificado():
    """O script tem TRÊS desfechos, e só um deles autoriza avisar.

    `0` é cópia conferida; `1` é arquivo com integridade RUIM; qualquer outro é
    "não consegui verificar". Avisar em qualquer um dos dois últimos
    transformaria o monitor verde num carimbo de qualidade que ele não tem — e
    o operador leria "backup em dia" sobre um arquivo corrompido.
    """
    codigo = _codigo(PULL)
    chamadas = [l.strip() for l in codigo.split("\n") if "avisar_kuma" in l
                and "avisar_kuma()" not in l]
    assert len(chamadas) == 1, (
        "esperava UMA chamada a avisar_kuma, achei %d: %s" % (len(chamadas), chamadas))
    assert chamadas[0].startswith("0)"), (
        "a chamada não está no desfecho 0 (cópia conferida): %r" % chamadas[0])


def test_o_aviso_e_best_effort():
    """Backup feito e não avisado é muito melhor que backup não feito.

    Se o Kuma estiver fora do ar, se a URL não estiver instalada ou se vier
    404, a rodada tem de seguir. O inverso seria trocar o dado pelo aviso
    sobre o dado — e o `rsync` já terminou quando isto roda.
    """
    corpo = PULL[PULL.index("avisar_kuma() {"):]
    corpo = corpo[:corpo.index("\n}")]
    # O script roda com `set -eu`: um `curl` solto que falhe ABORTA a rodada
    # inteira, depois de o rsync já ter terminado. É o `if` que o segura.
    assert "if curl" in corpo, (
        "o curl saiu do `if`: com `set -eu` a falha dele derruba a rodada")

    # As duas saídas antecipadas são exigidas NOMINALMENTE, e não por
    # alternativa frouxa. A versão anterior deste teste aceitava
    # `|| return 0` OU `|| true`, e a mutação que trocava um pelo outro
    # passava verde — teste que aceita duas formas não exige nenhuma.
    for guarda in (r'\[ -r "\$PUSH_URL_ARQ" \] \|\| return 0',
                   r'\[ -n "\$URL" \] \|\| return 0'):
        assert re.search(guarda, corpo), (
            "falta a saída antecipada %r: sem ela o curl é chamado com "
            "argumento vazio e a rodada registra um erro que não existe"
            % guarda)


def test_a_url_de_push_nunca_entra_no_log():
    """A URL carrega o token; log rotaciona, mas é lido e copiado.

    O erro aqui é discreto: um `log "falhei em $URL"` parece diagnóstico útil e
    publica a credencial em texto puro num arquivo que qualquer um que olhe o
    servidor lê.
    """
    corpo = PULL[PULL.index("avisar_kuma() {"):]
    corpo = corpo[:corpo.index("\n}")]
    for linha in corpo.split("\n"):
        if linha.strip().startswith("log "):
            assert "$URL" not in linha and "$PUSH_URL" not in linha, (
                "a URL de push aparece numa linha de log: %r" % linha.strip())


def test_a_url_vem_de_arquivo_fora_do_repositorio():
    """Token em arquivo versionado é token publicado.

    O caminho padrão fica no disco dos backups, junto do que ele guarda — e
    fora da árvore do projeto, que é bind mount e vai inteira para o servidor.
    """
    assert "OTRS_PUSH_URL_ARQ" in PULL, "o caminho precisa ser configurável"
    padrao = re.search(r'PUSH_URL_ARQ="\$\{OTRS_PUSH_URL_ARQ:-([^}]+)\}"', PULL)
    assert padrao, "não achei o padrão de PUSH_URL_ARQ"
    assert not padrao.group(1).startswith("/scripts"), (
        "o padrão aponta para dentro do diretório versionado: %s" % padrao.group(1))


# ---------------------------------------------------------------------------
# O monitor declarado
# ---------------------------------------------------------------------------
def test_o_monitor_do_backup_esta_declarado_como_push():
    """`http` perguntaria a um serviço se ele responde. Não é a pergunta.

    O que se quer saber é se o PULL aconteceu e passou na verificação — e só o
    próprio script sabe disso. Um check de porta ficaria verde com o container
    vivo e o rsync parado há uma semana.
    """
    assert '"type": "push"' in MONITORES, "o monitor do backup não é do tipo push"
    bloco = MONITORES[MONITORES.index("Backup da VPS"):]
    bloco = bloco[:bloco.index("]")]
    intervalo = re.search(r'"interval":\s*(\d+)', bloco)
    assert intervalo, "o monitor push não declara intervalo"
    horas = int(intervalo.group(1)) / 3600
    assert 25 <= horas <= 48, (
        "intervalo de %.0fh: o ciclo do pull é 24h, então abaixo disso alarma "
        "por atraso normal e muito acima deixa de avisar a tempo" % horas)


def test_a_evolution_saiu_da_lista_de_monitores():
    """Ela migrou para a VPS em 11/10/2026; os containers daqui estão parados.

    Recriar o monitor apontando para a 4100 do ZimaOS seria a terceira vez que
    este projeto cria um monitor para endereço morto — depois do #4 e do #10,
    os dois apagados por acumularem vermelho com Telegram anexado. Monitor que
    sempre toca ensina a equipe a ignorar o canal que avisaria de verdade.
    """
    bloco = MONITORES[MONITORES.index("MONITORES = ["):]
    bloco = _codigo(bloco[:bloco.index("\n]")])
    assert "Evolution" not in bloco, (
        "a Evolution voltou para a lista de monitores do ZimaOS, onde ela não "
        "roda mais")


def test_a_url_de_push_nao_e_impressa_na_tela():
    """Ela só pode ir para arquivo — tela vira transcript, e transcript vaza.

    Já aconteceu nesta sessão: uma senha de Postgres escapou porque a máscara
    de leitura cobria a chave e não a URL de conexão que a embutia.
    """
    codigo = _codigo(MONITORES)
    for linha in codigo.split("\n"):
        if "print(" in linha:
            assert "pushToken" not in linha and "/api/push/" not in linha, (
                "a URL ou o token de push aparecem num print: %r" % linha.strip())
    assert "--push-url-para" in MONITORES, "falta o destino de arquivo para a URL"
