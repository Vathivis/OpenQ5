"""Exercise the survey comparison with full exports and damaged copies."""

import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from compare_surveys import compare_surveys
from grid_results import RINGS_TOTAL, save


class SurveyComparisonTest(unittest.TestCase):
	def setUp(self):
		directory = TemporaryDirectory()
		self.addCleanup(directory.cleanup)
		self.root = Path(directory.name)
		self.cold = self.root/"cold.csv"
		self.hot = self.root/"hot.csv"
		self.output = self.root/"difference.csv"
		self.contacts = [1540]*RINGS_TOTAL

	def test_identical_surveys_and_nearest_tie(self):
		save(self.cold, self.contacts)
		summary = compare_surveys(self.cold, self.cold, xy=(0, 0))
		self.assertEqual(summary["points"], 208)
		self.assertEqual(summary["inner_mean_delta_mm"], 0)
		for kind in ("raw", "shape"):
			result = summary[f"{kind}_delta"]
			self.assertEqual(result["peak"][f"{kind}_delta_mm"], 0)
			self.assertEqual(result["trough"][f"{kind}_delta_mm"], 0)
			self.assertEqual(result["span_mm"], 0)
		nearest = summary["nearest"]
		self.assertEqual((nearest["index"], nearest["x_mm"], nearest["y_mm"]), (44, -6.0375, -6.0375))
		self.assertAlmostEqual(nearest["distance_mm"], 6.0375*2**0.5, places=6)

	def test_uniform_shift_leaves_shape_unchanged(self):
		save(self.cold, self.contacts)
		save(self.hot, [value+8 for value in self.contacts])
		summary = compare_surveys(self.cold, self.hot)
		self.assertEqual(summary["inner_mean_delta_mm"], 0.1)
		self.assertEqual(summary["raw_delta"]["peak"]["raw_delta_mm"], 0.1)
		self.assertEqual(summary["raw_delta"]["trough"]["raw_delta_mm"], 0.1)
		self.assertEqual(summary["raw_delta"]["span_mm"], 0)
		self.assertEqual(summary["shape_delta"]["peak"]["shape_delta_mm"], 0)
		self.assertEqual(summary["shape_delta"]["trough"]["shape_delta_mm"], 0)
		self.assertEqual(summary["shape_delta"]["span_mm"], 0)

	def test_local_change_and_fractional_datum(self):
		for index, value in ((7, 1530), (44, 1539), (45, 1540), (54, 1541), (55, 1542), (100, 1550)):
			self.contacts[index] = value
		hot = [value+8 for value in self.contacts]
		for index, adjustment in ((7, -5), (44, 1), (45, 2), (54, 3), (55, 4), (100, 7)):
			hot[index] += adjustment
		save(self.cold, self.contacts)
		save(self.hot, hot)
		summary = compare_surveys(self.cold, self.hot, output=self.output)
		self.assertEqual(summary["cold_inner_mean_mm"], 1540.5/80)
		self.assertEqual(summary["hot_inner_mean_mm"], 1551/80)
		self.assertEqual(summary["inner_mean_delta_mm"], 0.13125)
		for kind, peak, trough in (("raw", 0.1875, 0.0375), ("shape", 0.05625, -0.09375)):
			result = summary[f"{kind}_delta"]
			self.assertEqual(result["peak"]["index"], 100)
			self.assertEqual(result["peak"][f"{kind}_delta_mm"], peak)
			self.assertEqual(result["trough"]["index"], 7)
			self.assertEqual(result["trough"][f"{kind}_delta_mm"], trough)
			self.assertEqual(result["span_mm"], 0.15)
		with self.output.open(encoding="utf-8", newline="") as source:
			rows = list(csv.DictReader(source))
		self.assertEqual(len(rows), 208)
		self.assertEqual([int(row["index"]) for row in rows], list(range(208)))
		self.assertEqual((rows[10]["order"], rows[19]["order"], rows[100]["order"]), ("19", "10", "100"))
		self.assertEqual(float(rows[7]["cold_contact_mm"]), 1530/80)
		self.assertEqual(float(rows[7]["hot_contact_mm"]), 1533/80)
		self.assertEqual(float(rows[7]["shape_delta_mm"]), -0.09375)
		self.assertAlmostEqual(sum(float(rows[index]["shape_delta_mm"]) for index in (44, 45, 54, 55)), 0)
		x = float(rows[100]["x_mm"])+0.02
		y = float(rows[100]["y_mm"])-0.02
		nearest = compare_surveys(self.cold, self.hot, xy=(x, y))["nearest"]
		self.assertEqual((nearest["index"], nearest["order"], nearest["radius_mm"]), (100, 100, 83))
		self.assertAlmostEqual(nearest["distance_mm"], 0.02*2**0.5, places=6)

	def test_invalid_exports_leave_no_output(self):
		save(self.cold, self.contacts)
		with self.cold.open(encoding="utf-8", newline="") as source:
			valid = list(csv.reader(source))
		for index, column, value, message in (
			(-1, 0, "point", "CSV header"),
			(19, 0, "18", "point 19 has index"),
			(19, 1, "19", "point 19 has order"),
			(101, 6, "0", "point 101 has ring_point"),
			(101, 7, "0.0000", "point 101 has x_mm"),
			(44, 9, "nan", "point 44 has invalid contact_steps"),
			(44, 9, "1439", "point 44 has contact_steps outside"),
			(44, 10, "1.0000", "point 44 has contact_mm"),
			(44, 11, "1.0000", "point 44 has from_saved_probe_mm"),
			(44, 12, "1.000000", "point 44 has from_inner_mean_mm"),
		):
			with self.subTest(message=message):
				rows = [row.copy() for row in valid]
				rows[index+1][column] = value
				self.assert_invalid_csv(rows, message)
		self.assert_invalid_csv(valid[:-1], "expected 208 points, found 207")
		self.assert_invalid_csv(valid+[valid[-1]], "expected 208 points, found 209")
		self.assert_invalid_csv([*valid[:-1], valid[-1]+["extra"]], "point 207 has 14 fields")
		self.assert_invalid_csv([*valid[:11], valid[12], valid[11], *valid[13:]], "point 10 has index")

	def assert_invalid_csv(self, rows, message):
		with self.hot.open("w", encoding="utf-8", newline="") as destination:
			csv.writer(destination).writerows(rows)
		with self.assertRaisesRegex(ValueError, message):
			compare_surveys(self.cold, self.hot, output=self.output)
		self.assertFalse(self.output.exists())

	def test_invalid_xy_and_existing_output(self):
		save(self.cold, self.contacts)
		with self.assertRaisesRegex(ValueError, "XY coordinates must be finite"):
			compare_surveys(self.cold, self.cold, output=self.output, xy=(0, float("nan")))
		self.assertFalse(self.output.exists())
		self.output.write_text("existing file\n", encoding="utf-8")
		with self.assertRaises(FileExistsError):
			compare_surveys(self.cold, self.cold, output=self.output)
		self.assertEqual(self.output.read_text(encoding="utf-8"), "existing file\n")


if __name__ == "__main__":
	unittest.main()
