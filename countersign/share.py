"""Share what Countersign learned, without sharing anything sensitive.

Once a month, a team that has turned sharing on runs `build`. It reads their audit ledger and
writes one short, anonymous summary of the changes Countersign stopped: which known money bug it
looked like, what kind of API field changed, which public pack rules broke, roughly how many
payments came out wrong, and whether the change was fixed or signed. The team reads the summary
in plain text first. Then it is locked with Countersign's public `age` key, so only the holder of
the matching private key can read it, and the team sends the locked file however they like.

What a summary never contains: amounts, order ids, customer details, requests, code, commit or
pull request ids, repo, API, app, company or people's names, sign-off reasons, the team's own
rule names or the team's private bug patterns. The summary is built from an allowlist: only the
fields named in `summarize_change` can ever reach it, so a field added to audit records later
can't leak by accident.

Sharing is off unless `share: manual` is set in countersign.yaml on the base branch, so a pull
request can't turn it on. `share: auto` (a scheduled upload) comes later.

Usage (the team):
  python -m countersign.share build --ledger ledger.jsonl [--month 2026-11] [--preview]

Usage (Countersign, with the private key):
  python -m countersign.share open                 # every .age file in shares/, your key, a browser page
  python -m countersign.share open --text          # the same report in the terminal

Locking and unlocking use the `age` tool (https://age-encryption.org): `brew install age` or
`apt install age`.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import yaml

from countersign.audit import read_ledger
from countersign.common import load_config, paint

HERE = Path(__file__).resolve().parent
FORMAT = "countersign-share/1"

# Countersign's public key. Anyone may lock a file with it; only the private key can open it.
# Made with `age-keygen -pq=false`; the private key never leaves the key holder's laptop.
SHARE_KEY = "age1wa4ds7t4k7dgny7ygc42uqk4vt8suk3ppzk2u0xjjsc7yske7p2qjk7c8q"

# A classic age public key (age1 + 58 characters). Countersign's own key is a classic one, made with
# `age-keygen -pq=false`, because older age versions (the ones `apt install age` gives) can't lock
# to the newer post-quantum keys (age1pq1...). Those are accepted too, for teams with age 1.4+.
AGE_KEY = re.compile(r"^age1([02-9ac-hj-np-z]{58}|pq1[02-9ac-hj-np-z]{100,})$")


# ---------- what may be shared ----------

def public_pattern_ids() -> set[str]:
    """Bug patterns that ship with Countersign. A team's private patterns are never named."""
    data = yaml.safe_load((HERE / "library" / "money_bugs.yaml").read_text())
    return {p["id"] for p in data["patterns"] if not p.get("private")}


def public_rule_ids() -> set[str]:
    """Rules from the packs that ship with Countersign. A team's own rules are only counted."""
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


def summarize_change(record: dict, outcome: str, patterns: set[str], rules: set[str]) -> dict:
    """One stopped change, as the summary shows it. The ONLY place fields are picked."""
    checks = record.get("checks_run", {})
    callers = checks.get("who_will_break", {})
    money = checks.get("is_the_money_right", {})
    causes = (money.get("diagnosis") or {}).get("causes") or []
    broken = [r for r in money.get("rules", []) if r.get("broken")]
    return {
        # which known bug it looked like: public library ids only
        "patterns": sorted({c["id"] if c["id"] in patterns else "team-pattern" for c in causes}),
        # how much of the wrong money no pattern explained (the cases the library should learn)
        "unexplained": bool((money.get("diagnosis") or {}).get("unexplained")) or (bool(money.get("wrong")) and not causes),
        # what kind of API field changed (unit, maximum, type, description), never the values
        "field_changes": sorted(set(callers.get("field_changes", [])) & {"unit", "maximum", "type", "description"}),
        "apps_affected": len(callers.get("callers_affected", [])),
        "pack_rules_broken": sorted(r["id"] for r in broken if r["id"] in rules),
        "own_rules_broken": sum(1 for r in broken if r["id"] not in rules),
        "share_wrong_pct": share_of(money.get("wrong", 0), money.get("replayed", 0)),
        # which way the money went wrong, as yes/no only
        "too_much": money.get("over_refund_paise", 0) > 0,
        "too_little": money.get("under_refund_paise", 0) > 0,
        "charged": money.get("charged_paise", 0) > 0,
        "turned_away": money.get("not_sent_paise", 0) > 0,
        # the point of Countersign: did the team's own tests pass anyway?
        "unit_tests_passed": checks.get("normal_tests") == "passed",
        "outcome": outcome,
    }


def build(records: list[dict], month: str) -> dict:
    """The month's summary. A change is one pull request; its outcome comes from its last record."""
    patterns, rules = public_pattern_ids(), public_rule_ids()
    in_month = [r for r in records if str(r.get("created_at", "")).startswith(month)]
    changes: dict[tuple, list[dict]] = {}
    for r in sorted(in_month, key=lambda r: r.get("created_at", "")):
        changes.setdefault((r.get("repo"), r.get("pull_request")), []).append(r)

    stops = []
    for history in changes.values():
        stopped = [r for r in history if r.get("verdict") in ("stopped", "approved")]
        if not stopped:
            continue
        last = history[-1].get("verdict")
        outcome = {"all clear": "fixed", "approved": "signed"}.get(last, "still stopped")
        stops.append(summarize_change(stopped[0], outcome, patterns, rules))

    return {
        "format": FORMAT,
        "month": month,
        "sample_data": any("note" in r for r in in_month),
        "changes_checked": len(changes),
        "changes_stopped": len(stops),
        "stops": stops,
    }


# ---------- what the team reads before anything is locked ----------

def plain(summary: dict) -> str:
    s = summary
    lines = [f"Countersign summary for {s['month']}" + ("  (sample data)" if s["sample_data"] else ""),
             f"Changes checked: {s['changes_checked']}   stopped: {s['changes_stopped']}", ""]
    for i, c in enumerate(s["stops"], 1):
        ways = [w.replace("_", " ") for w in ("too_much", "too_little", "charged", "turned_away") if c[w]]
        lines += [
            f"Stopped change {i}: {c['outcome']}",
            f"  looked like:      {', '.join(c['patterns']) or 'no known pattern'}"
            + ("  (+ some not explained)" if c["unexplained"] and c["patterns"] else ""),
            f"  field changed:    {', '.join(c['field_changes']) or 'none'}",
            f"  apps affected:    {c['apps_affected']}",
            f"  rules broken:     {', '.join(c['pack_rules_broken']) or 'no pack rules'}"
            + (f" + {c['own_rules_broken']} of your own" if c["own_rules_broken"] else ""),
            f"  payments wrong:   {c['share_wrong_pct']}%  ({', '.join(ways) or 'no money moved wrongly'})",
            f"  your tests:       {'passed' if c['unit_tests_passed'] else 'failed or not run'}",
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


def unlock(path: Path, identity: Path) -> dict:
    done = subprocess.run([need_age(), "--decrypt", "--identity", str(identity), str(path)],
                          capture_output=True)
    if done.returncode:
        raise SystemExit(f"Countersign: couldn't open {path}: {done.stderr.decode().strip()}")
    summary = json.loads(done.stdout)
    if summary.get("format") != FORMAT:
        raise SystemExit(f"Countersign: {path} isn't a {FORMAT} summary")
    return summary


WAYS = ("too_much", "too_little", "charged", "turned_away")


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
        if not c["unexplained"]:
            continue
        rules = ", ".join(c["pack_rules_broken"]) or "—"
        if c["own_rules_broken"]:
            rules += f" + {c['own_rules_broken']} own"
        unknown.append([", ".join(c["field_changes"]) or "—", rules, f"{c['share_wrong_pct']}%",
                        ", ".join(w.replace("_", " ") for w in WAYS if c[w]) or "—", c["outcome"]])
    return {
        "summaries": len(summaries),
        "sample": sum(1 for s in summaries if s["sample_data"]),
        "months": sorted({s["month"] for s in summaries}),
        "checked": sum(s["changes_checked"] for s in summaries),
        "stopped": len(stops),
        "tests_passed": sum(c["unit_tests_passed"] for c in stops),
        "tables": [("Bug patterns", "Pattern", table(lambda c: c["patterns"] or ["none matched"])),
                   ("Kinds of API change", "Change", table(lambda c: c["field_changes"])),
                   ("Pack rules broken", "Rule", table(lambda c: c["pack_rules_broken"]))],
        "unknown": unknown,
    }


OUTCOMES = ["Stopped", "Fixed", "Signed", "Still stopped"]
UNKNOWN_HEAD = ["Field changed", "Rules broken", "Wrong", "Which way", "Outcome"]
UNKNOWN_NOTE = "These are what the library should learn next. Look at them with the team during the pilot."


def report(summaries: list[dict]) -> str:
    """The combined report as Markdown, for the terminal or a file."""
    d = combine(summaries)
    lines = ["# What Countersign learned", "",
             f"Summaries: {d['summaries']} ({d['sample']} on sample data)  ",
             f"Changes checked: {d['checked']:,}  ",
             f"Changes stopped: {d['stopped']:,}  ",
             f"Stopped although the team's own tests passed: {d['tests_passed']:,}", ""]
    if not d["stopped"]:
        return "\n".join(lines + ["No stopped changes yet."]) + "\n"

    def md(head: list, rows: list[list], right: int) -> list[str]:
        return (["| " + " | ".join(head) + " |", "|" + "---|" * (len(head) - right) + "---:|" * right]
                + ["| " + " | ".join(str(v) for v in r) + " |" for r in rows])

    for title, by, rows in d["tables"]:
        lines += [f"## {title}", ""] + (md([by] + OUTCOMES, rows, 4) if rows else ["None in these summaries."]) + [""]
    lines += ["## Not explained by any pattern", "", UNKNOWN_NOTE, ""]
    lines += md(UNKNOWN_HEAD, d["unknown"], 0) if d["unknown"] else ["None: every stop matched a known pattern."]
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
             ("Stopped although their tests passed", d["tests_passed"]), ("Not explained by a pattern", len(d["unknown"]))]
    body = [f"<h1>What Countersign learned</h1>",
            f"<p class=sub>{e(d['summaries'])} summaries, {e(span)}"
            + (f" &middot; {e(d['sample'])} on sample data" if d["sample"] else "") + "</p>",
            "<dl class=stats>" + "".join(f"<div><dt>{e(k)}</dt><dd>{e(f'{v:,}')}</dd></div>" for k, v in stats) + "</dl>"]
    if not d["stopped"]:
        body.append("<p>No stopped changes yet.</p>")
    else:
        body += ["<h2>Not explained by any pattern</h2>", f"<p class=note>{e(UNKNOWN_NOTE)}</p>",
                 tbl(UNKNOWN_HEAD, d["unknown"], 99) if d["unknown"] else "<p>None: every stop matched a known pattern.</p>"]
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


def last_month() -> str:
    now = datetime.now(timezone.utc)
    return f"{now.year - 1}-12" if now.month == 1 else f"{now.year}-{now.month - 1:02d}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="write this month's summary and lock it")
    b.add_argument("--ledger", required=True, type=Path)
    b.add_argument("--month", default=last_month(), help="YYYY-MM, default last month")
    b.add_argument("--out-dir", default=Path("share"), type=Path)
    b.add_argument("--preview", action="store_true", help="only show the summary; write and lock nothing")
    o = sub.add_parser("open", help="unlock summaries with the private key and show them in the browser")
    o.add_argument("files", nargs="*", type=Path, help="locked summaries, default every .age file in shares/")
    o.add_argument("--key", default=Path.home() / "countersign-share-key.txt", type=Path,
                   help="the private key file, default ~/countersign-share-key.txt")
    o.add_argument("--text", action="store_true", help="print the report here instead of opening a page")
    o.add_argument("--out", type=Path, help="write the report as Markdown to this file")
    args = parser.parse_args()

    if args.command == "open":
        files = args.files or sorted(Path("shares").glob("*.age"))
        if not files:
            raise SystemExit("Countersign: no locked summaries found. Save the .age files you receive in a "
                             "shares/ folder here, or name them: share open path/to/file.age")
        if not args.key.is_file():
            raise SystemExit(f"Countersign: no private key at {args.key}. Point to it with --key.")
        summaries = [unlock(f, args.key) for f in files]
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
            print(paint(f"Opened {len(files)} summaries. Report: {out}", "green"))
            webbrowser.open(out.resolve().as_uri())
        return 0

    if not re.fullmatch(r"\d{4}-\d{2}", args.month):
        raise SystemExit("Countersign: --month must look like 2026-11")
    if not args.ledger.is_file():
        raise SystemExit(f"Countersign: no audit ledger at {args.ledger}. It's the ledger.jsonl file on your "
                         "audit-trail branch. Run this in your repo folder: mkdir -p share && "
                         "git show origin/audit-trail:ledger.jsonl > share/ledger.jsonl")
    summary = build(read_ledger(args.ledger), args.month)
    print(plain(summary))
    if args.preview:
        return 0

    mode = setting(load_config("."))
    if mode == "auto":
        print(paint("share: auto isn't available yet. Use share: manual.", "red"))
        return 1
    if mode != "manual":
        print(paint("Sharing is off. To turn it on, set `share: manual` in countersign.yaml on your "
                    "main branch. To only see the summary, add --preview.", "red"))
        return 1

    plain_file = args.out_dir / f"countersign-share-{args.month}.json"
    plain_file.parent.mkdir(parents=True, exist_ok=True)
    # Keep summaries out of the team's git history, whatever their own .gitignore says.
    (args.out_dir / ".gitignore").write_text("# Written by countersign share: never commit summaries.\n*\n")
    plain_file.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    locked = lock(summary, SHARE_KEY, args.out_dir / f"countersign-share-{args.month}.age")
    print(paint(f"Exactly what's inside: {plain_file}", "dim"))
    print(paint(f"Locked summary: {locked}. Send it by email or upload; only Countersign can open it.", "green"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
