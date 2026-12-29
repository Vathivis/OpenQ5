"""Reject missing pin descriptors before simulated serial requests reach a driver."""
from cold_job_test import TEMPERATURE
from cold_start import outputs_off, report
from machine import REGS, require
from simulated_stop_test import configured, off, powered
from thermal_board_test import ROOM, ThermalBoard, h, pwm
from thermal_pin_serial import ILLEGAL, SENSITIVE, requests

INVALID = {42: b"Error:M42 pin out of range\r\n", 226: b"Error:M226 pin out of range\r\n"}
SETUP = b"Error:M226 pin setup refused\r\n"


def verify(sections, entries):
	with configured(sections, entries) as b:
		ThermalBoard.elapsed(b, ROOM, ROOM)
		seen = []
		def observe(cpu, pc, width, name):
			seen.append((name, cpu.reg_read(REGS[0])))
			# Stop a regression at the driver entry, before an invalid
			# high wait can stall all subsequent serial commands.
			require(len(seen) <= 10 and seen[-1][1] < 89, seen)

		for name in ("pin_mode", "pin_read", "pin_write", "output_mode", "read_input", "write_output", "write_pwm"):
			b.at(entries["q5_"+name], observe, name)
		b.u.ctl_flush_tb()
		refused = []
		for req in requests():
			if req.line.startswith(b"M42 "):
				reason = INVALID[42]
			elif req.line.startswith(b"M226 P88 "):
				reason = SETUP
			else:
				reason = INVALID[226]
			refused.append((req.line, reason))
		refused.extend((
			(b"M42 P-1", INVALID[42]), (b"M42 P345 S1", INVALID[42]), (b"M42 P83 S256", ILLEGAL),
			(b"M42 P87 S256", SENSITIVE), (b"M226 P83 S2 X0", SETUP),
			(b"M42 P70 S1", SENSITIVE), (b"M42 P88 S1", SENSITIVE), (b"M42 P88", SENSITIVE),
			(b"M226 P-1 S1", INVALID[226]), (b"M226 P90 S0", INVALID[226]),
			(b"M226 P1 S0 X0", SETUP), (b"M226 P88 S1 X1", SETUP), (b"M226 P87 S2 X0", SETUP),
		))
		for line, reason in refused:
			report(b, line+b"\n", reason)
			require(not seen, line, seen)
		# A valid input still completes low. A mode request changes the
		# requested pin only. Plain waits never configure another pin.
		for line in (b"M226 P83 S0 X0\n", b"M226 P83 S0 X1\n", b"M226 P83 S0\n"):
			seen.clear()
			report(b, line, b"")
			require(seen == ([("pin_mode", 83)] if b"X" in line else [])+[("pin_read", 83)])
		seen.clear()
		report(b, b"M226 P87 S0\n", b"")
		require(seen == [("pin_read", 87)])
		seen.clear()
		report(b, b"M42 P83\n", b" to 83 is 0\r\n")
		require(seen == [(k, 83) for k in ("output_mode", "pin_mode", "read_input", "pin_read")])
		seen.clear()
		report(b, b"M42 P83 S0\n", b"Set output: 83 to 0\r\n")
		require(("write_output", 83) in seen and all(pin == 83 for _, pin in seen))
		seen.clear()
		report(b, b"M105\n", TEMPERATURE)
		require(not seen)
		outputs_off(b)
	return dict(refused=len(refused), valid=6, followup=1)


def reserved(sections, entries):
	# A read by M42 also changes pin mode. Even a zero PWM request
	# can replace the period and divider on a running timer.
	pins = (4, 5, 6, 7, 54, 55, 58, 59, 60, 61, 70, 71, 87, 88)
	with powered(sections, entries) as b:
		m = b.m
		bases = (0x40000000, 0x40000800, 0x40000c00)
		def state():
			return (m.read(0x40011000), m.read(0x40010c04),
				*(m.read(base+reg, 2) for base in bases for reg in (0, 0x28, 0x2c)))

		calls = []
		def observe(cpu, pc, width, name):
			calls.append((name, cpu.reg_read(REGS[0])))

		for name in ("pin_mode", "pin_read", "pin_write", "output_mode", "write_output", "write_pwm"):
			b.at(entries["q5_"+name], observe, name)
		b.u.ctl_flush_tb()
		before = state()
		require(before[3:5] == (1, 14400) and before[6:8] == (100, 208))
		for pin in pins:
			for request, reason in (("M42 P{}", SENSITIVE), ("M42 P{} S0", SENSITIVE),
					("M226 P{} S0 X0", SETUP), ("M226 P{} S0 X1", SETUP)):
				line = (request.format(pin)+"\n").encode()
				b.send(line)
				require(b.uart[-1] == line+b"ok 0\r\n"+reason, line, b.uart[-1])
				require(not calls, line, calls)
				require(state() == before and m.read(h.DUTY, 2) == m.read(pwm.LATCH, 2) == 0xffff)
				for event in m.events:
					if event[0] == "write":
						require(not any(base <= event[1] < base+0x50 for base in bases))
		# The stop itself must still reach the motor output driver.
		b.send(b"M112\n")
		require(("pin_write", 17) in calls)
		off(m)
	return dict(boots=1, pins=len(pins), refused=4*len(pins), stopped=1)
