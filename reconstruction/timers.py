"""Check timer divisors, register side effects, IRQ dispatch, masks and tick wraparound."""
from itertools import product
from random import Random

from machine import require
from unicorn import arm_const as arm


def verify(pair):
	with pair.intercept("pwm_and_adc", "systick_service", "stepper_timer"):
		check_timers(pair)


def check_timers(pair):
	rng = Random(0x2a700)
	pair.reset(rng.randbytes(65536))
	for service in ("stepper_timer", "pwm_and_adc", "systick_service"):
		pair.mock(service, lambda m, *args, name=service: m.events.append(("call", name)))

	base, state = 0x40012c00, 0x20000120
	for value in (0, 0xffff, 0x49aa, 0x9001):
		for name in ("enable", "main_output", "period_preload"):
			for enabled in (0, 1, 2):
				pair.write(base, value, 2)
				pair.write(base+0x44, value, 2)
				pair.call("timer_" + name, base, enabled)
		for index in range(1, 5):
			for mode in (0, 8, 1):
				pair.write(base+0x18, value, 2)
				pair.write(base+0x1c, value, 2)
				pair.call(f"timer_preload_{index}", base, mode)
		for mask in (0, 1, 4, 0x8000, 0xffff):
			pair.call("timer_prescaler", base, value, mask)
			for enabled in (0, 1):
				pair.write(base+0xc, value, 2)
				pair.call("timer_interrupt_enable", base, mask, enabled)
			pair.call("timer_interrupt_clear", base, mask)
	pair.write(state+4, base)
	hooks = [m.trace_writes(state, 16) for m in pair.machines]
	intervals = [0, 1, 2, 909, 910, 911, 1000, 1820, 1821, 65535, 1000000, 0x80000000,
		59651414, 59652323, 59652324, 0xffffffff]
	for us in intervals + [rng.randrange(500000) for _ in range(200)]:
		period = pair.call("timer_set_interval", state, us, results=1)
		require(period == pair.original.read(base+0x2c, 2))
		require(pair.original.read(state+8, 2) == pair.original.read(base+0x28, 2))
	for m, hook in zip(pair.machines, hooks):
		m.cpu.hook_del(hook)
	for enabled, status, mask in product((0, 1, 8, 0xffff), (0, 1, 8, 0xffff), (0, 1, 8, 9, 0xffffffff)):
		pair.write(base+0xc, enabled, 2)
		pair.write(base+0x10, status, 2)
		pair.call("timer_interrupt_pending", base, mask & 0xffff, results=1)
		pair.write(0x40010400, enabled)
		pair.write(0x40010414, status)
		pair.call("exti_pending", mask, results=1)
		pair.call("exti_clear", mask)
	for timer in range(2, 8):
		port = 0x40000000 + (timer-2)*0x400
		for enabled, status in product((0, 1, 0xfffe, 0xffff), repeat=2):
			pair.write(port+0xc, enabled, 2)
			pair.write(port+0x10, status, 2)
			pair.call(f"tim{timer}_irq")
			calls = [e[1] for e in pair.original.events if e[0] == "call"]
			expected = {2: ["stepper_timer"], 4: ["pwm_and_adc"]}
			require(calls == (expected.get(timer, []) if enabled & status & 1 else []))
	for handler, bit in (("1", 1), ("2", 2), ("3", 3), ("9_5", 5), ("15_10", 11)):
		mask = 1 << bit
		for enabled, pending in product((0, mask, 0xffff ^ mask, 0xffff), repeat=2):
			pair.write(0x40010400, enabled)
			pair.write(0x40010414, pending)
			pair.write(0x2000ce87, 0, 1)
			pair.write(0x2000ce58, 1234)
			pair.call(f"exti{handler}_irq", masked=1)
			require(pair.original.cpu.reg_read(arm.UC_ARM_REG_PRIMASK) == int(not (enabled & pending & mask)))
	for previous, now in product((0, 1, 0x7fffffff, 0xfffffffe, 0xffffffff), repeat=2):
		pair.call("tick_difference", now, previous, results=1)
		pair.write(0x2000ce74, now)
		pair.write(0x2000ce3c, previous)
		pair.call("systick_irq")
		require(pair.call("millis", results=1) == (now+1) & 0xffffffff)
		pair.call("tick_count", results=1)
	for masked in (0, 1):
		for skip in (0, 1, 2, 256, -1):
			pair.call("enter_critical", 0x20004320, skip, masked=masked)
			require(pair.original.cpu.reg_read(arm.UC_ARM_REG_PRIMASK) == (masked if skip else 1))
		pair.call("leave_critical", masked=masked)
		require(not pair.original.cpu.reg_read(arm.UC_ARM_REG_PRIMASK))
		pair.call("enable_interrupts", masked=masked)
		pair.call("watchdog_reload", masked=masked)
