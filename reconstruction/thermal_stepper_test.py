"""Check the real TIM2 interrupt, queue dispatch and protected reload writes."""
from itertools import product

from machine import require
import thermal_delta_test as queue
import thermal_endstop_test as ends
from thermal_step_pins_test import PENDING
from unicorn import UC_HOOK_MEM_WRITE, arm_const as arm

TIM2 = 0x40000000
TIMER, IDLE = 0x2000bab0, 0x20000cd4
SELECT = ends.DERIVED + 0x7e


def timer_state(pair, delta=0):
	pair.write(TIMER+4, TIM2)
	pair.write(TIMER+8, 0xffff, 2)
	pair.write(TIMER+12, 0xffff, 2)
	pair.write(SELECT, delta, 1)


def check_reload(m, interval):
	us = max(625, interval) // 50
	ticks = (us*72) & queue.MAX
	divider = (ticks // 65535 + 1) & 65535
	period = (((ticks + divider//2) & queue.MAX) // divider) & 65535 if divider else 0
	require(m.read(TIMER+8, 2) == divider and m.read(TIMER+12, 2) == period)
	require(m.events[-5:] == [
		("timer", TIMER+8, 2, divider, 1),
		("write", TIM2+0x28, 2, divider),
		("write", TIM2+0x14, 2, 0),
		("timer", TIMER+12, 2, period, 1),
		("write", TIM2+0x2c, 2, period)])
	require(m.cpu.reg_read(arm.UC_ARM_REG_PRIMASK) == 0)


def idle(pair):
	for masked, pending, wait in product((0, 1), (0, 1, 0xffff, 32767, 32768), (0, 1, 2, queue.MAX)):
		for interval in (0, 1, 599, 624, 625, 649, 650, 45499, 45500, 45550, 0x80000000,
				59652323*50, 59652324*50, queue.MAX):
			queue.setup(pair, count=0)
			timer_state(pair)
			pair.write(PENDING, pending, 2)
			pair.write(IDLE, wait)
			pair.write(queue.INTERVAL, interval)
			pair.call("stepper_timer", masked=masked)
			check_reload(pair.original, interval if pending else 10000)
			require(pair.original.read(IDLE) == (wait if pending else max(0, wait-1)))
			step = -1 if 0 < pending < 32768 else 1 if pending else 0
			require(pair.original.read(PENDING, 2) == ((pending+step) & 65535))


def irq(pair):
	for mask, enabled, pending in product((0, 1), (0, 1, 2, 3), (0, 1, 2, 3)):
		queue.setup(pair, count=0)
		timer_state(pair)
		pair.write(TIM2+0xc, enabled, 2)
		pair.write(TIM2+0x10, pending, 2)
		pair.call("tim2_irq", masked=mask)
		m = pair.original
		if enabled & pending & 1:
			check_reload(m, 10000)
			require(("write", TIM2+0x10, 2, 0xfffe) in m.events)
		else:
			require(m.read(TIMER+12, 2) == 65535 and len(m.events) == 2)
			require(m.cpu.reg_read(arm.UC_ARM_REG_PRIMASK) == mask)
	for delta, mode, head in product((0, 1, 2, 255), (0, 1, 3, 8), (0, 7)):
		move = queue.setup(pair, geometry=mode, head=head)
		timer_state(pair, delta)
		pair.call("init_tim2")
		for tick in range(10):
			pair.write(TIM2+0x10, 1, 2)
			pair.call("tim2_irq", masked=tick & 1)
			m = pair.original
			if not tick:
				require(m.read(queue.SEGMENT) == (move+0x7c if delta == 1 else 0))
			require(m.read(queue.COUNT) == (tick < 8))
			check_reload(m, 10000 if tick == 9 else m.read(queue.INTERVAL))
		require(m.read(queue.HEAD) == (head+1) % 8 and m.read(queue.ACTIVE, 1) == 0)


def verify(pair):
	hooks = []
	try:
		for m in pair.machines:
			def timer_write(cpu, kind, addr, size, value, machine):
				machine.events.append(("timer", addr, size, value, cpu.reg_read(arm.UC_ARM_REG_PRIMASK)))
			hooks.append((m, m.cpu.hook_add(UC_HOOK_MEM_WRITE, timer_write, m, TIMER+8, TIMER+13)))
			m.cpu.ctl_flush_tb()
		idle(pair)
		irq(pair)
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)
			m.cpu.ctl_flush_tb()
