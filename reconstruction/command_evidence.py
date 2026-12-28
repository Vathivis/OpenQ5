"""Check command effects without distributing stock code, data or memory dumps."""
from hashlib import sha256
import json
from pathlib import Path
from struct import pack

from leveling import STACK_BASE
from machine import SRAM, require


REFERENCE = Path(__file__).with_name("command_reference.tsv")


def fingerprint(c):
	# Delimit each part so a change in message or transaction length cannot
	# be hidden by moving bytes to the next part. Ignore compiler stack use.
	digest = sha256()
	events = json.dumps([c.m.writes, c.contacts, c.segments], separators=(",", ":"), allow_nan=False)
	for data in (c.cpu.mem_read(SRAM, STACK_BASE-SRAM), c.m.nv, c.serial, events.encode("ascii"), *c.queue):
		digest.update(pack("<I", len(data)))
		digest.update(data)
	return digest.hexdigest()


class Evidence:
	def __init__(self):
		self.rows = ["Run\tInput\tState and events (SHA-256)"]

	def record(self, mode, step, controller):
		self.rows.append(f"{mode}\t{step}\t{fingerprint(controller)}")

	def check(self, update, compared):
		if update:
			require(compared, "Only stock comparisons can update command results")
			REFERENCE.write_text("\n".join(self.rows)+"\n", encoding="utf-8", newline="\n")
		else:
			expected = REFERENCE.read_text(encoding="utf-8").splitlines()
			require(len(expected) == len(self.rows), "Unexpected command count", len(self.rows)-1)
			for i, (actual, saved) in enumerate(zip(self.rows, expected)):
				require(actual == saved, "Command result changed at step", i, actual, saved)
