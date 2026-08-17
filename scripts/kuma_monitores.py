#!/usr/bin/env python3
"""Cria no Uptime Kuma os monitores dos serviços que hoje ninguém vigia.

    python scripts/kuma_monitores.py            # mostra o plano, não grava nada
    python scripts/kuma_monitores.py --aplicar  # cria o que faltar

POR QUE EXISTE
Em 16/08/2026 uma queda de energia de 33s derrubou o ZimaOS e o dockerd não
restaurou vários containers. O bot do OTRS ficou 8h30 fora — e foi o único
percebido, porque era o único com monitor no Kuma. Os outros sete ficaram
**27 horas** fora sem ninguém notar. O caso mais caro: `evolution-go` (o canal
de WhatsApp) caiu junto, então às 06:02 de 17/08 o chamado 2026081762000291
(Patos de Minas) foi criado e os dois supervisores nunca souberam.

Monitor não conserta nada sozinho — mas 27h de silêncio viram 2 minutos de
aviso, e é isso que separa "ninguém foi avisado da obra" de "avisamos à mão".

DUAS ARMADILHAS QUE CUSTARAM TENTATIVAS (ver CLAUDE.md)
1. O Kuma NÃO tem API REST para monitores: é socket.io ou nada. E o `login` só
   pode ser emitido DEPOIS que o servidor manda `loginRequired`, senão o pedido
   se perde; o `monitorList` chega ANTES do ack do login.
2. Na 2.x a coluna `monitor.conditions` é NOT NULL — criar monitor sem esse
   campo falha no INSERT. Por isso aqui o monitor novo é clonado de um monitor
   QUE JÁ FUNCIONA (o do OTRS), em vez de montado campo a campo: o que eu não
   souber que existe vem junto de brinde, que é a mesma lição do
   `kuma_template.py` ("manda o objeto inteiro").

ENDEREÇOS: sempre `10.10.10.10`, NUNCA `127.0.0.1`. O Kuma roda em rede
*bridge*, então lá dentro `127.0.0.1` é ele mesmo e o serviço é inalcançável —
a mesma pegadinha que já está documentada para o monitor do OTRS.
"""

import getpass
import json
import os
import sys
import threading

try:
    import socketio
except ImportError:
    sys.exit("Falta a dependência: pip install 'python-socketio[client]' "
             "(ou pip install -r requirements-dev.txt)")

URL_KUMA = os.getenv("KUMA_URL", "http://10.10.10.10:3001")
# O monitor do OTRS, que já funciona, serve de molde para os novos.
MOLDE_NOME = os.getenv("KUMA_MOLDE", "OTRS")

# `retries=2` como o monitor do OTRS: um restart de container leva ~40s e sem
# isso toda manutenção viraria alarme falso.
MONITORES = [
    {"name": "FiberCheck API", "type": "http",
     "url": "http://10.10.10.10:8001/health"},
    {"name": "FiberCheck Web", "type": "http",
     "url": "http://10.10.10.10:3002"},
    {"name": "FiberCheck DB", "type": "port",
     "hostname": "10.10.10.10", "port": 5433},
    {"name": "DB GIS CEMIG", "type": "port",
     "hostname": "10.10.10.10", "port": 5432},
    {"name": "Notificacao KMZ", "type": "http",
     "url": "http://10.10.10.10:8502"},
    # TCP, e não HTTP: o Evolution devolve 404 em toda rota, então "404 é
    # saudável" seria semântica torta. O que importa aqui é morto vs vivo, e a
    # porta responde exatamente isso.
    {"name": "Evolution GO (WhatsApp)", "type": "port",
     "hostname": "10.10.10.10", "port": 4100},
]


class Kuma:
    """Sessão mínima com o Kuma — só o necessário para ler/criar monitor."""

    def __init__(self, url, usuario, senha):
        self.url, self.usuario, self.senha = url, usuario, senha
        self.sio = socketio.Client()
        self.monitores = {}
        self.erro = None
        self._pronto = threading.Event()
        self.sio.on("loginRequired", self._ao_pedir_login)
        self.sio.on("monitorList", self._ao_listar)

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
        # Chega ANTES do ack do login; guardar e seguir.
        self.monitores = {int(k): v for k, v in (dados or {}).items()}

    def __enter__(self):
        self.sio.connect(self.url, transports=["websocket"])
        if not self._pronto.wait(25):
            raise SystemExit(f"o Kuma em {self.url} não respondeu em 25s")
        if self.erro:
            raise SystemExit(self.erro)
        self._pronto.wait(3)   # respiro para o monitorList assentar
        return self

    def __exit__(self, *_):
        try:
            self.sio.disconnect()
        except Exception:
            pass

    def molde(self, trecho_do_nome):
        """Um monitor existente que já funciona, para clonar a forma."""
        for m in self.monitores.values():
            if trecho_do_nome.lower() in (m.get("name") or "").lower():
                return m
        raise SystemExit(
            f"não achei monitor com '{trecho_do_nome}' no nome para usar de molde. "
            f"Vi: {[m.get('name') for m in self.monitores.values()]}")

    def existe(self, nome):
        return any((m.get("name") or "").strip().lower() == nome.strip().lower()
                   for m in self.monitores.values())

    def criar(self, monitor):
        feito, resposta = threading.Event(), {}

        def _ok(r):
            resposta.update(r or {})
            feito.set()

        self.sio.emit("add", monitor, callback=_ok)
        if not feito.wait(20):
            raise SystemExit(f"o Kuma não confirmou a criação de "
                             f"'{monitor.get('name')}' em 20s")
        if not resposta.get("ok"):
            raise SystemExit(f"o Kuma recusou '{monitor.get('name')}': "
                             f"{resposta.get('msg', resposta)}")
        return resposta


# Campos que o Kuma CALCULA e devolve no `monitorList`, mas que NÃO são
# colunas da tabela `monitor`. Mandá-los de volta faz o knex montar um INSERT
# com coluna inexistente e o SQLite recusar a linha inteira — foi o que
# aconteceu na primeira tentativa, com `childrenIDs` virando `children_i_ds`.
#
# A lista não é chute: saiu de comparar o INSERT recusado com o
# `PRAGMA table_info(monitor)` do próprio banco (`/app/data/kuma.db` dentro do
# container). Se uma versão futura acrescentar outro campo calculado, o erro
# do Kuma nomeia a coluna exata — é só acrescentar aqui.
CAMPOS_DERIVADOS = (
    "id",                    # quem dá é o servidor
    "childrenIDs",           # -> children_i_ds
    "forceInactive",         # -> force_inactive
    "includeSensitiveData",  # -> include_sensitive_data
    "maintenance",
    "path",
    "pathName",              # -> path_name
    "tags",                  # vive em tabela própria
    "screenshot",            # existe `screenshot_delay`, não `screenshot`
)


def montar(molde, desejado):
    """Clona o molde e troca só o que define este monitor.

    Copiar o molde inteiro é de propósito: o objeto do Kuma tem dezenas de
    campos e um deles (`conditions`) é NOT NULL na 2.x. Montar campo a campo
    é como se descobre isso — pelo INSERT que falha. O preço do clone são os
    campos calculados, que saem em CAMPOS_DERIVADOS logo acima.
    """
    novo = json.loads(json.dumps(molde))   # cópia funda, sem alias
    for campo in CAMPOS_DERIVADOS:
        novo.pop(campo, None)
    novo.update({
        "name": desejado["name"],
        "type": desejado["type"],
        "active": True,
    })
    if desejado["type"] == "http":
        novo["url"] = desejado["url"]
        novo["hostname"] = None
        novo["port"] = None
    else:
        novo["hostname"] = desejado["hostname"]
        novo["port"] = desejado["port"]
        novo["url"] = "https://"          # o Kuma exige o campo presente
    novo.setdefault("conditions", [])      # armadilha 2
    return novo


def main(argv):
    aplicar = "--aplicar" in argv
    usuario = os.getenv("KUMA_USUARIO") or input("usuário do Kuma: ").strip()
    # Senha NUNCA como argumento: aparece no histórico do shell e no `ps`.
    senha = os.getenv("KUMA_SENHA") or getpass.getpass("senha do Kuma: ")

    with Kuma(URL_KUMA, usuario, senha) as kuma:
        print(f"conectado em {URL_KUMA}; {len(kuma.monitores)} monitor(es) hoje:")
        for m in sorted(kuma.monitores.values(), key=lambda x: x.get("name") or ""):
            print(f"  #{m.get('id')} {m.get('name')} ({m.get('type')})")

        molde = kuma.molde(MOLDE_NOME)
        print(f"\nmolde: #{molde.get('id')} {molde.get('name')} "
              f"(intervalo {molde.get('interval')}s, retries {molde.get('maxretries')})")

        faltando = [d for d in MONITORES if not kuma.existe(d["name"])]
        if not faltando:
            print("\nnada a fazer: todos os monitores já existem.")
            return 0

        print(f"\n{len(faltando)} monitor(es) a criar:")
        for d in faltando:
            alvo = d.get("url") or f"{d.get('hostname')}:{d.get('port')}"
            print(f"  + {d['name']:<26} {d['type']:<5} {alvo}")

        if not aplicar:
            print("\n(nada foi gravado — rode com --aplicar para criar)")
            return 0

        for d in faltando:
            kuma.criar(montar(molde, d))
            print(f"  criado: {d['name']}")

    # Reconecta do zero para conferir: a lista em memória é a de ANTES das
    # criações, e "criei" sem reler é a mesma fé que este script existe para
    # não repetir.
    with Kuma(URL_KUMA, usuario, senha) as conferencia:
        agora = {(m.get("name") or "") for m in conferencia.monitores.values()}
        sumidos = [d["name"] for d in MONITORES if d["name"] not in agora]
        if sumidos:
            raise SystemExit(f"criei mas não encontrei depois: {sumidos}")
        print(f"\nconferido: os {len(MONITORES)} monitores estão no Kuma.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
