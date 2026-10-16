# -*- coding: utf-8 -*-
"""Prova de mutação: quebra o código de propósito e exige que um teste fique vermelho.

    .venv/Scripts/python.exe scripts/mutar.py mutacoes.json

Existe porque **"passou" não é evidência**. Um teste só prova alguma coisa
depois que se mutila a linha que ele deveria proteger e ele acusa. Este
projeto já descobriu, assim, testes que passavam por acidente — dois das
rotas de configuração, e quatro de uma só vez na v1.54.0.

Era feito à mão, com script descartável, toda vez. O que se perdia nisso não
era o tempo de escrever: eram os DOIS erros que o descartável convida, e que
este arquivo recusa por construção:

1. **Substituição que não casa e passa batido.** Escrevia-se o arquivo sem
   conferir, o conteúdo saía idêntico, e a "mutação" testava o código
   original — ou seja, VERDE por não ter mutado nada, lido como teste cego.
   Aqui, alvo que não aparece exatamente uma vez é ERRO, não aviso.
2. **Arquivo não restaurado.** Qualquer saída — exceção, Ctrl-C, teste que
   trava — devolve o arquivo byte a byte, e o fim confere o md5 contra o
   original. Mutação é vandalismo controlado; sem o "controlado" é só
   vandalismo.

O arquivo de entrada é uma lista JSON de objetos:

    [
      {
        "nome": "o executor para de passar o conjunto",
        "arquivo": "core/executor.py",
        "de": "            precisam_ticket_id=numeros_sem_ticket_id())",
        "para": ")",
        "teste": "tests/test_x.py::test_y",
        "pular": "motivo"        // opcional: registra sem mutar
      }
    ]

`de` tem de aparecer EXATAMENTE uma vez no arquivo. `pular` serve para a
mutação que é honestamente neutra (camada redundante, por exemplo): ela fica
registrada com o motivo em vez de sumir da lista ou virar teste fingido.

Lê e grava com `newline=''` porque metade dos arquivos deste repositório é
CRLF — ver "Armadilhas do ambiente" no CLAUDE.md.
"""
import hashlib
import io
import json
import os
import subprocess
import sys

# O console do Windows e cp1252 e engasga com acento -- e este projeto e todo
# em portugues. Reconfigurar a saida e melhor do que escrever sem acento: o
# relato precisa ser lido, e `errors="replace"` garante que ele nunca morra
# com UnicodeEncodeError no meio de uma prova.
for _fluxo in (sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PYTHON = os.path.join(RAIZ, ".venv", "Scripts", "python.exe")
if not os.path.exists(PYTHON):          # Linux/container
    PYTHON = sys.executable


def md5(caminho):
    with open(caminho, "rb") as fh:
        return hashlib.md5(fh.read()).hexdigest()


def rodar_teste(teste):
    """Devolve (vermelho, saida). Exit code, nunca grep: ver CLAUDE.md."""
    r = subprocess.run([PYTHON, "-m", "pytest", teste, "-q"],
                       cwd=RAIZ, capture_output=True, text=True)
    return r.returncode != 0, (r.stdout or "") + (r.stderr or "")


def main(caminho_json):
    with io.open(caminho_json, encoding="utf-8") as fh:
        mutacoes = json.load(fh)
    if not isinstance(mutacoes, list) or not mutacoes:
        sys.exit("o JSON tem de ser uma lista com pelo menos uma mutação")

    cegos, erros, puladas = [], [], []
    for m in mutacoes:
        nome = m.get("nome") or "(sem nome)"
        if m.get("pular"):
            puladas.append((nome, m["pular"]))
            print("%-52s PULADA  (%s)" % (nome[:52], m["pular"]))
            continue

        arquivo = os.path.join(RAIZ, m["arquivo"])
        original = io.open(arquivo, encoding="utf-8", newline="").read()
        md5_antes = md5(arquivo)

        de, para = m["de"], m["para"]
        # ALVO MULTILINHA EM ARQUIVO CRLF. Metade dos arquivos deste repositório
        # é CRLF (`core/banco.py`, `api.py`, `scripts/deploy.sh`), e um alvo
        # escrito num JSON chega aqui com `\n` puro — então ele não casa, e o
        # resultado era um "alvo aparece 0x" que parece erro de digitação e na
        # verdade é diferença de fim de linha. Converter o ALVO (nunca o
        # arquivo) resolve sem tocar no que está em disco.
        if original.count(de) != 1 and "\r\n" in original and "\n" in de:
            de_crlf = de.replace("\r\n", "\n").replace("\n", "\r\n")
            if original.count(de_crlf) == 1:
                de = de_crlf
                para = para.replace("\r\n", "\n").replace("\n", "\r\n")
                print("%-52s (alvo convertido para CRLF)" % nome[:52])

        # O guarda que o script descartável não tinha.
        ocorrencias = original.count(de)
        if ocorrencias != 1:
            erros.append("%s: o alvo aparece %d vezes em %s (tem de ser 1)"
                         % (nome, ocorrencias, m["arquivo"]))
            print("%-52s ERRO    alvo aparece %dx" % (nome[:52], ocorrencias))
            continue
        if de == para:
            erros.append("%s: 'de' e 'para' são iguais; isso não muta nada" % nome)
            print("%-52s ERRO    de == para" % nome[:52])
            continue

        try:
            io.open(arquivo, "w", encoding="utf-8", newline="").write(
                original.replace(de, para, 1))
            vermelho, saida = rodar_teste(m["teste"])
        finally:
            # Sempre, inclusive se o pytest estourar ou o usuário interromper.
            io.open(arquivo, "w", encoding="utf-8", newline="").write(original)

        if md5(arquivo) != md5_antes:
            erros.append("%s: %s NÃO voltou ao original" % (nome, m["arquivo"]))

        print("%-52s %s" % (nome[:52], "VERMELHO" if vermelho else "VERDE  <-- TESTE CEGO"))
        if not vermelho:
            cegos.append((nome, m["teste"], saida.strip().splitlines()[-1:]))

    print("\n" + "=" * 60)
    print("%d mutada(s), %d pulada(s)" % (len(mutacoes) - len(puladas), len(puladas)))
    for nome, motivo in puladas:
        print("  pulada: %s — %s" % (nome, motivo))

    if erros:
        print("\nERROS (nada se conclui destes):")
        for e in erros:
            print("  - " + e)
    if cegos:
        print("\nTESTE CEGO — o código foi quebrado e NINGUÉM reclamou:")
        for nome, teste, ultima in cegos:
            print("  - %s\n      teste: %s\n      %s" % (nome, teste, " ".join(ultima)))
        print("\n  Um teste cego não é um teste fraco: é um teste que não existe.")
        print("  Ou ele passa a exigir o comportamento, ou a mutação é neutra")
        print("  de verdade — e aí declare `pular` com o motivo, em vez de")
        print("  apagá-la da lista.")

    return 1 if (erros or cegos) else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__.strip().splitlines()[2].strip())
    sys.exit(main(sys.argv[1]))
