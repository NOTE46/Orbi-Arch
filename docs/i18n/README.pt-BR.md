# ORBI-ARCH (v0.3.5)

> Veja o que mudou desde o seu último commit: mapeador determinístico de arquitetura HLD/LLD local-first e de 0 tokens, vinculador de rotas de API entre camadas, validador de regras `.orbiarch.toml` e ferramenta de diff de commits Git para repositórios locais e URLs do GitHub.

[![CI](https://github.com/NOTE46/Orbi-Arch/actions/workflows/ci.yml/badge.svg)](https://github.com/NOTE46/Orbi-Arch/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-v0.3.5-indigo)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![React 19 & TypeScript](https://img.shields.io/badge/frontend-React%2019%20%7C%20TypeScript-blue)
![Local First](https://img.shields.io/badge/architecture-local--first-success)

<div align="center">

[English](../../README.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | [Español](README.es.md) | **Português** | [Deutsch](README.de.md)

</div>

![Arquitetura de alto nível do ORBI-ARCH](../screenshots/hld-overview-dark.png)

---

## Por que o ORBI-ARCH

- **Veja o que mudou desde o seu último commit**: execute `orbi-arch diff HEAD~1 HEAD` no terminal ou clique em **Diff Last Commit** no cabeçalho da sessão para sobrepor arestas adicionadas e removidas diretamente no canvas.
- **Grafo AST offline de 0 tokens com Tree-sitter** em 10 pacotes de linguagem sob demanda (Python, TypeScript/JS incl. Vue & Svelte SFC, C/C++, Java, Go, Rust, C#, Kotlin, PHP, Dart) com evidências verificadas `file:line` e um contêiner `Tests` isolado.
- **Vinculação de rotas de API frontend <-> backend entre camadas com 0 tokens**: associa deterministicamente chamadas `/api/...` do frontend a handlers de rota FastAPI, Express/Fastify/Hono/Koa e Go como arestas verificadas consolidadas de LLD para HLD.
- **Canvas interativo HLD -> LLD** com o painel lateral carregado sob demanda **Analysis / Rules / Diff** (ciclos de Tarjan, pontos críticos `Ca`/`Ce`/`I`, menor caminho / Shortest Path, violações de `.orbiarch.toml` e sobreposições de diff com worktrees do Git).
- **Inspetor e exportação para agentes de código**: **Highlight Blast Radius** (impacto transitivo downstream) e **Copy Refactor Context** (Markdown compacto e verificado de 1 salto + evidências `file:line`), além de exportação para **Mermaid**, **SVG**, **2x PNG** e **JSON**.
- **CLI `orbi-arch` usando apenas a stdlib do Python** (`scan`, `check`, `diff`) e bot pronto para comentar em PRs no GitHub Actions ([docs/ci-pr-comment.yml](../ci-pr-comment.yml)).
- **Síntese de IA opcional em 2 níveis** (Ollama `:11434` / `llama.cpp` `:8080` local, ou OpenAI / Anthropic / Custom na nuvem) para resumos com cache SHA-256 e arestas inferidas tracejadas.
- **Segurança restrita a loopback (`127.0.0.1`)** com proteção CSRF via `Origin`, cofre de credenciais somente escrita no chaveiro do SO, bloqueio rígido de segredos e links simbólicos, validação segura de referências Git e pacotes de release exclusivamente locais.

---

## Início rápido (60 segundos)

Pré-requisitos: Python **3.11+** (Git para `orbi-arch diff` e clones do GitHub; Node.js **22+** apenas para compilar ou desenvolver o frontend).

```bash
pip install -r backend/requirements.txt
pip install --no-deps --no-build-isolation -e backend
orbi-arch scan . --install-packs --open
```

> **Nota:** `--open` requer o arquivo de release pré-compilado (`orbi-arch-local-v0.3.5.zip`) ou um `frontend/dist` compilado (`cd frontend && npm ci && npm run build`); uma instalação somente CLI via `pip install` do GitHub executa `scan`/`check`/`diff` no terminal.

Para o arquivo de release pré-compilado (`orbi-arch-local-v0.3.5.zip`), instalação direta pelo GitHub e configuração de desenvolvimento (`start-orbi.ps1` / `127.0.0.1:5173`), consulte [docs/getting-started.md](../getting-started.md).

---

## Visão geral da CLI e do `.orbiarch.toml`

Todos os comandos da CLI utilizam apenas a biblioteca padrão do Python e avaliam estritamente arestas AST **verificadas** (ignorando arestas inferidas por IA e `c_tests`). Informar apenas um caminho (`orbi-arch <path>`) executa `scan` por padrão.

```bash
# Faz a varredura de um repositório, instala pacotes ausentes, exibe ciclos e hotspots, e abre a UI compilada
orbi-arch scan . --install-packs --open

# Verifica as regras .orbiarch.toml na raiz do repo (código 0 aprovado, 1 violação, 2 erro)
orbi-arch check . --install-packs

# Compara o seu último commit em worktrees temporários e gera Markdown para comentário de PR
orbi-arch diff HEAD~1 HEAD --install-packs --format markdown
```

Adicione um arquivo `.orbiarch.toml` na raiz do repositório para impor limites arquiteturais localmente e no CI:

```toml
[rules]
max_cycles = 0            # inteiro opcional >= 0 (verificado em ciclos HLD + LLD)
max_fan_out = 12          # inteiro opcional >= 1 (acoplamento eferente máximo Ce por nó)

[[rules.forbid]]
from = "frontend"         # correspondência case-insensitive em id, label, category ou caminho do arquivo
to = "db"
reason = "A camada de UI não deve depender diretamente da camada de BD"
```

Consulte [docs/cli-and-ci.md](../cli-and-ci.md) para todas as flags, códigos de saída e o bot de comentários em PR, e [docs/rules-and-metrics.md](../rules-and-metrics.md) para o esquema completo de regras e métricas do grafo.

---

## Índice da documentação

> Nota: Os guias detalhados em `docs/` são mantidos atualmente em inglês.

| Guia | Conteúdo |
| :--- | :--- |
| [Primeiros passos](../getting-started.md) | Opções de instalação, zip de release, servidores de desenvolvimento, tour pela interface web, atalhos e configuração opcional de IA |
| [CLI e CI](../cli-and-ci.md) | Todas as flags de `orbi-arch`, códigos de saída (`0`/`1`/`2`), `--open`/`--port`, diff com Git worktree e bot de comentários em PR |
| [Regras e métricas](../rules-and-metrics.md) | Esquema e receitas de `.orbiarch.toml`, Tarjan SCC, `Ca`/`Ce`/`I`, raio de impacto e menor caminho |
| [Arquitetura e segurança](../architecture-and-security.md) | Diagrama do sistema, matriz de 10 pacotes de linguagem, vinculação de rotas de API entre camadas, consolidação HLD/LLD, limites de segurança e orçamento do bundle (`93.36 KiB` / `105 KiB`) |
| [Workflow de comentário em PR](../ci-pr-comment.yml) | Template pronto para copiar e colar no GitHub Actions (`orbi-arch check` + `diff --format markdown`) |

---

## Prévia da interface

| Launcher | Design de baixo nível (LLD) | Exportação e reescaneamento |
| :---: | :---: | :---: |
| ![Launcher](../screenshots/launcher.png) | ![Detalhamento LLD](../screenshots/lld-drilldown-dark.png) | ![Menu de exportação](../screenshots/export-menu.png) |
| Scanner de pastas locais e URLs do GitHub com status de saúde em tempo real | Detalhamento de módulos com símbolos, fronteiras e vínculos AST | Reescaneamento local mais exportação em Mermaid, SVG, 2x PNG e JSON |

---

## Desenvolvimento e verificação

```bash
# 1. Lint do backend
python -m ruff check --config backend/pyproject.toml backend/orbi backend/tests

# 2. Testes do backend
cd backend && python -m pytest -v tests

# 3. Verificação de tipos e build de produção do frontend
cd frontend && npx tsc --noEmit && npm run build
```

O chunk de entrada principal (`frontend/dist/assets/index-*.js`) tem limite de **105 KiB compactado com gzip** (atualmente **93.36 KiB**); consulte [docs/architecture-and-security.md](../architecture-and-security.md) para o detalhamento completo.

---

## Limitações conhecidas de vinculação estática

- Importações de routers do FastAPI com alias (ex.: `from api.users import router as users_router` passado para `include_router`).
- Nomes genéricos de variáveis para clientes HTTP personalizados (ex.: `instance.get('/api/...')` sem um token de nomenclatura HTTP/API/client).
- URLs construídas dinamicamente em tempo de execução (variáveis concatenadas, construtores de configuração em runtime ou cadeias indiretas de helpers).

---

## Licença

Licenciado sob a [licença MIT](../../LICENSE).
