import re
from pathlib import Path

import pymupdf

TOKEN_PATTERN = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+")
STOP_WORDS = {
    "a",
    "an",
    "the",
    "is",
    "of",
    "to",
    "for",
    "and",
    "or",
    "by",
    "in",
    "on",
    "was",
    "with",
    "it",
    "how",
    "what",
    "this",
    "which",
    "does",
    "did",
    "are",
    "什么",
    "怎么",
    "请问",
    "一下",
    "多少",
    "如何",
    "是否",
    "文档",
    "这篇",
    "文章",
}


class ParseError(ValueError):
    pass


def terms(text: str) -> list[str]:
    tokens = []
    for match in TOKEN_PATTERN.findall(text.lower()):
        if match[0].isascii() or len(match) == 1:
            tokens.append(match)
        else:
            tokens.extend(match[index : index + 2] for index in range(len(match) - 1))
    return [token for token in tokens if token not in STOP_WORDS]


def _page_chunks(text: str):
    text = " ".join(text.split())
    while len(text) > 300:
        boundary = text.rfind(" ", 230, 301)
        if boundary == -1:
            boundary = 300
        yield text[:boundary].strip()
        text = text[boundary - 40 :].lstrip()
    if text:
        yield text


def parse_pdf(path: Path) -> tuple[int, list[tuple[int, str]]]:
    try:
        with pymupdf.open(path) as pdf:
            if pdf.needs_pass:
                raise ParseError("PDF 已加密，请上传无需密码的 PDF")
            chunks = [
                (page_num, chunk)
                for page_num, page in enumerate(pdf, start=1)
                for chunk in _page_chunks(page.get_text(sort=True))
            ]
            if not chunks:
                raise ParseError("PDF 中未找到可提取的文字，请上传带文字层的 PDF")
            return pdf.page_count, chunks
    except (pymupdf.FileDataError, pymupdf.EmptyFileError, FileNotFoundError) as exc:
        raise ParseError("无法读取 PDF 文件，请确认文件未损坏") from exc
