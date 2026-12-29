"""Test the OpenQ5 response to a broken profile before the Q5 initializes motion."""
from io import BytesIO

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import build
import profile_provider_test
from board_link import CONFIG_FILE, CONSTRUCTOR
from grid_service_test import Independent, Profile, UI, Volume, bits, card, check_motion
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_profile import PATH

OPEN, READ, LINE, CAPACITY = 2, 3, 4, 6
PART = b">EXT0_STEPS_PER_MM 123\n"
VALID = b">DRIVE_SYSTEM 3\n>ZAXIS_STEPS_PER_MM 80\n>EXT0_STEPS_PER_MM 367\n>MIN_EXTRUDER_TEMP 175\n"


def failed(sections, entries, address, clusters, kind, scenario, status, data):
	fs, cluster = card(Independent(sections, entries), clusters, kind, data)
	volume = Volume(clusters, 1, 0)
	blocks = fs.disks[0].blocks.copy()
	if scenario == "format":
		blocks[0] = bytes(512)
	b = Profile(sections, entries, bytes(2048), False)
	b.attach_card(volume, kind, blocks, False)
	if scenario in ("boot", "root"):
		b.disk.fail = (False, 0 if scenario == "boot" else volume.root)
	if status == READ:
		b.disk.fail = (False, fs.data+cluster-2+int(scenario == "second"))
	try:
		b.start(0x5a)
	except AssertionError as error:
		# A missing symbol, timeout, invalid memory access or unrelated
		# fault cannot satisfy this test. Require this precise UDF in ARM.
		require(isinstance(error.__cause__, uc.UcError) and error.__cause__.errno == uc.UC_ERR_INSN_INVALID,
			scenario, error, error.__cause__)
		require(b.u.reg_read(arm.UC_ARM_REG_PC) == address and b.u.reg_read(REGS[0]) == status, scenario)
		require(b.m.read(address, 2) >> 8 == 0xde)
	else:
		raise AssertionError("Startup accepted a damaged settings file", scenario)
	require(b.stages == [CONSTRUCTOR, CONFIG_FILE] and b.opens == [(PATH, 1)])
	require(b.disk.blocks == blocks and b.m.read(VOLUMES+4) == VOLUME)
	require(not b.m.read(LOCKS) and not b.m.read(LOCKS+12))
	require(b.visits["q5_file_close"] == int(status != OPEN))
	require(not any(b.visits["q5_"+name] for name in ("derive_config", "init_heater_channels",
		"serial_start", "printer_setup", "init_timers", "main_loop", "receive_commands")))
	require(not b.calls["spi_read"] and not b.calls["spi_write"])
	if b.disk.fail is not None:
		require(b.disk.transfers[-1] == (*b.disk.fail, 1, True), scenario)
	if scenario in ("second", "length", "zero"):
		# The first line took effect in live RAM. It must not be used by
		# the motion setup or silently carried to a later clean start.
		require(b.m.read(UI+0x234) == bits(123))
	return b.eeprom


def comments(sections, entries, provider, clusters, kind):
	# The tail looks for a key at any offset. A disabled line, a trailing
	# comment or a comment split over two reads must not activate it.
	plain = b">cfg_insert_det_module 1\n>message_version:ok"
	data = (b"#>cfg_hardware_test_enable 1\r\n" + b" "*96 +
		b"# >cfg_insert_det_module 0\n>cfg_insert_det_module 1#>cfg_insert_det_module 0\r\n"
		b">message_version:ok# >cfg_hardware_test_enable 1")
	read = profile_provider_test.test_card
	expected = read(sections, entries, provider, plain, clusters, kind)
	ui, mirror, _, events = expected
	require(ui[0x1e1] == mirror[0x778] == 1 and not ui[0x1ec])
	require(events == [("store", 0x778, 1, b"\x01"), ("spi", 0x111a, b"ok\0")])
	require(read(sections, entries, provider, data, clusters, kind) == expected)


def verify(sections, entries):
	elf = ELFFile(BytesIO((build.OUT/Profile.executable).read_bytes()))
	names = build.symbols(elf)
	address = names["openq5_settings_fault"] & ~1
	# Seven 205-byte records followed by one 101-byte record fill the
	# queue exactly. One extra input byte must prevent every write.
	text = [bytes([65+i])*200 for i in range(7)] + [b"H"*96]
	full = b"\n".join(b">message_version:"+v for v in text)
	require(sum(len(v)+5 for v in text) == 1536)
	cases = (("format", OPEN, None), ("boot", OPEN, None), ("root", OPEN, None),
		("first", READ, VALID), ("second", READ, PART.ljust(512)+b"\n"+VALID),
		("zero", LINE, PART+b"# bad\0line\n"), ("length", LINE, PART+b"#"*740+b"\n"))
	for clusters, kind in ((1000, 1), (7000, 2), (70000, 2)):
		comments(sections, entries, names["openq5_resume"] & ~1, clusters, kind)
		ui, mirror, changed, events = profile_provider_test.test_card(
			sections, entries, names["openq5_resume"] & ~1, full, clusters, kind)
		require(not any(ui) and not any(mirror) and not changed)
		require(events == [("spi", 0x111a, v+b"\0") for v in text])
		failed(sections, entries, address, clusters, kind, "capacity", CAPACITY, full+b"H")
		for scenario, status, data in cases:
			chip = failed(sections, entries, address, clusters, kind, scenario, status, data)
		# Reboot with the retained EEPROM after the last failure.
		# A UTF-8 signature precedes the first real key. Leave the last
		# line unterminated and exercise the full 740-byte comment limit.
		first, rest = VALID.split(b"\n", 1)
		data = b"\xef\xbb\xbf"+first+b"\n"+b"#"*739+b"\n"+rest.rstrip(b"\n")
		fs, _ = card(Independent(sections, entries), clusters, kind, data)
		b = Profile(sections, entries, chip, True)
		b.attach_card(Volume(clusters, 1, 0), kind, fs.disks[0].blocks, False)
		b.start(0x5a)
		check_motion(b, (80, 80, 80, 367), 175)
		require(b.calls["spi_read"] == 3 and b.visits["q5_init_timers"] == 1)
	return dict(stopped=3*len(cases), restarted=3, capacity=3, over_capacity=3)
