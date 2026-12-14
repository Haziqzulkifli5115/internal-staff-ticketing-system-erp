"""Create the first admin account (or make an existing account admin).

Nobody can sign up as admin; every new account starts as 'staff'. Run this once, then use that admin to
give other people their roles (PATCH /admin/users/{id}).

Run from the backend folder:
    python scripts/create_admin.py
"""

import sys
from getpass import getpass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.audit import audit  # noqa: E402
from app.db import close_pool, system_db  # noqa: E402
from app.security.email_rules import EmailRejected, check_signup_email  # noqa: E402
from app.security.passwords import hash_password, password_problems  # noqa: E402


def main() -> int:
    print("Create a PartsDesk admin (Information Technology department)\n")
    try:
        email = check_signup_email(input("E-mail: "))
    except EmailRejected as error:
        print(error)
        return 1
    name = " ".join(input("Full name: ").split())
    if len(name) < 2:
        print("Enter a name.")
        return 1
    password = getpass("Password (not shown): ")
    problems = password_problems(password, email, name)
    if problems:
        print(" ".join(problems))
        return 1
    if getpass("Password again: ") != password:
        print("The passwords do not match.")
        return 1

    with system_db() as conn:
        it = conn.execute("SELECT id FROM departments WHERE code = 'IT'").fetchone()
        row = conn.execute(
            """INSERT INTO users (email, full_name, password_hash, role, department_id, email_verified_at)
               VALUES (%s, %s, %s, 'admin', %s, now())
               ON CONFLICT (email) DO UPDATE SET role = 'admin', password_hash = EXCLUDED.password_hash,
                   is_active = true, email_verified_at = coalesce(users.email_verified_at, now()),
                   locked_until = NULL, failed_login_count = 0
               RETURNING id, (xmax = 0) AS created""",
            (email, name, hash_password(password), it["id"])).fetchone()
        audit(conn, "admin.created_by_script", target_type="user", target_id=row["id"], details={"email": email})
    close_pool()
    print(f"\n{'Created' if row['created'] else 'Updated'} admin {email}. Log in at http://localhost:8000/docs "
          "(POST /auth/login).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
