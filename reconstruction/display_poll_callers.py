"""Exercise the inherited edit increment inside all three application callers."""
from contextlib import contextmanager, ExitStack
from itertools import product

import unicorn as uc

from display_action_sources_test import SOURCES
from display_confirm import ACTIONS
from display_dispatch_test import FLAGS
from display_print_test import bits
from machine import FLASH, REGS, require
import receiver as rx
import sd_main_loop as loop
from storage_replies import MOUNT, REMOVE, RETRY, replies
import thermal_control_test as tc

CORRECTION = 0x2000202e
REQUEST = {1016: REMOVE, 1017: MOUNT}


@contextmanager
def observe(pair, source, action):
	# A deliberately supplied queue entry is independent of button production.
	pair.write(ACTIONS+38, action, 2)
	pair.write(ACTIONS+40, b"\x13\0")
	pair.write(CORRECTION, 0, 2)
	pair.write(FLAGS+4, 0)
	seen = []

	def record(cpu, pc, width, original):
		increment = cpu.reg_read(REGS[4 if original else 2])
		require(cpu.reg_read(REGS[0]) == 0x2000bea0 and cpu.reg_read(REGS[1]) == action)
		require(increment == source[2], hex(source[1]), hex(increment))
		seen.append(original)

	with ExitStack() as stack:
		for m in pair.machines:
			original = m is pair.original
			pc = FLASH+0x4f5e8 if original else pair.entries["q5_ui_action"]
			stack.callback(m.cpu.ctl_flush_tb)
			hook = m.cpu.hook_add(uc.UC_HOOK_CODE, record, original, pc, pc)
			stack.callback(m.cpu.hook_del, hook)
			m.cpu.ctl_flush_tb()
		yield
	m = pair.original
	require(seen == [True, False], seen)
	require(m.read(ACTIONS+40, 2) == 0 and m.read(FLAGS+4) != 0)
	require(m.read(CORRECTION, 2) == int(action == 1111))
	if action in REQUEST:
		require(("request", REQUEST[action], rx.FILE) in m.events)


def sites(action):
	return (REQUEST[action],) if action in REQUEST else ()


def no_poll(names):
	return tuple(name for name in names if name != "poll_ui_event")


def foreground(pair, action):
	with loop.boundaries(pair) as hits, pair.intercept(*no_poll(loop.SERVICES), "buffer_write", "serial_byte"):
		loop.setup(pair)
		with loop.section(pair, 0x1047c, "loop_after_scan") as view:
			with observe(pair, SOURCES[0], action), replies(pair, sites(action), lambda *_: None):
				loop.run(view, hits)


def receive(pair, action):
	rx.source(pair, b"G1 X2.5\n", retry="open")

	def reply(m, site):
		if site == RETRY:
			m.write(rx.FILE+rx.ACTIVE, 0, 1)

	with pair.intercept(*rx.RETRY, *no_poll(rx.SERVICE), "buffer_write"):
		with observe(pair, SOURCES[1], action), replies(pair, (*sites(action), RETRY), reply):
			pair.call("receive_commands")
	require(not pair.original.read(rx.FILE+rx.ACTIVE, 1))


def tune(pair, action):
	tc.setup(pair)
	pair.write(tc.TABLE+0x24, tc.TOOLS)
	h = pair.original.read(tc.TABLE)
	pair.write(h+0x28, 230, 1)

	def advance(m, *_):
		# One iteration reaches the queued edit. The next one times out.
		require(m.read(tc.TICK) == 60001)
		m.write(tc.TICK, 660002)
		return 1

	with pair.intercept("buffer_write", "touch_map", "gui_pump"):
		pair.mock("touch_map", lambda *_: 0)
		pair.mock("gui_pump", advance)
		with observe(pair, SOURCES[2], action), replies(pair, sites(action), lambda *_: None):
			pair.call("pid_autotune", h, bits(180), 0, 5, 0, limit=1200000)
	require(pair.original.read(tc.TUNE, 1) == 255)


def verify(pair):
	for caller, action in product((foreground, receive, tune), (1111, 1056, 1016, 1017)):
		caller(pair, action)
