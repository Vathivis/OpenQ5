"""Validate the nozzle, part fan and fixed extruder feed reports."""
import re
from typing import NamedTuple

from usb_client import require


LIVE = re.compile(r"NOZ MS:([0-9]+) T:([0-9]+) B:([0-9]+) ST:([1-5]) PWM:([0-9]+) FAN:([01])")
FINAL = re.compile(r"NOZZLE MS:([0-9]+) BASE:([0-9]+) T:([0-9]+) B:([0-9]+) PEAK:([0-9]+) "
	r"ON:([0-9]+) FAN:([0-9]+) HOLD:([0-9]+) OFF:([0-9]+) MIN:([0-9]+) MAX:([0-9]+) "
	r"SUM:([0-9]+) N:([0-9]+) GAP:([0-9]+) CUT:([0-9]+)")
FEED_SUMMARY = re.compile(r"FEED STEPS:([0-9]+) START:([0-9]+) END:([0-9]+) MIN:([0-9]+) MAX:([0-9]+)")
FAN, LOW_HEAT, HIGH_HEAT, HOLD, COOL = range(1, 6)
PWM_LIMIT = {FAN: 0, LOW_HEAT: 128, HIGH_HEAT: 192, HOLD: 192, COOL: 0}
LIVE_PERIOD = 1000
CONTROL_MIN = 100
CONTROL_MAX = 125
BUDGET_SECONDS = {"fancheck": 8, "hotend": 300, "clean": 300, "feed": 300, "feed10": 300}


class FeedLimits(NamedTuple):
	steps: int
	deadline_ms: int
	minimum_hold_ms: int


FEED_LIMITS = {"feed": FeedLimits(367, 2000, 0), "feed10": FeedLimits(3670, 20000, 12000)}


class Sample(NamedTuple):
	ms: int
	tool: int
	bed: int
	stage: int
	pwm: int
	fan: int


class Feed(NamedTuple):
	steps: int
	start: int
	end: int
	low: int
	high: int


class NozzleTrace:
	def __init__(self, action, *, direct=False):
		require(action in BUDGET_SECONDS, "Unknown nozzle test")
		self.fan = action == "fancheck"
		self.direct = direct
		self.feed_limits = FEED_LIMITS.get(action)
		self.maximum = BUDGET_SECONDS[action]*1000+(CONTROL_MAX-1 if self.fan else 0)
		self.tool_limit = 400 if self.fan else 2250
		self.bed_limit = 700 if self.direct else 400
		self.samples = []
		self.summary = None
		self.feed = None

	def receive(self, row):
		match = LIVE.fullmatch(row)
		require(match and self.summary is None, "Missing or malformed nozzle telemetry")
		sample = Sample(*map(int, match.groups()))
		require(50 <= sample.tool < self.tool_limit and 50 <= sample.bed < self.bed_limit,
			"Unexpected live nozzle or bed temperature")
		if self.samples:
			previous = self.samples[-1]
			require(LIVE_PERIOD <= sample.ms-previous.ms <= LIVE_PERIOD+CONTROL_MAX,
				"Missing or out-of-order nozzle sample")
			require(sample.stage >= previous.stage, "Nozzle stage moved backwards")
		else:
			require(CONTROL_MIN <= sample.ms <= CONTROL_MAX, "Missing first nozzle sample")
			initial = HIGH_HEAT if self.direct else FAN if self.fan else LOW_HEAT
			require(sample.stage == initial, "Wrong initial nozzle stage")
			if self.direct:
				require(sample.pwm == 0, "Nozzle power present before target acceptance")
		require(sample.ms <= self.maximum and sample.pwm <= PWM_LIMIT[sample.stage],
			"Nozzle runtime or PWM outside limits")
		if self.fan:
			require(sample.stage == FAN and sample.fan == 1, "Invalid part fan pulse")
		else:
			require(sample.stage != FAN and sample.fan == 0, "Part fan active during the nozzle check")
			if not self.direct:
				require(sample.stage == LOW_HEAT or sample.ms >= 5000, "Nozzle left the 60 C stage too early")
				require(sample.stage != LOW_HEAT or sample.tool < 700, "Nozzle outside 60 C approach limits")
			if self.feed_limits and sample.stage == HOLD:
				require(sample.ms >= self.feed_limits.minimum_hold_ms, "Feed hold started too early")
			require(sample.stage != HOLD or 2100 <= sample.tool <= 2200, "Nozzle outside hold band")
		self.samples.append(sample)

	def finish(self, row):
		match = FINAL.fullmatch(row)
		require(match and self.summary is None, "Missing or malformed nozzle shutdown report")
		self.summary = tuple(map(int, match.groups()))

	def finish_feed(self, row):
		match = FEED_SUMMARY.fullmatch(row)
		require(match and self.summary is not None and self.feed is None, "Missing or malformed feed report")
		self.feed = Feed(*map(int, match.groups()))
		require(self.feed.steps <= self.feed_limits.steps, "Feed pulse count exceeds the limit")
		return self.feed.steps

	def verify_feed(self, *, done):
		steps, start, end, low, high = self.feed
		ms, _, _, _, _, _, _, hold, off, hold_low, hold_high, *_ = self.summary
		require(not done or steps == self.feed_limits.steps, "Incomplete feed pulse count")
		require(not hold or hold >= self.feed_limits.minimum_hold_ms, "Feed hold started too early")
		if not steps:
			require(start == end == low == high == 0, "Unexpected feed data before the first pulse")
			return
		require(0 < hold and hold+4 <= start <= end <= ms and (not off or end < off)
			and (start == end) == (steps == 1), "Feed pulse timestamps outside nozzle hold")
		require(2140 <= low <= high <= 2160 and hold_low <= low <= high <= hold_high,
			"Feed temperatures outside limits")
		# The deadline starts at HOLD, before the first rising edge.
		require(end-start >= (steps-1)*4 and end-hold <= self.feed_limits.deadline_ms, "Feed pulse duration outside limits")
		settle = self.feed_limits.minimum_hold_ms
		if settle:
			# The live rows contain the same control averages used by E0.
			# A wider range is normal after the last pulse, while still in HOLD.
			for sample in self.samples:
				if hold-settle <= sample.ms < hold:
					require(2140 <= sample.tool <= 2160, "Unstable temperature before feed")
				elif sample.ms == hold:
					require(2145 <= sample.tool <= 2155, "Invalid feed start temperature")
				elif start <= sample.ms <= end:
					require(low <= sample.tool <= high, "Live temperature outside feed report")
		if done:
			return f"Extruder commanded {steps} pulses in {(end-start)/1000:.3f} s at {low/10:.1f} to {high/10:.1f} C."

	def verify(self, tool_after, bed_after):
		require(self.samples and self.summary, "Missing nozzle samples")
		ms, base, tool, bed, peak, on, fan, hold, off, low, high, total, count, gap, cut = self.summary
		require(0 <= ms-self.samples[-1].ms <= LIVE_PERIOD+CONTROL_MAX and CONTROL_MIN <= gap <= CONTROL_MAX,
			"Missing terminal nozzle samples or stale thermal control")
		base_ok = 50 <= base < self.tool_limit if self.direct else 120 <= base <= 320
		require(ms <= self.maximum and base_ok and 50 <= tool <= peak < self.tool_limit
			and 50 <= bed < self.bed_limit and base <= peak and max(sample.tool for sample in self.samples) <= peak,
			"Inconsistent nozzle temperatures or duration")
		require(5 <= tool_after < self.tool_limit/10 and 5 <= bed_after < self.bed_limit/10,
			"Check temperatures after shutdown")
		if self.fan:
			require(8000 <= ms and 7900 <= fan <= ms and on == hold == off == low == high == total == count == cut == 0,
				"Unexpected part fan duration or heater activity")
			return f"Part fan drive reported for {fan/1000:.3f} s. No heater power reported."
		require(fan == 0 and 0 < on <= off and 5000 <= hold and 30000 <= off-hold <= 30124,
			"Missing nozzle hold, invalid heating duration or part fan activity")
		# The cutoff can occur between live samples. Check the actual
		# starting temperature of the cooling interval in every run.
		require(20000 <= ms-off <= 20124 and tool <= 2100 and tool+50 <= cut,
			"Invalid nozzle cooling interval or final temperature")
		require(2100 <= low <= cut <= high <= min(2200, peak) and low <= 2160 and high >= 2140 and count > 1
			and (count-1)*CONTROL_MIN <= off-hold <= (count-1)*gap
			and low*(count-1)+high <= total <= high*(count-1)+low,
			"Invalid nozzle hold statistics")
		for sample in self.samples:
			if sample.ms < hold:
				require(sample.stage in (LOW_HEAT, HIGH_HEAT), "Nozzle hold started before its timestamp")
			elif sample.ms < off:
				require(sample.stage == HOLD and low <= sample.tool <= high, "Live sample outside nozzle hold")
			else:
				require(sample.stage == COOL, "Nozzle still heating after shutdown")
				if sample.ms == off:
					require(sample.tool == cut, "Invalid cooling start temperature")
		return (f"Nozzle peak {peak/10:.1f} C. Hold {low/10:.1f} to {high/10:.1f} C "
			f"for {(off-hold)/1000:.3f} s, mean {total/count/10:.2f} C. "
			f"Cooled from {cut/10:.1f} to {tool/10:.1f} C in {(ms-off)/1000:.3f} s.")
