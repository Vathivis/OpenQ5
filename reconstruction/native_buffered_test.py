# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Compare direct and queued ARM file execution one event at a time."""
from pathlib import Path
from struct import pack, unpack, iter_unpack

from build import SRC
from machine import SRAM, require
from native_delta_test import MACHINE, Q5, machine
from native_executor_test import UNITS, FEED, PAUSE, DONE, STOP, TIMING, CANCEL, SWITCH, TEMPERATURE
from native_model import Algorithms
from native_preview_test import VIEW, FILE, RUNNING, HELD, FINISHED, REJECTED, CANCELLED
from native_program_file_test import STREAM, disk, install, example
from native_saved_heat_test import SAVED_TOOL
from native_slicer_test import ABSOLUTE, RELATIVE, END, GAIN
from native_temperature_test import TOOL, BED

TRACE, STATUS = SRAM+0xb000, SRAM+0xa800
FRAME, BATCH = 32, 384


class Player:
	def __init__(self, queued, *, revision=9):
		here = Path(__file__).parent
		units = ("pulse_queue", "pulse_clock") if queued else ()
		group = "buffered" if queued else "direct"
		self.a = Algorithms(f"{group}-{revision}", *UNITS, "preview", "program_file", *units, revision=revision,
			extra=(SRC/"sd_file.c", SRC/"sd_fat.c", here/"native_card_fixture.c",
				here/"native_preview_fixture.c", here/"native_frames.c"))
		self.a.set(MACHINE, machine(Q5))
		self.queued = queued

	def start(self, job, gain=SAVED_TOOL):
		a = self.a
		require(install(a, job, (5, 9, 3)[:(len(job)+511)//512]))
		a.set(GAIN, pack("<10i", *(gain+BED)))
		require(a.call("preview_with_heat", VIEW, MACHINE, FILE, 13, 89, STREAM, GAIN))
		require(self.status()[0] == RUNNING and VIEW+self.size <= STREAM)

	def status(self):
		self.size = self.a.call("frame_status", VIEW, STATUS)
		return unpack("<16I", self.a.memory(STATUS, 64))

	def frames(self, count=BATCH):
		n = self.a.call("frames", VIEW, TRACE, count, limit=9000000)
		require(n <= count)
		return self.a.memory(TRACE, n*FRAME)

	def pause(self):
		a = self.a
		a.call("preview_pause", VIEW)
		require(self.status()[0] == HELD)
		before = a.memory(VIEW, self.size)
		require(not self.frames() and before == a.memory(VIEW, self.size))
		require(a.call("preview_continue", VIEW))

	def complete(self, job, gain=SAVED_TOOL):
		self.start(job, gain)
		data = bytearray()
		paused = False
		for _ in range(600):
			data += self.frames()
			s = self.status()
			if s[0] == RUNNING:
				if s[1] == FEED and not paused and (not self.queued or s[15] > 1):
					self.pause()
					paused = True
			elif s[0] == HELD:
				require(self.a.call("preview_continue", VIEW))
			else:
				break
		require(s[0] in (FINISHED, REJECTED) and not disk(self.a)[3], s)
		require(len(data) == s[7]*FRAME and not s[4] and not s[5])
		if self.queued:
			require(s[8] and not s[13] and not s[15] and s[9] <= s[10], s)
		return data, s


def compare(direct, queued):
	slow = b"G28\nM84 S1\nG1 Z216 F1\nG1 Z200 F600\nM84"
	examples = (("file", example()), ("absolute", ABSOLUTE+END),
		("relative", RELATIVE+b"M400 U1\n"+END.replace(b"M84\n", b"M18 S180\n")),
		("slow", slow), ("cold", RELATIVE+b"M104 S0\n"+END), ("lost", ABSOLUTE+END))
	for name, job in examples:
		gain = TOOL if name == "lost" else SAVED_TOOL
		first, d = direct.complete(job, gain)
		second, q = queued.complete(job, gain)
		if first != second:
			index = next((i for i, (x, y) in enumerate(zip(first, second)) if x != y), min(len(first), len(second)))
			start = index//FRAME*FRAME
			raise AssertionError((name, start//FRAME, first[start:start+FRAME].hex(), second[start:start+FRAME].hex()))
		require(d[:8] == q[:8], name, d, q)
		events = sum((flags >> 16) == FEED for _, _, flags, *_ in iter_unpack("<8I", second))
		require(events == q[9], name, events, q)
		if name in ("cold", "lost"):
			require(q[0:2] == (REJECTED, STOP))
			if name == "lost":
				require(q[2] == TEMPERATURE and q[12] == 4)
		else:
			require(q[0:3] == (FINISHED, DONE, 0) and q[6] == len(job) and not q[12])
		if name == "slow":
			require(q[10] > q[9]+500)
		print("PASS", name, q[7], "matching events,", q[9], "queued,", q[10], "compares", flush=True)


def faults(p):
	for scenario, cause, queue_error in ((0, TIMING, 1), (1, SWITCH, 3), (2, TIMING, 2),
			(3, TIMING, 7), (4, CANCEL, 5)):
		p.start(b"G28\nM106 S90\nG1 Z10 F900\nM107\nM84\n")
		for _ in range(10):
			p.frames()
			s = p.status()
			if s[1] == FEED and s[15] > 1:
				break
		require(s[13] and s[9] and s[5] == 90, s)
		if scenario == 4:
			p.a.call("preview_pause", VIEW)
			p.a.call("preview_cancel", VIEW)
		else:
			require(p.a.call("frame_fault", VIEW, scenario))
		require(not p.frames(), scenario)
		t = p.status()
		want = CANCELLED if scenario == 4 else REJECTED
		require(t[:3] == (want, STOP, cause) and not t[4] and not t[5], scenario, t)
		require(t[7:10] == s[7:10] and t[12:] == (queue_error, 0, 4, 0), scenario, s, t)
		require(not p.a.call("preview_continue", VIEW))
	print("PASS no next step on starvation, closed limit, missed compare, direction error or cancel", flush=True)


def final_move(p):
	job = b"G28\nG1 Z200 F600"
	# A preview hold freezes the queue immediately. A raw pause waits
	# for the last event to be acknowledged before entering HELD.
	for action in ("none", "hold", "raw"):
		p.start(job)
		trace = bytearray()
		sent = False
		for _ in range(24):
			trace += p.frames()
			s = p.status()
			if s[0] != RUNNING:
				break
			if not sent and s[1] == FEED and s[9] and s[15] > 1:
				if action == "raw":
					require(p.a.call("frame_pause", VIEW))
				elif action == "hold":
					p.pause()
				sent = True
		require(sent and s[9] == 1322 and not s[4] and not s[5] and not s[13] and not s[15], s)
		if action == "raw":
			require(s[:3] == (HELD, PAUSE, 0) and not p.frames(), s)
			require(p.a.call("preview_continue", VIEW) and not p.frames())
			s = p.status()
		require(s[:3] == (FINISHED, DONE, 0) and s[6] == len(job) and not disk(p.a)[3], s)
		require(not p.a.call("preview_continue", VIEW) and not p.frames())
		# Only the final mode byte differs on the last recorded event.
		mode = len(trace)-FRAME+9
		require(trace[mode] == (PAUSE if action == "raw" else DONE))
		observed = trace[:mode], trace[mode+1:], s
		if action == "none":
			control = observed
		else:
			require(observed == control, action, s, control[2])
	print("PASS final buffered move, 1322 events unchanged after preview hold and raw pause")


def run():
	direct, queued = Player(False), Player(True)
	compare(direct, queued)
	faults(queued)
	final_move(Player(True, revision=14))


if __name__ == "__main__":
	run()
