"""Save real sec.gov answers for the tests: filer records and Form 4 folders with their XML.
    python scripts/capture_fixture.py
Writes tests/fixtures/edgar.json as {url: {"status": int, "body": text}}. sec.gov wants a
client that says who it is and at most 10 requests a second."""
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

AGENT = "InsiderPledge/1.0 (test fixture capture; +https://explorer-studio.genlayer.com)"
FILERS = [2055592, 2112883, 2081003, 1876042, 1929125, 1874409, 1539940]
# (issuer CIK, accession)
FILINGS = [
    (2055592, "0002112883-26-000008"),   # Gemini, Stojanovic, 2026-05-20: sell-to-cover, 10b5-1 box empty
    (2055592, "0002112883-26-000011"),   # Gemini, Stojanovic, 2026-07-02: grant + sell-to-cover
    (2055592, "0002112883-26-000016"),   # Gemini, Stojanovic, 2026-11-20: sell-to-cover, box ticked
    (2055592, "0001213900-26-027675"),   # Gemini, Jaitly, 2026-03-11: a fund's sale, indirect
    (1876042, "0001876042-26-000251"),   # Circle, Ostling, 2026-08-06: 20,000 shares, no plan
    (1876042, "0001876042-26-000316"),   # Circle, Ostling, 2026-11-12: 1,500 shares, no plan
    (1876042, "0001874409-26-000001"),   # Circle, Schulz, 2026-12-01/02: withholding (F) + plan sales
    (1876042, "0001876042-26-000312"),   # Circle, Allaire, 2026-11-05: plan sales, direct
    (1876042, "0001876042-26-000313"),   # Circle, Allaire, 2026-11-05: plan sales, by trusts
    (1876042, "0001876042-26-000999"),   # does not exist
]


def get(url):
    time.sleep(0.4)
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


out = {}
for cik in FILERS:
    url = f"https://data.sec.gov/submissions/CIK{cik:010d}.json"
    status, body = get(url)
    out[url] = {"status": status, "body": body}
    print(status, len(body), url)
for cik, acc in FILINGS:
    folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}"
    status, body = get(f"{folder}/index.json")
    out[f"{folder}/index.json"] = {"status": status, "body": body if status == 200 else ""}
    print(status, len(body), acc)
    if status != 200:
        continue
    for item in json.loads(body)["directory"]["item"]:
        if re.match(r"^[A-Za-z0-9._-]+\.xml$", item["name"]):
            s, xml = get(f"{folder}/{item['name']}")
            out[f"{folder}/{item['name']}"] = {"status": s, "body": xml}
            print("   ", s, len(xml), item["name"])
path = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "edgar.json"
with open(path, "w", encoding="utf-8", newline="\n") as fh:
    fh.write(json.dumps(out, indent=1))
print("saved", path, path.stat().st_size)
