# API 契约（MVP v1）

> **定位**：Antigravity（微信小程序端）与 Codex（FastAPI 后端）协作的唯一接口真相源。
> **范围**：仅覆盖核心闭环「微信登录 → 上传 PDF → 查询解析状态 → 问答带页码引用」。
> **变更原则**：修改任意路径、字段名、类型或状态枚举前，必须先更新本文档再改代码。

---

## 0. 全局约定

| 项目 | 约定 |
| :--- | :--- |
| Base Path | `/api/v1` |
| 字符编码 | UTF-8 |
| ID 格式 | UUID v4 字符串 |
| 时间格式 | ISO-8601 UTC，例如 `2026-12-11T15:20:00Z` |
| 页码约定 | `page_num` 从 **1** 开始计数（`1 <= page_num <= page_count`） |
| 鉴权方式 | 除登录接口外，所有请求 Header 必须携带 `Authorization: Bearer <token>` |
| 租户隔离 | 所有文档与问答接口必须按 token 解析出的 `user_id` 强过滤，非本人文档统一返回 `404` |

### 统一错误响应（HTTP 4xx / 5xx）

所有非 2xx 响应均返回 JSON（SSE 建立前的校验失败也遵循此格式）：

```json
{
  "error": {
    "code": "DOC_NOT_READY",
    "message": "文档尚未解析完成，请稍后重试"
  }
}
```

| HTTP | `error.code` | 说明 |
| :--- | :--- | :--- |
| 400 | `INVALID_FILE_TYPE` | 非 PDF 文件（需同时校验扩展名与文件头 `%PDF-`） |
| 401 | `UNAUTHORIZED` | Token 缺失、无效或已过期 |
| 401 | `WX_LOGIN_FAILED` | 微信 `code` 无效或换取 `openid` 失败 |
| 404 | `DOC_NOT_FOUND` | 文档不存在或不属于当前用户 |
| 409 | `DOC_NOT_READY` | 文档状态非 `READY`，不可发起问答 |
| 413 | `FILE_TOO_LARGE` | 文件超过上限（MVP 默认 20 MB） |
| 422 | `VALIDATION_ERROR` | 请求参数缺失或格式不合法 |
| 500 | `INTERNAL_ERROR` | 服务内部错误 |

---

## 1. 微信登录

`POST /api/v1/auth/wx-login`

- **鉴权**：不需要
- **Content-Type**：`application/json`

### Request

```json
{
  "code": "0a1b2c3d4e5f"
}
```

| 字段 | 类型 | 必填 | 说明 |
| :--- | :--- | :--- | :--- |
| `code` | string | 是 | 小程序调用 `wx.login()` 返回的临时登录凭证，非空 |

### Response (`200 OK`)

```json
{
  "token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "expires_in": 604800,
  "user_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `token` | string | JWT，放入后续请求 `Authorization: Bearer <token>` |
| `expires_in` | integer | 有效期（秒），默认 7 天（`604800`） |
| `user_id` | string | 系统内部用户 UUID |

> **本地联调约定**：当后端 `APP_ENV=dev` 且 `code` 以 `dev_` 开头（如 `dev_local_1`）时，跳过微信 `jscode2session` 调用，按 `code` 幂等映射本地测试用户并签发正常 JWT，方便小程序模拟器与 `pytest` 离线联调。

---

## 2. 上传 PDF

`POST /api/v1/documents`

- **鉴权**：需要
- **Content-Type**：`multipart/form-data`（直接适配小程序 `wx.uploadFile`）

### Request (`multipart/form-data`)

| 表单字段 | 类型 | 必填 | 说明 |
| :--- | :--- | :--- | :--- |
| `file` | binary | 是 | PDF 文件，最大 20 MB，校验 MIME / 文件头 `%PDF-` |
| `title` | string | 否 | 展示名称（1–200 字符）；缺省时取上传文件名 |

### Response (`202 Accepted`)

接口持久化文件并投递异步解析任务后立即返回，不阻塞等待解析完成。

```json
{
  "doc_id": "6ba7b810-9dad-11d1-80b4-00c04fd430c8",
  "title": "attention_is_all_you_need.pdf",
  "file_size": 2215244,
  "status": "PENDING",
  "created_at": "2026-12-11T15:20:00Z"
}
```

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `doc_id` | string | 文档 UUID |
| `title` | string | 文档标题 |
| `file_size` | integer | 文件大小（字节） |
| `status` | string | 初始状态，固定为 `PENDING` |
| `created_at` | string | 创建时间（ISO-8601 UTC） |

---

## 3. 查询解析状态

`GET /api/v1/documents/{doc_id}`

- **鉴权**：需要

### Response (`200 OK`)

```json
{
  "doc_id": "6ba7b810-9dad-11d1-80b4-00c04fd430c8",
  "title": "attention_is_all_you_need.pdf",
  "file_size": 2215244,
  "page_count": 15,
  "status": "READY",
  "error_msg": null,
  "created_at": "2026-12-11T15:20:00Z",
  "updated_at": "2026-12-11T15:20:18Z"
}
```

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `doc_id` | string | 文档 UUID |
| `title` | string | 文档标题 |
| `file_size` | integer | 文件大小（字节） |
| `page_count` | integer \| null | PDF 总页数；未解析完成时可为 `null`，`READY` 时必为正整数 |
| `status` | string | 状态枚举，见下表 |
| `error_msg` | string \| null | 失败原因；仅 `FAILED` 时非空 |
| `created_at` | string | 创建时间（ISO-8601 UTC） |
| `updated_at` | string | 最后状态更新时间（ISO-8601 UTC） |

### 状态机枚举

| `status` | 含义 | 小程序轮询行为 |
| :--- | :--- | :--- |
| `PENDING` | 已入队，等待解析 | 继续轮询（建议每 2 秒一次） |
| `PARSING` | 正在提取文本、分块并写入索引 | 继续轮询（建议每 2 秒一次） |
| `READY` | 解析完成，可进入问答 | 停止轮询，允许提问 |
| `FAILED` | 解析失败 | 停止轮询，展示 `error_msg` |

---

## 4. 问答带页码引用（SSE 流式）

`POST /api/v1/chat/stream`

- **鉴权**：需要
- **Request Content-Type**：`application/json`
- **Response Content-Type**：`text/event-stream; charset=utf-8`（后端需设置 `Cache-Control: no-cache`、`X-Accel-Buffering: no`）
- **小程序端调用方式**：`wx.request({ method: 'POST', enableChunked: true })`

### Request

```json
{
  "doc_id": "6ba7b810-9dad-11d1-80b4-00c04fd430c8",
  "query": "这篇文章的核心结论是什么？"
}
```

| 字段 | 类型 | 必填 | 说明 |
| :--- | :--- | :--- | :--- |
| `doc_id` | string | 是 | 目标文档 UUID（必须属于当前用户且状态为 `READY`） |
| `query` | string | 是 | 用户问题（去首尾空白后 1–1000 字符） |

> **建流前校验**：若 `doc_id` 不存在/越权返回 `404 DOC_NOT_FOUND`；若状态非 `READY` 返回 `409 DOC_NOT_READY`；参数非法返回 `422 VALIDATION_ERROR`。

### SSE 帧协议

每条事件固定采用 `data: <JSON>\n\n` 格式（以双换行 `\n\n` 分帧，不使用 `event:` 头），流按以下顺序输出：

#### 1) 文本增量帧 `delta`（0 到多次）

```text
data: {"type":"delta","content":"Transformer 完全基于注意力机制[1]，在 WMT14 英德翻译上达到 28.4 BLEU[2]。"}

```

- 正文中的角标格式固定为半角方括号数字 `[1]`、`[2]`，与 `citations.items[].index` 一一对应。

#### 2) 页码引用帧 `citations`（1 次，位于 `done` 之前）

```text
data: {"type":"citations","items":[{"index":1,"doc_id":"6ba7b810-9dad-11d1-80b4-00c04fd430c8","page_num":1,"quote":"We propose a new simple network architecture, the Transformer, based solely on attention mechanisms."},{"index":2,"doc_id":"6ba7b810-9dad-11d1-80b4-00c04fd430c8","page_num":8,"quote":"On the WMT 2014 English-to-German translation task, the big transformer model achieves 28.4 BLEU."}]}

```

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `index` | integer | 1-based 引用编号，对应正文中的 `[index]` |
| `doc_id` | string | 来源文档 UUID |
| `page_num` | integer | 1-based 原文页码（如 `8` 表示第 8 页） |
| `quote` | string | 命中的原文摘录片段（建议不超过 300 字符） |

- 若文档中无相关依据，模型在 `delta` 中明确拒答（不输出 `[n]` 角标），`citations` 返回 `{"type":"citations","items":[]}`。

#### 3) 结束帧 `done`（1 次，正常结束）

```text
data: {"type":"done"}

```

#### 4) 流内错误帧 `error`（0 或 1 次，异常终止）

建流成功后若发生模型超时或内部异常，输出一帧 `error` 并关闭连接：

```text
data: {"type":"error","code":"INTERNAL_ERROR","message":"模型响应超时，请稍后重试"}

```

- **客户端主动中断**：小程序调用 `requestTask.abort()` 断流时，后端捕获取消异常并立即停止生成与资源占用。

---

## 5. MVP 刻意省略项（后续增量扩展，不破坏当前契约）

为确保第一阶段先跑通端到端闭环，以下能力暂不纳入本契约，后续按增量字段/新接口扩展：

- COS / OSS 预签名直传与 SHA-256 秒传（`/documents/presign`）
- 文档列表分页与删除（`GET /documents`、`DELETE /documents/{doc_id}`）
- 多文档联合问答（`doc_ids`）、多轮历史（`history`）与原页缩略图（`thumb_url`）
- 配额统计（`quota`）、Token/TTFT 耗时统计（`usage`）与微信内容安全校验
