import { CONFIG } from '../config';
import {
  ApiErrorBody,
  ApiErrorCode,
  DocumentStatusResponse,
  UploadDocumentResponse,
  WxLoginResponse,
} from '../types/api';
import {
  mockGetDocumentStatus,
  mockUploadPdf,
  mockWxLogin,
} from './mock-store';
import {
  AuthSession,
  clearAuthSession,
  getApiBaseUrl,
  getAuthSession,
  getUseMock,
  saveAuthSession,
  upsertCachedDocument,
} from './storage';

export class ApiError extends Error {
  public readonly statusCode: number;
  public readonly code: ApiErrorCode | string;

  constructor(
    statusCode: number,
    code: ApiErrorCode | string,
    message: string
  ) {
    super(message);
    this.name = 'ApiError';
    this.statusCode = statusCode;
    this.code = code;
  }
}

export function extractApiError(
  statusCode: number,
  data: unknown,
  fallbackMessage = '请求失败，请稍后重试'
): ApiError {
  if (typeof data === 'string') {
    try {
      const parsed = JSON.parse(data) as Partial<ApiErrorBody>;
      if (parsed && parsed.error && parsed.error.code) {
        return new ApiError(
          statusCode,
          parsed.error.code,
          parsed.error.message || fallbackMessage
        );
      }
    } catch {
      // non-json string
    }
  } else if (data && typeof data === 'object') {
    const body = data as Partial<ApiErrorBody>;
    if (body.error && body.error.code) {
      return new ApiError(
        statusCode,
        body.error.code,
        body.error.message || fallbackMessage
      );
    }
  }

  return new ApiError(
    statusCode,
    statusCode === 401 ? 'UNAUTHORIZED' : 'INTERNAL_ERROR',
    fallbackMessage
  );
}

function getWxLoginCode(): Promise<string> {
  return new Promise((resolve) => {
    wx.login({
      success: (res) => {
        if (res.code) {
          resolve(res.code);
        } else {
          resolve(CONFIG.devFallbackCode);
        }
      },
      fail: () => {
        resolve(CONFIG.devFallbackCode);
      },
    });
  });
}

function requestJson<T>(options: {
  path: string;
  method: 'GET' | 'POST';
  data?: Record<string, unknown>;
  token?: string;
}): Promise<T> {
  const url = `${getApiBaseUrl()}${options.path}`;
  const header: Record<string, string> = {
    'Content-Type': 'application/json',
  };
  if (options.token) {
    header.Authorization = `Bearer ${options.token}`;
  }

  return new Promise<T>((resolve, reject) => {
    wx.request({
      url,
      method: options.method,
      header,
      data: options.data,
      success: (res) => {
        if (res.statusCode >= 200 && res.statusCode < 300) {
          resolve(res.data as T);
          return;
        }
        reject(extractApiError(res.statusCode, res.data));
      },
      fail: (err) => {
        reject(
          new ApiError(
            0,
            'NETWORK_ERROR',
            err.errMsg || '网络连接失败，请确认后端服务已启动'
          )
        );
      },
    });
  });
}

function isLocalApiEndpoint(baseUrl: string): boolean {
  return /^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?(\/|$)/i.test(baseUrl);
}

/**
 * 1. 微信登录：POST /api/v1/auth/wx-login
 */
export async function wxLogin(): Promise<AuthSession> {
  if (getUseMock()) {
    const resp = await mockWxLogin();
    return saveAuthSession(resp.token, resp.user_id, resp.expires_in);
  }

  const code = await getWxLoginCode();
  try {
    const resp = await requestJson<WxLoginResponse>({
      path: '/auth/wx-login',
      method: 'POST',
      data: { code },
    });
    return saveAuthSession(resp.token, resp.user_id, resp.expires_in);
  } catch (err) {
    // 微信开发者工具在未配置真实 WX_SECRET 的本地后端联调时，自动回退到 dev_* 测试凭证
    if (
      err instanceof ApiError &&
      err.code === 'WX_LOGIN_FAILED' &&
      !code.startsWith('dev_') &&
      isLocalApiEndpoint(getApiBaseUrl())
    ) {
      const resp = await requestJson<WxLoginResponse>({
        path: '/auth/wx-login',
        method: 'POST',
        data: { code: CONFIG.devFallbackCode },
      });
      return saveAuthSession(resp.token, resp.user_id, resp.expires_in);
    }
    throw err;
  }
}

export async function ensureAuthenticated(
  forceRefresh = false
): Promise<AuthSession> {
  if (!forceRefresh) {
    const existing = getAuthSession();
    if (existing) {
      return existing;
    }
  } else {
    clearAuthSession();
  }
  return wxLogin();
}

/**
 * 2. 上传 PDF：POST /api/v1/documents (multipart/form-data)
 */
export async function uploadPdf(params: {
  filePath: string;
  title: string;
  fileSize: number;
  onProgress?: (percent: number) => void;
}): Promise<UploadDocumentResponse> {
  const lowerTitle = params.title.toLowerCase();
  if (!lowerTitle.endsWith('.pdf')) {
    throw new ApiError(400, 'INVALID_FILE_TYPE', '仅支持上传 PDF 文件');
  }
  if (params.fileSize > CONFIG.maxPdfSizeBytes) {
    throw new ApiError(413, 'FILE_TOO_LARGE', 'PDF 文件大小不能超过 20 MB');
  }

  await ensureAuthenticated();

  let uploaded: UploadDocumentResponse;
  if (getUseMock()) {
    uploaded = await mockUploadPdf(
      params.title,
      params.fileSize,
      params.onProgress
    );
  } else {
    uploaded = await executeUploadWithAuthRetry(params);
  }

  upsertCachedDocument({
    doc_id: uploaded.doc_id,
    title: uploaded.title,
    file_size: uploaded.file_size,
    page_count: null,
    status: uploaded.status,
    error_msg: null,
    created_at: uploaded.created_at,
    updated_at: uploaded.created_at,
  });

  return uploaded;
}

async function executeUploadWithAuthRetry(params: {
  filePath: string;
  title: string;
  onProgress?: (percent: number) => void;
}): Promise<UploadDocumentResponse> {
  const attempt = async (token: string): Promise<UploadDocumentResponse> => {
    const url = `${getApiBaseUrl()}/documents`;
    return new Promise<UploadDocumentResponse>((resolve, reject) => {
      const task = wx.uploadFile({
        url,
        filePath: params.filePath,
        name: 'file',
        formData: {
          title: params.title,
        },
        header: {
          Authorization: `Bearer ${token}`,
        },
        success: (res) => {
          if (res.statusCode >= 200 && res.statusCode < 300) {
            try {
              const parsed = JSON.parse(res.data) as UploadDocumentResponse;
              resolve(parsed);
            } catch {
              reject(
                new ApiError(
                  res.statusCode,
                  'INTERNAL_ERROR',
                  '上传响应解析失败'
                )
              );
            }
            return;
          }
          reject(extractApiError(res.statusCode, res.data, 'PDF 上传失败'));
        },
        fail: (err) => {
          reject(
            new ApiError(0, 'NETWORK_ERROR', err.errMsg || '上传网络异常')
          );
        },
      });

      if (params.onProgress) {
        task.onProgressUpdate((progressRes) => {
          params.onProgress?.(progressRes.progress);
        });
      }
    });
  };

  const session = await ensureAuthenticated();
  try {
    return await attempt(session.token);
  } catch (err) {
    if (err instanceof ApiError && err.statusCode === 401) {
      const refreshed = await ensureAuthenticated(true);
      return attempt(refreshed.token);
    }
    throw err;
  }
}

/**
 * 3. 查询解析状态：GET /api/v1/documents/{doc_id}
 */
export async function getDocumentStatus(
  docId: string
): Promise<DocumentStatusResponse> {
  if (getUseMock()) {
    const snap = await mockGetDocumentStatus(docId);
    if (!snap) {
      throw new ApiError(404, 'DOC_NOT_FOUND', '文档不存在或不属于当前用户');
    }
    upsertCachedDocument(snap);
    return snap;
  }

  const fetchWithToken = (token: string): Promise<DocumentStatusResponse> =>
    requestJson<DocumentStatusResponse>({
      path: `/documents/${encodeURIComponent(docId)}`,
      method: 'GET',
      token,
    });

  const session = await ensureAuthenticated();
  let result: DocumentStatusResponse;
  try {
    result = await fetchWithToken(session.token);
  } catch (err) {
    if (err instanceof ApiError && err.statusCode === 401) {
      const refreshed = await ensureAuthenticated(true);
      result = await fetchWithToken(refreshed.token);
    } else {
      throw err;
    }
  }

  upsertCachedDocument(result);
  return result;
}

export interface PollHandle {
  cancel: () => void;
}

/**
 * 轮询文档状态，直到 READY / FAILED 或超时（默认 2s 间隔、120s 超时）
 */
export function pollDocumentStatus(
  docId: string,
  callbacks: {
    onUpdate: (doc: DocumentStatusResponse) => void;
    onComplete?: (doc: DocumentStatusResponse) => void;
    onError?: (err: ApiError) => void;
  }
): PollHandle {
  let cancelled = false;
  let timer: ReturnType<typeof setTimeout> | null = null;
  const startedAt = Date.now();

  const tick = async (): Promise<void> => {
    if (cancelled) {
      return;
    }
    if (Date.now() - startedAt > CONFIG.pollTimeoutMs) {
      callbacks.onError?.(
        new ApiError(408, 'POLL_TIMEOUT', '文档解析耗时较长，请稍后手动刷新')
      );
      return;
    }

    try {
      const doc = await getDocumentStatus(docId);
      if (cancelled) {
        return;
      }
      callbacks.onUpdate(doc);
      if (doc.status === 'READY' || doc.status === 'FAILED') {
        callbacks.onComplete?.(doc);
        return;
      }
      timer = setTimeout(tick, CONFIG.pollIntervalMs);
    } catch (err) {
      if (cancelled) {
        return;
      }
      const apiErr =
        err instanceof ApiError
          ? err
          : new ApiError(0, 'NETWORK_ERROR', '查询文档状态失败');
      callbacks.onError?.(apiErr);
    }
  };

  timer = setTimeout(tick, CONFIG.pollIntervalMs);

  return {
    cancel: () => {
      cancelled = true;
      if (timer !== null) {
        clearTimeout(timer);
        timer = null;
      }
    },
  };
}
