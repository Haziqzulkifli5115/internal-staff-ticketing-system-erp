import logging
from dataclasses import dataclass
from uuid import UUID

from psycopg.types.json import Jsonb

from app.ai.embeddings import get_embedder, to_pgvector
from app.config import get_settings
from app.db import system_db, user_db
from app.documents.extract import FileRejected, extract

log = logging.getLogger(__name__)


def stored_file(doc_id: UUID) -> "Path":
    return get_settings().upload_path / f"{doc_id}.bin"


def process_document(doc_id: UUID) -> None:
    with system_db() as conn:
        doc = conn.execute("""UPDATE documents SET processing_state = 'processing', processing_error = NULL
                              WHERE id = %s AND processing_state IN ('pending', 'failed')
                              RETURNING id, file_name""", (doc_id,)).fetchone()
    if doc is None:
        return
    try:
        result = extract(stored_file(doc_id).read_bytes(), doc["file_name"] or "")
        usable = [c for c in result.chunks if not c.flagged]
        vectors = get_embedder().embed_documents([c.content for c in usable]) if usable else []
        by_index = {c.index: v for c, v in zip(usable, vectors, strict=True)}
        with system_db() as conn:
            conn.execute("DELETE FROM document_chunks WHERE document_id = %s", (doc_id,))
            with conn.cursor() as cur:
                cur.executemany(
                    """INSERT INTO document_chunks (document_id, chunk_index, content, page_number, embedding, flagged)
                       VALUES (%s, %s, %s, %s, %s::vector, %s)""",
                    [(doc_id, c.index, c.content, c.page,
                      to_pgvector(by_index[c.index]) if c.index in by_index else None, c.flagged)
                     for c in result.chunks])
            conn.execute("""UPDATE documents SET processing_state = 'ready', chunk_count = %s, warnings = %s,
                            mime_type = %s WHERE id = %s""",
                         (len(result.chunks), Jsonb(result.warnings), result.mime_type, doc_id))
    except FileRejected as error:
        _fail(doc_id, str(error))
    except Exception as error:
        log.exception("Processing document %s failed", doc_id)
        _fail(doc_id, f"Processing failed ({type(error).__name__}). Try again later with 'reprocess'.")


def _fail(doc_id: UUID, message: str) -> None:
    with system_db() as conn:
        conn.execute("UPDATE documents SET processing_state = 'failed', processing_error = %s WHERE id = %s",
                     (message[:2000], doc_id))


@dataclass
class Hit:
    chunk_id: int
    document_id: UUID
    title: str
    department_code: str
    sensitivity: str
    page_number: int | None
    content: str
    score: float


SEARCH_SQL = """
WITH q AS (SELECT %(embedding)s::vector AS embedding, websearch_to_tsquery('english', %(text)s) AS terms),
by_meaning AS (
    SELECT c.id, (c.embedding <=> q.embedding)::float8 AS distance,
           row_number() OVER (ORDER BY c.embedding <=> q.embedding) AS rank
    FROM document_chunks c JOIN documents d ON d.id = c.document_id, q
    WHERE d.status = 'approved' AND NOT c.flagged AND c.embedding IS NOT NULL
      AND (%(department)s::text IS NULL OR d.department_id = (SELECT id FROM departments WHERE code = %(department)s))
    ORDER BY c.embedding <=> q.embedding
    LIMIT 40),
by_keyword AS (
    SELECT c.id, NULL::float8 AS distance,
           row_number() OVER (ORDER BY ts_rank_cd(c.content_tsv, q.terms) DESC) AS rank
    FROM document_chunks c JOIN documents d ON d.id = c.document_id, q
    WHERE d.status = 'approved' AND NOT c.flagged AND c.content_tsv @@ q.terms
      AND (%(department)s::text IS NULL OR d.department_id = (SELECT id FROM departments WHERE code = %(department)s))
    ORDER BY ts_rank_cd(c.content_tsv, q.terms) DESC
    LIMIT 40),
fused AS (
    SELECT id, sum(1.0 / (60 + rank)) AS score, min(distance) AS distance, bool_or(distance IS NULL) AS keyword
    FROM (SELECT * FROM by_meaning UNION ALL SELECT * FROM by_keyword) both_lists
    GROUP BY id)
SELECT c.id AS chunk_id, d.id AS document_id, d.title, dep.code AS department_code,
       d.sensitivity::text AS sensitivity, c.page_number, c.content, f.score::float AS score
FROM fused f
JOIN document_chunks c ON c.id = f.id
JOIN documents d ON d.id = c.document_id
JOIN departments dep ON dep.id = d.department_id
WHERE f.keyword OR %(max_distance)s::float8 IS NULL OR f.distance <= %(max_distance)s::float8
ORDER BY f.score DESC
LIMIT %(limit)s
"""


def max_search_distance() -> float | None:
    s = get_settings()
    if s.search_max_distance is not None:
        return s.search_max_distance
    return None if s.embed_provider == "fake" else 0.75


def search(user_id: UUID | None, query: str, limit: int = 6, department: str | None = None,
           as_system: bool = False) -> list[Hit]:
    query = " ".join(query.split())[:1000]
    if not query:
        return []
    embedding = to_pgvector(get_embedder().embed_query(query))
    params = {"embedding": embedding, "text": query, "department": department, "limit": limit,
              "max_distance": max_search_distance()}
    context = system_db() if as_system else user_db(user_id)
    with context as conn:
        conn.execute("SET LOCAL hnsw.iterative_scan = 'relaxed_order'")
        rows = conn.execute(SEARCH_SQL, params).fetchall()
    return [Hit(**row) for row in rows]

