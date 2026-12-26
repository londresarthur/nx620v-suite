#!/usr/bin/env python3
"""Offline unit tests for Phase 1 & Phase 2 tooling (zero router mutations)."""

from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools" / "wifi_bench"))
sys.path.insert(0, str(REPO_ROOT / "tools" / "nx_precal_kmod"))

import bench_harness as bh
import diff_snapshots as ds
import make_tables as mt
import precal_manager as pm
import rf_snapshot as rfs


class FakeModem:
    def __init__(self, responses: dict[str, str]):
        self.responses = responses

    def run_shell(self, cmds, timeout=10.0):
        joined = " ; ".join(cmds)
        for k, v in self.responses.items():
            if k in joined:
                return v
        return ""


class TestPhase1And2(unittest.TestCase):
    def test_make_tables_audit_and_links(self):
        data_dir = REPO_ROOT / "docs" / "wifi-mt7915" / "benchmarks" / "data"
        audit = mt.audit_data_dir(data_dir)
        self.assertEqual(audit["parse_errors"], [])
        self.assertGreaterEqual(audit["jsonl_count"], 16)
        self.assertIn("agg_state_80M_4x4.txt", audit["empty_files"])
        self.assertEqual(mt.check_doc_links(REPO_ROOT / "docs" / "wifi-mt7915"), [])

    def test_netsh_parser_ptbr_and_en(self):
        pt = (
            "    Estado                 : conectado\n"
            "    SSID                   : TestAP-5G\n"
            "    BSSID do AP            : aa:bb:cc:11:22:33\n"
            "    Canal                  : 100\n"
            "    Taxa de recepção (Mbps): 2401.9\n"
            "    Taxa de transmissão (Mbps): 2161.8\n"
            "    Sinal                  : 99%\n"
            "    Rssi                   : -22\n"
        )
        p = bh.parse_netsh_wlan_interfaces(pt)
        self.assertTrue(p["connected"])
        self.assertEqual(p["channel"], 100)
        self.assertEqual(p["signal_pct"], 99)
        self.assertEqual(p["rssi_dbm"], -22)
        self.assertAlmostEqual(p["rx_mbps"], 2401.9)

        en = "    State : connected\n    Channel : 48\n    Signal : 82%\n    Rssi : -47\n"
        e = bh.parse_netsh_wlan_interfaces(en)
        self.assertTrue(e["connected"])
        self.assertEqual(e["channel"], 48)
        self.assertEqual(e["rssi_dbm"], -47)

    def test_stats_and_abba(self):
        s = bh.summarize_values([1100.0, 1200.0, 1210.0, 1220.0, 1250.0])
        self.assertEqual(s["n"], 5)
        self.assertEqual(s["median"], 1210.0)
        self.assertGreater(s["ci95_half"], 0.0)
        self.assertEqual(bh.build_abba_order(["A", "B", "C"]), ["A", "B", "C", "C", "B", "A"])

    def test_dlm_6word_and_digest_guard(self):
        good_regs = "\n".join(
            [
                "rai0 mac:[0x245698]:00000302",
                "rai0 mac:[0x24569c]:00000004",
                "rai0 mac:[0x2456a0]:00000008",
                "rai0 mac:[0x2456a4]:00000504",
                "rai0 mac:[0x2456a8]:00000010",
                "rai0 mac:[0x2456ac]:00000020",
            ]
        )
        sha = "a" * 64
        m_ok = FakeModem({"iwpriv rai0 mac": good_regs, "sha256sum": f"ALGO=sha256\n{sha}  mt_wifi.ko"})
        ident = {"mt_wifi_path": "/lib/modules/mt_wifi.ko"}
        abi = {"ref_sha256": sha, "n9_build_date": "20231012183104"}
        res_ok = pm.verify_n9_dlm_and_firmware(m_ok, ident, abi)
        self.assertTrue(res_ok["ok"])

        # Changed mt_wifi.ko hash (TR-069 upgrade simulation) must abort!
        m_upg = FakeModem({"iwpriv rai0 mac": good_regs, "sha256sum": f"ALGO=sha256\n{'b'*64}  mt_wifi.ko"})
        res_bad = pm.verify_n9_dlm_and_firmware(m_upg, ident, abi)
        self.assertFalse(res_bad["ok"])
        self.assertFalse(res_bad["mt_wifi_digest_ok"])

        # Corrupted 4th DLM word must abort even if 0x245698 matches!
        bad_regs = good_regs.replace("00000504", "00000999")
        m_bad_dlm = FakeModem({"iwpriv rai0 mac": bad_regs, "sha256sum": f"ALGO=sha256\n{sha}  mt_wifi.ko"})
        res_bad2 = pm.verify_n9_dlm_and_firmware(m_bad_dlm, ident, abi)
        self.assertFalse(res_bad2["ok"])
        self.assertFalse(res_bad2["dlm_6words_ok"])

    def test_synthetic_dpd_builders(self):
        cache_bin = REPO_ROOT / "data" / "precal" / "8c902de1ab2a_mt7915_5g.bin"
        if cache_bin.exists():
            tpl = cache_bin.read_bytes()[4096:6144]
        else:
            tpl = bytes(2048)
        id_blob = pm.build_identity_dpd_blob(tpl)
        self.assertEqual(len(id_blob), 2048)
        for a in range(4):
            base = a * 0x1C4
            fl = struct.unpack_from("<5I", id_blob, base + 0x1B0)
            self.assertEqual(fl, (0x200, 0, 0, 0, 0))
            g0 = struct.unpack_from("<32I", id_blob, base + 0x008)
            self.assertTrue(all(x == 0 for x in g0))

        dest_blob = pm.build_destructive_dpd_blob(tpl)
        self.assertEqual(len(dest_blob), 2048)
        for a in range(4):
            base = a * 0x1C4
            fl = struct.unpack_from("<5I", dest_blob, base + 0x1B0)
            self.assertEqual(fl, (0x200, 0, 0, 0, 0))
            g0 = struct.unpack_from("<32I", dest_blob, base + 0x008)
            self.assertEqual(g0[13], 0)  # ref point preserved
            self.assertNotEqual(g0[0], 0)

    def test_rf_snapshot_blocks_clear_on_read_mib(self):
        with self.assertRaises(ValueError):
            rfs.build_snapshot_req([0x820ED010], [])
        with self.assertRaises(ValueError):
            rfs.build_snapshot_req([0x820FD020], [])
        req = rfs.build_snapshot_req([0x8308E7A0], [(0, 0x0000)])
        self.assertEqual(len(req), 24 + 4 + 8)

    def test_diff_snapshots(self):
        d = ds.diff_phy_band0_vs_band1({"0x8308e7a0": "0x2d7f2d00", "0x8309e7a0": "0x00000000"})
        self.assertEqual(len(d), 1)
        self.assertEqual(d[0]["reg"], "+0xe7a0")
        self.assertIn(8, d[0]["bits"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
