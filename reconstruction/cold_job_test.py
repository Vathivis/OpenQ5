"""Read SD jobs through the cold ARM loop, with no supplied service replies."""
from contextlib import contextmanager, ExitStack

from cold_start import ColdBoard, Panel, PROFILE, outputs_off, profile_volume, report
from display_leveling import PAGE
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_irq import END
from sd_files import FILE, POSITION
from sd_position import ACTIVE, OFFSET
from sd_reopen import STATUS
from thermal_board_test import ROOM, ThermalBoard, h


JOB = b"1:/PRINT.GCO"
TEMPERATURE = b"T:25.00 /0 B:25.00 /0 B@:0 @:0\r\n"
POSITION_REPORT = b"X:0.00 Y:0.00 Z:0.000 E:0.0000\r\n"
DECLINED = b"Error:Cold test only\r\n"
STOPPED = b"Error:Inspection stopped\r\n"
LOCKED = b"Error:Inspection stopped. Reset required\r\nok 0\r\n"
DONE = b"File inspection complete\r\n"
# Data CRC, data timeout, receive overrun and start bit. The fifth
# peripheral error, transmit underrun, is only enabled on writes.
READ_ERRORS = (2, 8, 32, 512)


@contextmanager
def power(sections, entries, data, clusters=1024, fill=0x5c):
	volume, _ = profile_volume(sections, entries, clusters, PROFILE, job=(JOB, data))
	b = ColdBoard(sections, entries, bytes(2048))
	with ExitStack() as stack:
		b.connect(stack, Panel(), volume, dict(volume.blocks), False)
		stack.enter_context(b.watch_memory(fill))
		b.start(fill)
		outputs_off(b)
		ThermalBoard.elapsed(b, ROOM, ROOM)
		outputs_off(b)
		image = bytes(b.eeprom)
		yield b
		b.check()
		require(b.eeprom == image and b.disk.blocks == volume.blocks)
		require(all(not t[0] for t in b.disk.transfers))
		require(b.m.read(PAGE, 1) == 1 and not b.visits["q5_menu_03"] and not b.visits["q5_menu_06"])
		# Failed transfers raise an IRQ but do not deliver a data sector.
		require(b.host_writes["sdio"] == b.served.count(END) and len(b.served) == b.routed["sdio_irq"])
		require(not b.m.read(FILE) and not b.m.read(LOCKS) and not b.m.read(FILE+ACTIVE, 1))


def foreground(b, expected):
	b.m.events.clear()
	b.respond()
	b.run_to_poll(b.resume)
	require(b.uart[-1] == expected, expected, b.uart[-1])
	outputs_off(b)


def progress(b, at, status, *, opened=True, consumed=0):
	m = b.m
	require(m.read(FILE+OFFSET) == at and m.read(POSITION) == at+consumed, at, m.read(FILE+OFFSET), m.read(POSITION))
	require(m.read(FILE+ACTIVE, 1) == (status == 1) and m.read(STATUS, 1) == status)
	require(m.read(FILE) == m.read(LOCKS) == (VOLUME if opened else 0))


def complete(sections, entries, clusters, fill):
	# A job cannot issue more card commands. Check writes, heat and motion
	# separately. The final status line ends at EOF without a newline.
	lines = (b"M105\n", b"M104 S200\n", b"M140 S60\n", b"G1 E0.1 F600\n",
		b"M30 PRINT.GCO\n", b"M32 PRINT.GCO\n", b"M114\n", b"M105")
	data = b"".join(lines)
	with power(sections, entries, data, clusters, fill) as b:
		report(b, b"M21\n", b"")
		report(b, b"M23 PRINT.GCO\n", f" Size:{len(data)}\r\nFile selected\r\n".encode())
		progress(b, 0, 0)
		report(b, b"M24\n", b"")
		progress(b, 0, 1)
		foreground(b, TEMPERATURE)
		progress(b, 5, 1)
		report(b, b"M25\n", b"")
		progress(b, 5, 2)
		report(b, b"M27\n", f"SD printing byte 5/{len(data)}\r\n".encode())
		foreground(b, b"")
		progress(b, 5, 2)
		report(b, b"M24\n", b"")
		at = 5
		for line, response in zip(lines[1:], (DECLINED,)*5+(POSITION_REPORT, TEMPERATURE), strict=True):
			foreground(b, response)
			at += len(line)
			progress(b, at, 1)
		foreground(b, DONE)
		progress(b, at, 0, opened=False)
		report(b, b"M27\n", b"Not SD printing\r\n")
		report(b, b"M105\n", TEMPERATURE)
		require(b.commands == [(21, None), (23, JOB), (24, None), (25, None), (27, None), (24, None), (27, None)])
		require(b.opens.count((JOB, 1)) == 1)
		return set(b.visits)


def locked(b, at, consumed=0):
	progress(b, at, 0, opened=False, consumed=consumed)
	foreground(b, b"")
	for command in (b"M999\n", b"M24\n", b"M32 PRINT.GCO\n", b"M104 S210\n"):
		b.send(command)
		require(b.uart[-1] == command+LOCKED, command, b.uart[-1])
		progress(b, at, 0, opened=False, consumed=consumed)
		outputs_off(b)
	ThermalBoard.elapsed(b, ROOM, ROOM)
	outputs_off(b)
	report(b, b"M105\n", TEMPERATURE)
	require(b.opens.count((JOB, 1)) == 1)


def interrupt(sections, entries, line, source):
	data = b"M105\n"+(line if source == "file" else b"")+b"M114\n"
	with power(sections, entries, data) as b:
		report(b, b"M32 PRINT.GCO\n", b"")
		foreground(b, TEMPERATURE)
		progress(b, 5, 1)
		if source == "file":
			foreground(b, STOPPED)
			at = 5 if line == b"\xff" else 5+len(line)
		else:
			if source == "paused":
				report(b, b"M25\n", b"")
				progress(b, 5, 2)
			b.send(line)
			require(b.uart[-1] == line+STOPPED+b"ok 0\r\n", b.uart[-1])
			outputs_off(b)
			at = 5
		locked(b, at, int(line == b"\xff"))


def out_of_order(sections, entries):
	with power(sections, entries, b"M105\nM114\n") as b:
		report(b, b"M32 PRINT.GCO\n", b"")
		foreground(b, TEMPERATURE)
		b.send(b"N7 M112\n")
		require(b.uart[-1] == b"N7 M112\n"+STOPPED+b"Error:expected line 1 got 7\r\n\r\nResend:1\r\nok\r\n")
		outputs_off(b)
		progress(b, 5, 0, opened=False)
		foreground(b, b"")
		b.send(b"M110 N0\n")
		require(b.uart[-1] == b"M110 N0\nok\r\n")
		locked(b, 5)


def fault(sections, entries, hot, bed, label):
	with power(sections, entries, b"M114\n"*20) as b:
		text = []
		def observe(u, pc, width, user):
			if (u.reg_read(REGS[1]), u.reg_read(REGS[2])) == (232, 210):
				text.append(bytes(u.mem_read(u.reg_read(REGS[0]), 14)).split(b"\0")[0])

		b.at(entries["q5_draw_text_at"], observe)
		b.u.ctl_flush_tb()
		report(b, b"M32 PRINT.GCO\n", b"")
		for period in range(1, 14):
			ThermalBoard.elapsed(b, hot, bed)
			outputs_off(b)
			if period <= 10:
				require(not text and not b.m.read(h.NOTICE, 1))
				progress(b, 5*period, 1)
				continue
			if period == 11:
				require(b.uart[-1].endswith(STOPPED) and b"sensor defect" in b.uart[-1])
			require(text and set(text) == {label} and b.m.read(h.NOTICE, 1))
			require(b.m.read(h.MOTION, 1) & 4 and b.m.read(h.DEBUG, 1) & 8)
			progress(b, 55, 0, opened=False)
		locked(b, 55)


def unreadable(sections, entries, flag):
	with power(sections, entries, b"M114\nM105\n") as b:
		report(b, b"M32 PRINT.GCO\n", b"")
		b.failure = len(b.served)
		b.fault = flag
		foreground(b, STOPPED)
		require(b.served[-1] == flag and b.disk.transfers[-1][3])
		locked(b, 0)
		require(len(b.served) == b.failure+1)


def multiblock(sections, entries):
	# The 103rd line crosses the 512 byte sector boundary.
	data = b"M105\n"*102+b"M114\n"
	with power(sections, entries, data) as b:
		report(b, b"M32 PRINT.GCO\n", b"")
		for _ in range(102):
			foreground(b, TEMPERATURE)
		progress(b, 510, 1)
		foreground(b, POSITION_REPORT)
		progress(b, len(data), 1)
		foreground(b, DONE)
		progress(b, len(data), 0, opened=False)


def verify(sections, entries):
	reached = set()
	for clusters, fill in ((1024, 0), (7000, 0x5c), (70000, 0xff)):
		reached.update(complete(sections, entries, clusters, fill))
	multiblock(sections, entries)
	for source in ("serial", "paused", "file"):
		for line in (b"M112\n", b"M81\n"):
			interrupt(sections, entries, line, source)
	interrupt(sections, entries, b"\xff", "file")
	for flag in READ_ERRORS:
		unreadable(sections, entries, flag)
	out_of_order(sections, entries)
	for hot, bed, label in ((4092, ROOM, b"TOOL LOW"), (0, ROOM, b"TEMP HIGH"),
			(ROOM, 0, b"TEMP HIGH"), (ROOM, 4092, b"BED LOW"), (ROOM, 744, b"BED HIGH")):
		fault(sections, entries, hot, bed, label)
	return dict(completed=4, paused=3, stops=7, sentinel=1, read_errors=len(READ_ERRORS),
		faults=5, reached=len(reached))
