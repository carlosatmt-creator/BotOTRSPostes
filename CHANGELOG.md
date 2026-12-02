# Changelog

Todas as mudanças notáveis deste projeto são documentadas aqui.

O formato segue [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/)
e o projeto adere ao [Versionamento Semântico](https://semver.org/lang/pt-BR/).

## [1.67.0] — 2026-12-02 — Uai Telecom, com tarefa no FlowISP

### Adicionado
- **Nova empresa: Uai Telecom.** O pedido dela não vai para o OTRS: vira uma **tarefa no FlowISP**, o sistema da própria Uai. A tarefa sai no time INFRA, tipo "Troca de Poste", prioridade normal, sem projeto, com prazo na data da obra e a mesma descrição que ia para o OTRS. As fotos são anexadas à tarefa logo depois de ela ser criada. O FlowISP é acessado direto, sem navegador: a tarefa leva poucos segundos, contra cerca de um minuto e meio do OTRS.
- **Responsáveis no formulário.** Ao escolher a Uai Telecom aparece a lista de quem é do time INFRA no FlowISP, com o Douglas Batista já marcado. É preciso deixar ao menos um marcado. A lista é lida do próprio FlowISP, então quem entrar ou sair do time aparece sem mexer no sistema.
- **Credenciais do FlowISP** em Configurações → Parâmetros (e-mail e senha), no mesmo esquema da conta do OTRS: a senha nunca é reexibida e, em branco, continua a atual.
- **Cidades da Uai** em Configurações → Cidades. A empresa já aparece no seletor, mesmo sem nenhuma cidade cadastrada.
- No Histórico e em Agendados, a tarefa aparece com o selo **FlowISP** e o começo do número dela (o número inteiro aparece ao passar o mouse).

### Alterado
- **A pausa agora é só do OTRS.** Com ela ligada, a aba Troca de Postes continua aberta, mas oferece só a Uai Telecom; OnNet e Sempre seguem pausadas, e o aviso da pausa continua no topo. Notificações e Mutirões continuam pausadas, porque a Uai só recebe troca de postes.
- A Uai Telecom não avisa ninguém por WhatsApp por enquanto: a caixa "Avisar o supervisor" não aparece para ela.

### Segurança contra tarefa duplicada
- Se a tarefa for criada e só a atribuição de um responsável ou o envio de uma foto falhar, o agendamento fica como **executado**, com o aviso do que completar à mão — nunca como erro, porque reabrir criaria outra tarefa igual.
- Se o FlowISP não responder no momento de criar, o erro manda **conferir no FlowISP antes de reabrir**. Ao reabrir, o sistema procura antes uma tarefa com o mesmo título.

## [1.66.0] — 2026-11-16 — automação do OTRS pausada

### Adicionado
- **Pausa geral da automação** (`OTRS_AUTOMACAO_PAUSADA=True` no `.env`). O acesso ao OTRS deixou de existir: o login vinha sendo recusado desde 13/11, a cada horário de consulta. Pausado, o sistema não faz **nenhum** login no OTRS: não cria chamado, não consulta status e não fecha pai. O executor continua de pé e dando sinal de vida, então o monitoramento não vira alarme falso. Pausar e despausar é só editar o `.env`, sem deploy nem reinício.
- **Aviso de pausa na tela**, inclusive na tela de login: o sistema está pausado, trouxe ganhos expressivos e será base de outros projetos. Quem tiver interesse num sistema novo fala com o desenvolvedor Carlos pelo botão do WhatsApp, que já abre a conversa com a mensagem pronta.

### Alterado
- Enquanto pausado, as abas Troca de Postes e Notificações e Mutirões não mostram o formulário, e a API recusa com uma mensagem clara abrir, agendar, antecipar, reabrir, consultar status e fechar. Cancelar um agendamento e pedir alteração continuam possíveis.
- Enquanto pausado, o `/saude` deixa de acusar "fila parada" e "login recusado no OTRS", que passam a ser esperados. Os outros alarmes (disco, executor, backup, falhas) continuam valendo.

## [1.65.0] — 2026-11-10 — usuário comum: três abas, e remarcar ou cancelar só com aprovação

### Alterado
- **O usuário comum vê só Troca de Postes, Agendados e Histórico.** Notificações e Mutirões, Fechamento, Configurações e Changelog ficam só para admin. O bloqueio é do servidor, não da tela: o proxy passou a ter uma lista fechada das rotas que o usuário comum alcança, e qualquer outra responde 403 antes de chegar à API. Rota nova nasce proibida para ele. Até a v1.64.1 o usuário comum alcançava Cidades e Notificações; isso deixou de valer.
- **Remarcar e cancelar viram pedido.** Na aba Agendados, o usuário comum vê "Pedir remarcação", "Pedir cancelamento" e "Pedir dispensa". O pedido não muda nada até um admin aprovar. **Enquanto espera, vale o agendamento original**: se a hora chegar antes da aprovação, o chamado é aberto normalmente e o pedido fica "sem efeito". "Criar agora" e reabrir um agendamento com erro continuam livres, porque reabrir é urgente.
- O usuário comum não abre Notificação nem Mutirão, nem pela API.

### Adicionado
- **Aprovação na aba Agendados.** O admin vê "N p/ aprovar" na aba e uma seção "Aguardando aprovação" no topo, com quem pediu, a data atual e a pedida, e os botões Aprovar e Recusar (com motivo opcional). A aprovação passa pelas mesmas barreiras da ação direta: nada alcança um agendamento que já está sendo executado. As decisões das últimas 24h aparecem para todos, com quem decidiu e o motivo.

## [1.64.1] — 2026-11-06 — chamado "agrupado" conta como fechado

### Corrigido
- **Chamado agrupado (merged) aparecia como Aberto no Histórico.** A regra já tratava "merged" e "mesclado" como encerrados, mas o Znuny da OnNet/Sempre traduz "merged" como **"agrupado"**, que não estava na lista. O filho 2026110362000596 foi agrupado em outro chamado em 03/11 e ficou "Aberto" até 06/11, com o pai já fechado. Era o único caso entre os 267 registros. Ele se corrige na próxima consulta de status, sem mexer no banco à mão.

## [1.64.0] — 2026-11-06 — Fechamento: ler todos os filhos de uma vez, avisos que saem da tela

### Adicionado
- **"Ler resposta de todos os filhos".** Um botão no topo da aba pede a leitura de todos os candidatos de uma vez, inclusive os já lidos (para trazer resposta nova). Os pedidos são gravados numa transação só, então o executor pega todos no mesmo ciclo e lê tudo com **um login** no OTRS. Clicando filho por filho, os pedidos podiam cair em ciclos diferentes (o executor acorda a cada 15s), e cada ciclo é uma sessão nova. A tela diz quantos entraram na fila, quantos já estavam sendo lidos e quais ficaram de fora por ainda não ter o `TicketID` do filho.

### Alterado
- **O aviso de fechamento bem-sucedido sai da tela sozinho depois de 10 minutos.** Na v1.63.0 ele ficava o dia inteiro, e com quatro fechamentos a tela empilhava quatro avisos verdes, mesmo depois do refresh. O pai já sai da lista e o Histórico mostra o fechamento, então o aviso só precisa confirmar o que acabou de acontecer. O aviso de **erro** continua o dia todo, porque pede ação ("confira no OTRS"). Qualquer aviso pode ser dispensado no X, e a dispensa vale para aquele navegador.

## [1.63.0] — 2026-11-06 — aba Fechamento: fechar o pai depois que o filho fechou

### Adicionado
- **Nova aba Fechamento.** Lista os chamados de **Troca de Postes** com o pai ainda aberto e o filho já fechado. Em cada um dá para ver o que responderam no filho e fechar o pai sem sair do sistema. Notificações e mutirões ficam de fora por enquanto, porque a causa raiz deles não é a mesma.
- **Ver resposta do filho, sob demanda.** O botão pede ao robô que leia os artigos do filho no OTRS (somente leitura). Leva cerca de meio minuto, a tela acompanha sozinha, e o resultado fica guardado para a próxima vez.
- **Fechar o pai, automático ou manual — sempre com aprovação.** O robô escolhe *Próximo estado* "fechado com êxito" e *Causa raiz* "(PEM) Troca de Poste", põe no assunto `Fechamento <assunto do pai>` e envia. No automático o texto é o padrão da equipe, com a data e a hora **da aprovação**; no manual, assunto e texto são editáveis. Quem executa é o executor, como em todo o resto: a tela só grava o pedido.
- **Barreiras antes do Enviar**, porque esta é a segunda escrita do robô no OTRS e não tem desfazer pela tela:
  - se o pai já estiver fechado (alguém fechou à mão), nada é enviado;
  - o título da tela de Fechar precisa começar pelo número esperado: um `TicketID` trocado fecharia o chamado de outra pessoa;
  - o formulário é **relido** antes do Enviar. A causa raiz importa em especial: a tela abre com "(PEM SE) Cancelado" já selecionado, e um clique que não pegasse fecharia o pai com a causa errada, sem aviso;
  - depois do Enviar, o estado é relido pela busca, e só "fechado" conta como sucesso;
  - um pedido ativo por pai, garantido por índice único no banco;
  - fechamento interrompido por reinício do executor vira **erro com "confira no OTRS"**, nunca repetição automática.

### Corrigido
- **Sessão do OTRS pendurada quando a execução termina numa tela de ação.** As telas de ação (como a de Fechar) são popups sem o link de sair. O logout agora volta ao painel antes de procurar o link, em vez de desistir e deixar a sessão expirar sozinha. Isso importa porque o Znuny limita sessões simultâneas por usuário.

## [1.62.0] — 2026-11-06 — filho aberto dispensa a consulta do pai

### Alterado
- **A consulta de status deixa de perguntar ao OTRS pelo pai enquanto o filho está aberto.** O filho nasce dividido do pai, então filho aberto significa pai aberto: perguntar pelos dois era gastar uma leitura por registro, em toda rodada, para ouvir uma resposta que já se sabia. Só quando o filho consta **Fechado** — ou quando a leitura dele falhou e o estado ficou ilegível — o pai volta para a fila. A regra vale só para a fila de verificação (`numeros_para_verificar(somente_pendentes=True)`): pedir tudo continua sendo pedir tudo, e registro sem filho segue com o pai consultado normalmente.
- **Consequência a saber:** quando o filho fecha numa rodada, o pai só é lido na rodada **seguinte** (próximo horário, ou "Atualizar agora"). Até lá o pai segue "Aberto" no Histórico, e enquanto o filho está aberto o texto de estado do pai (`estado_pai`) não é atualizado. O contador `chamados_a_verificar` de `GET /status` passa a contar o que de fato será perguntado.

## [1.61.0] — 2026-11-05 — onze melhorias da auditoria (itens 5 a 15)

Segunda leva da auditoria de melhorias. Cada item tem teste, e cada teste foi provado quebrando o código de propósito; as poucas mutações que ficaram cegas na primeira rodada reescreveram **o código ou o teste**, e estão contadas nos commits.

### Corrigido
- **O lembrete do deploy dizia "5 abas" e o front tem 6.** Agora nomeia as abas, e um teste amarra a lista ao `App.jsx`.
- **Aba Agendados.** A lista só carregava na montagem: uma obra das 07:00 seguia "Pendente" depois de executada. Atualiza sozinha a cada 30s (10s com algo executando), em silêncio — não apaga o erro de uma ação em curso, não re-renderiza sem mudança, e pausa com a aba escondida. "Cancelar" e "Dispensar" apagavam agendamento e anexos sem desfazer no clique; agora pedem confirmação, com número, cidade, data da obra e a consequência.
- **`URL_SISTEMA` aceitava qualquer texto**, e é nela que o robô digita a senha do OTRS. Agora só https, sem usuário no endereço, e o host precisa estar em `OTRS_URL_HOSTS_PERMITIDOS` (padrão `atende.sempre.net.br`, que é o de produção). A lista fica no ambiente do servidor, fora do que o painel edita.

### Adicionado
- **Retentativa de falha transitória de login.** Certificado vencido, site fora e limite de sessões devolvem o agendamento à fila com espera de 10, 20 e 40 min (~70 min, o que cobre a renovação de 04/11) antes de virar erro. Senha recusada e tela inesperada **não** se repetem. Só vale para o login, que vem antes de qualquer chamado criado.
- **O backup guarda também o que o banco não guarda**: `arquivos-<carimbo>.tar.gz` com `notificacoes.json`, `cidades.json` e as fotos dos agendamentos que ainda vão usá-las — nunca o `.env`. Conferido relendo o pacote; nunca derruba o backup do banco.
- **`scripts/restaurar_backup.py`**, o caminho de volta, com ensaio por padrão. `--aplicar` recusa com o executor vivo (restaurar então ressuscita agendamentos `executando` e abre chamado duplicado), guarda o banco atual antes, confere as contagens depois e, com `--com-complemento`, devolve configs e fotos sem deixar um pacote adulterado escrever fora da lista.
- **Cabeçalhos de segurança no front**: CSP estrita (`script-src 'self'`, `frame-ancestors 'none'`…), `nosniff`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy` e HSTS (só com acesso por https, sem `includeSubDomains`). Conferido no navegador: as seis abas, zero violações. Middleware ASGI puro, para o teto de corpo do proxy continuar valendo.
- **Autoria**: quem criou cada agendamento (`criado_por`, mostrado na linha) e quem fez cada ação nos logs — inclusive quem trocou a senha do OTRS, sem que o valor vá ao log. O proxy escreve o nome da sessão; o navegador não o escolhe.
- **CI**: auditoria de dependências em job próprio (`npm audit --omit=dev` estrito, o de desenvolvimento e o `pip-audit` só como aviso) e agenda semanal.
- **Ambiente**: `.python-version` (3.11), aviso do `verificar.py` quando o Python local difere do de produção, e `scripts/criar_venv.ps1` para recriar o `.venv` quebrado.

### Alterado
- `npm audit fix` (sem `--force`): de 9 vulnerabilidades (4 altas) para 3 moderadas, todas na cadeia `eslint → minimatch`, que só o `--force` resolveria rebaixando o ESLint. É ferramental de lint; as dependências de **produção** estão em zero.

### Decisões
- **Durante as retentativas o agendamento está pendente, e portanto não conta como erro** (a auditoria pedia que o alerta de saúde seguisse valendo). O motivo e a tentativa ficam visíveis na aba; esgotadas, o alerta dispara. Um alerta por falha que se resolve sozinha seria ruído.
- **Não há causa nova de 503 para "complemento do backup falhou"**: o log e o marcador bastam por ora; uma oitava causa exigiria mexer no template do Kuma de novo.
- **Itens verificados só em parte**: a recriação real do `.venv` (apagaria o ambiente em uso e o 3.11 nem está instalado aqui) e o primeiro resultado do `pip-audit` (não está instalado aqui) ficam para o primeiro uso real.

### Pendente (depende do operador)
- Instalar o `pull_backup_vps.sh` atualizado no ZimaOS (não sobe pelo `deploy.sh`) e aplicar o template do Kuma de sete causas no Kuma da VPS.

## [1.60.0] — 2026-11-05 — dois guardas para a última cópia saudável do banco

A auditoria achou dois jeitos de a cópia boa do `historico.db` ser apagada por algo que parecia normal. Nenhum aconteceu; os dois estavam a um erro de operação de distância.

### Adicionado

- **Backup suspeito (`scripts/backup_historico.py`).** `conferir()` só provava que o arquivo ABRE: um banco íntegro mas esvaziado (restauração errada, arquivo trocado) passava no `integrity_check`, virava o backup do dia e, em 14 dias, a rotação apagava a última cópia saudável. Agora, depois de conferir, conta as quatro tabelas duráveis (`chamados`, `agendamentos`, `notificacoes_enviadas`, `usuarios`) e compara com o marcador do último backup bom. Queda para **zero**, ou de **mais da metade** numa tabela com ao menos 5 linhas, é suspeita: a cópia é guardada como `.db.suspeito` (fora da rotação, e só a mais recente), o marcador bom não é tocado, o backup do dia levanta erro (e portanto a **poda do histórico não roda**) e o `/api/saude` responde 503.
- Entra como parte da causa "backup do banco" que já existia, não como oitava: o template do Kuma só ganhou a palavra "SUSPEITO" no bullet.
- Some sozinho quando uma rodada seguinte volta ao normal. Se o banco menor for o certo (limpeza deliberada), a mensagem diz o que apagar: `ultimo-backup.json` e `backup-suspeito.json`.

### Corrigido

- **O pull do ZimaOS não espelha mais uma origem esvaziada.** O `rsync --delete` espelha a rotação da VPS: se a pasta de backups de lá fosse esvaziada, espelhar apagaria a cópia boa do ZimaOS na rodada seguinte — justo a cópia que existe para o dia em que a VPS some. Agora ele lista a origem antes e só passa `--delete` com ao menos 7 `.db` lá (metade dos 14; `OTRS_VPS_MINIMO_NA_ORIGEM`). Abaixo disso puxa o que houver de novo, **sem apagar nada**, e a rodada falha de propósito (sem avisar o Kuma). Sem conseguir listar a origem, não puxa.

### Decisões

- **Só dois guardas, e não o redesenho que a auditoria descrevia** (diretório de entrada, retenção própria de 14 diárias + 1 por semana por 3 meses). Os dois guardas cobrem os dois modos de falha medidos; a retenção em camadas é trabalho maior, sem teste possível daqui, num script que roda no ZimaOS.
- `sessoes` não conta: expira sozinha. A poda legítima tira ~2 registros por dia do `chamados` e excluir um usuário tira 1 — nenhum chega perto do limiar.

### Pendente

- O `pull_backup_vps.sh` mudou, e **ele não sobe pelo `deploy.sh`**: continua precisando ser instalado no ZimaOS pelo operador (com a pendência que já existia).

## [1.59.0] — 2026-11-05 — login recusado na consulta de status vira alarme

Em 27/10/2026 (senha trocada) e 04/11/2026 (certificado vencido) a consulta de status não conseguiu entrar no OTRS, e o único rastro era uma linha de log. O `/api/saude` respondia 200, e o Histórico seguia dizendo "verificado em…" com os selos **congelados**. A consulta roda cinco vezes por dia útil: é o detector mais cedo de credencial ou conexão quebrada, antes de um chamado de verdade falhar.

### Adicionado

- **Sétima causa de 503 no `/api/saude`**: "O login no OTRS falhou na consulta de status de dd/mm hh:mm: <motivo>". O motivo é o que a v1.58.0 descobre (certificado, OTRS fora, limite de sessões, senha, tela inesperada). O alarme **se apaga sozinho** quando uma consulta posterior dá certo ou passada a janela de `OTRS_LOGIN_RECUSADO_JANELA_H` (24h) — este segundo para o caso de não haver mais nada a verificar e portanto nenhuma consulta que o limpe.
- **Aviso no Histórico** com o motivo, no lugar onde o "verificado em…" mentia por omissão. `GET /status` ganhou `login_recusado_em` e `login_motivo`.
- **Template do Kuma**: de seis para sete causas, e a variável nova citada no parágrafo de limites. Os dois testes de coerência do template exigiram isso, que é para o que existem. **Aplicar no Kuma da VPS continua pendente** (precisa da senha do Kuma): até lá o Telegram diz "seis coisas" e omite esta causa, embora o 503 e o corpo da resposta já tragam o motivo.

### Alterado

- **O arquivo do login recusado mudou de dono**: `STATUS_LOGIN_RECUSADO_FILE` e as funções moram em `core.saude`, porque o `/saude` precisa lê-lo e o executor já importa aquele módulo (o inverso seria import circular). Grava também o motivo, de forma atômica.
- **Dois sinais passam a apagar a falha**: uma consulta que leu estados, e um chamado criado com sucesso — este último porque senão o alarme ficava aceso depois de a senha ser corrigida, até a próxima consulta, que pode ser horas depois.

### Não feito, de propósito

- Não há alerta por WhatsApp para esta causa: o 503 chega ao Telegram pelo Kuma e a tela mostra o motivo. Acrescentar um terceiro canal para algo que já aparece em dois seria ruído.

## [1.58.0] — 2026-11-05 — o login que falha diz por quê

Em 04/11/2026 o certificado TLS do OTRS venceu e o robô registrou "Falha no Login. Verifique as credenciais." — mandando conferir uma senha que estava certa. O diagnóstico custou várias sondagens à mão. Todo login que não chegava à tela inicial era a mesma `TimeoutException` crua, e quase tudo (WhatsApp, 503, cartão "Precisa de ação") mostrava o texto fixo "A automação falhou (ver log)".

### Adicionado

- **`FalhaDeLogin`**, com `tipo` e `motivo`: `certificado` (a tela de erro do Chromium traz o código, como `ERR_CERT_DATE_INVALID`), `indisponivel` (site fora, ou o formulário nem apareceu — a senha não foi enviada), `sessao` (limite de sessões do usuário, convenção 13), `credencial` (a senha foi enviada e o formulário voltou) e `inesperada` (o Znuny abriu outra tela depois do login, o caso típico da senha expirada). Herda de `TimeoutException`, então todo chamador e teste antigo continua funcionando.
- **O motivo chega a quem lê.** O robô guarda `motivo_falha` e o executor o grava em `ultimo_erro` no lugar do texto fixo; é o que o WhatsApp, o `/api/saude` e o cartão "Precisa de ação" mostram. Sem motivo (qualquer outra falha), o texto antigo continua.
- **Print e URL da falha.** Título e URL (sem a query, que pode carregar parâmetros do OTRS) vão para o log, e um PNG da tela vai para `logs/falhas/`, mantendo só os 20 últimos. É diagnóstico: nunca levanta e nunca piora a falha.

### Decisões

- **Toda falha de login adia a próxima consulta de status, não só a credencial.** A auditoria sugeria só a credencial; mas certificado vencido ou OTRS fora, repetidos a cada ciclo (~30s), abririam um Chromium a cada ciclo sem resolver nada. O `motivo_falha` é que diz a diferença.
- Na dúvida a classificação cai no lado conservador (credencial, quando a senha foi enviada), que também protege a conta de ser martelada.

## [1.57.1] — 2026-11-05 — selo do Filho na mesma linha do número

### Corrigido

- **Histórico: o selo do estado do Filho caía para a linha de baixo.** A célula de chamado usava `flex-wrap`, e "Fechado" (mais largo que "Aberto") quebrava quando a coluna apertava — pai e filho da mesma linha ficavam desalinhados. Agora número e selo ficam sempre lado a lado; quem cede espaço é o Assunto, que quebra texto, e em tela pequena a tabela já rola na própria caixa.

## [1.57.0] — 2026-11-05 — visual refinado e "Precisa de ação" no topo dos Agendados

A direção A das três exploradas no canvas de design: o mesmo DNA (escuro, índigo, Tailwind), polido — nada de layout novo nem de lógica nova nas abas.

### Alterado

- **Superfícies com sombra translúcida no lugar da borda sólida.** A borda zinc-800 desenhava uma caixa em volta de tudo, e com cartão dentro de aba dentro de cabeçalho a tela virava grade. Um anel de 1px quase invisível segura o contorno. Mora em `SUPERFICIE` (`ui.jsx`), e o `Cartao`, a `Tabela` e as superfícies montadas à mão do Histórico e dos Agendados passaram a usá-la.
- **Abas em segmentos.** A ativa vira uma peça erguida dentro do trilho, que se lê de longe no celular — o sublinhado de 2px sumia na tela pequena.
- **Botões com altura de toque**: 40px no tamanho pequeno (era ~32px). A aba Agendados é aberta no celular, e "Cancelar" ficava colado no "Remarcar".
- **Selos, avisos e sinais de saúde mais leves**, sem borda. O ponto verde do "Sistema saudável" deixou de pulsar: piscar para sempre puxava o olho para o único lugar da tela onde não há nada a fazer.
- **Linha de agendamento com o dia em destaque**, e a data da obra em amarelo quando é hoje ou amanhã — o prazo que de fato aperta. "Cancelar" passou a ser discreto: na linha de um agendamento que está certo, o botão destrutivo não pode ser o que mais grita.

### Adicionado

- **"Precisa de ação", no topo da aba Agendados**: falha cuja obra ainda não passou é chamado NÃO aberto com prazo correndo, e até aqui ela só aparecia dentro da tabela recolhida de encerrados, o último lugar da tela. O cartão traz o motivo, a data da obra e o "Abrir agora" (ou, quando não dá para reabrir, o porquê).

### Interno

- As contas de data (`lerDataObra`, `diasAteObra`, `obraPerto`, `precisamDeAcao`, `diaEMes`) moram em `agendados-dados.js`, com teste — dentro do `.jsx` elas só se provariam clicando. Sete mutações conferidas, todas vermelhas, inclusive contar os dias a partir da HORA em vez da meia-noite (uma obra amanhã, vista às 15h30, virava "hoje").
- A fonte continua a do sistema: a Inter do mockup exigiria carregar do Google Fonts, uma dependência externa que o projeto evita.

## [1.56.1] — 2026-11-05 — login recusado não martela mais o OTRS

### Corrigido

- **Login recusado na consulta de status repetia a cada ciclo.** Em 27/10/2026 a senha do usuário do robô foi trocada no OTRS e o executor tentou logar dezenas de vezes seguidas, a cada ~15-30s — o caminho para o Znuny bloquear por tentativas a mesma conta que abre chamado. A consulta devolvia `{}`, nada era carimbado, e o horário seguia "descoberto". Agora a recusa conta como horário coberto e a próxima tentativa automática fica para o próximo horário de `OTRS_STATUS_HORARIOS`. O registro vai para `logs/.status_login_recusado.json`, e não para a memória, para um restart não zerar a espera.
- O "Atualizar agora" continua furando a espera (quem acabou de corrigir a senha precisa ver se deu certo), a criação de chamado não lê o arquivo e segue tentando normalmente, e só **login** recusado espera — outra falha da consulta tenta no ciclo seguinte, como antes.
- **WhatsApp:** a Evolution GO passou a ser recusada pelo WhatsApp (`Client outdated (405)`), e os avisos ficaram parados de 01/11 a 03/11. A VPS roda desde então uma imagem construída por nós (`otrsbot/evolution-go`, 0.7.2 + o patch do PR #227 do upstream); a receita, o caminho de volta e o critério para sair do patch estão no topo de `docker-compose.evolution-vps.yml`.

### Notas

- Em 04/11/2026 o certificado TLS do OTRS da Sempre venceu às 09:20 e o agendamento #208 falhou como "Falha no Login" — o robô nem chegava à tela. A Sempre renovou em menos de uma hora e o #208 foi reaberto a tempo da obra. Ficou testado, para uma próxima vez, que o Chromium da VPS aceita `--ignore-certificate-errors-spki-list` (fixa a chave exata do certificado, em vez de aceitar qualquer um); não entrou no código porque não chegou a ser preciso.

## [1.56.0] — 2026-10-17 — auditoria: os defeitos de quem fica sem saber

Uma auditoria em cinco fases. Quase todos os defeitos tinham a mesma forma: **alguém deixava de saber de alguma coisa** — de um chamado não aberto, de um filho que não nasceu, de um supervisor sem aviso, de uma senha trocada que o robô não via. Cada correção tem teste, e cada teste foi provado quebrando o código de propósito e vendo-o ficar vermelho (as poucas mutações neutras ficaram registradas com o motivo). Seis sugestões da auditoria foram **recusadas ou corrigidas antes de entrar**, porque medindo elas pioravam o que diziam consertar — estão em "Decisões".

### Corrigido — chamados e robô

- **Filho que nunca apareceu virava EXECUTADO.** Quando o aviso de criação do filho não aparecia, o robô devolvia sucesso: agendamento executado, anexos apagados, WhatsApp com "?". Agora ele pergunta à busca do OTRS; se ela confirmar o filho com segurança, segue com o número certo, senão vira erro com o pai preservado (503 + WhatsApp).
- **Dropdown que não carregou virava "item inexistente"** e matava a criação numa lentidão passageira do AJAX. Agora é repetido.
- **Senha trocada pelo painel não chegava ao robô** até reiniciar o `otrs_executor`, enquanto a tela dizia o contrário. O executor relê o `.env` antes de cada execução.
- **Valores do `.env` voltavam trocados**: `x #y` virava `x` e `${HOME}` era expandido. O `save()` agora põe aspas quando precisa e confere a releitura antes de gravar; é atômico, com `fsync` e trava contra gravação simultânea.
- **Empresa desconhecida passava na validação** caindo nas cidades da OnNet, e só era recusada depois do login no OTRS.
- **A regional ficava congelada na hora de agendar**: corrigir a regional de uma cidade não alcançava o que já estava agendado.
- **O horário sugerido lia duração e número de OS como hora**: "4 horas (13:00 às 17:00)" sugeria 04:00; "OS 1014: 08:00", 14:08.

### Corrigido — status, alertas e saúde

- **Do 31º chamado em diante, ninguém era consultado** enquanto os 30 primeiros seguissem abertos. A fila agora é de quem foi verificado há mais tempo, e o corte não parte um par pai/filho (ver "Decisões").
- **O cooldown de 6h calava a falha SEGUINTE**: o #10 alertava, o #11 falhando duas horas depois não chegava a ninguém. Item novo fura o cooldown — inclusive o agendamento reaberto que falha de novo.
- **Anexo recusado marcava o supervisor como não avisado**, e com um supervisor só o `/saude` acusava "ninguém foi avisado" sobre quem leu a mensagem.
- **Heartbeat e marcador de backup eram gravados truncando o arquivo**, e o `/saude` que lesse no instante errado respondia 503. Atômicos agora.
- A mensagem de alerta dizia "nas últimas 24h" contando falhas antigas com obra por vir; o número da cópia fixa, que recebe os alertas, não passava pela regra de 55 + DDD.

### Corrigido — dados e segurança

- **A poda do histórico apagava chamado ainda consultado** (`Desconhecido` e nunca lido). Agora só leva o que está fechado dos dois lados.
- **`limpar_logs_antigos` apagaria o banco do servidor de rollback** depois de 10 dias; só toca os próprios arquivos.
- **O guarda de duplicata não rodava depois de um crash** (o destrave não contava a tentativa), e a finalização vinha depois do WhatsApp, numa janela de 20s em que um crash reexecutava o agendamento.
- **Os anexos órfãos nunca eram limpos** — a função existia e ninguém a chamava. Ligá-la exigiu antes poupar o erro que pode ser reaberto, e o arquivo recém-chegado.
- **Conexões SQLite** fechavam por acidente do CPython e esperavam só 5s.
- **Requisição anônima ao proxy levava os dois segredos** para a rota livre, e o corpo era lido sem teto.
- O bloqueio do painel vencido trancava de novo no primeiro erro; a trava de automação recém-criada podia ser tomada por outro processo.

### Corrigido — tela

- **Ação recusada seguia como sucesso**: "Criar agora" recusado abria o painel de execução; remarcar recusado perdia o que foi digitado.
- **"Reabrir" o que o guarda de duplicata barrou era um laço** de volta ao mesmo erro. O botão some e a tela aponta a saída real: um agendamento novo.
- **O painel de execução seguia "Em andamento"** para sempre depois de perder contato. Agora diz que parou e oferece retomar.
- O 2º agendamento seguido ficava sem data e hora; um carimbo malformado derrubava a lista de agendados inteira; links só `http(s)`; fórmula de planilha atrás de espaço.

### Corrigido — deploy

- **O executor era reiniciado com base numa fila lida minutos antes**, e fila vazia não cobria a consulta de status, que segura a trava sem estar na fila. O passo 6 reconfere as duas coisas na hora.
- O guarda do `--alvo zimaos` bloqueava o failover que existe para atender; o template do Kuma não ia junto; o CI não passava o pyflakes em `scripts/`.

### Decisões que valem mais que o código

- **`Title` na busca do OTRS é SUBSTRING, não igualdade** — medido; a entrada da 1.55.0 dizia o contrário. Para o guarda de duplicata isso é a direção segura (homônimo vira falso positivo, alguém confere), e por isso ele **não** filtra pela coluna "Assunto" do CSV, como a auditoria sugeria: no pai ela vem como `[Ticket#…] título`, e filtrar rejeitaria o pai verdadeiro no crash mais comum, abrindo o segundo.
- **Ordenar a fila de status só pelo carimbo não bastava.** O carimbo é por registro (pai e filho dividem um): com 31 abertos o mesmo filho ficava de fora em toda rodada. A correção que entrou corta sem partir registro.
- **Sem cache de schema do SQLite.** Conferir custa ~0,13 ms por conexão (medido) e é o que faz um backup restaurado com o processo rodando ganhar as colunas que lhe faltam.
- **`interpolate=False` sozinho não resolvia o `.env`**: o ` #` também cortava valor, e só aspas resolvem. `$` vai entre aspas simples porque o `docker compose` lê o mesmo arquivo e interpola.
- **A limpeza de anexos não podia ser só ligada**: sem poupar o erro reabrível, ela apagaria a foto da localização de quem ainda ia tentar de novo.
- O `X-Painel-Token` restrito a admin ficou de fora: a aba Histórico de um operador usa `/notificacoes/enviadas`. É decisão de produto, não conserto.

## [1.55.0] — 2026-10-15 — retentativa não abre mais o segundo chamado

Fecha uma janela estreita e cara: se o Selenium estoura **entre** submeter o chamado pai e ler o número dele, o chamado existe no OTRS e o banco não sabe. O agendamento vira `AG_ERRO` com `chamado_pai` vazio — e `reabrir_agendamento()` libera, porque o guarda dele é exatamente "não tem `chamado_pai`". Reabrir ali abria o **segundo** chamado, numa fila que equipe de campo atende.

### Adicionado

- **Guarda de duplicata antes de preencher qualquer coisa.** Logo após o login, numa retentativa, o robô procura no OTRS por chamado cujo **título** seja o assunto do agendamento. Medido em produção: `Title` exato custa **1,2s** e título inexistente devolve zero linhas em 0,8s — o negativo funciona, que é o que importa num guarda. (`Fulltext` também acha, mas leva 17s e varre chamado de terceiros.)
- O assunto discrimina bem porque carrega o número da NS (`NS 1256896451 - Troca de Postes 16/10/2026 - Belo Horizonte`): dois agendamentos legítimos não compartilham NS.

### Decisões que valem mais que o código

- **Em caso de dúvida o sistema NÃO decide.** Achando chamado, ele nem abre o segundo nem atribui o encontrado: vira `AG_ERRO` com os números na mensagem, entra em `agendamentos_com_erro` (503 no `/api/saude`) e dispara WhatsApp como qualquer falha. Atribuir sozinho seria pior que duplicar — um homônimo legítimo faria o sistema deixar de abrir um chamado necessário, **em silêncio**.
- **Só em retentativa** (`tentativas > 0`). Na primeira execução não há o que duplicar, e cobrar 1,2s em todo chamado seria pagar sempre por um risco que só nasce depois de uma falha. O sinal é o contador e não o status: um agendamento reaberto volta a `pendente`, então o status já não lembra que ele rodou.
- **Não conseguir perguntar não é "não existe"**, e também não bloqueia. Erro de rede tratado como ausência viraria autorização para duplicar; tratado como presença pararia toda retentativa por causa de uma consulta auxiliar. Segue registrando alto.

### Interno

- `_conferir_duplicata()` nasceu **fora** do `executar()` de 300 linhas. Inline, ele era inalcançável por teste: todo teste do fluxo usa dublê do robô inteiro, e quebrar a decisão passava verde. A mutação mostrou isso — decisão que não se consegue exercitar sozinha é decisão sem rede.

## [1.54.0] — 2026-10-14 — a consulta de status deixou de abrir uma tela por chamado

Medido em produção, nos 18 chamados abertos: **0,28s por chamado** pela busca do OTRS contra **~4s** abrindo o `AgentTicketZoom`. A rodada inteira cai de ~82s para ~15s, e o custo por chamado a mais cai de 4s para 0,28s — com 50 abertos seriam 24s em vez de 210s.

### Alterado

- **A consulta de status usa o `AgentTicketSearch` com `ResultForm=CSV`** para ler o estado, em vez de carregar a tela de cada chamado. A sessão continua nascendo do Selenium (o Znuny só a cria pelo formulário de login); o que mudou é o que se faz depois dela.
- **Híbrido, não substituição.** O CSV não traz o `TicketID`, e a convenção 7 diz que a coleta dele na varredura é a espinha dorsal — é a única que alcança chamado que já existia. Então quem ainda não tem ID continua abrindo a tela. Em 14/10 esse conjunto estava vazio (26 IDs gravados, zero faltando): a coleta virou caminho de exceção sem deixar de existir.
- **O padrão é o comportamento antigo.** `consultar_status_chamados()` sem `precisam_ticket_id` manda todos para a tela. Quem esquecer de passar o conjunto fica lento, nunca silenciosamente sem colher ID — lento é visível, parar de colher não seria.

### Notas

- **Uma hipótese morreu medindo**: trocar o `pageLoadStrategy` para `eager` não muda nada. Em duas execuções o efeito trocou de sinal (11% melhor, depois 11% pior) e a variação do mesmo `normal` entre rodadas foi maior que a diferença entre estratégias. O gargalo não é o navegador pintando — é o OTRS montando a tela do chamado, e a busca não monta tela nenhuma.
- Troca-se a dependência da classe CSS `StateID-` pela do cabeçalho `"Estado"` do CSV, que vem no idioma do agente. Não é mais frágil, é frágil em outro lugar — e quando a coluna não aparece, o código **não adivinha por posição**: cai na tela e avisa no log, porque ler a coluna errada gravaria estado errado no histórico.

## [1.53.1] — 2026-10-10 — três defeitos do próprio deploy da v1.53.0

Todos descobertos **deployando**, não revisando. A v1.53.0 entrou em produção e funciona; estes são os tropeços do caminho, corrigidos.

### Corrigido
- **Serviço novo no compose não nascia de um `docker restart`.** O `deploy.sh` reinicia quatro nomes fixos, então declarar um serviço novo copiava o arquivo e não criava nada — compose certo no disco, errado na máquina, calado. É a mesma família do defeito da v1.52.1 (restart não troca imagem). Agora o passo 6 compara os `container_name` do compose com o que existe na máquina e cria o que falta; o passo 7 exige que **todos** estejam `running`, e é `morrer`, não `aviso`.
- **A primeira versão dessa correção derrubou o próprio deploy.** Ela rodava `docker compose up -d` sem argumento, que mexe em **todos** os serviços — inclusive o `watchdog`, que existe desde antes e foi criado por `docker run`, fora do compose: o compose não o reconhece como seu e aborta com conflito de nome, deixando o deploy pela metade. Agora sobe **só os serviços que faltam**, nomeados, com `--no-deps`. O mapeamento serviço↔container precisou ser explícito: o `up` quer nome de **serviço**, a checagem de existência quer nome de **container**, e confundi-los foi o erro.
- **O `pull_backup_vps.sh` passava o caminho errado para a verificação.** Ele roda `docker run -v` pelo socket do host, e quem interpreta esse `-v` é o daemon do **host**, não o container — passar o caminho de dentro (`/backups-vps`) fazia o daemon tentar criar esse diretório na raiz, que é imutável no ZimaOS. Entrou `OTRS_VPS_DESTINO_HOST`.
- **E, pior que o caminho errado, a mensagem errada:** o script anunciava "há arquivo com integridade RUIM" quando o que falhara era a própria verificação. Confundir "não consegui verificar" com "o arquivo está ruim" torna uma corrupção de verdade **indistinguível de um erro de configuração**. Agora são três desfechos, e o terceiro diz o que é: "NÃO CONSEGUI VERIFICAR — a cópia pode estar boa ou ruim, e ninguém sabe qual".

### Notas técnicas
- Menor privilégio no mount da chave do pull: o **arquivo**, não o `/DATA/.ssh` inteiro — aquele diretório guarda `authorized_keys` e `known_hosts`, e nada disso interessa ao rsync. É a mesma regra já aplicada do outro lado, onde a chave só roda `rrsync -ro` num diretório.
- O ciclo do pull, verificado em produção depois das correções: `rsync ok` → `1 arquivo(s), 0 com problema` → `cópia conferida: integridade ok`.

## [1.53.0] — 2026-10-10 — o backup da VPS tem destino frio, e a chave que o puxa não faz mais nada

Fase 1 da migração (`docs/migracao-vps.md`). Nada aqui muda o comportamento do bot no ZimaOS.

### Adicionado
- **`docker-compose.vps.yml`** — o compose da VPS ARM, com a exposição **declarada** em vez de herdada do host. Sem `network_mode: host` (em LAN é inofensivo; com IP público a única contenção seria a security list da Oracle, regra remota e invisível — a forma exata do incidente da v1.41.3); front em `127.0.0.1:4500`, com o Caddy/cloudflared que já roda lá fazendo o TLS; **a API sem porta nenhuma**, só na rede interna do compose — mais forte que o `127.0.0.1` do ZimaOS, porque não há porta para encostar nem por engano de firewall.
- **O executor da VPS fica atrás de `profiles: ["cutover"]`.** É a trava contra dois executores vivos: dois `historico.db` que não se enxergam fazem `reivindicar_agendamento()` e `adquirir_lock_automacao()` valerem zero, e o desfecho é chamado duplicado na fila que uma equipe de campo atende. `profiles` transforma "lembre-se de não subir o executor" em algo que o próprio `docker compose up -d` respeita — verificado: ele subiu `api` e `web` e **não criou** o executor.
- **`scripts/pull_backup_vps.sh` + serviço `backup_vps`** — o ZimaOS passa a ser o destino frio da VPS. Lá o backup grava no mesmo volume do banco (a máquina tem um volume só); aqui há 884 GB em outro disco físico. Sem isso, o backup da VPS seria backup no mesmo lugar do dado — e a instância é Always Free, com recuperação por ociosidade como política do fornecedor.

### Notas técnicas
- **A chave do pull é restrita, e isso foi provado, não suposto.** No `authorized_keys` da VPS ela entra com `command="/usr/bin/rrsync -ro /home/ubuntu/otrs-bot-backups",restrict`. Medido: puxar funciona (2 arquivos, 319.640 bytes, exit 0); abrir shell devolve `rrsync error: SSH_ORIGINAL_COMMAND does not run rsync`; e tentar ler o `.env` da VPS tem o caminho **aprisionado** dentro do diretório de backup. Mesmo com o ZimaOS comprometido, essa chave lê 14 arquivos de backup e nada mais.
- **Copiar não é verificar**: o script roda `integrity_check` + contagem em cada `.db` que chegou, num container descartável com a imagem do projeto — o host do ZimaOS não tem python com sqlite3 garantido. Um arquivo truncado na rede chegaria com tamanho plausível e só falharia no dia da restauração, que é o pior dia para descobrir. Integridade ruim **não apaga nada**, mesma regra do `backup_historico.py`.
- **Puxa, não recebe**: medido que ZimaOS → VPS:22 está aberto e o inverso não — este box não expõe porta TCP, publica por túnel de saída.
- **Container e não cron**, pelo motivo de sempre: a raiz do ZimaOS é imutável e `/var` é tmpfs; crontab some num reboot sem avisar.
- Os invariantes que **não** podem divergir entre os dois composes (destino `/app`, `working_dir`, a mesma imagem) passaram a ser exigidos nos dois por teste. Mais quatro testes das decisões que só valem num host público. Oito mutações no compose da VPS, todas vermelhas — duas delas derrubaram testes meus: afirmar `"network_mode"` no arquivo inteiro (a palavra vive no comentário que explica por que ela não é usada) e afirmar que existe "uma imagem própria por compose" (trocar a de **um** serviço deixava o conjunto com um elemento). Os dois passaram a olhar caso a caso em vez do agregado.
- **`OTRS_BOT_SEM_EXECUTOR` é variável morta desde a v1.34.0** e foi removida da cópia da VPS. Num host novo ela *parece* um interruptor de segurança — alguém leria `SEM_EXECUTOR=1` e concluiria que o executor está desligado por configuração. Está desligado pelo `profiles`. No ZimaOS ela segue inócua, mas vale limpar.

- **O `kuma_template.py` passou a recusar sobrescrever a notificação errada.** Ele confiava no comentário "só existe uma notificação neste servidor" — verdade no ZimaOS, falso na VPS, onde há três e o **id 1 é o alerta do roteador**. A conferência pós-gravação não pegaria: ela prova que o template foi gravado e que os segredos sobreviveram, nunca que o alvo era o certo. A premissa virou pré-condição checada; o id ainda seleciona e o nome só confirma (nome é editável na tela). `mostrar` e `diff` seguem livres — são o que o operador usa para descobrir qual id é o certo.
- Sete mutações no guarda, todas vermelhas. A primeira rodada achou um teste meu **cego de verdade**: "o guarda nunca é chamado" passava verde, porque meus testes chamavam `conferir_alvo` direto e nenhum provava que o `main` o invoca. Guarda que não é chamado não é guarda. Entrou um teste de **ordem no fonte** (mesmo padrão do `test_robo.py` na v1.49.1) — e ele, por sua vez, expôs que o primeiro casava com a **definição** `def conferir_alvo(...)` em vez da chamada, o que é por que a mutação ficara verde.

### Atenção ao deploy
- O `otrs_backup_vps` entrou nos `ALVOS` do watchdog, e o teste de coerência exige compose e watchdog andarem juntos (mutação confirma que ele acusa nos **dois** sentidos). Mas `scripts/otrs-watchdog.sh` **não sobe pelo `deploy.sh`**: vai por `scp`, conforme as instruções no topo do próprio arquivo. Deployar sem isso deixa o container novo sem vigia.

## [1.52.2] — 2026-10-10 — os "2-4 minutos" nunca foram medidos; são 70 segundos

### Corrigido
- **A duração de uma execução estava errada na documentação, e por um fator de 2 a 3.** O `CLAUDE.md` afirmava "2-4 min de Selenium" e o número aparecia em mais quatro lugares do código. Medido em 41 execuções reais do log de produção: **mediana 71 s, faixa 64-83 s**. Nunca chegou perto de 2 minutos. O número foi corrigido onde é documentação viva (`CLAUDE.md`, `api.py` ×2, `core/banco.py`, `core/cidades.py`); no CHANGELOG ele fica como está, porque lá é registro histórico e reescrever o passado é outra coisa.
- A **conclusão** que o número sustentava continua valendo: 70 s presos numa requisição HTTP seguem sendo inaceitáveis, e a API continua sem acionar o robô. O que muda é a honestidade do dado — num projeto que exige medição, número documentado que ninguém mediu é o tipo de coisa que sustenta decisão errada depois.

### Notas técnicas
- **A Fase 0 da migração está provada** (ver `docs/migracao-vps.md`): dois pares de chamados reais nasceram no Chromium 154 em 10/10, um deles por agendamento que rodou sozinho, ambos na primeira tentativa, com **zero `WARNING` e zero `ERROR`** no log das duas execuções.
- **A troca de imagem NÃO deixou a execução mais rápida**, ao contrário do que eu havia especulado: sem o download do `webdriver_manager` a cada arranque, esperava-se encurtar. Antiga n=41 mediana 71 s; nova n=2, 64 s e 68 s — indistinguíveis. Especulação registrada e desmentida pela própria medição.
- **Isso enfraquece o caso de largar o Selenium.** A análise de 08/10 projetava 2-3x de ganho na criação, estimando 70-190 s de sobrecarga de navegador dentro dos supostos "2-4 min". Com o total real em ~70 s, sobram ~20-25 s de sobrecarga. O argumento de **velocidade** morreu nos dois caminhos — consulta de status (medido em 08/10) e criação. O que resta a favor é **só estabilidade**, que segue legítimo, mas agora precisa ser pesado sozinho.

## [1.52.1] — 2026-10-09 — o deploy anunciou pronto sem ter trocado a imagem

### Corrigido
- **`docker restart` não troca a imagem, e o `deploy.sh` dizia que sim.** O deploy da v1.52.0 passou nos **sete** checks e anunciou "Pronto — v1.52.0 no ar" com os quatro containers ainda na `cimg/python:3.11-browsers`. A causa é simples: `restart` reusa o container existente, que fica preso à imagem com que foi **criado**; trocar `image:` no compose não alcança container já criado. E nada no comportamento denunciava, porque o código vem do bind mount e roda igual nas duas imagens. Só apareceu porque fui conferir `docker inspect` depois — sem isso, o `chromium`/`chromedriver` do apt, que é o ponto inteiro da v1.52.0, nunca teria entrado, e a Fase 0 constaria como concluída sem ter acontecido.

### Notas técnicas
- Duas guardas, nas duas pontas. **Passo 6**: compara a imagem do compose com a que cada container **roda** e **recria** quando diferem, em vez de reiniciar. Recriar descarta a camada gravável (o `pip install` do arranque roda do zero), então só acontece quando é necessário; com a fila ocupada **aborta**, porque recriar mataria um Selenium em voo. **Passo 7**: confere de novo depois do restart, e é `morrer`, não `aviso` — um deploy de imagem que não trocou a imagem é um deploy que **não aconteceu**, e a pior forma disso é a que se anuncia pronta.
- Fica registrado o caminho que funciona no ZimaOS, agora em três lugares (as duas mensagens de erro e o `docs/migracao-vps.md`): o CLI não acha nem `docker compose` nem `docker build`, e `/DATA/.docker` não é gravável pelo usuário — daí o plugin por caminho absoluto em `/usr/lib/docker/cli-plugins/` e `DOCKER_CONFIG` em `/tmp`.
- A v1.52.0 **está** em produção de fato desde a recriação manual dos quatro containers: `otrsbot/py311-chromium:154`, Chromium e ChromeDriver ambos `154.0.8037.92`, `/usr/bin/chromedriver` e `/usr/bin/chromium` achados pelo ramo "driver do sistema".

## [1.52.0] — 2026-10-09 — a imagem que dizia ter chromedriver, e não tinha

Fase 0 da migração para o VPS ARM (`docs/migracao-vps.md`). Nada aqui é sobre ARM: é a correção que o projeto já devia ter, e que por acaso também desbloqueia o ARM.

### Corrigido
- **A imagem de produção nunca teve chromedriver, ao contrário do que quatro lugares afirmavam.** Medido dentro do container em 09/10: `which chromedriver` → *not found*. O driver real vinha do `webdriver_manager`, baixado a cada arranque para `/root/.wdm/`, numa versão (145.0.7632.117) que **nem casava** com o Chrome da imagem (145.0.7632.159). A frase "a imagem já vem com Chrome e chromedriver casados" estava no topo do `docker-compose.yml`, no `CLAUDE.md:138`, no `spec.md:94` e na `discovery-notes.md:15` — e era falsa desde sempre. Agora o par vem do apt do Debian, que declara `chromium-driver Depends: chromium (= mesma versão)`: o pareamento é garantido pelo gerenciador de pacotes, que é a vantagem descrita na convenção 18, valendo de verdade pela primeira vez.
- **Os quatro `entrypoint: /docker-entrypoint.sh` eram redundância sobre algo morto.** Repetiam o default da própria imagem cimg, e o que o script fazia — subir `Xvfb :99` — não aparecia no `ps` do container. Com `MODO_HEADLESS=True` o robô usa `--headless=new` e nunca encosta num display.
- **Os requirements diziam "versões travadas" e eram faixas.** O `pip install` é o PID 1 de cada container e resolve a cada arranque: medido hoje, produção roda `selenium 4.46.0` e a faixa `>=4.44.0,<5.0.0` resolve **4.51.0**. Um `--force-recreate` saltaria cinco versões menores sem ninguém escolher. As cinco linhas do `-core`, as três do `-api` e a do `-web` passaram a `==`, nas versões medidas em produção.

### Adicionado
- **`Dockerfile` na raiz** — `python:3.11-slim-bookworm` + `chromium` + `chromium-driver` + `fonts-liberation`. O código **não** entra na imagem: continua vindo do bind mount, e o deploy segue sendo cópia de arquivo + restart.
- **O `deploy.sh` recusa subir se a imagem não existir no servidor.** Com `pull_policy: never`, um restart sem a imagem não cai para o Docker Hub — os quatro containers simplesmente morrem juntos, inclusive a API que daria o diagnóstico. Antes isso era impossível (a imagem era pública e estava lá desde sempre); com imagem própria virou um jeito novo e silencioso de derrubar produção inteira.
- **Quatro testes de coerência** (`tests/test_coerencia_config.py`): destino do volume e `working_dir` são `/app` nos quatro serviços, ninguém reintroduz o entrypoint da imagem antiga, e a imagem do compose casa com o que o `Dockerfile` constrói.

### Mudança de comportamento em produção
- **O navegador mudou**: Chrome 145 → **Chromium 154.0.8037.92**, com ChromeDriver 154.0.8037.92. É a mudança mais significativa desta versão e precisa ser verificada criando um chamado real.
- **A imagem precisa ser construída no servidor ANTES do deploy.** O `deploy.sh` agora aborta com a instrução se faltar.

### Notas técnicas
- **Por que isto é a Fase 0, e no x86**: a migração para o VPS trocaria arquitetura, navegador **e** versão do Selenium na mesma mudança, num robô que dirige UI por seletor CSS e sem fila de teste no OTRS para errar à vontade. Fazer navegador e dependências agora, no servidor que já funciona e com o `deploy.sh` de sempre como rollback, deixa **uma** variável para a migração.
- **Bookworm, não trixie, e nunca a tag flutuante.** O chromium do bookworm depende de `libasound2`, nome anterior à transição `time_t64`; no trixie o pacote é `libasound2t64`, e `python:3.11-slim` já aponta para trixie.
- **Sem versão fixa de apt no Dockerfile**: fixar `chromium=154.0.8037.92-1~deb12u1` daria reprodutibilidade por algumas semanas e depois um build quebrado, porque o Debian retira a versão antiga do pool na correção seguinte. A reprodutibilidade aqui vem da tag + `pull_policy: never`: o container só troca de navegador quando alguém reconstrói de propósito.
- **Verificado no servidor, não suposto**: a imagem foi construída no ZimaOS e, num container descartável, `obter_caminho_chromedriver()` devolveu `/usr/bin/chromedriver` (o ramo do SISTEMA, não o `webdriver_manager`), `_primeiro_executavel()` devolveu `/usr/bin/chromium` com `binary_location` definido, o pin resolveu `selenium 4.46.0`, e o Selenium subiu o navegador, carregou a tela de login real do OTRS e encontrou o `#User` — o seletor exato que `_fazer_login()` usa.
- **`docker build` não funciona no ZimaOS**: o plugin `docker-buildx` existe em `/usr/lib/docker/cli-plugins/` mas o CLI não o encontra, e o config padrão `/DATA/.docker` não é gravável pelo usuário. O caminho que funciona está na mensagem de erro do `deploy.sh`, para ninguém redescobrir isso sob pressão.
- Seis mutações nos invariantes novos, todas vermelhas. Uma derrubou um teste **meu**: eu afirmava `"chromium-driver" in dockerfile`, e a palavra aparece nos comentários — passava verde com a linha de instalação removida. Passou a extrair a lista de pacotes do `apt-get install`. É a mesma classe de cegueira do teste anterior, que afirmava a palavra "obra" em vez da data.

## [1.51.0] — 2026-10-09 — reabrir o que falhou, em vez de redigitar

### Adicionado
- **Agendamento que falhou pode voltar para a fila pela própria aba Agendados**, em "Agendamentos encerrados": **Abrir agora** ou **Reagendar**. Antes a única ação disponível era *Dispensar*, e refazer o chamado significava redigitar o formulário inteiro — com os dados já no banco e os anexos já no servidor. Nasceu do **#124**: falhou em 06/10 sem criar nada, a obra era em 09/10, e a saída foi digitar tudo de novo na véspera.
- **Rota `POST /agendamentos/{id}/reabrir`.** Sem `executar_em` é "abrir agora"; com ele é remarcação, e vale a mesma regra do `PUT` — precisa ser futura.

### Mudança de comportamento em produção
- **Um agendamento em `erro` deixou de ser estado terminal.** Ele pode voltar para `pendente` e ser executado de novo. A proteção contra chamado duplicado continua sendo a de sempre (`reivindicar_agendamento()`), mais o guard novo abaixo.

### Notas técnicas
- **O risco inteiro da funcionalidade é um só, e tem guard próprio: reabrir NUNCA alcança um agendamento que já tem `chamado_pai`.** Erro que aconteceu *depois* de o pai nascer no OTRS deixa esse campo preenchido; devolver para a fila faria o executor reivindicar de novo e abrir um **segundo pai** para a mesma solicitação, e chamado duplicado não tem desfazer. O comentário de `AG_STATUS_CANCELAVEIS` já tinha descrito exatamente este perigo na v1.49 — a funcionalidade só precisou respeitá-lo.
- A recusa é **condição do próprio `UPDATE`** (`AND (chamado_pai IS NULL OR chamado_pai = '')`), não um `if` lido antes: entre a leitura e a escrita o executor pode ter mexido na linha. É a mesma estratégia atômica de `reivindicar_agendamento()`. O `OR chamado_pai = ''` não é zelo: sem ele a string vazia passaria pela checagem de `NULL` e o guard teria um buraco silencioso — há teste para isso.
- `AG_STATUS_REABRIVEIS` é tupla **própria**, pelo mesmo motivo que `AG_STATUS_CANCELAVEIS`: alargar `AG_STATUS_EDITAVEIS` alcançaria `remarcar` e `antecipar`, que é o caminho perigoso.
- **Reabrir não perde os anexos.** `_remover_anexos_agendamento()` só roda no sucesso e no cancelamento, e `agendamentos_anexos/` não é varrido pelas 24h de `temp_uploads/` — a foto da localização sobrevive ao erro. Há teste conferindo que os arquivos continuam em disco depois da reabertura.
- **Não zera `tentativas` nem limpa `ultimo_erro`**: os dois são o histórico da tentativa anterior, e `_finalizar_agendamento()` sobrescreve ambos na próxima. Zerar esconderia que aquele agendamento já falhou antes.
- **O seletor de "Reagendar" nasce com a hora ORIGINAL, que quase sempre já passou, e a API recusa data passada.** É deliberado nos dois lados: mostra ao operador quando *era* para ter rodado, e o obriga a escolher a hora nova em vez de a execução disparar sem ele perceber que pediu isso. Quem quer imediato usa "Abrir agora", e a mensagem do 422 diz isso.
- Reabrir **apaga o alerta de "chamado não aberto" na hora**, porque ele é derivado do banco. Até aqui as únicas saídas eram dispensar (perdendo o registro da intenção) ou esperar.
- A decisão "pode reabrir?" vive em `agendados-dados.js` (`motivoParaNaoReabrir`), não dentro do `.jsx`: é lógica, e lógica no componente só se prova clicando. A tela nunca é a autoridade — ela evita um 409 garantido e explica o porquê; quem recusa é o `UPDATE`.
- Oito mutações no fonte, todas vermelhas, arquivos restaurados por sha256. Front: 212 → **221 testes**.

## [1.50.3] — 2026-10-08 — o alarme calava justamente na véspera da obra

### Corrigido
- **Agendamento que falhou parava de alarmar 24h depois, mesmo com a obra ainda por vir.** O `/saude` contava só o que falhou dentro de `OTRS_AG_ERRO_JANELA_H` (24h), e a janela existe por um bom motivo: é ela que apaga o alarme sozinho, para um 503 não ficar preso por causa de um chamado do mês passado. Só que ela media a coisa errada — a **idade da falha** em vez do **prazo que resta**. Caso real, o agendamento **#124**: falhou em 06/10 às 09:31 (Belo Horizonte, obra marcada para **09/10**), o alerta apagou no dia 07 e **nada avisou no dia 08**, a véspera. O sistema ficou mais calado quanto mais perto a obra chegava, que é o oposto do que um alarme deve fazer. Agora são **dois critérios em OR**: falhou nas últimas 24h **ou** a obra ainda não ocorreu.

### Mudança de comportamento em produção
- **Agendamentos com erro que hoje estão silenciosos podem voltar a acender o `/saude`.** Qualquer falha ainda sem chamado cuja obra esteja no futuro passa a pesar, independentemente de quando falhou — inclusive as que já estão no banco. Resolvê-las (abrir o chamado à mão, ou **Dispensar** na aba Agendados) apaga o alerta na hora, como já apagava.
- **Nenhum alarme passa a ficar aceso para sempre.** Obra que já aconteceu continua regida pela janela de 24h e cala depois dela: não há mais chamado a abrir, e abrir um agora só geraria trabalho inútil na fila da equipe.

### Notas técnicas
- **Data de obra ilegível NÃO entra pelo segundo critério**, e isso diverge de propósito do `agendamentos_a_executar()`. Lá o desempate é *executar*, porque é ação única e foi o que o operador pediu ao agendar; aqui o custo do engano é oposto — um 503 que nunca se apaga é como um monitor deixa de ser lido. Sem data legível vale só a janela.
- O corte é o **fim** do dia da obra, não o começo (`_fim_do_dia_obra()`, o mesmo helper que o executor já usava): às 7h da manhã do dia da obra ainda dá tempo de abrir o chamado, e é justamente quando o aviso mais vale. Há teste nas duas bordas — obra hoje ainda é notícia, obra de ontem não.
- O segundo critério filtra em **Python, não em SQL**: `data_obra` é texto `DD/MM/YYYY`, e compará-lo no SQLite exigiria fatiar a string em três pedaços e remontar, que quebra calado no registro malformado. `erro` é estado terminal e raro (6 de 148 em produção), então ler as linhas e filtrar fora do banco não custa nada.
- **A mensagem do alerta deixou de afirmar "nas últimas 24h"**, que virou mentira em metade dos casos — e alerta que mente é pior que alerta nenhum, porque quem lê descarta o aviso achando que é de outro dia. Ela passou a trazer também a **data da obra**, que é o prazo: "falhou" sem a data não diz se há três dias para resolver ou se já passou. O `criterio` entrou no corpo do `/saude` pelo mesmo motivo.
- O template do Kuma **não** mudou: ele já dizia "execução falhou: o chamado NÃO foi aberto" sem citar prazo. Causa nova exigiria atualizá-lo; esta é a mesma causa com o critério corrigido.
- Sete mutações no fonte, todas vermelhas, arquivos restaurados por sha256. Uma delas derrubou um teste **meu**: eu afirmava que a palavra "obra" aparecia na mensagem, e ela já aparece em "ou obra ainda por vir" — o teste passava com a data removida. Passou a afirmar a data.
- Vai junto, sem relação com o alerta: **o parser de Markdown do CHANGELOG saiu do `Changelog.jsx`** para `changelog-markdown.js` e ganhou 26 testes (front: 186 → 212). Era o único código do front que interpreta este arquivo e não tinha teste nenhum. Zero mudança no que a tela desenha, provado comparando o HTML das duas implementações sobre o `CHANGELOG.md` real.

## [1.50.2] — 2026-08-28 — a data apagada e o import que ninguém pegava

### Corrigido
- **Apagar a data da obra fazia o chamado nascer sem data.** O campo é um `<input type="date">` sem `required`, e `validarDetalhado` não o cobra — dá para limpar e enviar. Vazio ele não sumia do chamado: virava nada no meio do assunto (`"Troca de Postes  - Patos de Minas"`, sem data e com espaço duplo) e um `data_obra` vazio no corpo. É justamente a data pela qual a equipe reconhece o chamado na fila. Agora a data vazia **repõe a de hoje**, que é como o campo nasce — recusar o envio cobraria do operador digitar o que o formulário já supunha.
- **O mesmo tipo de serviço gerava assunto com duas grafias.** O ramo do WhatsApp montava o texto à mão com `"Troca de postes"` (p minúsculo) enquanto o rótulo do MESMO tipo é `"Troca de Postes"`. Os chamados nasciam com uma convenção ou outra conforme o caminho — nos logs, 14 de um jeito e 6 do outro. O molde agora existe **uma vez** e sai de `perfil.rotulo`.

### Adicionado
- **`eslint` no front (regra `no-undef`), rodando no CI antes dos testes.** Fecha um buraco comprovado: tirar um import **nomeado** deixando a chamada no corpo passa nos 186 testes **e** no `npm run build`, gera bundle, sobe no deploy, e só estoura como `ReferenceError` em runtime — no clique de "Iniciar Automação", ou seja, na hora de abrir o chamado. O build é empacotador, não verificador: pega sintaxe de JSX, não binding faltando. E nenhum teste importa `.jsx`, então a fiação entre componente e módulo extraído não tinha rede nenhuma. É o papel que o `pyflakes` já fazia no Python, pelo mesmo motivo e na mesma posição.

### Notas técnicas
- `dataDoChamado(dataObra, hoje)` recebe o hoje de FORA em vez de ler o relógio, para a regra se provar sem depender do dia em que o teste roda. O componente resolve a data **uma vez** e passa a mesma para o assunto e para o corpo: se cada um resolvesse a sua, a tela mostraria um dia e o `data_obra` levaria outro.
- Os dois guardas de `assuntoSugerido` passaram a decidir apenas **se** sugerem; o molde do texto ficou sozinho no fim. Dois moldes iguais lado a lado foi o que produziu a divergência de grafia — e voltariam a divergir.
- O lint acusa `__VERSAO_BUILD__` se ele não for declarado: é injetado pelo Vite via `define`, e por isso está como global de leitura no `eslint.config.js`. A regra **não** pega componente indefinido usado como `<Foo />` — isso exigiria o `eslint-plugin-react`; o alvo aqui é a chamada de função, que é o caso do defeito comprovado.

## [1.50.1] — 2026-08-28 — o número do chamado tem 16 dígitos, não 13

### Corrigido
- **`TAMANHO_NUMERO_CHAMADO` estava errado e fazia TODO chamado sair com um WARNING falso.** A v1.50.0 introduziu a preferência pela sequência "do tamanho do OTRS" ao ler o número do aviso de criação — com o tamanho fixado em 13, número que entrou por afirmação e não por medição. Os chamados desta instalação têm **16 dígitos** (AAAAMMDD + 8 do sequencial), e os 132 do histórico de produção confirmam, sem exceção. O efeito prático apareceu no primeiro chamado criado depois do deploy: `⚠️ Número de chamado com tamanho fora do esperado (13 dígitos): usando '2026082862000046' (16 dígitos)`. A extração acertava o número — só o alarme mentia, em toda execução. Alarme que toca sempre deixa de ser lido, que é como um aviso de verdade se perde.

### Notas técnicas
- Há agora um teste fixado no **texto real** que o OTRS devolve (`Chamado "2026082862000046" criado!`, copiado do log de produção) exigindo que ele passe **sem gerar registro nenhum de aviso** — o alarme espúrio não volta calado.

## [1.50.0] — 2026-08-28 — o que falhava calado passou a falhar alto

Rodada de auditoria em seis etapas, cada uma commitada e verificada por mutação antes da seguinte. A suíte foi de **396 para 602 casos** no Python e de **49 para 87** no front; `core/robo.py` saiu de 3 testes para 100.

### Corrigido
- **Campo do chamado escolhido por POSIÇÃO no dropdown.** A regra de "texto contido" do `_JS_SELECIONAR_OPTION` é a única que pode casar mais de uma opção, e nesse caso ficava com a primeira — o critério que o módulo inteiro existe para não usar. E `CONTRATO_BUSCA = "dso"` é pedaço de palavra: o CONTRATO **sempre** caía nessa regra. Contrato errado é erro de faturamento, descoberto semanas depois. Agora os cinco campos do **pai** (fila, serviço, tipo, SLA, contrato) abortam com `ItemAmbiguo` nomeando as candidatas — parar ali não custa nada, porque nada foi criado. Os três do **filho** seguem com a primeira, mas gritam no `log_status`, que o operador vê: abortar ali deixaria pai órfão.
- **Número de chamado inventado.** `"".join(re.findall(r"\d+", texto))` concatenava todas as sequências de dígitos: em *"Chamado 2026081700123 criado em 17/08"* saía `20260817001231708`, número que não existe, que passava em todas as checagens e ia para o histórico e para o WhatsApp do supervisor. O filho, que não tinha rede nenhuma, ganhou a mesma que o pai já tinha.
- **`/saude` podia devolver 500 SEM CORPO.** `uso_do_disco()` e `listar_agendamentos()` estavam fora de `try`, enquanto as outras cinco consultas tinham. A única rota que existe para explicar o problema morria sem explicar — e o Kuma só repassa "status code".
- **O alarme de "chamado sem aviso" tinha ponto cego.** `registrar_notificacao` só era chamado dentro do laço de destinatários; sem destinatário, ou falhando antes do laço, o chamado ficava sem linha nenhuma — e o alarme é uma pergunta ao banco, então não enxergava.
- **Sucesso gravado podia virar erro.** O caminho de sucesso grava `AG_EXECUTADO` e só depois limpa anexos e avisa; qualquer exceção dali em diante caía no `except` externo e reescrevia como `AG_ERRO`. Um par de chamados criado com sucesso constava como falha, acendia o 503 e convidava a executar de novo.
- **A trava de automação era solta por qualquer um.** Bastava uma execução passar dos 15 minutos para o dono seguinte assumir e o `finally` do primeiro derrubá-la — dois Chromes na mesma sessão do OTRS.
- **A falha ao gravar o `.bak` era engolida.** A única cópia de recuperação envelhecia calada; agora o aviso sobe até a tela, sem bloquear a gravação.
- **`AG_ORIGEM_AGENDADO` era constante morta**, e por isso o teste dela passaria com qualquer valor.

### Mudança de comportamento em produção
- **Um chamado pode deixar de ser criado onde hoje é criado**: se um campo do chamado **pai** (fila, serviço, tipo, SLA, contrato) casar por texto contido em mais de uma opção, o robô agora **para** com `ItemAmbiguo` em vez de seguir com a primeira. Ali parar não custa nada — nada foi criado ainda —, e a mensagem nomeia as candidatas para o operador corrigir o valor buscado. É a mesma escolha já feita para regional sem fila mapeada. Nos campos do chamado **filho** a política é a oposta e deliberada: o pai já existe, abortar deixaria pai órfão, então o robô segue com a primeira e **grita no `log_status`**, que aparece na tela de quem acompanha.
- **Nenhum chamado passa a ser criado onde hoje não é.** Filho criado com número ilegível continua terminando como **sucesso**: o aviso de criação está na tela, o filho existe no OTRS, e virar erro faria o executor gravar "falhou após criar o pai" e convidaria alguém a executar de novo — abrindo um segundo par de chamados de verdade. O que faltava era o operador **saber**, e agora isso vai para a tela.

### Notas técnicas
- **Regra de ouro da rodada: "passou" não é evidência — só a mutação é.** Cada correção foi verificada desfazendo-a e conferindo que o teste falha, com o arquivo de produção restaurado por sha256. Isso pegou um teste que casava com o próprio comentário, um detector cego para a forma mais fácil de escrever a causa nova, e um comentário que afirmava guardar a ordem de um spread sem guardar.
- **O JS de seleção é testado de verdade**, executando o `_JS_SELECIONAR_OPTION` real no Node contra um `<select>` de mentira — não uma paráfrase em Python, que não pegaria mutação no fonte.
- `extrair_numero_chamado()` lê **uma** sequência de dígitos, nunca a colagem de várias, e prefere a de `TAMANHO_NUMERO_CHAMADO` (16, o formato do OTRS). Uma sequência longa de outro tamanho passa **com aviso** — recusá-la perderia um chamado que já existe —, mas algarismo solto (data, hora) nunca vira número de chamado.
- `_numero_do_texto_do_aviso()` é a segunda fonte que o pai já tinha, agora compartilhada com o filho. Nunca levanta: é chamada com o chamado já criado.
- `ItemAmbiguo` é subclasse de `ItemNaoEncontrado` de propósito — todo tratador que já existe continua valendo — e, como a mãe, fica fora dos tipos que o `retry` repete: o dropdown não perde a segunda opção na tentativa seguinte.
- A etapa da ambiguidade acrescentou **23 testes** (o `test_robo.py` foi de 100 para 123, fechando a rodada em 3 → 123), incluindo a ambiguidade rodada no `_JS_SELECIONAR_OPTION` **real** sob Node. Nove reversões pontuais, todas vermelhas.
- **Sete cruzamentos de configuração ganharam teste** (`tests/test_coerencia_config.py`): pares que precisam casar e ninguém verificava, como as causas de 503 × os bullets do template do Kuma, e `cidades.json` × os mapas de fila. Rodam em milissegundos e trazem para o CI o erro que só apareceria no OTRS.
- **A exceção do `os.makedirs(LOG_DIR)` no import ficou registrada** no `CLAUDE.md` em vez de "corrigida": mover para `configurar_logging()` trocaria um `mkdir -p` idempotente por uma ordem implícita que a própria suíte quebraria. Regra com exceção não declarada vira regra em que ninguém confia.

## [1.49.1] — 2026-08-26 — a fila do filho é conferida antes de o pai existir

### Corrigido
- **Regional sem fila ROT deixava chamado pai órfão no OTRS.** A regional "São Paulo" está no `cidades.json` com 4 cidades da Sempre e não existe em `FILA_ROT_POR_REGIONAL`. O robô abria o chamado **pai**, seguia até a seção I, descobria que não havia fila e abortava — deixando um chamado de verdade, aberto, sem filho e sem ninguém para fechá-lo além de um humano. A causa era uma assimetria: `FILA_POR_EMPRESA` já era conferida cedo, na seção C, antes de qualquer submit; a da regional só depois do `#submitRichText` que cria o pai. As duas são consulta a dicionário sobre dados que já estão em mãos — nenhuma precisa do navegador —, então não havia razão para uma esperar. Agora a mesma falha **não custa nada**, porque nada foi criado.
- A mensagem de erro deixou de dizer "O chamado pai já foi criado" e passou a dizer "Nada foi criado no OTRS", que virou verdade.

### Notas técnicas
- **A divergência de DADOS continua aberta** e precisa de decisão humana: mapear a fila ROT que atende Barueri, Cotia, Maravilhas e São Paulo, ou removê-las do `cidades.json` se foram cadastradas por engano (três ficam fora de Minas, onde o sistema opera). Até lá, chamado dessas cidades falha limpo.
- **Teste de dados que não fica vermelho para sempre**: `test_toda_regional_cadastrada_tem_fila_rot` não exige zero divergências — exige que a divergência seja **exatamente a conhecida**. Assim falha na hora se aparecer regional nova sem fila, e falha também quando "São Paulo" for resolvida, lembrando de tirá-la da lista. Alarme a que as pessoas se acostumam deixa de ser alarme.
- **Teste de ordem no fonte**, e não de comportamento: provar isso pelo comportamento exigiria dirigir o `executar()` inteiro com driver falso, e o que precisa ser protegido é a **posição** da checagem. `test_robo.py` foi de 3 para 5 testes.
- Também nesta versão, fora do escopo acima: a suíte estava **vermelha** havia dias porque os fixtures fixavam a data da obra em "20/08/2026" e ela passou. Pior que as duas falhas, um terceiro teste continuou verde e parou de testar — passou a medir atraso ZERO. Corrigido com `obra_futura()` no `conftest.py`, aplicado só onde a data alimenta a decisão "a obra já passou?".

## [1.49.0] — 2026-08-17 — reconhecer chamado avisado por fora

### Adicionado
- **O administrador pode tirar do alerta um chamado que já foi comunicado por fora.** Botão "Marcar como avisado", no próprio aviso vermelho do topo. Nasceu de um caso real: em 17/08 o `evolution-go` estava fora desde a queda de energia do dia anterior, o executor criou o chamado 2026081762000291 (Patos de Minas) às 06:02 sem conseguir avisar ninguém, e o supervisor acabou avisado por telefone — mas o painel seguia vermelho, sem nada a fazer além de esperar a janela de 24h passar. **Alarme a que as pessoas se acostumam deixa de ser alarme**, e era para lá que isso caminhava.

### Corrigido
Rodada de auditoria em quatro frentes (backend/arquitetura, RPA/Selenium, frontend, QA), começada em 13/08 sobre a v1.48.2 e continuada em 15/08. Na época ficou **sem bump de versão de propósito** — eram correções, não versão nova — e foi esta a v1.49.0 que acabou levando tudo a produção.

- **Path traversal na rota da SPA** (`web_server.py`): `..`/`%2e%2e` na URL podia escapar de `web/dist/` e ler qualquer arquivo legível pelo processo, inclusive o `.env` com as credenciais do OTRS. Contido com `realpath` + checagem de que o resultado continua dentro do diretório do bundle.
- **Corrida no contador de tentativas de login** (`core/usuarios.py`): duas requisições concorrentes com senha errada liam o mesmo valor de `tentativas` e uma escrita perdia o incremento da outra, alargando a janela de força bruta. Passou a incrementar em SQL, atômico.
- **Agendamento podia ficar preso em "executando" para sempre** (`core/executor.py`): uma exceção entre reivindicar o agendamento e abrir o navegador escapava sem tratamento, travando o registro (só um restart destravava) e abortando o processamento dos demais agendamentos da mesma rodada.
- **Processo do Chrome/chromedriver virava zumbi** (`core/robo.py`) quando a configuração de timeout falhava logo após abrir o navegador — a exceção subia antes de `self.driver` ser atribuído, e ninguém mais tinha a referência para encerrar o processo.
- **O painel de execução travava em erro para sempre** (`PainelExecucao.jsx`): um único soluço de rede no polling parava de tentar de novo e trocava a tela por um card de falha permanente, mesmo com o robô ainda rodando em background.
- **Upload de múltiplos anexos descartava os que já tinham subido** (`Formulario.jsx`) quando um deles falhava — arriscando duplicar anexo no reenvio.
- Mais 9 correções pontuais: leak de conexão SQLite se a criação/migração de tabela falhar (`core/banco.py`, `core/usuarios.py`), `.env` e o lockout do painel truncados por um crash no meio da escrita (`core/config.py`, `core/seguranca.py`), `AttributeError` num campo `None` explícito (`core/validacao.py`), timeout de login caindo no erro genérico em vez da mensagem específica (`core/robo.py`), uma falha isolada num agendamento não abortar mais o ciclo inteiro do executor (`core/executor.py`), quantidade de postes vazia não validada (`tipos-servico.js`), e um re-render desnecessário na lista de agendados (`Agendados.jsx`).

### Notas técnicas
- **O alerta é DERIVADO do banco, não um sinalizador** — `chamados_sem_aviso()` pergunta "há chamado recente cujas tentativas falharam todas?" (`GROUP BY chamado HAVING ok = 0`). Não existe estado para alguém desligar, então a única forma honesta de apagá-lo é a mesma que o apagaria sozinho: passar a existir um aviso bem-sucedido. É o que `reconhecer_chamado_sem_aviso()` grava.
- **Acrescenta, nunca reescreve.** As tentativas que falharam continuam no histórico, com o erro que as causou, ao lado de quem atestou a resolução. Apagá-las deixaria só a segunda metade da história para quem investigasse depois.
- **Coluna `manual` nova** (por `ALTER TABLE` condicional, via `_COLUNAS_NOTIFICACOES`): `sucesso = 1` é o que apaga o alerta, mas sem distinguir manual de automático a auditoria não separaria "o WhatsApp saiu" de "alguém garantiu que o supervisor soube" — e uma fila de reconhecimentos manuais esconderia um Evolution quebrado.
- **Raiz própria `/reconhecimentos`, e não `/notificacoes`.** O portão de admin do `web_server.py` casa pelo PRIMEIRO segmento do caminho; reaproveitar aquela raiz trancaria a aba de Notificações inteira, hoje liberada para qualquer usuário logado. Raiz nova custa uma linha em `PREFIXOS_ADMIN`.
- **Quem recusa é o proxy, não a tela.** O botão só aparece para admin, mas isso é cortesia: `curl` não vê botão. Há teste de que um operador leva 403 e de que `/api/saude/../reconhecimentos` não escapa pela rota livre.
- **O carimbo vai no formato de exibição** (`%d/%m/%Y %H:%M:%S`), igual ao de `registrar_notificacao`. Não é estilo: `chamados_sem_aviso()` lê com `strptime` e descarta em silêncio o que não casar — gravar em ISO faria o reconhecimento parecer ter funcionado com o alerta seguindo aceso. Há teste só para isso.
- 7 testes novos (4 no núcleo, 3 no proxy).
- Da auditoria acima: cada correção revisada por um segundo agente antes de aplicada, sem quebrar as regras de arquitetura do projeto (API não abre navegador, sem Alembic/WAL, dois segredos separados). Mais 2 testes de concorrência real em `tests/test_agendamentos.py` (origem "imediato" da fila; corrida cancelar × reivindicar), sem tocar em código de produção.
- A segunda metade da rodada (15/08) não tem entrada própria aqui; está nos commits `93cd21e` (path traversal no proxy, injeção de chave no `.env`, timing de login), `5409cc6` (laço sem dormir, retry mudo, chromedriver zumbi, CKEditor), `503936b` (saúde derrubando com 500, backup não limpando parcial, alertas engolidos), `a18e9fd` (tela sumindo com data vazia, aviso de cidade apagado, sessão morta em silêncio) e `5052f3d` (guarda de isolamento).

## [1.48.2] — 2026-08-13 — acessibilidade do Formulário e do Histórico

### Corrigido
- **O erro de validação aparecia no topo e o foco ficava no botão, lá embaixo.** Quem clica em "Iniciar Automação" pelo teclado ouvia o alerta, mas não tinha como chegar até ele sem varrer o formulário inteiro de volta. Agora o foco salta para o resumo de erros.
- **Nenhum campo era marcado como inválido.** A lista de problemas dizia "escolha a cidade" e a pessoa tinha que adivinhar qual dos 15 campos era. Agora o campo culpado leva `aria-invalid` e um `aria-describedby` apontando para a linha exata do resumo.
- **Nenhum dos 3 campos obrigatórios se anunciava como tal** — cidade, assunto e localização agora têm `required`.
- **O Histórico não tinha nenhum `<h2>`**: navegar por cabeçalho ia do título da página direto para nada. As três seções (contadores, filtros, tabela) ganharam títulos, dois deles só para leitor de tela.
- **Filtrar e buscar trocavam a tabela em silêncio.** Uma região `aria-live` agora anuncia quantas solicitações sobraram — ou que nenhuma sobrou, que é a informação que mais importa.

### Notas técnicas
- **O foco usa `useEffect`, não `requestAnimationFrame`.** A primeira versão usava rAF e **não funcionava**: ele dispara antes de o React confirmar o DOM, então o `ref` do resumo ainda era `null` e o foco não saía do botão. Só o efeito roda depois do commit. Verificado no navegador, não presumido.
- **Só a validação move o foco**, marcado por um `ref`. Sem essa trava, qualquer mudança na lista de erros roubaria o foco — inclusive um erro de rede chegando enquanto a pessoa digita em outro campo.
- **`validarDetalhado()` devolve `[{campo, mensagem}]`** e `validarFormulario()` virou um `.map()` sobre ela. Manter as duas custou menos que reescrever as chamadas existentes, e há teste garantindo que continuam concordando. O `campo` é o **id do elemento na tela**: se divergir, o `aria-describedby` aponta para o nada e o vínculo se perde em silêncio — por isso existe teste sobre isso.
- 4 testes novos no front (49 no total).

## [1.48.1] — 2026-08-13 — a camada de compatibilidade saiu

### Alterado
- **As 4 sub-abas de Configurações passaram para classes utilitárias**, e com isso a camada de compatibilidade que a v1.47.0 deixou no `estilos.css` pôde ser removida. **Nada muda na tela** — os valores computados são os mesmos, conferidos aba por aba no navegador. O `estilos.css` foi de **365 para 66 linhas**, e a folha entregue de 38,8 para 31,4 KB (7,5 → 6,3 KB comprimida).
- Antes de apagar, varri os 14 componentes procurando qualquer uma das ~40 classes semânticas em `className` estático ou dinâmico: nenhuma restava. Apagar sem essa varredura teria deixado telas sem estilo em silêncio.

### Corrigido
- **Um `className` duplicado no botão "Proteger a senha atual com hash"**, que eu introduzi na v1.47.0 quando o script de troca de emojis inseriu um atributo num elemento que já tinha outro. Em JSX o último vence, então funcionava por acidente. Uma varredura por prop repetida dentro de uma única tag mostrou que era o único caso do projeto.

### Notas técnicas
- **Acessibilidade que não existia**, e que só apareceu ao reescrever os campos: os `<input>` das tabelas de cidades, supervisores e exceções eram **campos mudos** para leitor de tela — nenhum tinha rótulo associado. Agora cada um traz `aria-label` dizendo o que é e de qual linha ("Número de Supervisor Rafael"). Os botões de remover eram um `×` textual, igualmente mudo; agora dizem **o que** removem.
- **`TabelaEditavel` e `BotaoRemover` foram para `ui.jsx`**: a mesma moldura de tabela editável aparecia em três telas, com a mesma marcação copiada. Coluna de rótulo vazio vira `sr-only` — um `<th>` mudo é anunciado como "coluna em branco", o que não ajuda ninguém.
- `autoComplete="new-password"` nos campos de senha nova (OTRS e usuário): sem isso o navegador oferece a senha salva de outro campo.

## [1.48.0] — 2026-08-13 — barras de progresso e os spinners parados

### Corrigido
- **O círculo do "aguardando o executor" ficava estático** no Histórico. Um spinner que não gira lê-se como travado — a tela parecia congelada justo no momento em que mais precisava mostrar que estava viva. Agora gira, no aviso e no botão.

### Adicionado
- **Barra de progresso na consulta de status, com contagem real: "4 de 12".** O robô já contava `(pos/total)` internamente e mandava para o LOG; faltava esse número chegar à tela. O `consultar_status_chamados()` ganhou um callback **aditivo** (`ao_progredir`), o executor carimba num arquivo em `LOG_DIR` e o `GET /status` expõe em `consulta_progresso`.
- **Barra de progresso no painel de execução** — **indeterminada de propósito**. O robô relata passos ("dividindo o artigo"), não percentuais: uma barra que avança sozinha inventaria um número que o sistema não tem. Ela diz "está vivo", que era exatamente o que faltava durante os 2-4 minutos.
- **Os emojis do robô viram ícones na tela.** As mensagens de progresso chegam do backend com emoji (`🎉 Chamado … criado`), e elas também vão para o arquivo de log, onde o emoji ajuda a varrer. Em vez de reescrever dezenas de mensagens no `core/robo.py`, a tela troca o emoji pelo ícone equivalente na hora de exibir — o log continua como está.

### Notas técnicas
- **O progresso só aparece com a consulta VIVA.** A API só devolve `consulta_progresso` quando `consulta_em_andamento` é verdadeiro; um arquivo esquecido depois de uma queda do executor mostraria "12 de 12" com a barra parada para sempre — pior que não mostrar nada, porque parece consulta viva que já morreu. **Esta amarração passou calada na primeira rodada de mutação** e só ganhou teste depois disso.
- **O arquivo de progresso é limpo no `finally`, antes de soltar a trava**: entre uma coisa e outra a tela poderia ler "consulta parada" com 12/12 pendurado.
- **O callback é aditivo** (`ao_progredir=None`): quem chama `consultar_status_chamados()` sem ele se comporta exatamente como antes. O dublê do robô nos testes passou a exercitá-lo, senão o caminho novo ficaria sem cobertura nenhuma.
- 4 testes novos no executor e 1 na API, com **2 mutações confirmadas**.

## [1.47.0] — 2026-08-12 — interface redesenhada (dark/indigo, Tailwind + lucide)

### Alterado
- **Toda a camada visual foi refeita** seguindo o guia de design pedido: fundo `zinc-950`, cartões `zinc-900` com cantos arredondados, destaque em índigo e selos de estado coloridos. **Nenhuma mudança de lógica**: os mesmos estados, os mesmos efeitos, o mesmo payload para a API. Os 45 testes do front e os 359 do backend passaram sem alteração em nenhuma etapa — eles cobrem os módulos `.js`, que não foram tocados.
- **Todos os emojis da interface viraram ícones `lucide-react`.** Duas exceções deliberadas: `<option>` não aceita SVG dentro, então ali o texto vai sozinho; e as setas “→” em texto corrido não são emoji, são pontuação.
- **A interface é dark-only agora.** Havia tema claro por `prefers-color-scheme`, que exigia um segundo jogo completo de cores semânticas e vivia atrás em contraste. Num sistema de operação usado sempre no mesmo lugar, o segundo tema era uma superfície a mais para errar.
- **A sub-navegação de Configurações virou "pílulas"**, não sublinhado como as abas de cima: duas fileiras de abas iguais empilhadas confundem qual delas governa o conteúdo.

### Adicionado
- **`web/src/ui.jsx`** — cartão, botão, selo, aviso, tabela e campos. Sem isto as mesmas oito classes de um `<input>` apareceriam em cada um dos ~40 campos da interface, e mudar a cor de foco viraria caça a ocorrências.
- **Tailwind v4 como plugin do Vite.** Os protótipos usavam `cdn.tailwindcss.com`, que serve para rascunho e não para isto: baixa o Tailwind inteiro em tempo de execução, depende de internet — coisa que um sistema self-hosted não pode assumir — e não faz *purge*. O plugin varre o JSX e gera só as classes usadas.

### Notas técnicas
- **A cor passou a carregar informação, não só decoração.** Os status de agendamento e a coluna "Avisado?" do Histórico eram emoji dentro de string; viraram selos com tom semântico. O vermelho de "nenhum destinatário avisado" é exatamente o caso que virou alarme de saúde na v1.46.0 — agora ele se lê de relance na tabela, não só no Telegram.
- **As 4 sub-abas de Configurações seguem com classes semânticas** (`.cartao`, `.campo`, `.aviso`), mas a folha foi **repintada com os tokens do Tailwind**: mesmo `zinc-900`, mesmo raio, mesmo foco índigo — conferido pelos valores computados no navegador, não a olho. Não troquei os `className` por utilitários porque o CSS antigo estiliza os **filhos** por seletor de descendente (`.campo label`, `.campo input`): mexer só na classe do pai deixaria todo label e todo input daquelas telas sem estilo nenhum. Converter direito exige tocar em cada elemento dos quatro arquivos, e isso fica para uma passada separada — visualmente já não há diferença.
- **O Changelog estiliza por seletor de descendente** (`[&_h2]:…`) porque `renderizar()` converte o markdown em elementos **sem classe**; escrever classe em cada tag obrigaria a passar um mapa de estilos por toda a função de conversão.
- **Bundle**: 252 → 281 KB (77 → 86 KB comprimido). O `lucide-react` entra por *tree-shaking* — só os ~35 ícones usados. A folha de estilo cresceu de 7,3 para 37,6 KB (2,1 → 7,3 KB comprimido) e encolhe quando a camada de compatibilidade sair.
- Convertido em cinco etapas, cada uma commitada funcionando e verificada no navegador. O CSS antigo permaneceu no arquivo durante a transição de propósito: apagá-lo antes da hora deixaria metade da interface sem estilo nenhum, o que é bem pior que "metade com o visual antigo".

## [1.46.0] — 2026-08-12 — chamado criado e ninguém avisado vira alarme

### Adicionado
- **"Chamado criado e nenhum supervisor avisado" agora é problema de saúde** — entra em `problemas`, o `/api/saude` responde **503**, o Uptime Kuma alarma e o Telegram chega. Era o último ponto cego do fluxo: a execução **deu certo**, então nenhum alarme existente olhava para o caso, e a informação ficava só no log.
- **Aconteceu de verdade em 11/08/2026, com Nova Ponte**: o chamado foi criado, o operador marcou "avisar o supervisor", e o WhatsApp falhou para os **dois** destinatários porque o Postgres da Evolution estava com o pool esgotado. O supervisor não soube da obra. A descoberta veio por acaso, dias depois — e só porque alguém foi olhar.
- **Alerta por WhatsApp também**, com a ressalva registrada no código: ele usa o mesmo canal que acabou de falhar. Quando a causa é a Evolution fora do ar, esta mensagem também não sai, e quem salva é o Telegram — que chega pelo 503 e não depende do WhatsApp. Ainda vale tentar: quando a falha é o **número** de um supervisor, a Evolution está sã e o aviso chega em quem pode corrigir.

### Notas técnicas
- **O recorte é "NINGUÉM avisado", não "houve alguma falha".** Quando um número falha e os outros recebem, alguém soube da obra — e a tela do Histórico já mostra isso por destinatário desde a v1.26.0. Alarmar ali seria ruído, e alarme ruidoso é alarme ignorado.
- **Os dados já existiam.** `notificacoes_enviadas` grava `sucesso=0` com o erro por destinatário desde a v1.26.0. Não faltava informação — faltava alguém olhar.
- **A janela é de 24h** (`OTRS_WHATS_SEM_AVISO_JANELA_H`), pela mesma razão de `AG_ERRO_JANELA_H`: o alarme se apaga sozinho. Um 503 preso por causa de um envio do mês passado é como um monitor deixa de ser lido.
- **Carimbo ilegível não vira alarme.** Um registro corrompido não pode acender um 503 que ninguém consegue apagar — na dúvida, não alarma. A janela é filtrada em Python porque `enviado_em` é gravado no formato de exibição, e comparar como texto daria errado ("31/07" > "04/08").
- **Cooldown próprio (`sem_aviso`), separado do de execução**: um motivo não pode calar o outro — é a mesma lição do spam de 130 mensagens da v1.39.0.
- 9 testes novos e **5 mutações confirmadas**: alarmar quando alguém recebeu, ignorar a janela, aceitar carimbo ilegível, sumir do `/saude`, e usar a chave de cooldown errada.

## [1.45.1] — 2026-08-12 — a data no WhatsApp agora diz QUE data é

### Corrigido
- **Na notificação, a mensagem do WhatsApp dizia só `Data: 25/08/2026`** — e sozinha, sem o contexto do formulário, essa linha se lê como data de obra. O supervisor podia mobilizar equipe para um dia que é, na verdade, o **limite para responder**. No corpo do chamado o rótulo já era explícito; era a mensagem que ficava ambígua.
- Cada tipo passa a ter rótulo próprio: **`Prazo para responder:`** na notificação, **`Data do mutirão:`** no mutirão. A troca de postes **continua com `Data:`**, exatamente como sempre — é o que os supervisores leem há meses, e mexer nela sem motivo é ruído para quem já sabe o que esperar. Há teste garantindo justamente isso.

### Notas técnicas
- Rótulo do WhatsApp é campo SEPARADO do rótulo do corpo do chamado (`rotulo_data_whats` × `rotulo_data`): o corpo tem espaço para ser formal ("Data máxima para responder a notificação"), a mensagem não.

## [1.45.0] — 2026-08-12 — aba Notificações e Mutirões

### Adicionado
- **Aba "📋 Notificações e Mutirões"**, com dois tipos de serviço que abrem chamado num destino próprio do OTRS. O tipo é escolha única — marcar um desmarca o outro, porque os dois levam a campos diferentes e marcar ambos não teria significado.
- **Notificação**: a data vira *"Data máxima para responder a notificação"*, sem horário e sem quantidade de postes. **O chamado é criado na hora, sem agendamento** — a data é um prazo a cumprir, e adiar a abertura consumiria justamente esse prazo. A tela nem oferece o campo de agendar.
- **Mutirão**: a data vira *"Data do mutirão"*, mantém o horário, sem quantidade de postes, e continua agendável com o padrão D-1 editável.
- Nos dois, saem os rádios *Grupo WhatsApp / E-mail* (não existe o caso "colar o assunto do e-mail" aqui, então o assunto é sempre sugerido). Assunto, detalhes, localização, anexos, o aviso por WhatsApp e o acompanhamento da execução seguem idênticos.

### Alterado
- **A aba "Formulário" agora se chama "Troca de Postes"**, e nada nela mudou. Agendados e Histórico continuam cuidando dos três fluxos, sem tela nova para nenhum.

### Destinos no OTRS
Os três fluxos compartilham fila (por empresa no pai, por regional no filho), tipo "Interno" e contrato. Só mudam **serviço e SLA**:

| Tipo | Serviço do pai | SLA do pai | Serviço do filho | SLA do filho |
|---|---|---|---|---|
| Troca de postes | Troca de Poste(s) — varia por empresa | 5 dias | Acompanhamento de Manutenção de Postes | 5 dias |
| Notificação | Regularização de rede | **30 dias** | Exploração em Campo | 5 dias |
| Mutirão | Regularização de rede | **30 dias** | Exploração em Campo | 5 dias |

### Notas técnicas
- **Tipo vazio significa troca de postes, e isso é o centro da mudança.** São os 87 registros já em produção, e **nenhum foi migrado**: `perfil_do_chamado(None, ...)` devolve exatamente o destino de antes, e há teste provando que o corpo do chamado sem tipo é idêntico byte a byte ao da troca de postes. Mas tipo **desconhecido** é recusado na validação em vez de cair no padrão — mandar para a fila errada calado é o mesmo defeito que "São Paulo" causava no mapa de regionais.
- **O que varia virou um mapa (`PERFIL_POR_TIPO`), não `if`s dentro do `executar()`** — que tem 300 linhas e é o caminho que abre chamado real. Acrescentar um tipo novo passa a ser uma entrada no mapa.
- **`montar_corpo_do_chamado()` saiu do `executar()` como função pura.** É a única parte do texto que varia entre os fluxos, e assim se prova sem abrir navegador. Campo que o tipo não tem **some da lista** em vez de sair vazio: "Quantidade de Postes: " sem valor passaria por informação faltando, não por campo inexistente. A mensagem do WhatsApp segue o mesmo perfil, pelo mesmo motivo.
- **`core/tipos_servico.py` existe por causa de um ciclo de import**: `robo.py` já importa `validacao.py`, então qualquer constante que os dois precisem conhecer tem que morar fora dos dois. A primeira versão desta mudança não subia.
- **Um componente parametrizado, não dois.** `Formulario.jsx` recebe `tiposOferecidos`: vazio = aba Troca de Postes, exatamente como antes. 80% do formulário é igual, e uma cópia significaria corrigir cada bug em dois lugares — com o segundo sempre esquecido. A lógica de "quais campos este tipo tem" mora em `web/src/tipos-servico.js`, testada em Node puro.
- 17 testes novos no núcleo e 12 no front, com **5 mutações confirmadas**: tipo desconhecido caindo no padrão, SLA do pai voltando a 5 dias, serviço do filho voltando ao antigo, notificação ganhando quantidade de postes, e a troca de postes perdendo o serviço por empresa.
- Verificado na tela, tipo a tipo: rótulo da data, presença de horário, de quantidade, dos rádios de origem e do bloco de agendamento — e o payload que sai para a API, com os campos do tipo anterior neutralizados na troca.

## [1.44.1] — 2026-08-12 — o Histórico não percebia a consulta automática

### Corrigido
- **A aba Histórico carregava `verificado_em` uma vez e nunca mais.** Quando o executor consultava sozinho — que agora acontece cinco vezes por dia — a tela seguia mostrando o carimbo antigo até alguém recarregar a página ou clicar em "Atualizar agora". Pego na primeira hora de uso da v1.44.0: a consulta automática das 10h rodou às 10:00:10 e terminou 10:01:17, e a tela continuou exibindo 09:59:40.
- **E o jeito de errar era o pior possível**: o `(há N min)` é recalculado a cada render, e o cabeçalho re-renderiza de 30 em 30 segundos por causa do `/saude`. Então o **relógio andava e o dado não** — a tela passava por informação viva enquanto estava congelada. Melhor não mostrar nada do que mostrar isso.
- Agora a aba sonda `GET /status` a cada 30s e **só recarrega a tabela inteira quando `verificado_em` muda de fato**: `/status` é uma requisição pequena e `carregarHistoricoInteiro()` traz o histórico completo em lotes. Sondar o barato, agir só quando muda.

## [1.44.0] — 2026-08-12 — o "Atualizar agora" que às vezes não ia, e horários comerciais

### Corrigido
- **O clique em "Atualizar agora" parecia não pegar, e clicar de novo custava caro.** A espera tem duas fases — o pedido na fila (até 15s) e a consulta rodando (45-63s, medido) — e a tela enxergava só a primeira. O pedido é consumido no INÍCIO da consulta, então em ~15s o aviso sumia da tela e o botão voltava a funcionar, com a consulta ainda em curso por mais quase um minuto. Sem ver mudança nenhuma, o operador concluía que o clique não pegou e clicava de novo — e cada clique é uma sessão inteira do OTRS. Os logs de produção mostram **seis pedidos em 25 minutos**, dois deles começando exatamente 15 segundos depois de a consulta anterior terminar (15s é o ciclo do executor), que é a assinatura desse duplo clique.
- **Agora existe um segundo sinal, `consulta_em_andamento`**, tirado da trava de automação e filtrado por quem a segura: criar chamado não acende "consultando status", porque são esperas de duração bem diferente. O botão fica travado e vira "⏳ Consultando…" durante as duas fases, e o aviso diz em qual delas está.
- **Pedido manual engolido quando a trava estava ocupada.** `_consumir_pedido_de_status()` era chamado *antes* de tentar a trava: se ela estivesse com uma criação de chamado, o ciclo desistia e o pedido já tinha sido apagado. O clique sumia em silêncio e a próxima consulta só viria no horário automático. Agora o pedido só é consumido **depois** de a trava ser obtida.

### Alterado
- **A consulta automática deixou de ser "de 6 em 6 horas" e passou a horários fixos**: 8h, 10h, 14h, 16h e 17h de segunda a sexta; 8h e 10h no sábado; domingo não roda. Configurável por `OTRS_STATUS_HORARIOS` e `OTRS_STATUS_HORARIOS_SABADO`. O botão continua funcionando a qualquer momento.
- **`GET /status`**: sai `intervalo_horas`, entram `consulta_em_andamento` e `horarios_automaticos`.

### Notas técnicas
- **Compara HORÁRIO, não tempo decorrido** — e essa é a diferença que conserta um defeito silencioso do modelo anterior: o intervalo era contado a partir da última verificação, então o relógio **andava**. Uma consulta manual às 9h59 empurrava a automática das 10h para as 15h59. Com horários fixos, clicar no botão não desloca mais nada.
- **`horario_previsto_mais_recente()` recua até 7 dias.** É o que faz o executor perceber, ao voltar do ar, que perdeu a janela e consultar **uma** vez — mesma lógica da recuperação de agendamentos vencidos. Também é o que atravessa o domingo sem deixar a segunda de manhã sem dado.
- **Hora inválida no `.env` é ignorada item a item**, com aviso no log, em vez de derrubar o import: um typo em `OTRS_STATUS_HORARIOS` não pode impedir o executor inteiro de subir.
- **Nada a consultar também consome o pedido.** Sem isso, com todos os chamados fechados a tela ficaria em "consultando" para sempre, esperando um trabalho que nunca existiria.
- 14 testes novos e **5 mutações confirmadas**: consumir o pedido antes da trava, sábado com horário de dia útil, domingo com horário, voltar a comparar tempo decorrido, e a tela deixar de enxergar a consulta em andamento. Datas de teste são fixas (10/08/2026 é segunda) porque a agenda depende do dia da semana — um teste relativo passaria ou falharia conforme o dia em que a suíte rodasse.

## [1.43.0] — 2026-08-11 — o link do chamado passa a levar o TicketID

### Corrigido
- **Abrir o chamado pelo número deixava o assistente de IA do OTRS inútil, e com ele o fechamento do chamado.** O `AgentTicketZoom` aberto por `TicketNumber` mostra o chamado certo, mas o OTRS **não** deriva o `TicketID` a partir do número nem o coloca na URL — então os módulos que dependem desse parâmetro abrem em modo genérico, com a lista "Selecione o Assistente" vazia. Como todo link que o sistema gera (aba Histórico e mensagem de WhatsApp) saía por número, na prática **nenhum** link nosso servia para fechar chamado; só funcionava colando a URL com `TicketID` à mão.
- O sistema agora **guarda o TicketID** de cada chamado e prefere o link por ID quando o conhece, caindo no link por número quando não. Nenhum link deixou de funcionar: o que era um link que abre o chamado continua abrindo, e agora também serve para fechá-lo.

### Notas técnicas
- **A coleta é de graça.** A consulta periódica de status já abre a tela de cada chamado aberto para ler o selo de estado; ler mais um elemento ali não custa carregamento nenhum nem sessão nova no OTRS. Na criação, o robô já tem em mãos o link de notificação de sucesso — basta ler o `href` em vez de só o texto.
- **Os dois pontos de coleta existem por razões diferentes, e um sustenta o outro.** A varredura de status é a espinha dorsal: é a única que alcança os chamados que **já existiam** (a criação só ajuda os futuros) e roda num contexto somente leitura onde falhar é inofensivo. A coleta na criação é a otimização que fecha a janela de até 6h. É justamente por existir a rede da varredura que a coleta na criação pôde ser escrita como best-effort puro, sem risco para o caminho crítico — quem abre chamado não pode quebrar por causa de um ID de conveniência.
- **Nunca por regex no HTML.** Uma sonda somente-leitura contra o OTRS real mostrou **2 TicketIDs distintos** na mesma página (o do chamado e o de um vinculado): casar `TicketID=(\d+)` no fonte acertaria quase sempre e erraria calado às vezes. A leitura usa o `input[name="TicketID"]`, que a mesma sonda mostrou ser **único** na página, com `Core.Config.Get('TicketID')` como reserva.
- **Só grava o que está vazio.** O `TicketID` é chave primária no OTRS, logo imutável; a varredura o relê a cada 6 horas e regravar o mesmo valor seria escrita à toa num banco que três processos compartilham. O `IS NULL OR = ''` também torna a função idempotente.
- Duas colunas novas (`ticket_id_pai`, `ticket_id_filho`) pelo `ALTER TABLE` condicional de sempre, e `OTRS_URL_CHAMADO_ID` no `.env` — vazio desliga o recurso inteiro e tudo volta a sair por `{numero}`.
- **Isto contorna, não corrige.** O bug é do módulo do OTRS, que cai calado em modo genérico quando não recebe `TicketID` em vez de dizer o que houve; quem abrir aquele chamado por número por outro caminho (link antigo, busca do próprio OTRS, e-mail) continua esbarrando nele. Corrigir de verdade exige acesso ao backend Perl, que este projeto não tem.
- 14 testes novos (10 no núcleo, 4 no front) e **4 mutações confirmadas**: tirar o guard do "só preenche vazio", tirar as colunas da `SELECT`, e ignorar o `ticket_id` na montagem do link nos dois lados. O código Selenium (a leitura na tela e na criação) não tem teste unitário, como o resto do robô — mas o seletor da leitura foi verificado empiricamente contra o OTRS de produção antes de ser escrito.

## [1.42.0] — 2026-08-07 — login com usuário, senha e dois papéis

### Segurança
- **O sistema estava publicado na internet sem autenticação nenhuma.** Confirmado de fora nesta sessão, contra `https://bototrs.mapfiber.com.br`: `GET /api/historico` devolvia o histórico inteiro e `POST /api/agendamentos` respondeu **201** — qualquer pessoa com a URL abria chamado real no OTRS da OnNet e da Sempre. A causa não era um defeito de código: o proxy **injeta** o `X-API-Key` em toda requisição justamente para o token não chegar ao navegador, o que estava certo enquanto o sistema era de rede local. Publicado, esse mesmo proxy virou um injetor de token universal, para qualquer visitante.
- **O portão fica no PROXY, não na tela.** Uma tela de login que só escondesse componentes seria teatro — o `curl` continuaria abrindo chamado. Em `web_server.py`, sem sessão válida o proxy **não injeta o token e responde 401**, antes de a requisição chegar à API. É por isso que o item de fechar essa exposição vale mais que a conveniência de não digitar senha.
- **`GET /api/saude` continua livre, de propósito**: é o que o Uptime Kuma monitora (monitor #4, a cada 120s). Exigir sessão ali transformaria todo o monitoramento em alarme falso permanente.

### Adicionado
- **Login com usuário e senha**, dois papéis: **👑 Administrador** (tudo) e **👤 Usuário normal** (tudo, menos os `/api/config*` — a sub-aba *Parâmetros do .env* e a gestão de usuários).
- **"Lembrar-me neste computador"**: 7 dias. Sem marcar, 12 horas. O sistema é usado todo dia, e uma sessão curta demais vira senha digitada de manhã, o que empurra para senha fraca.
- **Gestão de usuários pela tela** (Configurações → 👥 Usuários, só admin): criar, excluir e trocar a senha de qualquer um.
- **`core/usuarios.py`** — tabelas `usuarios` e `sessoes`, no mesmo `historico.db`, pelo padrão `ALTER TABLE` condicional que o resto do banco já usa. Reaproveita o PBKDF2 de `core/seguranca.py` (200 mil iterações), sem hash novo.
- **`scripts/usuarios.py`** — CLI de bootstrap: `listar`, `criar <nome> [--admin]`, `senha <nome>`, `excluir <nome>`.
- **`web/src/sessao.js`** — a lógica de papéis (quais sub-abas cada um vê) fora do componente, testável em Node puro, como `historico-dados.js`.

### Alterado
- **A aba Configurações não pede mais uma segunda senha.** Quem entrou como admin já provou quem é; digitar outro segredo em seguida era pedir a mesma prova duas vezes. O `SENHA_PAINEL_ADMIN` continua funcionando para chamadas diretas à API (integração, `curl`), só saiu do caminho da tela.
- **`POST /config/senha/proteger` passou a hashear o valor do `.env`, não o do cabeçalho.** Ela lia a senha que o usuário tinha acabado de digitar; sem digitação nenhuma, o botão "Proteger a senha atual com hash" ficaria morto justo para o admin — ou, pior, gravaria o hash de um cabeçalho vazio e trancaria todo mundo para fora com a senha certa. Só se chega a essa linha com a senha ainda em texto puro no `.env`, e aí ela **é** a senha válida — a mesma contra a qual o cabeçalho seria conferido. Não afrouxa nada: `SENHA_PAINEL_ADMIN` segue fora de `CHAVES_EDITAVEIS_PAINEL`, então ninguém escolhe o valor por aqui, só troca o formato dele.

### Notas técnicas
- **Sessão por token opaco, não JWT.** `secrets.token_urlsafe(32)` em cookie **HttpOnly** (JavaScript não lê, então XSS não rouba), `SameSite=Lax`, `Secure` por padrão. No banco guarda-se só o **sha256** do token: vazamento do banco não permite forjar cookie. E dá **revogação real** — logout, exclusão de usuário e troca de senha derrubam a sessão na hora, que é exatamente o que um JWT autocontido não faz. Zero dependência nova, deliberadamente: o `itsdangerous` está no ambiente por carona, não declarado, e a v1.32.0 já caiu uma vez por confiar num pacote transitivo (`python-multipart`).
- **O segundo segredo virou segredo de máquina.** `OTRS_PAINEL_TOKEN` no `.env`, injetado pelo proxy como `X-Painel-Token` — a mesma assimetria do `X-API-Key`, que já morava ali. `exigir_senha_do_painel` aceita **token válido OU a senha digitada**, então nada que funcionava parou. O token **não** entra em `CHAVES_EDITAVEIS_PAINEL`: quem gravasse pela API poderia fixar um valor conhecido e se autopromover a admin.
- **Bloqueio por tentativas é POR USUÁRIO** (5 erros, 15 min), nunca global: um bloqueio global deixaria qualquer pessoa trancar a equipe inteira de fora, errando a senha de propósito. Senha errada e usuário inexistente devolvem **a mesma resposta e o mesmo código** — a diferença diria quem existe.
- **Não é possível excluir o último administrador.** Sem esse guard o sistema fica sem admin e sem caminho de volta pela tela — só pelo CLI, dentro do container.
- **`core/usuarios.py` usa `_banco.HISTORICO_DB_PATH`, não `from core.banco import HISTORICO_DB_PATH`.** A segunda forma congela o valor no import e faz os testes escreverem no banco **real** — a fixture que redireciona os caminhos deixa de alcançar o módulo. Foi um bug de verdade durante esta mudança, pego pela suíte.
- **39 testes novos** (20 no núcleo e nas rotas, 19 no proxy) e 11 no front. **12 mutações confirmadas**, conforme a regra do `CLAUDE.md`: quebrar o portão do proxy, a checagem de papel, o guard do último admin e a conversão de senha, confirmando que a suíte fica vermelha em cada caso. A primeira versão do teste da conversão **passou com o código quebrado nos dois sentidos** — o fixture põe `X-Painel-Senha` em toda requisição, então o caminho do token nunca era exercitado sozinho. Só a mutação denunciou isso; o teste agora apaga o cabeçalho, como o front real faz.
- Verificado ponta a ponta numa instância local: sem cookie, `/api/agendamentos`, `/api/historico` e `/api/config` respondem **401** e só `/api/saude` passa; o operador alcança Cidades e Notificações mas leva **403** em `/api/config` e em `/auth/usuarios`, tanto pela tela quanto por `curl`; o cookie do "lembrar-me" expira em 7,0 dias e o normal em 12,0 horas; criar e excluir usuário pela tela funciona.

## [1.41.3] — 2026-08-07 — um agendamento com erro ficava travado para sempre

### Corrigido
- **Não havia NENHUMA ação disponível para um agendamento com `erro`.** `cancelar_agendamento()` só aceitava `pendente`/`revisao`; a tela de Agendados nem desenha os botões de ação para quem já está na seção "encerrados" — é uma tabela só de leitura. Bug real em produção, encontrado logo depois da v1.41.2: o operador cadastra a cidade certinho, o agendamento antigo continua marcado como erro, e não existe botão nenhum para cancelar, tentar de novo ou dispensar — a única saída visível era esperar 24h o alarme se apagar sozinho, com o agendamento morto no banco para sempre.
- **`AG_STATUS_CANCELAVEIS`**, guard novo e mais permissivo que `AG_STATUS_EDITAVEIS`, usado só em `cancelar_agendamento()`. Um agendamento com erro já **terminou** — `executar_agendamento()` só marca `AG_ERRO` depois que a tentativa acabou, nunca durante — então não existe execução em voo para duplicar.
- **"🗑️ Dispensar"** na tabela de encerrados, visível só nas linhas com erro. Cancela o item (limpa anexos órfãos) e ele some da contagem de `agendamentos_com_erro` na hora — sem esperar a janela de 24h.

### Notas técnicas
- **`AG_STATUS_EDITAVEIS` (remarcar, antecipar) continua EXATAMENTE como estava — de propósito.** Um erro que aconteceu depois de criar o chamado pai deixa `chamado_pai` preenchido mesmo com `status=erro`; devolver isso para `pendente` faria o executor reivindicar de novo e abrir um **segundo** pai para a mesma solicitação. Por isso o guard de cancelar é um tipo novo (`AG_STATUS_CANCELAVEIS = AG_STATUS_EDITAVEIS + (AG_ERRO,)`), não uma ampliação do existente — cancelar nunca reivindica, então nunca tem esse risco. Há teste específico provando que remarcar/antecipar continuam recusando `erro`, com o `chamado_pai` intacto depois do cancelamento.
- Cinco testes novos, dois deles conferidos quebrando o código de propósito nas duas direções: cancelar tem que aceitar `erro`, e remarcar/antecipar têm que continuar recusando. As duas mutações pegas.
- Verificado visualmente: o botão aparece só nas linhas com erro, mostra o motivo da falha, e o clique dispara `DELETE /agendamentos/{id}` de verdade (confirmado pela rede, numa instância local).

## [1.41.2] — 2026-08-07 — cidade cadastrada não chegava ao executor

### Corrigido
- **Cadastrar cidade pela aba Configurações não tinha efeito no executor.** `CIDADES_POR_EMPRESA` é carregado uma vez no import de `core.cidades`, e cada container (API, front, executor) é um processo separado com a própria cópia em memória. Quem grava pela aba é sempre o processo da API; `salvar_cidades_por_empresa()` já atualizava a própria cópia **no lugar**, mas isso nunca alcançava o executor — que é quem valida a cidade na hora de abrir o chamado. Bug real em produção: cidade cadastrada, agendamento continuava recusado com "não é válida para a empresa", e a única saída era reiniciar o container à mão.
- **`recarregar_cidades_se_mudou()`**: compara o `mtime` de `cidades.json` com o que o processo leu por último, e relê se mudou. Chamado em `executar_agendamento()`, logo antes da revalidação que já existia ali (a que cobre cidade removida entre agendar e executar) — mesmo hook, mesmo motivo: garantir que a validação use o estado mais recente do arquivo.

### Notas técnicas
- **Arquivo inválido no meio de uma troca não esvazia o mapa.** Se o `mtime` mudou mas o JSON está temporariamente quebrado (troca não terminou de propagar), o processo mantém o mapa anterior em memória — continuar validando contra o que já se sabia é mais seguro que recusar tudo.
- **O teste de reprodução precisou de cuidado extra.** A primeira versão chamava `core.salvar_cidades_por_empresa()` para simular "outro processo cadastrando" — mas isso atualiza o MESMO dicionário em memória que o teste (e o executor, no mesmo processo pytest) já compartilham, mascarando o próprio bug. A reprodução real escreve o arquivo por fora (`json.dump` puro), sem tocar a cópia em memória — só assim o teste falha sem a correção.
- Três proteções novas, cada uma confirmada quebrando o código de propósito: a chamada de recarga em si, o `mtime` igual não relendo à toa, e o JSON inválido não esvaziando o mapa.

## [1.41.1] — 2026-08-07 — o alerta que virou spam

### Corrigido
- **`alertar_se_preciso()` apagava o cooldown de TODOS os motivos.** Quando o disco está normal — o caso comum — ele "esquecia o cooldown do disco" com `os.remove()` no arquivo de estado. Esse arquivo era exclusivo do disco até a v1.39.0, e passou a guardar o carimbo de todos os motivos. Como ele roda **antes** de `alertar_execucoes_que_falharam()` no laço do executor, a sequência a cada 15s era: apaga o estado → o alerta de execução se vê fora do cooldown → envia de novo. Um agendamento que falhou virou **57 mensagens de WhatsApp em 15 minutos**, e continuava.
- A limpeza agora é por motivo (`_limpar_motivo()`), preservando os demais carimbos. O comportamento que ela existia para dar continua: disco que enche, normaliza e enche de novo avisa na hora, sem esperar as seis horas do primeiro aviso.

### Notas técnicas
- **Como passou pelos testes da v1.39.0**: eles exercitavam `alertar_execucoes_que_falharam()` isolado, e o cooldown funcionava. O defeito só aparece na ORDEM do laço real — `alertar_se_preciso()` primeiro. O teste novo reproduz as duas chamadas em sequência, duas voltas, e exige exatamente um envio.
- Confirmado reintroduzindo o `os.remove()` original: a suíte quebra.
- Diagnóstico: `_no_cooldown()` devolvia `True` quando chamado à mão no container, mas o executor seguia enviando — foi essa contradição que apontou para algo apagando o arquivo entre um ciclo e outro.

## [1.41.0] — 2026-08-06 — contraste, landmark e cache do front

### Corrigido
- **O tema CLARO herdava as cores semânticas do escuro**, e por isso falhava em contraste: link em **1,95:1** sobre branco (o mínimo da WCAG AA é 4,5:1) — praticamente ilegível. `--acento`, `--ok`, `--alerta`, `--erro` e `--link` agora têm variante própria no `@media (prefers-color-scheme: light)`, todas medidas: o pior par ficou em **5,06:1**. O tema escuro não mudou (mínimo continua 5,59:1).
- **O azul de link estava fixo em três lugares do CSS** (`table a`, `.markdown a`, `.aviso.azul`). Virou `var(--link)` — era o que impedia o tema claro de corrigi-lo.
- **`/robots.txt` devolvia o `index.html`**: o fallback do SPA respondia HTML onde o rastreador espera texto, e era isso que o Lighthouse acusava como "robots.txt inválido, 13 erros". Agora há rota própria com `Disallow: /`.

### Adicionado
- **`<main>` em volta do conteúdo das abas** — o ponto de referência que leitor de tela usa para pular direto ao conteúdo. Era a segunda falha de acessibilidade apontada.
- **`Cache-Control: public, max-age=31536000, immutable` nos assets.** O Vite gera nomes com hash, então `immutable` é correto e não otimista: mudou o conteúdo, mudou o nome. O `index.html` fica de fora e ganha `no-cache` — ele guarda os nomes com hash, e em cache longo apontaria para o bundle antigo, fazendo o deploy não chegar ao navegador.
- `<meta name="robots" content="noindex, nofollow">` no `index.html`.

### Notas técnicas
- **A nota de SEO baixa é o comportamento certo aqui, não um defeito.** Os relatórios cobram metadescrição e `robots.txt` permissivo porque assumem site público querendo tráfego; isto é ferramenta interna de operação e o objetivo é o oposto — não ser indexada.
- O Lighthouse roda em **tema claro** por padrão, e é por isso que o problema de contraste nunca apareceu para quem usa o sistema no escuro. A verificação foi feita medindo o contraste computado no navegador, nos dois temas, antes e depois.
- O "Compress with gzip" do Pingdom já estava resolvido: o Cloudflare entrega **Brotli** (`content-encoding: br`), melhor que gzip. O relatório estava medindo o que a origem não precisa fazer.
- Três testes novos em `tests/test_web_server.py` (robots, `no-cache` no index, `immutable` nos assets), conferidos quebrando o código de propósito: os três pegos.

## [1.40.0] — 2026-08-06 — teto no protocolo do Selenium

### Adicionado
- **`TIMEOUT_PAGE_LOAD` (60s) e `TIMEOUT_SCRIPT` (30s)** aplicados ao driver logo na criação (`_criar_driver()`), editáveis pelo painel como os demais `TIMEOUT_*`. Fecham a brecha que os `WebDriverWait` pontuais não cobrem: `driver.get()` é uma chamada síncrona sem teto próprio — se a rede oscilar ou o OTRS não responder, ela pode travar por tempo indefinido, e nenhum `WebDriverWait` ao redor chega a rodar porque o comando de origem nunca retorna.

### Notas técnicas
- **Por que não foi um `HEALTHCHECK` no `docker-compose.yml`.** Era a alternativa avaliada: reiniciar o container `otrs_executor` se ele ficasse preso. Dois problemas descartaram a ideia — (1) `HEALTHCHECK` sozinho não reinicia nada no Docker Compose puro: só marca `unhealthy` no `docker ps`, precisaria de um watchdog externo (`autoheal` ou similar) para completar o que pareceria pronto; (2) matar o container pula o `finally` de `OTRSRobot.executar()` (`core/robo.py`), onde moram `_fazer_logout()` e `driver.quit()` — uma sessão morta por `docker restart` fica pendurada no OTRS, que limita sessões por usuário, e pode travar o **próximo** login legítimo.
- A correção escolhida evita os dois problemas: o timeout é do próprio Selenium, levanta `TimeoutException` no nível do protocolo — capturada pelo `except Exception` que já existe em `executar_agendamento()` — e o `finally` do robô roda normalmente. O agendamento vira `AG_ERRO`, e desde a v1.39.0 isso já dispara alerta por WhatsApp e 503 sozinho, sem infraestrutura nova.
- O heartbeat do executor (7 min sem sinal → `/saude` doente) continua sendo a rede de segurança para qualquer travamento que este timeout não previu — ele não sai do lugar, os dois se complementam.
- `_criar_driver()` é único e compartilhado pelos dois fluxos que abrem Chrome (criação de chamado e consulta de status), então a correção vale para os dois sem duplicar código.
- Três testes novos em `tests/test_robo.py`, os primeiros a exercitar `OTRSRobot` fora de um dublê completo — mas sem tocar navegador: `_criar_driver()` é dublado (`webdriver.Chrome`, `Service`, `obter_caminho_chromedriver`), então continua sendo teste de configuração, não de fluxo do OTRS. Conferidos quebrando o código de propósito: os três pegos.

## [1.39.0] — 2026-08-06 — os dois pontos cegos que sobravam

### Adicionado
- **Agendamento que falhou deixa o sistema doente.** Era o pior ponto cego: quando a automação falha o chamado **não foi aberto**, e o erro ficava só no banco — `/saude` seguia 200, nenhum alerta saía, e alguém precisava abrir a aba Agendados e notar. Agora entra em `problemas` (logo: 503 → Kuma → Telegram) **e** sai um WhatsApp com cidade, data da obra e o motivo. São públicos diferentes de propósito: o Telegram chega em quem monitora o servidor, o WhatsApp em quem precisa abrir o chamado à mão antes da obra.
- **Backup atrasado deixa o sistema doente.** O backup existia desde a v1.36.0, mas se o container `otrs_backup` morresse nada apontava — a descoberta viria no dia de restaurar. O script grava o carimbo também em `logs/`, que todos os containers veem, e `/saude` reclama acima de `OTRS_BACKUP_MAX_H` (30h) ou se nunca houve backup.
- `agendamentos_com_erro()` no núcleo e `ultimo_backup()` em `core/saude.py`; `/saude` ganhou os blocos `agendamentos_com_erro` e `backup`.

### Notas técnicas
- **A janela de 24h é o que faz o alarme se apagar sozinho.** Sem ela, um chamado que falhou no mês passado deixaria o `/saude` em 503 para sempre — e monitor sempre vermelho é monitor que ninguém lê. Há teste para o erro antigo parar de alarmar.
- **O cooldown de alerta virou por MOTIVO.** Antes era um arquivo com um carimbo só, porque só existia o alerta de disco; com dois motivos, um disco cheio (que alerta a cada 6h) engoliria o aviso de chamado não aberto — o mais urgente dos dois. O formato antigo do arquivo continua sendo lido, para os servidores que já rodaram versões anteriores.
- **"Nunca houve backup" é problema, e isso tem consequência nos testes**: seis testes que afirmavam sistema saudável passaram a exigir a fixture `backup_recente`. É deliberado — a exigência fica visível no teste em vez de escondida numa configuração padrão. A mesma escolha vale para o heartbeat desde a v1.26.0.
- As seis proteções novas foram conferidas **quebrando o código de propósito**, uma a uma: erro que não alarma, janela que não expira, motivo que não vai na mensagem, backup ausente ignorado, idade máxima ignorada e cooldown compartilhado. Todas pegas.
- **O template do Uptime Kuma foi atualizado junto**, como manda a convenção: ele enumera as causas possíveis do 503 e citava três. Agora lista as cinco. O Kuma não tem API REST para isso — a edição é por socket.io, respeitando as armadilhas já documentadas (esperar o `loginRequired` antes de emitir `login`; mandar o objeto INTEIRO no `addNotification`, senão o resto da configuração é apagado). Conferido lendo de volta o valor gravado.

## [1.38.0] — 2026-08-06 — versão num lugar só, retenção do histórico e deploy versionado

### Adicionado
- **`scripts/deploy.sh`**, com `--dry-run`. O runbook estava no `CLAUDE.md` e era remontado à mão a cada subida — passo que se digita é passo que se esquece. O script aborta se houver mudança não commitada, se o `web/dist` não carregar a versão do `VERSION`, se o md5 do que chegou diferir do que saiu, se a API não subir na versão esperada ou **se a contagem do histórico mudar** (aí a mensagem manda restaurar o backup que ele mesmo fez). Não guarda senha: a do `sudo` vem de `ZIMAOS_SUDO` ou é perguntada na hora.
- **Retenção automática do histórico** (`podar_historico`, no container de backup): solicitações com mais de `OTRS_HISTORICO_MESES` (padrão **36**) vão para `historico-arquivado.jsonl` no disco dos backups e só então saem do banco.
- **A tela denuncia bundle velho.** O `vite.config.js` carimba a versão dentro do bundle e o cabeçalho a compara com a da API; diferindo, aparece um aviso dizendo que falta enviar o `web/dist`.

### Alterado
- **A versão mora em `VERSION`, na raiz** — um arquivo, e todos leem dele: a API e o `web_server.py` (via `core.VERSAO`) e o Vite. Antes eram três lugares para editar à mão, e era exatamente essa duplicação que tornava o aviso de bundle velho impossível.

### Notas técnicas
- **Por que a poda existe, e por que 36 meses.** Não é disco: 5.000 registros dão 3,4 MB e o SQLite não sente isso. É a tela, que carrega o histórico inteiro para os contadores e os filtros valerem sobre tudo. Medido em produção em agosto/2026: **~60 solicitações por mês**, então 36 meses deixam ~2.200 no banco e o resto no arquivo morto. `OTRS_HISTORICO_MESES=0` desliga.
- **A poda roda DEPOIS do backup do dia verificado, escreve o arquivo morto ANTES de apagar** (com `fsync`), e **nunca toca solicitação com chamado ainda `Aberto`** — tirá-la do banco a faria parar de ser consultada no OTRS, calada, que é a falha silenciosa clássica deste sistema. Carimbo de data ilegível também fica: na dúvida, não apaga. Os quatro casos têm teste.
- **O aviso de bundle velho é conservador de propósito**: fica calado em `dev` (onde o Vite serve o código direto e "bundle" nem existe) e enquanto `/saude` não respondeu. Alarme falso em tela de operação vira ruído que ninguém mais lê — e há teste para cada um desses silêncios.
- O `deploy.sh` grava o commit instalado em `.commit-instalado`, no servidor. É o que faltava para a conferência de drift comparar contra o commit certo em vez de um palpite.

## [1.37.0] — 2026-08-06 — o CI passa a enxergar o front

### Adicionado
- **Job `front` no GitHub Actions**: `npm ci`, `npm test` e `npm run build`. Desde a v1.27.0 metade do produto é React e nenhum portão o via — o único era alguém lembrar de rodar o build na mão. Os dois passos pegam coisas diferentes: o teste cobre lógica, o build pega import quebrado, sintaxe de JSX e dependência que sumiu do `package.json` — e é ele que produz o artefato que sobe para produção, já que não há build no servidor.
- **Os primeiros 18 testes do front** (vitest), sobre a camada de dados do Histórico: planilha, carga em lotes, filtro, contadores e paginação. Rodam em Node puro, sem navegador e sem DOM.

### Alterado
- **`web/src/historico-dados.js`**: a lógica de dados saiu do `Historico.jsx`. Não é arrumação — é o que torna a coisa testável sem subir navegador. O componente ficou só com a tela.

### Notas técnicas
- Cada teste foi conferido **quebrando o código de propósito**, como manda a regra da suíte Python. As cinco proteções mutadas e todas pegas: o apóstrofo que desarma fórmula do Excel, o BOM do CSV, o dedupe da fronteira entre lotes, a trava do laço de lotes e o guarda de `NaN` da opção "Todos" — este último é um bug real que eu tinha encontrado na mão (`(1 - 1) * Infinity` é `NaN`, e o `slice` com `NaN` esvazia a tabela com 73 registros carregados).
- `npm ci` em vez de `npm install` no CI: falha quando o `package-lock.json` está dessincronizado do `package.json`, em vez de "consertar" calado e passar a testar um conjunto de dependências que ninguém tem.
- Node 24 no CI — a mesma major da máquina que gera o bundle enviado ao servidor. Não se testa "várias versões" aqui: testa-se a que constrói o artefato.
- Nada muda para quem usa: o comportamento das cinco abas é idêntico.

## [1.36.0] — 2026-08-06 — backup automático do banco

### Adicionado
- **`scripts/backup_historico.py` e o container `otrs_backup`**: cópia diária do `historico.db`, verificada, com 14 dias de retenção. Até aqui as únicas cópias eram as que alguém fazia à mão antes de um deploy — `crontab -l` no servidor respondia *no crontab for carlos*. Código está no GitHub; chamado aberto, agendamento e registro de notificação, não.

### Notas técnicas
- **Destino em OUTRO disco físico** (`/media/HDD-Storage`, o `/dev/sda`), não no NVMe onde vive o banco. Backup no mesmo disco cobre engano e corrupção, não o disco morrer — que é o cenário que apaga tudo de uma vez. Continua sendo a mesma máquina: incêndio, furto ou ransomware levam os dois. Cópia para fora do servidor é o próximo passo.
- **`sqlite3.Connection.backup()`, não `cp`.** A API de backup do SQLite tira um retrato consistente com escritores em curso — e são três processos aqui. Há teste que abre uma transação não confirmada durante o backup e exige que ela **não** apareça na cópia. É também o que desarma a armadilha do WAL descrita no `CLAUDE.md`.
- **A cópia é aberta e conferida antes de contar como boa** (`PRAGMA integrity_check` + contagem de chamados). Se falhar, o arquivo é descartado e **a rotação não roda**: o pior desfecho possível seria apagar os backups bons de ontem para dar lugar ao arquivo ruim de hoje. Há teste para exatamente isso.
- **Container, não cron no host.** O ZimaOS tem raiz imutável com overlay; uma entrada em `/etc/cron.d` some numa atualização do sistema sem avisar. No compose, a rotina é declarada em arquivo, sobe com a máquina e aparece no `docker compose ps`.
- O primeiro teste escrito já pagou por si: `with sqlite3.connect(...)` **não fecha** a conexão (é gerenciador de transação, não de recurso), e o arquivo aberto fazia o `os.replace` falhar. No Linux isso passaria calado, vazando um descritor por dia num processo que vive para sempre.
- Fica gravado um `ultimo-backup.json` com data, tamanho e contagem — é o gancho para um dia o `/saude` alarmar backup atrasado, que o Uptime Kuma já saberia mostrar.

## [1.35.0] — 2026-08-06 — acabamento da interface

### Adicionado
- **Um sinal por assunto no cabeçalho**: sistema, disco e executor, cada um com a própria bolinha. Antes era uma frase só com uma bolinha — quando ficava vermelha era preciso ler o texto inteiro para saber onde olhar. Cada bolinha usa o **limiar que o servidor mandou** (`/saude` passou a devolver `disco.limite_percentual`, ao lado dos limites que `executor` e `fila` já traziam): repetir um `90` no bundle do front faria a tela ficar verde com o disco estourado no dia em que o limiar mudasse.
- **A versão no cabeçalho**, vinda de `/saude` — é a versão da API que está no ar de verdade, não um número escrito no bundle que ficaria para trás se só o back subisse.
- **"📊 Baixar planilha" no Histórico**: CSV com `;` e BOM, que o Excel em português abre com um duplo clique, sem assistente de importação e sem `Divinópolis` virar `DivinÃ³polis`. Exporta o que está **filtrado**, todas as páginas — quem filtra por "só abertos" e baixa espera a lista que pediu. Célula que comece com `= + - @` sai com apóstrofo na frente: o assunto é texto livre e o Excel trata isso como fórmula.

### Alterado
- O botão de anexos mostra **"📎 Upload"** e **"Nenhum arquivo selecionado"**. O texto do `input type=file` vem do NAVEGADOR (em português de Portugal, "Escolher Ficheiros / Nenhum ficheiro selecionado") e não há como traduzi-lo por HTML — a saída é esconder o input e usar o `label` como botão. Ele fica escondido por posicionamento, não por `display:none`, senão sairia da navegação por teclado.
- **"▶ Colocar na fila" virou "▶ Iniciar Automação"**, o nome que o operador já usava.
- O Histórico perdeu dois textos: a explicação embaixo do "Mostrar estado detalhado do OTRS" (o checkbox continua) e o "A atualização é automática a cada 6h" na linha de status.
- Configurações perdeu a linha sobre a senha do painel do Streamlit — junto com as últimas menções a ele nos comentários do front.

## [1.34.0] — 2026-08-06 — o Streamlit sai do repositório

### Removido
- **`app.py`** (1.212 linhas) e **`requirements.txt`** (a lista que só existia para instalá-lo). O container do Streamlit já não existia desde a v1.32.0, então o arquivo não era rollback de nada — era código morto que toda leitura do projeto pagava, humana ou automática. Recuperável a qualquer momento: `git show v1.33.0:app.py`.
- **`iniciar_executor_agendamentos()`** e a constante `EXECUTOR_NOME_THREAD`. Era o executor como thread daemon **dentro do processo da interface**, desenho que existia porque o Streamlit era o único processo de pé. Desde a v1.20.0 quem roda é `executor_main.py`, em processo próprio; a função ficou sem nenhum chamador de produção, viva só por um teste.
- **`OTRS_BOT_SEM_EXECUTOR`**, do `env.example` e da documentação. Só o `app.py` lia essa variável — ela existia para o Streamlit **não** subir um segundo executor. Deixá-la no `.env` de produção não faz mal nenhum: ninguém mais a lê.

### Alterado
- `requirements-dev.txt` herda o `requirements-web.txt` (que puxa `-api`, que puxa `-core`): é a cadeia dos três serviços, que é o que a suíte testa. Antes herdava a lista do Streamlit.
- O teste que garantia "a interface não instancia o robô" mudou de alvo: mirava o `app.py`, agora mira `api.py` e `web_server.py` — os dois processos que servem HTTP hoje. O invariante é o mesmo: quem abre navegador é o executor, sempre.
- O guarda de dependências no CI deixou de olhar só o Streamlit e passa a recusar `pandas`, `numpy`, `altair` e `pyarrow` também. O problema nunca foi o nome do pacote, e sim peso de interface entrando na cadeia de produção sem ninguém notar.
- `CLAUDE.md`, `README.md` e `spec.md` reescritos onde descreviam o sistema como "monólito Streamlit". O `spec.md` ainda dizia que o `Dockerfile` versionado era o drift conhecido — ele foi removido na v1.26.0.

### Notas técnicas
- **O `CHANGELOG.md` e o `discovery-notes.md` não foram reescritos.** São registro histórico: a v1.19.0 aconteceu num sistema que tinha Streamlit, e apagar isso das entradas antigas seria falsificar o registro — inclusive o do bug de `key` de widget, que é o motivo de várias decisões atuais.
- Suíte: 230 testes passando (o teste da thread saiu junto com a thread). `pyflakes` limpo nos três pontos de entrada, `core/` e `tests/`.
- Nada disso muda o que roda em produção: os três containers instalam `requirements-core/-api/-web` e nenhum deles jamais importou o `app.py`.

## [1.33.0] — 2026-08-05 — paginação no Histórico

### Adicionado
- **Paginação na tabela do Histórico** (front React): 25 linhas por página por padrão, com seletor de 25/50/100/Todos, navegação anterior/próxima e a legenda "Exibindo 1–25 de 57". Filtrar, buscar ou trocar o tamanho da página volta para a primeira — a página 3 do resultado anterior não quer dizer nada no novo.
- **`GET /historico` aceita `limite` e `deslocamento`.** O `limite` agora tem teto (1–500, padrão 200) e o `deslocamento` alcança o resto, então o teto não esconde registro nenhum. O recorte virou `LIMIT/OFFSET` em SQL, em vez de fatiar em Python a lista inteira: pedir a segunda página não lê mais o banco todo.

### Notas técnicas
- **A resposta continua sendo uma LISTA**, não um envelope com total. Trocar o formato quebraria o front por nada, e quem pagina sabe que acabou quando volta menos que o `limite` pedido.
- **A tela carrega o histórico inteiro, em lotes de 200, e pagina só na exibição.** É decisão consciente: os contadores do topo ("🟢 Abertos", "🔴 Fechados") e os dois filtros valem sobre **tudo**, não sobre a página visível. Paginar na carga faria o contador medir o pedaço à vista — e dois painéis sobre o mesmo banco discordando é pior que qualquer um deles. O laço tem trava de 50 lotes (10.000 solicitações) e, se bater nela, a tela **diz** que a lista está cortada em vez de exibir contadores que parecem o total.
- **O padrão de `listar_chamados_historico()` segue sendo "tudo"**, e há teste com 300 registros para garantir. `numeros_para_verificar()` varre o histórico todo; um teto padrão ali faria os chamados mais antigos pararem de ser verificados **calados**.
- O Histórico do Streamlit ficou como estava. Ele é o caminho de rollback e está congelado desde a v1.31.0 — sem paginação lá, a tabela continua vindo inteira, que é o comportamento que já tinha.
- Verificado com 307 registros semeados num banco local: duas requisições (`deslocamento=0` e `200`), 307 solicitações carregadas, 13 páginas, contadores em 408 abertos + 206 fechados (= 307 × 2), páginas 1–25 / 26–50 / 51–57 sem sobrepor nem pular, e os botões desabilitados nas pontas.

## [1.32.0] — 2026-08-05 — Streamlit fora do servidor, e as dependências separadas

### Alterado
- **O container `otrs_streamlit_app` foi removido do servidor.** O `app.py` continua no repositório — é ele o backup, e a receita de como recriar o container ficou comentada no `docker-compose.yml`, com o passo a passo.
- **`requirements-core.txt`**: o que o núcleo precisa, e só isso. O executor, a API e o front passaram a instalar a partir dele, em vez do `requirements.txt`, que carrega o Streamlit. Os três instalavam Streamlit e sete pacotes que só vêm com ele (pandas, pyarrow, altair, numpy…) a cada arranque, sem nunca importá-lo — invisível enquanto o Streamlit era a interface, desperdício puro depois.
- Trocar dependência **não basta reiniciar**: o `pip install` roda no arranque e grava na camada gravável do container, que o `docker restart` preserva. Para largar um pacote é preciso `docker compose up -d --force-recreate`. Está documentado no topo do compose.

### Corrigido
- **A API caiu em loop de reinício durante esta mudança.** O `python-multipart` vinha de carona com o Streamlit; sem ele, o FastAPI recusa a rota `POST /anexos` já no import. Agora está declarado explicitamente no `requirements-api.txt`. Foi exatamente o risco que o comentário do `requirements-web.txt` descrevia — só que a quebra veio de uma **remoção**, não de um upgrade.

### Adicionado
- **Job de CI `dependencias-de-producao`**: instala, em ambiente limpo, exatamente o que cada container instala e **importa o ponto de entrada** — que é o que o container faz ao arrancar, e onde o FastAPI valida as dependências das rotas. Também falha se o Streamlit voltar a aparecer nessas cadeias.
  O job existente não pegaria o incidente acima: ele instala `requirements-dev.txt`, que traz o Streamlit e, com ele, tudo que vinha de carona.

### Notas técnicas
- Ordem seguida para não derrubar o sistema sem rede: arquivos de dependência enviados **antes** de tocar em qualquer container; containers recriados **um de cada vez**, verificando cada um. Foi assim que a falha da API apareceu isolada e com o executor já de pé.
- Verificado depois: nenhum dos três containers tem Streamlit, todas as rotas respondem (leitura 200, configuração 200 com senha e 401 sem), e o upload de anexo — a rota que quebrou — voltou a gravar.

## [1.31.0] — 2026-08-05 — o React assumiu a porta 4500

### Alterado
- **O front React é a interface do sistema**, na **4500** — a porta para onde o domínio já aponta, então nada precisou mudar em DNS ou proxy. A 4700 deixou de ser usada.
- **O Streamlit foi aposentado, não removido.** O container `otrs_streamlit_app` fica parado e declarado no compose; o `app.py` segue no repositório.

### Por que o Streamlit continua instalado
Ele é o caminho de rollback, e não é um detalhe de zelo: o Streamlit fala **direto com o banco, num processo só**, enquanto o React depende de **dois** (`otrs_web` e `otrs_api`). A superfície de falha da interface dobrou. Voltar é:

```bash
docker stop otrs_web && docker start otrs_streamlit_app
```

Cerca de 40s, o tempo do `pip install`. As duas não podem rodar juntas — disputariam a 4500. A política `unless-stopped` faz o Streamlit **continuar parado** depois de um reboot, que é o comportamento desejado: parado de propósito, não por acidente.

### Notas técnicas
- Antes da troca, um chamado real foi criado **pelo caminho do React** em produção: pai `2026080562000777`, filho `2026080562000786`, 62 segundos, atraso 0. Era o único trecho ainda não provado — a auditoria de paridade da v1.30.0 comparava telas, não uso real.
- O payload usado no teste não foi escrito à mão: foi **capturado do próprio React**, interceptando o `fetch` na tela local, e reenviado à produção. Assim o que chegou ao OTRS é o que o front gera, não uma aproximação.
- O mapeamento foi conferido no destino: `data_obra: "2026-08-06"` chegou como `06/08/2026`, a regional foi resolvida como `Alto Paranaíba` (se não estivesse mapeada, o robô teria parado depois de criar o pai) e o acento de `08:00 às 17:00` sobreviveu à volta inteira.
- Parar o Streamlit não afeta a criação de chamados: `OTRS_BOT_SEM_EXECUTOR=1` já estava no `.env` e quem executa é o container `otrs_executor`, que não foi tocado.

## [1.30.0] — 2026-08-04 — paridade entre as duas interfaces

### Adicionado
- **Agendamentos encerrados** na aba Agendados do front, com as mesmas 8 colunas do Streamlit (#, previsto, executado em, cidade, status, pai, filho, erro), mais recentes primeiro.
- No Histórico do front, três coisas que faltavam: **"Mostrar estado detalhado do OTRS"** (o texto cru do estado), a coluna **"Avisado?"** e o **painel de notificações de WhatsApp**.
- Em Configurações → Notificações, o aviso de **cobertura**: quantas regionais estão sem supervisor e quantas cidades cairiam só na cópia fixa.
- `executado_em` no modelo de agendamento da API, que a lista de encerrados precisa.

### Segurança
- O resumo das notificações entrou em `GET /historico` com **contagens apenas** (`{"ok": n, "falhas": n}`) — nunca o telefone. É o que a coluna "Avisado?" precisa, e mantém a rota livre de autenticação. O detalhe, com os números, segue em `GET /notificacoes/enviadas`, protegido pela senha do painel. Há teste que falha se um número vazar para o histórico.
- Por isso o painel de envios só aparece no Histórico quando o operador **já entrou em Configurações** naquela sessão; sem isso, a aba mostra uma linha explicando onde vê-lo. É a única divergência de comportamento em relação ao Streamlit, que exibe os números sem pedir senha — preferi manter a proteção que a API já tinha a afrouxá-la por simetria.

### Notas técnicas
- Auditoria de paridade feita widget a widget, comparando `app.py` com `web/src`: 49 itens conferidos nas cinco abas, **nenhuma lacuna restante**. As quatro encontradas nesta rodada foram exatamente as corrigidas acima.
- 234 testes (eram 231). A não-exposição do telefone foi conferida por mutação.

### Corrigido depois (mesma data)
- O remarcar do front virou **data e hora separadas**, como no Streamlit — e sem o botão "Remarcar" que abria a edição: os campos ficam sempre visíveis, já preenchidos, e "💾 Salvar" aplica. Junto veio a checagem de data no passado com a mesma mensagem, e o `step` de 1 minuto no campo de hora: sem ele o navegador esconde os minutos e não daria para gravar horários como 12:29, que aparecem nas notificações.

## [1.29.0] — 2026-08-04

### Adicionado
- **Histórico do front completo**: botão "Atualizar agora", hora exata da última verificação com o "há quanto tempo", o intervalo da atualização automática, e os **números dos chamados como links** que abrem direto no OTRS.
- **`GET /status`** — reúne numa chamada só o que o cabeçalho do Histórico precisa: última verificação, intervalo, pedido pendente, quantos faltam verificar e o modelo de URL do chamado. Três requisições viraram uma.
- **`POST /status/atualizar`** — o "atualizar agora" pela API. Não aciona o robô: grava um pedido que o executor atende no ciclo seguinte, como manda a regra desde a v1.25.0. Há teste que falha se alguém instanciar o `OTRSRobot` na rota.

### Notas técnicas
- O `url_chamado` mora em `GET /status` porque é o mesmo assunto — o endereço para abrir o chamado cujo estado se acompanha — e evita uma rota só para um template. Não é segredo: quem usa o sistema já conhece o endereço do OTRS. Sem `{numero}` no modelo, a célula vira texto simples em vez de link quebrado, igual ao Streamlit.
- O pedido é **idempotente** e o botão fica desabilitado enquanto ele está em pé; a tela consulta a cada 3s e se recupera sozinha quando o executor atende, recarregando a tabela — os status mudaram. É o mesmo desenho (e a mesma razão) da correção v1.25.1: sem retorno visível, o operador clica de novo e cada clique custa uma sessão do OTRS.
- Pedir atualização sem nenhum chamado aberto **não** registra pedido — abrir o navegador para não verificar nada é desperdício puro.
- 231 testes (eram 221). A idempotência do pedido foi conferida por mutação.

## [1.28.1] — 2026-08-04

### Adicionado
- **As três métricas do Histórico no front**: Abertos, Fechados e Solicitações, como no Streamlit. Antes havia só uma linha de texto discreta.

### Notas técnicas
- A contagem é de **chamados**, não de solicitações: cada solicitação gera um pai e um filho, e é por isso que abertos + fechados dá o dobro das solicitações (23 + 117 = 2 × 70, em produção). Contar por linha daria um número menor — e dois painéis sobre o mesmo banco discordando é pior que qualquer um dos dois isoladamente. Conferido com dados montados de propósito: a fórmula do núcleo e a tela deram 3 / 5 / 4.
- As métricas refletem o **total**, não o filtro aplicado — igual ao Streamlit. Filtrar por "só abertos" muda a tabela, não os números.

## [1.28.0] — 2026-08-04 — o front ganhou Configurações e Changelog

### Adicionado
- **Aba Configurações no front**, com as três sub-abas do Streamlit: Parâmetros do `.env` (incluindo a conversão da senha do painel para hash), Cidades e Notificações — esta última com supervisores, supervisor por regional, exceções por cidade, cópia fixa e o simulador "Quem receberia?".
- **Aba Changelog**, com o Markdown renderizado como elementos React.
- **`GET /changelog`** na API (leitura livre; o arquivo é público no repositório).

### Segurança
- **O proxy deixou de bloquear as rotas de configuração** e passou a repassar o `X-Painel-Senha`. Era o que faltava para a aba existir, e implica que a senha do painel agora trafega do navegador — o mesmo que já acontece no campo de senha do Streamlit, mas continua sendo motivo para não publicar estas portas fora da LAN sem TLS.
- Note a **assimetria entre os dois segredos**, que é proposital: o `X-API-Key` é **injetado** no servidor e nunca chega ao navegador; a senha do painel é **repassada**, porque só o usuário a conhece. Guardá-la no servidor faria do front um segundo lugar de onde configurar sem saber a senha.
- A senha fica em `sessionStorage` (some ao fechar a aba), nunca em `localStorage`. O bloqueio de cinco tentativas é do servidor e **compartilhado** com o Streamlit: errar aqui tranca lá.
- O Changelog é renderizado **como elementos React, sem `innerHTML`** — não há caminho para injeção de marcação, e evita 40 KB de biblioteca no bundle para uma aba só.

### Corrigido
- **O front dizia "API fora do ar" quando o sistema estava doente.** `GET /saude` responde 503 de propósito, com os problemas no corpo, mas o cliente HTTP genérico tratava qualquer não-2xx como falha — então a tela escondia exatamente a informação que existe para aparecer nessa hora. Agora essa rota lê o corpo independente do status.

### Notas técnicas
- 8 testes novos para o proxy, cobrindo o contrato de cabeçalhos. Um deles não tinha dentes na primeira versão: conferia `headers["X-API-Key"]` numa caixa fixa, e como os cabeçalhos do cliente chegam em minúsculas, um filtro furado deixaria **as duas** chaves no dicionário sem o teste notar. Agora a checagem é insensível a caixa e exige valor único.
- 221 testes (eram 212).

## [1.27.0] — 2026-08-04 — front em React na porta 4700 (experimental)

### Adicionado
- **`web/`** — front em React (Vite, sem framework de UI), cobrindo o fluxo do operador: Formulário com fila, Agendados e Histórico. Roda na **4700**, ao lado do Streamlit na 4500 — as duas interfaces convivem sobre o mesmo banco e o mesmo executor.
- **`web_server.py`** — quarto ponto de entrada: serve o bundle e faz proxy de `/api` para a API interna.
- Serviço `web` (`otrs_web`) no `docker-compose.yml`.

### Notas técnicas
- **A API continua escutando só em `127.0.0.1`.** Quem fala com ela é o `web_server.py`, não o navegador. Foi o que decidiu o desenho: expor a API para o front alcançá-la significaria abrir na rede um serviço que tem rotas capazes de gravar o `.env`.
- **O `X-API-Key` não vai para o navegador** — é injetado no proxy. Colocá-lo no bundle o entregaria a qualquer um com o devtools aberto; não existe "esconder" em código que roda no cliente. Verificado: o token não aparece em nenhum arquivo do `dist`.
- **Não há CORS**, porque não há origem cruzada. O `OTRS_API_CORS_ORIGINS` continua existindo para o caso de um front em outra máquina, mas não é usado neste desenho.
- **As rotas de configuração são bloqueadas no proxy** (403 em `/config`, `/notificacoes` e `/cidades/{empresa}`). Elas exigem a senha do painel, que este front não pede — repassá-la é decisão de desenho própria, não efeito colateral de um proxy.
- O front **não aciona o robô**, como nenhuma interface faz desde a v1.25.0: `POST /execucoes` enfileira e o painel acompanha por polling de 2s, parando quando termina.
- O bundle tem 210 KB (66 KB comprimido) e o build roda fora do servidor — o `dist/` sobe junto com o código, pelo bind mount.

### Escopo
Configurações (credenciais, cidades, supervisores) continuam **só no Streamlit**. É o que exige a senha do painel e o que menos se usa no dia a dia — não valia atrasar o resto por ela.

## [1.26.0] — 2026-08-04 — o sistema avisa quando algo vai mal

### Adicionado
- **`core/saude.py`** e um `GET /saude` que **responde 503 quando há problema**. Antes a rota devolvia sempre 200, o que a tornava inútil como alarme: dizia apenas que o processo da API estava de pé — justamente o que nunca deu problema. O Uptime Kuma, que já está instalado neste servidor, agora tem onde apontar.
- **Alerta de disco por WhatsApp**, com limiar de 90%, cooldown de 6h e reset quando normaliza (para a próxima subida avisar na hora, não em seis horas). O disco já encheu uma vez e derrubou **outros serviços do mesmo host**; hoje nada avisava.
- **Sinal de vida do executor**: ele carimba a cada ciclo, e o diagnóstico reclama quando o carimbo envelhece. Era o ponto cego mais perigoso — executor morto é silencioso: a tela segue aceitando pedidos e eles simplesmente não saem.
- Diagnóstico também pega **fila travada** (agendamento vencido há mais de 30 min), que o sinal de vida sozinho não enxerga: executor vivo mas emperrado.
- **Registro estruturado das notificações de WhatsApp** (tabela `notificacoes_enviadas`): quem recebeu, quando, com anexo ou não, e o erro quando falhou. Uma linha por **destinatário**, não por chamado — o agregado esconderia justamente quem ficou sem o aviso. O resultado do envio existia só no arquivo de log, que rotaciona a 20 MB: não dava para responder "o supervisor foi avisado do chamado X?" alguns dias depois.
  - Coluna **"Avisado?"** no Histórico e um painel com o detalhe de cada envio; `GET /notificacoes/enviadas` (protegida — a resposta traz telefone de gente).

### Alterado
- **`Dockerfile` removido.** Descrevia um build que ninguém usava (`python:3.11-slim`, porta 4000) enquanto produção roda `cimg/python:3.11-browsers` na 4500 — e o compose nem tem `build:`, usa `image:` com `pull_policy: never`. Um arquivo errado é pior que arquivo nenhum.
- **`docker-compose.yml` passou a declarar os três serviços.** A inspeção revelou algo mais grave que o drift do Dockerfile: `otrs_executor` e `otrs_api` foram criados com `docker run` e **não têm rótulo de compose nenhum** — não existiam em arquivo nenhum, e o comando exato para recriá-los só existia dentro do próprio container em execução.

### Notas técnicas
- Os limites do diagnóstico são folgados de propósito (7 min sem sinal, 30 min de atraso): uma execução real segura o laço por 2-4 minutos, e alarme que grita à toa é alarme que se aprende a ignorar. Há teste para exatamente esse caso.
- O alerta e o registro são **best-effort**, como todo o resto do WhatsApp neste projeto: falha ao gravar a auditoria não pode reverter um chamado que já foi criado, e alerta que não sai não pode derrubar o executor.
- Três testes da API que usavam `/saude` como sonda de "leitura é livre" passaram a usar `/cidades`: a rota agora depende da saúde do sistema, e misturar as duas coisas faria o teste falhar por motivo alheio à autenticação.
- **Corrigido de passagem**: o rodapé mostrava v1.25.0 rodando código v1.25.1. O bump trocou a primeira ocorrência da string, que era um comentário, não a legenda.
- 212 testes (eram 183). As proteções novas conferidas por mutação.

## [1.25.1] — 2026-08-04

### Corrigido
- **O Histórico não mostrava a hora da última verificação.** Dizia "agora há pouco" ou "há 6h"; agora mostra `04/08/2026 às 10:24 (há 12 min)`.
- **Clicar em "Atualizar agora" não dava retorno nenhum, e o clique repetido virava consulta repetida.** Aconteceu em produção logo depois do deploy da v1.25.0: como a tela não mudava depois do clique (o botão só registra um pedido, e os status realmente não tinham mudado), o operador clicou de novo — e o executor rodou **quatro consultas do mesmo dado em doze minutos**, quatro sessões do OTRS à toa. Três coisas mudaram:
  - O bloco virou um `st.fragment` que se atualiza a cada 3s **enquanto há pedido em pé**, mostrando "Atualização pedida às HH:MM — leva cerca de um minuto". Quando o executor atende, a página recarrega sozinha e a hora nova aparece.
  - O botão fica **desabilitado** enquanto o pedido está pendente.
  - `pedir_atualizacao_de_status()` ficou **idempotente**: havendo pedido pendente, mantém o original em vez de gravar outro. Dois pedidos não fazem o executor consultar duas coisas — fazem consultar a mesma coisa duas vezes.
- `pedido_de_status_pendente()` trata arquivo corrompido como "sem pedido", em vez de derrubar a aba, e o executor ainda consegue limpá-lo para não ficar preso.
- O registro e o atendimento do pedido agora vão para o log — sem isso, não havia como investigar essa sequência de consultas repetidas depois do fato.

### Notas técnicas
- A checagem de intervalo estava correta o tempo todo (medida no container: `bloqueia? True`); quem passou por cima foi o `forcado=True` de cada pedido. O bug era de interface, não do periódico.
- 183 testes (eram 179). A idempotência foi conferida por mutação.

## [1.25.0] — 2026-08-04 — status do OTRS se atualiza sozinho

### Alterado
- **O status dos chamados passou a ser consultado pelo executor, a cada 6h.** Antes só acontecia quando alguém clicava no botão do Histórico — e em produção o último dado tinha **4 dias**. O modelo que depende de lembrar de clicar não mantinha nada atualizado.
- **O botão "Atualizar agora" não roda mais o robô na sessão**: registra um pedido que o executor atende no ciclo seguinte. Era o **último** ponto em que a interface dirigia o Selenium direto — o `app.py` não tem mais nenhuma referência ao `OTRSRobot`, e há teste que falha se voltar a ter.
- O Histórico agora mostra *"verificado há Xh"* em vez de pedir um clique.

### Notas técnicas
- **Não virou um tipo novo de trabalho na fila, de propósito.** A fila guarda agendamentos, e `agendamentos_a_executar()` decide entre executar e mandar para revisão comparando a `data_obra` — que uma consulta de status não tem. Dar um `tipo` ao registro obrigaria a blindar justamente o caminho que abre chamado de verdade, para ganhar uma leitura informativa. O periódico entrega o mesmo resultado sem tocar nesse código.
- **A consulta cede lugar para a criação de chamado, sempre**: roda só depois de a fila esvaziar, e se `adquirir_lock_automacao()` estiver ocupada ela desiste e tenta na rodada seguinte. Uma consulta atrasada não custa nada; um chamado atrasado custa.
- Teto de 30 chamados por rodada (`OTRS_STATUS_MAX_POR_RODADA`), para o tempo segurando a trava ser previsível mesmo com o histórico crescendo. O resto vai na rodada seguinte, mais antigos primeiro.
- Falha na consulta só vai para o log — nunca derruba o laço nem atrapalha a fila. O pedido é apagado **antes** de rodar, senão uma falha o faria ressuscitar a cada 15s.
- Nenhum estado novo guardado para saber quando foi a última verificação: `verificacao_mais_recente()` deriva do `status_verificado_em` que já existe em cada linha do histórico. Como o carimbo é gravado no formato de exibição, a comparação converte linha a linha — como texto, "31/07" seria maior que "04/08".
- Cada rodada consome uma sessão do OTRS e o Znuny limita sessões simultâneas por usuário; o logout no `finally` continua obrigatório. De 6 em 6 horas é irrelevante, mas seria problema com `OTRS_STATUS_INTERVALO_H` em minutos.
- 179 testes (eram 164). As quatro proteções foram conferidas por mutação. Uma delas não falhava: o teste do intervalo passava porque o dublê fechava todos os chamados na primeira rodada e a segunda parava por falta de trabalho, sem exercitar o intervalo.

## [1.24.0] — 2026-08-04 — configurações pela API

### Adicionado
- **8 rotas de configuração**, espelhando a aba Configurações: `POST /config/acesso` (a tela de login de um front), `GET|PUT /config` (o `.env`), `POST /config/senha/proteger` (converte a senha do painel para hash), `PUT /cidades/{empresa}`, `GET|PUT /notificacoes` e `GET /notificacoes/simular` (o "Quem receberia?").
- **Segundo nível de segredo**: as rotas de configuração exigem `X-Painel-Senha` **além** do `X-API-Key`, com o mesmo bloqueio de 5 tentativas da aba. Não são o mesmo privilégio — o token autoriza abrir chamado, enquanto estas rotas alcançam o `.env`, onde mora a senha do OTRS. Com um segredo só, qualquer front que guardasse o token para criar chamados poderia reescrever as credenciais do robô.
- Validação que a tela não faz, por não ter um humano olhando: timeout precisa ser inteiro positivo. Um `TIMEOUT_PADRAO=abc` só apareceria como falha do robô no meio de uma execução, longe da causa.
- `validar_config_painel()`, `validar_mapa_cidades()` e `validar_notificacoes()` no núcleo — as regras passam a valer para os dois pontos de entrada, em vez de existirem só dentro do `app.py`.

### Corrigido
- **Cidade cadastrada não aparecia até reiniciar o processo.** `salvar_cidades_por_empresa()` gravava o arquivo mas não mexia no `CIDADES_POR_EMPRESA` em memória, que é lido pelo formulário. Agora o mapa é atualizado **no lugar** (`clear`/`update`, não rebind — quem fez `from core import CIDADES_POR_EMPRESA` segurou uma referência ao objeto). Vale para o processo que gravou; os outros dois containers seguem com a versão do arranque até reiniciarem.

### Segurança
- **Lista fechada de chaves graváveis** (`CHAVES_EDITAVEIS_PAINEL`). Com chave livre dava para fixar `OTRS_API_TOKEN` num valor conhecido e se autorizar sozinho, ou regravar `SENHA_PAINEL_ADMIN` em texto puro desfazendo o hash. O modelo usa `extra="forbid"`: o padrão do Pydantic é **ignorar** campo desconhecido, o que faria a API responder 200 a um pedido que ela descartou pela metade.
- **A senha do OTRS nunca sai na leitura** — `GET /config` devolve `SENHA: null` e `senha_configurada: true/false`.
- `SENHA` em branco significa **manter**, como na aba. Apagar a credencial por omissão deixaria o robô sem login na próxima execução.
- `POST /config/senha/proteger` usa a senha do próprio cabeçalho, já validada: a rota não aceita senha nova, para não virar um jeito de trocar a senha do painel sem saber a atual.
- **O `.env`, `cidades.json`, `notificacoes.json` e o arquivo de lockout passaram a ser isolados na suíte de testes.** Não eram: um teste destas rotas teria reescrito os arquivos reais do projeto, com as credenciais do OTRS dentro. Há um teste que falha se esse isolamento quebrar.

### Notas técnicas
- **Atualizar o status do Histórico ficou de fora de propósito** — é a única operação da aba sem rota. Ela abre uma página do OTRS por chamado e não cabe numa requisição HTTP; precisaria de um tipo novo de trabalho na fila, que hoje só sabe criar chamado. Um teste falha se alguém tentar resolver isso instanciando o robô numa rota.
- 164 testes (eram 130), sendo 34 só de configuração. Os testes de segurança foram conferidos por mutação: quebrando a proteção de propósito, três deles falham. Dois não falhavam na primeira versão e foram corrigidos — um checava só o conteúdo do `.env`, sem o status, e passava tanto no caminho certo quanto no 422.

## [1.23.0] — 2026-08-03 — a tela usa a fila

### Alterado
- **"Iniciar Automação" agora ENFILEIRA em vez de rodar na sessão.** O robô passa a ser sempre executado pelo executor, nunca dentro do processo que desenha a tela. A fila existia desde a v1.21.0, mas só a API a usava — o operador não via benefício nenhum dela.
  - O segundo operador recebia **"já existe uma automação em andamento"** e tinha que tentar de novo, na mão, sem saber quando. Agora recebe **"você é o 2º da fila"** e o pedido dele executa sozinho quando chegar a vez.
  - A tela deixou de ficar presa por 2-4 minutos. Dá para **fechar o navegador** que o chamado é criado do mesmo jeito — antes, fechar a aba no meio matava a execução.
- **"Criar agora" (aba Agendados) também só enfileira.** Antes ele rodava o robô na sessão e disputava a trava com o executor; agora `antecipar_agendamento()` apenas puxa a hora marcada para agora, e quem executa continua sendo o executor.

### Adicionado
- **Painel de acompanhamento** no Formulário, que se atualiza sozinho a cada 2s (`st.fragment`): posição na fila, a mensagem atual do robô durante a execução, e no fim os números do chamado pai e do filho. Para de consultar o banco quando termina.
- Aviso de **executor parado**: passando 90s na frente da fila sem começar, a tela diz que o container `otrs_executor` pode estar fora e deixa claro que o pedido não se perde.
- **`POST /agendamentos/{id}/executar`** — o "criar agora" pela API, que faltava. Responde 409 se a execução já estiver em andamento.
- `antecipar_agendamento()` no núcleo, usado pelos dois.

### Notas técnicas
- `antecipar_agendamento()` só alcança `AG_STATUS_EDITAVEIS`. Rebaixar para `pendente` algo que já está `executando` faria o executor reivindicar de novo e **abrir um segundo chamado igual** — a mesma razão que impede cancelar e remarcar em voo (v1.21.1).
- O painel usa `st.rerun(scope="app")`: dentro de um fragmento o `st.rerun()` padrão recarrega só o fragmento, e ele voltaria a se desenhar mesmo depois do "Fechar".
- A limpeza dos arquivos temporários saiu da tela: quem cria o agendamento **move** os anexos para `agendamentos_anexos/`, então apagar ali destruiria o anexo do próprio pedido.
- O `app.py` não adquire mais a trava de automação — quem serializa os robôs é o executor, que já fazia isso.
- 130 testes (eram 123). Verificado na tela: fila com posição, execução em andamento com progresso, sucesso com os números, aviso de executor parado e o "criar agora" da aba Agendados.

## [1.22.0] — 2026-08-03 — upload de anexo pela API

### Adicionado
- **`POST /anexos`** — recebe um arquivo e devolve um `id`. Os modelos de criação (`POST /execucoes` e `POST /agendamentos`) ganharam o campo `anexos`, uma lista desses ids. Era a maior lacuna para um front próprio: sem isso não dava para anexar a foto da localização, que é o campo de que a equipe de campo mais depende.
- Envio em **duas etapas** de propósito: um formulário React sobe o arquivo assim que o usuário escolhe, mostrando progresso, e depois manda o resto em JSON limpo. Multipart no corpo inteiro bagunçaria o schema, e base64 custaria 33% a mais de tráfego com o arquivo todo em memória.

### Notas técnicas
- **Nada que o cliente manda vira caminho em disco.** O nome enviado serve apenas para descobrir a extensão; o arquivo é gravado como `<uuid>.<ext>`, com extensão vinda de lista fechada (`.png`, `.jpg`, `.jpeg`, `.pdf`). Isso elimina de uma vez path traversal, colisão entre uploads e caractere estranho no sistema de arquivos.
- `caminho_de_upload()` **não confia em inspecionar a string**: monta o caminho, resolve links com `realpath` e confirma que o resultado está mesmo dentro de `temp_uploads/`. Testado com `../../../etc/passwd.png`, `..\..\.env.png`, caminho absoluto e subpasta — todos recusados.
- Teto de **15 MB** por arquivo, e arquivo vazio é recusado. O servidor já teve o disco lotado uma vez e derrubou os demais serviços do host; um cliente com defeito não pode repetir isso.
- O upload fica em `temp_uploads/`, encaixando no fluxo que já existia: **não usado**, é varrido pela limpeza de 24h; **usado**, a criação o MOVE para `agendamentos_anexos/`, fora da varredura — senão um agendamento para daqui a 10 dias perderia a foto.
- Anexo informado mas inexistente faz a criação **falhar com 422**, em vez de criar o chamado sem a foto em silêncio.
- 123 testes (eram 104), sendo 19 só de anexo.

## [1.21.1] — 2026-08-03

### Corrigido
- **Dava para cancelar e remarcar uma execução que o robô já estava rodando.** `cancelar_agendamento()` e `atualizar_datahora_agendamento()` aceitavam o status `executando`, e cada um estragava de um jeito:
  - **cancelar em voo** apagava os anexos que a notificação de WhatsApp ainda usaria (ela roda *depois* de criar o chamado) e o `_finalizar_agendamento` sobrescrevia o "cancelado" ao terminar — o operador achava que cancelou enquanto um chamado nascia no OTRS.
  - **remarcar em voo** era pior: devolvia o status para `pendente`, e o executor podia reivindicar de novo e rodar um **segundo robô sobre os mesmos dados** — exatamente o chamado duplicado que a reivindicação atômica existe para impedir, reintroduzido por outra porta.
- Os dois agora usam `AG_STATUS_EDITAVEIS` (`pendente`, `revisao`), e a API responde **409 explicando** em vez de recusar mudo. Uma execução em voo não tem como ser desfeita: o chamado já está sendo criado do outro lado.
- O bug era alcançável desde a v1.18.0 pelo botão da tela, mas a janela era pequena. Com a fila exposta na API — onde um front naturalmente ofereceria "cancelar" — passaria a ser provável.

### Adicionado
- **`PUT /agendamentos/{id}`** — remarcar pela API. Era uma das três ações da tela de agendados que só existia no Streamlit; sem ela um front não teria paridade.

### Notas técnicas
- 104 testes (eram 97). O segundo bug (remarcar) foi encontrado **pelo teste do primeiro**: ao cobrir o cancelamento, escrevi o caso equivalente para remarcar e ele falhou — mesma família, outra função.

## [1.21.0] — 2026-08-03 — fila de execução na API

### Adicionado
- **`POST /execucoes`** — enfileira a criação de um chamado e devolve o id, respondendo **202 Accepted** (não 201: o chamado ainda não existe, o pedido só entrou na fila).
- **`GET /execucoes/{id}`** — estado para o front pesquisar em laço: `status`, `terminou`, `posicao_na_fila`, `progresso` (última mensagem do robô), `iniciado_em`, e os números do chamado quando pronto.
- **`GET /execucoes`** — a fila: o que está rodando e o que já venceu, na ordem de execução. Agendamento marcado para o futuro **não** aparece — ele espera data, não vez.
- **CORS configurável** por `OTRS_API_CORS_ORIGINS` (lista separada por vírgula). Sem isso o navegador bloqueia um front em React antes mesmo da chamada sair. Nunca `*`.
- Colunas `progresso`, `progresso_em`, `iniciado_em` e `origem` em `agendamentos` — criadas pelo mecanismo de migração da v1.20.3, que assim teve seu primeiro uso real.

### Alterado
- O executor **encadeia execuções quando há fila**, em vez de dormir o ciclo inteiro entre uma e outra. Três pedidos enfileirados saem em sequência, não com um intervalo de espera entre cada.
- `EXECUTOR_INTERVALO_S` passou a ser configurável (`OTRS_EXECUTOR_INTERVALO_S`, padrão 15s). Para agendamento em D-1 a latência é irrelevante; para alguém esperando na tela, 60s é uma eternidade.

### Corrigido
- `posicao_na_fila()` e a listagem desempatam pelo `id`. Vários pedidos no mesmo segundo recebem `executar_em` idêntico (o ISO tem precisão de segundos) — sem desempate, três itens na fila reportavam posição 0 cada e a ordem variava entre consultas. Encontrado por teste, não em produção.

### Notas técnicas
- **Não foi criada fila nova.** Uma execução imediata é um agendamento com `executar_em = agora`; quem consome continua sendo o executor, um robô por vez, serializado pela reivindicação atômica e pela trava de automação. Inventar uma segunda fila significaria repetir — e provavelmente errar — a proteção contra chamado duplicado que já existe e já tem teste com duas threads disputando o mesmo registro.
- **A requisição HTTP continua sem acionar o robô**, e há teste que falha se alguém fizer isso. É o que impede a rota de bloquear por 2-4 minutos.
- Verificado de ponta a ponta com o executor real consumindo três pedidos: as janelas de execução foram `0.00→0.61s`, `0.62→1.23s`, `1.24→1.85s` — **sem sobreposição**, que é o requisito de uma janela por vez.
- 97 testes (eram 88).

## [1.20.3] — 2026-08-03

### Corrigido
- **A tabela `agendamentos` não tinha mecanismo de migração.** Só existia `CREATE TABLE IF NOT EXISTS`: acrescentar uma coluna faria um banco já existente (como o de produção) manter o schema antigo **em silêncio**, e o app quebraria no primeiro `INSERT`. A tabela `chamados` já tinha isso desde a v1.5.0 — a assimetria passou despercebida quando `agendamentos` nasceu na v1.18.0.
- `_garantir_colunas(conn, tabela, colunas)` unifica o mecanismo para as duas tabelas. Para acrescentar coluna agora basta declará-la em `_COLUNAS_STATUS` ou `_COLUNAS_AGENDAMENTOS`.

### Notas técnicas
- **Alembic foi avaliado e descartado**, por três motivos concretos: (1) é ferramenta do SQLAlchemy e o traria junto, num projeto que usa `sqlite3` puro e reinstala as dependências a cada restart do container; (2) no SQLite ele contorna os limites do `ALTER TABLE` **recriando a tabela** — exatamente o que este projeto proíbe, porque há dados de produção nela; (3) exigiria `stamp` no banco existente e transformaria a migração em passo obrigatório de deploy, hoje automática na primeira conexão. Com 2 tabelas, 1 banco, 1 ambiente e 2 mudanças de schema em toda a vida do projeto, o custo não se paga. Passaria a valer com PostgreSQL, SQLAlchemy como ORM, ou migrações com backfill.
- 88 testes (eram 85). Os três novos foram verificados **removendo a chamada de migração** e confirmando que falham — não passam por acidente.

## [1.20.2] — 2026-08-03

### Adicionado
- **Integração contínua** (`.github/workflows/testes.yml`): a cada push na `main`, o GitHub Actions instala as dependências, roda o `pyflakes` e a suíte de testes. Usa **Python 3.11**, a mesma versão do container de produção — testar no que o servidor executa vale mais que cobrir versões que ninguém roda.
- O `pyflakes` está no CI por mérito próprio: durante a extração do `core/` ele pegou três bugs que os testes não pegariam, incluindo um nome indefinido num caminho atrás da senha do painel, que não dá para exercitar clicando.

### Corrigido
- `core/__init__.py` declara **`__all__`** (89 nomes, gerado dos próprios imports). Sem isso o `pyflakes` acusava "imported but unused" em cada reexportação e reprovava o CI de cara — e o `# noqa: F401` que estava lá **não resolve**, porque o pyflakes não interpreta essa marcação. O `__all__` é a forma correta de declarar reexportação intencional.
- Dois f-strings sem placeholder no `app.py` (o prefixo `f` não fazia nada).

### Notas técnicas
- **O CI avisa, não impede.** O deploy continua manual (cópia de arquivo + restart do container), então um resultado vermelho não bloqueia a subida — e se o push for seguido de deploy imediato, o aviso chega depois. O valor é ser seguro contra esquecimento, não portão. Fechar essa lacuna exigiria verificação no próprio processo de deploy, que ficou no backlog.

## [1.20.1] — 2026-08-03

### Corrigido
- **A mensagem de WhatsApp mostrava a data do envio, não a da obra.** Um chamado aberto em 03/08 para obra em 04/08 avisava `Data: 03/08/2026` logo abaixo de um assunto dizendo `Troca de postes 04/08/2026` — duas datas diferentes para a mesma obra, e o supervisor recebia a errada.
- A linha usava `agora.strftime(...)` em vez de `dados['data']`. O bug existia desde a v1.6.0, mas só aparece quando o chamado **não** é criado no mesmo dia da obra — que passou a ser a regra com o agendamento em D-1. O caso reportado foi criado manualmente, então não dependia de agendamento.
- Curiosidade que ajudou a achar: o comentário logo abaixo já explicava que o *Horário* é o do chamado e não o do envio. A Data é que estava fora dessa regra.

### Notas técnicas
- 85 testes (eram 81). O novo `tests/test_whatsapp.py` fixa que **data e horário vêm do chamado** e que a **saudação** é a única coisa que depende de quando a mensagem sai — a distinção que o bug apagava.

## [1.20.0] — 2026-08-02 — executor como processo próprio e API HTTP

### Adicionado
- **`executor_main.py`** — o executor de agendamentos agora pode rodar como **processo próprio**, sem Streamlit. Resolve a lacuna registrada na v1.18.0: o Streamlit só executa o `app.py` quando alguém **abre a página**, então depois de um restart o executor embutido ficava parado até o primeiro acesso. Como processo, sobe junto com o container.
- **`api.py`** — API HTTP (FastAPI) sobre o mesmo `core/`: `/saude`, `/cidades`, `/horario/leitura`, `/agendamentos` (listar, criar, obter, cancelar) e `/historico`, com documentação automática em `/docs`. Base para um front em React e para integrações — por exemplo, criar agendamento a partir do e-mail da CEMIG, sem digitação.
- `core.rodar_executor()` — laço em primeiro plano, com `Event` de parada. O `executor_main.py` trata `SIGTERM`/`SIGINT` para encerrar com ordem no restart do container, em vez de morrer no meio de uma execução.

### Notas técnicas
- Os três pontos de entrada (`app.py`, `executor_main.py`, `api.py`) consomem o **mesmo `core/`**. Não há lógica duplicada: a API só traduz HTTP para chamadas do núcleo. Foi a extração da v1.19.0 que tornou isso possível.
- **A API não abre chamado na hora, de propósito.** Uma execução leva 2-4 minutos de Selenium e não cabe numa requisição HTTP; quem dispara continua sendo o executor. Existe teste que falha se alguém criar uma rota que acione o robô.
- **Segurança da escrita**: a primeira versão liberava POST/DELETE quando a origem parecia localhost. Isso é falsa segurança — atrás de um proxy reverso, que é como este sistema é publicado, `request.client.host` mostra o IP do **proxy** e todo mundo viraria "localhost". Trocado por token obrigatório (`OTRS_API_TOKEN` + cabeçalho `X-API-Key`, comparado com `compare_digest`). Sem token configurado, escrita fica **desligada** com resposta explicando o que fazer — melhor recusar que abrir por omissão. Leitura segue livre.
- `fastapi`/`uvicorn` ficam em `requirements-api.txt`, fora do `requirements.txt`: o container do Streamlit reinstala aquele arquivo a cada restart e não precisa de servidor HTTP.
- `configurar_logging(console=True)` manda o log também para o stdout. Os pontos de entrada que rodam como **serviço** (executor e API) usam isso: sem o handler de console, `docker logs otrs_executor` mostrava só a saída do `pip` e o processo rodava às cegas para quem opera. O Streamlit não usa — já tem a própria saída.
- 81 testes (eram 62): 6 do executor-processo e 13 da API.

## [1.19.0] — 2026-08-02 — lógica extraída para `core/`

### Alterado
- **A lógica saiu do `app.py` e virou o pacote `core/`**, que não importa Streamlit. O `app.py` passou de 3.133 para 1.133 linhas e é hoje só a interface. Nada mudou para quem usa o sistema — é preparação de estrutura.
- Motivação: qualquer coisa que precisasse da lógica sem a tela (executor em processo próprio, uma API HTTP, os próprios testes) esbarrava no fato de `import app` executar a interface inteira. Foi por isso que o executor de agendamentos nasceu como thread dentro do Streamlit em vez de processo separado.
- Módulos: `config`, `arquivos`, `cidades`, `notificacoes`, `horario`, `validacao`, `seguranca`, `banco`, `whatsapp`, `robo`, `executor`. O `core/__init__.py` é a API pública que o `app.py` consome.
- **Importar `core` deixou de ter efeito colateral.** O logging virou `configurar_logging()`, chamada pelo ponto de entrada — antes rodava no corpo do módulo, então qualquer import criava arquivo de log e apagava logs/uploads antigos.
- `carregar_cidades_por_empresa()` levanta `CidadesIndisponiveis` em vez de chamar `st.stop()`: quem decide como mostrar erro é a interface. O `app.py` traduz qualquer falha de carga do núcleo numa mensagem legível, papel que o antigo bloco de "imports seguros" cumpria.
- `obter_caminho_chromedriver()` usa `lru_cache` no lugar de `st.cache_resource`, e a thread do executor garante instância única pela checagem de nome de thread — nenhum dos dois depende mais de Streamlit.

### Corrigido
- `use_container_width` → `width="stretch"` nas ocorrências restantes (parâmetro depreciado com remoção marcada para 31/12/2025, já vencida).

### Notas técnicas
- A extração foi feita **movendo faixas de linha por script**, não reescrevendo código à mão, com verificação automática de que a união das faixas cobria exatamente as 2.011 linhas de lógica — sem buraco e sem duplicata. Nenhuma linha foi retipada.
- Três bugs que só existiriam depois do movimento foram pegos por verificação estática (`pyflakes`), não por sorte:
  - `BASE_DIR` e o `ConfigManager` usavam `__file__`, que passou a apontar para `core/`. O app procuraria `core/.env` e `core/cidades.json`; o login no OTRS falharia sem explicação.
  - `base64` e `mimetypes` ficaram sem import em `core/robo.py` (usados ao embutir imagem no corpo do chamado).
  - `FILA_ROT_POR_REGIONAL` ficou indefinido no `app.py`, o que quebraria a sub-aba **Cidades** — um caminho que fica atrás da senha do painel e não dá para exercitar clicando.
- Verificado que `core` importa e funciona **com o Streamlit bloqueado no `sys.meta_path`**, que é a prova de que o desacoplamento é real e não só aparente.
- Os 62 testes passaram antes e depois, e agora importam `core` direto: a suíte não passa mais pelo `app.py` nem pelo Streamlit.

## [1.18.0] — 2026-08-02 — agendamento de chamados

### Adicionado
- **Agendar chamado para uma data/hora futura**, em vez de criar na hora. A notificação da troca costuma chegar com dias de antecedência, mas o chamado só faz sentido perto da obra.
- Seletor **"Quando criar o chamado"** em *Detalhes do Chamado*: *Criar chamado agora* (padrão, comportamento de sempre) ou *Agendar chamado*.
- **Sugestão automática**: D-1 da data da obra, na hora extraída do campo **Horário**. Os dois campos são editáveis — a sugestão é só um ponto de partida.
- **Aba "🗓️ Agendados"** com contador no título, listando os pendentes com todos os dados, e permitindo **remarcar**, **cancelar** e **criar agora**. Vencidos aparecem destacados e já abertos.

### Notas técnicas
- `extrair_primeiro_horario()` lê o horário de um texto livre (o campo aceita "12:00 às 17:00", "08h", "Não informado", vazio). Dois cuidados que os testes cobrem: "primeiro" é **por posição no texto**, não por ordem dos padrões — em `"Das 8 às 17h"` o resultado é `08:00`, embora `17h` case com o padrão mais confiável; e hora inválida é descartada com a busca continuando, então `"25:00 e 12:00"` devolve `12:00`. Sem nada legível, cai em **07:00** e a tela avisa que o valor é padrão, não veio da notificação.
- Hora "crua" (sem `:` nem `h`) só é aceita colada a um marcador de intervalo (`"Das 8 às 17"`). Exigir o marcador é o que evita casar com quantidade de postes ou pedaço de data.
- Os anexos do agendamento vão para **`agendamentos_anexos/`**, fora de `temp_uploads/`. Aquele diretório é varrido a cada 24h e um agendamento para daqui a 10 dias perderia a foto da localização — seria o bug da v1.14.0 de volta por outro caminho. Coberto por teste que envelhece o arquivo em 10 dias e confirma que ele sobrevive.
- Tabela `agendamentos` no **mesmo** `historico.db`, criada por `CREATE TABLE IF NOT EXISTS` (nunca recriando nada). Testado contra um banco antigo, só com a tabela `chamados` e dados: a tabela nova aparece e os registros existentes ficam intactos.
- `executar_em` é gravado em **ISO-8601 com offset** (`2026-08-24T08:00:00-03:00`), que ordena e compara como texto — diferente do `DD/MM/YYYY HH:MM:SS` do histórico, que é formato de exibição.
- `executar_agendamento()` é deliberadamente **livre de `st.*`**: além do botão "criar agora", quem vai chamá-la é o executor em segundo plano (etapa 3), que roda sem contexto de sessão do Streamlit. Ela revalida os dados na hora de executar (a cidade pode ter sido removida do `cidades.json` no meio do caminho), respeita a trava de automação e, se outra execução estiver em curso, **adia em vez de marcar erro**.
- A `key` dos campos de agendamento carrega uma assinatura de `(data da obra + horário)`: enquanto elas não mudam, a edição manual do usuário permanece; quando mudam, a sugestão é recalculada. Mesmo idioma de key versionada que resolveu o bug do campo Horário na v1.2.0.

### Executor em segundo plano
- **Thread daemon** dentro do processo do Streamlit, acordando a cada 60s. Escolhida em vez de cron/systemd porque importar o `app.py` de fora dispara a UI inteira já no import — um agendador externo exigiria antes quebrar o monólito em módulos. O processo do Streamlit é o comando principal do container, então fica de pé continuamente e a thread vive junto.
- **Recuperação ao subir**: o primeiro ciclo já trata o que venceu enquanto o bot esteve parado, aplicando a política de atraso.
- **Log de auditoria** em uma linha por execução: `[executor] agendamento #N | previsto ... | real ... | atraso Xmin | resultado ... | pai ... | filho ...`.

### Política de agendamento vencido
- Venceu mas a **obra ainda não passou** → executa, registrando o atraso. O chamado continua útil para a equipe de campo.
- Venceu e a **obra já passou** → não executa sozinho; vira **"pendente de revisão"** com o motivo gravado. Abrir chamado de troca de poste para obra já realizada gera trabalho inútil na fila da equipe, o que é pior que não abrir.

### Corrigido
- `use_container_width` trocado por `width="stretch"` nas 10 ocorrências. O parâmetro estava depreciado **com remoção marcada para 31/12/2025** — data já passada. Ainda funcionava na 1.58 de produção, mas o `requirements.txt` permite `streamlit<2.0.0` e o container reinstala as dependências a cada restart: uma versão que finalmente removesse o parâmetro quebraria as tabelas do Histórico e o editor de supervisores no primeiro restart. As assinaturas foram conferidas na 1.58 de produção antes da troca (`st.button`, `st.dataframe` e `st.data_editor` aceitam `width`).
- Política de restart do container corrigida de `no` para `unless-stopped` (via `docker update`, sem recriar). O `docker-compose.yml` já declarava `unless-stopped`, mas o container em execução tinha `no` — mais um sintoma do drift de infra. Com agendamento isso deixou de ser detalhe: sem restart automático, um reboot do servidor deixaria os agendamentos sem disparar.

### Notas técnicas do executor
- **Reivindicação atômica** (`pendente → executando` por `UPDATE` condicional) antes de qualquer execução. Sem isso haveria janela para **chamado duplicado**: dois ciclos, ou o ciclo e o botão "criar agora", podem ler o mesmo agendamento pendente antes de qualquer um terminar — a trava de automação apenas serializa, e o segundo abriria o chamado de novo. Coberto por teste com duas threads disputando o mesmo agendamento, onde o robô é chamado uma única vez.
- Se a trava de automação estiver ocupada, o agendamento **volta para pendente e é adiado**, em vez de virar erro — marcar erro perderia o chamado.
- `destravar_execucoes_interrompidas()` devolve para `pendente` o que ficou preso em `executando` quando o processo morreu no meio. Roda só na subida, quando não pode haver execução real em curso. Vale porque só existe um container do app.
- A thread sobe via `st.cache_resource` (uma vez por processo — uma flag de módulo seria zerada a cada rerun), com checagem adicional por nome de thread, para o caso de alguém limpar o cache pelo menu do Streamlit e acabar com dois executores.

## [1.17.0] — 2026-08-02

### Alterado
- **Resolução do ChromeDriver e do navegador passou a considerar o que o sistema já tem.** Se existir um `chromedriver` instalado pelo sistema operacional, ele tem prioridade sobre o download do `webdriver_manager`. E, quando o navegador disponível é o Chromium (não o Chrome), o `binary_location` é apontado explicitamente.
- Isso corrige uma fragilidade que já mordeu na prática: o `webdriver_manager` baixa o driver por fora do gerenciador de pacotes e pode dessincronizar da versão do navegador instalado. Quando os dois vêm do mesmo pacote (`apt install chromium chromium-driver`), as versões batem por construção.

### Notas técnicas
- **Nada muda nos ambientes atuais**, e isso foi verificado, não deduzido:
  - **Produção (x86)**: não existe `chromedriver` de sistema no container — só `/usr/bin/google-chrome`. A busca não acha nada e cai no `webdriver_manager` (145.0.7632.117), com `binary_location` não definido, exatamente como antes.
  - **Windows local**: nenhum dos caminhos existe; segue pelo `webdriver_manager`.
  - **ARM64**: usa `/usr/bin/chromedriver` + `binary_location=/usr/bin/chromium`.
- A ordem de `NAVEGADORES_DO_SISTEMA` é intencional: `google-chrome` vem antes do `chromium`, para que onde há Chrome o Selenium continue resolvendo sozinho. O `binary_location` só é definido quando o navegador escolhido é Chromium — senão o Selenium procuraria por "google-chrome", não acharia, e falharia.
- Motivação: o Google **não publica build do Chrome para ARM64 Linux**, e o `webdriver_manager` (Chrome for Testing) também não tem driver ARM. Sem isso, o robô não roda em ARM de jeito nenhum.
- **Viabilidade ARM validada em hardware real** (Ampere Neoverse-N1, Ubuntu 24.04): o fluxo completo do robô passou — login, formulário, os 9 seletores críticos, a seleção de fila por nome entre 229 opções, o iframe do editor e o logout. Chromium 151 + ChromeDriver 151 pareados pelo apt. Ver `discovery-notes.md` §9.

## [1.16.0] — 2026-08-01

### Adicionado
- **PDF também vai por WhatsApp**, como documento. Antes só imagem era enviada e o PDF ficava apenas no chamado.

### Alterado
- `EvolutionWhatsApp.enviar_imagem()` virou `enviar_midia()`, escolhendo o `type` pela extensão: `"image"` para foto, `"document"` para PDF. O `filename` acompanha, porque é o que o WhatsApp mostra a quem recebe um documento.
- A notificação leva **um anexo por chamado**: a imagem tem preferência (é o que a equipe de campo precisa bater o olho); não havendo imagem, vai o PDF. Vale para todos os destinatários, supervisores incluídos.
- O log passou a registrar o anexo enviado e como (`Anexo enviado a Supervisor X como document: arquivo.pdf`).

### Notas técnicas
- O `type: "document"` foi confirmado por envio real antes de virar código: a Evolution GO responde `Type: DocumentMessage`. O Swagger dela só declara `type: string`, sem listar os valores aceitos — era essa incerteza que mantinha o recurso no backlog.
- Formato do arquivo é o mesmo da imagem: base64 puro no campo `url`, sem prefixo `data:`.

## [1.15.0] — 2026-08-01

### Adicionado
- O campo de anexos passou a aceitar **PDF** além de imagem, e virou **"📎 Adicione arquivos (Imagens ou PDFs):"**.

### Notas técnicas
- Imagem e PDF têm destinos diferentes, então não bastou liberar a extensão:
  - **Corpo do chamado**: só imagens são embutidas como `<img>`; um PDF viraria uma figura quebrada. PDFs são citados pelo nome numa linha "Arquivos anexados: ...", para quem lê o chamado saber que existem.
  - **Anexo no OTRS**: os dois vão normalmente.
  - **WhatsApp**: envia a **primeira imagem**, não o primeiro arquivo — o `/send/media` é chamado com `type: "image"` e um PDF por ali geraria mídia quebrada. Só com PDFs, a notificação vai apenas com o texto e registra o motivo no log.
- Validado com chamado real levando **PDF e imagem juntos** (PDF em primeiro, de propósito): 1 imagem embutida, PDF só anexado, e o chamado filho recebeu **os dois arquivos**.

## [1.14.0] — 2026-08-01

### Corrigido
- **Chamado filho nascia sem a imagem da localização nas filas da Sempre.** O link "Dividir" pertence ao artigo que está **aberto** na tela, e o OTRS abre o último por padrão. Nas filas da Sempre o chamado pai nasce com 3 artigos (o #1 é o e-mail original, único com anexo; os #2 e #3 são notificações automáticas *"Ticket criado: ..."*), então a divisão saía de uma notificação — e a equipe de campo ficava sem ver a localização da obra. Nas filas da OnNet o problema não aparecia porque só existe 1 artigo.

### Alterado
- O artigo de origem da divisão passou a ser escolhido por **conteúdo, não por posição**, em cascata: (1) artigos com anexo; (2) descartando as notificações automáticas; (3) o mais antigo. A quantidade de artigos varia por fila e pode mudar de novo, então nada de índice fixo.
- A divisão agora é feita **trocando o `ArticleID` na própria URL** do link "Dividir", em vez de clicar nele. Clicar na linha da tabela não troca o artigo aberto (testado por JS e por clique real do Selenium), e só existe um link "Dividir" por página.
- Log de auditoria a cada execução: `Artigo escolhido para dividir no chamado N: #1 (ArticleID=..., anexos=1, motivo=tem anexo) assunto='...'`.
- A confirmação no modal (`#SplitSubmit`) virou etapa **condicional**: indo pela URL o OTRS entrega o formulário do filho direto, sem modal. Se o botão existir (caminho antigo), ele ainda é usado.

### Notas técnicas
- Seletores conferidos no OTRS real: tabela `#ArticleTableBody`, linhas `tr#Row<N>`, colunas `td.No`, `td.Subject` e `td.Attachments` (`<a class="Attachment">1</a>` com anexo × `<span class="NoContent">` sem). O `ArticleID` de cada linha é único dentro do HTML dela.
- **Chamado sem imagem não aborta**: o formulário permite abrir sem foto, então nesse caso a cascata segue pelos critérios de assunto e antiguidade, registrando no log que foi por falta de anexo. O abort fica para quando nenhum artigo é identificável — aí com log do número do chamado, quantidade de artigos e assuntos.
- Validado com chamados reais nas duas empresas: **Sempre** (3 artigos → escolheu o #1) e **OnNet** (1 artigo → comportamento inalterado). Nos dois casos o chamado filho ficou **com o anexo**.

## [1.13.1] — 2026-07-30

### Corrigido
- **Não dava para cadastrar supervisor nem exceção por cidade.** Sem ninguém cadastrado, a tabela ia vazia para o `st.data_editor`, que precisa de pelo menos uma linha para descobrir quais são as colunas — o resultado era uma grade sem colunas e sem o botão de adicionar linha. Agora, quando a lista está vazia, é exibida uma linha em branco para preencher. Linhas totalmente vazias continuam sendo descartadas ao salvar, então isso não cria cadastro fantasma.
- As colunas dessas tabelas deixaram de ser `required`: com a linha em branco inicial, a marcação de obrigatório aparecia como erro antes mesmo de o usuário digitar. A validação de verdade continua no momento de salvar, com mensagem explicando o que falta.

## [1.13.0] — 2026-07-30

### Adicionado
- **Sub-aba "📱 Notificações WhatsApp"** em Configurações, para definir quem recebe o aviso de cada chamado — no lugar do número único e fixo de antes.
- **Cadastro de supervisores** (nome, número e liga/desliga). Desativar suspende as notificações da pessoa sem perder as atribuições dela.
- **Supervisor por regional**: vale para todas as cidades daquela regional.
- **Exceções por cidade**, com prioridade sobre a regional. Necessário porque uma regional pode ser dividida entre supervisores — é o caso real de *Noroeste de Minas*, onde parte das cidades é de um supervisor e parte de outro.
- **Cópia fixa opcional**: mantém o comportamento atual de mandar tudo para um número, agora podendo ser desligado quando os supervisores assumirem.
- **Simulador "Quem receberia?"**: escolhe uma cidade e mostra exatamente quem seria notificado, útil para conferir as exceções antes de valer em produção.
- **Aviso de cobertura**: aponta quantas regionais ainda estão sem supervisor e quantas cidades cairiam só na cópia fixa.

### Alterado
- A notificação agora envia para **vários destinatários**. Cada envio é independente: um número inválido não impede os outros de receberem, e o conjunto continua sendo best-effort — falha de WhatsApp nunca afeta o chamado, que já foi criado.

### Notas técnicas
- Configuração em `notificacoes.json` (mesmo padrão do `cidades.json`: backup + escrita atômica). Está no `.gitignore`, porque guarda telefones de pessoas.
- **Compatível com o que já roda**: sem o arquivo, a configuração padrão reproduz o comportamento antigo — cópia fixa ligada no `WHATSAPP_DESTINO` do `.env`. Nada muda até você configurar.
- Diferente do `cidades.json`, um `notificacoes.json` inválido **não derruba o app**: cai no padrão e registra o erro, porque ficar sem notificação é melhor que ficar sem sistema.
- Números são normalizados (só dígitos) e validados na gravação: precisam começar com 55 e ter 12–13 dígitos.
- Destinos repetidos são unificados — se o supervisor for o mesmo número da cópia fixa, a mensagem vai uma vez só.

## [1.12.0] — 2026-07-30

### Adicionado
- **Sub-aba "🏙️ Cidades"** em Configurações, para gerenciar o `cidades.json` pela interface: editar a regional de uma cidade, acrescentar e remover cidades, por empresa — sem precisar mexer no arquivo à mão nem reiniciar o app.
- A coluna **Regional é uma lista fechada** com as regionais que têm fila ROT mapeada. Isso impede, na origem, cadastrar cidade que faria a automação parar depois de já ter criado o chamado pai.
- **Aviso quando há regional sem fila ROT** em uso na empresa selecionada (hoje é o caso de "São Paulo", usada por Barueri, Cotia, Maravilhas e São Paulo), explicando o efeito e como resolver.
- Contadores de cidades da empresa e de regionais disponíveis.

### Notas técnicas
- A gravação faz **backup** (`cidades.json.bak`) e é **atômica** (arquivo temporário + `os.replace`). O cuidado é proposital: um `cidades.json` truncado no meio de uma escrita derruba o app inteiro na carga seguinte, porque `carregar_cidades_por_empresa()` chama `st.stop()` quando o JSON está inválido.
- Grava com `ensure_ascii=False` para manter os acentos legíveis no arquivo.
- Salvamento recusa lista vazia e cidades duplicadas, e ignora linhas incompletas avisando quantas foram.
- Regionais já em uso mas ainda não mapeadas continuam disponíveis na lista, para a edição não apagar dado existente sem querer.

## [1.11.0] — 2026-07-30

### Alterado
- Aba **"Parâmetros do .env"** renomeada para **"Configurações"**, nome mais adequado agora que ela concentra mais do que só o `.env`.
- Os campos de configuração passaram a ficar dentro da sub-aba **"🔧 Parâmetros do .env"**, deixando espaço para outras seções serem acrescentadas sem poluir a tela. A autenticação continua no nível da aba, protegendo tudo que estiver dentro dela.

## [1.10.0] — 2026-07-30

### Segurança
- **Senha do painel admin agora pode ser guardada como hash** (PBKDF2-SHA256, 200k iterações, salt aleatório) em `SENHA_PAINEL_ADMIN_HASH`, no lugar do texto puro. Quem tem acesso ao servidor — ou a um backup do `.env` — não consegue mais ler a senha.
- A comparação passou a usar `hmac.compare_digest`, que não vaza informação pelo tempo de resposta.
- **Migração sem susto**: o texto puro (`SENHA_PAINEL_ADMIN`) continua sendo aceito, para não trancar quem já tem `.env` em produção. Ao entrar no painel com senha em texto puro, aparece um aviso e um botão **"Proteger a senha atual com hash"** que converte e apaga o texto puro sozinho — a senha de acesso continua a mesma.

### Notas técnicas
- O hash usa `:` como separador (e não `$`, o mais comum): o `python-dotenv` expande padrões tipo `$nome`, e como base64 usa letras e números, o salt poderia ser interpretado como variável e sumir na leitura do `.env`.
- Hash malformado ou vazio nunca libera acesso.

### Manutenção
- Podados os backups `.bak` acumulados no servidor: mantidos os 5 mais recentes do `app.py` (rollback rápido) e **todos** os backups de banco. Os removidos já estão versionados no Git, com tag — eram redundantes com o repositório.

## [1.9.0] — 2026-07-30

### Corrigido
- **O robô nunca encerrava a sessão no OTRS.** Fechar o navegador não derruba a sessão — ela fica pendurada no servidor até expirar por inatividade. Como o Znuny limita sessões simultâneas por usuário, o acúmulo acabava recusando novos logins com *"Limite de sessão por usuário atingido"* (aconteceu de verdade durante os testes desta versão). Agora há logout explícito ao fim de toda execução, inclusive quando ela falha.
- **Retentativa inútil quando o item não existe.** O `retry` capturava `NoSuchElementException`, então "essa fila não existe no dropdown" era tentado 3× antes de reportar — a lista não muda entre tentativas. Passa a existir a exceção `ItemNaoEncontrado`, que não é repetida; timeouts (esses sim transitórios) continuam com retentativa.
- **Dependência de jQuery global no modal de divisão.** `$('#SplitSubmit').click()` quebraria se o OTRS deixasse de expor o `$`. Trocado por clique nativo, que dispara os mesmos handlers.

### Alterado
- **Esperas fixas trocadas por condições reais** no trecho da divisão e do envio do chamado filho: em vez de `sleep(2)`/`sleep(3)`/`sleep(5)`, agora espera-se o botão do modal aparecer, o formulário do filho carregar e o botão de envio ficar clicável. Além de mais confiável em OTRS lento, cortou ~20 s de cada execução (de ~110 s para ~89 s no teste real).
- **Trava de execução única**: cada automação sobe um Chrome inteiro e usa a mesma sessão do OTRS. Dois operadores clicando "Iniciar" ao mesmo tempo abriam dois navegadores no servidor compartilhado. Agora a segunda tentativa recebe um aviso claro. A trava é um arquivo (vale entre sessões diferentes do Streamlit) e expira sozinha após 15 min, para uma execução interrompida não bloquear o app.

### Notas técnicas
- O logout precisa **clicar no link da página**, não montar a URL: o Znuny exige um `ChallengeToken` e recusa `?Action=Logout` sem ele (retorna "Ocorreu um erro" e mantém a sessão). O link é localizado pelo `href`, não pelo texto "Sair", para não depender do idioma.
- Mantido intencionalmente: o cliente do chamado continua fixo no código, a ser reavaliado depois.

## [1.8.0] — 2026-07-30

### Corrigido
- **Chamado pai órfão deixava de ser registrado.** Se a automação falhasse *depois* de criar o chamado pai (por exemplo no preenchimento do filho), o chamado já existia no OTRS mas o histórico só gravava em caso de sucesso total — ou seja, ficavam chamados reais e abertos que o app desconhecia. Agora `executar()` devolve o número do pai mesmo em caso de falha, a solicitação é registrada no Histórico (sem filho) e a tela avisa explicitamente que o chamado precisa ser concluído ou cancelado à mão.
- **O link "Dividir" dependia do idioma do OTRS.** Era localizado por `LINK_TEXT("Dividir")`; bastava um agente trocar a própria preferência de idioma para o robô quebrar no meio do fluxo — justamente o cenário que gera órfãos. Agora é localizado pela estrutura do link (`Action=AgentTicketPhone` + `LinkTicketID=`, que não mudam com o idioma), mantendo a busca por texto apenas como reserva.
- **`temp_uploads/` crescia sem limite.** Os anexos só eram apagados no fim de uma execução bem-sucedida; execuções interrompidas deixavam resíduo permanente (havia **65 arquivos / 57 MB** acumulados no servidor). Passa a existir uma limpeza na inicialização que remove anexos com mais de 24h — arquivos recentes são preservados, para não afetar automações em andamento.

### Notas técnicas
- O seletor do "Dividir" foi confirmado no OTRS real antes da troca: o link **não** tem `Subaction=Split` (o palpite óbvio); a assinatura correta é `Action=AgentTicketPhone` carregando `LinkTicketID`.
- Validado com chamado real criado de ponta a ponta após as três correções.

## [1.7.1] — 2026-07-30

### Corrigido
- **Chamados da empresa Sempre falhavam na v1.7.0**: o nome do serviço estava fixo como *"Troca de Postes"* (plural), que é como a OnNet chama. Na Sempre o serviço é *"Troca de Poste"* (singular) — cada fila tem seu próprio catálogo. Agora o serviço vem de `SERVICO_PAI_POR_EMPRESA`, por empresa.

### Notas técnicas
- A diferença só apareceu porque a v1.7.0 passou a exigir o nome exato: o código antigo buscava por "troca" e contava setas, então mascarava a divergência entre os dois catálogos.
- Validado contra um chamado Sempre real criado pelo código antigo (Igarapé): fila `DSO::PROJETOS::CEMIG`, serviço `...PEM::CEMIG::Troca de Poste` e SLA `5 dias úteis` — todos idênticos aos do chamado gerado pelo código novo.
- O mapa `FILA_ROT_POR_REGIONAL` também ganhou confirmação por dado real: o chamado de Igarapé (regional "Metrop. Sub 1") está na fila `DSO::ROT::METROPOLITANA SUB 1`, exatamente como o mapa define.

## [1.7.0] — 2026-07-30

### Alterado
- **Seleção de campos do OTRS agora é por nome, não por posição.** O robô escolhia fila, serviço, tipo, SLA e contrato contando setas para baixo no dropdown (`num_setas`, `mapa_setas_regionais`). Isso falhava de forma perigosa: bastava o OTRS ganhar uma fila nova antes da esperada para a contagem apontar para **outro item** — e o chamado era criado sem erro nenhum, só que na equipe errada. Agora cada item é localizado pelo seu nome na `<option>` correspondente.
- Fila do chamado filho passou a usar o mapa `FILA_ROT_POR_REGIONAL` (regional → fila ROT) no lugar da navegação por setas + `ARROW_RIGHT`. O mapeamento foi conferido item a item contra a ordem real do dropdown: aponta exatamente para as mesmas filas de antes.
- Cliente deixou de ser escolhido por 6 setas no autocomplete; agora clica no item cujo texto corresponde ao cliente esperado.
- Quando um item não existe, o robô **para com erro claro listando as opções disponíveis**, em vez de selecionar o vizinho.

### Corrigido
- Regional sem fila ROT mapeada (caso de "São Paulo": Barueri, Cotia, Maravilhas) ia silenciosamente para NOROESTE DE MINAS. Agora a automação para e avisa qual regional falta mapear.
- O `confirm()` do OTRS ao trocar o serviço do chamado filho ("irá sobrescrever qualquer texto") era tratado esperando o alerta aparecer, o que virava uma corrida. Agora é respondido de forma determinística dentro do próprio evento — mesma resposta de antes ("Cancelar", preservando o texto).

### Notas técnicas
- Os campos "Modernize" do OTRS escondem um `<select>` real; a seleção é feita nele e o `change` é disparado via jQuery, que é o que mantém as atualizações em cascata (Fila → Serviço → SLA) funcionando.
- Filas são casadas pelo caminho após o `||` no valor da opção (ex. `314||DSO::PROJETOS OnNET::CEMIG OnNET`), ignorando o id numérico, que varia entre instalações.
- Validado criando chamados reais e comparando campo a campo com um chamado gerado pelo código anterior: fila, serviço, tipo e SLA idênticos no pai e no filho.

## [1.6.2] — 2026-07-30

### Adicionado
- **Filtro na aba Histórico**: mostrar *Todos*, *🟢 Com chamado aberto*, *🔴 Totalmente fechados* ou *⚪ Não verificados*. Uma solicitação conta como "com chamado aberto" quando **pelo menos um** dos dois chamados (pai ou filho) ainda está aberto — ou seja, ainda precisa de atenção.
- **Busca** por assunto ou número de chamado (pai ou filho).
- **Números de chamado clicáveis**: abrem o chamado direto no OTRS, usando o template `OTRS_URL_CHAMADO`. Se o template não estiver configurado, as colunas caem para texto simples.
- Legenda *"Exibindo X de Y solicitações"* quando algum filtro/busca está ativo.
- Opção **"Mostrar estado detalhado do OTRS"** (desligada por padrão), que reexibe o texto original do estado — preserva a distinção entre *"fechado com êxito"* e *"fechado sem êxito"*, perdida ao resumir para apenas Aberto/Fechado.

### Removido
- Coluna **"Estado no OTRS"** da visão padrão da tabela: era redundante com as colunas de status (disponível sob demanda pelo toggle acima).

### Corrigido
- "Última verificação" mostrava um carimbo desatualizado: pegava o primeiro registro com data preenchida em vez do **mais recente** entre todos.

## [1.6.1] — 2026-07-28

### Corrigido
- Mensagem de WhatsApp mostrava a **hora de envio** no campo `Horario:`, e não o horário digitado no formulário (ex.: usuário informa *"7:00 as 16:00"*, mensagem mostrava a hora de agora). Agora usa `dados['horario']`, o mesmo valor que já vai para o corpo do chamado no OTRS.
- Acento faltando em "número" na frase *com número "..."*.

### Alterado
- Saudação inicial ganhou exclamação: *"Bom dia!"* / *"Boa tarde!"* / *"Boa noite!"*.
- Nova linha **Localização:** (valor do campo "Link ou Geolocalização") logo abaixo de "Quantidade de Postes:" na mensagem.

## [1.6.0] — 2026-07-28

### Adicionado
- **Notificação via WhatsApp (experimental)**: checkbox *"Enviar chamado via Whatsapp"* logo abaixo do upload de imagens, com aviso *"Somente funcionando em testes na OnNet"*. Quando marcado, após a criação bem-sucedida do chamado, envia automaticamente uma mensagem de texto (saudação por horário + dados do chamado + link para o OTRS) seguida de **uma** imagem anexada (a primeira), via [Evolution GO](http://127.0.0.1:4100) (instância própria do servidor).
- Novas variáveis de configuração: `EVOLUTION_API_URL`, `EVOLUTION_API_KEY`, `WHATSAPP_DESTINO`, `OTRS_URL_CHAMADO`. Deixar `EVOLUTION_API_KEY` ou `WHATSAPP_DESTINO` vazios desativa o recurso silenciosamente (só um aviso no log).

### Corrigido
- Nada nesta versão — mas vale registrar que o formato correto do campo `url` em `/send/media` da Evolution GO é **base64 puro** (sem prefixo `data:<mime>;base64,`), confirmado por teste real; um prefixo `data:` retorna `400 invalid base64 encoding`.

### Notas técnicas
- O envio é **best-effort**: qualquer falha (rede, autenticação, timeout) é capturada e logada, e **nunca** altera o resultado de sucesso da criação do chamado no OTRS — testado com endpoint morto, chave inválida, `WHATSAPP_DESTINO` vazio e timeout de conexão.
- O envio ocorre **antes** da limpeza dos arquivos temporários de upload (`temp_uploads/`), já que são apagados logo após o processamento.

## [1.5.0] — 2026-07-27

### Adicionado
- **Status dos chamados no histórico**: cada solicitação agora mostra se o chamado **pai** e o **filho** estão 🟢 Abertos ou 🔴 Fechados, além do texto original do estado no OTRS (ex.: *"fechado com êxito"*, *"novo"*).
- Botão **"🔄 Atualizar status no OTRS"** na aba Histórico, que consulta o estado atual de cada chamado. A consulta é **somente leitura** — abre a tela de detalhes e lê o selo de estado, sem alterar chamado algum.
- Contadores no topo do histórico: total de abertos, fechados e de solicitações.
- Opção *"Reverificar também os fechados"*; por padrão os já fechados são pulados, deixando a atualização bem mais rápida.

### Alterado
- Schema do histórico ganhou as colunas `status_pai`, `estado_pai`, `status_filho`, `estado_filho` e `status_verificado_em`. A migração é automática e idempotente (`ALTER TABLE` condicional), preservando os registros existentes.
- Criação do driver do Chrome extraída para o helper `_criar_driver()`, reaproveitado pela automação e pela consulta de status.

### Corrigido
- Capability `pageLoadStrategy` declarada explicitamente: em Python 3.14/3.15 o `str`-enum do Selenium era serializado como `"PageLoadStrategy.normal"` e o chromedriver recusava a sessão. Sem efeito em produção (Python 3.11).

## [1.4.0] — 2026-07-03

### Corrigido
- **Fuso horário**: o container roda em UTC e a hora exibida/gravada saía 3h à frente (ex.: 14:16 aparecia como 17:16). Adicionado helper `agora_br()` com fuso fixo UTC-3 (Brasília), aplicado ao campo Horário/Data do formulário, ao histórico e ao bloqueio do painel admin.

## [1.3.0] — 2026-07-03

### Corrigido
- **Disco cheio por log verboso**: o logger raiz em `DEBUG` (com `MODO_DEBUG=True`) ligava o log HTTP do Selenium/urllib3 e gerou arquivos de dezenas de GB, enchendo o disco do servidor. Agora o root fica em `INFO`, as bibliotecas ruidosas em `WARNING`.

### Alterado
- Handler de log trocado para `RotatingFileHandler` (teto de 20MB, 3 backups) como proteção rígida contra crescimento descontrolado.

## [1.2.0] — 2026-07-03

### Adicionado
- **Aba Histórico**: persistência dos chamados abertos em SQLite (`logs/historico.db`), com Data de Criação, Assunto, Chamado Pai e Chamado Filho.
- Captura automática do número do **chamado filho** após a divisão.
- **Reset automático** do formulário após uma automação concluída com sucesso (via `key` versionada).
- Painel de configuração dos parâmetros do `.env` completo na aba administrativa.

### Corrigido
- **Campo Horário**: o valor digitado era descartado e revertia para a hora do último rerun. Corrigido com `key` versionada no widget.

## [1.1.0] — 2026-07-02

### Adicionado
- `cidades.json` externo (cidades/regionais deixam de ser dicionários embutidos no código).
- Bloqueio do painel admin **persistente em arquivo** (resiste a F5/restart), antes só em `session_state`.
- Cache do ChromeDriver via `st.cache_resource`.
- `.gitignore` protegendo `.env` e artefatos de runtime.

### Alterado
- Data no formato brasileiro **DD/MM/YYYY**.
- Quantidade de postes como input **numérico**.
- Versões das dependências travadas no `requirements.txt`.

### Corrigido
- Vazamento de handler de logging que criava um arquivo `.log` novo (e vazio) a cada rerun do Streamlit.

## [1.0.0] — 2026-07-02

### Adicionado
- Versão original em produção: automação Streamlit + Selenium que abre e divide chamados de troca de postes no OTRS/Znuny para as empresas OnNet e Sempre.
- Formulário de solicitação, execução do fluxo pai + filho, anexo de imagens e painel de parâmetros do `.env`.

[1.6.2]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.6.2
[1.16.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.16.0
[1.15.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.15.0
[1.14.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.14.0
[1.13.1]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.13.1
[1.13.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.13.0
[1.12.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.12.0
[1.11.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.11.0
[1.10.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.10.0
[1.9.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.9.0
[1.8.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.8.0
[1.7.1]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.7.1
[1.7.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.7.0
[1.6.1]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.6.1
[1.6.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.6.0
[1.5.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.5.0
[1.4.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.4.0
[1.3.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.3.0
[1.2.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.2.0
[1.1.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.1.0
[1.0.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.0.0
