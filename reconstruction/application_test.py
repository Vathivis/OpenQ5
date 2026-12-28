"""Exercise board startup and a reset through the application with simulated services."""
from itertools import product
from random import Random
from struct import pack

import unicorn as uc
from unicorn import arm_const as arm

from machine import FLASH, REGS, SRAM, require
from platform_test import inputs, VTOR
from scatter_test import INITIAL
from terminal import compare_stop

CPU_HZ = SRAM+0x2854
UI = SRAM+0xa22c
CONFIG = SRAM+0xa448
MIRROR = SRAM+0x9a28
PRINT = SRAM+0x90e0
PULSE = 0x42240198
SERVICES = (
	"spi_init", "sd_init", "nv_read", "config_init", "spi_read", "gui_init", "screen_image",
	"text_encoding_default", "derive_config", "load_axis_settings", "assign_adc_channels",
	"init_heater_channels", "serial_start", "output", "printer_setup", "menu_defaults",
	"wifi_startup", "touch_calibrate", "load_resume_file", "language_labels", "resume_reopen",
	"menu_01", "menu_clear", "menu_30", "main_loop"
)


def stopped(m, entry, handles):
	last = []
	def cycle(cpu, pc, size, data):
		last.append(pc)
		if len(last) >= 8 and len(set(last[-8:])) == 1:
			cpu.emu_stop()

	def check():
		require(not m.events and len(last) >= 8 and len(set(last[-8:])) == 1)
	handles.append(m.cpu.hook_add(uc.UC_HOOK_CODE, cycle))
	return check


def ticks(pair, rng):
	for masked, cpu, rate in product((0, 1), (0, 1, 2000, 8000000, 1 << 24, (1 << 24)+1, 72000000, 0xffffffff),
			(0, 1, 2, 4, 60, 1000, 2000, 72000000, 0xffffffff)):
		pair.write(CPU_HZ, cpu)
		divisor = cpu//rate if rate else 0
		if not 1 <= divisor <= 0x1000000:
			compare_stop(pair, "systick_init", (rate,), stopped, masked)
			continue
		pair.call("systick_init", rate, masked=masked)
		require(pair.original.events == [
			("write", 0xe000e014, 4, divisor-1), ("write", 0xe000ed23, 1, 0xf0),
			("write", 0xe000e018, 4, 0), ("write", 0xe000e010, 4, 7)])
	for _ in range(16):
		pair.reset(rng.randbytes(65536))
		pair.call("pulse_startup_pins")
		require(pair.original.events[-2:] == [("write", PULSE, 4, 1), ("write", PULSE, 4, 0)])


def fixture(pair, rng, panel, reverse, mode, marker):
	pair.reset(rng.randbytes(65536))
	eeprom = bytearray(rng.randbytes(2048))
	eeprom[0x44c] = marker
	pair.write(CPU_HZ, 72000000)

	def service(name):
		def run(m, a, b, c, d):
			args = ()
			if name == "nv_read":
				require(a < 2048 and a % 256 == 0 and b == MIRROR+a and c == 256)
				m.write(b, bytes(eeprom[a:a+c]))
				args = (a,)
			if name == "config_init":
				require(m.cpu.mem_read(MIRROR, 2048) == eeprom)
				m.write(UI+0x1ec, mode, 1)
				m.write(UI+0xa0, pack("<4I", 17, 8, 41, 79))
				m.write(CONFIG+0x75, 0, 1)
				m.write(CONFIG+0x60, pack("<f", 173))
			if name == "spi_read":
				require((a, b, c) == (UI+0x218, 0x104e, 1))
				m.write(a, 0xee if reverse else 0, 1)
			if name == "gui_init":
				m.write(0x20009a26, panel, 2)
			if name == "derive_config":
				require(m.read(UI+0xb8) == 145 and m.read(UI+0xbc) == 593)
				require(m.read(CONFIG+0x75, 1) == int(mode == 1))
				require(m.cpu.mem_read(CONFIG+0x60, 4) == pack("<f", 5 if mode == 1 else 173))
			if name == "serial_start":
				args = (a, b, c)
			if name == "output":
				args = (m.string(a),)
			if name == "touch_calibrate":
				args = (a, b, c, d)
			if name == "resume_reopen":
				require(a == PRINT and m.read(0x2000cba5, 1) == 1 and m.read(0x2000cbb8) == 0)
				require(m.read(0x2000c828, 2) == m.read(MIRROR+0x496, 2))
				require(m.read(0x2000c82a, 1) == m.read(MIRROR+0x49a, 1))
			if name == "main_loop":
				require(m.read(0x2000cbad, 1) == 0 and m.read(0x2000cbd4) == 0)
			m.events.append((name, *args))
			return 0
		return run

	for name in SERVICES:
		pair.mock(name, service(name))


def check_main(m, mode, marker, coordinates):
	events = [event for event in m.events if event[0] in SERVICES]
	want = ["spi_init", "sd_init"] + 8*["nv_read"] + [
		"config_init", "spi_read", "gui_init", "screen_image", "text_encoding_default", "derive_config",
		"load_axis_settings", "assign_adc_channels", "init_heater_channels", "serial_start", "serial_start",
		"output", "printer_setup", "menu_defaults", "wifi_startup", "touch_calibrate", "load_resume_file",
		"language_labels", "resume_reopen" if marker in (0xa7, 0xa8) else "menu_01"]
	if mode == 1:
		want += ["menu_clear", "menu_30"]
	require([e[0] for e in events] == want+["main_loop"])
	require([e[1] for e in events if e[0] == "nv_read"] == list(range(0, 2048, 256)))
	require([e[1:] for e in events if e[0] == "serial_start"] == [
		(0x2000ba5c, 115200, 1), (0x2000ba2c, 115200, 1)])
	require(("output", b"start") in events)
	require(("touch_calibrate", *coordinates) in events, coordinates)
	require(("write", VTOR, 4, 0x08007000) in m.events)
	require(("write", PULSE, 4, 1) in m.events)


def board(pair, rng):
	# The call receives Y1 before Y0.
	touch = {
		0x9341: ((400, 3836, 212, 3805), (3836, 400, 3805, 212)),
		0x8989: ((389, 3518, 3770, 284), (3518, 389, 284, 3770)),
		0x1505: ((395, 3867, 3855, 179), (3518, 389, 284, 3770)),
		0x8552: ((352, 3924, 201, 3840), (3924, 352, 3840, 201)),
		0x9325: ((3518, 389, 3770, 284),)*2
	}
	with pair.intercept(*SERVICES):
		for panel, reverse, mode, marker in product(touch, (0, 1), (0, 1, 2), (0, 0xa6, 0xa7, 0xa8, 0xa9)):
			fixture(pair, rng, panel, reverse, mode, marker)
			require(pair.call("main", results=1) == 0)
			check_main(pair.original, mode, marker, touch[panel][reverse])


def reset(pair, rng):
	# The third constructor has no mapped implementation. Substitute the
	# sequence here. Separate tests follow the first two constructor calls.
	def constructors(m, next_record, *_):
		require(next_record == FLASH+0x72f90)
		m.events.append(("constructors",))
		return FLASH+0x72f90

	def monitor(m, entry, handles):
		def exit_call(cpu, pc, size, data):
			m.events.append(("exit", cpu.reg_read(REGS[0])))
			cpu.emu_stop()

		def check():
			require(m.events[-1] == ("exit", 0))
			require([e[3] for e in m.events if e[:2] == ("write", VTOR)] == [0x08000000, 0x08007000])
			require(m.events.index(("constructors",)) < m.events.index(("spi_init",)))

		key = "q5_application_exit"
		pc = FLASH+pair.offsets[key] if m is pair.original else pair.entries[key]
		handles.append(m.cpu.hook_add(uc.UC_HOOK_CODE, exit_call, None, pc, pc))
		return check

	initial = bytes(pair.original.cpu.mem_read(FLASH+0x731fc, 0x216))
	with pair.intercept(*SERVICES, "startup_constructors"):
		for ready, mode, marker in product((0, 1), (0, 1), (0, 0xa7, 0xa8)):
			fixture(pair, rng, 0x9341, 0, mode, marker)
			inputs(pair, rng, 1 if ready else 1280, ready, 2)
			pair.write(INITIAL, initial)
			pair.mock("startup_constructors", constructors)
			compare_stop(pair, "reset_handler", (INITIAL,), monitor, limit=600000)
			check_main(pair.original, mode, marker, (400, 3836, 212, 3805))


def verify(pair):
	rng = Random(0x22876)
	pair.reset()
	ticks(pair, rng)
	board(pair, rng)
	reset(pair, rng)
