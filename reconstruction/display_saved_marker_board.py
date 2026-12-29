"""Confirm or cancel an EEPROM record without a card recovery entry."""
from contextlib import ExitStack
from struct import pack, pack_into

from display_confirmed_scan_board import CLOCK, COLD, HOT, VALID, DialogScan, medium, sample
from display_leveling import MENU, PAGE
from display_network_linked import object_at
from display_print_test import PRINT
from display_prompts import DIALOG
from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_job import ControlPanel
from sd_board_mount import NAMES, compare, models, send
from sd_board_recover import ready
from sd_board_resume import JOB, MOVE
from sd_board_select import CANCEL, OK
from sd_browser_event import SELECTED
from sd_files import FILE, POSITION, link
from sd_position import ACTIVE, AXES, CURRENT, HEATERS, MOUNTED, OFFSET, RECORD, floating
from sd_reopen import STATUS
from thermal_board_test import ROOM, ThermalBoard, h, link as motion, pwm


DATA = b"M105\n"+VALID
DIRECT, SCAN = 0xa7, 0xa8
SAVED = 5
FOUND = 10
XYZ = (11, 12, 13)
COMMAND = (4, 5, 6, 7)


def fixture(clusters, marker):
	image, vol = medium(clusters, DATA)
	root = bytearray(vol.blocks[vol.root])
	root[32] = 0xe5
	vol.blocks[vol.root] = bytes(root)
	fat = bytearray(vol.blocks[vol.first])
	link(fat, vol.fat, 4, 0)
	vol.blocks[vol.first] = vol.blocks[vol.first+vol.width] = bytes(fat)
	vol.blocks.pop(vol.data+2)
	# The marker and all seven unaligned float fields are explicit
	# retained inputs. No valid mks_pft.sys can replace them at startup.
	pack_into("<B7fhBhhI32sB", image, 0x44c, marker, *XYZ, *COMMAND, 10, 65, 200, 0, SAVED, JOB, 0)
	pack_into("<H", image, 0x496, 3)
	image[0x49a] = 7
	return image, vol


def start(stack, systems, panel, image, vol):
	boards = []
	for code, entries, raw in systems:
		b = DialogScan(code, entries, image, True, raw)
		b.connect(stack, panel, vol, dict(vol.blocks), False)
		b.watch(False)
		b.start(0x55)
		b.check()
		m = b.m
		require(b.opens == [(p, 1) for p in NAMES] and m.string(SELECTED) == JOB)
		require(m.read(PAGE, 1) == 21 and m.read(MENU, 2) == 0x1501 and m.read(DIALOG, 1) == 2)
		require(m.cpu.mem_read(RECORD, 73) == b.eeprom[0x44c:0x495] == image[0x44c:0x495])
		require(not m.read(FILE+MOUNTED, 1) and not m.read(FILE) and not m.read(LOCKS))
		require(m.cpu.mem_read(PRINT, 6) == CLOCK and not b.seeks and not b.answers)
		boards.append(b)
	compare(boards, "EEPROM recovery prompt")
	return boards


def stores(m, marker, ok):
	writes = [e for e in m.events if e[0] == "write" and 0x20000000 <= e[1] < 0x20010000]
	if not ok:
		require(writes == [("write", 0x2000a26c, 4, 0)], writes)
		return
	expected = []
	if marker == DIRECT:
		expected.extend((CURRENT+4*i, floating(v)) for i, v in enumerate(XYZ))
	expected.extend((AXES+4*i, floating(v)) for i, v in enumerate((*COMMAND, 10)))
	expected.extend(((h.BED+12, floating(65)), (m.read(HEATERS)+12, floating(200)),
		(0x2000a26c, floating(200)), (FILE+OFFSET, SAVED), (POSITION, 0), (POSITION, SAVED)))
	if marker == SCAN:
		# Each byte advances the file first, then the job's saved position.
		for cursor in range(SAVED+1, FOUND+len(MOVE)+1):
			expected.extend(((POSITION, cursor), (FILE+OFFSET, cursor)))
		# Reload X, Y and E, keep the saved Z. The seek clears the old
		# position twice because both locations use the same cluster.
		expected.extend(((AXES, floating(1)), (AXES+4, floating(2)), (AXES+12, floating(1)),
			(FILE+OFFSET, FOUND), (POSITION, 0), (POSITION, 0), (POSITION, FOUND)))
	require(writes == [("write", address, 4, value) for address, value in expected], writes)


def state(b, marker, ok, before):
	m = b.m
	scan = ok and marker == SCAN
	offset = (FOUND if scan else SAVED) if ok else 0
	xyz = XYZ if ok and marker == DIRECT else (0, 0, 0)
	command = ((1, 2, 6, 1) if scan else COMMAND) if ok else (999999,)*4
	require(m.cpu.mem_read(CURRENT, 12) == pack("<3f", *xyz))
	require(m.cpu.mem_read(AXES, 16) == pack("<4f", *command))
	require(m.cpu.mem_read(PRINT, 6) == CLOCK and not m.read(FILE+ACTIVE, 1))
	require(m.read(POSITION) == m.read(FILE+OFFSET) == offset)
	require(m.read(FILE) == m.read(LOCKS) == (VOLUME if ok else 0))
	require(m.read(LOCKS+10, 2) == int(ok) and not m.read(LOCKS+12))
	require(m.read(PAGE, 1) == (6 if ok else 1) and m.read(MENU+50, 1) == int(ok))
	require(m.read(MENU, 1) == (3 if ok else 1) and m.read(STATUS, 1) == (4 if ok else 0))
	require(m.read(RECORD, 1) == b.eeprom[0x44c] == (marker if ok else 0xa9))
	require(b.eeprom == (before if ok else before[:0x44c]+b"\xa9"+before[0x44d:]))
	require(b.answers == ([1] if ok else []) and not b.masked)
	seeks = [(SAVED, 0, SAVED, 0, 0)] if ok else []
	if scan:
		seeks.append((FOUND, FOUND+len(MOVE), FOUND, 0, 1))
	if ok:
		bar = object_at(m, m.read(0x2000c3cc, 2))
		require(m.read(bar+40) == 100*offset//len(DATA))
	require(b.seeks == seeks)
	results = [("resume_print", 0, 0)] if scan else []
	require(b.results == (results if ok else [("fat_unlink", 4, 0)]))
	require(b.disk.blocks == b.volume.blocks and not any(op[0] for op in b.disk.transfers))
	require(not m.read(motion.motor.COUNT) and motion.pulses(m.events) == (0, 0, 0, 0))
	b.check()


def run(systems, panel, clusters, marker, ok):
	image, vol = fixture(clusters, marker)
	with ExitStack() as stack:
		boards = start(stack, systems, panel, image, vol)
		before = bytes(boards[0].eeprom)
		if ok:
			ready(boards, DATA)
		for b in boards:
			m = b.m
			for address, length in ((CURRENT, 12), (AXES, 20), (h.BED+12, 4), (m.read(HEATERS)+12, 4),
					(0x2000a26c, 4), (POSITION, 4), (FILE+OFFSET, 4)):
				m.trace_writes(address, length)
		for index in range(4):
			for b in boards:
				sample(b, OK if ok else CANCEL, index)
			compare(boards, (marker, ok, "touch", index))
		for b in boards:
			require(not b.uart[-1] and not any(b.waiting.values()))
			stores(b.m, marker, ok)
			state(b, marker, ok, before)
		for phase in range(1, 4):
			for b in boards:
				ThermalBoard.elapsed(b, ROOM, ROOM)
				state(b, marker, ok, before)
				require(b.m.read(h.DUTY, 2) == (0xffff if ok else 0))
				require(b.m.read(pwm.LATCH, 2) == (0xffff if ok and phase > 1 else 0))
			compare(boards, (marker, ok, phase))
		require(not boards[-1].visits["q5_dispatch_command"])
		send(boards, b"M105\n")
		for b in boards:
			require(b.uart[-1] == (HOT if ok else COLD))
			state(b, marker, ok, before)
		require(boards[-1].visits["q5_dispatch_command"] == boards[-1].visits["q5_dispatch_m"] == 1)


def verify_board(sections, entries, raw=None, offsets=None):
	panel = ControlPanel(sections, entries)
	systems = tuple(models(sections, entries, raw, offsets))
	for clusters in (1024, 5000, 70000):
		for marker in (DIRECT, SCAN):
			for ok in (False, True):
				run(systems, panel, clusters, marker, ok)
	return 12*9
