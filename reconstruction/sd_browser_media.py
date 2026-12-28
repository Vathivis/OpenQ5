"""Check FAT entries, then use the measured paths as isolated browser inputs."""
from itertools import product
from struct import pack

from machine import FLASH, require
from sd_blocks import DIR, LOCKS
from sd_browser_event import MESSAGE, SELECTED, SERVICES
from sd_browser_link import directory_path, selected_file
from sd_browser_page import LABELS, NAMES, REVERSE, ROWS, STATE, TYPES, continuation, screen
from sd_browser_start import BASE, CURSOR, DEPTH, LEVELS, PATH, UI
from sd_files import FILE
from sd_independent import Files, Independent
from sd_list import INFO, NAME, destination, opendir, readdir
from sd_mkdir import mkdir
from sd_open import CFG, SAMPLE, opened
from sd_remove import unlink

MODELS = b"1:/Print models"
BOX = MODELS+b"/BOX"
PANEL = {name: n for name, n in SERVICES.items() if name != "display_file_name"}


def models():
	# With the two dot entries, BOX occupies the last slot of the first sector.
	items = [(MODELS+b"/AXIS.GCO", b"G28\n")]
	for n in range(1, 12):
		if n == 5:
			items.append((BOX, None))
		items.append((MODELS+b"/Calibration model %02d.gcode" % n, b"G1 X%d E3\n" % n * (90 if n == 7 else 1)))
	return items


def make(fs):
	fs.start(0x5a)
	require(fs.call(mkdir, MODELS) == 0)
	for name, content in models():
		if content is None:
			require(fs.call(mkdir, name) == 0)
		else:
			require(fs.call(opened, name, 7) == 0)
			fs.write(content)
			fs.close()
	require(not fs.m.read(LOCKS))


def scan(fs, folder, expected, fail=None):
	m, disk = fs.m, fs.disks[0]
	rows = []
	reads = []
	for name, content in [*expected, (None, None)]:
		destination(fs.pair)
		before = len(disk.transfers)
		code = fs.call(readdir, fail=fail)
		for write, sector, count, error in disk.transfers[before:]:
			require(not write and count == 1)
			reads.append((sector, len(rows), error))
		if code:
			require(code == 1 and fail is not None and reads[-1][2])
			# A read of the next FAT link can fail after file_info has run.
			if m.read(DIR+16):
				require(m.string(INFO+9) == b"BOX" and name == BOX)
			else:
				require(m.read(INFO) == 0xcdcdcdcd and m.read(NAME, 1) == 0x7d)
			break
		alias, long_name = m.string(INFO+9), m.string(NAME)
		if name is None:
			require(not alias and not long_name and not m.read(DIR+16))
			break
		path = folder+b"/"+(long_name or alias)
		require(path == name and m.read(INFO) == len(content or b""), path, name)
		require(m.read(INFO+8, 1) == (16 if content is None else 32))
		require(bool(long_name) == (b" " in name.rsplit(b"/", 1)[1]))
		rows.append((path, content))
	require(len(rows) < len(expected) if fail else rows == expected)
	return rows, reads


def directory(fs):
	expected = models()
	fs.start(0x9c)
	require(fs.call(opendir, b"1:") == 0)
	root, _ = scan(fs, b"1:", [(CFG, SAMPLE), (MODELS, None)])
	require(fs.call(opendir, root[1][0]) == 0)
	rows, reads = scan(fs, MODELS, expected)
	require(len(reads) == 5 and [sector for sector, _, _ in reads[1::2]] == [fs.first]*2, reads)
	require(len(set(sector for sector, _, _ in reads[::2])) == 3)
	require(fs.call(opendir, BOX) == 0)
	scan(fs, BOX, [])
	for sector in dict.fromkeys(s for s, _, _ in reads):
		fs.start(0x7c)
		require(fs.call(opendir, MODELS) == 0)
		short, trace = scan(fs, MODELS, expected, (False, sector))
		index = next(i for i, t in enumerate(reads) if t[0] == sector)
		require(trace == reads[:index]+[(sector, reads[index][1], True)], trace)
		require(short == rows[:reads[index][1]] and not fs.m.read(LOCKS))
		require(fs.call(readdir, 0) == 0)
		scan(fs, MODELS, rows)
	return rows


def display(fs, rows, page, reverse):
	# A test supplies a generated frame. This does not implement a scan provider.
	pair, m = fs.pair, fs.m
	pair.write(PATH, MODELS+b"\0")
	pair.write(DEPTH, 1, 1)
	previous = page+1 if reverse else max(page-1, 0)
	pair.write(LEVELS+12, pack("<III", 1, 5, previous))
	pair.write(NAMES, bytes(1005))
	pair.write(ROWS, len(rows), 1)
	pair.write(STATE, 1 if len(rows) == 5 else 2, 1)
	cursor = page*5+(1 if reverse else len(rows))
	pair.write(CURSOR, cursor)
	for i, (path, content) in enumerate(rows):
		slot = 4-i if reverse else i
		pair.write(NAMES+200*slot, path+b"\0")
		pair.write(TYPES+slot, int(content is None), 1)
	registers = {4: FILE, 5: LABELS, 6: BASE, 7: UI, 9: FLASH+0x6d53c, 10: FLASH+0x691b4}
	if reverse or page:
		offset, name = (0x47120, "browser_previous_continue") if reverse else (0x46c06, "browser_next_continue")
		with continuation(pair, "browser_event", offset, name, {4: FILE, 5: BASE}, saved=7) as frame:
			frame.call("browser_event", MESSAGE)
	else:
		with continuation(pair, "browser_page", 0x47950, "browser_page_continue", registers) as frame:
			frame.call("browser_page")
	require(m.read(REVERSE, 1) == reverse)
	require(sum(e[0] == "button_create" for e in m.events) == 3+len(rows))
	require(m.events[-3:] == [("gui_pump",), ("text_encoding_default",), ("ui_set_code", 6)])
	labels = [e[2] for e in m.events if e[0] == "set_label" and isinstance(e[2], bytes)]
	# All eleven long names have the same shortened two-line label.
	short = {BOX: b"BOX", MODELS+b"/AXIS.GCO": b"AXIS.g"}
	require(labels == [short.get(path, b"Calibrat\nion ~.g") for path, _ in rows], labels)
	require(m.read(LEVELS+20) == page and m.read(CURSOR) == cursor+(-1 if reverse else 1))
	icons = [e[2] for e in m.events if e[0] == "button_image"][3:]
	require(icons == [FLASH+(0x47fa8 if data is None else 0x47fb4) for _, data in rows], icons)


def select(fs, index, path, content, deleted=False):
	pair, m = fs.pair, fs.m
	pair.write(PATH, MODELS+b"\0")
	pair.write(DEPTH, 1, 1)
	pair.write(SELECTED, b"\x7e"*151)
	pair.write(MESSAGE, pack("<IHHI", 38, 71, m.read(BASE+24*index, 2), 2))
	pair.call("browser_event", MESSAGE)
	if content is None:
		require(m.events[-1] == ("browser_page",) and m.read(DEPTH, 1) == 2)
		require(m.string(PATH) == path and m.read(SELECTED, 1) == 0x7e)
		require(fs.call(directory_path) == 0)
		scan(fs, path, [])
	else:
		require(m.events[-1] == ("dialog_screen", 1) and m.read(DEPTH, 1) == 1)
		require(m.string(PATH) == MODELS and m.string(SELECTED) == path)
		require(fs.call(selected_file) == (4 if deleted else 0))
		if not deleted:
			fs.read(content)
			fs.close()
	require(not m.read(LOCKS))


def exercise(pair, clusters, kind):
	fs = Files(pair, clusters, kind, 1, 2048)
	make(fs)
	rows = directory(fs)
	if pair.original is None:
		return
	with pair.intercept(*PANEL):
		screen(pair, PANEL)
		for page, reverse in ((0, 0), (1, 0), (2, 0), (1, 1), (0, 1)):
			visible = rows[5*page:5*page+5]
			display(fs, visible, page, reverse)
			for index, (path, data) in enumerate(visible):
				select(fs, index, path, data)
		# The displayed row survives a separate unlink until the next refresh.
		path, data = visible[1]
		require(fs.call(unlink, path) == 0)
		select(fs, 1, path, data, deleted=True)
		require(fs.call(opendir, MODELS) == 0)
		scan(fs, MODELS, [r for r in rows if r[0] != path])


def verify(pair):
	for args in product((1000, 5000, 90000), (0, 2)):
		exercise(pair, *args)


def self_test(sections, entries):
	pair = Independent(sections, entries)
	verify(pair)
	return pair.count
