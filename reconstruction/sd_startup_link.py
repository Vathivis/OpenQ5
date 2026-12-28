"""Follow the linked board startup up to the first configuration request."""
from itertools import product
from random import Random
from struct import pack_into

import unicorn as uc
from unicorn import arm_const as arm

from machine import FLASH, REGS, require
from nv_bus import INPUT, bits
from sd_browser_start import UI
from sd_card import TYPE, MODE
from sd_config_defaults import CURRENT, MAGIC, MIRROR, PROBE, VERSION
from sd_files import FILE
from sd_init import Card, command_list
from sd_power import CRC
from sd_position import floating
from terminal import compare_stop
from transfer import DATA, STATUS

SIZE = 0x800
VTOR = 0xe000ed08


def memory_bus(pair, data):
	"""Give each board its own writable EEPROM and check every access."""
	chips = {m: bytearray(data) for m in pair.machines}

	def read(m, addr, dst, count, _):
		require(0 < count <= SIZE-addr)
		if count == 256:
			require(dst == MIRROR+addr)
		payload = bytes(chips[m][addr:addr+count])
		m.write(dst, payload)
		m.events.append(("load", addr, count, payload))

	def write(m, addr, src, count, _):
		require(0 < count <= SIZE-addr and count in (1, 4))
		payload = bytes(m.cpu.mem_read(src, count))
		chips[m][addr:addr+count] = payload
		m.events.append(("store", addr, count, payload))

	pair.mock("nv_read", read)
	pair.mock("nv_write", write)
	return chips


def image(seed, probe, version, marker):
	data = bytearray(Random(seed).randbytes(SIZE))
	pack_into("<I", data, PROBE, probe)
	pack_into("<I", data, VERSION, version)
	data[0x44c] = marker
	return data


def prepare(pair, kind, failure, delay=0):
	pair.reset()
	pair.feed(STATUS, [1]*delay + [2, 1])
	pair.feed(DATA, [0x5a])
	card = Card(kind, delay=delay)
	if failure == "cid":
		card.cmd(2, flags=CRC)
	else:
		card.identify()
		card.select(locked=failure == "locked")
		if failure != "locked":
			card.wide()
	card.feed(pair)
	return card


def start(pair, card, marker, masked=0, limit=2000000):
	def monitor(m, entry, handles):
		# Stop immediately before the original external BL. The partial
		# C configuration returns to main. Stop its caller at the first
		# display read, before any subsequent service can change state.
		stock = m is pair.original
		pc = FLASH+0x3f6f8 if stock else pair.entries["q5_spi_read"]
		reached = []

		def stop(cpu, address, size, data):
			if stock:
				require(size == 4 and cpu.reg_read(REGS[0]) == FILE)
			else:
				require(tuple(cpu.reg_read(r) for r in REGS[:3]) == (UI+0x218, 0x104e, 1))
			reached.append(address)
			cpu.emu_stop()

		def check():
			require(reached == [pc], "Configuration stop", hex(m.cpu.reg_read(arm.UC_ARM_REG_PC)))
			require(m.read(MIRROR+VERSION) == CURRENT and m.read(MIRROR+PROBE) == MAGIC)
			require(m.read(MIRROR+0x44c, 1) == marker)
			require(m.read(UI+0x21c) == 115200)
			require(m.read(0x2000ae38) == 0x800 and m.read(0x2000ae38+8*99) == 0x863)
			require(command_list(m.events) == card.commands)
			require(("write", VTOR, 4, 0x08007000) in m.events)
			require([e for e in m.events if e[:2] == ("write", DATA)] == [("write", DATA, 2, 0xab)])

		handles.append(m.cpu.hook_add(uc.UC_HOOK_CODE, stop, None, pc, pc))
		return check

	compare_stop(pair, "main", (), monitor, masked, limit)


def cold_and_warm(pair):
	for kind, failure, probe, version, marker in product((0, 1, 2, 3, 7), ("", "cid", "locked"),
			(0, MAGIC), (0, CURRENT), (0, 0xa7, 0xa8)):
		data = image(0x22876 + kind, probe, version, marker)
		card = prepare(pair, kind, failure, marker & 1)
		chips = memory_bus(pair, data)
		start(pair, card, marker, masked=marker & 1)
		m = pair.original
		access = [e for e in m.events if e[0] in ("load", "store")]
		require([e[:3] for e in access[:8]] == [("load", i, 256) for i in range(0, SIZE, 256)])
		require(len(access) == 8 + 2*(not probe) + 270*(not version))
		require(m.read(TYPE, 1) == kind and m.read(MODE, 1) == int(not failure or kind == 3))
		require(chips[m] == chips[pair.rewrite] == m.cpu.mem_read(MIRROR, SIZE))
		if version:
			require(m.read(UI+0x288) == m.read(MIRROR+0x60c))
		else:
			require(m.read(UI+0x288) == floating(260))
			# Start the board again with the persistent bytes from both
			# machines. Only the eight initial reads should remain.
			card = prepare(pair, kind, "")
			again = memory_bus(pair, chips[m])
			start(pair, card, marker)
			require(len([e for e in m.events if e[0] in ("load", "store")]) == 8)
			require(m.read(UI+0x288) == 260 and again == chips)


def serial_eeprom(pair, fresh):
	# A complete startup including all 2,048 byte reads on PB6/PB7.
	# Word readbacks after stores go to discarded temporaries.
	data = image(0x3f30a, 0 if fresh else MAGIC, 0 if fresh else CURRENT, 0xa8)
	card = prepare(pair, 2, "")
	samples = []
	for value in data:
		samples.extend((0, 0, 0))
		samples.extend(bits(value))
	if fresh:
		samples.extend([0]*(3*481+11*424))
	pair.feed(INPUT, samples)
	start(pair, card, 0xa8, limit=130000000)
	m = pair.original
	require(sum(e[:2] == ("read", INPUT) for e in m.events) == len(samples))
	if not fresh:
		require(m.cpu.mem_read(MIRROR, SIZE) == data)
	else:
		require(m.read(MIRROR+0x60c) == 260)


def verify(pair):
	with pair.intercept("nv_read", "nv_write"):
		cold_and_warm(pair)
	serial_eeprom(pair, False)


def verify_limits(pair):
	serial_eeprom(pair, True)
