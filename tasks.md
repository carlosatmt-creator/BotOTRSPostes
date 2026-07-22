# TASKS — BotOTRSPostes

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

### Versionamento (atual)
- [x] Inicializar git com histórico fiel dos estados reais
- [x] Publicar no GitHub como `BotOTRSPostes`
- [x] Documentação: PRD, spec, plano, tarefas, changelog, notas de descoberta, CLAUDE.md

## 🔜 Backlog

- [ ] Alinhar/remover o `Dockerfile` legado (drift porta 4000×4500, imagem slim×cimg)
- [ ] Deploy por chave SSH em vez de senha; senha do painel admin com hash
- [ ] Centralizar seletores CSS e contagens de setas (`num_setas`, regionais)
- [ ] Testes automatizados de `validar_dados()` e da camada de histórico
- [ ] Retenção/limpeza automática de `temp_uploads` e do histórico
- [ ] Healthcheck do container + alerta de disco cheio
- [ ] Paginação/filtro/busca na aba Histórico
