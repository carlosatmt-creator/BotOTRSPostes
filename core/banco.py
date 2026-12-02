"""Persistência: histórico de chamados e agendamentos (mesmo arquivo SQLite)."""
import contextlib
import json
import logging
import os
import sqlite3
import time
from datetime import datetime

from core.config import LOG_DIR, BASE_DIR, FUSO_BRASIL, agora_br
from core.destinos import DESTINO_FLOWISP

logger = logging.getLogger(__name__)

# --- HISTÓRICO DE CHAMADOS (SQLite) ---
# O banco fica dentro de LOG_DIR de propósito: essa pasta já é montada como
# volume no docker-compose (./logs:/app/logs), então o histórico sobrevive a
# reinícios/rebuilds do container sem precisar mexer no compose.
HISTORICO_DB_PATH = os.path.join(LOG_DIR, "historico.db")

# Quanto uma conexão espera por outra que esteja escrevendo antes de levantar
# "database is locked". O padrão do sqlite3 é 5s, e três processos escrevem
# neste arquivo; o caso que importa é `salvar_chamado_historico()` logo depois
# de o chamado ser aberto no OTRS — desistir ali perde o registro de um chamado
# que existe. Zero `locked` medido até hoje, então isto é folga, não conserto.
_SQLITE_TIMEOUT_S = 30

# Colunas de status acrescentadas depois da criação original da tabela. Como já
# existe banco em produção com o schema antigo (4 colunas), a migração é feita
# com ALTER TABLE condicional a cada abertura de conexão - barato e idempotente.
_COLUNAS_STATUS = {
    "status_pai": "TEXT",          # "Aberto" / "Fechado" / "Desconhecido"
    "estado_pai": "TEXT",          # texto cru do OTRS, ex. "fechado com êxito"
    "status_filho": "TEXT",
    "estado_filho": "TEXT",
    "status_verificado_em": "TEXT",
    # O ID interno do chamado no OTRS, diferente do NÚMERO que o usuário vê.
    # Guardado porque o AgentTicketZoom aberto por `TicketNumber` não popula o
    # `TicketID` na URL, e módulos do OTRS que dependem dele (o assistente de
    # IA, por exemplo) abrem em modo genérico e ficam inúteis. Com o ID em mão,
    # a tela e o WhatsApp montam o link pelo caminho que funciona.
    "ticket_id_pai": "TEXT",
    "ticket_id_filho": "TEXT",
    # Onde o chamado nasceu (v1.67.0): vazio/NULL = OTRS, que é tudo o que
    # existia antes; "flowisp" = tarefa da Uai Telecom, com o UUID da tarefa
    # em `chamado_pai` e sem filho. É o que impede a consulta de status do
    # OTRS de procurar um UUID do FlowISP — e a tela de montar o link errado.
    "destino": "TEXT",
}

def _garantir_colunas(conn, tabela, colunas):
    """Acrescenta as colunas que faltam, em bancos criados por versões antigas.

    É toda a "migração" que este projeto precisa: um `ALTER TABLE ADD COLUMN`
    condicional, barato e idempotente, rodado a cada abertura de conexão. Não
    usamos Alembic de propósito — ele traz o SQLAlchemy junto e, no SQLite,
    resolve as limitações do ALTER **recriando a tabela**, que é exatamente o
    que não se pode fazer aqui: há dados de produção nela.

    Só sabe ACRESCENTAR coluna. Renomear, remover ou mudar tipo exigiria
    recriar a tabela — se um dia for inevitável, faça backup do .db antes e
    trate como operação manual, não como algo que roda sozinho no arranque.
    """
    existentes = {linha[1] for linha in conn.execute(f"PRAGMA table_info({tabela})")}
    for coluna, tipo in colunas.items():
        if coluna not in existentes:
            conn.execute(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {tipo}")
            logger.info(f"Migração: coluna '{coluna}' acrescentada em '{tabela}'.")

@contextlib.contextmanager
def _conexao_historico():
    """`with _conexao_historico() as conn:` — transação E fechamento.

    Até 16/10/2026 devolvia a conexão crua, e o `with` de quem chamava era o
    do próprio sqlite3, que só faz commit/rollback e NÃO fecha. Quem fechava
    era a contagem de referências do CPython ao sair da função — funciona,
    mas por acidente de implementação. Agora o fechamento é explícito, no
    `finally`, e cobre também a falha do CREATE/migração.

    O schema continua sendo conferido a CADA conexão, de propósito: custa
    ~0,13 ms (medido) e é o que faz um backup restaurado com o processo
    rodando ganhar as colunas que lhe faltam. Um cache "já migrei este
    caminho" quebraria justamente esse caso.
    """
    conn = sqlite3.connect(HISTORICO_DB_PATH, timeout=_SQLITE_TIMEOUT_S)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chamados (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                data_criacao TEXT NOT NULL,
                assunto TEXT NOT NULL,
                chamado_pai TEXT,
                chamado_filho TEXT
            )
        """)
        _garantir_colunas(conn, "chamados", _COLUNAS_STATUS)
        with conn:          # a TRANSAÇÃO: commit no fim, rollback na exceção
            yield conn
    finally:
        conn.close()        # o fechamento, que o `with conn` NÃO faz

def classificar_estado_otrs(texto_estado):
    """Converte o estado do OTRS (texto livre, configurável) em Aberto/Fechado.

    A lista de estados do Znuny é configurável por instalação, então em vez de
    depender do StateID numérico classificamos pelo texto. Só é considerado
    fechado o que claramente encerra o chamado; qualquer outra coisa (novo,
    aberto, pendente, ou um estado customizado desconhecido) conta como Aberto,
    que é o padrão seguro para uma tela de "o que ainda precisa de atenção".
    """
    t = (texto_estado or "").strip().lower()
    if not t:
        return "Desconhecido"
    # "agrupado" é como o Znuny em português traduz "merged": o chamado foi
    # juntado a outro e não recebe mais nada. Faltou aqui até a v1.64.0, e o
    # filho 2026110362000596 ficou "Aberto" no histórico de 03/11 a 06/11/2026.
    encerrados = ("fechado", "closed", "mesclado", "agrupado", "merged", "removido",
                  "removed", "cancelad")
    return "Fechado" if t.startswith(encerrados) else "Aberto"

def salvar_chamado_historico(assunto, chamado_pai, chamado_filho, destino=None):
    with _conexao_historico() as conn:
        conn.execute(
            "INSERT INTO chamados (data_criacao, assunto, chamado_pai, chamado_filho,"
            " status_pai, status_filho, destino) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (agora_br().strftime("%d/%m/%Y %H:%M:%S"), assunto, chamado_pai, chamado_filho,
             # Recém-criado no OTRS nasce aberto; a verificação real vem depois.
             "Aberto" if chamado_pai else None,
             "Aberto" if chamado_filho else None,
             destino),
        )

def listar_chamados_historico(limite=None, deslocamento=0):
    """Chamados do histórico, do mais recente para o mais antigo.

    Sem `limite`, devolve tudo — é o que `numeros_para_verificar()` precisa, e
    continua sendo o comportamento padrão. Com `limite`/`deslocamento`, o
    recorte é feito em SQL e não fatiando a lista depois: pedir a segunda
    página não pode custar ler o banco inteiro.

    A ordem é por `id DESC`, então uma inserção entre duas páginas empurra os
    registros para a frente e o item da fronteira pode repetir. Quem lê
    página a página precisa descartar repetido pelo par (chamado, data) —
    é o que a tela do Histórico faz.
    """
    sql = ("SELECT data_criacao, assunto, chamado_pai, chamado_filho, status_pai, estado_pai,"
           " status_filho, estado_filho, status_verificado_em,"
           " ticket_id_pai, ticket_id_filho, destino FROM chamados ORDER BY id DESC")
    parametros = ()
    if limite is not None:
        sql += " LIMIT ? OFFSET ?"
        parametros = (limite, deslocamento)
    elif deslocamento:
        # OFFSET sozinho é erro de sintaxe no SQLite; -1 é o "sem teto" dele.
        sql += " LIMIT -1 OFFSET ?"
        parametros = (deslocamento,)
    with _conexao_historico() as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.execute(sql, parametros)
        return [dict(row) for row in cursor.fetchall()]

def _momento_da_verificacao(reg):
    """O `status_verificado_em` do registro como datetime, ou None.

    None = nunca verificado OU carimbo ilegível; os dois vão para a frente da
    fila, que é a direção segura (no pior caso, consulta-se de novo).
    """
    try:
        return datetime.strptime(reg.get("status_verificado_em") or "",
                                 "%d/%m/%Y %H:%M:%S")
    except (ValueError, TypeError):
        return None


def numeros_para_verificar(somente_pendentes=True, maximo=None):
    """Números de chamado que precisam ter o status consultado no OTRS.

    Por padrão pula os que já constam como Fechado: chamado encerrado raramente
    reabre e cada consulta custa um carregamento de página no OTRS.

    A ORDEM é a de quem foi verificado há mais tempo (nunca verificado
    primeiro). Até 16/10/2026 era a do número, e com o teto por rodada
    (`OTRS_STATUS_MAX_POR_RODADA`) isso era starvation: com 30 chamados que
    seguem abertos, toda rodada consultava os mesmos 30, e do 31º em diante
    ninguém mais olhava.

    `maximo` corta SEM PARTIR REGISTRO, e isso não é capricho. O carimbo é
    por REGISTRO (pai e filho dividem um), então ordenar só por ele não
    bastava: com 31 abertos, o corte deixava de fora o maior número — um
    filho —, mas o pai dele era lido e carimbava o registro inteiro. Na
    rodada seguinte todos tinham o mesmo carimbo, o desempate cortava o
    MESMO filho, e assim para sempre. Pegando o registro inteiro ou nada,
    quem não entrou mantém o carimbo velho e passa à frente na próxima.

    **Filho aberto dispensa a consulta do pai** (v1.62.0): o filho nasce
    dividido do pai, então enquanto ele está aberto o pai também está. Só
    quando o filho consta Fechado — ou quando o estado dele não pôde ser lido —
    o pai volta a ser perguntado. Poupa um chamado por registro em cada rodada,
    e a parte que importa: só vale para `somente_pendentes`, porque pedir tudo
    é pedir tudo.

    Sem `maximo`, devolve tudo — `/saude` e a tela contam por aqui.
    """
    registros = []
    for reg in listar_chamados_historico():
        # Tarefa do FlowISP não é chamado do OTRS: perguntar por ela na busca
        # do OTRS devolveria "não encontrado" e a marcaria como Desconhecido.
        if (reg.get("destino") or "") == DESTINO_FLOWISP:
            continue
        nums = []
        # "Aberto" EXATO, e só com o número do filho presente: "Desconhecido"
        # (leitura que falhou) e vazio não provam nada sobre o pai.
        filho_aberto = (somente_pendentes
                        and bool((reg.get("chamado_filho") or "").strip())
                        and reg.get("status_filho") == "Aberto")
        for campo_num, campo_status in (("chamado_pai", "status_pai"), ("chamado_filho", "status_filho")):
            num = (reg.get(campo_num) or "").strip()
            if not num:
                continue
            if somente_pendentes and reg.get(campo_status) == "Fechado":
                continue
            if filho_aberto and campo_num == "chamado_pai":
                continue
            nums.append(num)
        if nums:
            registros.append((_momento_da_verificacao(reg), min(nums), nums))
    registros.sort(key=lambda r: (r[0] is not None, r[0] or datetime.min, r[1]))

    saida, vistos = [], set()
    for _, _, nums in registros:
        novos = [n for n in nums if n not in vistos]
        if not novos:
            continue
        if maximo is not None and saida and len(saida) + len(novos) > maximo:
            break
        saida.extend(novos)
        vistos.update(novos)
    return saida

def numeros_sem_ticket_id():
    """Números de chamado que ainda NÃO têm o `TicketID` interno gravado.

    Existe para a consulta de status escolher o caminho por chamado: quem já
    tem o ID pode ir pela busca CSV do OTRS, que é ~14x mais rápida (medido em
    14/10/2026: 0,28s contra ~4s do `AgentTicketZoom`) mas **não traz o ID**;
    quem não tem precisa da página, que é onde o `input[name="TicketID"]` está.

    Hoje isto costuma devolver conjunto vazio, e é esse o ponto: a coleta pela
    varredura vira caminho de EXCEÇÃO em vez de regra, sem deixar de existir.
    A convenção 7 depende dela — é a única coleta que alcança chamado que já
    existia antes de a criação passar a gravar o ID.

    Cobre os dois lados do par (pai e filho) de forma independente: um pode ter
    ID e o outro não, e nesse caso só o que falta paga a página.
    """
    faltando = set()
    for reg in listar_chamados_historico():
        for campo_num, campo_id in (("chamado_pai", "ticket_id_pai"),
                                    ("chamado_filho", "ticket_id_filho")):
            num = (reg.get(campo_num) or "").strip()
            if num and not (reg.get(campo_id) or "").strip():
                faltando.add(num)
    return faltando


# --- REGISTRO DAS NOTIFICAÇÕES DE WHATSAPP ---
# Até a v1.26.0 o resultado do envio existia só no arquivo de log, que
# rotaciona: não havia como responder "o supervisor de Patos foi avisado do
# chamado X?" sem caçar em log — e depois de 20 MB de rotação, nem isso.
# É a última coisa que acontece no fluxo e era a única sem rastro no banco.
#
# Tabela separada de propósito: são N destinatários por chamado, então não cabe
# como coluna em `chamados`.
# Coluna acrescentada depois que a tabela já rodava em produção, pelo mesmo
# mecanismo de `_COLUNAS_STATUS`/`_COLUNAS_AGENDAMENTOS`: `ALTER TABLE` condicional,
# nunca recriar a tabela (há dados reais aqui).
#
# Separa "o robô mandou o WhatsApp e chegou" de "alguém garantiu, por fora, que o
# supervisor soube". As duas apagam o alerta — só a primeira prova que o canal
# automático funcionou, e confundir as duas esconderia um Evolution quebrado atrás
# de uma fila de reconhecimentos manuais.
_COLUNAS_NOTIFICACOES = {
    "manual": "INTEGER DEFAULT 0",
}


@contextlib.contextmanager
def _conexao_notificacoes():
    """Ver `_conexao_historico`: transação e fechamento no mesmo `with`."""
    conn = sqlite3.connect(HISTORICO_DB_PATH, timeout=_SQLITE_TIMEOUT_S)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS notificacoes_enviadas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                enviado_em TEXT NOT NULL,
                chamado TEXT,
                cidade TEXT,
                regiao TEXT,
                destinatario TEXT,
                numero TEXT,
                com_anexo INTEGER DEFAULT 0,
                sucesso INTEGER DEFAULT 0,
                erro TEXT
            )
        """)
        _garantir_colunas(conn, "notificacoes_enviadas", _COLUNAS_NOTIFICACOES)
        with conn:          # a TRANSAÇÃO: commit no fim, rollback na exceção
            yield conn
    finally:
        conn.close()        # o fechamento, que o `with conn` NÃO faz

def reconhecer_chamado_sem_aviso(chamado, quem, motivo=""):
    """Registra que um chamado sem aviso automático foi resolvido POR FORA.

    O alerta de "chamado criado sem avisar ninguém" nasce de
    `chamados_sem_aviso()`, que agrupa por chamado e cobra `HAVING ok = 0`.
    Ele não é um sinalizador que alguém liga e desliga: é uma pergunta feita ao
    banco. Então a única forma honesta de apagá-lo é a mesma que o apagaria
    naturalmente — existir um aviso bem-sucedido para aquele chamado.

    É isso que esta função grava. Não é maquiagem: quando o Evolution está fora
    no instante da criação, o supervisor é avisado por telefone ou pessoalmente,
    e o sistema precisa de um jeito de saber disso. Sem essa porta, a alternativa
    real é o operador aprender a conviver com o painel vermelho — e um alarme a
    que as pessoas se acostumam deixou de ser alarme.

    Duas escolhas que sustentam o desenho:

    - **Grava linha nova, não apaga nem edita as que falharam.** As tentativas
      malsucedidas continuam no histórico, com o erro que as causou. Quem for
      investigar depois vê o que aconteceu E vê quem decidiu que estava
      resolvido — apagar deixaria só a segunda metade da história.
    - **`manual = 1` distingue do que o robô enviou.** `sucesso = 1` é o que
      apaga o alerta, mas sem essa coluna a auditoria não separaria "o WhatsApp
      saiu" de "alguém garantiu que o supervisor soube", e essas duas coisas não
      são iguais.
    """
    # O carimbo vai no formato de EXIBIÇÃO, igual ao de `registrar_notificacao`.
    # Não é estilo: `chamados_sem_aviso()` lê esta coluna com
    # `strptime("%d/%m/%Y %H:%M:%S")` e DESCARTA o que não casa (a guarda do
    # "carimbo ilegível"). Gravar em ISO aqui faria a linha ser ignorada em
    # silêncio — o reconhecimento pareceria ter funcionado e o alerta seguiria
    # aceso, que é o pior desfecho possível para esta função.
    with _conexao_notificacoes() as conn:
        conn.execute(
            "INSERT INTO notificacoes_enviadas (enviado_em, chamado, cidade, regiao,"
            " destinatario, numero, com_anexo, sucesso, erro, manual)"
            " VALUES (?, ?, ?, ?, ?, ?, 0, 1, ?, 1)",
            (agora_br().strftime("%d/%m/%Y %H:%M:%S"), str(chamado), None, None,
             f"reconhecido por {quem}", None, (motivo or "").strip() or None),
        )


def registrar_notificacao(chamado, cidade, regiao, destinatario, numero,
                          sucesso, com_anexo=False, erro=None):
    """Grava o resultado de UMA tentativa de notificação. Nunca levanta exceção.

    O WhatsApp é best-effort de ponta a ponta, e isso vale para o registro
    também: o chamado já foi criado com sucesso antes desta chamada, e uma
    falha ao gravar a auditoria não pode reverter esse resultado.
    """
    try:
        with _conexao_notificacoes() as conn:
            conn.execute(
                "INSERT INTO notificacoes_enviadas (enviado_em, chamado, cidade, regiao,"
                " destinatario, numero, com_anexo, sucesso, erro)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (agora_br().strftime("%d/%m/%Y %H:%M:%S"), chamado, cidade, regiao,
                 destinatario, numero, int(bool(com_anexo)), int(bool(sucesso)),
                 (erro or None)),
            )
    except Exception:
        logger.exception("Falha ao registrar a notificação (envio não foi afetado)")

def listar_notificacoes(chamado=None, limite=200):
    """Notificações enviadas, da mais recente para a mais antiga."""
    with _conexao_notificacoes() as conn:
        conn.row_factory = sqlite3.Row
        if chamado:
            cursor = conn.execute(
                "SELECT * FROM notificacoes_enviadas WHERE chamado = ?"
                " ORDER BY id DESC LIMIT ?", (chamado, limite))
        else:
            cursor = conn.execute(
                "SELECT * FROM notificacoes_enviadas ORDER BY id DESC LIMIT ?", (limite,))
        return [dict(linha) for linha in cursor.fetchall()]

def resumo_de_notificacoes(numeros):
    """Mapa {chamado: {"ok": n, "falhas": n}} para os chamados informados.

    Serve a tela do Histórico, que precisa disso para uma coluna — sem o mapa,
    seria uma consulta por linha exibida.
    """
    if not numeros:
        return {}
    marcadores = ",".join("?" * len(numeros))
    with _conexao_notificacoes() as conn:
        cursor = conn.execute(
            f"SELECT chamado, SUM(sucesso) AS ok, COUNT(*) - SUM(sucesso) AS falhas"
            f" FROM notificacoes_enviadas WHERE chamado IN ({marcadores})"
            f" GROUP BY chamado", tuple(numeros))
        return {linha[0]: {"ok": linha[1] or 0, "falhas": linha[2] or 0}
                for linha in cursor.fetchall()}

def chamados_sem_aviso(desde):
    """Chamados criados que NÃO avisaram NINGUÉM, desde `desde`.

    "Nenhum destinatário" é o recorte de propósito, e não "houve alguma
    falha": quando um número falha e os outros recebem, alguém soube da obra —
    o registro por destinatário existe justamente para isso e a tela do
    Histórico já mostra. Alarme só quando a informação não chegou a ninguém.

    A janela é filtrada em Python porque `enviado_em` é gravado no formato de
    EXIBIÇÃO (`%d/%m/%Y %H:%M:%S`); comparar como texto daria errado
    ("31/07" > "04/08"). São dezenas de linhas por mês, não milhares.

    Devolve `[{chamado, quando, destinatarios, erro}]`, do mais recente para o
    mais antigo.
    """
    with _conexao_notificacoes() as conn:
        cursor = conn.execute(
            "SELECT chamado, MAX(enviado_em) AS quando, COUNT(*) AS tentativas,"
            " SUM(sucesso) AS ok, MAX(erro) AS erro"
            " FROM notificacoes_enviadas WHERE chamado IS NOT NULL"
            " GROUP BY chamado HAVING ok = 0"
        )
        candidatos = cursor.fetchall()

    sem_aviso = []
    for chamado, quando_txt, tentativas, _ok, erro in candidatos:
        try:
            quando = datetime.strptime(quando_txt, "%d/%m/%Y %H:%M:%S").replace(
                tzinfo=FUSO_BRASIL)
        except (TypeError, ValueError):
            # Carimbo ilegível não vira alarme: um registro corrompido não pode
            # acender um 503 que ninguém consegue apagar.
            continue
        if quando >= desde:
            sem_aviso.append({
                "chamado": chamado, "quando": quando,
                "destinatarios": tentativas, "erro": (erro or "").strip(),
            })
    # `chamado` desempata: dois registros no mesmo segundo trocavam de "último"
    # ao acaso, e o cooldown compara justamente o último.
    sem_aviso.sort(key=lambda r: (r["quando"], r["chamado"]), reverse=True)
    return sem_aviso

def verificacao_mais_recente():
    """Quando o status foi consultado no OTRS pela última vez (ou None).

    Derivado do próprio histórico — não há estado novo guardado em lugar
    nenhum. O carimbo é gravado no formato de EXIBIÇÃO (`%d/%m/%Y %H:%M:%S`),
    então comparar como texto daria errado ("31/07" > "04/08"); é preciso
    converter linha a linha. São dezenas de registros, não milhares.
    """
    with _conexao_historico() as conn:
        carimbos = [
            linha[0] for linha in conn.execute(
                "SELECT status_verificado_em FROM chamados WHERE status_verificado_em IS NOT NULL"
            )
        ]
    momentos = []
    for texto in carimbos:
        try:
            momentos.append(
                datetime.strptime(texto, "%d/%m/%Y %H:%M:%S").replace(tzinfo=FUSO_BRASIL)
            )
        except (ValueError, TypeError):
            continue   # carimbo de versão antiga ou corrompido não invalida o resto
    return max(momentos) if momentos else None

def atualizar_status_no_historico(mapa_estados):
    """Grava os estados consultados. `mapa_estados` = {numero_chamado: texto_estado}."""
    if not mapa_estados:
        return 0
    carimbo = agora_br().strftime("%d/%m/%Y %H:%M:%S")
    alterados = 0
    with _conexao_historico() as conn:
        for numero, texto_estado in mapa_estados.items():
            simples = classificar_estado_otrs(texto_estado)
            for campo_num, campo_status, campo_estado in (
                ("chamado_pai", "status_pai", "estado_pai"),
                ("chamado_filho", "status_filho", "estado_filho"),
            ):
                cur = conn.execute(
                    f"UPDATE chamados SET {campo_status} = ?, {campo_estado} = ?,"
                    f" status_verificado_em = ? WHERE {campo_num} = ?",
                    (simples, texto_estado, carimbo, numero),
                )
                alterados += cur.rowcount
    return alterados

def registrar_ticket_ids(mapa_ids):
    """Grava o TicketID interno de cada chamado. `mapa_ids` = {numero: ticket_id}.

    **Só preenche o que está vazio.** O TicketID é chave primária no OTRS e
    portanto imutável: uma vez conhecido, reescrevê-lo a cada varredura de
    status (de 6 em 6 horas, sobre todos os chamados abertos) seria escrita à
    toa num banco que três processos compartilham. O `IS NULL OR = ''` também
    torna a função idempotente, que é o que permite chamá-la sem verificar
    antes se o valor já é conhecido.

    Devolve quantos registros foram efetivamente preenchidos.
    """
    if not mapa_ids:
        return 0
    preenchidos = 0
    with _conexao_historico() as conn:
        for numero, ticket_id in mapa_ids.items():
            ticket_id = str(ticket_id or "").strip()
            if not ticket_id or not str(numero or "").strip():
                continue
            for campo_num, campo_id in (
                ("chamado_pai", "ticket_id_pai"),
                ("chamado_filho", "ticket_id_filho"),
            ):
                cur = conn.execute(
                    f"UPDATE chamados SET {campo_id} = ?"
                    f" WHERE {campo_num} = ? AND ({campo_id} IS NULL OR {campo_id} = '')",
                    (ticket_id, numero),
                )
                preenchidos += cur.rowcount
    if preenchidos:
        logger.info(f"[ticket_id] {preenchidos} registro(s) preenchido(s).")
    return preenchidos

# --- AGENDAMENTO DE CHAMADOS ---
# A notificação da troca chega com dias de antecedência, mas o chamado só faz
# sentido perto da obra. Aqui ficam a persistência do agendamento e a execução
# de um agendamento já gravado. Mora no MESMO banco do histórico (logs/, que é
# o diretório do bind mount e portanto sobrevive a restart do container).
#
# `_conexao_agendamentos()` é separada de `_conexao_historico()` de propósito:
# são tabelas independentes e não vale a pena mexer numa função que já roda em
# produção com dados reais. As duas abrem o mesmo arquivo .db, o que o SQLite
# resolve sem problema.
AGENDAMENTOS_ANEXOS_DIR = os.path.join(BASE_DIR, "agendamentos_anexos")

# Diretório PRÓPRIO, fora de temp_uploads/: aquele é varrido a cada 24h
# (limpar_uploads_antigos) e um agendamento para daqui a 10 dias perderia a
# foto da localização - exatamente o bug que a v1.14.0 corrigiu, ressuscitado
# por outro caminho. Aqui os anexos só somem quando o agendamento termina.
AG_PENDENTE = "pendente"
AG_EXECUTANDO = "executando"    # reivindicado por alguém; ninguém mais pega
AG_EXECUTADO = "executado"
AG_ERRO = "erro"
AG_CANCELADO = "cancelado"
AG_REVISAO = "revisao"          # venceu depois da obra: não executa sozinho
AG_STATUS_ABERTOS = (AG_PENDENTE, AG_REVISAO, AG_EXECUTANDO)

# Colunas acrescentadas DEPOIS da criação original da tabela, no mesmo esquema
# usado por `_COLUNAS_STATUS` em `chamados`. Sem isto, um banco já existente
# (como o de produção) manteria o schema antigo em silêncio e o app quebraria
# no primeiro INSERT com a coluna nova.
_COLUNAS_AGENDAMENTOS = {
    # Última mensagem do robô, para uma tela acompanhar os ~70s de execução
    # sem manter conexão aberta. É sobrescrita a cada passo, não acumulada:
    # quem quer o histórico completo tem o arquivo de log.
    "progresso": "TEXT",
    "progresso_em": "TEXT",     # quando a última mensagem chegou
    "iniciado_em": "TEXT",      # quando a execução de fato começou
    # "agendado" (criado para uma data) x "imediato" (entrou na fila agora).
    # Só muda como a interface apresenta - o executor trata os dois igual.
    # NULL só aparece em registro gravado ANTES desta mudança, quando o INSERT não
    # gravava nada e "agendado" era constante morta; `_linha_agendamento()` o
    # lê como "agendado", que é o que ele sempre significou.
    "origem": "TEXT",
    # "troca_postes" | "notificacao" | "mutirao" (v1.45.0). Decide o SERVIÇO e o
    # SLA de pai e filho no OTRS, e quais campos o corpo do chamado traz.
    # VAZIO significa troca de postes: é o que os registros anteriores a esta
    # versão são, e o padrão precisa preservá-los sem migração de dados.
    "tipo_servico": "TEXT",
    # Quem (nome de usuário do LOGIN) criou o agendamento, v1.61.0. NULL em tudo
    # o que foi gravado antes, e em quem entra por fora do proxy (a API direta,
    # o CLI): "não sei" é um valor honesto, e a tela simplesmente não o mostra.
    "criado_por": "TEXT",
}

AG_ORIGEM_AGENDADO = "agendado"
AG_ORIGEM_IMEDIATO = "imediato"


def _linha_agendamento(linha):
    """Vira `dict` a linha do banco, normalizando `origem`.

    MIGRAÇÃO SEM REESCREVER LINHA: até esta mudança só `enfileirar_execucao()`
    carimbava `origem`, e o agendamento comum ficava com NULL — que sempre
    SIGNIFICOU "agendado", só nunca foi escrito. Agora o INSERT grava
    `AG_ORIGEM_AGENDADO`, e os registros antigos (há dezenas em produção)
    continuam com NULL.

    Normalizar na LEITURA, e não com um UPDATE de migração, é o que faz os dois
    formatos ficarem indistinguíveis para todo mundo que consome — a API, a
    tela e qualquer consulta — sem tocar em dado de produção e sem inventar
    migração de DADOS, que o projeto faz à mão (o automático só ACRESCENTA
    coluna). Quem quiser o valor cru continua tendo o SQL.
    """
    ag = dict(linha)
    if not ag.get("origem"):
        ag["origem"] = AG_ORIGEM_AGENDADO
    return ag

@contextlib.contextmanager
def _conexao_agendamentos():
    """Ver `_conexao_historico`: transação e fechamento no mesmo `with`."""
    conn = sqlite3.connect(HISTORICO_DB_PATH, timeout=_SQLITE_TIMEOUT_S)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS agendamentos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                criado_em TEXT NOT NULL,
                executar_em TEXT NOT NULL,
                status TEXT NOT NULL,
                dados_json TEXT NOT NULL,
                arquivos_json TEXT,
                enviar_whats INTEGER DEFAULT 0,
                data_obra TEXT,
                tentativas INTEGER DEFAULT 0,
                ultimo_erro TEXT,
                executado_em TEXT,
                chamado_pai TEXT,
                chamado_filho TEXT
            )
        """)
        _garantir_colunas(conn, "agendamentos", _COLUNAS_AGENDAMENTOS)
        with conn:          # a TRANSAÇÃO: commit no fim, rollback na exceção
            yield conn
    finally:
        conn.close()        # o fechamento, que o `with conn` NÃO faz

def _iso_br(dt):
    """Carimbo ISO-8601 com offset fixo -03:00, ordenável como texto.

    O histórico grava "DD/MM/YYYY HH:MM:SS", que é formato de exibição e não
    serve para comparar/ordenar. Como o offset é sempre o mesmo, comparação
    lexicográfica de string equivale a comparação cronológica.
    """
    return dt.astimezone(FUSO_BRASIL).isoformat(timespec="seconds")

def criar_agendamento(executar_em, dados, arquivos, enviar_whats, data_obra, criado_por=None):
    """Grava um agendamento pendente. Devolve o id criado.

    Os anexos são MOVIDOS de temp_uploads/ para agendamentos_anexos/ - se
    ficassem no temporário, a varredura de 24h os apagaria antes da hora.
    """
    os.makedirs(AGENDAMENTOS_ANEXOS_DIR, exist_ok=True)
    guardados = []
    for origem in (arquivos or []):
        try:
            destino = os.path.join(AGENDAMENTOS_ANEXOS_DIR, os.path.basename(origem))
            os.replace(origem, destino)   # mesmo filesystem (ambos sob BASE_DIR)
            guardados.append(destino)
        except OSError as e:
            logger.warning(f"Não consegui guardar o anexo {origem} do agendamento: {e}")

    dados_sem_arquivos = {k: v for k, v in dados.items() if k != "arquivos"}
    # Sai do próprio `dados` em vez de virar parâmetro: o tipo já viaja no
    # `dados_json` (é o que o robô lê), e a coluna existe para a tela filtrar e
    # exibir sem desempacotar JSON. Derivar evita que os dois discordem.
    tipo_servico = (dados.get("tipo_servico") or "").strip() or None
    with _conexao_agendamentos() as conn:
        # `origem` gravada aqui, e não deixada NULL: quem entra por
        # `enfileirar_execucao()` sobrescreve com `AG_ORIGEM_IMEDIATO` logo em
        # seguida. Antes desta mudança `AG_ORIGEM_AGENDADO` era constante morta e
        # a coluna prometia um vocabulário de dois valores enquanto usava um só;
        # NULL passou a existir apenas no que foi gravado antes disso, e
        # `_linha_agendamento()` o traduz na leitura.
        cur = conn.execute(
            "INSERT INTO agendamentos (criado_em, executar_em, status, dados_json,"
            " arquivos_json, enviar_whats, data_obra, tipo_servico, origem, criado_por)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (_iso_br(agora_br()), _iso_br(executar_em), AG_PENDENTE,
             json.dumps(dados_sem_arquivos, ensure_ascii=False),
             json.dumps(guardados, ensure_ascii=False), 1 if enviar_whats else 0,
             data_obra, tipo_servico, AG_ORIGEM_AGENDADO, criado_por),
        )
        novo_id = cur.lastrowid
    logger.info(
        f"Agendamento #{novo_id} criado para {executar_em.strftime('%d/%m/%Y %H:%M')} "
        f"({dados.get('cidade')}/{dados.get('empresa')}, obra em {data_obra}, "
        f"{len(guardados)} anexo(s))"
    )
    return novo_id

def listar_agendamentos(somente_abertos=False):
    with _conexao_agendamentos() as conn:
        conn.row_factory = sqlite3.Row
        sql = "SELECT * FROM agendamentos"
        if somente_abertos:
            marcadores = ",".join("?" * len(AG_STATUS_ABERTOS))
            sql += f" WHERE status IN ({marcadores})"
        # `id` como segundo critério: itens enfileirados no mesmo segundo têm
        # `executar_em` idêntico, e sem desempate a ordem da fila variaria
        # entre consultas — a tela mostraria a fila embaralhando sozinha.
        sql += " ORDER BY executar_em ASC, id ASC"
        cur = conn.execute(sql, AG_STATUS_ABERTOS if somente_abertos else ())
        return [_linha_agendamento(r) for r in cur.fetchall()]

def agendamentos_com_erro(desde, agora=None):
    """Agendamentos que falharam e sobre os quais AINDA dá para agir.

    Existe para o `/saude` — falha de execução era o ponto cego mais grave:
    o chamado NÃO foi aberto e o erro ficava só aqui, esperando alguém abrir a
    tela e notar.

    São DOIS critérios, em OR, porque um alarme vale enquanto ainda houver o
    que fazer:

    - **falhou agora há pouco** (`executado_em >= desde`). Pega a falha do dia
      mesmo quando a obra já passou e não resta nada a fazer: é o aviso de
      "aconteceu agora, veja". Filtra por `executado_em`, quando a tentativa
      TERMINOU, e não por `executar_em`, quando ela estava prevista — um
      agendamento de semana passada que falhou hoje é notícia de hoje.
    - **a obra ainda não ocorreu**. Enquanto ela está no futuro o chamado
      PRECISA ser aberto, e a idade da falha não muda isso. Sem este braço o
      alarme calava 24h depois e ficava mudo justamente enquanto a obra se
      aproximava: foi o que houve com o #124 em produção, que falhou em
      06/10/2026 com obra marcada para 09/10 e não gerou aviso nenhum no dia
      08 — a véspera.

    **Data da obra ILEGÍVEL não entra pelo segundo braço**, e aqui o critério
    diverge de propósito do `agendamentos_a_executar()`: lá o desempate é
    executar, porque é ação única e foi o que o operador pediu ao agendar;
    aqui seria um 503 que nunca se apaga, que é como um monitor deixa de ser
    lido. Sem data legível vale só a janela.

    O segundo braço é filtrado em Python, não em SQL, porque `data_obra` é
    texto 'DD/MM/YYYY' — comparar isso no SQLite exigiria fatiar a string em
    três pedaços e remontar, que quebra calado no registro malformado. `erro`
    é estado terminal e raro (6 de 148 em produção), então ler as linhas e
    filtrar aqui custa nada.
    """
    agora = agora or agora_br()
    limite = _iso_br(desde)
    with _conexao_agendamentos() as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.execute(
            "SELECT * FROM agendamentos WHERE status = ? ORDER BY executado_em DESC, id DESC",
            (AG_ERRO,),
        )
        linhas = [_linha_agendamento(r) for r in cur.fetchall()]

    noticia = []
    for ag in linhas:
        executado_em = ag.get("executado_em")
        # Comparação de STRING ISO-8601, como era no SQL: todos os carimbos
        # saem de `_iso_br()`, mesmo offset, então a ordem lexicográfica é a
        # cronológica.
        recente = bool(executado_em) and executado_em >= limite
        fim_da_obra = _fim_do_dia_obra(ag.get("data_obra"))
        obra_por_vir = fim_da_obra is not None and agora <= fim_da_obra
        if recente or obra_por_vir:
            noticia.append(ag)
    return noticia

def obter_agendamento(ag_id):
    with _conexao_agendamentos() as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.execute("SELECT * FROM agendamentos WHERE id = ?", (ag_id,))
        linha = cur.fetchone()
        return _linha_agendamento(linha) if linha else None

def atualizar_datahora_agendamento(ag_id, novo_dt):
    """Reagenda. Só mexe no que ainda não começou — ver `AG_STATUS_EDITAVEIS`.

    Nunca alcança `executando`: devolver aquele status para `pendente` faria o
    executor reivindicar de novo e abrir um segundo chamado igual.
    """
    marcadores = ",".join("?" * len(AG_STATUS_EDITAVEIS))
    with _conexao_agendamentos() as conn:
        cur = conn.execute(
            f"UPDATE agendamentos SET executar_em = ?, status = ? WHERE id = ?"
            f" AND status IN ({marcadores})",
            (_iso_br(novo_dt), AG_PENDENTE, ag_id, *AG_STATUS_EDITAVEIS),
        )
        return cur.rowcount > 0

# Status que o operador ainda pode ALTERAR (cancelar ou remarcar). Note que
# `executando` NÃO está aqui, e isso é essencial:
#
# - cancelar em voo apagaria os anexos que a notificação de WhatsApp ainda vai
#   usar, e o `_finalizar_agendamento` sobrescreveria o "cancelado" ao terminar;
#   o operador acharia que cancelou enquanto um chamado nascia no OTRS.
# - remarcar em voo é pior: devolveria o status para `pendente`, e o executor
#   poderia reivindicar de novo e rodar um SEGUNDO robô sobre os mesmos dados —
#   exatamente o chamado duplicado que a reivindicação atômica impede.
#
# Uma execução em voo não tem como ser desfeita: o chamado já está sendo criado
# do outro lado.
AG_STATUS_EDITAVEIS = (AG_PENDENTE, AG_REVISAO)

# Cancelar é mais permissivo que remarcar/antecipar, e por isso tem guard
# PRÓPRIO em vez de reusar AG_STATUS_EDITAVEIS: um agendamento com `erro` já
# TERMINOU — `executar_agendamento()` só marca AG_ERRO depois que a tentativa
# acabou, nunca durante. Não existe execução em voo para duplicar.
#
# O que teria sido perigoso era alcançar isso por AG_STATUS_EDITAVEIS: aquele
# guard também protege `atualizar_datahora_agendamento()` e
# `antecipar_agendamento()`, que devolvem o status para `pendente` — e um erro
# que aconteceu DEPOIS de criar o chamado pai (`chamado_pai` preenchido mesmo
# com status=erro) reivindicado de novo abriria um SEGUNDO pai para a mesma
# solicitação. Cancelar não tem esse risco: só marca `cancelado`, nunca
# devolve para a fila.
#
# Sem isto, um agendamento que falhasse (cidade não cadastrada, por exemplo)
# ficava travado para sempre: sem ação nenhuma disponível na tela, e contando
# para o alerta de "chamado não aberto" até a janela de 24h expirar sozinha.
AG_STATUS_CANCELAVEIS = AG_STATUS_EDITAVEIS + (AG_ERRO,)

def cancelar_agendamento(ag_id):
    marcadores = ",".join("?" * len(AG_STATUS_CANCELAVEIS))
    with _conexao_agendamentos() as conn:
        cur = conn.execute(
            f"UPDATE agendamentos SET status = ? WHERE id = ? AND status IN ({marcadores})",
            (AG_CANCELADO, ag_id, *AG_STATUS_CANCELAVEIS),
        )
        cancelou = cur.rowcount > 0
    if cancelou:
        _remover_anexos_agendamento(ag_id)
        logger.info(f"Agendamento #{ag_id} cancelado.")
    return cancelou

# Reabrir tem guard PRÓPRIO pela mesma razão que cancelar — e carrega um risco
# a mais que ele não tem.
#
# IGUAL a cancelar: um `erro` já TERMINOU (`executar_agendamento()` só marca
# AG_ERRO depois que a tentativa acabou, nunca durante), então não existe
# execução em voo para duplicar.
#
# DIFERENTE de cancelar: reabrir DEVOLVE o registro para a fila, que é
# exatamente o caminho perigoso descrito no comentário de
# `AG_STATUS_CANCELAVEIS` — se o chamado PAI já tinha nascido quando a
# execução falhou (`chamado_pai` preenchido mesmo com status `erro`),
# reivindicar de novo abriria um SEGUNDO pai para a mesma solicitação. Chamado
# duplicado não tem desfazer.
#
# Por isso "sem chamado pai" é condição do próprio UPDATE, não um `if` lido
# antes: entre a leitura e a escrita o executor pode ter mexido na linha. É a
# mesma estratégia atômica de `reivindicar_agendamento()`.
#
# Os ANEXOS sobrevivem ao erro e por isso reabrir não perde a foto da
# localização: `_remover_anexos_agendamento()` só roda no sucesso e no
# cancelamento, e `agendamentos_anexos/` não é varrido pelas 24h de
# `temp_uploads/`.
AG_STATUS_REABRIVEIS = (AG_ERRO,)

def reabrir_agendamento(ag_id, executar_em=None):
    """Devolve para a fila um agendamento que falhou. True se conseguiu.

    `executar_em` vazio é "abrir agora": vira `agora_br()`, igual ao
    `antecipar_agendamento()`. Com valor, é o operador escolhendo a hora.

    Recusa — devolvendo False, sem levantar — quando o registro não está em
    `erro` ou quando já tem `chamado_pai`. Quem chama distingue os dois casos
    relendo o registro; o que importa aqui é a recusa ser atômica.

    NÃO limpa `ultimo_erro` nem zera `tentativas`: os dois são o histórico da
    tentativa anterior, e `_finalizar_agendamento()` sobrescreve ambos na
    próxima (ele grava o erro novo e faz `tentativas + 1`). Zerar aqui
    esconderia que este agendamento já falhou antes.
    """
    quando = executar_em or agora_br()
    marcadores = ",".join("?" * len(AG_STATUS_REABRIVEIS))
    with _conexao_agendamentos() as conn:
        cur = conn.execute(
            f"UPDATE agendamentos SET executar_em = ?, status = ? WHERE id = ?"
            f" AND status IN ({marcadores})"
            " AND (chamado_pai IS NULL OR chamado_pai = '')",
            (_iso_br(quando), AG_PENDENTE, ag_id, *AG_STATUS_REABRIVEIS),
        )
        reabriu = cur.rowcount > 0
    if reabriu:
        logger.info(f"Agendamento #{ag_id} reaberto para {_iso_br(quando)}.")
    return reabriu

def _finalizar_agendamento(ag_id, status, chamado_pai=None, chamado_filho=None, erro=None):
    """Encerra o agendamento. NUNCA sobrescreve um que já saiu como EXECUTADO.

    Era a única das dez transições sem cláusula de guarda, e a falta dela não
    era teórica. Em `executar_agendamento()` o caminho de sucesso grava
    AG_EXECUTADO e SÓ DEPOIS chama `_remover_anexos_agendamento()` e `avisar()`
    — as duas tocam disco e banco. Qualquer exceção dali em diante caía no
    `except` externo, que chama `_encerrar_como_erro()` e reescrevia o registro
    como AG_ERRO.

    O estrago: um par de chamados criado COM SUCESSO no OTRS passava a constar
    como falha. Isso acende o 503, dispara o WhatsApp de "execução falhou" e
    convida alguém a mandar executar de novo — abrindo um SEGUNDO par real. É o
    mesmo desfecho que `reivindicar_agendamento()` existe para impedir,
    entrando por outra porta.

    A guarda é `status != AG_EXECUTADO`, e não `status = AG_EXECUTANDO`, de
    propósito: a estrita descreveria melhor a intenção, mas nove testes usam
    esta função como atalho para montar estado a partir de `pendente`, e
    quebrá-los custaria mais do que compra. Esta versão fecha o caminho que
    causa perda de informação — sobrescrever sucesso — e deixa o resto como
    está.

    Devolve True se a linha foi mesmo alterada. Os chamadores atuais ignoram,
    mas quem precisar distinguir "encerrei" de "já estava encerrado" tem como.
    """
    with _conexao_agendamentos() as conn:
        cur = conn.execute(
            "UPDATE agendamentos SET status = ?, executado_em = ?, chamado_pai = ?,"
            " chamado_filho = ?, ultimo_erro = ?, tentativas = tentativas + 1"
            " WHERE id = ? AND status != ?",
            (status, _iso_br(agora_br()), chamado_pai, chamado_filho, erro,
             ag_id, AG_EXECUTADO),
        )
        if not cur.rowcount:
            logger.warning(
                f"[agendamento #{ag_id}] tentativa de encerrar como {status!r} foi "
                f"ignorada: o registro já está como {AG_EXECUTADO!r}."
            )
        return bool(cur.rowcount)

def anotar_ultimo_erro(ag_id, texto):
    """Reescreve o `ultimo_erro` de um agendamento PENDENTE e nada mais.

    Existe para a retentativa de login: o erro é gravado primeiro com o motivo
    honesto, e só depois de a reabertura dar certo ele ganha o "nova tentativa
    em N min". Gravar a promessa antes deixava a tela dizendo que ia tentar de
    novo quando a reabertura tinha falhado e o agendamento seguia em erro.
    """
    with _conexao_agendamentos() as conn:
        cur = conn.execute(
            "UPDATE agendamentos SET ultimo_erro = ? WHERE id = ? AND status = ?",
            (texto, ag_id, AG_PENDENTE))
        return bool(cur.rowcount)

def _remover_anexos_agendamento(ag_id):
    """Apaga os arquivos de um agendamento encerrado (executado/cancelado)."""
    ag = obter_agendamento(ag_id)
    if not ag:
        return
    for caminho in json.loads(ag.get("arquivos_json") or "[]"):
        try:
            if os.path.isfile(caminho):
                os.remove(caminho)
        except OSError:
            pass

def _fim_do_dia_obra(data_obra_txt):
    """Último instante da data da obra ('DD/MM/YYYY'). None se não der para ler."""
    try:
        d = datetime.strptime(data_obra_txt, "%d/%m/%Y").date()
    except (ValueError, TypeError):
        return None
    return datetime.combine(d, datetime.max.time()).replace(tzinfo=FUSO_BRASIL)

def agendamentos_a_executar(agora=None):
    """Separa os vencidos em (executar, revisar), aplicando a política de atraso.

    O bot pode estar parado na hora marcada (container reiniciado, servidor
    desligado), então na volta é preciso decidir o que fazer com o que passou:

    - venceu mas a OBRA ainda não passou -> executa, registrando o atraso. O
      chamado continua útil para a equipe de campo.
    - venceu e a obra JÁ passou -> não executa sozinho; vira "pendente de
      revisão". Abrir chamado de troca de poste para obra que já aconteceu
      gera trabalho inútil na fila da equipe, o que é pior que não abrir.

    Quando a data da obra não é legível, o critério de desempate é executar -
    é o comportamento que o operador pediu ao agendar.
    """
    agora = agora or agora_br()
    executar, revisar = [], []
    for ag in listar_agendamentos(somente_abertos=True):
        if ag["status"] != AG_PENDENTE:
            continue  # já está em revisão, aguardando decisão humana
        try:
            if datetime.fromisoformat(ag["executar_em"]) > agora:
                continue  # ainda não chegou a hora
        except (ValueError, TypeError):
            logger.warning(f"Agendamento #{ag['id']} com executar_em inválido; mandando para revisão.")
            revisar.append(ag)
            continue
        limite = _fim_do_dia_obra(ag.get("data_obra"))
        (revisar if (limite and agora > limite) else executar).append(ag)
    return executar, revisar

def enfileirar_execucao(dados, arquivos=None, enviar_whats=False, data_obra=None, criado_por=None):
    """Põe uma execução na fila para rodar assim que possível.

    Não existe fila separada: é um agendamento com `executar_em` = agora. Quem
    consome continua sendo o executor — um robô por vez, serializado pela
    reivindicação atômica e pela trava de automação. Reaproveitar o mecanismo
    que já existe (e já tem teste contra chamado duplicado) é mais seguro do
    que inventar uma segunda fila com as mesmas armadilhas.
    """
    ag_id = criar_agendamento(agora_br(), dados, arquivos or [], enviar_whats,
                              data_obra or dados.get("data"), criado_por=criado_por)
    with _conexao_agendamentos() as conn:
        conn.execute("UPDATE agendamentos SET origem = ? WHERE id = ?",
                     (AG_ORIGEM_IMEDIATO, ag_id))
    return ag_id

def antecipar_agendamento(ag_id):
    """Traz um agendamento para a fila agora ("criar agora"). True se conseguiu.

    Só alcança `AG_STATUS_EDITAVEIS`: antecipar o que já está `executando` não
    faz sentido (o robô está nele) e devolver o status para `pendente` faria o
    executor reivindicar de novo, abrindo um segundo chamado igual.

    Note que isto NÃO executa nada — só muda a hora marcada. Quem executa é
    sempre o executor, um robô por vez.
    """
    marcadores = ",".join("?" * len(AG_STATUS_EDITAVEIS))
    with _conexao_agendamentos() as conn:
        cur = conn.execute(
            f"UPDATE agendamentos SET executar_em = ?, status = ? WHERE id = ?"
            f" AND status IN ({marcadores})",
            (_iso_br(agora_br()), AG_PENDENTE, ag_id, *AG_STATUS_EDITAVEIS),
        )
        antecipou = cur.rowcount > 0
    if antecipou:
        logger.info(f"Agendamento #{ag_id} antecipado para execução imediata.")
    return antecipou

def posicao_na_fila(ag_id):
    """Quantos ainda serão executados antes deste. 0 = é o próximo (ou já saiu).

    Conta só o que está pendente e já venceu — agendamento para semana que vem
    não está "na frente" de ninguém. Quem está `executando` conta como 1.
    """
    agora = _iso_br(agora_br())
    with _conexao_agendamentos() as conn:
        alvo = conn.execute("SELECT executar_em, status FROM agendamentos WHERE id = ?",
                            (ag_id,)).fetchone()
        if not alvo or alvo[1] != AG_PENDENTE:
            return 0
        # Desempate pelo `id` quando o `executar_em` empata: vários pedidos no
        # mesmo segundo recebem carimbo idêntico (o ISO tem precisão de
        # segundos), e sem isso três itens na fila reportariam posição 0 cada.
        # O id é a ordem de inserção — critério estável e já disponível.
        (adiante,) = conn.execute(
            "SELECT count(*) FROM agendamentos WHERE"
            " (status = ? AND executar_em <= ?"
            "  AND (executar_em < ? OR (executar_em = ? AND id < ?)))"
            " OR status = ?",
            (AG_PENDENTE, agora, alvo[0], alvo[0], ag_id, AG_EXECUTANDO),
        ).fetchone()
    return adiante

def registrar_progresso(ag_id, mensagem):
    """Guarda a última mensagem do robô, para uma tela acompanhar a execução.

    Sobrescreve em vez de acumular: a tela quer saber onde está agora, e o
    histórico completo já existe no arquivo de log. Nunca levanta exceção —
    falhar ao gravar progresso não pode derrubar uma execução em andamento.
    """
    try:
        with _conexao_agendamentos() as conn:
            conn.execute(
                "UPDATE agendamentos SET progresso = ?, progresso_em = ? WHERE id = ?",
                (str(mensagem)[:500], _iso_br(agora_br()), ag_id),
            )
    except Exception:
        logger.debug(f"não consegui gravar progresso do agendamento #{ag_id}", exc_info=True)

def reivindicar_agendamento(ag_id):
    """Marca como 'executando' e devolve True só para quem conseguiu primeiro.

    Sem isso haveria janela para chamado DUPLICADO: dois ciclos do executor (ou
    o executor e o botão "criar agora") podem ler o mesmo agendamento pendente
    antes de qualquer um terminar. A trava de automação só serializa - o
    segundo esperaria e abriria o chamado de novo. O UPDATE condicional resolve
    porque o SQLite garante atomicidade dele.

    Aceita sair de 'revisao' também: ali é o operador forçando de propósito.
    """
    with _conexao_agendamentos() as conn:
        cur = conn.execute(
            "UPDATE agendamentos SET status = ?, iniciado_em = ?, progresso = NULL"
            " WHERE id = ? AND status IN (?, ?)",
            (AG_EXECUTANDO, _iso_br(agora_br()), ag_id, AG_PENDENTE, AG_REVISAO),
        )
        return cur.rowcount > 0

def devolver_agendamento_para_pendente(ag_id):
    """Desfaz a reivindicação quando a execução não chegou a começar."""
    with _conexao_agendamentos() as conn:
        conn.execute(
            "UPDATE agendamentos SET status = ? WHERE id = ? AND status = ?",
            (AG_PENDENTE, ag_id, AG_EXECUTANDO),
        )

def destravar_execucoes_interrompidas():
    """Devolve para 'pendente' o que ficou preso em 'executando'.

    Roda uma vez, na subida do processo: se há registro em 'executando' nesse
    momento, é porque o processo anterior morreu no meio (container reiniciado,
    queda do servidor) - não existe execução de verdade em andamento. Vale
    porque só há um container do app; com mais de um, isto precisaria de dono
    e expiração, como a trava de automação.
    """
    # `tentativas + 1` AQUI, e é o que fecha o guarda de duplicata.
    #
    # `reivindicar_agendamento()` não conta tentativa: quem conta é
    # `_finalizar_agendamento()`. Então um executor que morre DEPOIS de clicar
    # em Enviar no OTRS e ANTES de finalizar deixava o registro com
    # `tentativas = 0` -- e a rodada seguinte, vendo "primeira vez", pulava o
    # `_conferir_duplicata()` e abria o SEGUNDO chamado. Exatamente o cenário
    # que o guarda da v1.55.0 existia para cobrir, pelo único caminho em que
    # ele não rodava.
    #
    # NÃO vale para `devolver_agendamento_para_pendente()`: ali a trava estava
    # ocupada e o navegador nem abriu, então não houve tentativa nenhuma.
    with _conexao_agendamentos() as conn:
        cur = conn.execute(
            "UPDATE agendamentos SET status = ?, tentativas = tentativas + 1"
            " WHERE status = ?", (AG_PENDENTE, AG_EXECUTANDO)
        )
        if cur.rowcount:
            logger.warning(
                f"{cur.rowcount} agendamento(s) presos em '{AG_EXECUTANDO}' de uma execução "
                f"interrompida foram devolvidos para '{AG_PENDENTE}'."
            )
        return cur.rowcount

def marcar_para_revisao(ag_id, motivo):
    with _conexao_agendamentos() as conn:
        conn.execute(
            "UPDATE agendamentos SET status = ?, ultimo_erro = ? WHERE id = ? AND status = ?",
            (AG_REVISAO, motivo, ag_id, AG_PENDENTE),
        )
    logger.warning(f"Agendamento #{ag_id} marcado para revisão: {motivo}")

# Um anexo mais novo que isto nunca é órfão. `criar_agendamento()` MOVE o
# arquivo para a pasta antes do INSERT; uma limpeza em outro processo nesse
# intervalo veria um arquivo que ninguém referencia e apagaria a foto de um
# agendamento que estava nascendo. `os.replace` preserva o mtime do upload,
# então "mais novo que 1h" cobre a janela com folga.
ANEXO_ORFAO_IDADE_MINIMA_S = 3600

def limpar_anexos_agendamentos_orfaos(agora=None):
    """Remove arquivos de agendamentos_anexos/ que ninguém mais referencia.

    Rede de segurança para restos de agendamento encerrado cuja limpeza falhou.
    Roda no arranque de cada processo (`configurar_logging`) desde 17/10/2026 —
    antes estava exportada e ninguém a chamava.

    "Referenciado" inclui o agendamento em ERRO que ainda pode ser REABERTO
    (sem `chamado_pai`): reabrir existe para tentar de novo com a mesma foto,
    e apagá-la aqui faria o chamado sair sem a localização que a equipe de
    campo usa. Foi o que impediu de ligar esta função antes de corrigir isso.
    """
    removidos = 0
    agora = agora if agora is not None else time.time()
    try:
        if not os.path.isdir(AGENDAMENTOS_ANEXOS_DIR):
            return 0
        em_uso = set()
        for ag in listar_agendamentos():
            reabrivel = (ag.get("status") in AG_STATUS_REABRIVEIS
                         and not (ag.get("chamado_pai") or "").strip())
            if ag.get("status") not in AG_STATUS_ABERTOS and not reabrivel:
                continue
            for caminho in json.loads(ag.get("arquivos_json") or "[]"):
                em_uso.add(os.path.basename(caminho))
        for nome in os.listdir(AGENDAMENTOS_ANEXOS_DIR):
            if nome in em_uso:
                continue
            try:
                caminho = os.path.join(AGENDAMENTOS_ANEXOS_DIR, nome)
                if agora - os.path.getmtime(caminho) < ANEXO_ORFAO_IDADE_MINIMA_S:
                    continue
                if os.path.isfile(caminho):
                    os.remove(caminho)
                    removidos += 1
            except OSError:
                continue
    except Exception:
        pass  # limpeza nunca pode impedir o app de iniciar
    return removidos
