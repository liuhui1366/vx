# Project Context & Dual-Agent Rules

## Workspace Topology
- Main Repo (`vx/`): Owned by **Antigravity**. Focus on `miniapp/`, `docs/`, and cross-module integration.
- Backend Worktree (`../vx-wt-backend/`, branch `feat/backend-pipeline`): Owned by **Codex Desktop**. Focus on `backend/` and `pytest`.
- Eval Worktree (`../vx-wt-eval/`, branch `feat/rag-eval`): Owned by **Codex Desktop**. Focus on `eval/` benchmarks.

## Single Source of Truth
- `docs/api-contract.md`: Locked MVP v1 REST & SSE contract (`wx-login` -> `POST /api/v1/documents` -> `GET /api/v1/documents/{doc_id}` -> `POST /api/v1/chat/stream`).
- Never change endpoint paths, request/response field names, document status enums (`PENDING | PARSING | READY | FAILED`), error codes, or SSE frame schemas (`delta | citations | done | error`) without updating `docs/api-contract.md` first.

## Architecture & Tech Stack
- `miniapp/`: Native WeChat Mini Program (TypeScript). Uses `wx.uploadFile` for PDF upload, `wx.request({ enableChunked: true })` for SSE streaming, stateful UTF-8 chunk decoding, and page citation preview.
- `backend/`: Python 3.11+ + FastAPI + SQLAlchemy (async) + PostgreSQL (`pgvector` + `tsvector`) + Redis/ARQ + PyMuPDF.
- `eval/`: Offline & live RAG evaluation scripts and benchmark reports.

## Mandatory Coding Rules
1. **Tenant Isolation**: Every DB query on documents or chunks MUST filter by `user_id` derived from the verified JWT. Non-existent or non-owned documents MUST return `404 DOC_NOT_FOUND`.
2. **1-Based Page Numbers**: `page_num` and citation `index` are strictly 1-based (`1 <= page_num <= page_count`).
3. **Async I/O**: All backend DB, Redis, file/object storage, and LLM calls must use `async/await` (or offload CPU-bound PDF parsing cleanly without blocking the event loop).
4. **Dev Mode Support**: When `APP_ENV=dev` and `code` starts with `dev_`, `/api/v1/auth/wx-login` must issue a valid JWT for a deterministic local dev user so miniapp simulator and offline `pytest` work without WeChat secrets.
5. **Miniapp Rendering**: Never call `this.setData` on every SSE token; decode UTF-8 chunks statefully across `ArrayBuffer` boundaries, split frames by `\n\n`, and batch UI updates (~60ms throttle).
6. **Verification**: Run `pytest -v` after backend changes and `npm run tsc` after miniapp changes before finishing a task.
7. **Git Safety**: Only commit/merge to `main` from the main workspace (`vx/`); worktrees only commit to their own feature branches (`feat/*`).
