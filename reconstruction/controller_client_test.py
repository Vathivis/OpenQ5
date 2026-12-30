# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise the preview client against a linked board, including split reads."""
import sys

from controller_client import result, run
from controller_test import Controller, fixture
from diagnostic_f103 import check
from firmware_f103 import images
from usb_test import Cable, rejected


class SplitCable(Cable):
	def read_until(self, sep, limit):
		block = super().read_until(sep, limit)
		if len(block) > 9:
			self.pending.appendleft(block[8:])
			self.pending.appendleft(b"")
			return block[:8]
		return block


def verify(raw, names):
	b = Controller(raw, names).boot()
	fixture(b, profile_text=b"grid=10")
	cable = SplitCable(b)
	link = cable.client()

	def advance(dt):
		check(dt == .5)
		for _ in range(600):
			b.tick_us(0)

	def invoke(action):
		return run(link, action, pause=advance, report=lambda *args: None)

	rejected(invoke, "print")
	check(not cable.records)
	for action in ("path", "fast"):
		rejected(invoke, action)
	rejected(run, link, "grid", grid=13, rim=89)
	check(set(cable.records) == {b"Q5?\n"})
	check(invoke("status").state == 0 and not b.bus.starts)
	check(invoke("gains").state == 0 and b.bus.starts)
	demo = invoke("demo")
	check((demo.commands, demo.ticks, demo.ms, demo.steps) == (24, 27935, 104544, (18262, 18030, 17872, 459)))
	grid = invoke("grid")
	check((grid.contacts, grid.ticks, grid.ms, grid.steps) == (100, 246590, 323134, (186872, 195646, 155070, 0)))
	check(cable.records.count(b"SIM RESUME\n") == 1)
	b.expect("SIM DEMO", "SIM ONLY QUEUED", "ok")
	b.expect("SIM PAUSE", "ok")
	for request in ("gains", "grid", "demo"):
		rejected(invoke, request)
	check(invoke("status").state == 2)
	check([cmd for cmd in cable.records if cmd.startswith(b"SIM ")] ==
		[b"SIM DEMO\n", b"SIM RESUME\n", b"SIM GRID\n"])
	check(all(cmd in (b"Q5?\n", b"M115\n", b"STATUS\n", b"CHECK?\n", b"M105\n", b"HEATCFG?\n",
		b"UART?\n", b"SIM?\n", b"M503\n") for cmd in cable.records if not cmd.startswith(b"SIM ")))
	b.expect("SIM CANCEL", "ok")
	b.idle()
	rows = b.summary()[:-1]
	for index in range(4):
		bad = list(rows)
		bad[index] = "unexpected"
		rejected(result, bad)
	rejected(result, rows[:-1])
	rejected(result, rows+["extra"])
	print("PASS USB preview client, split responses, both examples, pause ownership and malformed reports")


if __name__ == "__main__":
	check(len(sys.argv) == 1)
	raw, _, names = images(True, controller=True)
	verify(raw, names)
