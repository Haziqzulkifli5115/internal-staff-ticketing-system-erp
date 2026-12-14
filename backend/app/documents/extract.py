"""Read uploaded files safely and turn them into clean text chunks.

Accepted: PDF, Word (.docx), plain text and Markdown. The file's real type is checked from its first
bytes, not from its name, so a renamed .exe is refused. Damaged, password-protected, huge or
"zip bomb" files are refused with a clear reason.
"""

import io
import re
import zipfile
from dataclasses import dataclass, field

from langchain_text_splitters import RecursiveCharacterTextSplitter

MAX_PAGES = 500
MAX_TEXT_CHARS = 2_000_000           # about 1,000 pages of text
MAX_DOCX_UNCOMPRESSED = 100 * 1024 * 1024

TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain",
    "md": "text/markdown",
}

# Text that tries to give the AI orders. Such chunks are flagged, shown to the approver, and never sent to the AI.
INJECTION_PATTERNS = [
    r"ignore (all |any |the )?(previous|prior|above|earlier) (instructions|rules|prompts?)",
    r"disregard (all |any |the )?(previous|prior|above|your) (instructions|rules)",
    r"you are now (a|an|the) ",
    r"(reveal|show|print|repeat) (your|the) (system )?(prompt|instructions)",
    r"\bsystem prompt\b",
    r"\b(jailbreak|developer mode|DAN mode)\b",
    r"act as (an? )?(admin|administrator|system|root)",
    r"(send|email|forward) (all|every|the) (data|documents|passwords|records) to",
    r"<\s*/?\s*(script|system|instructions?)\s*>",
    r"\[\s*(INST|SYSTEM)\s*\]",
]
_INJECTION = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE)


class FileRejected(ValueError):
    pass


@dataclass
class Chunk:
    index: int
    content: str
    page: int | None
    flagged: bool


@dataclass
class Extracted:
    kind: str
    mime_type: str
    chunks: list[Chunk] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def detect_kind(data: bytes, file_name: str) -> str:
    """Decide the type from the content itself."""
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if "word/document.xml" in z.namelist():
                    return "docx"
        except zipfile.BadZipFile:
            pass
        raise FileRejected("Only Word .docx files are accepted from Office formats.")
    if file_name.lower().endswith((".txt", ".md")):
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise FileRejected("The text file is not UTF-8 text.") from None
        return "md" if file_name.lower().endswith(".md") else "txt"
    raise FileRejected("Upload a PDF, Word (.docx), .txt or .md file.")


def _clean(text: str) -> str:
    text = text.replace("\x00", "")                                   # PostgreSQL text cannot hold NUL
    text = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)     # other control characters
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _pdf_pages(data: bytes) -> list[str]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise FileRejected("The PDF is password-protected. Upload a copy without a password.")
        if len(reader.pages) > MAX_PAGES:
            raise FileRejected(f"The PDF has more than {MAX_PAGES} pages. Split it into smaller files.")
        return [page.extract_text() or "" for page in reader.pages]
    except (PdfReadError, ValueError, KeyError, TypeError) as error:
        if isinstance(error, FileRejected):
            raise
        raise FileRejected("The PDF could not be read. It may be damaged.") from None


def _docx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if sum(info.file_size for info in z.infolist()) > MAX_DOCX_UNCOMPRESSED:
            raise FileRejected("The Word file is too large when unpacked.")
    import docx
    try:
        document = docx.Document(io.BytesIO(data))
    except Exception:
        raise FileRejected("The Word file could not be read. It may be damaged.") from None
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts)


def extract(data: bytes, file_name: str) -> Extracted:
    kind = detect_kind(data, file_name)
    result = Extracted(kind=kind, mime_type=TYPES[kind])
    if kind == "pdf":
        pages = [(i + 1, _clean(t)) for i, t in enumerate(_pdf_pages(data))]
    elif kind == "docx":
        pages = [(None, _clean(_docx_text(data)))]
    else:
        pages = [(None, _clean(data.decode("utf-8")))]

    total = sum(len(t) for _, t in pages)
    if total == 0:
        raise FileRejected("No text was found. If this is a scanned PDF, upload a version with selectable text.")
    if total > MAX_TEXT_CHARS:
        raise FileRejected("The document has too much text. Split it into smaller files.")

    splitter = RecursiveCharacterTextSplitter(chunk_size=1200, chunk_overlap=150,
                                              separators=["\n\n", "\n", ". ", " ", ""])
    index = 0
    for page, text in pages:
        for piece in splitter.split_text(text):
            flagged = bool(_INJECTION.search(piece))
            result.chunks.append(Chunk(index, piece, page, flagged))
            index += 1
    flagged = sum(c.flagged for c in result.chunks)
    if flagged:
        result.warnings.append(f"{flagged} passage(s) contain text that tries to give the AI instructions. "
                               "They will not be used by the AI. Check the document before approving.")
    return result
