"""Read selected glyphs from the linked ARM program's modeled FSMC panel."""
from collections import deque
from ctypes import c_int32

from elftools.elf.elffile import ELFFile
from unicorn import UC_HOOK_CODE, arm_const as arm

from diagnostic_f103 import check
from diagnostic_panel import AHB, FSMC, HEIGHT, WIDTH, Panel


BACKGROUND, DANGER = 0x08e4, 0xfaca
FAST_BTR = 0x470f
DISPLAY_LAG_US = 175_000
FRAME_SETTLE_US = 260_000
PHASES = {1: {"FAN TEST"}, 3: {"HEATING", "SETTLING", "WAIT COOL"}, 4: {"HOLDING"}, 5: {"COOLING"}}


class FastPanel(Panel):
	fast_timing = False
	timing_readback_failed = False

	def write(self, u, access, addr, width, value, context):
		if addr == FSMC+4 and value == FAST_BTR:
			b = self.board
			check(width == 4 and b.get(AHB) & 256 and not b.get(FSMC) and b.get(addr) == 0x702
				and b.fast and b.authorized and not b.dma.gated and not self.fast_timing,
				"Unexpected FSMC timing change")
			b.guard.locked_outputs()
			self.fast_timing = True
			return
		super().write(u, access, addr, width, value, context)

	def read(self, u, access, addr, width, value, context):
		if addr in (FSMC, FSMC+4):
			b = self.board
			check(width == 4 and b.get(AHB) & 256)
			if addr == FSMC+4 and b.fault == "lcd timing readback" and b.get(addr) == FAST_BTR:
				b.put(addr, FAST_BTR ^ 0x100, 4)
				self.timing_readback_failed = True
			return
		super().read(u, access, addr, width, value, context)


def direct_heat_input(ms, *, warm=False):
	"""Synthetic thermistor counts for a direct approach to 215 C."""
	if warm:
		# Residual warmth drops from about 198 C before the nozzle reheats.
		if ms < 1400:
			return 450+min(10, max(0, ms-400)//70)
		return 460-min(124, (ms-1400)*124//4000)
	return 3936-min(3600, max(0, ms-600)*3600//34_000)


class Glyphs:
	def __init__(self, board, font):
		self.panel = board.panel
		data = board.u.mem_read(font, 7*(ord("Z")-ord(" ")+1))
		self.letters = {bytes(7): " "}
		for i, char in enumerate(range(ord("!"), ord("Z")+1), 1):
			rows = bytes(data[7*i:7*i+7])
			if any(rows):
				self.letters[rows] = chr(char)

	def text(self, x, y, size, cells, background):
		check(not self.panel.inverted and not self.panel.remaining,
			"Live fields need a complete, correctly oriented panel update")
		check(x+6*size*cells <= WIDTH and y+7*size <= HEIGHT)
		text = []
		for _ in range(cells):
			rows = bytearray()
			for dy in range(7):
				start = (y+dy*size)*WIDTH+x
				rows.append(sum(0x80 >> dx for dx in range(6)
					if self.panel.screen[start+dx*size] != background))
			letter = self.letters.get(bytes(rows))
			check(letter is not None, "Missing or damaged live temperature glyph", x, y, list(rows))
			text.append(letter)
			x += 6*size
		return "".join(text).rstrip()


def degrees(tenths):
	whole, fraction = divmod(abs(tenths), 10)
	return f"{'-' if tenths < 0 else ''}{whole}.{fraction}"


class LiveFields:
	def __init__(self, board, symbols, elf_path, *, feed=False):
		self.board, self.feed = board, feed
		with elf_path.open("rb") as elf:
			table = ELFFile(elf).get_section_by_name(".symtab")
			font, = table.get_symbol_by_name("home_glyphs")
		self.glyphs = Glyphs(board, font["st_value"])
		self.approval = None
		self.approval_checked = False
		self.labels = {}
		self.phase = None
		self.phase_since = self.next_frame = 0
		self.recent = deque()
		self.frames = {}
		address = symbols["q5_bench_live"] & ~1
		board.u.hook_add(UC_HOOK_CODE, self.observe, begin=address, end=address)
		address = symbols["q5_bench_temperatures"] & ~1
		board.u.hook_add(UC_HOOK_CODE, self.observe_approval, begin=address, end=address)

	def observe_approval(self, u, pc, width, context):
		if self.approval_checked:
			return
		check(not self.board.fast and not self.board.watch, "Approval temperatures used the active actuator path")
		if self.approval is None:
			self.approval = c_int32(u.reg_read(arm.UC_ARM_REG_R0)).value, c_int32(u.reg_read(arm.UC_ARM_REG_R1)).value
			return
		nozzle, bed = (degrees(v) for v in self.approval)
		text = self.glyphs.text
		check(text(60, 104, 2, 5, BACKGROUND) == nozzle and text(204, 104, 2, 5, BACKGROUND) == bed,
			"Wrong approval temperatures", self.approval)
		if self.feed:
			title = f"{self.board.feed_phase} / 215 C"
			check(text(12, 50, 2, len(title)+1, BACKGROUND) == title, "Wrong feed distance on approval screen", title)
		self.approval_checked = True

	def observe(self, u, pc, width, context):
		b = self.board
		if not b.controller or not b.watch:
			return  # The approval screen also uses the slow panel path.
		at = u.reg_read(arm.UC_ARM_REG_R0)
		tool = c_int32(u.reg_read(arm.UC_ARM_REG_R1)).value
		bed = c_int32(u.reg_read(arm.UC_ARM_REG_R2)).value
		address = u.reg_read(arm.UC_ARM_REG_R3)
		if address not in self.labels:
			self.labels[address] = bytes(u.mem_read(address, 16)).split(b"\0", 1)[0].decode("ascii")
		phase = self.labels[address]
		check(b.panel.fast_timing and (at, tool, bed) == (b.get(b.controller+12), b.get(b.controller+240),
			b.get(b.controller+244)), "Live display received values outside the accepted thermal sample", at, tool, bed)
		stage = b.get(b.controller+160)
		allowed = PHASES.get(stage, set())
		if self.feed and stage == 4:
			allowed = {"FEED DONE"} if len(b.rises) == b.feed_steps else {b.feed_phase}
		check(phase in allowed, "Live display phase differs from the controller", stage, phase, allowed)
		if phase != self.phase:
			self.phase, self.phase_since = phase, b.clock
		if not self.recent or self.recent[-1][1:] != (tool, bed):
			self.recent.append((b.clock, tool, bed))
		while len(self.recent) > 1 and self.recent[1][0] <= b.clock-DISPLAY_LAG_US:
			self.recent.popleft()
		if phase in self.frames or (phase == "COOLING" and tool >= 2095):
			return
		if b.clock-self.phase_since < FRAME_SETTLE_US or b.clock < self.next_frame:
			return
		self.next_frame = b.clock+173_000
		self.capture(phase)

	def capture(self, phase):
		# Read a few complete fields at the next callback. Each call
		# draws one character, so the numbers can be between two samples.
		text = self.glyphs.text
		target = "HEAT OFF" if phase in ("COOLING", "FAN TEST") else "TARGET 215 C"
		check(text(12, 102, 2, 12, BACKGROUND) == target, "Wrong live nozzle target", phase)
		check(text(172, 102, 2, 11, BACKGROUND) == phase, "Incomplete live thermal phase", phase)
		visible = text(12, 68, 3, 5, BACKGROUND), text(172, 68, 3, 5, BACKGROUND)
		for _, tool, bed in self.recent:
			if visible == (degrees(tool), degrees(bed)):
				self.frames.setdefault(phase, set()).add((tool, bed))
				break

	def stop_prompt(self):
		check(self.glyphs.text(40, 172, 2, len("TOUCH SCREEN TO STOP"), DANGER) == "TOUCH SCREEN TO STOP",
			"Live fields obscured the touch stop prompt")

	def complete(self, *, fan=False):
		check(self.approval_checked, "Missing approval temperature frame")
		check(self.glyphs.text(12, 44, 2, 8, BACKGROUND) == "NOZZLE C"
			and self.glyphs.text(172, 44, 2, 5, BACKGROUND) == "BED C", "Missing live temperature headings")
		if fan:
			check(set(self.frames) == {"FAN TEST"}, "Missing fan-only display frame", self.frames)
			return
		hold = {self.board.feed_phase, "FEED DONE"} if self.feed else {"HOLDING"}
		required = {"HEATING", "SETTLING", "COOLING"} | hold
		check(required <= self.frames.keys(), "Missing completed thermal display phase", self.frames.keys(), required)
		bed_values = {b for frame in self.frames.values() for _, b in frame}
		check(len(bed_values) >= 2, "Live bed display did not follow its independent input", bed_values)
		for phase in hold:
			check(any(2140 <= tool <= 2160 for tool, _ in self.frames[phase]), "Live hold temperature missing", phase)
		check(min(tool for tool, _ in self.frames["HEATING"]) < 2000, "Initial nozzle display missing")
		check(min(tool for tool, _ in self.frames["COOLING"]) < 2100, "Cooling nozzle display did not change")
