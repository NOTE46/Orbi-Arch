# ORBI-ARCH (v0.3.5)

> 查看自上次提交以来的架构变化：本地优先、零 Token 消耗的确定性 HLD/LLD 架构映射工具、跨层 API 路由关联器、`.orbiarch.toml` 规则校验器与 Git 提交差异对比工具，支持本地仓库与 GitHub URL。

[![CI](https://github.com/NOTE46/Orbi-Arch/actions/workflows/ci.yml/badge.svg)](https://github.com/NOTE46/Orbi-Arch/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-v0.3.5-indigo)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![React 19 & TypeScript](https://img.shields.io/badge/frontend-React%2019%20%7C%20TypeScript-blue)
![Local First](https://img.shields.io/badge/architecture-local--first-success)

<div align="center">

[English](../../README.md) | **简体中文** | [日本語](README.ja.md) | [한국어](README.ko.md) | [Español](README.es.md) | [Português](README.pt-BR.md) | [Deutsch](README.de.md)

</div>

![ORBI-ARCH 高层架构图](../screenshots/hld-overview-dark.png)

---

## 为什么选择 ORBI-ARCH

- **查看自上次提交以来的变化**：在终端运行 `orbi-arch diff HEAD~1 HEAD`，或在会话标题栏点击 **Diff Last Commit**，即可在画布上直接叠加新增与移除的依赖边。
- **零 Token 离线 Tree-sitter AST 依赖图**：覆盖 10 个按需下载语言包（Python、TypeScript/JS 含 Vue & Svelte SFC、C/C++、Java、Go、Rust、C#、Kotlin、PHP、Dart），附带经过验证的 `file:line` 源码证据与独立的 `Tests` 容器。
- **零 Token 跨层前端 <-> 后端 API 路由关联**：确定性地将前端 `/api/...` 调用匹配到 FastAPI、Express/Fastify/Hono/Koa 与 Go 路由处理器，作为已验证边从 LLD 自动聚合到 HLD。
- **交互式 HLD -> LLD 画布**：集成按需懒加载的 **Analysis / Rules / Diff** 抽屉面板（Tarjan 循环依赖检测、`Ca`/`Ce`/`I` 热点指标、最短路径查找、`.orbiarch.toml` 违规项及 Git worktree 差异叠加视图）。
- **检查器与编程代理导出**：支持 **Highlight Blast Radius**（高亮传递性下游影响范围）和 **Copy Refactor Context**（复制精简的 1 跳已验证 Markdown 与 `file:line` 证据），并支持导出 **Mermaid**、**SVG**、**2x PNG** 和 **JSON**。
- **仅依赖标准库的 `orbi-arch` CLI**（`scan`、`check`、`diff`）以及即插即用的 GitHub Actions PR 评论机器人（[docs/ci-pr-comment.yml](../ci-pr-comment.yml)）。
- **可选的双层 AI 综合分析**（本地 Ollama `:11434` / `llama.cpp` `:8080`，或云端 OpenAI / Anthropic / Custom），用于生成带 SHA-256 缓存的摘要和虚线推断边。
- **仅限回环地址（`127.0.0.1`）的安全设计**：内置 Origin CSRF 防护、只写式操作系统密钥环凭证库、硬性敏感文件/符号链接拦截、安全的 Git ref 校验，以及纯本地发布的压缩包。

---

## 快速开始（60 秒）

前置条件：Python **3.11+**（使用 `orbi-arch diff` 和克隆 GitHub 仓库需要 Git；仅在构建或开发前端时需要 Node.js **22+**）。

```bash
pip install -r backend/requirements.txt
pip install --no-deps --no-build-isolation -e backend
orbi-arch scan . --install-packs --open
```

> **注意：** `--open` 需要预构建发布包（`orbi-arch-local-v0.3.5.zip`）或已构建的 `frontend/dist`（`cd frontend && npm ci && npm run build`）；仅安装 CLI 的 GitHub `pip install` 在终端中运行 `scan`/`check`/`diff`。

关于预构建发布包（`orbi-arch-local-v0.3.5.zip`）、直接从 GitHub 安装以及开发环境配置（`start-orbi.ps1` / `127.0.0.1:5173`），请参阅 [docs/getting-started.md](../getting-started.md)。

---

## CLI 与 `.orbiarch.toml` 速览

所有 CLI 命令仅使用 Python 标准库，且严格基于**已验证**的 AST 边进行评估（忽略 AI 推断边和 `c_tests`）。直接传入路径（`orbi-arch <path>`）时默认执行 `scan`。

```bash
# 扫描仓库，自动安装缺失的语言包，输出循环依赖与热点指标，并打开已构建的 Web UI
orbi-arch scan . --install-packs --open

# 校验仓库根目录下的 .orbiarch.toml 规则（退出码：0 通过，1 违规，2 错误）
orbi-arch check . --install-packs

# 在临时 worktree 中对比上次提交，并输出 PR 评论格式的 Markdown
orbi-arch diff HEAD~1 HEAD --install-packs --format markdown
```

在仓库根目录放置 `.orbiarch.toml` 文件，即可在本地和 CI 中强制执行架构边界规则：

```toml
[rules]
max_cycles = 0            # 可选，>= 0 的整数（同时检查 HLD + LLD 循环依赖）
max_fan_out = 12          # 可选，>= 1 的整数（单个节点允许的最大传出耦合 Ce）

[[rules.forbid]]
from = "frontend"         # 按 id、label、category 或文件路径进行不区分大小写的匹配
to = "db"
reason = "UI layer must not depend directly on DB layer"
```

完整参数、退出码及 PR 评论机器人配置请参阅 [docs/cli-and-ci.md](../cli-and-ci.md)；完整规则模式与图指标说明请参阅 [docs/rules-and-metrics.md](../rules-and-metrics.md)。

---

## 文档索引

> 说明：`docs/` 目录下的深度指南目前仅提供英文版。

| 指南 | 内容概览 |
| :--- | :--- |
| [Getting Started](../getting-started.md) | 安装方式、发布压缩包、开发服务器、Web UI 导览、快捷键及可选 AI 配置 |
| [CLI & CI](../cli-and-ci.md) | 完整的 `orbi-arch` 参数、退出码（`0`/`1`/`2`）、`--open`/`--port`、Git worktree 差异对比及 PR 评论机器人 |
| [Rules & Metrics](../rules-and-metrics.md) | `.orbiarch.toml` 规则定义与常用配方、Tarjan SCC、`Ca`/`Ce`/`I`、影响范围与最短路径 |
| [Architecture & Security](../architecture-and-security.md) | 系统架构图、10 语言包支持矩阵、跨层 API 路由关联、HLD/LLD 聚合逻辑、安全边界与构建体积预算（`93.36 KiB` / `105 KiB`） |
| [PR Comment Workflow](../ci-pr-comment.yml) | 可直接复制使用的 GitHub Actions 模板（`orbi-arch check` + `diff --format markdown`） |

---

## 界面预览

| 启动器（Launcher） | 低层设计（LLD） | 导出与重新扫描 |
| :---: | :---: | :---: |
| ![Launcher](../screenshots/launcher.png) | ![LLD Drilldown](../screenshots/lld-drilldown-dark.png) | ![Export Menu](../screenshots/export-menu.png) |
| 支持本地目录与 GitHub URL 扫描，并实时显示健康状态 | 模块下钻视图，展示符号、边界及 AST 关联边 | 原地重新扫描，并支持导出 Mermaid、SVG、2x PNG 与 JSON |

---

## 开发与验证

```bash
# 1. 后端代码检查
python -m ruff check --config backend/pyproject.toml backend/orbi backend/tests

# 2. 后端测试
cd backend && python -m pytest -v tests

# 3. 前端类型检查与生产构建
cd frontend && npx tsc --noEmit && npm run build
```

主入口分包（`frontend/dist/assets/index-*.js`）的 gzip 体积上限为 **105 KiB**（当前为 **93.36 KiB**）；详细拆分请参阅 [docs/architecture-and-security.md](../architecture-and-security.md)。

---

## 已知静态关联限制

- 使用别名的 FastAPI 路由导入（例如将 `from api.users import router as users_router` 传入 `include_router`）。
- 通用自定义 HTTP 客户端变量名（例如不含 HTTP/API/client 命名词元的 `instance.get('/api/...')`）。
- 运行时动态拼接的 URL（字符串变量拼接、运行时配置构建器或间接辅助函数链）。

---

## 许可证

本项目基于 [MIT 许可证](../../LICENSE) 开源。
