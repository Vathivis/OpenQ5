"""Check the first autotune duty and TIM4 before an unavailable sensor read."""
from contextlib import contextmanager
from pathlib import Path

import unicorn as uc
from unicorn import arm_const as arm

from machine import FLASH, REGS, difference, require
from thermal_board_digital import retained
from thermal_board_display_interrupt import run_timers
from thermal_board_missing import absent_rows
from thermal_board_test import IRQS, ROOM, SYSTICK, TIM4, board, h, link, machines, periodic, pwm
from thermal_missing_sensor_test import HEATERS
from thermal_sensor_gaps import observe_unmapped
from thermal_sensor_test import ABSENT

REFERENCE = Path(__file__).with_name("thermal_tune_boundary.tsv")
CASES = ((0, 1), (1, 2), (2, 1), (2, 2))
SCHEDULE = ((256, False), (255, True), (256, True), (257, True))
ADC = (744, 12, ROOM)


def sets(m):
	return [e for e in m.events if any(e == ("write", port, 4, bit) for port, bit in pwm.PORTS[:2])]


def schedule(unit, count):
	m = unit.m
	m.events.clear()
	run_timers(unit, count, (744, ROOM))
	# Bring the scheduler to the next TIM4 event. Only that one IRQ
	# will run inside the reader call in the interrupted cases.
	while (base := unit.clock.first()) != TIM4:
		if base != SYSTICK:
			m.write(base+16, 1, 2)
		unit.interrupt(IRQS[base])
		unit.clock.advance(m, base)
	require(unit.clock.count[TIM4] == count and m.read(pwm.PHASE+1, 1) == count % 256)


def prepare(unit, count):
	m = unit.m
	schedule(unit, count)
	require(not m.read(periodic.DUE, 1) and not sets(m))
	require(not m.read(h.DUTY, 3) and not m.read(pwm.LATCH, 3))


@contextmanager
def conversion_stop(unit, channel, code):
	u, m = unit.u, unit.m
	heater = HEATERS[channel]
	read = unit.entries["q5_read_temperature"]
	with observe_unmapped(u) as hits:
		try:
			yield
		except AssertionError as error:
			cause = error.__cause__
			require(isinstance(cause, uc.UcError), error)
			pc = u.reg_read(arm.UC_ARM_REG_PC)
			if unit.original:
				offset = 0x30396 if code < 50 else 0x30428
				require(cause.errno == uc.UC_ERR_READ_UNMAPPED and pc == FLASH+offset)
				require(hits == [(offset, uc.UC_MEM_READ_UNMAPPED, 0, 2, 0)])
				require(u.reg_read(REGS[2]) == 0 and u.reg_read(REGS[6]) == heater)
				require(u.reg_read(REGS[4]) == code-(1 if code < 50 else 46))
			else:
				end = min(addr for addr in unit.entries.values() if addr > read)
				require(cause.errno == uc.UC_ERR_INSN_INVALID and not hits)
				require(read <= pc < end and m.read(pc, 2) >> 8 == 0xde)
		else:
			raise AssertionError("Missing sensor did not stop the reader")


def tune(unit, channel, tools, code, count, inject, limit):
	u, m = unit.u, unit.m
	slot = tools if channel == 2 else channel
	heater = HEATERS[channel]
	require(m.read(h.TABLE+4*slot) == heater and m.read(heater, 1) == slot)
	require(m.read(heater+1, 1) == code and m.read(heater+2, 1) == slot)
	require(m.read(heater+0x28, 1) == limit and m.read(pwm.FILTERED+2*slot, 2) == ADC[channel])
	request = limit << (8*slot)
	line = f"M303 S{60 if channel == 2 else 200} P{slot} R5 X1\n".encode()
	read = unit.entries["q5_read_temperature"]
	seen = []
	saved = (bytes(unit.eeprom), unit.calls["nv_write"])

	def before(cpu, pc, width, user):
		require(not seen and cpu.reg_read(REGS[0]) == heater)
		require(not cpu.reg_read(arm.UC_ARM_REG_PRIMASK))
		require(m.read(h.TUNE, 1) == slot and not m.read(heater+4, 12))
		require(m.read(h.DUTY, 3) == request and not m.read(pwm.LATCH, 3) and not sets(m))
		seen.append(board.fingerprint(unit))
		if inject:
			require(unit.clock.first() == TIM4)
			m.write(TIM4+16, 1, 2)
			unit.interrupt(IRQS[TIM4])
			unit.clock.advance(m, TIM4)
			require(cpu.reg_read(REGS[0]) == heater and not m.read(heater+4, 12))

	unit.at(read, before)
	with conversion_stop(unit, channel, code):
		unit.send(line)
	require(len(seen) == 1 and unit.clock.count[TIM4] == count+inject)
	require(board.output(m) == line+b"ok 0\r\nInfo:PID Autotune start\r\n")
	require(saved == (bytes(unit.eeprom), unit.calls["nv_write"]))
	require(m.read(heater+4, 2) == (4092-ADC[channel] if code < 50 else ADC[channel]))
	require(not m.read(heater+8) and not m.read(h.ERRORS, 1) and not m.read(periodic.DUE, 1))
	require(all(not m.read(record+12) for record in HEATERS))
	require(m.read(h.DUTY, 3) == request and link.pulses(m.events) == (0, 0, 0, 0))
	on = inject and count % 256 == 0 and channel != 1
	port, mask = pwm.PORTS[int(channel == 2)]
	require(sets(m) == ([("write", port, 4, mask)] if on else []))
	require(m.read(pwm.LATCH, 3) == (request if on else 0))
	return seen[0], on


def verify(sections, entries, raw=None, offsets=None, update=False):
	require(not update or raw is not None)
	if raw is not None:
		absent_rows(raw)
	rows = ["Sensor\tChannel\tTools\tTIM4\tIRQ\tAt reader (SHA-256)\tAt stop (SHA-256)"]
	initial = machines(sections, entries, raw, offsets, bytes(2048), False, 0x5c)
	image = bytes(initial[-1].eeprom)
	require(image[0x670:0x67c:4] == b"\1\1\1" and image[0x698:0x69d:4] == b"\1\1")
	pulses = 0
	for code in ABSENT:
		for channel, tools in CASES:
			types = tuple(code if i == channel else 1 for i in range(tools))
			saved = retained(image, types, code if channel == 2 else 1)
			# The single-tool seed has no saved second-tool PWM limit.
			limit = 0 if channel == 1 else 255
			for count, inject in SCHEDULE:
				units = machines(sections, entries, raw, offsets, saved, False, 0x5c)
				for unit in units:
					prepare(unit, count)
				board.compare(units, "before M303")
				results = [tune(unit, channel, tools, code, count, inject, limit) for unit in units]
				require(results[0] == results[-1])
				board.compare(units, "first missing conversion")
				digest, on = results[-1]
				pulses += on
				rows.append(f"{code}\t{channel}\t{tools}\t{count}\t{int(inject)}\t{digest}\t{board.fingerprint(units[-1])}")
	require(pulses == 18)
	if update:
		REFERENCE.write_text("\n".join(rows)+"\n", encoding="utf-8", newline="\n")
	else:
		expected = REFERENCE.read_text(encoding="utf-8").splitlines()
		if rows != expected:
			raise AssertionError("M303 boundary changed", difference(expected, rows))
	return dict(stops=len(rows)-1, set_writes=pulses, injections=72)


def self_test(sections, entries):
	return verify(sections, entries)
