# DISCOVERY NOTES — BotOTRSPostes

Notas de investigação e descobertas feitas durante a evolução do projeto. Registradas para não serem redescobertas do zero.

## 1. Natureza do projeto

Apesar do nome "OTRS", **não há código Perl/backend do OTRS/Znuny aqui**. É um script Python (Streamlit + Selenium) que automatiza a **interface web** do OTRS. Consequência: a robustez depende inteiramente de seletores CSS e da ordem de itens em dropdowns (contagens de setas). Mudanças na UI do OTRS podem quebrar o robô — não há API estável por trás.

## 2. Drift de infraestrutura (Portainer/CasaOS × Dockerfile)

O container que roda em produção **não corresponde ao `Dockerfile` do projeto**:

| | Dockerfile (repo) | Container real (produção) |
|---|---|---|
| Imagem base | `python:3.11-slim` + Chrome via apt | `cimg/python:3.11-browsers` |
| Porta | 4000 | **4500** |
| Origem | build do Dockerfile | `docker-compose.yml` gerado pelo CasaOS/Portainer |

O container real usa `network_mode: host`, monta `/DATA/AppData/otrs-bot:/app` e roda `pip install -r requirements.txt && streamlit run ... --server.port=4500` no `command`. **Um `docker compose build` produziria uma imagem diferente da que funciona.** Por isso todos os deploys foram feitos por `docker cp` + `docker restart`, sem rebuild.

## 3. Incidente: disco do servidor 100% cheio

**Sintoma**: erros `OSError: [Errno 28] No space left on device`; `historico.db` gravado com 0 bytes.

**Causa raiz**: com `MODO_DEBUG=True`, o código colocava o **logger raiz** em `DEBUG`, o que também ligava o log HTTP ultra-verboso do Selenium/urllib3. Dois arquivos em `logs/` cresceram para **18,5 GB** e **7,3 GB**, enchendo o disco de 457 GB do ZimaOS — que é **compartilhado** com muitos outros serviços (Jellyfin, n8n, etc.), derrubando mais do que só o bot.

**Correção**: root logger em `INFO`; libs ruidosas em `WARNING`; `RotatingFileHandler` (20MB, 3 backups). Logs gigantes removidos após `docker stop` (para não apagar arquivo sendo escrito).

**Lição**: `df -h /DATA` cedo em qualquer investigação — disco cheio se disfarça de "qualquer outro" bug (escritas falhando silenciosamente).

## 4. Bug do campo Horário

**Sintoma**: o horário gravado no chamado do OTRS não era o digitado — vinha a hora de "agora".

**Causa**: o valor padrão do `st.text_input` era `datetime.now()`, recalculado a cada rerun do Streamlit. Sem `key` fixa, o widget era tratado como novo a cada interação e o texto digitado era descartado.

**Descoberta importante**: só apagar a `key` do `session_state` **não** força o valor padrão de volta (o id do elemento no frontend permanece). A solução que funciona é **versionar a `key`** (`{nome}_{_form_versao}`) — reproduzido e confirmado no preview.

## 5. Bug de fuso horário

O container roda em **UTC**; Brasília é **UTC-3** (sem horário de verão desde 2019). A hora exibida/gravada saía 3h à frente (14:16 → 17:16). Corrigido com `agora_br()` (fuso fixo UTC-3) em todos os pontos voltados ao usuário.

## 6. Higiene do repositório

A pasta de trabalho acumulou arquivos de **outras sessões** que não pertencem ao bot (`CTOs Mana.xlsx`, `fotos_ctos/` com dezenas de fotos). Foram excluídos via `.gitignore` para não poluir o repositório. O `.env` (senhas reais do OTRS e do painel admin) e o `.painel_lockout.json` também estão no `.gitignore` e nunca são versionados.

## 7. Sobre o histórico de commits deste repositório

Os commits `v1.0.0`→`v1.4.0` foram reconstruídos a partir de **snapshots reais** do `app.py` preservados como backups no servidor de produção (`app.py.bak-*`), em ordem cronológica pelos timestamps reais dos deploys. Não é uma história fabricada: cada commit é um estado que efetivamente rodou em produção. A partir do commit de documentação, as datas são as reais da publicação no GitHub.
