# ORBI-ARCH (v0.3.5)

> Mira qué cambió desde tu último commit: mapeador determinista de arquitectura HLD/LLD local-first y de 0 tokens, vinculador de rutas API entre capas, validador de reglas `.orbiarch.toml` y herramienta de diff entre commits de Git para repositorios locales y URLs de GitHub.

[![CI](https://github.com/NOTE46/Orbi-Arch/actions/workflows/ci.yml/badge.svg)](https://github.com/NOTE46/Orbi-Arch/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-v0.3.5-indigo)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![React 19 & TypeScript](https://img.shields.io/badge/frontend-React%2019%20%7C%20TypeScript-blue)
![Local First](https://img.shields.io/badge/architecture-local--first-success)

<div align="center">

[English](../../README.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | **Español** | [Português](README.pt-BR.md) | [Deutsch](README.de.md)

</div>

![Arquitectura de alto nivel de ORBI-ARCH](../screenshots/hld-overview-dark.png)

---

## Por qué ORBI-ARCH

- **Mira qué cambió desde tu último commit**: ejecuta `orbi-arch diff HEAD~1 HEAD` en la terminal o haz clic en **Diff Last Commit** en el encabezado de la sesión para superponer las aristas añadidas y eliminadas directamente sobre el lienzo.
- **Grafo AST sin conexión de 0 tokens con Tree-sitter** en 10 paquetes de lenguaje bajo demanda (Python, TypeScript/JS incl. Vue & Svelte SFC, C/C++, Java, Go, Rust, C#, Kotlin, PHP, Dart) con evidencia verificada `file:line` y un contenedor `Tests` aislado.
- **Vinculación de rutas API frontend <-> backend entre capas de 0 tokens**: empareja de forma determinista las llamadas `/api/...` del frontend con los manejadores de rutas de FastAPI, Express/Fastify/Hono/Koa y Go como aristas verificadas que se consolidan de LLD a HLD.
- **Lienzo interactivo HLD -> LLD** con el panel lateral de carga diferida **Analysis / Rules / Diff** (ciclos de Tarjan, puntos críticos `Ca`/`Ce`/`I`, ruta más corta / Shortest Path, incumplimientos de `.orbiarch.toml` y superposiciones de diff en worktrees de Git).
- **Inspector y exportación para agentes de código**: **Highlight Blast Radius** (impacto transitivo aguas abajo) y **Copy Refactor Context** (Markdown compacto y verificado a 1 salto + evidencia `file:line`), además de exportación a **Mermaid**, **SVG**, **2x PNG** y **JSON**.
- **CLI `orbi-arch` basada solo en la biblioteca estándar de Python** (`scan`, `check`, `diff`) y bot listo para usar que comenta PRs en GitHub Actions ([docs/ci-pr-comment.yml](../ci-pr-comment.yml)).
- **Síntesis con IA opcional en 2 niveles** (Ollama `:11434` / `llama.cpp` `:8080` en local, u OpenAI / Anthropic / Custom en la nube) para resúmenes en caché SHA-256 y aristas inferidas con trazo discontinuo.
- **Seguridad exclusiva en loopback (`127.0.0.1`)** con protección CSRF por `Origin`, almacén de credenciales de solo escritura en el llavero del SO, bloqueo estricto de secretos y enlaces simbólicos, validación segura de referencias Git y archivos de lanzamiento solo locales.

---

## Inicio rápido (60 segundos)

Requisitos previos: Python **3.11+** (Git para `orbi-arch diff` y clonaciones desde GitHub; Node.js **22+** únicamente para compilar o desarrollar el frontend).

```bash
pip install -r backend/requirements.txt
pip install --no-deps --no-build-isolation -e backend
orbi-arch scan . --install-packs --open
```

> **Nota:** `--open` requiere el archivo de lanzamiento precompilado (`orbi-arch-local-v0.3.5.zip`) o un `frontend/dist` compilado (`cd frontend && npm ci && npm run build`); una instalación solo de CLI desde GitHub con `pip install` ejecuta `scan`/`check`/`diff` en la terminal.

Para el paquete de lanzamiento precompilado (`orbi-arch-local-v0.3.5.zip`), la instalación directa desde GitHub y la configuración de desarrollo (`start-orbi.ps1` / `127.0.0.1:5173`), consulta [docs/getting-started.md](../getting-started.md).

---

## CLI y `.orbiarch.toml` de un vistazo

Todos los comandos de la CLI usan exclusivamente la biblioteca estándar de Python y evalúan únicamente aristas AST **verificadas** (ignorando las aristas inferidas por IA y `c_tests`). Si pasas una ruta sin subcomando (`orbi-arch <path>`), se ejecuta `scan` por defecto.

```bash
# Escanea un repositorio, instala los paquetes faltantes, muestra ciclos y puntos críticos, y abre la UI compilada
orbi-arch scan . --install-packs --open

# Valida las reglas .orbiarch.toml en la raíz del repo (salida 0 ok, 1 violación, 2 error)
orbi-arch check . --install-packs

# Compara tu último commit en worktrees temporales y genera Markdown para comentarios de PR
orbi-arch diff HEAD~1 HEAD --install-packs --format markdown
```

Crea un archivo `.orbiarch.toml` en la raíz del repositorio para exigir límites arquitectónicos tanto en local como en CI:

```toml
[rules]
max_cycles = 0            # entero opcional >= 0 (evaluado en ciclos HLD + LLD)
max_fan_out = 12          # entero opcional >= 1 (acoplamiento eferente máximo Ce por nodo)

[[rules.forbid]]
from = "frontend"         # coincidencia sin distinguir mayúsculas en id, label, category o ruta
to = "db"
reason = "La capa de UI no debe depender directamente de la capa de BD"
```

Consulta [docs/cli-and-ci.md](../cli-and-ci.md) para ver todas las opciones, códigos de salida y el bot de comentarios de PR, y [docs/rules-and-metrics.md](../rules-and-metrics.md) para el esquema completo de reglas y métricas del grafo.

---

## Índice de documentación

> Nota: Las guías detalladas en `docs/` se mantienen actualmente en inglés.

| Guía | Contenido |
| :--- | :--- |
| [Primeros pasos](../getting-started.md) | Opciones de instalación, zip de lanzamiento, servidores de desarrollo, recorrido por la UI web, atajos y configuración opcional de IA |
| [CLI y CI](../cli-and-ci.md) | Opciones completas de `orbi-arch`, códigos de salida (`0`/`1`/`2`), `--open`/`--port`, diff con worktrees de Git y bot de comentarios de PR |
| [Reglas y métricas](../rules-and-metrics.md) | Esquema y recetas de `.orbiarch.toml`, Tarjan SCC, `Ca`/`Ce`/`I`, radio de impacto y ruta más corta |
| [Arquitectura y seguridad](../architecture-and-security.md) | Diagrama del sistema, matriz de 10 paquetes de lenguaje, vinculación de rutas API entre capas, consolidación HLD/LLD, límites de seguridad y presupuesto del bundle (`93.36 KiB` / `105 KiB`) |
| [Flujo de comentarios de PR](../ci-pr-comment.yml) | Plantilla lista para copiar y pegar de GitHub Actions (`orbi-arch check` + `diff --format markdown`) |

---

## Vista previa de la interfaz

| Lanzador | Diseño de bajo nivel (LLD) | Exportación y reescaneo |
| :---: | :---: | :---: |
| ![Lanzador](../screenshots/launcher.png) | ![Vista detallada LLD](../screenshots/lld-drilldown-dark.png) | ![Menú de exportación](../screenshots/export-menu.png) |
| Escáner de carpetas locales y URLs de GitHub con estado de salud en vivo | Exploración modular con símbolos, límites y enlaces AST | Reescaneo en el sitio más exportación a Mermaid, SVG, 2x PNG y JSON |

---

## Desarrollo y verificación

```bash
# 1. Lint del backend
python -m ruff check --config backend/pyproject.toml backend/orbi backend/tests

# 2. Pruebas del backend
cd backend && python -m pytest -v tests

# 3. Verificación de tipos y compilación de producción del frontend
cd frontend && npx tsc --noEmit && npm run build
```

El fragmento de entrada principal (`frontend/dist/assets/index-*.js`) tiene un límite de **105 KiB comprimido con gzip** (actualmente **93.36 KiB**); consulta [docs/architecture-and-security.md](../architecture-and-security.md) para ver el desglose completo.

---

## Límites conocidos de vinculación estática

- Importaciones de routers de FastAPI con alias (p. ej., `from api.users import router as users_router` pasado a `include_router`).
- Nombres genéricos de variables para clientes HTTP personalizados (p. ej., `instance.get('/api/...')` sin un token de nombre HTTP/API/client).
- URLs construidas dinámicamente en tiempo de ejecución (variables concatenadas, constructores de configuración en ejecución o cadenas indirectas de funciones auxiliares).

---

## Licencia

Licenciado bajo la [licencia MIT](../../LICENSE).
