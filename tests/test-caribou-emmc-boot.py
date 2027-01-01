"""Regression cases for SD boots with an installed eMMC. No devices required."""
from pathlib import Path
import runpy
import unittest

review = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/check-emmc-boot.py"))["review"]
HOST = "sunxi:sunxi_mmc_host-4022000.sdmmc:"
CLOCK = HOST + "[INFO]: sdc set ios:clk {}Hz bm PP pm ON vdd 21 width 8 timing {} dt B"
NORMAL = [
    HOST + "[INFO]: SD/MMC/SDIO Host Controller Driver(v5.59)",
    HOST + "[ERR]: manual set ocr",
    HOST + "[ERR]: avoid to switch power_off_notification to POWERED_ON(0x01)",
    CLOCK.format(50000000, "MMC-HS(SDR20)"),
    "mmc0: Command Queue Engine enabled",
    " mmcblk0: p1 p2 p3 p4",
]


def trace(messages):
    return [f"[    {4.5 + i * .001:.6f}] caribou kernel: {line}" for i, line in enumerate(messages)]


class EmmcBoot(unittest.TestCase):
    def test_conservative_boot_and_independent_controllers(self):
        other = ["4020000.sdmmc:[ERR]: timeout", "4021000.sdmmc:[ERR]: timeout",
                 "I/O error, dev mmcblk1, sector 0", "mmc2: CRC"]
        self.assertEqual(review(trace(NORMAL + other), True)["result"], "OK")

    def test_recovery_cannot_pass_by_ending_at_50(self):
        fast = CLOCK.format(200000000, "MMC-HS400")
        report = review(trace(NORMAL[:1] + [fast, "mmc0: running CQE recovery"] + NORMAL[1:]), True)
        self.assertEqual(report["final_timing"][0], 50000000)
        self.assertEqual(report["maximum_Hz"], 200000000)
        self.assertIn("unexpected-fast-mode", report["reasons"])
        self.assertIn("review-controller-errors", report["reasons"])

    def test_cap_alone_is_not_sufficient(self):
        for mode in ("MMC-HS200", "MMC-HS400", "MMC-DDR52"):
            with self.subTest(mode=mode):
                bad = NORMAL[:3] + [CLOCK.format(50000000, mode)] + NORMAL[3:]
                self.assertIn("unexpected-fast-mode", review(trace(bad), True)["reasons"])

    def test_missing_and_unordered_evidence(self):
        for rows in ([], NORMAL[1:], NORMAL[:-1], NORMAL[:-2] + NORMAL[-1:], NORMAL[:3] + NORMAL[4:]):
            self.assertEqual(review(trace(rows))["result"], "REVIEW")
        self.assertIn("unordered-log", review(reversed(trace(NORMAL)))["reasons"])

    def test_all_fault_classes_even_after_enumeration(self):
        for event in ("sunxi-mmc 4022000.sdmmc: smc 0 p2 err, DCE EBE !!",
                      HOST + "[ERR]: smc 0 p2 err, cmd 12, RTO !!",
                      HOST + "[ERR]: smc 0 p2 err, cmd 6, RCE !!",
                      "mmc0: cqhci: Failed to halt", "mmc0: running CQE recovery",
                      "Buffer I/O error on dev mmcblk0p1", "I/O error, dev mmcblk0, sector 0",
                      HOST + "[INFO]: retry:start", HOST + "[ERR]: unknown error"):
            with self.subTest(event=event):
                self.assertEqual(review(trace(NORMAL + [event]))["result"], "REVIEW")


if __name__ == "__main__":
    unittest.main()
