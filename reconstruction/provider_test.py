"""Exercise an alternate service object by normal ARM calls from reset."""
from contextvars import ContextVar
from pathlib import Path

import board_card
from board_link import PRINT_POLL
import build
from machine import REGS, require
from sd_command_service import request
from sd_record_service import MAIN_RECORD, record

REPLACEMENT = ContextVar("provider_visits", default=None)


class LinkedResponses:
	"""Pause at the poll without replacing any linked service call."""
	returning = False

	def linked_call(self, u, pc, size, stage):
		# A poll resumes at its first instruction. Count the initial entry only.
		if not self.returning and (observe := REPLACEMENT.get()) is not None:
			observe(self.m, u.reg_read(REGS[0]), u.reg_read(REGS[1]))
		self.stop(u, pc, size, stage)

	def stop(self, u, pc, size, stage):
		# The emulator pauses immediately before each poll. On resumption
		# let the compiled provider execute from its first instruction.
		site = u.reg_read(REGS[0])
		if self.returning:
			require(site == PRINT_POLL)
			self.returning = False
			return
		super().stop(u, pc, size, stage)
		if site == PRINT_POLL:
			self.resume = pc | 1

	def respond(self):
		# No register writes or instruction skips on the C machine.
		if self.paused:
			self.returning = True


class LinkedCard(LinkedResponses, board_card.CardBoard):
	executable = "serial_provider.elf"

	def configuration(self):
		# The linked provider supplies the profile. Check the input before
		# the provider runs and the resulting geometry in Board.start().
		require(self.delta and self.m.read(0x2000a44c, 1) != 3)

	def command(self, u, pc, size, code):
		self.requests.append(request(self.m))

	def record(self, u, pc, size, unused):
		self.records.append(record(self.m, MAIN_RECORD, False, pc))


def verify(archive, owners, raw=None, offsets=None):
	source = Path(__file__).with_name("serial_provider.c")
	sections, entries, imports = build.link_test(archive, owners, application=True, provider=source)
	require(not imports and entries.keys() == owners.keys())
	result = board_card.verify(sections, entries, raw, offsets, driver=LinkedCard)
	return result["commands"]
