# Revenue Proof OS

The back office for Garcar Enterprise (Texas). It takes the file a client sends (a call log, a lead
export, an accounts-receivable report or an open-invoice list), produces the deliverable the client
paid for, decides what deserves attention first, and records what happened afterwards, so every
claim about results can be backed by evidence.

**It never sends, calls, texts, charges or files anything.** It drafts, ranks and records. A person
reads each proposal, approves the exact content by its hash, does the action themselves, and
reports it back.

It is built on RHNS (Reason, Harmony, Navigation, Standards, Feedback): a memory of earlier
engagements, links between a client's offers, a budgeted evidence search, explicit checks on every
decision, and a learned layer that may only add doubt once it has enough recorded outcomes. See
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## The four offers

| Code | Offer | As published | Client sends | Client gets from this software |
|---|---|---|---|---|
| MC | Missed-call list | Done for you. $97, paid after the client sees the list | The last 30 days of their call log | Missed callers with no call back in the log, repeat callers first; calls to check |
| LR | Lead Follow-Up Review | Done for you. $497 | One lead-source export, up to 50 records reviewed | Marked lead list, one-page count, written follow-up rules to finish |
| LN | Texas lien notice dates | Self-serve browser tool: dates free, $79 to print the notices | A/R aging detail by job, only if they ask for it done for them | Mail-by date per job, notice drafts for jobs due within 10 days |
| GP | Get-Paid chase list | Self-serve $19 spreadsheet tracker | Their open-invoice list, only if they ask for it done for them | Invoices to chase first, a message draft for each, from friendly to firm |

MC and LR are services this software runs. LN and GP are sold as self-serve tools that run on the
customer's own device. This software runs the lien tool's calendar rule and the tracker's chase
method when a client asks for the work done for them, and links the results to the client's other
engagements. No done-for-you price for LN or GP is published yet.

Details, scope limits and delivery steps: [foundation/OFFERS.md](foundation/OFFERS.md).

## Quick start

Python 3.10 or later, standard library only.

```bash
cd projects/revenue-proof-os
python -m revenue_os --help

# Try every offer on the synthetic examples (see examples/README.md)
export REVENUE_OS_HOME=/tmp/revenue-os-demo
python -m revenue_os run receivables examples/receivables/open-invoices.csv --client "Example Electric LLC"
python -m revenue_os queue list
```

Install it as a command with `pip install -e .`, which provides `revenue-os`.

## A day's work

```bash
revenue-os settings --business-name "Garcar Enterprise" --sender "YOUR NAME"
revenue-os today                                                   # what needs you now, most urgent first
revenue-os intake call-log.csv --client "Client Name"              # what this file is, and what each offer would show
revenue-os run missed_calls call-log.csv --client "Client Name"    # deliverables + founder brief + proposals
revenue-os queue show A-1234abcd                                   # read exactly what would go out
revenue-os queue approve A-1234abcd --by YOUR_NAME --sha256 <hash> # approves that content only
#   ...send it yourself...
revenue-os queue executed A-1234abcd --by YOUR_NAME
revenue-os outcome MC-20270107-ABC123 <finding-key> booked --by YOUR_NAME --evidence "calendar entry 2027-01-08"
revenue-os progress newer-export.csv --client "Client Name"        # what a newer file shows about earlier findings
revenue-os memo MC-20270107-ABC123                                 # Profit and ROI Evidence Memorandum
```

The full procedures: [docs/OPERATIONS.md](docs/OPERATIONS.md).

**Or from a browser:** `revenue-os web` prints an address to open on the same device, laptop or phone.
It shows today's list, takes a client's file, shows each proposal and its files, and records your
approvals, what you sent and what happened. It listens on that device only, and sends nothing. See
[OPERATIONS.md, section 12](docs/OPERATIONS.md#12-work-from-a-browser).

## Commands

| Command | What it does |
|---|---|
| `web [--port N] [--idle-minutes N]` | The same work from a browser on this device: today, the queue, files, outcomes, settings, backup. Prints an address with a one-time key. Stops when unused for 30 minutes |
| `backup [--to FOLDER] [--keep N]` | Purge, then copy the memory, ledger, queue, audit log and key, and check the copy opens. Run it daily. Client files are never in it. Exits 4 on a broken audit log, and then keeps every older backup |
| `restore BACKUP` | Rebuild a workspace from a backup, in the empty folder named by `--home`. Never overwrites one |
| `forget --client NAME [--confirm NAME --by NAME]` | Show what is held on a client. With `--confirm`, delete it from the workspace and its backups |
| `today` | One ranked list across every client: proposals to read, approved messages to send, blockers, promised turnarounds, lien dates, payments to ask for, outcomes to ask about. Each has its command. Purges first. Also written as `today.html` |
| `intake FILE --client NAME [--run]` | Say what a client's file is, which offers can read it and what each would show. Stores nothing. `--run` runs every offer that fits (exit 1 if none does) |
| `progress FILE --client NAME [--record SHA256 --by NAME]` | Match a client's newer export to the earlier findings: paid, called back, gap filled, still open. Records only outcomes the file states, and only the ones you read |
| `payments FILE [--client NAME] [--pick RECORD=ID] [--record SHA256 --by NAME]` | Match a payment provider's export. Without `--client`, our own: which clients paid us. With it, that client's: which recorded outcomes a payment proves. Only an exact amount that fits one record counts by itself |
| `run OFFER FILE --client NAME` | Run an engagement: deliverables in `out/`, `founder-brief.md`, `report.json`, proposals |
| `findings ENGAGEMENT [--decision D]` | List findings with their decision and key |
| `queue list / show / approve / reject / executed` | The approval queue; approval needs the payload's sha256 |
| `outcome ENGAGEMENT KEY OUTCOME --by --evidence` | Record what happened; trains the learned layer once per finding |
| `terms ENGAGEMENT --fee --direct-cost --margin --margin-evidence --attribution-tier` | Set what the memo may use |
| `memo ENGAGEMENT [--public]` | The evidence memorandum and its sha256. `--public` is refused (exit 3) without permission and a second person's review |
| `permission ENGAGEMENT --evidence --by [--withdraw]` | Record a client's written permission for public use, or that they took it back |
| `review ENGAGEMENT --sha256 --by` | A second person approves that exact memorandum. Refused for anyone who worked on the engagement. A changed figure cancels it |
| `settings` | Business name, sender, payment link (runtime only, never in source) |
| `purge` | Delete raw client files that are due (6 days after receipt, so a daily run keeps the 7-day promise), expired memory and stale proposals |
| `check FILE --purpose P` | Hold a message you wrote to the claims and outreach rules (exit 1 if it fails). Prospecting stops at 20 passing messages a day |
| `audit` | Verify the hash-chained audit log (exit 4 if broken) |
| `status` | Workspace overview: engagements, queue, first-pass approvals, memory, learned layer, rules to review |

Add `--json` before the command for machine-readable output. The workspace lives in `--home`,
`$REVENUE_OS_HOME`, or `~/.garcar-revenue-os`, in that order; it is created with owner-only access.

## Guarantees the code enforces

- Nothing leaves the machine. Every outward action is a proposal a person approves and performs.
- An approval names the sha256 of the exact content read; a changed proposal needs a new approval.
- Claims are checked: no guarantees, invented urgency, accusations, legal conclusions, threats,
  "verified" without verified evidence, ROI without a direct cost or below attribution tier 2,
  profit without margin evidence, causal language below attribution tier 2, or public use without
  permission and review. `revenue-os check` holds any message a person writes to the same rules.
- Raw client files are deleted within 7 days of receipt, as long as any command that purges runs daily.
  Neither delivery nor running the same file again extends that.
- Memory is per client: one client's records never inform another's. The one thing shared is the learned
  layer: per offer, a few weights on the kind of finding and its flags, never a name, number or amount.
- What a command saves is saved whole or not at all.
- A newer file proves only what it says. An invoice marked paid can be recorded as paid, once a person
  names the sha256 of what they read. One with nothing owed, or missing from the list, is left to a person.
- The learned layer reports only until it has 20 positive and 50 negative outcomes, and then may
  only add doubt.

Each rule, the code that enforces it and its test: [foundation/GOVERNANCE.md](foundation/GOVERNANCE.md).

## Tests

```bash
cd projects/revenue-proof-os
python -m pytest -q        # 299 tests, including golden parity with the published browser tools
python -m flake8 .         # max line length 120
```

`make test-revenue-os` runs both from the repository root.

## Layout

```
revenue_os/
  engine.py        the RHNS engagement cycle: perceive, navigate, decide, check, deliberate, act, reflect
  backup.py        backup, check and restore
  forget.py        delete what is held on a client
  daily.py         today: what needs the founder, across every client
  intake.py        what a client's file is, and which offers can read it
  progress.py      what a newer file shows about earlier findings
  payments.py      match a payment provider's export to fees and outcomes
  web.py           the pages of the local web view, and who may ask for them
  serve.py         its server: the only network code, listening on this device only
  publish.py       public use: the client's permission and a second person's review
  cli.py           the revenue-os command
  offers/          the four offer engines (the lien calendar and lead-list preview are parity-tested)
  rhns/            store, knowledge graph, learner, search, procedural memory, episodes, deliberation
  approvals.py     approval queue and hash-chained audit log
  outcomes.py      engagement ledger, outcomes, retention, evidence memorandum
  standards.py     claims and outreach rules
  render.py        client deliverables (Markdown, HTML, CSV) and the founder brief
examples/          synthetic client files
foundation/        the business foundation: strategy, offers, governance
docs/              architecture and operating procedures
tests/             unit, parity and end-to-end tests
```
