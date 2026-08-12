# CLAUDE.md

Guia para desenvolvimento assistido neste repositório.

## O que é

Aplicação **React + FastAPI + Selenium** que automatiza a abertura de chamados de troca de postes no **OTRS/Znuny** das empresas **OnNet** e **Sempre** (provedores em Minas Gerais). Não há acesso a API REST nem ao backend Perl do OTRS — a automação dirige a **interface web** do OTRS via cliques/teclas simuladas. Portanto, a robustez depende de seletores CSS e da ordem de itens em dropdowns; mudanças na UI do OTRS podem quebrar o robô.

## Arquitetura

Desde a v1.19.0 a lógica vive em **`core/`**, um pacote que **não conhece interface**. É o que permite a mesma lógica servir aos três pontos de entrada sem duplicar nada.

| Módulo | Responsabilidade |
|---|---|
| `core/config.py` | `BASE_DIR`, fuso/`agora_br()`, `configurar_logging()`, `ConfigManager` (lê/grava o `.env`) |
| `core/arquivos.py` | `temp_uploads/`, limpeza de órfãos, `eh_imagem()` |
| `core/cidades.py` | `cidades.json` (mapa cidade → regional por empresa) |
| `core/notificacoes.py` | `notificacoes.json` (supervisores por regional/cidade) |
| `core/horario.py` | leitura do horário do texto livre da notificação |
| `core/validacao.py` | `validar_dados()` do formulário |
| `core/seguranca.py` | senha do painel, bloqueio por tentativas, trava de execução única |
| `core/usuarios.py` | usuários, papéis e sessões do login (v1.42.0) |
| `core/banco.py` | SQLite: histórico de chamados **e** agendamentos |
| `core/whatsapp.py` | Evolution GO — best-effort, nunca afeta o resultado |
| `core/robo.py` | `OTRSRobot` (Selenium) + mapas de fila/serviço + resolução do chromedriver |
| `core/executor.py` | `executar_agendamento()` e o laço que dispara os agendamentos |
| `web/src/` | o front React: 5 abas (Formulário, Agendados, Histórico, Configurações, Changelog) |

Três pontos de entrada, todos sobre o mesmo núcleo:

| Entrada | Para quê |
|---|---|
| `python executor_main.py` | só o executor de agendamentos — sobe com o container e é o **único** que abre navegador |
| `uvicorn api:app` | API HTTP (FastAPI), base para o front e para integrações |
| `uvicorn web_server:app` | **a interface** — serve o front React (`web/dist`) e faz proxy para a API |

> **A interface Streamlit (`app.py`) foi removida do repositório na v1.34.0.** Ela já estava parada em produção desde a v1.31.0 e sem container desde a v1.32.0, então não era mais rollback de nada — era código morto que toda leitura do projeto pagava. Está no histórico do git: `git show v1.33.0:app.py`.

Regras que sustentam a separação:

- **Importar `core` não pode ter efeito colateral.** Nada de escrever em disco, subir thread ou desenhar tela. Quem faz isso é o ponto de entrada, chamando `configurar_logging()` e `rodar_executor()` explicitamente. Foi por isso que o logging deixou de ser executado no corpo do módulo.
- **O núcleo não decide como mostrar erro.** `carregar_cidades_por_empresa()` levanta `CidadesIndisponiveis`; quem traduz isso em resposta HTTP é o ponto de entrada.
- **A API não aciona o robô na requisição, de propósito.** Uma execução leva 2-4 min de Selenium e não cabe num HTTP; há teste que falha se alguém criar rota que chame o `OTRSRobot`. Quem executa é sempre o executor. Desde a v1.21.0 o padrão para isso é `POST /execucoes` (202 + id) e `GET /execucoes/{id}` (status e progresso) — é o contrato que um front deve consumir.
- **Execução em voo não se desfaz.** `cancelar_agendamento()`, `atualizar_datahora_agendamento()` e `antecipar_agendamento()` só alcançam `AG_STATUS_EDITAVEIS` (`pendente`, `revisao`). Nunca inclua `executando` ali: cancelar apagaria anexos que o WhatsApp ainda usa, e remarcar/antecipar devolveria o status para `pendente`, fazendo o executor reivindicar de novo e abrir um segundo chamado igual.
- **A fila não é estrutura separada**: execução imediata é um agendamento com `executar_em = agora`. Nunca crie uma segunda fila — a proteção contra chamado duplicado (`reivindicar_agendamento`) vale para esta, e duplicá-la é repetir o risco.
- **Nenhum ponto de entrada roda o robô por conta própria.** Nem `api.py` nem `web_server.py` citam o `OTRSRobot` — há teste que falha se voltarem a citar. "Iniciar Automação" chama `enfileirar_execucao()`, "Criar agora" chama `antecipar_agendamento()` e "Atualizar agora" chama `pedir_atualizacao_de_status()`: os três só gravam. Quem abre navegador é o executor, sempre. Devolver qualquer uma dessas chamadas para a camada HTTP traz de volta a requisição presa por minutos e o trabalho morrendo se o operador fechar o navegador.
- **A consulta de status roda no executor, a cada `OTRS_STATUS_INTERVALO_H` horas** (`_ciclo_status`), e **só depois de a fila de criação esvaziar**. Se `adquirir_lock_automacao()` estiver ocupada, desiste e tenta na rodada seguinte — consulta atrasada não custa nada, chamado atrasado custa. Não a transforme num tipo de trabalho da fila: `agendamentos_a_executar()` decide entre executar e revisar comparando a `data_obra`, que uma consulta não tem, e dar um `tipo` ao registro obrigaria a blindar justamente o caminho que abre chamado de verdade.
- **Anexo enviado pela API nunca vira caminho a partir do nome do cliente.** `gravar_upload()` grava como `<uuid>.<ext>` com extensão de lista fechada, e `caminho_de_upload()` resolve com `realpath` e confirma que o destino está dentro de `temp_uploads/`. Não troque isso por checagem de string.
- **A escrita pela API HTTP exige token.** `OTRS_API_TOKEN` no `.env` + cabeçalho `X-API-Key`. Não confie em checar `request.client.host` para liberar "localhost": atrás de proxy reverso isso vale para qualquer um.
- **O front React nunca fala direto com a API.** `web_server.py` serve o bundle e faz proxy de `/api` — por isso a API segue em `127.0.0.1` (ela tem rotas que gravam o `.env`; não é serviço para abrir na rede) e o `X-API-Key` fica no servidor. Não mova a chamada para o navegador "para simplificar": tudo que o cliente manda, o usuário lê no devtools. Desde a v1.42.0 os DOIS segredos são injetados aqui e nenhum sai do servidor (`X-API-Key` e `X-Painel-Token`) — antes, o `X-Painel-Senha` era REPASSADO do navegador, porque só o usuário o sabia; com login, quem prova identidade é a sessão e o segundo segredo deixou de ser humano.
- **O portão do login é o PROXY, não a tela.** Sem sessão válida, `proxy()` responde **401 e não injeta o token** — a requisição nem chega à API. Isso não é preciosismo: até a v1.41.3 o sistema esteve publicado na internet **sem autenticação nenhuma**, e `POST /api/agendamentos` de qualquer visitante respondia 201, abrindo chamado real no OTRS. A causa foi exatamente a injeção do `X-API-Key`, correta em LAN e universal quando publicada. Esconder componente em React não fecha nada — o `curl` continua passando. Duas exceções deliberadas: `/api/saude` fica **livre** (é o que o Uptime Kuma monitora; exigir sessão viraria alarme falso permanente) e `/api/config*` exige papel **admin**, checado no mesmo lugar. A tela também esconde, mas isso é cortesia: quem recusa é o proxy.
- **O `dist/` do front é construído fora do servidor** (`npm run build` em `web/`) e sobe pelo bind mount, como o resto do código. Não há build no deploy, igual ao Python.
- **Configuração pela API exige DOIS segredos.** As rotas de `/config`, `/cidades/{empresa}` e `/notificacoes` pedem `X-Painel-Token` (ou o legado `X-Painel-Senha`) além do `X-API-Key`, porque alcançam o `.env` — onde mora a senha do OTRS. Nunca junte os dois níveis: o token existe para um front abrir chamado, e com segredo único esse mesmo front poderia reescrever as credenciais do robô. O que se pode gravar no `.env` é a lista fechada `CHAVES_EDITAVEIS_PAINEL`; abrir para chave livre permitiria fixar o próprio `OTRS_API_TOKEN` ou regravar `SENHA_PAINEL_ADMIN` em texto puro. Modelo de escrita usa `extra="forbid"` — o padrão do Pydantic é ignorar campo desconhecido, o que responderia 200 a um pedido descartado pela metade.
- **O Uptime Kuma monitora `http://10.10.10.10:4500/api/saude`**, não a 4600. Ele roda em rede *bridge*, então `127.0.0.1` lá dentro é ele mesmo e a API interna é inalcançável — pela 4500 o teste ainda cobre mais: front no ar, API no ar e sistema saudável, num pedido só. Monitor #4, a cada 120s, com **2 retries**: um deploy reinicia o container por ~40s e sem isso todo deploy viraria alarme falso.
- **O alerta vai para o Telegram, e a mensagem precisa ser explicativa por um motivo técnico**: o Kuma só sabe dizer *"Request failed with status code 503"* — o motivo (disco, executor, fila) está no **corpo** da resposta, que ele não repassa. Por isso o template lista as três causas possíveis e aponta a URL onde está a resposta. São **cinco** causas hoje (disco, executor sem sinal, fila travada, execução que falhou e backup atrasado), e o template do Kuma precisa listar todas: causa nova em `core/saude.py` sem atualizar o template faz a mensagem mentir por omissão.
- **Configuração do Kuma se faz por socket.io**, não por REST — ele não tem API de monitores. Duas armadilhas que custaram tentativas: emitir `login` antes do servidor mandar `loginRequired` faz o pedido se perder, e o `monitorList` chega **antes** do ack do login; e na 2.x a coluna `monitor.conditions` é `NOT NULL`, então criar monitor sem esse campo falha no INSERT. Ao salvar, `editMonitor` e `addNotification` querem o **objeto inteiro** — mandar só o campo alterado apaga o resto.
- **O Histórico pagina na EXIBIÇÃO, não na carga.** `GET /historico` aceita `limite` (teto 500) e `deslocamento` desde a v1.33.0, e a tela pede lotes de 200 até vir lote incompleto — mas carrega o histórico **inteiro** de propósito: os contadores do topo e os dois filtros valem sobre tudo, e paginar na carga faria "🟢 Abertos" medir só a página à vista. O padrão de `listar_chamados_historico()` tem de seguir sendo "tudo": `numeros_para_verificar()` varre o histórico completo, e um teto padrão ali faria os chamados mais antigos pararem de ser verificados calados (há teste com 300 registros justamente porque um teste de meia dúzia passaria mesmo com teto de 200). A resposta da rota é uma **lista**, não um envelope com total — quem pagina sabe que acabou quando volta menos que pediu.
- **A atualização de status do Histórico não tem rota, e não precisa ter**: desde a v1.25.0 o executor a faz sozinho de 6 em 6 horas, então `GET /historico` já devolve `status_pai`, `status_filho` e `status_verificado_em` atualizados — um front só precisa exibir.
- **`core/__init__.py` é a API pública.** Os pontos de entrada importam de lá; expor algo novo é acrescentar o nome àquela lista.
- Para patchar algo em teste, mire no **módulo que usa** o nome, não no que o define (ex.: `core.executor.OTRSRobot`, não `core.robo.OTRSRobot`) — e nos caminhos, no módulo dono, porque o reexport do pacote não acompanha monkeypatch.

`OTRSRobot.executar(dados)` faz o fluxo completo e devolve `(sucesso, chamado_pai, chamado_filho)`. `consultar_status_chamados(numeros)` lê o estado atual (**somente leitura**) e devolve `{numero: texto_do_estado}`.

Dados de apoio:
- `cidades.json` — mapa `empresa → { cidade → regional }`. Dá para editar pela aba **Configurações → Cidades**; a gravação é atômica e faz backup em `.bak`, porque um JSON inválido aqui impede o sistema de carregar a lista de cidades. `salvar_cidades_por_empresa()` também atualiza o `CIDADES_POR_EMPRESA` **no lugar** (`clear`/`update`): quem importou o nome segura uma referência ao objeto, e sem isso a cidade recém-cadastrada só aparecia depois de reiniciar o processo. Isso resolve só o processo que gravou (sempre a API) — os outros dois containers precisam perceber a mudança de outro jeito, e é por isso que `executar_agendamento()` chama `recarregar_cidades_se_mudou()` antes de revalidar (v1.41.2): compara o `mtime` do arquivo com o que este processo leu por último e, se mudou, relê. Até essa versão o aviso "vale só para o processo que gravou" ficava sem correção nenhuma — foi um bug real em produção: cidade cadastrada pela aba, chamado continuava recusado, e a única saída era reiniciar o `otrs_executor` manualmente.
- `logs/historico.db` — SQLite com os chamados abertos (data, assunto, chamado pai/filho e o status de cada um). Fica em `logs/` de propósito, pois essa pasta é volume persistente no Docker. O schema evolui por `ALTER TABLE` condicional em `_conexao_historico()` — para acrescentar coluna, basta declará-la em `_COLUNAS_STATUS`; nunca recrie a tabela, há dados de produção nela.
- `logs/historico.db` guarda **também** a tabela `agendamentos` (chamados marcados para criar depois), aberta por `_conexao_agendamentos()`. São helpers separados de propósito: as tabelas são independentes e não vale mexer numa função que já roda com dados reais.
- **Por que SQLite, e quando revisar**: ~50 KB, ~73 registros, três processos (front, executor, API) escrevendo no mesmo arquivo e **zero** `database is locked` até hoje — as conexões são curtas e o robô só toca o banco depois do Selenium, não durante. Postgres passaria a valer com múltiplas instâncias da aplicação, muitos usuários simultâneos, ou se o banco ficar em máquina diferente da aplicação (SQLite sobre filesystem de rede é ruim de verdade).
- **A versão mora no arquivo `VERSION`, na raiz, e todo mundo lê de lá**: a API e o `web_server.py` (via `core.VERSAO`) e o `vite.config.js`, que a carimba dentro do bundle. É o que permite a tela comparar a versão do BUNDLE com a da API e denunciar o deploy que esqueceu o `npm run build` — antes disso o cabeçalho mostrava a versão da API e parecia certo com o front velho na tela. Bumpar versão é editar **um** arquivo.
- **O backup do banco é automático desde a v1.36.0**: o container `otrs_backup` roda `scripts/backup_historico.py --laco`, que copia por `sqlite3.Connection.backup()` (não `cp`), **confere a cópia** (`integrity_check` + contagem) e só então rotaciona, guardando 14 dias em `/media/HDD-Storage/backups/otrs-bot` — **outro disco físico**, porque backup no mesmo NVMe não cobre o disco morrer. Se a verificação falhar, a rotação **não** roda: apagar backup bom para dar lugar a arquivo ruim é o pior desfecho possível. Nada de cron no host: a raiz do ZimaOS é imutável e uma entrada em `/etc/cron.d` some numa atualização.
- **Falha de execução e backup atrasado são problemas de SAÚDE desde a v1.39.0.** Eram os dois pontos cegos que sobravam: um agendamento que falha significa **chamado não aberto**, e o erro ficava só no banco esperando alguém abrir a tela; e o backup era fé, porque nada apontava se o container morresse. Agora os dois entram em `problemas` (503 → Kuma → Telegram) e a falha de execução manda **WhatsApp** também — o Telegram chega em quem monitora o servidor, o WhatsApp em quem precisa abrir o chamado à mão antes da obra. O erro pesa por `OTRS_AG_ERRO_JANELA_H` (24h) e depois o alarme se apaga sozinho: um 503 preso por causa de um chamado do mês passado é como um monitor deixa de ser lido. O cooldown de alerta é **por motivo** — disco cheio não pode calar o aviso de chamado não aberto.
- **A retenção do histórico roda DEPOIS do backup verificado, e arquiva antes de apagar** (`podar_historico`): solicitações com mais de `OTRS_HISTORICO_MESES` (padrão 36) vão para `historico-arquivado.jsonl` no disco dos backups e só então saem do banco. Duas regras que não podem cair: **nunca poda solicitação com chamado ainda `Aberto`** (o executor deixaria de consultá-la no OTRS, calado) e **carimbo de data ilegível fica no banco** — na dúvida, não apaga. O motivo da poda não é disco (5.000 registros dão 3,4 MB): é a tela, que carrega o histórico inteiro para os contadores valerem sobre tudo. Medido em agosto/2026: ~60 solicitações por mês.
- **Não ligue `journal_mode=WAL` sem trocar o backup junto.** WAL faz leitor não travar com escritor, o que é tentador com três processos — mas aí `cp historico.db` **deixa de ser backup completo**, porque dados confirmados podem estar no arquivo `-wal` ainda não integrado. E é exatamente assim que o procedimento de deploy faz backup. Se um dia o WAL for necessário, troque o backup para `sqlite3 .backup` ou `VACUUM INTO` na mesma mudança.
- **Migração de schema**: para acrescentar coluna, declare em `_COLUNAS_STATUS` (chamados) ou `_COLUNAS_AGENDAMENTOS` (agendamentos) — `_garantir_colunas()` faz o `ALTER TABLE ADD COLUMN` condicional a cada conexão. Nada de Alembic: ele traz o SQLAlchemy junto e, no SQLite, contorna os limites do `ALTER` **recriando a tabela**, que é justamente o proibido aqui. O mecanismo só sabe ACRESCENTAR — renomear/remover/mudar tipo é operação manual, com backup do `.db` antes.
- `agendamentos_anexos/` — anexos dos agendamentos. Fica **fora** de `temp_uploads/` porque aquele é varrido a cada 24h.

## Como rodar / testar

```bash
pip install -r requirements-dev.txt   # cadeia dos três serviços + pytest/pyflakes
uvicorn api:app --port 4600           # a API, com o .env local
npm run dev --prefix web              # o front em :5173, com proxy de /api para a 4600
python -m pytest                      # suíte do núcleo e dos pontos de entrada
npm test --prefix web                 # suíte do front (vitest)
```

**A lógica testável do front mora fora dos componentes.** `web/src/historico-dados.js` tem a camada de dados da aba Histórico (carga em lotes, filtro, contagem, fatiamento de página, planilha) e é o que `historico-dados.test.js` cobre, em Node puro, sem navegador. Lógica nova que valha um teste entra num módulo assim — dentro do `.jsx` ela só se prova clicando.

O front em produção é o **bundle**: `npm run build` em `web/` gera `web/dist`, que sobe junto com o código. Não há build no servidor.

Antes de mexer na estrutura, rode `python -m pyflakes api.py executor_main.py web_server.py core/*.py tests/*.py`: ele acha nome indefinido em **qualquer** caminho do arquivo, inclusive nos que nenhum teste exercita. Os mesmos dois comandos rodam no GitHub Actions a cada push (`.github/workflows/testes.yml`).

O CI **avisa, não impede**: o deploy é manual (cópia de arquivo + restart), então um resultado vermelho não bloqueia a subida. Serve como seguro contra esquecimento.

**Todo estado em disco que o núcleo escreve precisa estar em `_CAMINHOS` (`tests/conftest.py`)** — banco, anexos, `.env`, `cidades.json`, `notificacoes.json`, travas. A fixture `core` redireciona a lista inteira para um diretório temporário e falha se algum caminho escapar. Módulo novo que grave arquivo entra ali **na mesma mudança**, senão a suíte passa a reescrever os arquivos reais do projeto — foi o que quase aconteceu com o `.env`, que tem as credenciais do OTRS.

**Teste de segurança que passa não prova nada até você quebrar o código de propósito.** Ao acrescentar proteção, mute a linha que protege e confirme que algum teste falha. Foi assim que se descobriu que dois testes das rotas de configuração passavam por acidente: um checava só o conteúdo do `.env`, sem o status, e o arquivo ficava igual tanto no caminho certo quanto no 422.

O `pyflakes` sai com código 1 em **qualquer** aviso e **não interpreta `# noqa`** — por isso o `core/__init__.py` declara `__all__` em vez de marcar as reexportações com noqa.

## Convenções importantes (aprendidas na prática)

1. **Fuso horário**: sempre use o helper `agora_br()` (UTC-3 fixo) para qualquer hora exibida ao usuário ou gravada. `datetime.now()` puro devolve UTC no container e mostra 3h a mais.
2. **Logging**: o **logger raiz deve ficar em `INFO`**, mesmo com `MODO_DEBUG=True` — só o logger da aplicação sobe para DEBUG. Colocar o root em DEBUG liga o log HTTP verboso do Selenium/urllib3 e **já lotou o disco do servidor** (ver `discovery-notes.md`). O handler é `RotatingFileHandler` (teto 20MB) — não troque por `FileHandler` simples.
3. **Imagem × PDF**: o formulário aceita os dois. No corpo do chamado só imagem é embutida (`eh_imagem()`) — PDF viraria figura quebrada e por isso é só citado pelo nome. No WhatsApp vai **um** anexo, com a imagem tendo preferência; `enviar_midia()` escolhe `type` "image" ou "document" pela extensão (ambos confirmados por envio real).
4. **Divisão sai do artigo ORIGINAL**: `escolher_artigo_para_dividir()` acha o e-mail com anexo (nas filas da Sempre o pai nasce com 3 artigos e o OTRS deixa aberta uma notificação automática sem anexo). A divisão troca o `ArticleID` na URL do link — clicar na linha da tabela **não** troca o artigo aberto. Nunca volte a escolher artigo por posição.
5. **Compatibilidade com Znuny**: não alterar a lógica de estados/transições/permissões sem testar de ponta a ponta criando um chamado real. Desde a v1.7.0 o robô **não depende mais da ordem dos itens**: seleciona pelo nome, via `selecionar_item(campo, "#Select", "Nome do item")`, que acha a `<option>` e dispara o `change` do jQuery (é o que mantém a cascata Fila → Serviço → SLA). Para mudar destino de fila/serviço, edite os mapas no topo de `core/robo.py` (`FILA_POR_EMPRESA`, `FILA_ROT_POR_REGIONAL`, `SERVICO_PAI`, `SERVICO_FILHO`) — **nunca** volte a contar setas.
6. **Segredos**: `.env` e `.painel_lockout.json` estão no `.gitignore`. Nunca versione credenciais. A senha do painel deve ficar em `SENHA_PAINEL_ADMIN_HASH` (PBKDF2); o `SENHA_PAINEL_ADMIN` em texto puro só existe como legado e o próprio painel oferece a conversão. Valide sempre por `senha_painel_confere()`, que usa `compare_digest`.
7. **O link do chamado prefere o `TicketID`, não o número** (v1.43.0). O OTRS abre o `AgentTicketZoom` por `TicketNumber`, mas **não** deriva o `TicketID` a partir dele nem o põe na URL — e os módulos que dependem desse parâmetro (o assistente de IA, por onde a equipe fecha chamado) abrem em modo genérico e ficam inúteis. Por isso o ID é colhido em dois pontos e guardado em `ticket_id_pai`/`ticket_id_filho`: na varredura de status (espinha dorsal — é a única que alcança chamado que já existia, e falhar ali é inofensivo) e na criação (otimização, fecha a janela de 6h). **Não remova a coleta da varredura depois que a da criação estiver funcionando**: é ela que permite a segunda ser best-effort sem risco para o caminho crítico. Nunca leia o ID por regex no HTML — uma mesma tela cita o ID de chamados **vinculados** (medido: 2 IDs distintos numa página real), então use `input[name="TicketID"]`, que é único. Grava só quando está vazio: o ID é imutável no OTRS.
8. **Consulta de status é somente leitura**: `consultar_status_chamados()` só abre o `AgentTicketZoom` e lê o selo `span.Value.pill[class*="StateID-"]`. Não alterar isso para escrever nada no chamado. A classificação Aberto/Fechado usa o **texto** do estado, não o `StateID` — os estados do Znuny são configuráveis por instalação. Quem dispara é o executor (`_ciclo_status`), nunca a tela.
9. **Não existe API REST disponível no OTRS**: o GenericInterface do Znuny não tem web service configurado, e a doc `znuny-dev-api` é da API Perl interna (só roda dentro do servidor). Ver `discovery-notes.md` §6 antes de propor "usar a API".
10. **Regional nova exige mapear a fila**: se `cidades.json` ganhar uma cidade cuja regional não esteja em `FILA_ROT_POR_REGIONAL`, o robô **para de propósito** depois de criar o chamado pai. É melhor falhar do que mandar o chamado filho para a equipe errada (era o que acontecia antes com "São Paulo", que ia calado para NOROESTE DE MINAS).
11. **Destinatários do WhatsApp** ficam em `notificacoes.json` (gitignored, tem telefone de gente): supervisor por regional, exceção por cidade (tem prioridade) e cópia fixa opcional. Sem o arquivo, cai no padrão que reproduz o comportamento antigo (`WHATSAPP_DESTINO`). Um JSON inválido aqui **não** pode derrubar o app — diferente do `cidades.json`.
12. **WhatsApp é sempre best-effort**: `notificar_supervisor_whatsapp()` precisa continuar com `try/except Exception` amplo e nunca pode propagar erro para quem chama — o chamado já foi criado com sucesso antes dela ser chamada, e uma falha de rede/API não pode reverter esse resultado. O campo `url` de `/send/media` na Evolution GO é **base64 puro**, sem prefixo `data:<mime>;base64,` (com prefixo ela responde 400). **Antes de investigar o robô quando o WhatsApp falha, olhe o Postgres da Evolution**: ela vaza pool de conexão a cada reconexão (bug upstream sem correção mergeada) e entope o `max_connections` em ~9 dias, derrubando todo envio com `ReadTimeout`. Mitigado por `idle_session_timeout` no banco dela — que vive no volume, **não** neste repositório, e some numa migração. Ver `discovery-notes.md` §10.

13. **Sempre encerrar a sessão do OTRS**: `_fazer_logout()` roda no `finally` de toda execução. Fechar o navegador não derruba a sessão, e o Znuny limita sessões simultâneas por usuário — sem logout, os logins passam a ser recusados. O logout precisa CLICAR no link da página (ele carrega um `ChallengeToken`); montar `?Action=Logout` na mão não funciona.
14. **Uma automação por vez**: `adquirir_lock_automacao()` / `liberar_lock_automacao()` protegem o clique de "Iniciar". Liberar sempre em `finally`.
15. **Verificar deploy é abrir a página, não só `curl`.** Um 200 na porta prova que o `web_server.py` subiu; não prova que a API respondeu, que a migração do banco rodou nem que o executor está vivo. Abra a interface e olhe `/api/saude` — ele responde **503** quando o executor não dá sinal, quando o disco passa de 90% ou quando a fila trava.
16. **Janela sem executor não perde chamado.** Se o container ficar fora do ar, nada dispara até ele voltar — quem cobre isso é a recuperação de vencidos, que roda no primeiro ciclo e executa o que passou, desde que a obra ainda não tenha ocorrido.
17. **Agendamentos**: os anexos vão para `agendamentos_anexos/`, **nunca** para `temp_uploads/` — este é varrido a cada 24h e um agendamento para daqui a 10 dias perderia a foto. Antes de executar qualquer agendamento é obrigatório passar por `reivindicar_agendamento()` — é o `UPDATE` condicional que impede chamado duplicado quando o executor e o botão "criar agora" pegam o mesmo registro. Se a trava de automação estiver ocupada, **adie** (volte para `pendente`); marcar erro perderia o chamado. `executar_em` é ISO-8601 com offset porque precisa ordenar/comparar — não use o formato de exibição do histórico.
18. **Driver e navegador**: `obter_caminho_chromedriver()` prefere um `chromedriver` do sistema (versões batem com o navegador por construção) e só cai no `webdriver_manager` se não houver. O `binary_location` **só** é definido quando o navegador do sistema é Chromium — onde existe `google-chrome` (produção x86 e Windows local), deixe o Selenium resolver sozinho, senão ele procura por "google-chrome" e falha. Manter `google-chrome` antes de `chromium` em `NAVEGADORES_DO_SISTEMA`. O ARM64 depende disso: o Google não publica Chrome para ARM64 Linux (ver `discovery-notes.md` §9).
19. **`TIMEOUT_PAGE_LOAD`/`TIMEOUT_SCRIPT`** (desde a v1.40.0) são tetos do PROTOCOLO do Selenium, aplicados uma vez em `_criar_driver()` — diferente dos `WebDriverWait` espalhados pelo robô, que esperam um ELEMENTO aparecer. `driver.get()` não passa por `WebDriverWait` nenhum: sem esses tetos, rede que oscila prende a chamada por tempo indefinido, sem levantar exceção. Foi cogitado resolver isso com `HEALTHCHECK` no `docker-compose.yml` reiniciando o `otrs_executor` — descartado porque (a) `HEALTHCHECK` sozinho não reinicia nada no Docker Compose puro, só marca `unhealthy`, e (b) matar o container pula o `finally` de `OTRSRobot.executar()`, onde mora o logout — uma sessão pendurada no OTRS trava o **próximo** login. O timeout do Selenium levanta `TimeoutException` a tempo do `finally` rodar, e cai no fluxo de erro que já existe (`AG_ERRO` → alerta por WhatsApp desde a v1.39.0), sem infraestrutura nova.
20. **O primeiro admin nasce pelo CLI, nunca pela web.** `python scripts/usuarios.py criar <nome> --admin`, com a senha lida por `getpass` (senha como argumento aparece no histórico do shell e no `ps`). Uma tela que se ofereça a criar admin "quando não há usuários" é uma janela de takeover aberta para a internet enquanto ninguém cadastrou o primeiro — e é justamente o estado de um deploy novo. **No deploy, criar o admin ANTES do restart**, senão ninguém entra. O CLI segue disponível dentro do container e é o caminho de volta se alguém se trancar para fora.
21. **Sessão é token opaco com revogação, não JWT.** O cookie carrega `secrets.token_urlsafe(32)`; o banco guarda só o **sha256** dele. Isso dá o que um JWT autocontido não dá: logout, exclusão de usuário e troca de senha derrubam a sessão **na hora**. Não troque por JWT "para não consultar o banco" — a consulta é um SELECT por chave primária, e o que se perderia é a revogação. O cookie é `HttpOnly` (JS não lê → XSS não rouba), `SameSite=Lax` e `Secure`, este último desligável por `OTRS_COOKIE_SECURE` **só** para desenvolver em `http://localhost`.
22. **Bloqueio por tentativas de login é por USUÁRIO, não global.** Cinco erros trancam aquela conta por 15 minutos. Um contador global deixaria qualquer pessoa trancar a equipe inteira de fora errando a senha de propósito — o lockout global de `core/seguranca.py` protege outra coisa (a senha única do painel) e continua como está. Senha errada e usuário inexistente devolvem **a mesma resposta e o mesmo código**: a diferença revelaria quem existe.
23. **`core/usuarios.py` referencia `_banco.HISTORICO_DB_PATH`, não o valor importado.** `from core.banco import HISTORICO_DB_PATH` congela o caminho no import e a fixture `core` deixa de alcançar o módulo — os testes passam a escrever no banco **real**. Foi bug de verdade na v1.42.0, pego pela suíte. Vale para qualquer módulo novo que abra o banco.

## Deploy (produção)

Servidor **ZimaOS** (CasaOS) em `10.10.10.10`, pasta `/DATA/AppData/otrs-bot/`. Desde a v1.20.0 são **três containers**, todos da imagem `cimg/python:3.11-browsers` e compartilhando o mesmo bind mount:

| Container | O que roda | Porta |
|---|---|---|
| `otrs_web` | **a interface** — React + proxy (`web_server.py`) | **4500** (publicada) |
| `otrs_executor` | `executor_main.py` — dispara os agendamentos | — |
| `otrs_api` | `uvicorn api:app` | **4600**, só em `127.0.0.1` |

Os três leem o mesmo `logs/historico.db` e só um deles executa. Mesmo assim, toda execução passa por `reivindicar_agendamento()`: é o `UPDATE` condicional que impede chamado duplicado se algum dia houver um segundo executor no ar.

**Não existe build.** O `Dockerfile` foi removido na v1.26.0: descrevia uma imagem (`python:3.11-slim`, porta 4000) que ninguém usava, e o compose nem tem `build:` — usa `image:` com `pull_policy: never`. O código vem do bind mount, e é por isso que deploy é cópia de arquivo + restart.

O diretório `/DATA/AppData/otrs-bot` é **bind mount** de `/app` no container (confirmado nos dois sentidos): copiar para o host já basta, o `docker cp` é redundante.

**O deploy é um script versionado: `scripts/deploy.sh`.** Roda na máquina de desenvolvimento, não no servidor:

```bash
scripts/deploy.sh --dry-run   # mostra o plano inteiro sem mudar nada
scripts/deploy.sh             # sobe
```

Ele aborta se houver mudança não commitada, se o `web/dist` não carregar a versão do `VERSION`, se o md5 do que chegou diferir do que saiu, se a API não subir na versão esperada ou **se a contagem do histórico mudar** — nesse último caso a mensagem manda restaurar o backup, que ele fez no passo 3. A senha do `sudo` vem de `ZIMAOS_SUDO` ou é perguntada; nunca fica no arquivo. Ao instalar, grava o commit em `.commit-instalado`.

O que o script faz, e é o mesmo runbook que era remontado à mão:
1. `df -h /DATA` — o disco já encheu por causa de log verboso.
2. **Registrar o estado ANTES**: contagem do histórico, agendamentos abertos, versão. É o que transforma "parece que subiu" em verificação.
3. Backup do banco **e** dos arquivos que serão trocados (`.bak-<motivo>-<carimbo>`), conferindo o md5 da cópia do `.db`.
4. Comparar o md5 dos arquivos remotos com o commit anterior — se diferir, alguém editou direto no servidor e sobrescrever apagaria isso.
5. Enviar por SFTP para `/tmp/<staging>` (como usuário comum) e instalar com **um** `sudo sh <script>`. O `web/dist` inteiro vai junto quando o front mudar; o `CHANGELOG.md` também, que é o que a aba Changelog lê.
6. `docker restart otrs_web otrs_api` — e `otrs_executor` só com a fila vazia (`GET /api/execucoes`), senão o restart mata um Selenium em voo.
7. **Abrir a página** (não só `curl`) — ver convenção 15: o 200 sozinho não prova que a API respondeu nem que o executor subiu.
8. Verificar: **contagem do histórico igual à do passo 2**, as 5 abas sem exceção, versão em `/api/openapi.json`, logs sem `traceback`/`ModuleNotFound`/`no space`.

O passo 7 é o único que o script **não** faz por você — ele imprime o lembrete com a URL. Abrir a página continua sendo obrigatório: o 200 não prova que a tela renderiza.

### Armadilhas de shell no deploy (custaram uma queda)

- **`sudo cmd1 && cmd2` roda só o `cmd1` como root.** O `cmd2` executa como o usuário comum e falha calado em pasta de root. Foi assim que o `mkdir` de `core/` não aconteceu e a produção ficou com código novo sem o núcleo. Use sempre `sudo sh -c 'cmd1 && cmd2'`.
- **SFTP entra como o usuário comum.** Uma pasta de staging criada com `sudo` fica de root e o upload falha com *Permission denied*. Crie o staging sem `sudo` (o `/tmp` é world-writable; `$HOME` neste servidor é `/DATA`, que **não** é gravável).
- **`docker exec ... ls /app/core/*.py` não expande o glob** — não há shell dentro do `exec`. Use `docker exec ... sh -c "..."`.
- **Script Python solto no container precisa de `-w /app`**, senão `import core` falha por não estar no `sys.path`.

Antes de dar como certo qualquer passo, confira o resultado: `cp` silencioso e `mkdir` que não aconteceu foram exatamente o que quebrou.
