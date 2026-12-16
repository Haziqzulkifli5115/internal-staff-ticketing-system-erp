"""Sorting a ticket without the AI: used when the AI is not asked (daily AI limit reached) or not reachable.

A simple word list per department, from the same scopes the AI is given (DEPARTMENT_SCOPE in agent.py).
It only has to be good enough to put the ticket in front of the right people: they can still re-route it.
Words in the subject count double. When nothing matches, the department the requester suggested is used,
otherwise IT (who own PartsDesk itself and can pass it on).
"""

import re

KEYWORDS: dict[str, tuple[str, ...]] = {
    "PRD": ("stock", "inventory", "how many", "on hand", "in store", "warehouse", "production", "work order",
            "shift", "downtime", "machine", "press line", "line stop", "schedule", "output"),
    "PRC": ("price", "supplier", "vendor", "purchase order", "delivery", "deliver", "lead time", "quotation",
            "quote", "contract", "buying", "order from", "arrive", "shipment"),
    "FIN": ("cost", "margin", "selling price", "budget", "expense", "claim", "invoice", "payment", "reimburse",
            "refund"),
    "HR": ("leave", "salary", "payslip", "pay slip", "overtime", "benefit", "medical", "hiring", "holiday",
           "allowance", "bonus", "resign"),
    "IT": ("password", "login", "log in", "account", "laptop", "computer", "vpn", "network", "wifi", "wi-fi",
           "e-mail", "email", "printer", "partsdesk"),
    "QUA": ("defect", "crack", "complaint", "inspection", "ppap", "iatf", "reject", "non-conform", "nonconform",
            "quality", "scrap", "recall"),
    "ENG": ("drawing", "tolerance", "specification", "spec", "design", "dimension", "material grade", "revision",
            "hardness"),
}
URGENT = {"critical": ("stopped", "line down", "is down", "halted", "injury", "injured", "fire", "accident",
                       "safety", "recall"),
          "high": ("urgent", "asap", "immediately", "customer complaint", "crack", "today")}


def _score(text: str, words: tuple[str, ...]) -> int:
    return sum(len(re.findall(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", text)) * (2 if " " in w else 1)
               for w in words)


def guess_department(subject: str, question: str) -> str | None:
    subject, question = subject.lower(), question.lower()
    scores = {code: 2 * _score(subject, words) + _score(question, words) for code, words in KEYWORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else None


def guess_priority(subject: str, question: str) -> str:
    text = f"{subject} {question}".lower()
    for level in ("critical", "high"):
        if _score(text, URGENT[level]):
            return level
    return "medium"
