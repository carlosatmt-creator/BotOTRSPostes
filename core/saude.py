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

from core.banco import agendamentos_a_executar, verificacao_mais_recente
from core.config import LOG_DIR, agora_br
from core.notificacoes import carregar_notificacoes, normalizar_numero_whatsapp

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

HEARTBEAT_FILE = os.path.join(LOG_DIR, ".executor_heartbeat.json")
ALERTA_DISCO_FILE = os.path.join(LOG_DIR, ".alerta_disco.json")

# Intervalo mínimo entre dois alertas do mesmo problema. Sem isto, um disco
# cheio geraria uma mensagem a cada 15 segundos — e o alerta que chega demais
# é tão inútil quanto o que não chega.
ALERTA_COOLDOWN_H = int(os.getenv("OTRS_ALERTA_COOLDOWN_H", "6"))


# --- SINAL DE VIDA DO EXECUTOR ---
def registrar_heartbeat():
    """Carimba que o executor está vivo. Nunca levanta exceção.

    Falhar em gravar o carimbo não pode derrubar o laço: o trabalho dele é
    abrir chamado, não se reportar.
    """
    try:
        with open(HEARTBEAT_FILE, "w", encoding="utf-8") as f:
            json.dump({"em": agora_br().isoformat(), "pid": os.getpid()}, f)
    except OSError as e:
        logger.warning(f"⚠️ Não foi possível gravar o sinal de vida do executor: {e}")


def ultimo_heartbeat():
    """Momento do último sinal de vida, ou None se nunca houve (ou é ilegível)."""
    try:
        with open(HEARTBEAT_FILE, encoding="utf-8") as f:
            return datetime.fromisoformat(json.load(f)["em"])
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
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

    disco = uso_do_disco()
    if disco["percentual"] >= LIMIAR_DISCO_ALERTA:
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
            atraso = (agora_br() - datetime.fromisoformat(ag["executar_em"])).total_seconds() / 60
            atraso_min = max(atraso_min, int(atraso))
    except Exception:
        logger.exception("[saude] falha ao medir o atraso da fila")
    if atraso_min > ATRASO_MAX_MIN:
        problemas.append(
            f"Há agendamento vencido há {atraso_min} min sem executar — a fila "
            f"pode estar travada mesmo com o executor de pé."
        )

    verificado_em = verificacao_mais_recente()
    return {
        "ok": not problemas,
        "problemas": problemas,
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
        "status_otrs": {
            "verificado_em": verificado_em.isoformat(timespec="seconds") if verificado_em else None,
        },
    }


# --- ALERTA ---
def _estado_do_alerta():
    try:
        with open(ALERTA_DISCO_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError, json.JSONDecodeError):
        return {}


def destino_de_alertas():
    """Para quem vai o alerta: a cópia fixa das notificações, ou WHATSAPP_DESTINO.

    Reaproveita a cópia fixa de propósito — é o número de quem administra o
    bot, já configurado e já testado. Um campo novo só para alerta seria mais
    uma coisa para alguém esquecer de preencher.
    """
    copia = (carregar_notificacoes() or {}).get("copia_fixa") or {}
    numero = normalizar_numero_whatsapp(copia.get("numero"))
    return numero or normalizar_numero_whatsapp(os.getenv("WHATSAPP_DESTINO"))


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
            # Voltou ao normal: esquece o cooldown, para a próxima subida
            # avisar na hora em vez de esperar seis horas.
            if estado:
                try:
                    os.remove(ALERTA_DISCO_FILE)
                except OSError:
                    pass
                logger.info(f"[saude] disco normalizou ({disco['percentual']}%).")
            return None

        alertado_em = estado.get("alertado_em")
        if alertado_em:
            try:
                if agora_br() - datetime.fromisoformat(alertado_em) < timedelta(hours=ALERTA_COOLDOWN_H):
                    return None
            except (ValueError, TypeError):
                pass   # carimbo ilegível: melhor alertar de novo que ficar mudo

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

        with open(ALERTA_DISCO_FILE, "w", encoding="utf-8") as f:
            json.dump({"alertado_em": agora_br().isoformat(),
                       "percentual": disco["percentual"]}, f)
        logger.warning(f"[saude] alerta de disco enviado ({disco['percentual']}%).")
        return mensagem
    except Exception:
        logger.exception("[saude] falha ao avaliar/enviar o alerta de disco")
        return None
