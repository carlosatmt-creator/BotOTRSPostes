"""Mapa cidade -> regional, por empresa (cidades.json).

`carregar_cidades_por_empresa()` LEVANTA exceção em vez de chamar st.stop():
quem decide como mostrar o erro é a interface, não o núcleo.
"""
import json
import logging
import os

from core.arquivos import gravar_json_atomico
from core.config import BASE_DIR

logger = logging.getLogger(__name__)


class CidadesIndisponiveis(Exception):
    """cidades.json ausente ou inválido — o app não pode operar sem ele."""

# --- CARREGAMENTO DE CIDADES (arquivo externo cidades.json) ---
# As listas de cidades por empresa ficam em cidades.json, na mesma pasta deste
# script. Isso facilita adicionar/remover cidades sem precisar mexer no código
# (antes eram ~100 linhas de dicionário direto no código da tela).
CIDADES_JSON_PATH = os.path.join(BASE_DIR, "cidades.json")

def _conferir_formato(dados):
    """Garante que o JSON lido é mesmo `{empresa: {cidade: regional}}`.

    JSON válido não quer dizer estrutura válida: um arquivo com uma LISTA no
    topo (ou com uma lista no lugar do mapa de uma empresa) passava reto.
    Quem pagava era `recarregar_cidades_se_mudou()`, que faz
    `CIDADES_POR_EMPRESA.clear()` e só então `.update(novo)` — o `update` com
    algo que não é mapa levanta DEPOIS do `clear()` e deixa o processo com o
    mapa VAZIO, exatamente o oposto do que aquela função promete ("mantém o
    mapa anterior"). Dali em diante todo agendamento falharia na validação com
    "cidade não cadastrada", e nada apontaria o arquivo como culpado.

    Levanta `ValueError` de propósito: serve tanto à LEITURA (que traduz para
    `CidadesIndisponiveis`) quanto à GRAVAÇÃO. No `PUT /cidades/{empresa}` da
    API o `except (OSError, ValueError)` já existente vira um 500 **com a
    mensagem acima dentro** ("Não foi possível gravar: ..."); uma
    `CidadesIndisponiveis` escaparia daquele `except` e daria o 500 genérico
    do FastAPI, sem dizer o que estava errado.
    """
    if not isinstance(dados, dict):
        raise ValueError(
            "O arquivo `cidades.json` precisa ser um objeto {empresa: {cidade: regional}}."
        )
    for empresa, mapa in dados.items():
        if not isinstance(mapa, dict):
            raise ValueError(
                f"Em `cidades.json`, a empresa '{empresa}' precisa ser um objeto "
                f"{{cidade: regional}}."
            )
    return dados


def carregar_cidades_por_empresa():
    try:
        with open(CIDADES_JSON_PATH, "r", encoding="utf-8") as f:
            return _conferir_formato(json.load(f))
    except FileNotFoundError:
        logger.error(f"❌ Arquivo cidades.json não encontrado em {CIDADES_JSON_PATH}")
        raise CidadesIndisponiveis(
            "Arquivo `cidades.json` não encontrado. Ele precisa estar na raiz do "
            "projeto. O sistema não pode continuar sem essa lista de cidades."
        )
    except json.JSONDecodeError as e:
        logger.error(f"❌ cidades.json inválido: {e}")
        raise CidadesIndisponiveis(
            f"O arquivo `cidades.json` está com um erro de formatação: {e}"
        )
    except (OSError, UnicodeDecodeError) as e:
        # Qualquer OUTRO problema de leitura (permissão, arquivo virou
        # diretório, byte inválido) também precisa sair como
        # `CidadesIndisponiveis`, e não como o erro cru.
        #
        # Não é só cosmética: quem chama isto em produção é
        # `recarregar_cidades_se_mudou()`, de dentro de `executar_agendamento`.
        # Lá, um erro que NÃO seja `CidadesIndisponiveis` escapa do `except`
        # da função e cai no cercado que marca o agendamento como AG_ERRO — ou
        # seja, uma falha passageira ao reler um arquivo de apoio faria o
        # chamado NÃO ser aberto, mesmo com o mapa de cidades intacto em
        # memória. É o desfecho que este projeto inteiro existe para evitar.
        logger.error(f"❌ cidades.json ilegível: {e}")
        raise CidadesIndisponiveis(
            f"O arquivo `cidades.json` não pôde ser lido: {e}"
        )
    except ValueError as e:
        # Só chega aqui o que `_conferir_formato` recusou: JSON válido, forma
        # errada. (`JSONDecodeError` é subclasse de `ValueError`, mas já foi
        # tratado na cláusula acima, que vem antes.)
        logger.error(f"❌ cidades.json com estrutura inesperada: {e}")
        raise CidadesIndisponiveis(str(e))

CIDADES_POR_EMPRESA = carregar_cidades_por_empresa()

# `mtime` do `cidades.json` no momento em que ESTE processo o leu por último —
# seja no import acima, seja na última chamada de `recarregar_cidades_se_mudou()`.
_MTIME_LIDO = None
try:
    _MTIME_LIDO = os.path.getmtime(CIDADES_JSON_PATH)
except OSError:
    pass

def recarregar_cidades_se_mudou():
    """Relê `cidades.json` se outro PROCESSO o alterou desde a última leitura.

    O comentário em `salvar_cidades_por_empresa()` já avisava: a atualização em
    memória vale só para quem gravou, e "os outros dois containers seguem com
    a versão que leram no arranque até serem reiniciados" — mas isso ficou como
    aviso, sem correção. Na prática: cadastrar cidade pela aba Configurações
    (processo da API) não chegava ao `otrs_executor`, que validava contra o
    mapa velho e recusava um cadastro que já existia no arquivo — sem qualquer
    jeito de o operador corrigir isso a não ser reiniciar o container à mão.

    Comparar `mtime` é o suficiente e é barato (um `stat()`, chamado uma vez
    por execução): edição de cidade é rara, e um `stat()` a cada agendamento
    não pesa perto dos ~70s que a automação já leva.
    """
    global _MTIME_LIDO
    try:
        atual = os.path.getmtime(CIDADES_JSON_PATH)
    except OSError:
        return False
    if atual == _MTIME_LIDO:
        return False
    try:
        novo = carregar_cidades_por_empresa()
    except Exception:
        # Arquivo temporariamente inválido (troca não terminou de propagar,
        # por exemplo). Mantém o mapa velho em memória em vez de esvaziar —
        # continuar validando contra o que já se sabia é mais seguro que
        # recusar tudo por um arquivo que só está sendo escrito agora.
        #
        # `Exception`, e não só `CidadesIndisponiveis`: quem chama isto é
        # `executar_agendamento`, de dentro do cercado que marca AG_ERRO. Uma
        # releitura que falhe por um motivo imprevisto NÃO pode transformar-se
        # em chamado não aberto — o mapa em memória continua servindo, e é
        # esta função inteira que é um extra, não o contrário.
        logger.exception("[cidades] cidades.json mudou mas não pôde ser lido; mantendo o mapa anterior.")
        return False
    CIDADES_POR_EMPRESA.clear()
    CIDADES_POR_EMPRESA.update(novo)
    _MTIME_LIDO = atual
    logger.info("[cidades] cidades.json recarregado — outro processo o alterou.")
    return True

def salvar_cidades_por_empresa(dados):
    """Grava o cidades.json com segurança: backup antes, escrita atômica depois.

    Vale o cuidado extra porque um cidades.json truncado no meio de uma escrita
    derruba o app INTEIRO na próxima carga - `carregar_cidades_por_empresa()`
    levanta `CidadesIndisponiveis` quando o JSON está inválido. Escrevendo num
    temporário e usando os.replace (troca atômica), o arquivo bom nunca fica
    pela metade.

    Devolve o aviso do `.bak` (string) quando a cópia de recuperação não pôde
    ser atualizada, e None quando tudo correu bem — ver `gravar_json_atomico()`.

    O como está em `gravar_json_atomico()`, compartilhado com o
    notificacoes.json: temporário de nome ÚNICO (o `.tmp` de nome fixo que
    estava aqui era clobberado por duas gravações simultâneas, que é o cenário
    normal das rotas síncronas do FastAPI), `fsync` antes do `replace`, e
    `.bak` gravado com o mesmo cuidado.
    """
    if not isinstance(dados, dict) or not dados:
        raise ValueError("Estrutura de cidades vazia ou inválida; nada foi gravado.")
    # Mesma conferência de forma que a leitura faz: gravar `{"OnNet": []}` aqui
    # produziria um arquivo que a próxima carga recusa - e aí ninguém consegue
    # abrir a tela nem para desfazer.
    _conferir_formato(dados)

    aviso_backup = gravar_json_atomico(CIDADES_JSON_PATH, dados)

    # Atualiza o mapa em memória NO LUGAR (clear/update, não rebind): quem fez
    # `from core import CIDADES_POR_EMPRESA` segurou uma referência ao objeto, e
    # trocar o nome do módulo não alcançaria essas cópias. Sem isto, a cidade
    # recém-cadastrada só aparecia no formulário depois de reiniciar o processo.
    # Vale apenas para o processo que gravou - os outros dois containers seguem
    # com a versão que leram no arranque até serem reiniciados.
    CIDADES_POR_EMPRESA.clear()
    CIDADES_POR_EMPRESA.update(dados)
    # Sincroniza o `mtime` conhecido também aqui: sem isto, o PRÓPRIO processo
    # que gravou acharia, na próxima checagem, que "outro processo mudou o
    # arquivo" e recarregaria à toa o que já tem fresco em memória.
    global _MTIME_LIDO
    try:
        _MTIME_LIDO = os.path.getmtime(CIDADES_JSON_PATH)
    except OSError:
        pass
    logger.info(f"cidades.json atualizado ({sum(len(v) for v in dados.values())} cidades).")
    # Devolve o aviso do `.bak` (ou None) para a rota juntar aos avisos que a
    # aba Configurações já mostra: falha na cópia de recuperação não bloqueia a
    # gravação, mas também não pode morrer só no log do servidor.
    return aviso_backup

def validar_mapa_cidades(mapa, empresa=None):
    """Confere um mapa {cidade: regional} de UMA empresa. Devolve (erros, avisos).

    `empresa` só muda o aviso de fila ROT: empresa que não vai para o OTRS (a
    Uai Telecom, que vai para o FlowISP) não tem fila nenhuma, e avisar que
    "chamados dessas cidades vão falhar" seria mentira que ensina a ignorar
    aviso.

    Erro impede a gravação; aviso não. Regional sem fila ROT mapeada é aviso
    porque o dado já existente pode estar assim (o caso de "São Paulo") e
    recusar tudo impediria de corrigir o resto — mas quem chama precisa saber,
    porque chamado dessas cidades falha depois de criar o pai.
    """
    from core.robo import FILA_ROT_POR_REGIONAL

    erros, vistas = [], set()
    if not isinstance(mapa, dict) or not mapa:
        return (["A lista de cidades não pode ficar vazia."], [])
    for cidade, regional in mapa.items():
        nome = (cidade or "").strip()
        reg = (regional or "").strip()
        if not nome:
            erros.append("Há cidade sem nome.")
        elif not reg:
            erros.append(f"'{nome}' está sem regional.")
        elif nome.lower() in vistas:
            erros.append(f"Cidade repetida: '{nome}'.")
        vistas.add(nome.lower())

    from core.destinos import DESTINO_OTRS, destino_da_empresa
    if destino_da_empresa(empresa) != DESTINO_OTRS:
        return (erros, [])
    sem_fila = sorted({
        (r or "").strip() for r in mapa.values()
        if (r or "").strip() and (r or "").strip() not in FILA_ROT_POR_REGIONAL
    })
    avisos = [
        f"Regional sem fila ROT mapeada: {', '.join(sem_fila)}. Chamados dessas "
        f"cidades vão falhar depois de criar o chamado pai."
    ] if sem_fila else []
    return (erros, avisos)

def obter_cidades_empresa(empresa):
    return sorted(CIDADES_POR_EMPRESA.get(empresa, {}).keys())

def obter_regiao_cidade(empresa, city):
    return CIDADES_POR_EMPRESA.get(empresa, {}).get(city, "")
