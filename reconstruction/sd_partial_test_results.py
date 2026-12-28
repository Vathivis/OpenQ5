"""Vary volatile ARM results after the sixteen SD calls in the five mapped callers."""
from collections import Counter
from contextlib import ExitStack

import unicorn as uc
from unicorn import arm_const as arm

from machine import FLASH, REGS, require
from sd_files import FILE
import sd_command_service
import sd_record_service
import storage_replies

SITES = (*sd_record_service.SITES[sd_record_service.DRAIN_RECORD], *sd_command_service.SITES.values(),
	*(storage_replies.SITES[key] for key in (storage_replies.RETRY, storage_replies.PAGE,
		storage_replies.NEXT, storage_replies.PREVIOUS)))
SAVED = (*REGS[4:12], arm.UC_ARM_REG_SP)
SCRATCH = (*REGS[1:4], REGS[12])
RESULTS = (0, 1, 0xffffffff, FILE)
FLAGS = (0x40000000, 0x20000000, 0x90000000, 0x60000000)


class Continuations:
	def __init__(self, u):
		self.u = u
		self.pending = None
		self.counts = Counter()
		self.bypass = Counter()
		self.variant = 0

	def saved(self):
		return tuple(self.u.reg_read(r) for r in SAVED)

	def entry(self, u, pc, width, site):
		# The ordinary fixture, installed next, supplies RAM and skips the BL.
		require(self.pending is None and width == 4 and pc == FLASH+site)
		self.pending = (site, self.saved())

	def returned(self, u, pc, width, site):
		if self.pending is None:
			# 0x10ac8 joins the close path for echo. The first failed
			# read branches from 0x28e6e to the active test before a poll.
			require(site in (0x10990, 0x28ed2), site)
			self.bypass[site] += 1
			return
		require(self.pending == (site, self.saved()) and pc == FLASH+site+4)
		self.pending = None
		self.counts[site] += 1
		value = RESULTS[self.variant]
		flags = FLAGS[self.variant]
		u.reg_write(REGS[0], value)
		for n, r in enumerate(SCRATCH):
			u.reg_write(r, (0x81d23105*(n+1) ^ site ^ value) & 0xffffffff)
		u.reg_write(arm.UC_ARM_REG_LR, pc | 1)
		u.reg_write(arm.UC_ARM_REG_APSR_NZCV, flags)
		require(u.reg_read(REGS[0]) == value and u.reg_read(arm.UC_ARM_REG_APSR_NZCV) == flags)

	def attach(self, stack):
		stack.callback(self.u.ctl_flush_tb)
		for site in SITES:
			for handler, address in ((self.entry, FLASH+site), (self.returned, FLASH+site+4)):
				h = self.u.hook_add(uc.UC_HOOK_CODE, handler, site, address, address)
				stack.callback(self.u.hook_del, h)
		self.u.ctl_flush_tb()


def verify(pair):
	require(len(set(SITES)) == len(SITES) == 16)
	trace = Continuations(pair.original.cpu)
	with ExitStack() as stack:
		trace.attach(stack)
		baseline = None
		for i, value in enumerate(RESULTS):
			trace.variant = i
			trace.counts.clear()
			trace.bypass.clear()
			start = pair.counts.copy()
			sd_record_service.verify(pair)
			sd_command_service.verify(pair)
			storage_replies.browsing(pair)
			storage_replies.retries(pair)
			require(trace.pending is None and trace.counts.keys() == set(SITES))
			require(trace.bypass[0x10990] == trace.counts[0x10ac4])
			require(trace.bypass[0x28ed2] == pair.counts["q5_receive_commands"]-start["q5_receive_commands"])
			result = trace.counts.copy(), pair.counts-start, trace.bypass.copy()
			if baseline is None:
				baseline = result
			require(result == baseline)
			print("SD continuation", hex(value), "replies", trace.counts.total(),
				"comparisons", result[1].total(), flush=True)
	print("Bypasses", {hex(k): v for k, v in trace.bypass.items()}, flush=True)
	print("Per site", {hex(pc): trace.counts[pc] for pc in SITES}, flush=True)
