"""Run scripts selected by a touch on Settings and Custom from reset."""
from board_link import PRINT_POLL, compare
from display_flash_linked import LINE, SETTINGS
from display_leveling import MENU, PAGE, UI
from display_targets_board import SPEED, interactive, press
from display_settings_board import command as serial_command
from machine import require

CUSTOM = (0x54978,) + tuple(0x549e8 - 16*i for i in range(7))
CURSOR, MOTION = 0x200025dc, 0x20001f18
REPLY = {
	b"M115": b"FIRMWARE_NAME:", b"M114": b"X:0.00 Y:0.00", b"M105": b"T:0.00 /0",
	b"M220 S88": b"SpeedMultiply:88", b"M221 S93": b"FlowMultiply:93",
	b"M106 S90": b"Fanspeed:90", b"M107": b"Fanspeed:0",
}
LINES = (b"M115;", b"M114;", b"M105;", b"M220 S88;", b"M221 S93;", b"M106 S90;M107;", b"")
FILES = {4+204*i: line.ljust(201, b"\0") for i, line in enumerate(LINES)}
FILES[0x854] = b"M115;M114;".ljust(201, b"\0")


def poll(boards):
	for b in boards:
		b.m.events.clear()
		b.respond()
		b.run_to_poll(b.resume)
	compare(boards, "script input")


def shortcut(boards, x, y, page, address):
	b = boards[-1]
	m = b.m
	record = FILES[address]
	before = b.visits["q5_dispatch_command"]
	press(boards, x, y, page)
	require(m.cpu.mem_read(LINE, 201) == record)
	require(("dma", address, LINE, 201) in m.events and ("flash", address, 201) in m.events)
	require(b.visits["q5_dispatch_command"] == before and m.read(CURSOR) == LINE)
	if address == 0x854:
		# A pending serial line takes precedence. The shortcut must retry
		# without losing the first command or reading its record again.
		serial_command(boards, b"M105")
		before += 1
		require(b.visits["q5_dispatch_command"] == before and m.read(CURSOR) == LINE)
		require(REPLY[b"M105"] in b.uart[-1] and REPLY[b"M115"] not in b.uart[-1])
	at = LINE
	commands = record.rstrip(b"\0").split(b";")[:-1]
	for index, command in enumerate(commands):
		poll(boards)
		at += len(command)+1
		require(b.uart[-1].startswith(b"ok ") and REPLY[command] in b.uart[-1])
		require(("flash", address, 201) not in m.events)
		if command in (b"M106 S90", b"M107"):
			require(m.read(SPEED, 1) == (90 if command == b"M106 S90" else 0))
		require(m.read(PAGE, 1) == page and m.read(CURSOR) == at)
		require(b.visits["q5_dispatch_command"] == before+index+1)
	poll(boards)
	require(m.read(CURSOR) == at and not b.uart[-1])
	require(b.visits["q5_dispatch_command"] == before+len(commands))


def verify_board(sections, entries, raw=None, offsets=None):
	with interactive(sections, entries, raw, offsets, SETTINGS+CUSTOM, {}, files=FILES) as boards:
		b = boards[-1]
		m = b.m
		require(m.read(UI+0x9a, 1) == 0 and m.read(UI+0x9b, 1) == 1)
		press(boards, 180, 125, 12)
		shortcut(boards, 30, 160, 12, 0x854)
		press(boards, 265, 160, 1)
		press(boards, 110, 125, 31)
		# The default page has only a Back button.
		press(boards, 180, 160, 24)
		cursor = m.read(CURSOR)
		press(boards, 30, 60, 24)
		require(m.read(CURSOR) == cursor and not any(e[0] == "flash" for e in m.events))
		press(boards, 265, 160, 31)
		# Supply a configuration with all seven optional keys present.
		for board in boards:
			board.m.write(UI+0x9a, 7, 1)
		press(boards, 180, 160, 24)
		for i in range(7):
			shortcut(boards, 30+80*(i%4), 60+105*(i//4), 24, 4+204*i)
		press(boards, 265, 160, 31)
		press(boards, 265, 160, 1)
		require(m.read(MENU+50, 1) == 0)
		require(m.read(MOTION+0x1b0) == 88 and m.read(MOTION+0x1b4) == 93)
		return b.stages.count(PRINT_POLL)
