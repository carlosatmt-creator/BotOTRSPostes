"""Núcleo do BotOTRSPostes — toda a lógica, sem nenhuma dependência de interface.

Importar `core` (ou qualquer submódulo) **não** deve ter efeito colateral: nada
de escrever em disco, subir thread ou desenhar tela. Quem faz isso é o ponto de
entrada, chamando `configurar_logging()` e `rodar_executor()` explicitamente.

**Uma exceção, deliberada:** `core/config.py` faz `os.makedirs(LOG_DIR)` no
corpo do módulo. Fica registrada aqui porque regra com exceção não declarada
vira regra em que ninguém confia. O motivo é que `LOG_DIR` não guarda só log —
guarda o banco (`historico.db`), o heartbeat do executor, o marcador de backup,
a trava de automação e o progresso da consulta de status. Sete constantes de
quatro módulos derivam dele, e `uso_do_disco()` mede justamente essa pasta,
levantando se ela não existir.

Mover o `makedirs` para `configurar_logging()` funcionaria para os três pontos
de entrada (todos o chamam), mas criaria um acoplamento pior e menos óbvio:
"importar `core` só funciona se alguém chamou `configurar_logging` antes". A
suíte, por exemplo, nunca chama. Trocar um `mkdir -p` idempotente por essa
ordem implícita é piorar — então a exceção fica, e fica dita.

É essa separação que permite a mesma lógica servir a pontos de entrada
diferentes: o executor em processo próprio, a API HTTP e o servidor do front.

O `import` abaixo é a API pública. Os pontos de entrada importam daqui, então
acrescentar algo ao núcleo exige apenas expor o nome nesta lista.
"""
from core.arquivos import (EXTENSOES_ACEITAS, EXTENSOES_IMAGEM,
                           TAMANHO_MAXIMO_ANEXO_BYTES, TEMP_UPLOADS_DIR,
                           AnexoInvalido, caminho_de_upload, eh_imagem,
                           gravar_upload, limpar_uploads_antigos,
                           nome_seguro_para_upload)
from core.banco import (agendamentos_com_erro,
                        AG_CANCELADO, AG_ERRO, AG_EXECUTADO, AG_EXECUTANDO,
                        AG_ORIGEM_AGENDADO, AG_ORIGEM_IMEDIATO,
                        AG_PENDENTE, AG_REVISAO, AG_STATUS_ABERTOS,
                        AG_STATUS_CANCELAVEIS, AG_STATUS_EDITAVEIS,
                        AG_STATUS_REABRIVEIS, reabrir_agendamento,
                        antecipar_agendamento, chamados_sem_aviso,
                        enfileirar_execucao,
                        posicao_na_fila,
                        registrar_progresso,
                        AGENDAMENTOS_ANEXOS_DIR, HISTORICO_DB_PATH,
                        _finalizar_agendamento, _remover_anexos_agendamento,
                        agendamentos_a_executar, atualizar_datahora_agendamento,
                        atualizar_status_no_historico, cancelar_agendamento,
                        classificar_estado_otrs, criar_agendamento,
                        destravar_execucoes_interrompidas,
                        devolver_agendamento_para_pendente,
                        limpar_anexos_agendamentos_orfaos,
                        listar_agendamentos, listar_chamados_historico,
                        listar_notificacoes, reconhecer_chamado_sem_aviso,
                        registrar_notificacao,
                        registrar_ticket_ids,
                        resumo_de_notificacoes,
                        marcar_para_revisao, numeros_para_verificar,
                        verificacao_mais_recente,
                        obter_agendamento, reivindicar_agendamento,
                        salvar_chamado_historico)
from core.cidades import (CIDADES_JSON_PATH, CIDADES_POR_EMPRESA,
                          CidadesIndisponiveis, carregar_cidades_por_empresa,
                          obter_cidades_empresa, obter_regiao_cidade,
                          recarregar_cidades_se_mudou,
                          salvar_cidades_por_empresa, validar_mapa_cidades)
from core.config import automacao_pausada
from core.destinos import (DESTINO_FLOWISP, DESTINO_OTRS, DESTINO_POR_EMPRESA,
                           EMPRESA_UAI, destino_da_empresa, destino_do_agendamento)
from core.flowisp import (FLOWISP_URL_PADRAO, ErroFlowISP,
                          limpar_cache_de_responsaveis, responsaveis_do_time)
from core.config import (BASE_DIR, CHANGELOG_PATH, CHAVES_EDITAVEIS_PAINEL,
                         FUSO_BRASIL, LOG_DIR, VERSAO,
                         ConfigManager, agora_br, carregar_changelog,
                         configurar_logging, limpar_logs_antigos,
                         validar_config_painel)
from core.fechamento import (FechamentoRecusado, MODOS, MODO_AUTOMATICO, MODO_MANUAL,
                             cancelar_fechamento, pedir_fechamento,
                             pedir_respostas_do_filho, pedir_respostas_de_todos,
                             visao_de_fechamento,
                             _candidato as _candidato_a_fechamento,
                             previa as previa_de_fechamento)
from core.pedidos_alteracao import (AlteracaoRecusada,
                                    listar_pedidos as listar_pedidos_de_alteracao,
                                    pedir_alteracao,
                                    aprovar as aprovar_pedido_de_alteracao,
                                    recusar as recusar_pedido_de_alteracao)
from core.usuarios import PAPEL_ADMIN, PAPEL_OPERADOR
from core.executor import (EXECUTOR_INTERVALO_S,
                           HORARIOS_STATUS, HORARIOS_STATUS_SABADO,
                           consulta_de_status_em_andamento,
                           fechamento_em_andamento,
                           progresso_da_consulta,
                           deve_consultar_status, executar_agendamento,
                           pedido_de_status_pendente,
                           pedir_atualizacao_de_status,
                           rodar_executor)
from core.horario import (HORARIO_AGENDAMENTO_PADRAO,
                          descrever_distancia_da_obra,
                          extrair_primeiro_horario, sugerir_agendamento)
from core.notificacoes import (NOTIFICACOES_JSON_PATH, carregar_notificacoes,
                               normalizar_numero_whatsapp,
                               resolver_destinos_whatsapp, salvar_notificacoes,
                               validar_notificacoes)
from core.robo import (CLIENTE_ESPERADO, FILA_POR_EMPRESA,
                       FILA_ROT_POR_REGIONAL, ItemAmbiguo, ItemNaoEncontrado,
                       OTRSRobot, SERVICO_FILHO, SERVICO_PAI_POR_EMPRESA,
                       SLA_CHAMADO, TAMANHO_NUMERO_CHAMADO, TIPO_CHAMADO,
                       escolher_artigo_para_dividir, extrair_numero_chamado,
                       montar_corpo_do_chamado, obter_caminho_chromedriver,
                       perfil_do_chamado)
from core.saude import (AG_ERRO_JANELA_H, BACKUP_MAX_H, ultimo_backup,
                        WHATS_SEM_AVISO_JANELA_H,
                        alertar_chamados_sem_aviso,
                        ALERTA_COOLDOWN_H, ATRASO_MAX_MIN,
                        HEARTBEAT_MAX_S, LIMIAR_DISCO_ALERTA,
                        alertar_execucoes_que_falharam,
                        alertar_se_preciso, destino_de_alertas,
                        diagnostico, login_recusado_ativo, registrar_heartbeat,
                        ultimo_heartbeat, uso_do_disco)
from core.seguranca import (AUTOMACAO_LOCK_FILE, LOCKOUT_DURACAO_MINUTOS,
                            LOCKOUT_MAX_TENTATIVAS, _painel_esta_bloqueado,
                            _registrar_tentativa_falha_painel,
                            _resetar_lockout_painel, adquirir_lock_automacao,
                            gerar_hash_senha, liberar_lock_automacao,
                            painel_usa_senha_em_texto_puro,
                            senha_painel_confere, verificar_hash_senha)
from core.tipos_servico import (ROTULO_DO_TIPO, TIPOS_DA_ABA_NOTIFICACOES,
                                TIPOS_DE_SERVICO, TIPO_MUTIRAO,
                                TIPO_NOTIFICACAO, TIPO_TROCA_POSTES,
                                normalizar_tipo)
from core.validacao import validar_dados
from core.whatsapp import (EvolutionWhatsApp, montar_mensagem_whatsapp,
                           notificar_supervisor_whatsapp, saudacao_por_horario)

# Reexportação intencional: estes nomes existem para quem faz `from core import X`.
# Declarar em `__all__` é o que diz isso ao analisador estático — sem ele o
# pyflakes acusa "imported but unused" em cada linha e reprova o CI. Um `# noqa`
# não resolveria: o pyflakes não interpreta essa marcação.
__all__ = [
    "AGENDAMENTOS_ANEXOS_DIR", "AG_CANCELADO", "AG_ERRO", "AG_EXECUTADO",
    "AG_EXECUTANDO", "AG_ORIGEM_AGENDADO", "AG_ORIGEM_IMEDIATO",
    "AG_PENDENTE", "AG_REVISAO", "AG_STATUS_ABERTOS", "AG_STATUS_CANCELAVEIS",
    "AG_STATUS_EDITAVEIS",
    "ALERTA_COOLDOWN_H", "ATRASO_MAX_MIN", "AUTOMACAO_LOCK_FILE",
    "AnexoInvalido", "BASE_DIR", "CHANGELOG_PATH", "CHAVES_EDITAVEIS_PAINEL",
    "CIDADES_JSON_PATH", "CIDADES_POR_EMPRESA", "CLIENTE_ESPERADO",
    "CidadesIndisponiveis", "ConfigManager", "EXECUTOR_INTERVALO_S",
    "EXTENSOES_ACEITAS", "EXTENSOES_IMAGEM",
    "EvolutionWhatsApp", "FILA_POR_EMPRESA", "FILA_ROT_POR_REGIONAL",
    "FUSO_BRASIL", "HEARTBEAT_MAX_S", "HISTORICO_DB_PATH",
    "HORARIO_AGENDAMENTO_PADRAO", "ItemAmbiguo", "ItemNaoEncontrado",
    "LIMIAR_DISCO_ALERTA", "TAMANHO_NUMERO_CHAMADO", "extrair_numero_chamado",
    "LOCKOUT_DURACAO_MINUTOS", "LOCKOUT_MAX_TENTATIVAS", "LOG_DIR",
    "NOTIFICACOES_JSON_PATH", "OTRSRobot", "SERVICO_FILHO",
    "SERVICO_PAI_POR_EMPRESA", "SLA_CHAMADO",
    "HORARIOS_STATUS", "HORARIOS_STATUS_SABADO",
    "ROTULO_DO_TIPO", "TIPOS_DA_ABA_NOTIFICACOES", "TIPOS_DE_SERVICO",
    "TIPO_MUTIRAO", "TIPO_NOTIFICACAO", "TIPO_TROCA_POSTES",
    "normalizar_tipo", "perfil_do_chamado", "montar_corpo_do_chamado",
    "consulta_de_status_em_andamento", "deve_consultar_status",
    "progresso_da_consulta",
    "TAMANHO_MAXIMO_ANEXO_BYTES", "TEMP_UPLOADS_DIR", "TIPO_CHAMADO",
    "automacao_pausada",
    "DESTINO_FLOWISP", "DESTINO_OTRS", "DESTINO_POR_EMPRESA", "EMPRESA_UAI",
    "FLOWISP_URL_PADRAO", "ErroFlowISP", "limpar_cache_de_responsaveis",
    "responsaveis_do_time",
    "destino_da_empresa", "destino_do_agendamento",
    "VERSAO", "AG_ERRO_JANELA_H", "BACKUP_MAX_H", "ultimo_backup",
    "_finalizar_agendamento", "_painel_esta_bloqueado",
    "_registrar_tentativa_falha_painel", "_remover_anexos_agendamento",
    "_resetar_lockout_painel", "adquirir_lock_automacao",
    "agendamentos_a_executar", "agora_br", "alertar_execucoes_que_falharam",
    "WHATS_SEM_AVISO_JANELA_H", "alertar_chamados_sem_aviso",
    "chamados_sem_aviso",
    "alertar_se_preciso",
    "AG_STATUS_REABRIVEIS",
    "antecipar_agendamento", "atualizar_datahora_agendamento",
    "atualizar_status_no_historico", "caminho_de_upload",
    "cancelar_agendamento", "carregar_changelog",
    "carregar_cidades_por_empresa", "carregar_notificacoes",
    "classificar_estado_otrs", "configurar_logging", "criar_agendamento",
    "descrever_distancia_da_obra", "destino_de_alertas",
    "destravar_execucoes_interrompidas", "devolver_agendamento_para_pendente",
    "diagnostico", "eh_imagem", "enfileirar_execucao",
    "escolher_artigo_para_dividir", "executar_agendamento",
    "extrair_primeiro_horario", "gerar_hash_senha", "gravar_upload",
    "liberar_lock_automacao",
    "limpar_anexos_agendamentos_orfaos", "limpar_logs_antigos",
    "agendamentos_com_erro", "limpar_uploads_antigos", "listar_agendamentos",
    "listar_chamados_historico", "listar_notificacoes", "marcar_para_revisao",
    "montar_mensagem_whatsapp", "nome_seguro_para_upload",
    "normalizar_numero_whatsapp", "notificar_supervisor_whatsapp",
    "numeros_para_verificar", "obter_agendamento",
    "obter_caminho_chromedriver", "obter_cidades_empresa",
    "obter_regiao_cidade", "painel_usa_senha_em_texto_puro",
    "pedido_de_status_pendente", "pedir_atualizacao_de_status",
    "login_recusado_ativo", "posicao_na_fila", "reconhecer_chamado_sem_aviso",
    "registrar_heartbeat", "registrar_notificacao",
    "registrar_progresso", "registrar_ticket_ids",
    "reabrir_agendamento", "reivindicar_agendamento",
    "resolver_destinos_whatsapp", "resumo_de_notificacoes", "rodar_executor",
    "recarregar_cidades_se_mudou",
    "salvar_chamado_historico", "salvar_cidades_por_empresa",
    "salvar_notificacoes", "saudacao_por_horario", "senha_painel_confere",
    "sugerir_agendamento", "ultimo_heartbeat", "uso_do_disco",
    "validar_config_painel", "validar_dados", "validar_mapa_cidades",
    "validar_notificacoes", "verificacao_mais_recente",
    "verificar_hash_senha",
    "FechamentoRecusado",
    "MODOS",
    "MODO_AUTOMATICO",
    "MODO_MANUAL",
    "cancelar_fechamento",
    "pedir_fechamento",
    "pedir_respostas_do_filho",
    "pedir_respostas_de_todos",
    "AlteracaoRecusada", "listar_pedidos_de_alteracao", "pedir_alteracao",
    "aprovar_pedido_de_alteracao", "recusar_pedido_de_alteracao",
    "PAPEL_ADMIN", "PAPEL_OPERADOR",
    "previa_de_fechamento",
    "visao_de_fechamento",
    "fechamento_em_andamento",
    "_candidato_a_fechamento",
]
