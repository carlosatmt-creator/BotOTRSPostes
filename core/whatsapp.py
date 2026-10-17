"""Notificação por WhatsApp via Evolution GO. Sempre best-effort."""
import base64
import logging
import os

import requests

from core.arquivos import eh_imagem
from core.banco import registrar_notificacao
from core.config import agora_br
from core.notificacoes import resolver_destinos_whatsapp
from core.robo import perfil_do_chamado

logger = logging.getLogger(__name__)

# --- NOTIFICAÇÃO VIA WHATSAPP (Evolution GO) ---
# Recurso experimental (checkbox "Enviar chamado via Whatsapp"): avisa um
# supervisor regional por WhatsApp depois que o chamado é criado com sucesso.
# A Evolution GO roda no mesmo servidor ZimaOS (network_mode: host no
# docker-compose, então "127.0.0.1:4100" já alcança). A API usa rotas
# /send/text e /send/media (não o padrão /message/sendText/{instance} do
# Evolution Node) e autentica com o header "apikey" = token da instância.
def saudacao_por_horario(agora=None):
    """06:00-11:59 Bom dia | 12:00-17:59 Boa tarde | 18:00-05:59 Boa noite."""
    hora = (agora or agora_br()).hour
    if 6 <= hora < 12:
        return "Bom dia"
    if 12 <= hora < 18:
        return "Boa tarde"
    return "Boa noite"

def montar_mensagem_whatsapp(dados, chamado_filho, url_chamado, agora=None):
    agora = agora or agora_br()
    # Mesmo perfil que decide o corpo do chamado no OTRS: a mensagem não pode
    # anunciar "Quantidade de Postes" num mutirão nem "Horario" numa
    # notificação — campos que aqueles tipos nem coletam sairiam vazios,
    # passando por informação faltando em vez de campo que não existe.
    perfil = perfil_do_chamado(dados.get("tipo_servico"), dados.get("empresa"))
    linhas = [
        # Data e horário são os do CHAMADO, não os do envio. A data usava
        # `agora` e mostrava o dia em que a mensagem saiu: um chamado aberto em
        # 03/08 para obra em 04/08 avisava "Data: 03/08" logo abaixo de um
        # assunto dizendo 04/08 - duas datas diferentes para a mesma obra.
        # Vale sempre que a criação não é no mesmo dia da obra, o que passou a
        # ser a regra com o agendamento em D-1.
        f"{perfil['rotulo_data_whats']}: {dados['data']}",
    ]
    if perfil["tem_horario"]:
        # O horário aceita texto livre (ex. "7:00 as 16:00", "manhã"), então vai
        # literal, sem interpretação.
        linhas.append(f"Horario: {dados['horario']}")
    linhas.append(f"Cidade: {dados['cidade']}")
    linhas.append(f"Regional: {dados['regiao']}")
    if perfil["tem_qtd_postes"]:
        linhas.append(f"Quantidade de Postes: {dados['qtd_postes']}")
    linhas.append(f"Localização: {dados['localizacao']}")

    corpo = "\n".join(linhas)
    return (
        f"{saudacao_por_horario(agora)}!\n"
        f"Foi criado o chamado \"{dados['assunto']}\" com número \"{chamado_filho or '?'}\"\n"
        f"\n"
        f"{corpo}\n"
        f"\n"
        f"Para mais detalhes acessar o chamado no OTRS pelo Link {url_chamado}"
    )

class EvolutionWhatsApp:
    """Cliente mínimo da Evolution GO. Cada chamada tem timeout curto e não
    deixa exceção de rede escapar - quem decide o que fazer com falha é
    quem chama (aqui, sempre `notificar_supervisor_whatsapp`, que é best-effort)."""

    def __init__(self, config):
        self.base_url = (config.get("EVOLUTION_API_URL") or "").rstrip("/")
        self.api_key = config.get("EVOLUTION_API_KEY", "")

    def _post(self, rota, payload):
        resp = requests.post(
            f"{self.base_url}{rota}",
            json=payload,
            headers={"apikey": self.api_key, "Content-Type": "application/json"},
            timeout=(5, 20),
        )
        resp.raise_for_status()
        return resp

    def enviar_texto(self, numero, texto):
        self._post("/send/text", {"number": numero, "text": texto})

    def enviar_midia(self, numero, caminho_arquivo, legenda):
        """Envia imagem ou documento, conforme a extensão. Devolve o tipo usado.

        `type` "image" para foto e "document" para o resto (PDF) - ambos
        confirmados por envio real. Mandar PDF como "image" geraria mídia
        quebrada no WhatsApp.
        """
        tipo = "image" if eh_imagem(caminho_arquivo) else "document"
        with open(caminho_arquivo, "rb") as f:
            # A Evolution GO quer base64 "puro" no campo `url` - um prefixo
            # data:<mime>;base64, (comum em outras APIs) faz ela responder
            # 400 "invalid base64 encoding". Confirmado por teste real.
            b64 = base64.b64encode(f.read()).decode("utf-8")
        self._post("/send/media", {
            "number": numero,
            "type": tipo,
            "url": b64,
            "caption": legenda,
            # No documento é o filename que o WhatsApp mostra para quem recebe,
            # então a extensão precisa vir junto.
            "filename": os.path.basename(caminho_arquivo),
        })
        return tipo

def montar_url_chamado(config, numero, ticket_id=None):
    """Endereço do chamado no OTRS, preferindo o TicketID quando conhecido.

    O link por `TicketNumber` abre o chamado certo, mas o OTRS **não** popula o
    `TicketID` na URL a partir dele — e módulos que dependem do parâmetro (o
    assistente de IA, que é por onde a equipe fecha chamado) abrem em modo
    genérico e ficam inúteis. Com o ID em mão, mandamos pelo caminho que
    funciona; sem ele, cai no de sempre, que ao menos abre o chamado.
    """
    if ticket_id:
        modelo_id = (config.get("OTRS_URL_CHAMADO_ID", "") or "").strip()
        if modelo_id:
            return modelo_id.format(id=ticket_id)
    modelo = config.get("OTRS_URL_CHAMADO", "") or ""
    return modelo.format(numero=numero or "")

def notificar_supervisor_whatsapp(config, dados, chamado_filho, caminhos_imagens,
                                  status_cb=None, ticket_id_filho=None):
    """Best-effort: qualquer falha aqui é logada e engolida - o WhatsApp é um
    aviso extra, nunca pode derrubar o resultado de sucesso da criação do
    chamado no OTRS (que já aconteceu antes desta função ser chamada)."""
    def avisar(msg):
        """Loga e repassa para quem acompanha. NUNCA levanta.

        O `status_cb` é de quem chama (a tela, ou o `avisar` do executor, que
        grava progresso no banco). Deixá-lo levantar aqui dentro causava dois
        estragos, ambos piores que perder uma linha de progresso:

        - Chamado DENTRO do laço de destinatários, logo depois de um envio bem
          sucedido, a exceção caía no `except` do laço e o destinatário era
          gravado como FALHA. Um chamado cujo aviso chegou entraria em
          `chamados_sem_aviso()` e acenderia um 503 mentiroso, além de um
          WhatsApp de alerta dizendo que ninguém foi avisado.
        - Chamado no `except` externo (a última linha desta função), a exceção
          escapava de `notificar_supervisor_whatsapp` inteira e subia até
          `executar_agendamento`, que marca AG_ERRO — o chamado JÁ estava
          criado no OTRS, mas a fila diria "chamado NÃO foi aberto", os anexos
          não seriam limpos, e o operador seria levado a abrir um DUPLICADO.

        O WhatsApp é aviso extra: não pode mudar o resultado de nada.
        """
        logger.info(msg)
        if status_cb:
            try:
                status_cb(msg)
            except Exception:
                logger.debug("status_cb do WhatsApp levantou; seguindo", exc_info=True)

    def registrar_ninguem_avisado(destinatario, motivo):
        """Deixa no banco a linha de que NINGUÉM foi avisado. NUNCA levanta.

        O alarme de "chamado criado sem aviso" não é um sinalizador: é uma
        pergunta ao banco (`chamados_sem_aviso()` agrupa `notificacoes_enviadas`
        por chamado e cobra `SUM(sucesso) = 0`). Chamado que não tem NENHUMA
        linha não entra no agrupamento — é invisível para ele.

        Por isso as duas saídas desta função que não passam pelo laço de
        destinatários precisam gravar aqui: sem destinatário configurado, e o
        `except` externo. Nas duas o chamado JÁ existe no OTRS e ninguém foi
        avisado — o pior desfecho que este alarme existe para pegar — e sem uma
        linha ele acontecia em silêncio, sem 503 e sem WhatsApp de alerta.

        Hoje o buraco está tapado por acidente, não por desenho: a cópia fixa
        do servidor está ativa, então `destinos` nunca vem vazio. Basta alguém
        desligá-la na aba Configurações para as 130 cidades da Sempre — nenhuma
        tem supervisor cadastrado — passarem a criar chamado sem avisar
        ninguém.

        `dados` é lido defensivamente de propósito: este helper também roda
        dentro do `except` externo, e se o que estourou lá em cima foi
        justamente um `dados` inesperado, repetir `dados.get(...)` aqui
        levantaria de novo — a exceção sairia de
        `notificar_supervisor_whatsapp`, que é best-effort e não pode mudar o
        resultado de uma execução que DEU CERTO.
        """
        try:
            cidade = dados.get("cidade") if isinstance(dados, dict) else None
            regiao = dados.get("regiao") if isinstance(dados, dict) else None
            # `registrar_notificacao` já tem try/except próprio e nunca levanta;
            # o try daqui cobre o resto da linha (o `dados`, os argumentos).
            registrar_notificacao(
                chamado_filho, cidade, regiao, destinatario, None,
                sucesso=False, com_anexo=False, erro=motivo,
            )
        except Exception:
            logger.debug("registro de 'ninguém avisado' falhou; seguindo", exc_info=True)

    try:
        destinos = resolver_destinos_whatsapp(dados.get("cidade"), dados.get("regiao"))
        if not destinos:
            avisar("⚠️ WhatsApp: nenhum destinatário configurado para esta cidade/regional - notificação pulada.")
            registrar_ninguem_avisado(
                "(nenhum destinatário configurado)",
                "O operador pediu aviso por WhatsApp e não havia destinatário "
                "para esta cidade/regional (sem supervisor e sem cópia fixa). "
                "O chamado foi criado e ninguém foi avisado.",
            )
            return False

        url_chamado = montar_url_chamado(config, chamado_filho, ticket_id_filho)
        texto = montar_mensagem_whatsapp(dados, chamado_filho, url_chamado)

        cliente = EvolutionWhatsApp(config)
        # Um anexo por notificação: imagem tem preferência (é o que a equipe de
        # campo precisa bater o olho); não havendo, vai o PDF como documento.
        disponiveis = [a for a in (caminhos_imagens or []) if os.path.exists(a)]
        anexo = next((a for a in disponiveis if eh_imagem(a)), None) or (disponiveis[0] if disponiveis else None)
        if not anexo and caminhos_imagens:
            logger.info("Nenhum anexo acessível; o WhatsApp vai só com o texto.")

        # Cada destinatário é independente: uma falha (número inválido, por
        # exemplo) não pode impedir que os outros recebam.
        enviados = 0
        for rotulo, numero in destinos:
            try:
                avisar(f"📲 Enviando WhatsApp para {rotulo}...")
                cliente.enviar_texto(numero, texto)
                # O TEXTO é o aviso: traz cidade, data e o link do chamado. O
                # anexo vai num envio separado, e falhar nele não desfaz o que
                # já chegou. Até 17/10/2026 os dois dividiam um `try`, e um
                # anexo recusado gravava o destinatário como NÃO avisado — com
                # um supervisor só, o `/saude` acusava "ninguém foi avisado"
                # (503 + alerta) sobre um supervisor que leu a mensagem.
                com_anexo, erro_anexo = False, None
                if anexo:
                    try:
                        tipo = cliente.enviar_midia(numero, anexo, f"Anexo {chamado_filho or '?'}")
                        logger.info(f"Anexo enviado a {rotulo} como {tipo}: {os.path.basename(anexo)}")
                        com_anexo = True
                    except Exception as e:
                        logger.warning(f"⚠️ Texto entregue a {rotulo}, mas o anexo falhou: {e}",
                                       exc_info=True)
                        avisar(f"⚠️ {rotulo} recebeu o texto, mas não o anexo: {e}")
                        erro_anexo = f"Texto entregue; falha no anexo: {type(e).__name__}: {e}"
                enviados += 1
                avisar(f"✅ WhatsApp enviado para {rotulo}.")
                # Registra por DESTINATÁRIO, não por chamado: quando um número
                # falha e os outros recebem, o resultado agregado esconderia
                # justamente quem ficou sem o aviso.
                registrar_notificacao(
                    chamado_filho, dados.get("cidade"), dados.get("regiao"),
                    rotulo, numero, sucesso=True, com_anexo=com_anexo, erro=erro_anexo,
                )
            except Exception as e:
                logger.warning(f"⚠️ Falha ao enviar WhatsApp para {rotulo}: {e}", exc_info=True)
                avisar(f"⚠️ Falha ao enviar para {rotulo}: {e}")
                registrar_notificacao(
                    chamado_filho, dados.get("cidade"), dados.get("regiao"),
                    rotulo, numero, sucesso=False, com_anexo=bool(anexo),
                    erro=f"{type(e).__name__}: {e}",
                )

        avisar(f"📲 WhatsApp: {enviados} de {len(destinos)} destinatário(s) notificado(s).")
        return enviados > 0
    except Exception as e:
        logger.warning(f"⚠️ Falha ao notificar via WhatsApp (chamado seguiu criado normalmente): {e}", exc_info=True)
        # `avisar`, não `status_cb` direto: este é o último ponto da função, e
        # uma exceção aqui não teria mais nenhum `except` acima dela — sairia
        # de `notificar_supervisor_whatsapp` levando junto o resultado de uma
        # execução que DEU CERTO.
        avisar(f"⚠️ Falha ao notificar via WhatsApp: {e}")
        # Mesma razão da gravação lá em cima. Na prática o que cai aqui estourou
        # ANTES do laço (resolver os destinos, montar a mensagem, criar o
        # cliente): dentro dele cada destinatário tem `try` próprio e já grava a
        # linha dele. Sem esta gravação o chamado ficaria sem linha NENHUMA, e
        # aí é invisível para `chamados_sem_aviso()`.
        #
        # E se algum dia alguém receber E a execução cair aqui, a linha a mais é
        # inofensiva: o alarme cobra `SUM(sucesso) = 0`, então um sucesso já
        # gravado continua tirando o chamado do alarme.
        registrar_ninguem_avisado(
            "(falha na notificação)",
            f"A notificação por WhatsApp falhou: {type(e).__name__}: {e}. "
            f"O chamado foi criado; o aviso pode não ter chegado a ninguém.",
        )
        return False
