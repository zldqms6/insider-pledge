// Live run on Studionet against real Form 4 filings on sec.gov.
//   node scripts/live_demo.mjs <contractAddress> [resume]
// The pledges are made up (nobody at these companies posted them); the filings are real.
// Every pledge covers trade dates 2026-03-01 to 2027-03-31 with a 1 GEN bond.
//   gemini-tax       Gemini officer, tax sell-to-cover excused: two real sell-to-cover filings
//   gemini-strict    same officer, no exceptions: the first of those filings
//   circle-director  Circle director, every exception on: a 20,000 share sale with no reason given
//   circle-officer   Circle officer, plan sales excused: her December plan sales, then a filing
//                    by someone else and an accession number that does not exist
//   circle-ceo       Circle CEO, trusts excused, 60,000 shares allowed: November, then October
//   gemini-fund      Gemini director, indirect holdings excused: his venture fund's sale
// plus one post that names a person as the issuer. Poster and claimant are demo keys.
// Results go to demo_result.json; "resume" continues from it.
import { createClient, createAccount, generatePrivateKey } from "genlayer-js";
import { studionet } from "genlayer-js/chains";
import fs from "node:fs";

const [address, mode] = process.argv.slice(2);
const GEN = 10n ** 18n;
const OUT = "demo_result.json";
const PAUSE = 20_000;
const START = "2026-03-01", END = "2027-03-31";
const GEMINI = 2055592, CIRCLE = 1876042;

function key(name) {
  const env = fs.existsSync(".env") ? fs.readFileSync(".env", "utf8") : "";
  const m = env.match(new RegExp(`^${name}=(0x[0-9a-f]+)`, "m"));
  if (m) return m[1];
  const pk = generatePrivateKey();
  fs.appendFileSync(".env", `${name}=${pk}\n`);
  return pk;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const now = () => Math.floor(Date.now() / 1000);

// Studionet sometimes answers with an HTML error page instead of JSON.
async function retry(label, fn, tries = 6) {
  for (let i = 1; ; i++) {
    try {
      return await fn();
    } catch (e) {
      if (i >= tries) throw e;
      console.log(`  ${label} failed (${(e.shortMessage ?? e.message).slice(0, 120)}), retry ${i}`);
      await sleep(15_000 * i);
    }
  }
}
async function fund(addr) {
  await retry("fund", async () => {
    const res = await fetch(studionet.rpcUrls.default.http[0], {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "sim_fundAccount", params: [addr, Number(100n * GEN)] }),
    });
    const body = JSON.parse(await res.text());
    if (body.error) throw new Error(JSON.stringify(body.error));
  });
}

const poster = createAccount(key("DEMO_POSTER_PK"));
const claimant = createAccount(key("DEMO_CLAIMANT_PK"));
const gl = createClient({ chain: studionet });

const plain = (v) => JSON.parse(JSON.stringify(v, (_, x) => (typeof x === "bigint" ? x.toString() : x instanceof Map ? Object.fromEntries(x) : x)));
const read = (functionName, args) =>
  retry(`read ${functionName}`, async () =>
    plain(await gl.readContract({ address, functionName, args, transactionHashVariant: "latest-nonfinal" })));

// A write can come back ACCEPTED while the leader errored (validators agreed on the error),
// so keep the leader's execution result and the votes, not just the status. Rate limits and
// transient sec.gov errors are retried; every attempt is kept in the result file.
async function write(account, functionName, args, value = 0n) {
  const attempts = [];
  for (let attempt = 1; attempt <= 5; attempt++) {
    await sleep(PAUSE);
    const est = await retry("estimate fees", () => gl.estimateTransactionFees());
    const fees = { distribution: est.distribution, feeValue: est.feeValue };
    const hash = await retry(`send ${functionName}`, () => gl.writeContract({ account, address, functionName, args, value, fees }));
    const r = await retry(`receipt ${hash}`, () =>
      gl.waitForTransactionReceipt({ hash, waitUntil: "decided", retries: 150, interval: 8000 }));
    const leader = r?.consensus_data?.leader_receipt?.[0];
    const exec = leader?.execution_result;
    const err = leader?.genvm_result?.error_code;
    const votes = r?.last_round?.validator_votes_name ?? null;
    const payload = leader?.result?.payload;
    const msg = typeof payload === "string" ? payload : JSON.stringify(plain(payload ?? ""));
    console.log(`${functionName}(${args.map(String).map((a) => a.slice(0, 24)).join(", ")}) -> ${hash} ${r?.status_name ?? ""} ${exec ?? ""} ${err ?? ""} ${votes ? votes.join(",") : ""} ${String(msg).slice(0, 220)}`);
    const one = { hash, status: r?.status_name, exec, error: err ?? null, votes, message: String(msg).slice(0, 800) };
    attempts.push(one);
    const again = r?.status_name === "UNDETERMINED" || (exec === "ERROR" && (err === "LLM_RATE_LIMITED" || /TRANSIENT|LLM_ERROR/.test(msg)));
    if (!again) return { ...one, attempts };
    await sleep(60_000 * attempt);
  }
  return { ...attempts.at(-1), attempts, gave_up: true };
}

// issuer, insider, allowance (shares), tax_cover_ok, plan_ok, indirect_ok, then the filings to bring
const PLAN = [
  { label: "refused-post", args: [1929125, 1874409, 0, false, false, false], claims: [] },
  { label: "gemini-tax", args: [GEMINI, 2112883, 0, true, false, false], claims: ["0002112883-26-000008", "0002112883-26-000016"] },
  { label: "gemini-strict", args: [GEMINI, 2112883, 0, false, false, false], claims: ["0002112883-26-000008"] },
  { label: "circle-director", args: [CIRCLE, 1929125, 0, true, true, true], claims: ["0001876042-26-000251"] },
  { label: "circle-officer", args: [CIRCLE, 1874409, 0, false, true, false], claims: ["0001874409-26-000001", "0001876042-26-000251", "0001876042-26-000999"] },
  { label: "circle-ceo", args: [CIRCLE, 1539940, 60000, false, false, true], claims: ["0001876042-26-000312", "0001876042-26-000288"] },
  { label: "gemini-fund", args: [GEMINI, 2081003, 0, false, false, true], claims: ["0001213900-26-027675"] },
];

const out = mode === "resume" ? JSON.parse(fs.readFileSync(OUT, "utf8"))
  : { contract: address, network: "studionet", created: now(), window: [START, END], pledges: [] };
const save = () => fs.writeFileSync(OUT, JSON.stringify(out, null, 2));
if (mode !== "resume") for (const a of [poster, claimant]) await fund(a.address);

for (const p of PLAN) {
  let b = out.pledges.find((x) => x.label === p.label);
  if (!b) {
    const [issuer, insider, allowance, tax, plan, indirect] = p.args;
    const before = Number(await read("get_count", []));
    const post = await write(poster, "post", [issuer, insider, START, END, allowance, tax, plan, indirect], GEN);
    const after = Number(await read("get_count", []));
    b = { label: p.label, args: p.args, id: after > before ? after - 1 : -1, post, claims: [] };
    out.pledges.push(b);
    save();
  }
  if (b.id < 0) continue;
  for (const acc of p.claims.slice(b.claims.length)) {
    const tx = await write(claimant, "claim", [b.id, acc]);
    const state = await read("get_pledge", [b.id]);
    const last = state.filings.find((f) => f.accession === acc) ?? null;
    console.log(`   ${p.label}: ${state.state} counted ${state.counted}/${state.allowance} | ${acc} ${last?.how ?? "-"} lines ${last?.lines?.length ?? "-"} counted ${last?.counted ?? "-"} | ${JSON.stringify(last?.quotes ?? {}).slice(0, 160)}`);
    b.claims.push({ accession: acc, tx, after: { state: state.state, amount: state.amount, counted: state.counted, last } });
    b.final = state;
    save();
    if (tx.gave_up) break;
  }
}
out.finished = now();
save();
