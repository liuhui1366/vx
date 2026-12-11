import { streamChat, StreamChatHandle } from '../../services/sse-client';
import { ChatMessage, CitationItem } from '../../types/api';
import { parseCitationSegments } from '../../utils/citation-parser';

const SUGGESTED_QUESTIONS = [
  '这篇文章的核心结论是什么？',
  '总结文中的关键方法与实验结果',
  '明天北京天气怎么样？（拒答测试）',
];

Page({
  data: {
    docId: '',
    docTitle: '',
    pageCount: 0,
    inputText: '',
    isStreaming: false,
    messages: [] as ChatMessage[],
    scrollIntoView: '',
    suggestedQuestions: SUGGESTED_QUESTIONS,
    modalVisible: false,
    modalCitations: [] as CitationItem[],
    modalActiveIndex: 1,
  },

  activeStream: null as StreamChatHandle | null,
  activeAssistantIndex: -1,
  msgSeq: 0,

  onLoad(options: Record<string, string | undefined>) {
    const docId = options.docId ? decodeURIComponent(options.docId) : '';
    const docTitle = options.title ? decodeURIComponent(options.title) : 'PDF 文档';
    const pageCount = Number(options.pageCount || 0);

    if (!docId) {
      wx.showToast({ title: '缺少文档 ID', icon: 'none' });
      setTimeout(() => wx.navigateBack(), 800);
      return;
    }

    wx.setNavigationBarTitle({ title: docTitle });
    this.setData({
      docId,
      docTitle,
      pageCount: Number.isFinite(pageCount) ? pageCount : 0,
    });
  },

  onUnload() {
    this.abortActiveStream();
  },

  nextMessageId(prefix: string): string {
    this.msgSeq += 1;
    return `${prefix}_${Date.now()}_${this.msgSeq}`;
  },

  onInput(e: WechatMiniprogram.Input) {
    this.setData({ inputText: e.detail.value });
  },

  onTapSuggestion(e: WechatMiniprogram.TouchEvent) {
    const query = String(e.currentTarget.dataset.query || '').trim();
    if (!query || this.data.isStreaming) {
      return;
    }
    this.sendQuestion(query);
  },

  onSend() {
    const query = this.data.inputText.trim();
    if (!query || this.data.isStreaming) {
      return;
    }
    if (query.length > 1000) {
      wx.showToast({ title: '问题长度不能超过 1000 字', icon: 'none' });
      return;
    }
    this.sendQuestion(query);
  },

  sendQuestion(query: string) {
    const userMsg: ChatMessage = {
      id: this.nextMessageId('u'),
      role: 'user',
      content: query,
      segments: [{ kind: 'text', text: query }],
      citations: [],
    };

    const assistantMsg: ChatMessage = {
      id: this.nextMessageId('a'),
      role: 'assistant',
      content: '',
      segments: [],
      citations: [],
      streaming: true,
    };

    const nextMessages = [...this.data.messages, userMsg, assistantMsg];
    const assistantIndex = nextMessages.length - 1;
    this.activeAssistantIndex = assistantIndex;

    this.setData({
      messages: nextMessages,
      inputText: '',
      isStreaming: true,
      scrollIntoView: `msg_${assistantMsg.id}`,
    });

    let accumulated = '';

    this.activeStream = streamChat({
      docId: this.data.docId,
      query,
      onDeltaBatch: (appendedText) => {
        accumulated += appendedText;
        const segments = parseCitationSegments(accumulated);
        const keyPrefix = `messages[${assistantIndex}]`;
        this.setData({
          [`${keyPrefix}.content`]: accumulated,
          [`${keyPrefix}.segments`]: segments,
          scrollIntoView: 'scroll_bottom_anchor',
        });
      },
      onCitations: (items) => {
        const keyPrefix = `messages[${assistantIndex}]`;
        this.setData({
          [`${keyPrefix}.citations`]: items,
          scrollIntoView: 'scroll_bottom_anchor',
        });
      },
      onDone: () => {
        const keyPrefix = `messages[${assistantIndex}]`;
        this.activeStream = null;
        this.activeAssistantIndex = -1;
        this.setData({
          [`${keyPrefix}.streaming`]: false,
          isStreaming: false,
          scrollIntoView: 'scroll_bottom_anchor',
        });
      },
      onError: (err) => {
        const keyPrefix = `messages[${assistantIndex}]`;
        this.activeStream = null;
        this.activeAssistantIndex = -1;
        this.setData({
          [`${keyPrefix}.streaming`]: false,
          [`${keyPrefix}.errorMsg`]: `${err.message} (${err.code})`,
          isStreaming: false,
          scrollIntoView: 'scroll_bottom_anchor',
        });
      },
    });
  },

  onStopGenerate() {
    this.abortActiveStream();
  },

  abortActiveStream() {
    if (!this.activeStream) {
      return;
    }
    this.activeStream.abort();
    this.activeStream = null;

    const idx = this.activeAssistantIndex;
    this.activeAssistantIndex = -1;

    if (idx >= 0 && idx < this.data.messages.length) {
      const keyPrefix = `messages[${idx}]`;
      this.setData({
        [`${keyPrefix}.streaming`]: false,
        [`${keyPrefix}.aborted`]: true,
        isStreaming: false,
      });
    } else {
      this.setData({ isStreaming: false });
    }
  },

  onTapCitation(e: WechatMiniprogram.TouchEvent) {
    const msgId = String(e.currentTarget.dataset.msgId || '');
    const citeIndex = Number(e.currentTarget.dataset.citeIndex || 1);
    const msg = this.data.messages.find((item) => item.id === msgId);
    if (!msg) {
      return;
    }

    if (!msg.citations || msg.citations.length === 0) {
      wx.showToast({
        title: msg.streaming ? '正在生成引用信息，请稍候' : '暂无对应原文引用',
        icon: 'none',
      });
      return;
    }

    this.setData({
      modalVisible: true,
      modalCitations: msg.citations,
      modalActiveIndex: citeIndex,
    });
  },

  onCloseCitationModal() {
    this.setData({ modalVisible: false });
  },
});
