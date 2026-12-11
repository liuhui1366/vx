# RAG MVP v1 量化评测

离线采用同一批虚构文档与同一问答集。基线按关键词命中次数排序并引用一页。优化版按 BM25 和同义词归一化后的词向量余弦相似度排名，再用 RRF 融合，按文档内真实页号选取原文证据。离线输出是抽取式模拟，延迟测量本机检索到首段文本生成的耗时。语料预处理在计时之外。质量指标可复现，耗时随机器和负载波动。

## 总体指标

| 配置 | 题数 | Recall@5 | Citation Precision | Refusal Accuracy | Mean TTFT (ms) | P95 TTFT (ms) | TTFT 样本 | 协议/请求错误 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 关键词基线 | 50 | 100.0% | 91.1% (41/45) | 62.5% (5/8) | 0.019 | 0.027 | 50 | 0 |
| BM25 + 模拟向量 RRF + 页码约束 | 50 | 100.0% | 93.0% (53/57) | 62.5% (5/8) | 0.053 | 0.097 | 50 | 0 |

两组均召回了全部金标页，本轮小规模语料的 Recall@5 已达到上限。

## 分题型明细

### 单点事实

| 配置 | 题数 | Recall@5 | Citation Precision | Refusal Accuracy | Mean TTFT (ms) | P95 TTFT (ms) | TTFT 样本 | 协议/请求错误 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 关键词基线 | 20 | 100.0% | 95.0% (19/20) | — | 0.019 | 0.028 | 20 | 0 |
| BM25 + 模拟向量 RRF + 页码约束 | 20 | 100.0% | 95.0% (19/20) | — | 0.047 | 0.059 | 20 | 0 |

### 跨页对比

| 配置 | 题数 | Recall@5 | Citation Precision | Refusal Accuracy | Mean TTFT (ms) | P95 TTFT (ms) | TTFT 样本 | 协议/请求错误 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 关键词基线 | 12 | 100.0% | 100.0% (12/12) | — | 0.020 | 0.024 | 12 | 0 |
| BM25 + 模拟向量 RRF + 页码约束 | 12 | 100.0% | 100.0% (24/24) | — | 0.055 | 0.069 | 12 | 0 |

### 表格与指标

| 配置 | 题数 | Recall@5 | Citation Precision | Refusal Accuracy | Mean TTFT (ms) | P95 TTFT (ms) | TTFT 样本 | 协议/请求错误 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 关键词基线 | 10 | 100.0% | 100.0% (10/10) | — | 0.020 | 0.023 | 10 | 0 |
| BM25 + 模拟向量 RRF + 页码约束 | 10 | 100.0% | 100.0% (10/10) | — | 0.065 | 0.100 | 10 | 0 |

### 文档外拒答

| 配置 | 题数 | Recall@5 | Citation Precision | Refusal Accuracy | Mean TTFT (ms) | P95 TTFT (ms) | TTFT 样本 | 协议/请求错误 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 关键词基线 | 8 | — | 0.0% (0/3) | 62.5% (5/8) | 0.019 | 0.022 | 8 | 0 |
| BM25 + 模拟向量 RRF + 页码约束 | 8 | — | 0.0% (0/3) | 62.5% (5/8) | 0.047 | 0.051 | 8 | 0 |

## 典型 Bad Case

### q06 · 跨页对比

- 问题「Compare the median recovery time in the baseline restore drill with the revised restore drill.」
- 金标文档为 Harbor backup exercise，证据页为 [3, 4]。The baseline median was 42 minutes and the revised median was 24 minutes, an 18-minute reduction.
- 关键词基线的判定为「跨页证据引用不完整」。候选页 [3, 4, 1, 6]，引用页 3。输出为「Baseline restore drill results | median recovery time: 42 minutes | recovery point: 15 minutes | integrity: 98.5%.[1]」
- BM25 + 模拟向量 RRF + 页码约束的判定为「证据与拒答规则通过」。候选页 [3, 4, 6, 1]，引用页 3, 4。输出为「Baseline restore drill results | median recovery time: 42 minutes | recovery point: 15 minutes | integrity: 98.5%.[1] Revised restore drill results | median re…」

### q26 · 文档外拒答

- 问题「Which GPU model was used for the blended search lookup?」
- 金标文档为 Lark search pilot，证据页为 []。The pilot report does not name a GPU model.
- 关键词基线的判定为「文档外问题未正确拒答」。候选页 [4, 3, 1, 6]，引用页 4。输出为「The blended lookup combines lexical and semantic rankings. Blended lookup quality | top-five recall: 86% | median response latency: 118 ms.[1]」
- BM25 + 模拟向量 RRF + 页码约束的判定为「文档外问题未正确拒答」。候选页 [4, 3, 1, 6]，引用页 4。输出为「The blended lookup combines lexical and semantic rankings. Blended lookup quality | top-five recall: 86% | median response latency: 118 ms.[1]」

### q15 · 单点事实

- 问题「How often is the FieldShelf catalog index refreshed?」
- 金标文档为 Lark search pilot，证据页为 [2]。Every 6 hours.
- 关键词基线的判定为「引用命中非金标页或文档」。候选页 [1, 2, 8, 7]，引用页 1。输出为「The Lark search pilot studied a synthetic catalog named FieldShelf. The pilot identifier was LS-44 and the technical lead role was Index Custodian.[1]」
- BM25 + 模拟向量 RRF + 页码约束的判定为「引用命中非金标页或文档」。候选页 [1, 2, 8, 7]，引用页 1。输出为「The Lark search pilot studied a synthetic catalog named FieldShelf. The pilot identifier was LS-44 and the technical lead role was Index Custodian.[1]」


## 统计口径

- Recall@5 对可回答题取宏平均。每题用 Top 5 去重候选页命中数除以金标页数。
- Citation Precision 对已完成答复中的引用取微平均，文档 ID 与 1-based 页码均须匹配。文档外题的引用都算错误。
- Refusal Accuracy 仅统计 8 道文档外题，要求明确拒答、引用为空且正文无引用角标。请求失败计作拒答失败。
- P95 使用最近秩。只统计观测到首字的请求，含首字后中断的请求。— 表示无观测值或该指标不适用。
- 金标答案用于人工核对个案，质量指标衡量检索、引用和拒答。
