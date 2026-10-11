#!/usr/bin/env python3
"""Lê e aplica o template da notificação do Telegram no Uptime Kuma.

    python scripts/kuma_template.py mostrar          # o que está no Kuma hoje
    python scripts/kuma_template.py diff             # compara com o do repo
    python scripts/kuma_template.py aplicar          # envia o do repo

POR QUE ISTO EXISTE
-------------------
O Kuma só sabe dizer *"Request failed with status code 503"*. O motivo (disco,
executor, fila, execução que falhou, backup atrasado, chamado sem aviso) está
no CORPO da resposta do `/api/saude`, que ele não repassa. Por isso o template
lista as causas possíveis — e por isso ele precisa acompanhar `core/saude.py`:
causa nova lá sem atualizar o template aqui faz a mensagem mentir por omissão.

Manter o template como ARQUIVO no repositório é o ponto: dentro do Kuma ele
vive num volume, invisível para quem lê o projeto e perdido numa migração.

DUAS ARMADILHAS, custaram tentativas quando isto foi feito à mão
----------------------------------------------------------------
1. Emitir `login` ANTES de o servidor mandar `loginRequired` faz o pedido se
   perder — o Kuma ainda não está ouvindo. Espere o evento.
2. `addNotification` quer o objeto INTEIRO. Mandar só o campo alterado apaga o
   resto da configuração, **token do bot e chat id inclusive**. Este script
   relê a config, troca um campo e reenvia tudo — e confere depois que os
   segredos sobreviveram.

O Kuma não tem API REST para isso; é socket.io ou nada.
"""
import getpass
import json
import os
import pathlib
import sys
import threading

try:
    import socketio
except ImportError:
    sys.exit("Falta a dependência: pip install 'python-socketio[client]' "
             "(está em requirements-dev.txt)")

# O Kuma que vigia o OTRS é o da VPS, desde o corte de 11/10/2026. O padrão
# aqui é LOOPBACK e não o IP público por dois motivos medidos: a 3001 da VPS
# está publicada em 0.0.0.0 mas NÃO responde de fora (security list da Oracle,
# regra que não é legível sem o console), e o hostname do Kuma está atrás de
# `forward_auth` no Caddy, que devolve 401 inclusive em `/socket.io/`.
#
# Então rode este script DE DENTRO da VPS, ou abra um encaminhamento:
#
#     ssh -i <chave> -L 3001:127.0.0.1:3001 -N ubuntu@<vps>
#
# O padrão NUNCA mais pode ser o ZimaOS. Lá ainda há monitores vivos (Evolution
# GO, FiberCheck) servidos pela única notificação daquele servidor — e é
# justamente "só existe uma" que fazia o atalho de `conferir_alvo` liberar a
# gravação. Com o endereço errado no padrão, um `aplicar` distraído
# sobrescreveria o template de alertas que não têm nada a ver com o OTRS.
URL_KUMA = os.getenv("KUMA_URL", "http://127.0.0.1:3001")
# Id da notificação do Telegram. O id SELECIONA; o nome só CONFIRMA (ver
# `conferir_alvo`): identificar pelo nome seria frágil, porque ele é editável
# na tela — mas sobrescrever sem olhar o nome é pior.
NOTIFICACAO_ID = int(os.getenv("KUMA_NOTIFICACAO_ID", "4"))
# Nome que a notificação alvo PRECISA ter para o `aplicar` prosseguir.
#
# Tem PADRÃO, e isso é a correção que importa. Vazio, o guarda caía no atalho
# "se só há uma notificação, deve ser a certa" — verdadeiro dentro do servidor
# certo e inútil contra servidor errado, que é o engano que a migração tornou
# possível. Com nome padrão o atalho fica inalcançável na prática: o nome é
# conferido sempre, e apontar para o Kuma errado passa a ser uma RECUSA com
# mensagem em vez de uma gravação silenciosa no lugar errado.
NOTIFICACAO_NOME = (
    os.getenv("KUMA_NOTIFICACAO_NOME", "Alerta OTRS Postes")
).strip()

TEMPLATE_PATH = pathlib.Path(__file__).with_name("kuma-telegram-template.txt")
# Campos que NÃO podem sumir no salvamento. Conferidos depois de gravar porque
# a armadilha 2 acima os apaga em silêncio, e a descoberta viria no próximo
# alerta que não chegasse.
SEGREDOS = ("telegramBotToken", "telegramChatID")


class Kuma:
    """Sessão mínima com o Kuma. Só o necessário para ler/gravar notificação."""

    def __init__(self, url, usuario, senha):
        self.url, self.usuario, self.senha = url, usuario, senha
        self.sio = socketio.Client()
        self.notificacoes = {}
        self.erro = None
        self._pronto = threading.Event()
        self.sio.on("loginRequired", self._ao_pedir_login)
        self.sio.on("notificationList", self._ao_listar)

    def _ao_pedir_login(self):
        # Só agora o servidor está ouvindo (armadilha 1).
        self.sio.emit("login",
                      {"username": self.usuario, "password": self.senha, "token": ""},
                      callback=self._ao_logar)

    def _ao_logar(self, resposta):
        if not resposta.get("ok"):
            self.erro = f"login recusado pelo Kuma: {resposta.get('msg', resposta)}"
            self._pronto.set()

    def _ao_listar(self, dados):
        self.notificacoes = {n["id"]: n for n in dados}
        self._pronto.set()

    def __enter__(self):
        self.sio.connect(self.url, transports=["websocket"])
        if not self._pronto.wait(25):
            raise SystemExit(f"o Kuma em {self.url} não respondeu em 25s")
        if self.erro:
            raise SystemExit(self.erro)
        return self

    def __exit__(self, *_):
        try:
            self.sio.disconnect()
        except Exception:
            pass

    def config(self, id_):
        alvo = self.notificacoes.get(id_)
        if not alvo:
            raise SystemExit(
                f"notificação {id_} não existe (vi: {sorted(self.notificacoes)})")
        return alvo, json.loads(alvo["config"])

    def salvar(self, config, id_):
        feito, resposta = threading.Event(), {}

        def _ok(r):
            resposta.update(r)
            feito.set()

        # Objeto INTEIRO (armadilha 2).
        self.sio.emit("addNotification", (config, id_), callback=_ok)
        if not feito.wait(20):
            raise SystemExit("o Kuma não confirmou o salvamento em 20s")
        if not resposta.get("ok"):
            raise SystemExit(f"o Kuma recusou: {resposta.get('msg', resposta)}")
        return resposta


def conferir_alvo(kuma, alvo):
    """Recusa aplicar quando NÃO dá para saber que a notificação é a certa.

    O comentário de `NOTIFICACAO_ID` dizia "só existe uma neste servidor". Isso
    era uma SUPOSIÇÃO — verdadeira no ZimaOS e falsa em qualquer outro lugar.
    No Kuma da VPS há três notificações do Telegram, todas para o mesmo chat, e
    o id 1 lá é o "Alerta Roteador PMS01": rodar `aplicar` com o padrão
    sobrescreveria o template do alerta do ROTEADOR com o do OTRS.

    E a conferência pós-gravação não pegaria: ela prova que o template foi
    gravado e que os segredos sobreviveram, não que o alvo era o certo. O
    estrago seria duplo e silencioso — o alerta do roteador passaria a explicar
    causas de 503 que não são dele, e o do OTRS continuaria sem template.
    Ninguém descobre até o dia em que um dos dois dispara.

    Então a premissa virou pré-condição CHECADA:

    - com `KUMA_NOTIFICACAO_NOME` definido, o nome tem que bater;
    - sem ele, só prossegue se houver UMA notificação no servidor.

    O segundo ramo só se alcança esvaziando a variável de propósito, porque
    desde 11/10/2026 ela tem PADRÃO. A razão é que aquele ramo envelheceu mal:
    ele valia "uma notificação significa que não há ambiguidade", o que só é
    verdade DENTRO do servidor certo. Depois do corte, o Kuma do ZimaOS — que
    não vigia mais o OTRS e ainda serve Evolution GO e FiberCheck — passou a ter
    exatamente uma, então o atalho liberaria a gravação no lugar errado.

    `mostrar` e `diff` NÃO passam por aqui, de propósito: são somente leitura e
    são o que o operador usa para descobrir qual id é o certo.
    """
    nome = alvo.get("name") or "(sem nome)"
    if NOTIFICACAO_NOME:
        if nome != NOTIFICACAO_NOME:
            raise SystemExit(
                f"RECUSADO: a notificação {NOTIFICACAO_ID} chama-se {nome!r}, e o "
                f"esperado era {NOTIFICACAO_NOME!r}. Nada foi gravado."
            )
        return

    quantas = len(kuma.notificacoes)
    if quantas > 1:
        achadas = ", ".join(
            f"{i}={(n.get('name') or '?')!r}" for i, n in sorted(kuma.notificacoes.items()))
        raise SystemExit(
            f"RECUSADO: este Kuma tem {quantas} notificações e nada prova que a "
            f"{NOTIFICACAO_ID} ({nome!r}) é a do OTRS. Nada foi gravado.\n"
            f"   Encontradas: {achadas}\n"
            f"   Escolha explicitamente:\n"
            f"     KUMA_NOTIFICACAO_ID=<id> KUMA_NOTIFICACAO_NOME=<nome> "
            f"python scripts/kuma_template.py aplicar"
        )


def _credenciais():
    """Usuário e senha do Kuma. Senha NUNCA como argumento de linha de comando.

    Argumento aparece no histórico do shell e no `ps` — mesma regra do
    `scripts/usuarios.py`.
    """
    usuario = os.getenv("KUMA_USUARIO") or input("usuário do Kuma: ").strip()
    senha = os.getenv("KUMA_SENHA") or getpass.getpass("senha do Kuma: ")
    return usuario, senha


def main(argv):
    acao = (argv[1] if len(argv) > 1 else "mostrar").lower()
    if acao not in ("mostrar", "diff", "aplicar"):
        return print(__doc__) or 2

    do_repo = TEMPLATE_PATH.read_text(encoding="utf-8").rstrip("\n")
    usuario, senha = _credenciais()

    with Kuma(URL_KUMA, usuario, senha) as kuma:
        alvo, config = kuma.config(NOTIFICACAO_ID)
        atual = (config.get("telegramTemplate") or "").rstrip("\n")
        # O alvo vai para a tela SEMPRE, inclusive no `mostrar`: quem lê um
        # template sem saber de qual notificação ele veio não decide nada.
        print(f"[alvo] notificação {alvo['id']}: {(alvo.get('name') or '(sem nome)')!r}",
              file=sys.stderr)

        if acao == "mostrar":
            print(atual)
            return 0

        if atual == do_repo:
            print("o Kuma já está com o template do repositório; nada a fazer.")
            return 0

        if acao == "diff":
            import difflib
            print("\n".join(difflib.unified_diff(
                atual.splitlines(), do_repo.splitlines(),
                fromfile="no Kuma", tofile=str(TEMPLATE_PATH.name), lineterm="")))
            return 0

        # Só a partir daqui se GRAVA. O guarda fica no último instante
        # possível, depois de `mostrar` e `diff` terem rodado sem atrito.
        conferir_alvo(kuma, alvo)

        # Guarda os segredos ANTES de mexer, para conferir depois.
        antes = {k: config.get(k) for k in SEGREDOS}
        config["telegramTemplate"] = do_repo
        config["telegramUseTemplate"] = True
        kuma.salvar(config, alvo["id"])
        print(f"aplicado: {len(atual)} -> {len(do_repo)} caracteres")

        # Reconecta para ler o que o Kuma REALMENTE gravou — confiar no "ok"
        # do callback não provaria que os segredos sobreviveram.
        with Kuma(URL_KUMA, usuario, senha) as conferencia:
            _, gravado = conferencia.config(NOTIFICACAO_ID)
        if (gravado.get("telegramTemplate") or "").rstrip("\n") != do_repo:
            return print("ATENÇÃO: o template gravado não é o do repositório.") or 1
        perdidos = [k for k in SEGREDOS if antes[k] and not gravado.get(k)]
        if perdidos:
            return print(f"ATENÇÃO: campos perdidos no salvamento: {perdidos}") or 1
        print("conferido: template no ar e segredos intactos.")
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
