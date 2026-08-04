"""Interface web do BotOTRSPostes (Streamlit).

Este arquivo é APENAS a interface. Toda a lógica — robô, persistência,
agendamento, notificações — vive em `core/`, que não importa Streamlit e pode
ser usado por outros pontos de entrada (executor em processo próprio, uma API
HTTP no futuro). Ver `CLAUDE.md`.
"""
import hashlib
import json
import logging
import os
import uuid
from datetime import datetime, timedelta

import streamlit as st

# O `except` é amplo de propósito: qualquer falha ao carregar o núcleo — falta
# de biblioteca, cidades.json ausente ou inválido — deve virar uma mensagem
# legível na tela em vez de traceback. É o mesmo papel que o antigo bloco de
# "imports seguros" e o `st.stop()` da carga de cidades cumpriam.
try:
    from core import (
        # configuração e apoio
        FUSO_BRASIL, ConfigManager, agora_br, carregar_changelog,
        configurar_logging,
        # arquivos e anexos
        TEMP_UPLOADS_DIR,
        # cidades
        CIDADES_POR_EMPRESA, FILA_ROT_POR_REGIONAL, obter_cidades_empresa,
        obter_regiao_cidade, salvar_cidades_por_empresa,
        # notificações de WhatsApp
        carregar_notificacoes, normalizar_numero_whatsapp,
        resolver_destinos_whatsapp, salvar_notificacoes,
        # horário e agendamento
        HORARIO_AGENDAMENTO_PADRAO, descrever_distancia_da_obra,
        sugerir_agendamento,
        # persistência
        AG_EXECUTADO, AG_EXECUTANDO, AG_PENDENTE, AG_REVISAO, AG_CANCELADO,
        AG_ERRO, AG_STATUS_ABERTOS, antecipar_agendamento,
        atualizar_datahora_agendamento,
        cancelar_agendamento, criar_agendamento, enfileirar_execucao,
        limpar_anexos_agendamentos_orfaos, listar_agendamentos,
        listar_chamados_historico, listar_notificacoes,
        numeros_para_verificar, obter_agendamento,
        posicao_na_fila, resumo_de_notificacoes,
        # execução — a interface NÃO instancia o robô em lugar nenhum desde a
        # v1.25.0: enfileira, antecipa ou pede, e quem abre o navegador é
        # sempre o executor. Ver a convenção correspondente no CLAUDE.md.
        STATUS_INTERVALO_H, iniciar_executor_agendamentos,
        pedido_de_status_pendente, pedir_atualizacao_de_status, validar_dados,
        # segurança do painel
        _painel_esta_bloqueado, _registrar_tentativa_falha_painel,
        _resetar_lockout_painel, gerar_hash_senha,
        painel_usa_senha_em_texto_puro, senha_painel_confere,
    )
except Exception as _erro_nucleo:
    st.error(
        "⚠️ Não foi possível carregar o núcleo da aplicação.\n\n"
        f"**{type(_erro_nucleo).__name__}:** {_erro_nucleo}"
    )
    st.stop()

# O logging é configurado aqui, não no import do core: assim importar a lógica
# de fora (testes, scripts) não cria arquivo de log nem apaga nada em disco.
configurar_logging()
logger = logging.getLogger(__name__)

# Rótulos do seletor "quando criar". Ficam como constantes porque o texto é
# comparado para decidir o fluxo - literal repetido aqui viraria bug silencioso.
MODO_CRIAR_AGORA = "▶️ Criar chamado agora"
MODO_AGENDAR = "🗓️ Agendar chamado"

# ==============================================================================
# 3. INTERFACE WEB INTERATIVA (STREAMLIT NATIVO)
# ==============================================================================
st.set_page_config(page_title="Automação OTRS - Postes", page_icon="🔧", layout="centered")

# Inicia o gerenciador de configurações
if "config_mgr" not in st.session_state:
    st.session_state.config_mgr = ConfigManager()

config_mgr = st.session_state.config_mgr

# Reset do formulário após uma automação concluída com sucesso.
# Importante: só remover a chave do session_state NÃO é suficiente - o
# Streamlit/React não força a reaplicação do valor padrão num widget que o
# usuário já editou, porque o id do elemento no frontend continua o mesmo.
# A forma que funciona de verdade é versionar a `key` de cada widget
# (form_versao_N): ao incrementar a versão, cada widget vira um elemento
# novo aos olhos do frontend, e aí sim volta limpo para o valor padrão.
_form_versao = st.session_state.get("_form_versao", 0)
if st.session_state.get("_resetar_formulario"):
    st.session_state["_form_versao"] = _form_versao + 1
    _form_versao += 1
    st.session_state.pop("_empresa_anterior", None)
    st.session_state["_resetar_formulario"] = False

if st.session_state.get("_ultimo_sucesso_msg"):
    st.toast(st.session_state.pop("_ultimo_sucesso_msg"), icon="🎉")

st.title("🔧 SOLICITAÇÃO DE POSTES")
st.caption("Automação OTRS — Postes v1.26.0")

# Rede de segurança para anexos de agendamentos encerrados cuja limpeza falhou.
# Não pode entrar no bloco de inicialização lá do topo (o `if not
# root_logger.handlers`), porque naquele ponto estas funções ainda não existem.
# `cache_resource` garante 1x por processo, e não a cada rerun do Streamlit.
@st.cache_resource(show_spinner=False)
def _limpeza_inicial_agendamentos():
    removidos = limpar_anexos_agendamentos_orfaos()
    if removidos:
        logger.info(f"🧹 {removidos} anexo(s) órfão(s) de agendamento removido(s).")
    return removidos

_limpeza_inicial_agendamentos()

# Sobe o executor em segundo plano. Precisa vir depois do config_mgr existir e,
# como é `cache_resource`, roda uma vez por processo mesmo com os reruns.
#
# A variável de escape existe porque este arquivo é um monólito: qualquer
# `import app` (suíte de testes, script pontual) executa o corpo do módulo e
# subiria um executor apontando para o banco real - que abriria chamado de
# verdade. Deixa de ser necessária quando o executor virar processo próprio,
# em vez de nascer de um import.
if os.getenv("OTRS_BOT_SEM_EXECUTOR", "").strip().lower() not in ("1", "true", "sim"):
    iniciar_executor_agendamentos(config_mgr)
else:
    logger.info("OTRS_BOT_SEM_EXECUTOR ativo: executor de agendamentos não foi iniciado.")

_qtd_agendados = len(listar_agendamentos(somente_abertos=True))
tab_solicitacao, tab_agendados, tab_historico, tab_config, tab_changelog = st.tabs(
    ["📝 Formulário de Solicitação",
     f"🗓️ Agendados ({_qtd_agendados})" if _qtd_agendados else "🗓️ Agendados",
     "📜 Histórico", "⚙️ Configurações", "🗒️ Changelog"]
)

with tab_solicitacao:
    # Card Empresa
    st.markdown("### 🏢 Empresa alvo")
    empresa_sel = st.selectbox("Selecione a Empresa:", ["OnNet", "Sempre"], key=f"empresa_sel_{_form_versao}")

    st.markdown("---")
    st.markdown("### 📅 Data e Localização")

    col1, col2 = st.columns(2)
    with col1:
        data_input = st.date_input("Data da troca de Postes:", agora_br(), format="DD/MM/YYYY", key=f"data_input_{_form_versao}")
        data_sel = data_input.strftime("%d/%m/%Y")
    with col2:
        # `key` versionada é essencial aqui: sem ela, como o valor padrão (hora
        # atual) muda a cada rerun do Streamlit, o widget é tratado como "novo"
        # a cada interação em qualquer outro campo do formulário e o texto
        # digitado pelo usuário era descartado, revertendo para a hora do
        # rerun mais recente (era isso que aparecia errado no chamado do OTRS).
        horario_sel = st.text_input("Horário:", agora_br().strftime("%H:%M"), key=f"horario_input_{_form_versao}")

    col3, col4 = st.columns([1, 2])
    with col3:
        qtd_nao_informada = st.checkbox("Qtd. Não Informada", value=False, key=f"qtd_nao_informada_{_form_versao}")
    with col4:
        if qtd_nao_informada:
            st.text_input("Quantidade de Postes:", value="Não informada", disabled=True)
            qtd_postes_sel = "Não informada"
        else:
            qtd_postes_sel = str(st.number_input("Quantidade de Postes:", min_value=1, step=1, value=1, key=f"qtd_postes_input_{_form_versao}"))

    # Autocomplete Nativo Inteligente com Selectbox pesquisável.
    # Como "cidade_sel" agora tem `key` fixa dentro de cada versão do form
    # (necessário para o reset pós-sucesso), é preciso limpá-la manualmente
    # sempre que a empresa mudar - senão a cidade selecionada para a empresa
    # anterior pode não existir na lista da nova empresa, e o Streamlit
    # lançaria um erro (valor fora das opções).
    if st.session_state.get("_empresa_anterior") != empresa_sel:
        st.session_state.pop(f"cidade_sel_{_form_versao}", None)
        st.session_state["_empresa_anterior"] = empresa_sel

    lista_cidades = obter_cidades_empresa(empresa_sel)
    cidade_sel = st.selectbox("Selecione a Cidade:", lista_cidades, key=f"cidade_sel_{_form_versao}")

    # Busca a região em tempo real baseado no dicionário original
    regiao_sel = obter_regiao_cidade(empresa_sel, cidade_sel)
    st.text_input("Região identificada pelo sistema:", value=regiao_sel, disabled=True)

    st.markdown("---")
    st.markdown("### 📱 Detalhes do Chamado")

    # --- QUANDO CRIAR: agora (comportamento de sempre) ou agendado ---
    # A notificação da troca costuma chegar com dias de antecedência, mas o
    # chamado só faz sentido perto da obra. Agendar evita abrir cedo demais.
    modo_criacao = st.radio(
        "Quando criar o chamado:",
        [MODO_CRIAR_AGORA, MODO_AGENDAR],
        horizontal=True,
        key=f"modo_criacao_{_form_versao}",
    )
    agendar = modo_criacao == MODO_AGENDAR
    agendamento_dt, agendamento_valido = None, False

    if agendar:
        data_obra = data_input
        sug_data, sug_hora, horario_lido = sugerir_agendamento(data_obra, horario_sel)

        # A `key` carrega uma assinatura da ORIGEM da sugestão (data da obra +
        # campo Horário). Enquanto essas duas não mudam, a key é estável e o
        # que o usuário digitar aqui permanece. Se ele voltar e alterar a data
        # da obra ou o horário, a key muda, o widget nasce de novo e a sugestão
        # é recalculada - que é o esperado, já que ela deriva desses campos.
        # (Mesmo mecanismo de key versionada usado no reset do formulário.)
        _assin = hashlib.md5(f"{data_sel}|{horario_sel}".encode()).hexdigest()[:8]

        col_ag1, col_ag2 = st.columns(2)
        with col_ag1:
            data_ag = st.date_input(
                "Data do agendamento:", sug_data, format="DD/MM/YYYY",
                key=f"agendar_data_{_form_versao}_{_assin}",
            )
        with col_ag2:
            # step de 1 minuto: o padrão do Streamlit é 15 min e impediria
            # gravar horários como 12:29, que aparecem nas notificações.
            hora_ag = st.time_input(
                "Hora do agendamento:", sug_hora, step=timedelta(minutes=1),
                key=f"agendar_hora_{_form_versao}_{_assin}",
            )

        if horario_lido:
            st.caption(f"⏰ Hora sugerida a partir do campo **Horário** (“{horario_sel}” → {horario_lido}).")
        else:
            st.caption(
                f"⏰ Não foi possível ler um horário em “{horario_sel}” — "
                f"sugerindo o padrão **{HORARIO_AGENDAMENTO_PADRAO}**. Ajuste se precisar."
            )

        agendamento_dt = datetime.combine(data_ag, hora_ag).replace(tzinfo=FUSO_BRASIL)
        distancia = descrever_distancia_da_obra(data_ag, data_obra)

        if agendamento_dt <= agora_br():
            st.error(
                f"⛔ O agendamento está no passado ({agendamento_dt.strftime('%d/%m/%Y às %H:%M')}). "
                f"Escolha uma data e hora futuras — agora são {agora_br().strftime('%d/%m/%Y %H:%M')}."
            )
        else:
            agendamento_valido = True
            if data_ag > data_obra:
                st.warning(
                    f"⚠️ O agendamento ({data_ag.strftime('%d/%m/%Y')}) cai **depois** da troca de "
                    f"postes ({data_obra.strftime('%d/%m/%Y')}). Dá para continuar, mas o chamado "
                    f"nasceria com a obra já realizada."
                )
            st.info(
                f"📅 Chamado será criado em **{agendamento_dt.strftime('%d/%m/%Y')} às "
                f"{agendamento_dt.strftime('%H:%M')}** ({distancia} da troca de postes em "
                f"{data_obra.strftime('%d/%m/%Y')})."
            )

    origem_sel = st.radio("Origem da Solicitação:", ["💬 Grupo WhatsApp", "📧 E-mail"], horizontal=True, key=f"origem_sel_{_form_versao}")

    # Atualiza o padrão do assunto dinamicamente igual ao comportamento antigo.
    # Sem `key` aqui de propósito: como o valor padrão é recalculado a partir de
    # data_sel/cidade_sel/origem_sel (que já são "estáveis" entre reruns não
    # relacionados), o Streamlit só troca o texto quando esses campos realmente
    # mudam - e como no reset pós-sucesso eles voltam ao padrão, o assunto
    # acompanha automaticamente, sem precisar de uma chave própria para limpar.
    assunto_padrao = f"Troca de postes {data_sel} - {cidade_sel}" if "WhatsApp" in origem_sel else ""
    assunto_sel = st.text_input("Assunto do Ticket:", value=assunto_padrao)

    texto_sel = st.text_area("Detalhes adicionais da solicitação:", placeholder="Digite aqui os detalhes adicionais...", key=f"texto_input_{_form_versao}")
    local_sel = st.text_input("Link ou Geolocalização:", key=f"local_input_{_form_versao}")

    # Tratamento de Anexos Nativo do Streamlit - mesma versão do form: ao
    # resetar, vira um uploader novo e a lista de arquivos anexados some.
    arquivos_carregados = st.file_uploader(
        "📎 Adicione arquivos (Imagens ou PDFs):", accept_multiple_files=True,
        type=["png", "jpg", "jpeg", "pdf"],
        key=f"uploader_{_form_versao}"
    )
    st.caption(
        "Imagens aparecem no corpo do chamado; PDFs vão como anexo. "
        "A notificação por WhatsApp envia um anexo: a imagem, ou o PDF se não houver imagem."
    )

    caminhos_temporarios = []
    if arquivos_carregados:
        temp_dir = TEMP_UPLOADS_DIR
        os.makedirs(temp_dir, exist_ok=True)
        for arq in arquivos_carregados:
            # Gera um nome de arquivo seguro (evita usar o nome original direto no
            # disco, que poderia conter caracteres estranhos ou path traversal).
            extensao = os.path.splitext(arq.name)[1].lower()
            nome_seguro = f"{uuid.uuid4().hex}{extensao}"
            p_completo = os.path.join(temp_dir, nome_seguro)
            with open(p_completo, "wb") as f:
                f.write(arq.getbuffer())
            caminhos_temporarios.append(p_completo)

    st.markdown("**Informar Supervisor Regional (Experimental):**")
    enviar_whats = st.checkbox(
        "Enviar chamado via Whatsapp",
        value=False,
        key=f"enviar_whats_{_form_versao}",
    )
    st.caption("⚠️ OBS: Somente funcionando em testes na OnNet")

    st.markdown("<br/>", unsafe_allow_html=True)

    if st.button("🗓️ AGENDAR CHAMADO" if agendar else "▶ INICIAR AUTOMAÇÃO",
                 type="primary", width="stretch"):
        dados_input = {
            "empresa": empresa_sel, "assunto": assunto_sel, "texto": texto_sel,
            "localizacao": local_sel, "cidade": cidade_sel, "regiao": regiao_sel,
            "data": data_sel, "qtd_postes": qtd_postes_sel, "horario": horario_sel,
            "arquivos": caminhos_temporarios
        }

        erros_validacao = validar_dados(dados_input)
        if erros_validacao:
            st.error("Por favor, corrija os erros de validação antes de prosseguir:\n\n"
                     + "\n".join([f"- {e}" for e in erros_validacao]))
        elif agendar and not agendamento_valido:
            st.error("⛔ Corrija a data/hora do agendamento antes de continuar.")
        elif agendar:
            novo_id = criar_agendamento(
                agendamento_dt, dados_input, caminhos_temporarios,
                enviar_whats, dados_input["data"],
            )
            st.session_state["_resetar_formulario"] = True
            st.session_state["_ultimo_sucesso_msg"] = (
                f"Agendamento #{novo_id} salvo para "
                f"{agendamento_dt.strftime('%d/%m/%Y às %H:%M')}"
            )
            st.rerun()
        else:
            # ENFILEIRA em vez de rodar aqui. Antes o robô rodava dentro da
            # sessão do Streamlit, o que segurava a tela por 2-4 minutos e
            # dava "já existe uma automação em andamento" para o segundo
            # operador. Agora quem executa é sempre o executor - um robô por
            # vez -, e quem chega depois entra na fila em vez de ser recusado.
            #
            # Efeito colateral bem-vindo: dá para fechar o navegador que o
            # chamado é criado do mesmo jeito.
            ag_id = enfileirar_execucao(
                dados_input, arquivos=caminhos_temporarios,
                enviar_whats=enviar_whats, data_obra=dados_input["data"],
            )
            st.session_state["_execucao_acompanhada"] = ag_id
            st.session_state["_resetar_formulario"] = True
            st.rerun()

    # --- ACOMPANHAMENTO DA EXECUÇÃO ENFILEIRADA ---
    # O executor roda em OUTRO processo e grava o progresso no banco; aqui só
    # lemos. O fragmento se reexecuta sozinho a cada 2s, atualizando esta parte
    # da tela sem recarregar o formulário inteiro.
    _acompanhado = st.session_state.get("_execucao_acompanhada")
    if _acompanhado:
        st.markdown("---")
        # Terminou? Então o fragmento não precisa mais consultar o banco de 2 em
        # 2s — o resultado fica na tela até o operador fechar.
        _ag_inicial = obter_agendamento(_acompanhado)
        _em_curso = bool(_ag_inicial) and _ag_inicial["status"] in (AG_PENDENTE, AG_EXECUTANDO)

        @st.fragment(run_every=2 if _em_curso else None)
        def _painel_execucao():
            ag = obter_agendamento(_acompanhado)
            if not ag:
                st.session_state.pop("_execucao_acompanhada", None)
                return

            cabecalho, botao = st.columns([5, 1])
            # scope="app": dentro de um fragmento o `st.rerun()` padrão recarrega
            # só o fragmento, e ele voltaria a se desenhar mesmo depois do
            # "Fechar". Quem precisa recarregar aqui é a página.
            if botao.button("Fechar", key=f"fechar_acomp_{_acompanhado}"):
                st.session_state.pop("_execucao_acompanhada", None)
                st.rerun(scope="app")

            # Acabou de sair de "em andamento": um rerun de página troca o
            # fragmento pela versão que não consulta mais nada.
            if _em_curso and ag["status"] not in (AG_PENDENTE, AG_EXECUTANDO):
                st.rerun(scope="app")

            if ag["status"] == AG_PENDENTE:
                adiante = posicao_na_fila(_acompanhado)
                if adiante:
                    cabecalho.info(
                        f"⏳ **Execução #{_acompanhado} na fila** — {adiante} "
                        f"{'execução' if adiante == 1 else 'execuções'} na frente. "
                        f"O robô abre um navegador por vez; a sua começa assim que chegar a vez."
                    )
                else:
                    cabecalho.info(f"⏳ **Execução #{_acompanhado} é a próxima** — começando em instantes.")

                # O executor varre a cada poucos segundos. Passando muito disso
                # sem sair de "pendente", provavelmente ele não está de pé.
                try:
                    parado_ha = (agora_br() - datetime.fromisoformat(ag["executar_em"])).total_seconds()
                except (ValueError, TypeError):
                    parado_ha = 0
                if parado_ha > 90 and not adiante:
                    st.warning(
                        f"⚠️ Na fila há {int(parado_ha)}s sem começar. O executor pode estar parado — "
                        f"confira o container `otrs_executor`. O pedido não se perde: assim que ele "
                        f"voltar, esta execução é retomada."
                    )

            elif ag["status"] == AG_EXECUTANDO:
                cabecalho.info(f"🤖 **Execução #{_acompanhado} em andamento**")
                st.code(f"🤖 [STATUS BOT]: {ag.get('progresso') or 'iniciando...'}")

            elif ag["status"] == AG_EXECUTADO:
                cabecalho.success(
                    f"🎉 **Chamados criados!** Pai: {ag.get('chamado_pai') or '?'} / "
                    f"Filho: {ag.get('chamado_filho') or '?'}"
                )
            elif ag["status"] == AG_ERRO:
                cabecalho.error(
                    f"❌ **A execução #{_acompanhado} falhou.**\n\n"
                    f"{ag.get('ultimo_erro') or 'ver log'}"
                    + (f"\n\n⚠️ O chamado **{ag['chamado_pai']}** JÁ EXISTE no OTRS e ficou sem o "
                       f"filho — está no Histórico para não se perder."
                       if ag.get("chamado_pai") else "")
                )
            else:
                cabecalho.warning(f"Execução #{_acompanhado}: {ag['status']}")

        _painel_execucao()

with tab_agendados:
    st.markdown("### 🗓️ Chamados Agendados")

    _ROTULO_STATUS = {
        AG_PENDENTE: "⏳ Pendente", AG_EXECUTANDO: "🤖 Executando agora",
        AG_EXECUTADO: "✅ Executado", AG_ERRO: "❌ Erro",
        AG_CANCELADO: "🚫 Cancelado", AG_REVISAO: "⚠️ Pendente de revisão",
    }

    def _fmt_dt(iso):
        try:
            return datetime.fromisoformat(iso).strftime("%d/%m/%Y %H:%M")
        except (ValueError, TypeError):
            return iso or "—"

    abertos = listar_agendamentos(somente_abertos=True)

    if not abertos:
        st.info(
            "Nenhum chamado agendado no momento. Para criar um, use o **Formulário de "
            "Solicitação** e escolha *🗓️ Agendar chamado* em “Quando criar o chamado”."
        )
    else:
        st.caption(f"{len(abertos)} agendamento(s) aguardando execução.")

    for ag in abertos:
        dados = json.loads(ag["dados_json"])
        anexos = json.loads(ag.get("arquivos_json") or "[]")
        quando = datetime.fromisoformat(ag["executar_em"])
        atrasado = quando < agora_br()

        titulo = (
            f"{'🔴' if atrasado else '⏳'} #{ag['id']} — {_fmt_dt(ag['executar_em'])} — "
            f"{dados.get('cidade', '?')} ({dados.get('empresa', '?')}) — obra em {ag.get('data_obra', '?')}"
        )
        with st.expander(titulo, expanded=atrasado):
            if atrasado:
                st.warning(
                    f"⚠️ Este agendamento já venceu (era para "
                    f"{_fmt_dt(ag['executar_em'])}) e ainda não foi executado."
                )
            if ag["status"] == AG_REVISAO:
                st.error(
                    "⚠️ **Pendente de revisão**: venceu depois da data da obra, então não foi "
                    "criado automaticamente. Abrir chamado de obra já realizada só polui a fila "
                    "da equipe — confira se ainda faz sentido antes de forçar a criação."
                )

            col_a, col_b = st.columns(2)
            with col_a:
                st.markdown(
                    f"**Assunto:** {dados.get('assunto', '—')}  \n"
                    f"**Região:** {dados.get('regiao', '—')}  \n"
                    f"**Postes:** {dados.get('qtd_postes', '—')}  \n"
                    f"**Horário na notificação:** {dados.get('horario', '—')}"
                )
            with col_b:
                presentes = sum(1 for c in anexos if os.path.isfile(c))
                aviso_anexo = "" if presentes == len(anexos) else f" ⚠️ {len(anexos) - presentes} sumiu(ram)"
                st.markdown(
                    f"**Status:** {_ROTULO_STATUS.get(ag['status'], ag['status'])}  \n"
                    f"**Anexos:** {presentes}/{len(anexos)}{aviso_anexo}  \n"
                    f"**WhatsApp:** {'sim' if ag.get('enviar_whats') else 'não'}  \n"
                    f"**Criado em:** {_fmt_dt(ag['criado_em'])}"
                )
            if dados.get("localizacao"):
                st.markdown(f"**Localização:** {dados['localizacao']}")

            st.markdown("---")
            col_d, col_h, col_btn = st.columns([2, 2, 3])
            with col_d:
                nova_data = st.date_input(
                    "Nova data:", quando.date(), format="DD/MM/YYYY", key=f"ag_data_{ag['id']}"
                )
            with col_h:
                nova_hora = st.time_input(
                    "Nova hora:", quando.time(), step=timedelta(minutes=1), key=f"ag_hora_{ag['id']}"
                )
            with col_btn:
                st.markdown("<br/>", unsafe_allow_html=True)
                b1, b2, b3 = st.columns(3)
                if b1.button("💾 Salvar", key=f"ag_salvar_{ag['id']}", width="stretch"):
                    novo_dt = datetime.combine(nova_data, nova_hora).replace(tzinfo=FUSO_BRASIL)
                    if novo_dt <= agora_br():
                        st.error("⛔ A nova data/hora precisa ser no futuro.")
                    elif atualizar_datahora_agendamento(ag["id"], novo_dt):
                        st.session_state["_ultimo_sucesso_msg"] = (
                            f"Agendamento #{ag['id']} remarcado para {novo_dt.strftime('%d/%m/%Y às %H:%M')}"
                        )
                        st.rerun()
                    else:
                        st.error("Não foi possível remarcar (o agendamento já foi encerrado).")
                if b2.button("🚫 Cancelar", key=f"ag_cancelar_{ag['id']}", width="stretch"):
                    if cancelar_agendamento(ag["id"]):
                        st.session_state["_ultimo_sucesso_msg"] = f"Agendamento #{ag['id']} cancelado"
                        st.rerun()
                    else:
                        st.error("Não foi possível cancelar (o agendamento já foi encerrado).")
                if b3.button("▶ Criar agora", key=f"ag_agora_{ag['id']}", type="primary", width="stretch"):
                    # Antecipa a hora marcada em vez de executar aqui. Antes este
                    # botão segurava a sessão por 2-4 min e concorria com o
                    # executor pela trava; agora só empurra o agendamento para a
                    # frente da fila e quem executa continua sendo o executor.
                    if antecipar_agendamento(ag["id"]):
                        st.session_state["_execucao_acompanhada"] = ag["id"]
                        st.session_state["_ultimo_sucesso_msg"] = (
                            f"Agendamento #{ag['id']} colocado na fila — acompanhe na aba Formulário"
                        )
                        st.rerun()
                    else:
                        st.error("Não foi possível antecipar (o agendamento já está em execução ou encerrado).")

    # --- encerrados ---
    encerrados = [a for a in listar_agendamentos() if a["status"] not in AG_STATUS_ABERTOS]
    if encerrados:
        with st.expander(f"📁 Agendamentos encerrados ({len(encerrados)})"):
            st.dataframe(
                [{
                    "#": a["id"],
                    "Previsto para": _fmt_dt(a["executar_em"]),
                    "Executado em": _fmt_dt(a["executado_em"]) if a["executado_em"] else "—",
                    "Cidade": json.loads(a["dados_json"]).get("cidade", "—"),
                    "Status": _ROTULO_STATUS.get(a["status"], a["status"]),
                    "Pai": a["chamado_pai"] or "—",
                    "Filho": a["chamado_filho"] or "—",
                    "Erro": (a["ultimo_erro"] or "")[:80],
                } for a in reversed(encerrados)],
                width="stretch", hide_index=True,
            )

with tab_historico:
    st.markdown("### 📜 Histórico de Chamados Abertos")
    registros = listar_chamados_historico()

    if not registros:
        st.info("Nenhum chamado registrado ainda. Ele aparece aqui automaticamente após uma automação concluída com sucesso.")
    else:
        _SELO_STATUS = {"Aberto": "🟢 Aberto", "Fechado": "🔴 Fechado"}

        def _selo(status):
            return _SELO_STATUS.get(status, "⚪ —")

        def _situacao_linha(reg):
            """Resume a solicitação (que tem 2 chamados) numa única situação.

            Só considera os chamados que existem: se o filho não foi capturado,
            a linha é julgada apenas pelo pai.
            """
            existentes = [
                reg.get(campo_status)
                for campo_num, campo_status in (("chamado_pai", "status_pai"), ("chamado_filho", "status_filho"))
                if (reg.get(campo_num) or "").strip()
            ]
            if any(s is None for s in existentes) or not existentes:
                return "nao_verificado"
            if "Aberto" in existentes:
                return "aberto"
            return "fechado" if all(s == "Fechado" for s in existentes) else "nao_verificado"

        # Contadores globais (por chamado, não por linha) - não mudam com o filtro,
        # para continuarem servindo de visão geral do total.
        abertos = sum(1 for r in registros for k in ("status_pai", "status_filho") if r.get(k) == "Aberto")
        fechados = sum(1 for r in registros for k in ("status_pai", "status_filho") if r.get(k) == "Fechado")

        col_m1, col_m2, col_m3 = st.columns(3)
        col_m1.metric("🟢 Abertos", abertos)
        col_m2.metric("🔴 Fechados", fechados)
        col_m3.metric("📋 Solicitações", len(registros))

        # --- Filtros de visualização ---
        _OPCOES_FILTRO = {
            "Todos": None,
            "🟢 Com chamado aberto": "aberto",
            "🔴 Totalmente fechados": "fechado",
            "⚪ Não verificados": "nao_verificado",
        }
        col_f1, col_f2 = st.columns([1, 1])
        with col_f1:
            filtro_rotulo = st.selectbox("Mostrar:", list(_OPCOES_FILTRO.keys()), key="filtro_status_hist")
        with col_f2:
            busca = st.text_input(
                "Buscar:", key="busca_hist", placeholder="assunto ou número do chamado",
            ).strip().lower()

        mostrar_estado_detalhado = st.checkbox(
            "Mostrar estado detalhado do OTRS",
            value=False,
            key="detalhe_estado_hist",
            help="Exibe o texto original do estado (ex. 'fechado com êxito' x 'fechado sem êxito'), "
                 "que a coluna de status resume como apenas Aberto/Fechado.",
        )

        filtro_alvo = _OPCOES_FILTRO[filtro_rotulo]
        registros_filtrados = []
        for reg in registros:
            if filtro_alvo and _situacao_linha(reg) != filtro_alvo:
                continue
            if busca:
                alvo_busca = " ".join(str(reg.get(c) or "") for c in ("assunto", "chamado_pai", "chamado_filho")).lower()
                if busca not in alvo_busca:
                    continue
            registros_filtrados.append(reg)

        # Link para abrir o chamado direto no OTRS. Se o template não estiver
        # configurado no .env, as colunas caem para texto simples (sem link).
        _url_template = config_mgr.get("OTRS_URL_CHAMADO", "") or ""
        _tem_link = "{numero}" in _url_template

        def _celula_chamado(numero):
            numero = (numero or "").strip()
            if not numero:
                return None
            return _url_template.format(numero=numero) if _tem_link else numero

        # Resumo das notificações num só SELECT: uma consulta por linha exibida
        # seria N consultas para uma coluna informativa.
        _notif = resumo_de_notificacoes(
            [(r.get("chamado_filho") or "").strip() for r in registros_filtrados
             if (r.get("chamado_filho") or "").strip()]
        )

        def _selo_whats(numero):
            """Coluna 'Avisado?': célula vazia significa que não foi pedido aviso."""
            r = _notif.get((numero or "").strip())
            if not r:
                return "—"
            if r["falhas"] and not r["ok"]:
                return f"❌ falhou ({r['falhas']})"
            if r["falhas"]:
                return f"⚠️ {r['ok']} ok, {r['falhas']} falhou"
            return f"✅ {r['ok']}"

        linhas = []
        for reg in registros_filtrados:
            linha = {
                "Data de Criação": reg.get("data_criacao"),
                "Assunto": reg.get("assunto"),
                "Chamado Pai": _celula_chamado(reg.get("chamado_pai")),
                "Status Pai": _selo(reg.get("status_pai")),
                "Chamado Filho": _celula_chamado(reg.get("chamado_filho")),
                "Status Filho": _selo(reg.get("status_filho")),
                "Avisado?": _selo_whats(reg.get("chamado_filho")),
            }
            if mostrar_estado_detalhado:
                linha["Estado Pai (OTRS)"] = reg.get("estado_pai") or "—"
                linha["Estado Filho (OTRS)"] = reg.get("estado_filho") or "—"
            linhas.append(linha)

        config_colunas = {}
        if _tem_link:
            # display_text extrai o número do fim da URL, para a célula mostrar
            # "2026...1234" em vez do link inteiro.
            for coluna in ("Chamado Pai", "Chamado Filho"):
                config_colunas[coluna] = st.column_config.LinkColumn(coluna, display_text=r"(\d+)$")

        # A "última verificação" é a mais recente entre todos os registros -
        # pegar simplesmente a primeira não vazia daria uma data desatualizada
        # quando um registro novo ainda não foi verificado.
        def _parse_carimbo(texto):
            try:
                return datetime.strptime(texto, "%d/%m/%Y %H:%M:%S")
            except (TypeError, ValueError):
                return None

        carimbos = [c for c in (_parse_carimbo(r.get("status_verificado_em")) for r in registros) if c]
        ultima_verificacao = max(carimbos) if carimbos else None

        # O executor atualiza sozinho a cada STATUS_INTERVALO_H horas. O botão
        # aqui só registra um pedido: quem abre o navegador continua sendo o
        # executor, um robô por vez. Antes ele rodava o Selenium DENTRO da
        # sessão — a tela ficava presa e a consulta morria se a aba fechasse.
        #
        # O bloco inteiro é um fragmento que se reexecuta enquanto há pedido em
        # pé. Sem isso a tela não muda depois do clique, e quem clicou clica de
        # novo — cada clique custa uma sessão inteira do OTRS (aconteceu: quatro
        # consultas seguidas do mesmo dado em doze minutos).
        _pedido_em = pedido_de_status_pendente()

        @st.fragment(run_every=3 if _pedido_em else None)
        def _painel_status_otrs():
            pendente = pedido_de_status_pendente()
            if _pedido_em and not pendente:
                # O executor acabou de atender: recarrega a página para os
                # status novos aparecerem na tabela abaixo, não só aqui.
                st.rerun(scope="app")

            col_b1, col_b2 = st.columns([3, 2])
            with col_b1:
                if ultima_verificacao:
                    minutos = (agora_br().replace(tzinfo=None) - ultima_verificacao).total_seconds() / 60
                    ha = (f"há {int(minutos)} min" if minutos < 90 else
                          f"há {int(minutos / 60)}h" if minutos < 2880 else
                          f"há {int(minutos / 1440)} dias")
                    st.caption(
                        f"Status verificado no OTRS em "
                        f"**{ultima_verificacao.strftime('%d/%m/%Y às %H:%M')}** ({ha}). "
                        f"A atualização é automática a cada {STATUS_INTERVALO_H}h."
                    )
                else:
                    st.caption(
                        f"Status ainda não verificado no OTRS. A atualização é automática "
                        f"a cada {STATUS_INTERVALO_H}h."
                    )
            with col_b2:
                # Desabilitado enquanto o pedido está em pé: é o que impede o
                # clique repetido de virar consulta repetida.
                if st.button("🔄 Atualizar agora", width="stretch",
                             disabled=bool(pendente), key="btn_status_agora"):
                    if not numeros_para_verificar(somente_pendentes=True):
                        st.info("Nada a verificar: todos os chamados já constam como fechados.")
                    elif pedir_atualizacao_de_status(quem="botão do Histórico"):
                        st.rerun(scope="app")
                    else:
                        st.error("Não foi possível registrar o pedido; veja o log.")

            if pendente:
                st.info(
                    f"⏳ **Atualização pedida às {pendente.strftime('%H:%M:%S')}** — "
                    f"o executor vai consultar {len(numeros_para_verificar())} chamado(s). "
                    f"Leva cerca de um minuto e esta tela se atualiza sozinha."
                )

        _painel_status_otrs()

        if not linhas:
            st.info("Nenhuma solicitação corresponde ao filtro/busca atual.")
        else:
            if len(linhas) != len(registros):
                st.caption(f"Exibindo {len(linhas)} de {len(registros)} solicitações.")
            st.dataframe(
                linhas,
                column_config=config_colunas or None,
                hide_index=True,
                width="stretch",
            )

        # Detalhe das notificações: quem recebeu, quando, e o erro quando falhou.
        # Antes isso existia só no arquivo de log, que rotaciona — não dava para
        # responder "o supervisor foi avisado do chamado X?" depois de alguns dias.
        _envios = listar_notificacoes(limite=200)
        if _envios:
            falhas = sum(1 for e in _envios if not e["sucesso"])
            rotulo = f"📲 Notificações de WhatsApp ({len(_envios)}"
            rotulo += f", {falhas} com falha)" if falhas else ")"
            with st.expander(rotulo):
                st.dataframe(
                    [{
                        "Enviado em": e["enviado_em"],
                        "Chamado": e["chamado"] or "—",
                        "Cidade": e["cidade"] or "—",
                        "Destinatário": e["destinatario"] or "—",
                        "Número": e["numero"] or "—",
                        "Anexo": "sim" if e["com_anexo"] else "não",
                        "Resultado": "✅ enviado" if e["sucesso"] else f"❌ {e['erro'] or 'falhou'}",
                    } for e in _envios],
                    hide_index=True,
                    width="stretch",
                )

with tab_config:
    st.markdown("### 🔒 Acesso Restrito")

    # Aceita hash (preferido) ou o texto puro legado - ver senha_painel_confere().
    ha_senha_configurada = bool(
        (config_mgr.get("SENHA_PAINEL_ADMIN_HASH") or "").strip()
        or config_mgr.get("SENHA_PAINEL_ADMIN")
    )

    if not ha_senha_configurada:
        st.warning(
            "⚠️ Nenhuma senha de administrador foi configurada ainda, então esta aba "
            "está bloqueada por padrão. Para liberar o acesso, adicione a linha "
            "`SENHA_PAINEL_ADMIN=sua_senha_aqui` no arquivo `.env` (na mesma pasta do "
            "`app.py`) e reinicie o app."
        )
    else:
        bloqueado, bloqueado_ate = _painel_esta_bloqueado()
        if bloqueado:
            st.error(
                f"❌ Muitas tentativas incorretas. Painel bloqueado até "
                f"{bloqueado_ate.strftime('%d/%m/%Y %H:%M:%S')}."
            )
        else:
            senha_master_digitada = st.text_input(
                "Digite a senha de administrador para acessar as configurações:",
                type="password",
                key="senha_master_painel"
            )

            if senha_painel_confere(senha_master_digitada, config_mgr):
                _resetar_lockout_painel()
                st.success("🔓 Acesso liberado!")

                if painel_usa_senha_em_texto_puro(config_mgr):
                    st.warning(
                        "🔓 **A senha deste painel está guardada em texto puro no `.env`.** "
                        "Qualquer pessoa com acesso ao servidor (ou a um backup do arquivo) "
                        "consegue lê-la. Use o botão abaixo para convertê-la em hash — a senha "
                        "de acesso continua exatamente a mesma."
                    )
                    if st.button("🔐 Proteger a senha atual com hash", type="secondary"):
                        # Gera o hash da senha que o usuário ACABOU de digitar (a
                        # correta, já validada acima) e apaga o texto puro do .env.
                        config_mgr.set("SENHA_PAINEL_ADMIN_HASH", gerar_hash_senha(senha_master_digitada))
                        config_mgr.set("SENHA_PAINEL_ADMIN", "")
                        config_mgr.save()
                        st.success(
                            "✅ Senha convertida para hash e removida em texto puro do `.env`. "
                            "Continue usando a mesma senha para entrar aqui."
                        )

                st.markdown("---")

                # Sub-abas dentro de Configurações (todas já protegidas pela
                # senha, que é validada no nível da aba).
                sub_parametros, sub_cidades, sub_notif = st.tabs(
                    ["🔧 Parâmetros do .env", "🏙️ Cidades", "📱 Notificações WhatsApp"]
                )

                with sub_parametros:
                    st.markdown("### 🔐 Credenciais do OTRS")
                    u_env = st.text_input("Usuário:", value=config_mgr.get("USUARIO", ""))
                    s_env = st.text_input(
                        "Nova senha do OTRS:", value="", type="password",
                        help="Deixe em branco para manter a senha atual sem alterações. "
                             "O valor salvo não é reexibido aqui por segurança."
                    )
                    url_env = st.text_input("URL do OTRS:", value=config_mgr.get("URL_SISTEMA", ""))

                    st.markdown("### ⏳ Controle de Fluxo e Timeouts")
                    col_t1, col_t2, col_t3 = st.columns(3)
                    with col_t1:
                        t_padrao = st.text_input("Timeout Padrão:", value=config_mgr.get("TIMEOUT_PADRAO", "20"))
                    with col_t2:
                        t_login = st.text_input("Timeout Login:", value=config_mgr.get("TIMEOUT_LOGIN", "15"))
                    with col_t3:
                        t_nav = st.text_input("Timeout Navegação:", value=config_mgr.get("TIMEOUT_NAVEGACAO", "10"))

                    col_r1, col_r2 = st.columns(2)
                    with col_r1:
                        n_tentativas = st.text_input("Nº Max de Retentativas:", value=config_mgr.get("NUMERO_TENTATIVAS", "3"))
                    with col_r2:
                        d_tentativas = st.text_input("Delay entre Retries (s):", value=config_mgr.get("DELAY_ENTRE_TENTATIVAS", "2"))

                    modo_headless_atual = str(config_mgr.get("MODO_HEADLESS", "True")).strip().lower() in ("true", "1", "yes", "sim")
                    headless_novo = st.checkbox(
                        "Executar Chrome em modo headless (sem interface gráfica)",
                        value=modo_headless_atual,
                        help="Mantenha LIGADO em servidores/Docker/ZimaOS sem monitor - sem isso o "
                             "Chrome não abre. Só desligue se estiver rodando localmente com ambiente gráfico."
                    )

                    if st.button("💾 Gravar alterações no .env", type="secondary"):
                        config_mgr.set("USUARIO", u_env)
                        if s_env:  # só sobrescreve a senha se algo novo foi digitado
                            config_mgr.set("SENHA", s_env)
                        config_mgr.set("URL_SISTEMA", url_env)
                        config_mgr.set("TIMEOUT_PADRAO", t_padrao)
                        config_mgr.set("TIMEOUT_LOGIN", t_login)
                        config_mgr.set("TIMEOUT_NAVEGACAO", t_nav)
                        config_mgr.set("NUMERO_TENTATIVAS", n_tentativas)
                        config_mgr.set("DELAY_ENTRE_TENTATIVAS", d_tentativas)
                        config_mgr.set("MODO_HEADLESS", str(headless_novo))
                        config_mgr.save()
                        st.success("Configurações atualizadas no arquivo físico `.env` com sucesso!")

                with sub_cidades:
                    st.markdown("### 🏙️ Cidades por empresa")
                    st.caption(
                        "Cada cidade precisa de uma **regional**, que decide para qual fila ROT "
                        "o chamado filho vai. Regional sem fila mapeada faz a automação parar "
                        "depois de criar o chamado pai — por isso a coluna é uma lista fechada."
                    )

                    empresa_cid = st.selectbox(
                        "Empresa:", sorted(CIDADES_POR_EMPRESA.keys()), key="cidades_empresa"
                    )
                    cidades_empresa = CIDADES_POR_EMPRESA.get(empresa_cid, {})

                    # Opções da coluna Regional: as que têm fila ROT mapeada +
                    # as que já estão em uso (para não perder dado existente que
                    # ainda não foi mapeado, como "São Paulo").
                    regionais_mapeadas = set(FILA_ROT_POR_REGIONAL)
                    regionais_em_uso = {r for r in cidades_empresa.values() if r}
                    opcoes_regional = sorted(regionais_mapeadas | regionais_em_uso)

                    sem_fila = sorted(regionais_em_uso - regionais_mapeadas)
                    if sem_fila:
                        st.warning(
                            f"⚠️ Regional sem fila ROT mapeada em uso nesta empresa: **{', '.join(sem_fila)}**. "
                            "Chamados dessas cidades vão falhar depois de criar o chamado pai. "
                            "Mapeie a fila em `FILA_ROT_POR_REGIONAL` (no código) ou troque a regional dessas cidades."
                        )

                    col_c1, col_c2 = st.columns(2)
                    col_c1.metric("Cidades nesta empresa", len(cidades_empresa))
                    col_c2.metric("Regionais disponíveis", len(regionais_mapeadas))

                    st.markdown(
                        "Edite direto na tabela: altere a regional, acrescente linhas no fim "
                        "ou selecione uma linha e aperte *delete* para remover."
                    )
                    linhas_cidades = [
                        {"Cidade": c, "Regional": r} for c, r in sorted(cidades_empresa.items())
                    ]
                    editado = st.data_editor(
                        linhas_cidades,
                        num_rows="dynamic",
                        width="stretch",
                        hide_index=True,
                        column_config={
                            "Cidade": st.column_config.TextColumn("Cidade", required=True),
                            "Regional": st.column_config.SelectboxColumn(
                                "Regional", options=opcoes_regional, required=True
                            ),
                        },
                        key=f"editor_cidades_{empresa_cid}",
                    )

                    if st.button("💾 Salvar cidades", type="primary", key="btn_salvar_cidades"):
                        # st.data_editor devolve list[dict] ou DataFrame conforme
                        # a versão/entrada; normalizamos antes de validar.
                        registros = editado if isinstance(editado, list) else editado.to_dict("records")

                        novo_mapa, vazias, duplicadas = {}, 0, []
                        for reg in registros:
                            cidade = (reg.get("Cidade") or "").strip()
                            regional = (reg.get("Regional") or "").strip()
                            if not cidade or not regional:
                                vazias += 1
                                continue
                            if cidade in novo_mapa:
                                duplicadas.append(cidade)
                                continue
                            novo_mapa[cidade] = regional

                        if not novo_mapa:
                            st.error("❌ Nada foi salvo: a lista ficaria vazia.")
                        elif duplicadas:
                            st.error(
                                f"❌ Nada foi salvo: cidade repetida — **{', '.join(sorted(set(duplicadas)))}**. "
                                "Cada cidade só pode aparecer uma vez por empresa."
                            )
                        else:
                            try:
                                completo = dict(CIDADES_POR_EMPRESA)
                                completo[empresa_cid] = novo_mapa
                                salvar_cidades_por_empresa(completo)
                                msg = f"✅ {len(novo_mapa)} cidade(s) salva(s) em `cidades.json` para **{empresa_cid}**."
                                if vazias:
                                    msg += f" ({vazias} linha(s) incompleta(s) foram ignoradas.)"
                                st.session_state["_msg_cidades"] = msg
                                st.rerun()
                            except Exception as e:
                                logger.error(f"❌ Erro ao salvar cidades.json: {e}", exc_info=True)
                                st.error(f"❌ Não foi possível salvar: {e}")

                    if st.session_state.get("_msg_cidades"):
                        st.success(st.session_state.pop("_msg_cidades"))

                with sub_notif:
                    st.markdown("### 📱 Gerenciamento de Notificações WhatsApp")
                    notif = carregar_notificacoes()

                    todas_regionais = sorted({r for m in CIDADES_POR_EMPRESA.values() for r in m.values() if r})
                    todas_cidades = sorted({c for m in CIDADES_POR_EMPRESA.values() for c in m})

                    enviar_sup = st.checkbox(
                        "Enviar notificação para o supervisor da regional/cidade",
                        value=bool(notif.get("enviar_supervisor")),
                        key="notif_enviar_sup",
                        help="Desligado, só a cópia fixa (abaixo) recebe — que é o comportamento antigo.",
                    )

                    # ---------- 1. Supervisores ----------
                    st.markdown("#### 👤 Supervisores")
                    st.caption(
                        "O número precisa do código do país: **55** + DDD + número "
                        "(ex.: 5534912345678). Desmarcar *Ativo* suspende as notificações "
                        "dessa pessoa sem perder as atribuições."
                    )
                    linhas_sup = [
                        {"Supervisor": nome, "Número (55+DDD)": (d or {}).get("numero", ""),
                         "Ativo": bool((d or {}).get("ativo", True))}
                        for nome, d in sorted((notif.get("supervisores") or {}).items())
                    ]
                    # Uma linha em branco quando não há ninguém cadastrado: com a
                    # lista vazia o st.data_editor não consegue descobrir quais são
                    # as colunas e renderiza uma grade inútil, sem nem o "+" para
                    # acrescentar linha. Linhas totalmente vazias são descartadas
                    # na hora de salvar, então isso não cria supervisor fantasma.
                    if not linhas_sup:
                        linhas_sup = [{"Supervisor": "", "Número (55+DDD)": "", "Ativo": True}]
                    sup_editado = st.data_editor(
                        linhas_sup, num_rows="dynamic", width="stretch", hide_index=True,
                        column_config={
                            "Supervisor": st.column_config.TextColumn("Supervisor"),
                            "Número (55+DDD)": st.column_config.TextColumn("Número (55+DDD)"),
                            "Ativo": st.column_config.CheckboxColumn("Ativo", default=True),
                        },
                        key="editor_supervisores",
                    )
                    regs_sup = sup_editado if isinstance(sup_editado, list) else sup_editado.to_dict("records")
                    nomes_sup = sorted({(r.get("Supervisor") or "").strip() for r in regs_sup if (r.get("Supervisor") or "").strip()})

                    # ---------- 2. Supervisor por regional ----------
                    st.markdown("#### 🗺️ Supervisor de cada regional")
                    st.caption("Vale para todas as cidades da regional, exceto as listadas como exceção abaixo.")
                    por_reg_atual = notif.get("por_regional") or {}
                    linhas_reg = [
                        {"Regional": r, "Supervisor": por_reg_atual.get(r, "")} for r in todas_regionais
                    ]
                    reg_editado = st.data_editor(
                        linhas_reg, width="stretch", hide_index=True, num_rows="fixed",
                        column_config={
                            "Regional": st.column_config.TextColumn("Regional", disabled=True),
                            "Supervisor": st.column_config.SelectboxColumn(
                                "Supervisor", options=[""] + nomes_sup,
                                help="Deixe em branco para não notificar supervisor nessa regional.",
                            ),
                        },
                        key="editor_por_regional",
                    )
                    regs_reg = reg_editado if isinstance(reg_editado, list) else reg_editado.to_dict("records")

                    # ---------- 3. Exceções por cidade ----------
                    st.markdown("#### 🏙️ Exceções por cidade")
                    st.caption(
                        "Para quando uma regional é dividida entre supervisores — é o caso de "
                        "**Noroeste de Minas**, onde parte das cidades é de um e parte de outro. "
                        "O que estiver aqui tem prioridade sobre a regional."
                    )
                    por_cid_atual = notif.get("por_cidade") or {}
                    linhas_exc = [
                        {"Cidade": c, "Supervisor": s} for c, s in sorted(por_cid_atual.items())
                    ]
                    # Mesmo motivo do editor de supervisores: lista vazia impede o
                    # st.data_editor de montar as colunas.
                    if not linhas_exc:
                        linhas_exc = [{"Cidade": "", "Supervisor": ""}]
                    exc_editado = st.data_editor(
                        linhas_exc, num_rows="dynamic", width="stretch", hide_index=True,
                        column_config={
                            "Cidade": st.column_config.SelectboxColumn("Cidade", options=[""] + todas_cidades),
                            "Supervisor": st.column_config.SelectboxColumn("Supervisor", options=[""] + nomes_sup),
                        },
                        key="editor_excecoes",
                    )
                    regs_exc = exc_editado if isinstance(exc_editado, list) else exc_editado.to_dict("records")

                    # ---------- 4. Cópia fixa ----------
                    st.markdown("#### 📋 Cópia fixa (opcional)")
                    copia = notif.get("copia_fixa") or {}
                    col_cf1, col_cf2, col_cf3 = st.columns([1, 1, 1.4])
                    with col_cf1:
                        copia_ativo = st.checkbox("Enviar sempre também para:", value=bool(copia.get("ativo")), key="notif_copia_ativo")
                    with col_cf2:
                        copia_nome = st.text_input("Nome:", value=copia.get("nome", ""), key="notif_copia_nome")
                    with col_cf3:
                        copia_num = st.text_input("Número (55+DDD):", value=copia.get("numero", ""), key="notif_copia_num")
                    st.caption("É assim que todas as mensagens são enviadas hoje. Pode desligar quando os supervisores assumirem.")

                    # ---------- 5. Salvar ----------
                    if st.button("💾 Salvar notificações", type="primary", key="btn_salvar_notif"):
                        supervisores, erros, vistos = {}, [], set()
                        for r in regs_sup:
                            nome = (r.get("Supervisor") or "").strip()
                            num = normalizar_numero_whatsapp(r.get("Número (55+DDD)"))
                            if not nome and not num:
                                continue
                            if not nome or not num:
                                erros.append("Há supervisor sem nome ou sem número.")
                                continue
                            if nome in vistos:
                                erros.append(f"Supervisor repetido: **{nome}**.")
                                continue
                            if not (12 <= len(num) <= 13) or not num.startswith("55"):
                                erros.append(
                                    f"Número de **{nome}** parece inválido (`{num}`): use 55 + DDD + número."
                                )
                                continue
                            vistos.add(nome)
                            supervisores[nome] = {"numero": num, "ativo": bool(r.get("Ativo", True))}

                        por_regional = {
                            (r.get("Regional") or "").strip(): (r.get("Supervisor") or "").strip()
                            for r in regs_reg
                            if (r.get("Supervisor") or "").strip()
                        }
                        por_cidade, cidades_vistas = {}, set()
                        for r in regs_exc:
                            cidade = (r.get("Cidade") or "").strip()
                            sup = (r.get("Supervisor") or "").strip()
                            if not cidade or not sup:
                                continue
                            if cidade in cidades_vistas:
                                erros.append(f"Cidade repetida nas exceções: **{cidade}**.")
                                continue
                            cidades_vistas.add(cidade)
                            por_cidade[cidade] = sup

                        # Atribuição apontando para supervisor que não existe mais
                        orfaos = sorted(
                            {s for s in list(por_regional.values()) + list(por_cidade.values()) if s not in supervisores}
                        )
                        if orfaos:
                            erros.append(f"Atribuição para supervisor inexistente: **{', '.join(orfaos)}**.")

                        copia_num_norm = normalizar_numero_whatsapp(copia_num)
                        if copia_ativo and not copia_num_norm:
                            erros.append("A cópia fixa está ligada mas sem número.")

                        if erros:
                            st.error("❌ Nada foi salvo:\n\n" + "\n".join(f"- {e}" for e in dict.fromkeys(erros)))
                        else:
                            try:
                                salvar_notificacoes({
                                    "enviar_supervisor": bool(enviar_sup),
                                    "supervisores": supervisores,
                                    "por_regional": por_regional,
                                    "por_cidade": por_cidade,
                                    "copia_fixa": {
                                        "ativo": bool(copia_ativo),
                                        "nome": (copia_nome or "Cópia fixa").strip(),
                                        "numero": copia_num_norm,
                                    },
                                })
                                st.session_state["_msg_notif"] = (
                                    f"✅ Salvo: {len(supervisores)} supervisor(es), "
                                    f"{len(por_regional)} regional(is) e {len(por_cidade)} exceção(ões) por cidade."
                                )
                                st.rerun()
                            except Exception as e:
                                logger.error(f"❌ Erro ao salvar notificacoes.json: {e}", exc_info=True)
                                st.error(f"❌ Não foi possível salvar: {e}")

                    if st.session_state.get("_msg_notif"):
                        st.success(st.session_state.pop("_msg_notif"))

                    # ---------- 6. Simulador ----------
                    st.markdown("---")
                    st.markdown("#### 🔎 Quem receberia?")
                    st.caption("Confere a configuração **salva** — salve antes para testar o que acabou de mudar.")
                    cidade_sim = st.selectbox("Simular para a cidade:", todas_cidades, key="notif_sim_cidade")
                    regional_sim = next(
                        (m[cidade_sim] for m in CIDADES_POR_EMPRESA.values() if cidade_sim in m), ""
                    )
                    destinos_sim = resolver_destinos_whatsapp(cidade_sim, regional_sim)
                    if destinos_sim:
                        st.success(
                            f"**{cidade_sim}** (regional *{regional_sim}*) notificaria: "
                            + ", ".join(f"**{r}** (`{n}`)" for r, n in destinos_sim)
                        )
                    else:
                        st.warning(f"**{cidade_sim}** (regional *{regional_sim}*) não notificaria ninguém.")

                    # ---------- 7. Cobertura ----------
                    notif_salvo = carregar_notificacoes()
                    if notif_salvo.get("enviar_supervisor"):
                        sem_cobertura = sorted({
                            r for r in todas_regionais
                            if not (notif_salvo.get("por_regional") or {}).get(r)
                        })
                        if sem_cobertura:
                            cidades_descobertas = sorted({
                                c for m in CIDADES_POR_EMPRESA.values() for c, r in m.items()
                                if r in sem_cobertura and c not in (notif_salvo.get("por_cidade") or {})
                            })
                            st.info(
                                f"ℹ️ **{len(sem_cobertura)} regional(is) sem supervisor**: "
                                f"{', '.join(sem_cobertura)} — {len(cidades_descobertas)} cidade(s) "
                                "cairiam só na cópia fixa."
                            )

            elif senha_master_digitada:
                _registrar_tentativa_falha_painel()
                st.error("❌ Senha incorreta! Acesso negado às configurações do sistema.")

with tab_changelog:
    st.markdown("### 🗒️ Changelog")
    conteudo_changelog = carregar_changelog()
    if conteudo_changelog is None:
        st.info(
            "⚠️ Arquivo `CHANGELOG.md` não encontrado nesta instalação. "
            "Ele precisa estar na mesma pasta do `app.py`."
        )
    else:
        st.markdown(conteudo_changelog)