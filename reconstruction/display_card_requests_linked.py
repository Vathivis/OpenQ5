"""Verify the mapped panel request and its return path with explicit card replies."""
from contextlib import nullcontext
from copy import copy
from itertools import product

import capstone

from display_action_sources_test import PANEL, SOURCES, from_caller
from display_confirm import ACTIONS
from display_dispatch_test import FLAGS
from display_panel_linked import Standalone, startup
from display_samples import TICKS
from machine import FLASH, REGS, require
from sd_files import FILE
from storage_replies import MOUNT, REMOVE, SITES, replies


HEAD, TAIL = ACTIONS+40, ACTIONS+41
ACTIVE, MOUNTED = FILE+0x46c, FILE+0x46d
TIMEOUT = FLAGS+4
BEFORE = 0x43212345
ACTIONS_BY_SITE = {REMOVE: 1016, MOUNT: 1017}


def target(m, offset, call=True):
	"""Decode only the mapped caller. No target access is necessary."""
	require(offset >= 0x8000)
	md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB | capstone.CS_MODE_MCLASS)
	_, size, opcode, operand = next(md.disasm_lite(bytes(m.cpu.mem_read(FLASH+offset, 4)), offset))
	require(size == 4 and opcode == ("bl" if call else "b.w") and operand.startswith("#"), hex(offset))
	return int(operand[1:], 0)


def audit(m):
	require(target(m, SITES[REMOVE]) == target(m, 0x12cf6) == 0x178)
	require(target(m, SITES[MOUNT]) == target(m, 0x12ce8) == target(m, 0x16ad4) == 0x158)
	require(target(m, 0x4fc86, False) == target(m, 0x4fc92, False) == 0x5120a)
	require(target(m, 0x2d722, False) == 0x4f5e8)
	for _, call, _ in SOURCES:
		require(target(m, call) == 0x2d6f0)


def with_replies(pair, sites, response):
	# The shared helper accepts a pair with a missing original member
	# represented by None. Preserve the standalone object for all actual calls.
	view = copy(pair)
	view.original = getattr(pair, "original", None)
	return replies(view, sites, response)


def queue(pair, start, first):
	pair.write(ACTIONS, bytes(40)+bytes((start, start)))
	second = MOUNT if first == REMOVE else REMOVE
	for action in (ACTIONS_BY_SITE[first], -1, ACTIONS_BY_SITE[second]):
		pair.call("menu_enqueue", action)
	require(pair.rewrite.read(HEAD, 1) == start and pair.rewrite.read(TAIL, 1) == (start+3) % 20)
	return (first, None, second)


def no_reply(pair):
	# The default C provider declines these requests. A pending request
	# must not be interpreted as a completed operation or extend the timer.
	m = pair.rewrite
	for first in (REMOVE, MOUNT):
		pair.write(TIMEOUT, BEFORE)
		pair.write(ACTIVE, b"\x01\x01")
		for index, _ in enumerate(queue(pair, 19, first)):
			pair.call("poll_ui_event", SOURCES[0][2])
			require(m.read(HEAD, 1) == index and m.read(TAIL, 1) == 2)
			require(m.read(ACTIVE, 2) == 0x101 and m.read(TIMEOUT) == BEFORE)


def exercise(pair):
	require(set(ACTIONS_BY_SITE.values()).isdisjoint(PANEL))
	m = pair.rewrite
	startup(pair)
	stock = hasattr(pair, "original")
	if stock:
		audit(pair.original)
	else:
		no_reply(pair)

	def reply(unit, actual):
		require(actual == site)
		# The queue head is already advanced at the external call.
		require(unit.read(HEAD, 1) == head and unit.read(TAIL, 1) == tail)
		require(unit.read(TIMEOUT) == old and unit.read(TICKS) == 97)
		require(unit.read(ACTIVE, 2) == initial)
		unit.write(ACTIVE, supplied, 2)
		unit.write(TIMEOUT, 0x13572468)
		unit.write(TICKS, now)
		for index in (1, 2, 3, 12):
			unit.cpu.reg_write(REGS[index], 0x99000000+index)
		return result

	with with_replies(pair, tuple(ACTIONS_BY_SITE), reply):
		for source in SOURCES:
			context = from_caller(pair, *source) if stock else nullcontext()
			with context:
				for start, first, result in product((0, 18, 19), (REMOVE, MOUNT), (0, 1, 0x80000000, 0xffffffff)):
					pair.write(TIMEOUT, BEFORE)
					pair.write(ACTIVE, b"\x01\x01")
					tail = (start+3) % 20
					for i, site in enumerate(queue(pair, start, first)):
						head = (start+i+1) % 20
						old = m.read(TIMEOUT)
						initial = m.read(ACTIVE, 2)
						pair.write(TICKS, 97)
						now = (0xffff8acf+i+int(result == 0)) & 0xffffffff
						supplied = 0x100 if site == MOUNT else 0
						pair.call("poll_ui_event", source[2])
						require(m.read(HEAD, 1) == head and m.read(TAIL, 1) == tail)
						if site is None:
							require(not m.events and m.read(TIMEOUT) == old)
							require(m.read(ACTIVE, 2) == initial and m.read(TICKS) == 97)
						else:
							require(m.events == [("request", site, FILE)])
							require(m.read(ACTIVE, 2) == supplied and m.read(TICKS) == now)
							require(m.read(TIMEOUT) == (now+30000) & 0xffffffff)
					pair.call("poll_ui_event", source[2])
					require(not m.events and m.read(HEAD, 1) == tail)


def self_test(sections, entries):
	pair = Standalone(sections, entries)
	exercise(pair)
	return pair.count


def verify(pair):
	pair.reset()
	exercise(pair)
