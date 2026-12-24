# Architecture

Revenue Proof OS turns one client file into a deliverable, a set of ranked decisions and a set of
proposals for a person to approve. It is organized on RHNS: **R**eason, **H**armony,
**N**avigation, **S**tandards and **F**eedback. It runs locally, uses only the Python standard
library, and keeps everything in one workspace folder.

## The operating model

```
source event ─► evidence ─► analysis ─► proposal ─► approval ─► a person acts ─► observed outcome ─► evidence memorandum
 (client file)   (row refs)  (findings,   (queue)    (by sha256)  (outside the     (outcome ledger)    (what may be claimed)
                              decisions)                           software)
```

Every arrow that leaves the machine passes through a person. The software connects to nothing: it has
no email or SMS client and no payment API. Its only network code is the local web view, which
answers a browser on the same device (see [The web view](#the-web-view-webpy-servepy)).

## The engagement cycle (`engine.py`)

| Step | Layer | What happens |
|---|---|---|
| perceive | REASON | The offer engine reads the file and returns findings, each with row-level evidence and an evidence level |
| navigate | NAVIGATION | A best-first search spends a step budget examining findings: `memory` (earlier outcomes for the subject), `relate` (the client's other engagements), `estimate` (the learned layer) |
| decide | REASON | Production rules per offer give RECOVER_NOW, NEEDS_HUMAN, WATCH or SKIP, adjusted by memory, relations and the estimate |
| check | STANDARDS | Explicit checks: deadline, scope, data quality, terms, evidence level, memory, relations, the learned estimate |
| deliberate | STANDARDS | Each decision carries its checks, its main doubt (the first doubtful check) and what evidence would change it |
| remember | HARMONY | Subjects become keyed pseudonyms in the knowledge graph, with facts that expire |
| act | STANDARDS | Client deliverables are written to `out/`; anything that leaves the building becomes a proposal |
| reflect | FEEDBACK | One episode per run, drift against earlier runs of the same offer, rule statistics |

### Decisions

| Decision | Meaning |
|---|---|
| RECOVER_NOW | Act on this first: money or a customer is waiting, and nothing in the checks argues against it |
| NEEDS_HUMAN | A person decides: a passed deadline, an unconfirmed scope, an assumed date, a final notice, an unreadable record, or a mature model's doubt |
| WATCH | Real, but not first: below the top of the list, or a notice that is not due yet |
| SKIP | Recorded before as spam or not a job; left on the client's list, not worked again |

Decision rules by offer (`base_decision`):

- **Missed calls**: no call back in the log → RECOVER_NOW; two calls in the same minute → NEEDS_HUMAN.
- **Lead review**: unreadable date → NEEDS_HUMAN; priority 3 or more → RECOVER_NOW; else WATCH.
- **Lien notices**: scope not confirmed → NEEDS_HUMAN; notice due within 10 days → RECOVER_NOW;
  mail-by date passed or the notice date passed → NEEDS_HUMAN; later → WATCH.
- **Receivables**: outside the top ten → WATCH; final-notice tier → NEEDS_HUMAN; Net 30 assumed on
  an invoice under 31 days late → NEEDS_HUMAN; else RECOVER_NOW.

Then memory and relations adjust them. A subject recorded as spam or not a job → SKIP. One recorded
as already handled moves from RECOVER_NOW to WATCH. A receivables job with a lien notice still to
mail moves from WATCH to RECOVER_NOW, because chasing the invoice and mailing the notice are one
conversation. A mature model's estimate under 0.15 moves a decision to NEEDS_HUMAN.

### HARMONY: one client, several offers

Findings from different offers meet on shared pseudonymous subjects (customer, job, invoice, phone,
email). Examples the tests pin down:

- A receivables invoice on a job whose lien notice is due gets "This job also has a lien notice to
  mail by January 15, 2027".
- An invoice whose own notice date passed gets "This invoice's own lien notice date passed on
  December 15, 2026 … This job's next notice, due January 15, 2027, leaves it out."
- Retainage is linked without a date, because retainage notices follow their own rules.

## Around the cycle

Three commands use the cycle's parts without changing its rules.

| Command | Layer | What it does |
|---|---|---|
| `intake` (`intake.py`) | REASON | Hands the file to each offer's own reader. An offer fits when its reader finds what it needs. Shows the summary and the rule decisions a run would start from, before memory and links. Writes nothing. With `--run`, runs every offer that fits, lien notices first, so HARMONY can link the chase list to the notice dates |
| `progress` (`progress.py`) | FEEDBACK | Reads a newer export, turns its rows into the same pseudonyms, and matches them to the earlier findings. It works after the raw files are purged, and keeps no copy of the newer file |
| `payments` (`payments.py`) | FEEDBACK | Reads a payment provider's export and matches it to fees we asked for, or to a client's paid and recovered outcomes. Exact amounts and dates only; anything ambiguous is left to a person. Keeps the payment's ID, never the payer |
| `today` (`daily.py`) | NAVIGATION | Collects what every engagement waits for from the ledger, the queue and memory. Orders it by band (now, today, this week, when you can), then by due time |

**What a newer file may say.** `progress` reports a state for each earlier finding:

| Records | States |
|---|---|
| Invoices | marked paid, marked written off, voided, nothing owed now, lower balance, still open, not in the newer file, check by hand |
| Calls | called back, got through, called again with no call back, no later call. Only calls after the list was made count |
| Leads | closed, gaps filled, some gaps filled, still flagged, not in the newer file |

Only two of these become suggested outcomes, because only there does the client's own list state the
outcome: **paid** and **written off**. The amount is what was due when the list was made, and only when
the row's own figures cover it. A row marked paid that shows less, or no amount at all, is "check by
hand": it says the invoice is closed, not how much came in. The suggestions have a sha256, and `--record` refuses any other, so a person records exactly what they
read. They are recorded at evidence level "observed". A suggested outcome does not say why an
invoice was paid, so attribution does not change.

Lien notice dates have no states of their own: a newer invoice list can't show whether a notice was
mailed.

**What sets a due time in `today`.** The turnaround on the offer page, counted from the first run (24
hours for the missed-call list, a 48-hour target for the lead review); a job's lien mail-by date;
the day the raw file is deleted. The earliest one wins. The list holds clients, counts and commands.
It never holds a client's rows, because `today.html` is outside the folders the purge deletes.

## Memory (`rhns/`)

| Module | Memory | Holds |
|---|---|---|
| `store.py` | Storage | One SQLite file per workspace; a random per-workspace secret for pseudonyms |
| `graph.py` | Declarative | Pseudonymous subjects, links between them, and facts with expiry: findings (180 days), outcomes (365 days), lien mail-by dates (until the date) |
| `episodes.py` | Episodic | One record per engagement run: counts only, for drift |
| `procedural.py` | Procedural | How often each rule fired, and how often outcomes confirmed or contradicted it |
| `learner.py` | Learned | An online logistic model per offer over hashed features (2^16) |
| `search.py` | Working | Best-first search on a heap, with a step budget and a cap on findings started |
| `deliberation.py` | Deliberative | Checks, the main doubt and what would change it |

**Pseudonyms.** A subject id is `HMAC-SHA256(workspace secret, kind + client + value)`, cut to 20 hex
digits. The client name is part of the value, so the same phone number at two clients becomes two
unrelated subjects. One client's history never informs another's. Raw phone numbers, names and
email addresses never enter the memory tables. A test scans them for the example identifiers.

**The learned layer.** It trains once per finding, on the first terminal outcome (paid, recovered,
booked; or already handled, not a job, spam, lost, written off). Each client has their own model for
each offer, named by pseudonym and deleted when they ask to be forgotten. It stays report-only until
it has 20 positive and 50 negative outcomes. After that it may only add doubt: an estimate under 0.15
sends a decision to a person. It never upgrades a decision and never skips one.

## Standards (`standards.py`, `approvals.py`)

**Action classes.** The software may observe, analyze and draft on its own. Internal writes,
external writes, commercial actions and anything touching money need a person's approval.
Prohibited actions are refused.

**Claims rules.** These run on every cover note and payment request, at every run. A test holds
the fixed templates to them: the five chase messages, the missed-call caveats, and the lien
disclaimer and scope. `revenue-os check` applies them to any message a person writes.

- No guarantees.
- No promises of results.
- No accusations ("nobody called").
- No invented urgency.
- No testimonials.
- No legal conclusions.
- No threats.
- No unfilled placeholders in anything about to be sent.
- No ROI without a direct cost above zero, and none below attribution tier 2.
- No profit figure without margin evidence.
- No causal language below attribution tier 2.
- No "verified" without verified evidence.
- No public use without the client's permission and a second person's review.

**Outreach rules.** A prospecting message has to:

- name its sender;
- offer a plain way to decline;
- quote no earnings or recovery figure;
- go to no one who opted out or bounced.

`revenue-os check --purpose prospecting` counts the day's passing messages from the audit log and
refuses the 21st. Each check is logged under the message's sha256. Neither the text nor the
recipient is stored.

**The approval queue.** A proposal stores its payload and the payload's sha256. Approval must quote
that hash, so a person approves exactly what they read. A blocked proposal, one with a violation,
cannot be approved; fixing it means running the engagement again. A rerun with different content
supersedes the earlier proposal of the same kind, an approved one that was not sent yet included,
because its files have been replaced. A rerun with the same content adds nothing. Proposals and
approvals expire after 7 days, or when their files are deleted. A person can still report a send
they made while the approval held; the log says it was reported late. Every change of state names
the state it was read in, so two commands at once can't both decide.

**The audit log.** Every proposal, approval, rejection, execution, outcome and change of terms is
appended to a hash-chained log. `revenue-os audit` verifies the chain and exits 4 if it is broken.

## Feedback (`outcomes.py`)

The ledger keeps engagements, their terms and their outcomes. Evidence has five levels:

| Level | Meaning |
|---|---|
| estimated | Inferred, e.g. Net 30 assumed or the work month taken from the invoice date |
| observed | Read directly from the client's records |
| traceable | Linked to an approved action on the same record |
| reconciled | Matched to a payment record |
| verified | Independently confirmed |

The **Profit and ROI Evidence Memorandum** states only what the evidence supports:

- Revenue is the sum of recorded `paid` and `recovered` outcomes. It is labeled "not attributed"
  below tier 2.
- Gross profit is revenue × margin, stated only with margin evidence.
- Net contribution is gross profit − direct program cost, stated only with a direct cost above zero.
- ROI is net contribution ÷ direct cost × 100. It needs a direct cost above zero and attribution
  tier 2 or higher: a documented baseline or a randomized holdout.
- "Verified" needs verified evidence on every revenue outcome.
- Public use needs the client's written permission and a second person's review of that exact
  memorandum (`publish.py`). `memo --public` exits 3 otherwise.

**All or nothing.** What a run, an outcome, a send, a change of terms or a payment match writes to the
database is saved in one piece (`rhns/store.py` `Database.together`), its audit entry included.

**Retention.** Clients are promised that raw files and deliverables are deleted within 7 days of
receipt. The workspace keeps them 6, so a purge once a day always meets the promise. The clock
starts at the first run on a file and is on record before the file is copied. Delivery never extends
it, and neither does running the same file again; after it, the file can't be run. The memory keeps counts, pseudonyms and facts with their own expiry.
`run`, `today` and `backup` purge before they start, so a workspace that is used stays clean.
`revenue-os purge` does it on demand.

### The web view (`web.py`, `serve.py`)

`revenue-os web` offers the command line's work as pages. Both call the same functions, so a rule
holds in both places.

| Threat | What stops it |
|---|---|
| Someone else on the Wi-Fi or the internet | It listens on 127.0.0.1 only, and that can't be changed by an option |
| Another program on the device | Every request needs a random key, new at each start. The address holds it once; then it is a cookie that page scripts can't read |
| A website the browser has open | Forms must come from one of its own pages (`Origin`), requests must name this device (`Host`), and the cookie is `SameSite=Strict` |
| A client's file with code in it | Every value is escaped, and the pages' policy lets no script run and nothing load. Deliverables open in a sandbox |
| Approving something other than what was read | The form carries the content's sha256, and `approve` checks each file on disk against it |
| A copy of an upload left behind | Uploads wait in memory, 15 minutes and three files at most. They touch the disk only while they are read. A run keeps its copy in the engagement folder, like the command line |
| Leaving it open | It stops after 30 unused minutes |

`web.py` has no network code, so its rules are tested without a socket. `serve.py` is the only file
that may import `http.server`, and the import test refuses anything that could connect out.

**Backup** (`backup.py`) copies the database and the key into one folder with a manifest of their
sha256s, then opens the copy and checks it: file hashes, the database's own integrity check, and
the audit chain. Only then does it count as a backup. **Restore** repeats the checks, refuses a folder
that already holds a workspace, and expires proposals whose deliverables were never in the backup.

**Forget** (`forget.py`) deletes a client's rows from every table, blanks the text of their proposals,
and rewrites the database file, so nothing lingers in its free space. It then replaces every backup
that held them. The engagement row stays under the name "(forgotten)". The audit chain stays whole:
its entries name proposals by number and sha256, never by client.

## Offer engines (`offers/`)

Two engines are ports of browser tools published on the business website. One is the lien notice
calendar (`lien_notices.py`, from lien-notice-core.mjs). The other is the free lead-list preview
inside `lead_review.py` (from callback-preview-core.mjs). Golden vectors produced by running those
JavaScript modules are checked against the Python ports (`tests/test_lien_parity.py`,
`tests/test_lead_review.py`, `tests/golden/`), so the customer's browser and the back office
compute the same dates and counts. The missed-call engine follows the method its offer page
states. The receivables engine follows the method the $19 tracker's page describes. It has not been
checked cell by cell against the spreadsheet. Inputs are the files clients actually export: RingCentral and other
phone-system logs, CRM lead exports, QuickBooks A/R Aging Detail and open-invoice lists. Each input
is read with a 10 MB limit, with UTF-16, UTF-8 and Windows-1252 fallbacks.

## Workspace layout

```
$REVENUE_OS_HOME/                 owner-only (0700)
  revenue_os.db                   ledger, queue, audit log, memory, models, settings
  secret.key                      pseudonym key, owner-only (never leaves the machine; back it up with the database)
  queue.html                      the approval queue as a page
  today.html                      what needs the founder, as of the last `today`
  backups/                        checked copies of the database and key (or in `backup_folder`)
  engagements/<ENGAGEMENT-ID>/
    input/                        a copy of the client's file (deleted within 7 days)
    out/                          the client deliverables (deleted within 7 days)
    report.json                   findings, decisions, checks, proposals
    founder-brief.md              decisions, main doubts and cross-offer links for the founder
```

Engagement ids are `CODE-YYYYMMDD-XXXXXX`: the offer code, the client's local date, and a hash of
the client and the input file. Running the same file again on the same day updates the same
engagement.
