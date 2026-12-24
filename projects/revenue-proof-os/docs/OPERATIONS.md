# Operating procedures

How Garcar Enterprise runs an engagement from the client's file to the evidence memorandum. The
software prepares every step; a person performs every step that leaves the building.

## 1. Set up once

```bash
pip install -e projects/revenue-proof-os        # provides the revenue-os command
revenue-os settings --business-name "Garcar Enterprise" --sender "YOUR NAME"
revenue-os settings --payment-link-missed-calls "https://..."   # the live $97 link; never commit it
revenue-os status
```

- Keep the workspace (`~/.garcar-revenue-os` or `$REVENUE_OS_HOME`) on an encrypted disk. It holds
  client files for up to 7 days.
- Set where backups go: `revenue-os settings --backup-folder /path/on/another/drive`. Then schedule
  `revenue-os backup` every day (section 8). A backup holds the workspace key, so keep it as private
  as the workspace. Never put one in a repository or a shared folder.
- The payment link is a runtime setting. It must never appear in source control, documents or
  examples.

**Each morning:** `revenue-os today`. It lists what needs you across every client, most urgent
first, with the command for each. It also deletes files that are due and tells you to delete
your own copies. `today.html` in the workspace is the same list as a page.

## 2. Take in a file

Not sure what a client sent, or which offer it suits? `revenue-os intake FILE --client "Client Name"`
says which offers can read it and what each would show, and stores nothing. Use it on the day a file
arrives: the turnaround in `today`, and the 7 days until the file is deleted, count from the first run. A file that fits two offers is not
permission to deliver both. Deliver what the client asked for, and mention the other.

Ask the client for the export each offer reads. One file per engagement.

| Offer | Ask for |
|---|---|
| Missed-call list | The last 30 days of the call log, incoming and outgoing calls, with date, time, number and result. An export if the phone system has one; screenshots otherwise. Type screenshots into a CSV with those four columns and check every row against the screenshot before running |
| Lead Follow-Up Review | One recent list from one lead source (usually the last 30 days) as CSV: name, contact, created date, owner, status, first response, next step. Up to 50 records are reviewed. Confirm the scope first. Take the file only by the secure transfer arranged after intake or payment, never by email |
| Texas lien notice dates (done for you, only when the client asks) | QuickBooks A/R Aging Detail (or equivalent) with customer:job, invoice number, date and open balance. Plus the client's confirmation of the scope, below |
| Get-Paid chase list (done for you, only when the client asks) | The open-invoice list: customer, job, invoice number, amount, invoice date, due date or terms, retainage |

**Self-serve buyers.** The lien tool and the Get-Paid tracker run on the customer's own device.
Never ask a self-serve buyer to send their invoices. The lien tool promises they stay in the
browser. A lien deadline question can be answered from the work month alone.

**Lien scope.** Before running with `--scope-confirmed`, get the client's written confirmation of
four things: each job is private commercial work (not a home, a condo or a government job), it has no
payment bond, a contractor hired them (they are not the original contractor), and the prime contract
was signed in 2022 or later. Without it, the delivery is blocked.

**Invoices with no job.** The lien dates work job by job. If the file leaves out the job or the
contractor on some rows, the deliverable says which, and that they have no date yet. Ask for the names
and run the corrected file.

## 3. Run

```bash
revenue-os run missed_calls  call-log.csv          --client "Client Name"
revenue-os run lead_review   leads.csv             --client "Client Name" --stale-after-days 3 --response-target-minutes 15
revenue-os run lien_notices  ar-aging-detail.csv   --client "Client Name" --scope-confirmed
revenue-os run receivables   open-invoices.csv     --client "Client Name"
```

Use the client's business name the same way every time. Memory is keyed by it, so a different
spelling starts a separate history. For a client outside Texas time, pass `--tz`, e.g.
`--tz America/Denver`. For lead review, use the team's own limits: the review measures the team
against its own targets, not ours.

## 4. Review

Open `engagements/<ID>/founder-brief.md`, then the deliverables in `out/`.

1. Read every **NEEDS_HUMAN** row and its main doubt. Each one says what would settle it: "the
   invoice's real due date", "call times with seconds", "a construction attorney's advice". Resolve
   what you can with the client before sending.
2. Read the **Linked** column. A note there means the client has another engagement touching the
   same customer or job: an invoice to chase on a job whose lien notice is due, or a caller
   recorded before as spam. Mention it to the client if it changes what they should do first.
3. Open the HTML deliverable the client will see and read it as the client would.
4. A **blocked** proposal lists why it is blocked. Fix the cause (confirm the lien scope, set the
   payment link, fill a blank) and run again. The new run supersedes the blocked proposal.

## 5. Approve and send

```bash
revenue-os queue show A-1234abcd                      # the exact message, file hashes and checks
revenue-os queue approve A-1234abcd --by YOUR_NAME --sha256 <payload sha256 from queue show>
```

Then send it yourself, from your own email, with the files from `out/` attached, and record it:

```bash
revenue-os queue executed A-1234abcd --by YOUR_NAME --note "emailed 2027-01-07"
```

- Approve only what you read. If anything changes, run again and approve the new proposal.
- Send to the client only. Client deliverables are never sent to the client's customers by us. The
  message drafts in the Get-Paid list are for the client to send.
- Proposals expire after 7 days, and one with files expires when its files are deleted. An expired
  proposal is run again, not revived.
- An approval ends the same way, and also when a rerun replaces its files. If you sent it while the
  approval held and forgot to say so, `executed` still records it, marked as reported late.

### The missed-call payment

The missed-call list is paid after the client has seen it. Once the client confirms the list was
useful, approve and send the payment request. If it wasn't useful, reject the request
(`revenue-os queue reject ID --by YOUR_NAME --note "not useful"`). There is nothing to pay. The
software creates no payment and never charges anyone. Never run a test payment against the live
link.

## 6. Record what happened

When the client reports back, record each outcome against its finding:

```bash
revenue-os findings MC-20270107-ABC123                       # keys and decisions
revenue-os outcome MC-20270107-ABC123 <key> booked   --by YOUR_NAME --evidence "client email 2027-01-09"
revenue-os outcome GP-20270107-DEF456 <key> paid     --by YOUR_NAME --amount 2862 --evidence "payment record PR-0001"
revenue-os outcome MC-20270107-ABC123 <key> spam     --by YOUR_NAME --evidence "client call notes 2027-01-08"
```

**From a newer export.** When the client sends a newer invoice list, call log or lead list, let it say
what it can:

```bash
revenue-os progress newer-list.csv --client "Client Name"
```

- It shows each earlier finding's state: paid, still open, called back, given an owner, and so on.
- If the client's list marks invoices paid or written off, it prints the command that records exactly
  those. Read them first, then run it with your name.
- An invoice marked paid whose row shows no amount, or less than was owed, is "check by hand". Ask the
  client what was received, then record that amount with `outcome`.
- "Nothing owed now" and "not in the newer file" are questions for the client, not payments. Record
  them with `outcome` once you know.
- A call back is not a booked job. Ask, then record `booked`, `spam` or `not_a_job`.
- The newer file is not copied into the workspace. Delete your own copy within 7 days, like any other.

**From a payment provider's export.** Export the payments list as CSV (it needs an ID, amount, status
and date column), then:

```bash
revenue-os payments payments.csv                          # our own export: which clients paid us
revenue-os payments payments.csv --client "Client Name"   # that client's export: which outcomes it proves
```

- The first records our fee on engagements where a payment request was sent. The second raises the
  client's `paid` and `recovered` outcomes to **reconciled**.
- A payment counts by itself only when its amount is exact, its date fits, and it fits one record.
  When more than one fits, look the payment up in the provider's dashboard, then add
  `--pick RECORD=PAYMENT_ID`.
- Failed, refunded, partly refunded and foreign-currency payments never match. One payment is never
  used twice.
- Read the matches, then run the command it prints with your name. Only the payment's ID is kept.
  Delete the export.

| Outcome | Use when |
|---|---|
| `paid`, `recovered` | Money was received. Needs `--amount` |
| `booked` | A job or appointment was booked |
| `already_handled` | The client had already dealt with it (contradicts the rule that flagged it) |
| `no_answer` | Tried, no answer. Not final: record the final outcome later |
| `not_a_job`, `spam` | Not a real customer. The subject is skipped in later engagements for this client |
| `lost`, `written_off` | Gone to someone else, or written off |

- `--evidence` is a **reference** to where the outcome is recorded: a payment ID, an invoice number,
  an email date, a calendar entry. Never type a person's name, phone number or email into it.
- Use `--level reconciled` only when the amount is matched to a payment record. Use
  `--level verified` only when it is independently confirmed. Both require the evidence to name a
  payment record.
- Outcomes can be recorded after the raw files are deleted. The finding keys remain.

## 7. Terms and the evidence memorandum

```bash
revenue-os terms MC-20270107-ABC123 --fee 97 --direct-cost 97 --margin 0.35 \
    --margin-evidence "client job-costing report, 2026" --attribution-tier 1
revenue-os memo MC-20270107-ABC123
```

- `--fee` is what the client paid us.
- `--direct-cost` is the client's full direct cost of the program: our fee plus any other direct
  cost they report.
- `--margin` comes from the client's own records, and `--margin-evidence` says which records.
  Without it, no profit figure is stated.
- Attribution tiers:
  - 0: outcomes are listed.
  - 1: each outcome follows an approved action on the same record.
  - 2: measured against a documented baseline.
  - 3: measured against a randomized holdout.
- Below tier 2 the memo states no ROI and no "incremental" revenue, only revenue on records the
  program touched.
- Public use, such as a case study, a website figure or a testimonial, needs the client's written
  permission and a second person's review. Until both are recorded, `revenue-os memo ID --public`
  refuses.

  ```bash
  revenue-os permission ID --evidence "client email 2027-01-20" --by YOUR_NAME
  revenue-os memo ID                                  # the second person reads this
  revenue-os review ID --sha256 <from the memo> --by THEIR_NAME
  ```

  - The reviewer can't be anyone who worked on the engagement, and types their own name themselves.
  - The review covers that exact memorandum. If a figure changes, it needs a new review.
  - If the client takes permission back: `revenue-os permission ID --withdraw --by YOUR_NAME`, and
    take down what was published.

## 8. Retention

- Clients are told that their file and the deliverables are deleted within 7 days of receipt. The
  workspace keeps them for 6 days, so a purge once a day always keeps that promise. The clock starts at
  the first run on the file, and running it again doesn't restart it.
- Every `run`, `today` and `backup` purges first. **Schedule `revenue-os backup` daily** on the machine
  that holds the workspace, and both jobs are done:

  ```bash
  # Linux or macOS: crontab -e, then add (use the full path that `which revenue-os` prints)
  15 6 * * * /full/path/to/revenue-os backup
  ```

  On Windows, make a daily Task Scheduler task that runs `revenue-os backup`. `today` says when the
  last backup was made, and asks for one when a day was missed.
- `backup` checks every copy by opening it, and keeps the newest 14. Client files and deliverables are
  not in a backup: a copy there would outlive the 7-day promise.
- **Test a restore** once a month, into a new folder. It never overwrites a workspace:
  `revenue-os --home /tmp/restore-test restore /path/to/revenue-os-20270107-061500`. Check that it
  says the audit chain is intact, look at `revenue-os --home /tmp/restore-test status`, then delete
  the folder. After a real restore, run the client's file again for each engagement it names.
- The purge covers the workspace only. Delete the client's file everywhere else it landed: the
  message or transfer it came by, the Downloads folder, any screenshots. Do the same for the
  delivered files in sent mail, since they hold the client's rows too. Do it within the same 7 days.
  The missed-call page promises the log is deleted within 7 days of sending the list.
- After the purge, `findings` shows each finding's key and decision as "(purged)". Counts, outcomes
  and the audit log remain; they hold no customer rows.
- **A client asks to be forgotten.** `revenue-os forget --client "Client Name"` shows what is held.
  Add `--confirm "Client Name" --by YOUR_NAME` to delete it: their files, findings, outcomes, memory,
  and the text of every proposal, here and in the backups. There is no undo.
  - Then delete your own copies: email, downloads, transfers, screenshots, sent files, and any
    backup folder the command says it could not reach.
  - Tell the client what stays: each engagement's number, offer, dates and our fee, for our books,
    and an audit log that names proposals by number, not by client. What the learned layer took from
    their outcomes was theirs alone, and is deleted too.
  - Never type a client's name into an approval note. The audit log can't be changed, so the note
    would stay. `forget` lists any entry that names them.

## 9. Weekly review

```bash
revenue-os status
revenue-os audit
```

- **Audit chain** must say intact. If it is broken (`audit` exits 4), stop and find out why before
  approving anything else.
- **Rules to review** lists rules that outcomes contradict often, e.g. findings the client had
  already handled. Look at why before changing anything. The rules are in `engine.py`
  (`base_decision`) and changes go through tests.
- **Drift** in a run's output compares this engagement with the client's earlier runs of the same
  offer. A sudden change usually means a different export, not a different business.
- **Learned layer** reports how many outcomes each offer has. It learns from each client separately, and
  changes nothing for one until their own outcomes reach 20 positive and 50 negative. Then it only adds
  doubt.
- **First-pass approvals** counts proposals approved as first proposed, against those rejected or
  replaced by a rerun. A falling rate means the drafts need work, not faster approving.

## 10. Prospecting

```bash
revenue-os check message.txt --purpose prospecting      # add --opted-out or --bounced if either is true
```

- Write each message yourself, to one business, and sign it exactly as `check` asks.
- Send only what `check` passes, from your own email, one at a time. The check refuses the 21st
  different message to pass in a day. The same text checked again counts once, because the check can't
  tell a second look from a second business. So write each one for its business, and if you ever send
  the same words twice, count both towards the 20 yourself.
- Keep a do-not-contact list outside this software. When someone declines or a message bounces, add
  them that day and never write again. The software keeps no list of prospects.
- No purchased lists, no bulk sending, no automated sequences.

## 11. When something goes wrong

| Situation | Do |
|---|---|
| A file won't read | `run` says why: size over 10 MB, no header row, no outgoing calls in a call log. Ask for the export again; the missed-call offer proposes the request message for you |
| A deliverable went to the wrong person | Tell the client the same day. Record it in the proposal's note. Ask the recipient to delete it |
| A number in a deliverable is wrong | Find the row in the client's file (each finding cites `file#Lrow`), correct the input with the client, run again, send the corrected version with a short note |
| A lien date is past | Never guess. The finding is NEEDS_HUMAN and the deliverable says "Ask an attorney" |
| The audit chain is broken | Stop approving. Restore the last backup into a new folder (section 8), compare, and find the change. `backup` keeps every older copy until the chain is whole |

## 12. Work from a browser

```bash
revenue-os web
```

It prints an address. Open it on the same device. **Today** links each step to the page that does
it. **Add a file** takes a client's file, a newer export or a payments export. A proposal's page
shows the exact message and files, with **Approve exactly this**, and **I sent it** for afterwards.

- It still sends nothing. Copy the message and attach the downloaded files in your own email or
  texts. A downloaded file is your copy to delete within 7 days.
- Only this device can reach it, and only with the key in the address. Don't share the address or a
  screenshot of it. The key changes at every start.
- It stops after 30 unused minutes, or with Ctrl+C.
- `terms`, `memo`, `permission`, `review`, `check`, `forget`, `restore` and `audit` are command line only.

**On an Android phone**, with the Termux app. These steps have not been tried on a phone yet:

```bash
pkg install python git
git clone https://github.com/Garrettc123/ai-business-platform
cd ai-business-platform/projects/revenue-proof-os
pip install . tzdata          # tzdata: the time zone list, which Android may not give Python
revenue-os web
```

Then open the printed address in the phone's browser. The workspace is inside Termux's own storage,
so removing the app deletes it. Set a backup folder outside Termux (section 1) and keep the phone locked
with a PIN: whoever can open Termux can open the workspace.
