import math
import re
from collections import Counter
from dataclasses import dataclass
from time import perf_counter_ns

from evaluation import Citation, Outcome

STOP_WORD_TEXT = (
    "a an and are as at be between by did do does during for from had how in is it many much of on or "
    "than that the their this to used was were what when where which who with would according compare "
    "given listed printed table value values versus change changed"
)
STOP_WORDS = frozenset(STOP_WORD_TEXT.split())
ALIASES = {
    "acceptance": "target",
    "archives": "backup",
    "blended": "hybrid",
    "canary": "trial",
    "checkpoint": "snapshot",
    "checkpoints": "snapshot",
    "crates": "crate",
    "durations": "time",
    "duration": "time",
    "errors": "error",
    "failed": "failure",
    "failures": "failure",
    "identifier": "id",
    "latency": "delay",
    "legacy": "baseline",
    "lookup": "search",
    "maximum": "limit",
    "measurements": "results",
    "observed": "measured",
    "outcome": "results",
    "planned": "target",
    "records": "record",
    "refreshed": "refresh",
    "regions": "region",
    "response": "reply",
    "revised": "updated",
    "routes": "route",
    "scans": "scan",
    "threshold": "target",
    "times": "time",
    "took": "time",
    "verified": "verification",
}
WORDS = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+", re.IGNORECASE)
COMPARISON = re.compile(
    r"\b(compare|versus|change(?:d)?|satisfy|meet)\b|对比|相比|变化", re.IGNORECASE
)


def tokens(text):
    return [word for word in WORDS.findall(text.lower()) if word not in STOP_WORDS]


def semantic_tokens(words):
    return Counter(ALIASES.get(word, word) for word in words)


def ordered(scores):
    return sorted(
        (key for key, value in scores.items() if value > 0),
        key=lambda key: (-scores[key], key),
    )


@dataclass(frozen=True)
class IndexedChunk:
    page_num: int
    text: str
    terms: Counter
    semantic_terms: Counter


class SearchIndex:
    def __init__(self, document):
        self.document = document
        self.chunks = []
        for page in document.pages:
            for text in page.chunks:
                words = tokens(text)
                self.chunks.append(
                    IndexedChunk(
                        page.page_num, text, Counter(words), semantic_tokens(words)
                    )
                )
        self.average_length = (
            sum(chunk.terms.total() for chunk in self.chunks) / len(self.chunks) or 1
        )
        frequencies = Counter(word for chunk in self.chunks for word in chunk.terms)
        self.idf = {
            word: math.log1p((len(self.chunks) - count + 0.5) / (count + 0.5))
            for word, count in frequencies.items()
        }
        self.vector_norms = [
            math.sqrt(sum(count * count for count in chunk.semantic_terms.values()))
            for chunk in self.chunks
        ]

    def rank(self, words, optimized):
        if not optimized:
            return ordered(
                {
                    i: sum(chunk.terms[word] for word in words)
                    for i, chunk in enumerate(self.chunks)
                }
            )

        bm25 = {}
        cosine = {}
        vector = semantic_tokens(words)
        query_norm = math.sqrt(sum(count * count for count in vector.values()))
        for i, chunk in enumerate(self.chunks):
            length_penalty = 1.2 * (
                0.25 + 0.75 * chunk.terms.total() / self.average_length
            )
            bm25[i] = sum(
                self.idf[word] * (freq * 2.2) / (freq + length_penalty)
                for word in words
                if (freq := chunk.terms[word])
            )
            norm = query_norm * self.vector_norms[i]
            if norm:
                cosine[i] = (
                    sum(
                        count * chunk.semantic_terms[word]
                        for word, count in vector.items()
                    )
                    / norm
                )
        fused = Counter()
        for channel in (bm25, cosine):
            for rank, i in enumerate(ordered(channel), 1):
                fused[i] += 1 / (60 + rank)
        return ordered(fused)

    def answer(self, query, optimized):
        started = perf_counter_ns()
        words = tuple(sorted(set(tokens(query))))
        ranked = self.rank(words, optimized)
        pages = {}
        for i in ranked:
            chunk = self.chunks[i]
            pages.setdefault(chunk.page_num, chunk)
        top = tuple(list(pages)[:5])

        qterms = set(semantic_tokens(words)) if optimized else set(words)
        citations = []
        covered = set()
        limit = 2 if optimized and COMPARISON.search(query) else 1
        for page_num in top:
            chunk = pages[page_num]
            evidence = set(chunk.semantic_terms if optimized else chunk.terms)
            matches = qterms & evidence
            if not 1 <= page_num <= len(self.document.pages):
                continue
            if len(matches) < min(2, len(qterms)) or (
                citations and not matches - covered
            ):
                continue
            if not citations and len(matches) / len(qterms) < 0.34:
                continue
            quote = chunk.text[:300].strip()
            citations.append(Citation(self.document.doc_id, page_num, quote))
            covered.update(matches)
            if len(citations) == limit:
                break
        if citations:
            answer = " ".join(
                f"{citation.quote}[{i}]" for i, citation in enumerate(citations, 1)
            )
        else:
            answer = "The document does not provide enough information to answer the question."
        ttft_ms = (perf_counter_ns() - started) / 1_000_000
        return Outcome(answer, tuple(citations), top, ttft_ms)
