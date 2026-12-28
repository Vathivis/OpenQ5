"""Route child releases through real dialogs with explicit external job replies."""
from contextlib import ExitStack
from itertools import product
from struct import pack

from display_bus import lcd, PANEL
from display_card_requests_linked import ACTIVE, target, with_replies
from display_confirm import DIALOG, MENU, MIRROR, UI
from display_flash_linked import SerialFlash, substitute
from display_font_profiles_linked import ProfileTables
from display_format_inputs_linked import samples
from display_leveling import PAGE
from display_network_linked import object_at
from display_panel_linked import HOME_SMALL, Standalone, startup, test_flash
from display_print_test import PRINT, sensors
from display_shapes import CLIP, DRAW
from machine import FLASH, SRAM, require
from sd_command_service import SELECTED
from sd_files import FILE
from storage_replies import RECOVER, SELECT, SITES, START


MESSAGE = SRAM+0xd800
STATE, MARKER = SRAM+0x9a24, MIRROR+0x44c
POSITION, LENGTH = FILE+0x460, FILE+0x45c
SHORT = b"1:/A.GCO"
LONG = b"1:/subfolder/0123456789-abcdefghijk.gcode"


def audit(m):
	require(target(m, SITES[SELECT]) == target(m, SITES[RECOVER]) == target(m, 0x12d46) == 0x12ca)
	require(target(m, SITES[START]) == target(m, 0x12d7e) == 0x198)


def setup(pair, stack):
	startup(pair)
	tables = ProfileTables(pair.rewrite, pair.entries)
	extra = {FLASH+key: value+b"\0" for key, value in samples().items()
		if key in (0x25884, 0x2582c, 0x2ea94, 0x2e86c, 0x2eab0, 0x26ea0, 0x26eb0, 0x26eb8, 0x26ec8)}
	for key in (0x26114, 0x2e5f0, 0x26df4):
		extra[FLASH+key] = b"\0"
	files = test_flash(extra, [(name, 32, 35) for name in HOME_SMALL], 0)
	for m in pair.machines:
		stack.enter_context(SerialFlash(m, files).attach())
		stack.enter_context(tables.attach(m, original=m is not pair.rewrite, extra=extra))
	stack.enter_context(lcd(pair))
	pair.write(PANEL, 0x9341, 2)
	pair.write(DRAW+16, CLIP)
	pair.write(DRAW, pack("<HH", 0, 0xffff))
	pair.write(UI+0x84, 3, 1)
	for name in ("spi_init", "language_labels", "desktop_init", "widget_ids_init", "menu_defaults", "text_encoding_default"):
		pair.call(name)
	sensors(pair, 1)
	pair.write(MENU, bytes((1,))+bytes(50))
	pair.write(PRINT, b"\x0d\0\x02\x03\x04\0")
	pair.write(DIALOG+1, 1, 1)
	pair.write(STATE, 9, 1)
	pair.write(UI+0x1d8, 1, 1)
	pair.write(UI+0x1dc, 0xabcdef12)
	pair.write(SRAM+0x28aa, 77, 2)
	pair.write(SRAM+0xce81, 8, 1)
	pair.write(ACTIVE, 0, 1)
	return bytes(pair.rewrite.cpu.mem_read(SRAM, 0xf000))


def path(m):
	return tuple(m.cpu.mem_read(MENU, m.read(MENU+50, 1)+1))


def dialog(m, kind):
	require(m.read(PAGE, 1) == 21 and path(m) == (1, 21))
	require(m.read(DIALOG, 1) == kind)
	handle = m.read(DIALOG+4, 2)
	window = object_at(m, handle)
	require(m.read(window+16) == FLASH+0x25961)
	for slot in (12, 14):
		button = object_at(m, m.read(DIALOG+slot, 2))
		require(m.read(button+22, 2) == handle)
	if kind == 1:
		widget = object_at(m, m.read(DIALOG+10, 2))
		name = m.string(SELECTED)
		wrapped = name if len(name) <= 32 else name[:32]+b"\n"+name[32:]
		require(m.string(object_at(m, m.read(widget+40, 2))) == wrapped[3:])
	return handle


def send(pair, kind, slot=12, action=2, code=0x26):
	m = pair.rewrite
	handle = dialog(m, kind)
	source = m.read(DIALOG+slot, 2)
	pair.write(MESSAGE, pack("<ihhI", code, -1, -1, action))
	pair.call("window_send_parent", source, MESSAGE, limit=2000000)
	require(m.read(MESSAGE+4, 2) == handle and m.read(MESSAGE+6, 2) == source)
	return [e for e in m.events if e[0] in ("request", "flow", "speed", "restore", "seek", "scan", "unlink", "write_marker")]


def handlers(replies):
	# Keep all motion, file and EEPROM effects behind explicit test services.
	def scale(key):
		def record(m, percent, *_):
			require(m.read(PRINT, 6) == 1 << 40 and path(m) == (3,))
			require(m.read(UI+0x1e4) == m.read(UI+0x1e8) == 100)
			m.events.append((key, percent))
		return record

	def restore(m, state, *_):
		m.events.append(("restore", state, m.read(POSITION)))
		m.write(POSITION, 321)

	def seek(m, file, offset, *_):
		m.events.append(("seek", file, offset))
		return replies["seek"]

	def scan(m, file, *_):
		m.events.append(("scan", file))
		return replies["scan"]

	def unlink(m, name, *_):
		m.events.append(("unlink", m.string(name)))
		return 4

	def marker(m, address, data, size, *_):
		m.events.append(("write_marker", address, bytes(m.cpu.mem_read(data, size))))
		return 0

	return {"display_clear": lambda *_: 0, "set_flow": scale("flow"), "set_speed": scale("speed"),
		"resume_position": restore, "file_seek": seek, "resume_print": scan, "fat_unlink": unlink, "nv_write": marker}


def exercise(pair):
	m = pair.rewrite
	if hasattr(pair, "original"):
		audit(pair.original)

	def open_dialog(kind, name, marker=0):
		pair.write(SRAM, initial)
		pair.write(SELECTED, name+b"\0")
		pair.write(MARKER, marker, 1)
		pair.call("dialog_screen", kind, limit=1500000)
		dialog(m, kind)

	def reply(unit, site):
		require(unit.string(SELECTED) == name)
		if site == START:
			require(unit.read(DIALOG+1, 1) == 0 and unit.read(POSITION) == 41)
			unit.write(ACTIVE, active, 1)
			return 0xffffffff if active else 0
		require(unit.read(DIALOG+1, 1) == 1)
		if site == SELECT:
			require(path(unit) == (3,) and unit.read(PAGE, 1) == 3)
			require(not unit.read(SRAM+0xce81, 1))
			saving = unit.read(UI+0x1d8, 1) == 1
			require(unit.read(SRAM+0x28aa, 2) == (0 if saving else 77))
			require(unit.read(UI+0x1dc) == (unit.read(SRAM+0x1ff8) if saving else 0xabcdef12))
			timer = object_at(unit, unit.read(PRINT+14, 2))
			require(unit.string(object_at(unit, unit.read(timer+40, 2))).startswith(b"00:00:00 @"))
		else:
			require(path(unit) == (1, 21) and unit.read(STATE, 1) == 9)
		unit.write(POSITION, 41)
		unit.write(LENGTH, 1234)
		return available

	with ExitStack() as stack:
		initial = setup(pair, stack)
		responses = {}
		stack.enter_context(substitute(pair, handlers(responses)))
		if not hasattr(pair, "original"):
			for kind in (1, 2):
				open_dialog(kind, SHORT)
				expected = [("flow", 100), ("speed", 100)] if kind == 1 else []
				require(send(pair, kind) == expected)
				require(m.read(DIALOG+1, 1) == 1 and m.read(STATE, 1) == 9 and not m.read(ACTIVE, 1))
		stack.enter_context(with_replies(pair, (SELECT, RECOVER, START), reply))
		for kind in (1, 2):
			name = SHORT
			open_dialog(kind, name)
			for kwargs in ({"action": 1}, {"code": 0x25}, {"slot": 6}):
				require(not send(pair, kind, **kwargs))
				dialog(m, kind)
		for name, available, active in product((SHORT, LONG), (0, 1, 2, 0xffffffff), (0, 1)):
			open_dialog(1, name)
			pair.write(UI+0x1d8, active if name == SHORT else 2-active, 1)
			events = send(pair, 1)
			expected = [("flow", 100), ("speed", 100), ("request", SELECT, FILE, name, 0)]
			if available:
				expected.append(("request", START, FILE))
			require(events == expected and path(m) == (3,))
			require(m.read(ACTIVE, 1) == (active if available else 0))
			require(m.read(DIALOG+1, 1) == int(not available))
		for marker, status, seek in product((0, 0xa8, 0xa9), (0, 0x7fffffff, 0x80000000, 0xffffffff), (0, 17)):
			if marker != 0xa8 and status:
				continue
			name = LONG if seek else SHORT
			open_dialog(2, name, marker)
			responses.update(seek=seek, scan=status)
			available = 0
			request = ("request", RECOVER, FILE, name, 0)
			require(send(pair, 2) == [request])
			dialog(m, 2)
			require(m.read(STATE, 1) == 9)
			available = 0xffffffff if seek else 1
			events = send(pair, 2)
			expected = [request, ("restore", FILE, 41), ("seek", FILE, 321)]
			if marker == 0xa8:
				expected.append(("scan", FILE))
			require(events == expected and m.read(POSITION) == 321)
			if marker == 0xa8 and status >> 31:
				require(path(m) == (1,) and m.read(STATE, 1) == 9)
			else:
				require(path(m) == (3, 6) and m.read(PAGE, 1) == 6 and m.read(STATE, 1) == 4)
				bar = object_at(m, m.read(SRAM+0xc3cc, 2))
				require(m.read(bar+40) == 321*100//1234)
		name = SHORT
		open_dialog(2, name, 0xa8)
		available = 0
		require(send(pair, 2) == [("request", RECOVER, FILE, name, 0)])
		pair.write(SRAM+0x1ce0, b"1:/TEST.BIN\0")
		require(send(pair, 2, slot=14) == [("unlink", b"1:/TEST.BIN"), ("write_marker", 0x44c, b"\xa9")])
		require(path(m) == (1,) and m.read(PAGE, 1) == 1)
		require([e[1] for e in m.events if e[0] == "dma"] == [0x2f000, 0x33000, 0x37000])
		require(not m.read(UI+0x1d8, 1) and m.read(MARKER, 1) == 0xa9)


def self_test(sections, entries):
	pair = Standalone(sections, entries)
	exercise(pair)
	return pair.count


def verify(pair):
	pair.reset()
	exercise(pair)
