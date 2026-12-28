import hashlib
import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path

CONTRACT = "contracts/insider_pledge.py"
GEN = 10**18
UNIT = 10_000
SEC = "https://www.sec.gov"

# Real sec.gov answers saved on 2026-12-07 with scripts/capture_fixture.py: the filer
# records of two issuers and five insiders, and nine Form 4 folders with their XML.
FX = json.loads((Path(__file__).parent / "fixtures" / "edgar.json").read_text(encoding="utf-8"))

GEMINI, CIRCLE = 2055592, 1876042
STOJANOVIC, JAITLY = 2112883, 2081003                 # Gemini: an officer, and a director whose fund sold
OSTLING, SCHULZ, ALLAIRE = 1929125, 1874409, 1539940  # Circle: director, officer, CEO

MAY = "0002112883-26-000008"       # Stojanovic 2026-05-20: 11,700 sold to cover tax, 10b5-1 box empty
NOV = "0002112883-26-000016"       # Stojanovic 2026-11-20: 10,241 sold to cover tax, box ticked
FUND = "0001213900-26-027675"      # Jaitly 2026-03-11: 39,708 sold by a venture fund (indirect)
AUG = "0001876042-26-000251"       # Ostling 2026-08-06: 20,000 sold, no plan, no reason given
NOV12 = "0001876042-26-000316"     # Ostling 2026-11-12: 1,500 sold, no plan
DEC = "0001874409-26-000001"       # Schulz 2026-12-01/02: 7,482 sold under a plan (two lines)
CEO = "0001876042-26-000312"       # Allaire 2026-11-05: 30 lines, 56,205 direct + 3,032 by trusts
MISSING = "0001876042-26-000999"

TAX_SENTENCE = ("Represents shares of Class A common stock sold solely to cover tax withholding obligations "
                "in connection with the vesting and settlement of restricted stock units.")
PLAN_SENTENCE = "The reported sale was made pursuant to a 10b5-1 trading plan."
PRICE_SENTENCE = "The weighted average sale price was $61.65."

NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)
START, END = "2026-03-01", "2027-03-31"
CLOSES = int(datetime(2027, 4, 1, tzinfo=timezone.utc).timestamp()) + 30 * 86400


def folder(issuer, acc):
    return f"{SEC}/Archives/edgar/data/{issuer}/{acc.replace('-', '')}"


def form_url(issuer, acc):
    return next(u for u in FX if u.startswith(folder(issuer, acc)) and u.endswith(".xml"))


def footnotes(acc, ids, issuer=GEMINI):
    """The text of a filing's footnotes as the contract shows them to the model."""
    xml = FX[form_url(issuer, acc)]["body"]
    one = lambda i: re.search(rf'(?s)<footnote\s+id="{i}"\s*>(.*?)</footnote>', xml).group(1)
    return {ids: "\n".join(re.sub(r"\s+", " ", html.unescape(one(i))).strip() for i in ids.split(","))}


def serve(vm, *llm, override=None, at=NOW):
    """Every saved answer at its exact URL, plus the model's answers (prompt pattern, reply)."""
    vm.clear_mocks()
    vm.warp(at.isoformat())
    answers = {u: (a["status"], a["body"].encode("utf-8")) for u, a in FX.items()}
    answers.update(override or {})
    for url, (status, body) in answers.items():
        vm.mock_web("^" + re.escape(url) + "$",
                    {"method": "GET", "response": {"status": status, "headers": {}, "body": body}})
    for pattern, reply in llm:
        vm.mock_llm(pattern, reply)


def reading(*groups):
    """groups: (tax_cover, plan, quote) per sale group, in order."""
    return json.dumps({"groups": [{"id": i, "tax_cover": t, "plan": p, "quote": q}
                                  for i, (t, p, q) in enumerate(groups)]})


def posted(vm, c, issuer, owner, who, allowance=0, tax=False, plan=False, indirect=False,
           start=START, end=END, amount=GEN, at=NOW):
    serve(vm, at=at)
    vm.sender, vm.value = who, amount
    r = c.post(issuer, owner, start, end, allowance, tax, plan, indirect)
    vm.value = 0
    return r["id"]


def claimed(vm, c, pid, acc, who, *llm, override=None, at=NOW):
    serve(vm, *llm, override=override, at=at)
    vm.sender, vm.value = who, 0
    return c.claim(pid, acc)


# ---------- posting ----------

def test_post_looks_both_parties_up_at_the_sec(direct_vm, direct_deploy, direct_alice):
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, GEMINI, STOJANOVIC, direct_alice, tax=True)
    assert direct_vm.run_validator() is True
    p = c.get_pledge(pid)
    assert (p["issuer"], p["insider"]) == ("Gemini Space Station, Inc. (GEMI)", "Stojanovic Danijela")
    assert (p["state"], p["amount"], p["allowance"], p["counted"]) == ("active", GEN, 0, 0)
    assert (p["tax_cover_ok"], p["plan_ok"], p["indirect_ok"]) == (True, False, False)
    assert p["claims_close"] == CLOSES
    assert c.pledges_for(STOJANOVIC) == [pid] and c.pledges_for(OSTLING) == []


def test_post_refuses_parties_the_sec_does_not_know_as_such(direct_vm, direct_deploy, direct_alice):
    c = direct_deploy(CONTRACT)
    serve(direct_vm)
    direct_vm.sender, direct_vm.value = direct_alice, GEN
    with direct_vm.expect_revert("Ostling Danita K has no insider reports filed about it"):
        c.post(OSTLING, SCHULZ, START, END, 0, False, False, False)       # a person is not an issuer
    with direct_vm.expect_revert("Circle Internet Group, Inc. has never filed an insider report"):
        c.post(GEMINI, CIRCLE, START, END, 0, False, False, False)        # a company is not an insider here
    gone = {"https://data.sec.gov/submissions/CIK0009999999.json": (404, b"")}
    serve(direct_vm, override=gone)
    with direct_vm.expect_revert("no filer with CIK 9999999"):
        c.post(GEMINI, 9999999, START, END, 0, False, False, False)


def test_post_checks_its_arguments(direct_vm, direct_deploy, direct_alice):
    c = direct_deploy(CONTRACT)
    serve(direct_vm)
    direct_vm.sender, direct_vm.value = direct_alice, GEN
    for bad in ("2026-3-1", "20260301", "2026-13-01", "2026-02-30"):
        with direct_vm.expect_revert("dates are YYYY-MM-DD"):
            c.post(GEMINI, STOJANOVIC, bad, END, 0, False, False, False)
    with direct_vm.expect_revert("ends before it starts"):
        c.post(GEMINI, STOJANOVIC, END, START, 0, False, False, False)
    with direct_vm.expect_revert("must still be open"):
        c.post(GEMINI, STOJANOVIC, START, "2026-12-05", 0, False, False, False)
    with direct_vm.expect_revert("must still be open"):
        c.post(GEMINI, STOJANOVIC, START, "2030-01-01", 0, False, False, False)
    with direct_vm.expect_revert("two different SEC CIK"):
        c.post(GEMINI, GEMINI, START, END, 0, False, False, False)
    with direct_vm.expect_revert("number of shares"):
        c.post(GEMINI, STOJANOVIC, START, END, -1, False, False, False)
    direct_vm.value = 0
    with direct_vm.expect_revert("send the bond"):
        c.post(GEMINI, STOJANOVIC, START, END, 0, False, False, False)


# ---------- claims decided by code alone ----------

def test_a_plain_no_sale_pledge_breaks_on_any_sale_without_a_model(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, GEMINI, STOJANOVIC, direct_alice)          # no exceptions at all
    r = claimed(direct_vm, c, pid, MAY, direct_bob)                       # no model answer is mocked
    assert (r["how"], r["sale_lines"], r["counted"], r["broken"]) == ("code", 1, 11_700 * UNIT, True)
    assert r["paid_to_claimant"] == GEN
    assert direct_vm.run_validator() is True
    p = c.get_pledge(pid)
    assert (p["state"], p["broken_by"], p["amount"]) == ("broken", MAY, 0)
    f = p["filings"][0]
    assert f["sha256"] == hashlib.sha256(FX[form_url(GEMINI, MAY)]["body"].encode()).hexdigest()
    assert f["lines"] == [{"date": "2026-05-20", "units": 11_700 * UNIT, "held": "D", "notes": "F1,F2",
                           "why": "counted"}]
    serve(direct_vm)
    with direct_vm.expect_revert("pledge is broken"):
        c.claim(pid, NOV)
    direct_vm.sender = direct_alice
    with direct_vm.expect_revert("pledge is broken"):
        c.release(pid)


def test_a_fund_sale_is_excused_by_code_only_when_the_pledge_says_so(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    loose = posted(direct_vm, c, GEMINI, JAITLY, direct_alice, indirect=True)
    r = claimed(direct_vm, c, loose, FUND, direct_bob)
    assert (r["how"], r["sale_lines"], r["counted"], r["broken"]) == ("code", 2, 0, False)
    assert direct_vm.run_validator() is True
    assert [x["why"] for x in c.get_pledge(loose)["filings"][0]["lines"]] == ["indirect", "indirect"]
    strict = posted(direct_vm, c, GEMINI, JAITLY, direct_alice)
    r = claimed(direct_vm, c, strict, FUND, direct_bob)
    assert (r["how"], r["counted"], r["broken"]) == ("code", 39_708 * UNIT, True)


CO_FILER = 1999999   # a made-up second reporting owner (the fund itself, say)


def joint(acc_issuer, acc, flip_to_direct=True):
    """Synthetic: a real single-owner form with a second <reportingOwner> added, and its sale
    lines reported as direct (D), the way a joint form shows the co-filer's own holding."""
    url = form_url(acc_issuer, acc)
    xml = FX[url]["body"]
    co = ("<reportingOwner><reportingOwnerId><rptOwnerCik>%010d</rptOwnerCik>"
          "<rptOwnerName>Co-filer Fund LP</rptOwnerName></reportingOwnerId></reportingOwner>" % CO_FILER)
    i = xml.index("<reportingOwner>")
    xml = xml[:i] + co + "\n    " + xml[i:]
    if flip_to_direct:
        xml = re.sub(r"(<directOrIndirectOwnership>\s*<value>)I(</value>)", r"\1D\2", xml)
    return {url: (200, xml.encode("utf-8"))}


def test_a_joint_filing_cannot_break_a_pledge_with_a_co_filers_direct_sale(direct_vm, direct_deploy, direct_alice, direct_bob):
    # The attack from review: a joint Form 4 names the insider and a co-filer, and reports
    # an above-allowance sale as direct (the co-filer's own holding). The pledge excuses the
    # insider's indirect holdings. Read as the insider's, the D would break the pledge.
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, GEMINI, JAITLY, direct_alice, indirect=True)   # allowance 0
    override = joint(GEMINI, FUND)
    serve(direct_vm, override=override)
    direct_vm.sender = direct_bob
    with direct_vm.expect_revert("is a joint filing by 2 reporting owners"):
        c.claim(pid, FUND)
    p = c.get_pledge(pid)
    assert (p["state"], p["amount"], p["counted"], p["filings"]) == ("active", GEN, 0, [])
    # a validator that reads the joint form refuses a leader that counted it, and agrees
    # with a leader that refused it for the same reason
    claimed(direct_vm, c, pid, FUND, direct_bob)                              # the real single-owner form
    serve(direct_vm, override=override)
    assert direct_vm.run_validator() is False
    refused = Exception(f"[EXPECTED] filing {FUND} is a joint filing by 2 reporting owners; "
                        "its sale lines cannot be attributed to this insider")
    assert direct_vm.run_validator(leader_error=refused) is True


def test_a_joint_filing_is_refused_whatever_the_pledge_excuses(direct_vm, direct_deploy, direct_alice, direct_bob):
    # The same joint form against a strict pledge (nothing excused) and with the lines left
    # as indirect: still no way to say whose sale each line is, so it is not evidence either way.
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, GEMINI, JAITLY, direct_alice)
    for flip in (True, False):
        serve(direct_vm, override=joint(GEMINI, FUND, flip_to_direct=flip))
        direct_vm.sender = direct_bob
        with direct_vm.expect_revert("cannot be attributed to this insider"):
            c.claim(pid, FUND)
    assert c.status(pid)["state"] == "active"
    # the insider's own single-owner filing still counts
    r = claimed(direct_vm, c, pid, FUND, direct_bob)
    assert (r["counted"], r["broken"]) == (39_708 * UNIT, True)


def test_the_plan_exception_needs_the_ticked_box(direct_vm, direct_deploy, direct_alice, direct_bob):
    # May 2026: the 10b5-1 box on the form is empty. A pledge that excuses only plan sales
    # never asks a model about it, whatever the footnotes say.
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, GEMINI, STOJANOVIC, direct_alice, plan=True)
    r = claimed(direct_vm, c, pid, MAY, direct_bob)
    assert (r["how"], r["counted"], r["broken"]) == ("code", 11_700 * UNIT, True)


def test_sales_outside_the_window_and_the_allowance(direct_vm, direct_deploy, direct_alice, direct_bob, direct_charlie):
    c = direct_deploy(CONTRACT)
    late = posted(direct_vm, c, CIRCLE, OSTLING, direct_alice, start="2026-09-01")
    r = claimed(direct_vm, c, late, AUG, direct_bob)                      # sold on 2026-08-06
    assert (r["sale_lines"], r["counted"], r["broken"], r["state"]) == (0, 0, False, "active")
    assert direct_vm.run_validator() is True
    # 20,000 shares allowed: the August sale uses it up exactly, the November one breaks it
    pid = posted(direct_vm, c, CIRCLE, OSTLING, direct_alice, allowance=20_000)
    r = claimed(direct_vm, c, pid, AUG, direct_bob)
    assert (r["counted_total"], r["allowance"], r["broken"]) == (20_000 * UNIT, 20_000 * UNIT, False)
    serve(direct_vm)
    with direct_vm.expect_revert("already examined"):
        c.claim(pid, AUG)
    r = claimed(direct_vm, c, pid, NOV12, direct_charlie)
    assert (r["counted"], r["counted_total"], r["broken"], r["paid_to_claimant"]) == (
        1_500 * UNIT, 21_500 * UNIT, True, GEN)
    s = c.status(pid)
    assert (s["state"], s["broken_by"], s["counted"]) == ("broken", NOV12, 21_500 * UNIT)


def test_thirty_lines_of_the_ceo_split_by_ownership(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, CIRCLE, ALLAIRE, direct_alice, allowance=60_000, indirect=True)
    r = claimed(direct_vm, c, pid, CEO, direct_bob)
    assert (r["how"], r["sale_lines"], r["counted"], r["broken"]) == ("code", 30, 56_205 * UNIT, False)
    whys = [x["why"] for x in c.get_pledge(pid)["filings"][0]["lines"]]
    assert whys.count("indirect") + whys.count("counted") == 30 and whys.count("indirect") > 0


def test_filings_that_are_not_this_insiders_form_4(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, CIRCLE, OSTLING, direct_alice)
    serve(direct_vm)
    direct_vm.sender = direct_bob
    with direct_vm.expect_revert("was not filed by this insider"):
        c.claim(pid, DEC)                                                 # Schulz's filing
    with direct_vm.expect_revert(f"no filing {MISSING} about this issuer"):
        c.claim(pid, MISSING)
    for bad in ("1876042-26-000251", "0001876042-26-00025", "0001876042/26/000251", "latest"):
        with direct_vm.expect_revert("accession number looks like"):
            c.claim(pid, bad)
    with direct_vm.expect_revert("unknown pledge"):
        c.claim(7, AUG)
    # synthetic: the same form marked as an amendment, and as a filing about another company
    xml = FX[form_url(CIRCLE, AUG)]["body"]
    for changed, msg in ((xml.replace("<documentType>4</documentType>", "<documentType>4/A</documentType>"),
                          "only original Forms 4 and 5 are read"),
                         (xml.replace("<issuerCik>0001876042</issuerCik>", "<issuerCik>0002055592</issuerCik>"),
                          "is about another issuer")):
        assert changed != xml
        serve(direct_vm, override={form_url(CIRCLE, AUG): (200, changed.encode())})
        with direct_vm.expect_revert(msg):
            c.claim(pid, AUG)
    two = json.dumps({"directory": {"item": [{"name": f"{AUG}.txt"}, {"name": "a.xml"}, {"name": "b.xml"}]}})
    serve(direct_vm, override={folder(CIRCLE, AUG) + "/index.json": (200, two.encode())})
    with direct_vm.expect_revert("not a single ownership form"):
        c.claim(pid, AUG)
    other = json.dumps({"directory": {"item": [{"name": f"{NOV12}.txt"}, {"name": "a.xml"}]}})
    serve(direct_vm, override={folder(CIRCLE, AUG) + "/index.json": (200, other.encode())})
    with direct_vm.expect_revert("does not belong to filing"):
        c.claim(pid, AUG)
    assert c.get_pledge(pid)["filings"] == []


# ---------- claims where a model reads the footnotes ----------

def test_sell_to_cover_is_excused_with_the_footnote_quoted(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, GEMINI, STOJANOVIC, direct_alice, tax=True)
    r = claimed(direct_vm, c, pid, MAY, direct_bob, (r"\$5\.00 to \$5\.16", reading((True, False, TAX_SENTENCE))))
    assert (r["how"], r["sale_lines"], r["counted"], r["broken"], r["state"]) == ("llm", 1, 0, False, "active")
    assert direct_vm.run_validator() is True
    f = c.get_pledge(pid)["filings"][0]
    assert f["lines"][0]["why"] == "tax_cover" and f["quotes"] == {"F1,F2": TAX_SENTENCE}
    assert "texts" not in f
    # the November filing says the same in other words and has the box ticked
    nov_quote = ("Represents shares of Class A common stock sold solely to cover tax withholding obligations "
                 "in connection with the vesting and settlement of RSUs.")
    r = claimed(direct_vm, c, pid, NOV, direct_bob, (r"\$1\.56 to \$1\.62", reading((True, True, nov_quote))))
    assert (r["counted_total"], r["broken"]) == (0, False)
    assert c.get_pledge(pid)["amount"] == GEN


def test_a_sale_with_no_stated_reason_counts(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, CIRCLE, OSTLING, direct_alice, tax=True, plan=True, indirect=True)
    r = claimed(direct_vm, c, pid, AUG, direct_bob, (r"\$61\.63 to \$61\.72", reading((False, False, ""))))
    assert (r["how"], r["counted"], r["broken"], r["paid_to_claimant"]) == ("llm", 20_000 * UNIT, True, GEN)
    assert direct_vm.run_validator() is True
    f = c.get_pledge(pid)["filings"][0]
    assert f["lines"][0]["why"] == "counted" and f["quotes"] == {}


def test_plan_sales_are_excused_only_under_a_pledge_that_allows_them(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    answer = ("13,356 shares", reading((False, True, PLAN_SENTENCE), (False, True, PLAN_SENTENCE)))
    allows = posted(direct_vm, c, CIRCLE, SCHULZ, direct_alice, plan=True)
    r = claimed(direct_vm, c, allows, DEC, direct_bob, answer)
    assert (r["how"], r["sale_lines"], r["counted"], r["broken"]) == ("llm", 2, 0, False)
    assert direct_vm.run_validator() is True
    assert c.get_pledge(allows)["filings"][0]["quotes"] == {"F2": PLAN_SENTENCE, "F2,F3": PLAN_SENTENCE}
    # a pledge that excuses tax sales only: the model still reads, "plan" does not help
    tax_only = posted(direct_vm, c, CIRCLE, SCHULZ, direct_alice, tax=True)
    r = claimed(direct_vm, c, tax_only, DEC, direct_bob, answer)
    assert (r["how"], r["counted"], r["broken"]) == ("llm", 7_482 * UNIT, True)
    # no exceptions: code alone
    none = posted(direct_vm, c, CIRCLE, SCHULZ, direct_alice)
    r = claimed(direct_vm, c, none, DEC, direct_bob)
    assert (r["how"], r["counted"], r["broken"]) == ("code", 7_482 * UNIT, True)


def test_a_validator_whose_model_reads_it_differently_votes_no(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, GEMINI, STOJANOVIC, direct_alice, tax=True)
    claimed(direct_vm, c, pid, MAY, direct_bob, (r"\$5\.00 to \$5\.16", reading((True, False, TAX_SENTENCE))))
    serve(direct_vm, (r"\$5\.00 to \$5\.16", reading((False, False, ""))))
    assert direct_vm.run_validator() is False                 # it would have counted 11,700 shares
    other = "The sale was effected pursuant to the issuer's sell-to-cover procedures and does not represent a discretionary trade by the Reporting Person."
    serve(direct_vm, (r"\$5\.00 to \$5\.16", reading((True, False, other))))
    assert direct_vm.run_validator() is True                  # another sentence, same decision


def test_plan_or_tax_is_the_same_vote_when_the_pledge_excuses_both(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, GEMINI, STOJANOVIC, direct_alice, tax=True, plan=True)
    nov_plan = ("The sale was effected pursuant to the issuer's Automatic Sell-to-Cover Policy, which is intended "
                "to satisfy the affirmative defense conditions of Rule 10b5-1(c), and does not represent a "
                "discretionary trade by the Reporting Person.")
    r = claimed(direct_vm, c, pid, NOV, direct_bob, (r"\$1\.56", reading((False, True, nov_plan))))
    assert c.get_pledge(pid)["filings"][0]["lines"][0]["why"] == "plan" and r["counted"] == 0
    nov_tax = ("Represents shares of Class A common stock sold solely to cover tax withholding obligations "
               "in connection with the vesting and settlement of RSUs.")
    serve(direct_vm, (r"\$1\.56", reading((True, False, nov_tax))))
    assert direct_vm.run_validator() is True


def test_validator_refuses_a_lying_leader(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, GEMINI, STOJANOVIC, direct_alice, tax=True)
    answer = (r"\$5\.00 to \$5\.16", reading((True, False, TAX_SENTENCE)))
    claimed(direct_vm, c, pid, MAY, direct_bob, answer)
    serve(direct_vm, answer)
    sha = hashlib.sha256(FX[form_url(GEMINI, MAY)]["body"].encode()).hexdigest()
    line = {"date": "2026-05-20", "units": 11_700 * UNIT, "held": "D", "notes": "F1,F2", "why": "tax_cover"}
    honest = {"accession": MAY, "sha256": sha, "form": "4", "box": False, "how": "llm", "lines": [line],
              "counted": 0, "quotes": {"F1,F2": TAX_SENTENCE}, "texts": footnotes(MAY, "F1,F2")}
    assert direct_vm.run_validator(leader_result=dict(honest)) is True
    for lie in ({"counted": 11_700 * UNIT},                                   # count without the line saying so
                {"lines": [dict(line, why="counted")], "counted": 11_700 * UNIT, "quotes": {}},  # "it was a real sale"
                {"lines": [dict(line, why="indirect")]},                      # excused it as a trust's sale
                {"lines": [dict(line, units=11_700)]},
                {"lines": [dict(line, date="2026-02-20")]},
                {"lines": [dict(line, held="I")]},
                {"lines": []},                                                # "there was no sale"
                {"lines": [line, line]},
                {"lines": [dict(line, why="forgiven")]},
                {"sha256": "0" * 64},                                         # read other bytes
                {"accession": NOV},
                {"form": "5"},
                {"box": True},
                {"how": "code"},
                {"quotes": {}},
                {"quotes": {"F1,F2": "Sold to cover taxes, not a discretionary trade at all."}},   # not in the filing
                {"quotes": {"F1": TAX_SENTENCE}},
                {"quotes": {"F1,F2": TAX_SENTENCE, "F9": TAX_SENTENCE}},      # a quote for a line that is not there
                {"quotes": [TAX_SENTENCE]},
                {"quotes": None},
                {"texts": {}},
                {"box": 0},                                                   # equal in Python, not the same value
                {"counted": False},
                {"extra": 1}):
        assert direct_vm.run_validator(leader_result=dict(honest, **lie)) is False, lie
    for junk in (None, "held", 0, [], {}):
        assert direct_vm.run_validator(leader_result=junk) is False


def test_an_answer_with_a_missing_field_is_refused_before_it_can_settle(direct_vm, direct_deploy, direct_alice, direct_bob):
    """The review's case: a claim that crosses the allowance with counted lines only, so no
    footnote is quoted. "quotes" is then an empty mapping. A leader that leaves the field out
    used to get the validators' votes, and the claim then failed on the missing key after
    consensus: nothing recorded, nothing paid. Every field, of the answer and of each line,
    has to be there for a validator to agree."""
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, GEMINI, STOJANOVIC, direct_alice)
    r = claimed(direct_vm, c, pid, MAY, direct_bob)
    assert (r["how"], r["broken"], r["paid_to_claimant"]) == ("code", True, GEN)
    sha = hashlib.sha256(FX[form_url(GEMINI, MAY)]["body"].encode()).hexdigest()
    line = {"date": "2026-05-20", "units": 11_700 * UNIT, "held": "D", "notes": "F1,F2", "why": "counted"}
    honest = {"accession": MAY, "sha256": sha, "form": "4", "box": False, "how": "code", "lines": [line],
              "counted": 11_700 * UNIT, "quotes": {}, "texts": {}}
    serve(direct_vm)
    assert direct_vm.run_validator(leader_result=dict(honest)) is True
    for field in honest:
        cut = {k: v for k, v in honest.items() if k != field}
        assert direct_vm.run_validator(leader_result=cut) is False, field
    for field in line:
        cut = dict(honest, lines=[{k: v for k, v in line.items() if k != field}])
        assert direct_vm.run_validator(leader_result=cut) is False, field
    for quotes in (None, [], "", {"F1,F2": TAX_SENTENCE}):
        assert direct_vm.run_validator(leader_result=dict(honest, quotes=quotes)) is False, quotes


def test_a_comment_in_the_file_cannot_hide_a_sale(direct_vm, direct_deploy, direct_alice, direct_bob):
    """The parser takes the first tag of a name inside a block. A comment that holds a decoy
    tag must not be read as the sale's own code."""
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, GEMINI, STOJANOVIC, direct_alice)
    xml = FX[form_url(GEMINI, MAY)]["body"]
    decoy = xml.replace("<transactionCoding>", "<transactionCoding><!-- <transactionCode>F</transactionCode> -->")
    assert decoy != xml
    r = claimed(direct_vm, c, pid, MAY, direct_bob, override={form_url(GEMINI, MAY): (200, decoy.encode())})
    assert (r["sale_lines"], r["counted"], r["broken"]) == (1, 11_700 * UNIT, True)


def test_a_validator_that_read_other_bytes_votes_no(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, CIRCLE, OSTLING, direct_alice)
    claimed(direct_vm, c, pid, AUG, direct_bob)
    assert direct_vm.run_validator() is True
    xml = FX[form_url(CIRCLE, AUG)]["body"]
    serve(direct_vm, override={form_url(CIRCLE, AUG): (200, (xml + "\n").encode())})
    assert direct_vm.run_validator() is False                 # same sale lines, different file
    fewer = xml.replace("<value>20000</value>", "<value>2000</value>")
    assert fewer != xml
    serve(direct_vm, override={form_url(CIRCLE, AUG): (200, fewer.encode())})
    assert direct_vm.run_validator() is False


def test_bad_model_answers_are_errors_not_decisions(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, CIRCLE, SCHULZ, direct_alice, plan=True)
    one = (False, True, PLAN_SENTENCE)
    for reply, msg in (("Both look like plan sales.", "expected JSON"),
                       (reading(one), "skipped sale group 1"),
                       (reading(one, (False, "yes", PLAN_SENTENCE)), "skipped sale group 1"),
                       (reading(one, (False, True, "")), "quote is not in the footnotes of group 1"),
                       (reading(one, (False, True, "The sale was made under a trading plan adopted in March.")),
                        "quote is not in the footnotes of group 1"),
                       # F3 is attached to the second line only: quoting it for the first is refused
                       (reading((False, True, "Represents 13,356 shares of Class A common stock held outright"), one),
                        "quote is not in the footnotes of group 0")):
        serve(direct_vm, ("13,356 shares", reply))
        direct_vm.sender = direct_bob
        with direct_vm.expect_revert(msg):
            c.claim(pid, DEC)
    assert c.get_pledge(pid)["filings"] == []                 # nothing recorded, the filing can be retried


def test_sec_trouble_is_transient_and_unreadable_forms_are_refused(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, CIRCLE, OSTLING, direct_alice)
    index, form = folder(CIRCLE, AUG) + "/index.json", form_url(CIRCLE, AUG)
    xml = FX[form]["body"]
    blocked = b"<html><title>SEC.gov | Your Request Originates from an Undeclared Automated Tool</title></html>"
    for override, msg in (({index: (403, blocked)}, "[TRANSIENT] sec.gov answered HTTP 403"),
                          ({index: (503, b"")}, "[TRANSIENT] sec.gov answered HTTP 503"),
                          ({index: (200, blocked)}, "[TRANSIENT] the filing folder did not come back as JSON"),
                          ({form: (429, b"")}, "[TRANSIENT] sec.gov answered HTTP 429"),
                          ({form: (200, b"<html>maintenance</html>")}, "[EXTERNAL] the file is not an ownership document"),
                          ({form: (200, xml.replace("<value>20000</value>", "<value>20,000</value>").encode())},
                           "[EXTERNAL] unreadable share amount"),
                          ({form: (200, xml.replace('<footnoteId id="F1"/>', '<footnoteId id="F9"/>').encode())},
                           "[EXTERNAL] a sale line points at a footnote the filing does not have"),
                          ({form: (200, (xml + " " * 600_000).encode())}, "[EXTERNAL] the form is larger than")):
        serve(direct_vm, override=override)
        direct_vm.sender = direct_bob
        with direct_vm.expect_revert(msg):
            c.claim(pid, AUG)
    # validators and a leader that could not reach the SEC
    claimed(direct_vm, c, pid, AUG, direct_bob)
    down = Exception("[TRANSIENT] sec.gov answered HTTP 503")
    assert direct_vm.run_validator(leader_error=down) is False           # this validator read the filing fine
    serve(direct_vm, override={index: (403, blocked)})
    assert direct_vm.run_validator() is False                            # can't confirm what the leader read
    assert direct_vm.run_validator(leader_error=down) is True            # the same kind of trouble
    assert direct_vm.run_validator(leader_error=Exception("[EXPECTED] pledge is broken")) is False


def test_fractional_shares_are_counted_exactly(direct_vm, direct_deploy, direct_alice, direct_bob):
    # Synthetic: the August form with 20,000 changed to 0.5 shares (dividend reinvestment lots look like this).
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, CIRCLE, OSTLING, direct_alice, allowance=1)
    half = FX[form_url(CIRCLE, AUG)]["body"].replace("<value>20000</value>", "<value>0.5</value>")
    r = claimed(direct_vm, c, pid, AUG, direct_bob, override={form_url(CIRCLE, AUG): (200, half.encode())})
    assert (r["counted"], r["allowance"], r["broken"]) == (5_000, 1 * UNIT, False)


# ---------- time ----------

def test_claims_close_when_release_opens(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, CIRCLE, OSTLING, direct_alice, start="2026-09-01")
    claimed(direct_vm, c, pid, AUG, direct_bob)                           # out of the window: holds
    last = datetime.fromtimestamp(CLOSES - 1, timezone.utc)
    serve(direct_vm, at=last)
    direct_vm.sender = direct_alice
    with direct_vm.expect_revert("until 30 days after the window"):
        c.release(pid)
    first = datetime.fromtimestamp(CLOSES, timezone.utc)
    serve(direct_vm, at=first)
    direct_vm.sender = direct_bob
    with direct_vm.expect_revert("claim period is over"):
        c.claim(pid, NOV12)                                               # a real sale, brought too late
    with direct_vm.expect_revert("only the poster"):
        c.release(pid)
    direct_vm.sender = direct_alice
    assert c.release(pid) == GEN
    assert c.status(pid)["state"] == "released"
    with direct_vm.expect_revert("pledge is released"):
        c.release(pid)
    direct_vm.sender = direct_bob
    with direct_vm.expect_revert("pledge is released"):
        c.claim(pid, NOV12)


def test_a_sale_on_the_last_second_of_the_claim_period_still_breaks(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    pid = posted(direct_vm, c, CIRCLE, OSTLING, direct_alice)
    r = claimed(direct_vm, c, pid, NOV12, direct_bob, at=datetime.fromtimestamp(CLOSES - 1, timezone.utc))
    assert (r["broken"], r["paid_to_claimant"]) == (True, GEN)
