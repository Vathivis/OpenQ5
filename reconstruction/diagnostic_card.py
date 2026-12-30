"""Model the F103 SDIO registers. Reject every command outside the read-only protocol."""
from struct import pack_into, unpack_from

from diagnostic_f103 import check

SD = 0x40018000
AHB = 0x40021014
RCA = 0x72540000
CHECKING = b"SD CHECKING LBA0\r\n"
ALLOWED = {0: 0, 8: 0x1aa, 55: 0, 41: 0x40ff8000, 2: 0, 3: 0, 9: RCA, 7: RCA, 13: RCA, 16: 512, 17: 0}


class Card:
	def __init__(self, board):
		self.board = board
		self.scenario = "empty"
		self.commands = []
		self.sectors = {}
		self.addresses = []
		self.fail_lba = None
		self.flags = 0
		self.words = self.starts = 0
		self.reading = False

	def write(self, addr, width, value):
		if not SD <= addr <= SD+0x80:
			return False
		b = self.board
		check(width == 4 and b.get(AHB) & 0x400 and not b.get(AHB) & 3)
		offset = addr-SD
		if offset == 0x38:
			self.flags &= ~value
		elif offset == 0:
			check(value in (0, 3))
			if value:
				self.commands.clear()
				self.addresses.clear()
				self.words = 0
				self.starts += 1
		elif offset == 4:
			check(value in (0, 0x126))
		elif offset == 0x2c:
			check(value in (0, 0x93), "SDIO must not transmit", hex(value))
			if value:
				check(b.get(SD+0x28) == 512 and b.get(SD+0x24) == 100000)
			self.reading = False
		elif offset == 12 and value:
			self.request(value)
		else:
			check(offset in (8, 12, 0x24, 0x28, 0x3c) and (offset != 0x3c or not value),
				"Unexpected SDIO write", hex(offset), value)
		return True

	def request(self, value):
		b = self.board
		scenario = self.scenario
		index = value & 63
		arg = b.get(SD+8)
		if index == 17:
			unit = 512 if scenario == "sdsc" else 1
			lba, extra = divmod(arg, unit)
			check(not extra and (lba in self.sectors if self.sectors else lba == 0),
				"Unexpected SD address", hex(arg))
			self.addresses.append(lba)
			self.words = 0
		else:
			check(index in ALLOWED and arg == ALLOWED[index], "Forbidden SD command", index)
		expected = 0 if index == 0 else 0xc0 if index in (2, 9) else 0x40
		check(value == (0x400 | expected | index))
		check(b.get(SD) == 3 and b.get(SD+4) == 0x126)
		check(b.get(0x40011004) & 0xfffff == 0xb888b and b.get(0x40011400) & 0xf00 == 0xb00)
		self.commands.append(index)
		self.flags = 128 if index == 0 else 64
		self.index, self.reply = index, 0
		if index == 8:
			self.reply = 0x1bb if scenario == "voltage" else 0x1aa
			if scenario == "empty":
				self.flags = 4
			if scenario == "stalled":
				self.flags = 0
		elif index == 55:
			self.reply = 0 if scenario == "no_app" else 32
		elif index == 41:
			self.flags = 1  # R3 carries no CRC.
			self.reply = 0x00ff8000
			if scenario != "waiting" and self.commands.count(41) >= 2:
				self.reply |= 0x80000000 if scenario in ("sdsc", "length") else 0xc0000000
		elif index == 2:
			if scenario == "cid_crc":
				self.flags = 1
		elif index == 3:
			self.reply = 0 if scenario == "rca" else RCA
		elif index == 7 and scenario == "locked":
			self.reply = 1 << 31
		elif index == 13:
			self.reply = 0x700 if scenario == "busy" else 0x900
			if scenario == "wrong_index":
				self.index = 9
		elif index == 16:
			if scenario == "length":
				self.flags = 4
		elif index == 17:
			check(b.get(SD+0x2c) == 0x93)
			self.flags = 4 if scenario == "read_cmd" or lba == self.fail_lba else 64
			self.reading = self.flags == 64

	def read(self, addr, width):
		if not SD <= addr <= SD+0x80:
			return False
		check(width == 4 and self.board.get(AHB) & 0x400)
		offset = addr-SD
		if offset == 0x10:
			value = self.index
		elif offset == 0x14:
			value = self.reply
		elif offset == 0x34:
			value = self.flags
			if self.reading:
				total = 127 if self.scenario == "short" else 129 if self.scenario == "extra" else 128
				if self.words >= 9 and self.scenario in ("crc", "timeout", "overrun", "start"):
					value |= {"crc": 2, "timeout": 8, "overrun": 32, "start": 512}[self.scenario]
				elif self.scenario != "hang":
					if self.words < total:
						value |= 1 << 21
					# Completion can precede the final FIFO read.
					if self.words >= total-1:
						value |= 0x500
		elif offset == 0x80:
			check(self.reading and self.words < 128)
			value = self.words
			if self.sectors:
				value = unpack_from("<I", self.sectors[self.addresses[-1]], self.words*4)[0]
			elif self.words == 127 and self.scenario != "raw":
				value |= 0xaa550000
			self.words += 1
		else:
			raise AssertionError(("Unexpected SDIO read", hex(offset)))
		self.board.put(addr, value, width)
		return True


def tests(board, raw, names):
	cases = {
		"hc": "SDHC LBA0 OK 55AA", "sdsc": "SDSC LBA0 OK 55AA", "raw": "SDHC LBA0 OK RAW",
		"empty": "SD NO V2 RESPONSE", "voltage": "SD VOLTAGE ERROR", "no_app": "SD INIT ERROR",
		"stalled": "SD NO V2 RESPONSE", "waiting": "SD NOT READY", "cid_crc": "SD ID ERROR",
		"rca": "SD SELECT ERROR", "locked": "SD SELECT ERROR", "busy": "SD BUSY",
		"wrong_index": "SD STATUS ERROR", "length": "SD BLOCK SIZE ERROR",
		"read_cmd": "SD READ COMMAND ERROR", "crc": "SD READ ERROR", "timeout": "SD READ ERROR",
		"overrun": "SD READ ERROR", "start": "SD READ ERROR", "short": "SD SHORT READ",
		"extra": "SD EXTRA DATA", "hang": "SD READ TIMEOUT",
	}
	b = board(raw, names)
	b.exchange()
	check(not b.card.starts and not b.get(AHB) & 0x400)
	observed = set()
	for key, result in (*cases.items(), ("hc", cases["hc"])):
		b.card.scenario = key
		count = b.card.starts
		reply = b.exchange(b"SD?\r\n", budget=16000000)
		check(reply == CHECKING+result.encode()+b"\r\nok\r\n", key, reply)
		check(b.card.starts == count+1 and not b.get(AHB) & 0x400)
		check(all(not b.get(SD+i) for i in (0, 4, 12, 0x2c, 0x3c)))
		observed.update(b.card.commands)
		if key in ("hc", "sdsc", "raw"):
			check(b.card.commands == [0, 8, 55, 41, 55, 41, 2, 3, 9, 7, 13]+[16]*(key == "sdsc")+[17])
			check(b.card.words == 128)
		check(b.exchange(b"M115\n").startswith(b"FIRMWARE_NAME:OpenQ5 F103 "))
	check(observed == set(ALLOWED))
	b = board(raw, names, display=0x9341)
	b.exchange()
	check(not b.card.starts)
	before = b.panel.png()
	b.card.scenario = "hc"
	check(b.exchange(b"SD?\n") == CHECKING+b"SDHC LBA0 OK 55AA\r\nok\r\n")
	check(b.panel.png() != before)
	check(b.exchange(b"LCD?\n") == b"LCD ID:9341 320X240\r\nok\r\n")
	return dict(success=5, failures=len(cases)-3, sector_bytes=512, commands=sorted(observed))

def filesystem(card, *, base=2048, spc=8, size=1024, test_only=False):
	"""Known FAT32 layout. Reads of the dummy update file are forbidden."""
	total = 32+2*1024+100000*spc
	start = base+32+2*1024
	card.sectors = sectors = {}
	card.fail_lba = None
	if base:
		mbr = sectors[0] = bytearray(512)
		mbr[510:] = b"\x55\xaa"
		mbr[450] = 0x0c
		pack_into("<II", mbr, 454, base, total)
	boot = sectors[base] = bytearray(512)
	boot[:3] = b"\xeb\x58\x90"
	boot[510:] = b"\x55\xaa"
	pack_into("<HBHB", boot, 11, 512, spc, 32, 2)
	pack_into("<IIHHI", boot, 32, total, 1024, 0, 0, 2)

	def entry(sector, offset, name, attr, cluster, length):
		check(len(name) == 11)
		sector[offset:offset+11] = name
		sector[offset+11] = attr
		pack_into("<H", sector, offset+20, cluster >> 16)
		pack_into("<HI", sector, offset+26, cluster & 65535, length)

	fat = sectors[base+32] = bytearray(512)
	pack_into("<I", fat, 8, 7)
	for i in range(spc):
		sectors[start+i] = bytearray(b"\xe5"+bytes(31))*16
	root = sectors[start]
	for i, flag in enumerate((0x0f, 0x08, 0x10)):
		entry(root, i*32, b"Q5      CFG", flag, 101, 2)
	entry(root, 96, b"ROBIN_~1CUR", 0x20, 200, 38956)
	entry(root, 128, b"Q5TEST  TXT", 0x20, 10, 9)
	second = sectors[start+5*spc] = bytearray(512)
	if test_only:
		sectors[start+8*spc] = bytearray(b"one\ntwo\n.").ljust(512, b"\n")
	else:
		entry(second, 0, b"Q5      CFG", 0x20, 70000, size)
		sectors[start+69998*spc] = bytearray(b"M17\nM104 S230\n".ljust(512, b"x"))
	return start


def volumes(board, raw, names):
	b = board(raw, names)
	b.exchange()
	c = b.card
	attempts = 0

	def scan(expected):
		nonlocal attempts
		attempts += 1
		reply = b.exchange(b"FILES?\n", budget=16000000)
		check(reply == b"SD CHECKING FAT32\r\n"+expected.replace("\n", "\r\n").encode()+b"\r\nok\r\n",
			expected, reply)
		check(c.starts == attempts and not b.get(AHB) & 0x400)
		check(not any(b.get(SD+i) for i in (0, 4, 12, 0x2c, 0x3c)))
		check(b.exchange(b"REPORT?\n").endswith(b"LAST SD TEST\r\n"+reply.split(b"\r\n", 1)[1]))
		check(c.starts == attempts)

	for base, spc, scenario in ((2048, 8, "hc"), (0, 1, "sdsc")):
		c.scenario = scenario
		start = filesystem(c, base=base, spc=spc)
		scan("SD SAMPLE OK\nFAT32 ROOT FILES 3\nQ5.CFG 1024 BYTES\nQ5.CFG 512 B  LF 2")
		check(c.addresses == [0]+([base] if base else [])+list(range(start, start+spc))
			+[base+32, start+5*spc, start+69998*spc])
		check(c.commands.count(16) == int(scenario == "sdsc"))
	c.scenario = "hc"
	start = filesystem(c, test_only=True)
	scan("SD SAMPLE OK\nFAT32 ROOT FILES 2\nQ5.CFG ABSENT\nQ5TEST.TXT 9 B  LF 2")
	c.sectors[start][128] = 0
	scan("SD ROOT OK\nFAT32 ROOT FILES 1\nQ5.CFG ABSENT")
	check(c.addresses == [0, 2048, start])
	filesystem(c, size=0)
	scan("SD ROOT OK\nFAT32 ROOT FILES 3\nQ5.CFG 0 BYTES\nQ5.CFG EMPTY")
	filesystem(c, size=4)
	scan("SD SAMPLE OK\nFAT32 ROOT FILES 3\nQ5.CFG 4 BYTES\nQ5.CFG 4 B  LF 1")
	check(c.commands.count(17) == 13)
	c.fail_lba = start+69998*8
	scan("SD READ COMMAND ERROR\nFAT32 ROOT FILES 3\nQ5.CFG 4 BYTES")
	c.fail_lba = start
	scan("SD READ COMMAND ERROR")
	c.fail_lba = 2080
	scan("SD READ COMMAND ERROR")
	c.fail_lba = 2048
	scan("SD READ COMMAND ERROR")
	for lba, pos, value, error in (
			(0, 510, 0, "NO SIGNATURE"), (0, 450, 7, "NEED FAT32"),
			(0, 454, 0xffffffff, "BAD PARTITION"), (2048, 13, 3, "BAD FAT32"),
			(2048, 32, 0xffffffff, "BAD FAT32"), (2048, 36, 1, "BAD CAPACITY"),
			(2048, 40, 0x0082, "BAD FAT INDEX"), (2048, 44, 1, "BAD ROOT CHAIN"),
			(2080, 8, 0x0ffffff7, "BAD ROOT CHAIN"), (2080, 8, 2, "ROOT SCAN LIMIT")):
		filesystem(c)
		entry = c.sectors[lba]
		length = min(4, 512-pos) if pos not in (450, 13) else 1
		entry[pos:pos+length] = value.to_bytes(length, "little")
		scan("SD "+error)
	filesystem(c)
	pack_into("<H", c.sectors[start+40], 20, 0xffff)
	scan("SD BAD FILE CLUSTER\nFAT32 ROOT FILES 3\nQ5.CFG 1024 BYTES")
	filesystem(c)
	pack_into("<I", c.sectors[2080], 8, 0x0fffffff)
	c.sectors[start][128] = 0xe5
	scan("SD ROOT OK\nFAT32 ROOT FILES 1\nQ5.CFG ABSENT")
	return dict(scans=attempts, layouts=2, maximum_file_bytes=512, no_update_reads=True)
