#!/usr/bin/env python3
"""Offline unit tests for OrbitCheck (no network). Run: python3 -m unittest discover tests"""
import base64
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import orbitcheck as oc

USDC_ISSUER = "GA5ZSEJYB37JRC5AVCIA5MOP4RHTM335X2KGX3IHOJAPP5RE34K4KZVN"
USDC_SAC = "CCW67TSZV3SSS2HXMBQ5JFGCKJNXKZM7UQUWUZPUTHXSTZLEO7SJMI75"


def u32(n):
    return struct.pack(">I", n)


def sc_symbol(s):
    b = s.encode()
    return u32(15) + u32(len(b)) + b + b"\x00" * ((4 - len(b) % 4) % 4)


def sc_u32(n):
    return u32(3) + u32(n)


class StrKeyTest(unittest.TestCase):
    def test_account_and_contract(self):
        self.assertTrue(oc.is_account_id(USDC_ISSUER))
        self.assertTrue(oc.is_contract_id(USDC_SAC))
        self.assertFalse(oc.is_account_id(USDC_SAC))
        self.assertFalse(oc.is_contract_id(USDC_ISSUER))

    def test_bad_checksum_rejected(self):
        bad = USDC_ISSUER[:-1] + ("A" if USDC_ISSUER[-1] != "A" else "B")
        self.assertFalse(oc.is_account_id(bad))
        self.assertFalse(oc.is_account_id("not-a-key"))


class XdrTest(unittest.TestCase):
    def test_ledger_key_shape(self):
        raw = base64.b64decode(oc.contract_instance_ledger_key(USDC_SAC))
        # type(6) + addr type(1) + 32B hash + key type(20) + durability(1)
        self.assertEqual(len(raw), 4 + 4 + 32 + 4 + 4)
        self.assertEqual(struct.unpack(">I", raw[:4])[0], 6)
        self.assertEqual(struct.unpack(">I", raw[40:44])[0], 20)

    def _instance_entry(self, executable, storage):
        raw = u32(6) + u32(0) + u32(1) + b"\x11" * 32 + u32(20) + u32(1)
        raw += u32(19) + executable
        if storage is None:
            raw += u32(0)
        else:
            raw += u32(1) + u32(len(storage))
            for k, v in storage:
                raw += k + v
        return base64.b64encode(raw).decode()

    def test_parse_sac_instance(self):
        entry = self._instance_entry(u32(1), [(sc_symbol("METADATA"), sc_u32(7))])
        info = oc.parse_contract_instance_entry(entry)
        self.assertEqual(info["executable"], "stellar_asset")
        self.assertEqual(info["instance_storage_entries"], 1)
        self.assertEqual(info["instance_storage_keys"], ["METADATA"])

    def test_parse_wasm_instance(self):
        entry = self._instance_entry(u32(0) + b"\xab" * 32, None)
        info = oc.parse_contract_instance_entry(entry)
        self.assertEqual(info["executable"], "wasm")
        self.assertEqual(info["wasm_hash"], "ab" * 32)
        self.assertEqual(info["instance_storage_entries"], 0)


class VerdictTest(unittest.TestCase):
    def base_report(self):
        return {
            "flags": {"auth_required": False, "auth_revocable": False,
                      "auth_immutable": False, "auth_clawback_enabled": False},
            "toml": {"home_domain": "example.com", "currency_listed": True},
            "holders_authorized": 5000,
            "same_code_issuers_sampled": 1,
            "same_code_issuers_with_more_holders": 0,
            "order_book_vs_xlm": {"bids": 5, "spread_pct": 0.1},
        }

    def test_clean_asset(self):
        keys = [k for _, k in oc.asset_verdict(self.base_report())]
        self.assertEqual(keys, ["toml_verified"])

    def test_clawback_and_impersonation_flagged(self):
        r = self.base_report()
        r["flags"]["auth_clawback_enabled"] = True
        r["same_code_issuers_with_more_holders"] = 3
        r["same_code_issuers_sampled"] = 200
        verdict = oc.asset_verdict(r)
        self.assertIn(("risk", "clawback"), verdict)
        self.assertIn(("risk", "not_top_issuer"), verdict)

    def test_every_verdict_key_has_both_languages(self):
        r = self.base_report()
        r["flags"] = {k: True for k in r["flags"]}
        r["toml"] = {"home_domain": None, "currency_listed": False}
        r["holders_authorized"] = 1
        r["order_book_vs_xlm"] = {"bids": 0}
        for _, key in oc.asset_verdict(r):
            self.assertIn(key, oc.STR["en"])
            self.assertIn(key, oc.STR["id"])


if __name__ == "__main__":
    unittest.main()
