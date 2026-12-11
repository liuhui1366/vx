import argparse
import json
import sys
from urllib.parse import urlsplit

from evaluation import CATEGORIES, load_dataset, summarize
from live import LiveClient
from offline import SearchIndex

BASELINE = "关键词基线"
OPTIMIZED = "BM25 + 模拟向量 RRF + 页码约束"


def cli_parser(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--mode", choices=("offline", "live"), default="offline")
    parser.add_argument(
        "--base-url", default="http://127.0.0.1:8000", help="Live FastAPI origin"
    )
    parser.add_argument(
        "--login-code",
        default="dev_rag_eval",
        help="wx-login code (default requires APP_ENV=dev)",
    )
    parser.add_argument(
        "--timeout", type=float, default=60, help="Live HTTP I/O timeout, seconds"
    )
    parser.add_argument(
        "--ready-timeout",
        type=float,
        default=180,
        help="Live wait per document, seconds",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=2,
        help="Live status poll interval, seconds",
    )
    return parser


def offline_runs(documents, questions, variant="both"):
    indexes = {key: SearchIndex(document) for key, document in documents.items()}
    configurations = {"baseline": (BASELINE, False), "optimized": (OPTIMIZED, True)}
    return {
        name: [
            (q, indexes[q.gold_doc_id].answer(q.query, optimized)) for q in questions
        ]
        for key, (name, optimized) in configurations.items()
        if variant in ("both", key)
    }


def live_run(documents, questions, origin, args):
    url = urlsplit(origin)
    if (
        url.scheme not in ("http", "https")
        or not url.hostname
        or url.path not in ("", "/")
        or (url.username or url.password or url.query or url.fragment)
    ):
        raise ValueError(
            "Live origin must be an HTTP(S) origin, such as http://127.0.0.1:8000"
        )
    if min(args.timeout, args.ready_timeout) <= 0 or args.poll_interval < 0:
        raise ValueError(
            "Live timeout values must be positive; poll interval must be nonnegative"
        )
    client = LiveClient(origin, args.timeout, args.ready_timeout, args.poll_interval)
    client.login(args.login_code)
    for document in documents.values():
        client.upload(document)
    for document in documents.values():
        client.wait_ready(document)
    return [(q, client.ask(q)) for q in questions]


def category_records(records, category):
    return [(q, outcome) for q, outcome in records if q.category == category]


def main():
    parser = cli_parser("Measure the RAG benchmark without writing a report.")
    parser.add_argument(
        "--variant",
        choices=("both", "baseline", "optimized"),
        default="both",
        help="Select an offline configuration",
    )
    args = parser.parse_args()
    if args.mode == "live" and args.variant != "both":
        parser.error("--variant applies to offline mode")
    try:
        documents, questions = load_dataset()
        if args.mode == "offline":
            runs = offline_runs(documents, questions, args.variant)
        else:
            runs = {"实时服务": live_run(documents, questions, args.base_url, args)}
        results = {
            name: {
                "overall": summarize(records),
                "by_category": {
                    category: summarize(category_records(records, category))
                    for category in CATEGORIES
                },
            }
            for name, records in runs.items()
        }
    except (ValueError, OSError) as exc:
        parser.exit(1, f"评测失败：{exc}\n")
    print(json.dumps(results, ensure_ascii=False, indent=2))
    for name, records in runs.items():
        for q, outcome in records:
            if outcome.error is not None:
                print(f"{name} {q.id} · {outcome.error}", file=sys.stderr)
    return int(any(result["overall"]["errors"] for result in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
