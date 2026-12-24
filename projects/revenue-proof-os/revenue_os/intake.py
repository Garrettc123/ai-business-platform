"""Intake: what a client's file is, and what each offer would show from it.

A client sends one file and rarely says which offer it is for. Intake hands it to the offers' own
readers: an offer fits when its reader finds what it needs in the file. For each offer that fits it
shows what the file holds and the command that runs it. For each one that doesn't, it gives the
reader's own reason.

Looking stores nothing and proposes nothing. `run_all` then runs every offer that fits, lien
notices before the chase list, so the chase list can link each invoice to its job's notice date.
"""
from __future__ import annotations

from datetime import datetime

from .engine import (OFFERS, RunError, Workspace, base_decision, contact_columns, open_cycle, perceive, run,
                     shell_word, summary_text)
from .offers import lead_review as lr
from .rhns.graph import ts

ORDER = ("missed_calls", "lien_notices", "receivables", "lead_review")
READ_AS = {"missed_calls": "a call log", "lien_notices": "an invoice list", "receivables": "an invoice list"}
LEAD_COLUMNS = ("owner", "next_action", "created", "status", "contact_timestamp")
BEFORE = {
    "lien_notices": "Texas only. Get the client's written confirmation that each job is private commercial work with "
                    "no payment bond, that a contractor hired them, and that the prime contract is from 2022 or later; "
                    "then add --scope-confirmed.",
    "lead_review": "Confirm the scope with the team, and use their own limits: --stale-after-days and "
                   "--response-target-minutes.",
}


def as_flags(offer: str, options: dict, *, now: datetime | None = None, tz: str = "America/Chicago") -> str:
    """The options that shaped this preview, as `run` takes them, so running it gives what was shown."""
    names = {"lien_notices": ("scope_confirmed",),
             "lead_review": ("select", "stale_after_days", "response_target_minutes", "assign_within_minutes", "backup",
                             "review_cadence")}.get(offer, ())
    out = []
    for name in names:
        value = options.get(name)
        if name in ("select", "scope_confirmed"):
            out += [{"select": "--most-recent", "scope_confirmed": "--scope-confirmed"}[name]] if value else []
        elif value is not None:
            out.append("--%s %s" % (name.replace("_", "-"), shell_word(value)))
    out += ["--budget %d" % options["budget"]] if options.get("budget", 20000) != 20000 else []
    out += ["--tz %s" % shell_word(tz)] if tz != "America/Chicago" else []
    out += ["--now %s" % ts(now)] if now else []
    return "".join(" " + flag for flag in out)


def not_a_lead_list(text: str) -> str | None:
    """Why the file is not a lead list, or None when it is one. The lead reader itself takes any table."""
    try:
        headers = lr.parse_csv(text)["headers"]
    except ValueError as e:
        return str(e)
    known = [k for k in LEAD_COLUMNS if lr.column(headers, lr.ALIASES[k]) is not None]
    contact = lr.column(headers, lr.NAME) is not None or any(contact_columns(headers))
    if contact and len(known) >= 2:
        return None
    return "No lead columns found. The list needs a name, phone or email, and at least two of: owner, next step, " \
           "created date, status, last contact."


def look(ws: Workspace, *, path, client: str, now: datetime | None = None, tz: str = "America/Chicago",
         options: dict | None = None) -> dict:
    """What the file is, offer by offer. Reads only: no engagement, no memory, no proposal."""
    fits, others, source = [], [], None
    for offer in ORDER:
        cycle, _ = open_cycle(ws, offer=offer, path=path, client=client, now=now, tz=tz, options=options)
        source, name = cycle.source, OFFERS[offer]["name"]
        why, needs = None, None
        if offer == "lead_review":
            why = "The file reads as %s." % READ_AS[fits[0]["offer"]] if fits else not_a_lead_list(cycle.text)
        perceived = None
        if why is None:
            try:
                perceived = perceive(cycle)
            except RunError as e:
                if offer == "lead_review":  # a lead list it can't review yet, e.g. over 50 records
                    needs = str(e)
                else:
                    why = str(e)
        if perceived is not None and offer == "missed_calls" and perceived.status == "empty":
            why = perceived.message
        if perceived is not None and offer == "lien_notices" and not perceived.findings:
            why = "No invoice names both a contractor and a job with a notice date to work out."
        if why is not None:
            others.append({"offer": offer, "name": name, "why": why})
            continue
        confirmed = offer == "lien_notices" and bool(cycle.options.get("scope_confirmed"))
        item = {"offer": offer, "name": name, "needs": needs, "before": None if confirmed else BEFORE.get(offer),
                "shows": None, "decisions": None, "command": "revenue-os run %s %s --client %s%s" % (
                    offer, shell_word(path), shell_word(cycle.client),
                    as_flags(offer, cycle.options, now=now, tz=tz))}
        if perceived is not None and perceived.status != "ok":
            item["shows"] = perceived.message
        elif perceived is not None:
            item["shows"] = summary_text(offer, perceived.summary)
            counts: dict = {}
            for f in perceived.findings:  # before memory and links, which only a run looks up
                decision, _ = base_decision(f, bool(cycle.options.get("scope_confirmed")))
                counts[decision] = counts.get(decision, 0) + 1
            item["decisions"] = counts
        fits.append(item)
    return {"file": source, "client": client.strip(), "fits": fits, "others": others}


def run_all(ws: Workspace, seen: dict, *, path, now: datetime | None = None, tz: str = "America/Chicago",
            options: dict | None = None) -> list:
    """Run every offer that fits, in the order that lets the later ones link to the earlier ones."""
    if not seen["fits"]:
        raise RunError("No offer can read this file. " + " ".join(
            "%s: %s" % (o["name"], o["why"]) for o in seen["others"]))
    stopped = [i for i in seen["fits"] if i["needs"]]
    if stopped:
        raise RunError(stopped[0]["needs"])
    return [run(ws, offer=item["offer"], path=path, client=seen["client"], now=now, tz=tz, options=options)
            for item in seen["fits"]]
