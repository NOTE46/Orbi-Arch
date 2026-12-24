# ORBI-ARCH (v0.3.5)

> 前回のコミットからの変更を可視化：ローカルリポジトリおよび GitHub URL に対応した、ローカルファースト・0 トークン・決定論的な HLD/LLD アーキテクチャマッパー、クロスレイヤー API ルートリンカー、`.orbiarch.toml` ルールチェッカー、Git コミット差分ツール。

[![CI](https://github.com/NOTE46/Orbi-Arch/actions/workflows/ci.yml/badge.svg)](https://github.com/NOTE46/Orbi-Arch/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-v0.3.5-indigo)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![React 19 & TypeScript](https://img.shields.io/badge/frontend-React%2019%20%7C%20TypeScript-blue)
![Local First](https://img.shields.io/badge/architecture-local--first-success)

<div align="center">

[English](../../README.md) | [简体中文](README.zh-CN.md) | **日本語** | [한국어](README.ko.md) | [Español](README.es.md) | [Português](README.pt-BR.md) | [Deutsch](README.de.md)

</div>

![ORBI-ARCH ハイレベルアーキテクチャ](../screenshots/hld-overview-dark.png)

---

## ORBI-ARCH を選ぶ理由

- **前回のコミットからの変更を可視化**：ターミナルで `orbi-arch diff HEAD~1 HEAD` を実行するか、セッションヘッダーの **Diff Last Commit** をクリックすると、追加・削除されたエッジをキャンバス上に直接重ね合わせて表示できます。
- **0 トークンのオフライン Tree-sitter AST グラフ**：10 個のオンデマンド言語パック（Python、TypeScript/JS［Vue & Svelte SFC を含む］、C/C++、Java、Go、Rust、C#、Kotlin、PHP、Dart）に対応し、検証済みの `file:line` 根拠と分離された `Tests` コンテナを提供します。
- **0 トークンのクロスレイヤー フロントエンド <-> バックエンド API ルート連携**：フロントエンドの `/api/...` 呼び出しを FastAPI、Express/Fastify/Hono/Koa、Go のルートハンドラに決定論的に対応付け、LLD から HLD へ自動ロールアップされる検証済みエッジとして可視化します。
- **インタラクティブな HLD -> LLD キャンバス**：遅延読み込みされる **Analysis / Rules / Diff** ドロワーを備え、Tarjan の循環依存検出、`Ca`/`Ce`/`I` ホットスポット、Shortest Path、`.orbiarch.toml` 違反、Git worktree 差分オーバーレイを確認できます。
- **インスペクタとコーディングエージェント向けエクスポート**：**Highlight Blast Radius**（推移的な下流影響範囲の強調表示）と **Copy Refactor Context**（検証済み 1 ホップ Markdown + `file:line` 根拠のコピー）に加え、**Mermaid**、**SVG**、**2x PNG**、**JSON** のエクスポートに対応しています。
- **標準ライブラリのみの `orbi-arch` CLI**（`scan`、`check`、`diff`）と、そのまま導入できる GitHub Actions の PR コメントボット（[docs/ci-pr-comment.yml](../ci-pr-comment.yml)）を同梱しています。
- **オプションの 2 階層 AI サマリー生成**（ローカルの Ollama `:11434` / `llama.cpp` `:8080`、またはクラウドの OpenAI / Anthropic / Custom）により、SHA-256 キャッシュ付きの要約と破線の推論エッジを追加できます。
- **ループバック限定（`127.0.0.1`）のセキュリティ設計**：Origin CSRF ガード、書き込み専用の OS キーリング保管庫、シークレットおよびシンボリックリンクの厳格なブロック、安全な Git ref 検証、ローカル専用リリースアーカイブを採用しています。

---

## クイックスタート（60 秒）

前提条件：Python **3.11+**（`orbi-arch diff` および GitHub クローンには Git が必要です。Node.js **22+** はフロントエンドのビルドまたは開発時のみ必要です）。

```bash
pip install -r backend/requirements.txt
pip install --no-deps --no-build-isolation -e backend
orbi-arch scan . --install-packs --open
```

> **注記：** `--open` にはビルド済みリリースアーカイブ（`orbi-arch-local-v0.3.5.zip`）またはビルド済みの `frontend/dist`（`cd frontend && npm ci && npm run build`）が必要です。CLI のみの GitHub `pip install` ではターミナルで `scan`/`check`/`diff` を実行します。

ビルド済みリリースアーカイブ（`orbi-arch-local-v0.3.5.zip`）、GitHub からの直接インストール、開発環境のセットアップ（`start-orbi.ps1` / `127.0.0.1:5173`）については、[docs/getting-started.md](../getting-started.md) を参照してください。

---

## CLI と `.orbiarch.toml` の概要

すべての CLI コマンドは Python 標準ライブラリのみで動作し、**検証済み**の AST エッジのみを厳密に評価します（AI による推論エッジと `c_tests` は無視されます）。パスのみを渡した場合（`orbi-arch <path>`）はデフォルトで `scan` が実行されます。

```bash
# リポジトリをスキャンし、不足パックをインストールして循環依存とホットスポットを表示し、ビルド済み UI を開く
orbi-arch scan . --install-packs --open

# リポジトリ直下の .orbiarch.toml ルールを検証（終了コード：0 合格、1 違反、2 エラー）
orbi-arch check . --install-packs

# 一時 worktree で前回のコミットを比較し、PR コメント用 Markdown を出力
orbi-arch diff HEAD~1 HEAD --install-packs --format markdown
```

リポジトリルートに `.orbiarch.toml` を配置すると、ローカルおよび CI でアーキテクチャ境界を強制できます。

```toml
[rules]
max_cycles = 0            # 任意、0 以上の整数（HLD + LLD 全体の循環依存を検査）
max_fan_out = 12          # 任意、1 以上の整数（ノードあたりの最大遠心結合度 Ce）

[[rules.forbid]]
from = "frontend"         # id、label、category、またはファイルパスに対する大文字小文字を区別しない一致
to = "db"
reason = "UI layer must not depend directly on DB layer"
```

全フラグ、終了コード、PR コメントボットの詳細は [docs/cli-and-ci.md](../cli-and-ci.md) を、ルールスキーマとグラフ指標の詳細は [docs/rules-and-metrics.md](../rules-and-metrics.md) を参照してください。

---

## ドキュメント一覧

> 注記：`docs/` 配下の詳細ガイドは現在英語のみでメンテナンスされています。

| ガイド | 内容 |
| :--- | :--- |
| [Getting Started](../getting-started.md) | インストール方法、リリース zip、開発サーバー、Web UI 解説、ショートカット、オプションの AI 設定 |
| [CLI & CI](../cli-and-ci.md) | `orbi-arch` の全フラグ、終了コード（`0`/`1`/`2`）、`--open`/`--port`、Git worktree 差分、PR コメントボット |
| [Rules & Metrics](../rules-and-metrics.md) | `.orbiarch.toml` スキーマとレシピ、Tarjan SCC、`Ca`/`Ce`/`I`、影響範囲、最短経路 |
| [Architecture & Security](../architecture-and-security.md) | システム図、10 言語パックの対応表、クロスレイヤー API ルート連携、HLD/LLD ロールアップ、セキュリティ境界、バンドル予算（`93.36 KiB` / `105 KiB`） |
| [PR Comment Workflow](../ci-pr-comment.yml) | コピーして使える GitHub Actions テンプレート（`orbi-arch check` + `diff --format markdown`） |

---

## UI プレビュー

| ランチャー（Launcher） | ローレベル設計（LLD） | エクスポートと再スキャン |
| :---: | :---: | :---: |
| ![Launcher](../screenshots/launcher.png) | ![LLD Drilldown](../screenshots/lld-drilldown-dark.png) | ![Export Menu](../screenshots/export-menu.png) |
| リアルタイムのヘルス状態を備えたローカルフォルダ・GitHub URL スキャナー | シンボル、境界、AST リンクを含むモジュールのドリルダウン表示 | その場での再スキャンと Mermaid・SVG・2x PNG・JSON エクスポート |

---

## 開発と検証

```bash
# 1. バックエンドのリント
python -m ruff check --config backend/pyproject.toml backend/orbi backend/tests

# 2. バックエンドのテスト
cd backend && python -m pytest -v tests

# 3. フロントエンドの型チェックと本番ビルド
cd frontend && npx tsc --noEmit && npm run build
```

メインエントリーチャンク（`frontend/dist/assets/index-*.js`）の上限は **105 KiB（gzip 圧縮後）** です（現在は **93.36 KiB**）。内訳は [docs/architecture-and-security.md](../architecture-and-security.md) を参照してください。

---

## 既知の静的リンク制限

- 別名付きの FastAPI ルーターインポート（例：`from api.users import router as users_router` を `include_router` に渡す場合）。
- 汎用的なカスタム HTTP クライアント変数名（例：HTTP/API/client を示す語を含まない `instance.get('/api/...')`）。
- 実行時に動的に組み立てられる URL（変数の連結、実行時設定ビルダー、間接ヘルパーチェーン）。

---

## ライセンス

[MIT ライセンス](../../LICENSE)の下で提供されています。
