/**
 * 严格对齐 docs/api-contract.md (MVP v1)
 */

export type ApiErrorCode =
  | 'INVALID_FILE_TYPE'
  | 'UNAUTHORIZED'
  | 'WX_LOGIN_FAILED'
  | 'DOC_NOT_FOUND'
  | 'DOC_NOT_READY'
  | 'FILE_TOO_LARGE'
  | 'VALIDATION_ERROR'
  | 'INTERNAL_ERROR'
  | 'NETWORK_ERROR'
  | 'POLL_TIMEOUT';

export interface ApiErrorBody {
  error: {
    code: ApiErrorCode | string;
    message: string;
  };
}

/** 1. POST /api/v1/auth/wx-login */
export interface WxLoginRequest {
  code: string;
}

export interface WxLoginResponse {
  token: string;
  expires_in: number;
  user_id: string;
}

/** 2. POST /api/v1/documents & 3. GET /api/v1/documents/{doc_id} */
export type DocumentStatus = 'PENDING' | 'PARSING' | 'READY' | 'FAILED';

export interface UploadDocumentResponse {
  doc_id: string;
  title: string;
  file_size: number;
  status: 'PENDING';
  created_at: string;
}

export interface DocumentStatusResponse {
  doc_id: string;
  title: string;
  file_size: number;
  page_count: number | null;
  status: DocumentStatus;
  error_msg: string | null;
  created_at: string;
  updated_at: string;
}

/** 4. POST /api/v1/chat/stream */
export interface ChatStreamRequest {
  doc_id: string;
  query: string;
}

export interface CitationItem {
  index: number;
  doc_id: string;
  page_num: number;
  quote: string;
}

export interface SseDeltaEvent {
  type: 'delta';
  content: string;
}

export interface SseCitationsEvent {
  type: 'citations';
  items: CitationItem[];
}

export interface SseDoneEvent {
  type: 'done';
}

export interface SseErrorEvent {
  type: 'error';
  code: ApiErrorCode | string;
  message: string;
}

export type SseEvent =
  | SseDeltaEvent
  | SseCitationsEvent
  | SseDoneEvent
  | SseErrorEvent;

/** 本地展示与消息渲染类型 */
export interface TextSegment {
  kind: 'text';
  text: string;
}

export interface CitationSegment {
  kind: 'citation';
  index: number;
  label: string;
}

export type AnswerSegment = TextSegment | CitationSegment;

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  segments: AnswerSegment[];
  citations: CitationItem[];
  streaming?: boolean;
  aborted?: boolean;
  errorMsg?: string;
}
