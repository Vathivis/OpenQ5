"""Check the M99 wait boundary and pin order when an idle timeout occurs."""
from contextlib import ExitStack
from pathlib import Path

from unicorn import UC_HOOK_CODE

from machine import require
from receiver import PENDING, SLOT
from terminal import hooks
import thermal_control_test as h
import thermal_periodic_test as periodic
from thermal_board_idle import POWERED, REQUESTED_OFF, STAMP
from thermal_board_incoming import timers
from thermal_board_pid import Record
from thermal_startup_motion_test import SYSTICK, IRQS, WARM

REFERENCE = Path(__file__).with_name("thermal_board_disable.tsv")
DISABLE = [(0x40011810, 16), (0x40011810, 2), (0x40010c10, 256), (0x40010c10, 8)]
SELECTED = [DISABLE[0], DISABLE[2]]
RESTORE = [(port+4, bit) for port, bit in SELECTED]


def pins(m):
	return [(a, v) for kind, a, width, v in (e for e in m.events if e[0] == "write")
		if (a, v) in DISABLE+RESTORE]


class Deadline:
	def __init__(self, unit, duration, exact, handles):
		self.unit = unit
		self.exact = exact
		self.end = unit.m.read(h.TICK)+duration*1000
		self.polls = []
		self.trailing = 0
		at = unit.entries["q5_touch_map"]
		handles.append(unit.u.hook_add(UC_HOOK_CODE, self.touch, None, at, at))
		unit.u.ctl_flush_tb()

	def touch(self, cpu, pc, size, data):
		unit = self.unit
		m = unit.m
		if not m.read(PENDING, 1) or m.read(SLOT+6, 2) != 99:
			return
		if self.trailing:
			self.trailing -= 1
			return
		if m.read(periodic.COUNT, 1):
			return
		require(len(self.polls) < 10)
		if self.exact:
			# Execute all IRQs up to equality, then one millisecond
			# further if the command is still waiting at the next poll.
			goal = self.end+len(self.polls)
			require(0 <= goal-m.read(h.TICK) <= 1000)
			while m.read(h.TICK) < goal:
				base = unit.clock.first()
				if base != SYSTICK:
					m.write(base+16, 1, 2)
				unit.interrupt(IRQS[base])
				unit.clock.advance(m, base)
		else:
			timers(unit, 744, WARM)
		self.trailing = 2 if m.read(periodic.DUE, 1) else 0
		self.polls.append(m.read(h.TICK))
		m.events.append(("M99", self.polls[-1], m.read(h.DUTY, 2)))


def timed(trial, duration, exact):
	m = trial.m
	require(not trial.control(744, WARM))
	require(trial.send("M104 S200") == b"TargetExtr0:200\r\n")
	require(trial.send("M140 S65") == b"TargetBed:65\r\n")
	require(not trial.send("M85 S1") and not trial.send("G1 E0.2 F1200"))
	require(trial.pulses() == (0, 0, 0, 18))
	require(m.read(h.TICK) == 636 and m.read(STAMP) == 614)
	require(not m.read(h.MOTION, 1) & 1 and not m.read(h.DUTY, 2))
	with ExitStack() as stack:
		waits = [Deadline(unit, duration, exact, stack.enter_context(hooks(unit.m))) for unit in trial.boards]
		out = trial.send(f"M99 S{duration} X1 Z1")
	if duration in (-1, 100):
		expected = []
	elif exact:
		end = 636+duration*1000
		expected = [end, end+1]
	else:
		expected = [728, 843, 957, 1071, 1186, 1300, 1414, 1529, 1643] if duration else [728]
	require(all(w.polls == expected and not w.trailing for w in waits))
	require(m.read(h.TICK) == (expected[-1] if expected else 636))

	if duration == 1:
		require(b"TargetExtr0:0" in out and out.endswith(REQUESTED_OFF))
		require(pins(m) == SELECTED+DISABLE+RESTORE)
		require(m.read(h.MOTION, 1) & 1 and m.read(h.MOTION+1, 1) & 8)
		# The motor-only stop sees the existing latch. It issues no
		# pin writes even though M99 has restored two pin levels.
		require(not trial.send("M84") and not pins(m))
		require(not trial.control(744, WARM))
		require(trial.send("M105") == b"T:170.00 /0 B:60.04 /0 B@:0 @:0\r\n")
	else:
		require(not out and pins(m) == SELECTED+RESTORE)
		require(not m.read(h.MOTION, 1) & 1)
		temperature = POWERED if expected and not exact else b"T:170.00 /200 B:60.04 /65 B@:0 @:0\r\n"
		require(trial.send("M84") == temperature and pins(m) == DISABLE)
		require(not trial.control(744, WARM) and trial.send("M105") == POWERED)


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = Record(sections, entries, raw, offsets)
	for exact, durations in ((False, (0, 1)), (True, (-1, 0, 1, 100))):
		for duration in durations:
			trial = record.start(f"S{duration}", "end" if exact else "service")
			timed(trial, duration, exact)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
