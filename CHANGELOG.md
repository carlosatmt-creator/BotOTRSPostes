# Changelog

Todas as mudanças notáveis deste projeto são documentadas aqui.

O formato segue [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/)
e o projeto adere ao [Versionamento Semântico](https://semver.org/lang/pt-BR/).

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

[1.4.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.4.0
[1.3.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.3.0
[1.2.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.2.0
[1.1.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.1.0
[1.0.0]: https://github.com/carlosatmt-creator/BotOTRSPostes/releases/tag/v1.0.0
