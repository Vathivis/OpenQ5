"""Check the bed override and reader errors before committing a profile."""
from io import BytesIO

from elftools.elf.elffile import ELFFile
from unicorn import arm_const as arm

import build
from grid_service_test import Profile, UI, boot
from machine import require
from settings_fault_test import LINE, PART, READ, failed
from thermal_sensor_test import ABSENT

SENSOR = 7
TEST_MODE = b">cfg_hardware_test_enable 1\n"


class HardwareTest(Profile):
	# This board already supplies the home screen. Supply the two
	# subsequent display calls as well, without drawing a test page.
	devices = (*Profile.devices, "menu_clear", "menu_30")

	def device(self, cpu, pc, width, name):
		if name in ("menu_clear", "menu_30"):
			self.calls[name] += 1
			cpu.reg_write(arm.UC_ARM_REG_PC, cpu.reg_read(arm.UC_ARM_REG_LR))
			return
		return super().device(cpu, pc, width, name)


def verify(sections, entries):
	elf = ELFFile(BytesIO((build.OUT/Profile.executable).read_bytes()))
	stop = build.symbols(elf)["openq5_settings_fault"] & ~1
	for code in ABSENT:
		data = (f">NUM_EXTRUDER 1\n>HAVE_HEATED_BED 0\n>HEATED_BED_SENSOR_TYPE {code}\n").encode()
		# q5_main forces the disabled bed on in hardware test mode.
		failed(sections, entries, stop, 70000, 2, "override", SENSOR, data+TEST_MODE)
	# If the file itself is incomplete, report that first.
	failed(sections, entries, stop, 70000, 2, "line", LINE, data+TEST_MODE+b"bad\0\n")
	failed(sections, entries, stop, 70000, 2, "second", READ, PART+(data+TEST_MODE).ljust(512)+b"\n")
	# The mapped fragment for this specific key does not skip a colon.
	b = boot(sections, entries, data+b">cfg_hardware_test_enable:1\n", delta=False)
	require(not b.m.read(UI+0x1ec, 1) and not b.m.read(UI+0x291, 1))
	require(b.m.read(UI+0x223, 1) == code)
	# A later correction in the same file takes effect before validation.
	b = boot(sections, entries, data+TEST_MODE+b">HEATED_BED_SENSOR_TYPE 1\n",
		delta=False, cls=HardwareTest)
	require(b.m.read(UI+0x1ec, 1) == b.m.read(UI+0x291, 1) == b.m.read(UI+0x223, 1) == 1)
	require(b.calls["menu_clear"] == b.calls["menu_30"] == 1)
	b.send(b"M105\n")
	require(b.uart[-1] == b"M105\nok 0\r\nT:0.00 /0 B:0.00 /0 B@:0 @:0\r\n")
	return dict(override_stops=len(ABSENT), earlier_errors=2, ignored_colon=1, corrected=1)
