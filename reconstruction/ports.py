"""Check clock rates, GPIO configuration and all 89 connected pin descriptors."""
from itertools import product
from random import Random
import struct

from unicorn import arm_const as arm
from machine import DATA, EXIT, FLASH, REGS, SP, SRAM, require


def check_missing_pin(pair):
	"""Inspect descriptor 89 before the first invalid port access or clock change."""
	cases = (
		("pin_mode", 1, 0x0f360, 0x20202020), ("output_mode", 1, 0x381da, 0x20202020),
		("pin_write", 1, 0x0f3da, 0), ("pin_write", 0, 0x0f3de, 0),
		("write_output", 1, 0x38252, 0), ("write_output", 0, 0x38256, 0),
		("pin_read", 0, 0x2ab1a, 0), ("read_input", 0, 0x2ab1a, 0),
	)
	for name, value, stop, argument in cases:
		pair.reset()
		key = "q5_" + name
		u = pair.original.cpu
		u.context_restore(pair.original.initial)
		u.reg_write(arm.UC_ARM_REG_SP, SP)
		u.reg_write(arm.UC_ARM_REG_LR, EXIT | 1)
		u.reg_write(REGS[0], 89)
		u.reg_write(REGS[1], value)
		u.emu_start((FLASH + pair.offsets[key]) | 1, FLASH + stop, count=40)
		require(u.reg_read(arm.UC_ARM_REG_PC) == FLASH + stop, name)
		require(u.reg_read(REGS[0]) == argument and u.reg_read(REGS[1]) == (1 if argument else 0))
		# The C entry rejects this index and leaves the peripheral banks alone.
		result = pair.rewrite.run(pair.entries[key], (89, value), [0]*13, 1, 100, 0)
		require(not pair.rewrite.events and u.mem_read(SRAM, DATA) == pair.rewrite.cpu.mem_read(SRAM, DATA))
		if name in ("pin_read", "read_input"):
			require(result == (0,))
	pair.reset()


def mode_requests(pair):
	"""Check the two mode entries at the call sites, before any peripheral access."""
	def clock(m, mask, enable, *_):
		m.events.append(("clock", mask, enable))

	def configure(m, port, descriptor, *_):
		pins, speed, mode = struct.unpack("<HBB", m.cpu.mem_read(descriptor, 4))
		m.events.append(("config", port, pins, speed, mode))

	pair.reset()
	original, rewritten = pair.machines
	before = bytes(DATA)
	modes = (4, 0x10, 0x48, 0x28, 0x18, 0x1c, 0)
	total = 0
	with pair.intercept("gpio_configure", "apb2_clock"):
		pair.mock("apb2_clock", clock)
		pair.mock("gpio_configure", configure)
		for name, pin, mode in product(("q5_pin_mode", "q5_output_mode"), range(90), (*range(8), 255, 0xffffffff)):
			address = 0x08076684 + 24*pin
			port, mask, enable = struct.unpack("<III", original.cpu.mem_read(address, 12))
			if pin == 89:
				require((port, mask, enable) == (0, 0, 0x20202020))
			else:
				require(0x40010800 <= port <= 0x40012000 and mask.bit_count() == 1)
			for seed in (0x1053, 0x28aa, 0x48ff):
				# Stack frame of both original wrappers. The input modes
				# retain speed. An unknown mode retains both bytes.
				original.write(SP-22, seed, 2)
				args = (pin, mode)
				original.run(FLASH+pair.offsets[name], args, [0]*13, 0, 200, 0)
				speed = 3 if mode in (1, 4, 5) else seed & 255
				encoded = modes[mode] if mode < len(modes) else seed >> 8
				expected = [("clock", enable, 1), ("config", port, mask, speed, encoded)]
				require(original.events == expected, name, pin, mode, original.events, expected)
				rewritten.run(pair.entries[name], args, [0]*13, 0, 200, 0)
				if pin == 89 or mode >= len(modes):
					require(not rewritten.events)
				else:
					# The C entry initializes the unused input speed to 3.
					expected[1] = ("config", port, mask, 3, encoded)
					require(rewritten.events == expected, name, pin, mode, rewritten.events)
				total += 1
	for m in pair.machines:
		require(m.cpu.mem_read(SRAM, DATA) == before)
	pair.reset()
	return total


def interrupts(pair):
	aircr, config = 0xe000ed0c, 0x20000110
	for group in range(8):
		pair.call("priority_group", group << 8)
		require(pair.original.events == [("write", aircr, 4, 0x05fa0000 | group << 8)])
		for irq, enable in product((0, 1, 23, 31, 32, 49, 63, 64, 67, 255), (0, 1, 255)):
			pre, sub = (3 * irq + group) % 256, (irq ^ 13) % 256
			pair.write(config, bytes((irq, pre, sub, enable)))
			expected = []
			if enable:
				value = 0xfa05f8cf | (group << 8)
				pair.feed(aircr, [value])
				# Only the high four priority bits survive the byte write.
				width = group - 3
				level = (pre * 2**width + sub % 2**width) % 16 if width >= 0 else 0
				expected += [("read", aircr, 4, value), ("write", 0xe000e400 + irq, 1, level * 16)]
			base = 0xe000e100 if enable else 0xe000e180
			expected.append(("write", base + (irq // 32)*4, 4, 1 << (irq % 32)))
			pair.call("nvic_init", config, masked=group & 1)
			require(pair.original.events == expected, group, irq, enable)
	for base, offset in product((0, 0x08000000, 0x20000000), (0, 127, 128, 0x7000, 0x20000000, 0xffffffff)):
		pair.call("vector_base", base, offset)
		require(pair.original.events == [("write", 0xe000ed08, 4, base | (offset & 0x1fffff80))])


def verify(pair):
	rng = Random(0x2a85c)
	pair.reset(rng.randbytes(65536))
	interrupts(pair)
	rcc, output = 0x40021000, 0x20000120
	# Fixed shifts and ADC divisors copied to RAM by stock initialization.
	pair.write(0x20002840, bytes([0, 0, 0, 0, 1, 2, 3, 4, 1, 2, 3, 4, 6, 7, 8, 9, 2, 4, 6, 8]))
	for config in (0x001d0408, 0, 0xffffffff, *(rng.getrandbits(32) for _ in range(256))):
		pair.write(rcc+4, config)
		pair.call("read_clocks", output)
		if config == 0x001d0408:
			require(pair.original.read(output) == 72000000)
	for selection in (0, 0x4000, 0x8000, 0xc000):
		pair.call("adc_clock_divider", selection)
	for name, offset in (("ahb_clock", 20), ("apb2_clock", 24), ("apb1_clock", 28), ("apb2_reset", 12)):
		for mask, active in product((0, 8, 0x12345678, 0xffffffff), (0, 1, 2)):
			pair.write(rcc+offset, 0xaa554466)
			pair.call(name, mask, active)
	# A pre-read hook can produce 0xcfda9694 here. Compare to the value
	# obtained from the same instructions without any instrumentation.
	pair.write(0x40010004, 0xc2da9697)
	pair.call("pin_remap", 1, 0)
	require(pair.original.read(0x40010004) == 0xcfda9696)
	for selector in (1, 0x00110004, 0x00200010, 0x00300200, 0x00300400, 0x80000008, 0x80130010):
		for enabled in (0, 1):
			pair.write(0x40010004, rng.getrandbits(32))
			pair.write(0x4001001c, rng.getrandbits(32))
			pair.call("pin_remap", selector, enabled)
	ports = [0x40010800 + 0x400*n for n in range(7)]
	for port in ports:
		for mask in (0, 1, 0x80, 0x8000, 0x8421, 0xffff):
			pair.write(port+8, rng.getrandbits(32))
			pair.call("gpio_input_bit", port, mask, results=1)
			pair.call("gpio_set", port, mask)
			pair.call("gpio_clear", port, mask)
		for mask, mode in product((0, 1, 0x80, 0xc0, 0x8000, 0x8421, 0xffff), (0, 4, 0x28, 0x48, 16, 20, 24, 28)):
			pair.write(port, rng.randbytes(8))
			pair.write(output, struct.pack("<HBB", mask, rng.randrange(1, 4), mode))
			pair.call("gpio_configure", port, output)
	for pin in [*range(89), 90, 255, 0xffffffff]:
		for mode in range(7):
			pair.call("pin_mode", pin, mode)
		for level in (0, 1, 2):
			pair.call("pin_write", pin, level)
		for bits in (0, 0xffff, rng.getrandbits(16)):
			for port in ports:
				pair.write(port+8, bits)
			actual = pair.call("pin_read", pin, results=1)
			if pin == 32:
				require(actual == ((bits >> 11) & 1))
	for _ in range(4):
		pair.write(0x40010c00, rng.getrandbits(32))
		pair.call("nv_gpio_init")
