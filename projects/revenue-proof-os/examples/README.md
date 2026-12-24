# Examples

Synthetic client files, one per offer. Every phone number is a 555-01xx number, every address is
@example.com, and every company is made up. They exist to show and test the software, not to
describe any real business.

The files are dated around the turn of 2027. Run them "as of" January 7, 2027, 9:00 in Texas, so
the results match the ones below and the tests in `tests/test_engine.py`:

```bash
cd projects/revenue-proof-os
export REVENUE_OS_HOME=/tmp/revenue-os-demo
NOW=2027-01-07T15:00:00Z
```

## Missed-call list (`missed-calls/call-log.csv`)

A RingCentral-style call log, December 28, 2026 to January 6, 2027.

```bash
python -m revenue_os run missed_calls examples/missed-calls/call-log.csv --client "Example Electric LLC" --now $NOW
```

Expected: 4 numbers with no call back in the log (RECOVER_NOW; the number that called three times
and left a voicemail is first), 1 to check because two calls share a minute (NEEDS_HUMAN), 2
called back, 1 hidden number, 1 unreadable row (a number exported as `8.17555E+09`). The delivery
proposal is pending. The $97 payment request is blocked until a payment link is set with
`revenue-os settings --payment-link-missed-calls https://...`.

## Lead Follow-Up Review (`lead-review/leads.csv`)

Twelve leads from one source; one has the impossible date "Jan 32 2027".

```bash
python -m revenue_os run lead_review examples/lead-review/leads.csv --client "Example Realty" --now $NOW \
  --stale-after-days 3 --response-target-minutes 15
```

Expected: 5 RECOVER_NOW, 1 NEEDS_HUMAN (the unreadable date), 3 WATCH. The one-page count shows 10
of 12 leads with an owner and a first-response median of 8.5 minutes.

## Texas lien notice dates (`lien-notices/ar-aging-detail.csv`)

A QuickBooks A/R Aging Detail report for "Example Electric LLC", a subcontractor on three jobs.

```bash
# Without the scope confirmation, every job waits for a person and the delivery is blocked:
python -m revenue_os run lien_notices examples/lien-notices/ar-aging-detail.csv --client "Example Electric LLC" --now $NOW
# After the client confirms private commercial jobs with no payment bond, hired by a contractor, prime contract 2022 or later:
python -m revenue_os run lien_notices examples/lien-notices/ar-aging-detail.csv --client "Example Electric LLC" --now $NOW \
  --scope-confirmed
```

Expected with the confirmation: Elm St Retail and Warehouse 9 must be mailed by January 15, 2027
(RECOVER_NOW, with notice drafts), Pecan Plaza by March 15, 2027 (WATCH), and the September 2026
invoice on Warehouse 9 is past its date (NEEDS_HUMAN: ask an attorney). The second run supersedes
the blocked proposal from the first.

## Get-Paid chase list (`receivables/open-invoices.csv`)

The same jobs as open invoices with due dates and retainage. One invoice has no due date or terms.

```bash
python -m revenue_os run receivables examples/receivables/open-invoices.csv --client "Example Electric LLC" --now $NOW
```

Expected: 5 RECOVER_NOW and 2 NEEDS_HUMAN: invoice 1017 at 96 days late would get a final notice,
which a person decides; invoice 1050 has Net 30 assumed.

Run it after the lien example and the founder brief links the two offers for the same client:
invoices 1031, 1044 and 1029 to the January 15 lien mail-by date for their job, and 1050 and 1053
to March 15, so chasing the invoice and mailing the notice are one conversation. Invoice 1017 is
September work whose own notice date passed on December 15, so the brief says the January notice
leaves it out; its retainage is flagged as following separate retainage notice rules, which
neither tool works out.

## Two weeks later (`receivables/open-invoices-later.csv`)

The same client's newer invoice list, matched to the chase list above.

```bash
python -m revenue_os progress examples/receivables/open-invoices-later.csv --client "Example Electric LLC" \
  --now 2027-01-20T15:00:00Z
```

Expected: 1031 marked paid ($2,862.00, the amount due when the list was made) and 1050 written off, both
offered for recording. 1029 has nothing owed but no word why, 1044 is down to $1,780.00, 1017 and its
retainage are still open, and 1053 is not in the newer file. Those are left to a person.

## Then

```bash
python -m revenue_os today --now $NOW
python -m revenue_os queue list
python -m revenue_os status
open $REVENUE_OS_HOME/queue.html     # or xdg-open
```
