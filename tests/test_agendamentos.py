"""Persistência dos chamados agendados.

Cobre gravação, listagem, remarcação, cancelamento e — o mais importante — que
os anexos de um agendamento sobrevivem à varredura de 24h de `temp_uploads/` e
que a criação da tabela nova não estraga um banco que já tem dados.
"""
import json
import os
import time
import sqlite3
import threading
from datetime import timedelta

import pytest

from conftest import obra_futura


def _cria(core, dados, dias=5, anexos=None, whats=False, obra=None):
    # `obra_futura()` e nao data fixa: ver o porque no conftest. Data fixa
    # aqui apodreceu e derrubou dois testes deste arquivo em 26/08/2026.
    obra = obra or obra_futura()
    quando = core.agora_br() + timedelta(days=dias)
    return core.criar_agendamento(quando, dados, anexos or [], whats, obra), quando


@pytest.fixture
def anexo(temp_uploads):
    caminho = os.path.join(temp_uploads, "foto_local.png")
    with open(caminho, "wb") as f:
        f.write(b"\x89PNG conteudo de teste")
    return caminho


# --------------------------------------------------------------------------
# Gravação
# --------------------------------------------------------------------------
def test_grava_com_todos_os_campos(core, dados_validos, anexo):
    ag_id, quando = _cria(core, dados_validos, anexos=[anexo], whats=True)
    ag = core.obter_agendamento(ag_id)

    assert ag["status"] == core.AG_PENDENTE
    assert ag["enviar_whats"] == 1
    assert ag["data_obra"] == obra_futura()
    assert json.loads(ag["dados_json"])["cidade"] == "Patos de Minas"
    assert ag["executar_em"].startswith(quando.strftime("%Y-%m-%d"))


def test_executar_em_e_ordenavel_como_texto(core, dados_validos):
    """ISO-8601 com offset fixo: comparar string equivale a comparar data.

    O histórico grava "DD/MM/YYYY HH:MM:SS", que é formato de exibição e
    ordenaria errado — por isso o agendamento não reaproveita aquele formato.
    """
    ag_id, _ = _cria(core, dados_validos)
    executar_em = core.obter_agendamento(ag_id)["executar_em"]
    assert "-03:00" in executar_em
    assert executar_em[4] == "-" and executar_em[10] == "T"


def test_dados_json_nao_carrega_a_lista_de_arquivos(core, dados_validos, anexo):
    """Os caminhos vivem em `arquivos_json`; duplicar geraria divergência."""
    ag_id, _ = _cria(core, dados_validos, anexos=[anexo])
    ag = core.obter_agendamento(ag_id)
    assert "arquivos" not in json.loads(ag["dados_json"])
    assert len(json.loads(ag["arquivos_json"])) == 1


def test_anexo_sai_de_temp_uploads_e_vai_para_a_pasta_do_agendamento(core, dados_validos, anexo, anexos_dir):
    ag_id, _ = _cria(core, dados_validos, anexos=[anexo])
    guardado = os.path.join(anexos_dir, "foto_local.png")

    assert not os.path.exists(anexo), "não pode ficar em temp_uploads"
    assert os.path.isfile(guardado)
    assert json.loads(core.obter_agendamento(ag_id)["arquivos_json"]) == [guardado]


def test_anexo_de_agendamento_sobrevive_a_varredura_de_24h(core, dados_validos, anexo, anexos_dir):
    """O teste que justifica a pasta separada.

    Um agendamento para daqui a 10 dias precisa que a foto da localização
    continue existindo. Se os anexos ficassem em `temp_uploads/`, a limpeza de
    órfãos os apagaria e o chamado nasceria sem imagem — exatamente o bug que a
    v1.14.0 corrigiu, ressuscitado por outro caminho.
    """
    _cria(core, dados_validos, anexos=[anexo])
    guardado = os.path.join(anexos_dir, "foto_local.png")

    envelhecido = os.stat(guardado).st_mtime - 10 * 24 * 3600
    os.utime(guardado, (envelhecido, envelhecido))
    core.limpar_uploads_antigos(horas=24)

    assert os.path.isfile(guardado), "a varredura de temp_uploads/ não pode alcançar esta pasta"


# --------------------------------------------------------------------------
# Listagem, remarcação e cancelamento
# --------------------------------------------------------------------------
def test_lista_abertos_em_ordem_de_execucao(core, dados_validos):
    tarde, _ = _cria(core, dados_validos, dias=9)
    cedo, _ = _cria(core, dados_validos, dias=2)
    assert [a["id"] for a in core.listar_agendamentos(somente_abertos=True)] == [cedo, tarde]


def test_remarcar_muda_a_data(core, dados_validos):
    ag_id, _ = _cria(core, dados_validos)
    novo = core.agora_br() + timedelta(days=9)
    assert core.atualizar_datahora_agendamento(ag_id, novo) is True
    assert core.obter_agendamento(ag_id)["executar_em"].startswith(novo.strftime("%Y-%m-%d"))


def test_cancelar_encerra_e_apaga_o_anexo(core, dados_validos, anexo, anexos_dir):
    ag_id, _ = _cria(core, dados_validos, anexos=[anexo])
    guardado = os.path.join(anexos_dir, "foto_local.png")

    assert core.cancelar_agendamento(ag_id) is True
    assert core.obter_agendamento(ag_id)["status"] == core.AG_CANCELADO
    assert not os.path.exists(guardado)
    assert all(a["id"] != ag_id for a in core.listar_agendamentos(somente_abertos=True))


def test_encerrado_nao_volta_atras(core, dados_validos):
    """Cancelar/remarcar duas vezes não pode ressuscitar um agendamento."""
    ag_id, _ = _cria(core, dados_validos)
    core.cancelar_agendamento(ag_id)

    assert core.cancelar_agendamento(ag_id) is False
    assert core.atualizar_datahora_agendamento(ag_id, core.agora_br() + timedelta(days=3)) is False
    assert core.obter_agendamento(ag_id)["status"] == core.AG_CANCELADO


# --------------------------------------------------------------------------
# Limpeza e finalização
# --------------------------------------------------------------------------
def test_limpeza_remove_orfao_e_preserva_o_de_agendamento_aberto(core, dados_validos, anexo, anexos_dir):
    _cria(core, dados_validos, anexos=[anexo])
    em_uso = os.path.join(anexos_dir, "foto_local.png")
    orfao = os.path.join(anexos_dir, "ninguem_referencia.png")
    with open(orfao, "wb") as f:
        f.write(b"x")

    core.limpar_anexos_agendamentos_orfaos(agora=time.time() + 7200)

    assert not os.path.exists(orfao)
    assert os.path.isfile(em_uso), "anexo de agendamento aberto não pode ser removido"


def test_finalizacao_grava_numeros_e_conta_tentativa(core, dados_validos):
    ag_id, _ = _cria(core, dados_validos)
    core._finalizar_agendamento(ag_id, core.AG_EXECUTADO, "2026080100123", "2026080100124")
    ag = core.obter_agendamento(ag_id)

    assert ag["status"] == core.AG_EXECUTADO
    assert (ag["chamado_pai"], ag["chamado_filho"]) == ("2026080100123", "2026080100124")
    assert ag["tentativas"] == 1
    assert ag["executado_em"]
    assert not core.listar_agendamentos(somente_abertos=True)


# --------------------------------------------------------------------------
# Migração
# --------------------------------------------------------------------------
def test_banco_antigo_ganha_a_tabela_sem_perder_dados(core, banco_mod, tmp_path, monkeypatch):
    """Simula o banco de produção, que só tinha `chamados` com dados reais.

    Na v1.18.0 isso valia 57 registros de produção: a tabela nova precisa
    aparecer sem encostar no que já existia, e o histórico tem que seguir
    gravando no mesmo arquivo.
    """
    antigo = tmp_path / "antigo.db"
    conn = sqlite3.connect(antigo)
    conn.execute("CREATE TABLE chamados (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                 " data_criacao TEXT NOT NULL, assunto TEXT NOT NULL,"
                 " chamado_pai TEXT, chamado_filho TEXT)")
    conn.execute("INSERT INTO chamados (data_criacao, assunto) VALUES (?, ?)",
                 ("01/07/2026 10:00", "chamado que já existia"))
    conn.commit()
    conn.close()

    monkeypatch.setattr(banco_mod, "HISTORICO_DB_PATH", str(antigo))
    core.listar_agendamentos()          # é aqui que a tabela nova nasce
    core.salvar_chamado_historico("gravado depois da migração", "1", "2")

    conferencia = sqlite3.connect(antigo)
    tabelas = {r[0] for r in conferencia.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert "agendamentos" in tabelas
    assert conferencia.execute("SELECT count(*) FROM chamados").fetchone()[0] == 2
    conferencia.close()


# --------------------------------------------------------------------------
# Mecanismo de migração
# --------------------------------------------------------------------------
def test_coluna_nova_em_agendamentos_aparece_em_banco_existente(core, banco_mod, tmp_path, monkeypatch):
    """A lacuna que este mecanismo fecha.

    `agendamentos` só tinha `CREATE TABLE IF NOT EXISTS`: um banco já criado
    (como o de produção) manteria o schema antigo em silêncio e o app quebraria
    no primeiro INSERT com a coluna nova. Agora basta declarar em
    `_COLUNAS_AGENDAMENTOS`, como já era em `chamados`.
    """
    banco = tmp_path / "existente.db"
    monkeypatch.setattr(banco_mod, "HISTORICO_DB_PATH", str(banco))

    core.listar_agendamentos()                      # cria com o schema atual
    with banco_mod._conexao_agendamentos() as conn:
        conn.execute("INSERT INTO agendamentos (criado_em, executar_em, status,"
                     " dados_json) VALUES ('x', 'y', 'pendente', '{}')")

    monkeypatch.setitem(banco_mod._COLUNAS_AGENDAMENTOS, "prioridade", "TEXT")
    core.listar_agendamentos()                      # é aqui que a migração roda

    with banco_mod._conexao_agendamentos() as conn:
        colunas = {l[1] for l in conn.execute("PRAGMA table_info(agendamentos)")}
        assert "prioridade" in colunas, "a coluna declarada não foi criada"
        assert conn.execute("SELECT count(*) FROM agendamentos").fetchone()[0] == 1, \
            "o registro que já existia não pode se perder na migração"


def test_migracao_e_idempotente(core, banco_mod, tmp_path, monkeypatch):
    """Roda a cada abertura de conexão, então repetir não pode dar erro.

    Um segundo `ADD COLUMN` da mesma coluna faria o SQLite estourar.
    """
    banco = tmp_path / "repetido.db"
    monkeypatch.setattr(banco_mod, "HISTORICO_DB_PATH", str(banco))
    monkeypatch.setitem(banco_mod._COLUNAS_AGENDAMENTOS, "prioridade", "TEXT")

    for _ in range(5):
        core.listar_agendamentos()
        core.listar_chamados_historico()

    with banco_mod._conexao_agendamentos() as conn:
        colunas = [l[1] for l in conn.execute("PRAGMA table_info(agendamentos)")]
        assert colunas.count("prioridade") == 1, "a coluna foi criada mais de uma vez"


def test_garantir_colunas_nao_mexe_no_que_ja_existe(core, banco_mod, tmp_path, monkeypatch):
    """Só ACRESCENTA. Nunca recria a tabela — há dados de produção nela."""
    import sqlite3

    banco = tmp_path / "dados.db"
    conn = sqlite3.connect(banco)
    conn.execute("CREATE TABLE alvo (id INTEGER PRIMARY KEY, nome TEXT)")
    conn.execute("INSERT INTO alvo (nome) VALUES ('registro real')")
    conn.commit()

    banco_mod._garantir_colunas(conn, "alvo", {"nome": "TEXT", "extra": "TEXT"})
    conn.commit()

    colunas = [l[1] for l in conn.execute("PRAGMA table_info(alvo)")]
    assert colunas == ["id", "nome", "extra"], "coluna existente não pode ser recriada"
    assert conn.execute("SELECT nome FROM alvo").fetchone()[0] == "registro real"
    conn.close()


# --------------------------------------------------------------------------
# Cancelamento durante a execução
# --------------------------------------------------------------------------
def test_nao_cancela_execucao_em_andamento(core, dados_validos, anexo, anexos_dir):
    """Cancelar o que o robô já está rodando corrompe o resultado.

    Três estragos de uma vez: os anexos seriam apagados enquanto o robô ainda
    precisa deles (a notificação de WhatsApp usa o arquivo DEPOIS de criar o
    chamado); o `_finalizar_agendamento` sobrescreveria o "cancelado" ao
    terminar; e o operador acharia que cancelou enquanto um chamado nascia no
    OTRS. Uma execução em voo não tem como ser desfeita — o chamado já está
    sendo criado do outro lado.
    """
    ag_id, _ = _cria(core, dados_validos, anexos=[anexo])
    guardado = os.path.join(anexos_dir, "foto_local.png")
    core.reivindicar_agendamento(ag_id)          # o robô pegou; está executando

    assert core.cancelar_agendamento(ag_id) is False, \
        "não pode cancelar o que já está em execução"
    assert core.obter_agendamento(ag_id)["status"] == core.AG_EXECUTANDO
    assert os.path.isfile(guardado), \
        "o anexo não pode sumir no meio da execução — o WhatsApp ainda usa"


def test_cancela_normalmente_o_que_ainda_nao_comecou(core, dados_validos):
    """Pendente e em revisão continuam canceláveis, como sempre foram."""
    pendente, _ = _cria(core, dados_validos)
    assert core.cancelar_agendamento(pendente) is True

    em_revisao, _ = _cria(core, dados_validos)
    core.marcar_para_revisao(em_revisao, "obra já passou")
    assert core.cancelar_agendamento(em_revisao) is True


# --------------------------------------------------------------------------
# Dispensar um agendamento com erro (v1.41.3)
# --------------------------------------------------------------------------
def test_cancela_agendamento_com_erro(core, dados_validos, anexo, anexos_dir):
    """Erro é TERMINAL — nada em voo, nada para duplicar.

    Sem isto, um agendamento que falhasse (cidade não cadastrada, por
    exemplo) ficava travado para sempre: nenhuma ação disponível na tela.
    """
    ag_id, _ = _cria(core, dados_validos, anexos=[anexo])
    guardado = os.path.join(anexos_dir, "foto_local.png")
    core._finalizar_agendamento(ag_id, core.AG_ERRO, erro="Validação: cidade inexistente")

    assert core.cancelar_agendamento(ag_id) is True
    assert core.obter_agendamento(ag_id)["status"] == core.AG_CANCELADO
    assert not os.path.exists(guardado), "dispensar também limpa o anexo órfão"


def test_cancelar_erro_com_pai_ja_criado_nao_mexe_no_chamado(core, dados_validos):
    """Falha DEPOIS de criar o pai: `chamado_pai` fica preenchido mesmo com
    status=erro (é o caso de 'Falhou após criar o chamado pai'). Cancelar não
    pode fingir que o pai não existe nem tentar desfazê-lo — só marca a
    TAREFA como resolvida, o chamado no OTRS segue como está.
    """
    ag_id, _ = _cria(core, dados_validos)
    core._finalizar_agendamento(ag_id, core.AG_ERRO, chamado_pai="2026080100099",
                                erro="Falhou após criar o chamado pai (sem filho)")

    assert core.cancelar_agendamento(ag_id) is True
    ag = core.obter_agendamento(ag_id)
    assert ag["status"] == core.AG_CANCELADO
    assert ag["chamado_pai"] == "2026080100099",         "cancelar não pode apagar o rastro de um chamado que já existe no OTRS"


def test_erro_nao_e_editavel_so_cancelavel(core, dados_validos):
    """A distinção que existe de propósito: cancelar é seguro (não reivindica
    de novo); remarcar/antecipar devolveriam para `pendente` e, com o
    `chamado_pai` já criado no caso acima, o executor abriria um SEGUNDO pai
    para a mesma solicitação. Por isso usam guards DIFERENTES.
    """
    ag_id, _ = _cria(core, dados_validos)
    core._finalizar_agendamento(ag_id, core.AG_ERRO, erro="falhou")

    assert core.atualizar_datahora_agendamento(ag_id, core.agora_br() + timedelta(days=3)) is False
    assert core.antecipar_agendamento(ag_id) is False
    assert core.obter_agendamento(ag_id)["status"] == core.AG_ERRO,         "nenhuma das duas pode ter mexido no status"


def test_dispensar_tira_da_contagem_de_erro_na_hora(core, dados_validos):
    """É o que apaga o alerta de '/saude' sem esperar a janela de 24h."""
    ag_id, _ = _cria(core, dados_validos)
    core._finalizar_agendamento(ag_id, core.AG_ERRO, erro="falhou")
    assert len(core.agendamentos_com_erro(core.agora_br() - timedelta(hours=24))) == 1

    core.cancelar_agendamento(ag_id)

    assert core.agendamentos_com_erro(core.agora_br() - timedelta(hours=24)) == []


# --------------------------------------------------------------------------
# Até quando um erro é notícia
# --------------------------------------------------------------------------
# São dois critérios em OR, e o segundo nasceu de um caso real: o #124 falhou
# em 06/10/2026 com obra marcada para 09/10, o alarme de 24h apagou no dia 07
# e NADA avisou no dia 08, a véspera. Alarme que cala enquanto o prazo se
# aproxima é pior que não ter alarme.
#
# A janela é empurrada para o FUTURO nestes testes (`agora + 1h`) para que
# nada seja "recente": assim só o braço da OBRA pode fazer o registro
# aparecer, e um teste que passe por causa do outro braço fica impossível.
def _fora_da_janela(core):
    return core.agora_br() + timedelta(hours=1)


def test_erro_com_obra_por_vir_continua_sendo_noticia_fora_da_janela(core, dados_validos):
    """O caso #124. Enquanto a obra não ocorreu, o chamado ainda precisa nascer."""
    ag_id, _ = _cria(core, dados_validos, obra=obra_futura())
    core._finalizar_agendamento(ag_id, core.AG_ERRO, erro="falhou")

    (achado,) = core.agendamentos_com_erro(_fora_da_janela(core))

    assert achado["id"] == ag_id


def test_erro_com_obra_passada_cala_fora_da_janela(core, dados_validos):
    """O contrapeso: sem isto o alarme nunca se apagaria.

    Obra que já aconteceu não tem chamado a abrir — abrir agora só geraria
    trabalho inútil na fila da equipe. Calar é o certo, e é o que impede o 503
    preso para sempre.
    """
    ag_id, _ = _cria(core, dados_validos, obra="01/01/2020")
    core._finalizar_agendamento(ag_id, core.AG_ERRO, erro="falhou")

    assert core.agendamentos_com_erro(_fora_da_janela(core)) == []
    assert len(core.agendamentos_com_erro(core.agora_br() - timedelta(hours=24))) == 1, \
        "dentro da janela ele continua aparecendo — o primeiro braço não mudou"


def test_obra_ilegivel_nao_mantem_o_alarme_aceso_para_sempre(core, dados_validos):
    """Divergência DELIBERADA de `agendamentos_a_executar()`.

    Lá, data ilegível desempata em executar: é ação única e foi o que o
    operador pediu ao agendar. Aqui desempata em calar, porque o custo do
    engano é oposto — um 503 que não se apaga nunca é como um monitor deixa de
    ser lido. Sem data legível vale só a janela.
    """
    ag_id, _ = _cria(core, dados_validos, obra="sem data")
    core._finalizar_agendamento(ag_id, core.AG_ERRO, erro="falhou")

    assert core.agendamentos_com_erro(_fora_da_janela(core)) == []


def test_obra_HOJE_ainda_e_noticia(core, dados_validos):
    """A borda que mais importa: a obra é hoje e o chamado não existe.

    O corte é o FIM do dia da obra, não o começo — às 7h da manhã do dia da
    obra ainda dá tempo de abrir o chamado, e é justamente quando o aviso mais
    vale.
    """
    hoje = core.agora_br().strftime("%d/%m/%Y")
    ag_id, _ = _cria(core, dados_validos, dias=0, obra=hoje)
    core._finalizar_agendamento(ag_id, core.AG_ERRO, erro="falhou")

    (achado,) = core.agendamentos_com_erro(_fora_da_janela(core))

    assert achado["id"] == ag_id


def test_obra_de_ontem_ja_nao_e_noticia(core, dados_validos):
    """O outro lado da mesma borda, para o corte não poder escorregar um dia."""
    ontem = (core.agora_br() - timedelta(days=1)).strftime("%d/%m/%Y")
    ag_id, _ = _cria(core, dados_validos, dias=0, obra=ontem)
    core._finalizar_agendamento(ag_id, core.AG_ERRO, erro="falhou")

    assert core.agendamentos_com_erro(_fora_da_janela(core)) == []


# --------------------------------------------------------------------------
# "Criar agora": antecipar em vez de executar na sessão
# --------------------------------------------------------------------------
def test_antecipar_traz_para_a_frente_da_fila(core, dados_validos):
    """O botão 'Criar agora' só adianta a hora — quem executa é o executor."""
    ag_id, marcado_para = _cria(core, dados_validos, dias=5)
    assert core.antecipar_agendamento(ag_id) is True

    ag = core.obter_agendamento(ag_id)
    assert ag["status"] == core.AG_PENDENTE, "continua pendente, ninguém executou aqui"
    assert ag["executar_em"] < marcado_para.isoformat(), "a hora tem que ter recuado"
    executar, _ = core.agendamentos_a_executar()
    assert ag_id in [a["id"] for a in executar], \
        "depois de antecipar, o executor tem que enxergar no próximo ciclo"


def test_antecipar_recupera_o_que_estava_em_revisao(core, dados_validos):
    """Em revisão é justamente onde 'criar agora' serve: o operador decidiu ir."""
    ag_id, _ = _cria(core, dados_validos)
    core.marcar_para_revisao(ag_id, "obra já passou")

    assert core.antecipar_agendamento(ag_id) is True
    assert core.obter_agendamento(ag_id)["status"] == core.AG_PENDENTE


def test_nao_antecipa_execucao_em_andamento(core, dados_validos):
    """Devolver para 'pendente' o que o robô já pegou abriria um chamado duplicado.

    O executor reivindica tudo que está pendente e vencido. Se 'criar agora'
    rebaixasse um `executando` para `pendente`, o mesmo agendamento seria
    reivindicado de novo enquanto o primeiro robô ainda estivesse no OTRS — e
    nasceriam dois chamados iguais. É a mesma razão que impede cancelar e
    remarcar em voo (ver `AG_STATUS_EDITAVEIS`).
    """
    ag_id, _ = _cria(core, dados_validos)
    core.reivindicar_agendamento(ag_id)

    assert core.antecipar_agendamento(ag_id) is False
    assert core.obter_agendamento(ag_id)["status"] == core.AG_EXECUTANDO


def test_nao_antecipa_o_que_ja_terminou(core, dados_validos):
    ag_id, _ = _cria(core, dados_validos)
    core.cancelar_agendamento(ag_id)
    assert core.antecipar_agendamento(ag_id) is False


# --------------------------------------------------------------------------
# Origem: "agendado" x "imediato" (não é fila separada — ver core/banco.py)
# --------------------------------------------------------------------------
def test_criar_agendamento_direto_marca_origem_agendado(core, banco_mod, dados_validos):
    """Só `enfileirar_execucao()` marca 'imediato'; o agendamento comum (D-1 da
    obra) nasce com 'agendado' EXPLÍCITO.

    Antes o teste era `!= AG_ORIGEM_IMEDIATO`, e passava com qualquer valor —
    inclusive com o NULL que o INSERT de fato gravava, deixando
    `AG_ORIGEM_AGENDADO` como constante morta e a coluna com um vocabulário de
    dois valores que só usava um. Confere a coluna CRUA de propósito: pela
    leitura normalizada de `_linha_agendamento()` este teste passaria mesmo se
    o INSERT voltasse a não gravar nada.
    """
    ag_id, _ = _cria(core, dados_validos)
    assert core.obter_agendamento(ag_id)["origem"] == core.AG_ORIGEM_AGENDADO
    assert core.obter_agendamento(ag_id)["origem"] != core.AG_ORIGEM_IMEDIATO

    with sqlite3.connect(banco_mod.HISTORICO_DB_PATH) as conn:
        (cru,) = conn.execute("SELECT origem FROM agendamentos WHERE id = ?",
                              (ag_id,)).fetchone()
    assert cru == core.AG_ORIGEM_AGENDADO,         "a origem precisa estar GRAVADA, não apenas suprida na leitura"


def test_origem_nula_de_registro_antigo_e_lida_como_agendado(core, banco_mod, dados_validos):
    """A migração: em produção há registros de antes, com `origem` NULL.

    NULL sempre SIGNIFICOU "agendado" — só nunca foi escrito. Normalizar na
    leitura é o que faz os dois formatos ficarem indistinguíveis para a API e a
    tela sem reescrever linha de produção (o mecanismo de migração deste
    projeto só ACRESCENTA coluna).
    """
    ag_id, _ = _cria(core, dados_validos)
    # Volta a linha ao formato antigo, na marra: é exatamente o que o banco de
    # produção tem hoje.
    with sqlite3.connect(banco_mod.HISTORICO_DB_PATH) as conn:
        conn.execute("UPDATE agendamentos SET origem = NULL WHERE id = ?", (ag_id,))

    assert core.obter_agendamento(ag_id)["origem"] == core.AG_ORIGEM_AGENDADO
    (na_lista,) = [a for a in core.listar_agendamentos() if a["id"] == ag_id]
    assert na_lista["origem"] == core.AG_ORIGEM_AGENDADO,         "a listagem que a tela consome não pode divergir do registro único"

    core._finalizar_agendamento(ag_id, core.AG_ERRO, erro="falhou")
    with sqlite3.connect(banco_mod.HISTORICO_DB_PATH) as conn:
        conn.execute("UPDATE agendamentos SET origem = NULL WHERE id = ?", (ag_id,))
    (com_erro,) = core.agendamentos_com_erro(core.agora_br() - timedelta(hours=24))
    assert com_erro["origem"] == core.AG_ORIGEM_AGENDADO


def test_enfileirar_execucao_marca_origem_imediata(core, dados_validos):
    """A fila NÃO é uma estrutura nova: é o mesmo agendamento, só com a marca
    de origem diferente — é o que faz a tela distinguir 'criar agora' de
    'agendado para depois' sem duas tabelas.
    """
    ag_id = core.enfileirar_execucao(dados_validos, [], False, dados_validos["data"])
    ag = core.obter_agendamento(ag_id)

    assert ag["origem"] == core.AG_ORIGEM_IMEDIATO
    assert ag["status"] == core.AG_PENDENTE, "só entra na fila; quem executa é o executor"
    # `executar_em` = agora, então o executor pega no próximo ciclo, junto com
    # o que venceu por atraso comum — é a mesma fila, o mesmo mecanismo.
    executar, _ = core.agendamentos_a_executar()
    assert ag_id in [a["id"] for a in executar]


# --------------------------------------------------------------------------
# Corrida entre cancelamento e reivindicação
# --------------------------------------------------------------------------
def test_cancelar_e_reivindicar_ao_mesmo_tempo_so_um_vence(core, dados_validos, anexo, anexos_dir):
    """O mesmo cuidado de `test_duas_threads_no_mesmo_agendamento_abrem_um_chamado_so`
    (test_executor.py), só que para a OUTRA corrida possível: o operador clica
    "cancelar" na tela no instante em que o executor reivindica o mesmo
    agendamento para abrir o chamado.

    As duas operações são `UPDATE ... WHERE status IN (...)` atômicos, então o
    SQLite serializa: uma delas tem que valer e a outra tem que falhar — nunca
    as duas, e nunca nenhuma. Um resultado misto (cancelado E executando, ou
    nenhum dos dois) seria o mesmo tipo de bug que a reivindicação atômica
    existe para evitar do lado da criação duplicada.
    """
    ag_id, _ = _cria(core, dados_validos, anexos=[anexo])
    guardado = os.path.join(anexos_dir, "foto_local.png")

    resultados = {}

    def _cancelar():
        resultados["cancelou"] = core.cancelar_agendamento(ag_id)

    def _reivindicar():
        resultados["reivindicou"] = core.reivindicar_agendamento(ag_id)

    threads = [threading.Thread(target=_cancelar), threading.Thread(target=_reivindicar)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert resultados["cancelou"] != resultados["reivindicou"], \
        f"exatamente um dos dois tinha que vencer, veio {resultados}"

    status_final = core.obter_agendamento(ag_id)["status"]
    if resultados["cancelou"]:
        assert status_final == core.AG_CANCELADO
        assert not os.path.exists(guardado), "cancelamento que venceu tem que limpar o anexo"
    else:
        assert status_final == core.AG_EXECUTANDO
        assert os.path.isfile(guardado), \
            "reivindicação que venceu não pode perder o anexo que o robô ainda vai usar"


# --------------------------------------------------------------------------
# As outras corridas possíveis sobre o MESMO registro
# --------------------------------------------------------------------------
# A janela não é teórica nem de milissegundos. `_ciclo_executor()` lê a lista de
# vencidos UMA vez e depois percorre item a item, e cada item leva de 2 a 4 min
# de Selenium — enquanto isso o operador continua mexendo na tela nos itens que
# ainda não saíram. Ou seja: entre "o executor decidiu que vai executar #7" e "o
# executor reivindica #7" passam MINUTOS em que remarcar, antecipar e cancelar
# chegam no meio.
#
# O que nenhuma dessas corridas pode produzir é um `executando` rebaixado para
# `pendente`: o executor reivindicaria de novo e nasceria um SEGUNDO chamado
# para a mesma solicitação. Por isso as três operações do operador têm guard de
# status e a reivindicação é um UPDATE condicional — o SQLite serializa os dois
# e o perdedor não muda nada.
def _correr(alvos):
    """Roda as funções em threads de verdade, largando todas no mesmo instante.

    A `Barrier` é o que faz a corrida existir: sem ela a primeira thread
    normalmente termina antes de a segunda começar, e o teste passaria sem
    nunca ter sobreposto nada. Exceções são coletadas e devolvidas — thread que
    estoura sozinha não reprova teste nenhum, só imprime no console.
    """
    largada = threading.Barrier(len(alvos))
    erros = []

    def _envelope(fn):
        def _rodar():
            try:
                largada.wait(timeout=5)
                fn()
            except Exception as e:                    # pragma: no cover - só falha
                erros.append(e)
        return _rodar

    threads = [threading.Thread(target=_envelope(fn)) for fn in alvos]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert not any(t.is_alive() for t in threads), "alguma thread travou na corrida"
    assert not erros, f"a corrida levantou exceção: {erros}"


def test_remarcar_e_reivindicar_ao_mesmo_tempo_nao_rebaixa_a_execucao(core, dados_validos):
    """Operador remarca no exato instante em que o executor reivindica.

    Os dois começam de `pendente`, então a reivindicação SEMPRE vence — remarcar
    deixa o status em `pendente`, e é justamente por isso que o resultado nunca
    pode ser um agendamento `pendente` no fim: seria o mesmo registro voltando
    para a fila com o robô já em cima dele.

    Quem chegou primeiro se lê pela data: se a remarcação passou antes da
    reivindicação, a data nova está gravada; se passou depois, ela foi recusada
    e a data velha continua lá. As duas leituras têm que concordar — um `True`
    de `atualizar_datahora_agendamento()` com a data velha no banco (ou o
    contrário) significaria escrita perdida.
    """
    ag_id, marcado_para = _cria(core, dados_validos, dias=2)
    novo = core.agora_br() + timedelta(days=9)
    resultados = {}

    _correr([
        lambda: resultados.__setitem__("remarcou", core.atualizar_datahora_agendamento(ag_id, novo)),
        lambda: resultados.__setitem__("reivindicou", core.reivindicar_agendamento(ag_id)),
    ])

    ag = core.obter_agendamento(ag_id)
    assert resultados["reivindicou"] is True, \
        "remarcar não pode roubar da reivindicação: o executor ficaria sem o agendamento"
    assert ag["status"] == core.AG_EXECUTANDO, \
        "nunca pode terminar em 'pendente' — o executor reivindicaria de novo e abriria um 2º chamado"
    assert ag["executar_em"].startswith(novo.strftime("%Y-%m-%d")) == resultados["remarcou"], \
        f"o retorno e o banco discordam sobre a remarcação: {resultados}, {ag['executar_em']}"
    if not resultados["remarcou"]:
        assert ag["executar_em"].startswith(marcado_para.strftime("%Y-%m-%d")), \
            "remarcação recusada não pode ter mexido na data mesmo assim"


def test_antecipar_e_reivindicar_ao_mesmo_tempo_nao_rebaixa_a_execucao(core, dados_validos):
    """Mesma corrida pelo botão "Criar agora", que é o caminho mais provável.

    É o clique que o operador dá JUSTAMENTE quando o executor está varrendo a
    fila — ele quer que saia agora, e o executor já ia pegar. Antecipar também
    devolve o status para `pendente`, então tem o mesmo potencial de rebaixar um
    `executando`; o guard de `AG_STATUS_EDITAVEIS` é o que impede.
    """
    ag_id, _ = _cria(core, dados_validos, dias=5)
    hoje = core.agora_br().strftime("%Y-%m-%d")
    resultados = {}

    _correr([
        lambda: resultados.__setitem__("antecipou", core.antecipar_agendamento(ag_id)),
        lambda: resultados.__setitem__("reivindicou", core.reivindicar_agendamento(ag_id)),
    ])

    ag = core.obter_agendamento(ag_id)
    assert resultados["reivindicou"] is True, "antecipar não pode roubar da reivindicação"
    assert ag["status"] == core.AG_EXECUTANDO, \
        "'criar agora' no meio da reivindicação não pode devolver o registro para a fila"
    assert ag["executar_em"].startswith(hoje) == resultados["antecipou"], \
        f"o retorno e o banco discordam sobre a antecipação: {resultados}, {ag['executar_em']}"


def test_dois_cancelamentos_simultaneos_valem_por_um(core, dados_validos, anexo, anexos_dir):
    """Duplo clique em "Cancelar" — ou duas abas da tela abertas no mesmo item.

    Cancelar é idempotente por resultado (o agendamento acaba cancelado das duas
    formas), mas não por efeito: quem devolve `True` é quem apaga os anexos e
    quem escreve no log. Dois `True` significaria contar duas vezes um
    cancelamento que aconteceu uma vez só — e, num caminho que reagisse ao
    retorno (notificar, estornar, decrementar), dobraria o efeito.
    """
    ag_id, _ = _cria(core, dados_validos, anexos=[anexo])
    guardado = os.path.join(anexos_dir, "foto_local.png")
    resultados = []

    _correr([lambda: resultados.append(core.cancelar_agendamento(ag_id)) for _ in range(2)])

    assert sorted(resultados) == [False, True], \
        f"exatamente um dos dois cancelamentos tinha que valer, veio {resultados}"
    assert core.obter_agendamento(ag_id)["status"] == core.AG_CANCELADO
    assert not os.path.exists(guardado), "o cancelamento que valeu tem que limpar o anexo"
    assert core.cancelar_agendamento(ag_id) is False, \
        "cancelar de novo depois, sem corrida nenhuma, continua sendo não-operação"


# --------------------------------------------------------------------------
# "Criar agora" cancelado antes de o executor chegar nele
# --------------------------------------------------------------------------
def test_cancelar_antes_do_primeiro_ciclo_nao_abre_chamado(core, executor_mod, dados_validos, robo):
    """Enfileirou, se arrependeu e cancelou antes de o executor acordar.

    A fila não é estrutura separada: `enfileirar_execucao()` grava um
    agendamento com `executar_em` = agora, e o executor só passa a cada
    `EXECUTOR_INTERVALO_S`. Nessa fresta o cancelamento é normal (o registro
    está `pendente`) e tem que valer — senão o operador vê "cancelado" na tela e
    o chamado nasce no OTRS assim mesmo.
    """
    ag_id = core.enfileirar_execucao(dados_validos, [], False, dados_validos["data"])
    assert core.cancelar_agendamento(ag_id) is True

    executar, _ = core.agendamentos_a_executar()
    assert ag_id not in [a["id"] for a in executar], "cancelado não pode continuar na fila"

    executor_mod._ciclo_executor(config=None)

    assert robo.chamadas == [], "o robô não pode ter sido chamado para um item cancelado"
    assert core.obter_agendamento(ag_id)["status"] == core.AG_CANCELADO


def test_cancelar_entre_a_gravacao_e_a_marca_de_origem_nao_ressuscita(
        core, banco_mod, executor_mod, dados_validos, anexo, anexos_dir, robo, monkeypatch):
    """A fresta de dentro do `enfileirar_execucao()`, que são DUAS escritas.

    Primeiro `criar_agendamento()` grava e commita; só depois um segundo UPDATE
    carimba `origem = 'imediato'`. Entre as duas o registro já existe, já é
    visível para a tela e já é cancelável — e o UPDATE de origem não tem guard
    de status nenhum (`WHERE id = ?`). Se ele mexesse no status, o cancelamento
    seria desfeito por uma escrita puramente cosmética.

    O cancelamento roda numa thread de verdade, presa exatamente nesse ponto,
    porque é o único jeito de garantir a ordem: em corrida livre ele quase
    sempre chegaria depois das duas escritas e o teste não provaria nada.
    """
    original = banco_mod.criar_agendamento
    cancelamento = {}

    def criar_e_ser_cancelado_no_meio(*args, **kwargs):
        novo_id = original(*args, **kwargs)
        # A tela cancela AQUI: depois do INSERT, antes do carimbo de origem.
        t = threading.Thread(
            target=lambda: cancelamento.__setitem__("ok", core.cancelar_agendamento(novo_id)))
        t.start()
        t.join(timeout=10)
        assert not t.is_alive(), "o cancelamento travou no meio da gravação"
        return novo_id

    monkeypatch.setattr(banco_mod, "criar_agendamento", criar_e_ser_cancelado_no_meio)

    ag_id = core.enfileirar_execucao(dados_validos, [anexo], False, dados_validos["data"])

    assert cancelamento["ok"] is True, "o registro já tinha que estar cancelável"
    ag = core.obter_agendamento(ag_id)
    assert ag["status"] == core.AG_CANCELADO, \
        "a marca de origem não pode ressuscitar um agendamento já cancelado"
    assert ag["origem"] == core.AG_ORIGEM_IMEDIATO, \
        "a marca é só descritiva; continua sendo gravada, apenas sem mexer no status"
    assert not os.path.exists(os.path.join(anexos_dir, "foto_local.png")), \
        "o anexo tem que ir embora junto com o cancelamento"

    executor_mod._ciclo_executor(config=None)
    assert robo.chamadas == [], "nenhum chamado pode nascer de um item cancelado na fresta"
    assert core.obter_agendamento(ag_id)["status"] == core.AG_CANCELADO


# --------------------------------------------------------------------------
# Reabrir um agendamento que falhou
# --------------------------------------------------------------------------
# Nasceu do #124 em producao: falhou sem criar nada, obra tres dias depois, e
# a unica acao na tela era dispensar. Refazer significava redigitar o
# formulario inteiro com os dados ja no banco e os anexos ja no servidor.
def _falhou(core, dados, chamado_pai=None, **kw):
    ag_id, _ = _cria(core, dados, **kw)
    core._finalizar_agendamento(ag_id, core.AG_ERRO, chamado_pai=chamado_pai,
                                erro="Selenium: elemento nao encontrado")
    return ag_id


def test_reabrir_sem_hora_devolve_para_a_fila_agora(core, dados_validos):
    """'Abrir agora': so muda a hora marcada. Quem executa e o executor."""
    ag_id = _falhou(core, dados_validos)

    assert core.reabrir_agendamento(ag_id) is True

    ag = core.obter_agendamento(ag_id)
    assert ag["status"] == core.AG_PENDENTE
    executar, _ = core.agendamentos_a_executar()
    assert ag_id in [a["id"] for a in executar], "o executor tem que pegar no proximo ciclo"


def test_reabrir_com_hora_marca_para_depois(core, dados_validos):
    """Remarcar: fica pendente, mas o executor nao pega antes da hora."""
    ag_id = _falhou(core, dados_validos)
    quando = core.agora_br() + timedelta(days=2)

    assert core.reabrir_agendamento(ag_id, quando) is True

    assert core.obter_agendamento(ag_id)["status"] == core.AG_PENDENTE
    executar, _ = core.agendamentos_a_executar()
    assert ag_id not in [a["id"] for a in executar], "ainda nao chegou a hora"


def test_reabrir_RECUSA_quando_o_chamado_pai_ja_existe(core, dados_validos):
    """O risco inteiro da funcionalidade, em um teste.

    Erro que aconteceu DEPOIS de criar o pai deixa `chamado_pai` preenchido.
    Reabrir devolveria para a fila, o executor reivindicaria de novo e abriria
    um SEGUNDO pai para a mesma solicitacao -- e chamado duplicado nao tem
    desfazer. A recusa e condicao do UPDATE, nao `if` lido antes.
    """
    ag_id = _falhou(core, dados_validos, chamado_pai="2026100962000123")

    assert core.reabrir_agendamento(ag_id) is False
    assert core.reabrir_agendamento(ag_id, core.agora_br() + timedelta(days=1)) is False
    assert core.obter_agendamento(ag_id)["status"] == core.AG_ERRO, "nao pode ter voltado para a fila"


def test_reabrir_recusa_chamado_pai_string_vazia(core, dados_validos):
    """`chamado_pai = ''` e `NULL` precisam valer o mesmo para o guard.

    Sem o `OR chamado_pai = ''` no WHERE, uma string vazia passaria pela
    checagem de NULL e o guard teria um buraco silencioso.
    """
    ag_id = _falhou(core, dados_validos, chamado_pai="")

    assert core.reabrir_agendamento(ag_id) is True, "vazio nao e chamado criado"


@pytest.mark.parametrize("status_atual", ["pendente", "executando", "executado", "cancelado"])
def test_reabrir_so_alcanca_quem_terminou_em_erro(core, dados_validos, status_atual):
    """Reabrir `executando` devolveria para `pendente` com o robo nele."""
    ag_id, _ = _cria(core, dados_validos)
    if status_atual != "pendente":
        core._finalizar_agendamento(ag_id, status_atual)

    assert core.reabrir_agendamento(ag_id) is False
    assert core.obter_agendamento(ag_id)["status"] == status_atual


def test_reabrir_preserva_os_anexos(core, dados_validos, anexo):
    """A foto da localizacao e o motivo de a divisao escolher aquele artigo.

    Os anexos sobrevivem ao erro de proposito: `_remover_anexos_agendamento()`
    so roda no sucesso e no cancelamento. Se reabrir perdesse a foto, o chamado
    filho nasceria sem ela.
    """
    ag_id = _falhou(core, dados_validos, anexos=[anexo])
    antes = json.loads(core.obter_agendamento(ag_id)["arquivos_json"])
    assert antes and all(os.path.exists(a) for a in antes)

    core.reabrir_agendamento(ag_id)

    depois = json.loads(core.obter_agendamento(ag_id)["arquivos_json"])
    assert depois == antes
    assert all(os.path.exists(a) for a in depois), "os arquivos ainda tem que estar em disco"


def test_reabrir_nao_apaga_o_historico_da_tentativa_anterior(core, dados_validos):
    """Zerar `tentativas` esconderia que este agendamento ja falhou antes."""
    ag_id = _falhou(core, dados_validos)
    tentativas = core.obter_agendamento(ag_id)["tentativas"]
    assert tentativas == 1

    core.reabrir_agendamento(ag_id)

    ag = core.obter_agendamento(ag_id)
    assert ag["tentativas"] == tentativas, "o contador conta tentativas, nao reaberturas"
    assert ag["ultimo_erro"], "o motivo da falha anterior segue registrado ate a proxima"


def test_reabrir_tira_do_alerta_de_chamado_nao_aberto(core, dados_validos):
    """Reabrir resolve o alarme sem precisar dispensar o agendamento.

    Antes disto as duas unicas saidas eram dispensar (perdendo o registro da
    intencao) ou esperar; agora reabrir sai do estado `erro` e o alerta apaga
    na hora, porque ele e derivado do banco.
    """
    ag_id = _falhou(core, dados_validos)
    assert len(core.agendamentos_com_erro(core.agora_br() - timedelta(hours=24))) == 1

    core.reabrir_agendamento(ag_id)

    assert core.agendamentos_com_erro(core.agora_br() - timedelta(hours=24)) == []


def _orfao(anexos_dir, nome="ninguem_referencia.png"):
    os.makedirs(anexos_dir, exist_ok=True)
    caminho = os.path.join(anexos_dir, nome)
    with open(caminho, "wb") as f:
        f.write(b"x")
    return caminho


def test_anexo_recem_chegado_nao_e_orfao(core, anexos_dir):
    """`criar_agendamento()` move o arquivo ANTES do INSERT: no intervalo ele
    não é referenciado por ninguém, e uma limpeza em outro processo o apagaria."""
    recem = _orfao(anexos_dir)

    core.limpar_anexos_agendamentos_orfaos()

    assert os.path.isfile(recem)


def test_erro_reabrivel_guarda_a_foto_e_o_com_pai_libera(core, dados_validos, anexo, anexos_dir):
    """Reabrir existe para tentar de novo COM a mesma foto. Só o erro que já
    tem `chamado_pai` (que `reabrir_agendamento()` recusa) a libera."""
    ag_id, _ = _cria(core, dados_validos, anexos=[anexo])
    foto = os.path.join(anexos_dir, "foto_local.png")
    core._finalizar_agendamento(ag_id, core.AG_ERRO, erro="falhou sem criar nada")

    core.limpar_anexos_agendamentos_orfaos(agora=time.time() + 7200)
    assert os.path.isfile(foto), "a foto de um agendamento reabrível sumiu"

    core._finalizar_agendamento(ag_id, core.AG_ERRO, "2026080100123", None, erro="sem filho")
    core.limpar_anexos_agendamentos_orfaos(agora=time.time() + 7200)
    assert not os.path.exists(foto)
