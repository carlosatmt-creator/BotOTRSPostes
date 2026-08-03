"""Execução dos chamados agendados: a primitiva e o laço em segundo plano."""
import json
import logging
import os
import threading
import time
from datetime import datetime

from core.banco import (AG_ERRO, AG_EXECUTADO, _finalizar_agendamento,
                        registrar_progresso,
                        _remover_anexos_agendamento, agendamentos_a_executar,
                        devolver_agendamento_para_pendente, marcar_para_revisao,
                        obter_agendamento, reivindicar_agendamento,
                        salvar_chamado_historico,
                        destravar_execucoes_interrompidas)
from core.config import agora_br
from core.robo import OTRSRobot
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

def _loop_executor(config, parar=None):
    """Laço principal. `parar` é um Event opcional para encerrar com ordem."""
    logger.info(f"Executor de agendamentos iniciado (ciclo de {EXECUTOR_INTERVALO_S}s).")
    while not (parar and parar.is_set()):
        houve_trabalho = False
        try:
            executados, _ = _ciclo_executor(config)
            houve_trabalho = executados > 0
        except Exception:
            # Nunca deixar o laço morrer: se ele cair, os agendamentos param
            # de disparar silenciosamente, que é o pior desfecho possível.
            logger.exception("[executor] erro no ciclo; seguindo para o próximo.")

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

