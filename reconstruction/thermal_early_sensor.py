"""Check early OpenQ5 rejection of active missing tables, before any heater setup."""
import unicorn as uc
from unicorn import arm_const as arm

from board_link import CONFIG_FILE, CONSTRUCTOR
from grid_service_test import Independent, MIRROR, PATH, Profile, UI, Volume, card
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from thermal_board_axes import checksum
from thermal_board_test import ROOM, ThermalBoard, bits, h, link, pwm
from thermal_provider_fields import entry
from thermal_settings_persistence import CARDS, start, writes
from thermal_settings_sensor_guard import ABSENT, ACTIVE, DISABLED, HEATERS, KEYS, run
from thermal_settings_staged import STOPPED
from thermal_tune_boundary import sets

FAULT = 7
CHANGES = b">cfg_set_pla_bed_temp 65\n>message_version:Sensor check\n"
NEVER = (*STOPPED, "assign_adc_channels", "systick_init", "manage_heaters", "pid_autotune",
	"read_temperature", "pwm_and_adc", "tim4_irq", "resume_reopen", "load_resume_file")


def settings(case, code):
	channel, tools, bed = case
	return (f">NUM_EXTRUDER {tools}\n>HAVE_HEATED_BED {bed}\n>{KEYS[channel]} {code}\n").encode()


def save(unit, case, code):
	# Edit the retained fields using the real receiver and M206. The
	# running board remains on its original tool and sensor records.
	channel, tools, bed = case
	expected = bytearray(unit.eeprom)
	fields = [(0x698, tools), (0x69c, bed)]
	fields.extend((0x670+4*i, code if i == channel else 1) for i in range(3))
	for at, value in fields:
		if expected[at] == value:
			continue
		unit.send(f"M206 T0 P{at} S{value}\n".encode())
		expected[at] = value
		require(b"SelectExtruder:0" in unit.uart[-1] and writes(unit) == [("nv_write", at, bytes([value]))])
		require(unit.eeprom == expected == unit.u.mem_read(MIRROR, 2048))
		require(unit.m.read(h.CONFIG+5, 3) == 0x010101 and unit.m.read(h.CONFIG+0x74, 2) == 0x0101)
	require(unit.eeprom == checksum(expected))
	return bytes(unit.eeprom)


def reject(sections, entries, fmt, chip, case, code, data):
	clusters, kind = fmt
	fs, _ = card(Independent(sections, entries), clusters, kind, data)
	unit = Profile(sections, entries, chip, False)
	unit.attach_card(Volume(clusters, 1, 0), kind, fs.disks[0].blocks.copy(), False)
	u, m = unit.u, unit.m
	outcomes = []

	def entered(cpu, pc, width, name):
		def returned(cpu, pc, width, user):
			outcomes.append((name, cpu.reg_read(REGS[0])))
		unit.at(cpu.reg_read(arm.UC_ARM_REG_LR) & ~1, returned)

	for name in ("open", "close"):
		unit.at(unit.entries["q5_file_"+name], entered, name)
	u.ctl_flush_tb()
	try:
		unit.start(0x5c)
	except AssertionError as error:
		require(isinstance(error.__cause__, uc.UcError) and error.__cause__.errno == uc.UC_ERR_INSN_INVALID,
			error, error.__cause__)
		pc = entry("openq5_settings_fault")
		require(u.reg_read(arm.UC_ARM_REG_PC) == pc and m.read(pc, 2) >> 8 == 0xde)
		require(u.reg_read(REGS[0]) == FAULT)
	else:
		raise AssertionError("Startup accepted a missing active sensor", case, code)
	channel, tools, bed = case
	require(m.read(UI+0x221+channel, 1) == code and m.read(UI+0x290, 2) == (tools | bed << 8))
	require(unit.stages == [CONSTRUCTOR, CONFIG_FILE] and unit.opens == [(PATH, 1)])
	require(outcomes == ([("open", 4)] if data is None else [("open", 0), ("close", 0)]), outcomes)
	require(unit.visits["q5_file_close"] == int(data is not None))
	require(not any(unit.visits["q5_"+name] for name in NEVER))
	require(m.read(VOLUMES+4) == VOLUME and not m.read(LOCKS) and not m.read(LOCKS+12))
	require(unit.disk.blocks == fs.disks[0].blocks and unit.eeprom == chip)
	require(not writes(unit) and not unit.calls["spi_read"] and not unit.calls["spi_write"])
	require(not m.read(h.DUTY, 3) and not m.read(pwm.LATCH, 3) and not sets(m))
	require(not any(m.read(heater+12) for heater in HEATERS))
	require(link.pulses(m.events) == (0, 0, 0, 0))
	return unit


def accepted(sections, entries, fmt, chip, case, code, data):
	# The affected sensor is inactive, or a later setting supplied code 1.
	channel, tools, bed = case
	unit = start(sections, entries, fmt, chip, data)
	m = unit.m
	require(unit.eeprom == chip and not writes(unit))
	require(m.read(UI+0x221+channel, 1) == code and m.read(UI+0x290, 2) == (tools | bed << 8))
	active = list(range(tools))+([2] if bed else [])
	require(channel not in active or code == 1)
	require(m.read(h.DERIVED+0x34, 1) == len(active))
	for slot, index in enumerate(active):
		require(m.read(h.TABLE+4*slot) == HEATERS[index] and m.read(HEATERS[index]+1, 1) == 1)
	unit.send(b"M105\n")
	require(unit.uart[-1].startswith(b"M105\nok 0\r\nT:0.00 /0"))
	require(run(unit, False) == [HEATERS[index] for index in active])
	require(not m.read(h.DUTY, 3) and not m.read(pwm.LATCH, 3) and not sets(m))
	require(unit.eeprom == chip)
	return unit


def live_controls(sections, entries, fmt, chip):
	# Check the stock selector and the two valid neighbors of types 5 to 7.
	for code in (1, 4, 8):
		data = settings((0, 1, 1), code)
		unit = start(sections, entries, fmt, chip, data)
		m = unit.m
		require(m.read(h.FIRST+1, 1) == code and m.read(h.BED+1, 1) == 1)
		require(run(unit, False) == [h.FIRST, h.BED])
		require(not m.read(h.DUTY, 2) and not sets(m))
		require(unit.eeprom == chip)
		if code == 1:
			unit.send(b"M104 S200\n")
			unit.send(b"M140 S65\n")
			for i in range(2):
				ThermalBoard.elapsed(unit, ROOM, ROOM)
				require(m.read(h.DUTY, 2) == 0xffff and m.read(pwm.LATCH, 2) == i*0xffff)
				require(bool(sets(m)) == bool(i))
			unit.send(b"M104 S0\n")
			unit.send(b"M140 S0\n")
			for _ in range(2):
				ThermalBoard.elapsed(unit, ROOM, ROOM)
			require(not m.read(h.DUTY, 2) and not m.read(pwm.LATCH, 2))
			require(not sets(m) and not m.read(h.FIRST+12) and not m.read(h.BED+12))


def verify(sections, entries, directory=None):
	rejections = inactive = repaired = controls = 0
	for i, code in enumerate(ABSENT):
		fmt = CARDS[i % len(CARDS)]
		seed = start(sections, entries, fmt, bytes(2048), None)
		chip = bytes(seed.eeprom)
		for case in ACTIVE:
			# A file can stage both EEPROM and SPI changes before selecting
			# the invalid input. Neither may be issued on rejection.
			unit = reject(sections, entries, fmt, chip, case, code, CHANGES+settings(case, code))
			require(unit.m.read(UI+0x64) == bits(65))
			old = save(seed, case, code)
			reject(sections, entries, fmt, old, case, code, None)
			rejections += 2
			# A correction in the file wins over both the retained field
			# and the earlier occurrence in this file. The chip stays intact.
			accepted(sections, entries, fmt, old, case, 1, settings(case, code)+settings(case, 1))
			repaired += 1
		for case in DISABLED:
			channel, tools, bed = case
			accepted(sections, entries, fmt, chip, case, code, settings(case, code))
			old = save(seed, case, code)
			accepted(sections, entries, fmt, old, case, code, None)
			inactive += 2
			# Changing only the active set makes the retained value live.
			key = b">NUM_EXTRUDER 2\n" if channel == 1 else b">HAVE_HEATED_BED 1\n"
			live = (channel, 2 if channel == 1 else tools, 1)
			reject(sections, entries, fmt, old, live, code, key)
			rejections += 1
		if i < len(CARDS):
			live_controls(sections, entries, fmt, chip)
			controls += 3
	require((rejections, inactive, repaired, controls) == (66, 36, 24, 9))
	return dict(blocked=rejections, disabled=inactive, corrected=repaired, normal=controls)
