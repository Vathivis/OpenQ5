# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Check DEV-24 approval gestures, the painted buttons and active touch stop."""
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0

from clock72_board_test import ButtonBoard
from diagnostic_f103 import check
from diagnostic_panel import HEIGHT, WIDTH
from diagnostic_test import USART
import fast_board_test as fast
from firmware_f103 import images
from panel_window_test import MINUTE, Panel
from usb_f103 import unpack_slot


IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-24"
AMBER, MINT, HEADER, BACKGROUND = 0xfe8a, 0x572f, 0x11a7, 0x08e4
OPEN = None
HOLD = (236, 178)
GAP = (160, 178)
HOLD_CORNERS = ((164, 155), (310, 155), (310, 202), (164, 202))
CANCEL_CORNERS = ((9, 155), (155, 155), (155, 202), (9, 202))
OUTSIDE = ((8, 178), (156, 178), (82, 154), (82, 203),
	(163, 178), (311, 178), (236, 154), (236, 203), GAP)


def raw_touch(pixel):
	if pixel is None:
		return 0, 0
	x, y = pixel
	return 201+(y*3639+119)//239, 3924-(x*3572+159)//319


class Buttons(Panel, ButtonBoard):
	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.points = ()
		self.polls = []
		self.transitions = []
		self.shift = 0
		self.heartbeat_period = 40_000
		self.active_touch = None
		self.fault_at = None
		self.cut_at_start = True
		self.cut = False
		self.showing = AMBER

	def touch(self, point):
		self.sensors.touch[0xd0], self.sensors.touch[0x90] = raw_touch(point)

	def boot(self, slot="A"):
		# Install the hooks before Unicorn translates the boot-time touch code.
		_, symbols = unpack_slot((self.output/(slot+".elf")).read_bytes(), slot)
		for name, callback in (("diag_touch", self.poll_touch), ("q5_bench_prompt", self.prompt),
				("q5_bench_running", self.running)):
			addr = symbols[name] & ~1
			self.u.hook_add(UC_HOOK_CODE, callback, begin=addr, end=addr)
		return super().boot(slot)

	def buttons(self):
		panel = self.panel
		check(panel.identifier == 0x8552 and (WIDTH, HEIGHT) == (320, 240) and panel.reg[0x36] == 0x64)
		check(not panel.remaining)
		for left, right, color in ((9, 155, HEADER), (164, 310, self.showing)):
			for y in (155, 202):
				check(all(panel.screen[y*WIDTH+x] == color for x in range(left, right+1)), left, y, color)
			for y in range(155, 203):
				check(panel.screen[y*WIDTH+left] == panel.screen[y*WIDTH+right] == color, left, y)
			check(any(panel.screen[y*WIDTH+x] != color for y in range(156, 202) for x in range(left+1, right)),
				"Missing button label", color)
		for y in (154, 203):
			check(all(panel.screen[y*WIDTH+x] == BACKGROUND for x in range(8, 312)), y)
		for y in range(155, 203):
			check(all(panel.screen[y*WIDTH+x] == BACKGROUND for x in (8, *range(156, 164), 311)), y)

	def poll_touch(self, u, pc, width, context):
		if self.phase == "run" and self.active_touch and self.dma.gated and len(self.groups) >= 64:
			self.touch(self.active_touch)
		if self.phase != "panel" or self.accepted is not None:
			return
		index = len(self.polls)
		point = self.points[index] if index < len(self.points) else OPEN
		if self.transitions and self.transitions[-1][0] == index:
			self.buttons()
		self.touch(point)
		self.polls.append(point)
		if point is not None:
			self.pressed += 1
		elif self.pressed:
			self.released += 1
		if self.fault_at == index:
			if self.fault == "serial stop":
				self.rx.append((ord("M"), 0))
			elif self.fault == "panel SPI":
				self.sensors.stuck = "rx"
			elif self.fault == "panel switch":
				self.contacts = 1

	def prompt(self, u, pc, width, context):
		if self.phase == "panel":
			release = u.reg_read(UC_ARM_REG_R0)
			check(release in (0, 1))
			self.showing = MINT if release else AMBER
			self.transitions.append((len(self.polls), self.showing))

	def running(self, u, pc, width, context):
		check(self.phase == "panel" and self.accepted is None)
		self.accepted = len(self.polls)
		self.touch(OPEN)

	def write(self, u, access, addr, width, value, context):
		super().write(u, access, addr, width, value, context)
		if addr == USART+4 and value == 10:
			if self.tx.endswith(b"WAIT PANEL\r\n"):
				self.buttons()
			if self.cut_at_start and self.tx.endswith(b"START\r\n"):
				check(self.authorized and self.accepted is not None and not self.watch)
				self.guard.check_idle()
				self.cut = True
				u.emu_stop()

	def replay(self):
		self.empty = 0
		self.tx.clear()
		self.rx.extend((byte, 0) for byte in b"BENCH REFERENCE\n")
		pc = self.u.reg_read(UC_ARM_REG_PC) | 1
		self.u.emu_start(pc, 0, count=170_000_000)
		check(self.cut or self.empty == 3, "Panel test did not reach START or idle", bytes(self.tx))
		self.dma_idle()
		check(not self.watch and not self.directions and not self.enabled and not self.edges and not self.groups)
		check(not self.reset_pending)
		rows = bytes(self.tx).decode("ascii").splitlines()
		check(rows[:3] == ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL"], rows)
		return rows


def fixture(image, slot, points=(), fault="buttons"):
	b = fast.fixture(image, slot, "LOWER", fault)
	b.points = tuple(points)
	return b


def approval(image, slot):
	# A touch present at entry and a second hold after only two clear
	# samples must both leave the button amber.
	points = [HOLD]*30+[OPEN]*2+[HOLD]*26+[OPEN]*3
	for point in OUTSIDE:
		points += [HOLD]*25+[point]+[OPEN]*3
	# A short hold followed by one clear sample cannot arm a new hold.
	points += [HOLD]*25+[OPEN]+[HOLD]*26+[OPEN]*3
	# Repeated taps cannot accumulate samples across separate presses.
	points += [HOLD, OPEN]*6+[OPEN]*2
	# The clear read that ends a short hold is the first of three.
	points += [HOLD]*25+[OPEN]*3+[HOLD]*26
	expected = [(len(points), MINT)]
	# After green, the drag resets the button before any authorization.
	points += [OPEN]*2+[GAP]
	expected.append((len(points), AMBER))
	# A retouch inside after release begins also resets the hold.
	points += [OPEN]*2+[HOLD]*26+[OPEN]*3+[HOLD]*26
	expected.append((len(points), MINT))
	points += [OPEN]+[HOLD]
	expected.append((len(points), AMBER))
	points += [OPEN]*3+list(HOLD_CORNERS)*6+list(HOLD_CORNERS[:2])
	expected.append((len(points), MINT))
	points += [OPEN]*3
	b = fixture(image, slot, points)
	rows = b.replay()
	check(b.cut and b.authorized and b.accepted == len(points) and b.polls == points,
		rows, b.accepted, len(b.polls), len(points), b.transitions)
	check(b.transitions == expected and rows[-1] == "START", b.transitions, expected, rows)
	check(len(b.dma.records) == 160 and b.get(USART+8, 2) == 69)
	print("PASS", slot, "painted button bounds, held/short/drag/retouch resets and exact fresh hold and release", flush=True)


def blocked(image, slot, reason, points=(), *, fault="buttons", fault_at=None, timeout=False):
	b = fixture(image, slot, points, fault)
	b.fault_at = fault_at
	rows = b.replay()
	check(not b.authorized and b.accepted is None and not b.cut, reason, rows)
	check(rows[-1] == "Error:Bench blocked "+reason, rows)
	if timeout:
		check(b.clock == MINUTE and len(b.polls) == 1500, b.clock, len(b.polls))
	else:
		check(b.polls == list(points), reason, b.polls)
	b.expect("BENCH REFERENCE", "Error:Stopped. Reset required.")
	return b


def stops(image):
	for slot, corners in (("A", CANCEL_CORNERS[:2]), ("B", CANCEL_CORNERS[2:])):
		for i, point in enumerate(corners):
			points = [OPEN]*3+[HOLD]*(14 if not i else 26)+([OPEN] if i else [])+[point]
			blocked(image, slot, "PANEL CANCEL", points)
	for slot, reason, fault in (("A", "PANEL LINK", "serial stop"), ("B", "PANEL READ", "panel SPI"),
			("B", "PANEL INPUT", "panel switch")):
		points = [OPEN]*3+[HOLD]*26+[OPEN]*2
		blocked(image, slot, reason, points, fault=fault, fault_at=len(points)-1)
	for slot in ("A", "B"):
		blocked(image, slot, "PANEL TIMEOUT", [GAP]*1500, timeout=True)
	print("PASS all Cancel corners, serial stop, SPI failure, switch closure and 60 s timeout", flush=True)


def active(image):
	b = fixture(image, "B", [OPEN]*3+[HOLD]*26+[OPEN]*3, "active touch")
	b.active_touch = GAP
	b.cut_at_start = False
	b.distance = [146, 88, 62]
	rows = b.send(budget=170_000_000)
	check(b.authorized and b.accepted == 32 and len(b.groups) == 64 and len(b.enabled) == 2, rows)
	check(rows[-1] == "ABORT GROUPS 64 LOCKED RESET" and rows[-2].endswith(" GUARD PANEL"), rows)
	b.dma_idle()
	fast.disarmed(b)
	print("PASS touch in the button gap still stops active motion before pulse group 65", flush=True)


def verify(image, *, revision=24):
	check(revision in (24, 25, 26, 27, 28, 29))
	if revision >= 25:
		from firmware_f103 import TARGETS

		class HeatedButtons(Buttons):
			release_id = f"dev-{revision}"
			output = TARGETS[revision][0]

		board = HeatedButtons
	else:
		board = Buttons
	identity = IDENTITY if revision == 24 else f"FIRMWARE_NAME:OpenQ5 F103 DEV-{revision}"
	from clock72_board_test import watchdog_schedule
	with watchdog_schedule(revision), patch.object(fast, "Fast", board), patch.object(fast, "IDENTITY", identity):
		for slot in ("A", "B"):
			approval(image, slot)
		stops(image)
		active(image)


if __name__ == "__main__":
	verify(images(revision=24))
