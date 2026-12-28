"""Check the first mapped instruction after every supplied display reply."""
from collections import Counter
from contextlib import ExitStack, contextmanager

import unicorn as uc
from unicorn import arm_const as arm

from display_card_requests_linked import ACTIONS_BY_SITE, TIMEOUT, audit as audit_card, with_replies
from display_confirm import DIALOG
from display_flash_linked import substitute
from display_job_requests_linked import (LENGTH, MARKER, POSITION, SHORT, STATE,
	audit as audit_dialog, dialog, handlers, path, send, setup)
from display_panel_linked import Standalone
from display_samples import TICKS
from machine import FLASH, REGS, SRAM, require
from sd_command_service import SELECTED
from sd_files import FILE
from storage_replies import MOUNT, RECOVER, REMOVE, SELECT, SITES, START


RESULTS = (0, *(1 << bit for bit in range(32)), 0xffffffff)
CALLS = (REMOVE, MOUNT, SELECT, RECOVER, START)
VOLATILE = (1, 2, 3, 12)


def registers(cpu):
	return tuple(cpu.reg_read(r) for r in (*REGS, arm.UC_ARM_REG_SP, arm.UC_ARM_REG_LR))


@contextmanager
def observe(pair, replies):
	"""Use the existing BL skip. Only the original caller gets extra register inputs."""
	pending, observed = {}, Counter()
	original = getattr(pair, "original", None)

	def supply(m, site):
		value = replies[site]
		if site in (REMOVE, MOUNT):
			m.write(TICKS, 0xffff8ad0)
		if site in (SELECT, RECOVER):
			require(m.string(SELECTED) == SHORT)
			m.write(POSITION, 41)
			m.write(LENGTH, 1234)
		if m is original:
			require(not pending)
			cpu = m.cpu
			before = list(registers(cpu))
			require(before[0] == FILE and not (before[13] & 7))
			if site in (SELECT, RECOVER):
				require(before[1:3] == [SELECTED, 0])
			# The simulated value has the opposite Z flag. The caller must
			# compare R0 or branch on the register, never on this input.
			flags = 0xf0000000 if value else 0
			cpu.reg_write(arm.UC_ARM_REG_APSR_NZCV, flags)
			for index in VOLATILE:
				before[index] = (0xa5000000 | (site << 8) | index) ^ value
				cpu.reg_write(REGS[index], before[index])
			before[0] = value
			before[14] = FLASH+SITES[site]+5
			cpu.reg_write(arm.UC_ARM_REG_LR, before[14])
			pending[site] = tuple(before), flags
		return value

	def continued(cpu, pc, width, site):
		expected, flags = pending.pop(site)
		require(pc == FLASH+SITES[site]+4 and registers(cpu) == expected)
		require(cpu.reg_read(arm.UC_ARM_REG_APSR_NZCV) & 0xf0000000 == flags)
		observed[site] += 1

	with ExitStack() as stack:
		if original is not None:
			audit_card(original)
			audit_dialog(original)
			stack.callback(original.cpu.ctl_flush_tb)
			for site in CALLS:
				pc = FLASH+SITES[site]+4
				hook = original.cpu.hook_add(uc.UC_HOOK_CODE, continued, site, pc, pc)
				stack.callback(original.cpu.hook_del, hook)
		stack.enter_context(with_replies(pair, CALLS, supply))
		yield
		require(not pending)
		if original is not None:
			expected = Counter({site: len(RESULTS)+int(site == SELECT) for site in CALLS})
			require(observed == expected, observed, expected)


def exercise(pair):
	m = pair.rewrite
	replies = {}
	with ExitStack() as stack:
		initial = setup(pair, stack)
		stack.enter_context(substitute(pair, handlers({"seek": 1, "scan": 0})))
		stack.enter_context(observe(pair, replies))
		for site, action in ACTIONS_BY_SITE.items():
			for value in RESULTS:
				replies[site] = value
				pair.write(TICKS, 3)
				pair.write(TIMEOUT, 9)
				pair.call("ui_action", 0x2000bea0, action, 0x200028b5)
				require(m.events == [("request", site, FILE)])
				require(m.read(TICKS) == 0xffff8ad0 and not m.read(TIMEOUT))
		for kind, select in ((1, SELECT), (2, RECOVER)):
			# The zero fresh result bypasses START. One extra successful
			# selection lets START receive every bit position and zero too.
			attempts = RESULTS+(1,) if kind == 1 else RESULTS
			for i, value in enumerate(attempts):
				pair.write(SRAM, initial)
				pair.write(SELECTED, SHORT+b"\0")
				pair.write(MARKER, 0xa8, 1)
				pair.call("dialog_screen", kind, limit=1500000)
				replies[select] = value
				if kind == 1 and value:
					replies[START] = RESULTS[i-1]
				events = send(pair, kind)
				request = ("request", select, FILE, SHORT, 0)
				if kind == 1:
					expected = [("flow", 100), ("speed", 100), request]
					if value:
						expected.append(("request", START, FILE))
					require(events == expected and path(m) == (3,))
					require(m.read(DIALOG+1, 1) == int(not value))
				elif not value:
					require(events == [request] and m.read(STATE, 1) == 9)
					dialog(m, 2)
				else:
					require(events == [request, ("restore", FILE, 41), ("seek", FILE, 321), ("scan", FILE)])
					require(path(m) == (3, 6) and m.read(STATE, 1) == 4)


def self_test(sections, entries):
	pair = Standalone(sections, entries)
	exercise(pair)
	return pair.count


def verify(pair):
	pair.reset()
	exercise(pair)
