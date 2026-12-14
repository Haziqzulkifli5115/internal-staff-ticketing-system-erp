"""Demo data for PartsDesk: one person for each role, and the Tekmotif company documents.

Creates demo users (all with DEMO_PASSWORD from .env; one is generated and saved if missing), then loads
every file in data/documents: stores it, reads it, embeds it with OpenAI, and approves it as the department
head, except documents marked "approve: false", which stay waiting for approval.

Run from the backend folder:
    python scripts/seed_demo.py

Safe to run again: existing users and documents are skipped.
"""

import hashlib
import os
import re
import secrets
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import ENV_FILE, ROOT, get_settings  # noqa: E402
from app.db import close_pool, system_db  # noqa: E402
from app.documents import service  # noqa: E402
from app.security.passwords import hash_password  # noqa: E402

DOCS_DIR = ROOT / "data" / "documents"

# email, name, role, department
DEMO_USERS = [
    ("gm@tekmotif.test", "Dato' Rahim Ismail", "management", "MGT"),
    ("engineer@tekmotif.test", "Lim Wei Jie", "engineer", "ENG"),
    ("staff@tekmotif.test", "Siti Nurhaliza Kamal", "staff", "PRD"),
    ("eng.head@tekmotif.test", "Ir. Kumar Selvam", "dept_head", "ENG"),
    ("eng.rep@tekmotif.test", "Tan Mei Ling", "dept_rep", "ENG"),
    ("prc.head@tekmotif.test", "Farid Hassan", "dept_head", "PRC"),
    ("prc.rep@tekmotif.test", "Nur Aina Zulkifli", "dept_rep", "PRC"),
    ("fin.head@tekmotif.test", "Wong Kar Mun", "dept_head", "FIN"),
    ("fin.rep@tekmotif.test", "Aiman Hakim", "dept_rep", "FIN"),
    ("qua.head@tekmotif.test", "Priya Ramasamy", "dept_head", "QUA"),
    ("qua.rep@tekmotif.test", "Hafiz Osman", "dept_rep", "QUA"),
    ("prd.head@tekmotif.test", "Muthu Krishnan", "dept_head", "PRD"),
    ("prd.rep@tekmotif.test", "Chong Wai Kit", "dept_rep", "PRD"),
    ("hr.head@tekmotif.test", "Norazlina Yusof", "dept_head", "HR"),
    ("hr.rep@tekmotif.test", "Daniel Lee", "dept_rep", "HR"),
    ("it.head@tekmotif.test", "Arjun Nair", "dept_head", "IT"),
]


def demo_password() -> str:
    password = os.environ.get("DEMO_PASSWORD") or ""
    if not password:
        from dotenv import dotenv_values
        password = dotenv_values(ENV_FILE).get("DEMO_PASSWORD") or ""
    if not password:
        password = "Demo-" + secrets.token_urlsafe(12)
        text = ENV_FILE.read_text(encoding="utf-8").rstrip("\n")
        ENV_FILE.write_text(text + f"\n\n# ---- Demo users (scripts/seed_demo.py)\nDEMO_PASSWORD={password}\n",
                            encoding="utf-8")
        print("A demo password was generated and saved in .env as DEMO_PASSWORD")
    return password


def read_front_matter(path: Path) -> tuple[dict, bytes]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n", text, flags=re.S)
    meta = {}
    if match:
        for line in match.group(1).splitlines():
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip().strip('"')
        text = text[match.end():]
    return meta, text.encode("utf-8")


def seed_users(password: str) -> dict[str, dict]:
    print("Demo users")
    users = {}
    with system_db() as conn:
        for email, name, role, dept in DEMO_USERS:
            row = conn.execute(
                """INSERT INTO users (email, full_name, password_hash, role, department_id, email_verified_at)
                   VALUES (%s, %s, %s, %s, (SELECT id FROM departments WHERE code = %s), now())
                   ON CONFLICT (email) DO UPDATE SET email = EXCLUDED.email
                   RETURNING id, role::text AS role, (xmax = 0) AS created,
                             (SELECT code FROM departments WHERE id = users.department_id) AS dept""",
                (email, name, hash_password(password), role, dept)).fetchone()
            users[email] = row
            print(f"  {'created' if row['created'] else 'exists '}  {email:28} {role:11} {dept}")
    return users


def seed_documents(users: dict[str, dict]) -> None:
    print("\nDocuments")
    files = sorted(DOCS_DIR.glob("*.md"))
    get_settings().upload_path.mkdir(parents=True, exist_ok=True)
    for path in files:
        meta, data = read_front_matter(path)
        dept, title = meta["department"], meta["title"]
        lower = dept.lower()
        uploader = users.get(f"{lower}.rep@tekmotif.test") or users[f"{lower}.head@tekmotif.test"]
        head = users[f"{lower}.head@tekmotif.test"]
        with system_db() as conn:
            existing = conn.execute("""SELECT d.id FROM documents d JOIN departments dep ON dep.id = d.department_id
                                       WHERE dep.code = %s AND d.title = %s""", (dept, title)).fetchone()
            if existing:
                print(f"  exists   {title}")
                continue
            doc_id = uuid4()
            service.stored_file(doc_id).write_bytes(data)
            conn.execute(
                """INSERT INTO documents (id, department_id, title, sensitivity, is_technical, status, file_name,
                       file_size_bytes, sha256, storage_path, uploaded_by)
                   VALUES (%s, (SELECT id FROM departments WHERE code = %s), %s, %s, %s, 'pending_approval',
                           %s, %s, %s, %s, %s)""",
                (doc_id, dept, title, meta.get("sensitivity", "department"), meta.get("technical") == "true",
                 path.name, len(data), hashlib.sha256(data).hexdigest(), service.stored_file(doc_id).name,
                 uploader["id"]))
        service.process_document(doc_id)
        with system_db() as conn:
            doc = conn.execute("SELECT processing_state, processing_error, chunk_count, warnings FROM documents "
                               "WHERE id = %s", (doc_id,)).fetchone()
            note = ""
            if doc["processing_state"] != "ready":
                note = f"FAILED: {doc['processing_error']}"
            elif meta.get("approve") == "false":
                note = "left waiting for approval"
            else:
                conn.execute("""UPDATE documents SET status = 'approved', approved_by = %s, approved_at = now()
                                WHERE id = %s""", (head["id"], doc_id))
                note = "approved"
            if meta.get("allowed"):   # e.g. "HR dept_head": named readers of a restricted document
                conn.execute("""INSERT INTO document_allowed_users (document_id, user_id, granted_by)
                                VALUES (%s, %s, %s) ON CONFLICT DO NOTHING""", (doc_id, head["id"], head["id"]))
            warn = f"  WARNING: {doc['warnings'][0]}" if doc["warnings"] else ""
            print(f"  {doc['chunk_count']:>2} chunks  {meta.get('sensitivity', ''):12} {title}  ({note}){warn}")


def main() -> int:
    password = demo_password()
    users = seed_users(password)
    seed_documents(users)
    close_pool()
    print(f"\nDone. Every demo user logs in with DEMO_PASSWORD from .env.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
