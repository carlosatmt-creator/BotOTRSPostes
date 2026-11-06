"""O robô Selenium que dirige a interface web do OTRS."""
import base64
import csv
import io
import logging
import mimetypes
import os
import re
import time
from functools import lru_cache, wraps
from html import escape
from urllib.parse import urljoin

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from selenium.common.exceptions import (NoSuchElementException,
                                        StaleElementReferenceException,
                                        TimeoutException)
import requests
from webdriver_manager.chrome import ChromeDriverManager


class FalhaDeLogin(TimeoutException):
    """O login não terminou, e agora se sabe POR QUÊ.

    Herda de `TimeoutException` de propósito: até 05/11/2026 todo login que não
    chegava à tela inicial era essa exceção crua, e todo chamador (e teste) a
    captura assim. Quem sabe ler o motivo lê `tipo` e `motivo`; quem não sabe
    segue funcionando como antes.

    O que motivou: em 04/11/2026 o certificado TLS do OTRS venceu, o robô nem
    chegou à tela de login, e o log dizia "Falha no Login. Verifique as
    credenciais." — mandando conferir uma senha que estava certa. O diagnóstico
    custou várias sondagens à mão.

    `tipo`: "certificado" | "indisponivel" | "sessao" | "credencial" |
    "inesperada". `motivo` é a frase que o operador lê (WhatsApp, tela).
    """

    def __init__(self, tipo, motivo):
        self.tipo = tipo
        self.motivo = motivo
        super().__init__(motivo)


class ChamadoJaExiste(Exception):
    """O OTRS já tem chamado com este assunto, e não fomos nós que soubemos.

    Levantada ANTES de preencher qualquer formulário. O núcleo não decide o
    que fazer com isso — quem traduz em status e mensagem é o executor, como
    manda a separação (`CidadesIndisponiveis` segue a mesma forma).
    """

    def __init__(self, numeros):
        self.numeros = list(numeros)
        super().__init__("chamado(s) com este assunto ja existem: %s"
                         % ", ".join(self.numeros))

from core.arquivos import eh_imagem
from core.banco import classificar_estado_otrs as _banco_classificar
from core.config import LOG_DIR, agora_br
from core.tipos_servico import (TIPO_MUTIRAO, TIPO_NOTIFICACAO,
                                TIPO_TROCA_POSTES, normalizar_tipo)
from core.validacao import validar_dados

# Quantos prints de falha ficam em disco. Cada um tem ~50-100 KB; 20 cobrem
# semanas de falhas e não deixam a pasta crescer sem limite (o disco já encheu
# uma vez por causa de log).
FALHAS_DIR = os.path.join(LOG_DIR, "falhas")
FALHAS_MANTER = 20

logger = logging.getLogger(__name__)

# Navegadores e drivers instalados pelo próprio sistema operacional. A ordem
# importa: onde existe google-chrome (produção x86 atual) nada muda, porque ele
# vem primeiro e o Selenium já o encontra sozinho. O Chromium só entra em cena
# onde o Chrome não existe - caso do ARM64, para o qual o Google não publica
# build do Chrome (validado em hardware Ampere: Chromium 151 roda o fluxo todo).
NAVEGADORES_DO_SISTEMA = ("/usr/bin/google-chrome", "/usr/bin/google-chrome-stable",
                          "/usr/bin/chromium", "/usr/bin/chromium-browser")
DRIVERS_DO_SISTEMA = ("/usr/bin/chromedriver", "/usr/lib/chromium/chromedriver",
                      "/usr/lib/chromium-browser/chromedriver")

def _primeiro_executavel(caminhos):
    """Primeiro caminho da lista que existe e é executável (None se nenhum)."""
    for caminho in caminhos:
        if os.path.isfile(caminho) and os.access(caminho, os.X_OK):
            return caminho
    return None

@lru_cache(maxsize=1)
def obter_caminho_chromedriver():
    # Cacheado por processo para não checar/baixar o driver de novo a cada
    # execução - importante em ambientes Docker/ZimaOS onde a saída de rede
    # pode ser restrita ou lenta. O `lru_cache` faz isso sem amarrar o núcleo
    # a nenhuma interface.
    #
    # O driver do sistema tem prioridade porque, quando existe, veio do mesmo
    # pacote do navegador e as versões batem por construção. O webdriver_manager
    # baixa por fora e pode dessincronizar do browser instalado - foi assim que
    # o robô quebrou num ambiente novo. Onde não há driver de sistema (produção
    # x86 hoje, e Windows local), o comportamento continua exatamente o de antes.
    driver_do_sistema = _primeiro_executavel(DRIVERS_DO_SISTEMA)
    if driver_do_sistema:
        logger.info(f"Usando chromedriver do sistema: {driver_do_sistema}")
        return driver_do_sistema
    return ChromeDriverManager().install()

class ItemNaoEncontrado(Exception):
    """O item pedido não existe na lista do OTRS (fila, serviço, cliente...).

    Fica de fora dos tipos que o `retry` repete de propósito: se a opção não
    está no dropdown, tentar de novo não muda nada - só multiplica o tempo até
    o operador ver o erro. Diferente de um timeout, que costuma ser transitório.
    """

class ItemAmbiguo(ItemNaoEncontrado):
    """Mais de uma opção do OTRS casou com o alvo: a escolha viraria POSIÇÃO.

    Subclasse de `ItemNaoEncontrado` de propósito - para quem trata, os dois
    são o mesmo desfecho ("não deu para escolher o item com segurança") e todo
    tratador que já existe continua valendo. O tipo próprio existe para o dia
    em que alguém precisar separar "a opção sumiu do catálogo" de "o catálogo
    ganhou uma opção parecida": a primeira se conserta no OTRS, a segunda no
    mapa deste módulo.

    Também não é repetida pelo `retry`, pelo mesmo motivo da mãe: o dropdown
    não vai perder a segunda opção na tentativa seguinte.
    """

def _config_int(instancia, chave, padrao):
    """Inteiro vindo da config do robô, tolerando ausência e valor inválido.

    Um `.env` com `NUMERO_TENTATIVAS=` (vazio) ou `TIMEOUT_...=30s` derrubava a
    conversão no meio de um decorator - erro que não se parece em nada com a
    causa e que só aparece na hora de abrir chamado.
    """
    config = getattr(instancia, "config", None)
    if config is None or not hasattr(config, "get"):
        return padrao
    bruto = config.get(chave, padrao)
    try:
        return int(str(bruto).strip())
    except (TypeError, ValueError):
        logger.warning(f"⚠️ {chave}='{bruto}' não é um número inteiro; usando {padrao}.")
        return padrao

def retry(max_attempts=None, delay=None):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            instancia_robo = args[0] if args else None
            attempts = max_attempts
            wait_time = delay

            if attempts is None:
                attempts = _config_int(instancia_robo, "NUMERO_TENTATIVAS", 3)
            if wait_time is None:
                wait_time = _config_int(instancia_robo, "DELAY_ENTRE_TENTATIVAS", 2)

            # PISO DE UMA TENTATIVA. Com `NUMERO_TENTATIVAS=0` no .env o
            # `range(1, 1)` era vazio: a função decorada NÃO RODAVA e o wrapper
            # devolvia None sem erro nenhum. Em `selecionar_item` isso significa
            # o campo do OTRS ficar com o valor padrão e o chamado ser criado na
            # FILA ERRADA, calado - exatamente o desfecho que a escolha por nome
            # (em vez de por posição) existe para impedir.
            attempts = max(1, attempts)
            wait_time = max(0, wait_time)

            for tentativa in range(1, attempts + 1):
                try:
                    return func(*args, **kwargs)
                except (TimeoutException, StaleElementReferenceException, NoSuchElementException) as e:
                    if tentativa == attempts:
                        logger.error(f"❌ {func.__name__} falhou após {attempts} tentativas: {e}")
                        raise
                    logger.warning(f"⚠️ {func.__name__} falhou (tentativa {tentativa}/{attempts}). Aguardando {wait_time}s...")
                    time.sleep(wait_time)
            # Inalcançável com o piso acima, e é para continuar assim: sair
            # daqui devolvendo None é seguir com um campo do OTRS não preenchido.
            raise RuntimeError(f"{func.__name__}: nenhuma tentativa chegou a rodar.")
        return wrapper
    return decorator

# ==============================================================================
# 2. O ROBÔ (BACKEND - Selenium Headless Otimizado para Docker)
# ==============================================================================

# --- IDENTIDADE DOS ITENS SELECIONADOS NO OTRS ---
# Antes o robô escolhia os itens por POSIÇÃO (contando setas para baixo no
# dropdown). Isso falhava de um jeito perigoso: se o OTRS ganhasse uma fila
# nova antes da esperada, a contagem apontava para OUTRO item e o chamado era
# criado sem erro nenhum, só que na equipe errada. Agora tudo é escolhido pelo
# NOME; se o item não existir, o robô para com erro claro em vez de chutar.
#
# Os valores das <option> de fila vêm no formato "<id>||<caminho>" (ex.
# "314||DSO::PROJETOS OnNET::CEMIG OnNET"). Casamos só pelo caminho, porque o
# id numérico pode variar entre instalações do OTRS.
FILA_POR_EMPRESA = {
    "OnNet": "DSO::PROJETOS OnNET::CEMIG OnNET",
    "Sempre": "DSO::PROJETOS::CEMIG",
}

# Regional (como vem do cidades.json) -> fila ROT do chamado filho.
# Conferido item a item contra a ordem real do dropdown: o mapa antigo de
# setas apontava exatamente para estas filas.
FILA_ROT_POR_REGIONAL = {
    "Alto Paranaíba": "DSO::ROT::ALTO PARANAIBA",
    "Central Mineira": "DSO::ROT::CENTRAL MINEIRA",
    "Centro Oeste": "DSO::ROT::CENTRO OESTE",
    "Grande BH": "DSO::ROT::GRANDE BH",
    "Metropolitana 2 - Intersete": "DSO::ROT::METROPOLITANA 2 - INTERSETE",
    "Metrop. Sub 1": "DSO::ROT::METROPOLITANA SUB 1",
    "Metrop. Sub 2": "DSO::ROT::METROPOLITANA SUB 2",
    "Metrop. Sub 3": "DSO::ROT::METROPOLITANA SUB 3",
    "Noroeste de Minas": "DSO::ROT::NOROESTE DE MINAS",
    "Oeste de Minas": "DSO::ROT::OESTE DE MINAS",
    "Sul de Minas": "DSO::ROT::SUL",
}
# Antes, regional sem fila mapeada (ex. "São Paulo", das cidades Barueri/Cotia/
# Maravilhas) caía silenciosamente em NOROESTE DE MINAS - o chamado ia para a
# equipe errada sem ninguém perceber. Agora o robô para e avisa: é melhor o
# operador saber na hora do que descobrir depois que o chamado sumiu na fila
# errada. Para liberar uma regional nova, basta mapeá-la acima.

CLIENTE_BUSCA = "carlos"
CLIENTE_ESPERADO = "CARLOS AUGUSTO MATIAS"

# Cada fila tem seu próprio catálogo de serviços, e os nomes NÃO são iguais
# entre as empresas: na OnNet é "Troca de Postes" (plural) e na Sempre é
# "Troca de Poste" (singular). O código antigo não percebia isso porque
# buscava só por "troca" e contava setas.
SERVICO_PAI_POR_EMPRESA = {
    "OnNet": "Troca de Postes",
    "Sempre": "Troca de Poste",
}
SERVICO_FILHO = "Acompanhamento de Manutenção de Postes"
TIPO_CHAMADO = "Interno"
SLA_CHAMADO = "5 dias"
CONTRATO_BUSCA = "dso"

# --- DESTINOS POR TIPO DE SERVIÇO (v1.45.0) ---
# Três fluxos que compartilham TUDO exceto serviço e SLA: mesma fila do pai
# (por empresa), mesma fila do filho (por regional), mesmo tipo "Interno" e
# mesmo contrato. Por isso o que varia mora num mapa, e não num `if` espalhado
# pelo `executar()` — que tem 300 linhas e é o caminho que abre chamado real.
#
# Notificação e mutirão caem no MESMO destino no OTRS; o que os separa é só o
# formulário (a notificação não tem horário) e o agendamento (notificação sai
# na hora, mutirão é agendável). Manter as duas chaves mesmo com valor igual
# deixa o dia em que uma delas mudar ser uma linha, não uma refatoração.
_REGULARIZACAO = {
    "servico_pai": "Regularização de rede",   # igual nas duas empresas
    "sla_pai": "30 dias",
    "servico_filho": "Exploração em Campo",   # "em Campo", conferido na tela
    "sla_filho": "5 dias",
}
PERFIL_POR_TIPO = {
    TIPO_TROCA_POSTES: {
        "servico_pai": None,                  # None = usa SERVICO_PAI_POR_EMPRESA
        "sla_pai": SLA_CHAMADO,
        "servico_filho": SERVICO_FILHO,
        "sla_filho": SLA_CHAMADO,
        "rotulo_data": "Data da troca de Postes",
        # Rótulo CURTO, para o WhatsApp. Separado do de cima porque o corpo do
        # chamado tem espaço para ser formal e a mensagem não — e porque este
        # da troca de postes precisa continuar sendo exatamente "Data", que é
        # o que os supervisores leem desde sempre.
        "rotulo_data_whats": "Data",
        "tem_horario": True,
        "tem_qtd_postes": True,
    },
    TIPO_NOTIFICACAO: dict(_REGULARIZACAO,
                           rotulo_data="Data máxima para responder a notificação",
                           # Sozinha na mensagem, "Data" seria lida como data
                           # de obra — o supervisor mobilizaria equipe para um
                           # dia que é, na verdade, o limite para responder.
                           rotulo_data_whats="Prazo para responder",
                           tem_horario=False, tem_qtd_postes=False),
    TIPO_MUTIRAO: dict(_REGULARIZACAO,
                       rotulo_data="Data do mutirão",
                       rotulo_data_whats="Data do mutirão",
                       tem_horario=True, tem_qtd_postes=False),
}

def perfil_do_chamado(tipo, empresa):
    """Serviço e SLA de pai e filho, conforme o tipo de serviço e a empresa.

    Tipo ausente ou desconhecido cai em troca de postes **de propósito**: é o
    que existia antes desta versão, e é o valor dos 87 registros já gravados no
    banco de produção, que não têm a coluna preenchida. Um `KeyError` aqui
    deixaria de abrir chamado antigo.
    """
    perfil = dict(PERFIL_POR_TIPO[normalizar_tipo(tipo) or TIPO_TROCA_POSTES])
    if perfil["servico_pai"] is None:
        perfil["servico_pai"] = SERVICO_PAI_POR_EMPRESA.get(
            empresa, SERVICO_PAI_POR_EMPRESA["OnNet"])
    return perfil

def montar_corpo_do_chamado(dados):
    """Cabeçalho do corpo do chamado, conforme o tipo de serviço.

    Fora do `executar()` de propósito: é a única parte do texto que muda entre
    os três fluxos, e aqui ela se prova sem abrir navegador. Campo que o tipo
    não tem some da lista em vez de sair vazio — "Quantidade de Postes: " sem
    valor num chamado de notificação é pior que a linha não existir.
    """
    perfil = perfil_do_chamado(dados.get("tipo_servico"), dados.get("empresa"))
    div_bar = "=" * 50
    linhas = [
        f"Cidade: {dados['cidade']}",
        f"Regional: {dados['regiao']}",
        f"Localização: {dados['localizacao']}",
        f"{perfil['rotulo_data']}: {dados['data']}",
    ]
    if perfil["tem_qtd_postes"]:
        linhas.append(f"Quantidade de Postes: {dados['qtd_postes']}")
    if perfil["tem_horario"]:
        linhas.append(f"Horário: {dados['horario']}")
    corpo = "\n".join(linhas)
    return (f"{div_bar}\n{corpo}\n{div_bar}\n\n"
            f"{dados['texto']}\n\n{div_bar}")

def _texto_para_html(texto):
    """Texto puro em HTML para o CKEditor: escapa e preserva as quebras.

    Sem o `<br/>`, o editor junta tudo numa linha só e o cabeçalho do chamado
    (cidade, regional, localização, data) vira um parágrafo ilegível. O escape
    é obrigatório: o texto livre do operador entra aqui.
    """
    return escape(texto or "").replace("\n", "<br/>")

# JS que seleciona uma <option> e avisa o OTRS. O disparo tem que ser via
# jQuery: os campos "Modernize" do OTRS escondem o <select> real e as
# atualizações em cascata (Fila -> Serviço -> SLA) escutam o change do jQuery.
# --- ESCOLHA DO ARTIGO PARA A DIVISÃO ---
# O chamado pai nem sempre tem um artigo só: nas filas da Sempre o OTRS
# acrescenta notificações automáticas ("Ticket criado: ..."), e é a ÚLTIMA delas
# que fica aberta na tela. Como o link "Dividir" pertence ao artigo aberto, a
# divisão saía de uma notificação sem anexo - e o chamado filho nascia sem a
# imagem da localização, que é justamente o que a equipe de campo precisa ver.
# Nas filas da OnNet o problema não aparecia porque só existe um artigo.
_PREFIXO_NOTIFICACAO_AUTOMATICA = "ticket criado:"

_JS_LISTAR_ARTIGOS = r"""
const out = [];
document.querySelectorAll('#ArticleTableBody tr[id^="Row"]').forEach(tr => {
  // Coluna do clipe: <a class="Attachment">2</a> quando há anexo,
  // <span class="NoContent"></span> quando não há.
  const tdAnexo = tr.querySelector('td.Attachments');
  const linkAnexo = tdAnexo ? tdAnexo.querySelector('a.Attachment') : null;
  let anexos = 0;
  if (linkAnexo) {
    const n = parseInt((linkAnexo.textContent || '').trim(), 10);
    anexos = Number.isNaN(n) ? 1 : n;
  }
  // Cada linha carrega exatamente um ArticleID no HTML (conferido no OTRS real).
  // Se aparecer mais de um, deixamos nulo em vez de arriscar o artigo errado.
  const ids = [...new Set([...tr.outerHTML.matchAll(/ArticleID=(\d+)/g)].map(m => m[1]))];
  out.push({
    numero: parseInt(((tr.querySelector('td.No') || {}).innerText || '0').trim(), 10) || 0,
    assunto: ((tr.querySelector('td.Subject') || {}).innerText || '').trim(),
    anexos: anexos,
    article_id: ids.length === 1 ? ids[0] : null,
    ativo: /\bActive\b/.test(tr.className)
  });
});
return out;
"""

def escolher_artigo_para_dividir(artigos):
    """Decide de qual artigo sair a divisão. Devolve (artigo, motivo).

    Cascata, do critério mais forte para o mais fraco:
      1. artigos que têm anexo (é o e-mail original, o único que carrega a imagem);
      2. havendo empate, descarta as notificações automáticas do OTRS;
      3. persistindo, fica com o de menor número - o mais antigo.

    Nunca escolhe por posição fixa: a quantidade de artigos muda conforme a fila
    (1 na OnNet, 3 na Sempre) e pode mudar de novo.
    """
    candidatos = [a for a in (artigos or []) if a.get("article_id")]
    if not candidatos:
        return None, "nenhum artigo com ArticleID identificável"

    com_anexo = [a for a in candidatos if (a.get("anexos") or 0) >= 1]
    if com_anexo:
        escolhidos, motivo = com_anexo, "tem anexo"
    else:
        # Chamado aberto sem imagem: o formulário permite. Aqui NÃO abortamos -
        # seguimos pelos outros critérios, senão deixaríamos de criar o filho de
        # um chamado legítimo. O log registra que foi por falta de anexo.
        escolhidos, motivo = candidatos, "nenhum artigo tem anexo; usando os demais critérios"

    if len(escolhidos) > 1:
        sem_notificacao = [
            a for a in escolhidos
            if not (a.get("assunto") or "").strip().lower().startswith(_PREFIXO_NOTIFICACAO_AUTOMATICA)
        ]
        if sem_notificacao:
            escolhidos = sem_notificacao
            motivo += " + fora as notificações automáticas"

    escolhido = min(escolhidos, key=lambda a: a.get("numero") or 0)
    if len(escolhidos) > 1:
        motivo += " + o mais antigo"
    return escolhido, motivo

# --- NÚMERO DO CHAMADO ---
# O número do chamado nesta instalação do OTRS tem 16 dígitos: AAAAMMDD seguido
# de 8 do sequencial — "2026082862000046" é o filho criado em 28/08/2026.
#
# MEDIDO, não suposto: os 132 chamados do histórico de produção têm 16 dígitos,
# sem exceção (conferido em 28/08/2026). A primeira versão desta constante dizia
# 13, número que entrou aqui por afirmação minha e não por evidência — e o
# resultado foi um WARNING de "tamanho fora do esperado" em TODO chamado criado,
# com o número certo ao lado. A extração acertava; só o alarme mentia. Alarme
# que toca sempre deixa de ser lido, que é como um aviso de verdade se perde.
#
# O texto do aviso de criação nem sempre é só o número: vem como
# 'Chamado "2026082862000046" criado!' e, em outras versões/idiomas, com a data
# junto — daí a extração preferir a sequência com ESTE tamanho em vez de pegar
# a primeira que aparecer.
TAMANHO_NUMERO_CHAMADO = 16
# Uma sequência LONGA e sozinha. O piso de 8 dígitos (e não 13 exatos) é o que
# separa o número de qualquer outro algarismo solto do aviso - data, hora,
# contador - sem amarrar o robô a um TicketNumberGenerator específico do OTRS.
_RE_SEQUENCIA_LONGA = re.compile(r"\d{8,}")

def extrair_numero_chamado(texto):
    """O número do chamado dentro do texto do aviso do OTRS, ou None.

    UMA sequência de dígitos, nunca a COLAGEM de várias. O código anterior fazia
    `"".join(re.findall(r"\\d+", texto))`: em "Chamado 2026081700123 criado em
    17/08" isso devolvia "20260817001231708" - um número que NÃO EXISTE, que
    passava em todas as checagens seguintes (só string vazia era recusada) e que
    ia para o histórico e para o WhatsApp. O supervisor recebia um link que não
    abre nada, a consulta de status nunca achava o chamado (ficava "Aberto" para
    sempre) e o chamado de verdade ficava órfão no OTRS.

    Preferimos a sequência de 16 dígitos quando ela existe. Havendo só uma de
    outro tamanho, ela é devolvida COM aviso: inventar um número é pior, e
    devolver None num chamado que já foi criado também.
    """
    candidatos = _RE_SEQUENCIA_LONGA.findall(texto or "")
    if not candidatos:
        return None
    for candidato in candidatos:
        if len(candidato) == TAMANHO_NUMERO_CHAMADO:
            return candidato
    logger.warning(
        f"⚠️ Número de chamado com tamanho fora do esperado ({TAMANHO_NUMERO_CHAMADO} "
        f"dígitos): usando {candidatos[0]!r} ({len(candidatos[0])} dígitos), lido de "
        f"{(texto or '')[:120]!r}."
    )
    return candidatos[0]

_JS_SELECIONAR_OPTION = """
const sel = document.querySelector(arguments[0]);
if (!sel) return {ok: false, erro: 'campo nao encontrado'};
const alvo = (arguments[1] || '').trim().toLowerCase();
// Alguns campos (o Serviço do chamado filho) fazem o OTRS abrir um confirm()
// nativo — "vai sobrescrever o texto, continuar?" — dentro do próprio evento
// de mudança. Esperar o alerta depois vira corrida: ele aparece no meio da
// chamada e derruba o Selenium. Respondendo aqui, de forma determinística,
// o diálogo nem chega a existir. `false` = "Cancelar", que é exatamente o que
// o robô respondia antes (mantém o texto que já montamos).
if (arguments[2]) { window.confirm = function () { return false; }; }
const opcoes = Array.from(sel.options);
// 1) casa pelo caminho depois de "||" (formato das filas), 2) pelo texto exato,
// 3) por texto contido - nessa ordem, do mais específico para o mais genérico.
let regra = 'caminho';
let op = opcoes.find(o => (o.value || '').split('||').pop().trim().toLowerCase() === alvo);
if (!op) {
    regra = 'texto exato';
    op = opcoes.find(o => (o.text || '').trim().toLowerCase() === alvo);
}
// A regra do texto contido é a única que pode casar com MAIS DE UMA opção. Aí
// ficar com a primeira é escolher por POSIÇÃO no dropdown - o critério que este
// módulo inteiro existe para não usar. Devolvemos a lista das candidatas para
// quem chamou registrar o aviso; a escolha segue determinística (a primeira).
let ambiguas = [];
if (!op) {
    regra = 'texto contido';
    const parciais = opcoes.filter(o => (o.text || '').trim().toLowerCase().includes(alvo));
    if (parciais.length > 1) { ambiguas = parciais.map(o => (o.text || '').trim()).slice(0, 10); }
    op = parciais[0];
}
if (!op) {
    return {ok: false, erro: 'item nao encontrado',
            disponiveis: opcoes.map(o => (o.text || '').trim()).filter(Boolean).slice(0, 40)};
}
sel.value = op.value;
if (window.jQuery) { window.jQuery(sel).trigger('change'); }
else { sel.dispatchEvent(new Event('change', {bubbles: true})); }
return {ok: true, texto: (op.text || '').trim(), valor: op.value,
        regra: regra, ambiguas: ambiguas};
"""

# --- FECHAMENTO DO PAI (v1.63.0) ---
# Lê os artigos da tela do chamado aberta com `ZoomExpand=1`. Estrutura medida
# no OTRS real em 06/11/2026: cada artigo é um `<a name="Article<id>">` seguido
# do widget, com número/remetente/data no `h2` e o corpo num iframe próprio
# (`Iframe<id>`) — o texto do corpo é lido entrando no iframe, no Python.
_JS_LER_ARTIGOS_DO_ZOOM = r"""
const out = [];
document.querySelectorAll('#ArticleItems a[name^="Article"]').forEach(a => {
  const w = a.nextElementSibling;
  if (!w) return;
  const h2 = w.querySelector('.Header h2');
  const titulo = h2 ? (h2.innerText || '').trim() : '';
  const remetente = h2 ? h2.querySelector('span:not(.Hidden):not([title])') : null;
  const criado = h2 ? h2.querySelector('span[title]') : null;
  let assunto = '';
  w.querySelectorAll('.ArticleMailHeader .field-wrapper').forEach(f => {
    const l = f.querySelector('label');
    if (l && /assunto|subject/i.test(l.innerText || '')) {
      assunto = ((f.querySelector('.Field') || {}).innerText || '').trim();
    }
  });
  const ifr = w.querySelector('iframe[id^="Iframe"]');
  const corpo = ifr ? null : (w.querySelector('.ArticleBody') || w.querySelector('.article-inner-content'));
  out.push({
    numero: (titulo.match(/^#(\d+)/) || [])[1] || '',
    remetente: remetente ? (remetente.innerText || '').trim() : '',
    criado: criado ? (criado.innerText || '').trim() : '',
    assunto: assunto,
    iframe: ifr ? ifr.id : null,
    texto: corpo ? (corpo.innerText || '').trim() : ''
  });
});
return out;
"""

_JS_LER_FORMULARIO_DE_FECHAR = r"""
const txt = s => { const e = document.querySelector(s);
  return e && e.options ? ((e.options[e.selectedIndex] || {}).text || '').trim() : null; };
let texto = null;
if (window.CKEDITOR && CKEDITOR.instances && CKEDITOR.instances.RichText) {
  texto = CKEDITOR.instances.RichText.getData();
} else {
  const t = document.querySelector('#RichText'); texto = t ? t.value : null;
}
const assunto = document.querySelector('#Subject');
return {estado: txt('#NewStateID'), causa: txt('#DynamicField_CausaRaiz'),
        assunto: assunto ? assunto.value : null, texto: texto};
"""


def _texto_do_html(html_texto):
    """HTML do editor → texto plano, para comparar com o que se quis escrever."""
    from html import unescape
    sem_tags = re.sub(r"<br\s*/?>|</p>|</div>", "\n", html_texto or "", flags=re.I)
    return unescape(re.sub(r"<[^>]+>", "", sem_tags))


def divergencias_do_formulario(lido, esperado):
    """O que no formulário de Fechar NÃO está como deveria. Lista vazia = pode enviar.

    É a última barreira antes de uma escrita no OTRS que não se desfaz. A Causa
    raiz é o motivo de ela existir: o formulário abre com "(PEM SE) Cancelado"
    e um `change` que não pegou fecharia o pai com a causa errada, calado.
    Função pura para o teste não precisar de navegador.
    """
    lido = lido or {}
    problemas = []
    for campo, rotulo in (("estado", "Próximo estado"), ("causa", "Causa raiz"),
                          ("assunto", "Assunto")):
        if (lido.get(campo) or "").strip() != (esperado.get(campo) or "").strip():
            problemas.append(f"{rotulo}: está {lido.get(campo)!r}, deveria ser "
                             f"{esperado.get(campo)!r}")
    escrito = re.sub(r"\s+", " ", _texto_do_html(lido.get("texto")))
    for linha in (esperado.get("texto") or "").splitlines():
        alvo = re.sub(r"\s+", " ", linha).strip()
        if alvo and alvo not in escrito:
            problemas.append(f"Texto: falta a linha {alvo[:80]!r}")
            break
    return problemas


class OTRSRobot:
    def __init__(self, config_manager, status_callback=None):
        self.config = config_manager
        self.status_callback = status_callback
        self.driver = None
        # URL base do index.pl, capturada no login e usada depois para o logout.
        self.base_index = None

    def _fazer_logout(self):
        """Encerra a sessão no OTRS. Best-effort - nunca atrapalha o encerramento.

        Fechar só o navegador NÃO derruba a sessão: ela fica pendurada no
        servidor até expirar por inatividade. Como o OTRS limita sessões
        simultâneas por usuário, acumular sessões acaba fazendo os próximos
        logins serem recusados com "Limite de sessão por usuário atingido".
        """
        if not self.driver or not self.base_index:
            return
        try:
            # Precisa CLICAR no link da página, não montar a URL na mão: o Znuny
            # exige um ChallengeToken na querystring e recusa o logout sem ele
            # ("Ocorreu um erro"), deixando a sessão pendurada assim mesmo.
            # Procurado pelo href (e não pelo texto "Sair") para não depender
            # do idioma configurado no OTRS.
            links = self.driver.find_elements(By.CSS_SELECTOR, 'a[href*="Action=Logout"]')
            if not links:
                # Telas de AÇÃO do OTRS (a de Fechar, por exemplo) são montadas
                # como popup e NÃO têm o cabeçalho com o link de sair — medido em
                # 06/11/2026 na AgentTicketClose. Sem esta volta ao painel, cada
                # execução que terminasse numa delas deixava uma sessão pendurada,
                # e o Znuny limita sessões por usuário (convenção 13).
                # Falhar AQUI não é erro: sessão já expirada cai na tela de
                # login, que também não tem o link — e aí o aviso abaixo é o
                # desfecho certo, sem esperar por um link que não vem.
                try:
                    self.driver.get(f"{self.base_index}?Action=AgentDashboard")
                    WebDriverWait(self.driver, 8).until(
                        lambda d: d.find_elements(By.CSS_SELECTOR, 'a[href*="Action=Logout"]'))
                except Exception:
                    pass
                links = self.driver.find_elements(By.CSS_SELECTOR, 'a[href*="Action=Logout"]')
            if not links:
                logger.warning("⚠️ Link de logout não encontrado; a sessão vai expirar sozinha.")
                return
            self.driver.execute_script("arguments[0].click();", links[0])
            WebDriverWait(self.driver, 10).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, "#User"))
            )
            logger.info("Sessão do OTRS encerrada (logout explícito).")
        except Exception as e:
            logger.warning(f"⚠️ Não foi possível encerrar a sessão do OTRS: {e}")

    def log_status(self, msg):
        if self.status_callback:
            self.status_callback(msg)
        logger.info(msg)

    def esperar_ajax(self, timeout=15):
        try:
            wait_ajax = WebDriverWait(self.driver, timeout)
            wait_ajax.until(lambda d: d.execute_script("return typeof jQuery === 'undefined' || jQuery.active === 0"))
            time.sleep(0.5)
        except Exception as e:
            logger.warning(f"⚠️ Tempo limite do AJAX atingido ({type(e).__name__}).")

    @retry()
    def selecionar_item(self, nome_campo, seletor_select, texto_alvo, wait_obj=None,
                        timeout_opcoes=20, suprimir_confirm=False,
                        ambiguidade_tolerada=False):
        """Seleciona um item de um campo do OTRS pelo NOME (não por posição).

        `seletor_select` é o <select> real por trás do campo (ex. "#Dest"), não
        o input "_Search" que aparece na tela. Campos que dependem de AJAX
        (Serviço só carrega depois da Fila, SLA depois do Serviço) começam
        vazios, então esperamos as opções aparecerem antes de tentar casar.

        `ambiguidade_tolerada` decide o que fazer quando o alvo casa por "texto
        contido" em MAIS DE UMA opção - o único caso em que a escolha deixa de
        ser pelo nome e passa a ser pela POSIÇÃO no dropdown:

        * `False` (padrão): PARA e levanta `ItemAmbiguo`. É o certo enquanto
          nada foi criado no OTRS, porque parar aí não custa nada e o chamado
          com o campo errado custa semanas - contrato errado é faturamento
          errado, descoberto muito depois. Mesma escolha que o módulo já faz
          com regional sem fila mapeada.
        * `True`: segue com a primeira do dropdown, mas GRITA - `log_status`,
          que aparece na tela de quem acompanha, e não só no log do container.
          Reservado aos campos do chamado FILHO, preenchidos quando o pai JÁ
          EXISTE: ali abortar deixaria um chamado de verdade aberto e órfão,
          sem filho e sem ninguém para fechá-lo além de um humano - o desfecho
          que a checagem antecipada da fila do filho (c84a1bc) existe para
          evitar. Um campo talvez errado é menos ruim que um pai órfão certo.
        """
        self.log_status(f"📌 Preenchendo {nome_campo}...")
        try:
            # Sem isto, chamar sem `wait_obj` levantava AttributeError - que NÃO
            # está entre as exceções que o `retry` repete e nem se parece com a
            # causa real no log.
            if wait_obj is None:
                wait_obj = WebDriverWait(self.driver, timeout_opcoes)
            wait_obj.until(EC.presence_of_element_located((By.CSS_SELECTOR, seletor_select)))

            # Espera o campo ter opções de verdade (mais que o "-" vazio).
            opcoes_carregaram = True
            try:
                WebDriverWait(self.driver, timeout_opcoes).until(
                    lambda d: d.execute_script(
                        "const s=document.querySelector(arguments[0]);"
                        "return s ? Array.from(s.options).filter(o=>(o.value||'').trim()).length : 0;",
                        seletor_select) > 0
                )
            except TimeoutException:
                opcoes_carregaram = False
                logger.warning(f"⚠️ {nome_campo}: nenhuma opção carregou em {timeout_opcoes}s; tentando mesmo assim.")

            resultado = self.driver.execute_script(
                _JS_SELECIONAR_OPTION, seletor_select, texto_alvo, suprimir_confirm)
            if not resultado or not resultado.get("ok"):
                disponiveis = (resultado or {}).get("disponiveis") or []
                if not opcoes_carregaram and not disponiveis:
                    # A LISTA NÃO CARREGOU — o que é diferente de "o item não
                    # existe". `ItemNaoEncontrado` fica fora do `retry` de
                    # propósito (o dropdown não ganha a opção na próxima
                    # tentativa), então levantá-la aqui transformava uma
                    # lentidão de AJAX em falha definitiva, e com a mensagem
                    # "Opções disponíveis: []", que manda procurar o problema
                    # no catálogo do OTRS. `TimeoutException` é transitória e
                    # o `retry` a repete.
                    raise TimeoutException(
                        f"{nome_campo}: as opções de {seletor_select} não "
                        f"carregaram em {timeout_opcoes}s")
                raise ItemNaoEncontrado(
                    f"{nome_campo}: não achei '{texto_alvo}' em {seletor_select}. "
                    f"Opções disponíveis: {disponiveis}"
                )

            ambiguas = resultado.get("ambiguas") or []
            if ambiguas:
                # Casou por "texto contido" em mais de uma opção: a escolha seria
                # a primeira do dropdown, ou seja, POSIÇÃO - o critério que este
                # módulo inteiro existe para não usar. Antes isto era só um
                # `logger.warning`, e ninguém lê esse log: o chamado nascia com o
                # campo errado calado. Agora o silêncio virou barulho.
                aviso = (
                    f"{nome_campo}: '{texto_alvo}' casou por texto contido em "
                    f"{len(ambiguas)} opções {ambiguas}, então a escolha seria pela "
                    f"POSIÇÃO no dropdown (a primeira é '{resultado.get('texto')}')."
                )
                if not ambiguidade_tolerada:
                    raise ItemAmbiguo(
                        f"{aviso} Nada foi criado no OTRS. Ajuste o valor buscado para "
                        f"o nome EXATO da opção certa antes de executar de novo."
                    )
                # Tolerada só porque o chamado pai já existe (ver o docstring).
                # No log E na tela: quem acompanha pelo painel não vê o log.
                logger.warning(f"⚠️ {aviso} Segui com ela porque o chamado pai já existe.")
                self.log_status(
                    f"⚠️ {nome_campo} AMBÍGUO: usei '{resultado.get('texto')}' entre "
                    f"{len(ambiguas)} opções parecidas {ambiguas}. Confira o chamado no OTRS."
                )
            self.log_status(f"✅ OK ({nome_campo}: {resultado.get('texto')})")
            return resultado.get("texto")
        except Exception as e:
            logger.error(f"❌ ERRO em {nome_campo}: {e}")
            raise

    @retry()
    def selecionar_cliente(self, texto_busca, nome_esperado, wait_obj):
        """Escolhe o cliente no autocomplete pelo NOME, não pela posição na lista.

        O campo de cliente não é um <select> - é um autocomplete do jQuery UI,
        então aqui digitamos e clicamos no item certo da lista suspensa.
        """
        self.log_status("📌 Preenchendo CLIENTE...")
        try:
            campo = wait_obj.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "#ToCustomer")))
            campo.click()
            time.sleep(0.3)
            campo.send_keys(Keys.CONTROL + "a")
            campo.send_keys(Keys.BACKSPACE)
            campo.send_keys(texto_busca)

            # Espera a lista do autocomplete aparecer com algum item.
            WebDriverWait(self.driver, 20).until(
                lambda d: d.execute_script(
                    "return document.querySelectorAll('ul.ui-autocomplete li').length;") > 0
            )
            time.sleep(0.8)  # deixa a lista terminar de montar

            clicado = self.driver.execute_script("""
                const alvo = (arguments[0] || '').trim().toLowerCase();
                const itens = Array.from(document.querySelectorAll('ul.ui-autocomplete li'));
                const achado = itens.find(li => (li.textContent || '').toLowerCase().includes(alvo));
                if (!achado) {
                    return {ok: false, disponiveis: itens.map(li => (li.textContent||'').trim().slice(0,60)).slice(0, 25)};
                }
                achado.click();
                return {ok: true, texto: (achado.textContent || '').trim().slice(0, 80)};
            """, nome_esperado)

            if not clicado or not clicado.get("ok"):
                raise ItemNaoEncontrado(
                    f"CLIENTE: não achei '{nome_esperado}' no autocomplete. "
                    f"Opções: {(clicado or {}).get('disponiveis')}"
                )
            self.log_status(f"✅ OK (CLIENTE: {clicado.get('texto')})")
            return clicado.get("texto")
        except Exception as e:
            logger.error(f"❌ ERRO em CLIENTE: {e}")
            raise

    def _criar_driver(self, headless):
        """Cria o Chrome com as opções usadas tanto na automação quanto na consulta de status."""
        options = webdriver.ChromeOptions()
        # "normal" já é o padrão do Selenium; declarar explicitamente é inofensivo e
        # evita um bug de ambiente: em Python 3.14/3.15 o str-enum do Selenium é
        # serializado como "PageLoadStrategy.normal" e o chromedriver rejeita a
        # sessão. Em produção (Python 3.11) não muda nada.
        options.set_capability("pageLoadStrategy", "normal")
        # Em servidores/Docker/ZimaOS sem monitor, headless precisa ficar ligado -
        # sem isso o Chrome não consegue abrir e o robô quebra. Só desligue via
        # MODO_HEADLESS=False se estiver rodando localmente com ambiente gráfico.
        if headless:
            options.add_argument("--headless=new")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-gpu")
        options.add_argument("--window-size=1920,1080")
        # Só apontamos o binário quando o navegador do sistema NÃO é o Chrome:
        # nesse caso o Selenium procuraria "google-chrome", não acharia, e falharia.
        # Onde há Chrome (produção atual e Windows local) deixamos o Selenium
        # resolver sozinho, como sempre fez.
        navegador = _primeiro_executavel(NAVEGADORES_DO_SISTEMA)
        if navegador and "chromium" in navegador:
            logger.info(f"Google Chrome ausente; usando Chromium do sistema: {navegador}")
            options.binary_location = navegador
        driver = webdriver.Chrome(service=Service(obter_caminho_chromedriver()), options=options)
        try:
            # Sem isto, `driver.get()` não tem teto: rede que trava (NAT engolindo
            # pacote, OTRS sem responder) prende a chamada por tempo indefinido, sem
            # levantar exceção — e nenhum `WebDriverWait` ao redor chega a rodar,
            # porque o comando síncrono nunca retorna. Isso é diferente do heartbeat
            # do executor (`core/executor.py`), que só CONSTATA o travamento depois
            # de minutos parado; aqui o Selenium é quem aborta, a tempo do `finally`
            # de `executar()` fazer logout e liberar a trava, em vez de deixar uma
            # sessão pendurada no OTRS (que tem limite de sessões por usuário).
            # `_config_int`, como todo o resto do módulo: um `30s` digitado à
            # mão no `.env` virava `ValueError` aqui e impedia o chamado de
            # ser aberto. Agora usa o padrão e avisa no log.
            driver.set_page_load_timeout(_config_int(self, "TIMEOUT_PAGE_LOAD", 60))
            driver.set_script_timeout(_config_int(self, "TIMEOUT_SCRIPT", 30))
        except Exception:
            # O processo do Chrome/chromedriver já foi criado neste ponto. Se a
            # configuração dos timeouts falhar (ex.: TIMEOUT_PAGE_LOAD inválido
            # no .env), `_criar_driver` levanta ANTES de devolver `driver` para
            # quem chamou — e como a atribuição a `self.driver` só acontece
            # depois do `return`, ela nunca chega a ocorrer. Sem este `quit()`
            # aqui, esse processo fica órfão: ninguém mais tem a referência para
            # encerrá-lo, e ele vira zumbi até o container reiniciar.
            try:
                driver.quit()
            except Exception:
                pass
            raise
        return driver

    def _fazer_login(self, wait_login, url_sistema, usuario, senha):
        """Login no OTRS. Retorna a URL base do index.pl (varia por instalação)."""
        # `enviou` separa "nem chegou ao formulário" de "mandou a senha e não
        # entrou": só o segundo caso pode ser credencial recusada.
        enviou = False
        try:
            self.driver.get(url_sistema)
            wait_login.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#User"))).send_keys(usuario)
            self.driver.find_element(By.CSS_SELECTOR, "#Password").send_keys(senha)
            self.driver.find_element(By.CSS_SELECTOR, "#LoginButton").click()
            enviou = True
            wait_login.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#nav-Tickets")))
        except FalhaDeLogin:
            raise
        except TimeoutException as e:
            raise self._classificar_falha_de_login(enviou) from e
        self.base_index = self.driver.current_url.split("?")[0]
        return self.base_index

    def _classificar_falha_de_login(self, enviou):
        """Olha a tela onde o login parou e devolve a `FalhaDeLogin` certa.

        Nunca levanta: se a tela não puder ser lida, o tipo cai no que o código
        sempre assumiu (credencial, quando a senha foi enviada), que é também o
        mais conservador — protege a conta do OTRS de ser martelada.
        """
        try:
            url = (self.driver.current_url or "")
            titulo = (self.driver.title or "").strip()
            texto = self.driver.execute_script(
                "return document.body ? document.body.innerText : ''") or ""
            tem_formulario = bool(self.driver.find_elements(By.CSS_SELECTOR, "#User"))
        except Exception:
            url, titulo, texto, tem_formulario = "", "", "", False
        base = f"{url} {texto}".lower()

        # 1. A página nem carregou: o Chromium mostra a PRÓPRIA tela de erro
        #    (`chrome-error://`), e o código do erro está no texto dela.
        codigo = re.search(r"ERR_[A-Z0-9_]+", f"{url} {texto}")
        if url.startswith("chrome-error://") or codigo:
            if codigo and codigo.group(0).startswith("ERR_CERT"):
                return FalhaDeLogin(
                    "certificado",
                    f"Certificado TLS do OTRS inválido ({codigo.group(0)}), provavelmente vencido. "
                    "A senha não é o problema: a conexão nem chegou à tela de login.")
            return FalhaDeLogin(
                "indisponivel",
                f"O OTRS não abriu ({codigo.group(0) if codigo else 'sem resposta'}). "
                "Confira se o site está no ar. A senha não foi enviada.")

        # 2. O Znuny limita sessões por usuário (convenção 13).
        if "session limit" in base or ("limite" in base and "sess" in base):
            return FalhaDeLogin(
                "sessao",
                "O OTRS recusou o login: limite de sessões do usuário. "
                "Há sessão pendurada; encerre-a no OTRS ou aguarde expirar.")

        # 3. Não chegou a enviar a senha: o formulário nem apareceu a tempo.
        if not enviou:
            return FalhaDeLogin(
                "indisponivel",
                "A tela de login do OTRS não apareceu a tempo. "
                "Confira se o site está no ar. A senha não foi enviada.")

        # 4. Enviou e voltou ao formulário (ou o portal sinalizou a recusa).
        if tem_formulario or "loginfailed" in base or "autenticação falhou" in base \
                or "autenticacao falhou" in base:
            return FalhaDeLogin(
                "credencial",
                "Login recusado pelo OTRS: confira USUARIO e SENHA nas Configurações.")

        # 5. Enviou e caiu numa tela que não é nenhuma das duas — o caso típico
        #    é o Znuny exigindo trocar a senha expirada.
        return FalhaDeLogin(
            "inesperada",
            f"Depois do login o OTRS abriu uma tela inesperada ({titulo or 'sem título'}). "
            "Pode ser senha expirada ou troca obrigatória: entre à mão e confira.")

    def _registrar_diagnostico_da_falha(self, motivo):
        """Grava título, URL e um print da tela onde a falha aconteceu.

        O log dizia só "falhou"; o que decide o conserto (certificado, tela de
        troca de senha, página de manutenção) estava na tela, e a tela sumia
        junto com o navegador. Nunca levanta — é diagnóstico, e não pode piorar
        a falha que está diagnosticando. A URL sai SEM a query: ela pode
        carregar parâmetros do OTRS.
        """
        try:
            url = (self.driver.current_url or "").split("?")[0]
            titulo = (self.driver.title or "").strip()
            logger.warning("[diagnóstico] %s | url=%s | título=%r", motivo, url, titulo)
            os.makedirs(FALHAS_DIR, exist_ok=True)
            arquivo = os.path.join(
                FALHAS_DIR, f"falha-{agora_br().strftime('%Y%m%d-%H%M%S')}.png")
            self.driver.save_screenshot(arquivo)
            antigos = sorted(f for f in os.listdir(FALHAS_DIR) if f.endswith(".png"))
            for nome in antigos[:-FALHAS_MANTER]:
                try:
                    os.remove(os.path.join(FALHAS_DIR, nome))
                except OSError:
                    pass
            return arquivo
        except Exception as e:
            logger.warning("não consegui registrar o diagnóstico da falha (%s)", type(e).__name__)
            return None

    def _ticket_id_do_link(self, elemento):
        """Extrai o TicketID do href de um link do OTRS. Nunca levanta.

        Aqui o `TicketID=(\\d+)` no texto é seguro, ao contrário da varredura da
        página inteira: o href é de UM link, o do chamado recém-criado.
        """
        try:
            href = elemento.get_attribute("href") or ""
            m = re.search(r"TicketID=(\d+)", href)
            return m.group(1) if m else None
        except Exception:
            return None

    def _numero_do_texto_do_aviso(self):
        """Segunda fonte do número: o parágrafo INTEIRO do aviso de criação.

        O texto do link pode vir sem o número (versão/idioma diferente do OTRS,
        link rotulado "aqui"). O parágrafo ao redor costuma trazê-lo. Devolve o
        par (número, texto lido) - o texto porque é ele que entra no log quando
        nem esta fonte serve, e sem ele ninguém descobre o que a tela mostrava.

        Nunca levanta: chega a ser chamada com o chamado JÁ criado no OTRS.
        """
        try:
            texto = self.driver.find_element(
                By.CSS_SELECTOR, ".MessageBox.Notice p").text or ""
        except Exception:
            texto = ""
        return extrair_numero_chamado(texto), texto

    def _anotar_ticket_id(self, numero, ticket_id, rotulo):
        """Guarda o par número→ID para quem chamou persistir. Best-effort puro.

        Nunca pode interromper a criação do chamado: o ID é conveniência de
        link, e a rede de segurança é a varredura de status, que preenche
        depois o que faltar aqui.
        """
        if numero and ticket_id:
            self.ticket_ids_lidos[str(numero)] = str(ticket_id)
            logger.info(f"TicketID do {rotulo} {numero}: {ticket_id}")
        else:
            logger.info(f"TicketID do {rotulo} não veio na criação; a varredura de status pega.")

    def _ler_ticket_id_da_pagina(self):
        """Lê o TicketID interno na tela de detalhes já aberta. Nunca levanta.

        Existe porque o `AgentTicketZoom` aberto por `TicketNumber` **não**
        reescreve a URL com o `TicketID` (verificado contra o OTRS real), e sem
        ele os módulos do OTRS que dependem do parâmetro — o assistente de IA
        entre eles — abrem em modo genérico e não servem para nada.

        Duas fontes, nesta ordem, e **nenhuma** delas é varredura do HTML: uma
        mesma tela cita o ID de chamados VINCULADOS além do próprio (medido: 2
        IDs distintos numa página real), então casar `TicketID=(\\d+)` no fonte
        acertaria quase sempre e erraria calado de vez em quando.
        """
        try:
            campo = self.driver.find_element(By.CSS_SELECTOR, 'input[name="TicketID"]')
            valor = (campo.get_attribute("value") or "").strip()
            if valor.isdigit():
                return valor
        except Exception:
            pass
        try:
            valor = self.driver.execute_script(
                "return (window.Core && Core.Config && Core.Config.Get)"
                " ? String(Core.Config.Get('TicketID') || '') : '';"
            )
            valor = (valor or "").strip()
            if valor.isdigit():
                return valor
        except Exception:
            pass
        logger.warning("⚠️ TicketID não encontrado na tela do chamado.")
        return None


    # Cabeçalho da coluna de estado no CSV do `AgentTicketSearch`. Vem no IDIOMA
    # do agente, e é a dependência que esta rota troca pela classe CSS
    # `StateID-` da tela. Nenhuma das duas é contrato: as duas são a interface
    # web. A diferença é que um nome de coluna muda quando alguém troca o
    # idioma do usuário do robô, o que é raro e visível, enquanto a classe de
    # um selo muda num upgrade de tema, que é frequente e silencioso.
    COLUNA_ESTADO = "estado"

    def _conferir_duplicata(self, base_index, assunto):
        """Levanta `ChamadoJaExiste` se o OTRS já tem chamado com este assunto.

        Mora fora do `executar()` de propósito. Lá dentro ele era inalcançável
        por teste — e a mutação provou: quebrar esta decisão passava verde,
        porque todo teste do fluxo usa dublê do robô inteiro. Decisão que não
        se consegue exercitar sozinha é decisão sem rede.

        Três desfechos, e os três são escolha:

        - **achou** → levanta, e quem trata é o executor. Não atribui o
          encontrado sozinho: um homônimo legítimo faria o sistema deixar de
          abrir um chamado necessário, em silêncio, que é pior que duplicar.
        - **não achou** → segue. É o caso comum.
        - **não conseguiu perguntar** → segue, registrando alto. Tratar erro
          de rede como "não existe" seria transformá-lo em autorização para
          duplicar; tratar como "existe" pararia toda retentativa por causa de
          uma consulta auxiliar. Seguir é o único dos três que não troca um
          risco raro por um dano garantido.
        """
        assunto = (assunto or "").strip()
        if not assunto:
            return
        try:
            # `with`: a `requests.Session` segura um pool de conexões, e sem
            # fechar ele só some quando o coletor decidir.
            with self._sessao_http_do_navegador() as http:
                achados = self.procurar_por_assunto(http, base_index, assunto)
        except Exception as e:
            logger.warning("não consegui conferir duplicata (%s); seguindo",
                           type(e).__name__)
            return
        if achados:
            self.log_status("🛑 Já existe chamado com este assunto: %s"
                            % ", ".join(achados))
            raise ChamadoJaExiste(achados)

    def procurar_por_assunto(self, http, base_index, assunto):
        """Números de chamado cujo TÍTULO CONTÉM `assunto`. Somente leitura.

        Existe para fechar uma janela estreita e cara: se o Selenium estoura
        ENTRE submeter o chamado pai e ler o número dele, o chamado existe no
        OTRS e o banco não sabe. O agendamento vira `AG_ERRO` com
        `chamado_pai` vazio — e `reabrir_agendamento()` libera, porque o guarda
        dele é justamente "não tem chamado_pai". Reabrir ali abre o SEGUNDO.

        Medido em 15/10/2026: a busca custa 1,2s e título inexistente devolve
        zero linhas em 0,8s — o negativo funciona, que é o que importa num
        guarda. `Fulltext` também acha, mas leva 17s e varre chamado de
        terceiros.

        `Title` É SUBSTRING, NÃO IGUALDADE — medido em 16/10/2026, e o
        docstring anterior afirmava o contrário. Sem curinga, o PREFIXO de um
        título devolveu 10 chamados; um pedaço do meio, 2; e a caixa não
        importa. Então um título que CONTENHA o nosso também volta aqui.

        PARA O GUARDA, ISSO É A DIREÇÃO SEGURA, e por isso esta função não
        filtra. Um homônimo vira falso positivo: `AG_ERRO` com os números, e
        alguém confere. Filtrar seria a direção perigosa — e a única coluna
        disponível para isso é a armadilha: o CSV não traz o título, traz o
        `"Assunto"`, que é o assunto de um ARTIGO. Medido em três chamados
        reais: no PAI ela vem como `[Ticket#2026101662000733] Troca de...`, e
        em chamado trabalhado vira o assunto da última nota ("Nota do chamado
        pai: Finalização"). Exigir igualdade nela rejeitaria o pai verdadeiro
        no cenário mais comum de crash — pai criado, filho não — e o guarda
        abriria o segundo pai. Quem precisa de casamento estrito é
        `_recuperar_filho`, e lá a coluna serve (ver por quê).

        O assunto ainda discrimina bem na prática porque costuma carregar o
        número da NS (`NS 1256896451 - Troca de Postes 16/10/2026 - ...`).

        Devolve `[]` quando não acha E TAMBÉM quando não consegue perguntar —
        e quem chama precisa saber a diferença, por isso levanta em vez de
        devolver vazio no segundo caso.
        """
        return [linha["número do chamado"]
                for linha in self._buscar_por_titulo(http, base_index, assunto)]

    def _buscar_por_titulo(self, http, base_index, titulo):
        """As linhas do CSV da busca por `Title`, como dicts por coluna.

        Levanta quando não consegue PERGUNTAR (resposta que não é CSV, coluna
        do número ausente), e devolve `[]` só quando perguntou e não achou —
        quem chama precisa da diferença.
        """
        resp = http.get(base_index, params={
            "Action": "AgentTicketSearch",
            "Subaction": "Search",
            "Title": titulo,
            "ResultForm": "CSV",
        }, timeout=(5, 25))
        if "csv" not in resp.headers.get("Content-Type", "").lower():
            raise RuntimeError("a busca por assunto nao devolveu CSV")
        linhas = list(csv.reader(io.StringIO(resp.text), delimiter=";"))
        if len(linhas) < 2:
            return []
        cabecalho = [(c or "").strip().lower() for c in linhas[0]]
        if "número do chamado" not in cabecalho:
            raise RuntimeError("a busca por assunto veio sem a coluna do numero")
        saida = []
        for linha in linhas[1:]:
            registro = {nome: (linha[i].strip() if i < len(linha) else "")
                        for i, nome in enumerate(cabecalho)}
            if registro.get("número do chamado"):
                saida.append(registro)
        return saida

    def _recuperar_filho(self, base_index, titulo, num_pai):
        """O número do filho quando o aviso de criação NUNCA apareceu, ou None.

        Aqui, ao contrário do guarda, falso positivo grava NÚMERO ERRADO no
        histórico e no WhatsApp do supervisor — então o filtro é estrito, e
        três travas precisam passar juntas:

        - `"Assunto"` IGUAL ao título. Essa coluna é o assunto de um artigo e
          não serve para o pai (vem com `[Ticket#...]`), mas no FILHO recém-
          dividido o único artigo é o da divisão, com o título idêntico —
          medido em três pares reais de 16/10/2026, os três `True`. É ela que
          desfaz a busca por substring.
        - Número MAIOR que o do pai: o filho nasce depois, e o OTRS numera em
          sequência (pai ...733, filho ...742).
        - EXATAMENTE um candidato. Dois é ambiguidade, e ambiguidade não se
          resolve sozinho: devolve None e o agendamento vira `AG_ERRO`.
        """
        try:
            with self._sessao_http_do_navegador() as http:
                linhas = self._buscar_por_titulo(http, base_index, titulo)
        except Exception as e:
            logger.warning("não consegui procurar o filho pela busca (%s)",
                           type(e).__name__)
            return None
        alvo = titulo.strip().casefold()
        candidatos = [
            l["número do chamado"] for l in linhas
            if l["número do chamado"] != num_pai
            and (l.get("assunto") or "").strip().casefold() == alvo
            and l["número do chamado"].isdigit() and str(num_pai).isdigit()
            and int(l["número do chamado"]) > int(num_pai)
        ]
        return candidatos[0] if len(candidatos) == 1 else None

    def _buscar_estado_por_csv(self, http, base_index, numero):
        """Lê o estado pela BUSCA do OTRS, em vez de abrir o chamado.

        Medido em 14/10/2026 nos 18 chamados abertos de produção: 0,28s por
        chamado, contra ~4s do `AgentTicketZoom`. O ganho não é do navegador —
        a mesma medição mostrou que trocar o `pageLoadStrategy` não muda nada,
        porque quem demora é o OTRS montando a tela do chamado. A busca não
        monta tela nenhuma.

        Devolve o texto do estado, ou None se qualquer coisa não bater — e
        None faz quem chama cair no `AgentTicketZoom`. É de propósito que o
        fracasso aqui seja silencioso e barato: esta rota é otimização, e
        otimização que derruba a consulta não vale o que economiza.
        """
        try:
            resp = http.get(base_index, params={
                "Action": "AgentTicketSearch",
                "Subaction": "Search",
                "TicketNumber": numero,
                "ResultForm": "CSV",
            }, timeout=(5, 25))
            if "csv" not in resp.headers.get("Content-Type", "").lower():
                # Sessão expirada devolve a tela de login como HTML, com 200.
                return None
            # `;` como separador e aspas: o campo Assunto contém ponto e vírgula
            # com frequência, então partir a linha na mão daria errado calado.
            linhas = list(csv.reader(io.StringIO(resp.text), delimiter=";"))
            if len(linhas) < 2:
                return None
            cabecalho = [(c or "").strip().lower() for c in linhas[0]]
            if self.COLUNA_ESTADO not in cabecalho:
                # Não adivinha por posição: se o cabeçalho não é o esperado, a
                # planilha pode ser outra, e ler a coluna errada gravaria um
                # estado errado no histórico — pior do que ser lento.
                logger.warning(
                    "Busca CSV sem coluna %r (idioma do agente mudou?); "
                    "usando a tela do chamado.", self.COLUNA_ESTADO)
                return None
            valor = linhas[1][cabecalho.index(self.COLUNA_ESTADO)]
            return (valor or "").strip() or None
        except Exception as e:
            logger.debug("busca CSV falhou para %s: %s", numero, type(e).__name__)
            return None

    def _sessao_http_do_navegador(self):
        """Uma sessão `requests` que herda o cookie do login feito no Selenium.

        A sessão do Znuny nasce do FORMULÁRIO de login — não há como obtê-la
        por HTTP puro, e é por isso que o Selenium continua sendo necessário
        mesmo com a busca CSV. O que muda é o que se faz depois dele.
        """
        http = requests.Session()
        for cookie in self.driver.get_cookies():
            http.cookies.set(cookie["name"], cookie["value"],
                             domain=cookie.get("domain"))
        try:
            http.headers["User-Agent"] = self.driver.execute_script(
                "return navigator.userAgent")
        except Exception:
            pass
        return http

    def consultar_status_chamados(self, numeros, ao_progredir=None,
                                  precisam_ticket_id=None):
        """Consulta o estado atual de cada chamado no OTRS. SOMENTE LEITURA.

        Abre a tela de detalhes (AgentTicketZoom aceita TicketNumber na URL) e lê
        o "selo" de estado do chamado. Não altera estado, fila, dono nem nada -
        apenas visualiza, então é seguro rodar quantas vezes quiser.

        Retorna {numero: texto_do_estado}. Números não encontrados ficam de fora.

        `ao_progredir(lidos, total)` é chamado a cada chamado consultado, para
        quem quiser mostrar andamento. Opcional e aditivo: sem ele o método se
        comporta exatamente como antes.

        `precisam_ticket_id` é o conjunto de números que ainda não têm o
        `TicketID` gravado. Só eles passam pela TELA do chamado; o resto vai
        pela BUSCA CSV, ~14x mais rápida. **O padrão `None` manda todos para a
        tela**, que é o comportamento anterior — e isso é deliberado: quem
        esquecer de passar o conjunto fica lento, nunca silenciosamente sem
        coletar ID. Lento é visível; parar de colher o ID não seria, e a
        convenção 7 diz que essa coleta é a espinha dorsal.

        Enquanto está com a página aberta, colhe também o **TicketID** interno
        e o deixa em `self.ticket_ids_lidos` — de graça, sem carregar página
        nenhuma a mais. Vai por atributo, e não no retorno, para o contrato
        `{numero: estado}` seguir valendo para quem já o consome.
        """
        resultados = {}
        self.ticket_ids_lidos = {}
        # Distingue "o login foi recusado" de "nenhum chamado foi achado" — os
        # dois devolvem `{}`. Quem chama precisa saber: repetir um login que
        # falhou a cada ciclo do executor é o caminho para o OTRS bloquear a
        # conta do robô por tentativas. Por atributo pelo mesmo motivo do
        # `ticket_ids_lidos`: o contrato do retorno não muda.
        self.login_recusado = False
        self.motivo_falha = None
        self.tipo_falha = None
        if not numeros:
            return resultados

        timeout_login = _config_int(self, "TIMEOUT_LOGIN", 15)
        timeout_navegacao = _config_int(self, "TIMEOUT_NAVEGACAO", 10)
        url_sistema = self.config.get("URL_SISTEMA", "https://atende.sempre.net.br/")
        usuario = self.config.get("USUARIO", "")
        senha = self.config.get("SENHA", "")
        headless = str(self.config.get("MODO_HEADLESS", "True")).strip().lower() in ("true", "1", "yes", "sim")

        # TETO DE TEMPO DA RODADA INTEIRA. Cada chamado tem os seus timeouts, mas
        # 30 chamados (`OTRS_STATUS_MAX_POR_RODADA`) que dão errado somam
        # 30 x (page load + espera do selo) e passam MUITO dos 15 minutos em que
        # a trava de automação é considerada válida (`AUTOMACAO_LOCK_TIMEOUT_MIN`
        # em core/seguranca.py). Passado esse prazo, outro processo entende a
        # trava como órfã e a libera - com este navegador ainda dirigindo o OTRS.
        # Parar antes disso é de graça: a consulta é somente leitura e
        # `numeros_para_verificar()` põe na frente quem está há mais tempo sem
        # verificar, então o que sobrar vai na rodada seguinte.
        limite_s = _config_int(self, "TIMEOUT_CONSULTA_STATUS_S", 600)
        comeco = time.monotonic()

        self.driver = None
        # Antes do `try`: o `finally` fecha a sessão, e um login que falha
        # devolve antes de qualquer linha do laço atribuí-la.
        http = None
        try:
            self.log_status(f"🔎 Consultando status de {len(numeros)} chamado(s) no OTRS...")
            self.driver = self._criar_driver(headless)
            wait_login = WebDriverWait(self.driver, timeout_login)
            wait_estado = WebDriverWait(self.driver, timeout_navegacao)

            try:
                base_index = self._fazer_login(wait_login, url_sistema, usuario, senha)
            except TimeoutException as e:
                motivo = getattr(e, "motivo", None) or \
                    "Login recusado pelo OTRS: confira USUARIO e SENHA nas Configurações."
                self.log_status(f"❌ Falha no login ao consultar status. {motivo}")
                self.motivo_falha = motivo
                self.tipo_falha = getattr(e, "tipo", "credencial")
                self._registrar_diagnostico_da_falha(motivo)
                # Qualquer falha de login espera o próximo horário, não só a
                # credencial: certificado vencido ou OTRS fora do ar, repetidos
                # a cada ciclo, abririam um Chromium a cada ~30s sem resolver
                # nada. O `motivo_falha` é o que diz a diferença.
                self.login_recusado = True
                return resultados

            # Quem não está no conjunto pode ir pela busca; `None` = todos
            # pela tela (comportamento anterior).
            pela_tela = set(numeros) if precisam_ticket_id is None else set(precisam_ticket_id)
            # Criada SÓ quando o primeiro chamado for de fato pela busca. Com o
            # padrão `None` ninguém é, e aí nem se tocam os cookies do driver —
            # o caminho antigo segue byte a byte o que era.
            http = None
            por_busca = 0

            for pos, numero in enumerate(numeros, start=1):
                if limite_s > 0 and (time.monotonic() - comeco) > limite_s:
                    logger.warning(
                        f"⏱️ Consulta de status interrompida no {pos}º de {len(numeros)} "
                        f"chamado(s): passou do teto de {limite_s}s da rodada. Os que "
                        f"faltaram entram na próxima."
                    )
                    self.log_status(
                        f"⏱️ Tempo da rodada esgotado; {len(numeros) - pos + 1} chamado(s) "
                        f"ficam para a próxima consulta."
                    )
                    break
                self.log_status(f"🔎 ({pos}/{len(numeros)}) Chamado {numero}...")
                if ao_progredir:
                    # Antes de consultar, não depois: a tela precisa saber que
                    # ESTE é o que está sendo lido agora, e não que o anterior
                    # terminou — a diferença é o tempo de uma página do OTRS.
                    try:
                        ao_progredir(pos, len(numeros))
                    except Exception:
                        logger.debug("callback de progresso falhou; seguindo")
                if numero not in pela_tela:
                    if http is None:
                        try:
                            http = self._sessao_http_do_navegador()
                        except Exception as e:
                            # Sem sessão HTTP não há busca. Em vez de derrubar a
                            # consulta, manda TODO mundo para a tela: fica lento
                            # e continua correto, que é o desfecho certo quando
                            # a otimização é que falhou.
                            logger.warning(
                                "Não consegui herdar a sessão para a busca CSV "
                                "(%s); a rodada inteira vai pela tela.",
                                type(e).__name__)
                            pela_tela = set(numeros)
                    estado = (self._buscar_estado_por_csv(http, base_index, numero)
                              if http is not None else None)
                    if estado:
                        resultados[numero] = estado
                        por_busca += 1
                        logger.info(f"Status do chamado {numero}: {estado} (busca)")
                        continue
                    # Busca não resolveu: cai na tela, que sempre resolveu.

                try:
                    self.driver.get(f"{base_index}?Action=AgentTicketZoom;TicketNumber={numero}")
                    # O estado aparece num selo com classe "StateID-<n>" na coluna lateral.
                    selo = wait_estado.until(EC.presence_of_element_located(
                        (By.CSS_SELECTOR, 'span.Value.pill[class*="StateID-"]')
                    ))
                    texto = (selo.text or "").strip()
                    if texto:
                        resultados[numero] = texto
                        logger.info(f"Status do chamado {numero}: {texto}")
                    else:
                        logger.warning(f"⚠️ Selo de estado vazio para o chamado {numero}.")

                    # Estamos na página do chamado de qualquer forma: colher o
                    # TicketID aqui não custa carregamento nenhum.
                    tid = self._ler_ticket_id_da_pagina()
                    if tid:
                        self.ticket_ids_lidos[numero] = tid
                except Exception as e:
                    # Chamado inexistente/sem permissão/tela diferente: registra e segue
                    # em frente, para um chamado problemático não abortar a atualização toda.
                    logger.warning(f"⚠️ Não foi possível ler o status do chamado {numero}: {type(e).__name__}")

            if por_busca:
                logger.info("%d de %d chamado(s) resolvidos pela busca CSV "
                            "(sem abrir a tela).", por_busca, len(numeros))
            self.log_status(f"✅ Status atualizado para {len(resultados)} de {len(numeros)} chamado(s).")
            return resultados
        except Exception as e:
            logger.error(f"❌ Erro ao consultar status: {e}", exc_info=True)
            self.log_status(f"❌ Erro ao consultar status: {e}")
            return resultados
        finally:
            if http is not None:
                try:
                    http.close()
                except Exception:
                    pass
            self._encerrar_navegador()

    # ------------------------------------------------------------ fechamento
    def trabalhar_fechamento(self, leituras, fechamentos):
        """Uma sessão do OTRS para ler respostas de filhos e fechar pais.

        `leituras` = [{"chamado_filho", "ticket_id_filho"}];
        `fechamentos` = [{"id", "chamado_pai", "ticket_id_pai", "assunto", "texto"}].

        Devolve {"leituras": {filho: ("ok", artigos) | ("erro", motivo)},
                 "fechamentos": {id: {"ok", "estado", "erro", "ja_estava"}}}.
        Login recusado deixa os dois mapas VAZIOS e `self.motivo_falha`
        preenchido: quem chama decide o que fazer com cada pedido.

        Um item que falha não derruba os outros — mas cada fechamento só é
        enviado depois de passar por `divergencias_do_formulario()`.
        """
        from core.fechamento import CAUSA_RAIZ_TROCA_DE_POSTE, ESTADO_FECHAMENTO

        saida = {"leituras": {}, "fechamentos": {}}
        self.login_recusado = False
        self.motivo_falha = None
        self.tipo_falha = None
        if not leituras and not fechamentos:
            return saida

        timeout_login = _config_int(self, "TIMEOUT_LOGIN", 15)
        timeout_navegacao = _config_int(self, "TIMEOUT_NAVEGACAO", 10)
        url_sistema = self.config.get("URL_SISTEMA", "https://atende.sempre.net.br/")
        headless = str(self.config.get("MODO_HEADLESS", "True")).strip().lower() in ("true", "1", "yes", "sim")

        self.driver = None
        http = None
        try:
            self.driver = self._criar_driver(headless)
            try:
                base = self._fazer_login(WebDriverWait(self.driver, timeout_login), url_sistema,
                                         self.config.get("USUARIO", ""), self.config.get("SENHA", ""))
            except TimeoutException as e:
                self.motivo_falha = getattr(e, "motivo", None) or \
                    "Login recusado pelo OTRS: confira USUARIO e SENHA nas Configurações."
                self.tipo_falha = getattr(e, "tipo", "credencial")
                self.login_recusado = True
                self._registrar_diagnostico_da_falha(self.motivo_falha)
                return saida

            for item in leituras or []:
                filho = item["chamado_filho"]
                try:
                    saida["leituras"][filho] = ("ok", self._ler_artigos_do_chamado(
                        base, item["ticket_id_filho"], timeout_navegacao))
                except Exception as e:
                    logger.warning(f"⚠️ Não consegui ler as respostas do filho {filho}: {e}")
                    saida["leituras"][filho] = ("erro", f"{type(e).__name__}: {e}"[:300])
                finally:
                    try:
                        self.driver.switch_to.default_content()
                    except Exception:
                        pass

            if fechamentos:
                http = self._sessao_http_do_navegador()
            esperado_base = {"estado": ESTADO_FECHAMENTO, "causa": CAUSA_RAIZ_TROCA_DE_POSTE}
            for f in fechamentos or []:
                try:
                    saida["fechamentos"][f["id"]] = self._fechar_pai(
                        base, http, f, {**esperado_base, "assunto": f["assunto"],
                                        "texto": f["texto"]}, timeout_navegacao)
                except Exception as e:
                    logger.error(f"❌ Fechamento do pai {f.get('chamado_pai')} falhou: {e}",
                                 exc_info=True)
                    saida["fechamentos"][f["id"]] = {
                        "ok": False, "estado": None, "ja_estava": False,
                        "erro": f"{type(e).__name__}: {e}"[:500]}
            return saida
        finally:
            if http is not None:
                try:
                    http.close()
                except Exception:
                    pass
            self._encerrar_navegador()

    def _ler_artigos_do_chamado(self, base, ticket_id, timeout_navegacao):
        """Os artigos do chamado, do mais novo para o mais antigo. SOMENTE LEITURA."""
        self.driver.get(f"{base}?Action=AgentTicketZoom;TicketID={ticket_id};ZoomExpand=1")
        WebDriverWait(self.driver, max(timeout_navegacao, 15)).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "#ArticleItems")))
        artigos = self.driver.execute_script(_JS_LER_ARTIGOS_DO_ZOOM) or []
        for art in artigos:
            if not art.get("iframe"):
                continue
            try:
                self.driver.switch_to.frame(self.driver.find_element(By.ID, art["iframe"]))
                fim = time.monotonic() + 8
                texto = ""
                while time.monotonic() < fim:
                    texto = self.driver.execute_script(
                        "return document.body ? (document.body.innerText || '') : ''") or ""
                    if texto.strip():
                        break
                    time.sleep(0.4)
                art["texto"] = texto.strip()
            finally:
                self.driver.switch_to.default_content()
        for art in artigos:
            art.pop("iframe", None)
        return list(reversed(artigos))

    def _fechar_pai(self, base, http, pedido, esperado, timeout_navegacao):
        """Fecha UM pai pela tela AgentTicketClose. A única escrita deste fluxo.

        Ordem das barreiras, da mais barata para a mais cara:
        1. o estado atual pela busca — se já fechou (alguém fechou à mão), NÃO
           escreve nada: um segundo artigo de fechamento é ruído no chamado;
        2. o título da tela tem de começar pelo NÚMERO esperado — o `TicketID`
           vem do banco, e um ID trocado fecharia o chamado de outra pessoa;
        3. `divergencias_do_formulario()` relê tudo antes do Enviar;
        4. depois do Enviar, o estado é RELIDO pela busca: só "fechado" conta
           como sucesso. "Cliquei e não deu erro" não é prova.
        """
        numero = pedido["chamado_pai"]
        antes = self._buscar_estado_por_csv(http, base, numero) if http else None
        if antes and _banco_classificar(antes) == "Fechado":
            self.log_status(f"ℹ️ O pai {numero} já estava fechado ({antes}); nada enviado.")
            return {"ok": True, "estado": antes, "ja_estava": True, "erro": None}

        wait = WebDriverWait(self.driver, max(timeout_navegacao, 20))
        self.driver.get(f"{base}?Action=AgentTicketClose;TicketID={pedido['ticket_id_pai']}")
        wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#NewStateID")))
        titulo = (self.driver.title or "").strip()
        if not titulo.startswith(numero):
            raise RuntimeError(
                f"A tela de Fechar abriu outro chamado (título {titulo[:80]!r}, esperado "
                f"{numero}). Nada foi enviado.")

        self.selecionar_item("PRÓXIMO ESTADO", "#NewStateID", esperado["estado"], wait_obj=wait)
        self.esperar_ajax()
        self.selecionar_item("CAUSA RAIZ", "#DynamicField_CausaRaiz", esperado["causa"], wait_obj=wait)
        self.esperar_ajax()

        campo = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#Subject")))
        campo.clear()
        campo.send_keys(esperado["assunto"])
        # O editor carrega depois do formulário; escrever antes disso perde o texto.
        WebDriverWait(self.driver, max(timeout_navegacao, 15)).until(lambda d: d.execute_script(
            "return !!(window.CKEDITOR && CKEDITOR.instances && CKEDITOR.instances.RichText"
            " && CKEDITOR.instances.RichText.status === 'ready')"))
        self.driver.execute_script("CKEDITOR.instances.RichText.setData(arguments[0]);",
                                   _texto_para_html(esperado["texto"]))
        time.sleep(0.5)

        problemas = divergencias_do_formulario(
            self.driver.execute_script(_JS_LER_FORMULARIO_DE_FECHAR), esperado)
        if problemas:
            raise RuntimeError("Formulário não ficou como deveria; nada foi enviado. "
                               + "; ".join(problemas))

        self.log_status(f"🚀 Enviando o fechamento do pai {numero}...")
        self.driver.find_element(By.CSS_SELECTOR, "#submitRichText").click()
        try:
            WebDriverWait(self.driver, 30).until(
                lambda d: "AgentTicketClose" not in (d.current_url or "")
                or not d.find_elements(By.CSS_SELECTOR, "#submitRichText"))
        except TimeoutException:
            erros = self.driver.execute_script(
                "return [...document.querySelectorAll('.ServerError, .Error, .MessageBox.Error')]"
                ".map(e => (e.getAttribute('title') || e.innerText || '').trim()).filter(Boolean)"
                ".slice(0, 5)") or []
            raise RuntimeError("O OTRS não aceitou o fechamento (o formulário continuou na "
                               f"tela). {'; '.join(erros) or 'Sem mensagem de erro visível.'}")
        self.esperar_ajax()

        depois = self._buscar_estado_por_csv(http, base, numero) if http else None
        if depois and _banco_classificar(depois) == "Fechado":
            self.log_status(f"✅ Pai {numero} fechado ({depois}).")
            return {"ok": True, "estado": depois, "ja_estava": False, "erro": None}
        return {"ok": False, "estado": depois, "ja_estava": False,
                "erro": f"Enviado, mas o OTRS mostra o pai como {depois!r}. Confira no OTRS "
                        f"ANTES de pedir de novo — repetir pode pôr um segundo artigo."}

    def _encerrar_navegador(self):
        """Logout best-effort e `quit()` do Chrome. Sempre os dois, nesta ordem.

        O `quit()` fica num `finally` do logout de propósito: `_fazer_logout()`
        já engole `Exception`, mas não um `KeyboardInterrupt`/`SystemExit` que
        chegue no meio dele (o executor recebe SIGTERM do Docker a cada
        restart). Sem este encadeamento, esse caso deixava o chromedriver e o
        Chrome vivos como zumbis - o processo do executor morria e ninguém mais
        tinha a referência para encerrá-los.
        """
        try:
            self._fazer_logout()
        finally:
            if self.driver:
                try:
                    self.driver.quit()
                except Exception as e:
                    logger.warning(f"⚠️ Falha ao encerrar o navegador: {type(e).__name__}: {e}")
                # Zerado para que uma segunda chamada (ou um `finally` aninhado)
                # não tente encerrar uma sessão que já morreu.
                self.driver = None
                self.base_index = None

    def executar(self, dados, conferir_duplicata=False):
        """Fluxo completo de criação. `conferir_duplicata` liga o guarda.

        O guarda só faz sentido numa RETENTATIVA: na primeira execução não há
        o que duplicar, e cobrar 1,2s de busca em todo chamado seria pagar
        sempre por um risco que só existe depois de uma falha. Quem sabe se é
        retentativa é o executor, que vê `tentativas` no banco.
        """
        self.driver = None
        timeout_padrao = _config_int(self, "TIMEOUT_PADRAO", 20)
        timeout_login = _config_int(self, "TIMEOUT_LOGIN", 15)
        timeout_navegacao = _config_int(self, "TIMEOUT_NAVEGACAO", 10)
        url_sistema = self.config.get("URL_SISTEMA", "https://atende.sempre.net.br/")
        usuario = self.config.get("USUARIO", "")
        senha = self.config.get("SENHA", "")
        headless = str(self.config.get("MODO_HEADLESS", "True")).strip().lower() in ("true", "1", "yes", "sim")

        # Guardado fora do try: se algo estourar depois do chamado pai já ter
        # sido criado, precisamos devolver o número dele mesmo assim. Caso
        # contrário o chamado existe no OTRS e ninguém fica sabendo - foi o que
        # gerou chamados órfãos, criados e invisíveis para o histórico.
        num_chamado = None
        # Preenchido durante a criação e lido por quem chamou. Zerado a cada
        # execução para não vazar o ID de um chamado anterior desta instância.
        self.ticket_ids_lidos = {}
        # O PORQUÊ da falha, para o executor gravar no lugar do texto genérico.
        # Por atributo, como `ticket_ids_lidos`: o contrato do retorno não muda.
        self.motivo_falha = None
        # O TIPO da falha de login (`FalhaDeLogin.tipo`), para o executor decidir
        # se vale tentar de novo. Só o login preenche: tudo que vem depois dele
        # pode já ter criado chamado, e aí repetir é duplicar.
        self.tipo_falha = None

        try:
            erros = validar_dados(dados)
            if erros:
                self.log_status(f"❌ Validação falhou: {', '.join(erros)}")
                return False, None, None
            
            modo_desc = "headless (sem interface gráfica)" if headless else "com interface gráfica"
            self.log_status(f"📱 Abrindo Chrome em modo {modo_desc} para [{dados['empresa']}]...")
            
            self.driver = self._criar_driver(headless)
            wait = WebDriverWait(self.driver, timeout_padrao)
            wait_login = WebDriverWait(self.driver, timeout_login)
            wait_nav = WebDriverWait(self.driver, timeout_navegacao)
            
            # --- A. LOGIN ---
            self.log_status(f"🔐 Acessando {url_sistema}...")
            try:
                # Via `_fazer_login()` (e não inline) de propósito: o `driver.get()`
                # precisa estar DENTRO do try/except de TimeoutException, senão um
                # timeout logo na carga da página de login (rede lenta, OTRS fora do
                # ar) escapava para o catch-all genérico lá embaixo e virava "Erro
                # crítico" em vez da mensagem específica de login - a mesma que
                # `consultar_status_chamados()` já usa passando por este helper.
                base_index = self._fazer_login(wait_login, url_sistema, usuario, senha)
                self.log_status("✅ Login efetuado com sucesso!")
            except TimeoutException as e:
                motivo = getattr(e, "motivo", None) or \
                    "Login recusado pelo OTRS: confira USUARIO e SENHA nas Configurações."
                self.log_status(f"❌ Falha no Login. {motivo}")
                self.motivo_falha = motivo
                self.tipo_falha = getattr(e, "tipo", "credencial")
                self._registrar_diagnostico_da_falha(motivo)
                return False, None, None

            # --- A2. O CHAMADO JÁ EXISTE? ---
            # Antes de preencher QUALQUER coisa: depois de submeter,
            # metade do estrago já aconteceu.
            if conferir_duplicata:
                self._conferir_duplicata(base_index, dados.get("assunto"))

            # --- B. NAVEGAÇÃO ---
            self.log_status("📋 Navegando para Novo Ticket...")
            wait_nav.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "#nav-Tickets > a > span"))).click()
            wait_nav.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "#nav-Tickets-Newemailticket > a"))).click()
            
            # --- C. PREENCHIMENTO DOS CAMPOS ---
            self.log_status("📋 Preenchendo campos dinâmicos do formulário...")
            self.selecionar_cliente(CLIENTE_BUSCA, CLIENTE_ESPERADO, wait_obj=wait)
            self.esperar_ajax()

            fila_empresa = FILA_POR_EMPRESA.get(dados["empresa"])
            if not fila_empresa:
                raise ItemNaoEncontrado(
                    f"Empresa '{dados['empresa']}' não tem fila mapeada em FILA_POR_EMPRESA."
                )
            self.selecionar_item("FILA", "#Dest", fila_empresa, wait_obj=wait)
            self.esperar_ajax()

            # A fila do FILHO é conferida AQUI, junto com a da empresa, e não lá
            # embaixo na seção I onde ela é usada. As duas são consulta a
            # dicionário sobre dados que já estão em mãos — nenhuma precisa do
            # navegador — mas até então só a da empresa era conferida cedo, e a
            # da regional ficava depois do `#submitRichText` que CRIA o pai.
            # Regional sem fila ROT (hoje: "São Paulo", com Barueri, Cotia,
            # Maravilhas e São Paulo) fazia o robô abrir o chamado pai no OTRS e
            # só então abortar, deixando pai ÓRFÃO — chamado de verdade, aberto,
            # sem filho e sem ninguém para fechá-lo além de um humano à mão.
            # Conferindo antes, a mesma falha não custa nada: nada foi criado.
            regional_atual = dados.get("regiao", "")
            fila_filho = FILA_ROT_POR_REGIONAL.get(regional_atual)
            if not fila_filho:
                raise ItemNaoEncontrado(
                    f"A regional '{regional_atual}' não tem fila ROT mapeada, então o chamado "
                    f"filho iria para a equipe errada. Nada foi criado no OTRS. "
                    f"Mapeie essa regional em FILA_ROT_POR_REGIONAL. "
                    f"Regionais disponíveis: {sorted(FILA_ROT_POR_REGIONAL)}"
                )

            # Serviço e SLA saem do PERFIL do tipo de serviço: troca de postes,
            # notificação ou mutirão. Registro sem tipo (todo o histórico
            # anterior à v1.45.0) cai em troca de postes.
            perfil = perfil_do_chamado(dados.get("tipo_servico"), dados["empresa"])
            servico_pai = perfil["servico_pai"]
            if not servico_pai:
                raise ItemNaoEncontrado(
                    f"Empresa '{dados['empresa']}' não tem serviço mapeado em SERVICO_PAI_POR_EMPRESA."
                )
            self.selecionar_item("SERVIÇO", "#ServiceID", servico_pai, wait_obj=wait)
            self.esperar_ajax()

            self.selecionar_item("TIPO", "#TypeID", TIPO_CHAMADO, wait_obj=wait)
            self.esperar_ajax()

            self.selecionar_item("SLA", "#SLAID", perfil["sla_pai"], wait_obj=wait)
            self.esperar_ajax()

            self.selecionar_item("CONTRATO", "#DynamicField_CustomerContract", CONTRATO_BUSCA, wait_obj=wait)
            self.esperar_ajax()
            
            # --- D. ASSUNTO E TEXTO ---
            self.log_status("📝 Preenchendo assunto e corpo...")
            campo_assunto = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#Subject")))
            campo_assunto.clear()
            campo_assunto.send_keys(dados['assunto'])
            
            texto_final = montar_corpo_do_chamado(dados)


            try:
                # COM ESPERA, e não `find_element` seco: o CKEditor do OTRS só
                # troca o <textarea> pelo iframe depois de carregar, e nos dias
                # lentos ele ainda não estava lá. O `find_element` falhava na
                # hora e caíamos no caminho reserva - que, com o editor ativo,
                # PERDE o texto (ver o `except` abaixo).
                iframe = WebDriverWait(self.driver, timeout_navegacao).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, "iframe.cke_wysiwyg_frame")))
                self.driver.switch_to.frame(iframe)
                corpo = self.driver.find_element(By.CSS_SELECTOR, "body")
                corpo.click()
                self.driver.execute_script("arguments[0].innerText = arguments[1];", corpo, texto_final)
                
                if dados.get('arquivos'):
                    existentes = [a for a in dados.get('arquivos') if os.path.exists(a)]
                    imagens = [a for a in existentes if eh_imagem(a)]
                    outros = [a for a in existentes if not eh_imagem(a)]

                    html_anexos = "<br/><br/>"
                    if imagens:
                        self.log_status(f"🖼️ Embutindo {len(imagens)} imagem(ns) no documento...")
                        html_anexos += "<div style='display: block; width: 100%;'>"
                        for idx, arq in enumerate(imagens):
                            mime_type, _ = mimetypes.guess_type(arq) or ("image/png", None)
                            with open(arq, "rb") as img_file:
                                b64_data = base64.b64encode(img_file.read()).decode('utf-8')
                            html_anexos += (
                                f'<img src="data:{mime_type};base64,{b64_data}" width="200" '
                                f'style="margin-right: 15px; margin-bottom: 15px; display: inline-block; vertical-align: top;"/>'
                            )
                            if (idx + 1) % 3 == 0:
                                html_anexos += "<br/>"
                        html_anexos += "</div><br/>"

                    if outros:
                        # PDF não pode virar <img> (ficaria uma figura quebrada).
                        # Ele segue como anexo do chamado; aqui só citamos o nome
                        # para quem lê o chamado saber que existe.
                        nomes = ", ".join(os.path.basename(a) for a in outros)
                        self.log_status(f"📄 {len(outros)} arquivo(s) não-imagem seguem só como anexo.")
                        html_anexos += f"<p>Arquivos anexados: {nomes}</p><br/>"

                    self.driver.execute_script(
                        "var div = document.createElement('div'); div.innerHTML = arguments[0]; "
                        "while (div.firstChild) { document.body.appendChild(div.firstChild); }", html_anexos
                    )
                self.driver.switch_to.default_content()
            except Exception as e:
                logger.warning(f"⚠️ Editor rich-text (iframe) não encontrado, usando campo de texto simples como fallback: {e}")
                self.log_status("⚠️ Editor rich-text indisponível; escrevendo o corpo pelo caminho reserva.")
                self.driver.switch_to.default_content()
                # Se o CKEditor ESTÁ carregado e só o iframe é que não veio,
                # escrever no <textarea> por baixo dele não adianta: no submit o
                # editor sobrescreve o campo com o próprio conteúdo (vazio) e o
                # chamado sai SEM cidade, sem localização e sem data - o corpo
                # inteiro que a equipe de campo precisa ler. Nesse caso o texto
                # entra pela API do editor.
                escrito_no_editor = False
                try:
                    escrito_no_editor = bool(self.driver.execute_script(
                        "if (!(window.CKEDITOR && CKEDITOR.instances)) { return false; }"
                        "const inst = CKEDITOR.instances[arguments[0]]"
                        "          || Object.values(CKEDITOR.instances)[0];"
                        "if (!inst || typeof inst.setData !== 'function') { return false; }"
                        "inst.setData(arguments[1]); return true;",
                        "RichText", _texto_para_html(texto_final)))
                except Exception as erro_editor:
                    logger.warning(f"⚠️ CKEditor presente mas não aceitou o texto: {erro_editor}")
                if not escrito_no_editor:
                    campo_simples = self.driver.find_element(By.CSS_SELECTOR, "#RichText")
                    campo_simples.clear()
                    self.driver.execute_script("arguments[0].value = arguments[1];", campo_simples, texto_final)
            
            # --- E. UPLOAD DE ARQUIVOS ---
            if dados.get('arquivos'):
                a_enviar = [a for a in dados.get('arquivos') if os.path.exists(a)]
                self.log_status(f"📎 Anexando {len(a_enviar)} arquivo(s)...")
                enviados = 0
                try:
                    # Com espera: o campo de arquivo do OTRS é montado por JS
                    # junto com o editor, e `find_element` seco perdia a corrida
                    # em máquina carregada - o chamado saía sem a foto.
                    input_file = wait.until(EC.presence_of_element_located(
                        (By.CSS_SELECTOR, "input[type='file']")))
                    for arq in a_enviar:
                        # Um arquivo por try: sem isto, o primeiro que o OTRS
                        # recusava (tamanho, extensão, sessão expirada) abortava
                        # o laço e levava junto TODOS os anexos seguintes - a
                        # foto da localização podia ser a segunda da lista.
                        try:
                            input_file.send_keys(arq)
                            enviados += 1
                            time.sleep(0.8)
                        except Exception as e:
                            logger.warning(f"⚠️ Erro ao anexar {os.path.basename(arq)}: {e}")
                except Exception as e:
                    logger.warning(f"⚠️ Erro no upload: {e}")
                # BARREIRA antes de enviar o chamado. O OTRS sobe cada arquivo
                # por AJAX, e o `sleep` fixo acima é chute: numa foto grande ou
                # numa rede lenta o clique em "Enviar" corria com o upload e o
                # chamado nascia sem o anexo - justamente a imagem da localização
                # de que a equipe de campo depende.
                self.esperar_ajax()
                if enviados < len(a_enviar):
                    # Precisa aparecer no progresso, e não só no log do
                    # container: quem acompanha pela tela não vê o log.
                    self.log_status(
                        f"⚠️ Apenas {enviados} de {len(a_enviar)} arquivo(s) foram anexados; "
                        f"o chamado segue sem o restante."
                    )

            # --- F. ENVIO E CAPTURA ---
            self.log_status("🚀 Enviando o chamado principal...")
            wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "#submitRichText"))).click()
            
            link_notificacao = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, ".MessageBox.Notice p a")))
            # UMA sequência de dígitos, nunca a colagem de várias (ver
            # `extrair_numero_chamado`): grudar "2026081700123" com o "17" e o
            # "08" da data criava um número inexistente que ninguém conferia.
            num_chamado = extrair_numero_chamado(link_notificacao.text)
            if not num_chamado:
                # O aviso apareceu, então o chamado EXISTE no OTRS. Sem número
                # ele fica invisível para o histórico e para o WhatsApp, e o
                # agendamento termina como "erro sem pai" - convidando alguém a
                # mandar executar de novo e abrir um SEGUNDO chamado igual.
                # Segunda fonte: o parágrafo inteiro do aviso.
                num_chamado, texto_aviso = self._numero_do_texto_do_aviso()
                if num_chamado:
                    logger.warning(f"⚠️ Número do chamado lido do texto do aviso: {num_chamado}.")
                else:
                    logger.error(
                        "❌ O chamado pai foi criado mas o número não pôde ser lido do aviso "
                        f"(texto: {texto_aviso[:200]!r}). Confira no OTRS antes de mandar executar de novo."
                    )
                    self.log_status(
                        "⚠️ Chamado pai criado, mas NÃO consegui ler o número. "
                        "Confira no OTRS antes de repetir a execução."
                    )
            if num_chamado:
                self.log_status(f"🎉 Chamado {num_chamado} criado com sucesso!")
            tid_pai = self._ticket_id_do_link(link_notificacao)

            link_notificacao.click()
            self.esperar_ajax()
            # O clique acima leva à tela do chamado: se o href não trouxe o ID,
            # aqui vale o mesmo seletor usado na consulta de status.
            self._anotar_ticket_id(num_chamado, tid_pai or self._ler_ticket_id_da_pagina(), "pai")

            # --- G. OPÇÃO DIVIDIR ---
            # Procurado pela ESTRUTURA do link, não pelo texto: "Dividir" vira
            # "Split" se o idioma do agente no OTRS mudar, e o robô quebrava no
            # meio (deixando o pai criado e órfão). O link de divisão é o único
            # que aponta para AgentTicketPhone carregando LinkTicketID.
            self.log_status("✂️ Escolhendo o artigo de origem da divisão...")

            # O link "Dividir" da página pertence ao artigo que está ABERTO, e o
            # OTRS abre o último por padrão. Em vez de clicar nele, descobrimos
            # qual artigo é o original e trocamos o ArticleID na própria URL do
            # link - clicar na linha da tabela não troca o artigo (testado).
            wait_nav.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#ArticleTableBody")))
            artigos = self.driver.execute_script(_JS_LISTAR_ARTIGOS) or []
            escolhido, motivo = escolher_artigo_para_dividir(artigos)

            if not escolhido:
                resumo = " | ".join(
                    f"#{a.get('numero')} anexos={a.get('anexos')} {str(a.get('assunto'))[:50]!r}"
                    for a in artigos
                )
                logger.error(
                    f"❌ Nenhum artigo utilizável para dividir no chamado {num_chamado}. "
                    f"{len(artigos)} artigo(s) encontrado(s): {resumo or '(nenhum)'}"
                )
                raise ItemNaoEncontrado(
                    f"Não identifiquei o artigo original do chamado {num_chamado} para dividir "
                    f"({len(artigos)} artigo(s) na lista). O chamado filho não foi criado para "
                    f"não sair sem a imagem da localização."
                )

            logger.info(
                f"Artigo escolhido para dividir no chamado {num_chamado}: #{escolhido['numero']} "
                f"(ArticleID={escolhido['article_id']}, anexos={escolhido['anexos']}, "
                f"motivo={motivo}) assunto={escolhido['assunto'][:70]!r}"
            )
            self.log_status(
                f"✂️ Dividindo a partir do artigo #{escolhido['numero']} "
                f"({escolhido['anexos']} anexo(s)) — {motivo}."
            )

            link_dividir = wait_nav.until(EC.presence_of_element_located(
                (By.CSS_SELECTOR, 'a[href*="Action=AgentTicketPhone"][href*="LinkTicketID="]')
            ))
            href_dividir = link_dividir.get_attribute("href") or ""
            url_dividir = re.sub(r"ArticleID=\d+", f"ArticleID={escolhido['article_id']}", href_dividir)
            if "ArticleID=" not in url_dividir:
                # URL sem ArticleID (versão diferente do OTRS): usa o link como está.
                logger.warning("⚠️ Link de dividir sem ArticleID; seguindo com o artigo aberto.")
                link_dividir.click()
            else:
                self.driver.get(urljoin(self.driver.current_url, url_dividir))
            self.esperar_ajax()

            # --- H. CONFIRMAR DIVISÃO (modal só existe no caminho do clique) ---
            # Indo pela URL, o OTRS já entrega o formulário do chamado filho
            # direto - o modal com #SplitSubmit só aparece quando a divisão é
            # feita clicando no link. Por isso a etapa é condicional: se o botão
            # estiver lá (caminho antigo/reserva), clicamos; se não, já estamos
            # no formulário e seguir em frente é o correto.
            if self.driver.find_elements(By.CSS_SELECTOR, "#SplitSubmit"):
                self.log_status("💥 Confirmando a divisão do chamado no modal...")
                self.driver.execute_script("document.querySelector('#SplitSubmit').click();")
                try:
                    WebDriverWait(self.driver, timeout_padrao).until(
                        EC.presence_of_element_located((By.CSS_SELECTOR, "#Dest"))
                    )
                except TimeoutException:
                    logger.warning("⚠️ Formulário do chamado filho demorou a aparecer; seguindo mesmo assim.")
            else:
                logger.info("Divisão feita pela URL do artigo escolhido; formulário do filho já aberto.")
                try:
                    WebDriverWait(self.driver, timeout_padrao).until(
                        EC.presence_of_element_located((By.CSS_SELECTOR, "#Dest"))
                    )
                except TimeoutException:
                    raise ItemNaoEncontrado(
                        "Após a divisão, o formulário do chamado filho não carregou (campo de fila ausente)."
                    )
            self.esperar_ajax()

            # --- I. FILA DO CHAMADO FILHO ---
            # `fila_filho` já foi resolvida e conferida na seção C, antes de o
            # pai existir. Aqui é só usar.
            self.log_status("📋 Selecionando a Fila do Chamado Filho...")
            # Daqui para baixo o chamado PAI já existe no OTRS. Abortar por
            # ambiguidade aqui deixaria pai órfão - por isso os três campos do
            # filho toleram, gritando na tela. Nos campos do pai (seção C) é o
            # contrário: lá parar não custa nada e o padrão estrito vale.
            self.selecionar_item("FILA", "#Dest", fila_filho, wait_obj=wait,
                                 ambiguidade_tolerada=True)
            self.esperar_ajax()

            # --- J. CAMPOS CHAMADO FILHO ---
            self.log_status("📋 Preenchendo campos do Chamado Filho...")
            # suprimir_confirm: aqui o OTRS abre o confirm() de "sobrescrever o
            # texto". Respondemos "não" dentro do próprio JS (ver comentário em
            # _JS_SELECIONAR_OPTION), então nenhum alerta nativo chega a abrir.
            self.selecionar_item("SERVIÇO", "#ServiceID", perfil["servico_filho"],
                                 wait_obj=wait, suprimir_confirm=True,
                                 ambiguidade_tolerada=True)
            self.esperar_ajax()

            # Rede de segurança: se em alguma versão do OTRS o alerta ainda
            # escapar, tratamos aqui em vez de deixar quebrar a execução.
            try:
                WebDriverWait(self.driver, 3).until(EC.alert_is_present())
                self.driver.switch_to.alert.dismiss()
                self.esperar_ajax()
            except TimeoutException:
                pass
            except Exception as e:
                # `NoAlertPresentException`: o alerta some sozinho entre o
                # `until` e o `dismiss` (o OTRS o fecha ao terminar o AJAX). Só
                # `TimeoutException` estava tratado, então essa corrida abortava
                # a execução DEPOIS do chamado pai já criado - e o filho, que é o
                # que vai para a equipe de campo, nunca nascia. Uma rede de
                # segurança não pode derrubar o que ela protege.
                logger.info(f"Alerta do OTRS já não estava presente ({type(e).__name__}); seguindo.")

            self.selecionar_item("SLA", "#SLAID", perfil["sla_filho"], wait_obj=wait,
                                 ambiguidade_tolerada=True)
            self.esperar_ajax()

            # --- K. FINALIZAR E ENVIAR ---
            # O sleep(5) fixo daqui existia para "deixar o formulário assentar".
            # A condição real é o botão de envio estar clicável e não haver AJAX
            # pendente - com o sleep fixo, num dia lento 5s não bastava e num dia
            # normal eram 5s jogados fora em toda execução.
            self.log_status("⏳ Aguardando o formulário do filho ficar pronto...")
            self.esperar_ajax()
            btn_enviar_filho = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "#submitRichText")))
            self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", btn_enviar_filho)
            time.sleep(0.5)
            btn_enviar_filho.click()
            self.esperar_ajax()

            # O FILHO ganha a MESMA rede de segurança do pai: extração de uma
            # sequência só, segunda fonte no parágrafo do aviso e recado na TELA
            # quando nem assim dá. Antes ele só tinha o `join` que inventava
            # número, e o número do filho é justamente o que vai no WhatsApp do
            # supervisor - um número colado manda o supervisor para um link que
            # não abre nada e deixa o registro "Aberto" para sempre.
            num_chamado_filho = None
            try:
                link_notificacao_filho = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, ".MessageBox.Notice p a")))
                num_chamado_filho = extrair_numero_chamado(link_notificacao_filho.text)
                if not num_chamado_filho:
                    num_chamado_filho, texto_aviso_filho = self._numero_do_texto_do_aviso()
                    if num_chamado_filho:
                        logger.warning(
                            f"⚠️ Número do chamado filho lido do texto do aviso: {num_chamado_filho}.")
                    else:
                        logger.error(
                            "❌ O chamado filho foi criado mas o número não pôde ser lido do "
                            f"aviso (texto: {texto_aviso_filho[:200]!r})."
                        )
                if num_chamado_filho:
                    self.log_status(f"🎉 Chamado filho {num_chamado_filho} criado com sucesso!")
                    # Aqui não há clique depois, então só o href — e se ele não
                    # trouxer o ID, a varredura de status preenche em até 6h.
                    self._anotar_ticket_id(num_chamado_filho,
                                           self._ticket_id_do_link(link_notificacao_filho), "filho")
                else:
                    # SEGUE devolvendo sucesso de propósito: o aviso de criação
                    # está na tela, então o filho EXISTE no OTRS. Virar erro aqui
                    # mandaria o executor gravar "falhou após criar o pai" e
                    # convidaria alguém a executar de novo — abrindo um SEGUNDO
                    # par de chamados de verdade. O que faltava era o operador
                    # SABER; por isso o recado vai para a tela, não só para o log.
                    self.log_status(
                        "⚠️ Chamado filho criado, mas NÃO consegui ler o número. "
                        "Anote-o no OTRS: o WhatsApp e o histórico vão sair sem ele."
                    )
            except Exception as e:
                # O AVISO NUNCA APARECEU — e isto é diferente do ramo acima.
                # Lá o aviso estava na tela, então o filho EXISTE e devolver
                # sucesso é certo. Aqui o `wait` estourou: o filho pode não
                # ter nascido. Até 16/10/2026 este ramo também devolvia
                # sucesso — agendamento EXECUTADO, anexos apagados, WhatsApp
                # com "?" — e o filho é justamente o chamado que a equipe de
                # campo atende.
                #
                # Antes de concluir, pergunta à busca. Se ela achar o filho
                # com segurança, segue como sucesso com o número certo. Se
                # não, devolve FALHA com o pai: o executor grava "falhou após
                # criar o pai", vira AG_ERRO (503 + WhatsApp) e alguém confere
                # no OTRS. Reabrir não duplica, porque `reabrir_agendamento()`
                # recusa quem já tem `chamado_pai`.
                logger.warning(f"⚠️ Não foi possível capturar o número do chamado filho: {e}")
                num_chamado_filho = self._recuperar_filho(
                    base_index, (dados.get("assunto") or "").strip(), num_chamado)
                if num_chamado_filho:
                    self.log_status(
                        f"🎉 Chamado filho {num_chamado_filho} confirmado pela busca "
                        "(o aviso de criação não apareceu na tela).")
                else:
                    self.log_status(
                        f"❌ O chamado filho NÃO foi confirmado ({type(e).__name__}). "
                        f"O pai {num_chamado} existe; confira o filho no OTRS.")
                    return False, num_chamado, None

            self.log_status("🎉 [SUCESSO] Processo concluído de ponta a ponta com sucesso!")
            return True, num_chamado, num_chamado_filho

        except ChamadoJaExiste:
            # Passa reto pelo catch-all: ele chamaria isto de "erro
            # critico" e perderia os numeros encontrados, que sao a
            # unica coisa util da excecao. Quem decide o que fazer com
            # ela e o executor -- o nucleo nao escolhe status nem
            # mensagem, pela mesma regra de `CidadesIndisponiveis`.
            raise
        except Exception as e:
            logger.error(f"❌ Erro crítico: {str(e)}", exc_info=True)
            self.log_status(f"❌ Erro crítico na execução: {str(e)}")
            if num_chamado:
                # O pai chegou a ser criado antes da falha: devolvemos o número
                # para quem chamou registrar no histórico. Sem isso o chamado
                # fica existindo no OTRS sem ninguém saber.
                logger.warning(f"⚠️ Chamado pai {num_chamado} foi criado, mas o processo falhou depois.")
                self.log_status(f"⚠️ Atenção: o chamado pai {num_chamado} JÁ FOI CRIADO no OTRS.")
            return False, num_chamado, None
        finally:
            self._encerrar_navegador()
