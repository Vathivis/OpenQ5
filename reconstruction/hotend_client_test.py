"""Exercise DEV-26 and DEV-27 nozzle, part fan and feed checks with no serial device."""
from bench_client import ACTIONS, CLEAR, Session, UpdateError, WATCH_CLOCK, require
from bench_client_test import Transport
import usb_client as usb


RELEASE = "dev-26"
FEED_RELEASE = "dev-27"
HEAD = ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL", "TOOL 17.0 C", "BED 15.0 C", "START"]
GUARD = "WINDOWS 2001 SINGLE 0 MAXUS 525 D10 2000 SLOW 0 LATE 0 LAGUS 0 GUARD OK"
DONE = "DONE GROUPS 0 LOCKED RESET"
FEED_DONE = "DONE GROUPS 367 LOCKED RESET"
FEED_ROW = "FEED STEPS:367 START:120104 END:121568 MIN:2140 MAX:2160"
WATCH = ["CHECKING LOCKED", WATCH_CLOCK, GUARD.replace("2001", "160"), "DONE TIMER 0 LOCKED RESET"]


def fan_rows():
	live = [f"NOZ MS:{ms} T:170 B:150 ST:1 PWM:0 FAN:1" for ms in range(100, 8000, 1000)]
	final = "NOZZLE MS:8000 BASE:170 T:169 B:150 PEAK:170 ON:0 FAN:8000 HOLD:0 OFF:0 MIN:0 MAX:0 SUM:0 N:0 GAP:100 CUT:0"
	return [*HEAD, *live, final, GUARD, DONE]


def hotend_rows():
	live = []
	for ms in range(100, 170100, 1000):
		if ms < 30100:
			stage, power, tool = 2, 128, min(600, 170+ms//60)
		elif ms < 120100:
			stage, power, tool = 3, 192, min(2149, 600+(ms-30100)//56)
		elif ms < 150100:
			stage, power, tool = 4, 192, 2150
		else:
			stage, power, tool = 5, 0, 2150-(ms-150100)//63
		live.append(f"NOZ MS:{ms} T:{tool} B:150 ST:{stage} PWM:{power} FAN:0")
	final = ("NOZZLE MS:170100 BASE:170 T:1830 B:160 PEAK:2160 ON:86000 FAN:0 HOLD:120100 OFF:150100 "
		"MIN:2140 MAX:2160 SUM:645000 N:300 GAP:101 CUT:2150")
	return [*HEAD, *live, final, GUARD, DONE]


class Bench(Transport):
	def __init__(self, action, rows, *, release=RELEASE, selected=None, fail="", panel_delay=0, silence=None):
		super().__init__(fail, release)
		self.action, self.rows = action, rows
		self.selected = selected or release
		self.panel_delay, self.silence = panel_delay, silence
		self.reports = []
		self.started_at = None
		self.locked_at = None
		self.final_inputs = False

	def request(self, command):
		row = super().request(command)
		if command == "Q5?" and self.fail == "wrong-slot-crc":
			return row.replace(f"{usb.RELEASES[self.release].crcs['A']:08X}", "00000000")
		return row

	def send(self, line):
		if line == "M105":
			require(not self.input, "Temperature query while a report was pending")
			tool = 183.0 if self.resets and self.action in ("hotend", "feed") else 17.0
			power = int(self.resets and self.fail == "reset-power")
			self.input.append(f"ok T:{tool:.1f} /0.0 B:15.0 /0.0 @:{power} B@:0\r\n".encode("ascii"))
		elif line == "M119":
			require(self.resets == 1 and not self.input, "Input query before restart")
			self.final_inputs = True
			rows = CLEAR.copy()
			if self.fail == "last-switch":
				rows[-1] = "PROBE PA11  LOW   ACTIVE"
			self.input.extend((row+"\r\n").encode("ascii") for row in [*rows, "ok"])
		elif line == "BENCH "+self.action.upper():
			require(not self.input, "Bench command while a report was pending")
			self.actions.append(line)
			for i, row in enumerate(self.rows):
				if i == 3:
					self.input.extend([b""]*round(self.panel_delay/self.timeout))
				if i == self.silence:
					self.input.extend([b""]*round(4/self.timeout))
				self.input.append((row+"\r\n").encode("ascii"))
			self.input.append(None)
		else:
			super().send(line)

	def read_until(self, sep, limit):
		block = super().read_until(sep, limit)
		if block == b"START\r\n":
			self.started_at = self.now
		if block.startswith(b"NOZZLE "):
			self.locked_at = self.now
		return block

	def run(self):
		return Session(self, release=self.selected, clock=lambda: self.now, pause=self.advance,
			report=lambda *args: self.reports.append(" ".join(map(str, args)))).run(self.action)


def reject(wire, expected, *, started=True):
	try:
		wire.run()
	except (UpdateError, TimeoutError) as error:
		require(expected in str(error), f"Unexpected error: {error}")
	else:
		raise AssertionError("Invalid bench report was accepted")
	require(wire.actions == (["BENCH "+wire.action.upper()] if started else []), "Unexpected repeated action")
	require(wire.timeout == .25, "Serial timeout not restored")
	require(not any(row.startswith(("DONE GROUPS ", "Nozzle peak", "Part fan drive reported", "Extruder commanded"))
		for row in wire.reports), "Unverified success reported")
	if wire.locked_at is not None:
		require(all(beat <= wire.locked_at for beat in wire.pulses), "Heartbeat continued after lock")


def damage(rows, index, original, changed):
	bad = rows.copy()
	bad[index] = bad[index].replace(original, changed)
	require(bad != rows, "Transcript mutation had no effect")
	return bad


def verify_actions():
	require(ACTIONS[RELEASE] == (*ACTIONS["dev-25"], "fancheck", "hotend"), "Wrong DEV-26 action list")
	for action, rows, result in (("fancheck", fan_rows(), "Part fan drive reported"),
			("hotend", hotend_rows(), "Nozzle peak")):
		wire = Bench(action, rows, panel_delay=59.985)
		wire.run()
		require(wire.actions == ["BENCH "+action.upper()] and wire.resets == 1 and wire.final_inputs
			and not wire.input and wire.timeout == .25, "Check did not finish locked")
		approval_beats = [beat for beat in wire.pulses if beat < wire.started_at]
		require(approval_beats and 59.9 <= approval_beats[-1]-approval_beats[0] <= 60.2,
			"60-second approval failed")
		require(all(beat <= wire.locked_at for beat in wire.pulses), "Heartbeat continued after lock")
		require(wire.reports[-2] == DONE and wire.reports[-1].startswith(result), "Missing verified result")
		reject(Bench(action, rows, release="dev-25"), "Invalid action", started=False)
		reject(Bench(action, rows, release="dev-25", selected=RELEASE), "Expected confirmed DEV-26", started=False)
		reject(Bench(action, rows, fail="wrong-slot-crc"), "Unknown or ambiguous installed application", started=False)
		reject(Bench(action, rows, fail="changed"), "Unexpected boot selection")
		reject(Bench(action, rows, fail="flag"), "Run the locked timer check", started=False)
		reject(Bench(action, rows, fail="unlock"), "Missing output locks")
		reject(Bench(action, rows, fail="reset-power"), "Unexpected temperature or power report")
		reject(Bench(action, rows, fail="last-switch"), "final switch states")
		reject(Bench(action, rows, panel_delay=63), "Missing or incomplete reply")
		reject(Bench(action, [*HEAD[:3], "Error:Bench blocked PANEL CANCEL"]), "PANEL CANCEL")
		for count in (0, 1):
			gap = Bench(action, rows, silence=6+count)
			reject(gap, "Missing or incomplete reply")
			require(gap.pulses and gap.pulses[-1] < gap.started_at+2.06, "Telemetry silence did not stop heartbeats")
		abort = [*rows[:-2], GUARD.replace("GUARD OK", "GUARD LINK"), DONE.replace("DONE", "ABORT")]
		stopped = Bench(action, abort)
		reject(stopped, "Test stopped before completion")
		require(stopped.resets == 1 and stopped.final_inputs and "ABORT GROUPS 0 LOCKED RESET" in stopped.reports,
			"Missing verified restart after abort")
		for i, old, new, error in ((-3, "GAP:", "GAP: ", "shutdown report"),
				(-3, "GAP:10", "GAP:13", "stale thermal control"),
				(-2, "LATE 0", "LATE 1", "without motion"),
				(-2, "GUARD OK", "GUARD ADC RAIL", "ADC RAIL"),
				(-1, "GROUPS 0", "GROUPS 1", "missing nozzle lock"),
				(6, "MS:100", "MS:126", "first nozzle sample"),
				(7, "MS:1100", "MS:1226", "out-of-order nozzle sample"),
				(7, "B:150", "B:400", "Unexpected live nozzle or bed temperature")):
			reject(Bench(action, damage(rows, i, old, new)), error)
		for i, error in ((7, "out-of-order nozzle sample"), (-4, "Missing terminal nozzle samples"),
				(-3, "malformed nozzle telemetry"), (-2, "Missing nozzle check guard"),
				(-1, "Heartbeat timeout still active during reset")):
			i %= len(rows)
			reject(Bench(action, rows[:i]+rows[i+1:]), error)
	wire = Bench("watch", WATCH)
	wire.run()
	require(wire.actions == ["BENCH WATCH"] and wire.resets == 1 and not wire.pulses, "Invalid 72 MHz WATCH sequence")
	reject(Bench("watch", WATCH[:1]+WATCH[2:]), "72 MHz clock")


def verify_temperatures():
	rows = fan_rows()
	for i, old, new, error in ((6, "FAN:1", "FAN:0", "part fan pulse"),
			(6, "PWM:0", "PWM:1", "PWM outside limits"),
			(6, "T:170", "T:400", "Unexpected live nozzle or bed temperature"),
			(-3, "ON:0", "ON:1", "heater activity"),
			(-3, "FAN:8000", "FAN:7899", "part fan duration"),
			(-3, "CUT:0", "CUT:1", "heater activity"),
			(-3, "MS:8000", "MS:8125", "Inconsistent nozzle temperatures")):
		reject(Bench("fancheck", damage(rows, i, old, new)), error)
	rows = hotend_rows()
	for i, old, new, error in ((6, "ST:2", "ST:3", "initial nozzle stage"),
			(6, "T:171", "T:700", "60 C approach limits"),
			(7, "ST:2", "ST:3", "left the 60 C stage too early"),
			(7, "PWM:128", "PWM:129", "PWM outside limits"),
			(7, "FAN:0", "FAN:1", "Part fan active"),
			(38, "ST:3 PWM:192", "ST:2 PWM:128", "moved backwards"),
			(126, "T:2150", "T:2201", "outside hold band"),
			(126, "T:2150", "T:2139", "outside nozzle hold"),
			(156, "PWM:0", "PWM:1", "PWM outside limits"),
			(-3, "HOLD:120100", "HOLD:120101", "Missing nozzle hold"),
			(-3, "MAX:2160", "MAX:2201", "hold statistics"),
			(-3, "SUM:645000", "SUM:642000", "hold statistics"),
			(-3, "N:300", "N:298", "hold statistics"),
			(-3, "FAN:0", "FAN:1", "part fan activity"),
			(-3, "MS:170100", "MS:170225", "cooling interval"),
			(-3, "T:1830", "T:2101", "final temperature")):
		reject(Bench("hotend", damage(rows, i, old, new)), error)
	# MIN can be well below the true OFF sample. A sparse trace can
	# see OFF exactly, as here, or observe it only between two frames.
	border = damage(rows, -3, "T:1830", "T:2100")
	border = damage(border, -3, "MIN:2140", "MIN:2100")
	Bench("hotend", border).run()
	reject(Bench("hotend", damage(border, 156, "T:2150", "T:2149")), "cooling start temperature")
	# With no live message at the cutoff the same drop is still mandatory.
	between = damage(border, -3, "OFF:150100", "OFF:150099")
	between = damage(between, -3, "HOLD:120100", "HOLD:120099")
	Bench("hotend", between).run()
	reject(Bench("hotend", damage(between, -3, "CUT:2150", "CUT:2149")), "final temperature")


def verify_feed():
	release = FEED_RELEASE
	require(ACTIONS[release] == (*ACTIONS[RELEASE], "feed"), "Wrong DEV-27 action list")
	nozzle = hotend_rows()
	rows = [*nozzle[:-2], FEED_ROW, GUARD, FEED_DONE]
	for older in ACTIONS.keys()-{release}:
		reject(Bench("feed", rows, release=older), "Invalid action", started=False)
	reject(Bench("feed", rows, release=RELEASE, selected=release), "Expected confirmed DEV-27", started=False)
	reject(Bench("feed", rows, release=release, fail="wrong-slot-crc"), "Unknown or ambiguous installed application",
		started=False)
	reject(Bench("feed", rows, release=release, fail="flag"), "Run the locked timer check", started=False)
	for action, retained in (("hotend", nozzle), ("fancheck", fan_rows())):
		wire = Bench(action, retained, release=release)
		wire.run()
		require(wire.actions == [f"BENCH {action.upper()}"] and wire.resets == 1 and wire.final_inputs
			and wire.reports[-2] == DONE and not wire.input, "DEV-27 changed a retained nozzle action")
		reject(Bench(action, [*retained[:-2], FEED_ROW, *retained[-2:]], release=release), "Missing nozzle check guard")
	for duration in (1464, 1650, 1996):
		feed = FEED_ROW.replace("END:121568", f"END:{120104+duration}")
		wire = Bench("feed", [*nozzle[:-2], feed, GUARD, FEED_DONE], release=release, panel_delay=59.985)
		wire.run()
		require(wire.actions == ["BENCH FEED"] and wire.resets == 1 and wire.final_inputs and not wire.input
			and wire.timeout == .25, "Feed did not finish locked")
		require(wire.reports[-3] == FEED_DONE and wire.reports[-2].startswith("Nozzle peak")
			and wire.reports[-1] == f"Extruder commanded 367 pulses in {duration/1000:.3f} s at 214.0 to 216.0 C.",
			"Missing verified feed result")
		require(all(beat <= wire.locked_at for beat in wire.pulses), "Feed heartbeat continued after lock")
	for i, old, new, error in (
			(-3, "STEPS:367", "STEPS:368", "Feed pulse count exceeds the limit"),
			(-3, "STEPS:367", "STEPS:366", "Incomplete feed pulse count"),
			(-3, "STEPS:367", "STEPS:0", "Incomplete feed pulse count"),
			(-3, "START:120104", "START:120099", "outside nozzle hold"),
			(-3, "START:120104", "START:120103", "outside nozzle hold"),
			(-3, "END:121568", "END:120103", "outside nozzle hold"),
			(-3, "END:121568", "END:150100", "outside nozzle hold"),
			(-3, "END:121568", "END:121567", "duration outside limits"),
			(-3, "END:121568", "END:122101", "duration outside limits"),
			(-3, "MIN:2140", "MIN:2139", "Feed temperatures outside limits"),
			(-3, "MIN:2140", "MIN:2161", "Feed temperatures outside limits"),
			(-3, "MAX:2160", "MAX:2161", "Feed temperatures outside limits"),
			(-3, "END:121568", "END: 121568", "malformed feed report"),
			(-4, "MIN:2140", "MIN:2141", "Feed temperatures outside limits"),
			(-2, "GUARD OK", "GUARD LINK", "Cold input guard failed"),
			(-2, "LATE 0", "LATE 1", "without motion"),
			(-1, "GROUPS 367", "GROUPS 366", "missing feed lock"),
			(-1, "LOCKED RESET", "LOCKED", "missing feed lock")):
		reject(Bench("feed", damage(rows, i, old, new), release=release), error)
	reject(Bench("feed", [*rows[:-3], *rows[-2:]], release=release), "Missing or malformed feed report")
	reject(Bench("feed", [*rows[:-3], FEED_ROW, *rows[-3:]], release=release), "Missing feed check guard")
	for failure, error in (("unlock", "Missing output locks"), ("changed", "Unexpected boot selection"),
			("reset-power", "Unexpected temperature or power report"), ("last-switch", "final switch states")):
		reject(Bench("feed", rows, release=release, fail=failure), error)
	gap = Bench("feed", rows, release=release, silence=7)
	reject(gap, "Missing or incomplete reply")
	require(gap.pulses and gap.pulses[-1] < gap.started_at+2.06, "Feed telemetry silence did not stop heartbeats")


def verify_feed_abort():
	nozzle = hotend_rows()
	guard = GUARD.replace("GUARD OK", "GUARD LINK")
	zero_summary = ("NOZZLE MS:5000 BASE:170 T:250 B:150 PEAK:250 ON:4800 FAN:0 HOLD:0 OFF:0 "
		"MIN:0 MAX:0 SUM:0 N:0 GAP:100 CUT:0")
	partial_summary = ("NOZZLE MS:121500 BASE:170 T:2150 B:150 PEAK:2150 ON:62000 FAN:0 HOLD:120100 OFF:0 "
		"MIN:2150 MAX:2150 SUM:30100 N:14 GAP:100 CUT:0")
	for steps, samples, summary, start, end, tool in (
			(0, nozzle[:11], zero_summary, 0, 0, 0),
			(1, nozzle[:128], partial_summary, 120104, 120104, 2150),
			(120, nozzle[:128], partial_summary, 120104, 120580, 2150),
			(367, nozzle[:-3], nozzle[-3], 120104, 121568, 2150)):
		feed = f"FEED STEPS:{steps} START:{start} END:{end} MIN:{tool} MAX:{tool}"
		abort = f"ABORT GROUPS {steps} LOCKED RESET"
		rows = [*samples, summary, feed, guard, abort]
		wire = Bench("feed", rows, release=FEED_RELEASE)
		reject(wire, "Test stopped before completion")
		require(wire.resets == 1 and wire.final_inputs and feed in wire.reports and abort in wire.reports
			and not wire.input, "Missing verified restart after feed abort")
		bad_group = damage(rows, -1, f"GROUPS {steps}", f"GROUPS {steps+1}")
		reject(Bench("feed", bad_group, release=FEED_RELEASE), "missing feed lock")
		if not steps:
			bad = damage(rows, -3, "START:0", "START:1")
			reject(Bench("feed", bad, release=FEED_RELEASE), "Unexpected feed data before the first pulse")
		else:
			bad = damage(rows, -3, f"END:{end}", "END:0")
			reject(Bench("feed", bad, release=FEED_RELEASE), "outside nozzle hold")
		reject(Bench("feed", rows, release=FEED_RELEASE, fail="last-switch"), "final switch states")


def verify():
	verify_actions()
	verify_temperatures()
	print("PASS DEV-26 fancheck and hotend, release isolation, restart checks, malformed reports and telemetry silence",
		flush=True)
	verify_feed()
	verify_feed_abort()
	print("PASS DEV-27 feed, limited motion reports, guarded abort and restart, corruption and release isolation",
		flush=True)


if __name__ == "__main__":
	verify()
