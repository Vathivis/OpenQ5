"""Check configured sensor limits where a single ADC count changes the result."""
from pathlib import Path

from machine import REGS, require
from thermal_board_display_interrupt import STATUS, FaultRecord
from thermal_board_profile import check_profile, profile, settings
from thermal_board_test import ROOM, bits, h, pwm

REFERENCE = Path(__file__).with_name("thermal_board_sensor_limits.tsv")
LIMITS = 0x2000a22c+0xf4
BED_ALARM = b"Error:Heated bed exceeded max temperature!\r\n"


def install(unit):
	unit.notices = []

	def sample(cpu, pc, width, data):
		# Supply a repeating four-sample pattern to each DMA channel.
		# Both channels still use the real 64-sample filter and type 1.
		m = unit.m
		phase = m.read(pwm.COUNT) % 4
		for i, counts in enumerate(unit.targets):
			m.write(pwm.SAMPLES+4*i, (counts & ~3)+4*(phase < counts%4), 2)

	def observe(cpu, pc, width, data):
		label = cpu.reg_read(REGS[0])
		if STATUS <= label < STATUS+72:
			unit.notices.append((label-STATUS)//12)

	unit.at(unit.entries["q5_tim4_irq"], sample)
	unit.at(unit.entries["q5_draw_text_at"], observe)
	unit.u.ctl_flush_tb()


def cycle(trial, hot, bed):
	for unit in trial.boards:
		unit.targets = hot, bed
	out = trial.control(hot, bed)
	m = trial.m
	require(m.read(pwm.FILTERED, 2) == hot and m.read(pwm.FILTERED+2, 2) == bed)
	require(m.read(h.FIRST+4, 2) == 4092-hot and m.read(h.BED+4, 2) == 4092-bed)
	return out


def start(trial, image):
	settings(trial, image)
	for unit in trial.boards:
		install(unit)
	# These are test inputs to the emulator's serial parser. Confirm the
	# two configured firmware limits independently of the panel limits.
	require(trial.send("M104 S300") == b"TargetExtr0:275\r\n")
	require(trial.send("M140 S160") == b"TargetBed:110\r\n")


def active(m, errors):
	require(m.read(h.ERRORS, 1) == errors and m.read(h.DEBUG, 1) == 6)
	require(m.read(h.FIRST+12) == bits(275) and m.read(h.BED+12) == bits(110))
	require(not m.read(LIMITS, 1))


def stopped(trial, flags, notice):
	m = trial.m
	require(m.read(h.ERRORS, 1) == 10 and m.read(h.DEBUG, 1) == 14)
	require(not m.read(h.DUTY, 2) and not m.read(h.FIRST+12) and not m.read(h.BED+12))
	require(m.cpu.mem_read(LIMITS, 7) == bytes([1, *flags]))
	require(all(unit.notices and set(unit.notices) == {notice} for unit in trial.boards))


def upper(trial, channel):
	m = trial.m
	for index in range(1, 6):
		require(not cycle(trial, 131, 2064))
		active(m, 0)
		if index == 4:
			require(trial.send("M105") == b"T:274.74 /275 B:110.00 /110 B@:0 @:46\r\n")
	# The label changes the live reading after the range check. The
	# classifier always reads the next ADC input before checking again.
	require(trial.send("M105") == b"T:276.74 /275 B:110.00 /110 B@:0 @:46\r\n")
	values = (131, 2063) if channel else (130, 2064)
	for index in range(1, 11):
		require(not cycle(trial, *values))
		active(m, index)
		if index == 1:
			expected = (b"T:274.74 /275 B:110.03 /110 B@:0 @:46\r\n" if channel
				else b"T:275.26 /275 B:110.00 /110 B@:0 @:0\r\n")
			require(trial.send("M105") == expected)
		if index == 9:
			trial.send("M105")
	out = cycle(trial, *values)
	require(out.startswith(BED_ALARM) == bool(channel))
	require(b"working marked defect" in out and b"Disabling all heaters" in out)
	flags = [0]*6
	flags[4 if channel else 1] = 1
	stopped(trial, flags, 4 if channel else 1)
	require(cycle(trial, *values) == (BED_ALARM if channel else b""))
	require(not m.read(pwm.LATCH, 2))


def shared_counter(trial, kind):
	m = trial.m
	high = kind == "both high"
	if high:
		values = 130, 2063
		notices = [1, 4]
	else:
		require(not cycle(trial, 4044, 4044))
		active(m, 0)
		require(trial.send("M105") == b"T:-9.77 /275 B:-9.77 /110 B@:255 @:255\r\n")
		values = (ROOM if kind == "bed low" else 4045, ROOM if kind == "tool low" else 4045)
		notices = [i*3 for i, count in enumerate(values) if count == 4045]
	for errors in range(len(notices), 11, len(notices)):
		require(not cycle(trial, *values))
		active(m, errors)
		require(m.read(h.DUTY, 2) == (0 if high else 65535))
		if errors in (len(notices), 5, 10):
			text = trial.send("M105")
			require(text.count(b"-10.08") == (0 if high else len(notices)))
	output = cycle(trial, *values)
	require(output.count(b"Disabling all heaters") == 1)
	require((BED_ALARM in output) == high)
	# If both channels fail at once the report runs after flagging the
	# first one. The second flag is set later in the same service.
	if len(notices) == 2:
		require(b"Other:: working marked defect\r\nheated bed: working\r\n" in output)
		require(m.read(h.FIRST+0x48, 1) & 8 and m.read(h.BED+0x48, 1) & 8)
	stopped(trial, [int(i in notices) for i in range(6)], notices[0])
	require(cycle(trial, *values) == (BED_ALARM if high else b""))
	require(not m.read(pwm.LATCH, 2))


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = FaultRecord(sections, entries, raw, offsets)
	image = profile(record)
	for kind in ("tool high", "bed high", "both high", "tool low", "bed low", "both low"):
		with record.connected(int(kind.startswith("bed")), kind, image, 0xff) as trial:
			start(trial, image)
			if kind in ("tool high", "bed high"):
				upper(trial, kind == "bed high")
			else:
				shared_counter(trial, kind)
			require(not trial.unit.writes and trial.unit.eeprom == image)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
