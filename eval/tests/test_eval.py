import io
import json
import sys
import unittest
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from evaluation import Citation, Outcome, Question, load_dataset, recall_at_5, summarize
from live import fixture_pdf, read_answer
from run_eval import live_run, offline_runs

DOC_ID = "0c1cdbdb-e751-4dff-9b12-e87d1dc56599"
SERVER_ID = "5593c619-11b4-4438-88f0-4ba4f7e2866d"


def question(pages=(2, 6), category="comparison"):
    return Question(
        "example", category, "Example query", DOC_ID, pages, "Example", not pages
    )


def sse(*events):
    return "".join(
        f"data: {json.dumps(event, ensure_ascii=False)}\r\n\r\n" for event in events
    ).encode()


class MetricsTests(unittest.TestCase):
    def test_macro_recall_at_five_deduplicates_pages_and_excludes_negatives(self):
        partial = Outcome(retrieved_pages=(2, 2, 1, 3, 4, 5, 6))
        self.assertEqual(recall_at_5(question(), partial), 0.5)
        records = [
            (question(), partial),
            (question((6,), "fact"), Outcome(retrieved_pages=(6,))),
            (question((), "unanswerable"), Outcome(retrieved_pages=(2,))),
        ]
        overall = summarize(records)
        self.assertEqual(overall["recall_at_5"], 0.75)
        self.assertEqual(overall["recall_queries"], 2)

    def test_precision_counts_wrong_document_page_and_out_of_scope_citations(self):
        records = [
            (
                question(),
                Outcome(
                    citations=(
                        Citation(DOC_ID, 2, "right"),
                        Citation("other", 2, "wrong doc"),
                    )
                ),
            ),
            (
                question((1,), "fact"),
                Outcome(citations=(Citation(DOC_ID, 6, "wrong page"),)),
            ),
            (
                question((), "unanswerable"),
                Outcome(citations=(Citation(DOC_ID, 2, "unwarranted"),)),
            ),
        ]
        stats = summarize(records)
        self.assertEqual(stats["citation_precision"], 0.25)
        self.assertEqual((stats["citation_hits"], stats["citation_total"]), (1, 4))

    def test_refusal_needs_explicit_text_empty_citations_and_no_error(self):
        refusal = "在这份文档中没有找到足够的依据回答这个问题。"
        q = question((), "unanswerable")
        outcomes = [
            Outcome(answer=refusal),
            Outcome(answer=""),
            Outcome(answer="The result was 42."),
            Outcome(answer=refusal + "[1]"),
            Outcome(answer=refusal, citations=(Citation(DOC_ID, 2, "x"),)),
            Outcome(answer=refusal, error="upstream timeout"),
        ]
        stats = summarize([(q, outcome) for outcome in outcomes])
        self.assertEqual((stats["refusal_correct"], stats["refusal_total"]), (1, 6))
        self.assertEqual(stats["refusal_accuracy"], 1 / 6)

    def test_latency_nearest_rank_and_missing_metric_values(self):
        q = question()
        records = [(q, Outcome(ttft_ms=i)) for i in range(20, 0, -1)] + [
            (q, Outcome(error="no delta"))
        ]
        stats = summarize(records)
        self.assertEqual(
            (stats["mean_ttft_ms"], stats["p95_ttft_ms"], stats["timed_queries"]),
            (10.5, 19, 20),
        )
        self.assertEqual(stats["errors"], 1)
        for key in ("recall_at_5", "citation_precision", "refusal_accuracy"):
            self.assertIsNone(stats[key])


class OfflineTests(unittest.TestCase):
    def test_full_dataset_and_retrieval_are_reproducible_without_network(self):
        documents, questions = load_dataset()
        self.assertEqual(len(questions), 50)
        q06 = questions[5]
        with patch(
            "urllib.request.OpenerDirector.open",
            side_effect=AssertionError("unexpected network request"),
        ):
            first = offline_runs(documents, questions)
            second = offline_runs(documents, questions)
        self.assertEqual(len(first), 2)
        for name, records in first.items():
            self.assertEqual(len(records), 50)
            self.assertEqual(
                [(o.answer, o.citations, o.retrieved_pages) for _, o in records],
                [(o.answer, o.citations, o.retrieved_pages) for _, o in second[name]],
            )
        self.assertEqual(q06.gold_pages, (3, 4))
        variants = list(first.values())
        self.assertEqual(tuple(c.page_num for c in variants[0][5][1].citations), (3,))
        self.assertEqual(tuple(c.page_num for c in variants[1][5][1].citations), (3, 4))


class SseTests(unittest.TestCase):
    def test_first_nonblank_delta_starts_timing_and_citations_are_mapped(self):
        stream = io.BytesIO(
            sse(
                {"type": "delta", "content": " "},
                {"type": "delta", "content": "四[1]"},
                {
                    "type": "citations",
                    "items": [
                        {
                            "index": 1,
                            "doc_id": SERVER_ID,
                            "page_num": 2,
                            "quote": "quoted",
                        },
                    ],
                },
                {"type": "done"},
            )
        )
        outcome = read_answer(
            stream, {SERVER_ID: DOC_ID}, 100_000_000, now=lambda: 120_000_000
        )
        self.assertEqual((outcome.answer, outcome.ttft_ms), (" 四[1]", 20))
        self.assertEqual(outcome.citations, (Citation(DOC_ID, 2, "quoted"),))
        self.assertIsNone(outcome.retrieved_pages)

    def test_error_truncated_stream_and_invalid_citation_are_recorded(self):
        delta = {"type": "delta", "content": "Answer[1]"}
        invalid = {
            "type": "citations",
            "items": [{"index": 1, "doc_id": SERVER_ID, "page_num": 0, "quote": "q"}],
        }
        cases = (
            (
                sse(
                    delta,
                    {"type": "error", "code": "INTERNAL_ERROR", "message": "timeout"},
                ),
                "INTERNAL_ERROR",
            ),
            (sse(delta), "before done"),
            (sse(delta, invalid), "Invalid SSE citation"),
        )
        for payload, error in cases:
            with self.subTest(error=error):
                result = read_answer(io.BytesIO(payload), {}, 0, now=lambda: 2_000_000)
                self.assertIn(error, result.error)
                self.assertEqual(result.ttft_ms, 2)

    def test_live_upload_poll_and_chat_use_the_contract(self):
        docs, _ = load_dataset()
        document = docs[DOC_ID]
        q = question()
        calls = []

        class Response(io.BytesIO):
            def __init__(self, payload, status=200, content_type="application/json"):
                super().__init__(
                    payload
                    if isinstance(payload, bytes)
                    else json.dumps(payload).encode()
                )
                self.status = status
                self.headers = Message()
                self.headers["Content-Type"] = content_type

        def open_request(request, *, timeout):
            calls.append(request)
            path = request.selector
            if path.endswith("wx-login"):
                self.assertEqual(json.loads(request.data), {"code": "dev_test"})
                return Response({"token": "test-jwt"})
            self.assertEqual(request.get_header("Authorization"), "Bearer test-jwt")
            if path == "/api/v1/documents":
                self.assertIn(b'name="file"', request.data)
                self.assertIn(fixture_pdf(document), request.data)
                return Response({"doc_id": SERVER_ID, "status": "PENDING"}, 202)
            if path == f"/api/v1/documents/{SERVER_ID}":
                if len(calls) == 3:
                    return Response({"status": "PARSING"})
                return Response({"status": "READY", "page_count": len(document.pages)})
            self.assertEqual(path, "/api/v1/chat/stream")
            self.assertEqual(
                json.loads(request.data), {"doc_id": SERVER_ID, "query": q.query}
            )
            return Response(
                sse(
                    {"type": "delta", "content": "Result[1]"},
                    {
                        "type": "citations",
                        "items": [
                            {
                                "index": 1,
                                "doc_id": SERVER_ID,
                                "page_num": 2,
                                "quote": "evidence",
                            },
                        ],
                    },
                    {"type": "done"},
                ),
                content_type="text/event-stream; charset=utf-8",
            )

        args = SimpleNamespace(
            timeout=1, ready_timeout=1, poll_interval=0, login_code="dev_test"
        )
        with patch(
            "live.build_opener", return_value=SimpleNamespace(open=open_request)
        ):
            records = live_run({DOC_ID: document}, [q], "http://127.0.0.1:8000", args)
        self.assertEqual(
            [request.get_method() for request in calls],
            ["POST", "POST", "GET", "GET", "POST"],
        )
        self.assertIsNone(records[0][1].error)
        self.assertEqual(records[0][1].citations[0].doc_id, DOC_ID)


if __name__ == "__main__":
    unittest.main()
