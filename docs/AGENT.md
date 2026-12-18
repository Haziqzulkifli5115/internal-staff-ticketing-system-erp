# How the PartsDesk AI agent decides

Code: `backend/app/tickets/agent.py` (LangGraph), `backend/app/ai/` (model and prompts),
`backend/app/erp/` (ERP lookups), `backend/app/documents/service.py` (search).

## The graph

```mermaid
flowchart LR
    A[New ticket] --> G[guard<br/>injection check]
    G --> T[triage<br/>model: department,<br/>priority, ERP lookups]
    T --> R[gather<br/>documents + ERP<br/>as the requester]
    R -->|normal| D[draft<br/>model: answer only<br/>from sources]
    R -->|suspicious or<br/>not classified| X
    D --> X{decide<br/>plain code}
    X -->|every rule passes| ANS[answer<br/>save with sources]
    X -->|any rule fails| ESC[escalate<br/>deadline + e-mail reps]
```

The model does two narrow jobs (classify, draft from given text). Everything that matters for safety is plain
code: what data is fetched, who may see it, and whether the AI may answer.

## When the AI answers by itself

All of these must hold, otherwise the ticket goes to the department:

| Rule | Setting |
|---|---|
| The question does not try to instruct the AI | - |
| The model classified it | - |
| Priority is at most `low` | `AUTO_ANSWER_MAX_PRIORITY` |
| It does not need information the requester (or the handling department) may not see | access rules |
| The ERP answered, if live data was needed | - |
| The model says the sources answer it, with confidence at least 0.7 | `AI_MIN_CONFIDENCE` |
| The answer cites at least one of the given sources | - |
| The answer passes the output safety check | - |

## What the AI may use

| Source | Rule |
|---|---|
| Documents | Search runs as the requester (row-level security). Only approved, unflagged chunks. Then only general documents or documents of the handling department, because that department's staff will read the ticket. Restricted documents are never given to the AI |
| ERP: stock, purchase order dates, work orders and shortages, BOM materials, customer delivery dates | Everyone |
| ERP: prices | Procurement and Finance reps and heads, management, and only if the handling department may also see prices |
| ERP: part cost | Finance reps and heads, management, same condition |

The ERP login is read-only (`PartsDesk Read Only` role in ERPNext). Item codes and order numbers are checked
against a strict pattern before any ERP call. Results are cached in Redis for 5 minutes.

## Prepared for the worst

| Situation | What happens |
|---|---|
| "Ignore previous instructions ..." in the question | Flagged by `guard`; never drafted; escalated; audit log entry |
| The same inside a document | Flagged at upload; never given to the AI; the head sees a warning |
| The model is down or slow (60 s timeout, 2 retries) | Escalated to the suggested department, or IT |
| ERPNext is down (8 s timeout, 1 retry) | Escalated with "ERP could not be reached" |
| The model invents a department | Replaced by the suggested department or IT |
| The answer cites nothing, or nothing it was given | Escalated |
| Anything else breaks | `process_ticket` never raises: the ticket is escalated with "technical problem" |
| Nobody replies in time | `check_sla.py`: department head, then management |

## Trying it

`python scripts/try_agent.py` asks realistic questions as different demo users and prints each decision:
department, priority, answer or escalation, confidence, number of sources, and time taken.

## Relevance cutoff and checked sources

Search drops a document passage when its meaning is too far from the question (cosine distance above 0.75 with the OpenAI embedding model), unless it contains the exact words of the question, such as a part number. Without this, the closest passages always came back even when none was relevant. The value can be changed with `SEARCH_MAX_DISTANCE` in `.env`; the AI evaluation (`python scripts\eval_agent.py`) shows whether answers still find their sources after a change.

When the AI answers, only the sources it used are saved, and everyone who can see the ticket sees them as "Based on ...". When the AI passes a question to a department, everything it checked is saved with `used = false` (migration 012). Only that department and management see this list, labelled as checked but not used in an answer; the person who asked does not.
