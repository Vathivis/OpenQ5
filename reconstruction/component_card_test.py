"""Exercise mount, settings, removal and release in the standalone ARM service link."""
from collections import Counter
from struct import pack

from eeprom_device import EEPROM
from machine import require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_swap import card
from sd_card import INDEX, RESP, STATUS, reg
from sd_config_tail import MIRROR, UI
from sd_files import FILE, link
from sd_independent import Independent
from sd_main_loop import WRITING
from sd_media import Disk, Register
from sd_names import long_entries, short_entry
from sd_position import ACTIVE, MOUNTED
from sd_power import OK
from sd_reads import DMA
from sd_receiver_retry import Media
from sd_scan import LINE
from sd_uart_upload import cards

PROFILE = b">BED_LEVELING_GRID_SIZE 5\n>cfg_G33_delta_radius 88\n"
SCALARS_AND_STAGING = 3
RADIUS = 0x7e1


def medium(clusters, data):
	volume = card(data, clusters=clusters)
	root = bytearray(volume.blocks[volume.root])
	alias = b"ROBIN_~1TXT"
	rows = long_entries("robin_nano_config.txt", alias)+short_entry(alias, 5, len(data))
	require(len(rows) == 96)
	root[32:128] = rows
	root[128:160] = short_entry(b"PRINT   GCO", 6, 5)
	root[160:192] = short_entry(b"LOCKED  GCO", 0, 0, attr=0x21)
	volume.blocks[volume.root] = bytes(root)
	fat = bytearray(volume.blocks[volume.first])
	link(fat, volume.fat, 6, 0x0fffffff)
	volume.blocks[volume.first] = volume.blocks[volume.first+volume.width] = bytes(fat)
	volume.blocks[volume.data+4] = b"M105\n".ljust(512, b"\0")
	return volume


class Storage:
	def __init__(self, sections, names, clusters, data):
		self.names = names
		self.volume = medium(clusters, data)
		self.pair = Independent(sections, {name: address & ~1 for name, address in names.items()})
		self.m = self.pair.rewrite
		self.pair.reset(bytes(65536))
		self.disk = Disk(self.m, 2, self.volume.blocks, self.volume.total)
		reg(self.pair, STATUS, OK)
		reg(self.pair, RESP, 0x900)

	def call(self, operation, *args):
		# Machine.run checks register preservation, stack balance and return.
		return self.m.run(self.names["openq5_"+operation], args, list(range(13)), 1, 2000000, 0)[0]

	def online(self, operation, *args, fail=None):
		self.disk.fail = fail
		self.m.inputs[INDEX] = Register(self.disk.index)
		self.m.inputs[DMA] = Register(self.disk.transfer)
		return self.call(operation, *args)

	def mount(self, fault=False):
		media = Media(self.disk, "persistent" if fault else "byte", 0)
		with cards(self.pair, [media]):
			require(self.call("mount_card", FILE) == int(not fault))
		require(self.m.read(VOLUMES+4) == VOLUME)
		require(self.m.read(FILE+MOUNTED, 1) == int(not fault))
		if fault:
			require(media.hits and self.disk.transfers[-1] == (False, 0, 1, True))
		else:
			require(self.m.read(VOLUME, 1) == self.volume.fat)

	def remove(self, path, fail=None):
		self.m.write(LINE, path+b"\0")
		return self.online("remove_file", FILE, LINE, fail=fail)

	def release(self):
		require(self.online("release_card", FILE) == 1)
		require(not self.m.read(VOLUMES+4) and not self.m.read(FILE+MOUNTED, 1))
		require(not self.m.read(LOCKS) and not self.m.read(LOCKS+12))


def exercise(s):
	m, disk, v = s.m, s.disk, s.volume
	# Reject a foreign job object and a busy writer before touching the card.
	require(not s.call("mount_card", 0) and not s.call("release_card", 0))
	require(not s.call("remove_file", 0, 0) and not disk.transfers)
	s.mount(fault=True)
	s.mount()
	before = list(disk.transfers)
	m.write(FILE+ACTIVE, 1, 1)
	require(not s.call("mount_card", FILE))
	m.write(FILE+ACTIVE, 0, 1)
	m.write(WRITING, 1, 1)
	require(not s.call("release_card", FILE) and not s.remove(b"PRINT.GCO"))
	m.write(WRITING, 0, 1)
	require(disk.transfers == before and m.read(VOLUMES+4) == VOLUME)

	# Decode the actual EEPROM bus, including the readback into the mirror.
	with EEPROM(m, bytearray(2048)).attach() as chip:
		require(s.online("read_settings", SCALARS_AND_STAGING) == 0)
		require(chip.access == Counter((op, RADIUS+i) for op in ("read", "write") for i in range(4)))
		require(m.cpu.mem_read(UI+0x304, 4) == pack("<f", 5.0))
		require(m.read(MIRROR+RADIUS) == 88 and chip.image[RADIUS:RADIUS+4] == pack("<I", 88))
	require(not m.read(LOCKS) and not m.read(LOCKS+12) and disk.blocks == v.blocks)
	for name in (b"", b"0:/PRINT.GCO", b"LOCKED.GCO", b"ABSENT.GCO"):
		require(not s.remove(name), name)
	require(disk.blocks == v.blocks)

	# A failed directory write must not become a deletion on a later flush.
	require(not s.remove(b"PRINT.GCO", (True, v.root)))
	require(disk.transfers[-1] == (True, v.root, 1, True))
	require(disk.blocks == v.blocks and not m.read(FILE+MOUNTED, 1))
	s.mount()
	require(s.remove(b"1:/PRINT.GCO") == 1)
	require(disk.blocks[v.root][128] == 0xe5 and disk.blocks[v.root][:128] == v.blocks[v.root][:128])
	require(disk.blocks[v.first] == disk.blocks[v.first+v.width] != v.blocks[v.first])
	s.release()
	s.mount()
	require(not s.remove(b"PRINT.GCO"))
	s.release()


def verify(sections, names):
	for clusters in (1000, 5000, 90000):
		exercise(Storage(sections, names, clusters, PROFILE))
		for bad_line in (False, True):
			data = PROFILE+(b">BAD\0VALUE\n" if bad_line else b"")
			s = Storage(sections, names, clusters, data)
			s.mount()
			fail = None if bad_line else (False, s.volume.data+3)
			with EEPROM(s.m, bytearray(2048)).attach() as chip:
				result = s.online("read_settings", SCALARS_AND_STAGING, fail=fail)
				require(result == (4 if bad_line else 3), result)
				require(not chip.access and not s.m.read(MIRROR+RADIUS))
			if fail:
				require(s.disk.transfers[-1] == (*fail, 1, True))
			require(s.disk.blocks == s.volume.blocks)
			s.release()
	return dict(media=3, read_errors=3, invalid_lines=3, failed_mounts=3, failed_deletes=3, removed=3)
