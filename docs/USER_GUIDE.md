# PartsDesk user guide

PartsDesk is Tekmotif's internal help desk. You ask a question; an AI assistant answers straight away when the
company's approved documents or the ERP hold the answer, with the sources shown. Otherwise, or when the matter
is urgent or confidential, it passes the question to the right department and a person replies.

Open it at the address your administrator gives you (for the demo: https://partsdesk.localhost or
http://localhost:3000).

## Everyone

**Getting an account.** There is no sign-up page: the IT department creates every account. You get an
e-mail with a link to choose your own password (it works once, for 3 days).

**Forgot your password.** *Forgot password* on the login page sends your request to IT; once approved, you get a
link that works once, for one hour.
After 5 wrong passwords the account locks for 15 minutes.

**Stay safe.** Log out on shared computers. PartsDesk never asks for your password in an e-mail or a ticket.

## Accounts and password resets (IT)

For security, nobody can create an account or reset a password on their own.

**Adding a person (IT reps, IT heads, system admin).** Open **Accounts**, fill in the name, company e-mail,
department and role, and choose *Add and send invitation*. Check the person against the staff list first. The
person gets an e-mail to choose their own password; IT never sees or sets it. Only the system admin can add
another system admin. If the invitation expires, the person uses *Forgot password*.

**Password resets.** When someone uses *Forgot password*, they get an e-mail saying the request is with IT. The
request appears under **Accounts**, *Password reset requests*. Approve it only if you can confirm the person
asked for it; PartsDesk then e-mails them a reset link (once, for 1 hour). Declining needs a short reason, which
the person receives, and their password stays the same. Nobody can approve their own request, and every
decision is kept in the audit log.

## Staff and engineers: asking questions

1. **Ask a question** in the menu.
2. **Subject:** the part, product or topic, e.g. *M10 hex bolt (RM-FST-M10B)*, *Brake caliper bracket
   FG-BR-220*, *Annual leave*.
3. **Your question:** what you want to know. Give part numbers and order numbers when you have them.
4. **Which department** is optional; leave it to the AI if you are not sure.
5. **Send.** Within seconds you see one of two things:
   - **An answer from the AI**, with its sources (the documents and ERP records it used). If it solved your
     question, press **Yes, thanks**. If not, press **No, I want a person**.
   - **"I have passed your question to …"**, with the reason and the time by which someone will reply.
     You also get an e-mail when they do.

**What the AI will not do.** It does not guess. It only uses documents you are allowed to read and never
shows you prices, costs or salaries you are not allowed to see. Urgent problems (a stopped line, a safety or
quality issue) always go straight to people.

**My questions** lists everything you asked, with its status:

| Status | Meaning |
|---|---|
| AI is working | The AI is looking at it (a few seconds) |
| Answered by AI | Read the answer; accept it or ask for a person |
| With department | A person from that department will reply |
| In progress | Someone is working on it |
| Waiting for you | They asked you something: reply in the ticket |
| Resolved | Done |

## Department reps and heads: answering tickets

**Queue** shows your department's tickets. Tabs: *Needs action*, *Waiting for requester*, *Answered by AI*,
*Resolved*. A ticket past
its deadline is red. The page refreshes every 30 seconds.

In a ticket you can:
- **Reply** to the requester, or add an **internal note** that only staff see.
- Change **priority** and **status**; **assign to me**.
- **Re-route** a ticket to another department if the AI chose wrongly.
- **Resolve** it when done.
- **Save as knowledge**: turn a good reply into a document the AI can use next time (your head approves it).

**Deadlines** (first reply / solved): critical 2 h / 8 h, high 4 h / 24 h, medium 8 h / 3 days,
low 24 h / 5 days. A ticket past its first-reply deadline is moved up to the department head, then to
management.

## Documents (reps and heads)

**Documents** lists what you may read. Reps and heads upload PDF, Word, text or Markdown files (up to 20 MB) for
their department and choose who may read them:

| Level | Who may read |
|---|---|
| General | everyone |
| Department | the department and management (technical documents: all engineers too) |
| Confidential | the department's reps and head, and management |
| Restricted | named people only; never given to the AI |

The **department head approves** a document before the AI uses it. PartsDesk warns about text inside a file
that tries to give the AI instructions. Archive a document to take it out of use.

## Management

**Overview** shows totals per department, how many questions the AI answered, and every ticket past its
deadline. Department heads see the same for their own department.

## System admin

- **Users and roles:** search users, change role or department, deactivate, unlock a locked account.
- **ERP connection:** choose the company's ERP (or none), fill in its settings, *Test connection*,
  *Save and use*. See docs/ERP_INTEGRATION.md.

The admin sees ticket counts per department, never ticket contents.
