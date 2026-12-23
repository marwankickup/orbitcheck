# OrbitCheck — read-only Stellar & Soroban health checker

**One command answers: "Is this Stellar asset / issuer / Soroban contract what
it claims to be — and what can its issuer still do to my balance?"**

On Stellar, an asset code proves nothing: anyone can issue `USDC`. As of this
writing, Horizon lists **200+ different issuers** using the code `USDC` — the
real Circle issuer has 2.6M holders, while imitators hold supplies in the
quadrillions and a few thousand trustlines. OrbitCheck surfaces that in one
read-only command, in plain language (English or Indonesian), with no wallet,
no keys, and no transactions.

Built for **Stellar Hacks: Full Orbit** (Developer Tooling & Infrastructure
track). Python 3.9+ standard library only — zero dependencies, runs anywhere.

## Quick start

```bash
git clone https://github.com/marwankickup/orbitcheck
cd orbitcheck

# Every issuer using a code, ranked by holders (impersonation check)
python3 orbitcheck.py asset USDC

# Full report on one asset: issuer flags, stellar.toml identity, DEX depth
python3 orbitcheck.py asset USDC:GA5ZSEJYB37JRC5AVCIA5MOP4RHTM335X2KGX3IHOJAPP5RE34K4KZVN

# Same report in Indonesian
python3 orbitcheck.py asset USDC:GAPFZ7AVITBO74EATBUPLT4FCKA2JUY2QOF3FNSC23BW3DIYGIVYQGBP --lang id

# Soroban contract: executable type, WASM hash, instance storage, TTL, events
python3 orbitcheck.py contract CCW67TSZV3SSS2HXMBQ5JFGCKJNXKZM7UQUWUZPUTHXSTZLEO7SJMI75

# Issuer/account: flags, signers, thresholds, balances
python3 orbitcheck.py account GA5ZSEJYB37JRC5AVCIA5MOP4RHTM335X2KGX3IHOJAPP5RE34K4KZVN

# Testnet + machine-readable output
python3 orbitcheck.py contract C... --network testnet --json
```

Real captured output for these commands lives in [`examples/`](examples/).

## What it checks

**Asset (`CODE:ISSUER`)**
- Supply, authorized holders, contracts holding it, liquidity pools
- Issuer flags that affect *your* balance: `auth_clawback_enabled` (issuer can
  seize), `auth_revocable` (issuer can freeze), `auth_required`,
  `auth_immutable` (rules can never change)
- Issuer identity: home domain → fetches `/.well-known/stellar.toml` and
  verifies it lists this exact code+issuer, plus the org name
- DEX order book vs XLM: best bid/ask, spread, bid depth
- Impersonation surface: how many issuers use the same code, and whether any
  of them has more holders than the one you are looking at
- A transparent, rule-based verdict list (`[OK] / [info] / [warn] / [RISK]`) —
  every rule is readable in `asset_verdict()`, no black-box score

**Asset code only (`CODE`)** — all sampled issuers ranked by holders, with
supply and flags, so the legitimate issuer stands out from imitators.

**Soroban contract (`C...`)**
- Executable type: custom WASM (with hash) vs Stellar Asset Contract
- Instance storage entries and their symbol keys
- Instance TTL: live-until ledger and approximate days until expiry
  (expired state must be restored before use — a real footgun)
- Recent contract events with decoded topics (e.g. `transfer`, asset name)

**Account (`G...`)** — flags, signer set and weights, thresholds, balances.

## How it works

- **Horizon** (`horizon.stellar.org` / testnet) for assets, accounts, order
  book; **Soroban RPC** (`getHealth`, `getLedgerEntries`, `getEvents`) with
  automatic fallback across public endpoints, since some cap `getEvents`.
- Contract-instance inspection builds the `LedgerKey` XDR and parses the
  returned `LedgerEntryData` with a small hand-written XDR reader — no SDK
  needed. StrKey checksum validation included.
- Strictly read-only: only `GET` requests and read RPC methods. It never asks
  for, stores, or uses any private key, and cannot sign or submit anything.

## Tests

```bash
python3 -m unittest discover tests   # 8 offline tests: StrKey, XDR, verdict rules
```

## Limitations (honest list)

- Same-code issuer sampling uses Horizon's first 200 records for the code.
- Event sampling covers roughly the last 1,000 ledgers because public RPCs cap
  `getEvents` range/response size; it shows activity, not full history.
- The verdict is rule-based heuristics, not financial advice. A `[warn]` on
  Circle USDC (`auth_revocable`) is factual — regulated issuers freeze by
  design; the point is that you can *see* it before trusting an asset.

## AI assistance disclosure

This project was built with AI assistance (code generation, testing, and
documentation) under human direction, during the Stellar Hacks: Full Orbit
hackathon period. All data shown comes from live public Stellar endpoints;
example outputs in `examples/` are real captured runs, not mockups.

## License

MIT — see [LICENSE](LICENSE).
