# Governance

The rules Garcar Enterprise runs by. For each rule, this document names the code that enforces it
and the test that proves it. Where people enforce a rule and software can't, it says so, and the
procedure is in [docs/OPERATIONS.md](../docs/OPERATIONS.md).

Code references are to `projects/revenue-proof-os/revenue_os/`. Tests are in `tests/`, and all of
them run in CI on every push.

## The revenue contract

The monorepo's revenue contract ([GARCAR_REVENUE_SYSTEM.md](../GARCAR_REVENUE_SYSTEM.md)) sets
four rules. This is how each one is held:

| Contract rule | How it is held |
|---|---|
| External outbound: approval required | The software has no way to send anything: it connects to nothing, and has no mail or process code. Every outward step is a proposal a person approves by the content's sha256, then carries out |
| Payment creation: explicit request required | The software creates no payments. The $97 request is a COMMERCIAL proposal a person approves and sends. The payment link is a runtime setting |
| Claims require evidence | Claims rules on every generated message, evidence gates in the memorandum, and `revenue-os check` for messages a person writes |
| No test payments, fabricated metrics or customers, bulk spam, or secrets in source control | No payment code. The examples are synthetic. The memorandum states nothing without evidence. Prospecting is capped at 20 a day. The payment link and `secret.key` live only in the workspace |

## 1. What the software may do

| Rule | Code | Tests |
|---|---|---|
| The software may only observe, analyze and draft. Internal writes, external writes, commercial steps and money need a person; prohibited actions are refused | `standards.py` `ActionClass`; `approvals.py` `ApprovalQueue.propose` refuses classes the software may do itself, and blocks prohibited ones | `test_governance.py::test_action_classes`, `test_blocked_prohibited_and_expired` |
| The software has no way to send, call, text, charge or file. It imports only an allow-list of standard-library modules, none that can connect out, send mail or start a process. One file, `serve.py`, may listen for a browser on this device | Whole package | `test_governance.py::test_the_software_has_no_way_to_send` |
| The web view listens on this device only (127.0.0.1), and answers only a request that holds its key, names this device and, for a form, comes from its own page. No link can approve or record anything | `serve.py` `HOST`; `web.py` `App.refuse` | `test_web.py::test_it_listens_on_this_device_only_and_answers`, `test_only_the_holder_of_the_key_gets_in`, `test_a_site_that_points_its_name_here_is_refused`, `test_a_form_from_anywhere_else_is_refused` |
| No page runs a script or loads anything, whatever a client's file or name holds | `web.py` `PAGE_POLICY`, `FILE_POLICY`; `render.py` `esc` | `test_web.py::test_no_page_can_run_or_load_anything` |

## 2. Approval

| Rule | Code | Tests |
|---|---|---|
| An approval names the sha256 of the exact content read. Different content needs a new approval | `approvals.py` `payload_hash`, `ApprovalQueue.approve` | `test_governance.py::test_approval_is_bound_to_the_exact_content`; `test_engine.py::test_approval_is_bound_to_the_content_read`; `test_cli_round_trip` (a wrong hash exits 2) |
| The files on disk must still be the ones the proposal names. A changed or deleted file is refused, from the command line and the web view | `engine.py` `approve`, `deliverable` | `test_web.py::test_a_file_changed_after_it_was_drafted_is_never_approved_or_shown`, `test_only_a_proposals_own_files_are_served` |
| Every approval, rejection and "I sent it" carries a person's name | `ApprovalQueue._require` | `test_web.py::test_rejecting_from_the_browser`, `test_a_whole_job_from_the_browser` |
| Nothing is approved while the audit log is broken | `engine.py` `approve` | `test_web.py::test_nothing_is_approved_on_a_broken_audit_log` |
| A proposal with a violation is blocked and can't be approved. Fixing it means a new run | `ApprovalQueue.propose`, `_require` | `test_governance.py::test_blocked_prohibited_and_expired`; `test_engine.py::test_blocked_proposal_cannot_be_approved` |
| A proposal, or an approval not acted on, expires after 7 days, or when its files are deleted. A person can still report a send made while the approval held, and the log says it was reported late | `ApprovalQueue._require`, `expire`, `executed`; `engine.py` `purge` | `test_governance.py::test_blocked_prohibited_and_expired`; `test_edge_cases.py::test_an_approved_message_runs_out_too`, `test_an_approval_runs_out_with_its_files_and_a_send_can_still_be_reported`, `test_a_proposal_nobody_approved_cannot_be_reported_as_sent` |
| Two commands at once can't both decide on a proposal | `ApprovalQueue._set` | `test_edge_cases.py::test_two_commands_at_once_cannot_both_decide` |
| A rerun with different content supersedes the open proposal of the same kind, an approval not acted on included: its files have been replaced. A rerun with the same content adds nothing | `engine.py` `_propose`; `ApprovalQueue.supersede` | `test_engine.py::test_lien_scope_gate_and_supersede`; `test_edge_cases.py::test_a_rerun_that_changes_the_files_ends_the_approval_of_the_old_ones` |
| The software never carries out an approved action. A person does, then records it with `executed` | `ApprovalQueue.executed`; `engine.py` `mark_executed` | `test_engine.py::test_approval_is_bound_to_the_content_read`, `test_cli_round_trip` |
| The first-pass approval rate is measured, not estimated | `engine.py` `first_pass`, shown by `status` | `test_engine.py::test_first_pass_approvals_are_counted` |

## 3. Claims and outreach

The claims rules are in `standards.py` `RULES` and `check_claims`. They apply in three places:

- **Generated messages.** Every cover note and payment request is checked at every run, in
  `engine.py` `_proposals`. A violation blocks the proposal.
- **Fixed templates.** The five chase messages, the missed-call caveats, and the lien disclaimer
  and scope are held to the rules by a test.
- **Messages a person writes.** `revenue-os check` applies the same rules (`engine.py`
  `check_message`).

| Rule | Tests |
|---|---|
| No guarantees, promises of results, accusations, invented urgency, testimonials, legal conclusions or threats. A caveat excuses only its own statement: "No upfront fee; we guarantee results" is refused, and so is a claim after an honest caveat | `test_governance.py::test_each_claim_rule_fires`, `test_honest_caveats_pass`; `test_edge_cases.py::test_a_no_about_something_else_excuses_nothing`, `test_an_honest_caveat_still_passes`, `test_a_later_earnings_figure_is_found` |
| No ROI figure without a direct cost above zero, and none below attribution tier 2 | `test_governance.py::test_each_claim_rule_fires`, `test_roi_needs_a_cost_and_attribution_tier_2` |
| No profit figure without margin evidence. No causal language ("incremental") below attribution tier 2. No "verified" without verified evidence. No public claim without the client's permission and a reviewer's approval | `test_governance.py::test_each_claim_rule_fires`, `test_evidence_unlocks_claims` |
| No unfilled placeholder in anything about to be sent. A payment request stays blocked until a payment link is set | `standards.py` `unfilled`; `test_governance.py::test_outreach_integrity`; `test_engine.py::test_missed_calls_example` |
| Every generated cover note passes the rules, in all twelve variants | `test_engine.py::test_cover_notes_pass_the_outreach_rules` |
| Every fixed template passes the rules | `test_engine.py::test_every_static_text_passes_the_claims_rules` |
| Prospecting names the sender, offers a plain way to decline, and quotes no earnings or recovery figure. It never goes to someone who opted out or bounced. At most 20 different messages pass a day, counted from the audit log | `standards.py` `check_outreach`; `engine.py` `check_message`. Tests: `test_governance.py::test_outreach_integrity`; `test_engine.py::test_prospecting_messages_are_checked_and_limited_per_day` |

**Why ROI needs tier 2.** ROI says the program caused the return. Below attribution tier 2,
revenue is only recorded on records the program touched; nothing compares it with a documented
baseline. So below tier 2:

- the memorandum states net contribution, when cost and margin evidence exist;
- it refuses an ROI figure;
- the claims rules refuse ROI language in any message.

## 4. Evidence and the memorandum

| Rule | Code | Tests |
|---|---|---|
| Every finding cites the file and row it came from | `evidence.py` `SourceRef`; each offer engine | `test_missed_calls.py::test_findings_point_at_the_rows_and_never_claim_more_than_the_log`; `test_lien_parity.py::test_every_invoice_points_back_to_its_row`; `test_lead_review.py::test_lines_point_at_the_physical_file_lines` |
| An outcome needs a reference to where it is recorded. Paid or recovered needs an amount. Reconciled or verified revenue must name a payment record. One outcome of a kind per finding, and money once: "paid" and "recovered" can't both be recorded on it. An amount is a finite number | `outcomes.py` `Ledger.record`, `set_terms` | `test_governance.py::test_outcomes_and_the_memorandum`; `test_engine.py::test_learner_trains_once_per_finding`; `test_edge_cases.py::test_one_receipt_is_never_counted_twice`, `test_an_amount_is_a_number` |
| A run, an outcome, a send, a change of terms and a payment match are saved whole, with their audit entry, or not at all | `rhns/store.py` `Database.together` | `test_edge_cases.py::test_a_run_that_fails_later_saves_nothing_it_decided`, `test_an_outcome_is_saved_whole_or_not_at_all`, `test_a_send_and_its_delivery_date_are_saved_together`, `test_terms_and_their_audit_entry_are_saved_together` |
| An outcome is remembered about the invoice, job, caller or lead it was recorded on, not the customer's others | `engine.py` `own_subjects` | `test_edge_cases.py::test_what_happened_to_one_invoice_says_nothing_about_the_customers_others`, `test_two_leads_with_no_name_are_not_one_person` |
| Gross profit needs a margin with evidence. Net contribution and ROI need a direct cost above zero. ROI also needs attribution tier 2. "Verified" needs every revenue outcome verified | `Ledger.memorandum` | `test_governance.py::test_outcomes_and_the_memorandum` |
| Public use needs the client's written permission and a second person's review. The reviewer can't have worked on the engagement, and the review covers the exact memorandum read: a changed figure cancels it | `publish.py` `memo`, `permit`, `review`; `cli.py` `cmd_memo` | `test_publish.py::test_it_takes_permission_and_a_second_person`, `test_anyone_who_worked_on_it_cannot_review_it`, `test_a_changed_figure_cancels_the_review`; `test_engine.py::test_cli_round_trip` (`memo --public` exits 3) |
| A payment proves a fee or an outcome only when the amount is exact, the date fits and the match is the only one, or a person picks it. Failed, refunded and foreign-currency payments never match, and one payment is never used twice | `payments.py` `payments`, `_read` | `test_payments.py::test_money_that_did_not_arrive_never_matches`, `test_another_amount_or_date_never_matches`, `test_when_two_could_fit_a_person_picks`, `test_a_payment_settles_one_record_across_files` |
| Payment matches are recorded only by a named person who gives the sha256 of what they read. The payer is never kept | `payments.py` `reconcile` | `test_payments.py::test_our_fee_is_found_and_recorded`, `test_no_payer_is_kept_and_forgetting_covers_payments` |
| A newer file proves only what it states. Paid or written off in the client's own list can be recorded, and an amount only when the row's own figures cover what was owed; paid with less or no amount, nothing owed, a lower balance or a missing invoice is left to a person. A call back is never recorded as a booked job | `progress.py` `_invoice`, `_unproven`, `_calls`, `progress` | `test_progress.py::test_each_invoice_says_only_what_the_newer_list_shows`, `test_invoice_rows`, `test_paid_states_an_amount_only_when_the_row_shows_one`, `test_an_invoice_and_its_retainage_share_what_the_row_shows`, `test_a_newer_call_log` |
| Outcomes from a file are recorded only by a named person who gives the sha256 of what they read. The same invoice is never counted twice | `progress.py` `record`, `_earlier` | `test_progress.py::test_outcomes_are_recorded_only_as_read_and_only_once`, `test_an_invoice_recorded_from_an_older_list_is_not_counted_twice` |
| Assumptions are stated, never hidden: Net 30 assumed, a work month taken from an invoice date, a status read from call length | Offer engines; `engine.py` `_checks` | `test_engine.py::test_receivables_example`; `test_missed_calls.py::test_status_read_from_duration_is_marked` |
| A list never claims more than it shows: "no call back in this log", "cannot tell from this list". A blank or unfamiliar status is unknown, not closed. "Every call was returned" is said only when the log shows it. An invoice with no job named is reported, not called past its date. A gap is filled only when the newer list fills it | `offers/missed_calls.py`, `offers/lead_review.py` | `test_missed_calls.py::test_findings_point_at_the_rows_and_never_claim_more_than_the_log`; `test_lead_review.py::test_review_marks_only_what_the_list_shows`, `test_no_age_or_speed_flags_without_the_teams_own_numbers`; `test_edge_cases.py::test_a_blank_or_unfamiliar_status_is_unknown_not_closed`, `test_every_call_was_returned_is_said_only_when_the_log_shows_it`, `test_invoices_with_no_job_named_are_reported_not_called_past_the_window`, `test_a_gap_is_filled_only_when_the_newer_list_fills_it` |

## 5. Client data

| Rule | Code | Tests |
|---|---|---|
| Raw client files and deliverables are deleted within 7 days of receipt: they are kept 6, so a purge once a day is enough. The clock is on record before the file is copied. Neither delivery nor running the file again extends it, and a file past it can't be run | `outcomes.py` `KEPT_DAYS`, `Ledger.received`, `Ledger.purge`; `engine.py` `purge` (every `run`, `today` and `backup` purges first) | `test_engine.py::test_a_purge_once_a_day_deletes_within_the_seven_days_promised`, `test_edge_cases.py::test_running_a_file_again_never_keeps_it_longer`, `test_a_run_that_fails_leaves_no_client_file_without_a_deletion_date`, `test_a_deleted_engagement_is_not_rebuilt_by_an_old_clock`, `test_today.py::test_opening_the_list_deletes_files_past_retention`, `test_approval_is_bound_to_the_content_read` |
| The purge deletes only inside the workspace's engagements folder | `Ledger.purge` | `test_governance.py::test_purge_deletes_only_inside_the_engagements_folder` |
| Nothing outside the engagement folders holds a client's rows: `intake` stores nothing, `progress` keeps no copy of the newer file, `today.html` holds clients, counts and commands only, and a file added in the web view is deleted from disk as soon as it is read | `intake.py` `look`; `progress.py`; `web.py` `App.with_file`; `daily.py` | `test_web.py::test_looking_at_a_file_leaves_nothing_on_disk`, `test_a_crash_leaves_no_upload_behind`; `test_intake.py::test_each_example_is_recognized_and_nothing_is_stored`; `test_progress.py::test_it_works_after_the_raw_files_are_deleted_and_keeps_no_copy`; `test_today.py::test_the_page_never_holds_a_clients_rows` |
| Memory holds keyed pseudonyms (HMAC-SHA256 with the workspace key), never raw phone numbers, names or companies | `rhns/store.py` `pseudonym`; `engine.py` `Workspace.pseudo` | `test_engine.py::test_no_raw_customer_identifiers_in_memory` |
| Memory is per client: one client's records never inform another's, the learned layer included | The client is part of every pseudonym, and of every model's name (`engine.py` `Workspace.model_name`) | `test_engine.py::test_memory_is_per_client`, `test_the_learned_layer_only_adds_doubt_once_mature`, `test_same_client_is_remembered_next_week` |
| A client can ask to be forgotten. Their files, findings, outcomes, memory and proposal texts are deleted, in the backups too, and other clients' records are untouched. It needs the client's name typed again and a named person | `forget.py` `forget`; `rhns/store.py` `connect` (`secure_delete`) | `test_backup_forget.py::test_forgetting_a_client_leaves_no_trace_of_them`, `test_forgetting_needs_the_name_again_and_a_person` |
| Backups never hold client files or deliverables, so they can't outlive the promise. A backup counts only once its copy has been opened and checked, and a restore never overwrites a workspace | `backup.py` `backup`, `check`, `restore` | `test_backup_forget.py::test_a_backup_holds_no_client_files_and_is_owner_only`, `test_a_damaged_backup_is_refused`, `test_restore_never_overwrites_a_workspace`, `test_a_backup_restores_to_the_same_workspace` |
| The workspace, its key and everything written in it are owner-only, also in a folder that was open before | `engine.py` `Workspace`, `run`; `rhns/store.py` `private`, `workspace_secret`; `cli.py` `main` | `test_engine.py::test_the_workspace_is_owner_only`; `test_edge_cases.py::test_an_open_folder_used_as_the_workspace_keeps_client_rows_private`, `test_every_file_a_command_writes_is_for_its_owner_only` |
| The workspace key is made once. If it goes missing from a workspace with records, the software stops | `rhns/store.py` `workspace_secret` | `test_edge_cases.py::test_a_missing_key_is_never_replaced_once_there_are_records`, `test_two_commands_starting_together_share_one_key` |
| The payment link is a runtime setting, a single https address, and never in source | `engine.py` `Workspace.set_setting` | `test_engine.py::test_payment_link_setting`, `test_cli_round_trip` |
| The message check stores only the message's sha256 and the rule names, never the text or the recipient | `engine.py` `check_message` | `test_engine.py::test_prospecting_messages_are_checked_and_limited_per_day` |

## 6. Decisions and the learned layer

| Rule | Code | Tests |
|---|---|---|
| Decisions come from explicit per-offer rules, and every decision lists the rules that made it | `engine.py` `base_decision`, `decide` | `test_engine.py::test_missed_calls_example`, `test_lead_review_example`, `test_lien_scope_gate_and_supersede`, `test_receivables_example` |
| A subject the client marked spam or not a job is skipped next time | `engine.py` `decide` (memory) | `test_engine.py::test_spam_outcome_skips_the_subject_next_time` |
| The learned layer changes nothing until it has 20 positive and 50 negative outcomes. After that it can only move a RECOVER_NOW to a person. It never raises a finding | `rhns/learner.py` `OnlineLogit.mature`; `engine.py` `Inquiry._estimate`, `decide` | `test_engine.py::test_the_learned_layer_only_adds_doubt_once_mature` |
| Each finding trains the learned layer once, on its first final outcome | `rhns/learner.py` `ModelStore.claim`; `engine.py` `record_outcome` | `test_engine.py::test_learner_trains_once_per_finding` |
| Every decision carries its checks and its main doubt, so a person sees why | `engine.py` `_checks`; `rhns/deliberation.py` | `test_engine.py::test_receivables_example`, `test_lien_scope_gate_and_supersede` |

## 7. Lien work and the legal line

| Rule | Code | Tests |
|---|---|---|
| The dates match the published tool exactly | `offers/lien_notices.py` | `test_lien_parity.py` (every test) |
| Delivery is blocked until the client confirms the scope: private commercial work with no payment bond, hired by a contractor, prime contract signed in 2022 or later | `engine.py` `_proposals`, `base_decision` | `test_engine.py::test_lien_scope_gate_and_supersede` |
| A date that has passed is never guessed around. It goes to a person with "ask a construction attorney" | `engine.py` `base_decision`, `_checks`, `decide` | `test_engine.py::test_lien_scope_gate_and_supersede`, `test_receivables_links_to_lien_deadline_for_the_same_job` |
| Retainage is flagged as having its own notice rules | `engine.py` `decide` | `test_engine.py::test_receivables_links_to_lien_deadline_for_the_same_job` |
| No legal conclusions in any text | `standards.py` `legal_conclusion` rule | `test_governance.py::test_each_claim_rule_fires` |

## 8. Inputs and outputs

| Rule | Code | Tests |
|---|---|---|
| A client file over 10 MB is refused. A run with an unknown offer, a missing file, no client name or an unknown time zone is refused | `tables.py`; `engine.py` `read_text`, `run` | `test_engine.py::test_a_file_over_ten_megabytes_is_refused`, `test_bad_runs_are_refused` |
| A spreadsheet cell, a heading included, can't start a formula | `render.py` `_safe_cell`, `to_csv` | `test_engine.py::test_csv_cells_cannot_start_a_formula`; `test_edge_cases.py::test_a_clients_own_heading_cannot_become_a_formula` |
| Client text is escaped in every HTML deliverable | `render.py` `esc` | `test_engine.py::test_html_escapes_client_text` |
| A file without the columns an offer needs is refused, not guessed at | Offer engines | `test_missed_calls.py::test_a_log_without_the_needed_columns_is_refused`; `test_receivables.py::test_a_list_without_invoice_columns_is_refused` |
| The lead review covers 50 records unless a person chooses which. "The most recent" needs dates that can be read | `offers/lead_review.py` `review` | `test_lead_review.py::test_scope_is_fifty_records_unless_a_person_chooses`; `test_edge_cases.py::test_the_most_recent_need_dates_to_be_told` |

## 9. The audit chain

| Rule | Code | Tests |
|---|---|---|
| These go into a hash-chained, append-only log: every proposal, approval, rejection, execution, outcome, change of terms and message check | `approvals.py` `AuditLog` | `test_governance.py::test_the_audit_chain_detects_tampering` |
| A broken chain stops work: `audit` and `backup` exit 4, and no older backup is dropped | `cli.py` `cmd_audit`; `backup.py` `backup` | `test_governance.py::test_the_audit_chain_detects_tampering`; `test_backup_forget.py::test_a_broken_audit_log_keeps_every_older_backup` |
| Entries can't be removed, so the software never writes a client's name into one | `approvals.py` `ApprovalQueue.propose` | `test_backup_forget.py::test_the_audit_log_never_names_a_client` |

## 10. What people enforce

Software can't hold these. The founder does, by the procedures in
[docs/OPERATIONS.md](../docs/OPERATIONS.md).

- **Sending.** A person sends every approved message from their own account, and marks it
  executed.
- **Copies outside the workspace.** The purge covers the workspace only. The client's file in
  email, transfers, downloads and screenshots, and delivered files in sent mail, are deleted on the
  within the same 7 days by hand.
- **Scope confirmations.** The written confirmation for lien work is collected before
  `--scope-confirmed` is used.
- **Opt-outs.** The software keeps no list of prospects. The founder keeps a do-not-contact list
  and passes `--opted-out` or `--bounced` to `check`.
- **The second reviewer.** `review` refuses anyone the audit log shows working on the engagement. The
  software can't tell who is typing a name, so the second person types their own. Until there is a
  second person, nothing is published as a case study.
- **Self-serve buyers.** Never ask them for their invoices; the lien tool promises they stay in the
  browser.
- **Backups.** `revenue-os backup` is scheduled daily, its folder is as private as the workspace, and a
  restore is tested once a month.
- **Forgetting.** `forget` covers the workspace and the backups it can reach. The founder deletes every
  other copy, and never types a client's name into an approval note.
- **Offer pages.** The published pages and this repository must agree. When an offer changes, the
  page, [OFFERS.md](OFFERS.md) and the code change together.

## Changing a rule

A rule changes in one commit, with three parts:

- the code;
- a test that fails without the change;
- the matching line in this document.

The claims rules are never loosened to let a particular message pass. Rewrite the message instead.
A rule that outcomes contradict (`revenue-os status`, "rules to review") is looked at with its
evidence before anything changes.
