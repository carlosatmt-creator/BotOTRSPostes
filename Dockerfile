# A imagem dos quatro containers do bot.
#
# POR QUE ELE VOLTOU A EXISTIR (a v1.26.0 removeu um Dockerfile, e com razão)
# O que foi removido lá descrevia uma imagem que NINGUÉM usava — `python:3.11-slim`
# na porta 4000, enquanto produção rodava `cimg/python:3.11-browsers` criada
# por fora. Era drift, não infraestrutura. Este aqui é o oposto: é a imagem que
# produção vai usar de fato, e ela existe porque a `cimg` não serve mais.
#
# DOIS MOTIVOS, e o segundo é o que obriga:
#
# 1. A `cimg/python:3.11-browsers` NÃO TEM CHROMEDRIVER. Medido no container de
#    produção em 09/10/2026: `which chromedriver` → not found. O driver real vem
#    do `webdriver_manager`, baixado a cada arranque para `/root/.wdm/`, numa
#    versão (145.0.7632.117) que nem casa com o Chrome da imagem
#    (145.0.7632.159). A frase "a imagem já vem com Chrome e chromedriver
#    casados", que estava no topo do docker-compose.yml e em mais três lugares,
#    era falsa desde sempre.
#
# 2. A `cimg/python:3.11-browsers` é AMD64-ONLY (manifest inspecionado). E em
#    aarch64 o fallback do item 1 MORRE: o Google não publica Chrome ARM e o
#    Chrome for Testing não publica driver ARM. Sem imagem própria não há
#    migração para o VPS — ver `docs/migracao-vps.md`.
#
# O QUE ESTA IMAGEM RESOLVE QUE A OUTRA NÃO RESOLVIA
# `chromium` e `chromium-driver` do Debian vêm da MESMA versão de origem, e o
# driver declara `Depends: chromium (= <mesma versão>)`. O pareamento é
# garantido pelo gerenciador de pacotes, não por sorte nem por download em
# tempo de execução — que é exatamente a vantagem descrita na convenção 18 do
# CLAUDE.md, agora valendo de verdade.
#
# BOOKWORM, NÃO TRIXIE, E NÃO A TAG FLUTUANTE
# O chromium do bookworm depende de `libasound2`, nome anterior à transição
# time_t64; no trixie o pacote chama `libasound2t64`. A tag `python:3.11-slim`
# já aponta para trixie. Misturar suíte de imagem com suíte de repositório é
# como esse tipo de migração quebra em silêncio meses depois.
FROM python:3.11-slim-bookworm

# POR QUE NÃO HÁ VERSÃO FIXA DO CHROMIUM AQUI
# Fixar `chromium=154.0.8037.92-1~deb12u1` daria reprodutibilidade por algumas
# semanas e depois um build QUEBRADO: o Debian retira a versão antiga do pool
# quando publica a correção de segurança seguinte. A reprodutibilidade real
# deste projeto vem de outro lugar e já existe — a imagem é construída UMA vez,
# recebe tag com a versão, e o compose usa `pull_policy: never`. O container
# não troca de navegador porque alguém reiniciou; só troca quando alguém
# reconstrói de propósito.
#
# --no-install-recommends mantém a imagem pequena, mas `chromium-common` só
# RECOMENDA fonte, então `fonts-liberation` entra explicitamente. O robô lê o
# DOM e não tira screenshot, então isso é cosmético — mas página sem fonte
# nenhuma é o tipo de diferença que confunde quem for depurar com o navegador
# visível (`MODO_HEADLESS=False`).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        chromium \
        chromium-driver \
        fonts-liberation \
    && rm -rf /var/lib/apt/lists/* \
    && chromium --version > /etc/chromium-version-construido \
    && chromedriver --version >> /etc/chromium-version-construido \
    && cat /etc/chromium-version-construido

# O código NÃO é copiado para dentro da imagem, de propósito: ele vem do bind
# mount, e é isso que permite o deploy ser cópia de arquivo + restart, sem
# rebuild. Igual ao que a `cimg` permitia — este Dockerfile troca a base, não o
# modelo de deploy.
#
# Também não há `pip install` aqui: cada container instala a SUA cadeia no
# arranque (`requirements-core` / `-api` / `-web`), que é como os quatro
# serviços compartilham uma imagem só.
WORKDIR /app

# Sem ENTRYPOINT próprio. A `cimg` tinha um `/docker-entrypoint.sh` que subia
# um `Xvfb :99` e os quatro serviços do compose o repetiam na mão — redundância
# sobre redundância, porque o script já era o default da imagem. E o Xvfb
# estava MORTO em produção: `ps` dentro do container mostrava só `sh` e
# `python`. Com `MODO_HEADLESS=True` o robô usa `--headless=new` e nunca encosta
# num display. Não se perde nada em uso; perde-se uma peça que mentia sobre o
# que estava rodando.
#
# DISPLAY também não é definido aqui: apontar para um X que não existe só adia
# a confusão de quem um dia puser MODO_HEADLESS=False.
CMD ["python", "--version"]
