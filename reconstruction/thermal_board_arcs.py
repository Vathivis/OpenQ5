"""Check temperature gates, circular moves and tool retraction from reset."""
from pathlib import Path
from struct import unpack

from machine import require
from thermal_board_display_interrupt import FaultRecord
from thermal_board_profile import check_profile, profile, settings
from thermal_board_test import ROOM, bits, h, link, periodic

REFERENCE = Path(__file__).with_name("thermal_board_arcs.tsv")
STOPPED = (0, 0, 0, 0)
FLAG = h.TOOLS+0x98
E = link.line.PLANNED+12


def move(t, command, pulses, planned, reply=b""):
	out = t.send(command)
	require(out == reply, command, out)
	require(t.pulses() == pulses, command, t.pulses())
	require(t.m.read(E) == planned and not t.m.read(link.motor.COUNT))


def position(t, xy, e):
	line = f"X:{xy}.00 Y:{xy}.00 Z:0.000 E:{e}\r\n"
	out = t.send("M114")
	require(out == line.encode(), out)


def arcs(t, image):
	settings(t, image)
	m = t.m
	require(unpack("<7f", image[992:1020]) == (3, 13, 40, 0, 0, 0, 20))
	require(t.send("M355") == b"Info:No case lights\r\n")
	require(not t.send("M355 S1"))
	require(not t.send("M83"))
	require(not t.control(ROOM, ROOM))
	require(m.read(h.FIRST+8) == bits(25))
	move(t, "G2 X1 Y1 I1 J0 E0.1 F2400", (68, 18, 49, 0), 0)
	position(t, 1, "0.0000")
	move(t, "G3 X0 Y0 R1 E0.1 F2400", (68, 18, 49, 0), 0)
	require(m.read(periodic.DUE, 1))
	position(t, 0, "0.0000")
	require(not m.read(periodic.DUE, 1))

	# Cold retraction toggles the tool state with no pulses. A repeated
	# request leaves the state set and does not ask for a second move.
	for command, flag in (("G10", 1), ("G10", 1), ("G11", 0)):
		move(t, command, STOPPED, 0)
		require(m.read(FLAG, 1) == flag)
	require(t.unit.visits["q5_probe_move"] == 2)
	position(t, 0, "0.0000")

	require(not t.control(680, ROOM))
	require(m.read(h.FIRST+8) > bits(175))
	move(t, "G3 X1 Y1 I0 J1 E0.1 F2400", (68, 18, 49, 36), 36)
	position(t, 1, "0.0981")
	move(t, "G2 X0 Y0 R1 E0.1 F2400", (68, 18, 49, 36), 72)
	require(m.read(periodic.DUE, 1))
	position(t, 0, "0.1962")
	# The linear check has already updated the requested XY coordinates
	# when the radius calculation rejects the impossible chord.
	move(t, "G2 X1 Y1 R0.1 F2400", STOPPED, 72, b"Error:Invalid arc\r\n")
	position(t, 1, "0.1962")
	require(not t.unit.writes)
	visits = t.unit.visits
	require(visits["q5_arc_move"] == 5 and visits["q5_arc_segments"] == 4)


def retract(t, image):
	settings(t, image)
	m = t.m
	require(not t.send("M83"))
	report = t.send("M360")
	for option in (b"SupportG10G11:1", b"PrinterType:Delta", b"CaseLights:0",
			b"RetractionLength:3.00", b"RetractionZLift:0.00", b"MaxBedTemp:110.00"):
		require(b"Config:"+option+b"\r\n" in report, option)
	require(not t.control(680, ROOM))
	require(t.send("M104 S175") == b"TargetExtr0:175\r\n")
	for command, target in (("M601 S1", -175), ("M601", 175)):
		require(not t.send(command) and m.read(h.FIRST+12) == bits(target))
		require(t.send("M105") == f"T:175.20 /{target} B:25.00 /0 B@:0 @:0\r\n".encode())

	# A complete retraction uses the saved 3 mm rather than the 0.1 mm
	# in the auto-retract commands. Logical E returns to the saved value.
	for command, flag in (("G10", 1), ("G11", 0)):
		move(t, command, (0, 0, 0, 1101), 0)
		require(m.read(FLAG, 1) == flag)
		position(t, 0, "0.0000")
	require(t.send("M206 T3 P1004 X0.125").startswith(b"Transformation matrix:"))
	require(unpack("<f", t.unit.eeprom[1004:1008]) == (0.125,))
	require(t.send("M209 S1") == b"Autoretract:1\r\n")
	for command, flag in (("G1 E-0.1", 1), ("G1 E0.1", 0)):
		move(t, command, (10, 10, 10, 1101), 0)
		require(m.read(FLAG, 1) == flag)
	require(t.send("M209 S0") == b"Autoretract:0\r\n")
	move(t, "G2 X1 Y1 R0.1 F2400", STOPPED, 0, b"Error:Invalid arc\r\n")
	position(t, 1, "0.0000")
	# M401 recomputes the position from the planner before saving.
	move(t, "M401", STOPPED, 0)
	position(t, 0, "0.0000")
	move(t, "G1 X1 Y1 F2400", (68, 18, 49, 0), 0)
	move(t, "M402", (68, 18, 49, 0), 0)
	position(t, 0, "0.0000")
	visits = t.unit.visits
	require(visits["q5_firmware_retract"] == 4 and visits["q5_relative_move"] == 2)
	require(visits["q5_suspend_extruders"] == visits["q5_wait_hotends"] == 1)


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = FaultRecord(sections, entries, raw, offsets)
	image = profile(record)
	for test in (arcs, retract):
		with record.connected(0, test.__name__, image) as t:
			test(t, image)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
