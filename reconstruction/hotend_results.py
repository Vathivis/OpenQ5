"""Validate the DEV-26 stationary nozzle and part fan reports."""
import re
from typing import NamedTuple

from usb_client import require


LIVE = re.compile(r"NOZ MS:([0-9]+) T:([0-9]+) B:([0-9]+) ST:([1-5]) PWM:([0-9]+) FAN:([01])")
FINAL = re.compile(r"NOZZLE MS:([0-9]+) BASE:([0-9]+) T:([0-9]+) B:([0-9]+) PEAK:([0-9]+) "
	r"ON:([0-9]+) FAN:([0-9]+) HOLD:([0-9]+) OFF:([0-9]+) MIN:([0-9]+) MAX:([0-9]+) "
	r"SUM:([0-9]+) N:([0-9]+) GAP:([0-9]+) CUT:([0-9]+)")
FAN, LOW_HEAT, HIGH_HEAT, HOLD, COOL = range(1, 6)
PWM_LIMIT = {FAN: 0, LOW_HEAT: 128, HIGH_HEAT: 192, HOLD: 192, COOL: 0}
LIVE_PERIOD = 1000
CONTROL_MIN = 100
CONTROL_MAX = 125
BUDGET_SECONDS = {"fancheck": 8, "hotend": 300}


class Sample(NamedTuple):
	ms: int
	tool: int
	bed: int
	stage: int
	pwm: int
	fan: int


class NozzleTrace:
	def __init__(self, action):
		require(action in BUDGET_SECONDS, "Unknown nozzle test")
		self.fan = action == "fancheck"
		self.maximum = BUDGET_SECONDS[action]*1000+(CONTROL_MAX-1 if self.fan else 0)
		self.tool_limit = 400 if self.fan else 2250
		self.samples = []
		self.summary = None

	def receive(self, row):
		match = LIVE.fullmatch(row)
		require(match and self.summary is None, "Missing or malformed nozzle telemetry")
		sample = Sample(*map(int, match.groups()))
		require(50 <= sample.tool < self.tool_limit and 50 <= sample.bed < 400,
			"Unexpected live nozzle or bed temperature")
		if self.samples:
			previous = self.samples[-1]
			require(LIVE_PERIOD <= sample.ms-previous.ms <= LIVE_PERIOD+CONTROL_MAX,
				"Missing or out-of-order nozzle sample")
			require(sample.stage >= previous.stage, "Nozzle stage moved backwards")
		else:
			require(CONTROL_MIN <= sample.ms <= CONTROL_MAX, "Missing first nozzle sample")
			require(sample.stage == (FAN if self.fan else LOW_HEAT), "Wrong initial nozzle stage")
		require(sample.ms <= self.maximum and sample.pwm <= PWM_LIMIT[sample.stage],
			"Nozzle runtime or PWM outside limits")
		if self.fan:
			require(sample.stage == FAN and sample.fan == 1, "Invalid part fan pulse")
		else:
			require(sample.stage != FAN and sample.fan == 0, "Part fan active during the nozzle check")
			require(sample.stage == LOW_HEAT or sample.ms >= 5000, "Nozzle left the 60 C stage too early")
			require(sample.stage != LOW_HEAT or sample.tool < 700, "Nozzle outside 60 C approach limits")
			require(sample.stage != HOLD or 2100 <= sample.tool <= 2200, "Nozzle outside hold band")
		self.samples.append(sample)

	def finish(self, row):
		match = FINAL.fullmatch(row)
		require(match and self.summary is None, "Missing or malformed nozzle shutdown report")
		self.summary = tuple(map(int, match.groups()))

	def verify(self, tool_after, bed_after):
		require(self.samples and self.summary, "Missing nozzle samples")
		ms, base, tool, bed, peak, on, fan, hold, off, low, high, total, count, gap, cut = self.summary
		require(0 <= ms-self.samples[-1].ms <= LIVE_PERIOD+CONTROL_MAX and CONTROL_MIN <= gap <= CONTROL_MAX,
			"Missing terminal nozzle samples or stale thermal control")
		require(ms <= self.maximum and 120 <= base <= 320 and 50 <= tool <= peak < self.tool_limit
			and 50 <= bed < 400 and base <= peak and max(sample.tool for sample in self.samples) <= peak,
			"Inconsistent nozzle temperatures or duration")
		require(5 <= tool_after < self.tool_limit/10 and 5 <= bed_after < 40,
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
