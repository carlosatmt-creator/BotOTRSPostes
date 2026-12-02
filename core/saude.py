"""Saúde do sistema: disco, sinal de vida do executor e alerta por WhatsApp.

Existe por causa de um incidente real: um log verboso encheu o disco do
servidor até 100% e derrubou **outros serviços do mesmo host** — não só este
bot (ver `discovery-notes.md`). O teto de tamanho do log resolveu aquela
causa; isto aqui cobre a próxima, seja ela qual for.

O segundo ponto cego é o executor: se ele morrer, nenhum agendamento dispara
e **ninguém fica sabendo** — a tela continua aceitando pedidos normalmente e
eles simplesmente não saem. Por isso o executor carimba um sinal de vida a
cada ciclo, e `diagnostico()` reclama quando o carimbo envelhece.

Quem observa de fora é o `GET /saude`, que responde 503 quando há problema
para um monitor externo (Uptime Kuma) conseguir alarmar.
"""
import json
import logging
import os
import shutil
from datetime import datetime, timedelta

from core.banco import (agendamentos_a_executar, agendamentos_com_erro,
                        chamados_sem_aviso,
                        verificacao_mais_recente)
from core.arquivos import gravar_json_atomico
from core.config import FUSO_BRASIL, LOG_DIR, agora_br, automacao_pausada
from core.destinos import DESTINO_OTRS, destino_do_agendamento
from core.notificacoes import carregar_notificacoes, numero_whatsapp_valido

logger = logging.getLogger(__name__)

# Percentual de uso do disco a partir do qual o sistema é considerado doente.
# 90% dá folga para agir: o incidente só derrubou o host aos 100%, mas entre
# 90% e 100% um único log grande fecha a distância em minutos.
LIMIAR_DISCO_ALERTA = int(os.getenv("OTRS_LIMIAR_DISCO_PCT", "90"))

# Idade máxima do sinal de vida do executor. O ciclo dele é de 15s, mas uma
# execução de verdade segura o laço por 2-4 minutos sem passar pelo carimbo —
# por isso o limite é generoso. Abaixo disso haveria alarme falso a cada
# chamado criado, que é o jeito mais rápido de um alerta virar ruído ignorado.
HEARTBEAT_MAX_S = int(os.getenv("OTRS_HEARTBEAT_MAX_S", "420"))

# Atraso de agendamento que indica fila parada. Também generoso pelo mesmo
# motivo: durante uma execução os outros itens ficam esperando de propósito.
ATRASO_MAX_MIN = int(os.getenv("OTRS_ATRASO_MAX_MIN", "30"))

# Janela em que um agendamento com erro ainda é notícia.
#
# Falha de execução era o ponto cego mais grave do sistema: o chamado NÃO foi
# aberto, o erro ficava só no banco, e ninguém era avisado — alguém precisava
# abrir a aba Agendados e notar. Num sistema que existe para não perder
# chamado, era justamente o caso que ele existe para evitar.
#
# A janela é o que faz o alarme se apagar sozinho: passadas 24h o erro para de
# pesar. Não é esquecimento — é a diferença entre "aconteceu agora, veja" e um
# 503 preso para sempre por causa de um chamado de mês passado, que é como um
# monitor deixa de ser lido.
AG_ERRO_JANELA_H = int(os.getenv("OTRS_AG_ERRO_JANELA_H", "24"))

# Idade máxima do último backup. O container roda de 24 em 24h; 30 dá folga
# para uma rodada atrasar sem alarme falso.
#
# Sem isto o backup era fé: se o container `otrs_backup` morresse, nada
# apontaria — e a descoberta viria no dia em que alguém precisasse restaurar.
BACKUP_MAX_H = int(os.getenv("OTRS_BACKUP_MAX_H", "30"))

# LOGIN RECUSADO NA CONSULTA DE STATUS (v1.59.0). Quando o robô não consegue
# entrar no OTRS para ler os estados, o histórico fica com selos CONGELADOS e a
# tela segue dizendo "verificado em…" como se estivesse tudo certo. Em
# 27/10/2026 (senha trocada) e 04/11/2026 (certificado vencido) a consulta
# falhou e o único rastro era uma linha de log. A consulta roda cinco vezes por
# dia útil: é o detector MAIS CEDO de credencial ou conexão quebrada, antes de
# um chamado de verdade falhar.
#
# Mora aqui, e não no executor, porque `diagnostico()` precisa lê-lo e o
# executor já importa este módulo (o inverso seria import circular). A janela
# faz o alarme se apagar sozinho — como a de `AG_ERRO_JANELA_H` —, para o caso
# de não haver mais nada a verificar e portanto nenhuma consulta que o limpe.
STATUS_LOGIN_RECUSADO_FILE = os.path.join(LOG_DIR, ".status_login_recusado.json")
LOGIN_RECUSADO_JANELA_H = int(os.getenv("OTRS_LOGIN_RECUSADO_JANELA_H", "24"))

# Janela em que um chamado sem NENHUM aviso ainda é notícia.
#
# O caso: o chamado foi criado com sucesso, o operador marcou "avisar o
# supervisor", e o WhatsApp falhou para TODOS os destinatários. A execução não
# falhou — então o alarme de `AG_ERRO` não dispara — e a informação fica só no
# log. Aconteceu em 11/08/2026 com Nova Ponte: o supervisor não soube da obra,
# e a descoberta veio por acaso, dias depois.
#
# "Chamado criado e ninguém avisado" é um desfecho ruim que estava sem vigia.
# A janela segue a mesma lógica de `AG_ERRO_JANELA_H`: passado o prazo o
# alarme se apaga sozinho, senão um 503 preso por um envio do mês passado é
# como um monitor deixa de ser lido.
WHATS_SEM_AVISO_JANELA_H = int(os.getenv("OTRS_WHATS_SEM_AVISO_JANELA_H", "24"))

HEARTBEAT_FILE = os.path.join(LOG_DIR, ".executor_heartbeat.json")
ALERTA_DISCO_FILE = os.path.join(LOG_DIR, ".alerta_disco.json")
# Escrito pelo `scripts/backup_historico.py`. Fica em LOG_DIR, e não na pasta
# dos backups, por um motivo prático: `logs/` é o bind mount que TODOS os
# containers veem, e o disco dos backups só é montado no container de backup.
BACKUP_MARCADOR = os.path.join(LOG_DIR, "ultimo-backup.json")
# Escrito pelo `backup_historico.py` quando o banco ENCOLHEU demais desde o
# último backup bom (banco esvaziado mas íntegro). Some sozinho quando uma
# rodada seguinte volta ao normal.
BACKUP_SUSPEITO = os.path.join(LOG_DIR, "backup-suspeito.json")

# Intervalo mínimo entre dois alertas do mesmo problema. Sem isto, um disco
# cheio geraria uma mensagem a cada 15 segundos — e o alerta que chega demais
# é tão inútil quanto o que não chega.
ALERTA_COOLDOWN_H = int(os.getenv("OTRS_ALERTA_COOLDOWN_H", "6"))


def _com_fuso(momento):
    """Devolve o carimbo SEMPRE com fuso, assumindo Brasília quando vier sem.

    Os dois arquivos lidos aqui (`.executor_heartbeat.json` e
    `ultimo-backup.json`) são escritos por processos que carimbam com fuso, mas
    `datetime.fromisoformat` aceita string SEM offset sem reclamar — e aí o
    `agora_br() - carimbo` lá no `diagnostico()` levanta `TypeError` ("can't
    subtract offset-naive and offset-aware"). Isso derrubaria o `/saude`
    INTEIRO por causa de um arquivo de apoio: o monitor receberia 500 sem
    corpo, e o motivo real (disco, executor, fila...) nunca chegaria a
    ninguém, que é exatamente o desfecho que este módulo existe para evitar.

    Um carimbo sem offset só pode ter vindo de um arquivo editado à mão ou de
    uma versão antiga; tratá-lo como horário de Brasília é o palpite certo,
    porque é o fuso em que tudo neste projeto é gravado.
    """
    return momento if momento.tzinfo is not None else momento.replace(tzinfo=FUSO_BRASIL)


# --- LOGIN RECUSADO NA CONSULTA DE STATUS ---
def registrar_login_recusado(motivo=None):
    """Carimba a falha de login (e o motivo, se o robô o descobriu).

    Nunca levanta: perder o carimbo só encurta a espera do backoff e apaga o
    alarme, o que é o lado seguro para uma consulta auxiliar.
    """
    try:
        gravar_json_atomico(
            STATUS_LOGIN_RECUSADO_FILE,
            {"em": agora_br().isoformat(), "motivo": (motivo or "").strip() or None},
            com_backup=False)
    except OSError as e:
        logger.warning(f"⚠️ Não foi possível registrar o login recusado: {e}")


def ler_login_recusado():
    """`{"em": datetime, "motivo": str|None}` da última falha, ou None."""
    try:
        with open(STATUS_LOGIN_RECUSADO_FILE, encoding="utf-8") as f:
            bruto = json.load(f)
        return {"em": _com_fuso(datetime.fromisoformat(bruto["em"])),
                "motivo": bruto.get("motivo")}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, json.JSONDecodeError):
        return None


def limpar_login_recusado():
    """Esquece a falha. Chamada quando algo prova que o login voltou a funcionar."""
    try:
        os.remove(STATUS_LOGIN_RECUSADO_FILE)
    except FileNotFoundError:
        pass
    except OSError as e:
        logger.warning(f"⚠️ Não foi possível limpar o login recusado: {e}")


def login_recusado_ativo(verificado_em=None):
    """A falha de login que ainda vale como alarme, ou None.

    Vale quando é MAIS NOVA que a última verificação bem-sucedida (uma consulta
    que deu certo depois prova que o login voltou) e está dentro da janela.
    """
    falha = ler_login_recusado()
    if not falha:
        return None
    if agora_br() - falha["em"] > timedelta(hours=LOGIN_RECUSADO_JANELA_H):
        return None
    if verificado_em is not None and falha["em"] <= verificado_em:
        return None
    return falha


# --- SINAL DE VIDA DO EXECUTOR ---
def registrar_heartbeat():
    """Carimba que o executor está vivo. Nunca levanta exceção.

    Falhar em gravar o carimbo não pode derrubar o laço: o trabalho dele é
    abrir chamado, não se reportar.
    """
    # Atômico: o `open(..., "w")` truncava o arquivo antes de escrever, e o
    # `/saude` (outro container) que lesse nesse instante via um JSON vazio —
    # "executor sem sinal", 503. A cada 15s, para sempre.
    try:
        gravar_json_atomico(HEARTBEAT_FILE, {"em": agora_br().isoformat(), "pid": os.getpid()},
                            com_backup=False)
    except OSError as e:
        logger.warning(f"⚠️ Não foi possível gravar o sinal de vida do executor: {e}")


def ultimo_heartbeat():
    """Momento do último sinal de vida, ou None se nunca houve (ou é ilegível)."""
    try:
        with open(HEARTBEAT_FILE, encoding="utf-8") as f:
            return _com_fuso(datetime.fromisoformat(json.load(f)["em"]))
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def ultimo_backup():
    """Resumo do último backup, ou None se nunca houve.

    O arquivo é escrito pelo `scripts/backup_historico.py` (container
    `otrs_backup`) e lido daqui: nenhum processo do núcleo escreve backup, e
    nenhum container além daquele vê o disco onde as cópias ficam.
    """
    try:
        with open(BACKUP_MARCADOR, encoding="utf-8") as fh:
            dados = json.load(fh)
        return {**dados, "quando": _com_fuso(datetime.fromisoformat(dados["quando"]))}
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def backup_suspeito():
    """`{"quando", "arquivo", "detalhe"}` se o último backup foi suspeito, ou None."""
    try:
        with open(BACKUP_SUSPEITO, encoding="utf-8") as fh:
            dados = json.load(fh)
        return {**dados, "quando": _com_fuso(datetime.fromisoformat(dados["quando"]))}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, json.JSONDecodeError):
        return None


# --- DISCO ---
def uso_do_disco(caminho=None):
    """Uso do sistema de arquivos onde os dados moram. Percentual arredondado.

    Mede em `LOG_DIR` de propósito, e não em "/": é lá que ficam o banco, os
    logs e os anexos, e no container esse caminho é o bind mount — ou seja,
    reflete o disco do HOST, que é o que encheu da outra vez.
    """
    total, usado, livre = shutil.disk_usage(caminho or LOG_DIR)
    return {
        "total_gb": round(total / 1024**3, 1),
        "usado_gb": round(usado / 1024**3, 1),
        "livre_gb": round(livre / 1024**3, 1),
        "percentual": round(usado * 100 / total),
    }


# --- DIAGNÓSTICO ---
def diagnostico():
    """Retrato da saúde do sistema. `ok=False` quando há algo para agir.

    Cada item de `problemas` é uma frase pronta para virar alerta — quem lê
    não deveria precisar consultar o código para entender o que fazer.
    """
    problemas = []

    # PAUSA (v1.66.0): fila parada e login recusado deixam de ser problema —
    # são exatamente o que se pediu. Acusá-los manteria o `/saude` em 503 e o
    # Telegram tocando por uma situação decidida, e monitor que sempre toca é
    # monitor que ninguém lê. Os outros cinco motivos continuam valendo.
    try:
        pausado = automacao_pausada()
    except Exception:
        logger.exception("[saude] falha ao ler a pausa da automação")
        pausado = False

    # Mesma proteção das consultas abaixo, e pelo mesmo motivo: `shutil.disk_usage`
    # estoura quando o caminho some (bind mount que não subiu) ou a permissão
    # muda. Sem o try, essa exceção derrubaria `diagnostico()` INTEIRO, o
    # `/saude` devolveria 500 SEM CORPO, e o motivo real — que pode nem ser o
    # disco — morreria ali. O Uptime Kuma ainda alarmaria pelo código HTTP, mas
    # ele só sabe repassar "status code"; quem carrega o porquê é este dicionário.
    #
    # Degrada como as outras: valor neutro e log. `percentual` vira None em vez
    # de 0 porque zero seria uma medição falsa — a tela já sabe exibir "—".
    disco = {"total_gb": None, "usado_gb": None, "livre_gb": None, "percentual": None}
    try:
        disco = uso_do_disco()
    except Exception:
        logger.exception("[saude] falha ao medir o uso do disco")
    if disco["percentual"] is not None and disco["percentual"] >= LIMIAR_DISCO_ALERTA:
        problemas.append(
            f"Disco em {disco['percentual']}% ({disco['livre_gb']} GB livres). "
            f"O disco cheio já derrubou outros serviços deste servidor."
        )

    batida = ultimo_heartbeat()
    if batida is None:
        idade_s = None
        problemas.append(
            "O executor nunca deu sinal de vida. Sem ele nenhum agendamento "
            "dispara, e a tela continua aceitando pedidos normalmente."
        )
    else:
        idade_s = int((agora_br() - batida).total_seconds())
        if idade_s > HEARTBEAT_MAX_S:
            problemas.append(
                f"O executor está sem dar sinal há {idade_s}s. Agendamentos não "
                f"estão sendo disparados; confira o container `otrs_executor`."
            )

    # Atraso da fila: pega o caso do executor vivo mas emperrado, que o
    # heartbeat sozinho não enxerga.
    atraso_min = 0
    try:
        executar, _revisar = agendamentos_a_executar()
        for ag in executar:
            # Pausado, o OTRS não executa — de propósito. Mas a pausa é SÓ do
            # OTRS (v1.67.0): tarefa da Uai atrasada continua sendo problema.
            if pausado and destino_do_agendamento(ag) == DESTINO_OTRS:
                continue
            atraso = (agora_br() - datetime.fromisoformat(ag["executar_em"])).total_seconds() / 60
            atraso_min = max(atraso_min, int(atraso))
    except Exception:
        logger.exception("[saude] falha ao medir o atraso da fila")
    if atraso_min > ATRASO_MAX_MIN:
        problemas.append(
            f"Há agendamento vencido há {atraso_min} min sem executar — a fila "
            f"pode estar travada mesmo com o executor de pé."
        )

    # Execução que falhou: o chamado NÃO foi aberto. Era o ponto cego mais
    # grave — o erro ficava só no banco, esperando alguém abrir a tela.
    erros = []
    try:
        erros = agendamentos_com_erro(agora_br() - timedelta(hours=AG_ERRO_JANELA_H))
    except Exception:
        logger.exception("[saude] falha ao contar agendamentos com erro")
    if erros:
        ultimo = (erros[0].get("ultimo_erro") or "sem motivo registrado").strip()
        # A obra vai na mensagem porque é ela que dá o PRAZO. "Falhou" sem a
        # data não diz se há três dias para resolver ou se já passou.
        obra = erros[0].get("data_obra") or "data não registrada"
        problemas.append(
            f"{len(erros)} agendamento(s) falharam e o chamado NÃO foi aberto "
            f"(falha nas últimas {AG_ERRO_JANELA_H}h, ou obra ainda por vir). "
            f"Último: #{erros[0]['id']}, obra {obra} — {ultimo[:160]}"
        )

    # Chamado criado e NINGUÉM avisado. Diferente do bloco acima: aqui a
    # execução deu certo, então nada mais no sistema olha para este caso.
    sem_aviso = []
    try:
        sem_aviso = chamados_sem_aviso(
            agora_br() - timedelta(hours=WHATS_SEM_AVISO_JANELA_H))
    except Exception:
        logger.exception("[saude] falha ao contar chamados sem aviso")
    if sem_aviso:
        primeiro = sem_aviso[0]
        motivo = primeiro["erro"] or "sem motivo registrado"
        problemas.append(
            f"{len(sem_aviso)} chamado(s) criados nas últimas "
            f"{WHATS_SEM_AVISO_JANELA_H}h NÃO avisaram nenhum supervisor por "
            f"WhatsApp. Último: {primeiro['chamado']} "
            f"({primeiro['destinatarios']} destinatário(s)) — {motivo[:140]}"
        )

    # Backup: sem esta checagem ele era fé. Se o container morrer, nada aponta —
    # e a descoberta vem no dia em que alguém precisa restaurar.
    backup = ultimo_backup()
    backup_ha_h = None
    if backup is None:
        problemas.append(
            "Nunca houve backup do banco. O histórico e os agendamentos são o "
            "único dado que não dá para refazer; confira o container `otrs_backup`."
        )
    else:
        backup_ha_h = round((agora_br() - backup["quando"]).total_seconds() / 3600, 1)
        if backup_ha_h > BACKUP_MAX_H:
            problemas.append(
                f"O último backup do banco tem {backup_ha_h}h (limite {BACKUP_MAX_H}h). "
                f"Confira o container `otrs_backup`."
            )

    # Backup íntegro mas com o banco encolhido: a cópia ficou fora da rotação
    # e o alarme é imediato — esperar as 30h do "atrasado" deixaria a rotação
    # velha seguir apagando as cópias boas.
    try:
        suspeito = backup_suspeito()
    except Exception:
        logger.exception("[saude] falha ao ler o backup suspeito")
        suspeito = None
    if suspeito:
        problemas.append(
            f"O backup do banco de {suspeito['quando'].astimezone(FUSO_BRASIL):%d/%m %H:%M} "
            f"foi guardado como SUSPEITO e ficou fora da rotação: o banco encolheu "
            f"demais desde o último backup bom ({suspeito['detalhe']}). Confira se o "
            f"historico.db não foi trocado ou esvaziado antes de tocar em qualquer cópia."
        )

    # Único dado do retrato que NÃO decide o 503: é informação para a tela.
    # Mesmo assim precisa do try, e pelo mesmo motivo das cinco consultas
    # acima: sem ele, um banco travado (ou o disco cheio, que é justamente
    # quando o SQLite começa a recusar leitura) faria `diagnostico()` levantar,
    # o `/saude` devolver 500 SEM CORPO, e o motivo real morrer ali. O Kuma
    # ainda alarmaria pelo código HTTP, mas ele só sabe dizer "status code";
    # quem carrega o porquê é este dicionário.
    try:
        verificado_em = verificacao_mais_recente()
    except Exception:
        logger.exception("[saude] falha ao ler a última verificação de status")
        verificado_em = None
    # Pode decidir o 503, então tem o mesmo cercado das consultas acima.
    try:
        login = login_recusado_ativo(verificado_em)
    except Exception:
        logger.exception("[saude] falha ao ler o login recusado")
        login = None
    if login and not pausado:
        problemas.append(
            f"O login no OTRS falhou na consulta de status de "
            f"{login['em'].astimezone(FUSO_BRASIL):%d/%m %H:%M}: "
            f"{login['motivo'] or 'login recusado, motivo não registrado'} "
            f"Os estados do Histórico estão congelados até a próxima consulta que der certo."
        )
    return {
        "ok": not problemas,
        "problemas": problemas,
        # A tela usa para trocar o formulário pelo aviso de pausa — inclusive na
        # tela de login, que pode ler o `/saude` porque ele é rota livre.
        "pausado": pausado,
        "agora": agora_br().isoformat(timespec="seconds"),
        # O limiar viaja junto, como já viajava em `executor` e `fila`: assim a
        # tela acende o sinal pelo mesmo número que decide o 503, em vez de
        # repetir um 90 no bundle do front e os dois passarem a discordar.
        "disco": {**disco, "limite_percentual": LIMIAR_DISCO_ALERTA},
        "executor": {
            "ultimo_sinal": batida.isoformat(timespec="seconds") if batida else None,
            "ha_segundos": idade_s,
            "limite_segundos": HEARTBEAT_MAX_S,
        },
        "fila": {"maior_atraso_min": atraso_min, "limite_min": ATRASO_MAX_MIN},
        "agendamentos_com_erro": {
            "quantidade": len(erros),
            "janela_horas": AG_ERRO_JANELA_H,
            # A janela sozinha mentia na leitura: desde que a obra por vir
            # também conta, um erro de três dias atrás pode estar aqui.
            "criterio": f"falhou nas últimas {AG_ERRO_JANELA_H}h OU obra ainda por vir",
            "ids": [e["id"] for e in erros[:10]],
        },
        "chamados_sem_aviso": {
            "quantidade": len(sem_aviso),
            "janela_horas": WHATS_SEM_AVISO_JANELA_H,
            "chamados": [c["chamado"] for c in sem_aviso[:10]],
        },
        "backup": {
            "suspeito": suspeito["detalhe"] if suspeito else None,
            "quando": backup["quando"].isoformat(timespec="seconds") if backup else None,
            "ha_horas": backup_ha_h,
            "limite_horas": BACKUP_MAX_H,
            "chamados": backup.get("chamados") if backup else None,
        },
        "status_otrs": {
            "verificado_em": verificado_em.isoformat(timespec="seconds") if verificado_em else None,
            "login_recusado_em": login["em"].isoformat(timespec="seconds") if login else None,
            "login_motivo": login["motivo"] if login else None,
        },
    }


# --- ALERTA ---
def _estado_do_alerta():
    try:
        with open(ALERTA_DISCO_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError, json.JSONDecodeError):
        return {}


def _no_cooldown(estado, chave, campo_ultimo=None, ultimo=None):
    """Este motivo já foi alertado há menos de `ALERTA_COOLDOWN_H`?

    O cooldown é POR MOTIVO: disco cheio não pode calar o aviso de execução que
    falhou. Foram problemas diferentes desde o começo — o arquivo é que era um
    só, por ter nascido quando só havia disco.

    E não vale para um item NOVO (`ultimo` diferente do que foi alertado). O
    cooldown existe para não repetir o mesmo aviso; até 17/10/2026 ele calava
    também o seguinte: o #10 falhava às 8h e alertava, o #11 falhava às 10h e
    ninguém ficava sabendo que mais um chamado não tinha sido aberto.
    """
    if campo_ultimo and isinstance(estado.get(chave), dict):
        if str(estado[chave].get(campo_ultimo)) != str(ultimo):
            return False
    carimbo = (estado.get(chave) or {}).get("alertado_em") if isinstance(estado.get(chave), dict) else None
    # Compatibilidade com o formato antigo (chave `alertado_em` na raiz), que
    # existe nos servidores que já rodaram versões anteriores.
    if carimbo is None and chave == "disco":
        carimbo = estado.get("alertado_em")
    if not carimbo:
        return False
    try:
        return agora_br() - datetime.fromisoformat(carimbo) < timedelta(hours=ALERTA_COOLDOWN_H)
    except (ValueError, TypeError):
        return False   # carimbo ilegível: melhor alertar de novo que ficar mudo


def _marcar_alertado(chave, extra=None):
    estado = _estado_do_alerta()
    estado.pop("alertado_em", None)   # migra o formato antigo na primeira escrita
    estado[chave] = {"alertado_em": agora_br().isoformat(), **(extra or {})}
    gravar_json_atomico(ALERTA_DISCO_FILE, estado, com_backup=False)


def _limpar_motivo(chave):
    """Esquece o cooldown de UM motivo, preservando os outros.

    Devolve True se havia algo para limpar. Nunca apaga o arquivo: ele é
    compartilhado desde a v1.39.0, e removê-lo zerava o cooldown de todos os
    motivos de uma vez — foi assim que o alerta de execução virou spam.
    """
    estado = _estado_do_alerta()
    tinha = chave in estado or (chave == "disco" and "alertado_em" in estado)
    if not tinha:
        return False
    estado.pop(chave, None)
    estado.pop("alertado_em", None)   # formato antigo, só do disco
    try:
        gravar_json_atomico(ALERTA_DISCO_FILE, estado, com_backup=False)
    except OSError:
        return False
    return True


def alertar_execucoes_que_falharam(config, enviar=None):
    """Avisa por WhatsApp que uma execução falhou e o chamado NÃO foi aberto.

    O `/saude` já responde 503 nesse caso, e o Uptime Kuma manda Telegram — mas
    quem opera o bot é avisado por WhatsApp, e é essa pessoa que precisa abrir o
    chamado à mão antes da obra. Chegar em quem monitora o servidor não é o
    mesmo que chegar em quem resolve.

    Best-effort como todo o resto da integração: engole qualquer falha.
    """
    try:
        erros = agendamentos_com_erro(agora_br() - timedelta(hours=AG_ERRO_JANELA_H))
        estado = _estado_do_alerta()
        if not erros:
            # Sem erro na janela: esquece o cooldown para que a PRÓXIMA falha
            # avise na hora, em vez de esperar as seis horas de uma anterior.
            _limpar_motivo("execucao")
            return None
        # `id@executado_em`, não só o id: um agendamento REABERTO que falha de
        # novo mantém o id, e é uma falha nova tanto quanto a de outro.
        chave_ultimo = f"{erros[0]['id']}@{erros[0].get('executado_em')}"
        if _no_cooldown(estado, "execucao", "ultimo_chave", chave_ultimo):
            return None

        numero = destino_de_alertas()
        if not numero:
            logger.warning(
                f"[saude] {len(erros)} execução(ões) falharam e não há número para "
                f"alertar (configure a cópia fixa em Notificações)."
            )
            return None

        ag = erros[0]
        dados = json.loads(ag.get("dados_json") or "{}")
        mensagem = (
            f"🚨 *Bot OTRS — chamado NÃO foi aberto*\n\n"
            # "ou obra ainda por vir": a lista não é só das últimas horas —
            # uma falha antiga com obra futura segue nela, e dizer "nas
            # últimas 24h" contava um número que não batia com o texto.
            f"A automação tem *{len(erros)}* agendamento(s) em erro (falha nas "
            f"últimas {AG_ERRO_JANELA_H}h, ou obra ainda por vir).\n\n"
            f"Último: *#{ag['id']}* — {dados.get('cidade', 'cidade não registrada')}, "
            f"obra em {ag.get('data_obra') or 'data não registrada'}\n"
            f"Motivo: {(ag.get('ultimo_erro') or 'não registrado')[:200]}\n\n"
            f"O chamado precisa ser aberto à mão, ou reagendado na aba Agendados."
        )
        if enviar is None:
            from core.whatsapp import EvolutionWhatsApp
            enviar = EvolutionWhatsApp(config).enviar_texto
        enviar(numero, mensagem)
        _marcar_alertado("execucao", {"quantidade": len(erros), "ultimo_id": ag["id"],
                                      "ultimo_chave": chave_ultimo})
        logger.warning(f"[saude] alerta de execução enviado ({len(erros)} erro(s)).")
        return mensagem
    except Exception:
        logger.exception("[saude] falha ao avaliar/enviar o alerta de execução")
        return None


def alertar_chamados_sem_aviso(config, enviar=None):
    """Avisa que um chamado foi criado sem que NINGUÉM fosse notificado.

    Repare na circularidade, que é o limite deste alerta: ele usa o mesmo
    canal que acabou de falhar. Quando a causa é a Evolution fora do ar — o
    caso de 11/08/2026 — esta mensagem também não sai, e quem salva é o
    Telegram, que chega pelo 503 do `/saude` e não depende do WhatsApp.

    Ainda assim vale tentar: quando a falha é o NÚMERO de um supervisor (ou a
    regional sem destinatário configurado), a Evolution está sã e o aviso
    chega em quem pode corrigir. Best-effort, como todo o resto.
    """
    try:
        sem_aviso = chamados_sem_aviso(
            agora_br() - timedelta(hours=WHATS_SEM_AVISO_JANELA_H))
        estado = _estado_do_alerta()
        if not sem_aviso:
            # Mesma regra do alerta de execução: limpa o cooldown para que a
            # PRÓXIMA falha avise na hora, sem herdar a espera de uma anterior.
            _limpar_motivo("sem_aviso")
            return None
        if _no_cooldown(estado, "sem_aviso", "ultimo", sem_aviso[0]["chamado"]):
            return None

        numero = destino_de_alertas()
        if not numero:
            logger.warning(
                f"[saude] {len(sem_aviso)} chamado(s) sem aviso e não há número "
                f"para alertar (configure a cópia fixa em Notificações)."
            )
            return None

        primeiro = sem_aviso[0]
        mensagem = (
            f"🚨 *Bot OTRS — supervisor NÃO foi avisado*\n\n"
            f"*{len(sem_aviso)}* chamado(s) criados nas últimas "
            f"{WHATS_SEM_AVISO_JANELA_H}h não avisaram nenhum supervisor por "
            f"WhatsApp.\n\n"
            f"Último: *{primeiro['chamado']}* "
            f"({primeiro['destinatarios']} destinatário(s) tentado(s))\n"
            f"Motivo: {(primeiro['erro'] or 'não registrado')[:200]}\n\n"
            f"O chamado ESTÁ aberto no OTRS — o que faltou foi o aviso. "
            f"Confira a Evolution e avise a equipe por outro caminho."
        )
        if enviar is None:
            from core.whatsapp import EvolutionWhatsApp
            enviar = EvolutionWhatsApp(config).enviar_texto
        enviar(numero, mensagem)
        _marcar_alertado("sem_aviso", {"quantidade": len(sem_aviso),
                                       "ultimo": primeiro["chamado"]})
        logger.warning(f"[saude] alerta de chamado sem aviso enviado ({len(sem_aviso)}).")
        return mensagem
    except Exception:
        logger.exception("[saude] falha ao avaliar/enviar o alerta de chamado sem aviso")
        return None


def destino_de_alertas():
    """Para quem vai o alerta: a cópia fixa das notificações, ou WHATSAPP_DESTINO.

    Reaproveita a cópia fixa de propósito — é o número de quem administra o
    bot, já configurado e já testado. Um campo novo só para alerta seria mais
    uma coisa para alguém esquecer de preencher.
    """
    copia = (carregar_notificacoes() or {}).get("copia_fixa") or {}
    # Só número VÁLIDO. Um inválido na cópia fixa escondia o WHATSAPP_DESTINO,
    # e o alerta ia para um número que a Evolution recusa.
    numero = numero_whatsapp_valido(copia.get("numero"))
    return numero or numero_whatsapp_valido(os.getenv("WHATSAPP_DESTINO"))


def alertar_se_preciso(config, enviar=None):
    """Manda alerta de disco por WhatsApp, respeitando o cooldown.

    Devolve a mensagem enviada, ou None se não havia o que alertar. Igual ao
    resto da integração com WhatsApp: best-effort, engole qualquer falha —
    um alerta que não sai não pode derrubar o executor.
    """
    try:
        disco = uso_do_disco()
        estado = _estado_do_alerta()

        if disco["percentual"] < LIMIAR_DISCO_ALERTA:
            # Voltou ao normal: esquece o cooldown DO DISCO, para a próxima
            # subida avisar na hora em vez de esperar seis horas.
            #
            # Apaga só a chave, NUNCA o arquivo. Ele era exclusivo do disco até
            # a v1.39.0; hoje guarda o cooldown de todos os motivos, e o
            # `os.remove()` que estava aqui limpava junto o carimbo da execução
            # que falhou. Com disco normal — o caso comum — isso rodava a cada
            # 15s e transformava o aviso de "chamado não aberto" numa mensagem
            # de WhatsApp a cada ciclo: 57 no primeiro episódio real.
            if _limpar_motivo("disco"):
                logger.info(f"[saude] disco normalizou ({disco['percentual']}%).")
            return None

        if _no_cooldown(estado, "disco"):
            return None

        numero = destino_de_alertas()
        if not numero:
            logger.warning(
                f"[saude] disco em {disco['percentual']}% e não há número para alertar "
                f"(configure a cópia fixa em Notificações)."
            )
            return None

        mensagem = (
            f"🚨 *Bot OTRS — alerta de disco*\n\n"
            f"O disco do servidor está em *{disco['percentual']}%* "
            f"({disco['livre_gb']} GB livres de {disco['total_gb']} GB).\n\n"
            f"Disco cheio já derrubou outros serviços deste host. "
            f"Vale conferir a pasta de logs e os backups antigos."
        )
        if enviar is None:
            from core.whatsapp import EvolutionWhatsApp
            enviar = EvolutionWhatsApp(config).enviar_texto
        enviar(numero, mensagem)

        _marcar_alertado("disco", {"percentual": disco["percentual"]})
        logger.warning(f"[saude] alerta de disco enviado ({disco['percentual']}%).")
        return mensagem
    except Exception:
        logger.exception("[saude] falha ao avaliar/enviar o alerta de disco")
        return None
