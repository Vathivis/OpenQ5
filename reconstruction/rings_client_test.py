# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Verify DEV-22 ring reports, serial pacing and the 208-point PC export with fixtures."""
import csv
from math import cos, hypot, radians, sin
from pathlib import Path
from tempfile import TemporaryDirectory

from bench_client import Session, check_reference, require
from fast_client_test import FAST_LEVEL, FAST_SEEK, no_contacts, refused
from grid_results import RINGS_RELEASE, check_grid, inner_mean, ring_point, save
from relaxed_client_test import RelaxedBench, motion, scan
import usb_client as usb


XY = 191217
RADII = (83, 89, 95)
HEIGHTS = tuple(1440+(i*53)%201 for i in range(208))


def ring_rows(heights=HEIGHTS):
	start = motion("reference")[:11]
	down = sum(2040-n for n in heights)
	groups = 23765+14802*2+XY+2*down
	rows = [f"ROW {r} Z:"+" ".join(map(str, heights[r*10:r*10+10])) for r in range(10)]
	for k, radius in enumerate(RADII):
		for block in range(4):
			first = 100+36*k+9*block
			rows.append(f"RING {radius} {block} Z:"+" ".join(map(str, heights[first:first+9])))
	return [*start, f"RINGS IN:14802 XY:{XY} DOWN:{down} UP:{down} OUT:14802 COUNT:208", *rows,
		FAST_LEVEL, scan(windows=groups+18+208*8, late=4, lag=1500), f"DONE GROUPS {groups} LOCKED RESET"]


def ring_bench(rows, action="rings", **kwargs):
	return RelaxedBench(action, rows, release=RINGS_RELEASE, **kwargs)


def hidden_on_failure(wire, *, started=True, error=""):
	no_contacts(wire, started=started, error=error)
	require(not any(row.startswith("RING ") for row in wire.reports), "Partial ring heights were reported")


def reports():
	rows = ring_rows()
	parsed, groups = check_grid(rows[11:-3], RINGS_RELEASE, rings=True)
	require(parsed == HEIGHTS and groups == 14802*2+XY+sum(2*(2040-z) for z in HEIGHTS),
		"Wrong ring normalization or travel")
	parsed = check_reference([*rows[6:-3], rows[-2]], rows[-1], (26, 18, 0), RINGS_RELEASE, limit=17642,
		rings=True, edge_profile=True)
	require(parsed == HEIGHTS, "Wrong checked reference coordinates")
	wire = ring_bench(rows, cold=(23.9, 18.8))
	require(wire.run() == HEIGHTS and wire.actions == ["BENCH RINGS"] and wire.final and wire.resets == 1 and not wire.input,
		"Incomplete ring survey")
	require([row for row in wire.reports if row.startswith(("ROW ", "RING "))] == rows[12:-3],
		"Published ring rows are out of order")
	for i in range(6, len(rows)):
		for bad in (rows[:i]+rows[i+1:], rows[:i]+rows[i:i+1]+rows[i:]):
			hidden_on_failure(ring_bench(bad))
	for index, before, after in ((11, "XY:191217", "XY:191218"), (11, "OUT:14802", "OUT:14801"),
			(11, "UP:", "UP:1"), (11, "COUNT:208", "COUNT:100"), (12, "ROW 0", "ROW 1"),
			(22, "RING 83 0", "RING 89 0"), (25, "RING 83 3", "RING 83 2"),
			(33, " Z:", " Z:1439 "),
			(-2, "LAGUS 1500", "LAGUS 2501"), (-2, "GUARD OK", "GUARD ADC RAIL"),
			(-1, "GROUPS ", "GROUPS 1")):
		bad = rows.copy()
		bad[index] = bad[index].replace(before, after, 1)
		require(bad[index] != rows[index], "Fixture did not change")
		hidden_on_failure(ring_bench(bad))
	bad = rows.copy()
	bad[33] = bad[33].rpartition(" ")[0]+" 1641"
	hidden_on_failure(ring_bench(bad), error="Grid contact outside limits")
	hidden_on_failure(ring_bench(rows, action="grid"), error="Missing grid summary")
	hidden_on_failure(ring_bench(rows, stock=False), started=False, error="Unexpected probe profile")
	hidden_on_failure(ring_bench(rows, trims=(25, 18, 0)), started=False, error="Unexpected probe profile")
	for fail in ("trial", "no-contact", "held", "switch", "flag"):
		hidden_on_failure(ring_bench(rows, fail=fail), started=False)
	for fail in ("changed", "unlock", "last-switch", "hot", "late-CHECK?"):
		hidden_on_failure(ring_bench(rows, fail=fail))
	abort = [*rows[:11], "RINGS IN:14802 XY:1 DOWN:0 UP:0 OUT:0 COUNT:0", FAST_SEEK,
		scan(windows=39000, guard="GRID INPUT"), "ABORT GROUPS 38568 LOCKED RESET"]
	wire = ring_bench(abort)
	hidden_on_failure(wire, error="Motion stopped")
	require(wire.resets == 1 and abort[-2] in wire.reports and abort[-1] in wire.reports,
		"Missing guarded abort or restart")
	hidden_on_failure(ring_bench([*abort[:12], rows[12], *abort[12:]]))
	legacy = RelaxedBench("rings", rows, release="dev-21")
	hidden_on_failure(legacy, started=False, error="Invalid action for selected build")
	session = Session(legacy, release=RINGS_RELEASE, clock=lambda: legacy.now, report=lambda *_: None)
	refused(lambda: session.run("rings"), "Expected confirmed DEV-22")
	require(not legacy.actions, "Wrong firmware reached a bench action")
	print("PASS 208-point wire reports, single bench request, all missing/repeated lines, wrong mode and locked aborts")


class PacedRing(RelaxedBench):
	def __init__(self, silence):
		super().__init__("rings", ring_rows(), release=RINGS_RELEASE)
		self.silence = silence

	def send(self, line):
		if line != "BENCH RINGS":
			return super().send(line)
		require(not self.input, "Motion request overlapped a reply")
		self.actions.append(line)
		self.start()
		blocks = [(row+"\r\n").encode("ascii") for row in self.rows[:6]]
		blocks.extend([b""]*round(self.silence/self.timeout))
		for row in self.rows[6:]:
			data = (row+"\r\n").encode("ascii")
			for offset in range(0, len(data), 13):
				blocks.extend((data[offset:offset+13], b""))
		# The last split pause belongs to the application, not the restart.
		self.input.extendleft(reversed(blocks[:-1]))


def pacing():
	wire = PacedRing(2040)
	require(wire.run() == HEIGHTS and not wire.input and wire.final, "Lost a paused or fragmented report")
	for elapsed, wire in ((2040, wire), (2042, PacedRing(2043))):
		if elapsed > 2040:
			hidden_on_failure(wire, error="Missing or incomplete reply")
		require(wire.actions == ["BENCH RINGS"] and wire.pulses[-1]-wire.pulses[0] >= elapsed-.1
			and max(b-a for a, b in zip(wire.pulses, wire.pulses[1:])) < .1, "Lost heartbeat during survey")
	print("PASS 1,920-second survey budget plus homing, continuous heartbeat and fragmented ring lines")


def exact_step(value):
	nearest = round(value)
	return nearest if abs(value-nearest) < 1e-10 else int(value)


def export():
	with TemporaryDirectory() as directory:
		path = Path(directory)/"rings.csv"
		broken = path.with_name("partial.csv")
		refused(lambda: save(broken, HEIGHTS[:-1]), "Incomplete grid")
		require(not broken.exists(), "Partial report created a file")
		save(path, HEIGHTS)
		with path.open(encoding="utf-8", newline="") as source:
			reader = csv.DictReader(source)
			require(reader.fieldnames == "index order kind row column radius_mm ring_point x_mm y_mm contact_steps contact_mm from_saved_probe_mm from_inner_mean_mm".split(),
				"Wrong ring CSV columns")
			data = list(reader)
		require(len(data) == 208, "Missing CSV record")
		datum = sum(HEIGHTS[i] for i in (44, 45, 54, 55))/4
		require(inner_mean(HEIGHTS) == datum, "Wrong common height datum")
		for index, row in enumerate(data):
			if index < 100:
				r, c = divmod(index, 10)
				order = 10*r+(9-c if r%2 else c)
				i, j = 2*c-9, 2*r-9
				factor = 6160*max(abs(i), abs(j))/(9*hypot(i, j))
				x, y = int(i*factor), int(j*factor)
				address = ("grid", str(r), str(c), "", "")
			else:
				k, j = divmod(index-100, 36)
				order = index
				angle = radians((400-40*k+30*j)/3)
				radius = RADII[k]*80
				x, y = exact_step(radius*cos(angle)), exact_step(radius*sin(angle))
				require(ring_point(k, j) == (x, y), "A ring coordinate differs from its angle")
				address = ("ring", "", "", str(RADII[k]), str(j))
			require((int(row["index"]), int(row["order"])) == (index, order), "Wrong visit indexes")
			require(tuple(row[k] for k in ("kind", "row", "column", "radius_mm", "ring_point")) == address,
				"Wrong point address")
			z = HEIGHTS[index]
			require((row["x_mm"], row["y_mm"], int(row["contact_steps"])) == (f"{x/80:.4f}", f"{y/80:.4f}", z),
				"Wrong CSV geometry or height")
			require((row["contact_mm"], row["from_saved_probe_mm"], row["from_inner_mean_mm"]) ==
				(f"{z/80:.4f}", f"{(z-1480)/80:.4f}", f"{(z-datum)/80:.6f}"), "Wrong height datum")
		require(ring_point(1, 6) == (-7120, 0) and ring_point(1, 15) == (0, -7120)
			and ring_point(1, 0)[0] == -3560, "An exact axis or half radius lost a step")
		try:
			save(path, HEIGHTS)
		except FileExistsError:
			pass
		else:
			raise AssertionError("Overwrote a survey")
	print("PASS 208 independent coordinates, visit order, exact ring axes, CSV height datum and no partial file")


def dma_status():
	class Sensor(RelaxedBench):
		def send(self, line):
			require(line == "ADC DMA?" and not self.input, "Unexpected sensor request")
			self.actions.append(line)
			self.input.extend((row+"\r\n").encode("ascii") for row in [*self.rows, "ok"])

	good = "DMA PAIRS:16 TOOL:3936 BED:3944"
	link = Sensor("dma", [good], release=RINGS_RELEASE)
	require(link.session().run("dma") == (3936, 3944) and link.actions == ["ADC DMA?"] and not link.input,
		"Missing or repeated sensor request")
	for rows in ([], [good, good], [good.replace("16", "8")], [good.replace("3936", "3")],
			[good.replace("3944", "4089")], [good+" EXTRA"], [good.replace("BED", "TOOL")]):
		link = Sensor("dma", rows, release=RINGS_RELEASE)
		refused(lambda: link.session().run("dma"), "Invalid DMA sensor report")
		require(link.actions == ["ADC DMA?"], "Repeated sensor request")
	legacy = Sensor("dma", [], release="dev-21")
	refused(lambda: legacy.session().run("dma"), "Invalid action")
	require(not legacy.actions, "Sent DMA command to older firmware")
	print("PASS locked DMA query, channel order, count, rail and version checks")


def verify():
	identity = "FIRMWARE_NAME:OpenQ5 F103 DEV-22"
	require(usb.RELEASES[RINGS_RELEASE].identity == identity, "Wrong ring survey firmware identity")
	dma_status()
	reports()
	pacing()
	export()


if __name__ == "__main__":
	verify()
