"""Follow the saved heater targets across a fatal job and an untouched restart."""
from contextlib import ExitStack

from card_job_test import ControlPanel, card, foreground, running, send
from display_leveling import PAGE
from display_print_test import PRINT
from display_prompts import DIALOG
from machine import require
from recovery_service_test import Recovery
from sd_blocks import LOCKS, VOLUME
from sd_board_mount import NAMES
from sd_board_resume import JOB, MOVE
from sd_files import FILE, POSITION
from sd_position import ACTIVE, OFFSET, RECORD
from sd_profile import PATH
from sd_reopen import STATUS
from thermal_board_test import ROOM, TIM4, ThermalBoard, link, pwm
import thermal_provider_fatal as fatal

DATA = fatal.TRIGGER+MOVE+b"M106 S45\nM114\n"
SERIAL = ((b"M23 PRINT.GCO\n", b"M24\n"), (b"M32 PRINT.GCO\n",))
HEIGHT = b"M206 T3 P153 X15.5\n"
REPORT = b"M105\nok 0\r\n"
HOT = b"T:25.00 /200 B:25.00 /65 B@:255 @:255\r\n"


def stop(sections, entries, panel, vol, name, commands):
	with ExitStack() as stack:
		# The path is provided before the initial boot. No byte of
		# EEPROM, RAM or storage is inserted between stop and reset.
		chip = bytearray(2048)
		chip[0x474:0x494] = name.ljust(32, b"\0")
		b = fatal.NoLift(sections, entries, bytes(chip), False)
		b.connect(stack, panel, vol, vol.blocks, False)
		b.start(0x5c)
		for cmd in (b"M114\n", HEIGHT, b"G1 Z0.5 F600\n", b"M104 S200\n", b"M140 S65\n"):
			send([b], cmd)
		for _ in range(2):
			ThermalBoard.elapsed(b, ROOM, ROOM)
		for cmd in commands:
			send([b], cmd)
		running([b], 1, 1, 1)
		b.watch()
		foreground([b], "fatal after saving position")
		require(b.steps == ["fatal", "clear_heater_targets", "file_close", "wait_motion", "stop_machine"])
		require(b.uart[-1] == fatal.COLD+fatal.REPLY)
		require(fatal.heater_state(b.m) == fatal.CLEARED and b.m.read(fatal.MESSAGE))
		require(not b.m.read(FILE) and not b.m.read(LOCKS))
		running([b], 0, 0, 0)
		fatal.recovery(b, vol, True)
		require(b.eeprom[0x474:0x494] == chip[0x474:0x494] and b.eeprom[0x44c] == 0)
		b.check()
		return bytes(b.eeprom), dict(b.disk.blocks)


def inactive(b, name, opened):
	m = b.m
	require(not m.read(fatal.MESSAGE) and not m.read(FILE+ACTIVE, 1) and not m.read(PRINT+5, 1))
	require(m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8)
	require(m.read(RECORD+0x1f, 1) == 65 and m.read(RECORD+0x20, 2) == 200)
	require(b.eeprom[0x474:0x494] == name.ljust(32, b"\0"))
	require(not b.visits["q5_dispatch_g"] and not b.visits["q5_clear_heater_targets"])
	require(not b.visits["q5_relative_move"] and not m.read(link.motor.COUNT))
	require(link.pulses(m.events) == (0, 0, 0, 0))
	# The mapped loader restores the saved Z coordinate on both links.
	require(m.read(fatal.CURRENT+8) == fatal.bits(0.5))
	if opened:
		require(m.read(PAGE, 1) == 6 and m.read(STATUS, 1) == 4)
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(POSITION) == m.read(FILE+OFFSET) == 8)
		require(b.seeks == [(0, 0, 0, 0, 0), (8, 8+len(MOVE), 8, 0, 1)])
	else:
		require(m.read(PAGE, 1) == 21 and m.read(DIALOG, 1) == 2 and not m.read(STATUS, 1))
		require(not m.read(FILE) and not m.read(LOCKS) and not b.seeks)
	require(not b.answers and b.visits["q5_resume_position"] == b.visits["q5_resume_print"] == int(opened))


def control(b, name, opened, report):
	m = b.m
	inactive(b, name, opened)
	require(fatal.heater_state(m) == ((*fatal.ACTIVE_HEAT[:2], 0) if opened else fatal.CLEARED))
	require(not m.read(pwm.LATCH, 2) and not b.visits["q5_dispatch_command"])
	require(not any(e[0] == "write" and e[1] == p and e[3] & bit
		for p, bit in pwm.PORTS[:2] for e in m.events))
	# For M32 do not send even M105 until all three sensor passes finish.
	if report:
		send([b], b"M105\n")
		require(b.uart[-1] == REPORT+(b"T:0.00 /200 B:0.00 /65 " if opened else b"T:0.00 /0 B:0.00 /0 ")+b"B@:0 @:0\r\n")
		inactive(b, name, opened)
	for i in range(3):
		ThermalBoard.elapsed(b, ROOM, ROOM)
		inactive(b, name, opened)
		require(b.clock.count[TIM4] == 390*(i+1))
		require(fatal.heater_state(m) == (fatal.ACTIVE_HEAT if opened else fatal.CLEARED))
		require(m.read(pwm.LATCH, 2) == (0xffff if opened and i else 0))
		edges = [e for e in m.events if e[0] == "write"
			and any(e[1] == p and e[3] & bit for p, bit in pwm.PORTS[:2])]
		pair = [("write", p, 4, bit) for p, bit in pwm.PORTS[:2]]
		require(edges == (pair*(0, 2, 1)[i] if opened else []), i, edges)
		require(b.visits["q5_dispatch_command"] == int(report))
	send([b], b"M105\n")
	require(b.uart[-1] == REPORT+(HOT if opened else fatal.COLD))
	inactive(b, name, opened)
	require(b.visits["q5_dispatch_command"] == b.visits["q5_dispatch_m"] == 1+int(report))


def restart(sections, entries, panel, vol, name, chip, blocks, confirm, report):
	with ExitStack() as stack:
		b = Recovery(sections, entries, chip, False)
		b.connect(stack, panel, vol, dict(blocks), False)
		b.start(0x5c)
		paths = (PATH, *NAMES) if confirm else (PATH, *NAMES, name)
		require(b.opens == [(p, 1) for p in paths], b.opens)
		require((b"file.open failed" in b.uart[0]) == (not confirm and not name))
		control(b, name, bool(name) and not confirm, report)
		require(b.disk.blocks == blocks and not any(w for w, *_ in b.disk.transfers))
		b.check()


def exercise(sections, entries, *, confirm, data=DATA):
	panel = ControlPanel(sections, entries)
	heated = 0
	for clusters in (1024, 5000, 70000):
		for commands in SERIAL:
			for name in (b"", JOB):
				vol = card(data, clusters=clusters)
				chip, blocks = stop(sections, entries, panel, vol, name, commands)
				restart(sections, entries, panel, vol, name, chip, blocks, confirm, commands == SERIAL[0])
				heated += bool(name) and not confirm
	count = 3*len(SERIAL)*2
	return dict(fatal=count, restarted=count, heated=heated, cold=count-heated)


def verify(sections, entries, directory=None):
	return exercise(sections, entries, confirm=False)
