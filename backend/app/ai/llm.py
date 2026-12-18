import re
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field

from app.ai import prompts
from app.config import get_settings

ErpTool = Literal["stock", "purchase_orders", "work_orders", "bom", "item_prices", "part_cost", "sales_orders"]


class ErpLookup(BaseModel):
    tool: ErpTool
    item_code: str | None = Field(description="Item code exactly as written in the question, if any")
    document_no: str | None = Field(description="Purchase order number exactly as written, if any")


class Triage(BaseModel):
    work_related: bool = Field(default=True, description=(
        "False only when the question has nothing to do with work at the company: jokes, chit-chat, games, "
        "personal favours, general knowledge or homework. True for anything about parts, orders, production, "
        "suppliers, customers, policies, HR, IT or how the company works, and true whenever you are unsure."))
    department_code: str = Field(description="Code of the department that should own the question")
    priority: Literal["low", "medium", "high", "critical"]
    category: str = Field(description="Two or three words, e.g. 'supplier delivery', 'leave policy'")
    summary: str = Field(description="One sentence for the department: who needs what")
    erp_lookups: list[ErpLookup] = Field(description="ERP lookups that would help; empty if none")
    reasoning: str = Field(description="One short sentence: why this department and priority")


class Draft(BaseModel):
    can_answer: bool
    answer: str = Field(description="The answer with [D1]/[E1] citations; empty if can_answer is false")
    confidence: float = Field(ge=0, le=1, description="How sure the sources fully answer the question")
    source_ids: list[str] = Field(description="Ids of the sources used, e.g. ['D1', 'E2']")
    missing: str = Field(description="What information is missing; empty if none")


class OpenAILLM:
    def __init__(self):
        from langchain_openai import ChatOpenAI
        s = get_settings()
        if not s.openai_api_key.get_secret_value():
            raise ValueError("OPENAI_API_KEY is empty in .env")
        model = ChatOpenAI(model=s.llm_model, api_key=s.openai_api_key.get_secret_value(),
                           reasoning_effort=s.llm_reasoning_effort, timeout=60, max_retries=2)
        self._triage = model.with_structured_output(Triage, method="json_schema")
        self._draft = model.with_structured_output(Draft, method="json_schema")

    def triage(self, subject: str, question: str, departments: str, erp_tools: str) -> Triage:
        company = get_settings().company_name
        return self._triage.invoke([
            ("system", prompts.TRIAGE_SYSTEM.format(company=company, departments=departments, erp_tools=erp_tools)),
            ("user", prompts.TRIAGE_USER.format(subject=subject, question=question)),
        ])

    def draft(self, subject: str, question: str, sources: str, access_note: str) -> Draft:
        company = get_settings().company_name
        return self._draft.invoke([
            ("system", prompts.ANSWER_SYSTEM.format(company=company, access_note=access_note)),
            ("user", prompts.ANSWER_USER.format(subject=subject, question=question, sources=sources)),
        ])


class FakeLLM:
    ROUTES = [
        ("PRC", r"supplier|purchase|\bpo\b|pur-ord|deliver|lead time|contract|price|buy"),
        ("FIN", r"cost|margin|expense|claim|invoice|budget|payment"),
        ("HR", r"leave|salary|medical|holiday|maternity|hr\b"),
        ("QUA", r"inspection|ppap|quality|defect|iatf|8d|complaint"),
        ("ENG", r"tolerance|drawing|spec|torque|dimension|material grade"),
        ("PRD", r"downtime|shift|work order|production|line|oee"),
        ("IT", r"password|laptop|account|login|network|printer"),
    ]
    ITEM = re.compile(r"\b(?:RM|FG)-[A-Z0-9]+-[A-Z0-9]+\b")
    PO = re.compile(r"\bPUR-ORD-\d{4}-\d{5}\b")

    def triage(self, subject: str, question: str, departments: str, erp_tools: str = "") -> Triage:
        text = f"{subject} {question}"
        low = text.lower()
        if "explode" in low:
            raise TimeoutError("fake model timeout")
        off_topic = bool(re.search(r"\bjoke|riddle|poem|song lyrics|football score|recipe|horoscope", low))
        dept = next((code for code, pattern in self.ROUTES if re.search(pattern, low)), "IT")
        if re.search(r"line (is )?(stopped|down)|safety|injur|fire|urgent today", low):
            priority = "critical"
        elif re.search(r"urgent|short|shortage|overdue|late", low):
            priority = "high"
        elif re.search(r"please (approve|change|order|arrange)|request", low):
            priority = "medium"
        else:
            priority = "low"
        lookups = []
        for code in self.ITEM.findall(text):
            if re.search(r"stock|how many|available", low):
                lookups.append(ErpLookup(tool="stock", item_code=code, document_no=None))
            if re.search(r"price|cost of buying", low):
                lookups.append(ErpLookup(tool="item_prices", item_code=code, document_no=None))
            if re.search(r"deliver|arrive|purchase order|\bpo\b", low):
                lookups.append(ErpLookup(tool="purchase_orders", item_code=code, document_no=None))
        for number in self.PO.findall(text):
            lookups.append(ErpLookup(tool="purchase_orders", item_code=None, document_no=number))
        return Triage(work_related=not off_topic, department_code=dept, priority=priority, category="general question",
                      summary=f"Employee asks: {subject}", erp_lookups=lookups, reasoning="keyword rules")

    def draft(self, subject: str, question: str, sources: str, access_note: str) -> Draft:
        words = {w for w in re.findall(r"[a-z0-9-]{4,}", f"{subject} {question}".lower())}
        best, best_score = None, 0
        for block in re.findall(r'<source id="([DE]\d+)"[^>]*>(.*?)</source>', sources, flags=re.S):
            overlap = len(words & set(re.findall(r"[a-z0-9-]{4,}", block[1].lower())))
            needed = 2 if block[0].startswith("E") else 3
            score = overlap + (2 if block[0].startswith("E") else 0) if overlap >= needed else 0
            if score > best_score:
                best, best_score = block, score
        if best is None:
            return Draft(can_answer=False, answer="", confidence=0.2, source_ids=[],
                         missing="The sources do not cover this question.")
        return Draft(can_answer=True, answer=f"{best[1].strip()[:400]} [{best[0]}]", confidence=0.85,
                     source_ids=[best[0]], missing="")


@lru_cache
def get_llm():
    provider = get_settings().llm_provider
    if provider == "fake":
        return FakeLLM()
    if provider == "openai":
        return OpenAILLM()
    raise ValueError(f"Unknown LLM_PROVIDER {provider!r} (use openai or fake)")

