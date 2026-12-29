"""Measure loaded bytes and observed stack use during independent panel runs."""
from unicorn import arm_const as arm

import build
from board_link import GLOBALS_SIZE
from boot_check import STACK
from cold_job_test import POSITION_REPORT, foreground
from cold_start import report
import inspection_panel_test as panel
from machine import SRAM, require

END_GLOBALS = SRAM+GLOBALS_SIZE
TOP = SRAM+65536


class MeasuredPanel(panel.PanelBoard):
	def start(self, fill):
		self.pattern = bytes([fill])
		self.changed = self.low_sp = STACK
		self.deepest = None
		super().start(fill)

	def visit(self, u, pc, width, data):
		super().visit(u, pc, width, data)
		if name := self.code.get(pc):
			sp = u.reg_read(arm.UC_ARM_REG_SP)
			require(END_GLOBALS < sp <= STACK, name, hex(sp))
			if sp < self.low_sp:
				self.low_sp = sp
				self.deepest = name

	def update(self):
		super().update()
		# Inspect bytes only at the existing foreground stop. Additional
		# memory hooks can change Cortex-M execution in this emulator.
		buf = bytes(self.u.mem_read(END_GLOBALS, TOP-END_GLOBALS))
		require(buf[STACK-END_GLOBALS:] == self.pattern*(TOP-STACK))
		used = len(buf[:STACK-END_GLOBALS].lstrip(self.pattern))
		self.changed = min(self.changed, STACK-used)
		require(self.changed > END_GLOBALS, "No unchanged gap below the sampled stack")


def measure(sections, entries):
	total = sum(map(len, sections.values()))
	end = max(start+len(data) for start, data in sections.items())
	span = end-min(sections)
	require(build.CODE == min(sections) and total <= span and end <= build.IMPORTS)
	runs = []
	path = b"1:/"+b"A"*89+b".gcode"
	for clusters, fill in panel.CARDS:
		with panel.power(sections, entries, clusters, fill, b"M114\n"*8, path, board=MeasuredPanel) as b:
			panel.prompt(b, path)
			panel.accept(b, path)
			foreground(b, POSITION_REPORT)
			b.update()
			report(b, b"M25\n", b"")
			b.update()
			b.button(b"PAUSED")
			report(b, b"M24\n", b"")
			b.update()
			b.button(b"READING")
			for _ in range(7):
				foreground(b, POSITION_REPORT)
				b.update()
			foreground(b, panel.DONE)
			b.update()
			b.button(b"DONE")
			b.touch(panel.BUTTON, 1)
			require(b.deepest and b.changed < STACK)
			runs.append((STACK-b.low_sp, STACK-b.changed, b.deepest))
	available = STACK-END_GLOBALS
	observed = max(max(sp, changed) for sp, changed, _ in runs)
	require(0 < observed < available)
	return dict(boots=len(runs), loaded=total, span=span, globals_end=END_GLOBALS,
		initial_sp=STACK, sampled=max(x[0] for x in runs), changed=max(x[1] for x in runs),
		gap=available-observed, deepest=sorted({x[2] for x in runs}))
