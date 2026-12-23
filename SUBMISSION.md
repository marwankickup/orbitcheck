# DoraHacks submission package — Stellar Hacks: Full Orbit

**Status: NOT submitted.** Roman stops at the final DoraHacks screen for
Jhon's "ya" before any submission. Deadline: **30 Dec 2026, 03:00 WIB**
(29 Dec 20:00 UTC). Official pages:
https://dorahacks.io/hackathon/stellar-hacks-full-orbit/detail and /rules

## Title
OrbitCheck — read-only Stellar & Soroban health checker

## Track
Developer Tooling & Infrastructure

## Short description (for the BUIDL form)
On Stellar, an asset code proves nothing — anyone can issue "USDC", and
Horizon currently lists 200+ issuers using that code. OrbitCheck is a
zero-dependency Python CLI that answers, in one read-only command: is this
asset/issuer/contract what it claims to be, and what can its issuer still do
to my balance? It checks issuer flags (clawback, revocable/freeze,
auth_required, immutable), verifies the issuer's stellar.toml identity,
measures DEX order-book depth vs XLM, ranks every issuer using the same code
by holders to expose impersonators, and inspects Soroban contracts
(executable type, WASM hash, instance storage, TTL until state expiry, recent
events with decoded topics). Plain-language verdicts in English and
Indonesian. No wallet, no keys, no transactions — public Horizon + Soroban
RPC read endpoints only.

## How it uses Stellar / Soroban (required explanation)
- Horizon API: /assets (supply, holders, flags, SAC contract id), /accounts
  (issuer signers/thresholds/home domain), /order_book (DEX depth vs XLM).
- Issuer identity: fetches https://<home_domain>/.well-known/stellar.toml and
  verifies the CURRENCIES entry matches the exact code+issuer.
- Soroban RPC: getHealth, getLedgerEntries (contract instance entry),
  getEvents (recent contract activity), with fallback across public RPC
  endpoints because some cap getEvents.
- Hand-written minimal XDR encoder/decoder (no SDK dependency): builds the
  LedgerKey for a contract instance, parses LedgerEntryData →
  SCContractInstance (WASM hash vs Stellar Asset Contract, instance storage
  keys), decodes event topics, and validates StrKey checksums.
- Read-only by design: only GETs and read RPC methods; nothing is signed or
  submitted, so it is safe for beginners to run against mainnet.

## Links
- Repository: https://github.com/marwankickup/orbitcheck (public, MIT)
- Demo: TODO — record a <1 minute terminal demo (commands below) and upload
  (YouTube/Drive), or link the captured real outputs in examples/.
  Demo script:
  1. `python3 orbitcheck.py asset USDC` — 200 issuers, imitators exposed
  2. `python3 orbitcheck.py asset USDC:GA5ZSEJYB37JRC5AVCIA5MOP4RHTM335X2KGX3IHOJAPP5RE34K4KZVN` — real Circle USDC, toml-verified
  3. `python3 orbitcheck.py asset USDC:GAPFZ7AVITBO74EATBUPLT4FCKA2JUY2QOF3FNSC23BW3DIYGIVYQGBP --lang id` — fake USDC, quadrillion supply, RISK verdict in Indonesian
  4. `python3 orbitcheck.py contract CCW67TSZV3SSS2HXMBQ5JFGCKJNXKZM7UQUWUZPUTHXSTZLEO7SJMI75` — USDC SAC instance, TTL, transfer events
- Contract/testnet address: not applicable (read-only tool, no deployment);
  example mainnet contracts inspected are listed in examples/04-contracts.txt.

## Judging-criteria mapping
- Meaningful Stellar use: Horizon + Soroban RPC + stellar.toml + raw XDR
  ledger-entry parsing; the tool only exists because of Stellar's
  issuer/trustline/flag model and Soroban state TTL.
- Technical quality: zero dependencies, 8 offline unit tests (StrKey, XDR,
  verdict rules), RPC fallback, honest limitations section in README.
- Innovation: impersonation-first framing (same code, ranked issuers) plus
  plain-language EN/ID verdicts instead of raw explorer data.
- UX/design: one command, <5s, verdict list a beginner can act on; --json
  for developers.
- Impact: protects new Stellar users (the exact audience anchors onboard)
  from fake assets and surprise issuer powers, in their own language.

## AI disclosure (include in form if asked)
Built with AI assistance under human direction during the hackathon period;
disclosed in the README. Example outputs are real captured live runs.

## Remaining steps before submit
1. Record/upload demo video (<1 min) or confirm examples/ link is acceptable.
2. Jhon signs in to DoraHacks (account + team registration required to submit
   and to receive any prize; winner-only Didit KYC + W-8BEN afterwards).
3. Fill BUIDL form from this file; Roman stops at final screen; Jhon taps
   submit himself / says "ya".
4. Submit well before 30 Dec 2026 03:00 WIB (target: 29 Dec evening).
