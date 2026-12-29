"""Check a later missing channel during the first periodic heater pass."""
from pathlib import Path

from unicorn import arm_const as arm

from machine import REGS, difference, require
from thermal_board_digital import retained
from thermal_board_test import IRQS, TIM4, bits, board, h, link, machines, periodic, pwm
from thermal_tune_boundary import ABSENT, ADC, CASES, HEATERS, conversion_stop, schedule, sets

REFERENCE = Path(__file__).with_name("thermal_control_boundary.tsv")
SCHEDULE = ((390, True), (512, False), (512, True))


def first_service(unit, channel, tools, code, count, inject):
	m = unit.m
	seen = []
	heater = HEATERS[channel]
	ids = [*range(tools), 2]
	slot = ids.index(channel)
	require(m.read(h.TABLE+4*slot) == heater and m.read(heater+1, 1) == code)
	require(m.read(heater+2, 1) == slot and m.read(pwm.FILTERED+2*slot, 2) == ADC[channel])
	require(m.read(h.FIRST+12) == bits(200) and m.read(h.BED+12) == bits(65))
	require(m.read(periodic.DUE, 1) and not m.read(h.DUTY, len(ids)) and not sets(m))
	before = bytes(unit.eeprom), unit.calls["nv_write"]

	def reached(cpu, pc, width, user):
		index = len(seen)
		require(index <= slot and cpu.reg_read(REGS[0]) == HEATERS[ids[index]])
		require(not cpu.reg_read(arm.UC_ARM_REG_PRIMASK) and not m.read(periodic.DUE, 1))
		require(m.read(h.DUTY, len(ids)) == (255 if index else 0))
		require(not m.read(pwm.LATCH, len(ids)) and not sets(m))
		seen.append(board.fingerprint(unit))
		if index == slot and inject:
			require(unit.clock.first() == TIM4)
			m.write(TIM4+16, 1, 2)
			unit.interrupt(IRQS[TIM4])
			unit.clock.advance(m, TIM4)

	unit.at(unit.entries["q5_read_temperature"], reached)
	unit.respond()
	with conversion_stop(unit, channel, code):
		unit.run_to_poll(unit.resume)
	require(len(seen) == slot+1 and not board.output(m))
	require(before == (bytes(unit.eeprom), unit.calls["nv_write"]))
	require(unit.clock.count[TIM4] == count+inject and not m.read(periodic.DUE, 1))
	require(m.read(heater+4, 2) == (4092-ADC[channel] if code < 50 else ADC[channel]))
	require(not m.read(heater+8) and m.read(h.FIRST+8) == (bits(170) if slot else 0))
	require(m.read(h.FIRST+12) == bits(200) and m.read(h.BED+12) == bits(65))
	require(m.read(h.DUTY, len(ids)) == (255 if slot else 0))
	require(link.pulses(m.events) == (0, 0, 0, 0))
	on = bool(slot and inject and count % 256 == 0)
	port, bit = pwm.PORTS[0]
	require(sets(m) == ([("write", port, 4, bit)] if on else []))
	require(m.read(pwm.LATCH, len(ids)) == (255 if on else 0))
	return seen, on


def verify(sections, entries, raw=None, offsets=None, update=False):
	require(not update or raw is not None)
	rows = ["Sensor\tChannel\tTools\tTIM4\tIRQ\tAt missing entry (SHA-256)\tAt stop (SHA-256)"]
	initial = machines(sections, entries, raw, offsets, bytes(2048), False, 0x5c)
	image = bytes(initial[-1].eeprom)
	pulses = 0
	for code in ABSENT:
		for channel, tools in CASES:
			types = tuple(code if i == channel else 1 for i in range(tools))
			saved = retained(image, types, code if channel == 2 else 1)
			for count, inject in SCHEDULE:
				units = machines(sections, entries, raw, offsets, saved, False, 0x5c)
				for line in (b"M104 S200\n", b"M140 S65\n"):
					for unit in units:
						unit.send(line)
					board.compare(units, line)
				for unit in units:
					schedule(unit, count)
				board.compare(units, "pending control request")
				outcomes = [first_service(unit, channel, tools, code, count, inject) for unit in units]
				require(outcomes[0] == outcomes[-1])
				board.compare(units, "missing conversion")
				states, on = outcomes[-1]
				pulses += on
				rows.append(f"{code}\t{channel}\t{tools}\t{count}\t{int(inject)}\t{states[-1]}\t{board.fingerprint(units[-1])}")
	require(pulses == 18)
	if update:
		REFERENCE.write_text("\n".join(rows)+"\n", encoding="utf-8", newline="\n")
	else:
		expected = REFERENCE.read_text(encoding="utf-8").splitlines()
		if rows != expected:
			raise AssertionError("Periodic stop changed", difference(expected, rows))
	return dict(stops=len(rows)-1, set_writes=pulses, injections=48)


def self_test(sections, entries):
	return verify(sections, entries)
