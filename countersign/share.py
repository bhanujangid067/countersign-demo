"""Share what Countersign learned, without sharing anything sensitive.

Once a month, a team that has turned sharing on runs `build`. It reads their audit ledger and
writes one short summary of the changes Countersign stopped, with no amounts, customer details,
code or names in it: which known money bug each looked like, what kind of API field changed,
which public pack rules broke, roughly how many payments came out wrong, and whether the change
was fixed or signed. The team reads the summary
in plain text first. Then it is locked with Countersign's public `age` key, so only the holder of
the matching private key can read it, and the team sends the locked file however they like.

What a summary never contains: amounts, order ids, customer details, requests, code, commit or
pull request ids, repo, API, app, company or people's names, sign-off reasons, the team's own
rule names or the team's private bug patterns. The summary is built from an allowlist: only the
fields named in `summarize_change` can ever reach it, so a field added to audit records later
can't leak by accident.

Sharing is off unless `share: manual` is set in countersign.yaml on the team's default branch
(origin/HEAD). The copy in the folder you run in doesn't count, so an edit on a branch, committed
or not, can't turn it on by accident. (Someone at the team who rewrites their own git refs on
purpose can still send; the switch is the team's consent, not a lock.) `share: auto` comes later.

Usage (the team, in their repo folder):
  python -m countersign.share build [--month 2026-11] [--preview]   # reads origin/audit-trail itself

Usage (Countersign, with the private key):
  python -m countersign.share open                 # every .age file in shares/, your key, a browser page
  python -m countersign.share open --text          # the same report in the terminal

Locking and unlocking use the `age` tool (https://age-encryption.org): `brew install age` or
`apt install age`.
"""

import argparse
import hashlib
import json
import re
import secrets
import shutil
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import yaml

from countersign.audit import verify_records
from countersign.common import paint

HERE = Path(__file__).resolve().parent
FORMAT = "countersign-share/1"

# Countersign's public key. Anyone may lock a file with it; only the private key can open it.
# Made with `age-keygen -pq=false`; the private key never leaves the key holder's laptop.
SHARE_KEY = "age1wa4ds7t4k7dgny7ygc42uqk4vt8suk3ppzk2u0xjjsc7yske7p2qjk7c8q"
# A short name for the key, put in every locked file's name. If the key is ever replaced, files
# locked to the old one can be told apart without opening them.
SHARE_KEY_ID = SHARE_KEY[4:12]

# A classic age public key (age1 + 58 characters). Countersign's own key is a classic one, made with
# `age-keygen -pq=false`, because older age versions (the ones `apt install age` gives) can't lock
# to the newer post-quantum keys (age1pq1...). Those are accepted too, for teams with age 1.4+.
AGE_KEY = re.compile(r"^age1([02-9ac-hj-np-z]{58}|pq1[02-9ac-hj-np-z]{100,})$")


# ---------- what may be shared ----------

# The ids a summary may name. These are fixed lists, not read from the files on disk: a team that
# runs a copy of Countersign may have added its own patterns or rules to those files, and their
# names must never leave. A test checks these match what ships; a new public id is added here by hand.
PUBLIC_PATTERNS = frozenset({
    "applied-twice", "fixed-fee-changed", "gst-added-again", "gst-removed", "halved", "major-read-as-minor",
    "minor-read-as-major", "newly-refused", "rounding", "sign-flip", "three-decimal-currency",
    "zero-decimal-currency"})
PUBLIC_RULES = frozenset({
    "india-failed-payment-reversal-t-plus-1", "india-imps-per-transaction-limit", "india-refund-not-negative",
    "india-upi-category-limits", "india-upi-mdr"})
FIELD_KINDS = frozenset({"unit", "maximum", "type", "description"})
OUTCOMES_SENT = ("fixed", "signed", "still stopped")
TEST_STATES = ("passed", "failed", "not run")
# "older record": written before Countersign diagnosed changes (no diagnosis key at all).
# "replay failed": the replay couldn't be trusted, so there was nothing to diagnose.
DIAGNOSIS_STATES = ("diagnosed", "older record", "replay failed")
WAYS = ("too_much", "too_little", "charged", "turned_away")
# A stop goes on the "learn next" list when at least this much of its wrong money no pattern explained.
UNEXPLAINED_MIN_PCT = 10


def shipped_pattern_ids() -> set[str]:
    """Patterns in the library file that ships with Countersign (used by the test that guards the list)."""
    data = yaml.safe_load((HERE / "library" / "money_bugs.yaml").read_text())
    return {p["id"] for p in data["patterns"] if not p.get("private")}


def shipped_rule_ids() -> set[str]:
    ids = set()
    for path in sorted((HERE / "packs").glob("*.yaml")):
        ids |= {r["id"] for r in (yaml.safe_load(path.read_text()) or {}).get("rules", [])}
    return ids


def share_of(wrong: int, replayed: int) -> float:
    """Share of replayed payments that came out wrong, in percent, one decimal. Not the counts:
    those would say how much traffic the team has."""
    if not replayed:
        return 0.0
    pct = round(100 * wrong / replayed, 1)
    return 0.1 if wrong and pct == 0 else pct


def tests_state(value) -> str:
    """The team's own tests as one of three words. Older records said "passed" whatever happened
    (report.py's old default), so only records that say which version wrote them are believed."""
    return {"passed": "passed", "success": "passed", "failed": "failed", "failure": "failed"}.get(value, "not run")


def summarize_change(record: dict, outcome: str) -> dict:
    """One stopped change, as the summary shows it. The ONLY place fields are picked."""
    checks = record.get("checks_run", {})
    callers = checks.get("who_will_break", {})
    money = checks.get("is_the_money_right", {})
    diagnosis = money.get("diagnosis")
    # "Never diagnosed" isn't "no pattern matched", and there are two ways to be never diagnosed.
    if isinstance(diagnosis, dict):
        state = "diagnosed"
    else:
        state = "replay failed" if "diagnosis" in money else "older record"
    diagnosed = state == "diagnosed"
    causes = (diagnosis or {}).get("causes") or []
    unexplained, total = (diagnosis or {}).get("unexplained", 0), (diagnosis or {}).get("total", 0)
    broken = [r for r in money.get("rules", []) if r.get("broken")]
    public = [r for r in broken if r.get("id") in PUBLIC_RULES and not r.get("private")]
    new_record = record.get("record_version", 1) >= 2
    return {
        # which known bug it looked like: public library ids only
        "patterns": sorted({c["id"] if c.get("id") in PUBLIC_PATTERNS else "team-pattern" for c in causes}),
        "diagnosis": state,
        # how much of the wrong money no pattern explained, in whole percent (the cases to learn from)
        "unexplained_pct": round(100 * unexplained / total) if diagnosed and total else 0,
        # what kind of API field changed (unit, maximum, type, description), never the values
        "field_changes": sorted(set(callers.get("field_changes", [])) & FIELD_KINDS),
        "apps_affected": len(callers.get("callers_affected", [])),
        "pack_rules_broken": sorted(r["id"] for r in public),
        "own_rules_broken": len(broken) - len(public),
        "share_wrong_pct": share_of(money.get("wrong", 0), money.get("replayed", 0)),
        # which way the money went wrong, as yes/no only
        "too_much": money.get("over_refund_paise", 0) > 0,
        "too_little": money.get("under_refund_paise", 0) > 0,
        "charged": money.get("charged_paise", 0) > 0,
        "turned_away": money.get("not_sent_paise", 0) > 0,
        # the point of Countersign: did the team's own tests pass anyway?
        "unit_tests": tests_state(checks.get("normal_tests")) if new_record else "not run",
        "outcome": outcome,
    }


def build(records: list[dict], month: str) -> dict:
    """The month's summary. A change is one pull request, counted in the month it was first
    stopped. Its outcome comes from its latest record in the whole ledger, so a change stopped on
    30 Nov and fixed on 2 Dec shows as fixed."""
    changes: dict[tuple, list[dict]] = {}
    for r in sorted(records, key=lambda r: r.get("created_at", "")):
        changes.setdefault((r.get("repo"), r.get("pull_request")), []).append(r)

    in_month = lambda r: str(r.get("created_at", "")).startswith(month)
    checked, stops, ids = 0, [], []
    for history in changes.values():
        if not any(in_month(r) for r in history):
            continue
        checked += 1
        ids += [str(r.get("audit_id")) for r in history if in_month(r)]
        stopped = [r for r in history if r.get("verdict") in ("stopped", "approved")]
        if not stopped or not in_month(stopped[0]):
            continue        # never stopped, or stopped in an earlier month and counted there
        last = history[-1].get("verdict")
        outcome = {"all clear": "fixed", "approved": "signed"}.get(last, "still stopped")
        stops.append(summarize_change(stopped[0], outcome))

    month_records = [r for r in records if in_month(r)]
    return {
        "format": FORMAT,
        # The same month built twice gives the same id, so a summary sent twice is counted once.
        # It's a one-way hash of the month's audit ids: it says nothing about them.
        # A month with no records has nothing to hash, and every team's empty month would share
        # one id, so it gets a random one instead.
        "summary_id": (hashlib.sha256("\n".join([FORMAT, month, *sorted(ids)]).encode()).hexdigest()[:16]
                       if ids else secrets.token_hex(8)),
        "month": month,
        "sample_data": any("note" in r for r in month_records),
        "changes_checked": checked,
        "changes_stopped": len(stops),
        "stops": stops,
    }


# ---------- checking a summary that came from outside ----------

STOP_KEYS = {"patterns", "diagnosis", "unexplained_pct", "field_changes", "apps_affected", "pack_rules_broken",
             "own_rules_broken", "share_wrong_pct", *WAYS, "unit_tests", "outcome"}
SUMMARY_KEYS = {"format", "summary_id", "month", "sample_data", "changes_checked", "changes_stopped", "stops"}


def _count(v, top: int = 10_000_000) -> bool:
    return type(v) is int and 0 <= v <= top


def validate(summary) -> str | None:
    """Why a received summary can't be used, or None. The public key is public, so anyone can make
    a locked file: everything in it is checked against the same allowlist that built it."""
    if not isinstance(summary, dict) or set(summary) != SUMMARY_KEYS:
        return "it doesn't have exactly the fields a summary has"
    if summary["format"] != FORMAT:
        return f"it isn't a {FORMAT} summary"
    if not (isinstance(summary["summary_id"], str) and re.fullmatch(r"[0-9a-f]{16}", summary["summary_id"])):
        return "its id isn't valid"
    if not (isinstance(summary["month"], str) and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", summary["month"])):
        return "its month isn't valid"
    if type(summary["sample_data"]) is not bool or not _count(summary["changes_checked"]):
        return "its totals aren't valid"
    stops = summary["stops"]
    if (not isinstance(stops, list) or not _count(summary["changes_stopped"])
            or summary["changes_stopped"] != len(stops) or len(stops) > summary["changes_checked"]):
        return "its stopped changes don't add up"
    for c in stops:
        if not isinstance(c, dict) or set(c) != STOP_KEYS:
            return "a stopped change doesn't have exactly the fields it should"
        lists = (("patterns", PUBLIC_PATTERNS | {"team-pattern"}), ("field_changes", FIELD_KINDS),
                 ("pack_rules_broken", PUBLIC_RULES))
        for key, allowed in lists:
            if not isinstance(c[key], list) or not all(isinstance(v, str) and v in allowed for v in c[key]):
                return f"a stopped change has an unknown value in {key}"
        if not all(type(c[k]) is bool for k in WAYS):
            return "a stopped change has a yes/no field that isn't yes or no"
        if not (_count(c["apps_affected"], 10_000) and _count(c["own_rules_broken"], 10_000)
                and _count(c["unexplained_pct"], 100)):
            return "a stopped change has a count out of range"
        pct = c["share_wrong_pct"]
        if type(pct) not in (int, float) or not 0 <= pct <= 100:
            return "a stopped change has a percent out of range"
        if (c["unit_tests"] not in TEST_STATES or c["outcome"] not in OUTCOMES_SENT
                or c["diagnosis"] not in DIAGNOSIS_STATES):
            return "a stopped change has an unknown test result, outcome or diagnosis state"
    return None


# ---------- what the team reads before anything is locked ----------

def plain(summary: dict) -> str:
    s = summary
    lines = [f"Countersign summary for {s['month']}" + ("  (sample data)" if s["sample_data"] else ""),
             f"Changes checked: {s['changes_checked']}   stopped: {s['changes_stopped']}", ""]
    for i, c in enumerate(s["stops"], 1):
        ways = [w.replace("_", " ") for w in WAYS if c[w]]
        if c["diagnosis"] == "older record":
            looked = "not diagnosed (an audit record from an older Countersign)"
        elif c["diagnosis"] == "replay failed":
            looked = "not diagnosed (the replay couldn't be trusted)"
        elif not c["share_wrong_pct"]:
            looked = "nothing to diagnose (no payment came out wrong)"
        else:
            looked = ", ".join(c["patterns"]) or "no known pattern"
            if c["patterns"] and c["unexplained_pct"]:
                looked += f"  (+ {c['unexplained_pct']}% not explained)"
        lines += [
            f"Stopped change {i}: {c['outcome']}",
            f"  looked like:      {looked}",
            f"  field changed:    {', '.join(c['field_changes']) or 'none'}",
            f"  apps affected:    {c['apps_affected']}",
            f"  rules broken:     {', '.join(c['pack_rules_broken']) or 'no pack rules'}"
            + (f" + {c['own_rules_broken']} of your own" if c["own_rules_broken"] else ""),
            f"  payments wrong:   {c['share_wrong_pct']}%  ({', '.join(ways) or 'no money moved wrongly'})",
            f"  your tests:       {c['unit_tests']}",
            ""]
    lines.append("Nothing else is sent: no amounts, ids, names, code or reasons.")
    return "\n".join(lines)


# ---------- locking and unlocking ----------

def need_age() -> str:
    tool = shutil.which("age")
    if not tool:
        raise SystemExit("Countersign: the `age` tool is needed to lock and open summaries. "
                         "Install it with `brew install age` or `apt install age`.")
    return tool


def lock(summary: dict, recipient: str, out: Path) -> Path:
    if not AGE_KEY.match(recipient or ""):
        raise SystemExit("Countersign: no valid public key to lock the summary with.")
    out.parent.mkdir(parents=True, exist_ok=True)
    # age 1.4+ warns that classic keys aren't post-quantum. True, and fine here: a summary holds
    # nothing sensitive. Its messages are shown only if locking fails.
    done = subprocess.run([need_age(), "--encrypt", "--recipient", recipient, "--output", str(out)],
                          input=json.dumps(summary, sort_keys=True).encode(), capture_output=True)
    if done.returncode:
        raise SystemExit(f"Countersign: couldn't lock the summary: {done.stderr.decode().strip()}")
    return out


def load_key(path: Path) -> bytes:
    """The private key, ready to use. A key file locked with a passphrase (`age -p`) is opened once
    here, so the passphrase is asked for once, not once per summary. age asks on the terminal."""
    data = path.read_bytes()
    if not data.lstrip().startswith((b"age-encryption.org/", b"-----BEGIN AGE ENCRYPTED FILE-----")):
        return data
    done = subprocess.run([need_age(), "--decrypt", str(path)], stdout=subprocess.PIPE)
    if done.returncode:
        raise SystemExit(f"Countersign: couldn't open the key file {path} (wrong passphrase?)")
    return done.stdout


def unlock(path: Path, key: bytes) -> dict:
    """One received summary, opened and checked. The key goes to age on stdin, never to a file."""
    done = subprocess.run([need_age(), "--decrypt", "--identity", "-", str(path)], input=key, capture_output=True)
    if done.returncode:
        raise SystemExit(f"Countersign: couldn't open {path}: {done.stderr.decode().strip()}")
    try:
        summary = json.loads(done.stdout)
    except ValueError:
        raise SystemExit(f"Countersign: {path} isn't a summary (not JSON)")
    problem = validate(summary)
    if problem:
        raise SystemExit(f"Countersign: {path} can't be used: {problem}")
    return summary


def printable(text: str) -> str:
    """Text safe to print: age's error messages can quote bytes from a file anyone could have made,
    and control characters in them could rewrite the terminal."""
    return "".join(ch if ch.isprintable() else "?" for ch in text)


def unlock_all(files: list[Path], key: bytes) -> tuple[list[dict], list[str]]:
    """Every file that opens and checks out, and a line for each one that doesn't. A bad file is
    skipped, not fatal, and a summary received twice is counted once."""
    summaries, skipped, seen = [], [], {}
    for f in files:
        try:
            s = unlock(f, key)
        except SystemExit as e:
            skipped.append(printable(str(e).removeprefix("Countersign: ")))
            continue
        first = seen.get(s["summary_id"])
        if first is not None:
            if s == first[1]:
                skipped.append(printable(f"{f}: the same summary as {first[0]}, counted once"))
            else:
                # Same month, same team, built again later: outcomes may have moved on since.
                skipped.append(printable(f"{f}: another version of the summary in {first[0]} (built again "
                                         "later?). Only the first is counted; ask the team which is newer."))
            continue
        seen[s["summary_id"]] = (f, s)
        summaries.append(s)
    return summaries, skipped


def combine(summaries: list[dict]) -> dict:
    """Everything received, worked out once; `report` and `page` only draw it."""
    stops = [c for s in summaries for c in s["stops"]]

    def table(keys) -> list[list]:
        counts = Counter(k for c in stops for k in keys(c))
        rows = []
        for key, n in counts.most_common():
            o = Counter(c["outcome"] for c in stops if key in keys(c))
            rows.append([key, n, o["fixed"], o["signed"], o["still stopped"]])
        return rows

    unknown = []
    for c in stops:
        if c["diagnosis"] != "diagnosed" or c["unexplained_pct"] < UNEXPLAINED_MIN_PCT:
            continue
        rules = ", ".join(c["pack_rules_broken"]) or "—"
        if c["own_rules_broken"]:
            rules += f" + {c['own_rules_broken']} own"
        unknown.append([", ".join(c["field_changes"]) or "—", rules, f"{c['unexplained_pct']}%", f"{c['share_wrong_pct']}%",
                        ", ".join(w.replace("_", " ") for w in WAYS if c[w]) or "—", c["outcome"]])
    return {
        "summaries": len(summaries),
        "sample": sum(1 for s in summaries if s["sample_data"]),
        "months": sorted({s["month"] for s in summaries}),
        "checked": sum(s["changes_checked"] for s in summaries),
        "stopped": len(stops),
        "tests_passed": sum(c["unit_tests"] == "passed" for c in stops),
        "tests_known": sum(c["unit_tests"] != "not run" for c in stops),
        "not_diagnosed": sum(c["diagnosis"] != "diagnosed" for c in stops),
        "tables": [("Bug patterns", "Pattern",
                    table(lambda c: [f"not diagnosed ({c['diagnosis']})"] if c["diagnosis"] != "diagnosed"
                          else c["patterns"] or (["none matched"] if c["share_wrong_pct"] else ["no wrong payments"]))),
                   ("Kinds of API change", "Change", table(lambda c: c["field_changes"])),
                   ("Pack rules broken", "Rule", table(lambda c: c["pack_rules_broken"]))],
        "unknown": unknown,
    }


OUTCOMES = ["Stopped", "Fixed", "Signed", "Still stopped"]
UNKNOWN_HEAD = ["Field changed", "Rules broken", "Not explained", "Wrong", "Which way", "Outcome"]
UNKNOWN_NOTE = (f"Stops where no pattern explained at least {UNEXPLAINED_MIN_PCT}% of the wrong payments. These are "
                "what the library should learn next. Look at them with the team during the pilot.")
UNKNOWN_NONE = (f"None: in every diagnosed stop, known patterns explained more than {100 - UNEXPLAINED_MIN_PCT}% "
                "of the wrong payments.")


def report(summaries: list[dict]) -> str:
    """The combined report as Markdown, for the terminal or a file."""
    d = combine(summaries)
    lines = ["# What Countersign learned", "",
             f"Summaries: {d['summaries']} ({d['sample']} on sample data)  ",
             f"Changes checked: {d['checked']:,}  ",
             f"Changes stopped: {d['stopped']:,}  ",
             f"Stopped although the team's own tests passed: {d['tests_passed']:,} of {d['tests_known']:,} "
             "with a known test result  ",
             f"Not diagnosed (older records or failed replays): {d['not_diagnosed']:,}", ""]
    if not d["stopped"]:
        return "\n".join(lines + ["No stopped changes yet."]) + "\n"

    def md(head: list, rows: list[list], right: int) -> list[str]:
        return (["| " + " | ".join(head) + " |", "|" + "---|" * (len(head) - right) + "---:|" * right]
                + ["| " + " | ".join(str(v) for v in r) + " |" for r in rows])

    for title, by, rows in d["tables"]:
        lines += [f"## {title}", ""] + (md([by] + OUTCOMES, rows, 4) if rows else ["None in these summaries."]) + [""]
    lines += ["## Not explained by any pattern", "", UNKNOWN_NOTE, ""]
    lines += md(UNKNOWN_HEAD, d["unknown"], 0) if d["unknown"] else [UNKNOWN_NONE]
    return "\n".join(lines) + "\n"


def page(summaries: list[dict]) -> str:
    """The combined report as one HTML page. Every value is escaped: summaries come from outside."""
    from html import escape
    d = combine(summaries)

    def e(v) -> str:
        return escape(str(v))

    def tbl(head: list, rows: list[list], numeric_from: int) -> str:
        th = "".join(f'<th{" class=n" if i >= numeric_from else ""}>{e(h)}</th>' for i, h in enumerate(head))
        trs = "".join("<tr>" + "".join(f'<td{" class=n" if i >= numeric_from else ""}>{e(v)}</td>'
                                       for i, v in enumerate(r)) + "</tr>" for r in rows)
        return f"<table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>"

    months = d["months"]
    span = months[0] if len(months) == 1 else f"{months[0]} to {months[-1]}" if months else "no months"
    stats = [("Changes checked", d["checked"]), ("Changes stopped", d["stopped"]),
             (f"Stopped although their tests passed (of {d['tests_known']:,} known)", d["tests_passed"]),
             ("Not explained by a pattern", len(d["unknown"])), ("Not diagnosed (older records or failed replays)", d["not_diagnosed"])]
    body = [f"<h1>What Countersign learned</h1>",
            f"<p class=sub>{e(d['summaries'])} summaries, {e(span)}"
            + (f" &middot; {e(d['sample'])} on sample data" if d["sample"] else "") + "</p>",
            "<dl class=stats>" + "".join(f"<div><dt>{e(k)}</dt><dd>{e(f'{v:,}')}</dd></div>" for k, v in stats) + "</dl>"]
    if not d["stopped"]:
        body.append("<p>No stopped changes yet.</p>")
    else:
        body += ["<h2>Not explained by any pattern</h2>", f"<p class=note>{e(UNKNOWN_NOTE)}</p>",
                 tbl(UNKNOWN_HEAD, d["unknown"], 99) if d["unknown"] else f"<p>{e(UNKNOWN_NONE)}</p>"]
        for title, by, rows in d["tables"]:
            body += [f"<h2>{e(title)}</h2>", tbl([by] + OUTCOMES, rows, 1) if rows else "<p>None in these summaries.</p>"]
    body.append("<p class=foot>Made on this computer from locked summaries. Nothing was uploaded.</p>")
    return PAGE.replace("{body}", "\n".join(body))


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>What Countersign learned</title>
<style>
:root { --ink: #0c1a2b; --muted: #5b687d; --rule: #e5e9ef; --pen: #226192; --paper: #f6f7f9; }
* { box-sizing: border-box; }
body { margin: 0; background: var(--paper); color: var(--ink);
  font: 15px/1.5 "IBM Plex Sans", system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width: 880px; margin: 0 auto; padding: 48px 24px 64px; }
h1 { font-size: 32px; line-height: 1.15; letter-spacing: -.01em; margin: 0 0 6px; }
h2 { font-size: 18px; margin: 40px 0 10px; }
.sub, .note, .foot { color: var(--muted); margin: 0 0 12px; }
.foot { margin-top: 48px; font-size: 13px; }
.stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin: 28px 0 0; }
.stats div { background: #fff; border: 1px solid var(--rule); border-radius: 10px; padding: 14px 16px; }
dt { color: var(--muted); font-size: 13px; } dd { margin: 4px 0 0; font-size: 28px; font-weight: 600; font-variant-numeric: tabular-nums; }
table { width: 100%; border-collapse: collapse; background: #fff; border: 1px solid var(--rule); border-radius: 10px; overflow: hidden; }
th, td { text-align: left; padding: 9px 14px; border-bottom: 1px solid var(--rule); }
th { font-size: 13px; color: var(--muted); font-weight: 500; background: #fbfcfd; }
tr:last-child td { border-bottom: 0; }
.n { text-align: right; font-variant-numeric: tabular-nums; }
td:first-child { font-family: "IBM Plex Mono", ui-monospace, Menlo, monospace; font-size: 13.5px; }
</style></head>
<body><main>
{body}
</main></body></html>
"""


# ---------- command line ----------

def setting(config: dict) -> str:
    value = config.get("share", "off")
    return "off" if value in (False, None, "off") else str(value)


def git_show(ref: str, path: str) -> str | None:
    """A file as it is on a branch, or None if git can't find it. Never the working copy."""
    done = subprocess.run(["git", "show", f"{ref}:{path}"], capture_output=True, text=True)
    return done.stdout if done.returncode == 0 else None


def default_branch_config(ref: str) -> dict:
    """countersign.yaml as the default branch has it. The copy in this folder doesn't count: an edit
    on a branch, committed or not, must not be able to turn sharing on. If it can't be read, stop."""
    for path in ("countersign.yaml", "countersign/config.yaml"):
        text = git_show(ref, path)
        if text is not None:
            try:
                config = yaml.safe_load(text) or {}
            except yaml.YAMLError as e:
                raise SystemExit(f"Countersign: countersign.yaml on {ref} isn't valid YAML, so sharing stays off: {e}")
            return config if isinstance(config, dict) else {}
    raise SystemExit(f"Countersign: couldn't read countersign.yaml from {ref}, so sharing stays off. Run "
                     "`git fetch origin` and `git remote set-head origin --auto`, or name your main branch "
                     "with --base-ref origin/main.")


def read_records(ledger: Path | None, ref: str) -> list[dict]:
    """The audit ledger, from a file or straight from the audit-trail branch (no copy is written),
    with its hash chain checked first: a summary of a ledger someone edited would be wrong."""
    if ledger:
        if not ledger.is_file():
            raise SystemExit(f"Countersign: no audit ledger at {ledger}.")
        text = ledger.read_text()
    else:
        text = git_show(ref, "ledger.jsonl")
        if text is None:
            raise SystemExit(f"Countersign: couldn't read ledger.jsonl from {ref}. Run this in your repo folder "
                             "after `git fetch origin`, or point to a copy with --ledger.")
    try:
        records = [json.loads(line) for line in text.splitlines() if line.strip()]
    except ValueError as e:
        raise SystemExit(f"Countersign: the audit ledger has a line that isn't JSON, so nothing is summarised: {e}")
    check = verify_records(records)
    if not check["ok"]:
        raise SystemExit(f"Countersign: the audit ledger doesn't check out, so nothing is summarised: {check['problem']}")
    return records


def last_month() -> str:
    now = datetime.now(timezone.utc)
    return f"{now.year - 1}-12" if now.month == 1 else f"{now.year}-{now.month - 1:02d}"


def default_key() -> Path:
    """A passphrase-locked key file is used when there is one; it's the safer way to keep the key."""
    locked = Path.home() / "countersign-share-key.age"
    return locked if locked.is_file() else Path.home() / "countersign-share-key.txt"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="write this month's summary and lock it")
    b.add_argument("--ledger", type=Path, help="a copy of the audit ledger; default: read it from --ledger-ref")
    b.add_argument("--ledger-ref", default="origin/audit-trail", help="branch holding ledger.jsonl")
    b.add_argument("--base-ref", default="origin/HEAD", help="your default branch, where `share:` is read")
    b.add_argument("--month", default=last_month(), help="YYYY-MM, default last month")
    b.add_argument("--out-dir", default=Path("share"), type=Path)
    b.add_argument("--preview", action="store_true", help="only show the summary; write and lock nothing")
    o = sub.add_parser("open", help="unlock summaries with the private key and show them in the browser")
    o.add_argument("files", nargs="*", type=Path, help="locked summaries, default every .age file in shares/")
    o.add_argument("--key", type=Path, help="the private key file, default ~/countersign-share-key.age "
                                            "(passphrase-locked) or ~/countersign-share-key.txt")
    o.add_argument("--text", action="store_true", help="print the report here instead of opening a page")
    o.add_argument("--out", type=Path, help="write the report as Markdown to this file")
    args = parser.parse_args()

    if args.command == "open":
        files = args.files or sorted(Path("shares").glob("*.age"))
        if not files:
            raise SystemExit("Countersign: no locked summaries found. Save the .age files you receive in a "
                             "shares/ folder here, or name them: share open path/to/file.age")
        key_file = args.key or default_key()
        if not key_file.is_file():
            raise SystemExit(f"Countersign: no private key at {key_file}. Point to it with --key.")
        summaries, skipped = unlock_all(files, load_key(key_file))
        for line in skipped:
            print(paint(f"Skipped {line}", "yellow"), file=sys.stderr)
        if not summaries:
            raise SystemExit("Countersign: none of the files could be used.")
        if args.out:
            args.out.write_text(report(summaries))
            print(paint(f"Report written to {args.out}", "green"))
        elif args.text:
            print(report(summaries))
        else:
            import webbrowser
            out = Path("shares") / "report.html"   # git-ignored, like the summaries
            out.parent.mkdir(exist_ok=True)
            out.write_text(page(summaries))
            print(paint(f"Opened {len(summaries)} summaries. Report: {out}", "green"))
            webbrowser.open(out.resolve().as_uri())
        return 0

    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", args.month):
        raise SystemExit("Countersign: --month must look like 2026-11")
    summary = build(read_records(args.ledger, args.ledger_ref), args.month)
    print(plain(summary))
    if args.preview:
        return 0

    mode = setting(default_branch_config(args.base_ref))
    if mode == "auto":
        print(paint("share: auto isn't available yet. Use share: manual.", "red"))
        return 1
    if mode != "manual":
        print(paint(f"Sharing is off. To turn it on, set `share: manual` in countersign.yaml on your "
                    f"default branch ({args.base_ref}). To only see the summary, add --preview.", "red"))
        return 1

    # Keep summaries out of the team's git history, whatever their own .gitignore says. Written
    # before anything else goes in the folder.
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / ".gitignore").write_text("# Written by countersign share: never commit summaries.\n*\n")
    plain_file = args.out_dir / f"countersign-share-{args.month}.json"
    plain_file.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    locked = lock(summary, SHARE_KEY, args.out_dir / f"countersign-share-{args.month}-{SHARE_KEY_ID}.age")
    print(paint(f"Exactly what's inside: {plain_file}", "dim"))
    print(paint(f"Locked summary: {locked}. Send only this file; only Countersign can open it.", "green"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
