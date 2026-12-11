import {
  ApiError,
  ensureAuthenticated,
  getDocumentStatus,
  pollDocumentStatus,
  PollHandle,
  uploadPdf,
} from '../../services/api';
import { getInitialMockDocuments } from '../../services/mock-store';
import {
  clearAuthSession,
  getApiBaseUrl,
  getCachedDocuments,
  getUseMock,
  removeCachedDocument,
  setUseMock,
  upsertCachedDocument,
} from '../../services/storage';
import { DocumentStatus, DocumentStatusResponse } from '../../types/api';
import { formatFileSize, formatShortTime } from '../../utils/citation-parser';

interface DocumentCardView extends DocumentStatusResponse {
  sizeText: string;
  timeText: string;
  statusText: string;
  statusClass: string;
}

function mapDocToView(doc: DocumentStatusResponse): DocumentCardView {
  let statusText = '等待解析';
  let statusClass = 'badge-pending';

  if (doc.status === 'PARSING') {
    statusText = '解析中...';
    statusClass = 'badge-parsing';
  } else if (doc.status === 'READY') {
    statusText = doc.page_count ? `已就绪 · ${doc.page_count} 页` : '已就绪';
    statusClass = 'badge-ready';
  } else if (doc.status === 'FAILED') {
    statusText = '解析失败';
    statusClass = 'badge-failed';
  }

  return {
    ...doc,
    sizeText: formatFileSize(doc.file_size),
    timeText: formatShortTime(doc.updated_at || doc.created_at),
    statusText,
    statusClass,
  };
}

Page({
  data: {
    authStatus: 'loading' as 'loading' | 'ready' | 'error',
    authError: '',
    shortUserId: '',
    useMock: true,
    apiBaseUrl: '',
    uploading: false,
    uploadProgress: 0,
    uploadingTitle: '',
    documents: [] as DocumentCardView[],
  },

  pollHandles: new Map<string, PollHandle>(),

  onLoad() {
    this.setData({
      useMock: getUseMock(),
      apiBaseUrl: getApiBaseUrl(),
    });
    this.initAuthAndDocs();
  },

  onShow() {
    this.refreshVisibleDocs();
  },

  onHide() {
    this.stopAllPolling();
  },

  onUnload() {
    this.stopAllPolling();
  },

  async initAuthAndDocs() {
    this.setData({ authStatus: 'loading', authError: '' });
    try {
      const session = await ensureAuthenticated();
      this.setData({
        authStatus: 'ready',
        shortUserId: session.userId.slice(0, 8),
      });
      this.refreshVisibleDocs();
    } catch (err) {
      const message =
        err instanceof Error ? err.message : '微信登录失败，请稍后重试';
      this.setData({
        authStatus: 'error',
        authError: message,
      });
    }
  },

  refreshVisibleDocs() {
    let docs = getCachedDocuments();
    if (getUseMock() && docs.length === 0) {
      const samples = getInitialMockDocuments();
      for (const sample of samples) {
        docs = upsertCachedDocument(sample);
      }
    }

    this.renderDocuments(docs);

    for (const doc of docs) {
      if (this.isPollingRequired(doc.status)) {
        this.ensurePolling(doc.doc_id);
      }
    }
  },

  isPollingRequired(status: DocumentStatus): boolean {
    return status === 'PENDING' || status === 'PARSING';
  },

  renderDocuments(docs: DocumentStatusResponse[]) {
    this.setData({
      documents: docs.map(mapDocToView),
    });
  },

  ensurePolling(docId: string) {
    if (this.pollHandles.has(docId)) {
      return;
    }

    const handle = pollDocumentStatus(docId, {
      onUpdate: (updated) => {
        const nextList = upsertCachedDocument(updated);
        this.renderDocuments(nextList);
      },
      onComplete: (finalDoc) => {
        this.stopPolling(docId);
        const nextList = upsertCachedDocument(finalDoc);
        this.renderDocuments(nextList);
        if (finalDoc.status === 'READY') {
          wx.showToast({
            title: 'PDF 解析完成',
            icon: 'success',
            duration: 1500,
          });
        }
      },
      onError: (err) => {
        this.stopPolling(docId);
        if (err.code === 'POLL_TIMEOUT') {
          wx.showToast({ title: err.message, icon: 'none' });
        }
      },
    });

    this.pollHandles.set(docId, handle);
  },

  stopPolling(docId: string) {
    const handle = this.pollHandles.get(docId);
    if (handle) {
      handle.cancel();
      this.pollHandles.delete(docId);
    }
  },

  stopAllPolling() {
    this.pollHandles.forEach((handle) => handle.cancel());
    this.pollHandles.clear();
  },

  onRetryLogin() {
    clearAuthSession();
    void this.initAuthAndDocs();
  },

  onToggleMode() {
    if (this.data.uploading) {
      return;
    }
    const nextMock = !this.data.useMock;
    this.stopAllPolling();
    setUseMock(nextMock);
    clearAuthSession();
    this.setData({
      useMock: nextMock,
      apiBaseUrl: getApiBaseUrl(),
    });
    wx.showToast({
      title: nextMock ? '已切换至本地 Mock 模式' : '已切换至本地后端联调',
      icon: 'none',
    });
    void this.initAuthAndDocs();
  },

  onChoosePdf() {
    if (this.data.uploading) {
      return;
    }

    wx.chooseMessageFile({
      count: 1,
      type: 'file',
      extension: ['pdf'],
      success: (res) => {
        const file = res.tempFiles[0];
        if (!file) {
          return;
        }
        const title = file.name || '未命名文档.pdf';
        void this.startUpload(file.path, title, file.size);
      },
      fail: (err) => {
        if (err.errMsg && err.errMsg.indexOf('cancel') !== -1) {
          return;
        }
        wx.showToast({
          title: '未获取到聊天中的 PDF 文件',
          icon: 'none',
        });
      },
    });
  },

  onMockQuickUpload() {
    if (this.data.uploading || !this.data.useMock) {
      return;
    }
    const seq = this.data.documents.length + 1;
    void this.startUpload(
      'mock://sample.pdf',
      `技术白皮书_第${seq}份.pdf`,
      1850400
    );
  },

  async startUpload(filePath: string, title: string, fileSize: number) {
    this.setData({
      uploading: true,
      uploadProgress: 0,
      uploadingTitle: title,
    });

    try {
      const uploaded = await uploadPdf({
        filePath,
        title,
        fileSize,
        onProgress: (percent) => {
          this.setData({ uploadProgress: percent });
        },
      });

      this.renderDocuments(getCachedDocuments());
      this.ensurePolling(uploaded.doc_id);
      wx.showToast({
        title: '上传成功，正在解析',
        icon: 'none',
      });
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : '上传失败，请检查文件格式与网络';
      wx.showModal({
        title: '上传失败',
        content: msg,
        showCancel: false,
      });
    } finally {
      this.setData({
        uploading: false,
        uploadProgress: 0,
        uploadingTitle: '',
      });
    }
  },

  async onTapDocument(e: WechatMiniprogram.TouchEvent) {
    const docId = String(e.currentTarget.dataset.docId || '');
    const doc = this.data.documents.find((item) => item.doc_id === docId);
    if (!doc) {
      return;
    }

    if (doc.status === 'READY') {
      const query = [
        `docId=${encodeURIComponent(doc.doc_id)}`,
        `title=${encodeURIComponent(doc.title)}`,
        `pageCount=${doc.page_count ?? 0}`,
      ].join('&');
      wx.navigateTo({
        url: `/pages/chat/chat?${query}`,
      });
      return;
    }

    if (doc.status === 'FAILED') {
      wx.showModal({
        title: '解析失败',
        content: doc.error_msg || '文档解析发生错误，请重新上传 PDF',
        showCancel: false,
      });
      return;
    }

    // PENDING / PARSING：主动刷新一次状态并确保后台轮询运行
    try {
      const latest = await getDocumentStatus(doc.doc_id);
      const nextList = upsertCachedDocument(latest);
      this.renderDocuments(nextList);
      if (this.isPollingRequired(latest.status)) {
        this.ensurePolling(latest.doc_id);
        wx.showToast({
          title: latest.status === 'PARSING' ? '正在解析中...' : '排队解析中...',
          icon: 'none',
        });
      }
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '刷新状态失败';
      wx.showToast({ title: msg, icon: 'none' });
    }
  },

  onRemoveDocument(e: WechatMiniprogram.TouchEvent) {
    const docId = String(e.currentTarget.dataset.docId || '');
    if (!docId) {
      return;
    }
    this.stopPolling(docId);
    const nextList = removeCachedDocument(docId);
    this.renderDocuments(nextList);
  },
});
