"""Kept so older imports still work. The ERP code now lives in:
    app/erp/base.py      the adapter contract and "No ERP"
    app/erp/models.py    the common format
    app/erp/erpnext.py   the ERPNext adapter (and its offline stand-in)
    app/erp/registry.py  which ERP is in use (get_erp)
"""

from app.erp.base import ERPUnavailable  # noqa: F401
from app.erp.registry import get_erp  # noqa: F401
