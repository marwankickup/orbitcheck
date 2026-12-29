#!/usr/bin/env python3
"""OrbitCheck — read-only Stellar & Soroban health checker.

One command answers "is this Stellar asset / issuer / Soroban contract what it
claims to be, and what can its issuer still do to my balance?" using only
public Horizon + Soroban RPC read endpoints. No wallet, no keys, no signing,
no transactions. Python 3.9+ standard library only.

Usage:
  orbitcheck.py asset USDC                       # every issuer using this code
  orbitcheck.py asset USDC:GA5ZSEJYB37JRC5AVCIA5MOP4RHTM335X2KGX3IHOJAPP5RE34K4KZVN
  orbitcheck.py contract CCW67TSZV3SSS2HXMBQ5JFGCKJNXKZM7UQUWUZPUTHXSTZLEO7SJMI75
  orbitcheck.py account GA5ZSEJYB37JRC5AVCIA5MOP4RHTM335X2KGX3IHOJAPP5RE34K4KZVN
  orbitcheck.py asset EURC:GDHU6WRG4IEQXM5NZ4BMPKOXHW76MZM4Y2IEMFDVXBSDP6SJY4ITNPP2 --lang id
  orbitcheck.py contract C... --network testnet --json
"""

import argparse
import base64
import binascii
import json
import struct
import sys
import urllib.error
import urllib.parse
import urllib.request

NETWORKS = {
    "mainnet": {
        "horizon": "https://horizon.stellar.org",
        "rpc": ["https://mainnet.sorobanrpc.com",
                "https://rpc.ankr.com/stellar_soroban"],
    },
    "testnet": {
        "horizon": "https://horizon-testnet.stellar.org",
        "rpc": ["https://soroban-testnet.stellar.org"],
    },
}
UA = {"User-Agent": "OrbitCheck/1.0 (+https://github.com/marwankickup/orbitcheck)"}
TIMEOUT = 25


# ---------------------------------------------------------------- HTTP layer
def _fetch(req):
    last = None
    for _ in range(3):  # public endpoints/proxies occasionally truncate
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return r.read()
        except Exception as e:
            last = e
    raise last


def http_get_json(url):
    return json.loads(_fetch(urllib.request.Request(url, headers=UA)).decode("utf-8"))


def http_get_text(url):
    return _fetch(urllib.request.Request(url, headers=UA)).decode("utf-8", "replace")


def rpc_call(rpc_url, method, params=None):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                       "params": params or {}}).encode()
    req = urllib.request.Request(rpc_url, data=body,
                                 headers={**UA, "Content-Type": "application/json"})
    out = json.loads(_fetch(req).decode("utf-8"))
    if "error" in out:
        raise RuntimeError(f"RPC {method} error: {out['error']}")
    return out["result"]


# ------------------------------------------------------------------ StrKey
def strkey_decode(s):
    """Decode a Stellar StrKey (G.../C...) to (version_byte, 32-byte payload)."""
    s = s.strip().upper()
    pad = "=" * ((8 - len(s) % 8) % 8)
    raw = base64.b32decode(s + pad)
    if len(raw) != 35:
        raise ValueError(f"bad StrKey length: {s}")
    version, payload, crc = raw[0], raw[1:33], raw[33:35]
    if binascii.crc_hqx(raw[:33], 0).to_bytes(2, "little") != crc:
        raise ValueError(f"bad StrKey checksum: {s}")
    return version, payload


def is_account_id(s):
    try:
        return strkey_decode(s)[0] == 6 << 3  # 'G'
    except Exception:
        return False


def is_contract_id(s):
    try:
        return strkey_decode(s)[0] == 2 << 3  # 'C'
    except Exception:
        return False


# ------------------------------------------------- minimal XDR (contract IO)
# Just enough XDR to build a LedgerKey for a contract instance and to parse
# the returned LedgerEntryData. No SDK dependency.
def _u32(n):
    return struct.pack(">I", n)


def contract_instance_ledger_key(contract_id):
    _, payload = strkey_decode(contract_id)
    key = b""
    key += _u32(6)          # LedgerEntryType CONTRACT_DATA
    key += _u32(1)          # SCAddress type CONTRACT
    key += payload          # 32-byte contract hash
    key += _u32(20)         # ScVal LEDGER_KEY_CONTRACT_INSTANCE
    key += _u32(1)          # durability PERSISTENT
    return base64.b64encode(key).decode()


class XdrReader:
    def __init__(self, raw):
        self.raw, self.pos = raw, 0

    def u32(self):
        v = struct.unpack_from(">I", self.raw, self.pos)[0]
        self.pos += 4
        return v

    def i32(self):
        v = struct.unpack_from(">i", self.raw, self.pos)[0]
        self.pos += 4
        return v

    def bytes32(self):
        v = self.raw[self.pos:self.pos + 32]
        self.pos += 32
        return v

    def opaque(self):
        n = self.u32()
        v = self.raw[self.pos:self.pos + n]
        self.pos += n + ((4 - n % 4) % 4)
        return v

    def string(self):
        return self.opaque().decode("utf-8", "replace")


SCVAL_NAMES = {0: "bool", 1: "void", 2: "error", 3: "u32", 4: "i32", 5: "u64",
               6: "i64", 7: "timepoint", 8: "duration", 9: "u128", 10: "i128",
               11: "u256", 12: "i256", 13: "bytes", 14: "string", 15: "symbol",
               16: "vec", 17: "map", 18: "address", 19: "contract_instance",
               20: "ledger_key_contract_instance", 21: "ledger_key_nonce"}


def skip_scval(r):
    """Walk one ScVal, returning (type_name, symbol_or_string_value_or_None)."""
    t = r.u32()
    name = SCVAL_NAMES.get(t, f"unknown({t})")
    val = None
    if t == 0:
        r.u32()
    elif t in (1, 20):
        pass
    elif t == 2:
        et = r.u32()
        if et == 0:
            r.u32()
    elif t in (3, 4):
        r.u32()
    elif t in (5, 6, 7, 8):
        r.pos += 8
    elif t in (9, 10):
        r.pos += 16
    elif t in (11, 12):
        r.pos += 32
    elif t == 13:
        r.opaque()
    elif t in (14, 15):
        val = r.string()
    elif t == 16:
        if r.u32():  # optional present
            for _ in range(r.u32()):
                skip_scval(r)
    elif t == 17:
        if r.u32():
            for _ in range(r.u32()):
                skip_scval(r)
                skip_scval(r)
    elif t == 18:
        at = r.u32()
        if at == 0:      # account: PublicKey union
            r.u32(); r.bytes32()
        elif at == 1:    # contract hash
            r.bytes32()
        elif at in (2, 3):  # muxed / claimable balance: id + key-ish, best effort
            r.pos += 40
        elif at == 4:    # liquidity pool hash
            r.bytes32()
    elif t == 19:
        parse_contract_instance(r)
    elif t == 21:
        r.pos += 8
    return name, val


def parse_contract_instance(r):
    """Parse SCContractInstance at reader position. Returns dict."""
    exe_type = r.u32()
    info = {"executable": "wasm" if exe_type == 0 else "stellar_asset"}
    if exe_type == 0:
        info["wasm_hash"] = r.bytes32().hex()
    storage_keys = []
    if r.u32():  # optional storage map present
        for _ in range(r.u32()):
            _, k = skip_scval(r)
            skip_scval(r)
            storage_keys.append(k)
    info["instance_storage_entries"] = len(storage_keys)
    info["instance_storage_keys"] = [k for k in storage_keys if k]
    return info


def parse_contract_instance_entry(xdr_b64):
    """Parse LedgerEntryData XDR for a contract-instance entry."""
    r = XdrReader(base64.b64decode(xdr_b64))
    entry_type = r.u32()
    if entry_type != 6:
        raise ValueError(f"unexpected ledger entry type {entry_type}")
    r.u32()                     # ContractDataEntry extension point (v0)
    addr_type = r.u32()
    if addr_type != 1:
        raise ValueError(f"unexpected SCAddress type {addr_type}")
    r.bytes32()                 # contract hash
    key_type = r.u32()
    if key_type != 20:
        raise ValueError(f"unexpected instance key type {key_type}")
    r.u32()                     # durability
    val_type = r.u32()
    if val_type != 19:
        raise ValueError(f"unexpected instance val type {val_type}")
    return parse_contract_instance(r)


# --------------------------------------------------------------- stellar.toml
def fetch_toml_currencies(home_domain):
    """Return (org_name, [currency dicts]) from https://<domain>/.well-known/stellar.toml."""
    text = http_get_text(f"https://{home_domain}/.well-known/stellar.toml")
    org, currencies, section, cur = None, [], None, None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[[CURRENCIES]]"):
            section, cur = "currencies", {}
            currencies.append(cur)
            continue
        if line.startswith("["):
            section, cur = line.strip("[]"), None
            continue
        if "=" not in line:
            continue
        k, v = [p.strip() for p in line.split("=", 1)]
        v = v.strip('"').strip("'")
        if section == "DOCUMENTATION" and k == "ORG_NAME":
            org = v
        elif section == "currencies" and cur is not None:
            cur[k] = v
    return org, currencies


# ------------------------------------------------------------------ checks
def asset_record(horizon, code, issuer):
    q = urllib.parse.urlencode({"asset_code": code, "asset_issuer": issuer})
    recs = http_get_json(f"{horizon}/assets?{q}")["_embedded"]["records"]
    return recs[0] if recs else None


def order_book_vs_xlm(horizon, code, issuer):
    atype = "credit_alphanum4" if len(code) <= 4 else "credit_alphanum12"
    q = urllib.parse.urlencode({
        "selling_asset_type": atype, "selling_asset_code": code,
        "selling_asset_issuer": issuer, "buying_asset_type": "native",
        "limit": 20})
    try:
        book = http_get_json(f"{horizon}/order_book?{q}")
    except Exception:
        return None
    bids, asks = book.get("bids", []), book.get("asks", [])
    out = {"bids": len(bids), "asks": len(asks)}
    if bids:
        out["best_bid_xlm"] = float(bids[0]["price"])
        out["bid_depth_asset"] = round(sum(float(b["amount"]) for b in bids), 2)
    if asks:
        out["best_ask_xlm"] = float(asks[0]["price"])
        out["ask_depth_asset"] = round(sum(float(a["amount"]) for a in asks), 2)
    if bids and asks and out["best_bid_xlm"] > 0:
        out["spread_pct"] = round(
            (out["best_ask_xlm"] - out["best_bid_xlm"]) / out["best_bid_xlm"] * 100, 3)
    return out


def check_asset(net, code, issuer):
    horizon = NETWORKS[net]["horizon"]
    rec = asset_record(horizon, code, issuer)
    if not rec:
        return {"found": False, "code": code, "issuer": issuer, "network": net}
    issuer_acct = http_get_json(f"{horizon}/accounts/{issuer}")
    flags = rec.get("flags", {})
    home_domain = issuer_acct.get("home_domain")
    toml = {"home_domain": home_domain, "org_name": None, "currency_listed": False}
    if home_domain:
        try:
            org, currencies = fetch_toml_currencies(home_domain)
            toml["org_name"] = org
            toml["currency_listed"] = any(
                c.get("code") == code and c.get("issuer") == issuer
                for c in currencies)
            match = next((c for c in currencies
                          if c.get("code") == code and c.get("issuer") == issuer), None)
            if match:
                toml["name"] = match.get("name")
                toml["is_asset_anchored"] = match.get("is_asset_anchored")
                toml["anchor_asset_type"] = match.get("anchor_asset_type")
        except Exception as e:
            toml["error"] = str(e)
    # How many other issuers use the same code? (impersonation surface)
    q = urllib.parse.urlencode({"asset_code": code, "limit": 200})
    same_code = http_get_json(f"{horizon}/assets?{q}")["_embedded"]["records"]
    holders = rec["accounts"]["authorized"]
    # Exclude this issuer itself: its holder count can tick up between the
    # two Horizon queries, which would otherwise flag it as its own rival.
    bigger = sum(1 for r in same_code
                 if r.get("asset_issuer") != issuer
                 and r["accounts"]["authorized"] > holders)
    report = {
        "found": True, "network": net, "code": code, "issuer": issuer,
        "contract_id": rec.get("contract_id"),
        "supply_authorized": float(rec["balances"]["authorized"]),
        "holders_authorized": holders,
        "holders_unauthorized": rec["accounts"].get("unauthorized", 0),
        "liquidity_pools": rec.get("num_liquidity_pools", 0),
        "claimable_balances": rec.get("num_claimable_balances", 0),
        "contracts_holding": rec.get("num_contracts", 0),
        "flags": flags,
        "issuer_signers": len(issuer_acct.get("signers", [])),
        "issuer_thresholds": issuer_acct.get("thresholds"),
        "toml": toml,
        "order_book_vs_xlm": order_book_vs_xlm(horizon, code, issuer),
        "same_code_issuers_sampled": len(same_code),
        "same_code_issuers_with_more_holders": bigger,
    }
    report["verdict"] = asset_verdict(report)
    return report


def asset_verdict(r):
    """Transparent rule-based flags. Returns list of (level, key) tuples."""
    v = []
    f = r["flags"]
    if f.get("auth_clawback_enabled"):
        v.append(("risk", "clawback"))
    if f.get("auth_revocable"):
        v.append(("warn", "revocable"))
    if f.get("auth_required"):
        v.append(("info", "auth_required"))
    if f.get("auth_immutable"):
        v.append(("good", "immutable"))
    if r["toml"]["currency_listed"]:
        v.append(("good", "toml_verified"))
    elif r["toml"]["home_domain"]:
        v.append(("warn", "toml_not_listed"))
    else:
        v.append(("warn", "no_home_domain"))
    if r["holders_authorized"] < 100:
        v.append(("warn", "few_holders"))
    if r["same_code_issuers_with_more_holders"] > 0:
        v.append(("risk", "not_top_issuer"))
    if r["same_code_issuers_sampled"] > 1:
        v.append(("info", "many_issuers"))
    book = r["order_book_vs_xlm"] or {}
    if not book.get("bids"):
        v.append(("warn", "no_bids"))
    elif book.get("spread_pct", 0) > 5:
        v.append(("warn", "wide_spread"))
    return v


def check_asset_code(net, code):
    horizon = NETWORKS[net]["horizon"]
    q = urllib.parse.urlencode({"asset_code": code, "limit": 200})
    recs = http_get_json(f"{horizon}/assets?{q}")["_embedded"]["records"]
    recs.sort(key=lambda r: -r["accounts"]["authorized"])
    return {
        "network": net, "code": code, "issuers_sampled": len(recs),
        "issuers": [{
            "issuer": r["asset_issuer"],
            "holders": r["accounts"]["authorized"],
            "supply": float(r["balances"]["authorized"]),
            "flags": r.get("flags", {}),
            "contract_id": r.get("contract_id"),
        } for r in recs[:15]],
    }


def rpc_any(net, method, params=None):
    """Try each public RPC for the network; some cap getEvents."""
    last = None
    for rpc in NETWORKS[net]["rpc"]:
        try:
            return rpc_call(rpc, method, params)
        except Exception as e:
            last = e
    raise last


def check_contract(net, contract_id):
    health = rpc_any(net, "getHealth")
    latest = health["latestLedger"]
    entries = rpc_any(net, "getLedgerEntries",
                       {"keys": [contract_instance_ledger_key(contract_id)]})
    report = {"network": net, "contract_id": contract_id,
              "latest_ledger": latest, "exists": False}
    ents = entries.get("entries") or []
    if ents:
        e = ents[0]
        report["exists"] = True
        report.update(parse_contract_instance_entry(e["xdr"]))
        live_until = e.get("liveUntilLedgerSeq")
        if live_until:
            report["live_until_ledger"] = live_until
            report["ledgers_until_expiry"] = live_until - latest
            report["days_until_expiry_approx"] = round(
                (live_until - latest) * 5 / 86400, 1)  # ~5s ledgers
    # Recent event activity inside the RPC retention window.
    # ~1,000 ledgers (~80 min): public RPCs cap getEvents range/response size.
    start = max(1, latest - 1_000)
    try:
        ev = rpc_any(net, "getEvents", {
            "startLedger": start,
            "filters": [{"type": "contract", "contractIds": [contract_id]}],
            "pagination": {"limit": 20}})
        events = ev.get("events") or []
        report["events_sampled"] = len(events)
        report["events_window_ledgers"] = latest - start
        if events:
            report["sample_event_ledger"] = events[-1].get("ledger")
            report["sample_event_tx"] = events[-1].get("txHash")
            topics = []
            for t in (events[-1].get("topic") or []):
                try:
                    name, val = skip_scval(XdrReader(base64.b64decode(t)))
                    topics.append(val or name)
                except Exception:
                    topics.append("?")
            report["sample_event_topics"] = topics
    except Exception as e:
        report["events_error"] = str(e)
    return report


def check_account(net, account_id):
    horizon = NETWORKS[net]["horizon"]
    a = http_get_json(f"{horizon}/accounts/{account_id}")
    return {
        "network": net, "account": account_id,
        "home_domain": a.get("home_domain"),
        "flags": a.get("flags", {}),
        "thresholds": a.get("thresholds"),
        "signers": [{"key": s["key"], "weight": s["weight"], "type": s["type"]}
                    for s in a.get("signers", [])],
        "balances": [{"asset": b.get("asset_code", "XLM"),
                      "issuer": b.get("asset_issuer"),
                      "balance": float(b["balance"])}
                     for b in a.get("balances", [])],
        "subentry_count": a.get("subentry_count"),
        "sequence": a.get("sequence"),
    }


# ------------------------------------------------------------------- i18n
STR = {
    "en": {
        "clawback": "Issuer CAN claw back (seize) this asset from holders.",
        "revocable": "Issuer can freeze/revoke trustlines (auth_revocable).",
        "auth_required": "Holding requires issuer authorization (auth_required).",
        "immutable": "Issuer account is immutable — flags/supply rules cannot change.",
        "toml_verified": "stellar.toml on the issuer's home domain lists this exact code+issuer.",
        "toml_not_listed": "Issuer has a home domain but its stellar.toml does NOT list this asset.",
        "no_home_domain": "Issuer has no home domain — no stellar.toml identity to verify.",
        "few_holders": "Fewer than 100 authorized holders.",
        "not_top_issuer": "Another issuer of this code has MORE holders — possible impersonation.",
        "many_issuers": "Many issuers use this code; the code alone proves nothing, check the issuer.",
        "no_bids": "No buy orders vs XLM on the DEX order book.",
        "wide_spread": "DEX spread vs XLM is wider than 5%.",
    },
    "id": {
        "clawback": "Issuer BISA menarik paksa (clawback) aset ini dari pemegang.",
        "revocable": "Issuer bisa membekukan trustline (auth_revocable).",
        "auth_required": "Memegang aset ini butuh izin issuer (auth_required).",
        "immutable": "Akun issuer immutable — aturan tidak bisa diubah lagi.",
        "toml_verified": "stellar.toml di domain issuer mencantumkan kode+issuer ini persis.",
        "toml_not_listed": "Issuer punya home domain tapi stellar.toml-nya TIDAK mencantumkan aset ini.",
        "no_home_domain": "Issuer tidak punya home domain — tidak ada identitas stellar.toml.",
        "few_holders": "Pemegang terotorisasi kurang dari 100.",
        "not_top_issuer": "Issuer lain dengan kode sama punya pemegang LEBIH BANYAK — waspada tiruan.",
        "many_issuers": "Banyak issuer memakai kode ini; kode saja tidak membuktikan apa pun, cek issuer-nya.",
        "no_bids": "Tidak ada order beli vs XLM di order book DEX.",
        "wide_spread": "Spread DEX vs XLM lebih lebar dari 5%.",
    },
}
ICON = {"good": "[OK]  ", "info": "[info]", "warn": "[warn]", "risk": "[RISK]"}


def fmt_num(n):
    if n >= 1e12:
        return f"{n:,.0f}  (!! supply is astronomically large)"
    return f"{n:,.7f}".rstrip("0").rstrip(".") if n != int(n) else f"{n:,.0f}"


def print_asset(r, lang):
    if not r["found"]:
        print(f"Asset {r['code']}:{r['issuer']} not found on {r['network']}.")
        return
    print(f"=== {r['code']} issued by {r['issuer']} ({r['network']}) ===")
    if r["toml"].get("org_name"):
        print(f"Issuer org (stellar.toml): {r['toml']['org_name']}"
              + (f" — {r['toml']['name']}" if r["toml"].get("name") else ""))
    print(f"Supply (authorized): {fmt_num(r['supply_authorized'])} {r['code']}")
    print(f"Holders (authorized trustlines): {r['holders_authorized']:,}"
          f" | contracts holding: {r['contracts_holding']:,}"
          f" | liquidity pools: {r['liquidity_pools']:,}")
    f = r["flags"]
    print("Issuer flags: " + ", ".join(
        f"{k.replace('auth_', '')}={'YES' if v else 'no'}" for k, v in f.items()))
    print(f"Issuer signers: {r['issuer_signers']} | thresholds: {r['issuer_thresholds']}")
    if r["contract_id"]:
        print(f"Soroban asset contract (SAC): {r['contract_id']}")
    book = r["order_book_vs_xlm"] or {}
    if book.get("bids") or book.get("asks"):
        print(f"DEX vs XLM: best bid {book.get('best_bid_xlm')} / best ask "
              f"{book.get('best_ask_xlm')} XLM, spread {book.get('spread_pct')}%, "
              f"bid depth {(book.get('bid_depth_asset') or 0):,} {r['code']} (top 20)")
    else:
        print("DEX vs XLM: no orders")
    print(f"Issuers using code {r['code']} (sampled): {r['same_code_issuers_sampled']}"
          f" | with more holders than this one: {r['same_code_issuers_with_more_holders']}")
    print("Verdict:")
    for level, key in r["verdict"]:
        print(f"  {ICON[level]} {STR[lang][key]}")


def print_asset_code(r, lang):
    print(f"=== Code {r['code']} on {r['network']}: "
          f"{r['issuers_sampled']} issuers sampled (top by holders) ===")
    print("A code alone proves nothing on Stellar — the issuer IS the asset.\n")
    for i, x in enumerate(r["issuers"], 1):
        flags = ",".join(k.replace("auth_", "") for k, v in x["flags"].items() if v) or "-"
        print(f"{i:>2}. {x['issuer']}")
        print(f"    holders {x['holders']:,} | supply {fmt_num(x['supply'])} | flags {flags}")
    print("\nCheck one in full:  orbitcheck.py asset "
          f"{r['code']}:<ISSUER>")


def print_contract(r, lang):
    print(f"=== Contract {r['contract_id']} ({r['network']}) ===")
    if not r["exists"]:
        print("No contract instance entry found (never deployed, or expired/archived).")
    else:
        print(f"Executable: {r['executable']}"
              + (f" | WASM hash {r['wasm_hash']}" if r.get("wasm_hash") else
                 " (Stellar Asset Contract — built-in, no custom WASM)"))
        print(f"Instance storage entries: {r['instance_storage_entries']}"
              + (f" | keys: {', '.join(r['instance_storage_keys'][:12])}"
                 if r["instance_storage_keys"] else ""))
        if "days_until_expiry_approx" in r:
            print(f"Instance TTL: live until ledger {r['live_until_ledger']:,} "
                  f"(~{r['days_until_expiry_approx']} days from ledger "
                  f"{r['latest_ledger']:,}); expired state must be restored "
                  "before use.")
    if "events_sampled" in r:
        print(f"Recent contract events: {r['events_sampled']} sampled in last "
              f"{r['events_window_ledgers']:,} ledgers"
              + (f" | example at ledger {r['sample_event_ledger']:,}, topics "
                 f"{r.get('sample_event_topics')}, tx {r.get('sample_event_tx')}"
                 if r["events_sampled"] else " (no activity in window)"))
    elif r.get("events_error"):
        print(f"Recent contract events: unavailable ({r['events_error']})")


def print_account(r, lang):
    print(f"=== Account {r['account']} ({r['network']}) ===")
    print(f"Home domain: {r['home_domain'] or '-'} | subentries: {r['subentry_count']}")
    print("Flags: " + ", ".join(f"{k}={'YES' if v else 'no'}"
                                 for k, v in r["flags"].items()))
    print(f"Thresholds: {r['thresholds']}")
    for s in r["signers"]:
        print(f"  signer {s['key']} weight {s['weight']} ({s['type']})")
    for b in r["balances"]:
        print(f"  balance {fmt_num(b['balance'])} {b['asset']}"
              + (f" ({b['issuer']})" if b["issuer"] else " (native)"))


# --------------------------------------------------------------------- CLI
def main(argv=None):
    p = argparse.ArgumentParser(prog="orbitcheck", description=__doc__.splitlines()[0])
    p.add_argument("kind", choices=["asset", "contract", "account"])
    p.add_argument("target", help="CODE, CODE:ISSUER, contract C..., or account G...")
    p.add_argument("--network", choices=["mainnet", "testnet"], default="mainnet")
    p.add_argument("--lang", choices=["en", "id"], default="en")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    a = p.parse_args(argv)
    try:
        if a.kind == "asset":
            if ":" in a.target:
                code, issuer = a.target.split(":", 1)
                if not is_account_id(issuer):
                    p.error(f"issuer is not a valid G... account id: {issuer}")
                report, printer = check_asset(a.network, code.upper(), issuer), print_asset
            else:
                report, printer = check_asset_code(a.network, a.target.upper()), print_asset_code
        elif a.kind == "contract":
            if not is_contract_id(a.target):
                p.error(f"not a valid C... contract id: {a.target}")
            report, printer = check_contract(a.network, a.target), print_contract
        else:
            if not is_account_id(a.target):
                p.error(f"not a valid G... account id: {a.target}")
            report, printer = check_account(a.network, a.target), print_account
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code} from public endpoint: {e.reason}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        printer(report, a.lang)
    return 0


if __name__ == "__main__":
    sys.exit(main())
