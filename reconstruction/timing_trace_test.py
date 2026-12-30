# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Compare actual TIM2 acknowledgements with independent signed paths. No device I/O."""
from struct import unpack
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
from diagnostic_f103 import check
from diagnostic_test import GPIOC
from firmware_f103 import images, TARGETS
from native_arc_test import signed_circle_events
from native_delta_test import geometry, project, Q5
from native_feed_test import START, schedule
import reference_test as ref
from timing_test import MASK, TICK, TIM
from usb_f103 import unpack_slot


def trace(image, revision, slot, mode, *, age=0):
	raw, slots, names = image
	directory = TARGETS[revision][0]
	_, syms = unpack_slot((directory/(slot+".elf")).read_bytes(), slot)
	ack = syms["q5_clock_ack"] & ~1
	events = []
	samples, finish = [], []

	def at(u, pc, width, log):
		log.append((u.reg_read(UC_ARM_REG_R1), b.get(TICK)))

	def observe(u, pc, width, context):
		# At the ABI boundary the IRQ has recorded the mask. The queue
		# still owns that entry until the acknowledgement succeeds.
		c = u.reg_read(UC_ARM_REG_R0)
		state, compare, due, remaining, step, positive, count = unpack("<7I", u.mem_read(c, 28))
		check(state == 2 and compare == due & 65535 and remaining == 0)
		check(step == u.reg_read(UC_ARM_REG_R2) and u.reg_read(UC_ARM_REG_R3) == 0)
		check(count == len(events), count, len(events))
		events.append((due, step, positive))

	identity = f"FIRMWARE_NAME:OpenQ5 F103 DEV-{revision}"
	source = raw if slot == "A" else ref.slot_b(raw, slots["B"])
	with patch.object(ref, "IDENTITY", identity), patch.object(ref, "REFERENCE", directory):
		b = ref.ReferenceBoard(source, names, 0x8552)
		b.u.hook_add(UC_HOOK_CODE, observe, begin=ack, end=ack)
		for name, dest in (("q5_exec_sample", samples), ("q5_pulses_end", finish)):
			addr = syms[name] & ~1
			b.u.hook_add(UC_HOOK_CODE, at, user_data=dest, begin=addr, end=addr)
		b.boot(slot)
	b.schedule(mode)
	d = geometry(Q5)
	if mode == "ARC":
		target = START
		expected = signed_circle_events(d)
	else:
		target, rate = ((1440, -400, 720), 1800) if mode == "PATH" else ((0, 0, 4000), 12000)
		expected = schedule(d, target, 0, rate)
	due = 0
	for i, (span, mask, positive) in enumerate(expected):
		due += span
		check(b.get(TIM+52) == due & 65535)
		b.fire(i%24)
		check(len(events) == i+1 and events[i] == (due, mask, positive), i, events[-1:], (due, mask, positive))
		if i%12 == 11:
			b.tick_us(0)
	check(not b.running and not b.enabled and not finish)
	# The last event is acknowledged. Advance only the foreground.
	before = (samples[-1][1]-b.get(TICK)) & MASK
	delay = 1000*age-before if age else 0
	check(delay >= 0)
	b.tick_us(delay)
	b.closed()
	check(len(finish) == 1)
	if age:
		check(finish[0][0]-samples[-1][0] == age)
		check((samples[-1][1]-finish[0][1]) & MASK == age*1000)
	count, totals, net = len(events), [0]*4, [0]*4
	for _, step, positive in events:
		for j in range(4):
			if step & (1 << j):
				totals[j] += 1
				net[j] += 1 if positive & (1 << j) else -1
	check(net == [end-start for start, end in zip(project(d, START), project(d, target))]+[0], mode, net)
	check(count == {"PATH": 782, "FAST": 3200, "ARC": 1110}[mode] and b.interrupts == count)
	rows = b.command("TIMING?")
	status = "INTERRUPT" if age > 125 else "COMPLETE"
	check(rows[0] == "TIMING ONLY "+mode+" / "+status and rows[3].endswith(" FAULT 0"), rows)
	check(rows[1] == f"EVENTS {count} IRQ {count} US {due+(count-1)%24+8} LATE 23 ISR 8", rows)
	check(rows[2] == "MODEL STEPS XYZE "+" ".join(map(str, totals)) and rows[4:] == ["ok"], rows)
	check(not b.card.starts and not totals[3])
	b.idle()
	print("PASS TIM2", revision, slot, mode, count, "signed events, net", net, "compare wraps", due//65536,
		"age ms", finish[0][0]-samples[-1][0], status, flush=True)


def switch_at_ack(image, revision):
	raw, _, names = image
	directory = TARGETS[revision][0]
	_, syms = unpack_slot((directory/"A.elf").read_bytes(), "A")
	identity = f"FIRMWARE_NAME:OpenQ5 F103 DEV-{revision}"
	record = []

	# Change the input after the first input poll. The second poll
	# must prevent acknowledgement and close the timer permanently.
	def change(u, pc, width, context):
		if b.entered:
			b.put(GPIOC+8, b.get(GPIOC+8) | 16, 4)

	def ack(u, pc, width, context):
		c = u.reg_read(UC_ARM_REG_R0)
		q = b.get(c+40)
		record.append((u.reg_read(UC_ARM_REG_R2), u.reg_read(UC_ARM_REG_R3), q))

	with patch.object(ref, "IDENTITY", identity), patch.object(ref, "REFERENCE", directory):
		b = ref.ReferenceBoard(raw, names, 0x8552)
		for name, fn in (("q5_pulses_allow", change), ("q5_clock_ack", ack)):
			addr = syms[name] & ~1
			b.u.hook_add(UC_HOOK_CODE, fn, begin=addr, end=addr)
		b.boot()
	b.schedule("PATH")
	b.fire()
	check(not b.running and not b.enabled and len(record) == 1)
	mask, inputs, queue = record[0]
	# The controller counted X and Y. The tail stays at zero and the
	# first fault is Q5_PULSE_LIMIT, even after the host reads status.
	check(mask == 3 and inputs == 1)
	b.tick_us(0)
	b.closed()
	rows = b.command("TIMING?")
	check(rows[0] == "TIMING ONLY PATH / INTERRUPT" and rows[1].startswith("EVENTS 0 IRQ 1 "), rows)
	check(rows[2] == "MODEL STEPS XYZE 1 1 0 0" and rows[3].endswith(" FAULT 3"), rows)
	b.tick_us(40000)
	check(b.command("TIMING?") == rows and len(record) == 1 and not b.running)
	check(b.get(queue+8) == 0 and b.get(queue+12) == 3)
	b.idle()
	print("PASS TIM2", revision, "switch before ack, one recorded mask, no replay", flush=True)


def verify(image, revision):
	for slot in ("A", "B"):
		for mode in ("PATH", "FAST", "ARC"):
			trace(image, revision, slot, mode)
	for age in (125, 126):
		trace(image, revision, "B", "PATH", age=age)
	switch_at_ack(image, revision)


if __name__ == "__main__":
	for rev in (13, 14):
		verify(images(True, revision=rev), rev)
