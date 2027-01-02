# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise the locked 72 MHz HSE clock switch on both linked ARM slots."""
from contextlib import contextmanager
from unittest.mock import patch

from diagnostic_devices import ADC
from diagnostic_f103 import check
from diagnostic_gpio import RCC
from diagnostic_test import USART
import dma_board_test as dma
import fast_board_test as fast
from firmware_bench_test import COUNTER, RELOAD, WATCHDOG
from firmware_f103 import BUTTONS, FEED, FULL_SPEED, HEATED, HOTEND, LIVE, LONG_FEED, images
from relaxed_board_test import heartbeat, home
from rings_board_test import admission, report
import rings_route_test


IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-23"
CLOCK_REPORT = "CLOCK HSE PLL9 CFGR:1934858 BRR:78 TICKS:9"
FLASH, CFGR = fast.FLASH_ACR, fast.CFGR
AHB = RCC+0x14
BRR = USART+8
CR2 = ADC+8
HSION, HSIRDY = 1, 2
HSEON, HSERDY, HSEBYP = 1 << 16, 1 << 17, 1 << 18
PLLON, PLLRDY = 1 << 24, 1 << 25
PLL_CONFIG = (1 << 16) | (7 << 18)  # 8 MHz HSE x9
DIVIDERS = (6 << 8) | (2 << 14)  # APB1 /8, APB2 /1, ADC /6
SELECT_PLL, USING_PLL = 2, 8
FAST_CFGR = PLL_CONFIG | DIVIDERS | SELECT_PLL | USING_PLL


class Board(dma.Board):
	release_id = "dev-23"
	output = FULL_SPEED
	ticks_per_us = 9
	watch_clock_report = (CLOCK_REPORT,)

	def expected_brr(self):
		return 78 if self.fast else 69

	def clock_write(self, addr, width, value):
		if addr not in (FLASH, RCC, CFGR, BRR):
			return False
		self.guard.check_idle()
		check(not self.enabled and not self.directions and not self.dma.gated)
		if addr == FLASH:
			check(width == 4 and value == 18 and not self.fast)
			self.changes.append(("latency", value))
			return True
		if addr == BRR:
			check(width == 2 and self.fast and value == 78 and self.get(BRR, 2) == 69)
			check(self.get(CFGR) == FAST_CFGR and self.get(FLASH) & 31 == 18)
			self.changes.append(("baud", value))
			return False
		check(width == 4 and not self.fast)
		if addr == RCC:
			prior = self.get(RCC)
			check(value & (HSION | HSIRDY) == HSION | HSIRDY and not value & HSEBYP)
			if value & PLLON:
				check(not prior & PLLON and value & (HSEON | HSERDY) == HSEON | HSERDY)
				check(self.get(CFGR) in (PLL_CONFIG, PLL_CONFIG | DIVIDERS))
				self.changes.append(("pll", value))
			else:
				check(not self.get(CFGR) and not prior & PLLON)
				if value & HSEON and not prior & HSEON:
					self.changes.append(("hse", value))
			check(not (prior ^ value) & ~(HSEON | HSEBYP | PLLON), "Unexpected RCC oscillator change")
		else:
			check(self.get(FLASH) & 31 == 18 and not self.get(ADC+8))
			check(self.get(AHB) & 0x500 == 0x100, "Check SDIO and FSMC gates before clock change")
			check(self.get(RCC) & (HSEON | HSERDY) == HSEON | HSERDY)
			check(value in (PLL_CONFIG, PLL_CONFIG | DIVIDERS, FAST_CFGR & ~USING_PLL), "Wrong clock tree", hex(value))
			if value & SELECT_PLL:
				check(self.get(RCC) & (PLLON | PLLRDY) == PLLON | PLLRDY)
				check(self.get(CFGR) == PLL_CONFIG | DIVIDERS)
			self.changes.append(("bus", value))
		return False

	def clock_read(self, addr, width):
		if addr == FLASH:
			check(width == 4)
			return True
		if addr == RCC:
			value = self.get(RCC)
			if value & HSEON and self.fault != "hse":
				value |= HSERDY
			if value & PLLON and self.fault != "pll":
				check(value & HSERDY)
				value |= PLLRDY
			self.put(RCC, value, 4)
		if addr == CFGR and not self.fast and self.get(CFGR) & SELECT_PLL and self.fault != "switch clock":
			self.put(CFGR, self.get(CFGR) | USING_PLL, 4)
			self.started_with = self.get(COUNTER)
			self.fast = 1
		if addr == BRR:
			check(width == 2 and self.get(BRR, 2) == self.expected_brr())
			return True
		return False

	def read(self, u, access, addr, width, value, context):
		if addr in (USART, USART+4) and self.watch == WATCHDOG:
			check(self.get(BRR, 2) == self.expected_brr(), "UART accessed at the wrong baud")
		super().read(u, access, addr, width, value, context)

	def write(self, u, access, addr, width, value, context):
		if self.watch != WATCHDOG:
			if addr == BRR:
				check(width == 2 and value == 69 and not self.fast, "UART retimed while idle")
			if addr == RCC:
				check(not value & (HSEON | HSEBYP | PLLON) and value & HSION, "Oscillator changed while idle")
			if addr == CFGR:
				check(not value, "Clock tree changed while idle")
		if addr == CR2 and self.watch == WATCHDOG and value and not self.dma.gated:
			check(self.fast and self.get(BRR, 2) == 78, "ADC calibration before clock and baud settle")
		if addr == USART+4 and self.fast:
			clock = FAST_CFGR
			if self.fault == "clock lost":
				# The injected APB1 /16 fault also halves the baud rate.
				# Inspect attempted TX writes only after the hardware stops.
				clock |= 1 << 8
				check(len(self.groups) == 64 and not self.window and not self.high)
				self.guard.check_idle()
			check(self.get(CFGR) == clock and self.get(BRR, 2) == 78)
		super().write(u, access, addr, width, value, context)
		if addr == USART+4 and value == 10 and self.tx.endswith((CLOCK_REPORT+"\r\n").encode("ascii")):
			check(self.which == "TIMER" and not self.window, "Clock report before output shutdown")
			self.guard.check_idle()


class ButtonBoard(Board):
	release_id = "dev-24"
	output = BUTTONS


class HeatedBoard(Board):
	release_id = "dev-25"
	output = HEATED


class HotendBoard(Board):
	release_id = "dev-26"
	output = HOTEND


class FeedBoard(Board):
	release_id = "dev-27"
	output = FEED


class LiveBoard(Board):
	release_id = "dev-28"
	output = LIVE


class LongFeedBoard(Board):
	release_id = "dev-29"
	output = LONG_FEED


@contextmanager
def watchdog_schedule(revision):
	# The inherited fixtures compare the full register sequence at
	# every enable. Use the same expected list for all their guards.
	check(WATCHDOG[3] == (RELOAD, 3599))
	if revision >= 25:
		WATCHDOG[3] = (RELOAD, 3199)
	try:
		yield
	finally:
		WATCHDOG[3] = (RELOAD, 3599)


def clock_refusals(image):
	failed_watch = ["CHECKING LOCKED", "WINDOWS 0 SINGLE 0 MAXUS 0 D10 0 SLOW 0 LATE 0 LAGUS 0 GUARD CLOCK",
		"ABORT TIMER 0 LOCKED RESET"]
	for fault, expected in (("busy", ()), ("bypass", ()), ("hse", ("hse",)),
			("pll", ("hse", "pll")), ("switch clock", ("hse", "pll"))):
		b = fast.fixture(image, "A", "TIMER", fault)
		check(b.get(BRR, 2) == 69 and not b.get(CFGR) and not b.get(RCC) & (HSEON | PLLON))
		if fault == "bypass":
			b.put(RCC, b.get(RCC) | HSEBYP, 4)
		rows = b.send()
		check(rows == failed_watch, fault, rows)
		tags = tuple(tag for tag, _ in b.changes if tag in ("hse", "pll", "baud"))
		check(tags == expected and not b.fast and b.get(BRR, 2) == 69, fault, b.changes)
		check(not b.dma.records and not b.enabled and not b.directions and not b.groups)
		b.dma_idle()
		fast.disarmed(b)
	for stall in (8, 4):
		b = fast.fixture(image, "B")
		start = len(b.sensors.stages)
		b.sensors.stall = stall
		rows = b.send()
		check(rows == failed_watch and b.get(CFGR) == FAST_CFGR and b.get(BRR, 2) == 78, stall, rows)
		check(b.sensors.stages[start:] == ([8] if stall == 8 else [8, 4]))
		check(not b.get(CR2) and not b.dma.records and not b.enabled and not b.directions and not b.groups)
		b.dma_idle()
		fast.disarmed(b)
	b = fast.fixture(image, "B", "LOWER", "hse")
	rows = b.send()
	check(b.authorized and not b.enabled and not b.directions and not b.groups)
	check(b.dry_end-b.dry_start == 160*32 and len(b.dma.records) == 160, rows)
	check(rows[-1] == "ABORT GROUPS 0 LOCKED RESET" and rows[-2].endswith(" GUARD CLOCK"), rows)
	b.dma_idle()
	fast.disarmed(b)
	print("PASS UART busy, HSE bypass, clock failures and ADC calibration stalls keep outputs locked", flush=True)


def verify(image, *, revision=23):
	board = {23: Board, 24: ButtonBoard, 25: HeatedBoard, 26: HotendBoard,
		27: FeedBoard, 28: LiveBoard, 29: LongFeedBoard}[revision]
	completed = rings_route_test.run(revision=revision)
	identity = IDENTITY if revision == 23 else f"FIRMWARE_NAME:OpenQ5 F103 DEV-{revision}"
	with watchdog_schedule(revision), patch.object(fast, "Fast", board), patch.object(fast, "IDENTITY", identity):
		for slot, data in image[1].items():
			heartbeat(slot, data, board.output, fast_ticks=board.ticks_per_us)
			dma.locked(image, slot)
			report(image, slot, completed)
		clock_refusals(image)
		fast.active_stops(image)
		dma.diagnostic(image)
		dma.active(image)
		admission(image)
		home(image)


if __name__ == "__main__":
	verify(images(revision=23))
