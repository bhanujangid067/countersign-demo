"""`countersign share`: one short monthly summary with nothing sensitive in it, locked so only Countersign can read it."""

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


def make_key(path):
    """A classic age key, on any age version: 1.3+ needs -pq=false for one, older versions don't know the flag
    (and only make classic keys)."""
    run = subprocess.run(["age-keygen", "-pq=false", "-o", str(path)], capture_output=True)
    if run.returncode:
        subprocess.run(["age-keygen", "-o", str(path)], capture_output=True, check=True)
    return next(l.split(": ")[1] for l in path.read_text().splitlines() if "public key" in l)

# Everything a customer's record holds that must never leave: if any of these shows up in a
# summary, the allowlist has a hole.
SECRETS = ["acme-payments", "4821", "9f3c2e1d0b", "refunds-v3", "Acme Merchant Portal", "Acme Wallet",
           "priya-payments-lead", "approved because of the Diwali sale", "ord_7731", "13999900",
           "acme-vip-cashback-rule", "vip cashback can't exceed", "acme-secret-bug", "private/packs",
           "cs-4821-9f3c2e1"]


def record(pr="4821", verdict="stopped", when="2026-11-14T10:00:00+00:00", **money):
    """An audit record shaped like report.py writes it, full of things that must stay private."""
    return {
        "record_version": 2,
        "audit_id": f"cs-{pr}-9f3c2e1-{when}", "created_at": when, "repo": "acme-payments/refunds",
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


def test_a_field_nobody_picked_never_reaches_the_summary():
    """The allowlist, tested as a rule: a secret under a new key at every level of a record stays out."""
    leak = "NEW-FIELD-SECRET"
    r = record()
    r["new"] = leak
    for part in (r["checks_run"], r["checks_run"]["who_will_break"], r["checks_run"]["is_the_money_right"],
                 r["checks_run"]["is_the_money_right"]["diagnosis"], r["checks_run"]["is_the_money_right"]["rules"][1],
                 r["checks_run"]["is_the_money_right"]["diagnosis"]["causes"][0], r["sign_off"]):
        part["new"] = leak
    summary = share.build([r], "2026-11")
    assert leak not in json.dumps(summary) + share.plain(summary)


def test_the_summary_has_exactly_these_fields():
    """A change to what is sent must be a deliberate change to this test, too."""
    summary = share.build([record()], "2026-11")
    assert set(summary) == {"format", "summary_id", "month", "sample_data", "changes_checked", "changes_stopped", "stops"}
    assert set(summary["stops"][0]) == {
        "patterns", "diagnosis", "unexplained_pct", "field_changes", "apps_affected", "pack_rules_broken",
        "own_rules_broken", "share_wrong_pct", "too_much", "too_little", "charged", "turned_away", "unit_tests", "outcome"}
    assert share.validate(summary) is None


def test_the_summary_keeps_what_the_library_can_learn_from():
    [stop] = share.build([record()], "2026-11")["stops"]
    assert stop["patterns"] == ["minor-read-as-major", "team-pattern"]   # private pattern: not named
    assert stop["diagnosis"] == "diagnosed" and stop["unexplained_pct"] == 8      # 100 of 1,300
    assert stop["field_changes"] == ["description", "unit"]
    assert stop["apps_affected"] == 2
    assert stop["pack_rules_broken"] == ["india-refund-not-negative"]    # public pack rule: named
    assert stop["own_rules_broken"] == 1                                   # the team's own: counted only
    assert stop["share_wrong_pct"] == 2.5                                  # not 1,300 of 52,000
    assert (stop["too_much"], stop["too_little"], stop["unit_tests"]) == (True, False, "passed")


def test_only_countersigns_fixed_list_of_ids_is_named():
    """A team's rule is never named, even one in a pack file on disk or one that reuses a public id."""
    r = record()
    rules = r["checks_run"]["is_the_money_right"]["rules"]
    rules.append({"id": "india-upi-mdr", "check": "x", "message": "x", "broken": 1, "private": True})
    rules.append({"id": "acme-rule-in-countersign-packs", "check": "x", "message": "x", "broken": 1})
    [stop] = share.build([r], "2026-11")["stops"]
    assert stop["pack_rules_broken"] == ["india-refund-not-negative"] and stop["own_rules_broken"] == 3


def test_the_fixed_lists_match_what_ships():
    assert share.PUBLIC_PATTERNS == share.shipped_pattern_ids()
    assert share.PUBLIC_RULES == share.shipped_rule_ids()


def test_an_old_record_is_not_diagnosed_rather_than_unexplained():
    """Records from before diagnosis existed (e.g. a re-run of an old run) mustn't fill the learn-next list."""
    old = record()
    del old["record_version"]
    del old["checks_run"]["is_the_money_right"]["diagnosis"]
    [stop] = share.build([old], "2026-11")["stops"]
    assert (stop["diagnosis"], stop["patterns"], stop["unexplained_pct"]) == ("older record", [], 0)
    assert stop["unit_tests"] == "not run"     # old records said "passed" whatever happened
    assert "not diagnosed (an audit record from an older Countersign)" in share.plain(share.build([old], "2026-11"))
    d = share.combine([share.build([old], "2026-11")])
    assert d["unknown"] == [] and d["not_diagnosed"] == 1


def test_a_failed_replay_is_not_called_an_older_record():
    """check_money writes diagnosis None when it can't trust the replay: that's not an old record."""
    r = record()
    r["checks_run"]["is_the_money_right"].update(diagnosis=None, wrong=0, error="replay data is missing")
    summary = share.build([r], "2026-11")
    assert summary["stops"][0]["diagnosis"] == "replay failed"
    assert "the replay couldn't be trusted" in share.plain(summary)
    d = share.combine([summary])
    assert d["unknown"] == [] and d["tables"][0][2][0][0] == "not diagnosed (replay failed)"


def test_a_stop_with_no_wrong_payments_isnt_called_unmatched():
    """A stop for a caller that breaks, with the money right, has nothing to diagnose."""
    r = record()
    r["checks_run"]["is_the_money_right"].update(wrong=0, diagnosis={"causes": [], "unexplained": 0, "total": 0})
    summary = share.build([r], "2026-11")
    assert "nothing to diagnose" in share.plain(summary)
    assert share.combine([summary])["tables"][0][2][0][0] == "no wrong payments"


def test_only_stops_mostly_unexplained_are_in_line_to_learn():
    mostly = record("2")
    mostly["checks_run"]["is_the_money_right"]["diagnosis"] = {"causes": [], "unexplained": 1300, "total": 1300}
    d = share.combine([share.build([record("1"), mostly], "2026-11")])
    assert len(d["unknown"]) == 1 and d["unknown"][0][2] == "100%"    # 8% unexplained isn't listed


def test_the_test_result_has_three_states():
    for given, said in (("passed", "passed"), ("success", "passed"), ("failed", "failed"), ("failure", "failed"),
                        ("not run", "not run"), ("skipped", "not run"), (None, "not run")):
        r = record()
        r["checks_run"]["normal_tests"] = given
        assert share.build([r], "2026-11")["stops"][0]["unit_tests"] == said, given


def test_a_change_is_counted_once_with_the_outcome_of_its_last_run():
    records = [record("1"), record("1", "all clear", "2026-11-14T12:00:00+00:00"),    # fixed
               record("2"), record("2", "approved", "2026-11-15T09:00:00+00:00"),     # signed
               record("3"),                                                           # still stopped
               record("4", "all clear")]                                              # never stopped
    summary = share.build(records, "2026-11")
    assert (summary["changes_checked"], summary["changes_stopped"]) == (4, 3)
    assert [s["outcome"] for s in summary["stops"]] == ["fixed", "signed", "still stopped"]


def test_a_change_fixed_next_month_counts_as_fixed_once():
    records = [record("1", when="2026-11-30T10:00:00+00:00"), record("1", "all clear", "2026-12-02T10:00:00+00:00")]
    nov, dec = share.build(records, "2026-11"), share.build(records, "2026-12")
    assert [s["outcome"] for s in nov["stops"]] == ["fixed"]
    assert dec["changes_stopped"] == 0 and dec["changes_checked"] == 1


def test_only_the_chosen_month_is_summarised():
    records = [record("1", when="2026-10-31T23:59:00+00:00"), record("2"), record("3", when="2026-12-01T00:00:00+00:00")]
    assert share.build(records, "2026-11")["changes_checked"] == 1


def test_the_same_month_gives_the_same_id():
    records = [record("1"), record("2", when="2026-11-20T10:00:00+00:00")]
    a, b = share.build(records, "2026-11"), share.build(list(reversed(records)), "2026-11")
    assert a["summary_id"] == b["summary_id"] != share.build(records[:1], "2026-11")["summary_id"]
    assert "cs-1" not in a["summary_id"]


def test_empty_months_from_two_teams_are_not_duplicates():
    a, b = share.build([], "2026-11"), share.build([], "2026-11")
    assert a["summary_id"] != b["summary_id"] and share.validate(a) is None


def test_a_real_audit_record_names_the_kind_of_field_change(head, tmp_path):
    """End to end: the rupees change records 'unit' in the audit record, and share passes it on."""
    make_rupees_change(head)
    run_check("check_callers", ROOT, head, tmp_path / "callers.json")
    run_check("check_money", ROOT, head, tmp_path / "money.json")
    subprocess.run([sys.executable, "-m", "countersign.report", "--callers", str(tmp_path / "callers.json"),
                    "--money", str(tmp_path / "money.json"), "--out-dir", str(tmp_path), "--tests", "success"],
                   cwd=ROOT, capture_output=True, text=True, env=ENV)
    audit = json.loads((tmp_path / "audit.json").read_text())
    assert "unit" in audit["checks_run"]["who_will_break"]["field_changes"]
    assert audit["record_version"] == 2 and audit["checks_run"]["normal_tests"] == "passed"
    assert len(audit["base_commit"]) == 40      # the repo is a git checkout
    month = audit["created_at"][:7]
    [stop] = share.build([audit], month)["stops"]
    assert stop["patterns"] == ["minor-read-as-major"] and "unit" in stop["field_changes"]
    assert stop["diagnosis"] == "diagnosed" and stop["unit_tests"] == "passed"
    assert "paise" not in json.dumps(stop) and "rupees" not in json.dumps(stop)   # kinds, not values


def test_report_says_not_run_unless_told(head, tmp_path):
    run_check("check_callers", ROOT, head, tmp_path / "callers.json")
    run_check("check_money", ROOT, head, tmp_path / "money.json")
    subprocess.run([sys.executable, "-m", "countersign.report", "--callers", str(tmp_path / "callers.json"),
                    "--money", str(tmp_path / "money.json"), "--out-dir", str(tmp_path)],
                   cwd=ROOT, capture_output=True, text=True, env=ENV)
    assert json.loads((tmp_path / "audit.json").read_text())["checks_run"]["normal_tests"] == "not run"


# ---------- the command, in a real git repo with an origin ----------

def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={**ENV, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t", "HOME": str(cwd)})


def team_repo(tmp_path, setting="", records=(), ledger_branch=True):
    """A team's repo as a clone: countersign.yaml on main, the ledger on audit-trail, both on origin."""
    origin, work = tmp_path / "origin", tmp_path / "work"
    origin.mkdir()
    git("init", "-q", "-b", "main", cwd=origin)
    (origin / "countersign.yaml").write_text("api_name: x\n" + setting)
    git("add", ".", cwd=origin)
    git("commit", "-qm", "config", cwd=origin)
    if ledger_branch:
        git("checkout", "-q", "-b", "audit-trail", cwd=origin)
        for r in records or [record()]:
            append(origin / "ledger.jsonl", r)
        git("add", ".", cwd=origin)
        git("commit", "-qm", "ledger", cwd=origin)
        git("checkout", "-q", "main", cwd=origin)
    git("clone", "-q", str(origin), str(work), cwd=tmp_path)
    return work


def run_share(*args, cwd):
    return subprocess.run([sys.executable, "-m", "countersign.share", *args], cwd=cwd,
                          capture_output=True, text=True, env={**ENV, "PYTHONPATH": str(ROOT), "HOME": str(cwd)})


@pytest.mark.parametrize("setting", ["", "share: off\n", "share: false\n"])
def test_sharing_is_off_unless_turned_on(tmp_path, setting):
    work = team_repo(tmp_path, setting)
    run = run_share("build", "--month", "2026-11", cwd=work)
    assert run.returncode == 1 and "Sharing is off" in run.stdout
    assert not (work / "share").exists()
    preview = run_share("build", "--month", "2026-11", "--preview", cwd=work)
    assert preview.returncode == 0 and "minor-read-as-major" in preview.stdout
    assert not (work / "share").exists()


def test_only_the_default_branch_can_turn_sharing_on(tmp_path):
    """Turning it on in the working copy, or on a branch, does nothing: main still says off."""
    work = team_repo(tmp_path, "share: off\n")
    (work / "countersign.yaml").write_text("api_name: x\nshare: manual\n")              # not committed
    assert "Sharing is off" in run_share("build", "--month", "2026-11", cwd=work).stdout
    git("checkout", "-q", "-b", "feature", cwd=work)
    git("commit", "-qam", "turn it on", cwd=work)                                       # committed on a branch
    assert "Sharing is off" in run_share("build", "--month", "2026-11", cwd=work).stdout
    assert not (work / "share").exists()


def test_without_a_default_branch_sharing_stays_off(tmp_path):
    work = team_repo(tmp_path, "share: manual\n")
    run = run_share("build", "--month", "2026-11", "--base-ref", "origin/nope", cwd=work)
    assert run.returncode == 1 and "couldn't read countersign.yaml from origin/nope" in run.stderr


def test_an_edited_ledger_is_refused(tmp_path):
    work = team_repo(tmp_path, "share: manual\n")
    lines = subprocess.run(
        ["git", "show", "origin/audit-trail:ledger.jsonl"], cwd=work, capture_output=True, text=True, check=True
    ).stdout.replace("acme-payments/refunds", "acme/other")
    (work / "copy.jsonl").write_text(lines)
    run = run_share("build", "--month", "2026-11", "--ledger", "copy.jsonl", "--preview", cwd=work)
    assert run.returncode == 1 and "doesn't check out" in run.stderr


def test_a_missing_ledger_is_an_error_not_an_empty_summary(tmp_path):
    work = team_repo(tmp_path, ledger_branch=False)
    run = run_share("build", "--preview", cwd=work)
    assert run.returncode == 1 and "couldn't read ledger.jsonl from origin/audit-trail" in run.stderr
    run = run_share("build", "--ledger", "nope.jsonl", "--preview", cwd=work)
    assert run.returncode == 1 and "no audit ledger at nope.jsonl" in run.stderr


@needs_age
def test_manual_writes_the_plain_summary_the_team_can_read(tmp_path):
    work = team_repo(tmp_path, "share: manual\n")
    run = run_share("build", "--month", "2026-11", cwd=work)
    assert run.returncode == 0, run.stdout + run.stderr
    written = json.loads((work / "share" / "countersign-share-2026-11.json").read_text())
    assert (work / "share" / ".gitignore").read_text().splitlines()[-1] == "*"   # never committed
    assert written["format"] == share.FORMAT and written["changes_stopped"] == 1
    assert sorted(p.name for p in (work / "share").iterdir()) == sorted([
        ".gitignore", "countersign-share-2026-11.json", f"countersign-share-2026-11-{share.SHARE_KEY_ID}.age"])


@needs_age
def test_manual_locks_a_copy_with_countersigns_key(tmp_path):
    work = team_repo(tmp_path, "share: manual\n")
    run = run_share("build", "--month", "2026-11", cwd=work)
    assert run.returncode == 0, run.stdout + run.stderr
    locked = (work / "share" / f"countersign-share-2026-11-{share.SHARE_KEY_ID}.age").read_bytes()
    assert locked.startswith(b"age-encryption.org/v1") and b"minor-read-as-major" not in locked


# ---------- locking, opening and the report ----------

@needs_age
def test_only_the_private_key_opens_a_locked_summary(tmp_path):
    ours, theirs = make_key(tmp_path / "ours"), make_key(tmp_path / "someone-else")
    summary = share.build([record()], "2026-11")
    locked = share.lock(summary, ours, tmp_path / "s.age")
    assert b"minor-read-as-major" not in locked.read_bytes()
    assert share.unlock(locked, share.load_key(tmp_path / "ours")) == summary
    with pytest.raises(SystemExit):
        share.unlock(locked, share.load_key(tmp_path / "someone-else"))
    assert theirs != ours


def test_a_bad_public_key_is_refused(tmp_path):
    with pytest.raises(SystemExit):
        share.lock({"format": share.FORMAT}, "not-a-key", tmp_path / "s.age")


def test_a_summary_from_outside_is_checked_field_by_field():
    good = share.build([record()], "2026-11")
    assert share.validate(good) is None
    bad = []
    for change in (lambda s: s.update(extra=1), lambda s: s.pop("stops"), lambda s: s.update(month="2026-13"),
                   lambda s: s.update(changes_stopped=5), lambda s: s.update(summary_id="x"),
                   lambda s: s["stops"][0].update(patterns=["\x1b]52;c;ZXZpbA==\x07"]),
                   lambda s: s["stops"][0].update(field_changes=["<script>"]),
                   lambda s: s["stops"][0].update(pack_rules_broken=["acme-rule"]),
                   lambda s: s["stops"][0].update(too_much="yes"), lambda s: s["stops"][0].update(apps_affected=-1),
                   lambda s: s["stops"][0].update(share_wrong_pct=101), lambda s: s["stops"][0].update(outcome="x"),
                   lambda s: s["stops"][0].update(unit_tests=True), lambda s: s["stops"][0].pop("outcome")):
        s = json.loads(json.dumps(good))
        change(s)
        bad.append(share.validate(s))
    assert all(bad), bad
    assert share.validate([]) and share.validate(None)


@needs_age
def test_open_skips_bad_files_and_counts_a_summary_once(tmp_path):
    public = make_key(tmp_path / "key.txt")
    key = share.load_key(tmp_path / "key.txt")
    good = share.build([record()], "2026-11")
    share.lock(good, public, tmp_path / "a.age")
    share.lock(good, public, tmp_path / "a-again.age")                 # the same summary sent twice
    evil = json.loads(json.dumps(good))
    evil["stops"][0]["patterns"] = ["\x1b[2J"]
    share.lock(evil, public, tmp_path / "evil.age")
    (tmp_path / "junk.age").write_text("x")
    summaries, skipped = share.unlock_all(sorted(tmp_path.glob("*.age")), key)
    assert summaries == [good] and len(skipped) == 3
    assert "\x1b" not in "".join(skipped)


@needs_age
def test_a_newer_version_of_the_same_month_is_flagged(tmp_path):
    public = make_key(tmp_path / "key.txt")
    early = share.build([record("1")], "2026-11")                                     # still stopped
    late = share.build([record("1"), record("1", "all clear", "2026-12-02T10:00:00+00:00")], "2026-11")  # fixed
    assert early["summary_id"] == late["summary_id"] and early != late
    share.lock(early, public, tmp_path / "a.age")
    share.lock(late, public, tmp_path / "b.age")
    summaries, skipped = share.unlock_all([tmp_path / "a.age", tmp_path / "b.age"], share.load_key(tmp_path / "key.txt"))
    assert len(summaries) == 1 and "another version" in skipped[0]


def test_error_text_is_made_safe_to_print():
    assert share.printable("bad \x1b]52;c;ZXZpbA==\x07 header\n") == "bad ?]52;c;ZXZpbA==? header?"


def test_a_ledger_line_that_isnt_json_is_refused(tmp_path):
    work = team_repo(tmp_path)
    (work / "bad.jsonl").write_text("{not json\n")
    run = run_share("build", "--ledger", "bad.jsonl", "--preview", cwd=work)
    assert run.returncode == 1 and "isn't JSON" in run.stderr


def test_the_report_puts_unexplained_stops_first_in_line_to_learn():
    mostly = lambda pr: {**record(pr), "checks_run": {**record(pr)["checks_run"], "is_the_money_right": {
        **record(pr)["checks_run"]["is_the_money_right"], "diagnosis": {"causes": [{"id": "minor-read-as-major"}],
                                                                        "unexplained": 650, "total": 1300}}}}
    a = share.build([mostly("1"), record("1", "all clear", "2026-11-14T12:00:00+00:00")], "2026-11")
    b = share.build([mostly("9")], "2026-11")
    text = share.report([a, b])
    assert "Changes stopped: 2" in text
    assert "| minor-read-as-major | 2 | 1 | 0 | 1 |" in text
    assert "| unit | 2 |" in text
    assert "## Not explained by any pattern" in text and text.count("| 50% | 2.5% | too much |") == 2


def test_countersign_ships_a_valid_classic_public_key():
    """Classic (not post-quantum), so teams on older age versions can still lock to it."""
    assert share.AGE_KEY.match(share.SHARE_KEY) and not share.SHARE_KEY.startswith("age1pq1")
    assert share.SHARE_KEY_ID and share.SHARE_KEY_ID in share.SHARE_KEY


def test_an_empty_table_says_so_in_words():
    old = record()
    old["checks_run"]["who_will_break"]["field_changes"] = []
    text = share.report([share.build([old], "2026-11")])
    assert "## Kinds of API change\n\nNone in these summaries." in text


def test_the_page_escapes_whatever_a_summary_file_says():
    """Summaries come from outside: a tampered one must not run code in the report page."""
    evil = share.build([record()], "2026-11")
    evil["stops"][0]["patterns"] = ['<script>alert(1)</script>']
    evil["stops"][0]["field_changes"] = ['<img src=x onerror=alert(1)>']
    evil["stops"][0]["unexplained_pct"] = 100
    html = share.page([evil])
    assert "<script>alert" not in html and "<img src=x" not in html
    assert "&lt;script&gt;" in html
    assert "default-src 'none'" in html          # and the page may not load or run anything anyway


@needs_age
def test_open_finds_shares_and_the_key_by_itself(tmp_path):
    public = make_key(tmp_path / "countersign-share-key.txt")      # the default place, in HOME
    (tmp_path / "shares").mkdir()
    share.lock(share.build([record()], "2026-11"), public, tmp_path / "shares" / "a.age")
    run = run_share("open", "--text", cwd=tmp_path)
    assert run.returncode == 0 and "Changes stopped: 1" in run.stdout, run.stderr


def test_open_says_what_is_missing(tmp_path):
    run = run_share("open", "--key", "nope", cwd=tmp_path)
    assert run.returncode == 1 and "no locked summaries found" in run.stderr
    (tmp_path / "shares").mkdir()
    (tmp_path / "shares" / "a.age").write_text("x")
    run = run_share("open", "--key", str(tmp_path / "nope"), cwd=tmp_path)
    assert run.returncode == 1 and "no private key at" in run.stderr
