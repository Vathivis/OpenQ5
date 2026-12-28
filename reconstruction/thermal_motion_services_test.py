"""Exercise timer IRQs and the real USART3 receiver during a motion wait."""
from collections import deque
from itertools import product
from struct import pack

from unicorn import arm_const as arm

from machine import DATA, EXIT, FLASH, REGS, SRAM, require
from receiver import LAST, LENGTH, NUMBER, PENDING, RESENDS, SLOT, TEXT, TIME, TICKS
from uart import CONSOLE, USART3
import reports
import thermal_linked_motion_test as link
import thermal_periodic_test as periodic
from thermal_remainder_test import bits

HOOKS = tuple(name for name in link.SERVICES if name not in ("receive_commands", "touch_map", "transfer_poll"))
QUEUE = 0x2000b9c4
WD = ("write", 0x40003000, 4, 0xaaaa)


def interrupt(pair, m, key):
	# A poll is the point at which the test schedules the interrupt.
	# Retain the peripheral and RAM effects, restoring foreground registers.
	u = m.cpu
	entry = FLASH+pair.offsets[key] if m is pair.original else pair.entries[key]
	require(u.reg_read(arm.UC_ARM_REG_PRIMASK) == 0)
	state = u.context_save()
	regs = [u.reg_read(r) for r in REGS[4:12]]
	try:
		sp = (u.reg_read(arm.UC_ARM_REG_SP)-32) & ~7
		require(sp >= SRAM+DATA)
		u.reg_write(arm.UC_ARM_REG_SP, sp)
		u.reg_write(arm.UC_ARM_REG_LR, EXIT | 1)
		u.emu_start(entry | 1, EXIT, count=200000)
		require(u.reg_read(arm.UC_ARM_REG_PC) == EXIT and u.reg_read(arm.UC_ARM_REG_SP) == sp)
		require([u.reg_read(r) for r in REGS[4:12]] == regs)
		require(u.reg_read(arm.UC_ARM_REG_PRIMASK) == 0)
	finally:
		u.context_restore(state)


def fixture(pair, data, geom=3, head=7, start=91, now=995, e=40, adc=None, pause=0, busy=0):
	counts = link.install(pair, geom, head=head, sample=adc is not None)
	if adc is not None:
		h = link.heaters
		pair.write(h.DERIVED+0x14, 2, 1)
		pair.write(h.FIRST+1, 1, 1)
		pair.write(h.BED+1, 1, 1)
		pair.write(h.ERRORS, 10, 1)
		pair.write(link.pwm.TICKS, 326)
		pair.write(link.pwm.SAMPLES, pack("<4H", adc, 13, 3800, 27))
	pair.call("serial_init")
	require(pair.original.read(CONSOLE+16) == QUEUE)
	pair.write(QUEUE+96, pack("<II", start, start))
	pair.write(USART3, 0x80, 2)
	pair.write(USART3+12, 32, 2)
	# Ready SPI2. Reads after the zero transmit word yield a released panel.
	pair.write(0x40003808, 3, 2)
	pair.write(0x20002798, pack("<4i", 200, 4000, 200, 4000))
	pair.write(TICKS, now)
	pair.write(TIME, now)
	pair.write(LAST, 0)
	pair.write(NUMBER, 1234)
	pair.write(RESENDS, 255, 1)
	pair.write(periodic.BUSY, pack("<II", now, busy))
	cycle = pair.original.handlers["q5_receive_commands"]
	for m in pair.machines:
		m.handlers.pop("q5_receive_commands")

	def pump(m, *_):
		# Queue one character after each pass through the receiver.
		i = counts[m]-pause
		interrupt(pair, m, "q5_systick_irq")
		if 0 <= i < len(data):
			# Model incoming register reads separately from UART writes.
			m.inputs[USART3] = deque((0, 0, 0, 32))
			m.inputs[USART3+4] = deque((data[i],))
			interrupt(pair, m, "q5_usart3_irq")
			require(not m.inputs.pop(USART3) and not m.inputs.pop(USART3+4))
			m.write(USART3, 0x80, 2)
		cycle(m)
		return 1

	pair.mock("gui_pump", pump)
	pair.call("probe_move", 0, 0, 0, e, bits(25), 1, 0, 0, limit=20000000)
	m = pair.original
	require(counts[m] == counts[pair.rewrite])
	require(not m.read(link.motor.COUNT) and not m.read(link.motor.ACTIVE, 1))
	require(link.pulses(m.events) == (0, 0, 0, abs(e)))
	require(m.read(TICKS) == (now+counts[m]) & 0xffffffff)
	return counts[m], reports.output(m)


def command_ownership(pair):
	# A second complete input line must stay in the serial ring until
	# the foreground consumer releases the only command slot.
	for geom, head, now, first in product((0, 3), (0, 7), (995, 0xfffffff8),
			(b"G1 X-3.25 Y4\n", b"M117 heating;z\n", b"M112\n")):
		count, out = fixture(pair, first+b"M105\n", geom, head=head, now=now)
		m = pair.original
		require(count == 41 and m.events.count(WD) == count)
		require(out == b"ok 1234\r\n" and m.read(PENDING, 1) == 1)
		require(m.read(QUEUE+100) == (91+len(first)) % 96)
		require(m.read(QUEUE+96) == (91+len(first)+5) % 96)
		require(m.read(TIME) == (now+len(first)) & 0xffffffff)
		if first.startswith(b"G1"):
			require(m.read(SLOT+8, 2) == 1 and m.read(SLOT+12) == bits(-3.25))
			require(m.read(SLOT+16) == bits(4))
		elif first.startswith(b"M117"):
			require(m.read(TEXT, 1) and m.string(m.read(SLOT+84)) == b"heating")
		else:
			# The immediate callback returns. The command remains pending.
			require(m.read(SLOT+6, 2) == 112)
		require(pair.call("peek_command", results=1) == SLOT)
		pair.call("finish_command", SLOT)
		pair.call("receive_commands", limit=2000000)
		require(m.read(SLOT+6, 2) == 105 and m.read(PENDING, 1) == 1)
		require(not m.read(TEXT, 1) and m.read(QUEUE+96) == m.read(QUEUE+100))


def boundaries(pair):
	for geom, delay, final in product((0, 3), (0, 3), (0, 1)):
		steps = 4+delay+final
		count, out = fixture(pair, b"M105\n", geom, start=95, e=steps, pause=delay)
		m = pair.original
		require(count == steps+1 and m.read(PENDING, 1) == final)
		if final:
			require(out == b"ok 1234\r\n")
		else:
			# Last interrupt delivered the newline after the final poll.
			require(not out and m.read(LENGTH, 1) == 4)
			pair.call("receive_commands")
			require(m.read(SLOT+6, 2) == 105 and m.read(PENDING, 1) == 1)
	for geom, data in product((0, 3), (b"N3 M105\n", b"X4\n")):
		_, out = fixture(pair, data, geom)
		m = pair.original
		require(out == b"\r\nResend:1\r\nok\r\n")
		require(not m.read(PENDING, 1) and m.read(RESENDS, 1) == 14)
	for geom, steps in product((0, 3), (205, 206)):
		# Last byte at tick 0xfffffffd. The next 200 ticks span wrap.
		_, out = fixture(pair, b"G1 X-", geom, now=0xfffffff8, e=steps)
		m = pair.original
		if steps == 205:
			require(not out and m.read(LENGTH, 1) == 5 and m.read(TIME) == 0xfffffffd)
		else:
			require(out == b"\r\nResend:1\r\nok\r\n" and m.read(TIME) == 198)


def thermal_and_serial(pair):
	for geom, adc in product((0, 3), (None, 3900, 0)):
		count, out = fixture(pair, b"M105\nM117 blocked\n", geom, now=0xfffffffc, e=110, adc=adc, busy=30)
		m = pair.original
		require(count == 111 and m.events.count(WD) == count)
		require(out.startswith(b"ok 1234\r\n") and out.count(b"busy:processing") == 3)
		require(m.read(PENDING, 1) == 1 and m.read(SLOT+6, 2) == 105)
		require(m.read(QUEUE+100) == 0 and m.read(QUEUE+96) == 13)
		require(m.read(TIME) == 1 and m.read(periodic.REPORTS, 1) == (5 if adc is None else 4))
		require(any(e[0] == "read" and e[1] == 0x40003808 for e in m.events))
		require((b"Disabling all heaters" in out) == (adc == 0))
		require(m.read(link.heaters.DUTY, 2) == {None: 0x4747, 3900: 0xeded, 0: 0}[adc])


def verify(pair):
	with pair.intercept(*HOOKS):
		command_ownership(pair)
		boundaries(pair)
		thermal_and_serial(pair)
