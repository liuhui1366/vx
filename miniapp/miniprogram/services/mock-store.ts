import {
  CitationItem,
  DocumentStatusResponse,
  UploadDocumentResponse,
  WxLoginResponse,
} from '../types/api';

interface MockDocRecord {
  doc_id: string;
  title: string;
  file_size: number;
  page_count: number;
  created_ms: number;
  created_at: string;
  alwaysReady?: boolean;
}

const SAMPLE_DOC_ID = '6ba7b810-9dad-11d1-80b4-00c04fd430c8';

const mockDocs = new Map<string, MockDocRecord>([
  [
    SAMPLE_DOC_ID,
    {
      doc_id: SAMPLE_DOC_ID,
      title: 'Attention_Is_All_You_Need.pdf',
      file_size: 2215244,
      page_count: 15,
      created_ms: Date.now() - 600_000,
      created_at: new Date(Date.now() - 600_000).toISOString(),
      alwaysReady: true,
    },
  ],
]);

function generateMockUuid(): string {
  const hex = (): string =>
    Math.floor((1 + Math.random()) * 0x10000)
      .toString(16)
      .slice(1);
  return `${hex()}${hex()}-${hex()}-4${hex().slice(1)}-a${hex().slice(1)}-${hex()}${hex()}${hex()}`;
}

export function getInitialMockDocuments(): DocumentStatusResponse[] {
  return Array.from(mockDocs.values()).map((rec) =>
    buildMockStatusSnapshot(rec)
  );
}

function buildMockStatusSnapshot(rec: MockDocRecord): DocumentStatusResponse {
  const nowIso = new Date().toISOString();
  if (rec.alwaysReady) {
    return {
      doc_id: rec.doc_id,
      title: rec.title,
      file_size: rec.file_size,
      page_count: rec.page_count,
      status: 'READY',
      error_msg: null,
      created_at: rec.created_at,
      updated_at: rec.created_at,
    };
  }

  const elapsed = Date.now() - rec.created_ms;
  if (elapsed < 2200) {
    return {
      doc_id: rec.doc_id,
      title: rec.title,
      file_size: rec.file_size,
      page_count: null,
      status: 'PENDING',
      error_msg: null,
      created_at: rec.created_at,
      updated_at: nowIso,
    };
  }
  if (elapsed < 5000) {
    return {
      doc_id: rec.doc_id,
      title: rec.title,
      file_size: rec.file_size,
      page_count: null,
      status: 'PARSING',
      error_msg: null,
      created_at: rec.created_at,
      updated_at: nowIso,
    };
  }
  return {
    doc_id: rec.doc_id,
    title: rec.title,
    file_size: rec.file_size,
    page_count: rec.page_count,
    status: 'READY',
    error_msg: null,
    created_at: rec.created_at,
    updated_at: nowIso,
  };
}

export function mockWxLogin(): Promise<WxLoginResponse> {
  return new Promise((resolve) => {
    setTimeout(() => {
      resolve({
        token: 'mock_jwt_token_vx_mvp_v1',
        expires_in: 604800,
        user_id: '550e8400-e29b-41d4-a716-446655440000',
      });
    }, 180);
  });
}

export function mockUploadPdf(
  title: string,
  fileSize: number,
  onProgress?: (percent: number) => void
): Promise<UploadDocumentResponse> {
  return new Promise((resolve) => {
    const docId = generateMockUuid();
    const createdAt = new Date().toISOString();
    const record: MockDocRecord = {
      doc_id: docId,
      title,
      file_size: fileSize > 0 ? fileSize : 1048576,
      page_count: Math.max(4, Math.min(28, Math.round(fileSize / 150_000) || 12)),
      created_ms: Date.now(),
      created_at: createdAt,
    };
    mockDocs.set(docId, record);

    let progress = 25;
    onProgress?.(progress);
    const timer = setInterval(() => {
      progress = Math.min(100, progress + 25);
      onProgress?.(progress);
      if (progress >= 100) {
        clearInterval(timer);
        resolve({
          doc_id: docId,
          title,
          file_size: record.file_size,
          status: 'PENDING',
          created_at: createdAt,
        });
      }
    }, 150);
  });
}

export function mockGetDocumentStatus(
  docId: string
): Promise<DocumentStatusResponse | null> {
  return new Promise((resolve) => {
    setTimeout(() => {
      const rec = mockDocs.get(docId);
      if (!rec) {
        resolve(null);
        return;
      }
      resolve(buildMockStatusSnapshot(rec));
    }, 200);
  });
}

export interface MockStreamCallbacks {
  onDelta: (chunk: string) => void;
  onCitations: (items: CitationItem[]) => void;
  onDone: () => void;
  onError: (err: { code: string; message: string }) => void;
}

export function mockStreamChat(
  docId: string,
  query: string,
  callbacks: MockStreamCallbacks
): { abort: () => void } {
  let aborted = false;
  let timer: ReturnType<typeof setTimeout> | null = null;

  const isOutOfScope = /天气|股价|彩票|明天.*雨/.test(query);

  const chunks = isOutOfScope
    ? [
        '当前 PDF 文档中未包含',
        '与该问题相关的信息，',
        '因此无法基于原文给出回答。',
        '请尝试询问文档内的核心观点、',
        '实验数据或章节结论。',
      ]
    : [
        '根据所选 PDF 原文内容，',
        '核心结论如下：\n\n',
        '1. **架构创新**：作者提出完全基于自注意力机制的 Transformer 架构，彻底摒弃循环与卷积结构，大幅提升训练并行度[1]。\n',
        '2. **实验效果**：在 WMT 2014 英德翻译任务上取得了 28.4 BLEU 的新纪录，同时训练成本显著低于此前最优模型[2]。\n',
        '3. **泛化能力**：该架构同样适用于英语句法成分解析等其他序列建模任务，在有限数据下也表现稳健[3]。',
      ];

  const citations: CitationItem[] = isOutOfScope
    ? []
    : [
        {
          index: 1,
          doc_id: docId,
          page_num: 1,
          quote:
            'We propose a new simple network architecture, the Transformer, based solely on attention mechanisms, dispensing with recurrence and convolutions entirely.',
        },
        {
          index: 2,
          doc_id: docId,
          page_num: 8,
          quote:
            'On the WMT 2014 English-to-German translation task, the big transformer model (Transformer (big)) outperforms the best previously reported models by more than 2.0 BLEU, establishing a new state-of-the-art BLEU score of 28.4.',
        },
        {
          index: 3,
          doc_id: docId,
          page_num: 10,
          quote:
            'To evaluate if the Transformer can generalize to other tasks we performed experiments on English constituency parsing... our model performs surprisingly well.',
        },
      ];

  let idx = 0;
  const emitNext = (): void => {
    if (aborted) {
      return;
    }
    if (idx < chunks.length) {
      callbacks.onDelta(chunks[idx]);
      idx += 1;
      timer = setTimeout(emitNext, 130);
      return;
    }
    callbacks.onCitations(citations);
    timer = setTimeout(() => {
      if (!aborted) {
        callbacks.onDone();
      }
    }, 80);
  };

  timer = setTimeout(emitNext, 220);

  return {
    abort: () => {
      aborted = true;
      if (timer !== null) {
        clearTimeout(timer);
        timer = null;
      }
    },
  };
}
