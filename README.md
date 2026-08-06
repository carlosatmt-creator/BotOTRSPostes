# 🔧 BotOTRSPostes

Automação de abertura de chamados de **troca de postes** no OTRS/Znuny, com interface web em Streamlit e robô de navegação em Selenium (Chrome headless).

O operador preenche um formulário simples (empresa, cidade, data, horário, localização, fotos) e o robô faz todo o fluxo no OTRS: login → novo chamado por e-mail → preenchimento dos campos dinâmicos → envio → **divisão do chamado** → preenchimento e envio do **chamado filho**. Ao final, registra o par pai/filho num histórico local.

## Stack

- **Python 3.11**
- **React + Vite** — a interface, na porta 4500 (5 abas: Formulário, Agendados, Histórico, Configurações, Changelog)
- **Streamlit** — interface anterior; **parada** em produção desde a v1.31.0, mantida como caminho de rollback
- **Selenium + webdriver-manager** — automação do Chrome headless
- **SQLite** — histórico de chamados abertos
- **Docker / ZimaOS (CasaOS)** — deploy em servidor self-hosted

## Como rodar localmente

```bash
pip install -r requirements.txt
cp env.example .env      # preencha com credenciais reais (NUNCA commite o .env)
streamlit run app.py
```

Para rodar os testes:

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## Estrutura

A lógica vive em **`core/`**, um pacote sem nenhuma dependência de interface —
o `app.py` é só a tela do Streamlit. Ver [`CLAUDE.md`](CLAUDE.md) para o mapa
dos módulos.

O Chrome é baixado automaticamente pelo `webdriver-manager`. Em servidor sem monitor, mantenha `MODO_HEADLESS=True` no `.env`.

## Configuração (`.env`)

Copie `env.example` para `.env`. Os campos principais:

| Variável | Descrição |
|---|---|
| `USUARIO` / `SENHA` | Credenciais de login no OTRS |
| `SENHA_PAINEL_ADMIN_HASH` | Senha da aba "Configurações" (hash PBKDF2; veja `SENHA_PAINEL_ADMIN` para o modo legado) |
| `URL_SISTEMA` | URL do OTRS |
| `MODO_HEADLESS` | `True` em servidor/Docker; `False` só com ambiente gráfico local |
| `MODO_DEBUG` | Nível de log da aplicação |
| `TIMEOUT_*`, `NUMERO_TENTATIVAS`, `DELAY_ENTRE_TENTATIVAS` | Controle de fluxo/robustez |

> ⚠️ O `.env` contém senhas reais e **está no `.gitignore`** — nunca deve ser versionado nem compartilhado.

## Documentação

| Arquivo | Conteúdo |
|---|---|
| [`prd.md`](prd.md) | Requisitos de produto (o *quê* e o *porquê*) |
| [`spec.md`](spec.md) | Especificação técnica e arquitetura |
| [`plan.md`](plan.md) | Plano de implementação e roadmap |
| [`tasks.md`](tasks.md) | Tarefas concluídas e backlog |
| [`discovery-notes.md`](discovery-notes.md) | Descobertas de investigação (drift de infra, incidente de disco, fuso, etc.) |
| [`CHANGELOG.md`](CHANGELOG.md) | Histórico de versões |
| [`CLAUDE.md`](CLAUDE.md) | Guia para desenvolvimento assistido |

## Versões

Veja o [CHANGELOG](CHANGELOG.md). Versão atual: **v1.33.0**.
