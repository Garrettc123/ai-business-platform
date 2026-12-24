# Garcar Enterprise: business foundation

Garcar Enterprise (Texas) finds money a small business is already owed or already missing, using
only the business's own records, and proves what came of it. It sells four small fixed-price offers:
two done-for-you reviews and two self-serve tools. In the done-for-you work, software does the
reading, ranking and drafting, and a person does every step that leaves the building. The
self-serve tools run on the customer's own device.

This document is the foundation the rest of the business is built on. It covers who the business
serves, what it sells, how the work gets done, how it makes money, how it grows and what it will not
do. It contains no results: every figure about outcomes has to come from the evidence ledger
(see [GOVERNANCE.md](GOVERNANCE.md)), and there are none to report yet.

## 1. The problem we solve

Small businesses lose revenue in places their own exports already show. Nobody has the hour it
takes to read them.

| Leak | Where it shows | What the client loses |
|---|---|---|
| A missed call with no call back | The phone system's call log | The job the caller took somewhere else |
| A lead with no owner, no next step, or a slow first response | The lead system's export | Demand the client already paid to generate |
| A lien notice mailed late, or not at all | A/R aging by job | Lien rights for that month's work |
| Unpaid invoices chased in the wrong order, or not at all | The open-invoice list | Cash that ages past the point of collecting |

## 2. Who we serve

| Client | Typical role | Offers that fit |
|---|---|---|
| Trades and home-service shops that run on phone calls (electrical, plumbing, HVAC, roofing) | Owner or office manager | Missed-call list, Get-Paid tracker |
| Dallas–Fort Worth real estate teams with an existing lead list | Team lead or broker | Lead Follow-Up Review |
| Texas subcontractors and suppliers on private commercial jobs | Owner or bookkeeper | Texas lien notice tool, Get-Paid tracker |

The best-fit client has records that show the leak (a call log, a lead export, an aging report)
and nobody whose job is to read them.

## 3. What we sell

| Offer | How it is sold | Price | The customer sends | The customer gets |
|---|---|---|---|---|
| Missed-call list | Done for you | $97, paid only after the client has seen the list | The last 30 days of their call log | Within 24 hours, the missed callers with no call back in the log, repeat callers first |
| Lead Follow-Up Review | Done for you | $497 | One recent export from one lead source, up to 50 records | A marked lead list, a one-page summary and written follow-up rules. The target is 48 hours after the scope is confirmed and usable data is received |
| Texas lien notice tool | Self-serve, in the browser | Deadlines free; $79 to print the notices | Nothing: their invoices stay in their browser | For each job they tick, a notice to the owner and one to the original contractor, plus a certified-mail log, for 35 days on that device |
| Get-Paid tracker | Self-serve spreadsheet | $19 | Nothing | A tracker for up to 300 invoices, the 10 to chase first, a retainage tracker and five messages from a friendly nudge to a firm request |

An optional installation after the lead review (timers, ownership and backup rules) is scoped
separately. Its published price is $2,500, and the $497 review fee may be credited against an
adjusted quote.

The back office also runs the lien tool's calendar rule and the tracker's chase method on a
client's own file when the client asks for the work done for them. Those done-for-you versions have
no published price yet (section 11).

Full definitions, scope limits and delivery checklists: [OFFERS.md](OFFERS.md).

## 4. How we are different

1. **The client's own records.** Every finding cites the row it came from. Nothing comes from
   industry averages or estimates presented as facts. Where something is assumed, such as Net 30
   terms or a work month taken from an invoice date, the deliverable says so.
2. **Small, fixed prices.** No retainers and no percentage of what is recovered. The missed-call
   list is paid only if the client found it useful.
3. **We never contact the client's customers.** Every message to a customer, caller or general
   contractor is a draft the client reads, finishes and sends. This is a design choice with legal
   weight: changing it would change the business's position under third-party collection and
   telemarketing rules, and needs legal advice first.
4. **Proof before claims.** The business states only what its evidence ledger supports. The
   evidence memorandum refuses any figure that lacks evidence.
5. **Short memory for raw data.** Client files are deleted within 7 days of receipt. What the business
   remembers is keyed pseudonyms and counts. The self-serve tools never upload the customer's
   records at all.

## 5. How the work gets done

```
client file ─► run ─► founder review ─► approve exact content ─► founder sends ─► client acts ─► outcome recorded ─► memorandum
```

| Who | Does |
|---|---|
| The software ([README](../README.md)) | Reads the file, finds and ranks what matters, writes the deliverables, drafts every message, checks every claim, remembers outcomes per client, links one offer's findings to another's |
| The founder | Reviews the founder brief, resolves what needs a person, approves the exact content, sends it, records outcomes, sets terms, decides what may be said publicly |
| The client | Sends the file, confirms scope where needed, acts on the list, and reports what happened |

The self-serve tools need none of this, because the customer runs them on their own device. The
back office hears from a self-serve customer only when they ask for help, and support never asks
for their invoices.

The daily procedures are in [docs/OPERATIONS.md](../docs/OPERATIONS.md). The design is in
[docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md).

## 6. How we make money

**Revenue per sale** is the published price. Recurring revenue would come from running the same
offer on a fresh export (a monthly missed-call list, for example), never from a retainer the client
didn't choose. Whether to offer a monthly plan is an owner decision (section 11).

**Contribution per engagement:**

```
contribution = price − payment processing fee − (founder minutes × cost per founder minute) − other direct costs
```

**Monthly break-even:**

```
engagements needed per month = fixed monthly costs ÷ average contribution per engagement
```

These are formulas, not forecasts. The inputs get measured, not assumed:

| Input | How it is measured |
|---|---|
| Founder minutes per engagement, per offer | Time from the run to the delivery approval (the ledger and the queue record both), plus review notes |
| Support minutes per self-serve sale | Logged by hand for each support request |
| Payment processing fee | The payment provider's statement |
| First-pass approval rate | Proposals approved as first proposed, against those rejected or replaced by a rerun (`revenue-os status`) |
| Outcome-recording rate | Findings with a recorded outcome, divided by findings delivered |
| Repeat rate | Clients who run the same offer again within 60 days |
| Cross-offer rate | Clients who buy a second offer their own records pointed to (for example, open invoices on a job whose lien notice is due) |

Pricing gets reviewed once founder minutes per offer are measured on real engagements. Until then,
prices stay as published.

## 7. How the business grows

1. **The published tools.** Each offer has a page. The free lead-list preview and the lien
   deadline checker run in the visitor's browser with the same core computation as the back office
   (parity-tested). A visitor sees the method on their own data before paying, and their records
   stay on their device.
2. **Next offers the records point to.** HARMONY links a client's engagements through shared
   pseudonymous keys. Examples are an open invoice on a job whose lien notice is due, or a missed
   caller who is also in the lead list. The next offer is proposed only when the records show the
   need.
3. **Outreach, under rules.** Every prospecting message passes `revenue-os check --purpose
   prospecting` before a person sends it. Each message:
   - names the sender;
   - offers a plain way to decline;
   - quotes no earnings or recovery figures;
   - goes to no one who opted out or bounced.

   No more than 20 go out a day: the check counts the day's passing messages and refuses the 21st.
   No bulk sending, no purchased lists, no automated sequences.
4. **Evidence, with permission.** A case study, website figure or testimonial needs:
   - a memorandum that supports it;
   - the client's written permission;
   - a second person's review.

## 8. Operating cadence

| When | What |
|---|---|
| Every engagement | Run, review the founder brief, resolve NEEDS_HUMAN rows, approve, send, mark executed |
| Daily | `revenue-os purge` (scheduled); answer clients; record outcomes reported |
| Weekly | `revenue-os status` and `revenue-os audit`: queue, rules that outcomes contradict, drift, learned-layer maturity |
| Monthly | A memorandum per active client; review the measured inputs in section 6; decide pricing and offer changes |

## 9. Risks and controls

| Risk | Control |
|---|---|
| Lien work read as legal advice | The calendar rule only, with statute citations in the code. A disclaimer is on every page. The client confirms the scope before delivery. Anything past its date says "ask an attorney". Parity tests check against the published tool |
| Contacting the client's customers | The software has no way to send. Drafts are for the client. The approval queue covers every outward step |
| Exposure of client data | 7-day retention, applied to every copy. Pseudonymized, per-client memory. An owner-only workspace. Nothing connects out; the web view answers this device only. No client data in the repository (the examples are synthetic). The self-serve tools keep records on the customer's device |
| Overclaiming results | Claims rules on every message. Evidence gates in the memorandum. A public-use gate needing permission and review |
| Payment errors | The payment link is a runtime setting, never in source. The software creates no payments. Missed-call lists are paid after the client sees them. No test payments |
| A silent change to records | A hash-chained audit log; approval bound to the sha256 of the exact content |
| Key-person dependency | Written procedures. The workspace is one folder and one key to back up |

## 10. The first 90 days

Goals, not results. Each one is checked against the ledger.

| Weeks | Goal | Done when |
|---|---|---|
| 1–2 | Workspace live | Settings set, the payment link in place, a daily purge scheduled, backups tested by restoring them, every example run end to end |
| 3–6 | First paid work | Each done-for-you offer delivered at least once from a real client file. Every outcome a client reports recorded. Founder minutes logged. Self-serve sales and support requests counted from the payment provider's records and the inbox |
| 7–10 | Evidence habit | Outcomes recorded for most delivered findings, a tier-1 memorandum for each repeat client, the first-pass approval rate known |
| 11–13 | First baseline | One client agrees to a tier-2 comparison: a documented "before" period measured the same way as the "after". Prices reviewed with measured minutes |

## 11. Decisions the owner makes

- Whether to add a monthly plan for repeat exports (missed calls, receivables).
- Whether to sell the lien dates and the chase list done for you, and at what price. Today they
  are published only as self-serve tools.
- Whether to offer the lead review beyond real estate teams.
- Professional liability insurance before expanding lien work.
- Whether the learned layer may keep learning across clients. Each offer has one set of weights, on
  the kind of finding and its flags, never names, numbers or amounts. With few clients that is what
  lets it learn at all. The alternative is one set per client, which would rarely reach the 20
  positive and 50 negative outcomes it needs.
- When the business needs a second person. That person would also be the reviewer for public claims.

## 12. What is built and what is next

Built and tested:

- the four offer engines (the lien calendar and the lead-list preview are parity-tested against the
  published browser tools);
- the RHNS engagement cycle;
- the approval queue and audit chain;
- the outcome ledger and evidence memorandum;
- retention;
- the message check for prospecting and client messages;
- a daily list of what needs the founder, across every client;
- intake that recognizes a client's file and shows what each offer would find in it;
- progress, which reads a client's newer export and shows what happened to the earlier findings;
- payments, which matches a payment provider's export to our fees and to a client's outcomes;
- a two-person rule for public claims, tied to the exact memorandum the second person read;
- forgetting a client on request, with the audit chain kept intact;
- a daily purge and backup in one command, with checked copies and a tested restore;
- a web view on the founder's own device, laptop or phone, to read, approve, record and add files;
- the `revenue-os` command.

All of it is in this project, with 299 tests.

The build list is finished. What the software can't supply comes next:

1. Real engagements. Every example here is synthetic, and the learned layer stays silent until an offer
   has 20 positive and 50 negative outcomes.
2. The decisions in section 11.
