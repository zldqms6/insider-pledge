# InsiderPledge

"Management is not selling." Officers and directors say it after an IPO, after a bad quarter, after the stock has fallen most of the way. Nothing holds them to it. InsiderPledge lets someone lock GEN behind that sentence for a named insider and a window of dates. Every sale a US insider makes has to be reported to the SEC on Form 4 within two business days, as a small XML file anyone can download. Whoever finds a filing that breaks the pledge names it by its accession number, GenLayer validators each download it from sec.gov, and the bond goes to the finder.

Code settles everything the form states as a field: issuer, insider, form type, trade date, transaction code, direct or indirect ownership, the Rule 10b5-1 box, share counts. A model is asked one narrow thing, and only when the pledge has an exception that needs it: do the footnotes attached to this sale say it was a tax sell-to-cover, or a plan sale? It has to quote the footnote, and code checks the quote is there.

**Contract (Studionet):** [`0xc0509AC8dFd10bEdACb9Eb433cB85793F60E32ae`](https://explorer-studio.genlayer.com/address/0xc0509AC8dFd10bEdACb9Eb433cB85793F60E32ae) · source sha256 `f27b830dfb6a3e4b569dbbcccfbb7ac5b803fa5f3d4485125bee6dae406deae0`, checked against the deployed code with [glcheck](https://github.com/zldqms6/glcheck)

## Second fix after review (28 December 2026)

The second version (`0x68A5542a45Fa91Fb80Eabc1614b07A15F4f970bF`) was rejected for a gap in what validators check. When a claim crosses the allowance with counted lines only, no footnote is quoted and `quotes` is an empty mapping. The validator compared fields one by one and never asked whether `quotes` was there at all, so a leader that left it out got the votes, and the claim then failed on the missing key after consensus: nothing recorded, nothing paid.

`same_decision` now requires the leader's answer to have **exactly the fields the validator's own answer has**, for the answer as a whole and for every sale line, with values of the same type (`0` is not `false`). `quotes` has to be a mapping with one entry per excused footnote group: empty when nothing was excused by a footnote, and never with extra entries. One test removes every field in turn from an honest answer and checks that validators refuse each one. The same check was missing in my two other contracts that store a leader's answer, and is fixed there too.

While re-reading the parser I closed one more gap: it takes the first tag of a given name inside a block, so an XML comment holding a decoy `<transactionCode>` could have hidden a sale. Comments are now removed before anything is read (one test).

## Fix after review (17 December 2026)

The first version (`0x93b926f0Ad2A13767e3ad6f2607fc2CAe5d54e57`) was rejected for a real hole. A joint Form 4 lists several reporting owners in one table. It could name the pledged insider and a co-filer, and report an above-allowance sale as direct (`D`): the co-filer's own holding. The contract applied that `D` to the insider. Under a pledge that excuses the insider's indirect holdings, an excused sale could then break the pledge and pay the claimant.

The XML of a joint filing does not say which owner each line belongs to, and footnotes that sometimes do are free text. So the rule is now the simple one: **a filing with more than one reporting owner is not evidence.** Every validator counts the `rptOwnerCik` entries in the file it downloaded itself and refuses the claim with the same `[EXPECTED]` error. Nothing is recorded, and the bond does not move. A leader that counted a joint filing gets no votes, because each validator refuses it from its own copy. Two new tests build a joint filing from the real Jaitly fund form and check exactly this: the attack with the line flipped to `D`, and the same joint form under a strict pledge in both ownership forms.

## Why I built this

I trade Korean stocks and crypto. In December 2021, about a month after Kakao Pay listed, its executives exercised options and sold on the same day. Since then every Korean IPO comes with a paragraph about how long management will hold, and I read that paragraph as what it is: a sentence. The crypto names that listed in the US over the last two years brought the same sentence to people who hold them from here, me included.

What makes the US version checkable is Form 4. I went through this year's filings for Gemini (GEMI) and Circle (CRCL) and three things stood out:

- **The same transaction code covers very different sales.** A Gemini officer's four filings this year are all code `S`, open-market sales, at prices that their own footnotes put at $5.00 to $5.16 in May and $1.56 to $1.62 in November. The footnotes also say why: *"sold solely to cover tax withholding obligations in connection with the vesting and settlement of restricted stock units"*. A Circle director's 20,000 share sale in August is the same code `S` with no reason given at all. Nobody who promised "I am not selling" means the first kind, and only the footnote tells them apart.
- **The 10b5-1 box is per form, not per sale.** Since 2023 a form has a checkbox for "a transaction on this form was made under a trading plan". On the May filing above the box is empty; in November it is ticked for the same kind of sale. Which line the plan covers is again in the footnotes.
- **A lot of selling is not the insider's own account.** A Gemini director's March filing reports 39,708 shares sold by a venture fund he is a partner in, with a footnote disclaiming any interest. Circle's CEO reports sales by family trusts next to his own. The form has a field for this (`D` or `I`), so code can use it.

So a pledge here is not a free-text promise that a model interprets. It is three switches and a number, and the model's job is reduced to reading a footnote.

## How it works

```
post(issuer_cik, owner_cik, start, end, allowance_shares,
     tax_cover_ok, plan_ok, indirect_ok)              payable: the GEN sent is the bond
  ├─ code: both CIKs exist at the SEC; the SEC holds insider reports about the issuer
  │        and by the insider (flags in the SEC's own filer record)
  └─ stored: names as the SEC spells them, the window of trade dates, the switches

claim(id, accession)                                  anyone, no stake
  ├─ code: pledge active, claim period open, filing not examined before
  ├─ fetch sec.gov/Archives/edgar/data/<issuer>/<accession>/index.json, then the one XML in it
  ├─ code: original Form 4 or 5, about this issuer, filed by this insider
  ├─ code: keep non-derivative lines with code S, disposed, trade date inside the window
  ├─ for each line
  │    indirect and indirect_ok                      → excused, by code
  │    no exception could apply                      → counted, by code
  │    otherwise the model reads that line's footnotes:
  │       tax sell-to-cover and tax_cover_ok         → excused, with the quoted sentence
  │       plan sale, plan_ok and the box is ticked   → excused, with the quoted sentence
  │       anything else                              → counted
  └─ counted shares are added up; above the allowance → the whole bond to the claimant

release(id)                                           poster, 30 days after the window, if it held
```

`claim` stops being accepted at the same second `release` opens. `status(id)` returns `{state, issuer_cik, owner_cik, start, end, counted, allowance, amount, broken_by}` for other contracts.

The plan exception needs both things: the ticked box, which is a field, and a footnote on that line saying so. If the box is empty the model is not asked about plans at all.

### Why validators can agree

| | decided by |
|---|---|
| the filing exists under this issuer | code: the SEC's folder listing for that accession number |
| every node read the same form | code: SHA-256 of the XML is part of the result and must match |
| form type, issuer, insider, sale lines, dates, shares, direct/indirect, 10b5-1 box | code, from the XML |
| which lines even need a model | code: depends only on the pledge's switches and the fields above |
| "this footnote says tax sell-to-cover / plan sale" | model, each validator asking its own |
| shares counted against the pledge | code, from the lines the model did not excuse |

A validator runs the whole examination itself and agrees only if the leader's answer has exactly the same fields as its own, the SHA-256 is identical, the sale lines are identical, the same lines are excused, the counted share total is the same number, and each sentence the leader quoted is in the footnotes the validator downloaded for that line. A leader that excused a line as a plan sale where the validator read a tax sale is fine when the pledge excuses both, because otherwise the validator would have counted it and the totals would differ. A validator that could not reach sec.gov does not agree with a leader that could. Errors are compared by kind: `[EXPECTED]` and `[EXTERNAL]` must be the same message, `[TRANSIENT]` (sec.gov refused or was down) must be transient on the validator too.

A filing does not change after the SEC accepts it, so a validator running a minute later reads the same bytes. Corrections come as a new filing (Form 4/A) under a new accession number.

sec.gov refuses clients that do not say who they are. The contract sends `InsiderPledge/1.0 (GenLayer intelligent contract; +<explorer link to its own address>)` as its User-Agent, so the SEC's logs point at the source code that made the request.

## Live run on Studionet

`node scripts/live_demo.mjs 0xc0509AC8dFd10bEdACb9Eb433cB85793F60E32ae`, 28 December 2026 (rerun on the fixed contract; the runs on 7 and 17 December gave the same results), real filings on sec.gov. **The pledges are made up**: nobody at Gemini or Circle posted them, and these filings report ordinary, lawful, disclosed sales. Each pledge was posted today over trade dates 2026-03-01 to 2027-03-31 with a 1 GEN bond, so real filings from this year fall inside it. All 17 transactions reached consensus on the first attempt; every one is in `demo_result.json`.

| # | pledge | call | result | decided by | votes |
|---|---|---|---|---|---|
| – | issuer = a person's CIK | `post` | refused: `[EXPECTED] Ostling Danita K has no insider reports filed about it` | code | 3 agree |
| 0 | Gemini officer, tax sell-to-cover excused | `post` | active, *Gemini Space Station, Inc. (GEMI)* / *Stojanovic Danijela* | code | 4 agree |
| 0 | | `claim(0002112883-26-000008)` 11,700 sh on 2026-05-20, box empty | **excused, holds.** Quote: *"Represents shares of Class A common stock sold solely to cover tax withholding obligations in connection with the vesting and settlement of restricted stock units."* | model (footnote) | 3 agree |
| 0 | | `claim(0002112883-26-000016)` 10,241 sh on 2026-11-20, box ticked | **excused, holds.** Quote: the same sentence as it reads in that filing ("…of RSUs.") | model (footnote) | 3 agree |
| 1 | same officer, no exceptions | `post` | active | code | 3 agree |
| 1 | | `claim(0002112883-26-000008)` | **11,700 counted → broken**, 1 GEN to the claimant. No model asked | code | 4 agree |
| 2 | Circle director, all three exceptions on | `post` | active, *Circle Internet Group, Inc. (CRCL)* / *Ostling Danita K* | code | 3 agree |
| 2 | | `claim(0001876042-26-000251)` 20,000 sh on 2026-08-06 | **20,000 counted → broken.** The footnotes only give a price range and holdings; the model found neither reason | model (footnote) | 3 agree |
| 3 | Circle officer, plan sales excused | `post` | active | code | 4 agree |
| 3 | | `claim(0001874409-26-000001)` 5,003 + 2,479 sh on 2026-12-01/02, box ticked | **excused, holds.** Quote for both lines: *"The reported sale was made pursuant to a 10b5-1 trading plan."* | model (footnote) | 3 agree |
| 3 | | `claim(0001876042-26-000251)` (the director's filing) | refused: `[EXPECTED] filing 0001876042-26-000251 was not filed by this insider` | code | 3 agree |
| 3 | | `claim(0001876042-26-000999)` | refused: `[EXPECTED] the SEC has no filing 0001876042-26-000999 about this issuer` | code | 3 agree |
| 4 | Circle CEO, trusts excused, 60,000 shares allowed | `post` | active | code | 3 agree |
| 4 | | `claim(0001876042-26-000312)` 30 lines on 2026-11-05 | 56,205 counted (his own), 3,032 excused (trusts). 56,205 of 60,000: **holds** | code | 4 agree |
| 4 | | `claim(0001876042-26-000288)` 20 lines on 2026-10-05 | 56,200 counted, 6,064 excused. 112,405 of 60,000: **broken**, 1 GEN to the claimant | code | 4 agree |
| 5 | Gemini director, indirect holdings excused | `post` | active | code | 3 agree |
| 5 | | `claim(0001213900-26-027675)` 39,708 sh on 2026-03-11, a venture fund's | **excused, holds.** No model asked | code | 3 agree |

Transactions: refused post `0xca86763a…`; pledge 0 `0x29929f73…` / `0x53a2348d…` / `0x9b2d7561…`; pledge 1 `0xf1c42f13…` / `0xc29a3328…`; pledge 2 `0x382769ad…` / `0x95d82c96…`; pledge 3 `0xe55b59fa…` / `0x918433e9…` / `0xcd25e491…` / `0x1f206866…`; pledge 4 `0x7893273c…` / `0x2881ee9e…` / `0xafad2230…`; pledge 5 `0x7c027b9b…` / `0xed7f8977…` (full hashes in `demo_result.json`). Every round had five validators; the ones not counted in the table were idle (not needed for the majority).

Pledges 0 and 1 are the point of the contract in two rows: the same filing, the same 11,700 shares, holds under one pledge and breaks the other, and the only thing a model did was read one footnote. The model was asked four times in this run (rows with "model") and read the footnotes the way a person would each time. That is four cases, all with clearly worded footnotes; I have not seen it on an ambiguous one.

## API

| method | who | notes |
|---|---|---|
| `post(issuer_cik, owner_cik, start, end, allowance_shares, tax_cover_ok, plan_ok, indirect_ok)` | anyone, payable | dates `YYYY-MM-DD`, the window must not have ended yet and may start up to three years back |
| `claim(id, accession)` | anyone | accession like `0001876042-26-000251`; each filing is examined once per pledge |
| `release(id)` | poster | from the window's last day + 1 day + 30 days |
| `status(id)` | view | short form for other contracts; share counts in 1/10000 of a share |
| `get_pledge(id)` | view | everything, including every examined filing with its SHA-256, sale lines, why each was counted or excused, and the quotes |
| `pledges_for(owner_cik)` | view | pledge ids for an insider |
| `get_count()` | view | |

CIK numbers and accession numbers are on every filing page at sec.gov (`https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=<cik>&type=4`).

## Tests

```
py -3.12 -m venv .venv && .venv/Scripts/pip install -r requirements-test.txt
.venv/Scripts/python -X utf8 -m pytest -q tests
```

25 tests in gltest direct mode, no network. The filer records and Form 4 files are real sec.gov answers saved with `scripts/capture_fixture.py`. They cover: posting (names from the SEC, a person as issuer, a company as insider, an unknown CIK, bad arguments); code-only decisions (a no-exception pledge breaking without any model, a fund's sale excused or counted by the ownership field, the plan exception refused when the box is empty, sales outside the window, the allowance used up exactly and then exceeded, a 30-line filing split by ownership); filings that are someone else's, missing, an amendment or about another issuer (the last two are the real form with one field changed, marked synthetic); the model path (sell-to-cover excused with its quote, a sale with no stated reason counted, plan sales excused only under a pledge that allows them); validators (a model that reads the footnote differently votes no, plan-or-tax is one vote when both are excused, 24 ways a leader can lie about the lines, the count, the bytes or the quote, an answer with any one field missing, a validator that read a different file); malformed model answers including a real footnote quoted for the wrong line; sec.gov refusing or failing; joint filings refused whatever the pledge excuses, including the co-filer's direct sale from review (synthetic: the real fund form with a second owner added); a decoy tag inside a comment; fractional shares; and the claim period closing at the second release opens.

## Limits

- **It reads what the filing says.** A footnote is the insider's own statement. If it falsely says "sold to cover taxes", the contract excuses the sale. That statement is also a signed federal filing, which is the only reason relying on it is reasonable.
- **Only open-market sales on original Forms 4 and 5.** Gifts (code `G`), shares withheld by the company for tax (`F`), dispositions back to the issuer (`D`) and anything in the derivative table are not counted. An insider who gifts shares to someone who then sells is not caught. Amended forms (4/A) are refused, because an amendment restates lines of the original and counting both would double them; a sale that only ever appears on an amendment is therefore missed.
- **Joint filings are refused.** A Form 4 filed by the insider together with a fund, trust or spouse does not say whose each line is, so it is not evidence either way. An insider who only ever files jointly is not caught; the sales would have to be brought from a filing of their own.
- **A late filing can be too late.** Form 4 is due in two business days and claims stay open 30 days after the window. A sale reported later than that, or only on a year-end Form 5 after the claim period, is not caught.
- **Someone has to bring the filing.** The contract does not watch EDGAR. Whoever claims gets the whole bond, which is the incentive, and there is no stake, so a wrong claim only costs its fee. Each filing is examined once per pledge: if consensus excuses a sale wrongly, that decision stands.
- **The first filing over the allowance takes the whole bond**, however small the excess. There is no proportional payout.
- **The poster is not verified as the insider.** Anyone can put GEN behind anyone's promise. The bond is only worth something to readers if they know who posted it.
- **The model is asked a narrow question, but it is still a model.** Its quote must be in that line's footnotes and validators must arrive at the same count, so a split reading means no consensus and no payout rather than a wrong one. Footnotes longer than 12,000 characters in total are refused, not cut.
- **It depends on sec.gov.** A refusal or outage fails the transaction as `[TRANSIENT]` and it can be sent again. sec.gov rejects some User-Agent strings outright (I found it refuses any that contain "github"), which is why the contract identifies itself with an explorer link.
- **US filers only.** The Korean equivalent, DART's ownership reports, is free-form HTML and I did not try to parse it here.
- Studionet only. Studionet requires a fee preset on every transaction; the scripts ask the chain for one (`estimateTransactionFees`, genlayer-js 2.2).

## Files

```
contracts/insider_pledge.py     the contract
tests/test_insider_pledge.py    25 direct-mode tests
tests/fixtures/edgar.json       real sec.gov answers: 7 filer records, 9 Form 4 folders and files
scripts/capture_fixture.py      re-captures the fixtures
scripts/deploy.mjs              deploy with a local key and a fee preset
scripts/live_demo.mjs           the live run above
demo_result.json                every transaction of that run
deployments.json                address and source, re-checked by .github/workflows/glcheck.yml
examples/glcheck.yml            the same check for your own repo
```
