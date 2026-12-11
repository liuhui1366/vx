from pathlib import Path

from evaluation import (
    CATEGORIES,
    EVAL_DIR,
    citation_hits,
    correctly_refused,
    load_dataset,
    recall_at_5,
    summarize,
)
from run_eval import category_records, cli_parser, live_run, offline_runs

CATEGORY_NAMES = {
    "fact": "单点事实",
    "comparison": "跨页对比",
    "table": "表格与指标",
    "unanswerable": "文档外拒答",
}
COLUMNS = (
    "配置",
    "题数",
    "Recall@5",
    "Citation Precision",
    "Refusal Accuracy",
    "Mean TTFT (ms)",
    "P95 TTFT (ms)",
    "TTFT 样本",
    "协议/请求错误",
)


def percent(value):
    return "—" if value is None else f"{value:.1%}"


def time_ms(value):
    return "—" if value is None else f"{value:.3f}"


def metric_row(name, records):
    m = summarize(records)
    precision = percent(m["citation_precision"])
    if m["citation_total"]:
        precision += f" ({m['citation_hits']}/{m['citation_total']})"
    refusal = percent(m["refusal_accuracy"])
    if m["refusal_total"]:
        refusal += f" ({m['refusal_correct']}/{m['refusal_total']})"
    return (
        name,
        str(m["questions"]),
        percent(m["recall_at_5"]),
        precision,
        refusal,
        time_ms(m["mean_ttft_ms"]),
        time_ms(m["p95_ttft_ms"]),
        str(m["timed_queries"]),
        str(m["errors"]),
    )


def table(runs, category=None):
    rows = [COLUMNS, ("---",) * len(COLUMNS)]
    for name, records in runs.items():
        rows.append(
            metric_row(
                name,
                records if category is None else category_records(records, category),
            )
        )
    return ["| " + " | ".join(row) + " |" for row in rows]


def issues(question, outcome):
    if outcome.error is not None:
        return ["请求或流协议错误"]
    if question.unanswerable:
        return [] if correctly_refused(outcome) else ["文档外问题未正确拒答"]
    problems = []
    recall = recall_at_5(question, outcome)
    if recall is not None and recall < 1:
        problems.append("Top 5 缺少金标页")
    if not outcome.citations:
        problems.append("缺少引用")
    elif citation_hits(question, outcome) < len(outcome.citations):
        problems.append("引用命中非金标页或文档")
    valid = {
        cite.page_num
        for cite in outcome.citations
        if cite.doc_id == question.gold_doc_id
    }
    if (
        question.category == "comparison"
        and valid
        and not set(question.gold_pages).issubset(valid)
    ):
        problems.append("跨页证据引用不完整")
    return problems


def excerpt(text, limit=160):
    flat = " ".join(text.split())
    if len(flat) > limit:
        flat = flat[: limit - 1] + "…"
    return flat.replace("<", "&lt;").replace(">", "&gt;").replace("`", "\\`")


def bad_cases(runs, documents):
    variants = {
        name: {q.id: outcome for q, outcome in records}
        for name, records in runs.items()
    }
    picked = []
    for category in ("comparison", "unanswerable", "table", "fact"):
        first = next(
            (
                q
                for q, _ in next(iter(runs.values()))
                if q.category == category
                and any(issues(q, results[q.id]) for results in variants.values())
            ),
            None,
        )
        if first is not None:
            picked.append(first)
    if not picked:
        return ["本轮未发现检索漏页、引用页码错误、未正确拒答或流协议错误。"]
    lines = []
    for q in picked:
        lines += [
            f"### {q.id} · {CATEGORY_NAMES[q.category]}",
            "",
            f"- 问题「{excerpt(q.query)}」",
            f"- 金标文档为 {documents[q.gold_doc_id].title}，证据页为 {list(q.gold_pages)}。{excerpt(q.gold_answer)}",
        ]
        for name, results in variants.items():
            outcome = results[q.id]
            retrieved = (
                "不可观测"
                if outcome.retrieved_pages is None
                else str(list(outcome.retrieved_pages))
            )
            cited = (
                ", ".join(
                    str(c.page_num)
                    if c.doc_id == q.gold_doc_id
                    else f"其他文档 p.{c.page_num}"
                    for c in outcome.citations
                )
                or "无"
            )
            problems = "、".join(issues(q, outcome)) or "证据与拒答规则通过"
            lines.append(
                f"- {name}的判定为「{problems}」。候选页 {retrieved}，引用页 {cited}。"
                f"输出为「{excerpt(outcome.error or outcome.answer) or '无'}」"
            )
        lines.append("")
    return lines


def write_report(path, runs, mode, documents):
    notes = (
        "离线采用同一批虚构文档与同一问答集。基线按关键词命中次数排序并引用一页。优化版按 BM25 和"
        "同义词归一化后的词向量余弦相似度排名，再用 RRF 融合，按文档内真实页号选取原文证据。"
        "离线输出是抽取式模拟，延迟测量本机检索到首段文本生成的耗时。语料预处理在计时之外。"
        "质量指标可复现，耗时随机器和负载波动。"
        if mode == "offline"
        else "实时通过微信登录契约、PDF 上传和 READY 轮询后发起 SSE。后端为每次上传分配的文档 ID 会映射回语料 ID。"
        "契约未公开 Top 5 候选页，实时 Recall@5 显示为 —。TTFT 从发送问答请求到收到首个非空白 delta；"
        "登录、上传和轮询在计时之外。"
    )
    lines = [
        "# RAG MVP v1 量化评测",
        "",
        notes,
        "",
        "## 总体指标",
        "",
        *table(runs),
        "",
    ]
    if mode == "offline" and all(
        summarize(records)["recall_at_5"] == 1 for records in runs.values()
    ):
        lines += ["两组均召回了全部金标页，本轮小规模语料的 Recall@5 已达到上限。", ""]
    lines += ["## 分题型明细", ""]
    for category in CATEGORIES:
        lines += [f"### {CATEGORY_NAMES[category]}", "", *table(runs, category), ""]
    lines += [
        "## 典型 Bad Case",
        "",
        *bad_cases(runs, documents),
        "",
        "## 统计口径",
        "",
        "- Recall@5 对可回答题取宏平均。每题用 Top 5 去重候选页命中数除以金标页数。",
        "- Citation Precision 对已完成答复中的引用取微平均，文档 ID 与 1-based 页码均须匹配。文档外题的引用都算错误。",
        "- Refusal Accuracy 仅统计 8 道文档外题，要求明确拒答、引用为空且正文无引用角标。请求失败计作拒答失败。",
        "- P95 使用最近秩。只统计观测到首字的请求，含首字后中断的请求。— 表示无观测值或该指标不适用。",
        "- 金标答案用于人工核对个案，质量指标衡量检索、引用和拒答。",
        "",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def main():
    parser = cli_parser("Generate the baseline comparison Markdown report.")
    parser.add_argument(
        "--output", type=Path, default=EVAL_DIR / "reports" / "benchmark_report.md"
    )
    parser.add_argument(
        "--baseline-url", help="Optional second FastAPI origin for a live comparison"
    )
    args = parser.parse_args()
    if args.baseline_url and args.mode != "live":
        parser.error("--baseline-url applies to live mode")
    try:
        documents, questions = load_dataset()
        if args.mode == "offline":
            runs = offline_runs(documents, questions)
        else:
            runs = {}
            if args.baseline_url:
                runs["实时基线"] = live_run(
                    documents, questions, args.baseline_url, args
                )
            runs["实时服务"] = live_run(documents, questions, args.base_url, args)
        write_report(args.output, runs, args.mode, documents)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"评测失败：{exc}\n")
    print(f"已生成报告 {args.output}")
    return int(
        any(
            outcome.error is not None
            for records in runs.values()
            for _, outcome in records
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
