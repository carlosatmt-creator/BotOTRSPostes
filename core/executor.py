"""Execução dos chamados agendados: a primitiva e o laço em segundo plano."""
import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta

from core.banco import (AG_ERRO, AG_EXECUTADO, _finalizar_agendamento,
                        registrar_progresso,
                        _remover_anexos_agendamento, agendamentos_a_executar,
                        atualizar_status_no_historico,
                        devolver_agendamento_para_pendente, marcar_para_revisao,
                        numeros_para_verificar,
                        obter_agendamento, reivindicar_agendamento,
                        salvar_chamado_historico, verificacao_mais_recente,
                        destravar_execucoes_interrompidas)
from core.config import LOG_DIR, agora_br
from core.robo import OTRSRobot
from core.saude import alertar_se_preciso, registrar_heartbeat
from core.seguranca import adquirir_lock_automacao, liberar_lock_automacao
from core.validacao import validar_dados
from core.whatsapp import notificar_supervisor_whatsapp

logger = logging.getLogger(__name__)

def executar_agendamento(config, ag, status_cb=None):
    """Roda o robô para um agendamento já gravado. Devolve (sucesso, pai, filho).

    Deliberadamente SEM nenhum `st.*`: além do botão "criar agora", quem vai
    chamar isto é o executor em segundo plano (etapa 3), que roda numa thread
    sem contexto de sessão do Streamlit - qualquer chamada de UI aqui quebraria.
    Erros são capturados e viram status no banco, nunca exceção para quem chama.
    """
    def avisar(msg):
        logger.info(f"[agendamento #{ag['id']}] {msg}")
        # Grava no banco para quem acompanha de fora (API/React) saber em que
        # passo a execução está, sem precisar ler o arquivo de log.
        registrar_progresso(ag["id"], msg)
        if status_cb:
            try:
                status_cb(msg)
            except Exception:
                pass

    # Reivindica ANTES de qualquer coisa: é o que impede o executor e o botão
    # "criar agora" de abrirem o mesmo chamado duas vezes.
    if not reivindicar_agendamento(ag["id"]):
        avisar("⏭️ Já foi reivindicado por outra execução; ignorando.")
        return False, None, None

    dados = json.loads(ag["dados_json"])
    dados["arquivos"] = [c for c in json.loads(ag.get("arquivos_json") or "[]") if os.path.isfile(c)]

    faltando = len(json.loads(ag.get("arquivos_json") or "[]")) - len(dados["arquivos"])
    if faltando:
        # Não aborta: chamado sem foto ainda é melhor que chamado nenhum, mas
        # tem que ficar registrado - a equipe de campo depende da localização.
        avisar(f"⚠️ {faltando} anexo(s) do agendamento não estão mais em disco; seguindo sem eles.")

    # Revalida AGORA, não só na hora de agendar: entre o cadastro e a execução
    # a cidade pode ter sido removida do cidades.json pela aba Configurações, e
    # aí o chamado iria para a fila errada (ou falharia no meio do caminho).
    erros = validar_dados(dados)
    if erros:
        msg = "; ".join(erros)
        avisar(f"❌ Validação falhou na hora de executar: {msg}")
        _finalizar_agendamento(ag["id"], AG_ERRO, erro=f"Validação: {msg}")
        return False, None, None

    lock_obtido, dono = adquirir_lock_automacao(quem=f"agendamento #{ag['id']}")
    if not lock_obtido:
        # Não é erro: outra automação está rodando. Fica pendente e tenta
        # de novo no próximo ciclo - marcar como erro aqui perderia o chamado.
        quem_esta = (dono or {}).get("quem", "desconhecido")
        avisar(f"⏳ Outra automação em andamento ({quem_esta}); adiando este agendamento.")
        # Volta para pendente: a execução nem começou, e sem isso o agendamento
        # ficaria preso em "executando" até o próximo restart do processo.
        devolver_agendamento_para_pendente(ag["id"])
        return False, None, None

    try:
        robot = OTRSRobot(config, status_callback=avisar)
        sucesso, chamado_pai, chamado_filho = robot.executar(dados)

        if sucesso:
            salvar_chamado_historico(dados.get("assunto"), chamado_pai, chamado_filho)
            if ag.get("enviar_whats"):
                # Antes de apagar os anexos: é a única janela em que os
                # arquivos ainda existem em disco. Best-effort, como sempre.
                notificar_supervisor_whatsapp(
                    config, dados, chamado_filho, dados["arquivos"], status_cb=avisar,
                )
            _finalizar_agendamento(ag["id"], AG_EXECUTADO, chamado_pai, chamado_filho)
            _remover_anexos_agendamento(ag["id"])
            avisar(f"✅ Chamados criados — pai {chamado_pai}, filho {chamado_filho}.")
        elif chamado_pai:
            # Falhou DEPOIS de criar o pai: o chamado existe no OTRS e não pode
            # ficar invisível (mesma regra do fluxo manual, v1.8.0).
            salvar_chamado_historico(dados.get("assunto"), chamado_pai, None)
            _finalizar_agendamento(ag["id"], AG_ERRO, chamado_pai, None,
                                   erro="Falhou após criar o chamado pai (sem filho)")
            avisar(f"❌ Falhou após criar o pai {chamado_pai}; registrado no histórico sem filho.")
        else:
            _finalizar_agendamento(ag["id"], AG_ERRO, erro="A automação falhou (ver log)")
            avisar("❌ A automação falhou.")
        return sucesso, chamado_pai, chamado_filho
    except Exception as e:
        logger.exception(f"[agendamento #{ag['id']}] erro inesperado")
        _finalizar_agendamento(ag["id"], AG_ERRO, erro=f"{type(e).__name__}: {e}")
        return False, None, None
    finally:
        liberar_lock_automacao()

# --- EXECUTOR EM SEGUNDO PLANO ---
# Thread daemon dentro do próprio processo do Streamlit. Escolhida em vez de
# cron/systemd porque importar este arquivo de fora dispara a UI inteira
# (st.set_page_config, construção das abas) já no import: um agendador externo
# exigiria antes quebrar o monólito em módulos, refatoração grande e arriscada.
# O processo do Streamlit fica de pé continuamente (é o comando principal do
# container), então a thread vive junto.
#
# O preço é depender do container estar rodando: se ele cair, nada dispara até
# subir de novo - por isso a recuperação de vencidos no arranque. Vale conferir
# que a política de restart do container é `unless-stopped`.
# Intervalo entre varreduras quando NÃO há nada na fila. Configurável porque a
# latência aceitável muda conforme o uso: para agendamento em D-1, 60s é
# irrelevante; para alguém esperando na tela o chamado começar, é uma
# eternidade. Havendo fila, o executor não dorme entre um item e outro.
EXECUTOR_INTERVALO_S = int(os.getenv("OTRS_EXECUTOR_INTERVALO_S", "15"))
EXECUTOR_NOME_THREAD = "executor-agendamentos"

def _ciclo_executor(config):
    """Um passo: manda para revisão o que expirou e executa o que está na hora."""
    executar, revisar = agendamentos_a_executar()

    for ag in revisar:
        marcar_para_revisao(
            ag["id"],
            f"Venceu em {ag['executar_em']} e a obra ({ag.get('data_obra')}) já passou.",
        )

    for ag in executar:
        previsto = datetime.fromisoformat(ag["executar_em"])
        inicio = agora_br()
        atraso_min = int((inicio - previsto).total_seconds() // 60)
        sucesso, pai, filho = executar_agendamento(config, ag)
        # Log de auditoria numa linha só: previsto, real, atraso e desfecho.
        # É por aqui que se investiga um agendamento que não saiu como esperado.
        atual = obter_agendamento(ag["id"]) or {}
        resultado = "OK" if sucesso else f"FALHOU ({atual.get('ultimo_erro') or 'adiado'})"
        logger.info(
            f"[executor] agendamento #{ag['id']} | previsto {previsto.strftime('%d/%m/%Y %H:%M')} "
            f"| real {inicio.strftime('%d/%m/%Y %H:%M')} | atraso {atraso_min}min "
            f"| resultado {resultado} | pai {pai or '-'} | filho {filho or '-'}"
        )
    return len(executar), len(revisar)

# --- ATUALIZAÇÃO PERIÓDICA DO STATUS DOS CHAMADOS ---
# Antes isso só acontecia quando alguém clicava no botão do Histórico, o que na
# prática significava quase nunca: em produção o último dado tinha 4 dias.
# Rodando aqui, o histórico fica atual sozinho e um front só precisa exibir.
#
# NÃO virou um tipo novo de trabalho na fila de propósito. A fila guarda
# agendamentos, e `agendamentos_a_executar()` decide entre executar e mandar
# para revisão comparando a `data_obra` — que uma consulta de status não tem.
# Dar um `tipo` ao registro obrigaria a blindar justamente o caminho que abre
# chamado de verdade, para ganhar uma consulta somente leitura.
STATUS_INTERVALO_H = int(os.getenv("OTRS_STATUS_INTERVALO_H", "6"))
# Teto por rodada: o tempo segurando a trava precisa ser previsível mesmo se o
# histórico crescer. O que sobrar vai na rodada seguinte — são os mais antigos
# primeiro, porque `numeros_para_verificar()` devolve ordenado.
STATUS_MAX_POR_RODADA = int(os.getenv("OTRS_STATUS_MAX_POR_RODADA", "30"))

PEDIDO_STATUS_FILE = os.path.join(LOG_DIR, ".pedido_status.json")

def pedido_de_status_pendente():
    """Momento do pedido ainda não atendido, ou None se não há nenhum.

    A tela precisa disto para mostrar que o pedido está em pé e desabilitar o
    botão. Sem esse retorno, quem clica não vê nada acontecer — e clica de
    novo, e cada clique custa uma sessão inteira do OTRS.
    """
    try:
        with open(PEDIDO_STATUS_FILE, encoding="utf-8") as f:
            return datetime.fromisoformat(json.load(f)["pedido_em"])
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None

def pedir_atualizacao_de_status(quem="operador"):
    """Registra um pedido de "atualizar agora" para o executor atender.

    É como o botão do Histórico deixa de rodar o robô dentro da sessão: ele só
    grava o pedido, e quem abre o navegador continua sendo o executor. Arquivo
    em LOG_DIR pelo mesmo motivo da trava de automação — precisa ser visto por
    processos diferentes (interface, executor e API são containers distintos
    compartilhando esse diretório).

    Idempotente: havendo pedido pendente, mantém o original em vez de gravar
    outro. Dois pedidos não fazem o executor consultar duas vezes — fazem ele
    consultar a mesma coisa duas vezes, gastando duas sessões do OTRS.
    """
    if pedido_de_status_pendente():
        logger.info("Pedido de atualização de status já estava pendente; mantido.")
        return True
    try:
        with open(PEDIDO_STATUS_FILE, "w", encoding="utf-8") as f:
            json.dump({"pedido_em": agora_br().isoformat(), "quem": quem}, f)
        logger.info(f"Pedido de atualização de status registrado por {quem}.")
        return True
    except OSError as e:
        logger.warning(f"⚠️ Não foi possível registrar o pedido de atualização: {e}")
        return False

def _consumir_pedido_de_status():
    """Devolve True se havia pedido pendente, apagando-o.

    Apaga ANTES de rodar: se a consulta falhar no meio, o pedido não fica
    ressuscitando a cada ciclo. O periódico cobre o caso de dar errado.
    """
    if not os.path.exists(PEDIDO_STATUS_FILE):
        return False
    try:
        os.remove(PEDIDO_STATUS_FILE)
    except OSError:
        return False
    logger.info("[status] atendendo pedido manual de atualização.")
    return True

def _ciclo_status(config, forcado=False):
    """Consulta o estado dos chamados abertos no OTRS. Devolve quantos leu.

    Somente leitura: abre o AgentTicketZoom e lê o selo do estado. Cede lugar
    para a criação de chamado sempre — se a trava estiver ocupada, desiste e
    tenta na próxima. Uma consulta atrasada não custa nada; um chamado atrasado
    custa.
    """
    if not forcado:
        ultima = verificacao_mais_recente()
        if ultima and (agora_br() - ultima) < timedelta(hours=STATUS_INTERVALO_H):
            return 0

    numeros = numeros_para_verificar(somente_pendentes=True)
    if not numeros:
        return 0
    numeros = numeros[:STATUS_MAX_POR_RODADA]

    lock_obtido, dono = adquirir_lock_automacao(quem="atualização de status")
    if not lock_obtido:
        quem_esta = (dono or {}).get("quem", "desconhecido")
        logger.info(f"[status] trava ocupada ({quem_esta}); deixo para a próxima rodada.")
        return 0

    try:
        robot = OTRSRobot(config)
        estados = robot.consultar_status_chamados(numeros)
        alterados = atualizar_status_no_historico(estados)
        logger.info(
            f"[status] {len(estados)}/{len(numeros)} chamado(s) consultado(s), "
            f"{alterados} registro(s) atualizado(s)."
        )
        return len(estados)
    except Exception:
        # Consulta é informativa: falhar aqui não pode derrubar o laço nem
        # atrapalhar a fila de criação, que é o trabalho que importa.
        logger.exception("[status] falha ao consultar; tento de novo mais tarde.")
        return 0
    finally:
        liberar_lock_automacao()

def _loop_executor(config, parar=None):
    """Laço principal. `parar` é um Event opcional para encerrar com ordem."""
    logger.info(f"Executor de agendamentos iniciado (ciclo de {EXECUTOR_INTERVALO_S}s).")
    while not (parar and parar.is_set()):
        # Carimba antes de qualquer trabalho: é o que permite alguém de fora
        # (o `GET /saude`) saber que o executor está vivo. Sem isso, um
        # executor morto é indistinguível de um executor ocioso — a tela segue
        # aceitando pedidos e eles simplesmente não saem.
        registrar_heartbeat()

        houve_trabalho = False
        try:
            executados, _ = _ciclo_executor(config)
            houve_trabalho = executados > 0
        except Exception:
            # Nunca deixar o laço morrer: se ele cair, os agendamentos param
            # de disparar silenciosamente, que é o pior desfecho possível.
            logger.exception("[executor] erro no ciclo; seguindo para o próximo.")

        # Alerta de disco: o executor é o único processo que roda sempre, então
        # é dele o trabalho de vigiar. Best-effort e com cooldown lá dentro.
        alertar_se_preciso(config)

        # Só depois de esvaziar a fila de criação: a consulta segura a mesma
        # trava, e quem está na tela esperando um chamado não pode ficar atrás
        # de uma leitura de status.
        if not houve_trabalho:
            try:
                _ciclo_status(config, forcado=_consumir_pedido_de_status())
            except Exception:
                logger.exception("[status] erro no ciclo; seguindo.")

        if houve_trabalho:
            # Havia fila: volta já, sem dormir. Sem isto, três pedidos
            # enfileirados sairiam com um intervalo inteiro entre eles, e quem
            # está na tela esperando veria a fila andar devagar sem motivo.
            continue
        if parar:
            # `wait` acorda na hora quando o sinal chega, em vez de esperar o
            # ciclo inteiro - o container tem prazo para encerrar no restart.
            parar.wait(EXECUTOR_INTERVALO_S)
        else:
            time.sleep(EXECUTOR_INTERVALO_S)
    logger.info("Executor de agendamentos encerrado.")

def rodar_executor(config, parar=None):
    """Roda o executor em PRIMEIRO PLANO — para quem é um processo próprio.

    Diferente de `iniciar_executor_agendamentos()`, que sobe uma thread dentro
    do processo do Streamlit, aqui o laço é o trabalho principal. É o que
    permite o executor viver fora da interface e disparar mesmo que ninguém
    tenha aberto a página (ver convenção 16 no CLAUDE.md).
    """
    destravar_execucoes_interrompidas()
    _loop_executor(config, parar=parar)

def iniciar_executor_agendamentos(config):
    """Sobe a thread do executor uma única vez por processo.

    A checagem por nome de thread é o que garante o "uma vez", e vale para
    qualquer chamador: o Streamlit reexecuta o script a cada interação, então
    uma flag de módulo seria zerada a cada rerun. Antes isso dependia de
    `st.cache_resource`; agora não depende de Streamlit nenhum, o que permite
    subir o executor também de um processo próprio.
    """
    if any(t.name == EXECUTOR_NOME_THREAD and t.is_alive() for t in threading.enumerate()):
        logger.info("Executor de agendamentos já estava rodando; não subi outro.")
        return None

    destravar_execucoes_interrompidas()

    t = threading.Thread(
        target=_loop_executor, args=(config,), name=EXECUTOR_NOME_THREAD, daemon=True
    )
    t.start()
    return t

