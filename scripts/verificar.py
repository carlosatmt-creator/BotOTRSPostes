# -*- coding: utf-8 -*-
"""Os quatro portões do projeto, com as armadilhas já embutidas.

    .venv/Scripts/python.exe scripts/verificar.py          # todos
    .venv/Scripts/python.exe scripts/verificar.py --back    # só pytest + pyflakes

Roda `pytest`, `pyflakes`, `vitest` e `eslint` e devolve exit 1 se qualquer um
reprovar. Existe por causa de três coisas que se erra sozinho e que o
CLAUDE.md agora registra em "Armadilhas do ambiente":

- **O `python` do PATH é 3.15 e não tem as dependências.** Aqui o interpretador
  é resolvido para o `.venv` do projeto, e o script avisa se não achar.
- **O `pytest.ini` suprime a linha de resumo.** Então a decisão sai do EXIT
  CODE, nunca de `grep` em "passed" — e sem pipe nenhum, porque
  `pytest | tail` devolve o status do `tail`.
- **O `npm run build` NÃO substitui o `eslint`.** Comprovado na v1.50.2: um
  import nomeado que sumiu passou nos testes e no build, gerou bundle, e só
  estouraria como `ReferenceError` no clique de "Iniciar Automação". Por isso
  o lint é portão, não cortesia.

O que ele NÃO faz: build do front. Build é empacotamento, não verificação, e
misturar os dois foi exatamente o engano da v1.50.2.
"""
import os
import shutil
import subprocess
import sys
import time

for _fluxo in (sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(RAIZ, "web")

VERDE, VERMELHO, APAGA = "\033[0;32m", "\033[0;31m", "\033[0m"


def interpretador():
    """O do `.venv`, nunca o do PATH."""
    candidatos = [
        os.path.join(RAIZ, ".venv", "Scripts", "python.exe"),   # Windows
        os.path.join(RAIZ, ".venv", "bin", "python"),           # Linux/mac
    ]
    for c in candidatos:
        if os.path.exists(c):
            return c
    # Dentro do container não há `.venv`: as dependências estão no sistema.
    if os.path.exists("/app/core"):
        return sys.executable
    sys.exit(
        "não achei o Python do .venv em:\n  " + "\n  ".join(candidatos) +
        "\nO `python` do PATH é 3.15 e NÃO tem as dependências — rode\n"
        "  pip install -r requirements-dev.txt\n"
        "num virtualenv em .venv/ antes de verificar."
    )


def npm():
    return shutil.which("npm") or shutil.which("npm.cmd")


def portao(nome, comando, cwd, porque):
    """Roda um portão. Sem pipe, sem grep: o veredito é o código de saída."""
    t0 = time.monotonic()
    print("\n== %s" % nome)
    try:
        r = subprocess.run(comando, cwd=cwd)
        codigo = r.returncode
    except FileNotFoundError as e:
        print("   %s!!%s não consegui rodar: %s" % (VERMELHO, APAGA, e))
        print("      %s" % porque)
        return False
    dur = time.monotonic() - t0
    if codigo == 0:
        print("   %sok%s %s (%.1fs)" % (VERDE, APAGA, nome, dur))
        return True
    print("   %sFALHOU%s %s — exit %d (%.1fs)" % (VERMELHO, APAGA, nome, codigo, dur))
    print("      %s" % porque)
    return False


def main(argv):
    so_back = "--back" in argv
    py = interpretador()
    print("interpretador: %s" % py)

    resultados = []
    resultados.append(portao(
        "pytest", [py, "-m", "pytest", "-q"], RAIZ,
        "o pytest.ini suprime o resumo: role a saída acima para ver os FAILED."))
    resultados.append(portao(
        "pyflakes",
        [py, "-m", "pyflakes"] + arquivos_py(), RAIZ,
        "pyflakes acha nome indefinido em caminho que nenhum teste exercita, "
        "e sai 1 em QUALQUER aviso — ele não interpreta `# noqa`."))

    if not so_back:
        n = npm()
        if not n:
            print("\n%s!!%s npm não encontrado; portões do front pulados." % (VERMELHO, APAGA))
            resultados.append(False)
        else:
            resultados.append(portao(
                "vitest", [n, "test", "--silent"], WEB,
                "suíte do front, em Node puro — nenhum teste importa .jsx."))
            resultados.append(portao(
                "eslint", [n, "run", "lint"], WEB,
                "o `npm run build` NÃO pega import nomeado que sumiu com a "
                "chamada; a regra no-undef do eslint pega. Ver v1.50.2."))

    print("\n" + "=" * 56)
    if all(resultados):
        print("%sTodos os %d portões passaram.%s" % (VERDE, len(resultados), APAGA))
        return 0
    quantos = len([r for r in resultados if not r])
    print("%s%d de %d portões REPROVARAM.%s Não commite assim." %
          (VERMELHO, quantos, len(resultados), APAGA))
    return 1


def arquivos_py():
    """Os mesmos alvos que o CLAUDE.md manda varrer, resolvidos sem glob.

    O `subprocess` não passa por shell, então `core/*.py` chegaria literal ao
    pyflakes e ele reclamaria de arquivo inexistente — um "erro" que não é erro
    nenhum e que esconderia os de verdade.
    """
    alvos = ["api.py", "executor_main.py", "web_server.py"]
    for pasta in ("core", "tests", "scripts"):
        caminho = os.path.join(RAIZ, pasta)
        if not os.path.isdir(caminho):
            continue
        for nome in sorted(os.listdir(caminho)):
            if nome.endswith(".py"):
                alvos.append("%s/%s" % (pasta, nome))
    return [a for a in alvos if os.path.exists(os.path.join(RAIZ, a))]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
