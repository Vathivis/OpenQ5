"""Tests for startup.py. Set Q5_ARCHIVE to run the stock-image checks."""
import os
from pathlib import Path
import unittest

from startup import RAM, TARGETS, ranges, reconstruct, stock_image


class StartupTests(unittest.TestCase):
	def test_ranges_are_half_open(self):
		self.assertEqual(ranges(bytes([0, 1, 1, 0, 1])), [
			[RAM + 1, RAM + 3], [RAM + 4, RAM + 5],
		])
		self.assertEqual(ranges(bytes(4)), [])

	def test_reject_unknown_image(self):
		for target in TARGETS.values():
			with self.assertRaisesRegex(ValueError, "Unrecognized"):
				reconstruct(bytes(16), target)

	@unittest.skipUnless(os.environ.get("Q5_ARCHIVE"), "Set Q5_ARCHIVE to the local Q5.zip")
	def test_stock_initialization(self):
		archive = Path(os.environ["Q5_ARCHIVE"])
		expected = {
			"F103": "214b22e22c9a9126df4a627cb0cbbf857a431081ff0eeb08b7d0a0b1be732ddf",
			"F407": "556df34fe7072bedbecaaf9f690e39627a6c8ae7c84b8011207a450928f9175e",
		}
		for name, target in TARGETS.items():
			with self.subTest(target=name):
				ram, report = reconstruct(stock_image(archive, target), target)
				self.assertEqual(report["ram_sha256"], expected[name])
				self.assertEqual(len(ram), target["bss_end"] - RAM)
				self.assertEqual(ram[target["bss_start"] - RAM:], bytes(target["bss_end"] - target["bss_start"]))
				self.assertEqual(report["written_ranges"][-1], [target["bss_start"], target["bss_end"]])


if __name__ == "__main__":
	unittest.main()
