"""Follow heater setup from the board main function to the print service."""
from struct import pack

from unicorn import UC_HOOK_CODE
from unicorn import arm_const as arm

from application_test import CPU_HZ, MIRROR, UI
from machine import FLASH, REGS, SP, require
import reports
import thermal_adc_test as adc
import thermal_control_test as h
import thermal_pwm_test as pwm
from thermal_targets_test import bits
from thermal_sensor_test import SPI
from thermal_timer_test import TIMERS, check
from thermal_linked_faults_test import pwm_events
from sd_browser_page import continuation
from sd_files import FILE
from sd_init import Card, command_list
from terminal import compare_stop
from transfer import DATA, STATUS

SERVICES = ("gui_init", "screen_image",
	"text_encoding_default", "spi_read", "nv_read", "nv_write", "buffer_write")


def fixture(pair, data, profile=None, *, initialized=False, buffered=True):
	if not initialized:
		pair.reset()
		pair.call("init_timer_objects")
		pair.write(CPU_HZ, 72000000)
		pair.write(h.TUNE, 255, 1)
	reports.configure(pair, buffered)
	pair.call("serial_init")
	adc.setup(pair, 2, 1)
	card = Card(2)
	card.identify()
	card.select(locked=False)
	card.wide()
	card.feed(pair)
	pair.feed(STATUS, [2, 1])
	pair.feed(DATA, [0x5a])
	memory = {m: bytearray(data) for m in pair.machines}

	def load(m, offset, dst, size, _):
		require(size in (1, 2, 4, 256) and size <= 2048-offset)
		payload = bytes(memory[m][offset:offset+size])
		m.write(dst, payload)
		m.events.append(("load", offset, payload))

	def store(m, offset, src, size, _):
		require(size in (1, 2, 4) and size <= 2048-offset)
		payload = bytes(m.cpu.mem_read(src, size))
		memory[m][offset:offset+size] = payload
		m.events.append(("store", offset, payload))

	def display(m, dst, offset, size, _):
		require((dst, offset, size) == (UI+0x218, 0x104e, 1))
		# This is the first call after the partial configuration
		# routine. Optional profiles are synthetic file results.
		require(m.read(h.CONFIG+0x74, 2) == 0x101)
		require(m.read(h.CONFIG+4) == 0x01010100)
		if profile:
			geometry, tools, bed, types, mode = profile
			m.write(h.CONFIG+4, bytes((geometry, *types)))
			m.write(h.CONFIG+0x74, bytes((tools, bed)))
			m.write(UI+0x1ec, mode, 1)
		m.write(dst, 0, 1)
		m.events.append(("display",))

	pair.mock("nv_read", load)
	pair.mock("nv_write", store)
	pair.mock("spi_read", display)
	for name in SERVICES[:3]:
		pair.mock(name, lambda m, *_, name=name: m.events.append((name,)))
	return memory, card.commands


def start(pair):
	def monitor(m, entry, handles):
		stock = m is pair.original
		pc = FLASH+0x16ad4 if stock else pair.entries["q5_menu_defaults"]
		reached = []
		if stock:
			# The mapped part of config_init ends at an external file
			# request. Model a return with no further file side effects.
			# Restore its caller's registers from the actual stack.
			at = FLASH+0x3f6f8

			def end_config(cpu, address, size, data):
				sp = cpu.reg_read(arm.UC_ARM_REG_SP)+72
				require(sp == SP-40 and size == 4 and cpu.reg_read(REGS[0]) == FILE)
				reached.append(address)
				for i in range(4):
					cpu.reg_write(REGS[4+i], m.read(sp-20+4*i))
				cpu.reg_write(arm.UC_ARM_REG_SP, sp)
				cpu.reg_write(arm.UC_ARM_REG_PC, m.read(sp-4))

			handles.append(m.cpu.hook_add(UC_HOOK_CODE, end_config, None, at, at))

		def stop(cpu, address, size, data):
			if stock:
				require(cpu.reg_read(REGS[0]) == FILE and cpu.reg_read(arm.UC_ARM_REG_SP) == SP-112)
			reached.append(address)
			cpu.emu_stop()

		def check():
			require(reached == ([at, pc] if stock else [pc]), hex(m.cpu.reg_read(arm.UC_ARM_REG_PC)), reached)

		handles.append(m.cpu.hook_add(UC_HOOK_CODE, stop, None, pc, pc))
		return check

	compare_stop(pair, "main", (), monitor, limit=12000000)


# (geometry, tool count, bed enabled, sensor codes, display mode)
# followed by the expected physical DMA slots in the filtered array.
PROFILES = (
	(None, (0, 2)),
	((3, 1, 1, (1, 1, 1), 0), (0, 2)),
	((3, 2, 1, (13, 2, 14), 0), (0, 1, 2)),
	((0, 1, 0, (1, 1, 1), 1), (0, 2)),
	((0, 2, 1, (101, 1, 1), 0), (1, 2)),
	((3, 2, 0, (102, 102, 1), 0), ()),
	((0, 1, 0, (1, 1, 1), 0), (0,)),
	((3, 0, 1, (101, 101, 1), 0), (2,)),
	((0, 1, 1, (1, 1, 102), 0), (2,)),
	((3, 2, 1, (1, 1, 101), 0), (0, 2)),
	((3, 1, 1, (102, 1, 1), 0), (2,)),
)


def channels(pair, profile, slots):
	m = pair.original
	geometry, tools, bed, types, mode = profile or (0, 1, 1, (1, 1, 1), 0)
	if mode == 1:
		bed = 1
	require(m.read(h.CONFIG+0x74, 2) == tools+256*bed)
	require(m.read(h.CONFIG+0x60) == bits(5 if mode == 1 else 150))
	require(m.cpu.mem_read(h.CONFIG+0x64, 8) == pack("<ff", 275, 150))
	require(m.read(h.DERIVED+0x7e, 1) == (geometry == 3))
	require(m.read(h.DERIVED+0x34, 1) == tools+bed)
	require(m.read(h.DERIVED+0x14, 1) == len(slots))
	require(m.read(h.TABLE+36) == h.TOOLS and not m.read(h.DUTY, tools+3))
	require(m.read(h.TUNE, 1) == 255 and not m.read(h.ERRORS, 1))
	adc.check_start(pair)
	for i in range(len(slots)):
		require(not m.read(pwm.FILTERED+2*i, 2))
		require(m.read(0x2000b934+4*i) == 20480)
		require(m.cpu.mem_read(0x2000b7cc+40*i, 40) == pack("<I", 2048)*10)
	records = []
	analog = 0
	for i in range(tools+bed):
		heater = h.FIRST+0x9c*i if i < tools else h.BED
		kind = types[i] if i < tools else types[2]
		slot = analog if kind <= 100 else (i+1 if i < tools else 0)
		analog += kind <= 100
		require(m.read(h.TABLE+4*i) == heater)
		require(m.cpu.mem_read(heater, 4) == bytes((i, kind, slot, 3 if i < tools else 0)))
		require(not m.read(heater+8, 8) and m.read(heater+0x28, 1) == 255)
		records.append((heater, kind, slot))
	return records


def first_samples(pair, records, slots):
	# A separate caller-state test of the block after the unresolved
	# print request, using the RAM at the request as an input.
	with continuation(pair, "printer_setup", 0x16ad8, "printer_setup_continue", {}, frame=72) as block:
		block.call("printer_setup")
	m = pair.original
	for timer in TIMERS:
		check(m, timer)
	words = (3912, 2000, 3428, 13)
	pair.write(pwm.SAMPLES, pack("<4H", *words))
	writes = pwm_events(pair, 390)
	require(m.read(pwm.DUE, 1) == 1 and not m.read(pwm.TICKS))
	require(m.read(pwm.COUNT) == (6 if slots else 0))
	require([m.read(pwm.FILTERED+2*i, 2) for i in range(len(slots))] == [words[i] for i in slots])
	for port, mask in pwm.PORTS[:2]:
		require(("write", port, 4, mask) not in writes)

	digital = sum(kind == 102 and slot in (1, 2) for _, kind, slot in records)
	if digital:
		pair.feed(SPI+8, [2, 1]*4*digital)
		pair.feed(SPI+12, [1, 0, 0, 0, 2, 0, 0, 0][:4*digital])
	pair.call("manage_heaters", limit=1000000)
	frames = 0
	for heater, kind, slot in records:
		if kind == 101:
			expected = 4095
			require(not m.read(heater+8))
		elif kind == 102:
			frames += slot in (1, 2)
			expected = frames*64 if slot in (1, 2) else 0
			require(m.read(heater+8) == bits(expected/4))
		else:
			sample = words[slots[slot]]
			expected = sample if kind == 13 else 4092-sample
			if kind == 1 and sample in (3912, 3428):
				require(m.read(heater+8) == (bits(25) if sample == 3912 else 0x42702a24))
		require(m.read(heater+4, 2) == expected)
		require(not m.read(heater+12) and not m.read(h.DUTY+m.read(heater, 1), 1))
	require(m.read(h.ERRORS, 1) == any(kind == 13 for _, kind, _ in records))


def verify(pair):
	with pair.intercept(*SERVICES):
		for profile, slots in PROFILES:
			image = bytes(2048)
			for stage in ("blank", "restart", "bad checksum"):
				if stage == "bad checksum":
					image = image[:104]+bytes([image[104] ^ 1])+image[105:]
				memory, commands = fixture(pair, image, profile)
				start(pair)
				m = pair.original
				require(command_list([e for e in m.events if e[0] == "write"]) == commands)
				require(memory[m] == memory[pair.rewrite] == m.cpu.mem_read(MIRROR, 2048))
				require([e[1] for e in m.events if e[0] == "load"][:8] == list(range(0, 2048, 256)))
				stores = sum(e[0] == "store" for e in m.events)
				require((stores == 0) == (stage == "restart"))
				if not profile:
					require(stores == {"blank": 301, "restart": 0, "bad checksum": 135}[stage])
				image = bytes(memory[m])
				require(image[0] == 1 and image[104] == (sum(image[:1100])-image[104]) & 255)
				require(b"start\n" in reports.output(m))
				first_samples(pair, channels(pair, profile, slots), slots)
