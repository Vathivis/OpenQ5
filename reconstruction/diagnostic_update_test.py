# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Negative packaging tests and privileged entry tests, with no updater or device."""
from io import BytesIO
from itertools import product
import sys
from zipfile import ZipFile

import unicorn as uc
from unicorn import arm_const as arm

from diagnostic_f103 import ORIGIN, OUT, RAM, STACK, TEXT, check
from diagnostic_package import ARCHIVE, archive
from diagnostic_test import Board, HELLO, OK, RCC, STATUS, VTOR
from diagnostic_update import MEMBER, RESULT, prepare, reviewed, validate, verify_payload


def reject(reason, call, *args):
	try:
		call(*args)
	except ValueError as error:
		check(error.args[0].startswith(reason), "Wrong rejection", error)
	else:
		raise AssertionError(("Invalid SD review accepted", reason))


def negative(blob, raw, sections, candidate, files):
	reject("Need the exact", reviewed, blob[:-1])
	reject("Unreviewed program", prepare, raw[:-1], b"")
	reject("Need the pinned", prepare, raw, b"")
	reject("Unexpected file size", verify_payload, candidate[:-1], raw, sections)
	reject("Unexpected SD candidate", verify_payload, raw, raw, sections)
	for name in (".vectors", ".text", ".rodata"):
		changed = bytearray(candidate)
		changed[int(sections[name]["start"], 16)-ORIGIN] ^= 1
		reject("Application section differs", verify_payload, changed, raw, sections)
	reject("Unexpected name", validate, archive({**files, "Robin_nano.bin": b"test"}))
	reject("Wrong SD candidate", validate, archive({**files, MEMBER: raw}))
	reject("SD review contents changed", validate, archive({**files, "SHA256SUMS": b""}))


def handoff(raw, symbols, sections, process_stack, masked, retained):
	# Exercise the published application entry contract. No code runs below
	# the application. Only synthetic RAM and peripheral state are supplied.
	board = Board(raw, symbols, fill=0xa5 if retained else 0)
	u = board.u
	check(board.get(ORIGIN) == RAM+0xf690 and board.get(ORIGIN+4) == 0x0800f001)
	check(board.get(ORIGIN) == STACK and board.start == board.get(ORIGIN+4))
	if retained:
		board.put(VTOR, 0x08000000, 4)
		board.put(RCC+0x14, 0x517, 4)  # DMA, FSMC and SDIO clock gates
		board.put(RCC+0x1c, 0x44003, 4)  # USART3, SPI2 and two timer clocks
		board.put(0xe000e010, 7, 4)  # previous SysTick with interrupt
		board.put(0xe0042004, 1 << 5, 4)  # trace pin assigned
		u.reg_write(arm.UC_ARM_REG_MSP, RAM+0xf000)
	u.reg_write(arm.UC_ARM_REG_PSP, RAM+0xe000)
	u.reg_write(arm.UC_ARM_REG_CONTROL, 2 if process_stack else 0)
	u.reg_write(arm.UC_ARM_REG_PRIMASK, masked)

	def stray(u, *args):
		raise AssertionError(("Unexpected use of unoccupied flash", args))

	# The emulator maps complete pages. Catch accidental dependencies on
	# padding within them as well as instruction fetches from constants.
	end = ORIGIN+len(raw)
	for first, last in ((ORIGIN+304, TEXT-1), (end, ((end+4095) & ~4095)-1)):
		u.hook_add(uc.UC_HOOK_MEM_READ, stray, begin=first, end=last)
	u.hook_add(uc.UC_HOOK_CODE, stray, begin=TEXT+sections[".text"]["bytes"], end=end-1)
	check(board.exchange() == HELLO+STATUS)
	check(board.events[0] == (VTOR, ORIGIN))
	check(u.reg_read(arm.UC_ARM_REG_CONTROL) == 0 and u.reg_read(arm.UC_ARM_REG_PRIMASK) == 1)
	check(symbols["__stack_limit"] <= u.reg_read(arm.UC_ARM_REG_MSP) <= STACK)
	check(board.get(0xe000e010) == 1 and board.get(0xe000e014) == 0xffffff)
	check(not board.get(0xe0042004) & (1 << 5))
	check(not board.get(RCC+0x14) & 3 and not board.get(RCC+0x1c) & 3)
	check(not board.card.starts and board.exchange(b"M115\nSTATUS\n") == HELLO+OK+STATUS+OK)


def main():
	check(len(sys.argv) == 1, "No device or file arguments")
	blob = (OUT/ARCHIVE).read_bytes()
	raw, symbols, sections, _ = reviewed(blob)
	review = RESULT.read_bytes()
	validate(review)
	with ZipFile(BytesIO(review)) as z:
		files = {name: z.read(name) for name in z.namelist()}
	verify_payload(files[MEMBER], raw, sections)
	negative(blob, raw, sections, files[MEMBER], files)
	print("PASS 11 rejected changes to inputs, program or review archive")
	for flags in product((0, 1), repeat=3):
		handoff(raw, symbols, sections, *flags)
	print("PASS eight simulated privileged entries, two stacks, both interrupt masks, cold and retained state")


if __name__ == "__main__":
	main()
