export interface RuntimeConfig {
  /** 后端 API 基础路径（含 /api/v1） */
  apiBaseUrl: string;
  /** 默认是否开启本地 Mock 模式（可在首页一键切换真机/后端联调） */
  defaultUseMock: boolean;
  /** 本地 dev 登录兜底 code（仅在真机/后端 APP_ENV=dev 且 wx.login 不可用时使用） */
  devFallbackCode: string;
  /** 单 PDF 上传大小上限（字节，与契约一致 20 MB） */
  maxPdfSizeBytes: number;
  /** 文档解析状态轮询间隔（毫秒） */
  pollIntervalMs: number;
  /** 文档解析状态轮询超时（毫秒） */
  pollTimeoutMs: number;
  /** SSE delta 合并渲染节流周期（毫秒） */
  sseFlushIntervalMs: number;
}

export const CONFIG: RuntimeConfig = {
  apiBaseUrl: 'http://127.0.0.1:8000/api/v1',
  defaultUseMock: true,
  devFallbackCode: 'dev_miniapp_user',
  maxPdfSizeBytes: 20 * 1024 * 1024,
  pollIntervalMs: 2000,
  pollTimeoutMs: 120000,
  sseFlushIntervalMs: 60,
};
