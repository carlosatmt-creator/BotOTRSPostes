"""Execução dos chamados agendados: a primitiva e o laço do executor."""
import json
import logging
import os
import time
from datetime import datetime, timedelta

from core.banco import (AG_ERRO, AG_EXECUTADO, AG_PENDENTE, _finalizar_agendamento,
                        registrar_progresso,
                        _remover_anexos_agendamento, agendamentos_a_executar,
                        anotar_ultimo_erro, atualizar_status_no_historico,
                        devolver_agendamento_para_pendente, marcar_para_revisao,
                        numeros_para_verificar, numeros_sem_ticket_id,
                        obter_agendamento, reabrir_agendamento, registrar_ticket_ids,
                        reivindicar_agendamento,
                        salvar_chamado_historico, verificacao_mais_recente,
                        destravar_execucoes_interrompidas)
import core.fechamento as _fe
from core.cidades import obter_regiao_cidade, recarregar_cidades_se_mudou
from core.config import LOG_DIR, agora_br, automacao_pausada
from core.destinos import DESTINO_FLOWISP, destino_da_empresa, destino_do_agendamento
from core.flowisp import ClienteFlowISP, ErroFlowISP, TalvezCriou
from core.robo import ChamadoJaExiste, OTRSRobot, montar_corpo_do_chamado
from core.saude import (alertar_chamados_sem_aviso,
                        alertar_execucoes_que_falharam, alertar_se_preciso,
                        ler_login_recusado, limpar_login_recusado,
                        registrar_heartbeat, registrar_login_recusado)
from core.seguranca import (adquirir_lock_automacao, automacao_em_andamento,
                            liberar_lock_automacao)
from core.validacao import validar_dados
from core.whatsapp import notificar_supervisor_whatsapp

logger = logging.getLogger(__name__)

def _encerrar_como_erro(ag_id, erro, chamado_pai=None, chamado_filho=None):
    """Fecha o agendamento como AG_ERRO sem NUNCA levantar.

    É o último passo dos dois tratadores de exceção de `executar_agendamento`.
    Se ele próprio falhasse (banco ocupado, disco cheio), a exceção subiria com
    o agendamento ainda em 'executando' — e o arranque seguinte o devolveria
    para 'pendente', mandando executar de novo algo que pode já ter aberto
    chamado no OTRS. Deixar em 'executando' e gritar no log é o lado seguro:
    chamado duplicado não tem desfazer.
    """
    try:
        _finalizar_agendamento(ag_id, AG_ERRO, chamado_pai, chamado_filho, erro=erro)
        return True
    except Exception:
        logger.exception(
            f"[agendamento #{ag_id}] NÃO foi possível gravar o encerramento com erro; "
            f"o registro segue em 'executando'. Confira no OTRS se o chamado foi aberto "
            f"antes de mandar executar de novo."
        )
        return False

# RETENTATIVA DE FALHA TRANSITÓRIA DE LOGIN (v1.61.0). Em 04/11/2026 o
# certificado do OTRS venceu e foi renovado em menos de uma hora, mas o #208
# tinha falhado e só voltou porque um humano o reabriu — "a tempo" por sorte.
# Certificado, site fora e limite de sessões passam sozinhos; senha recusada e
# tela inesperada NÃO (repetir só martela a conta). A espera cresce
# (10 → 20 → 40 min, ~70 min no total, o que cobre a renovação do incidente) e
# depois disso vira `AG_ERRO` com 503 e WhatsApp, como sempre foi.
#
# Só vale para falha de LOGIN: ele vem antes de qualquer coisa criada no OTRS,
# então repetir não pode duplicar chamado. E a tentativa seguinte passa pelo
# guarda de duplicata mesmo assim (`tentativas > 0`).
FALHAS_TRANSITORIAS = ("certificado", "indisponivel", "sessao")
ESPERA_RETENTATIVA_MIN = (10, 20, 40)


def _agendar_retentativa(ag, robot, avisar):
    """Devolve o agendamento à fila com espera, se a falha for transitória.

    True se TRATOU a falha (reagendou, ou tentou e deixou em `AG_ERRO` com o
    motivo honesto); False se não era caso de retentativa — e então quem chama
    encerra como erro. Nunca levanta; qualquer problema deixa o agendamento em
    `AG_ERRO`, que é o lado seguro (alerta e reabertura manual).
    """
    try:
        tipo = getattr(robot, "tipo_falha", None)
        anteriores = int(ag.get("tentativas") or 0)
        if tipo not in FALHAS_TRANSITORIAS or anteriores >= len(ESPERA_RETENTATIVA_MIN):
            return False
        espera = ESPERA_RETENTATIVA_MIN[anteriores]
        motivo = getattr(robot, "motivo_falha", None) or "falha de login"
        # Em etapas, e a ordem importa: grava o erro com o motivo HONESTO (e
        # conta a tentativa), reabre, e só então anota a promessa de nova
        # tentativa. Uma queda no meio deixa `AG_ERRO` — alarme —, nunca um
        # agendamento perdido; e reabertura que falha não deixa a tela
        # prometendo uma tentativa que não vai acontecer.
        _finalizar_agendamento(ag["id"], AG_ERRO, erro=motivo)
        if not reabrir_agendamento(ag["id"], executar_em=agora_br() + timedelta(minutes=espera)):
            avisar(f"❌ Falha transitória de login ({tipo}), mas não consegui reagendar; fica em erro.")
            return True
        anotar_ultimo_erro(
            ag["id"],
            f"{motivo} Nova tentativa em {espera} min "
            f"({anteriores + 1} de {len(ESPERA_RETENTATIVA_MIN)}).")
        avisar(f"🔁 Falha transitória de login ({tipo}); nova tentativa em {espera} min.")
        return True
    except Exception:
        logger.exception(f"[agendamento #{ag.get('id')}] não consegui reagendar a retentativa")
        return False


def _recarregar_config(config):
    """Relê o `.env` antes de montar o robô.

    O executor é o ÚNICO processo que roda o robô, e instanciava o
    `ConfigManager` uma vez, no arranque. Trocar a senha do OTRS pela aba
    Configurações gravava o `.env` (pela API, outro container) e não chegava
    aqui até alguém reiniciar o `otrs_executor` — enquanto a própria rota
    respondia "as execuções seguintes já usam os valores novos".

    Falhar ao reler não impede a execução: segue com o que já tinha, que é
    o comportamento de antes.
    """
    if config is None:
        return
    try:
        config.load()
    except Exception:
        logger.exception("não consegui reler o .env; sigo com a configuração anterior")


def executar_agendamento(config, ag, status_cb=None):
    """Roda o robô para um agendamento já gravado. Devolve (sucesso, pai, filho).

    Deliberadamente sem nenhuma chamada de interface: quem executa isto é um
    processo que não tem tela nenhuma. Erros são capturados e viram status no
    banco, nunca exceção para quem chama.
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

    # Um rótulo só, usado para PEDIR e para SOLTAR a trava: soltá-la sem dizer
    # quem é derrubava a trava de outro dono se esta execução passasse dos 15
    # min de expiração e alguém já a tivesse assumido.
    quem_da_trava = f"agendamento #{ag['id']}"
    no_flowisp = False

    # Da reivindicação até a trava, tudo dentro de um try/except: qualquer
    # coisa inesperada aqui (JSON corrompido no banco, erro de I/O ao reler
    # cidades.json, falha ao consultar a trava) tem que terminar o
    # agendamento como AG_ERRO, nunca escapar como exceção. Sem este cercado,
    # o agendamento já reivindicado ficava preso em "executando" para sempre
    # (só `destravar_execucoes_interrompidas()` no arranque desprendia), e a
    # exceção subia até `_ciclo_executor`, abortando o `for` e pulando os
    # OUTROS agendamentos vencidos desta mesma rodada.
    try:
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
        #
        # E antes de validar, relê o cidades.json se OUTRO processo o alterou: quem
        # grava pela aba Configurações é o container da API, e sem isto o executor
        # continuaria com o mapa do próprio arranque — recusando uma cidade que já
        # tinha sido cadastrada, sem qualquer jeito de o operador corrigir sozinho.
        recarregar_cidades_se_mudou()
        _recarregar_config(config)
        erros = validar_dados(dados)
        if erros:
            msg = "; ".join(erros)
            avisar(f"❌ Validação falhou na hora de executar: {msg}")
            _finalizar_agendamento(ag["id"], AG_ERRO, erro=f"Validação: {msg}")
            return False, None, None
        # A regional sai do `cidades.json` de AGORA, não da hora de agendar: é
        # por ela que o robô escolhe a fila do filho. Corrigir a regional de
        # uma cidade pela aba Configurações não alcançava o que já estava
        # agendado — o chamado ia para a equipe da regional antiga.
        regiao_atual = obter_regiao_cidade(dados.get("empresa"), dados.get("cidade"))
        if regiao_atual and regiao_atual != dados.get("regiao"):
            avisar(f"🔁 Regional atualizada: {dados.get('regiao') or '—'} → {regiao_atual}")
            dados["regiao"] = regiao_atual

        # Uai Telecom (v1.67.0): vai para o FlowISP, por API. NÃO pega a trava
        # de automação — ela existe para o OTRS não ter duas sessões do mesmo
        # usuário (convenção 13/14), e o FlowISP não abre navegador nem sessão
        # concorrente. Segurar a trava ali faria uma tarefa de 2s esperar uma
        # consulta de status do OTRS.
        if destino_da_empresa(dados.get("empresa")) == DESTINO_FLOWISP:
            no_flowisp = True
        else:
            lock_obtido, dono = adquirir_lock_automacao(quem=quem_da_trava)
    except Exception as e:
        logger.exception(f"[agendamento #{ag['id']}] erro inesperado antes de abrir o navegador")
        _encerrar_como_erro(ag["id"], f"{type(e).__name__}: {e}")
        return False, None, None

    if no_flowisp:
        return _executar_no_flowisp(config, ag, dados, avisar)

    if not lock_obtido:
        # Não é erro: outra automação está rodando. Fica pendente e tenta
        # de novo no próximo ciclo - marcar como erro aqui perderia o chamado.
        quem_esta = (dono or {}).get("quem", "desconhecido")
        # DEVOLVER PRIMEIRO, AVISAR DEPOIS. O agendamento já está reivindicado
        # ("executando"); devolvê-lo para pendente é o que impede que ele fique
        # preso até o próximo restart do processo. `avisar()` grava progresso no
        # mesmo banco e é só informação de tela - se ele falhasse ANTES (banco
        # ocupado, disco cheio), a exceção pulava a devolução e o chamado nunca
        # mais era tentado. Cada um no seu try/except pelo mesmo motivo: este
        # trecho está fora do cercado que protege o resto da função.
        try:
            devolver_agendamento_para_pendente(ag["id"])
        except Exception:
            logger.exception(
                f"[agendamento #{ag['id']}] falhou ao devolver para pendente depois da trava "
                f"ocupada; ele pode ter ficado preso em 'executando' até o próximo arranque."
            )
        try:
            avisar(f"⏳ Outra automação em andamento ({quem_esta}); adiando este agendamento.")
        except Exception:
            logger.exception(f"[agendamento #{ag['id']}] falha ao registrar o adiamento; seguindo.")
        return False, None, None

    # Fora do try: se a exceção vier DEPOIS de `robot.executar()` (ao gravar o
    # histórico, ao notificar), o número do pai já existe e precisa sobreviver
    # até o tratador — senão o chamado fica aberto no OTRS sem ninguém saber.
    # O do FILHO pelo mesmo motivo, e não só o do pai: se `salvar_chamado_historico()`
    # ou a notificação estourarem depois de uma execução que deu certo, os DOIS
    # chamados já existem no OTRS, e uma linha de erro que só cita o pai leva o
    # operador a mandar executar de novo — abrindo um segundo par.
    chamado_pai = None
    chamado_filho = None
    try:
        robot = OTRSRobot(config, status_callback=avisar)
        # O guarda de duplicata só liga em RETENTATIVA. Na primeira vez não
        # há o que duplicar, e cobrar a busca sempre seria pagar 1,2s em
        # todo chamado por um risco que só nasce depois de uma falha.
        #
        # `tentativas > 0` é o sinal certo e não `status == AG_ERRO`: um
        # agendamento reaberto pela tela volta a `pendente`, então o status
        # já não lembra que ele rodou. O contador lembra.
        ja_tentou = int(ag.get('tentativas') or 0) > 0
        sucesso, chamado_pai, chamado_filho = robot.executar(
            dados, conferir_duplicata=ja_tentou)

        # Colhido durante a criação. Depois de `salvar_chamado_historico`, que é
        # quem cria a linha que este UPDATE procura — e nas DUAS saídas que
        # gravam histórico, inclusive a que falhou depois de criar o pai.
        ids_colhidos = getattr(robot, "ticket_ids_lidos", None) or {}

        if sucesso:
            salvar_chamado_historico(dados.get("assunto"), chamado_pai, chamado_filho)
            registrar_ticket_ids(ids_colhidos)
            # FINALIZA ANTES DO WHATSAPP. O chamado já existe no OTRS a partir
            # daqui, e o envio pode levar mais de 20s com PDF em base64. Se o
            # processo morresse nessa janela, o registro ficava em
            # 'executando', `destravar_execucoes_interrompidas()` o devolvia a
            # 'pendente' e ele rodava DE NOVO -- o guarda de duplicata pegaria,
            # mas como AG_ERRO, com 503 e alerta por um chamado que deu certo.
            _finalizar_agendamento(ag["id"], AG_EXECUTADO, chamado_pai, chamado_filho)
            # Um chamado foi criado: o login funciona. Sem isto o alarme de
            # "login recusado" ficava aceso depois de a senha ser corrigida, até
            # a próxima consulta de status — que pode ser horas depois.
            limpar_login_recusado()
            if ag.get("enviar_whats"):
                # Os anexos SÓ saem depois: é a única janela em que os arquivos
                # ainda existem em disco, e o WhatsApp manda a foto. Remover
                # junto com a finalização quebraria o envio. Best-effort.
                notificar_supervisor_whatsapp(
                    config, dados, chamado_filho, dados["arquivos"], status_cb=avisar,
                    ticket_id_filho=ids_colhidos.get(str(chamado_filho or "")),
                )
            _remover_anexos_agendamento(ag["id"])
            avisar(f"✅ Chamados criados — pai {chamado_pai}, filho {chamado_filho}.")
        elif chamado_pai:
            # Falhou DEPOIS de criar o pai: o chamado existe no OTRS e não pode
            # ficar invisível (mesma regra do fluxo manual, v1.8.0).
            salvar_chamado_historico(dados.get("assunto"), chamado_pai, None)
            registrar_ticket_ids(ids_colhidos)
            _finalizar_agendamento(ag["id"], AG_ERRO, chamado_pai, None,
                                   erro="Falhou após criar o chamado pai (sem filho)")
            # Com pai, `reabrir_agendamento()` recusa: estes anexos não serão
            # usados de novo por aqui, e a foto já está no corpo do pai no
            # OTRS, de onde se divide o filho à mão.
            _remover_anexos_agendamento(ag["id"])
            avisar(f"❌ Falhou após criar o pai {chamado_pai}; registrado no histórico sem filho.")
        else:
            # O motivo que o robô descobriu (certificado, senha, OTRS fora…) no
            # lugar do texto fixo: é o que o WhatsApp, o 503 e o cartão "Precisa
            # de ação" mostram, e era o que mandava conferir senha com o
            # certificado vencido.
            if _agendar_retentativa(ag, robot, avisar):
                return sucesso, chamado_pai, chamado_filho
            _finalizar_agendamento(
                ag["id"], AG_ERRO,
                erro=getattr(robot, "motivo_falha", None) or "A automação falhou (ver log)")
            avisar("❌ A automação falhou.")
        return sucesso, chamado_pai, chamado_filho
    except ChamadoJaExiste as e:
        # O robo achou chamado com este assunto ANTES de preencher nada.
        # Ninguem decide sozinho aqui: nem abre o segundo, nem atribui o
        # encontrado. Atribuir seria pior -- um homonimo legitimo faria o
        # sistema deixar de abrir um chamado necessario, em silencio.
        #
        # Vira AG_ERRO com os numeros na mensagem, entao entra em
        # `agendamentos_com_erro` (503 no /api/saude) e dispara WhatsApp
        # como qualquer falha: alguem olha e decide em minutos.
        numeros = ', '.join(e.numeros)
        logger.warning("[agendamento #%s] ja existe chamado com este assunto: %s", ag["id"], numeros)
        _encerrar_como_erro(ag["id"],
                            "Ja existe chamado com este assunto no OTRS "
                            "(%s). Confira antes de abrir outro." % numeros)
        avisar("🛑 Ja existe chamado com este assunto: %s" % numeros)
        return False, None, None
    except Exception as e:
        logger.exception(f"[agendamento #{ag['id']}] erro inesperado")
        _encerrar_como_erro(ag["id"], f"{type(e).__name__}: {e}", chamado_pai, chamado_filho)
        return False, chamado_pai, chamado_filho
    finally:
        liberar_lock_automacao(quem=quem_da_trava)

def _executar_no_flowisp(config, ag, dados, avisar):
    """Cria a tarefa da Uai Telecom no FlowISP. Devolve (sucesso, tarefa_id, None).

    O agendamento JÁ está reivindicado e validado. Três desfechos:

    - erro ANTES de a tarefa existir (login, time/tipo/responsável, 4xx):
      AG_ERRO, e reabrir é seguro;
    - `TalvezCriou` (o POST não respondeu): AG_ERRO mandando conferir no
      FlowISP antes de reabrir;
    - tarefa criada: AG_EXECUTADO, mesmo que responsável ou anexo tenham
      falhado — isso vai para `ultimo_erro` como aviso, e NUNCA vira erro,
      porque reabrir criaria a segunda tarefa igual.

    Em retentativa (`tentativas > 0`) confere antes se já existe tarefa com o
    mesmo título, pela mesma razão do guarda de duplicata do OTRS.
    """
    titulo = (dados.get("assunto") or "").strip()
    tarefa_id = None
    try:
        avisar("🌐 Abrindo a tarefa no FlowISP (Uai Telecom)…")
        with ClienteFlowISP.da_config(config) as cliente:
            if int(ag.get("tentativas") or 0) > 0:
                existentes = cliente.tarefas_com_titulo(titulo)
                if existentes:
                    msg = (f"Já existe tarefa com este título no FlowISP "
                           f"({', '.join(existentes)}). Confira antes de abrir outra.")
                    _encerrar_como_erro(ag["id"], msg)
                    avisar(f"🛑 {msg}")
                    return False, None, None
            res = cliente.criar_tarefa(titulo, montar_corpo_do_chamado(dados),
                                       dados.get("data"), dados.get("responsaveis"),
                                       dados.get("arquivos") or [])
        tarefa_id = res["id"]
        salvar_chamado_historico(titulo, tarefa_id, None, destino=DESTINO_FLOWISP)
        avisos = "; ".join(res["avisos"])
        _finalizar_agendamento(ag["id"], AG_EXECUTADO, tarefa_id, None,
                               erro=f"Tarefa criada, mas: {avisos}" if avisos else None)
        _remover_anexos_agendamento(ag["id"])
        if avisos:
            avisar(f"⚠️ Tarefa criada no FlowISP, mas: {avisos}")
        else:
            avisar(f"✅ Tarefa criada no FlowISP: {titulo}")
        return True, tarefa_id, None
    except TalvezCriou as e:
        logger.warning(f"[agendamento #{ag['id']}] {e}")
        _encerrar_como_erro(ag["id"], str(e))
        avisar(f"❓ {e}")
        return False, None, None
    except ErroFlowISP as e:
        logger.warning(f"[agendamento #{ag['id']}] FlowISP: {e}")
        _encerrar_como_erro(ag["id"], f"FlowISP: {e}")
        avisar(f"❌ FlowISP: {e}")
        return False, None, None
    except Exception as e:
        logger.exception(f"[agendamento #{ag['id']}] erro inesperado no FlowISP")
        # Se a tarefa já existe, o erro PRECISA dizer qual: sem o id, alguém
        # reabriria e nasceria a segunda tarefa.
        if tarefa_id:
            _encerrar_como_erro(ag["id"], f"Tarefa {tarefa_id} JÁ CRIADA no FlowISP, mas "
                                          f"{type(e).__name__}: {e}", tarefa_id)
        else:
            _encerrar_como_erro(ag["id"], f"{type(e).__name__}: {e}")
        return False, tarefa_id, None


# --- EXECUTOR ---
# O laço roda como PROCESSO PRÓPRIO (`executor_main.py`, container
# `otrs_executor`), e não como cron/systemd: assim ele sobe junto com o
# container e não depende de ninguém abrir página nenhuma.
#
# O preço é depender do container estar rodando: se ele cair, nada dispara até
# subir de novo - por isso a recuperação de vencidos no arranque. Vale conferir
# que a política de restart do container é `unless-stopped`.
# Intervalo entre varreduras quando NÃO há nada na fila. Configurável porque a
# latência aceitável muda conforme o uso: para agendamento em D-1, 60s é
# irrelevante; para alguém esperando na tela o chamado começar, é uma
# eternidade. Havendo fila, o executor não dorme entre um item e outro.
EXECUTOR_INTERVALO_S = int(os.getenv("OTRS_EXECUTOR_INTERVALO_S", "15"))

def _ciclo_executor(config, destinos=None):
    """Um passo: manda para revisão o que expirou e executa o que está na hora.

    `destinos` (v1.67.0) restringe QUEM executa: com o OTRS pausado, o laço
    passa `{"flowisp"}` e os agendamentos do OTRS ficam pendentes, intocados.
    A revisão (obra que já passou) vale para todos: só marca, não abre nada.
    """
    executar, revisar = agendamentos_a_executar()
    if destinos is not None:
        executar = [ag for ag in executar if destino_do_agendamento(ag) in destinos]

    # Cada agendamento isolado no seu próprio try/except: uma falha ao marcar
    # UM para revisão (ou ao executar UM) não pode abortar o `for` e deixar os
    # DEMAIS desta mesma rodada sem tratamento nenhum - o de criar chamado
    # (`executar`) é o que mais importa, e ele nem seria alcançado se o `for`
    # de `revisar`, que roda antes, quebrasse no meio.
    for ag in revisar:
        try:
            marcar_para_revisao(
                ag["id"],
                f"Venceu em {ag['executar_em']} e a obra ({ag.get('data_obra')}) já passou.",
            )
        except Exception:
            logger.exception(f"[executor] erro ao marcar agendamento #{ag.get('id')} para revisão; seguindo.")

    # Conta o que REALMENTE saiu de 'pendente' nesta rodada, não quantos
    # candidatos havia. É o número que `_loop_executor` usa para decidir entre
    # voltar já ou dormir: com uma trava órfã de outro processo (que só expira
    # em 15 min), TODOS os vencidos são adiados e devolvidos para pendente, e
    # contá-los como trabalho fazia o laço rodar sem pausa nenhuma —
    # reivindicando, devolvendo e gravando progresso em disco a cada volta,
    # durante 15 minutos, sem que nada pudesse avançar.
    processados = 0
    for ag in executar:
        try:
            previsto = datetime.fromisoformat(ag["executar_em"])
            inicio = agora_br()
            atraso_min = int((inicio - previsto).total_seconds() // 60)
            sucesso, pai, filho = executar_agendamento(config, ag)
            # Log de auditoria numa linha só: previsto, real, atraso e desfecho.
            # É por aqui que se investiga um agendamento que não saiu como esperado.
            atual = obter_agendamento(ag["id"]) or {}
            adiado = atual.get("status") == AG_PENDENTE
            if not adiado:
                processados += 1
            resultado = "OK" if sucesso else f"FALHOU ({atual.get('ultimo_erro') or 'adiado'})"
            logger.info(
                f"[executor] agendamento #{ag['id']} | previsto {previsto.strftime('%d/%m/%Y %H:%M')} "
                f"| real {inicio.strftime('%d/%m/%Y %H:%M')} | atraso {atraso_min}min "
                f"| resultado {resultado} | pai {pai or '-'} | filho {filho or '-'}"
            )
        except Exception:
            # `executar_agendamento` já trata os próprios erros e devolve status;
            # chegar uma exceção até aqui é o inesperado (ex.: `executar_em`
            # malformado, banco indisponível no `obter_agendamento` de auditoria).
            # Logar e seguir para o próximo agendamento da fila, não derrubar o
            # ciclo inteiro.
            logger.exception(f"[executor] erro inesperado processando agendamento #{ag.get('id')}; seguindo para o próximo.")
            # NÃO conta como processado de propósito: uma causa permanente (um
            # `executar_em` malformado, que levanta em toda passagem) faria o
            # laço girar sem pausa para sempre. Contando só o que mudou de
            # estado, o pior caso vira uma linha de log por ciclo.
    return processados, len(revisar)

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
# Teto por rodada: o tempo segurando a trava precisa ser previsível mesmo se o
# histórico crescer. O que sobrar vai na rodada seguinte: `numeros_para_verificar`
# põe na frente quem foi verificado há mais tempo e corta sem partir registro.
STATUS_MAX_POR_RODADA = int(os.getenv("OTRS_STATUS_MAX_POR_RODADA", "30"))

# --- QUANDO a consulta automática roda ---
# Até a v1.43.0 era "de 6 em 6 horas", contado a partir da última verificação.
# Dois defeitos: o relógio ANDAVA (uma consulta manual às 11h empurrava a
# automática para as 17h) e boa parte das rodadas caía de madrugada, quando
# ninguém está olhando — enquanto a tarde inteira podia ficar sem atualizar.
# Agora são horários fixos de horário comercial, que é quando o status importa.
def _ler_horarios(chave, padrao):
    """Lê "8,10,14" do ambiente. Entrada inválida é ignorada item a item.

    Um valor errado aqui não pode derrubar o import do módulo — o executor
    inteiro deixaria de subir por causa de um typo no `.env`.
    """
    horas = set()
    for parte in (os.getenv(chave) or padrao).split(","):
        parte = parte.strip()
        if not parte:
            continue
        try:
            hora = int(parte)
        except ValueError:
            logger.warning(f"⚠️ {chave}: '{parte}' não é uma hora válida; ignorado.")
            continue
        if 0 <= hora <= 23:
            horas.add(hora)
        else:
            logger.warning(f"⚠️ {chave}: hora {hora} fora de 0-23; ignorada.")
    return tuple(sorted(horas))

HORARIOS_STATUS = _ler_horarios("OTRS_STATUS_HORARIOS", "8,10,14,16,17")
HORARIOS_STATUS_SABADO = _ler_horarios("OTRS_STATUS_HORARIOS_SABADO", "8,10")

def horarios_previstos(momento):
    """Horários de consulta automática no dia de `momento`. Domingo: nenhum."""
    dia = momento.weekday()          # 0=segunda ... 5=sábado, 6=domingo
    if dia <= 4:
        return HORARIOS_STATUS
    if dia == 5:
        return HORARIOS_STATUS_SABADO
    return ()

def horario_previsto_mais_recente(agora):
    """O último horário previsto que já chegou, ou None se não há nenhum.

    Recua até 7 dias de propósito: é o que faz o executor perceber, ao voltar
    do ar, que perdeu a janela — e consultar UMA vez, em vez de esperar o
    próximo horário. Cobre domingo, feriado e container parado, com a mesma
    lógica da recuperação de agendamentos vencidos.
    """
    base = agora.replace(minute=0, second=0, microsecond=0)
    for recuo in range(8):
        dia = base - timedelta(days=recuo)
        for hora in sorted(horarios_previstos(dia), reverse=True):
            candidato = dia.replace(hour=hora)
            if candidato <= agora:
                return candidato
    return None

def deve_consultar_status(ultima, agora=None):
    """True se passou um horário previsto que a última verificação não cobriu.

    Compara com o HORÁRIO, não com o tempo decorrido: é o que impede uma
    consulta manual de empurrar a automática para frente. Clicar "Atualizar
    agora" às 9h59 não cancela a das 10h.
    """
    agora = agora or agora_br()
    alvo = horario_previsto_mais_recente(agora)
    if alvo is None:
        return False
    return ultima is None or ultima < alvo

PEDIDO_STATUS_FILE = os.path.join(LOG_DIR, ".pedido_status.json")
# Andamento da consulta em curso, para a tela mostrar "4 de 12" em vez de um
# "consultando…" sem fim. Arquivo, e não memória, porque quem escreve é o
# executor e quem lê é a API — processos diferentes, containers diferentes.
PROGRESSO_STATUS_FILE = os.path.join(LOG_DIR, ".progresso_status.json")


def registrar_progresso_da_consulta(lidos, total):
    """Carimba o andamento. Nunca levanta: é informação de tela, não trabalho."""
    try:
        with open(PROGRESSO_STATUS_FILE, "w", encoding="utf-8") as f:
            json.dump({"lidos": lidos, "total": total,
                       "em": agora_br().isoformat()}, f)
    except OSError:
        pass


def limpar_progresso_da_consulta():
    try:
        os.remove(PROGRESSO_STATUS_FILE)
    except OSError:
        pass


def progresso_da_consulta():
    """{"lidos": n, "total": n} da consulta em curso, ou None.

    Só vale enquanto a consulta roda: quem chama junta isto com
    `consulta_de_status_em_andamento()`, senão um arquivo esquecido depois de
    uma queda mostraria progresso de uma consulta que já morreu.
    """
    try:
        with open(PROGRESSO_STATUS_FILE, encoding="utf-8") as f:
            dados = json.load(f)
        return {"lidos": int(dados["lidos"]), "total": int(dados["total"])}
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None
# Rótulo gravado na trava. A tela usa isto para distinguir "consultando status"
# de "abrindo chamado" — são esperas muito diferentes para quem olha.
QUEM_STATUS = "atualização de status"

def consulta_de_status_em_andamento():
    """True enquanto a consulta de status está rodando de fato.

    Complementa `pedido_de_status_pendente()`, que só cobre a espera ANTES de
    começar. Entre consumir o pedido e terminar a consulta passa ~1 min em que
    os dois precisam ser verdadeiros para a tela não mentir.
    """
    dono = automacao_em_andamento()
    return bool(dono and dono.get("quem") == QUEM_STATUS)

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

# Quando a consulta de status teve o LOGIN recusado pela última vez. Sem isto,
# nada era carimbado em `status_verificado_em`, `deve_consultar_status()` seguia
# verdadeiro, e o executor tentava logar de novo a cada ciclo (~15-30s). Em
# 27/10/2026 a senha do robô foi trocada no OTRS e foram dezenas de tentativas
# seguidas — o caminho para o Znuny bloquear a conta, que é a MESMA que abre
# chamado. Arquivo, e não memória, para um restart do container não zerar a
# espera e voltar a martelar.
#
# O arquivo e as três funções moram em `core.saude` desde a v1.59.0: o
# `/saude` também precisa lê-lo, para a falha virar alarme.
def _registrar_login_recusado(motivo=None):
    registrar_login_recusado(motivo)


def _login_recusado_em():
    """Momento do último login recusado na consulta de status, ou None."""
    falha = ler_login_recusado()
    return falha["em"] if falha else None


def _ciclo_status(config, forcado=False):
    """Consulta o estado dos chamados abertos no OTRS. Devolve quantos leu.

    Somente leitura: abre o AgentTicketZoom e lê o selo do estado. Cede lugar
    para a criação de chamado sempre — se a trava estiver ocupada, desiste e
    tenta na próxima. Uma consulta atrasada não custa nada; um chamado atrasado
    custa.

    Login recusado conta como horário COBERTO: a próxima tentativa automática
    fica para o próximo horário de `OTRS_STATUS_HORARIOS` (no mínimo 1h, já que
    são horas cheias). O pedido manual fura a espera — quem acabou de corrigir
    a senha não pode esperar horas para ver se deu certo. A criação de chamado
    não passa por aqui e segue tentando normalmente.
    """
    tentativas = [m for m in (verificacao_mais_recente(), _login_recusado_em()) if m]
    if not forcado and not deve_consultar_status(max(tentativas, default=None)):
        return 0

    numeros = numeros_para_verificar(somente_pendentes=True,
                                     maximo=STATUS_MAX_POR_RODADA)
    if not numeros:
        # Nada a consultar. O pedido manual precisa morrer aqui mesmo assim,
        # senão a tela fica em "consultando" para sempre esperando um trabalho
        # que nunca vai existir.
        _consumir_pedido_de_status()
        return 0

    lock_obtido, dono = adquirir_lock_automacao(quem=QUEM_STATUS)
    if not lock_obtido:
        quem_esta = (dono or {}).get("quem", "desconhecido")
        logger.info(f"[status] trava ocupada ({quem_esta}); deixo para a próxima rodada.")
        # PEDIDO PRESERVADO de propósito: nada foi consultado, então consumi-lo
        # aqui perderia o clique do operador em silêncio — ele veria o aviso
        # sumir sem nada acontecer, e o automático só viria horas depois.
        return 0

    try:
        # Só agora, com a trava na mão e a consulta prestes a rodar. Um pedido
        # que chegue DEPOIS desta linha sobrevive para a próxima rodada, que é
        # o certo: ele quer dados mais novos do que os desta passada.
        _consumir_pedido_de_status()
        _recarregar_config(config)
        robot = OTRSRobot(config)
        registrar_progresso_da_consulta(0, len(numeros))
        # Só quem ainda não tem o ID paga a tela do chamado; o resto vai pela
        # busca CSV. Em 14/10/2026 o conjunto estava VAZIO — todos os 26 IDs
        # gravados —, então na prática a consulta inteira passou a ir pela
        # busca. A coleta pela varredura não sumiu: virou exceção, que é o que
        # a convenção 7 exige que continue existindo.
        estados = robot.consultar_status_chamados(
            numeros, ao_progredir=registrar_progresso_da_consulta,
            precisam_ticket_id=numeros_sem_ticket_id())
        if getattr(robot, "login_recusado", False):
            _registrar_login_recusado(getattr(robot, "motivo_falha", None))
            logger.warning(
                "[status] login no OTRS falhou (%s); próxima consulta automática "
                "só no próximo horário previsto." % (
                    getattr(robot, "motivo_falha", None) or "motivo desconhecido")
            )
            return 0
        # Algo foi lido: o login funciona, e o alarme de login recusado (e o
        # backoff) deixa de valer sem esperar o carimbo envelhecer.
        if estados:
            limpar_login_recusado()
        alterados = atualizar_status_no_historico(estados)
        # Colhido de graça na mesma passada. Só preenche o que está vazio, então
        # depois que a criação passar a gravar o ID isto vira no-op — e segue
        # existindo como rede: é o que permite a coleta na criação falhar sem
        # consequência, porque a varredura seguinte conserta.
        registrar_ticket_ids(getattr(robot, "ticket_ids_lidos", None) or {})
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
        # Antes de soltar a trava: entre uma coisa e outra a tela poderia ler
        # "consulta parada" com progresso de 12/12 pendurado.
        limpar_progresso_da_consulta()
        liberar_lock_automacao(quem=QUEM_STATUS)

QUEM_FECHAMENTO = "fechamento"


def fechamento_em_andamento():
    """True enquanto o executor está lendo filhos ou fechando pais."""
    dono = automacao_em_andamento()
    return bool(dono and dono.get("quem") == QUEM_FECHAMENTO)


def _ciclo_fechamento(config):
    """Atende os pedidos da aba Fechamento. Devolve quantos itens tratou.

    Roda com a fila de CRIAÇÃO vazia e cede a trava como a consulta de status:
    ocupada, desiste e tenta no ciclo seguinte — os pedidos seguem `pendente`.
    Só reivindica depois de ter a trava, para nada ficar em `executando` à toa.

    Login recusado: os FECHAMENTOS viram erro com o motivo (o operador pede de
    novo depois de resolver), e as LEITURAS também — repetir a cada ciclo de
    15s abriria um Chromium atrás do outro sem resolver nada.
    """
    leituras = _fe.leituras_pendentes()
    pedidos = _fe.fechamentos_pendentes()
    if not leituras and not pedidos:
        return 0

    lock_obtido, dono = adquirir_lock_automacao(quem=QUEM_FECHAMENTO)
    if not lock_obtido:
        logger.info(f"[fechamento] trava ocupada ({(dono or {}).get('quem', '?')}); "
                    f"fica para o próximo ciclo.")
        return 0
    try:
        leituras = [l for l in leituras if _fe.reivindicar_leitura(l["chamado_filho"])]
        pedidos = [p for p in pedidos if _fe.reivindicar_fechamento(p["id"])]
        if not leituras and not pedidos:
            return 0
        _recarregar_config(config)
        robot = OTRSRobot(config)
        try:
            resultado = robot.trabalhar_fechamento(leituras, pedidos)
        except Exception as e:
            # Falha ANTES de qualquer envio conhecida não há: o robô pode ter
            # morrido depois de um Enviar. Erro com pedido de conferência.
            logger.exception("[fechamento] o robô falhou")
            resultado = {"leituras": {}, "fechamentos": {}}
            robot.motivo_falha = robot.motivo_falha or f"{type(e).__name__}: {e}"

        motivo_geral = getattr(robot, "motivo_falha", None) or "o robô não devolveu resultado"
        for l in leituras:
            res = resultado["leituras"].get(l["chamado_filho"])
            if res and res[0] == "ok":
                _fe.gravar_respostas(l["chamado_filho"], res[1])
            else:
                _fe.falhar_leitura(l["chamado_filho"], res[1] if res else motivo_geral)

        for p in pedidos:
            res = resultado["fechamentos"].get(p["id"])
            if not res:
                _fe.falhar_fechamento(p["id"], f"Não executado: {motivo_geral}. Confira no "
                                                f"OTRS antes de pedir de novo.")
                continue
            if res.get("ok"):
                _fe.concluir_fechamento(p["id"], res.get("estado"))
                # O histórico passa a refletir o fechamento na hora, sem esperar
                # a próxima consulta — é o que tira o pai da lista da aba.
                atualizar_status_no_historico({p["chamado_pai"]: res.get("estado")})
                logger.info(f"[fechamento] pai {p['chamado_pai']} fechado por pedido de "
                            f"{p.get('pedido_por') or '?'}"
                            f"{' (já estava fechado)' if res.get('ja_estava') else ''}.")
            else:
                _fe.falhar_fechamento(p["id"], res.get("erro") or "falhou", res.get("estado"))
                logger.warning(f"[fechamento] pai {p['chamado_pai']}: {res.get('erro')}")
        return len(leituras) + len(pedidos)
    finally:
        liberar_lock_automacao(quem=QUEM_FECHAMENTO)


def _loop_executor(config, parar=None):
    """Laço principal. `parar` é um Event opcional para encerrar com ordem."""
    logger.info(f"Executor de agendamentos iniciado (ciclo de {EXECUTOR_INTERVALO_S}s).")
    pausa_anunciada = False
    while not (parar and parar.is_set()):
        # Carimba antes de qualquer trabalho: é o que permite alguém de fora
        # (o `GET /saude`) saber que o executor está vivo. Sem isso, um
        # executor morto é indistinguível de um executor ocioso — a tela segue
        # aceitando pedidos e eles simplesmente não saem.
        registrar_heartbeat()

        # PAUSA (v1.66.0): vivo, mas sem abrir navegador para NADA — nem criar
        # chamado, nem consultar status, nem fechar pai. Relê o `.env` a cada
        # volta para despausar sem reiniciar o container. Os alertas seguem
        # (nenhum abre navegador): disco cheio continua importando.
        _recarregar_config(config)
        try:
            pausado = automacao_pausada(config)
        except Exception:
            logger.exception("[executor] não consegui ler a pausa; sigo como pausado")
            pausado = True      # na dúvida, não tenta login numa conta que pode estar revogada
        if pausado:
            if not pausa_anunciada:
                logger.warning("[executor] automação do OTRS PAUSADA (OTRS_AUTOMACAO_PAUSADA): "
                               "nenhum login no OTRS até despausar; o FlowISP segue.")
                pausa_anunciada = True
            # A pausa é do OTRS (v1.67.0): as tarefas da Uai, que vão para o
            # FlowISP por API, continuam saindo. Fechamento e consulta de status
            # são do OTRS e ficam parados.
            executados = 0
            try:
                executados, _ = _ciclo_executor(config, destinos={DESTINO_FLOWISP})
            except Exception:
                logger.exception("[executor] erro no ciclo do FlowISP; seguindo.")
            alertar_se_preciso(config)
            alertar_execucoes_que_falharam(config)
            if executados:
                continue
            if parar:
                parar.wait(EXECUTOR_INTERVALO_S)
            else:
                time.sleep(EXECUTOR_INTERVALO_S)
            continue
        if pausa_anunciada:
            logger.warning("[executor] automação DESPAUSADA: voltando a trabalhar.")
            pausa_anunciada = False

        houve_trabalho = False
        try:
            executados, _ = _ciclo_executor(config)
            houve_trabalho = executados > 0
        except Exception:
            # Nunca deixar o laço morrer: se ele cair, os agendamentos param
            # de disparar silenciosamente, que é o pior desfecho possível.
            logger.exception("[executor] erro no ciclo; seguindo para o próximo.")

        # Alertas: o executor é o único processo que roda sempre, então é dele o
        # trabalho de vigiar. Best-effort e com cooldown lá dentro, um por
        # motivo — disco cheio não pode calar o aviso de chamado não aberto.
        #
        # O de execução vem DEPOIS do ciclo de propósito: se a falha acabou de
        # acontecer nesta rodada, o aviso sai nesta mesma volta.
        alertar_se_preciso(config)
        alertar_execucoes_que_falharam(config)
        # "Chamado criado e ninguem avisado" nao e falha de execucao, entao
        # nenhum dos alertas acima o cobre.
        alertar_chamados_sem_aviso(config)

        # Só depois de esvaziar a fila de criação: a consulta segura a mesma
        # trava, e quem está na tela esperando um chamado não pode ficar atrás
        # de uma leitura de status.
        if not houve_trabalho:
            # Antes da consulta de status: há um operador olhando para a aba
            # Fechamento esperando, e a consulta automática pode esperar.
            try:
                _ciclo_fechamento(config)
            except Exception:
                logger.exception("[fechamento] erro no ciclo; seguindo.")
            try:
                # Só CONSULTA se há pedido; quem o consome é o ciclo, depois de
                # garantir a trava. Consumir aqui perderia o pedido sempre que
                # a trava estivesse ocupada.
                _ciclo_status(config, forcado=pedido_de_status_pendente() is not None)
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
    """Roda o executor em PRIMEIRO PLANO — o laço é o trabalho do processo.

    É a única forma de subir o executor desde a v1.34.0. Até lá existia também
    `iniciar_executor_agendamentos()`, que o punha numa thread dentro do
    processo da interface antiga; saiu junto com ela, porque quem dispara
    chamado não pode depender de alguém ter aberto uma página.
    """
    destravar_execucoes_interrompidas()
    _fe.destravar_fechamentos_interrompidos()
    _loop_executor(config, parar=parar)

