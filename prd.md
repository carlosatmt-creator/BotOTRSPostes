# PRD — BotOTRSPostes

**Documento de Requisitos de Produto**

## 1. Problema

A abertura manual de chamados de troca de postes no OTRS/Znuven é repetitiva e demorada: para cada solicitação, o operador precisa logar, criar um chamado por e-mail, preencher ~7 campos dinâmicos (cliente, fila, serviço, tipo, SLA, contrato), montar o corpo padronizado, anexar fotos, enviar, **dividir** o chamado e ainda preencher o **chamado filho** com fila regional correta. São dezenas de cliques por chamado, sujeitos a erro humano (fila/regional errada, formato de data, dados faltando).

## 2. Objetivo

Reduzir a abertura de um chamado (pai + filho) a **um formulário e um clique**, com validação de dados, padronização do corpo do chamado e registro histórico — mantendo total compatibilidade com o fluxo existente do OTRS/Znuny.

## 3. Usuários

- **Operador de NOC/atendimento** que recebe solicitações de troca de postes (via grupo de WhatsApp ou e-mail) e precisa registrá-las no OTRS.
- **Administrador** (dono do servidor) que configura credenciais e parâmetros pela aba protegida.

## 4. Escopo

### Em escopo
- Formulário web para empresas **OnNet** e **Sempre**.
- Seleção de cidade com regional preenchida automaticamente (a partir de `cidades.json`).
- Preenchimento e envio automatizados do chamado pai e do chamado filho no OTRS.
- Anexo de fotos (PNG/JPG) embutidas no corpo e como anexo.
- Histórico local de chamados abertos (data, assunto, nº pai, nº filho).
- Painel administrativo protegido por senha para editar o `.env`.

### Fora de escopo
- Integração via API REST do OTRS (a automação é por UI).
- Alteração de estados/transições/permissões do Znuny.
- Multiusuário com autenticação individual / RBAC.
- Relatórios/BI sobre os chamados.

## 5. Requisitos funcionais

| ID | Requisito |
|----|-----------|
| RF-01 | Selecionar empresa (OnNet/Sempre) e cidade; a regional é derivada automaticamente. |
| RF-02 | Informar data (formato **DD/MM/YYYY**), horário (texto livre: aceita "manhã", "14:00", etc.), quantidade de postes (numérica ou "Não informada"). |
| RF-03 | Informar assunto (com padrão automático quando origem = WhatsApp), detalhes e localização/link. |
| RF-04 | Anexar múltiplas imagens PNG/JPG. |
| RF-05 | Validar os dados antes de executar (assunto, localização, cidade válida para a empresa). |
| RF-06 | Executar o fluxo completo no OTRS e exibir log de status em tempo real. |
| RF-07 | Capturar os números do chamado **pai** e **filho** e registrá-los no histórico. |
| RF-08 | Limpar o formulário automaticamente após sucesso, pronto para a próxima solicitação. |
| RF-09 | Exibir o histórico de chamados numa aba dedicada. |
| RF-10 | Permitir editar parâmetros do `.env` por aba protegida por senha, com bloqueio após tentativas falhas. |

## 6. Requisitos não-funcionais

| ID | Requisito |
|----|-----------|
| RNF-01 | **Segurança**: credenciais só no `.env` (nunca no código/repo); painel admin com bloqueio persistente. |
| RNF-02 | **Robustez**: retries configuráveis em ações Selenium; fallback do editor rich-text. |
| RNF-03 | **Operável em servidor sem monitor** (Chrome headless, Docker/ZimaOS). |
| RNF-04 | **Não encher disco**: logging com rotação e nível controlado. |
| RNF-05 | **Horário correto** no fuso de Brasília (UTC-3), independente do fuso do container. |
| RNF-06 | **Compatibilidade Znuny**: não quebrar o fluxo de estados/filas existente. |

## 7. Métricas de sucesso

- Tempo de abertura de um chamado pai+filho reduzido de minutos de cliques manuais para ~1 min de execução automatizada.
- Zero chamados com regional/fila incorreta por erro de digitação.
- Zero incidentes de credencial vazada.
- Zero indisponibilidade por disco cheio.
