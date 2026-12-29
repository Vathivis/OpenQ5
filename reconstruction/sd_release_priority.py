# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Give an already parsed serial release priority over a file confirmation."""
from collections import Counter
from contextlib import ExitStack
import sys

import build
from cold_start import GUARDS, outputs_off, report
from display_leveling import PAGE
from display_print_test import PRINT
from display_reset_board import POSITION as TOUCH, TICKS
from machine import require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_browser import press
from sd_board_complete import foreground
from sd_board_resume import JOB
from sd_board_select import OK
from sd_confirmation_test import CHOOSE, COORDS, ROW, TEMP, ControlPanel, Prompt, confirm, files, idle, media
from sd_files import FILE
from sd_position import ACTIVE, MOUNTED, RECORD
from sd_reopen import STATUS
from sd_scan import PENDING, SLOT
import storage_replies as service

START = b"FlowMultiply:100\r\nSpeedMultiply:100\r\n"


def send_on_touch(b, point, index, line):
	"""Queue USART3 input on the last pressed scan or on release."""
	m = b.m
	seen, watching = [], True
	def capture(u, pc, width, name):
		if watching and m.read(PENDING, 1):
			require(m.read(SLOT, 2) & 2 and not m.read(SLOT+89, 1))
			seen.append((name, m.read(SLOT+6, 2), m.read(PAGE, 1), m.read(FILE+ACTIVE, 1)))
	for name in ("touch_map", "dispatch_m"):
		b.at(b.entries["q5_"+name], capture, name)
	before = b.interrupts.copy()
	for i in range(4):
		m.events.clear()
		if i == index:
			queue = b.queue_serial(line)
			require(not m.read(PENDING, 1))
		if i < 3:
			b.bus.point(*point)
		else:
			b.bus.release()
		tick = m.read(TICKS)
		for _ in range(23):
			b.interrupt("systick_irq")
		b.respond()
		b.run_to_poll(b.resume)
		require(m.read(TICKS) == tick+23 and not m.read(PENDING, 1))
		require(m.read(TOUCH+8, 1) == (i in (1, 2)))
		if i in (1, 2):
			require((m.read(TOUCH), m.read(TOUCH+4)) == point)
		if i == index:
			require(m.read(queue+96) == m.read(queue+100))
			reply = b.uart[-1]
		else:
			require(not b.uart[-1])
		outputs_off(b)
		b.check()
	require((b.interrupts-before)["usart3_irq"] == len(line))
	watching = False
	return tuple(seen), reply


def released(b):
	m = b.m
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(FILE+MOUNTED, 1))
	require(not m.read(FILE+ACTIVE, 1) and not m.read(VOLUMES+4))
	require(not m.read(STATUS, 1) and not m.read(PRINT+5, 1))
	outputs_off(b)


def priority(b, new, index):
	reads = len(b.disk.transfers)
	before = b.visits.copy()
	seen, reply = send_on_touch(b, OK, index, b"M22\n")
	require(seen == (("touch_map", 22, 21, 0), ("dispatch_m", 22, 21, 0)), seen)
	require(reply == b"M22\nok 0\r\n" and b.commands == [(22, None)])
	visits = b.visits-before
	require(not any(visits[k] for k in ("q5_menu_03", "q5_print_time_start", "q5_file_open", "q5_file_read")))
	require(len(b.disk.transfers) == reads and b.disk.blocks == b.volume.blocks)
	idle(b, 1)
	released(b)
	# Repeat a tap inside the old confirmation before choosing the new card.
	b.volume, b.disk.blocks = new, dict(new.blocks)
	report(b, b"M21\n", b"")
	press([b], CHOOSE, 1)
	idle(b, 1)
	require(b.m.read(FILE+MOUNTED, 1) and b.m.read(VOLUMES+4) == VOLUME)
	files(b)
	press([b], ROW, 21)
	idle(b, 21)
	confirm(b, COORDS)
	require(b.commands == [(22, None), (21, None), (22, None)])


def accepted(b, case):
	m = b.m
	if case == "later":
		press([b], OK, 3)
		require(b.uart[-1] == START and not b.commands)
	else:
		seen, reply = send_on_touch(b, OK, 3, b"M27\n")
		require(seen == (("touch_map", 27, 21, 0), ("dispatch_m", 27, 3, 1)), seen)
		require(reply == b"M27\nok 0\r\n"+START+b"SD printing byte 0/5\r\n")
		require(b.commands == [(27, None)])
	require(b.dialogs == [(service.SELECT, JOB), (service.START, JOB)] and b.opens[5:] == [(JOB, 1)])
	require(m.read(FILE+ACTIVE, 1) == m.read(STATUS, 1) == m.read(PRINT+5, 1) == 1)
	require(b.eeprom[0x474:0x494] == b.u.mem_read(RECORD+40, 32) == JOB.ljust(32, b"\0"))
	if case == "info":
		foreground([b], "original job")
		require(b.uart[-1] == TEMP)
	# In the late case M22 arrives on the first scan after OK already started the job.
	reads = b.visits["q5_file_read"]
	report(b, b"M22\n", b"")
	released(b)
	require(m.read(PAGE, 1) == 3 and b.visits["q5_file_read"] == reads)


def exercise(sections, entries):
	total = Counter()
	panel = ControlPanel(sections, entries)
	for k in (1000, 5000, 90000):
		v = media(sections, entries, k)
		new = media(sections, entries, k, True)
		require(v.blocks[v.root] == new.blocks[new.root])
		require(sum(v.blocks[n] != new.blocks[n] for n in v.blocks) == 2)
		for case in ("earlier", "same", "later", "info"):
			with ExitStack() as stack:
				b = Prompt(sections, entries, bytes(2048), True)
				b.connect(stack, panel, v, dict(v.blocks), False)
				b.start(0x55)
				b.check()
				foreground([b], "Home")
				files(b)
				press([b], ROW, 21)
				idle(b, 21)
				if case in ("earlier", "same"):
					priority(b, new, 2 if case == "earlier" else 3)
				else:
					accepted(b, case)
				require(not b.masked and not b.calls and b.disk.blocks == b.volume.blocks)
				require(not any(w for w, _, _, _ in b.disk.transfers))
				total.update(boots=1, **{case: 1}, scans=len(b.scans), sdio=len(b.disk.transfers))
	return dict(total)


def verify(archive, owners):
	sections, entries, imports = build.link_test(archive, owners, application=True,
		provider=build.SERVICE_MAIN, **GUARDS, panel_temperatures=True, guard_selection=True)
	require(not imports and entries.keys() == owners.keys())
	return exercise(sections, entries)


if __name__ == "__main__":
	print(sys.version, sys.executable, flush=True)
	print("PASS serial release priority", verify(*build.compile_sources()), flush=True)
