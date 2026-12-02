"""Pares de configuração que precisam CASAR entre si — testes de DADOS.

Este sistema é feito de arquivos que se referenciam sem nunca se olharem: o
`cidades.json` cita regionais que só existem num dicionário de `core/robo.py`;
o template do Uptime Kuma explica causas de 503 que só existem em
`core/saude.py`; o `otrs-watchdog.sh` vigia containers cujos nomes só existem
no `docker-compose.yml`; o `/saude` lê um marcador que só o
`scripts/backup_historico.py` escreve.

Quando um lado muda e o outro não, **nada acusa**. O erro aparece em produção,
e no pior formato possível: silêncio (o watchdog vigiando um container que não
existe), mentira (o alerta do Kuma omitindo a causa nova) ou alarme falso
permanente (o `/saude` dizendo "nunca houve backup" com o backup em dia) — que
é como um monitor deixa de ser lido.

Tudo aqui roda em MILISSEGUNDOS, sem rede e sem navegador: é leitura de
constante e de arquivo versionado. O que estes testes compram é justamente
isso — trazer para o CI um erro que hoje só apareceria no OTRS.

SOBRE DIVERGÊNCIA QUE JÁ EXISTE
Segue o padrão de `test_toda_regional_cadastrada_tem_fila_rot` (tests/
test_robo.py): quando a divergência é conhecida e resolvê-la exige decisão
humana, o teste NÃO exige zero — exige que a divergência seja EXATAMENTE a
conhecida, com a lista no topo. Assim ele não fica vermelho para sempre (alarme
a que as pessoas se acostumam deixa de ser alarme), mas falha se aparecer uma
nova E falha quando a conhecida for resolvida, lembrando de tirar da lista.
"""
import os
import re
import sqlite3

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ler(*partes):
    with open(os.path.join(RAIZ, *partes), encoding="utf-8") as fh:
        return fh.read()


# ==========================================================================
# 1. FILA_ROT_POR_REGIONAL -> cidades.json (a direção INVERSA)
# ==========================================================================
# A direção "toda regional cadastrada tem fila" já é coberta por
# `test_toda_regional_cadastrada_tem_fila_rot`, em tests/test_robo.py: é a que
# impede o chamado de cair na equipe errada. Esta é a outra ponta, e o estrago
# dela é mais devagar: uma entrada mapeada que nenhuma cidade usa é MAPA MORTO.
#
# Por que isso importa: renomear uma regional no `cidades.json` (acento, "Sub"
# virando "Sub.", "Metrop." virando "Metropolitana") não acusa nada hoje. As
# cidades passam a apontar para um nome novo, a entrada antiga fica órfã aqui e
# o único aviso é o chamado falhando na hora de escolher a fila do filho. Com
# este teste, o rename aparece como DUAS divergências no CI, no mesmo segundo.
#
# Divergências CONHECIDAS: duas filas mapeadas sem cidade nenhuma. Resolver
# exige decisão humana — ou o `cidades.json` ainda vai receber as cidades
# dessas regionais, ou as entradas são resto de um mapa antigo e devem sair de
# FILA_ROT_POR_REGIONAL. Enquanto ninguém decidir, elas ficam listadas aqui.
FILAS_SEM_CIDADE_CONHECIDAS = {"Grande BH", "Metropolitana 2 - Intersete"}


def _regionais_do_cidades_json():
    """Regionais realmente usadas por alguma cidade, em qualquer empresa."""
    from core.cidades import carregar_cidades_por_empresa
    usadas = set()
    for mapa in carregar_cidades_por_empresa().values():
        usadas.update((r or "").strip() for r in mapa.values() if (r or "").strip())
    return usadas


def test_toda_fila_rot_mapeada_atende_alguma_cidade():
    """Entrada de fila sem cidade é mapa morto — e é assim que rename passa reto."""
    import core.robo as robo_mod

    sem_cidade = set(robo_mod.FILA_ROT_POR_REGIONAL) - _regionais_do_cidades_json()

    assert sem_cidade == FILAS_SEM_CIDADE_CONHECIDAS, (
        f"filas ROT sem cidade nenhuma = {sorted(sem_cidade)}, "
        f"conhecidas = {sorted(FILAS_SEM_CIDADE_CONHECIDAS)}. "
        "Apareceu uma nova? Confira se uma regional foi RENOMEADA no "
        "cidades.json e o mapa ficou para trás (veja também "
        "test_toda_regional_cadastrada_tem_fila_rot, a direção inversa). "
        "Sumiu uma? A regional passou a ter cidade: tire-a desta lista."
    )


# ==========================================================================
# 2. core/saude.py:diagnostico() -> scripts/kuma-telegram-template.txt
# ==========================================================================
# O Uptime Kuma só sabe dizer "status code 503". QUAL das causas foi, e o que
# fazer a respeito, vem do template acima — é ele que a pessoa lê no Telegram
# às 6 da manhã. Os dois arquivos batem hoje, e nada os amarra: uma causa nova
# em `diagnostico()` sem bullet novo no template faz o alerta MENTIR POR
# OMISSÃO, e quem recebe vai caçar entre as causas que conhece.
#
# Cada causa aparece aqui com dois âncoras: um trecho da frase que
# `diagnostico()` põe em `problemas`, e um trecho do bullet que a explica no
# template. O teste exige que TODO `problemas.append` do diagnóstico caia em
# exatamente uma causa desta tabela — é isso que faz a causa nova falhar.
#
# São 9 `append` para 7 causas de propósito: executor e backup têm cada um dois
# ramos ("nunca deu sinal" / "está atrasado") que o template junta num bullet
# só, porque para quem lê o alerta a ação é a mesma.
CAUSAS_DO_503 = (
    ("disco",     r"Disco em \{",              "disco do servidor"),
    ("executor",  r"O executor",               "o executor parou de dar sinal"),
    ("fila",      r"Há agendamento vencido",   "fila travada"),
    ("execucao",  r"agendamento\(s\) falharam", "o chamado NÃO foi aberto"),
    ("sem_aviso", r"chamado\(s\) criados",     "NENHUM supervisor avisado"),
    ("backup",    r"backup do banco",          "backup do banco atrasado"),
    ("login",     r"login no OTRS",            "o robô não consegue entrar no OTRS"),
)

# O template abre com "uma destas sete coisas". O número por extenso também é
# parte do contrato: sete bullets e a palavra têm de andar juntas.
POR_EXTENSO = {3: "três", 4: "quatro", 5: "cinco", 6: "seis", 7: "sete", 8: "oito"}


def _mensagens_de_problema():
    """O texto de cada `problemas.append(...)` de `diagnostico()`.

    Por AST, e não por regex sobre o fonte. A primeira versão deste helper usava
    `r"problemas\\.append\\((.*?)\\n\\s*\\)"`, que exige quebra de linha antes do
    parêntese de fechamento — casava com os oito `append` de hoje, todos
    multilinha, e ficava CEGO para um `problemas.append("...")` escrito numa
    linha só. Ou seja: a causa nova mais fácil de escrever era justamente a que
    escapava, e o teste seguiria verde dizendo que o template explica tudo.

    O `ast` acha a chamada pela estrutura, não pela aparência, então formatação
    nenhuma esconde uma causa nova.
    """
    import ast
    import inspect
    import textwrap

    import core.saude as saude_mod
    fonte = textwrap.dedent(inspect.getsource(saude_mod.diagnostico))
    arvore = ast.parse(fonte)

    mensagens = []
    for no in ast.walk(arvore):
        if not isinstance(no, ast.Call):
            continue
        alvo = no.func
        if (isinstance(alvo, ast.Attribute) and alvo.attr == "append"
                and isinstance(alvo.value, ast.Name) and alvo.value.id == "problemas"):
            mensagens.append(" ".join(ast.unparse(a) for a in no.args))
    return mensagens


def test_o_template_do_kuma_explica_todas_as_causas_de_503():
    """Causa nova em `saude.py` sem bullet no template = alerta que omite."""
    template = _ler("scripts", "kuma-telegram-template.txt")
    mensagens = _mensagens_de_problema()
    assert len(mensagens) >= len(CAUSAS_DO_503), \
        "não achei os `problemas.append` de diagnostico() — a extração quebrou"

    for texto in mensagens:
        casaram = [nome for nome, no_codigo, _ in CAUSAS_DO_503
                   if re.search(no_codigo, texto)]
        assert len(casaram) == 1, (
            f"este problema de diagnostico() não cai em exatamente uma causa "
            f"conhecida (casou com {casaram}): {texto.strip()[:120]}...\n"
            "Se é uma CAUSA NOVA de 503, ela precisa de um bullet em "
            "scripts/kuma-telegram-template.txt e de uma linha em "
            "CAUSAS_DO_503 — senão o alerta do Kuma vai omiti-la, e quem "
            "receber o 503 vai procurar o motivo entre as causas antigas."
        )

    for nome, _no_codigo, no_template in CAUSAS_DO_503:
        assert no_template in template, (
            f"o template do Kuma não explica mais a causa '{nome}' "
            f"(procurei por {no_template!r}) — o 503 dela chegaria sem motivo"
        )

    bullets = [l for l in template.splitlines() if "•" in l]
    assert len(bullets) == len(CAUSAS_DO_503), (
        f"o template tem {len(bullets)} bullets para {len(CAUSAS_DO_503)} causas "
        f"de 503. Bullet a mais promete uma causa que não existe; a menos, "
        f"esconde uma que existe."
    )
    assert f"destas {POR_EXTENSO[len(CAUSAS_DO_503)]} coisas" in template, (
        f"o template ainda diz outro número: são {len(CAUSAS_DO_503)} causas "
        f"agora, então a frase de abertura precisa dizer "
        f"'{POR_EXTENSO[len(CAUSAS_DO_503)]}'"
    )


# Limiares que decidem o 503 e são ajustáveis por variável de ambiente. O
# template promete que "os limites acima podem ter sido ajustados" e lista
# quais — se a lista fica defasada, quem lê o alerta confere a variável errada
# e conclui que o número do texto é o que vale.
#
# `OTRS_ALERTA_COOLDOWN_H` fica FORA da conta de propósito: ela não decide 503
# nenhum, só espaça o alerta de WhatsApp. O parágrafo do template fala dos
# limites citados nos bullets, e cooldown não é um deles.
ENV_QUE_NAO_E_LIMIAR_DE_503 = {"OTRS_ALERTA_COOLDOWN_H"}

# Divergência CONHECIDA: o parágrafo cita 3 das 6 ajustáveis. Resolver é
# reescrever o parágrafo do template — decisão de quem cuida do texto do
# alerta, não deste teste. Quando as três entrarem lá, esta lista esvazia.
LIMIARES_NAO_CITADOS_CONHECIDOS = {
    "OTRS_HEARTBEAT_MAX_S",
    "OTRS_AG_ERRO_JANELA_H",
    "OTRS_WHATS_SEM_AVISO_JANELA_H",
}


def test_o_template_cita_os_limiares_ajustaveis_por_ambiente():
    """Limiar ajustável e não citado faz quem lê o alerta conferir a variável errada."""
    template = _ler("scripts", "kuma-telegram-template.txt")
    fonte = _ler("core", "saude.py")

    ajustaveis = set(re.findall(r'os\.getenv\(\s*"(OTRS_[A-Z0-9_]+)"', fonte))
    ajustaveis -= ENV_QUE_NAO_E_LIMIAR_DE_503
    assert ajustaveis, "não achei nenhum limiar por env em core/saude.py"

    nao_citados = {nome for nome in ajustaveis if nome not in template}

    assert nao_citados == LIMIARES_NAO_CITADOS_CONHECIDOS, (
        f"limiares ajustáveis que o template NÃO cita = {sorted(nao_citados)}, "
        f"conhecidos = {sorted(LIMIARES_NAO_CITADOS_CONHECIDOS)}. "
        "Apareceu um novo: acrescente-o ao parágrafo de variáveis do "
        "scripts/kuma-telegram-template.txt. Sumiu um: o parágrafo foi "
        "corrigido — tire-o desta lista."
    )


# ==========================================================================
# 3. notificacoes.json -> cidades.json
# ==========================================================================
# ATENÇÃO: `notificacoes.json` NÃO existe no repositório — é configuração de
# runtime, só no servidor. Então não há arquivo real para cruzar aqui, e ler o
# do desenvolvedor daria um teste que passa numa máquina e falha na outra.
#
# O que dá para provar sem o arquivo é o CONTRATO: as chaves de `por_regional`
# e `por_cidade` são casadas por igualdade EXATA com o que vem do
# `cidades.json`. Não há normalização de acento, de caixa nem de espaço no
# meio — quem escrever "Metropolitana Sub 1" onde o cidades.json diz "Metrop.
# Sub 1" não recebe erro nenhum: o supervisor simplesmente para de ser
# notificado, e a única pista é uma linha de INFO no log.
def _notificacoes_montadas(por_regional=None, por_cidade=None):
    """Uma configuração de notificações válida e completa, montada na memória."""
    return {
        "enviar_supervisor": True,
        "supervisores": {"Ana": {"numero": "5534912345678", "ativo": True}},
        "por_regional": por_regional or {},
        "por_cidade": por_cidade or {},
        "copia_fixa": {"ativo": False, "nome": "Fixo", "numero": ""},
    }


def _cidades_e_regionais():
    from core.cidades import carregar_cidades_por_empresa
    for mapa in carregar_cidades_por_empresa().values():
        for cidade, regional in mapa.items():
            yield cidade, regional


def test_atribuicao_por_regional_vale_para_toda_cidade_do_cidades_json():
    """O casamento é por string exata: a chave tem de ser a do cidades.json."""
    from core.notificacoes import resolver_destinos_whatsapp, validar_notificacoes

    regionais = _regionais_do_cidades_json()
    notif = _notificacoes_montadas(por_regional={r: "Ana" for r in regionais})
    assert validar_notificacoes(notif) == [], \
        "uma configuração com as regionais REAIS do cidades.json tem de ser válida"

    sem_supervisor = [
        (cidade, regional) for cidade, regional in _cidades_e_regionais()
        if not resolver_destinos_whatsapp(cidade, regional, notif)
    ]
    assert sem_supervisor == [], (
        f"cidades que não resolveram supervisor nenhum: {sem_supervisor[:5]}. "
        "A chave de `por_regional` é comparada por igualdade exata com a "
        "regional do cidades.json — nem acento nem espaço podem divergir."
    )


def test_excecao_por_cidade_vence_a_regional_e_usa_o_nome_do_cidades_json():
    """`por_cidade` existe porque uma regional pode ter dois supervisores."""
    from core.notificacoes import resolver_destinos_whatsapp

    cidade, regional = next(iter(_cidades_e_regionais()))
    notif = _notificacoes_montadas(por_regional={regional: "Ana"},
                                   por_cidade={cidade: "Bruno"})
    notif["supervisores"]["Bruno"] = {"numero": "5534988887777", "ativo": True}

    assert resolver_destinos_whatsapp(cidade, regional, notif) == \
        [("Supervisor Bruno", "5534988887777")]


# Divergência CONHECIDA (é um buraco de validação, não um dado errado):
# `validar_notificacoes` confere que toda atribuição aponta para um supervisor
# QUE EXISTE, mas não confere o outro lado — se a regional/cidade da chave
# existe no cidades.json. Resultado: renomear uma regional lá desliga a
# notificação daquelas cidades em silêncio, e a tela continua mostrando a
# atribuição como se estivesse valendo.
#
# Resolver exige decisão humana: a validação teria de importar `core.cidades`
# dentro de `core.notificacoes` (hoje os dois módulos não se conhecem) e
# decidir se chave órfã é ERRO, que impede gravar, ou AVISO — como já é o caso
# de "regional sem fila ROT" em `validar_mapa_cidades`. Enquanto ninguém
# decide, este teste fixa o comportamento de HOJE para que a mudança apareça.
def test_chave_de_regional_inexistente_passa_calada_HOJE():
    """Documenta o buraco: chave órfã não é acusada, e o aviso some sem barulho."""
    from core.notificacoes import resolver_destinos_whatsapp, validar_notificacoes

    inexistente = "Metropolitana Sub 1"   # o cidades.json diz "Metrop. Sub 1"
    assert inexistente not in _regionais_do_cidades_json()
    notif = _notificacoes_montadas(por_regional={inexistente: "Ana"},
                                   por_cidade={"Cidade Que Não Existe": "Ana"})

    assert validar_notificacoes(notif) == [], (
        "`validar_notificacoes` passou a acusar chave de regional/cidade que "
        "não existe no cidades.json — ótimo, era o buraco descrito acima. "
        "Troque este teste por um que exija a acusação e apague o comentário."
    )
    # E o efeito prático do buraco, para quem duvidar que ele importa:
    for cidade, regional in _cidades_e_regionais():
        assert resolver_destinos_whatsapp(cidade, regional, notif) == [], \
            "nenhuma cidade real deveria casar com a chave errada"


# ==========================================================================
# 4. CHAVES_EDITAVEIS_PAINEL -> o modelo ConfigPainel (api.py)
# ==========================================================================
# A direção "editável que o PUT recusa" já é coberta por
# `test_o_que_a_leitura_publica_a_escrita_aceita`, em tests/test_api_config.py:
# foi ela que fechou o 422 SILENCIOSO dos dois TIMEOUT_* (o GET publicava
# chaves que o PUT recusava e, com `extra="forbid"`, o pedido inteiro era
# descartado sem gravar nada).
#
# Faltam as outras duas frestas do mesmo par, e as duas são silenciosas:
#
# - Campo declarado no modelo e FORA da lista editável: o Pydantic aceita, e o
#   pedido morre depois em `validar_config_painel` com "não é uma configuração
#   editável pelo painel" — falando de um campo que o próprio esquema da API
#   anuncia. E se um dia a validação sair da frente, a linha
#   `CHAVES_EDITAVEIS_PAINEL[chave]` do `gravar_config` levanta KeyError: 500.
# - TIPO divergente: a lista diz "inteiro" e o modelo diz `str` (ou o
#   contrário). O round-trip ler-e-devolver volta a dar 422 sem gravar nada,
#   que é exatamente o formato do bug original.
TIPO_DO_PAINEL_EM_PYTHON = {
    "texto": str,
    "texto_opcional": str,   # FLOWISP_EMAIL (v1.67.0): em branco é aceito
    "segredo": str,
    "inteiro": int,
    "booleano": bool,
}


def test_o_modelo_de_escrita_nao_declara_chave_fora_da_lista_editavel():
    """Campo que o esquema anuncia e a lista fechada não conhece = 422 confuso."""
    pytest.importorskip("fastapi")
    import api
    from core import CHAVES_EDITAVEIS_PAINEL

    sobrando = set(api.ConfigPainel.model_fields) - set(CHAVES_EDITAVEIS_PAINEL)
    assert not sobrando, (
        f"o PUT /config anuncia campo que a lista editável não conhece: "
        f"{sorted(sobrando)}. Ou entra em CHAVES_EDITAVEIS_PAINEL, ou sai do "
        "modelo — do jeito que está, quem enviar leva 422 dizendo que o campo "
        "não é editável, e é o próprio esquema da API que o oferece."
    )


def test_o_tipo_de_cada_chave_editavel_casa_com_o_do_modelo():
    """Tipo divergente é o mesmo bug dos TIMEOUT_*: 422 no round-trip mais óbvio."""
    pytest.importorskip("fastapi")
    import typing

    import api
    from core import CHAVES_EDITAVEIS_PAINEL

    divergentes = []
    for chave, tipo in CHAVES_EDITAVEIS_PAINEL.items():
        campo = api.ConfigPainel.model_fields.get(chave)
        if campo is None:
            continue   # é a outra direção, já coberta em test_api_config.py
        # `Optional[int]` chega como Union[int, None]: o tipo real é o que
        # sobra depois de tirar o None.
        declarados = [t for t in typing.get_args(campo.annotation) if t is not type(None)]
        declarado = declarados[0] if declarados else campo.annotation
        esperado = TIPO_DO_PAINEL_EM_PYTHON[tipo]
        if declarado is not esperado:
            divergentes.append(f"{chave}: lista diz {tipo}/{esperado.__name__}, "
                               f"modelo diz {getattr(declarado, '__name__', declarado)}")

    assert not divergentes, (
        "tipo divergente entre CHAVES_EDITAVEIS_PAINEL e ConfigPainel: "
        f"{divergentes}. O GET publica no tipo da lista e o PUT valida no tipo "
        "do modelo — ler a configuração e devolvê-la inteira passa a dar 422 "
        "sem gravar nada, que foi o bug dos TIMEOUT_*."
    )


# ==========================================================================
# 5. scripts/otrs-watchdog.sh (ALVOS) -> docker-compose.yml (container_name)
# ==========================================================================
# O watchdog é a rede de segurança abaixo do `restart: unless-stopped`, que já
# provou não bastar neste box (queda de energia de 16/08/2026: quatro
# containers Exited(255), `RestartCount=0`, 8h30 fora do ar). Ele age por NOME,
# e nome errado falha nos dois sentidos ao mesmo tempo e em silêncio: vigia um
# container que não existe (uma linha "NAO EXISTE" perdida no log dele) e
# deixa de vigiar o que existe (nada, nenhuma linha).
#
# Os nomes ainda misturam separador de propósito — `otrs_api` com underscore,
# `otrs-watchdog` com hífen —, então isto não é conferível de cabeça.
#
# ALVO QUE NÃO ESTÁ NO COMPOSE NÃO É ERRO: o Evolution GO é outro projeto no
# mesmo servidor e entrou na lista porque a mesma queda o derrubou por 27h — em
# 17/08 o executor criou o chamado 2026081762000291 e o aviso de WhatsApp não
# saiu. Por isso a lista abaixo, e não uma igualdade entre os dois conjuntos.
#
# O `uptime-kuma` é app do ZimaOS, fora do nosso compose, e entrou na vigilância
# em 28/08 por um motivo diferente dos outros: ele não faz parte do sistema, ele
# é quem CONTA que o sistema caiu. Se uma queda o deixasse para trás como deixou
# os quatro do OTRS, o silêncio deixaria de significar "nada quebrou" e passaria
# a significar "ninguém mais avisa" — a única falha deste box que se esconde
# sozinha.
# A Evolution e o Postgres dela saíram daqui em 11/10/2026 junto com o ALVOS:
# o canal de aviso mudou para a VPS e o watchdog do ZimaOS não pode religar a
# instância velha (ver `tests/test_watchdog_alvos.py`).
ALVOS_DE_FORA_DO_COMPOSE = {"uptime-kuma"}

# O watchdog não pode se vigiar: ele é quem estaria parado. Quem o levanta é o
# `restart: unless-stopped` dele — que funciona, porque foi o que trouxe de
# volta o `cloudflared-watchdog` naquele mesmo boot.
CONTAINER_DO_PROPRIO_WATCHDOG = "otrs-watchdog"

# O simétrico de ALVOS_DE_FORA_DO_COMPOSE: containers que ESTÃO no compose do
# ZimaOS e que o watchdog NÃO pode iniciar.
#
# Depois do corte de 11/10/2026 estes quatro estão parados lá de propósito —
# são o rollback, com o banco intacto. Iniciá-los poria um SEGUNDO executor no
# ar, com um `historico.db` que não enxerga o da VPS: `reivindicar_agendamento()`
# e a trava de automação protegem dentro de UM host, então duas instâncias vivas
# significam chamado DUPLICADO numa fila que equipe de campo atende. Não tem
# desfazer.
#
# O gatilho era real e estava à mão: o próprio `otrs-watchdog` ficou parado
# junto com eles no corte, e "religar o watchdog" é o conserto que alguém
# tentaria para a Evolution — que ficou no ZimaOS e está na cadeia de aviso —
# voltar a ser vigiada.
#
# QUANDO ISTO TEM DE ESVAZIAR: no dia em que o ZimaOS voltar a ser produção. Aí
# os quatro voltam ao ALVOS na MESMA mudança, e o executor da VPS para antes.
NAO_VIGIADOS_DE_PROPOSITO = {"otrs_api", "otrs_web", "otrs_executor", "otrs_backup"}


def _alvos_do_watchdog():
    achado = re.search(r'^ALVOS="([^"]*)"', _ler("scripts", "otrs-watchdog.sh"), re.M)
    assert achado, "não achei a linha ALVOS= em scripts/otrs-watchdog.sh"
    return set(achado.group(1).split())


def _containers_do_compose():
    nomes = set(re.findall(r"^\s*container_name:\s*(\S+)\s*$",
                           _ler("docker-compose.yml"), re.M))
    assert nomes, "não achei nenhum container_name no docker-compose.yml"
    return nomes


def test_o_watchdog_vigia_todo_container_do_compose_menos_os_declarados():
    """Container declarado e não vigiado é o cenário de 16/08 se repetindo.

    A comparação é de IGUALDADE, não de contenção, e isso é o ponto: ela falha
    nas duas direções. Um container que sai do ALVOS sem estar declarado em
    `NAO_VIGIADOS_DE_PROPOSITO` fica sem quem o levante; e um dos quatro do
    rollback que VOLTE ao ALVOS também falha aqui, porque a exceção deixaria de
    bater — que é a proteção contra chamado duplicado.
    """
    esperados = _containers_do_compose() - {CONTAINER_DO_PROPRIO_WATCHDOG}
    desvigiados = esperados - _alvos_do_watchdog()

    assert desvigiados == NAO_VIGIADOS_DE_PROPOSITO, (
        f"containers do docker-compose.yml fora do ALVOS= do watchdog: "
        f"{sorted(desvigiados)}, declarados = {sorted(NAO_VIGIADOS_DE_PROPOSITO)}. "
        "Se um deles ficar Exited depois de um boot atrapalhado, ninguém o "
        "levanta — foi assim que o sistema passou 8h30 fora do ar. Se a ausência "
        "for proposital, declare em NAO_VIGIADOS_DE_PROPOSITO e diga lá por quê."
    )


def test_todo_alvo_do_watchdog_existe_no_compose_ou_esta_declarado_como_de_fora():
    """Typo em ALVOS= some nas duas pontas: vigia o inexistente, larga o existente."""
    de_fora = _alvos_do_watchdog() - _containers_do_compose()

    assert de_fora == ALVOS_DE_FORA_DO_COMPOSE, (
        f"alvos do watchdog que não estão no docker-compose.yml = "
        f"{sorted(de_fora)}, esperados = {sorted(ALVOS_DE_FORA_DO_COMPOSE)}. "
        "Um nome novo aqui costuma ser ERRO DE DIGITAÇÃO (repare que os nomes "
        "misturam `_` e `-`): o watchdog registraria 'NAO EXISTE' para ele e "
        "deixaria o container de verdade sem vigia. Se for mesmo um container "
        "de outro projeto no mesmo servidor, acrescente-o a "
        "ALVOS_DE_FORA_DO_COMPOSE."
    )


def test_as_instrucoes_de_instalacao_do_watchdog_usam_o_nome_do_compose():
    """O cabeçalho manda `docker restart <nome>` — e é o compose que dá o nome."""
    script = _ler("scripts", "otrs-watchdog.sh")
    assert CONTAINER_DO_PROPRIO_WATCHDOG in _containers_do_compose(), (
        f"o container_name '{CONTAINER_DO_PROPRIO_WATCHDOG}' sumiu do "
        "docker-compose.yml; as constantes deste arquivo precisam acompanhar"
    )
    assert f"docker restart {CONTAINER_DO_PROPRIO_WATCHDOG}" in script, (
        "as instruções de instalação no cabeçalho do watchdog reiniciam um "
        "container com outro nome — quem seguir o passo a passo atualiza o "
        "script e deixa o watchdog rodando a versão velha, sem erro nenhum."
    )


# ==========================================================================
# 6. scripts/backup_historico.py (MARCADOR) -> core/saude.py (BACKUP_MARCADOR)
# ==========================================================================
# Quem escreve e quem lê o marcador são processos diferentes, em containers
# diferentes, que nunca se importam: o `otrs_backup` grava e o `/saude` lê. Se
# o nome ou a pasta divergirem, `ultimo_backup()` devolve None e o /saude passa
# a dizer "Nunca houve backup do banco" com o backup rodando perfeitamente —
# 503 permanente por causa nenhuma, que é como um monitor deixa de ser lido.
#
# O marcador é gravado em DUAS pastas (a dos backups e a do banco). A que
# interessa a este par é a do BANCO: o disco dos backups só é montado no
# container de backup, então é de `logs/` que o /saude lê.
def test_o_nome_do_marcador_de_backup_e_o_mesmo_dos_dois_lados():
    from core import saude
    from scripts import backup_historico as bkp

    assert os.path.basename(saude.BACKUP_MARCADOR) == bkp.MARCADOR, (
        f"o backup grava '{bkp.MARCADOR}' e o /saude procura "
        f"'{os.path.basename(saude.BACKUP_MARCADOR)}'. Com os nomes "
        "divergindo, o /saude alarma 'nunca houve backup' para sempre."
    )


def test_o_marcador_e_gravado_na_mesma_pasta_que_a_saude_le():
    """Em produção as duas pontas apontam para `logs/` — por caminhos diferentes.

    O backup grava ao lado do BANCO DE ORIGEM (`/app/logs/historico.db` dentro
    do container); o /saude lê de `LOG_DIR`. São dois caminhos calculados de
    formas independentes, e é a igualdade entre eles que faz o marcador ser
    encontrado.
    """
    from core import banco, saude
    from core.config import LOG_DIR
    from scripts import backup_historico as bkp

    assert os.path.dirname(saude.BACKUP_MARCADOR) == LOG_DIR
    assert os.path.dirname(banco.HISTORICO_DB_PATH) == LOG_DIR, \
        "o marcador acompanha o banco; se o banco sair de LOG_DIR, este par quebra"
    assert os.path.basename(os.path.dirname(bkp.ORIGEM)) == os.path.basename(LOG_DIR), (
        f"o backup grava o marcador ao lado de '{bkp.ORIGEM}' e o /saude o "
        f"procura em '{LOG_DIR}' — as duas pastas precisam ser a mesma "
        "(`logs/`, o único bind mount que todos os containers enxergam)."
    )


def test_a_saude_le_o_marcador_que_o_backup_acabou_de_gravar(core, tmp_path):
    """A prova de ponta a ponta do par, em milissegundos e sem container nenhum.

    Usa a fixture `core` porque toca disco — e ela reproduz o layout de
    produção onde ele importa: o banco e o marcador na MESMA pasta. É por isso
    que gravar ao lado do banco e ler de LOG_DIR dá no mesmo lugar.

    NÃO substitui os dois testes de constante acima, e a razão é a fixture: o
    `conftest.py` redireciona `BACKUP_MARCADOR` para um caminho com o nome
    `ultimo-backup.json` ESCRITO À MÃO na lista `_CAMINHOS`. Ou seja, renomear
    o marcador só do lado de `core/saude.py` passaria por aqui sem alarde — o
    teste estaria lendo o nome da fixture, não o do produto. Quem pega esse
    caso é `test_o_nome_do_marcador_de_backup_e_o_mesmo_dos_dois_lados`,
    conferido por mutação.
    """
    from core import banco, saude
    from scripts import backup_historico as bkp

    with sqlite3.connect(banco.HISTORICO_DB_PATH) as conn:
        conn.execute("CREATE TABLE chamados (id INTEGER PRIMARY KEY, assunto TEXT)")
        conn.execute("INSERT INTO chamados (assunto) VALUES ('Troca de postes')")

    resumo = bkp.fazer_backup(origem=banco.HISTORICO_DB_PATH,
                              destino_dir=str(tmp_path / "backups"), manter=3)

    lido = saude.ultimo_backup()
    assert lido is not None, (
        "o /saude não achou o marcador que o backup acabou de gravar — "
        f"gravado como '{bkp.MARCADOR}' ao lado do banco, procurado em "
        f"'{saude.BACKUP_MARCADOR}'. É o alarme falso permanente de "
        "'nunca houve backup'."
    )
    assert lido["arquivo"] == resumo["arquivo"]
    assert lido["chamados"] == 1
    assert lido["quando"].tzinfo is not None, \
        "sem fuso, o `agora_br() - quando` do diagnostico() derruba o /saude inteiro"


# ==========================================================================
# A trava de automação só é solta por quem a tomou
# ==========================================================================
# Cada execução abre um Chrome inteiro e usa a MESMA sessão do OTRS. A trava
# existe para que isso não aconteça duas vezes em paralelo — e até esta versão
# `liberar_lock_automacao()` apagava o arquivo sem olhar de quem era.
#
# O caminho para o estrago não é hipotético: basta uma execução passar dos 15
# minutos de `AUTOMACAO_LOCK_TIMEOUT_MIN` para o dono seguinte assumir a trava
# e o `finally` do primeiro derrubá-la ao terminar — dois Chromes na mesma
# sessão, que é exatamente o que a trava existe para impedir.

def test_liberar_com_dono_errado_preserva_a_trava(core):
    from core import seguranca as s

    conseguiu, _ = s.adquirir_lock_automacao(quem="agendamento #7")
    assert conseguiu

    assert s.liberar_lock_automacao(quem="consulta de status") is False
    assert s.automacao_em_andamento()["quem"] == "agendamento #7", \
        "a trava do outro não pode ser derrubada"


def test_liberar_com_o_proprio_dono_solta(core):
    from core import seguranca as s

    s.adquirir_lock_automacao(quem="agendamento #7")

    assert s.liberar_lock_automacao(quem="agendamento #7") is True
    assert s.automacao_em_andamento() is None


def test_liberar_sem_dono_ainda_solta_a_trava_orfa(core):
    """`quem=None` apaga SEM conferir, e isso é o desenho, não descuido.

    É o caminho que `adquirir_lock_automacao()` usa para limpar trava de
    processo morto: o dono registrado ali é justamente quem nunca mais vai
    soltá-la. Exigir dono neste caminho faria uma trava órfã travar o sistema
    para sempre — pior que o problema original.
    """
    from core import seguranca as s

    s.adquirir_lock_automacao(quem="processo que morreu")

    assert s.liberar_lock_automacao() is True
    assert s.automacao_em_andamento() is None


def test_trava_expirada_ainda_e_limpa_mesmo_sendo_de_outro(core, monkeypatch):
    """A expiração não pode regredir: é ela que destrava execução que morreu."""
    import json as _json
    from datetime import timedelta

    from core import seguranca as s

    s.adquirir_lock_automacao(quem="processo que morreu")
    # Envelhece a trava no proprio arquivo: e o que o disco teria depois de um
    # container morrer no meio da execucao.
    velho = core.agora_br() - timedelta(minutes=s.AUTOMACAO_LOCK_TIMEOUT_MIN + 1)
    with open(s.AUTOMACAO_LOCK_FILE, "w", encoding="utf-8") as fh:
        _json.dump({"inicio": velho.isoformat(), "quem": "processo que morreu"}, fh)

    conseguiu, _ = s.adquirir_lock_automacao(quem="agendamento #9")

    assert conseguiu, "trava órfã tem que ser limpa mesmo sendo de outro dono"
    assert s.automacao_em_andamento()["quem"] == "agendamento #9"


# ==========================================================================
# A falha ao gravar o .bak vira aviso, não silêncio
# ==========================================================================
# O `.bak` é a única cópia de recuperação de arquivos cuja corrupção derruba o
# app inteiro (`cidades.json` sem forma válida impede carregar a lista de
# cidades). Falhar a cópia NÃO bloqueia a gravação — a causa mais provável é
# disco cheio, e é justamente quando o operador precisa conseguir salvar — mas
# deixa de ser um WARNING que ninguém lê: sobe pela resposta da API até a tela.

def test_bak_que_falha_avisa_e_nao_impede_a_gravacao(core, tmp_path, monkeypatch):
    import json as _json

    from core import arquivos as a

    alvo = str(tmp_path / "config.json")
    with open(alvo, "w", encoding="utf-8") as fh:
        _json.dump({"versao": "antiga"}, fh)

    # O `.bak` nao e copia de arquivo: passa pelo mesmo `_escrever_atomico`
    # da gravacao principal. Falho SO a escrita cujo destino termina em .bak,
    # senao derrubaria tambem a gravacao que o teste precisa ver acontecer.
    real = a._escrever_atomico

    def falha_so_no_bak(destino, conteudo):
        if destino.endswith(".bak"):
            raise OSError("No space left on device")
        return real(destino, conteudo)
    monkeypatch.setattr(a, "_escrever_atomico", falha_so_no_bak)

    aviso = a.gravar_json_atomico(alvo, {"versao": "nova"})

    assert aviso and ".bak" in aviso, "a falha da cópia tem que virar aviso legível"
    with open(alvo, encoding="utf-8") as fh:
        assert _json.load(fh) == {"versao": "nova"}, \
            "a gravação principal não pode ser bloqueada pela cópia"


def test_bak_que_funciona_nao_inventa_aviso(core, tmp_path):
    import json as _json

    from core import arquivos as a

    alvo = str(tmp_path / "config.json")
    with open(alvo, "w", encoding="utf-8") as fh:
        _json.dump({"versao": "antiga"}, fh)

    assert a.gravar_json_atomico(alvo, {"versao": "nova"}) is None, \
        "aviso que aparece sempre deixa de ser lido"
    with open(alvo + ".bak", encoding="utf-8") as fh:
        assert _json.load(fh) == {"versao": "antiga"}, "o .bak guarda o ANTERIOR"


# --------------------------------------------------------------------------
# 8. docker-compose.yml -> os caminhos ABSOLUTOS gravados dentro do banco
# --------------------------------------------------------------------------
# O banco guarda caminho absoluto de anexo. Medido em producao (09/10/2026):
# 61 registros com ["/app/agendamentos_anexos/<uuid>.png"] em `arquivos_json`,
# e core/executor.py filtra esses caminhos por os.path.isfile() sobre a STRING
# LITERAL.
#
# Consequencia: montar o codigo em qualquer destino que nao seja /app faz o
# anexo DESAPARECER do chamado em silencio. Nao vira AG_ERRO, nao entra em
# core/saude.py, nao acende 503, nao manda WhatsApp. O chamado nasce sem a foto
# da obra -- que e justamente o que a escolha do artigo na divisao existe para
# preservar (convencao 4) -- e ninguem fica sabendo.
#
# Ate aqui /app era HABITO: os quatro servicos coincidiam. Na migracao para o
# VPS alguem vai reescrever esses volumes, e o lado de origem MUDA
# (/DATA/AppData/otrs-bot deixa de existir). Este teste trava o lado que NAO
# pode mudar.
DESTINO_DO_CODIGO = "/app"

# Servicos que montam o codigo da aplicacao. O `watchdog` fica de fora de
# proposito: ele monta /DATA/AppData/otrs-watchdog em /watchdog, e e outro
# programa -- nao le o banco nem abre chamado.
SERVICOS_COM_CODIGO = {"otrs_executor", "otrs_api", "otrs_web", "otrs_backup"}


# Os dois composes: o do ZimaOS e o da VPS ARM. Os invariantes abaixo valem
# nos DOIS -- divergir no destino do volume quebra os caminhos absolutos que o
# banco guarda, e divergir na imagem faz um host rodar navegador diferente do
# outro, que e exatamente a variavel que a Fase 0 existiu para eliminar.
COMPOSES = ["docker-compose.yml", "docker-compose.vps.yml"]


def _blocos_de_servico(arquivo="docker-compose.yml"):
    """Corta o compose em (container_name, texto do bloco). Regex, nao YAML:
    este arquivo ja le o compose assim (ver secao 5) e nao vale trazer uma
    dependencia nova para quatro linhas."""
    texto = _ler(arquivo)
    # Um servico comeca em 4 espacos + nome + ':' e vai ate o proximo.
    partes = re.split(r"^ {4}(?=[a-z_]+:\s*$)", texto, flags=re.M)
    blocos = {}
    for parte in partes:
        m = re.search(r"^\s*container_name:\s*(\S+)", parte, re.M)
        if m:
            blocos[m.group(1)] = parte
    return blocos


@pytest.mark.parametrize("compose", COMPOSES)
def test_todo_servico_com_codigo_monta_em_app(compose):
    """O DESTINO do bind mount precisa ser /app nos quatro. A ORIGEM pode ser
    o que o host quiser -- e muda mesmo entre ZimaOS e VPS."""
    blocos = _blocos_de_servico(compose)
    faltando = SERVICOS_COM_CODIGO - set(blocos)
    assert not faltando, f"servicos sumiram do compose: {sorted(faltando)}"

    for nome in sorted(SERVICOS_COM_CODIGO):
        destinos = re.findall(r"^\s*-\s*[^\s:]+:(\S+)\s*$", blocos[nome], re.M)
        assert DESTINO_DO_CODIGO in destinos, (
            f"em {compose}, o servico {nome} nao monta nada em {DESTINO_DO_CODIGO} (destinos: {destinos}). "
            f"O banco guarda caminho absoluto /app/agendamentos_anexos/...; mudar o "
            f"ponto de montagem faz o anexo sumir do chamado SEM erro nenhum."
        )


@pytest.mark.parametrize("compose", COMPOSES)
def test_todo_servico_com_codigo_tem_working_dir_app(compose):
    """`working_dir` precisa casar com o destino: o `pip install -r
    requirements-*.txt` do command e relativo, e os caminhos do banco sao
    absolutos. Os dois apontam para o mesmo lugar ou nada funciona."""
    blocos = _blocos_de_servico(compose)
    for nome in sorted(SERVICOS_COM_CODIGO):
        m = re.search(r"^\s*working_dir:\s*(\S+)", blocos[nome], re.M)
        assert m, f"{nome} esta sem working_dir em {compose}"
        assert m.group(1) == DESTINO_DO_CODIGO, (
            f"em {compose}, {nome} tem working_dir={m.group(1)!r}, esperado {DESTINO_DO_CODIGO!r}"
        )


def test_nenhum_servico_declara_entrypoint_de_imagem_antiga():
    """`/docker-entrypoint.sh` era arquivo da cimg/python:3.11-browsers.

    Os quatro servicos o declaravam na mao, repetindo o default da propria
    imagem, e o que ele fazia (subir `Xvfb :99`) estava MORTO em producao --
    `ps` no container mostrava so `sh` e `python`, com MODO_HEADLESS=True.
    Com a imagem propria o arquivo nao existe: se alguem reintroduzir a chave,
    os quatro containers morrem no arranque, antes de qualquer linha de Python,
    e o erro nao parece em nada com "faltou ajustar o compose".
    """
    texto = _ler("docker-compose.yml")
    assert "/docker-entrypoint.sh" not in texto, (
        "o compose voltou a citar /docker-entrypoint.sh, que so existia na imagem cimg"
    )


def test_a_imagem_do_compose_e_a_que_o_dockerfile_constroi():
    """A tag carrega a versao do Chromium, e e ela que da reprodutibilidade:
    a imagem e construida uma vez e `pull_policy: never` impede troca por
    acidente. Se o Dockerfile mudar de base sem a tag mudar, o container
    continua rodando a imagem velha e ninguem percebe."""
    texto = _ler("docker-compose.yml")
    imagens = set(re.findall(r"^\s*image:\s*(\S+)", texto, re.M))
    do_app = {i for i in imagens if i.startswith("otrsbot/")}
    assert len(do_app) == 1, f"esperava UMA imagem propria no compose, achei {sorted(do_app)}"

    # Nas linhas `image:`, nao no arquivo: o cabecalho CITA a cimg de proposito,
    # para registrar o que mudou e por que. Teste que proibisse a palavra
    # apagaria o historico junto com o defeito.
    assert not [i for i in imagens if i.startswith("cimg/")], (
        f"o compose ainda USA a cimg, que e amd64-only e nao tem chromedriver: {sorted(imagens)}"
    )
    dockerfile = _ler("Dockerfile")
    assert "python:3.11-slim-bookworm" in dockerfile, (
        "a base precisa ser bookworm: o chromium do trixie depende de libasound2t64, "
        "nome diferente, e a tag flutuante python:3.11-slim ja aponta para trixie"
    )
    # Os pacotes que o apt INSTALA, nao a palavra solta: os comentarios deste
    # Dockerfile explicam longamente por que o chromium-driver importa, e
    # procurar a palavra no arquivo inteiro passava verde com a linha de
    # instalacao removida. Mutacao pegou.
    bloco = re.search(r"apt-get install[^\n]*\n((?:\s+\S+\s*\\\n)+)", dockerfile)
    assert bloco, "nao achei o bloco de apt-get install no Dockerfile"
    pacotes = {l.strip().rstrip("\\").strip() for l in bloco.group(1).splitlines()}
    for exigido in ("chromium", "chromium-driver"):
        assert exigido in pacotes, (
            f"o Dockerfile nao instala {exigido!r} (instala: {sorted(pacotes)}). "
            f"E o par chromium/chromium-driver do apt que garante as versoes casadas; "
            f"sem o driver volta-se ao webdriver_manager, que NAO publica build aarch64."
        )


# --------------------------------------------------------------------------
# 9. docker-compose.vps.yml -> as decisoes que so valem num host PUBLICO
# --------------------------------------------------------------------------
# A VPS tem IP publico e divide a maquina com 11 containers, entre eles um
# sistema financeiro e o portao MQTT. As tres regras abaixo sao o que separa
# "exposicao declarada no arquivo" de "exposicao herdada do host" -- e a
# segunda e a forma EXATA do incidente da v1.41.3, em que uma configuracao
# correta em LAN virou universal ao publicar.
VPS = "docker-compose.vps.yml"


def test_vps_nao_usa_network_mode_host():
    """`host` poria a 4500 na interface publica, e a unica contencao seria a
    security list da Oracle -- regra remota, invisivel de dentro da maquina e
    que ninguem revisa. No ZimaOS `host` e inofensivo porque e LAN."""
    # A CHAVE yaml, nao a palavra: o cabecalho deste compose explica longamente
    # por que `network_mode` nao e usado, e procurar a palavra no arquivo
    # inteiro falha contra o proprio comentario. Mutacao pegou -- e e a terceira
    # vez nesta base que um teste meu afirma uma palavra que vive na prosa.
    usos = re.findall(r"^\s*network_mode:\s*(\S+)", _ler(VPS), re.M)
    assert not usos, (
        f"o compose da VPS voltou a usar network_mode={usos}; num host com IP publico "
        f"isso entrega a porta do painel a internet por heranca, nao por decisao"
    )


def test_vps_so_publica_porta_em_loopback():
    """Quem expoe para o mundo e o Caddy/cloudflared que ja roda na maquina,
    com TLS e com o hostname que a equipe usa. O app nao decide exposicao."""
    publicadas = re.findall(r'^\s*-\s*"([^"]+:\d+:\d+)"', _ler(VPS), re.M)
    assert publicadas, "nenhuma porta publicada no compose da VPS -- o painel ficaria inalcancavel"
    for p in publicadas:
        assert p.startswith("127.0.0.1:"), (
            f"porta publicada fora do loopback no compose da VPS: {p!r}. "
            f"Num host com IP publico isso e a internet inteira."
        )


def test_vps_nao_publica_a_api():
    """A API alcanca o `.env`, onde mora a senha do OTRS. Na VPS ela nao tem
    porta NENHUMA: existe so na rede interna do compose. E mais forte que o
    127.0.0.1 do ZimaOS -- nao ha porta para alguem encostar nem por engano
    de firewall."""
    bloco = _blocos_de_servico(VPS)["otrs_api"]
    assert not re.search(r"^\s*ports:", bloco, re.M), (
        "a API passou a publicar porta na VPS; ela deve existir so na rede interna"
    )


def test_vps_nao_sobe_o_executor_por_padrao():
    """A trava contra DOIS executores, e ela precisa ser declarada.

    Durante a Fase 1 o executor do ZimaOS continua no ar. Dois executores vivos
    sao dois historico.db que nao se enxergam: `reivindicar_agendamento()` e
    `adquirir_lock_automacao()` protegem dentro de UM host e passam a valer
    zero. O desfecho e chamado duplicado na fila que uma equipe de campo
    atende -- e chamado duplicado nao tem desfazer.

    `profiles` transforma "lembre-se de nao subir o executor" em algo que o
    `docker compose up -d` respeita sozinho.
    """
    bloco = _blocos_de_servico(VPS)["otrs_executor"]
    assert re.search(r"^\s*profiles:", bloco, re.M), (
        "o executor da VPS perdeu o `profiles`: um `docker compose up -d` passaria "
        "a subir DOIS executores contra o mesmo OTRS, cada um com seu banco"
    )


def test_o_front_da_vps_sabe_achar_a_api_sem_host_network():
    """Sem `network_mode: host`, `127.0.0.1:4600` vira o PROPRIO container do
    front. `OTRS_API_INTERNA` existe para isso (web_server.py:43) -- e por
    isso a migracao nao muda uma linha de codigo."""
    bloco = _blocos_de_servico(VPS)["otrs_web"]
    m = re.search(r"OTRS_API_INTERNA:\s*\"?([^\"\s]+)", bloco)
    assert m, "o front da VPS nao define OTRS_API_INTERNA e tentaria 127.0.0.1:4600"
    assert "127.0.0.1" not in m.group(1), (
        f"OTRS_API_INTERNA={m.group(1)!r} aponta para loopback; sem host network "
        f"isso e o proprio container do front, nao a API"
    )
    assert "otrs_api" in m.group(1), f"esperava o nome do servico da API, veio {m.group(1)!r}"


def test_o_backup_da_vps_nao_aponta_para_o_disco_do_zimaos():
    """`/media/HDD-Storage` nao existe na VPS. Com bind mount para caminho
    inexistente o Docker CRIA o diretorio vazio e o backup passa a gravar ali,
    calado -- o pior desfecho: parece configurado e nao protege nada."""
    bloco = _blocos_de_servico(VPS)["otrs_backup"]
    assert "/media/HDD-Storage" not in bloco, (
        "o compose da VPS aponta o backup para o disco do ZimaOS, que nao existe la"
    )
    assert ":/backups" in bloco, "o servico de backup da VPS ficou sem destino montado"


def test_os_dois_composes_usam_a_MESMA_imagem():
    """O ganho inteiro da Fase 0 depende disto.

    A v1.52.0 trocou a imagem para eliminar o navegador como VARIAVEL da
    migracao: ZimaOS e VPS rodam Chromium 154.0.8037.92 com chromedriver
    pareado, medido nos dois. Se os composes divergirem na tag, a migracao
    volta a trocar arquitetura E navegador na mesma mudanca -- que e
    exatamente o que a Fase 0 existiu para evitar, e ninguem perceberia,
    porque cada host funcionaria sozinho.
    """
    # POR SERVICO, nao pelo conjunto de imagens do arquivo: trocar a imagem de
    # UM servico deixa o conjunto com um elemento so e passava verde. Mutacao
    # pegou -- e e o mesmo erro de olhar o agregado em vez de cada caso.
    tags = {}
    for compose in COMPOSES:
        blocos = _blocos_de_servico(compose)
        for nome in sorted(SERVICOS_COM_CODIGO):
            m = re.search(r"^\s*image:\s*(\S+)", blocos[nome], re.M)
            assert m, f"{nome} esta sem image em {compose}"
            assert m.group(1).startswith("otrsbot/"), (
                f"em {compose}, {nome} usa {m.group(1)!r} em vez da imagem propria"
            )
            tags[f"{compose}:{nome}"] = m.group(1)

    assert len(set(tags.values())) == 1, (
        f"os composes divergiram de imagem: {tags}. "
        f"Os dois hosts precisam rodar o MESMO navegador, ou a migracao volta a "
        f"trocar arquitetura e navegador de uma vez."
    )


def test_o_token_do_tunel_nao_esta_no_compose_versionado():
    """O compose vai para o git; o token da entrada publica nao pode ir junto.

    Um TUNNEL_TOKEN e credencial de ENTRADA: quem o tem publica o proprio
    servico no hostname da equipe. Ele vive num env_file fora do repositorio,
    e o `env_file` e deliberado em vez de `environment:` — o docker compose le
    sozinho o `.env` do diretorio do projeto, que aqui e o `.env` DA APLICACAO,
    com a senha do OTRS; interpolar qualquer coisa a partir dali e caminho para
    segredo vazar para o arquivo errado.

    O teste olha o VALOR, nao a palavra: o comentario do servico explica
    longamente por que o token nao fica aqui, e proibir a palavra reprovaria a
    propria explicacao — erro que ja cometi tres vezes nesta base.
    """
    texto = _ler(VPS)
    atribuicoes = re.findall(r"TUNNEL_TOKEN\s*[:=]\s*(\S+)", texto)
    assert not atribuicoes, (
        f"ha TUNNEL_TOKEN com valor no compose versionado: {atribuicoes}. "
        f"Ele pertence ao env_file fora do git."
    )
    assert re.search(r"^\s*env_file:", _blocos_de_servico(VPS)["otrs_cloudflared"], re.M), (
        "o cloudflared perdeu o env_file e passaria a depender de variavel "
        "interpolada do .env da aplicacao"
    )


def test_a_tela_reconhece_a_mensagem_do_guarda_de_duplicata():
    """A aba Agendados esconde o "Reabrir" do erro de `ChamadoJaExiste` pelo
    INÍCIO da mensagem que o executor grava. Se um dos dois mudar o texto, o
    botão volta a aparecer e reabrir vira um laço de volta ao mesmo erro."""
    import re
    from pathlib import Path
    raiz = Path(__file__).resolve().parent.parent
    js = (raiz / "web" / "src" / "agendados-dados.js").read_text(encoding="utf-8")
    prefixo = re.search(r"PREFIXO_JA_EXISTE = '([^']+)'", js).group(1)
    executor = (raiz / "core" / "executor.py").read_text(encoding="utf-8")

    assert f'"{prefixo} no OTRS "' in executor
