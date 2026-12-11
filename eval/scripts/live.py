import json
import textwrap
from http.client import HTTPException
from time import monotonic, perf_counter_ns, sleep
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID, uuid4

from evaluation import MARKER, Citation, Outcome


class EvalError(ValueError):
    pass


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fixture_pdf(document):
    """Render the ASCII fixture chunks as a searchable PDF without a PDF dependency."""
    page_ids = [4 + 2 * i for i in range(len(document.pages))]
    kids = " ".join(f"{i} 0 R" for i in page_ids)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii"),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for page, page_id in zip(document.pages, page_ids, strict=True):
        page_object = (
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {page_id + 1} 0 R >>"
        )
        objects.append(page_object.encode("ascii"))
        lines = [
            line
            for chunk in page.chunks
            for line in (*textwrap.wrap(chunk, width=92), "")
        ]
        if len(lines) > 49:
            raise EvalError(f"Fixture page {page.page_num} is too long to render")
        content = ["BT /F1 10 Tf 14 TL 45 750 Td"]
        for line in lines:
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            content.append(f"({escaped}) Tj T*")
        stream = ("\n".join([*content, "ET"]) + "\n").encode("ascii")
        objects.append(
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"endstream"
        )

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{i} 0 obj\n".encode("ascii") + obj + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(pdf)


def sse_frames(stream):
    pending = None
    for raw in stream:
        line = raw.rstrip(b"\r\n")
        if not line:
            if pending is not None:
                frame = json.loads(pending.decode("utf-8"))
                if not isinstance(frame, dict):
                    raise EvalError("SSE frame must be a JSON object")
                yield frame
                pending = None
        elif pending is None and line.startswith(b"data: "):
            pending = line[6:]
        else:
            raise EvalError("Malformed SSE data frame")
    if pending is not None:
        raise EvalError("SSE frame ended without a blank line")


def read_answer(stream, doc_map, started_ns, now=perf_counter_ns):
    text = []
    citations = None
    ttft_ms = None
    try:
        for frame in sse_frames(stream):
            kind = frame.get("type")
            if (
                kind == "delta"
                and citations is None
                and isinstance(frame.get("content"), str)
            ):
                if ttft_ms is None and frame["content"].strip():
                    ttft_ms = (now() - started_ns) / 1_000_000
                text.append(frame["content"])
            elif (
                kind == "citations"
                and citations is None
                and isinstance(frame.get("items"), list)
            ):
                citations = {}
                for item in frame["items"]:
                    idx, page = item["index"], item["page_num"]
                    doc_id, quote = item["doc_id"], item["quote"]
                    if (
                        type(idx) is not int
                        or idx < 1
                        or idx in citations
                        or type(page) is not int
                        or page < 1
                        or not isinstance(doc_id, str)
                        or not isinstance(quote, str)
                        or not quote.strip()
                    ):
                        raise EvalError("Invalid SSE citation")
                    citations[idx] = Citation(doc_map.get(doc_id, doc_id), page, quote)
            elif kind == "done" and citations is not None:
                answer = "".join(text)
                expected = set(range(1, len(citations) + 1))
                if (
                    set(citations) != expected
                    or {int(n) for n in MARKER.findall(answer)} != expected
                ):
                    raise EvalError("Answer markers do not match SSE citations")
                return Outcome(
                    answer,
                    tuple(citations[i] for i in sorted(citations)),
                    ttft_ms=ttft_ms,
                )
            elif kind == "error":
                raise EvalError(
                    f"{frame.get('code', 'SSE_ERROR')}: {frame.get('message', '')}"
                )
            else:
                raise EvalError(f"Unexpected SSE frame: {kind!r}")
        raise EvalError("SSE ended before done")
    except (KeyError, TypeError, ValueError, OSError, HTTPException) as exc:
        return Outcome(answer="".join(text), ttft_ms=ttft_ms, error=str(exc))


class LiveClient:
    def __init__(self, base_url, timeout, ready_timeout, poll_interval):
        self.url = base_url.rstrip("/") + "/api/v1"
        self.timeout = timeout
        self.ready_timeout = ready_timeout
        self.poll_interval = poll_interval
        self.opener = build_opener(NoRedirects())
        self.token = None
        self.uploaded = {}
        self.doc_map = {}

    def request(
        self,
        path,
        body=None,
        content_type="application/json",
        accept="application/json",
        timeout=None,
    ):
        headers = {"Accept": accept}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if body is not None:
            headers["Content-Type"] = content_type
        try:
            return self.opener.open(
                Request(self.url + path, data=body, headers=headers),
                timeout=self.timeout if timeout is None else timeout,
            )
        except HTTPError as exc:
            with exc:
                try:
                    error = json.loads(exc.read(8192))["error"]
                    details = f": {error['code']} {error['message']}"
                except (ValueError, KeyError, TypeError):
                    details = ""
            raise EvalError(f"{path} HTTP {exc.code}{details}") from exc
        except URLError as exc:
            raise EvalError(f"{path}: {exc.reason}") from exc

    def json_request(
        self,
        path,
        expected,
        *,
        body=None,
        content_type="application/json",
        timeout=None,
    ):
        with self.request(path, body, content_type, timeout=timeout) as response:
            if response.status != expected:
                raise EvalError(
                    f"{path}: expected HTTP {expected}, got {response.status}"
                )
            payload = json.load(response)
            if not isinstance(payload, dict):
                raise EvalError(f"{path}: expected a JSON object")
            return payload

    def login(self, code):
        response = self.json_request(
            "/auth/wx-login", 200, body=json.dumps({"code": code}).encode()
        )
        token = response.get("token")
        if not isinstance(token, str) or not token:
            raise EvalError("Login did not return a token")
        self.token = token

    def upload(self, document):
        boundary = uuid4().hex
        header = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
            f'filename="{document.doc_id}.pdf"\r\nContent-Type: application/pdf\r\n\r\n'
        ).encode()
        body = header + fixture_pdf(document) + f"\r\n--{boundary}--\r\n".encode()
        response = self.json_request(
            "/documents",
            202,
            body=body,
            content_type=f"multipart/form-data; boundary={boundary}",
        )
        doc_id = response.get("doc_id", "")
        if (
            not isinstance(doc_id, str)
            or UUID(doc_id).version != 4
            or response.get("status") != "PENDING"
        ):
            raise EvalError("Upload must return a UUID v4 and PENDING status")
        self.uploaded[document.doc_id] = doc_id
        self.doc_map[doc_id] = document.doc_id

    def wait_ready(self, document):
        path = f"/documents/{self.uploaded[document.doc_id]}"
        end = monotonic() + self.ready_timeout
        while (remaining := end - monotonic()) > 0:
            result = self.json_request(path, 200, timeout=min(remaining, self.timeout))
            state = result.get("status")
            if state == "READY":
                if result.get("page_count") != len(document.pages):
                    raise EvalError(f"Unexpected page count for {document.title}")
                return
            if state == "FAILED":
                raise EvalError(
                    f"Parsing failed for {document.title}: {result.get('error_msg')}"
                )
            if state not in {"PENDING", "PARSING"}:
                raise EvalError(f"Unexpected document state: {state!r}")
            sleep(min(self.poll_interval, max(0, end - monotonic())))
        raise EvalError(f"Timed out waiting for {document.title}")

    def ask(self, question):
        body = json.dumps(
            {"doc_id": self.uploaded[question.gold_doc_id], "query": question.query}
        ).encode()
        started = perf_counter_ns()
        try:
            with self.request(
                "/chat/stream", body, accept="text/event-stream"
            ) as response:
                if (
                    response.status != 200
                    or response.headers.get_content_type() != "text/event-stream"
                ):
                    raise EvalError(
                        "Chat did not return HTTP 200 with text/event-stream"
                    )
                return read_answer(response, self.doc_map, started)
        except (ValueError, OSError, HTTPException) as exc:
            return Outcome(error=str(exc))
