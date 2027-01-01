"""Compare two complete F103 208-point ring survey exports offline."""

import argparse
import csv
import json
from math import hypot, isfinite
from pathlib import Path

from grid_results import RING_POINTS, RINGS_INNER_RADIUS, RINGS_RADII, RINGS_TOTAL, inner_mean, point, ring_point


POSITION = ("index", "order", "kind", "row", "column", "radius_mm", "ring_point", "x_mm", "y_mm")
SURVEY_FIELDS = (*POSITION, "contact_steps", "contact_mm", "from_saved_probe_mm", "from_inner_mean_mm")
RESULT_FIELDS = (*POSITION, "cold_contact_steps", "hot_contact_steps", "cold_contact_mm", "hot_contact_mm",
	"cold_from_inner_mean_mm", "hot_from_inner_mean_mm", "raw_delta_mm", "shape_delta_mm")


def survey_position(index):
	if index < 100:
		row, column = divmod(index, 10)
		order = 10*row+(9-column if row%2 else column)
		metadata = (index, order, "grid", row, column, "", "")
		x, y = point(row, column, 10, radius=RINGS_INNER_RADIUS)
	else:
		ring, sample = divmod(index-100, RING_POINTS)
		metadata = (index, index, "ring", "", "", RINGS_RADII[ring], sample)
		x, y = ring_point(ring, sample)
	return (*metadata, x/80, y/80)


def read_survey(path, positions):
	with path.open(encoding="utf-8", newline="") as source:
		reader = csv.reader(source, strict=True)
		try:
			if next(reader, None) != list(SURVEY_FIELDS):
				raise ValueError(f"{path}: expected the 208-point ring survey CSV header")
			rows = list(reader)
		except csv.Error as error:
			raise ValueError(f"{path}: invalid CSV at line {reader.line_num}: {error}") from error
	if len(rows) != RINGS_TOTAL:
		raise ValueError(f"{path}: expected {RINGS_TOTAL} points, found {len(rows)}")
	contacts = []
	for index, row in enumerate(rows):
		if len(row) != len(SURVEY_FIELDS):
			raise ValueError(f"{path}: point {index} has {len(row)} fields, expected {len(SURVEY_FIELDS)}")
		try:
			steps = int(row[len(POSITION)])
		except ValueError as error:
			raise ValueError(f"{path}: point {index} has invalid contact_steps") from error
		if not 1440 <= steps <= 1640:
			raise ValueError(f"{path}: point {index} has contact_steps outside 1440 to 1640")
		contacts.append(steps)
	mean = inner_mean(contacts)
	for index, (row, position, steps) in enumerate(zip(rows, positions, contacts, strict=True)):
		*metadata, x, y = position
		expected = (*metadata, f"{x:.4f}", f"{y:.4f}", steps, f"{steps/80:.4f}", f"{(steps-1480)/80:.4f}",
			f"{(steps-mean)/80:.6f}")
		for field, actual, value in zip(SURVEY_FIELDS, row, expected, strict=True):
			if actual != str(value):
				raise ValueError(f"{path}: point {index} has {field}={actual!r}, expected {str(value)!r}")
	return contacts, mean


def extremes(points, field):
	peak = max(points, key=lambda contact: contact[field])
	trough = min(points, key=lambda contact: contact[field])
	fields = ("index", "order", "x_mm", "y_mm", field)
	return {
		"peak": {key: peak[key] for key in fields},
		"trough": {key: trough[key] for key in fields},
		"span_mm": round(peak[field]-trough[field], 6),
	}


def nearest_point(points, xy):
	x, y = xy
	if not (isfinite(x) and isfinite(y)):
		raise ValueError("XY coordinates must be finite")
	distance, index = min((hypot(contact["x_mm"]-x, contact["y_mm"]-y), contact["index"]) for contact in points)
	if not isfinite(distance):
		raise ValueError("XY distance is outside the supported numeric range")
	return {"query_x_mm": x, "query_y_mm": y, "distance_mm": round(distance, 6), **points[index]}


def compare_surveys(cold_path, hot_path, *, output=None, xy=None):
	"""Return the JSON-ready summary. Write per-point differences if output is set."""
	positions = [survey_position(index) for index in range(RINGS_TOTAL)]
	cold_contacts, cold_mean = read_survey(Path(cold_path), positions)
	hot_contacts, hot_mean = read_survey(Path(hot_path), positions)
	datum_delta = hot_mean-cold_mean
	points = []
	for position, cold, hot in zip(positions, cold_contacts, hot_contacts, strict=True):
		points.append({
			**dict(zip(POSITION, position, strict=True)),
			"cold_contact_steps": cold,
			"hot_contact_steps": hot,
			"cold_contact_mm": cold/80,
			"hot_contact_mm": hot/80,
			"cold_from_inner_mean_mm": (cold-cold_mean)/80,
			"hot_from_inner_mean_mm": (hot-hot_mean)/80,
			"raw_delta_mm": (hot-cold)/80,
			"shape_delta_mm": (hot-cold-datum_delta)/80,
		})
	summary = {
		"points": len(points),
		"cold_inner_mean_mm": cold_mean/80,
		"hot_inner_mean_mm": hot_mean/80,
		"inner_mean_delta_mm": datum_delta/80,
		"raw_delta": extremes(points, "raw_delta_mm"),
		"shape_delta": extremes(points, "shape_delta_mm"),
	}
	if xy is not None:
		summary["nearest"] = nearest_point(points, xy)
	if output is not None:
		with Path(output).open("x", encoding="utf-8", newline="") as destination:
			writer = csv.DictWriter(destination, RESULT_FIELDS)
			writer.writeheader()
			writer.writerows(points)
	return summary


def main(argv=None):
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("cold", type=Path, help="Cold 208-point survey CSV")
	parser.add_argument("hot", type=Path, help="Hot 208-point survey CSV")
	parser.add_argument("--output", type=Path, help="Write the per-point CSV to a new file")
	parser.add_argument("--xy", nargs=2, type=float, metavar=("X", "Y"), help="Find the nearest measured point in mm")
	args = parser.parse_args(argv)
	try:
		summary = compare_surveys(args.cold, args.hot, output=args.output, xy=args.xy)
	except (OSError, ValueError) as error:
		parser.error(str(error))
	print(json.dumps(summary, indent=2))


if __name__ == "__main__":
	main()
