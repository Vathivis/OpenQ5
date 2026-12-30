# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Read clock registers in the ARM emulator. This does not measure a real oscillator."""
from unittest.mock import patch

from unicorn import UC_HOOK_MEM_WRITE
from diagnostic_card import SD
from diagnostic_devices import ADC, RCC, SPI
from diagnostic_f103 import ORIGIN, check
from diagnostic_test import USART, VTOR
from firmware_f103 import images, TARGETS
import reference_test as ref
from timing_test import TIM
from usb_f103 import PREFIX, SLOTS

SYSTICK = 0xe000e010


def clocks(b):
	control = b.get(RCC)
	check(control & 3 == 3 and not control & ((1 << 16) | (1 << 24)))
	check(b.get(RCC+4) == 0)
	check(b.get(SYSTICK) & 7 == 1 and b.get(SYSTICK+4) == 0xffffff)
	check(b.get(USART+8, 2) == 69)


def verify(image, revision):
	raw, slots, names = image
	identity = f"FIRMWARE_NAME:OpenQ5 F103 DEV-{revision}"
	for slot in ("A", "B"):
		source = raw if slot == "A" else ref.slot_b(raw, slots["B"])
		with patch.object(ref, "IDENTITY", identity), patch.object(ref, "REFERENCE", TARGETS[revision][0]):
			b = ref.ReferenceBoard(source, names, 0x8552).boot(slot)
		clocks(b)
		check("HSI 8MHZ  00000000" in b.command("REPORT?"))
		check(b.get(SPI, 2) == 0x35f and b.get(ADC+12) & 63 == 63)
		b.schedule("PATH")
		check(b.get(TIM+0x28) == 7)
		b.expect("TIMING CANCEL", "ok")
		b.closed()
		b.idle()

		# The SD clock only runs during a read. Capture the writes.
		changes = []
		hook = b.u.hook_add(UC_HOOK_MEM_WRITE, lambda u, access, addr, width, value, arg: changes.append(value),
			begin=SD+4, end=SD+4)
		ref.board.profile(b, b"grid=9", jobs=0)
		check("SD READY" in b.command("M21") and changes == [0, (1 << 8) | 38, 0], changes)
		b.u.hook_del(hook)
		clocks(b)

		# Return through the existing monitor without an upload.
		boot = b.command("Q5ENTER")
		check(len(boot) == 1 and boot[0].startswith(f"OQ5/1 BOOT {slot} ") and boot[0].endswith(" OK"))
		check(b.get(VTOR) == ORIGIN)
		clocks(b)
		b.expect("Q5RUN", identity, ref.board.LOCKS, boot[0].replace(" BOOT ", " APP "))
		check(b.get(VTOR) == SLOTS[slot]+PREFIX)
		clocks(b)
		check(not b.erase and not b.program)
		b.guard.check_idle()
		print("PASS DEV", revision, slot, "HSI / SysTick / TIM2 / USART3 / ADC / SPI / SDIO and monitor return", flush=True)


if __name__ == "__main__":
	for rev in (12, 13, 14):
		verify(images(True, revision=rev), rev)
