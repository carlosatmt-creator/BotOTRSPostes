# TASKS — BotOTRSPostes


## ⏳ Pendente — precisa de senha que o agente não deve manusear (15/10/2026)

As duas são o **mesmo** trabalho pela metade: o alerta da cópia de backup fora
do site está no repositório (v1.54.0+, commit `f83ac4b`) e **não está em
operação**. Enquanto isso, o único ponto de perda silenciosa do sistema segue
aberto: se o ZimaOS cair ou o `rsync` quebrar, a cópia fora do site para e
nada avisa — o `/api/saude` mede a idade do backup **local** da VPS, não o
dela.

- [ ] **Instalar o `pull_backup_vps.sh` no ZimaOS.** O `deploy.sh` aponta para
  a VPS e **não alcança mais** esse arquivo — ele vive em
  `/DATA/AppData/otrs-bot/scripts/` e o diretório é de root. Mesma situação do
  `otrs-watchdog.sh`. Em 15/10 o instalado ainda era o md5 `541b6056` contra
  `a5308ce2` do repositório. **Desde a v1.60.0 o arquivo ganhou o guarda do
  `--delete`** (só espelha com ao menos 7 `.db` na origem), que só vale depois
  de instalado; e o `pull` passa a trazer também o `arquivos-<carimbo>.tar.gz`
  do complemento (v1.61.0), sem mudança.

  ```bash
  scp -i ~/.ssh/zimaos_actual scripts/pull_backup_vps.sh carlos@10.10.10.10:/tmp/pull.sh
  ssh -i ~/.ssh/zimaos_actual -t carlos@10.10.10.10 \
    "sudo cp /tmp/pull.sh /DATA/AppData/otrs-bot/scripts/pull_backup_vps.sh \
     && rm -f /tmp/pull.sh && sudo docker restart otrs_backup_vps"
  ```

- [ ] **Criar o monitor push no Kuma do ZimaOS** e instalar a URL. Ele pergunta
  usuário e senha (`getpass`), e grava a URL em arquivo porque ela carrega o
  token — o script se recusa a criar o monitor sem destino declarado, para não
  deixar um monitor que nunca recebe ping e alarma para sempre.

  ```bash
  .venv/Scripts/python.exe scripts/kuma_monitores.py --aplicar \
    --push-url-para <arquivo-fora-do-repositorio>
  ```

  Depois copiar o conteúdo para
  `/media/HDD-Storage/backups/otrs-bot-vps/.kuma-push-url` com `chmod 600`.
  **Monitor push nasce VERMELHO** e só fica verde no pull seguinte (~13:57) —
  isso é normal, não é falha.

- [ ] **Template do Telegram no Kuma da VPS** (`scripts/kuma_template.py`),
  parado desde 11/10 por falta da senha daquele Kuma. Sem ele, um 503 chega
  como *"Request failed with status code 503"* e as **sete** causas (a sétima,
  login recusado na consulta de status, entrou na v1.59.0; o template do
  repositório já as lista, o do Kuma da VPS ainda diz seis) ficam no corpo da
  resposta, que o Kuma não repassa. A senha do Kuma da VPS não é a do
  ZimaOS, e os dois têm o mesmo usuário (`carlos`) — foi o que confundiu na
  primeira tentativa. O reset nativo existe:
  `docker exec -it uptime-kuma npm run reset-password`.

## ⏳ Pendente — sem bloqueio, só não é urgente

- [ ] **Vigia externo e aviso de vencimento do certificado do OTRS** (item 2 da
  auditoria de 05/11/2026, adiado em 05/11 a pedido: o certificado foi
  renovado até abril/2027, então sem urgência).
  Duas coisas em um só lugar, porque as duas pedem um observador FORA da VPS:
  1. **Observador externo.** Quem vigia a VPS roda NA VPS: se a máquina
     morrer, o vigia morre junto e ninguém avisa. O mais barato não é remontar
     monitor no ZimaOS, é um check de terceiro (UptimeRobot, Healthchecks.io)
     batendo em `https://bototrs.mapfiber.com.br/api/saude` — fica fora dos dois
     servidores e não depende de nenhum.
  2. **Aviso de vencimento do certificado de `atende.sempre.net.br`.** Em
     04/11/2026 ele venceu às 09:20 e o #208 falhou; nada avisou ANTES, e nenhuma
     checagem de `notAfter` existe em `core/` nem em `scripts/`. Desenho
     proposto: um workflow agendado do GitHub (`.github/workflows/vigia.yml`,
     cron a cada 30 min em horário comercial) que faz `curl -fsS` no
     `/api/saude` e `openssl x509 -checkend` de 14 dias contra o certificado do
     OTRS; o aviso sai pelo e-mail de falha do GitHub, sem depender de nenhuma
     senha pendente. Ressalva: o GitHub desliga workflow agendado após 60 dias
     sem atividade no repositório. Depois, se valer a pena, uma oitava causa no
     `/api/saude` lendo um arquivo diário com a validade — e aí o template do
     Kuma muda de novo (ver o item do template, abaixo).
  A v1.61.0 já cobre o que acontece DEPOIS do vencimento (o robô diz que é o
  certificado e retenta por ~70 min); falta o aviso ANTES.
- [ ] **Monitor próprio para a Evolution na VPS.** Hoje quem detecta falha de
  aviso é o `/api/saude` ("chamado criado sem avisar ninguém"), que mede se o
  aviso SAIU — melhor que um check de porta, mas um complemento não faria mal.
- [ ] **`/DATA` do ZimaOS em 85%** (72 GB livres, estável em três dias). O
  alarme de saúde dispara em 90%, e é onde os backups caem. Número para
  reconferir no mês que vem, não ação de hoje.
- [ ] **Itens 16 a 20 da auditoria de 05/11/2026** (nenhum é urgente; ficaram de
  fora da v1.61.0 por dependerem de acesso que o agente não tem ou por valerem
  pouco agora):
  - **16. Conferir o script instalado no ZimaOS.** O `producao.sh` deveria
    comparar o md5 do `pull_backup_vps.sh` instalado com o do repositório: em
    15/10 estava desatualizado e ninguém percebeu. Precisa da chave SSH do
    operador para o ZimaOS.
  - **17. Conta de serviço no OTRS.** O robô usa a credencial PESSOAL de um
    usuário; quando a senha dele mudou (27/10/2026) os chamados pararam. Uma
    conta própria do robô, que ninguém troque por engano, precisa de um admin
    do OTRS para ser criada.
  - **18. Preservar o formulário ao trocar de aba.** Quem preenche uma troca de
    postes, vai olhar o Histórico e volta, perde o que digitou.
  - **19. Sonda de status da Evolution.** Hoje só se sabe que o WhatsApp caiu
    quando um aviso deixa de sair (ver o item da Evolution, acima); uma sonda
    do estado da instância avisaria antes. Pode se fundir com aquele item.
  - **20. Fixar dependências transitivas e ferramentas de dev.** Os
    `requirements` fixam o que usamos direto, mas não a cadeia inteira nem as
    versões do eslint/vitest/pyflakes; um build novo pode trazer versão
    diferente da que foi testada.

## ✅ Concluídas

### Segurança e estabilidade (v1.1.0)
- [x] Externalizar dicionários de cidades para `cidades.json`
- [x] Bloqueio do painel admin persistente em arquivo (resiste a F5/restart)
- [x] Cachear ChromeDriver com `st.cache_resource`
- [x] Corrigir vazamento de handler de logging (1 arquivo por rerun do Streamlit)
- [x] Data no formato brasileiro DD/MM/YYYY
- [x] Quantidade de postes como input numérico
- [x] Travar versões no `requirements.txt`
- [x] Adicionar `.gitignore` protegendo `.env` e artefatos de runtime

### Correção do Horário (v1.2.0)
- [x] `key` versionada no campo Horário para não reverter à hora do rerun

### Histórico e produtividade (v1.2.0)
- [x] Persistência de chamados em SQLite (`logs/historico.db`)
- [x] Aba **Histórico** (Data, Assunto, Chamado Pai, Chamado Filho)
- [x] Capturar o número do chamado filho após o split
- [x] Reset automático do formulário após sucesso (keys versionadas)
- [x] Painel de configuração `.env` completo na aba admin

### Incidente de disco / logging (v1.3.0)
- [x] Root logger em INFO mesmo com `MODO_DEBUG=True`
- [x] Silenciar libs ruidosas (selenium/urllib3/webdriver_manager/watchdog → WARNING)
- [x] `RotatingFileHandler` (20MB, 3 backups)
- [x] Limpar logs gigantes que encheram o disco do servidor

### Fuso horário (v1.4.0)
- [x] Helper `agora_br()` (UTC-3) no formulário, histórico e bloqueio do painel

### Status dos chamados no histórico (v1.5.0)
- [x] Investigar viabilidade da API do Znuny (concluído: GenericInterface sem web service configurado)
- [x] Migração automática do banco (novas colunas de status, preservando registros)
- [x] `OTRSRobot.consultar_status_chamados()` — leitura do estado via `AgentTicketZoom` (somente leitura)
- [x] Classificação Aberto/Fechado pelo texto do estado (resiliente a estados customizados)
- [x] Colunas de status (pai e filho) + estado original do OTRS na aba Histórico
- [x] Botão "Atualizar status no OTRS" com contadores e opção de reverificar fechados
- [x] Otimização: pular chamados já fechados na atualização

### Versionamento
- [x] Inicializar git com histórico fiel dos estados reais
- [x] Publicar no GitHub como `BotOTRSPostes`
- [x] Documentação: PRD, spec, plano, tarefas, changelog, notas de descoberta, CLAUDE.md

### Notificação via WhatsApp (v1.6.0)
- [x] Descobrir rotas reais da Evolution GO via Swagger (`/send/text`, `/send/media` — não é o padrão Evolution Node)
- [x] Descobrir autenticação (`apikey` = token da instância, não a `GLOBAL_API_KEY`)
- [x] Checkbox "Enviar chamado via Whatsapp" (experimental) após o upload de imagens
- [x] Mensagem de texto com saudação por horário + dados do chamado + link do OTRS
- [x] Envio de 1 imagem anexada com legenda "Anexo {chamado filho}"
- [x] Descobrir formato do campo `url` em `/send/media` (base64 puro, sem prefixo `data:`)
- [x] Best-effort: falha no WhatsApp nunca afeta o resultado da criação do chamado
- [x] Testes de resiliência (endpoint morto, chave inválida, timeout, destino vazio)
- [x] Teste real de envio (texto + imagem) confirmado com o destinatário

### Melhorias na aba Histórico (v1.6.2)
- [x] Filtro por status (todos / com chamado aberto / totalmente fechados / não verificados)
- [x] Busca por assunto ou número de chamado
- [x] Números de chamado como link direto para o OTRS
- [x] Remover a coluna "Estado no OTRS" (redundante), com toggle opcional para reexibi-la
- [x] Corrigir "última verificação" para mostrar o carimbo mais recente

### Robustez do robô: seleção por nome (v1.7.0)
- [x] Descobrir que os campos "Modernize" do OTRS escondem um `<select>` real
- [x] Mapear as 14 filas ROT e conferir 1:1 contra o antigo `mapa_setas_regionais`
- [x] Trocar `num_setas` por seleção pelo nome da `<option>` (fila, serviço, tipo, SLA, contrato)
- [x] Trocar as 6 setas do autocomplete de cliente por clique no item correspondente
- [x] Falhar com erro claro (listando as opções) quando o item não existir
- [x] Bloquear regional sem fila ROT mapeada, em vez de mandar para NOROESTE DE MINAS calado
- [x] Resolver o `confirm()` do serviço do filho sem corrida com o alerta
- [x] Teste real: criar chamado e comparar campo a campo com um gerado pelo código antigo

### Robustez: órfãos, idioma e disco (v1.8.0)
- [x] Registrar o chamado pai no histórico quando a automação falha depois de criá-lo
- [x] Localizar o link "Dividir" pela estrutura do href, não pelo texto (independe do idioma do OTRS)
- [x] Limpeza automática de `temp_uploads/` (anexos órfãos com mais de 24h)

### Robustez: sessões, concorrência e esperas (v1.9.0)
- [x] Logout explícito no OTRS ao fim de cada execução (evita "limite de sessão por usuário")
- [x] `ItemNaoEncontrado` fora do `retry` (não repete o que não vai mudar)
- [x] Clique nativo no modal de divisão, sem depender do jQuery global
- [x] Esperas fixas trocadas por condições reais (execução ~20s mais rápida)
- [x] Trava de execução única, com expiração automática em 15 min

### Segurança e higiene (v1.10.0)
- [x] Senha do painel com hash PBKDF2 + `compare_digest`, com migração assistida pelo próprio painel
- [x] Podar backups `.bak` antigos no servidor (mantendo 5 recentes + todos os de banco)

### Gerenciamento de cidades pela UI (v1.12.0)
- [x] Sub-aba Cidades para editar/adicionar/remover cidades por empresa
- [x] Regional como lista fechada (só as que têm fila ROT mapeada)
- [x] Aviso de regional sem fila ROT em uso
- [x] Gravação atômica com backup, validando vazios e duplicatas
- [x] Regional "São Paulo" resolvida: as 4 cidades (Barueri, Cotia, Maravilhas, São Paulo) foram removidas pela própria UI — todas as regionais em uso agora têm fila ROT mapeada

### Notificações por supervisor (v1.13.0)
- [x] Sub-aba de gerenciamento de notificações WhatsApp
- [x] Cadastro de supervisores (nome, número, ativo)
- [x] Supervisor por regional + exceções por cidade (prioridade da cidade)
- [x] Cópia fixa opcional (comportamento antigo preservado por padrão)
- [x] Envio a múltiplos destinatários, independentes entre si
- [x] Simulador "quem receberia?" e aviso de cobertura

### Imagem no chamado filho (v1.14.0)
- [x] Escolher o artigo de origem da divisão por conteúdo (anexo > assunto > antiguidade), não por posição
- [x] Dividir trocando o ArticleID na URL (clicar na linha não troca o artigo)
- [x] Log de auditoria do artigo escolhido
- [x] Não abortar chamado sem imagem; abortar só quando nenhum artigo é identificável
- [x] Validado com chamados reais na Sempre (3 artigos) e na OnNet (1 artigo)

### Anexos em PDF (v1.15.0)
- [x] Uploader aceita PDF, com rótulo "Adicione arquivos (Imagens ou PDFs)"
- [x] Só imagens embutidas no corpo; PDFs citados pelo nome e anexados
- [x] WhatsApp envia a primeira imagem (não o primeiro arquivo)
- [x] Validado com chamado real levando PDF + imagem

### PDF por WhatsApp (v1.16.0)
- [x] Confirmado por envio real que a Evolution aceita `type: "document"` (responde `DocumentMessage`)
- [x] `enviar_midia()` escolhe image/document pela extensão
- [x] Um anexo por notificação, imagem com preferência; vale para os supervisores

### Driver do sistema e compatibilidade ARM64 (v1.17.0)
- [x] `chromedriver` do sistema tem prioridade sobre o download do `webdriver_manager`
- [x] `binary_location` apontado para o Chromium quando não há Google Chrome
- [x] Verificado que produção (x86) e Windows local seguem pelo caminho antigo, sem mudança de comportamento
- [x] Viabilidade ARM validada em hardware real (Ampere N1): fluxo completo do robô passou
- [x] Descartado o falso-negativo da emulação QEMU (Chromium aborta sob `qemu-user`, não no ARM real)

### Agendamento de chamados (v1.18.0)
- [x] `extrair_primeiro_horario()` — lê o horário do texto livre da notificação, com fallback 07:00
- [x] Seletor "Criar agora / Agendar" com sugestão D-1 e campos editáveis
- [x] Validações: bloqueia passado, avisa (sem bloquear) agendamento após a obra, resumo com D-N real
- [x] Tabela `agendamentos` no mesmo banco, com migração idempotente
- [x] Anexos em `agendamentos_anexos/`, fora da varredura de 24h de `temp_uploads/`
- [x] Aba "Agendados": remarcar, cancelar e criar agora
- [x] Executor em thread daemon (60s), com recuperação de vencidos na subida
- [x] Reivindicação atômica contra chamado duplicado
- [x] Política de vencido: executa se a obra não passou; senão vai para revisão
- [x] Log de auditoria por execução (previsto, real, atraso, resultado, números)
- [x] Disparo automático provado com chamados reais no OTRS ao longo do uso em produção (v1.21.0 em diante), não só até o robô

### Higiene (v1.18.0)
- [x] `use_container_width` → `width="stretch"` (parâmetro depreciado com remoção já vencida)
- [x] Política de restart do container corrigida para `unless-stopped`

### Extração do núcleo (v1.19.0)
- [x] Lógica movida para `core/` (11 módulos), sem nenhuma dependência de Streamlit
- [x] `app.py` reduzido a interface (3.133 -> 1.133 linhas)
- [x] Importar `core` sem efeito colateral: logging virou `configurar_logging()` explícito
- [x] Núcleo levanta exceção em vez de decidir como mostrar erro (`CidadesIndisponiveis`)
- [x] `lru_cache` / checagem de thread no lugar de `st.cache_resource`
- [x] Testes importam `core` direto, sem passar pelo `app.py`
- [x] Verificado que `core` funciona com o Streamlit bloqueado no `sys.meta_path`
- [x] Subir o executor como processo próprio (`executor_main.py`) — fecha a lacuna de arranque
- [x] FastAPI sobre o `core/` (`api.py`), com token obrigatório na escrita
- [x] Front em React consumindo a API — construído v1.27.0→v1.30.0, é a interface de produção desde a v1.31.0 (ver seção própria abaixo)
- [ ] Criar agendamento a partir do e-mail da CEMIG via API, sem digitação

### Integração contínua (v1.20.2)
- [x] GitHub Actions rodando pytest + pyflakes a cada push
- [x] `__all__` no `core/__init__.py` (pyflakes não interpreta `# noqa`)
- [x] f-strings sem placeholder corrigidos no `app.py`
- [ ] Verificação pré-deploy: hoje o CI avisa, mas nada impede subir com teste vermelho

### Migração de schema (v1.20.3)
- [x] `_garantir_colunas()` unificado para as duas tabelas
- [x] `agendamentos` ganhou o mecanismo que só `chamados` tinha
- [x] Testes que falham se a migração for removida
- [x] Alembic avaliado e descartado (recria tabela no SQLite; traz SQLAlchemy junto)

### Decisões de arquitetura avaliadas e recusadas
- [x] **Alembic** — recria tabela no SQLite (proibido aqui) e traz SQLAlchemy junto
- [x] **PostgreSQL** — 32 KB de dados, 0 conflitos de lock; custo alto, ganho nenhum hoje
- [x] **`journal_mode=WAL`** — quebraria o backup por `cp`, para resolver problema que não ocorre
- [x] **React substituindo o Streamlit** — recusado nesta forma na v1.19.0 por faltar a execução assíncrona na API. **Revisitado e revertido**: a v1.21.0 construiu essa execução assíncrona por outro motivo (a fila de um robô por vez), o que removeu o pré-requisito que faltava. Com ele resolvido, o React foi construído (v1.27.0→v1.30.0) e é a interface de produção desde a v1.31.0. O gargalo de um Chrome por vez nunca foi o problema do React — sempre foi do executor, e continua sendo tratado lá.
- [x] **SSE/WebSockets para o progresso** — a fila já entrega o estado por polling barato; conexão persistente cobraria complexidade por latência que ninguém sente numa execução de 2-4 min
- [x] **Consulta de status como tipo de trabalho na fila** (v1.25.0) — `agendamentos_a_executar()` decide entre executar e revisar comparando a `data_obra`, que uma consulta não tem; dar um `tipo` ao registro obrigaria a blindar justamente o caminho que abre chamado, para ganhar uma leitura informativa. Resolvido com um ciclo periódico no executor.
- [x] **Rota de API para atualizar o status** (v1.25.0) — deixou de fazer sentido: com a atualização automática, `GET /historico` já devolve o status fresco e um front só precisa exibir
- [ ] Revisar as três primeiras (Alembic/PostgreSQL/WAL) se aparecer: múltiplas instâncias, banco remoto, ou `database is locked` nos logs
- [ ] Revisar o SSE se aparecer: front em campo com conexão ruim, ou execuções muito mais longas

### Fila de execução na API (v1.21.0)
- [x] `POST /execucoes` (202 + id), `GET /execucoes/{id}` (status/progresso), `GET /execucoes` (fila)
- [x] Progresso do robô gravado no banco durante a execução
- [x] Executor encadeia execuções quando há fila
- [x] CORS configurável, pré-requisito para um front em outra origem
- [x] Desempate por `id` na fila (pedidos no mesmo segundo empatavam)
- [x] Provado de ponta a ponta: 3 pedidos, zero sobreposição de janelas
- [ ] Autenticação de usuário para o front (o token atual é de máquina, não de pessoa). **Ficou mais relevante desde a v1.31.0**: o React não é mais experimental, é a interface de produção — hoje qualquer um com acesso à LAN e ao token de máquina grava configuração se souber a senha do painel, mas não há como saber QUEM fez o quê. Vale revisitar se aparecer mais de um operador usando o painel.

### Upload de anexos pela API (v1.22.0)
- [x] `POST /anexos` devolve um id; os modelos de criação ganharam o campo `anexos`
- [x] Nada que o cliente manda vira caminho: grava como `<uuid>.<ext>`, extensão de lista fechada
- [x] `caminho_de_upload()` resolve com `realpath` e confirma que está dentro de `temp_uploads/`
- [x] Teto de 15 MB por arquivo; anexo informado mas inexistente faz a criação falhar com 422

### A tela usa a fila (v1.23.0)
- [x] "Iniciar Automação" enfileira (`enfileirar_execucao`) em vez de rodar o robô na sessão
- [x] "Criar agora" da aba Agendados vira `antecipar_agendamento()`
- [x] Painel de acompanhamento com posição na fila, progresso do robô e os números no fim
- [x] Aviso de executor parado (90s na frente da fila sem começar)
- [x] `POST /agendamentos/{id}/executar` — o "criar agora" pela API
- [x] Validado em produção: clique às 09:02:41, executor pegou 9s depois, terminou em 70s

### Configurações pela API (v1.24.0)
- [x] 8 rotas espelhando a aba: acesso, `.env` (ler/gravar), hash da senha, cidades, notificações, simulador
- [x] Segundo nível de segredo (`X-Painel-Senha` além do `X-API-Key`), com o mesmo lockout da aba
- [x] Lista fechada de chaves graváveis + `extra="forbid"`; a senha do OTRS nunca sai na leitura
- [x] Validações movidas para o núcleo, valendo para os dois pontos de entrada
- [x] Corrigido: cidade cadastrada não aparecia até reiniciar o processo (mapa em memória)
- [x] A suíte passou a isolar `.env`, `cidades.json`, `notificacoes.json` e o lockout

### Status do OTRS se atualiza sozinho (v1.25.0 / v1.25.1)
- [x] Executor consulta o status a cada `OTRS_STATUS_INTERVALO_H` horas (padrão 6)
- [x] Cede lugar para a criação de chamado: só roda com a fila vazia e desiste se a trava estiver ocupada
- [x] Teto por rodada, falha só no log, pedido apagado antes de rodar
- [x] O `app.py` não instancia mais o `OTRSRobot` em lugar nenhum (teste garante)
- [x] v1.25.1: a tela mostra a hora real, o botão desabilita enquanto há pedido, e o pedido é idempotente
- [x] Validado em produção: 19/19 chamados em 81s, trava liberada, logout explícito

### O sistema avisa quando algo vai mal (v1.26.0)
- [x] `GET /saude` responde **503** quando há problema — antes só dizia que o processo da API estava de pé
- [x] Alerta de disco por WhatsApp (limiar 90%, cooldown 6h, reset ao normalizar)
- [x] Sinal de vida do executor: morto, ele é silencioso — a tela segue aceitando pedidos que não saem
- [x] Diagnóstico pega fila travada (executor vivo mas emperrado)
- [x] Registro estruturado das notificações de WhatsApp, uma linha por destinatário
- [x] `Dockerfile` removido e os três containers declarados no compose — depois adotados de fato

### Front em React (v1.27.0 → v1.30.0)
- [x] `web/` com Vite; `web_server.py` serve o bundle e faz proxy de `/api`
- [x] A API segue em `127.0.0.1` e o `X-API-Key` nunca chega ao navegador
- [x] As 5 abas, com paridade auditada widget a widget (49 itens, nenhuma lacuna)
- [x] Configurações exige `X-Painel-Senha`, guardada em `sessionStorage`
- [x] Changelog renderizado como elementos React, sem `innerHTML` e sem biblioteca
- [x] Resumo das notificações no `/historico` **sem telefone**; o detalhe segue protegido

### Aposentadoria do Streamlit (v1.31.0 / v1.32.0)
- [x] Chamado real criado pelo caminho do React antes de trocar (pai 2026080562000777)
- [x] React na **4500**, a porta para onde o domínio já aponta
- [x] Rollback testado nos dois sentidos antes de confiar nele
- [x] v1.32.0: container removido do servidor; o repositório é o backup
- [x] `requirements-core.txt` separado — executor, API e front paravam de instalar Streamlit e 7 pacotes que nunca usaram
- [x] **v1.34.0**: o `app.py` saiu do repositório, junto com o `requirements.txt`, a thread embutida do executor e o `OTRS_BOT_SEM_EXECUTOR`. Não era mais rollback de nada — o container já não existia desde a v1.32.0 — e cada leitura do projeto pagava por 1.212 linhas mortas. Recuperável em `git show v1.33.0:app.py`

## 🔜 Backlog


- [ ] Avaliar tornar o cliente do chamado configurável (hoje fixo no código, decisão adiada de propósito)

- [ ] Centralizar os demais seletores CSS fixos (`#Subject`, `#submitRichText`, iframe do editor) num só bloco

- [ ] Validar o recurso de WhatsApp também na empresa Sempre (hoje só testado na OnNet)
- [ ] Enviar mais de 1 imagem, se fizer sentido no fluxo
- [ ] Checar `GET /instance/status` antes de enviar, para avisar se a instância `Bot_Whats` está desconectada
- [ ] Se houver acesso admin ao OTRS: criar web service GenericInterface (`TicketGet`) e trocar a raspagem de tela por chamada de API na consulta de status
- [ ] Deploy sem senha também no `sudo` (o SSH já usa chave; o `scripts/deploy.sh` ainda passa a senha por stdin, lida de `ZIMAOS_SUDO` ou perguntada)
- [ ] Centralizar seletores CSS e contagens de setas (`num_setas`, regionais)
- [x] **v1.38.0**: retenção automática do histórico — arquiva em JSONL no disco dos backups e só então apaga, com 36 meses de padrão, nunca tocando chamado ainda aberto. O motivo não era disco (5.000 registros = 3,4 MB): era a tela, que carrega tudo
- [x] **v1.33.0**: paginação na aba Histórico do React (25/50/100/Todos) e `limite`/`deslocamento` em `GET /historico`. A tela carrega tudo em lotes de 200 e pagina só na exibição, de propósito: os contadores e os filtros valem sobre o histórico inteiro. O Streamlit ficou como estava (e saiu do repositório na v1.34.0).
- [ ] Filtro por período (data) na aba Histórico. Não saiu com a paginação porque `data_criacao` é gravado em formato de EXIBIÇÃO (`%d/%m/%Y %H:%M:%S`), que não ordena nem compara como texto — filtrar por data exige converter linha a linha (como `verificacao_mais_recente()` já faz) ou acrescentar uma coluna ISO ao lado, e isso é decisão de schema, não de tela
