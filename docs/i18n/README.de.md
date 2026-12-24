# ORBI-ARCH (v0.3.5)

> Sieh, was sich seit deinem letzten Commit geändert hat: deterministischer Local-first-HLD/LLD-Architektur-Mapper mit 0 Tokens, schichtübergreifender API-Routen-Linker, `.orbiarch.toml`-Regelprüfer und Git-Commit-Diff-Tool für lokale Repositories und GitHub-URLs.

[![CI](https://github.com/NOTE46/Orbi-Arch/actions/workflows/ci.yml/badge.svg)](https://github.com/NOTE46/Orbi-Arch/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-v0.3.5-indigo)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![React 19 & TypeScript](https://img.shields.io/badge/frontend-React%2019%20%7C%20TypeScript-blue)
![Local First](https://img.shields.io/badge/architecture-local--first-success)

<div align="center">

[English](../../README.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | [Español](README.es.md) | [Português](README.pt-BR.md) | **Deutsch**

</div>

![High-Level-Architektur von ORBI-ARCH](../screenshots/hld-overview-dark.png)

---

## Warum ORBI-ARCH

- **Sieh, was sich seit deinem letzten Commit geändert hat**: Führe `orbi-arch diff HEAD~1 HEAD` im Terminal aus oder klicke im Sitzungs-Header auf **Diff Last Commit**, um hinzugefügte und entfernte Kanten direkt über der Zeichenfläche einzublenden.
- **Offline-AST-Graph mit 0 Tokens über Tree-sitter** für 10 bedarfsgerecht herunterladbare Sprachpakete (Python, TypeScript/JS inkl. Vue & Svelte SFC, C/C++, Java, Go, Rust, C#, Kotlin, PHP, Dart) mit verifizierten `file:line`-Nachweisen und einem isolierten `Tests`-Container.
- **Schichtübergreifende Frontend <-> Backend API-Routen-Verknüpfung mit 0 Tokens**: Ordnet Frontend-Aufrufe an `/api/...` deterministisch den Routen-Handlern von FastAPI, Express/Fastify/Hono/Koa und Go als verifizierte Kanten zu, die automatisch von LLD zu HLD aggregiert werden.
- **Interaktive HLD -> LLD-Zeichenfläche** mit nachgeladenem **Analysis / Rules / Diff**-Drawer (Tarjan-Zyklen, `Ca`/`Ce`/`I`-Hotspots, kürzester Pfad / Shortest Path, `.orbiarch.toml`-Verstöße und Git-Worktree-Diff-Overlays).
- **Inspektor & Export für Coding-Agents**: **Highlight Blast Radius** (transitive nachgelagerte Auswirkungen) und **Copy Refactor Context** (kompaktes, verifiziertes 1-Hop-Markdown + `file:line`-Nachweise) sowie Export als **Mermaid**, **SVG**, **2x PNG** und **JSON**.
- **Ausschließlich auf der Python-Standardbibliothek basierende `orbi-arch`-CLI** (`scan`, `check`, `diff`) und sofort einsetzbarer PR-Kommentar-Bot für GitHub Actions ([docs/ci-pr-comment.yml](../ci-pr-comment.yml)).
- **Optionale 2-stufige KI-Synthese** (lokales Ollama `:11434` / `llama.cpp` `:8080` oder Cloud-Anbieter OpenAI / Anthropic / Custom) für per SHA-256 gecachte Zusammenfassungen und gestrichelte abgeleitete Kanten.
- **Reine Loopback-Sicherheit (`127.0.0.1`)** mit Origin-CSRF-Schutz, Write-only-OS-Keyring-Tresor, strikter Blockierung von Secrets und Symlinks, sicherer Git-Ref-Validierung und ausschließlich lokalen Release-Archiven.

---

## Schnellstart (60 Sekunden)

Voraussetzungen: Python **3.11+** (Git für `orbi-arch diff` und GitHub-Klone; Node.js **22+** nur für Build oder Entwicklung des Frontends).

```bash
pip install -r backend/requirements.txt
pip install --no-deps --no-build-isolation -e backend
orbi-arch scan . --install-packs --open
```

> **Hinweis:** `--open` erfordert das vorgefertigte Release-Archiv (`orbi-arch-local-v0.3.5.zip`) oder ein gebautes `frontend/dist` (`cd frontend && npm ci && npm run build`); eine reine CLI-Installation von GitHub per `pip install` führt `scan`/`check`/`diff` im Terminal aus.

Hinweise zum vorgefertigten Release-Archiv (`orbi-arch-local-v0.3.5.zip`), zur direkten GitHub-Installation und zum Dev-Setup (`start-orbi.ps1` / `127.0.0.1:5173`) stehen in [docs/getting-started.md](../getting-started.md).

---

## CLI & `.orbiarch.toml` auf einen Blick

Alle CLI-Befehle nutzen ausschließlich die Python-Standardbibliothek und werten strikt **verifizierte** AST-Kanten aus (abgeleitete KI-Kanten und `c_tests` werden ignoriert). Ein bloßer Pfad (`orbi-arch <path>`) führt standardmäßig `scan` aus.

```bash
# Repository scannen, fehlende Pakete installieren, Zyklen & Hotspots ausgeben und gebaute UI öffnen
orbi-arch scan . --install-packs --open

# .orbiarch.toml-Regeln im Repo-Root prüfen (Exit 0 OK, 1 Verstoß, 2 Fehler)
orbi-arch check . --install-packs

# Letzten Commit in temporären Worktrees vergleichen und PR-Kommentar-Markdown ausgeben
orbi-arch diff HEAD~1 HEAD --install-packs --format markdown
```

Lege eine `.orbiarch.toml`-Datei im Repository-Root ab, um Architekturgrenzen lokal und in CI durchzusetzen:

```toml
[rules]
max_cycles = 0            # optionale Ganzzahl >= 0 (geprüft über HLD- + LLD-Zyklen)
max_fan_out = 12          # optionale Ganzzahl >= 1 (max. efferente Kopplung Ce pro Knoten)

[[rules.forbid]]
from = "frontend"         # Groß-/Kleinschreibung ignoriert bei id, label, category oder Dateipfad
to = "db"
reason = "Die UI-Schicht darf nicht direkt von der DB-Schicht abhängen"
```

Siehe [docs/cli-and-ci.md](../cli-and-ci.md) für alle Flags, Exit-Codes und den PR-Kommentar-Bot sowie [docs/rules-and-metrics.md](../rules-and-metrics.md) für das vollständige Regelschema und die Graphmetriken.

---

## Dokumentationsübersicht

> Hinweis: Die vertiefenden Leitfäden in `docs/` werden derzeit auf Englisch gepflegt.

| Leitfaden | Inhalt |
| :--- | :--- |
| [Erste Schritte](../getting-started.md) | Installationsoptionen, Release-ZIP, Dev-Server, Web-UI-Rundgang, Tastenkürzel und optionale KI-Konfiguration |
| [CLI & CI](../cli-and-ci.md) | Alle `orbi-arch`-Flags, Exit-Codes (`0`/`1`/`2`), `--open`/`--port`, Git-Worktree-Diff und PR-Kommentar-Bot |
| [Regeln & Metriken](../rules-and-metrics.md) | `.orbiarch.toml`-Schema & Rezepte, Tarjan-SCC, `Ca`/`Ce`/`I`, Wirkungsradius und kürzester Pfad |
| [Architektur & Sicherheit](../architecture-and-security.md) | Systemdiagramm, 10-Pakete-Sprachmatrix, schichtübergreifende API-Routen-Verknüpfung, HLD/LLD-Rollup, Sicherheitsgrenzen und Bundle-Budget (`93.36 KiB` / `105 KiB`) |
| [PR-Kommentar-Workflow](../ci-pr-comment.yml) | Copy-Paste-Vorlage für GitHub Actions (`orbi-arch check` + `diff --format markdown`) |

---

## UI-Vorschau

| Launcher | Low-Level-Design (LLD) | Export & Re-Scan |
| :---: | :---: | :---: |
| ![Launcher](../screenshots/launcher.png) | ![LLD-Detailansicht](../screenshots/lld-drilldown-dark.png) | ![Exportmenü](../screenshots/export-menu.png) |
| Lokaler Ordner- und GitHub-URL-Scanner mit Live-Statusanzeige | Modul-Drilldown mit Symbolen, Grenzen und AST-Verknüpfungen | In-place-Re-Scan sowie Export als Mermaid, SVG, 2x PNG und JSON |

---

## Entwicklung & Verifizierung

```bash
# 1. Backend-Lint
python -m ruff check --config backend/pyproject.toml backend/orbi backend/tests

# 2. Backend-Tests
cd backend && python -m pytest -v tests

# 3. Frontend-Typprüfung & Produktions-Build
cd frontend && npx tsc --noEmit && npm run build
```

Der Haupteinstiegs-Chunk (`frontend/dist/assets/index-*.js`) ist auf **105 KiB gzip-komprimiert** begrenzt (derzeit **93.36 KiB**); die vollständige Aufschlüsselung steht in [docs/architecture-and-security.md](../architecture-and-security.md).

---

## Bekannte Grenzen der statischen Verknüpfung

- Per Alias importierte FastAPI-Router (z. B. `from api.users import router as users_router`, übergeben an `include_router`).
- Generische Variablennamen für eigene HTTP-Clients (z. B. `instance.get('/api/...')` ohne HTTP/API/client-Namensbestandteil).
- Dynamisch zur Laufzeit zusammengesetzte URLs (verkettete Variablen, Laufzeit-Konfigurationsbuilder oder indirekte Hilfsfunktionsketten).

---

## Lizenz

Lizenziert unter der [MIT-Lizenz](../../LICENSE).
