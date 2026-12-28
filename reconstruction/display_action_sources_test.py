"""Check the panel action queue from its three callers and stop at external calls."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack
from unittest.mock import patch

import unicorn as uc
from unicorn import arm_const as arm

from display_confirm import ACTIONS, DIALOG, EXTERNAL, MENU_SERVICES, UI, setup as dialog_setup
from display_dispatch_test import FLAGS, NOW, SUPPORTED, dispatch, invoke, setup
from display_leveling import menu_fixture, release
from machine import EXIT, FLASH, REGS, require
from sd_browser_page import stop_at_request


# The literal load into R4, the BL to poll_ui_event, and the inherited value.
SOURCES = ((0x1035a, 0x105d6, 0x200028b5), (0x27928, 0x28ecc, 0x20002440), (0x3078c, 0x308cc, 0x2000ce08))
# Values observed at menu_enqueue from the mapped menu and dialog handlers.
PANEL = (*range(108, 114), *range(1005, 1009), 1014, 1015, *range(1021, 1025),
	1050, 1052, 1054, 1081, 1082, 1083, 1108, 1128, 1129, *range(5000, 5013))
EDITS = (*range(1018, 1021), *range(1032, 1040), *range(1041, 1050), 1055, 1056, *range(1058, 1072),
	1096, 1100, 1101, 1106, 1110, 1111, 1112, 1121, 1122, 1123)


@contextmanager
def from_caller(pair, load, branch, expected):
	"""Start at the mapped caller's BL and stop as soon as the poll returns."""
	m = pair.original
	pc = FLASH+load
	require(m.read(pc, 2) == 0xf8df and (m.read(pc+2, 2) >> 12) == 4)
	inherited = m.read(((pc+4) & ~3)+(m.read(pc+2, 2) & 0xfff))
	require(inherited == expected)
	original = m.run
	poll = FLASH+pair.offsets["q5_poll_ui_event"]
	entered = []
	returned = []

	def start(entry, argv, registers, *args):
		if entry == poll:
			# Only the C implementation takes the explicit argument.
			require(argv == (inherited,))
			argv = ()
			registers = list(registers)
			registers[4] = inherited
			entry = FLASH+branch
		return original(entry, argv, registers, *args)

	def entry(cpu, pc, size, data):
		require(cpu.reg_read(REGS[4]) == inherited)
		require(cpu.reg_read(arm.UC_ARM_REG_LR) == FLASH+branch+5)
		entered.append(pc)

	def stop(cpu, pc, size, data):
		require(cpu.reg_read(REGS[4]) == inherited)
		returned.append(pc)
		cpu.reg_write(arm.UC_ARM_REG_PC, EXIT | 1)

	end = FLASH+branch+4
	a = m.cpu.hook_add(uc.UC_HOOK_CODE, entry, None, poll, poll)
	b = m.cpu.hook_add(uc.UC_HOOK_CODE, stop, None, end, end)
	try:
		with patch.object(m, "run", start):
			yield
		require(entered and len(entered) == len(returned))
	finally:
		m.cpu.hook_del(a)
		m.cpu.hook_del(b)


def queue(pair):
	require(len(set(PANEL)) == 38 and set(PANEL).isdisjoint(EDITS))
	require(set(PANEL+EDITS).issubset(SUPPORTED))
	pair.reset(Random(0x2d6f0).randbytes(65536))
	with dispatch(pair):
		for source in SOURCES:
			with from_caller(pair, *source):
				# Supply every supported action, even those without a known
				# button. This tests the consumer independently of producers.
				for index, action in product((0, 8, 18, 19), SUPPORTED):
					setup(pair, index % 5)
					pair.write(ACTIONS+40, bytes((index, index)))
					pair.write(0x2000202e, 0, 2)
					pair.write(FLAGS+4, 0)
					pair.call("menu_enqueue", action)
					pair.call("poll_ui_event", source[2])
					m = pair.original
					if action == 1111:
						require(m.read(0x2000202e, 2) == 1)
					require(m.events[-1] == ("millis",))
					require(m.read(FLAGS+4) == (NOW+30000) & 0xffffffff)
					require(m.read(ACTIONS+40, 2) == 257*((index+1) % 20))
				# The sentinel consumes one slot. An empty queue does nothing.
				pair.call("menu_enqueue", -1)
				pair.write(FLAGS+4, 1234)
				for _ in range(2):
					pair.call("poll_ui_event", source[2])
					require(not pair.original.events and pair.original.read(FLAGS+4) == 1234)
			# Direct edits use R4 as the delta. Compare the explicit C adapter
			# with the same three bit patterns outside the menu producer path.
			for action in EDITS:
				setup(pair, 3)
				invoke(pair, action, source[2])


def boundaries(pair):
	pair.reset(Random(0x4fc82).randbytes(65536))
	with stop_at_request(pair, (0x4fc82, 0x4fc8e), saved=8, frame=56) as hits:
		for action in (1016, 1017):
			pair.write(FLAGS+4, 0x54321)
			pair.call("ui_action", 0x2000bea0, action, 0)
			require(pair.original.read(FLAGS+4) == 0x54321)
		require(hits == [0x4fc82, 0x4fc8e])
	with menu_fixture(pair, {**MENU_SERVICES, **EXTERNAL}) as results:
		dialog_setup(pair)
		with stop_at_request(pair, (0x25a40, 0x25a68), saved=4, frame=32) as hits:
			for kind, valid, active in product((1, 2), (0, 1), (0, 1, 2)):
				pair.write(DIALOG, bytes((kind, 1, 0, 0))+pack("<6h", 3, 4, 5, 0, 6, 9))
				pair.write(UI+0x1d8, active, 1)
				pair.write(UI+0x1dc, 0x5555)
				pair.write(0x20001ff8, 0x41200000)
				results["window_valid"] = valid
				release(pair, "dialog_event", 6)
				m = pair.original
				require(hits[-1] == (0x25a40 if kind == 1 else 0x25a68))
				require(m.cpu.reg_read(REGS[1]) == 0x20002268 and not m.cpu.reg_read(REGS[2]))
				require(m.read(UI+0x1dc) == (0x41200000 if kind == 1 and active == 1 else 0x5555))
				require((("set_speed", 100) in m.events) == (kind == 1))
			require(len(hits) == 12)


def verify(pair):
	queue(pair)
	boundaries(pair)
