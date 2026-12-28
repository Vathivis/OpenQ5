"""Follow the two parsed M commands that supply pin numbers to the partial entries."""
from itertools import product

import unicorn as uc
from unicorn import arm_const as arm

import dispatch_m_test as dispatch
from machine import DATA, EXIT, FLASH, REGS, SRAM, require
from thermal_pin_gaps import CLOCK, INPUTS, MODES, OUTPUTS, PORTS
from thermal_sensor_gaps import observe_unmapped, returned, start

GPIO = (*INPUTS, *MODES, *OUTPUTS, "q5_write_pwm")
SERVICES = tuple(k for k in dispatch.SERVICES if "q5_"+k not in GPIO)
APB = 0x57180000
INPUT = PORTS+0x408
X = 8
S, P = dispatch.S, dispatch.P
READ = (0x2ab1a, uc.UC_MEM_READ_UNMAPPED, 8, 4, 0)
SET = (0x38252, uc.UC_MEM_WRITE_UNMAPPED, 16, 4, 0)
CLEAR = (0x38256, uc.UC_MEM_WRITE_UNMAPPED, 20, 4, 0)


def initialize(pair):
	dispatch.setup(pair)
	pair.write(CLOCK, APB)
	pair.write(INPUT, 0x800)
	pair.write(0x200026dc, 8)
	pair.write(0x20002854, 72000000)


def packets(m):
	return b"".join(event[1] for event in m.events if event[0] == "packet")


def supported(pair):
	# A complete byte range including protected and out-of-range pins.
	# Skip the separate mismatching case before either mode call.
	for pin in (-1, *range(89), *range(90, 256), 256, 345, 0x7fffffff):
		initialize(pair)
		for value in (None, -1, 0, 1, 2, 127, 128, 255, 256):
			dispatch.run(pair, 42, P | (S if value is not None else 0), s=value or 0, p=pin)
			if pin >= 90:
				require(all(event[0] == "packet" for event in pair.original.events))
	# Both endpoints of the real PB11 input and two signs of S. Use X
	# to check the independent mode request and the missing-X branch.
	for pin, state, x in product((70, 71, 87, 88, 90, 345), (0, 1, -1), (None, 0.0, -0.0, 1.0, float("nan"))):
		if pin >= 90 and state:
			continue
		initialize(pair)
		pair.write(INPUT, 0xc00 if state else 0)
		dispatch.run(pair, 226, S | P | (X if x is not None else 0), s=state, p=pin,
			x=x if x is not None else 0)


def completed_call(pair, accesses, name, args, expected, *, until_read=0, masked=0):
	"""Stop on each actual failure. Resume with a clearly simulated bus response."""
	for m in pair.machines:
		u = m.cpu
		original = m is pair.original
		pc = FLASH+pair.offsets[name] if original else pair.entries[name]
		start(m, args, masked)
		seen = []
		hits = []

		def poll(cpu, site, size, user):
			hits.append(cpu.reg_read(REGS[0]))
			if len(hits) == until_read:
				cpu.emu_stop()

		if until_read:
			at = FLASH+0xf3e2 if original else pair.entries["q5_pin_read"]
			hook = u.hook_add(uc.UC_HOOK_CODE, poll, None, at, at)
			u.ctl_flush_tb()
		try:
			while True:
				try:
					u.emu_start(pc | 1, EXIT, count=300000)
					break
				except uc.UcError as error:
					require(original and len(seen) < len(expected), name, error, accesses)
					request = expected[len(seen)]
					require(accesses == [request] and u.reg_read(arm.UC_ARM_REG_PC) == FLASH+request[0])
					seen.extend(accesses)
					accesses.clear()
					if request == READ:
						require(error.errno == uc.UC_ERR_READ_UNMAPPED)
						u.reg_write(REGS[0], 0xffffffff)
					else:
						require(error.errno == uc.UC_ERR_WRITE_UNMAPPED)
					pc = FLASH+request[0]+2
			require(seen == (expected if original else []) and not accesses)
			if until_read:
				require(hits == [89]*until_read and u.reg_read(arm.UC_ARM_REG_PC) == at)
				require(u.reg_read(arm.UC_ARM_REG_PRIMASK) == masked)
			else:
				returned(u, masked)
		finally:
			if until_read:
				u.hook_del(hook)
				u.ctl_flush_tb()
	require(pair.original.cpu.mem_read(SRAM, DATA) == pair.rewrite.cpu.mem_read(SRAM, DATA))


def m42(pair, accesses):
	for value in (None, 0, 1, 2, 127, 128, 254, 255):
		initialize(pair)
		dispatch.command(pair, 42, P | (S if value is not None else 0), s=value or 0, p=89)
		expected = READ if value is None else SET if value == 1 else CLEAR
		completed_call(pair, accesses, "q5_dispatch_m", (dispatch.SLOT,), [expected], masked=(value or 0) & 1)
		text = b" to 89 is 0\n" if value is None else f"Set output: 89 to {value}\n".encode()
		require(packets(pair.rewrite) == text)
		require(pair.original.events == [("read", CLOCK, 4, APB), ("write", CLOCK, 4, APB | 0x20202020),
			*pair.rewrite.events])
		require(all(event[0] == "packet" for event in pair.rewrite.events))
	for value in (-1, 256):
		initialize(pair)
		dispatch.run(pair, 42, S | P, p=89, s=value)
		require(b"Illegal S value" in packets(pair.original))
		require(all(event[0] == "packet" for event in pair.original.events))


def m226(pair, accesses):
	for x, state in product((None, 0.0, -0.0, 1.0, -1.0), (0, 1, 89)):
		initialize(pair)
		fields = S | P | (X if x is not None else 0)
		dispatch.command(pair, 226, fields, s=state, p=89, x=x if x is not None else 0)
		# A zero return satisfies S0. A nonzero request returns to the
		# poll loop. Observe the third call without completing it.
		completed_call(pair, accesses, "q5_dispatch_m", (dispatch.SLOT,), [READ]*(2 if state else 1),
			until_read=3 if state else 0)
		extra = []
		if x is not None and state == 89:
			extra = [("read", CLOCK, 4, APB), ("write", CLOCK, 4, APB | 0x20202020)]
		require(pair.original.events == extra+pair.rewrite.events)
		if x is not None and state in (0, 1):
			require(pair.rewrite.events[0] == ("read", CLOCK, 4, APB))
			# Pin selection for mode is S (PA10 or PA9), not P (89).
			control = ("write", PORTS+4, 4, (4 if x == 0 else 8) << (4*(2-state)))
			require(control in pair.rewrite.events)
	# With P88 available, S89 still requests mode on the missing pin.
	for x in (0.0, 1.0):
		initialize(pair)
		dispatch.command(pair, 226, S | P | X, s=89, p=88, x=x)
		completed_call(pair, accesses, "q5_dispatch_m", (dispatch.SLOT,), [])
		require(pair.original.events == [("read", CLOCK, 4, APB), ("write", CLOCK, 4, APB | 0x20202020),
			*pair.rewrite.events])
		require(("read", INPUT, 4, 0x800) in pair.rewrite.events)


def verify(pair):
	with pair.intercept(*SERVICES), observe_unmapped(pair.original.cpu) as accesses:
		m42(pair, accesses)
		m226(pair, accesses)
		supported(pair)
		require(not accesses)
	pair.reset()
	return dict(m42=8, m226=17, loop_stops=10)
