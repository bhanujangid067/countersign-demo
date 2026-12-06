"""`countersign share`: one anonymous monthly summary, locked so only Countersign can read it."""

import json
import shutil
import subprocess
import sys

import pytest

from conftest import ROOT, run_check
from test_refund_demo import make_rupees_change
from countersign import share
from countersign.audit import append

ENV = {"PATH": "/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin", "NO_COLOR": "1"}
needs_age = pytest.mark.skipif(not shutil.which("age"), reason="the age tool isn't installed")

# Everything a customer's record holds that must never leave: if any of these shows up in a
# summary, the allowlist has a hole.
SECRETS = ["acme-payments", "4821", "9f3c2e1d0b", "refunds-v3", "Acme Merchant Portal", "Acme Wallet",
           "priya-payments-lead", "approved because of the Diwali sale", "ord_7731", "13999900",
           "acme-vip-cashback-rule", "vip cashback can't exceed", "acme-secret-bug", "private/packs",
           "cs-4821-9f3c2e1"]


def record(pr="4821", verdict="stopped", when="2026-11-14T10:00:00+00:00", **money):
    """An audit record shaped like report.py writes it, full of things that must stay private."""
    return {
        "audit_id": f"cs-{pr}-9f3c2e1-20261114T100000Z", "created_at": when, "repo": "acme-payments/refunds",
        "pull_request": pr, "commit": "9f3c2e1d0b" + "0" * 30, "api": "refunds-v3",
        "checks_run": {
            "normal_tests": "passed",
            "who_will_break": {"passed": False, "callers_checked": 9,
                               "callers_affected": ["Acme Merchant Portal", "Acme Wallet"],
                               "field_changes": ["unit", "description"]},
            "is_the_money_right": {
                "passed": False, "replayed": 52000, "wrong": 1300, "over_refund_paise": 13999900,
                "under_refund_paise": 0, "charged_paise": 0, "not_sent_paise": 0,
                "over_refund_by_caller": {"Acme Wallet": {"wrong": 1300, "over_refund_paise": 13999900}},
                "rules": [{"id": "acme-vip-cashback-rule", "check": "refund_out <= paid",
                           "message": "vip cashback can't exceed", "broken": 4},
                          {"id": "india-refund-not-negative", "check": "refund_out >= 0", "message": "x", "broken": 2},
                          {"id": "india-imps-per-transaction-limit", "check": "x", "message": "x", "broken": 0}],
                "examples": [{"order": "ord_7731", "caller": "Acme Wallet", "paid_paise": 13999900}],
                "diagnosis": {"causes": [{"id": "minor-read-as-major", "name": "x", "explains": 1000},
                                         {"id": "acme-secret-bug", "name": "x", "explains": 200}],
                              "unexplained": 100, "total": 1300},
                **money},
        },
        "sign_off": {"needed": True, "approver_role": "payments lead", "approver_github_user": "priya-payments-lead",
                     "approved_by": "priya-payments-lead" if verdict == "approved" else None,
                     "reason": "approved because of the Diwali sale" if verdict == "approved" else None},
        "verdict": verdict,
        "evidence": {"pack:acme": {"path": "private/packs/acme.yaml", "sha256": "ab" * 32}},
    }


def test_nothing_private_reaches_the_summary():
    summary = share.build([record(), record(verdict="approved", when="2026-11-14T11:00:00+00:00")], "2026-11")
    text = json.dumps(summary) + share.plain(summary)
    for secret in SECRETS:
        assert secret not in text, secret


def test_the_summary_keeps_what_the_library_can_learn_from():
    [stop] = share.build([record()], "2026-11")["stops"]
    assert stop["patterns"] == ["minor-read-as-major", "team-pattern"]   # private pattern: not named
    assert stop["unexplained"] is True
    assert stop["field_changes"] == ["description", "unit"]
    assert stop["apps_affected"] == 2
    assert stop["pack_rules_broken"] == ["india-refund-not-negative"]    # public pack rule: named
    assert stop["own_rules_broken"] == 1                                   # the team's own: counted only
    assert stop["share_wrong_pct"] == 2.5                                  # not 1,300 of 52,000
    assert (stop["too_much"], stop["too_little"], stop["unit_tests_passed"]) == (True, False, True)


def test_a_change_is_counted_once_with_the_outcome_of_its_last_run():
    records = [record("1"), record("1", "all clear", "2026-11-14T12:00:00+00:00"),    # fixed
               record("2"), record("2", "approved", "2026-11-15T09:00:00+00:00"),     # signed
               record("3"),                                                           # still stopped
               record("4", "all clear")]                                              # never stopped
    summary = share.build(records, "2026-11")
    assert (summary["changes_checked"], summary["changes_stopped"]) == (4, 3)
    assert [s["outcome"] for s in summary["stops"]] == ["fixed", "signed", "still stopped"]


def test_only_the_chosen_month_is_summarised():
    records = [record("1", when="2026-10-31T23:59:00+00:00"), record("2"), record("3", when="2026-12-01T00:00:00+00:00")]
    assert share.build(records, "2026-11")["changes_checked"] == 1


def test_a_real_audit_record_names_the_kind_of_field_change(head, tmp_path):
    """End to end: the rupees change records 'unit' in the audit record, and share passes it on."""
    make_rupees_change(head)
    run_check("check_callers", ROOT, head, tmp_path / "callers.json")
    run_check("check_money", ROOT, head, tmp_path / "money.json")
    subprocess.run([sys.executable, "-m", "countersign.report", "--callers", str(tmp_path / "callers.json"),
                    "--money", str(tmp_path / "money.json"), "--out-dir", str(tmp_path)],
                   cwd=ROOT, capture_output=True, text=True, env=ENV)
    audit = json.loads((tmp_path / "audit.json").read_text())
    assert "unit" in audit["checks_run"]["who_will_break"]["field_changes"]
    month = audit["created_at"][:7]
    [stop] = share.build([audit], month)["stops"]
    assert stop["patterns"] == ["minor-read-as-major"] and "unit" in stop["field_changes"]
    assert "paise" not in json.dumps(stop) and "rupees" not in json.dumps(stop)   # kinds, not values


def run_share(*args, cwd):
    return subprocess.run([sys.executable, "-m", "countersign.share", *args], cwd=cwd,
                          capture_output=True, text=True, env={**ENV, "PYTHONPATH": str(ROOT)})


@pytest.mark.parametrize("setting", ["", "share: off\n", "share: false\n"])
def test_sharing_is_off_unless_turned_on(tmp_path, setting):
    (tmp_path / "countersign.yaml").write_text("api_name: x\n" + setting)
    append(tmp_path / "ledger.jsonl", record())
    run = run_share("build", "--ledger", "ledger.jsonl", "--month", "2026-11", cwd=tmp_path)
    assert run.returncode == 1 and "Sharing is off" in run.stdout
    assert not (tmp_path / "share").exists()
    preview = run_share("build", "--ledger", "ledger.jsonl", "--month", "2026-11", "--preview", cwd=tmp_path)
    assert preview.returncode == 0 and "minor-read-as-major" in preview.stdout
    assert not (tmp_path / "share").exists()


def test_manual_writes_the_plain_summary_the_team_can_read(tmp_path):
    (tmp_path / "countersign.yaml").write_text("api_name: x\nshare: manual\n")
    append(tmp_path / "ledger.jsonl", record())
    run = run_share("build", "--ledger", "ledger.jsonl", "--month", "2026-11", cwd=tmp_path)
    assert run.returncode == 0, run.stdout + run.stderr
    written = json.loads((tmp_path / "share" / "countersign-share-2026-11.json").read_text())
    assert (tmp_path / "share" / ".gitignore").read_text().splitlines()[-1] == "*"   # never committed
    assert written["format"] == share.FORMAT and written["changes_stopped"] == 1


@needs_age
def test_only_the_private_key_opens_a_locked_summary(tmp_path):
    keys = []
    for name in ("ours", "someone-else"):
        subprocess.run(["age-keygen", "-pq=false", "-o", str(tmp_path / name)], capture_output=True, check=True)
        keys.append(next(l.split(": ")[1] for l in (tmp_path / name).read_text().splitlines() if "public key" in l))
    summary = share.build([record()], "2026-11")
    locked = share.lock(summary, keys[0], tmp_path / "s.age")
    assert b"minor-read-as-major" not in locked.read_bytes()
    assert share.unlock(locked, tmp_path / "ours") == summary
    with pytest.raises(SystemExit):
        share.unlock(locked, tmp_path / "someone-else")


def test_a_bad_public_key_is_refused(tmp_path):
    with pytest.raises(SystemExit):
        share.lock({"format": share.FORMAT}, "not-a-key", tmp_path / "s.age")


def test_the_report_puts_unexplained_stops_first_in_line_to_learn():
    a = share.build([record("1"), record("1", "all clear", "2026-11-14T12:00:00+00:00")], "2026-11")
    b = share.build([record("9")], "2026-11")
    text = share.report([a, b])
    assert "Changes stopped: 2" in text
    assert "| minor-read-as-major | 2 | 1 | 0 | 1 |" in text
    assert "| unit | 2 |" in text
    assert "## Not explained by any pattern" in text and text.count("% | too much |") == 2


def test_countersign_ships_a_valid_classic_public_key():
    """Classic (not post-quantum), so teams on older age versions can still lock to it."""
    assert share.AGE_KEY.match(share.SHARE_KEY) and not share.SHARE_KEY.startswith("age1pq1")


@needs_age
def test_manual_locks_a_copy_with_countersigns_key(tmp_path):
    (tmp_path / "countersign.yaml").write_text("api_name: x\nshare: manual\n")
    append(tmp_path / "ledger.jsonl", record())
    run = run_share("build", "--ledger", "ledger.jsonl", "--month", "2026-11", cwd=tmp_path)
    assert run.returncode == 0, run.stdout + run.stderr
    locked = (tmp_path / "share" / "countersign-share-2026-11.age").read_bytes()
    assert locked.startswith(b"age-encryption.org/v1") and b"minor-read-as-major" not in locked


def test_an_empty_table_says_so_in_words():
    old = record()
    old["checks_run"]["who_will_break"]["field_changes"] = []
    text = share.report([share.build([old], "2026-11")])
    assert "## Kinds of API change\n\nNone in these summaries." in text


def test_a_missing_ledger_is_an_error_not_an_empty_summary(tmp_path):
    run = run_share("build", "--ledger", "nope.jsonl", "--preview", cwd=tmp_path)
    assert run.returncode == 1 and "no audit ledger at nope.jsonl" in run.stderr


def test_the_page_escapes_whatever_a_summary_file_says():
    """Summaries come from outside: a tampered one must not run code in the report page."""
    evil = share.build([record()], "2026-11")
    evil["stops"][0]["patterns"] = ['<script>alert(1)</script>']
    evil["stops"][0]["field_changes"] = ['<img src=x onerror=alert(1)>']
    evil["stops"][0]["unexplained"] = True
    html = share.page([evil])
    assert "<script>alert" not in html and "<img src=x" not in html
    assert "&lt;script&gt;" in html
    assert "default-src 'none'" in html          # and the page may not load or run anything anyway


@needs_age
def test_open_finds_shares_and_the_key_by_itself(tmp_path, monkeypatch):
    subprocess.run(["age-keygen", "-pq=false", "-o", str(tmp_path / "key.txt")], capture_output=True, check=True)
    public = next(l.split(": ")[1] for l in (tmp_path / "key.txt").read_text().splitlines() if "public key" in l)
    (tmp_path / "shares").mkdir()
    share.lock(share.build([record()], "2026-11"), public, tmp_path / "shares" / "a.age")
    run = run_share("open", "--key", str(tmp_path / "key.txt"), "--text", cwd=tmp_path)
    assert run.returncode == 0 and "Changes stopped: 1" in run.stdout, run.stderr


def test_open_says_what_is_missing(tmp_path):
    run = run_share("open", "--key", "nope", cwd=tmp_path)
    assert run.returncode == 1 and "no locked summaries found" in run.stderr
    (tmp_path / "shares").mkdir()
    (tmp_path / "shares" / "a.age").write_text("x")
    run = run_share("open", "--key", str(tmp_path / "nope"), cwd=tmp_path)
    assert run.returncode == 1 and "no private key at" in run.stderr
