# Offers

Garcar Enterprise sells four offers:

- **Done for you:** the Missed-call list and the Lead Follow-Up Review. Revenue Proof OS runs both.
- **Self-serve:** the Texas lien notice tool and the Get-Paid tracker. Both run on the customer's
  own device.

The back office can run the lien and Get-Paid rules on a client's file when the client asks for
the work done for them.

Each definition separates what is **published**, the promise on the offer page, from what the back
office does. Where the two differ, the published page wins until the owner changes it.

## Rules for every offer

- Every finding comes from the customer's own records and cites the row it came from.
- Nobody at Garcar contacts the customer's customers, callers or contractors. Every such message
  is a draft for the customer to send.
- No result is promised, and no earnings or recovery figure is quoted.
- A raw client file, and every copy of it, is deleted within 7 days of arriving.
- Payment goes through the payment provider's published link. The software creates no payment, and
  there are no test payments.
- Everything that leaves the building passes the approval queue first: the founder approves the
  exact content, then sends it.

---

## MC: Missed-call list

| | |
|---|---|
| **Published** | "Send me your call log for the last 30 days. Within 24 hours I send back a list of the missed calls that show no call back." $97, paid after the client sees the list. If it isn't worth it to them, they owe nothing |
| **For** | Trades and home-service shops that run on phone calls |
| **Price and payment** | $97. The payment request is a separate proposal, sent only after the client has seen the list. It stays blocked until a payment link is set in the workspace |
| **The client sends** | The last 30 days of the call log, incoming and outgoing. An export if the phone system has one; screenshots otherwise |
| **Turnaround** | Within 24 hours (published). If the log can't be read, ask for a new export at once; the run drafts the request |
| **Deliverables** | `missed-calls.md`, `missed-calls.html`, `missed-calls.csv` |
| **Data** | Published: the log is deleted within 7 days of sending the list. The workspace deletes it within 7 days of receipt, which is sooner |

**What the list shows.**

- Missed callers the log shows no call back to, repeat callers first, then the most recent.
- The callers who were called back.
- Calls whose order can't be read, and rows that can't be read.
- The dates covered.

**The method** (stated on the offer page, nothing more):

- A missed call counts as called back when the log shows a **later** outgoing call to the number,
  or a **later** answered call from it.
- Anything the log does not make clear is shown as "can't read", never guessed.
- A log with no outgoing calls can't show call backs. In that case no list is made, and the run
  proposes asking the client for the calls they made.

**What it does not do.**

- It does not tell spam from customers.
- It does not see call backs made from another phone or by text.
- It does not promise that any caller is a job.
- It does not call or text anyone.

**Decisions.**

| Finding | Decision |
|---|---|
| No call back in the log | RECOVER_NOW |
| The order of calls can't be read | NEEDS_HUMAN |

Repeat callers, voicemails and statuses inferred from call length are recorded as rules on each
decision.

**Delivery checklist**

1. Get the log. Type screenshots into a CSV with date and time, direction, result and number, then
   check every row against the screenshot.
2. `revenue-os run missed_calls <file> --client "<business name>"`.
3. Read the founder brief. Resolve every NEEDS_HUMAN row.
4. `revenue-os queue show <id>`, then `queue approve <id> --by <you> --sha256 <sha>`.
5. Send the list yourself from your own email, then `queue executed <id> --by <you>`.
6. Once the client has seen it, approve and send the $97 payment request the same way.
7. Record each outcome the client reports: booked, spam, no answer, and so on.
8. Delete every copy of the log within 7 days ([OPERATIONS.md, section 8](../docs/OPERATIONS.md)).

---

## LR: Lead Follow-Up Review

| | |
|---|---|
| **Published** | One authorized export from one lead source, usually the last 30 days, up to 50 records. The client gets a prioritized callback sheet, a one-page summary and practical follow-up rules. There is no CRM migration and no automated messaging. "Missing call history is marked as unknown, not as a missed call." |
| **For** | Dallas–Fort Worth real estate teams with an existing lead list |
| **Price and payment** | $497 one time, through the published checkout |
| **The client sends** | One recent export from one lead source. The file comes only by the secure transfer arranged after intake or payment, never by email: the page tells clients not to email lead lists |
| **Turnaround** | Target: within 48 hours after the scope is confirmed and usable data is received securely (published as a target) |
| **Deliverables** | `marked-leads.csv`, `one-page-count.md`, `one-page-count.html`, `follow-up-rules.md` |
| **Team inputs** | The team's own stale limit (`--stale-after-days`) and response target (`--response-target-minutes`). For the rules: assignment time, backup person and review cadence. The review never invents these numbers |

**The review's rules** (as the offer page promises):

- If the list can't show a call, the record says "cannot tell from this list", never "nobody
  called".
- A record "sat too long" only against the number of days the team chose. With no team number, no
  record gets an age flag.
- Response time is measured only from first-contact or first-response times in the list itself.
- A flag means "review this record", not "the agent failed to call".
- Over 50 records, the run stops until the founder and the client agree which 50, or choose the 50
  most recent by created date (`--most-recent`, refused when fewer than 50 dates can be read). The deliverable states which records it covered.

**What it does not do.** It does not promise closings or sales. It does not migrate a CRM, generate
leads or send automatic outreach.

**Decisions.**

| Finding | Decision |
|---|---|
| A date can't be read | NEEDS_HUMAN |
| A record with priority 3 or more | RECOVER_NOW: check this record first |
| Any other flagged record | WATCH |

**Next offer.** An installation of timers, ownership and backup rules, scoped separately. Its
published price is $2,500, and the $497 review fee may be credited against an adjusted quote.
Propose it only when the review shows the gaps it would close, for example many open records with
no owner or no next step.

**Delivery checklist**

1. Check the intake for fit, confirm the scope and arrange the secure transfer.
2. Confirm the payment in the payment provider's records.
3. Collect the team's numbers: stale limit, response target, assignment time, backup person and
   review cadence.
4. `revenue-os run lead_review <file> --client "<team>" --stale-after-days <n> --response-target-minutes <n> ...`
5. Read the founder brief. Resolve the NEEDS_HUMAN rows.
6. Approve the exact delivery by its sha256, send it yourself, and mark it executed.
7. Record the outcomes the team reports.

---

## LN: Texas lien notices

| | |
|---|---|
| **Published** | A self-serve browser tool. "Load your unpaid invoices. See each notice deadline free. Print the notices for $79. Your invoices stay in this browser. They are not uploaded to us." For each job ticked: one notice to the owner and one to the original contractor, plus a certified-mail log. "$79 one time. Every notice you need for 35 days, on this device." |
| **For** | Texas subcontractors and suppliers on private commercial jobs |
| **Price and payment** | Deadlines free. $79 one time to print, through the published checkout |
| **The customer sends** | Nothing. Their invoices stay in their browser |
| **Done for you** | On request only. The client sends A/R aging detail by job and gets the dates and notice drafts below. No price is published yet; it is an owner decision |

**The rule** (Texas Property Code ch. 53, as the tool states it):

| Step | Deadline |
|---|---|
| Notice, §53.056(a-1)(1) | The 15th day of the 3rd month after the month the work was done |
| Lien affidavit, §53.052(b) | The 15th day of the 4th month after the month the claimant last provided labor or materials |
| Mail-by date | Conservative. It never relies on the weekend or holiday extension in §53.003(e), and it moves back to the last postal business day |

**Scope.**

- Covered:
  - private non-residential projects with no payment bond;
  - claimants hired by a contractor, not the original contractor;
  - prime contracts signed in 2022 or later.
- Not covered: retainage notices, bonded jobs, government jobs and homes.

This applies a calendar rule to the facts entered. It is not legal advice, and it does not decide
whether a lien exists.

**Done for you** (`revenue-os run lien_notices <file> --client "<name>" --scope-confirmed`):

- **Scope.** The delivery stays blocked until the client confirms the scope in writing.
- **Invoices with no job or contractor named** get no date. The deliverable lists their rows and amount, and
  asks for the names.
- **Deliverables.** `lien-dates.md` and `lien-dates.html`. When any job needs mailing within 10
  days, also `notice-drafts.md`.
- **Decisions.**

  | Finding | Decision |
  |---|---|
  | Any finding before the scope is confirmed | NEEDS_HUMAN |
  | A notice due within 10 days | RECOVER_NOW |
  | A notice whose mail-by date has passed | NEEDS_HUMAN |
  | A notice due later | WATCH |
  | An invoice past its notice date | NEEDS_HUMAN, with "talk to a construction attorney" |

- **Parity.** The dates match the published tool's: `tests/test_lien_parity.py` checks the port
  against vectors produced by the tool's own JavaScript.

**Supporting self-serve buyers.**

- Never ask for their invoices. The tool promises they stay in the browser.
- A deadline question can be answered from the work month alone.
- Purchase problems are checked against the payment provider's records.

**Next offer.** When the same client runs the Get-Paid chase list, each invoice on a job with a
notice coming due is linked to that date. An invoice whose own notice date has passed is told to
ask an attorney. Retainage is flagged as following separate rules.

---

## GP: Get-Paid tracker and chase list

| | |
|---|---|
| **Published** | "A simple invoice and retainage tracker for subcontractors. $19, one time." It includes a dashboard with the 10 invoices to chase first, and an invoice tracker that works out due dates and days late for up to 300 invoices. It also has a retainage tracker, five ready-to-send messages from a friendly nudge to a firm request, and a filled-in example. Works in Excel and Google Sheets. "This is a tracking tool, not legal or accounting advice." |
| **For** | Subcontractors and trades that invoice on terms |
| **Price and payment** | $19 one time through the published checkout. The download unlocks after payment |
| **The customer sends** | Nothing |
| **Done for you** | On request only. The client sends their open-invoice list and gets the chase list below. No price is published yet; it is an owner decision |

**The chase method.**

- Chase priority = amount due now × (1 + min(days late, 120) / 30). A larger, older balance comes
  first, and age stops adding weight after four months.
- Due dates come from the list. With no due date, they are worked out from the terms. With no terms
  either, Net 30 is assumed and the line says so.
- Message tiers by days late:

  | Days late | Tier |
  |---|---|
  | 1–14 | Friendly nudge |
  | 15–30 | Reminder |
  | 31–60 | Second notice |
  | 61–90 | Firm request |
  | 91 or more | Final notice |

- Retainage past its release date is chased as its own item.

**Done for you** (`revenue-os run receivables <file> --client "<name>"`):

- **Deliverables.** `chase-first.md`, `chase-first.html`, `message-drafts.md` and `chase-list.csv`.
- **Decisions.**

  | Finding | Decision |
  |---|---|
  | Outside the top 10 | WATCH |
  | Final-notice tier | NEEDS_HUMAN: a final demand can end the customer relationship |
  | An assumption in the line (such as Net 30) and under 31 days late | NEEDS_HUMAN: it may not be late at all |
  | Otherwise | RECOVER_NOW |

- **Parity.** The method follows the tracker's page. It has not been checked cell by cell against
  the spreadsheet.

**Supporting self-serve buyers.** The page says a buyer whose download fails can email from the
address they paid with and get the file. Match the address to the payment provider's records
before sending it.

**Next offer.** For a Texas subcontractor with open invoices on private commercial jobs, the lien
notice dates. HARMONY shows the client which jobs still have a notice to mail and by when.

---

## How the offers link (HARMONY)

The software links a client's engagements through keyed pseudonyms: phone, email, customer, job or
invoice. It never matches on raw data.

| From | To | When the client's records show it |
|---|---|---|
| Get-Paid chase list | Lien notice dates | Open invoices on a Texas job whose notice is still due |
| Lien notice dates | Get-Paid chase list | Jobs with notices due also have invoices to chase |
| Missed-call list | Lead Follow-Up Review | A missed caller who is also in the client's lead list |

The installation after a lead review is the founder's call, made from the review's counts. The
software does not link to it.

A link is a note in the founder brief and a cue for the decision. It is never a message to anyone.
A next offer is proposed only when the client's own records show the need, and the proposal goes
through the approval queue like everything else.
