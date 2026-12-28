"""Check when the replacement reader first writes retained settings."""
from struct import pack

import unicorn as uc
from unicorn import arm_const as arm

from board_link import CONFIG_FILE, CONSTRUCTOR
from grid_service_test import Independent, MIRROR, NAMES, PATH, Profile, Volume, card
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from settings_fault_test import LINE, READ
from thermal_board_axes import checksum
from thermal_provider_fields import entry
import thermal_settings_persistence as old

# A read-only profile normally needs no sector write on close. A stale
# handle forces the actual q5_file_validate check to reject the file.
CLOSE = 5
FAULTS = (*old.FAULTS, "close", "zero+close", "second+close")
STOPPED = ("derive_config", "init_heater_channels", "settings_init", "serial_start",
	"printer_setup", "init_timers", "main_loop", "receive_commands")


class Observed(Profile):
	def arm(self, stale):
		self.stale = stale
		self.closed = []
		self.at(self.entries["q5_file_close"], self.closing)

	def closing(self, u, pc, width, user):
		if self.stages != [CONSTRUCTOR, CONFIG_FILE]:
			return
		m = self.m
		self.file = f = u.reg_read(REGS[0])
		require(not self.closed and m.read(f) == m.read(LOCKS) == VOLUME)
		require(m.read(f+4, 2) == m.read(VOLUME+6, 2) and m.read(LOCKS+10, 2) == 1)
		self.before = old.writes(self)
		self.at(u.reg_read(arm.UC_ARM_REG_LR) & ~1, self.returned)
		if self.stale:
			m.write(f+4, m.read(f+4, 2)^1, 2)

	def returned(self, u, pc, width, user):
		m = self.m
		status = u.reg_read(REGS[0])
		self.closed.append(status)
		require(status == (9 if self.stale else 0))
		require(m.read(LOCKS) == m.read(self.file) == (VOLUME if self.stale else 0))
		require(m.read(LOCKS+10, 2) == int(self.stale))
		require(self.before == old.writes(self))


def stopped(b, fault):
	status = {"close": CLOSE, "zero": LINE, "length": LINE, "second": READ}[fault]
	pc = entry("openq5_settings_fault")
	try:
		b.start(0x5c)
	except AssertionError as error:
		require(isinstance(error.__cause__, uc.UcError) and error.__cause__.errno == uc.UC_ERR_INSN_INVALID,
			fault, error, error.__cause__)
		require(b.u.reg_read(arm.UC_ARM_REG_PC) == pc and b.m.read(pc, 2) >> 8 == 0xde)
		require(b.u.reg_read(REGS[0]) == status, fault)
	else:
		raise AssertionError("Expected settings fault", fault)
	require(b.stages == [CONSTRUCTOR, CONFIG_FILE] and b.opens == [(PATH, 1)])
	require(b.visits["q5_file_close"] == 1 and not b.calls["spi_read"])
	require(not any(b.visits["q5_"+name] for name in STOPPED))
	if fault == "second":
		require(b.disk.transfers[-1] == (*b.disk.fail, 1, True))


def observe(sections, entries, fmt, chip, data, fault=""):
	clusters, kind = fmt
	fs, cluster = card(Independent(sections, entries), clusters, kind, data)
	b = Observed(sections, entries, chip, False)
	b.attach_card(Volume(clusters, 1, 0), kind, fs.disks[0].blocks.copy(), False)
	primary = fault.partition("+")[0]
	b.arm(fault.endswith("close"))
	if primary == "second":
		b.disk.fail = (False, fs.data+cluster-1)
	if fault:
		stopped(b, primary)
	else:
		b.start(0x5c)
		require(b.opens == [(name, 1) for name in (PATH, *NAMES)])
		require(b.calls["spi_read"] == 3 and b.visits["q5_init_timers"] == 1)
	require(b.disk.blocks == fs.disks[0].blocks and b.m.read(VOLUMES+4) == VOLUME)
	require(b.closed == ([9] if b.stale else [0]) and not b.m.read(LOCKS+12))
	require(b.m.read(LOCKS) == (VOLUME if b.stale else 0))
	return b


def early(offset, fault):
	data = old.EARLY+(old.OFFSET if offset else b"")+old.TEMP
	primary = fault.partition("+")[0]
	return data if primary == "close" else old.damaged(data, primary)


def baseline(sections, entries):
	# A separate negative control for the immediate-write service. It
	# uses the same close fault as the staged test and executes no
	# fabricated close response. Never select by inspecting the result.
	count = 0
	for fmt in old.CARDS:
		chip = old.seed(sections, entries, fmt)
		for fault in ("close", "zero+close", "second+close"):
			b = observe(sections, entries, fmt, chip, early(True, fault), fault)
			expected = [("nv_write", 0x7a4, b"\x00"), ("nv_write", 0x5b8, pack("<I", 65)),
				("nv_write", 0x7e1, pack("<I", 93)), ("nv_write", 0x7b8, pack("<f", 2.25)),
				("spi", 0x111a, b"Thermal\0")]
			require(b.before == expected == old.writes(b) and b.eeprom == old.apply(chip, expected))
			count += 1
	return dict(seed=2*len(old.CARDS), immediate_close_cases=count)


def unchanged(b, chip):
	# Temporary RAM can contain parsed values. No completed line may
	# touch a device first and then try to compensate after an error.
	require(not b.before and not old.writes(b), b.before, old.writes(b))
	require(not b.calls["nv_write"] and not b.calls["spi_write"])
	require(b.eeprom == chip == checksum(chip))
	require(b.u.mem_read(MIRROR, 1100) == chip[:1100])


def recovered(sections, entries, fmt, chip):
	absent = old.start(sections, entries, fmt, chip, None)
	old.values(absent, 1, 50, 80, 0, 150)
	old.managers(absent, (1, 1))
	require(absent.eeprom == chip and not old.writes(absent))
	require(absent.visits["q5_settings_load"] == 1 and not absent.visits["q5_settings_store"])
	# Start independently from the same stopped chip.
	b = observe(sections, entries, fmt, chip, old.FIX)
	require(not b.before)
	old.values(b, 1, 60, 91, 0, 175)
	old.managers(b, (1, 1))
	expected = bytearray(chip)
	expected[0x5b8] = 60
	expected[0x7e1] = 91
	require(b.eeprom == b.u.mem_read(MIRROR, 2048) == expected)
	require(b.visits["q5_settings_load"] == 1 and not b.visits["q5_settings_store"])
	require(old.writes(b) == [("nv_write", 0x7a4, b"\x01"), ("nv_write", 0x5b8, pack("<I", 60)),
		("nv_write", 0x7e1, pack("<I", 91)), ("nv_write", 0x7b8, bytes(4)), ("spi", 0x111a, b"Fixed\0")])


def verify(sections, entries, directory=None):
	count = 0
	for fmt in old.CARDS:
		chip = old.seed(sections, entries, fmt)
		for offset in (False, True):
			for fault in FAULTS:
				b = observe(sections, entries, fmt, chip, early(offset, fault), fault)
				unchanged(b, chip)
				recovered(sections, entries, fmt, bytes(b.eeprom))
				count += 1
	return dict(seed=2*len(old.CARDS), rejected=count, missing=count, corrected=count)
