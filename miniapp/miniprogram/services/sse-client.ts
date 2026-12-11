import { CONFIG } from '../config';
import { CitationItem, SseEvent } from '../types/api';
import { decodeUtf8Bytes, StatefulUtf8Decoder } from '../utils/utf8-decoder';
import { ensureAuthenticated, extractApiError } from './api';
import { mockStreamChat } from './mock-store';
import { getApiBaseUrl, getUseMock } from './storage';

/**
 * 按 SSE 协议（data: <JSON>\n\n）增量拆帧，解决跨分片 UTF-8 截断与粘包问题。
 */
export class SseFrameParser {
  private readonly utf8 = new StatefulUtf8Decoder();
  private buffer = '';

  public feed(chunk: ArrayBuffer | Uint8Array): SseEvent[] {
    const text = this.utf8.decode(chunk);
    if (!text) {
      return [];
    }
    this.buffer += text.replace(/\r\n/g, '\n');
    return this.drainBuffer(false);
  }

  public flush(): SseEvent[] {
    const tail = this.utf8.flush();
    if (tail) {
      this.buffer += tail.replace(/\r\n/g, '\n');
    }
    return this.drainBuffer(true);
  }

  private drainBuffer(includeIncompleteTail: boolean): SseEvent[] {
    const events: SseEvent[] = [];

    let delimiterIdx = this.buffer.indexOf('\n\n');
    while (delimiterIdx !== -1) {
      const rawFrame = this.buffer.slice(0, delimiterIdx);
      this.buffer = this.buffer.slice(delimiterIdx + 2);
      const parsed = this.parseFrame(rawFrame);
      if (parsed) {
        events.push(parsed);
      }
      delimiterIdx = this.buffer.indexOf('\n\n');
    }

    if (includeIncompleteTail && this.buffer.trim()) {
      const parsed = this.parseFrame(this.buffer);
      this.buffer = '';
      if (parsed) {
        events.push(parsed);
      }
    }

    return events;
  }

  private parseFrame(rawFrame: string): SseEvent | null {
    const lines = rawFrame.split('\n');
    const dataLines: string[] = [];

    for (const line of lines) {
      if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trimStart());
      }
    }

    if (dataLines.length === 0) {
      return null;
    }

    const payload = dataLines.join('\n').trim();
    if (!payload) {
      return null;
    }

    try {
      const parsed = JSON.parse(payload) as Partial<SseEvent>;
      if (
        parsed &&
        (parsed.type === 'delta' ||
          parsed.type === 'citations' ||
          parsed.type === 'done' ||
          parsed.type === 'error')
      ) {
        return parsed as SseEvent;
      }
    } catch {
      // Ignore malformed SSE payload
    }
    return null;
  }
}

export interface StreamChatOptions {
  docId: string;
  query: string;
  onDeltaBatch: (appendedText: string) => void;
  onCitations: (items: CitationItem[]) => void;
  onDone: () => void;
  onError: (err: { code: string; message: string }) => void;
}

export interface StreamChatHandle {
  abort: () => void;
}

/**
 * 4. 问答带页码引用：POST /api/v1/chat/stream (SSE)
 * - 使用 wx.request({ enableChunked: true })
 * - 60ms 节流合并 delta，避免高频 setData 造成页面卡顿
 * - 支持用户主动 abort() 中断生成
 */
export function streamChat(options: StreamChatOptions): StreamChatHandle {
  let aborted = false;
  let finished = false;
  let pendingDelta = '';
  let flushTimer: ReturnType<typeof setTimeout> | null = null;
  let requestTask: WechatMiniprogram.RequestTask | null = null;
  let mockHandle: { abort: () => void } | null = null;

  const clearFlushTimer = (): void => {
    if (flushTimer !== null) {
      clearTimeout(flushTimer);
      flushTimer = null;
    }
  };

  const flushDeltaNow = (): void => {
    clearFlushTimer();
    if (!pendingDelta || aborted) {
      pendingDelta = '';
      return;
    }
    const batch = pendingDelta;
    pendingDelta = '';
    options.onDeltaBatch(batch);
  };

  const enqueueDelta = (text: string): void => {
    if (!text || aborted) {
      return;
    }
    pendingDelta += text;
    if (flushTimer === null) {
      flushTimer = setTimeout(flushDeltaNow, CONFIG.sseFlushIntervalMs);
    }
  };

  const finishDone = (): void => {
    if (finished || aborted) {
      return;
    }
    finished = true;
    flushDeltaNow();
    options.onDone();
  };

  const finishError = (code: string, message: string): void => {
    if (finished || aborted) {
      return;
    }
    finished = true;
    flushDeltaNow();
    options.onError({ code, message });
  };

  const handleEvent = (ev: SseEvent): void => {
    if (aborted || finished) {
      return;
    }
    switch (ev.type) {
      case 'delta':
        enqueueDelta(ev.content);
        break;
      case 'citations':
        flushDeltaNow();
        options.onCitations(Array.isArray(ev.items) ? ev.items : []);
        break;
      case 'done':
        finishDone();
        break;
      case 'error':
        finishError(ev.code || 'INTERNAL_ERROR', ev.message || '模型响应失败');
        break;
      default:
        break;
    }
  };

  if (getUseMock()) {
    mockHandle = mockStreamChat(options.docId, options.query, {
      onDelta: enqueueDelta,
      onCitations: (items) => {
        if (!aborted && !finished) {
          flushDeltaNow();
          options.onCitations(items);
        }
      },
      onDone: finishDone,
      onError: (err) => finishError(err.code, err.message),
    });

    return {
      abort: () => {
        aborted = true;
        flushDeltaNow();
        mockHandle?.abort();
      },
    };
  }

  const startRealStream = async (): Promise<void> => {
    try {
      const session = await ensureAuthenticated();
      if (aborted) {
        return;
      }

      const parser = new SseFrameParser();
      let receivedAnySseFrame = false;
      const rawErrorChunks: Uint8Array[] = [];

      requestTask = wx.request({
        url: `${getApiBaseUrl()}/chat/stream`,
        method: 'POST',
        enableChunked: true,
        responseType: 'arraybuffer',
        header: {
          'Content-Type': 'application/json',
          Accept: 'text/event-stream',
          Authorization: `Bearer ${session.token}`,
        },
        data: {
          doc_id: options.docId,
          query: options.query,
        },
        success: (res) => {
          if (aborted || finished) {
            return;
          }
          if (res.statusCode >= 400) {
            let decodedBody: unknown = res.data;
            if (res.data instanceof ArrayBuffer && res.data.byteLength > 0) {
              decodedBody = decodeUtf8Bytes(res.data);
            } else if (rawErrorChunks.length > 0) {
              const totalLen = rawErrorChunks.reduce(
                (acc, c) => acc + c.byteLength,
                0
              );
              const merged = new Uint8Array(totalLen);
              let offset = 0;
              for (const c of rawErrorChunks) {
                merged.set(c, offset);
                offset += c.byteLength;
              }
              decodedBody = decodeUtf8Bytes(merged);
            }
            const apiErr = extractApiError(
              res.statusCode,
              decodedBody,
              '问答请求失败'
            );
            finishError(apiErr.code, apiErr.message);
            return;
          }

          for (const ev of parser.flush()) {
            receivedAnySseFrame = true;
            handleEvent(ev);
          }

          if (!finished && !aborted) {
            if (receivedAnySseFrame) {
              finishDone();
            } else {
              finishError('INTERNAL_ERROR', '服务端未返回有效回答');
            }
          }
        },
        fail: (err) => {
          if (aborted || finished) {
            return;
          }
          finishError(
            'NETWORK_ERROR',
            err.errMsg || '流式连接中断，请检查网络或后端服务'
          );
        },
      });

      requestTask.onChunkReceived((res) => {
        if (aborted || finished || !res.data) {
          return;
        }
        const bytes = new Uint8Array(res.data);
        if (!receivedAnySseFrame && rawErrorChunks.length < 4) {
          rawErrorChunks.push(bytes);
        }
        const events = parser.feed(bytes);
        for (const ev of events) {
          receivedAnySseFrame = true;
          handleEvent(ev);
        }
      });
    } catch (err) {
      if (aborted || finished) {
        return;
      }
      const message =
        err instanceof Error ? err.message : '登录或发起问答请求失败';
      finishError('UNAUTHORIZED', message);
    }
  };

  void startRealStream();

  return {
    abort: () => {
      aborted = true;
      clearFlushTimer();
      pendingDelta = '';
      if (requestTask) {
        try {
          requestTask.abort();
        } catch {
          // ignore
        }
        requestTask = null;
      }
    },
  };
}
