# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise the DEV-05 TIM2 vector without hardware or actuator writes."""
import sys
from unittest.mock import patch

from unicorn import arm_const as arm

import controller_test as prev
from diagnostic_f103 import ORIGIN, check
from diagnostic_test import GPIOA, GPIOC, RCC, VTOR
from firmware_f103 import TIMED, images
from firmware_test import LOCKS, ROOM

IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-05"
TIM, RESET, APB1 = 0x40000000, RCC+0x10, RCC+0x1c
TICK, ISER, ICER, ICPR, IPR = 0xe000e018, 0xe000e100, 0xe000e180, 0xe000e280, 0xe000e41c
IRQ = 1 << 28
MASK = 0xffffff
ALLOWED = {0: (0, 4, 5), 12: (0, 2), 16: (0,), 20: (1,), 24: (0,), 32: (0,),
	40: (7,), 44: (65535,), 52: range(65536)}


class Timed(prev.Controller):
	enabled = running = False
	start_tick = interrupts = elapsed_timer = 0
	entered = False
	cost = 0

	def boot(self, name="A"):
		with patch.object(prev, "IDENTITY", IDENTITY), patch.object(prev, "CONTROL", TIMED):
			return super().boot(name)

	def write(self, u, access, addr, width, value, context):
		if addr == APB1 and value & 1:
			self.guard.check_idle()
			check(width == 4 and value == 0x44001 and not self.running)
			return
		if addr == RESET and value & 1:
			check(self.get(APB1) & 1 and not self.running and value == 1)
			self.u.mem_write(TIM, bytes(80))
		if addr == IPR:
			check(width == 1 and value == 0x40 and self.get(0xe000e427, 1) == 0x80)
			return
		if addr == ISER:
			check(width == 4 and value == IRQ and self.get(IPR, 1) == 0x40 and not self.enabled)
			self.enabled = True
			return
		if addr in (ICER, ICPR) and value == IRQ:
			check(width == 4)
			if addr == ICER:
				self.enabled = False
			return
		if TIM <= addr < TIM+0x400:
			check(self.get(APB1) & 1 and width == 4)
			check(addr-TIM in ALLOWED and value in ALLOWED[addr-TIM], "TIM2 write", hex(addr), value)
			if addr == TIM:
				self.running = bool(value & 1)
				if self.running:
					self.guard.check_idle()
					check(self.enabled and self.get(TIM+12) == 2 and self.get(TIM+20) == 1)
					check(self.get(TIM+40) == 7 and self.get(TIM+44) == 65535)
					check(not self.get(TIM+32) and 200 <= self.get(TIM+52) <= 30000)
					self.start_tick = self.get(TICK)
					self.elapsed_timer = self.interrupts = 0
			return
		super().write(u, access, addr, width, value, context)

	def read(self, u, access, addr, width, value, context):
		if TIM <= addr < TIM+0x400:
			check(self.get(APB1) & 1 and width == 4 and addr-TIM in (16, 32, 36))
			return
		if addr == TICK and self.entered:
			self.cost += 4
			self.put(TICK, (self.start_tick-self.elapsed_timer-self.cost) & MASK, 4)
			self.put(TIM+36, (self.elapsed_timer+self.cost) & 65535, 4)
			return
		super().read(u, access, addr, width, value, context)

	def fire(self, late=0, flags=2):
		check(self.enabled and self.running and self.get(TIM+12) == 2)
		ticks = (self.get(TIM+52)-self.elapsed_timer) & 65535
		check(0 < ticks <= 30000, "Missed compare", ticks)
		self.elapsed_timer += ticks+late
		self.put(TIM+16, flags, 4)
		self.put(TIM+36, self.elapsed_timer & 65535, 4)
		self.put(TICK, (self.start_tick-self.elapsed_timer) & MASK, 4)
		self.entered, self.cost = True, -4
		cpu = self.u
		handler = self.get(self.get(VTOR)+44*4)
		frame = cpu.context_save()
		sp = cpu.reg_read(arm.UC_ARM_REG_MSP)-32
		cpu.reg_write(arm.UC_ARM_REG_MSP, sp)
		cpu.reg_write(arm.UC_ARM_REG_LR, ORIGIN | 1)
		cpu.reg_write(arm.UC_ARM_REG_XPSR, 1 << 24)
		cpu.reg_write(arm.UC_ARM_REG_PRIMASK, 0)
		cpu.emu_start(handler, ORIGIN, count=2400)
		check(cpu.reg_read(arm.UC_ARM_REG_PC) == ORIGIN and cpu.reg_read(arm.UC_ARM_REG_MSP) == sp)
		cpu.context_restore(frame)
		self.entered = False
		self.interrupts += 1
		check(not self.get(TIM+16))
		self.guard.check_idle()

	def closed(self):
		check(not self.running and not self.enabled and not self.get(APB1) & 1)
		check(not self.get(TIM+32) and not self.get(TIM+12))
		check(not self.erase and not self.program)
		self.guard.check_idle()

	def schedule(self, action):
		self.expect("TIMING "+action, "TIMING ONLY QUEUED", "ok")
		check(not self.running)
		self.tick_us(100000)
		check(not self.running)
		self.tick_us(100000)
		check(self.running, "Timer did not start", self.command("TIMING?") if not self.running else "")
		check(self.enabled and not self.card.starts)


def examples(raw, names):
	from native_delta_test import geometry, Q5
	from native_feed_test import schedule
	d = geometry(Q5)
	b = Timed(raw, names).boot()
	for command in ("TIMING FAST G28", "TIMING", "TIMING G1 X10", "TIMING LIVE"):
		b.expect(command, "Error:Command disabled")
	for mode, target, rate in (("PATH", (1440, -400, 720), 1800), ("FAST", (0, 0, 4000), 12000)):
		b.schedule(mode)
		b.expect("TIMING PATH", "Error:Timing unavailable")
		b.expect("SIM DEMO", "Error:Timing busy")
		b.expect("M20", "Error:Timing busy")
		b.expect("!K", "ERR TIMING")
		b.expect("M105", ROOM)
		b.expect("STATUS", LOCKS, "ok")
		check(not b.card.starts)
		events = list(schedule(d, target, 0, rate))
		t, counts = 0, [0, 0, 0, 0]
		for index, (span, mask, _) in enumerate(events):
			t += span
			check(b.get(TIM+52) == t & 65535)
			for i in range(4):
				counts[i] += (mask >> i) & 1
			b.fire(index%24)
			if index%12 == 11:
				b.tick_us(0)
			if index == 125:
				b.interrupt(b"M115\nSTATUS\nM105\n")
				check(b.transact() == [IDENTITY, "ok", LOCKS, "ok", ROOM])
		b.tick_us(0)
		b.closed()
		rows = b.command("TIMING?")
		check(rows[0] == "TIMING ONLY "+mode+" / COMPLETE", rows)
		check(rows[1] == f"EVENTS {len(events)} IRQ {len(events)} US {t+index%24+8} LATE 23 ISR 8", rows)
		check(rows[2] == "MODEL STEPS XYZE "+" ".join(map(str, counts)), rows)
		check(rows[3].endswith(" FAULT 0") and rows[4:] == ["ok"])
		check(b.interrupts == len(events) and b.stack_sample() < 8192)
		print("PASS TIM2", mode, len(events), "compares", t, "us", counts, rows[3], flush=True)
	b.idle()


def faults(raw, names):
	for failure in ("switch", "probe", "late", "wrap", "other irq", "no data", "stale", "serial",
			"adc", "cancel", "M112", "Q5ENTER", "prestart", "timeout", "settings"):
		b = Timed(raw, names).boot()
		if failure == "settings":
			b.bus.bytes[104] ^= 1
			b.expect("TIMING PATH", "TIMING ONLY QUEUED", "ok")
			check("EEPROM CHECKSUM" in b.command("TIMING?")[0])
		elif failure in ("prestart", "timeout"):
			b.expect("TIMING FAST", "TIMING ONLY QUEUED", "ok")
			check(not b.running)
			if failure == "prestart":
				b.expect("TIMING CANCEL", "ok")
				check("CANCELLED" in b.command("TIMING?")[0])
			else:
				b.tick_us(127000)
				check("DEADLINE" in b.command("TIMING?")[0])
		else:
			b.schedule("FAST" if failure == "no data" else "PATH")
			b.fire()
			if failure == "cancel":
				b.expect("TIMING CANCEL", "ok")
			elif failure == "M112":
				b.expect("M112", "Error:Stopped. Outputs locked.")
				b.expect("TIMING PATH", "Error:Stopped. Reset required.")
			elif failure == "Q5ENTER":
				check(b.command("Q5ENTER")[-1].startswith("OQ5/1 BOOT ") and b.get(VTOR) == ORIGIN)
			elif failure == "serial":
				b.interrupt(b"BAD\n", error=1)
				check(b.transact() == ["ERR LINE"])
			elif failure == "adc":
				b.sensors.inputs[11] = 4095
				b.tick_us(97000)
			else:
				if failure == "switch":
					b.put(GPIOC+8, b.get(GPIOC+8) | 16, 4)
				if failure == "probe":
					b.put(GPIOA+8, b.get(GPIOA+8) & ~(1 << 11), 4)
				if failure in ("no data", "stale"):
					if failure == "no data":
						# Let the foreground refill during acceleration. Stop
						# servicing it at full speed just after a fresh sample.
						for i in range(1800):
							b.fire()
							if i%10 == 9:
								b.tick_us(0)
								if i >= 800 and " SAMPLES 7 " in b.command("TIMING?")[3]:
									break
						check(b.running)
					for _ in range(256):
						if not b.running:
							break
						b.fire()
					check(not b.running)
				else:
					b.fire(51 if failure == "late" else 65536 if failure == "wrap" else 0,
						1 if failure == "other irq" else 2)
				b.tick_us(0)
			if failure not in ("M112", "Q5ENTER"):
				rows = b.command("TIMING?")
				check(not rows[0].endswith(("COMPLETE", "RUNNING", "READY")), failure, rows)
				if failure in ("switch", "probe", "late", "wrap", "other irq", "adc", "cancel"):
					check(rows[1].startswith("EVENTS 1 "), failure, rows)
				if failure in ("stale", "no data"):
					check(rows[3].endswith("FAULT "+("4" if failure == "stale" else "1")), failure, rows)
		b.closed()
		check(not b.card.starts)
	print("PASS TIM2 shutdown on 15 start, feedback, deadline, queue, USB and endstop failures", flush=True)


def temporary_profiles(raw, names):
	from native_survey_test import point
	from firmware_test import touch, DEFAULT
	b = Timed(raw, names).boot()
	for text in ("rim=89", "grid=14", "grid=13 grid=13", "grid=4", "grid=9 rim=88",
			"grid=8 ", "grid=9  rim=89", "grid=10 M24", "grid=13 rim=0", "grid=13 M104 S20"):
		b.expect("SIM PROFILE "+text, "Error:Invalid profile")
	check(not b.bus.starts and not b.card.starts)
	b.expect("SIM PROFILE grid=13 rim=89", prev.QUEUED, "ok")
	b.expect("SIM PROFILE grid=5", "Error:Simulation unavailable")
	b.expect("TIMING FAST", "Error:Timing unavailable")
	b.expect("M503", DEFAULT, "ok")
	r = prev.reach(b, 3, limit=11200)
	check(r == ["SIM ONLY GRID 13X13 RIM 89 / COMPLETE",
		"STATE 3 COMMANDS 2 TICKS 338120 MS 518969 CONTACTS 169 BYTES 8",
		"SIM STEPS XYZE 275068 268486 223010 0", "FAULT 0 DETAIL 0", "ok"], r)
	b.expect("M503", DEFAULT, "ok")
	check(not b.card.starts)
	b.idle()
	for lcd in (0x8552, 0x9341):
		b = Timed(raw, names, lcd).boot()
		prev.fixture(b, profile_text=b"grid=10")
		b.expect("M20", "Begin file list", "PLATE000.GCO", "End file list", "ok")
		touch(b, 60, 185)
		touch(b, 221, 182)
		for _ in range(4):
			touch(b, 290, 60)
		touch(b, 222, 120)
		for i in range(169):
			x, y, _ = point(13, 89, i)
			p = (123-int(y*72/7600))*320+84+int(x*72/7600)
			check(b.panel.screen[p] == (0x572f if i else 0xfe8a), i)
		TIMED.mkdir(parents=True, exist_ok=True)
		(TIMED/f"profile-{lcd:x}.png").write_bytes(b.panel.png())
		touch(b, 224, 182)
		check(b.summary()[0].startswith("SIM ONLY GRID 13X13 RIM 89 / "))
		b.expect("SIM CANCEL", "ok")
		b.expect("M503", "Q5 grid=10 rim=0 source=Q5.CFG", "ok")
		check(b.card.starts == 1)
		touch(b, 266, 12)
		touch(b, 60, 185)
		touch(b, 221, 182)
		for _ in range(6):
			touch(b, 178, 61)
		touch(b, 224, 182)
		check(b.summary()[0].startswith("SIM ONLY GRID 5X5 RIM 0 / "))
		b.expect("SIM CANCEL", "ok")
		b.expect("SIM GRID", prev.QUEUED, "ok")
		check(b.summary()[0].startswith("SIM ONLY G33 SURVEY / ") and b.card.starts == 2)
		b.expect("SIM CANCEL", "ok")
		b.idle()
	print("PASS temporary profile, 169 contacts, 10 rejections, both LCDs and unchanged SD profile", flush=True)


def verify(raw, slots, names, *, saved_heat=False):
	import firmware_test as board
	import firmware_settings_test as settings
	check(set(slots) == {"A", "B"})
	with patch.object(board, "IDENTITY", IDENTITY), patch.object(board, "OUT", TIMED), \
			patch.object(settings, "OUT", TIMED):
		board.common(raw, names)
	with patch.object(prev, "IDENTITY", IDENTITY), patch.object(prev, "CONTROL", TIMED):
		prev.demo(raw, names)
		prev.file_job(raw, names, saved_heat=saved_heat)
		prev.grid(raw, names)
		prev.rejected_files(raw, names)
		prev.faults(raw, names)
	examples(raw, names)
	faults(raw, names)
	temporary_profiles(raw, names)


if __name__ == "__main__":
	check(len(sys.argv) == 1)
	verify(*images(True, timed=True))
