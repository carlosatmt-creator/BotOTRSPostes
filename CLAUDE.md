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

Três pontos de entrada, todos sobre o mesmo núcleo:

| Entrada | Para quê |
|---|---|
| `streamlit run app.py` | interface antiga; **parada em produção** desde a v1.31.0, mantida como rollback |
| `python executor_main.py` | só o executor de agendamentos, sem interface — sobe com o container e não depende de alguém abrir a página |
| `uvicorn api:app` | API HTTP (FastAPI), base para o front e para integrações |
| `uvicorn web_server:app` | **a interface** — serve o front React (`web/dist`) e faz proxy para a API |

> **Aposentar o Streamlit não é o mesmo que removê-lo.** Ele fala direto com o banco, num processo só; o React depende de dois (`otrs_web` + `otrs_api`). Manter o container parado é o que permite voltar em ~40s com `docker stop otrs_web && docker start otrs_streamlit_app` — as duas não rodam juntas, disputariam a 4500. Rollback testado na troca; se um dia o `app.py` for removido de fato, esse caminho some junto e a decisão precisa ser consciente.

Regras que sustentam a separação:

- **Importar `core` não pode ter efeito colateral.** Nada de escrever em disco, subir thread ou desenhar tela. Quem faz isso é o ponto de entrada, chamando `configurar_logging()` e `iniciar_executor_agendamentos()` explicitamente. Foi por isso que o logging deixou de ser executado no corpo do módulo.
- **O núcleo não decide como mostrar erro.** `carregar_cidades_por_empresa()` levanta `CidadesIndisponiveis`; quem traduz isso em `st.error` + `st.stop()` é o `app.py`.
- **A API não aciona o robô na requisição, de propósito.** Uma execução leva 2-4 min de Selenium e não cabe num HTTP; há teste que falha se alguém criar rota que chame o `OTRSRobot`. Quem executa é sempre o executor. Desde a v1.21.0 o padrão para isso é `POST /execucoes` (202 + id) e `GET /execucoes/{id}` (status e progresso) — é o contrato que um front deve consumir.
- **Execução em voo não se desfaz.** `cancelar_agendamento()`, `atualizar_datahora_agendamento()` e `antecipar_agendamento()` só alcançam `AG_STATUS_EDITAVEIS` (`pendente`, `revisao`). Nunca inclua `executando` ali: cancelar apagaria anexos que o WhatsApp ainda usa, e remarcar/antecipar devolveria o status para `pendente`, fazendo o executor reivindicar de novo e abrir um segundo chamado igual.
- **A fila não é estrutura separada**: execução imediata é um agendamento com `executar_em = agora`. Nunca crie uma segunda fila — a proteção contra chamado duplicado (`reivindicar_agendamento`) vale para esta, e duplicá-la é repetir o risco.
- **Nenhum ponto de entrada roda o robô por conta própria.** Desde a v1.25.0 o `app.py` não tem **nenhuma** referência ao `OTRSRobot` — há teste que falha se voltar a ter. O botão "Iniciar Automação" chama `enfileirar_execucao()`, o "Criar agora" chama `antecipar_agendamento()` e o "Atualizar agora" do Histórico chama `pedir_atualizacao_de_status()`: os três só gravam. Quem abre navegador é o executor, sempre. Devolver qualquer uma dessas chamadas para a tela traz de volta a aba presa, o "já existe uma automação em andamento" no lugar da fila, e o trabalho morrendo se o operador fechar o navegador.
- **A consulta de status roda no executor, a cada `OTRS_STATUS_INTERVALO_H` horas** (`_ciclo_status`), e **só depois de a fila de criação esvaziar**. Se `adquirir_lock_automacao()` estiver ocupada, desiste e tenta na rodada seguinte — consulta atrasada não custa nada, chamado atrasado custa. Não a transforme num tipo de trabalho da fila: `agendamentos_a_executar()` decide entre executar e revisar comparando a `data_obra`, que uma consulta não tem, e dar um `tipo` ao registro obrigaria a blindar justamente o caminho que abre chamado de verdade.
- **Anexo enviado pela API nunca vira caminho a partir do nome do cliente.** `gravar_upload()` grava como `<uuid>.<ext>` com extensão de lista fechada, e `caminho_de_upload()` resolve com `realpath` e confirma que o destino está dentro de `temp_uploads/`. Não troque isso por checagem de string.
- **A escrita pela API HTTP exige token.** `OTRS_API_TOKEN` no `.env` + cabeçalho `X-API-Key`. Não confie em checar `request.client.host` para liberar "localhost": atrás de proxy reverso isso vale para qualquer um.
- **O front React nunca fala direto com a API.** `web_server.py` serve o bundle e faz proxy de `/api` — por isso a API segue em `127.0.0.1` (ela tem rotas que gravam o `.env`; não é serviço para abrir na rede) e o `X-API-Key` fica no servidor. Não mova a chamada para o navegador "para simplificar": tudo que o cliente manda, o usuário lê no devtools. O proxy também **bloqueia** `/config`, `/notificacoes` e `/cidades/{empresa}` com 403 — configuração é só pelo Streamlit, que pede a senha do painel.
- **O `dist/` do front é construído fora do servidor** (`npm run build` em `web/`) e sobe pelo bind mount, como o resto do código. Não há build no deploy, igual ao Python.
- **Configuração pela API exige DOIS segredos.** As rotas de `/config`, `/cidades/{empresa}` e `/notificacoes` pedem `X-Painel-Senha` além do `X-API-Key`, porque alcançam o `.env` — onde mora a senha do OTRS. Nunca junte os dois níveis: o token existe para um front abrir chamado, e com segredo único esse mesmo front poderia reescrever as credenciais do robô. O que se pode gravar no `.env` é a lista fechada `CHAVES_EDITAVEIS_PAINEL`; abrir para chave livre permitiria fixar o próprio `OTRS_API_TOKEN` ou regravar `SENHA_PAINEL_ADMIN` em texto puro. Modelo de escrita usa `extra="forbid"` — o padrão do Pydantic é ignorar campo desconhecido, o que responderia 200 a um pedido descartado pela metade.
- **O Uptime Kuma monitora `http://10.10.10.10:4500/api/saude`**, não a 4600. Ele roda em rede *bridge*, então `127.0.0.1` lá dentro é ele mesmo e a API interna é inalcançável — pela 4500 o teste ainda cobre mais: front no ar, API no ar e sistema saudável, num pedido só. Monitor #4, a cada 120s, com **2 retries**: um deploy reinicia o container por ~40s e sem isso todo deploy viraria alarme falso.
- **O alerta vai para o Telegram, e a mensagem precisa ser explicativa por um motivo técnico**: o Kuma só sabe dizer *"Request failed with status code 503"* — o motivo (disco, executor, fila) está no **corpo** da resposta, que ele não repassa. Por isso o template lista as três causas possíveis e aponta a URL onde está a resposta. Se um dia surgir uma quarta causa em `core/saude.py`, o template do Kuma precisa acompanhar, senão a mensagem passa a mentir por omissão.
- **Configuração do Kuma se faz por socket.io**, não por REST — ele não tem API de monitores. Duas armadilhas que custaram tentativas: emitir `login` antes do servidor mandar `loginRequired` faz o pedido se perder, e o `monitorList` chega **antes** do ack do login; e na 2.x a coluna `monitor.conditions` é `NOT NULL`, então criar monitor sem esse campo falha no INSERT. Ao salvar, `editMonitor` e `addNotification` querem o **objeto inteiro** — mandar só o campo alterado apaga o resto.
- **O Histórico pagina na EXIBIÇÃO, não na carga.** `GET /historico` aceita `limite` (teto 500) e `deslocamento` desde a v1.33.0, e a tela pede lotes de 200 até vir lote incompleto — mas carrega o histórico **inteiro** de propósito: os contadores do topo e os dois filtros valem sobre tudo, e paginar na carga faria "🟢 Abertos" medir só a página à vista. O padrão de `listar_chamados_historico()` tem de seguir sendo "tudo": `numeros_para_verificar()` varre o histórico completo, e um teto padrão ali faria os chamados mais antigos pararem de ser verificados calados (há teste com 300 registros justamente porque um teste de meia dúzia passaria mesmo com teto de 200). A resposta da rota é uma **lista**, não um envelope com total — quem pagina sabe que acabou quando volta menos que pediu.
- **A atualização de status do Histórico não tem rota, e não precisa ter**: desde a v1.25.0 o executor a faz sozinho de 6 em 6 horas, então `GET /historico` já devolve `status_pai`, `status_filho` e `status_verificado_em` atualizados — um front só precisa exibir.
- **`core/__init__.py` é a API pública.** O `app.py` importa de lá; expor algo novo é acrescentar o nome àquela lista.
- Para patchar algo em teste, mire no **módulo que usa** o nome, não no que o define (ex.: `core.executor.OTRSRobot`, não `core.robo.OTRSRobot`) — e nos caminhos, no módulo dono, porque o reexport do pacote não acompanha monkeypatch.

`OTRSRobot.executar(dados)` faz o fluxo completo e devolve `(sucesso, chamado_pai, chamado_filho)`. `consultar_status_chamados(numeros)` lê o estado atual (**somente leitura**) e devolve `{numero: texto_do_estado}`.

Dados de apoio:
- `cidades.json` — mapa `empresa → { cidade → regional }`. Desde a v1.12.0 dá para editar pela aba **Configurações → Cidades**; a gravação é atômica e faz backup em `.bak`, porque um JSON inválido aqui derruba o app inteiro (`st.stop()` na carga). `salvar_cidades_por_empresa()` também atualiza o `CIDADES_POR_EMPRESA` **no lugar** (`clear`/`update`): quem importou o nome segura uma referência ao objeto, e sem isso a cidade recém-cadastrada só aparecia depois de reiniciar o processo. Vale só para o processo que gravou — os outros dois containers seguem com o mapa do arranque.
- `logs/historico.db` — SQLite com os chamados abertos (data, assunto, chamado pai/filho e o status de cada um). Fica em `logs/` de propósito, pois essa pasta é volume persistente no Docker. O schema evolui por `ALTER TABLE` condicional em `_conexao_historico()` — para acrescentar coluna, basta declará-la em `_COLUNAS_STATUS`; nunca recrie a tabela, há dados de produção nela.
- `logs/historico.db` guarda **também** a tabela `agendamentos` (chamados marcados para criar depois), aberta por `_conexao_agendamentos()`. São helpers separados de propósito: as tabelas são independentes e não vale mexer numa função que já roda com dados reais.
- **Por que SQLite, e quando revisar**: 32 KB, ~57 registros, três processos (interface, executor, API) escrevendo no mesmo arquivo e **zero** `database is locked` até hoje — as conexões são curtas e o robô só toca o banco depois do Selenium, não durante. Postgres passaria a valer com múltiplas instâncias da aplicação, muitos usuários simultâneos, ou se o banco ficar em máquina diferente da aplicação (SQLite sobre filesystem de rede é ruim de verdade).
- **Não ligue `journal_mode=WAL` sem trocar o backup junto.** WAL faz leitor não travar com escritor, o que é tentador com três processos — mas aí `cp historico.db` **deixa de ser backup completo**, porque dados confirmados podem estar no arquivo `-wal` ainda não integrado. E é exatamente assim que o procedimento de deploy faz backup. Se um dia o WAL for necessário, troque o backup para `sqlite3 .backup` ou `VACUUM INTO` na mesma mudança.
- **Migração de schema**: para acrescentar coluna, declare em `_COLUNAS_STATUS` (chamados) ou `_COLUNAS_AGENDAMENTOS` (agendamentos) — `_garantir_colunas()` faz o `ALTER TABLE ADD COLUMN` condicional a cada conexão. Nada de Alembic: ele traz o SQLAlchemy junto e, no SQLite, contorna os limites do `ALTER` **recriando a tabela**, que é justamente o proibido aqui. O mecanismo só sabe ACRESCENTAR — renomear/remover/mudar tipo é operação manual, com backup do `.db` antes.
- `agendamentos_anexos/` — anexos dos agendamentos. Fica **fora** de `temp_uploads/` porque aquele é varrido a cada 24h.

## Como rodar / testar

```bash
pip install -r requirements.txt
streamlit run app.py           # usa .env local
python -m py_compile app.py    # checagem rápida de sintaxe
python -m pytest               # suíte de testes (pip install -r requirements-dev.txt)
```

Para verificação de UI use o preview do Streamlit e cheque o campo pelo `aria-label`.

Antes de mexer na estrutura, rode `python -m pyflakes app.py api.py executor_main.py core/*.py tests/*.py`: ele acha nome indefinido em **qualquer** caminho do arquivo, inclusive dentro do bloco protegido por senha, que não dá para exercitar clicando. Os mesmos dois comandos rodam no GitHub Actions a cada push (`.github/workflows/testes.yml`).

O CI **avisa, não impede**: o deploy é manual (cópia de arquivo + restart), então um resultado vermelho não bloqueia a subida. Serve como seguro contra esquecimento.

**Todo estado em disco que o núcleo escreve precisa estar em `_CAMINHOS` (`tests/conftest.py`)** — banco, anexos, `.env`, `cidades.json`, `notificacoes.json`, travas. A fixture `core` redireciona a lista inteira para um diretório temporário e falha se algum caminho escapar. Módulo novo que grave arquivo entra ali **na mesma mudança**, senão a suíte passa a reescrever os arquivos reais do projeto — foi o que quase aconteceu com o `.env`, que tem as credenciais do OTRS.

**Teste de segurança que passa não prova nada até você quebrar o código de propósito.** Ao acrescentar proteção, mute a linha que protege e confirme que algum teste falha. Foi assim que se descobriu que dois testes das rotas de configuração passavam por acidente: um checava só o conteúdo do `.env`, sem o status, e o arquivo ficava igual tanto no caminho certo quanto no 422.

O `pyflakes` sai com código 1 em **qualquer** aviso e **não interpreta `# noqa`** — por isso o `core/__init__.py` declara `__all__` em vez de marcar as reexportações com noqa.

## Convenções importantes (aprendidas na prática)

1. **Fuso horário**: sempre use o helper `agora_br()` (UTC-3 fixo) para qualquer hora exibida ao usuário ou gravada. `datetime.now()` puro devolve UTC no container e mostra 3h a mais.
2. **Logging**: o **logger raiz deve ficar em `INFO`**, mesmo com `MODO_DEBUG=True` — só o logger da aplicação sobe para DEBUG. Colocar o root em DEBUG liga o log HTTP verboso do Selenium/urllib3 e **já lotou o disco do servidor** (ver `discovery-notes.md`). O handler é `RotatingFileHandler` (teto 20MB) — não troque por `FileHandler` simples.
3. **Widgets Streamlit com `key`**: campos que precisam sobreviver a reruns (ex. Horário) ou ser limpos no reset usam `key` **versionada** (`{nome}_{_form_versao}`). Só apagar do `session_state` não força o valor padrão de volta — é preciso trocar a versão da key.
   **Dentro de `st.fragment`, `st.rerun()` recarrega só o fragmento.** Para trocar a página inteira (fechar o painel de acompanhamento, ou recriar o fragmento sem `run_every` quando a execução termina) é preciso `st.rerun(scope="app")` — sem isso o fragmento se redesenha e o botão parece não funcionar.
4. **Imagem × PDF**: o formulário aceita os dois. No corpo do chamado só imagem é embutida (`eh_imagem()`) — PDF viraria figura quebrada e por isso é só citado pelo nome. No WhatsApp vai **um** anexo, com a imagem tendo preferência; `enviar_midia()` escolhe `type` "image" ou "document" pela extensão (ambos confirmados por envio real).
5. **Divisão sai do artigo ORIGINAL**: `escolher_artigo_para_dividir()` acha o e-mail com anexo (nas filas da Sempre o pai nasce com 3 artigos e o OTRS deixa aberta uma notificação automática sem anexo). A divisão troca o `ArticleID` na URL do link — clicar na linha da tabela **não** troca o artigo aberto. Nunca volte a escolher artigo por posição.
6. **Compatibilidade com Znuny**: não alterar a lógica de estados/transições/permissões sem testar de ponta a ponta criando um chamado real. Desde a v1.7.0 o robô **não depende mais da ordem dos itens**: seleciona pelo nome, via `selecionar_item(campo, "#Select", "Nome do item")`, que acha a `<option>` e dispara o `change` do jQuery (é o que mantém a cascata Fila → Serviço → SLA). Para mudar destino de fila/serviço, edite os mapas no topo de `core/robo.py` (`FILA_POR_EMPRESA`, `FILA_ROT_POR_REGIONAL`, `SERVICO_PAI`, `SERVICO_FILHO`) — **nunca** volte a contar setas.
7. **Segredos**: `.env` e `.painel_lockout.json` estão no `.gitignore`. Nunca versione credenciais. A senha do painel deve ficar em `SENHA_PAINEL_ADMIN_HASH` (PBKDF2); o `SENHA_PAINEL_ADMIN` em texto puro só existe como legado e o próprio painel oferece a conversão. Valide sempre por `senha_painel_confere()`, que usa `compare_digest`.
8. **Consulta de status é somente leitura**: `consultar_status_chamados()` só abre o `AgentTicketZoom` e lê o selo `span.Value.pill[class*="StateID-"]`. Não alterar isso para escrever nada no chamado. A classificação Aberto/Fechado usa o **texto** do estado, não o `StateID` — os estados do Znuny são configuráveis por instalação. Quem dispara é o executor (`_ciclo_status`), nunca a tela.
9. **Não existe API REST disponível no OTRS**: o GenericInterface do Znuny não tem web service configurado, e a doc `znuny-dev-api` é da API Perl interna (só roda dentro do servidor). Ver `discovery-notes.md` §6 antes de propor "usar a API".
10. **Regional nova exige mapear a fila**: se `cidades.json` ganhar uma cidade cuja regional não esteja em `FILA_ROT_POR_REGIONAL`, o robô **para de propósito** depois de criar o chamado pai. É melhor falhar do que mandar o chamado filho para a equipe errada (era o que acontecia antes com "São Paulo", que ia calado para NOROESTE DE MINAS).
11. **Destinatários do WhatsApp** ficam em `notificacoes.json` (gitignored, tem telefone de gente): supervisor por regional, exceção por cidade (tem prioridade) e cópia fixa opcional. Sem o arquivo, cai no padrão que reproduz o comportamento antigo (`WHATSAPP_DESTINO`). Um JSON inválido aqui **não** pode derrubar o app — diferente do `cidades.json`.
12. **WhatsApp é sempre best-effort**: `notificar_supervisor_whatsapp()` precisa continuar com `try/except Exception` amplo e nunca pode propagar erro para quem chama — o chamado já foi criado com sucesso antes dela ser chamada, e uma falha de rede/API não pode reverter esse resultado. O campo `url` de `/send/media` na Evolution GO é **base64 puro**, sem prefixo `data:<mime>;base64,` (com prefixo ela responde 400).

13. **Sempre encerrar a sessão do OTRS**: `_fazer_logout()` roda no `finally` de toda execução. Fechar o navegador não derruba a sessão, e o Znuny limita sessões simultâneas por usuário — sem logout, os logins passam a ser recusados. O logout precisa CLICAR no link da página (ele carrega um `ChallengeToken`); montar `?Action=Logout` na mão não funciona.
14. **Uma automação por vez**: `adquirir_lock_automacao()` / `liberar_lock_automacao()` protegem o clique de "Iniciar". Liberar sempre em `finally`.
15. **A variável `OTRS_BOT_SEM_EXECUTOR=1`** impede o `app.py` de subir o executor embutido. É o que se usa quando o executor roda como processo próprio (`executor_main.py`), para não haver dois. Ter dois não é perigoso — a reivindicação atômica impede chamado duplicado —, mas é desperdício.
16. **O executor embutido só nasce na primeira sessão**: o Streamlit executa `app.py` quando alguém abre a página, não quando o container sobe — um `curl` na porta devolve 200 sem rodar o script. **Resolvido na v1.20.0** rodando o executor como processo próprio, que sobe junto com o container. A observação segue valendo para verificar deploy: **abra a página**, porque só assim o script do Streamlit roda. Não é falha: quem cobre essa janela é a recuperação de vencidos, que roda no primeiro ciclo e executa o que passou (desde que a obra ainda não tenha ocorrido). Ao verificar um deploy, **abra a página** — checar só o HTTP 200 não prova que a migração do banco rodou nem que a thread subiu.
17. **Agendamentos**: os anexos vão para `agendamentos_anexos/`, **nunca** para `temp_uploads/` — este é varrido a cada 24h e um agendamento para daqui a 10 dias perderia a foto. O executor é uma thread daemon no próprio processo do Streamlit (subida por `st.cache_resource`, uma vez por processo); ela **não pode chamar `st.*`**, pois roda sem contexto de sessão. Antes de executar qualquer agendamento é obrigatório passar por `reivindicar_agendamento()` — é o `UPDATE` condicional que impede chamado duplicado quando o executor e o botão "criar agora" pegam o mesmo registro. Se a trava de automação estiver ocupada, **adie** (volte para `pendente`); marcar erro perderia o chamado. `executar_em` é ISO-8601 com offset porque precisa ordenar/comparar — não use o formato de exibição do histórico.
18. **Driver e navegador**: `obter_caminho_chromedriver()` prefere um `chromedriver` do sistema (versões batem com o navegador por construção) e só cai no `webdriver_manager` se não houver. O `binary_location` **só** é definido quando o navegador do sistema é Chromium — onde existe `google-chrome` (produção x86 e Windows local), deixe o Selenium resolver sozinho, senão ele procura por "google-chrome" e falha. Manter `google-chrome` antes de `chromium` em `NAVEGADORES_DO_SISTEMA`. O ARM64 depende disso: o Google não publica Chrome para ARM64 Linux (ver `discovery-notes.md` §9).

## Deploy (produção)

Servidor **ZimaOS** (CasaOS) em `10.10.10.10`, pasta `/DATA/AppData/otrs-bot/`. Desde a v1.20.0 são **três containers**, todos da imagem `cimg/python:3.11-browsers` e compartilhando o mesmo bind mount:

| Container | O que roda | Porta |
|---|---|---|
| `otrs_web` | **a interface** — React + proxy (`web_server.py`) | **4500** (publicada) |
| `otrs_streamlit_app` | interface antiga, **parada** desde a v1.31.0 | — (assumiria a 4500) |
| `otrs_executor` | `executor_main.py` — dispara os agendamentos | — |
| `otrs_api` | `uvicorn api:app` | **4600**, só em `127.0.0.1` |

Os três leem o mesmo `logs/historico.db`. Não há risco de chamado duplicado porque toda execução passa por `reivindicar_agendamento()` — mas **`OTRS_BOT_SEM_EXECUTOR=1` precisa estar no `.env`**, senão o Streamlit sobe um segundo executor e os dois disputam à toa.

**Não existe build.** O `Dockerfile` foi removido na v1.26.0: descrevia uma imagem (`python:3.11-slim`, porta 4000) que ninguém usava, e o compose nem tem `build:` — usa `image:` com `pull_policy: never`. O código vem do bind mount, e é por isso que deploy é cópia de arquivo + restart.

> ⚠️ **`otrs_executor` e `otrs_api` não são gerenciados por compose.** Foram criados com `docker run` e não têm rótulo de compose; `docker compose ps` mostra só o `main_app`. O `docker-compose.yml` os declara desde a v1.26.0 para existir um registro de como recriá-los, mas rodar `docker compose up -d` hoje falha com *"container name already in use"*. Para adotá-los: `docker stop otrs_executor otrs_api && docker rm otrs_executor otrs_api && docker compose up -d` — o estado todo vive no bind mount, então nada se perde.

O diretório `/DATA/AppData/otrs-bot` é **bind mount** de `/app` no container (confirmado nos dois sentidos): copiar para o host já basta, o `docker cp` é redundante.

Processo de deploy que funciona (sem rebuild):
1. `df -h /DATA` — o disco já encheu por causa de log verboso.
2. Backup do `app.py` remoto **e do banco** (`.bak-<motivo>-<timestamp>`), conferindo que os arquivos existem antes de seguir.
3. Enviar **`app.py`, a pasta `core/` inteira e o `CHANGELOG.md`**. Desde a v1.19.0 o `app.py` sozinho não roda: ele importa `core`, e sem a pasta o app sobe quebrado.
4. `docker restart otrs_streamlit_app`.
5. **Abrir a página** (não só `curl`) — ver convenção 16: sem uma sessão de verdade o script nem executa, então a migração do banco não roda e o executor não sobe.
6. Verificar: versão no rodapé, as 5 abas sem exceção, contagem do histórico igual à de antes, logs sem `traceback`/`ModuleNotFound`/`no space`.

### Armadilhas de shell no deploy (custaram uma queda)

- **`sudo cmd1 && cmd2` roda só o `cmd1` como root.** O `cmd2` executa como o usuário comum e falha calado em pasta de root. Foi assim que o `mkdir` de `core/` não aconteceu e a produção ficou com `app.py` novo sem o núcleo. Use sempre `sudo sh -c 'cmd1 && cmd2'`.
- **SFTP entra como o usuário comum.** Uma pasta de staging criada com `sudo` fica de root e o upload falha com *Permission denied*. Crie o staging sem `sudo` (o `/tmp` é world-writable; `$HOME` neste servidor é `/DATA`, que **não** é gravável).
- **`docker exec ... ls /app/core/*.py` não expande o glob** — não há shell dentro do `exec`. Use `docker exec ... sh -c "..."`.
- **Script Python solto no container precisa de `-w /app`**, senão `import core` falha por não estar no `sys.path`.

Antes de dar como certo qualquer passo, confira o resultado: `cp` silencioso e `mkdir` que não aconteceu foram exatamente o que quebrou.
