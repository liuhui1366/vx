import { CitationItem } from '../../types/api';

Component({
  properties: {
    visible: {
      type: Boolean,
      value: false,
    },
    docTitle: {
      type: String,
      value: '',
    },
    citations: {
      type: Array,
      value: [] as CitationItem[],
    },
    activeIndex: {
      type: Number,
      value: 1,
    },
  },

  data: {
    currentIndex: 1,
    activeCitation: null as CitationItem | null,
  },

  observers: {
    'citations, activeIndex': function (
      citations: CitationItem[],
      activeIndex: number
    ) {
      this.syncActiveCitation(citations, activeIndex);
    },
  },

  methods: {
    syncActiveCitation(citations: CitationItem[], targetIndex: number) {
      if (!Array.isArray(citations) || citations.length === 0) {
        this.setData({
          currentIndex: 1,
          activeCitation: null,
        });
        return;
      }

      const matched =
        citations.find((item) => item.index === targetIndex) || citations[0];
      this.setData({
        currentIndex: matched.index,
        activeCitation: matched,
      });
    },

    onSelectTab(e: WechatMiniprogram.TouchEvent) {
      const idx = Number(e.currentTarget.dataset.index);
      const list = this.properties.citations as CitationItem[];
      this.syncActiveCitation(list, idx);
    },

    onClose() {
      this.triggerEvent('close');
    },

    noop() {
      // 阻止点击弹窗主体冒泡关闭
    },
  },
});
