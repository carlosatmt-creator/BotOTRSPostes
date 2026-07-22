# PLAN — BotOTRSPostes

**Plano de implementação e roadmap**

## Estratégia

O produto já existia e rodava em produção (v1.0.0). O trabalho foi conduzido em **modo seguro**: diagnóstico → aprovação → alteração pontual → teste → deploy incremental (`docker cp` + `restart`, sem rebuild), com backup do `app.py` antes de cada deploy. Nunca alterar a lógica de estados/transições/permissões do Znuny.

## Fases realizadas

### Fase 1 — Refactor, segurança e estabilidade (v1.1.0) ✅
- Externalizar cidades para `cidades.json`.
- Tornar persistente o bloqueio do painel admin (arquivo, não `session_state`).
- Cachear ChromeDriver; corrigir vazamento de handler de logging.
- Data em DD/MM/YYYY; quantidade numérica; travar dependências; `.gitignore`.

### Fase 2 — Correção do campo Horário (v1.2.0) ✅
- `key` versionada para o widget não reverter para a hora do rerun.

### Fase 3 — Histórico e produtividade (v1.2.0) ✅
- SQLite `historico.db`, aba **Histórico**, captura do nº do chamado filho.
- Reset automático do formulário após sucesso.

### Fase 4 — Incidente de disco / logging (v1.3.0) ✅
- Root logger em INFO + libs em WARNING; `RotatingFileHandler`.
- Limpeza dos logs gigantes no servidor.

### Fase 5 — Fuso horário (v1.4.0) ✅
- Helper `agora_br()` (UTC-3) no formulário, histórico e bloqueio.

### Fase 6 — Versionamento e documentação (atual) ✅
- Publicar no GitHub com histórico de versões e documentação (PRD, spec, plano, tarefas, changelog, notas).

## Roadmap / próximos passos sugeridos

1. **Alinhar o `Dockerfile` com o container real** (ou remover o Dockerfile legado) para acabar com o drift porta 4000 × 4500 / imagem `slim` × `cimg`.
2. **Migrar credenciais para chave SSH** no deploy e trocar a senha do painel admin por hash.
3. **Centralizar seletores CSS e contagens de setas** num único bloco de configuração, para resiliência a mudanças da UI do OTRS.
4. **Testes automatizados** de `validar_dados()` e da camada de histórico.
5. **Rotação/retention** do histórico e limpeza automática de `temp_uploads`.
6. **Healthcheck** no container e alerta de disco (`df -h /DATA`).
