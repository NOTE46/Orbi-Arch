# ORBI-ARCH (v0.3.5)

> 마지막 커밋 이후의 변경 사항을 바로 확인하세요: 로컬 저장소와 GitHub URL을 지원하는 로컬 우선, 0 토큰, 결정론적 HLD/LLD 아키텍처 매퍼, 크로스 레이어 API 라우트 링커, `.orbiarch.toml` 규칙 검사기 및 Git 커밋 diff 도구입니다.

[![CI](https://github.com/NOTE46/Orbi-Arch/actions/workflows/ci.yml/badge.svg)](https://github.com/NOTE46/Orbi-Arch/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-v0.3.5-indigo)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![React 19 & TypeScript](https://img.shields.io/badge/frontend-React%2019%20%7C%20TypeScript-blue)
![Local First](https://img.shields.io/badge/architecture-local--first-success)

<div align="center">

[English](../../README.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md) | **한국어** | [Español](README.es.md) | [Português](README.pt-BR.md) | [Deutsch](README.de.md)

</div>

![ORBI-ARCH 상위 아키텍처](../screenshots/hld-overview-dark.png)

---

## ORBI-ARCH의 장점

- **마지막 커밋 이후의 변경 사항 확인**: 터미널에서 `orbi-arch diff HEAD~1 HEAD`를 실행하거나 세션 헤더의 **Diff Last Commit**을 클릭해 추가/제거된 엣지를 캔버스 위에 직접 오버레이할 수 있습니다.
- **0 토큰 오프라인 Tree-sitter AST 그래프**: 10개 온디맨드 언어 팩(Python, TypeScript/JS[Vue & Svelte SFC 포함], C/C++, Java, Go, Rust, C#, Kotlin, PHP, Dart)을 지원하며, 검증된 `file:line` 근거와 분리된 `Tests` 컨테이너를 제공합니다.
- **0 토큰 크로스 레이어 프론트엔드 <-> 백엔드 API 라우트 연결**: 프론트엔드의 `/api/...` 호출을 FastAPI, Express/Fastify/Hono/Koa 및 Go 라우트 핸들러와 결정론적으로 매칭해 LLD에서 HLD로 자동 롤업되는 검증된 엣지로 연결합니다.
- **인터랙티브 HLD -> LLD 캔버스**: 지연 로딩되는 **Analysis / Rules / Diff** 드로어를 통해 Tarjan 순환 의존성, `Ca`/`Ce`/`I` 핫스팟, Shortest Path, `.orbiarch.toml` 위반 항목, Git worktree diff 오버레이를 확인할 수 있습니다.
- **인스펙터 및 코딩 에이전트 내보내기**: **Highlight Blast Radius**(전이적 하위 영향 범위 강조)와 **Copy Refactor Context**(검증된 1-hop Markdown + `file:line` 근거 복사)를 제공하며, **Mermaid**, **SVG**, **2x PNG**, **JSON** 내보내기를 지원합니다.
- **표준 라이브러리 전용 `orbi-arch` CLI**(`scan`, `check`, `diff`)와 바로 적용 가능한 GitHub Actions PR 코멘트 봇([docs/ci-pr-comment.yml](../ci-pr-comment.yml))을 포함합니다.
- **선택형 2계층 AI 요약**(로컬 Ollama `:11434` / `llama.cpp` `:8080`, 또는 클라우드 OpenAI / Anthropic / Custom)을 통해 SHA-256 캐시 요약과 점선 추론 엣지를 생성할 수 있습니다.
- **루프백 전용(`127.0.0.1`) 보안**: Origin CSRF 가드, 쓰기 전용 OS 키링 저장소, 시크릿/심볼릭 링크 차단, 안전한 Git ref 검증, 로컬 전용 릴리스 아카이브를 적용합니다.

---

## 빠른 시작 (60초)

사전 요구 사항: Python **3.11+**(`orbi-arch diff`와 GitHub 클론에는 Git이 필요하며, Node.js **22+**는 프론트엔드 빌드 또는 개발 시에만 필요합니다).

```bash
pip install -r backend/requirements.txt
pip install --no-deps --no-build-isolation -e backend
orbi-arch scan . --install-packs --open
```

> **참고:** `--open`은 사전 빌드된 릴리스 아카이브(`orbi-arch-local-v0.3.5.zip`) 또는 빌드된 `frontend/dist`(`cd frontend && npm ci && npm run build`)가 필요하며, CLI 전용 GitHub `pip install`은 터미널에서 `scan`/`check`/`diff`를 실행합니다.

사전 빌드된 릴리스 아카이브(`orbi-arch-local-v0.3.5.zip`), GitHub 직접 설치 및 개발 환경 구성(`start-orbi.ps1` / `127.0.0.1:5173`)은 [docs/getting-started.md](../getting-started.md)를 참고하세요.

---

## CLI 및 `.orbiarch.toml` 한눈에 보기

모든 CLI 명령은 Python 표준 라이브러리만 사용하며, **검증된** AST 엣지만 엄격하게 평가합니다(AI 추론 엣지와 `c_tests`는 제외). 경로만 전달하면(`orbi-arch <path>`) 기본적으로 `scan`이 실행됩니다.

```bash
# 저장소를 스캔하고 누락된 팩을 설치한 뒤, 순환 의존성과 핫스팟을 출력하고 빌드된 UI를 엽니다
orbi-arch scan . --install-packs --open

# 저장소 루트의 .orbiarch.toml 규칙을 검사합니다(종료 코드: 0 통과, 1 위반, 2 오류)
orbi-arch check . --install-packs

# 임시 worktree에서 마지막 커밋을 비교하고 PR 코멘트용 Markdown을 출력합니다
orbi-arch diff HEAD~1 HEAD --install-packs --format markdown
```

저장소 루트에 `.orbiarch.toml` 파일을 두면 로컬과 CI에서 아키텍처 경계를 강제할 수 있습니다.

```toml
[rules]
max_cycles = 0            # 선택 사항, 0 이상 정수(HLD + LLD 순환 의존성 전체 검사)
max_fan_out = 12          # 선택 사항, 1 이상 정수(노드당 최대 원심 결합도 Ce)

[[rules.forbid]]
from = "frontend"         # id, label, category 또는 파일 경로에 대한 대소문자 구분 없는 매칭
to = "db"
reason = "UI layer must not depend directly on DB layer"
```

전체 플래그, 종료 코드, PR 코멘트 봇은 [docs/cli-and-ci.md](../cli-and-ci.md)에서, 규칙 스키마와 그래프 지표는 [docs/rules-and-metrics.md](../rules-and-metrics.md)에서 확인할 수 있습니다.

---

## 문서 색인

> 참고: `docs/` 디렉터리의 상세 가이드는 현재 영어로만 유지됩니다.

| 가이드 | 내용 |
| :--- | :--- |
| [Getting Started](../getting-started.md) | 설치 옵션, 릴리스 zip, 개발 서버, Web UI 둘러보기, 단축키, 선택형 AI 설정 |
| [CLI & CI](../cli-and-ci.md) | 전체 `orbi-arch` 플래그, 종료 코드(`0`/`1`/`2`), `--open`/`--port`, Git worktree diff, PR 코멘트 봇 |
| [Rules & Metrics](../rules-and-metrics.md) | `.orbiarch.toml` 스키마 및 레시피, Tarjan SCC, `Ca`/`Ce`/`I`, 영향 범위, 최단 경로 |
| [Architecture & Security](../architecture-and-security.md) | 시스템 다이어그램, 10개 언어 팩 매트릭스, 크로스 레이어 API 라우트 연결, HLD/LLD 롤업, 보안 경계, 번들 예산(`93.36 KiB` / `105 KiB`) |
| [PR Comment Workflow](../ci-pr-comment.yml) | 바로 복사해 사용할 수 있는 GitHub Actions 템플릿(`orbi-arch check` + `diff --format markdown`) |

---

## UI 미리보기

| 런처(Launcher) | 저수준 설계(LLD) | 내보내기 및 재스캔 |
| :---: | :---: | :---: |
| ![Launcher](../screenshots/launcher.png) | ![LLD Drilldown](../screenshots/lld-drilldown-dark.png) | ![Export Menu](../screenshots/export-menu.png) |
| 실시간 상태 표시를 지원하는 로컬 폴더 및 GitHub URL 스캐너 | 심볼, 경계, AST 링크를 보여주는 모듈 드릴다운 뷰 | 제자리 재스캔과 Mermaid, SVG, 2x PNG, JSON 내보내기 |

---

## 개발 및 검증

```bash
# 1. 백엔드 린트
python -m ruff check --config backend/pyproject.toml backend/orbi backend/tests

# 2. 백엔드 테스트
cd backend && python -m pytest -v tests

# 3. 프론트엔드 타입 체크 및 프로덕션 빌드
cd frontend && npx tsc --noEmit && npm run build
```

메인 엔트리 청크(`frontend/dist/assets/index-*.js`)는 **gzip 기준 105 KiB** 이하로 제한됩니다(현재 **93.36 KiB**). 세부 내역은 [docs/architecture-and-security.md](../architecture-and-security.md)를 참고하세요.

---

## 알려진 정적 연결 제한 사항

- 별칭이 지정된 FastAPI 라우터 임포트(예: `from api.users import router as users_router`를 `include_router`에 전달하는 경우).
- 일반적인 커스텀 HTTP 클라이언트 변수명(예: HTTP/API/client 명명 토큰이 없는 `instance.get('/api/...')`).
- 런타임에 동적으로 생성되는 URL(변수 문자열 결합, 런타임 설정 빌더, 간접 헬퍼 체인).

---

## 라이선스

[MIT 라이선스](../../LICENSE)에 따라 배포됩니다.
