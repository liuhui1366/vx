# vx - 微信 PDF 问答小程序

面向 PDF 精读场景的微信小程序，支持「微信登录 → 上传 PDF → 异步解析状态查询 → SSE 流式问答与页码引用溯源」。

## 核心文档

- 接口契约（唯一真相源）：[docs/api-contract.md](./docs/api-contract.md)
- 双 Agent 协作规范：[AGENTS.md](./AGENTS.md)

## 目录结构与双开分工

```text
vx/                     # 【主仓库 -> Antigravity】小程序端、契约与集成合并 (main)
├── AGENTS.md           # 双 Agent 共享工程规范
├── docker-compose.yml  # PostgreSQL (pgvector) + Redis
├── docs/
│   └── api-contract.md # 锁定的 MVP v1 REST & SSE 契约
├── miniapp/            # 微信小程序原生 TypeScript 端
├── backend/            # FastAPI + RAG 后端（Codex Worktree: ../vx-wt-backend）
└── eval/               # 离线量化评测套件（Codex Worktree: ../vx-wt-eval）
```

## 快速开始

```bash
# 1. 启动 PostgreSQL (pgvector) 与 Redis
docker compose up -d

# 2. 后端环境（在 backend/ 或 ../vx-wt-backend/backend/）
cp backend/.env.example backend/.env
python -m venv backend/.venv
# Windows: backend\.venv\Scripts\pip install -e "backend[dev]"

# 3. 小程序类型检查
cd miniapp && npm install && npm run tsc
```
