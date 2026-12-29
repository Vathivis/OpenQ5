"""Exercise pin 89 through the actual USART3 receiver and foreground loop."""
from pathlib import Path
from typing import NamedTuple

import unicorn as uc
from unicorn import arm_const as arm

from machine import FLASH, REGS, SRAM, difference, require
from thermal_board_test import board, machines
from thermal_pin_commands import CLEAR, CLOCK, INPUT, READ, SET
from thermal_sensor_gaps import observe_unmapped

REFERENCE = Path(__file__).with_name("thermal_pin_serial.tsv")
ILLEGAL = b"Error:Illegal S value for M42\r\n"
SENSITIVE = b"Error:Pin can not be set by M42, is in sensitive pins! \r\n"
FOLLOW = b"M105\n"
ARMING = ("q5_output_mode", "q5_pin_mode")


class Request(NamedTuple):
	line: bytes
	first: tuple
	invalid: tuple | None
	reply: bytes = b""
	wait: bool = False


def requests():
	yield Request(b"M42 P89", ("q5_output_mode", 89, 2), READ, b" to 89 is 0\r\n")
	for token, value in (("89", 0), ("89", 1), ("89", 2), ("89", 127), ("89", 128), ("89", 255),
			("+89", 1), ("089", 0), ("89.9", 2)):
		yield Request(f"M42 P{token} S{value}".encode(), ("q5_output_mode", 89, 1),
			SET if value == 1 else CLEAR, f"Set output: 89 to {value}\r\n".encode())
	for state in (0, 1):
		yield Request(f"M226 P89 S{state}".encode(), ("q5_pin_read", 89), READ, wait=bool(state))
	for x in (0, 1):
		for state in (0, 1, 89):
			yield Request(f"M226 P89 S{state} X{x}".encode(),
				("q5_pin_mode", state, 2*x), READ, wait=bool(state))
		# S selects the mode pin. P selects the actual input pin.
		yield Request(f"M226 P88 S89 X{x}".encode(), ("q5_pin_mode", 89, 2*x), None)


CONTROLS = (
	(b"M42 P-1", SENSITIVE), (b"M42 P70 S1", SENSITIVE),
	(b"M42 P88", b" to 88 is 1\r\n"), (b"M42 P88 S2", b"Set output: 88 to 2\r\n"),
	(b"M42 P89 S-1", ILLEGAL), (b"M42 P89 S256", ILLEGAL),
	(b"M42 P90", b" to 90 is 0\r\n"), (b"M42 P345 S1", b"Set output: 345 to 1\r\n"),
	(b"M226 P88 S1", b""), (b"M226 P90 S0", b""), (b"M226 P89", b""), (b"M226 S89 X1", b""),
)


def clock_value(m):
	# Snapshot the device bank without a second emulated bus access.
	base = 0x40000000
	return int.from_bytes(m.banks[base][CLOCK-base:CLOCK-base+4], "little")


def command(unit, request):
	m, u = unit.m, unit.u
	prefix = []
	reads = []
	rcc = clock_value(m)
	line = request.line+b"\n"+(FOLLOW if request.wait else b"")
	queue = unit.queue_serial(line)
	unit.respond()

	def record(cpu, address, size, key):
		if not prefix:
			args = tuple(cpu.reg_read(r) for r in REGS[:2 if key in ARMING else 1])
			require(request.first == (key, *args), request, key, args)
			prefix.extend((len(m.events), board.fingerprint(unit)))
		if key == "q5_pin_read":
			reads.append(cpu.reg_read(REGS[0]))
			if len(reads) == 3:
				cpu.emu_stop()

	for key in (*ARMING, "q5_pin_read"):
		unit.at(unit.entries[key], record, key)
	stopped = unit.original and request.invalid is not None
	with observe_unmapped(u) as hits:
		if stopped or request.wait:
			# Stop stock on its first unserved bus request. Stop the
			# guarded C poll on entry to the third attempted read.
			unit.paused = False
			try:
				u.emu_start(unit.resume, 0, **unit.limits)
			except uc.UcError as error:
				require(stopped and hits == [request.invalid], request, hits, error)
				require(error.errno == (uc.UC_ERR_READ_UNMAPPED if request.invalid == READ
					else uc.UC_ERR_WRITE_UNMAPPED))
				require(u.reg_read(arm.UC_ARM_REG_PC) == FLASH+request.invalid[0])
			else:
				require(not stopped and not hits and reads == [89]*3)
				require(u.reg_read(arm.UC_ARM_REG_PC) == unit.entries["q5_pin_read"])
			require(not unit.paused)
		else:
			unit.run_to_poll(unit.resume)
			unit.advance()
			require(not hits and unit.paused)
		require(prefix and (m.read(queue+96)-m.read(queue+100)) % 96 == (len(FOLLOW) if request.wait else 0))
		want = request.reply
		if stopped:
			# M42 writes its label and number before it tries to read.
			want = b" to 89" if request.invalid == READ and request.line.startswith(b"M42") else b""
		require(board.output(m) == line+b"ok 0\r\n"+want, request, board.output(m))
	if request.first[0] in ARMING and request.first[1] == 89:
		value = rcc | 0x20202020 if unit.original else rcc
		extra = [("read", CLOCK, 4, rcc), ("write", CLOCK, 4, value)] if unit.original else []
		require([e for e in m.events if len(e) == 4 and e[1] == CLOCK] == extra, request)
		require(clock_value(m) == value, request)
		require(m.events[prefix[0]:prefix[0]+len(extra)] == extra)
	if request.invalid is None:
		require(reads == [88] and ("read", INPUT, 4, 0x800) in m.events)
	return prefix


def mode_only(old, new, at):
	# A complete stock return with the extra clock read and write.
	require(old.m.events[:at]+old.m.events[at+2:] == new.m.events)
	require(old.eeprom == new.eeprom and old.calls == new.calls and old.stages == new.stages)
	require(old.interrupts == new.interrupts)
	require(old.u.mem_read(SRAM, board.GLOBALS_SIZE) == new.u.mem_read(SRAM, board.GLOBALS_SIZE))


def verify(sections, entries, raw=None, offsets=None, update=False):
	require(not update or raw is not None)
	rows = ["Request\tFirst pin entry (SHA-256)\tGuarded C or control (SHA-256)"]

	def fresh():
		units = machines(sections, entries, raw, offsets, bytes(2048), False, 0x5c)
		for unit in units:
			unit.m.write(INPUT, 0x800)
		return units

	for request in requests():
		units = fresh()
		starts = [command(unit, request) for unit in units]
		require(starts[0] == starts[-1], "Different entry state", request)
		if raw is not None and request.invalid is None:
			mode_only(*units, starts[0][0])
		rows.append(f"{request.line.decode()}\t{starts[-1][1]}\t{board.fingerprint(units[-1])}")
	for line, reply in CONTROLS:
		units = fresh()
		for unit in units:
			with observe_unmapped(unit.u) as hits:
				unit.send(line+b"\n")
				require(not hits and unit.uart[-1] == line+b"\nok 0\r\n"+reply, line, unit.uart[-1])
		board.compare(units, line)
		rows.append(f"{line.decode()}\t-\t{board.fingerprint(units[-1])}")
	if update:
		REFERENCE.write_text("\n".join(rows)+"\n", encoding="utf-8", newline="\n")
	else:
		expected = REFERENCE.read_text(encoding="utf-8").splitlines()
		if rows != expected:
			raise AssertionError("Serial pin trace changed", difference(expected, rows))
	return dict(controls=len(CONTROLS), stopped_stock=sum(r.invalid is not None for r in requests()) if raw else 0,
		mode_only=sum(r.invalid is None for r in requests()), guarded_waits=sum(r.wait for r in requests()))


def self_test(sections, entries):
	return verify(sections, entries)
