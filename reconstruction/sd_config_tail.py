"""Compare the visible end of the SD settings parser, without inferring an entry."""
from collections import Counter
from contextlib import contextmanager
from copy import copy
from itertools import product
from random import Random
from struct import pack

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import build
from machine import EXIT, FLASH, REGS, SP, SRAM, require
from sd_browser_start import UI
from sd_files import FILE
from settings import configure, MIRROR

FRAME = SP - 0x460
LINE = FRAME + 0x18
CONFIG = UI + 0x21c
VALUE = FILE + 0x228
# The normal print volume starts at FILE+0x228. The configuration frame
# uses that area for a value and two path pointers, so mount it separately.
CONFIG_VOLUME = SRAM + 0x3800
ADDRESS = UI + 0x174
CHANGED = 0x2000ce60
SAVED = (4, 5, 6, 7, 8, 10, 11)
BLOCKS = {"config_address_tail": 0x8004, "config_line_tail": 0x8084, "config_finish_file": 0x9538}
MISSING, INVALID = 0xfffffffe, 0xffffffff


@contextmanager
def fragments(pair):
	# A private counter prevents a block from inflating a function count.
	view = copy(pair)
	view.entries, view.offsets = {}, {}
	view.counts = Counter()
	original = pair.original
	u = original.cpu
	hooks = []
	with (build.OUT/"compare.elf").open("rb") as stream:
		table = ELFFile(stream).get_section_by_name(".symtab")
		for name, offset in BLOCKS.items():
			symbol, = table.get_symbol_by_name("openq5_"+name)
			view.entries["q5_"+name] = symbol["st_value"] & ~1
			view.offsets["q5_"+name] = offset

	def start(cpu, pc, size, data):
		require(cpu.reg_read(arm.UC_ARM_REG_SP) == SP)
		for index, reg in enumerate(SAVED):
			original.write(SP-32+index*4, cpu.reg_read(REGS[reg]))
		original.write(SP-4, EXIT | 1)
		cpu.reg_write(arm.UC_ARM_REG_SP, FRAME)
		for reg, value in zip(REGS[4:8], (FILE, MIRROR, CONFIG, UI)):
			cpu.reg_write(reg, value)
		if pc == FLASH+0x8004:
			cpu.reg_write(REGS[0], LINE)
			cpu.reg_write(REGS[1], cpu.reg_read(REGS[2]))
			original.write(FRAME, cpu.reg_read(REGS[3]), 2)
		elif pc == FLASH+0x8084:
			original.write(FRAME, cpu.reg_read(REGS[2]), 2)

	def finish(cpu, pc, size, data):
		# Stop at the branch, before the next instruction fetch. For conditional
		# exits use the flags from the preceding compare.
		site = pc-FLASH
		apsr = cpu.reg_read(arm.UC_ARM_REG_APSR)
		if site in (0x94c6, 0x94d0) and not apsr & (1 << 30):
			return
		if site in (0x94f6, 0x952a) and not apsr & (1 << 29):
			return
		if site == 0x94c6:
			cpu.reg_write(REGS[0], MISSING)
		elif site in (0x94d0, 0x94f6, 0x952a):
			cpu.reg_write(REGS[0], INVALID)
		elif site != 0x8084:
			require(cpu.reg_read(REGS[0]) < 256)
		for index, reg in enumerate(SAVED):
			cpu.reg_write(REGS[reg], original.read(SP-32+index*4))
		cpu.reg_write(arm.UC_ARM_REG_SP, SP)
		cpu.reg_write(arm.UC_ARM_REG_PC, EXIT | 1)

	def enter(cpu, pc, size, data):
		if pc == FLASH+0x8084 and cpu.reg_read(arm.UC_ARM_REG_SP) == FRAME:
			finish(cpu, pc, size, data)
		else:
			start(cpu, pc, size, data)

	try:
		for offset in (*BLOCKS.values(), 0x94c6, 0x94d0, 0x94f6, 0x950e, 0x9520, 0x952a, 0x9534):
			pc = FLASH+offset
			handler = enter if offset in BLOCKS.values() else finish
			hooks.append(u.hook_add(uc.UC_HOOK_CODE, handler, None, pc, pc))
		u.ctl_flush_tb()
		yield view
	finally:
		for hook in hooks:
			u.hook_del(hook)
		u.ctl_flush_tb()


def address(view):
	# R1 has already been prepared in unobserved code. No claim about its text.
	key = b">" + b"k"*20
	view.write(SRAM+0x8000, key+b"\0")
	for length, used, match in product((0, 1, 21, 95, 96, 97), (0, 2), (False, True)):
		text = (key if match else b">other") + b"\t " + b"q"*length + b" #end"
		view.write(LINE, text.ljust(1024, b"\0"))
		view.write(ADDRESS, b"?"*96)
		view.write(CHANGED, 0)
		view.call("config_address_tail", FILE, LINE, SRAM+0x8000, used)
		m = view.original
		expected = (bytes(used) + b"q"*length)[:96].ljust(96, b"\0") if match else b"?"*96
		# A nonzero inherited counter leaves leading NULs in the cleared buffer.
		if used and match:
			expected = bytes(96)
		require(m.read(CHANGED) == match and m.cpu.mem_read(ADDRESS, 96) == expected)


def apply(view, text, used=0, expected=MISSING):
	require(len(text) <= 740)
	view.write(LINE, text.ljust(1024, b"\0"))
	try:
		actual = view.call("config_line_tail", FILE, LINE, used, results=1, limit=500000)
		require(actual == expected, hex(actual), hex(expected))
	except AssertionError as error:
		raise AssertionError(text[:80], used, error) from error
	return view.original.events


def samples(view):
	m = view.original
	require(not apply(view, b"\r\n") and not apply(view, b"; unknown\n"))
	for port in (0, 10086, 99999, 100000, 4294967295):
		view.write(CHANGED, 0)
		require(not apply(view, b">cfg_cloud_port: "+str(port).encode()+b"\r"))
		require(m.read(UI+0x1d4) == port and m.read(CHANGED) == 1)
	for cell, key in [(0x778, b"cfg_insert_det_module"), (0x77c, b"cfg_filament_det_trigger_level"),
			(0x78c, b"FEATURE_TWO_XSTEPPER"), (0x790, b"FEATURE_TWO_YSTEPPER"),
			(0x794, b"FEATURE_TWO_ZSTEPPER"), (0x7a4, b"cfg_multiple_language"),
			(0x7a8, b"Z_PROBE_ON_HIGH")]:
		for value in (0, 1, 255, 256, -1):
			log = apply(view, b">"+key+b"\t"+str(value).encode()+b" #skip")
			require(len(log) == 1 and log[0][:3] == ("store", cell, bytes([value & 255])))
	for n in range(6):
		key = (">EXT%d_%s_OFFSET" % (n//3, "XYZ"[n%3])).encode()
		for value in (b"0.0", b"-1.75", b"4.5e2", b"1 0.\t5"):
			log = apply(view, key+value+b"\r")
			require([e[:2] for e in log] == [("store", 0x7ac+4*n), ("load", 0x7ac+4*n)])
	for n in range(3):
		key = (">cfg_endstop_high_diff%d:" % (n+1)).encode()
		for sep in (b",", b" ", b", \t"):
			log = apply(view, key+b"-120"+sep+b"82\n")
			require(len(log) == 4 and m.cpu.mem_read(MIRROR+0x7c9+8*n, 8) == pack("<ii", -120, 82))
	for key, cell in [(b"cmd_delta_crazy", 0x137e), (b"cmd_delta_normal", 0x144a),
			(b"message_version", 0x111a), (b"message_board", 0x11e6), (b"message_type", 0x12b2)]:
		for length in (0, 1, 17, 199, 200, 201):
			value = (b"A B\t"*51)[:length]
			log = apply(view, b">"+key+b":"+value+b"#comment")
			require(log == [("spi", cell, value[:200]+b"\0")])
	for n, kind in enumerate((b"abs_nozzle", b"abs_bed", b"pla_nozzle", b"pla_bed")):
		cell = (0x7e5, 0x7e9, 0x5b4, 0x5b8)[n]
		for value in (b"182.75", b"-2.25", b"23.125"):
			apply(view, b">cfg_set_"+kind+b"_temp "+value+b"\r")
			require(m.cpu.mem_read(UI+0x58+4*n, 4) == pack("<f", float(value)))
			require(m.read(MIRROR+cell) == int(float(value)) & 0xffffffff)
	apply(view, b">cfg_Standby_mode 2.8\n>cfg_Standby_gap_time 13.75\r")
	require(m.read(MIRROR+0x5bc, 1) == 2 and m.read(MIRROR+0x5bd) == 13)
	apply(view, b">cfg_hardware_test_enable 3#end")
	require(m.read(UI+0x1ec, 1) == 3)
	apply(view, b">cfg_G33_delta_radius 8 4.7\r")
	require(m.read(CONFIG+0x158) == 84 and m.read(MIRROR+0x7e1) == 84)
	screen = b">cfg_screen_overturn_180:0"
	for n in range(256):
		for form in (b"x%02x", b"?%02X"):
			apply(view, screen+(form % n)+b"\n", expected=n)
	for value in (b"", b"x0", b"xzz", b"x@0", b"xG0", b"x0/", b"x0g"):
		apply(view, screen+value+b"\r", expected=INVALID)


def mixed_lines(view):
	rng = Random(0x8084)
	# File order does not determine write order. The first occurrence of
	# each key wins. The next match starts with the counter cleared.
	for used in (0, 3):
		events = apply(view, b">message_type:A#>EXT0_X_OFFSET 2.5\r>message_type:B\n", used)
		require([e[:2] for e in events] == [("store", 0x7ac), ("load", 0x7ac), ("spi", 0x12b2)])
		require(events[0][2] == pack("<f", 0 if used else 2.5) and events[-1][2] == b"A\0")
	for sep in (b"\t", b" ", b","):
		apply(view, b">cfg_endstop_high_diff1:-12"+sep+b"4,18#end")
		# A tab remains in the first field. The integer parser stops there.
		second = 18 if sep == b"\t" else 4
		require(view.original.cpu.mem_read(MIRROR+0x7c9, 8) == pack("<ii", -12, second))
	for _ in range(96):
		temp = rng.randrange(100, 261)
		x, z = (rng.randrange(-120, 121) for _ in range(2))
		flag = rng.randrange(2)
		screen = rng.randrange(256)
		lines = [b">cfg_set_pla_nozzle_temp %d.75" % temp, b">Z_PROBE_ON_HIGH%d" % flag,
			b">cfg_endstop_high_diff2:%d, %d" % (x, z), b">cfg_screen_overturn_180:0x%02X" % screen]
		rng.shuffle(lines)
		events = apply(view, b"\n".join(lines)+b"\n", expected=screen)
		require([event[1] for event in events if event[0] == "store"] == [0x7a8, 0x7d1, 0x7d5, 0x5b4])
		require(view.original.cpu.mem_read(MIRROR+0x7d1, 8) == pack("<ii", x, z))
		require(view.original.read(MIRROR+0x5b4) == temp and view.original.read(MIRROR+0x7a8, 1) == flag)


def finish_requests(pair, view):
	old, new = SRAM+0x8000, SRAM+0x8080
	def close(m, file, *_):
		m.events.append(("close", file))
		return code

	def remove(m, path, *_):
		m.events.append(("remove", m.string(path)))
		return remove_code

	def rename(m, source, target, *_):
		m.events.append(("rename", m.string(source), m.string(target)))
		return rename_code

	with pair.intercept("file_close", "fat_unlink", "fat_rename"):
		pair.mock("file_close", close)
		pair.mock("fat_unlink", remove)
		pair.mock("fat_rename", rename)
		for name, code, remove_code, rename_code in product((b"Q5.OLD", b"Printer profile.txt", b""),
				(0, 1, 9), (0, 4, 16), (0, 1, 8, 16)):
			view.write(FILE+0x2f4, pack("<II", old, new))
			view.write(old, b"1:/Q5.CFG\0")
			view.write(new, name+b"\0")
			require(view.call("config_finish_file", FILE, results=1) == rename_code)
			require(view.original.events == [("close", FILE), ("remove", b"1:/"+name),
				("rename", b"1:/Q5.CFG", name)])


def finish_media(pair, view):
	# A fresh mounted volume for each case. Copy the pair's counter as well,
	# so setup calls are not reported as comparisons of the parser.
	from sd_media import Session
	from sd_open import CFG, SECOND, SAMPLE, opened, read, close
	card = copy(pair)
	card.counts = Counter()
	old, new = SRAM+0x8000, SRAM+0x8080
	for clusters, kind, existing in product((1024, 7000, 70000), (1, 2), ("absent", "replace", "locked")):
		session = Session(card, kind, clusters, 1, 0, volume=CONFIG_VOLUME)
		destination = b"1:/Q5.OLD"
		if existing != "absent":
			require(session.call(opened, destination, mode=7, file=SECOND) == 0)
			if existing != "locked":
				session.call(close, SECOND)
		require(session.call(opened, CFG) == 0)
		view.write(FILE+0x2f4, pack("<II", old, new))
		view.write(old, CFG+b"\0")
		view.write(new, b"Q5.OLD\0")
		code = session.call(lambda p: view.call("config_finish_file", FILE, results=1, limit=2000000))
		require(not view.original.read(FILE))
		if existing == "locked":
			require(code != 0, code)
			session.call(close, SECOND)
			require(session.call(opened, CFG) == 0)
		else:
			require(code == 0 and session.call(opened, CFG) == 4, code)
			require(session.call(opened, destination) == 0)
		session.call(read, SAMPLE, 64)
		session.call(close)


def compare(pair):
	pair.reset()
	def spi(m, pointer, offset, count, _):
		m.events.append(("spi", offset, bytes(m.cpu.mem_read(pointer, count))))

	with fragments(pair) as view:
		with pair.intercept("nv_write", "nv_read", "spi_write"):
			configure(pair)
			pair.mock("spi_write", spi)
			address(view)
			samples(view)
			mixed_lines(view)
		finish_requests(pair, view)
		finish_media(pair, view)
		return view.counts.total()


def verify(pair, index):
	expected = {b["start"] for b in index["fragment_blocks"]}
	visited = set()

	def trace(cpu, pc, size, data):
		visited.add(pc-FLASH)

	u = pair.original.cpu
	hook = u.hook_add(uc.UC_HOOK_BLOCK, trace, None, FLASH+0x8004, FLASH+0x9569)
	try:
		count = compare(pair)
		require(expected and expected <= visited, "Untested settings blocks", expected-visited)
		return count
	finally:
		u.hook_del(hook)
		u.ctl_flush_tb()
