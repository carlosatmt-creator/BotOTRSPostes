# CLAUDE.md

Guia para desenvolvimento assistido neste repositório.

## O que é

Aplicação **Streamlit + Selenium** que automatiza a abertura de chamados de troca de postes no **OTRS/Znuny** das empresas **OnNet** e **Sempre** (provedores em Minas Gerais). Não há acesso a API REST nem ao backend Perl do OTRS — a automação dirige a **interface web** do OTRS via cliques/teclas simuladas. Portanto, a robustez depende de seletores CSS e da ordem de itens em dropdowns; mudanças na UI do OTRS podem quebrar o robô.

## Arquitetura

Desde a v1.19.0 a lógica vive em **`core/`**, um pacote que **não importa Streamlit**, e o `app.py` é só a interface. É o que permite a mesma lógica servir a pontos de entrada diferentes (hoje o Streamlit; amanhã um executor em processo próprio ou uma API HTTP).

| Módulo | Responsabilidade |
|---|---|
| `core/config.py` | `BASE_DIR`, fuso/`agora_br()`, `configurar_logging()`, `ConfigManager` (lê/grava o `.env`) |
| `core/arquivos.py` | `temp_uploads/`, limpeza de órfãos, `eh_imagem()` |
| `core/cidades.py` | `cidades.json` (mapa cidade → regional por empresa) |
| `core/notificacoes.py` | `notificacoes.json` (supervisores por regional/cidade) |
| `core/horario.py` | leitura do horário do texto livre da notificação |
| `core/validacao.py` | `validar_dados()` do formulário |
| `core/seguranca.py` | senha do painel, bloqueio por tentativas, trava de execução única |
| `core/banco.py` | SQLite: histórico de chamados **e** agendamentos |
| `core/whatsapp.py` | Evolution GO — best-effort, nunca afeta o resultado |
| `core/robo.py` | `OTRSRobot` (Selenium) + mapas de fila/serviço + resolução do chromedriver |
| `core/executor.py` | `executar_agendamento()` e a thread que dispara os agendamentos |
| `app.py` | **só** Streamlit: 5 abas (Formulário, Agendados, Histórico, Configurações, Changelog) |

Regras que sustentam a separação:

- **Importar `core` não pode ter efeito colateral.** Nada de escrever em disco, subir thread ou desenhar tela. Quem faz isso é o ponto de entrada, chamando `configurar_logging()` e `iniciar_executor_agendamentos()` explicitamente. Foi por isso que o logging deixou de ser executado no corpo do módulo.
- **O núcleo não decide como mostrar erro.** `carregar_cidades_por_empresa()` levanta `CidadesIndisponiveis`; quem traduz isso em `st.error` + `st.stop()` é o `app.py`.
- **`core/__init__.py` é a API pública.** O `app.py` importa de lá; expor algo novo é acrescentar o nome àquela lista.
- Para patchar algo em teste, mire no **módulo que usa** o nome, não no que o define (ex.: `core.executor.OTRSRobot`, não `core.robo.OTRSRobot`) — e nos caminhos, no módulo dono, porque o reexport do pacote não acompanha monkeypatch.

`OTRSRobot.executar(dados)` faz o fluxo completo e devolve `(sucesso, chamado_pai, chamado_filho)`. `consultar_status_chamados(numeros)` lê o estado atual (**somente leitura**) e devolve `{numero: texto_do_estado}`.

Dados de apoio:
- `cidades.json` — mapa `empresa → { cidade → regional }`. Desde a v1.12.0 dá para editar pela aba **Configurações → Cidades**; a gravação é atômica e faz backup em `.bak`, porque um JSON inválido aqui derruba o app inteiro (`st.stop()` na carga).
- `logs/historico.db` — SQLite com os chamados abertos (data, assunto, chamado pai/filho e o status de cada um). Fica em `logs/` de propósito, pois essa pasta é volume persistente no Docker. O schema evolui por `ALTER TABLE` condicional em `_conexao_historico()` — para acrescentar coluna, basta declará-la em `_COLUNAS_STATUS`; nunca recrie a tabela, há dados de produção nela.
- `logs/historico.db` guarda **também** a tabela `agendamentos` (chamados marcados para criar depois), aberta por `_conexao_agendamentos()`. São helpers separados de propósito: as tabelas são independentes e não vale mexer numa função que já roda com dados reais.
- `agendamentos_anexos/` — anexos dos agendamentos. Fica **fora** de `temp_uploads/` porque aquele é varrido a cada 24h.

## Como rodar / testar

```bash
pip install -r requirements.txt
streamlit run app.py           # usa .env local
python -m py_compile app.py    # checagem rápida de sintaxe
python -m pytest               # suíte de testes (pip install -r requirements-dev.txt)
```

Para verificação de UI use o preview do Streamlit e cheque o campo pelo `aria-label`.

Antes de mexer na estrutura, rode `python -m pyflakes app.py core/*.py`: ele acha nome indefinido em **qualquer** caminho do arquivo, inclusive dentro do bloco protegido por senha, que não dá para exercitar clicando.

## Convenções importantes (aprendidas na prática)

1. **Fuso horário**: sempre use o helper `agora_br()` (UTC-3 fixo) para qualquer hora exibida ao usuário ou gravada. `datetime.now()` puro devolve UTC no container e mostra 3h a mais.
2. **Logging**: o **logger raiz deve ficar em `INFO`**, mesmo com `MODO_DEBUG=True` — só o logger da aplicação sobe para DEBUG. Colocar o root em DEBUG liga o log HTTP verboso do Selenium/urllib3 e **já lotou o disco do servidor** (ver `discovery-notes.md`). O handler é `RotatingFileHandler` (teto 20MB) — não troque por `FileHandler` simples.
3. **Widgets Streamlit com `key`**: campos que precisam sobreviver a reruns (ex. Horário) ou ser limpos no reset usam `key` **versionada** (`{nome}_{_form_versao}`). Só apagar do `session_state` não força o valor padrão de volta — é preciso trocar a versão da key.
4. **Imagem × PDF**: o formulário aceita os dois. No corpo do chamado só imagem é embutida (`eh_imagem()`) — PDF viraria figura quebrada e por isso é só citado pelo nome. No WhatsApp vai **um** anexo, com a imagem tendo preferência; `enviar_midia()` escolhe `type` "image" ou "document" pela extensão (ambos confirmados por envio real).
5. **Divisão sai do artigo ORIGINAL**: `escolher_artigo_para_dividir()` acha o e-mail com anexo (nas filas da Sempre o pai nasce com 3 artigos e o OTRS deixa aberta uma notificação automática sem anexo). A divisão troca o `ArticleID` na URL do link — clicar na linha da tabela **não** troca o artigo aberto. Nunca volte a escolher artigo por posição.
6. **Compatibilidade com Znuny**: não alterar a lógica de estados/transições/permissões sem testar de ponta a ponta criando um chamado real. Desde a v1.7.0 o robô **não depende mais da ordem dos itens**: seleciona pelo nome, via `selecionar_item(campo, "#Select", "Nome do item")`, que acha a `<option>` e dispara o `change` do jQuery (é o que mantém a cascata Fila → Serviço → SLA). Para mudar destino de fila/serviço, edite os mapas no topo de `core/robo.py` (`FILA_POR_EMPRESA`, `FILA_ROT_POR_REGIONAL`, `SERVICO_PAI`, `SERVICO_FILHO`) — **nunca** volte a contar setas.
7. **Segredos**: `.env` e `.painel_lockout.json` estão no `.gitignore`. Nunca versione credenciais. A senha do painel deve ficar em `SENHA_PAINEL_ADMIN_HASH` (PBKDF2); o `SENHA_PAINEL_ADMIN` em texto puro só existe como legado e o próprio painel oferece a conversão. Valide sempre por `senha_painel_confere()`, que usa `compare_digest`.
8. **Consulta de status é somente leitura**: `consultar_status_chamados()` só abre o `AgentTicketZoom` e lê o selo `span.Value.pill[class*="StateID-"]`. Não alterar isso para escrever nada no chamado. A classificação Aberto/Fechado usa o **texto** do estado, não o `StateID` — os estados do Znuny são configuráveis por instalação.
9. **Não existe API REST disponível no OTRS**: o GenericInterface do Znuny não tem web service configurado, e a doc `znuny-dev-api` é da API Perl interna (só roda dentro do servidor). Ver `discovery-notes.md` §6 antes de propor "usar a API".
10. **Regional nova exige mapear a fila**: se `cidades.json` ganhar uma cidade cuja regional não esteja em `FILA_ROT_POR_REGIONAL`, o robô **para de propósito** depois de criar o chamado pai. É melhor falhar do que mandar o chamado filho para a equipe errada (era o que acontecia antes com "São Paulo", que ia calado para NOROESTE DE MINAS).
11. **Destinatários do WhatsApp** ficam em `notificacoes.json` (gitignored, tem telefone de gente): supervisor por regional, exceção por cidade (tem prioridade) e cópia fixa opcional. Sem o arquivo, cai no padrão que reproduz o comportamento antigo (`WHATSAPP_DESTINO`). Um JSON inválido aqui **não** pode derrubar o app — diferente do `cidades.json`.
12. **WhatsApp é sempre best-effort**: `notificar_supervisor_whatsapp()` precisa continuar com `try/except Exception` amplo e nunca pode propagar erro para quem chama — o chamado já foi criado com sucesso antes dela ser chamada, e uma falha de rede/API não pode reverter esse resultado. O campo `url` de `/send/media` na Evolution GO é **base64 puro**, sem prefixo `data:<mime>;base64,` (com prefixo ela responde 400).

13. **Sempre encerrar a sessão do OTRS**: `_fazer_logout()` roda no `finally` de toda execução. Fechar o navegador não derruba a sessão, e o Znuny limita sessões simultâneas por usuário — sem logout, os logins passam a ser recusados. O logout precisa CLICAR no link da página (ele carrega um `ChallengeToken`); montar `?Action=Logout` na mão não funciona.
14. **Uma automação por vez**: `adquirir_lock_automacao()` / `liberar_lock_automacao()` protegem o clique de "Iniciar". Liberar sempre em `finally`.
15. **A variável `OTRS_BOT_SEM_EXECUTOR=1`** impede o `app.py` de subir o executor. Continua útil para importar a interface sem efeito colateral, mas deixou de ser essencial: os testes importam `core` direto, e importar o núcleo não sobe thread nenhuma.
16. **O executor só nasce na primeira sessão**: o Streamlit executa `app.py` quando alguém abre a página, não quando o container sobe — um `curl` na porta devolve 200 sem rodar o script. Ou seja, depois de um restart o executor de agendamentos fica parado até o primeiro acesso. (Com o `core/` extraído, dá para resolver isso de vez subindo o executor como processo próprio.) Não é falha: quem cobre essa janela é a recuperação de vencidos, que roda no primeiro ciclo e executa o que passou (desde que a obra ainda não tenha ocorrido). Ao verificar um deploy, **abra a página** — checar só o HTTP 200 não prova que a migração do banco rodou nem que a thread subiu.
17. **Agendamentos**: os anexos vão para `agendamentos_anexos/`, **nunca** para `temp_uploads/` — este é varrido a cada 24h e um agendamento para daqui a 10 dias perderia a foto. O executor é uma thread daemon no próprio processo do Streamlit (subida por `st.cache_resource`, uma vez por processo); ela **não pode chamar `st.*`**, pois roda sem contexto de sessão. Antes de executar qualquer agendamento é obrigatório passar por `reivindicar_agendamento()` — é o `UPDATE` condicional que impede chamado duplicado quando o executor e o botão "criar agora" pegam o mesmo registro. Se a trava de automação estiver ocupada, **adie** (volte para `pendente`); marcar erro perderia o chamado. `executar_em` é ISO-8601 com offset porque precisa ordenar/comparar — não use o formato de exibição do histórico.
18. **Driver e navegador**: `obter_caminho_chromedriver()` prefere um `chromedriver` do sistema (versões batem com o navegador por construção) e só cai no `webdriver_manager` se não houver. O `binary_location` **só** é definido quando o navegador do sistema é Chromium — onde existe `google-chrome` (produção x86 e Windows local), deixe o Selenium resolver sozinho, senão ele procura por "google-chrome" e falha. Manter `google-chrome` antes de `chromium` em `NAVEGADORES_DO_SISTEMA`. O ARM64 depende disso: o Google não publica Chrome para ARM64 Linux (ver `discovery-notes.md` §9).

## Deploy (produção)

Servidor **ZimaOS** (CasaOS) em `10.10.10.10`, pasta `/DATA/AppData/otrs-bot/`. Container `otrs_streamlit_app` (imagem `cimg/python:3.11-browsers`) na porta **4500**.

> ⚠️ **Drift de infra**: o `Dockerfile` do repo (`python:3.11-slim`, porta 4000) **não** é o que roda em produção — o container real foi criado pelo Portainer/CasaOS via `docker-compose.yml` (porta 4500, imagem `cimg`). Um `docker compose build` produziria uma imagem diferente da que está no ar.

Processo de deploy que funciona (sem rebuild):
1. Backup do `app.py` remoto (`.bak-<motivo>-<timestamp>`).
2. Enviar arquivos para `/DATA/AppData/otrs-bot/` e `docker cp` para dentro do container.
3. `docker restart otrs_streamlit_app`.
4. Verificar: `curl localhost:4500` (HTTP 200), logs sem `traceback`/`no space`.

Antes de qualquer deploy, faça `df -h /DATA` — o disco já encheu por causa de log verboso.
