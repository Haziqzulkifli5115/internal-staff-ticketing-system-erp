"""Write to the audit log (add-only table, see db/migrations/004_audit_log.sql)."""

import ipaddress
from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb


def clean_ip(value: str | None) -> str | None:
    """Only real IP addresses go in the inet column (test clients report names like 'testclient')."""
    try:
        return str(ipaddress.ip_address(value)) if value else None
    except ValueError:
        return None


def audit(conn: Connection, action: str, *, actor_id: UUID | None = None, actor_role: str | None = None,
          target_type: str | None = None, target_id: str | UUID | None = None, ip: str | None = None,
          details: dict | None = None) -> None:
    conn.execute(
        """INSERT INTO audit_log (actor_id, actor_role, action, target_type, target_id, ip_address, details)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (actor_id, actor_role, action, target_type, str(target_id) if target_id else None,
         clean_ip(ip), Jsonb(details or {})),
    )
