import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from uuid import UUID

EVAL_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = EVAL_DIR / "datasets"
CATEGORIES = {"fact": 20, "comparison": 12, "table": 10, "unanswerable": 8}
REFUSAL = re.compile(
    r"(?:没有找到足够|未找到相关|文档(?:中)?未(?:提供|提及|说明)|无法(?:从|根据|回答|确定)|"
    r"(?:cannot|can't|unable to) (?:answer|determine|find)|"
    r"(?:document|report|rehearsal|pilot|corpus) (?:does not|doesn't) "
    r"(?:contain|provide|include|specify|mention|state|say|report|give)|"
    r"(?:not enough|insufficient|no relevant) (?:information|evidence|context))",
    re.IGNORECASE,
)
MARKER = re.compile(r"\[(\d+)\]")


@dataclass(frozen=True)
class Page:
    page_num: int
    chunks: tuple[str, ...]


@dataclass(frozen=True)
class Document:
    doc_id: str
    title: str
    pages: tuple[Page, ...]


@dataclass(frozen=True)
class Question:
    id: str
    category: str
    query: str
    gold_doc_id: str
    gold_pages: tuple[int, ...]
    gold_answer: str
    unanswerable: bool


@dataclass(frozen=True)
class Citation:
    doc_id: str
    page_num: int
    quote: str


@dataclass(frozen=True)
class Outcome:
    answer: str = ""
    citations: tuple[Citation, ...] = ()
    retrieved_pages: tuple[int, ...] | None = None
    ttft_ms: float | None = None
    error: str | None = None


def load_dataset():
    raw = json.loads((DATA_DIR / "mock_corpus.json").read_text(encoding="utf-8"))
    documents = {}
    for item in raw["documents"]:
        doc_id = item["doc_id"]
        pages = tuple(
            Page(page["page_num"], tuple(page["chunks"])) for page in item["pages"]
        )
        if (
            doc_id in documents
            or UUID(doc_id).version != 4
            or not item["title"].strip()
            or not pages
            or any(
                type(page.page_num) is not int
                or page.page_num != i
                or not page.chunks
                or not all(chunk.strip() for chunk in page.chunks)
                for i, page in enumerate(pages, 1)
            )
        ):
            raise ValueError(f"Invalid corpus document: {doc_id}")
        documents[doc_id] = Document(doc_id, item["title"], pages)

    questions = []
    seen = set()
    with (DATA_DIR / "golden_qa_50.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            values = json.loads(line)
            values["gold_pages"] = tuple(values["gold_pages"])
            q = Question(**values)
            document = documents.get(q.gold_doc_id)
            if (
                q.id in seen
                or not q.id
                or not q.query.strip()
                or not q.gold_answer.strip()
                or document is None
                or type(q.unanswerable) is not bool
                or q.unanswerable != (q.category == "unanswerable")
                or q.unanswerable != (not q.gold_pages)
                or len(set(q.gold_pages)) != len(q.gold_pages)
                or any(
                    type(page) is not int or not 1 <= page <= len(document.pages)
                    for page in q.gold_pages
                )
                or (q.category == "comparison" and len(q.gold_pages) < 2)
            ):
                raise ValueError(f"Invalid gold question: {q.id}")
            seen.add(q.id)
            questions.append(q)
    if Counter(q.category for q in questions) != CATEGORIES:
        raise ValueError("Unexpected gold dataset size or category counts")
    return documents, questions


def recall_at_5(question, outcome):
    if question.unanswerable or outcome.retrieved_pages is None:
        return None
    ranked = list(dict.fromkeys(outcome.retrieved_pages))[:5]
    return len(set(question.gold_pages).intersection(ranked)) / len(question.gold_pages)


def citation_hits(question, outcome):
    return sum(
        citation.doc_id == question.gold_doc_id
        and citation.page_num in question.gold_pages
        for citation in outcome.citations
    )


def correctly_refused(outcome):
    return (
        outcome.error is None
        and not outcome.citations
        and not MARKER.search(outcome.answer)
        and bool(REFUSAL.search(outcome.answer))
    )


def summarize(records):
    recall = []
    timings = []
    hits = total_citations = refusals = negatives = errors = 0
    for question, outcome in records:
        score = recall_at_5(question, outcome)
        if score is not None:
            recall.append(score)
        hits += citation_hits(question, outcome)
        total_citations += len(outcome.citations)
        if question.unanswerable:
            negatives += 1
            refusals += correctly_refused(outcome)
        if outcome.ttft_ms is not None:
            timings.append(outcome.ttft_ms)
        errors += outcome.error is not None
    timings.sort()
    return {
        "questions": len(records),
        "recall_at_5": mean(recall) if recall else None,
        "recall_queries": len(recall),
        "citation_precision": hits / total_citations if total_citations else None,
        "citation_hits": hits,
        "citation_total": total_citations,
        "refusal_accuracy": refusals / negatives if negatives else None,
        "refusal_correct": refusals,
        "refusal_total": negatives,
        "mean_ttft_ms": mean(timings) if timings else None,
        "p95_ttft_ms": timings[math.ceil(0.95 * len(timings)) - 1] if timings else None,
        "timed_queries": len(timings),
        "errors": errors,
    }
