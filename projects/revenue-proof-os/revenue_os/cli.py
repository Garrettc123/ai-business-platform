"""revenue-os: the founder's command line.

Nothing here sends, calls, texts, charges or files anything. `run` drafts deliverables and
proposals; a person reads a proposal with `queue show`, approves it by the hash of its exact
content, carries it out themselves, and records that with `queue executed`.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from . import publish
from .approvals import ApprovalError, now_utc
from .backup import KEEP, backup, restore
from .daily import today, today_text
from .engine import (DECISIONS, DEFAULT_HOME, OFFERS, SETTINGS, RunError, Workspace, approve, check_message,
                     default_home, findings, mark_executed, purge, record_outcome, run, set_terms, shell_word, status,
                     with_home, write_queue_page)
from .evidence import Level
from .forget import about, forget
from .intake import look, run_all
from .outcomes import OUTCOMES, OutcomeError, memorandum_text
from .payments import payments, payments_text, reconcile
from .progress import progress, progress_text, record
from .rhns.graph import ts


def parse_now(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        t = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        raise argparse.ArgumentTypeError("--now must be an ISO time like 2026-12-16T15:00:00Z") from None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def add_file_options(r):
    """The options every command that reads a client's file shares."""
    r.add_argument("--client", required=True, help="the client's business name")
    r.add_argument("--tz", default="America/Chicago", help="the client's time zone (default America/Chicago)")
    r.add_argument("--now", type=parse_now, help="run as of this time (ISO 8601); default now")


def add_offer_options(r):
    r.add_argument("--scope-confirmed", action="store_true",
                   help="lien notices: the client confirmed private commercial jobs with no payment bond, hired by a "
                        "contractor, prime contract 2022 or later")
    r.add_argument("--stale-after-days", type=float, help="lead review: the team's own limit for an open lead")
    r.add_argument("--response-target-minutes", type=float, help="lead review: the team's own response target")
    r.add_argument("--most-recent", action="store_true", help="lead review: over 50 records, review the 50 newest")
    r.add_argument("--assign-within-minutes", type=float, help="lead review rules: assignment time the team chose")
    r.add_argument("--backup", help="lead review rules: who steps in")
    r.add_argument("--review-cadence", help="lead review rules: e.g. 'every Monday'")
    r.add_argument("--budget", type=int, default=20000, help="evidence-search step budget")


def offer_options(args) -> dict:
    return {"scope_confirmed": args.scope_confirmed, "stale_after_days": args.stale_after_days,
            "response_target_minutes": args.response_target_minutes,
            "select": "most_recent" if args.most_recent else None,
            "assign_within_minutes": args.assign_within_minutes, "backup": args.backup,
            "review_cadence": args.review_cadence, "budget": args.budget}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="revenue-os", description="Garcar Revenue Proof OS: client files in; "
                                "deliverables, decisions and approval proposals out. It never sends anything.")
    p.add_argument("--home", help="workspace folder (default: $REVENUE_OS_HOME or %s)" % DEFAULT_HOME)
    p.add_argument("--json", action="store_true", help="print JSON")
    p.add_argument("--version", action="version", version="revenue-os " + __version__)
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("run", help="run an engagement on a client's file")
    r.add_argument("offer", choices=sorted(OFFERS))
    r.add_argument("file")
    add_file_options(r)
    add_offer_options(r)

    td = sub.add_parser("today", help="what needs you now, across every client, most urgent first")
    td.add_argument("--tz", default="America/Chicago", help="your time zone (default America/Chicago)")
    td.add_argument("--now", type=parse_now)

    i = sub.add_parser("intake", help="see what a client's file is and what each offer would show; stores nothing")
    i.add_argument("file")
    add_file_options(i)
    add_offer_options(i)
    i.add_argument("--run", action="store_true", help="then run every offer that fits")

    g = sub.add_parser("progress", help="see what a client's newer file shows about earlier findings")
    g.add_argument("file")
    add_file_options(g)
    g.add_argument("--record", metavar="SHA256", help="record the outcomes you read, named by the sha256 shown")
    g.add_argument("--by", help="who is recording them")

    y = sub.add_parser("payments", help="match a payment provider's export to fees we asked for, or to a client's "
                                        "recorded outcomes")
    y.add_argument("file")
    y.add_argument("--client", help="the export is this client's own: match it to their paid outcomes. Without it, "
                                    "the export is ours: match it to payments we asked for")
    y.add_argument("--pick", action="append", default=[], metavar="RECORD=PAYMENT_ID",
                   help="when more than one payment fits, say which")
    y.add_argument("--record", metavar="SHA256", help="record the matches you read, named by the sha256 shown")
    y.add_argument("--by", default="", help="who is recording them")
    y.add_argument("--tz", default="America/Chicago")
    y.add_argument("--now", type=parse_now)

    f = sub.add_parser("findings", help="list an engagement's findings and decisions")
    f.add_argument("engagement")
    f.add_argument("--decision", choices=DECISIONS)

    q = sub.add_parser("queue", help="the approval queue")
    qs = q.add_subparsers(dest="queue_command")
    ql = qs.add_parser("list")
    ql.add_argument("--status")
    ql.add_argument("--engagement")
    qshow = qs.add_parser("show")
    qshow.add_argument("id")
    qa = qs.add_parser("approve", help="approve the exact content you read with `queue show`")
    qa.add_argument("id")
    qa.add_argument("--by", required=True)
    qa.add_argument("--sha256", required=True, help="the payload sha256 shown by `queue show`")
    qa.add_argument("--note", default="")
    for name, text in (("reject", "reject a proposal"), ("executed", "record that you carried out an approved one")):
        qx = qs.add_parser(name, help=text)
        qx.add_argument("id")
        qx.add_argument("--by", required=True)
        qx.add_argument("--note", default="")

    o = sub.add_parser("outcome", help="record what happened after acting on a finding")
    o.add_argument("engagement")
    o.add_argument("finding")
    o.add_argument("outcome", choices=sorted(OUTCOMES))
    o.add_argument("--by", required=True)
    o.add_argument("--evidence", required=True, help="where it is recorded: a payment ID, an invoice, call notes")
    o.add_argument("--amount", type=float)
    o.add_argument("--level", default="observed", choices=[lv.label for lv in Level])
    o.add_argument("--note", default="")
    o.add_argument("--now", type=parse_now)

    t = sub.add_parser("terms", help="set an engagement's fee, cost, margin and attribution")
    t.add_argument("engagement")
    t.add_argument("--fee", type=float)
    t.add_argument("--direct-cost", type=float)
    t.add_argument("--margin", type=float, help="a fraction, e.g. 0.35")
    t.add_argument("--margin-evidence")
    t.add_argument("--attribution-tier", type=int, choices=(0, 1, 2, 3))
    t.add_argument("--by", default="founder", help="who is setting them")

    pm = sub.add_parser("permission", help="record, or withdraw, a client's written permission for public use")
    pm.add_argument("engagement")
    pm.add_argument("--evidence", default="", help='where the client wrote it, e.g. "client email 2027-01-20"')
    pm.add_argument("--withdraw", action="store_true", help="the client took it back; the review goes with it")
    pm.add_argument("--by", required=True)
    rv = sub.add_parser("review", help="a second person approves a memorandum for public use")
    rv.add_argument("engagement")
    rv.add_argument("--sha256", required=True, help="the memorandum's sha256, as `memo` shows it")
    rv.add_argument("--by", required=True, help="the reviewer; not someone who worked on the engagement")

    m = sub.add_parser("memo", help="the Profit and ROI Evidence Memorandum")
    m.add_argument("engagement")
    m.add_argument("--public", action="store_true", help="refuse unless public use is permitted")

    s = sub.add_parser("settings", help="show or change workspace settings")
    for key, text in SETTINGS.items():
        s.add_argument("--" + key.replace("_", "-"), help=text + " Empty to clear.")

    pg = sub.add_parser("purge", help="delete raw client files past retention, and expired memory")
    pg.add_argument("--now", type=parse_now)
    w = sub.add_parser("web", help="work from a browser on this device: read, approve, record, add files")
    w.add_argument("--port", type=int, default=8765)
    w.add_argument("--idle-minutes", type=float, default=30, help="stop after this long unused (default 30)")
    w.add_argument("--tz", default="America/Chicago")
    b = sub.add_parser("backup", help="purge, then copy the memory, ledger, queue and key, and check the copy; run it "
                                      "daily")
    b.add_argument("--to", metavar="FOLDER", help="where to put it (default: the backup_folder setting)")
    b.add_argument("--keep", type=int, default=KEEP, help="how many backups to keep there (default %d)" % KEEP)
    b.add_argument("--now", type=parse_now)
    rs = sub.add_parser("restore", help="rebuild a workspace from a backup, in the empty folder named by --home")
    rs.add_argument("backup")
    rs.add_argument("--now", type=parse_now)
    fg = sub.add_parser("forget", help="show what is held on a client; with --confirm, delete it")
    fg.add_argument("--client", required=True, help="the client's business name, as it was run")
    fg.add_argument("--confirm", metavar="NAME", help="the client's name again: delete what is held on them")
    fg.add_argument("--by", default="", help="who is doing this")
    fg.add_argument("--now", type=parse_now)
    c = sub.add_parser("check", help="check a message you wrote against the claims and outreach rules")
    c.add_argument("file", help="a text file holding the message")
    c.add_argument("--purpose", required=True, choices=("prospecting", "deliverable", "client_draft"),
                   help="prospecting: selling an offer; deliverable: work for a client; client_draft: a draft the "
                        "client sends to their own customer")
    c.add_argument("--opted-out", action="store_true", help="the recipient asked not to be contacted")
    c.add_argument("--bounced", action="store_true", help="the last message to this address bounced")
    c.add_argument("--tz", default="America/Chicago", help="the day the prospecting limit counts (default "
                                                           "America/Chicago)")
    c.add_argument("--now", type=parse_now)
    sub.add_parser("audit", help="verify the audit chain and list recent entries")
    sub.add_parser("status", help="workspace overview")
    return p


def home_of(args) -> Path:
    return Path(args.home).expanduser() if args.home else default_home()


def emit(args, data, text: str):
    print(json.dumps(data, indent=2, sort_keys=True, default=str) if args.json else with_home(home_of(args), text))


def as_run(args) -> str:
    """The time options of the command that was run, to print it again."""
    return ("" if args.tz == "America/Chicago" else " --tz %s" % shell_word(args.tz)) + (
        " --now %s" % ts(args.now) if args.now else "")


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    os.umask(0o077)  # every file this program writes is for its owner only
    try:
        if args.command == "restore":  # before anything opens, and so creates, a workspace there
            return cmd_restore(args)
        if args.command == "web":  # it opens the workspace once for each request
            return cmd_web(args)
        with Workspace(home_of(args)) as ws:
            return COMMANDS[args.command](ws, args)
    except (RunError, OutcomeError, ApprovalError, ValueError) as e:
        print("revenue-os: %s" % with_home(home_of(args), str(e)), file=sys.stderr)
        return 2


def cmd_web(args) -> int:
    from .serve import Server  # the only network code, loaded only when it is asked for
    try:
        server = Server(home_of(args), args.port, tz=args.tz)
    except (OSError, OverflowError) as e:
        raise RunError("Can't use port %d (%s). Try --port %d." % (args.port, e, args.port + 1)) from None
    print("Open this on this device:\n\n  %s\n\nThe address holds a key: don't share it. Only this device can reach "
          "it.\nIt stops after %g unused minutes, or with Ctrl+C." % (server.app.address, args.idle_minutes),
          flush=True)
    try:
        server.run(args.idle_minutes)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    print("Stopped.")
    return 0


def cmd_run(ws, args) -> int:
    report = run(ws, offer=args.offer, path=args.file, client=args.client, now=args.now, tz=args.tz,
                 options=offer_options(args))
    emit(args, report, run_text(report))
    return 0


def run_text(report: dict) -> str:
    lines = ["Engagement %s · %s for %s" % (report["engagement"], report["offer_name"], report["client"]),
             "Deliverables (for the client): %s/out/" % report["folder"]]
    lines += ["  " + name for name in report["deliverables"]]
    lines.append("Decisions: " + ", ".join("%s %d" % (k, v) for k, v in report["decision_counts"].items()))
    lines += ["Drift: " + d for d in report["drift"]]
    lines.append("Founder brief: %s/founder-brief.md" % report["folder"])
    lines.append("Waiting for you (nothing is sent until you approve it and do it yourself):")
    for p in report["proposals"]:
        lines.append("  %s %s · %s" % (p["id"], p["status"], p["title"]))
        lines += ["    blocked: " + v for v in p["violations"]]
    lines.append("Read one with: revenue-os queue show <id>")
    return "\n".join(lines)


def cmd_today(ws, args) -> int:
    result = today(ws, now=args.now, tz=args.tz)
    emit(args, result, today_text(result) + "\nAs a page: %s" % result["page"])
    return 0


def cmd_intake(ws, args) -> int:
    options = offer_options(args)
    seen = look(ws, path=args.file, client=args.client, now=args.now, tz=args.tz, options=options)
    if args.run:
        reports = run_all(ws, seen, path=args.file, now=args.now, tz=args.tz, options=options)
        emit(args, {**seen, "reports": reports}, "\n\n".join(run_text(r) for r in reports))
        return 0
    lines = ["%s for %s" % (seen["file"], seen["client"])]
    for item in seen["fits"]:
        lines.append("Fits the %s: %s" % (item["name"], item["needs"] or item["shows"]))
        if item["decisions"]:
            lines.append("  Decisions before memory: " + ", ".join(
                "%s %d" % (d, item["decisions"][d]) for d in DECISIONS if d in item["decisions"]))
        lines += ["  First: " + item["before"]] if item["before"] else []
        lines.append("  Run it: " + item["command"])
    lines += ["Not the %s: %s" % (o["name"], o["why"]) for o in seen["others"]]
    lines.append("Nothing was stored." + (" To run every offer that fits, add --run." if seen["fits"] else ""))
    emit(args, seen, "\n".join(lines))
    return 0 if seen["fits"] else 1


def cmd_progress(ws, args) -> int:
    if args.record and not (args.by or "").strip():
        raise RunError("Say who is recording these outcomes, with --by.")
    seen = progress(ws, path=args.file, client=args.client, now=args.now, tz=args.tz)
    if args.record:
        done = record(ws, seen, sha256=args.record, by=args.by, at=args.now)
        emit(args, {**seen, "recorded": done}, "Recorded %d outcome%s." % (len(done), "" if len(done) == 1 else "s"))
        return 0
    command = "revenue-os progress %s --client %s%s" % (
        shell_word(args.file), shell_word(seen["client"]), as_run(args))
    emit(args, seen, progress_text(seen, command))
    return 0


def cmd_payments(ws, args) -> int:
    if not all("=" in pick for pick in args.pick):
        raise RunError("Write each --pick as RECORD=PAYMENT_ID.")
    seen = payments(ws, path=args.file, client=args.client, picks=dict(p.split("=", 1) for p in args.pick),
                    now=args.now, tz=args.tz)
    if args.record:
        done = reconcile(ws, seen, sha256=args.record, by=args.by, at=args.now)
        emit(args, {**seen, "recorded": done}, "Recorded %d payment%s." % (len(done), "" if len(done) == 1 else "s"))
        return 0
    command = "revenue-os payments %s" % shell_word(args.file)
    command += " --client %s" % shell_word(seen["client"]) if seen["client"] else ""
    command += "".join(" --pick %s" % shell_word(p) for p in args.pick)
    command += as_run(args)
    emit(args, seen, payments_text(seen, command))
    return 0


def cmd_findings(ws, args) -> int:
    items = findings(ws, args.engagement)
    if args.decision:
        items = [d for d in items if d["decision"] == args.decision]
    lines = ["%-12s %-16s %s" % (d["decision"], d["key"], d["title"]) for d in items]
    emit(args, items, "\n".join(lines) or "No findings.")
    return 0


def cmd_queue(ws, args) -> int:
    action = args.queue_command or "list"
    if action == "list":
        items = ws.queue.list(getattr(args, "status", None), getattr(args, "engagement", None))
        emit(args, items, "\n".join("%s %-8s %-14s %s · %s" % (p["id"], p["status"], p["action_class"],
                                                               p["engagement"], p["title"]) for p in items)
             or "The queue is empty.")
        return 0
    if action == "show":
        p = ws.queue.get(args.id)
        lines = ["%s · %s · %s" % (p["id"], p["status"], p["title"]),
                 "Action: %s (needs: %s)" % (p["action_class"], "a person approves this exact content"),
                 "Engagement: %s · created %s · expires %s" % (p["engagement"], p["created_at"], p["expires_at"]),
                 "", p["payload"].get("summary", ""), "", "Message:", p["payload"].get("message", "")]
        files = p["payload"].get("files") or {}
        if files:
            lines += ["", "Files (in the engagement's out/ folder):"]
            lines += ["  %s  sha256 %s" % (n, h) for n, h in sorted(files.items())]
        if p["payload"].get("check_first"):
            lines += ["", "Check these findings first (revenue-os findings %s --decision NEEDS_HUMAN):"
                      % p["engagement"], "  " + " ".join(p["payload"]["check_first"])]
        if p["violations"]:
            lines += ["", "Blocked:"] + ["  " + v for v in p["violations"]]
        if p["status"] == "pending":
            lines += ["", "Payload sha256: %s" % p["payload_sha256"],
                      "To approve exactly this: revenue-os queue approve %s --by YOUR_NAME --sha256 %s"
                      % (p["id"], p["payload_sha256"])]
        emit(args, p, "\n".join(lines))
        return 0
    at = now_utc()
    if action == "approve":
        p = approve(ws, args.id, by=args.by, sha256=args.sha256, at=at, note=args.note)
        message = "Approved %s. Now do it yourself, then run: revenue-os queue executed %s --by %s" % (
            p["id"], p["id"], shell_word(args.by))
    elif action == "reject":
        p = ws.queue.reject(args.id, by=args.by, at=at, note=args.note)
        message = "Rejected %s." % p["id"]
    else:
        p = mark_executed(ws, args.id, by=args.by, note=args.note, at=at)
        message = "Recorded %s as done by %s." % (p["id"], args.by)
    write_queue_page(ws)
    emit(args, p, message)
    return 0


def cmd_outcome(ws, args) -> int:
    result = record_outcome(ws, engagement=args.engagement, finding_key=args.finding, outcome=args.outcome,
                            by=args.by, evidence=args.evidence, amount=args.amount, level=Level.parse(args.level),
                            note=args.note, at=args.now)
    emit(args, result, "Recorded %s for %s in %s%s." % (args.outcome, args.finding, args.engagement,
                                                        "; the learned layer was updated" if result["trained"]
                                                        else ""))
    return 0


def cmd_terms(ws, args) -> int:
    terms = {k: getattr(args, k) for k in ("fee", "direct_cost", "margin", "margin_evidence", "attribution_tier")
             if getattr(args, k) is not None}
    if not terms:
        raise ValueError("Give at least one term to set, e.g. --direct-cost 97.")
    e = set_terms(ws, args.engagement, by=args.by, **terms)
    emit(args, e, "Terms for %s: %s" % (args.engagement, ", ".join("%s=%s" % kv for kv in sorted(terms.items()))))
    return 0


def cmd_memo(ws, args) -> int:
    m = publish.memo(ws, args.engagement, public=args.public)
    if m["refused"]:
        print("revenue-os: public use refused: %s." % m["publish_blocked"], file=sys.stderr)
        return 3
    emit(args, m, memorandum_text(m))
    return 0


def cmd_permission(ws, args) -> int:
    if args.withdraw:
        m = publish.withdraw(ws, args.engagement, by=args.by)
        emit(args, m, "Permission withdrawn for %s. Take down anything already published." % args.engagement)
        return 0
    m = publish.permit(ws, args.engagement, evidence=args.evidence, by=args.by)
    emit(args, m, "Permission recorded for %s. Public use: %s." % (args.engagement,
                                                                   m["publish_blocked"] or "permitted"))
    return 0


def cmd_review(ws, args) -> int:
    m = publish.review(ws, args.engagement, sha256=args.sha256, by=args.by)
    emit(args, m, "Reviewed. Public use of this exact memorandum: %s." % (m["publish_blocked"] or "permitted"))
    return 0


def cmd_settings(ws, args) -> int:
    changed = {k: getattr(args, k) for k in SETTINGS if getattr(args, k) is not None}
    for key, value in changed.items():
        ws.set_setting(key, value)
    current = status(ws)["settings"]
    emit(args, current, "\n".join("%s: %s" % (k, v if v is not None else "(not set)") for k, v in current.items()))
    return 0


def cmd_purge(ws, args) -> int:
    result = purge(ws, args.now)
    emit(args, result, "Purged %d engagement folder(s); forgot %d expired fact(s); expired %d proposal(s)." % (
        len(result["engagements_purged"]), result["facts_forgotten"], result["proposals_expired"]))
    return 0


def cmd_backup(ws, args) -> int:
    done = backup(ws, to=args.to, keep=args.keep, at=args.now)
    lines = ["Backed up and checked: %s (%d audit entries)" % (done["path"], done["audit_entries"]),
             "It holds the memory, ledger, queue, audit log and key. Client files are not in it."]
    if done["removed"]:
        lines.append("Dropped %d older backup%s." % (len(done["removed"]), "" if len(done["removed"]) == 1 else "s"))
    if not done["audit_intact"]:
        lines.append("The audit log is broken at entry %s, so every older backup was kept. Compare them before "
                     "approving anything." % done["first_bad"])
    emit(args, done, "\n".join(lines))
    return 0 if done["audit_intact"] else 4


def cmd_restore(args) -> int:
    done = restore(home_of(args), args.backup, at=args.now)
    lines = ["Restored to %s: %d engagement%s as of %s." % (
        done["home"], done["engagements"], "" if done["engagements"] == 1 else "s", done["made_at"]),
        "Audit chain: %s (%d entries)" % ("intact" if done["audit_intact"] else "BROKEN at entry %s"
                                          % done["first_bad"], done["audit_entries"])]
    if done["run_again"]:
        lines.append("Client files are not in a backup. Run the client's file again for: %s" % ", ".join(
            done["run_again"]))
    emit(args, done, "\n".join(lines))
    return 0 if done["audit_intact"] else 4


def cmd_forget(ws, args) -> int:
    if not args.confirm:
        held = about(ws, args.client)
        lines = ["Held on %s:" % held["client"],
                 "  Engagements: %s" % ", ".join(held["engagements"]),
                 "  Files still here: %s" % (", ".join(held["with_files"]) or "none"),
                 "  %d findings, %d outcomes, %d proposals, %d subjects in memory" % (
                     held["findings"], held["outcomes"], held["proposals"], held["subjects"])]
        lines += ["  Backups in %s" % folder for folder in held["backup_folders"]]
        lines += ["", "Forgetting them deletes all of it, for good, and replaces those backups with a new one.",
                  "What stays: each engagement's number, offer, dates and our fee, and the audit log."]
        lines += _forget_notes(held)
        lines += ["To do it: revenue-os forget --client %s --confirm %s --by YOUR_NAME" % (
            shell_word(held["client"]), shell_word(held["client"]))]
        emit(args, held, "\n".join(lines))
        return 0
    done = forget(ws, client=args.client, confirm=args.confirm, by=args.by, at=args.now)
    lines = ["Forgot %s: %d engagement%s, %d findings, %d outcomes, %d proposals and %d subjects in memory." % (
        done["client"], len(done["engagements"]), "" if len(done["engagements"]) == 1 else "s", done["findings"],
        done["outcomes"], done["proposals"], done["subjects"])]
    if done["backups_deleted"]:
        lines.append("Deleted %d backup%s that held them, and made a new one." % (
            len(done["backups_deleted"]), "" if len(done["backups_deleted"]) == 1 else "s"))
    lines += _forget_notes(done)
    lines.append("Now delete your own copies: email, downloads, transfers, screenshots and sent files.")
    emit(args, done, "\n".join(lines))
    return 0


def _forget_notes(held: dict) -> list:
    lines = []
    if held["log_entries_naming_them"]:
        lines.append("Audit log entries that name them, and can't be changed: %s." % ", ".join(
            str(n) for n in held["log_entries_naming_them"]))
    lines += ["Backups also went to %s, which isn't here now. Delete those yourself." % folder
              for folder in held["backup_folders_not_found"]]
    return lines


def cmd_check(ws, args) -> int:
    path = Path(args.file)
    if not path.is_file():
        raise RunError("No file at %s." % path)
    if path.stat().st_size > 100_000:
        raise RunError("That is not a message: the file is over 100 KB.")
    result = check_message(ws, path.read_text(encoding="utf-8-sig"), purpose=args.purpose, opted_out=args.opted_out,
                           bounced=args.bounced, tz=args.tz, at=args.now)
    if result["ok"]:
        lines = ["OK to send (%s). sha256 %s" % (args.purpose, result["sha256"])]
        if args.purpose == "prospecting":
            lines.append("Prospecting messages passed today: %d of %d."
                         % (result["prospecting_passed_today"], result["daily_limit"]))
    else:
        lines = ["Do not send. Fix these first:"] + ["  " + v for v in result["violations"]]
        if any(v.startswith("sender_not_identified") for v in result["violations"]):
            lines.append("Sign it as: %s" % result["signature"])
    emit(args, result, "\n".join(lines))
    return 0 if result["ok"] else 1


def cmd_audit(ws, args) -> int:
    ok, bad, n = ws.queue.audit.verify()
    entries = ws.queue.audit.entries()[-20:]
    lines = ["Audit chain: %s (%d entries)" % ("intact" if ok else "BROKEN at entry %s" % bad, n)]
    lines += ["  %4d %s %-10s %-10s %s" % (e["seq"], e["at"], e["actor"], e["event"], e["subject"]) for e in entries]
    emit(args, {"intact": ok, "first_bad": bad, "entries": n, "recent": entries}, "\n".join(lines))
    return 0 if ok else 4


def cmd_status(ws, args) -> int:
    s = status(ws)
    lines = ["Workspace %s" % s["home"],
             "Engagements: %d (%d delivered, %d purged)" % (
                 len(s["engagements"]), sum(1 for e in s["engagements"] if e["delivered_at"]),
                 sum(1 for e in s["engagements"] if e["purged_at"])),
             "Proposals: " + ", ".join("%s %d" % kv for kv in s["proposals"].items()),
             "First-pass approvals: %s" % ("%d of %d (%d%%)" % (
                 s["first_pass"]["approved"], s["first_pass"]["approved"] + s["first_pass"]["rejected_or_replaced"],
                 round(100 * s["first_pass"]["rate"])) if s["first_pass"]["rate"] is not None else "none yet"),
             "Audit chain: %s (%d entries)" % ("intact" if s["audit"]["intact"] else "BROKEN", s["audit"]["entries"]),
             "Memory: %(nodes)d subjects, %(edges)d links, %(facts)d facts" % s["memory"]]
    for offer, m in s["models"].items():
        lines.append("Learned layer %s: %d outcome%s, %s" % (
            offer, m["examples"], "" if m["examples"] == 1 else "s", "mature for %d of %d clients" % (
                m["mature"], m["clients"]) if m["mature"] else "not mature for any client (reported only)"))
    if s["rules_to_review"]:
        lines.append("Rules outcomes often contradict (review them): " + ", ".join(s["rules_to_review"]))
    emit(args, s, "\n".join(lines))
    return 0


COMMANDS = {"run": cmd_run, "today": cmd_today, "intake": cmd_intake, "progress": cmd_progress,
            "payments": cmd_payments, "findings": cmd_findings, "queue": cmd_queue, "outcome": cmd_outcome,
            "terms": cmd_terms, "memo": cmd_memo, "permission": cmd_permission, "review": cmd_review,
            "settings": cmd_settings, "purge": cmd_purge, "backup": cmd_backup, "forget": cmd_forget,
            "check": cmd_check, "audit": cmd_audit, "status": cmd_status}


if __name__ == "__main__":
    sys.exit(main())
