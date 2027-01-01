"""Parse the live and locked bed reports for a single supervised DEV-25 run."""
import re

from usb_client import require


LIVE = re.compile(r"HEAT MS:(\d+) T:(\d+) B:(\d+) ON:([01]) N:(\d+)")
FINAL = re.compile(r"BED MS:(\d+) BASE:(\d+) T:(\d+) B:(\d+) PEAK:(\d+) ON:(\d+) RUN:(\d+) "
	r"MIN:(\d+) MAX:(\d+) SUM:(\d+) N:(\d+) GAP:(\d+)")


class BedTrace:
	def __init__(self, stationary):
		self.stationary = stationary
		self.period = 1000 if stationary else 5000
		self.samples = []
		self.summary = None

	def receive(self, row):
		m = LIVE.fullmatch(row)
		require(m and self.summary is None, "Missing or malformed bed telemetry")
		ms, tool, bed, on, points = map(int, m.groups())
		previous = self.samples[-1][0] if self.samples else 0
		require(50 <= tool < 420 and 50 <= bed < (350 if self.stationary else 700),
			"Unexpected live temperature")
		require(100 <= ms <= 125 if not previous else self.period <= ms-previous <= self.period+125,
			"Missing or out-of-order bed sample")
		require((self.samples[-1][4] if previous else 0) <= points <= (0 if self.stationary else 208),
			"Invalid survey progress")
		require(not points or (ms >= 180000 and 630 <= bed <= 670), "Survey outside 65 C band")
		require(not self.stationary or ms < 10125 or not on, "Bed check still heating")
		self.samples.append((ms, tool, bed, on, points))

	def finish(self, row):
		match = FINAL.fullmatch(row)
		require(match and self.summary is None, "Missing bed shutdown report")
		self.summary = tuple(map(int, match.groups()))

	def verify(self, tool_after, bed_after, report):
		require(self.samples and self.summary, "Missing bed samples")
		ms, base, tool, bed, peak, fired, start, low, high, total, count, gap = self.summary
		require(0 <= ms-self.samples[-1][0] <= self.period+125 and 100 <= gap <= 125,
			"Missing terminal samples or stale thermal control")
		require(50 <= base <= 320 and 50 <= tool < 420 and 50 <= bed <= peak < 700 and
			0 < fired < ms and max(sample[2] for sample in self.samples) <= peak,
			"Inconsistent bed summary")
		require(5 <= tool_after < 42 and 5 <= bed_after < 70, "Check temperatures after shutdown")
		if self.stationary:
			require(20000 <= ms < 20125 and fired <= 10000 and start == low == high == total == count == 0,
				"Unexpected stationary bed interval")
			require(bed >= base+20 and peak < 350 and bed_after < 35 and any(row[3] for row in self.samples),
				"Check bed response")
			report(f"Bed response {base/10:.1f} to {bed/10:.1f} C. Power requested for {fired/1000:.3f} s.")
			return
		require(180000 <= start < 900000 and start < ms and 630 <= low <= bed <= high <= 670 and high <= peak,
			"Missing bed soak or survey outside 65 C band")
		require(count > 1 and (count-1)*100 <= ms-start < count*gap and low*count <= total <= high*count,
			"Invalid survey temperature statistics")
		require(self.samples[-1][4] == 208 and 55 <= bed_after < 70, "Unconfirmed hot survey return")
		for at, _, measured, _, points in self.samples:
			require(at >= start or not points, "Motion before temperature lock")
			if at >= start:
				require(low <= measured <= high, "Live sample outside survey range")
		report(f"Bed during motion {low/10:.1f} to {high/10:.1f} C, mean {total/count/10:.2f} C "
			f"from {count} samples. Warmup and soak {start/1000:.1f} s. Motion {(ms-start)/1000:.1f} s.")
