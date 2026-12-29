"""Model the F103 SDIO registers. Reject every command outside the read-only protocol."""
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
		check(index in ALLOWED and b.get(SD+8) == ALLOWED[index], "Forbidden SD command", index)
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
			self.flags = 4 if scenario == "read_cmd" else 64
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
			if self.words == 127 and self.scenario != "raw":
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
