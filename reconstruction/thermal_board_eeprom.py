"""Check both thermal PID records through the GPIO EEPROM device from reset."""
from contextlib import contextmanager, ExitStack
from pathlib import Path
from struct import pack

from unicorn import arm_const as arm

from board_devices import Devices, PanelResources, check_start
from machine import FLASH, Machine, require
from reports import output
import thermal_board_pid as pid
from thermal_board_test import ThermalBoard, Trial, h, periodic, pwm, ROOM, TIM4

REFERENCE = Path(__file__).with_name("thermal_board_eeprom.tsv")


class ThermalDevices(Devices):
	elapsed = ThermalBoard.elapsed
	checkpoint = None

	def watch(self):
		# Observe the existing chip decoder. Keep its select, address, data,
		# acknowledge and stop handling intact.
		self.writes = []
		chip = self.chip
		decode = chip.command

		def observe(value):
			if chip.stage == "data":
				self.writes.append((chip.address, chip.image[chip.address], value))
			decode(value)

		chip.command = observe

	def before(self, name, callback):
		# Stop outside the IRQ handlers. An emu_start nested in the code
		# hook can cut short a long foreground EEPROM transaction.
		def stop(u, pc, size, data):
			if self.resuming:
				self.resuming = False
			else:
				self.suspended = True
				u.emu_stop()

		require(self.checkpoint is None)
		self.resuming = False
		self.checkpoint = self.entries["q5_"+name], callback
		self.at(self.checkpoint[0], stop)
		self.u.ctl_flush_tb()

	def run_to_poll(self, start):
		if self.checkpoint is None:
			return super().run_to_poll(start)
		pc, callback = self.checkpoint
		self.paused = False
		while True:
			self.suspended = False
			self.u.emu_start(start, 0, **self.limits)
			if not self.suspended:
				break
			require(self.u.reg_read(arm.UC_ARM_REG_PC) == pc and not self.paused)
			callback(self)
			self.resuming = True
			start = pc | 1
		require(self.paused and not self.resuming and not any(self.m.inputs.values()))
		self.uart.append(output(self.m))


class DeviceTrial(Trial):
	def check(self, action):
		for unit in self.boards:
			require(not unit.calls and unit.chip.stage == "idle")
			require(unit.chip.access == self.unit.chip.access and unit.writes == self.unit.writes)
		return super().check(action)


class DeviceRecord(pid.Record):
	def __init__(self, sections, entries, raw, offsets):
		super().__init__(sections, entries, raw, offsets)
		self.resources = PanelResources(Machine(sections, {}), entries)

	@contextmanager
	def connected(self, channel, label, image=bytes(2048), fill=0x5a):
		sections, entries, raw, offsets = self.arguments
		boards = [ThermalDevices(sections, entries, image, True)]
		if raw is not None:
			stock = {name: FLASH+off for name, off in offsets.items()}
			boards.insert(0, ThermalDevices(None, stock, image, True, raw))
		with ExitStack() as pool:
			for unit in boards:
				# The periodic fan label uses a separate format from the
				# initial home page. Supply it to both panel instances.
				pool.enter_context(unit.attach(self.resources, 0xee, labels={FLASH+0x254c8: b"%3d\0"}))
				unit.start(fill)
				if not any(image):
					check_start(unit, 0xee, True)
				unit.watch()
			trial = DeviceTrial(boards, self.rows, f"{channel}\t{label}")
			self.trials.append(trial)
			yield trial
		for unit in boards:
			unit.m.events.clear()


def calibrate(trial, channel):
	require(not trial.control(ROOM, ROOM))
	expected = [255, 0, 254, 0, 170, 0, 114, 0, 78, 0, 54, 0]

	def service(unit):
		m = unit.m
		if m.read(h.TUNE, 1) == 255:
			return
		index = unit.intervals
		require(m.read(h.TUNE, 1) == channel and index < len(expected))
		require(m.read(h.DUTY+channel, 1) == expected[index])
		hot, bed = pid.READINGS[index%2]
		m.write(pwm.SAMPLES, pack("<4H", hot, 13, bed, 27))
		m.write(h.TICK, m.read(h.TICK)+pid.DWELLS[channel][index%2])
		for _ in range(256):
			m.write(TIM4+16, 1, 2)
			unit.interrupt("tim4_irq")
		require(m.read(pwm.LATCH+channel, 1) == expected[index])
		unit.intervals += 1

	for unit in trial.boards:
		unit.intervals = 0
		unit.before("poll_ui_event", service)
	before = bytes(trial.unit.eeprom)
	out = trial.send(f"M303 S{60 if channel else 200} P{channel} R5 X1")
	require(out.startswith(b"Info:PID Autotune start\r\n") and b"PID Autotune finished" in out)
	require(out.count(b" Classic PID") == 3 and all(u.intervals == 12 for u in trial.boards))
	m = trial.m
	require(m.read(h.TUNE, 1) == 255 and not m.read(h.DUTY, 2))
	require(not m.read(periodic.DUE, 1) and m.read(pwm.TICKS) == 342)
	require(m.read(h.TICK) == (27626 if channel else 45626))
	require(trial.send("M105") == b"T:194.59 /0 B:55.71 /0 B@:0 @:0\r\n")
	pid.report(trial, channel)
	image = bytes(trial.unit.eeprom)
	gains = pid.coefficients(trial, channel)
	offset = 106 if channel else 216
	require(image[offset] == 1 and image[offset+2:offset+14] == gains)
	require(image[104] == (sum(image[:1100])-image[104]) & 255)
	writes = trial.unit.writes
	require(trial.unit.chip.access.total() == 4108+442 and len(writes) == 230)
	require(writes[-1] == (104, before[104], image[104]))
	require([pos for pos, _, _ in writes if offset <= pos < offset+14] == list(range(offset, offset+14)))
	return before, image, gains, writes


def restart(trial, channel, image, gains):
	unit, m = trial.unit, trial.m
	require(unit.chip.access.total() == 2048 and not unit.writes)
	require(pid.coefficients(trial, channel) == gains)
	require(m.read(pid.HEATERS[channel]+3, 1) == 1)
	saved = pid.report(trial, channel)
	require(b"SelectExtruder:0" in trial.send("M502"))
	require(len(unit.writes) == 360 and unit.chip.access.total() == 2744)
	require(unit.eeprom == image)
	require(pid.coefficients(trial, channel) != gains and pid.report(trial, channel) == saved)
	require(b"Configuration loaded from EEPROM" in trial.send("M501"))
	require(pid.coefficients(trial, channel) == gains and pid.report(trial, channel) == saved)
	require(trial.send("M104 S200") == b"TargetExtr0:200\r\n")
	require(trial.send("M140 S60") == b"TargetBed:60\r\n")
	duties = []
	for samples in (pid.READINGS[1], (436, 3428), pid.READINGS[0], pid.READINGS[1], pid.READINGS[1]):
		require(not trial.control(*samples))
		duties.append(m.read(h.DUTY+channel, 1))
	require(duties == ([0, 0, 0, 95, 125] if channel else [0, 0, 0, 55, 101]))
	# Home page setup adds one degree twice to this tool reading in place.
	# On the following controller pass the same DMA input replaces it.
	power = b"B@:125 @:0" if channel else b"B@:255 @:101"
	require(trial.send("M105") == b"T:196.59 /200 B:55.71 /60 "+power+b"\r\n")
	require(not trial.control(*pid.READINGS[1]))
	power = b"B@:161 @:0" if channel else b"B@:255 @:147"
	require(trial.send("M105") == b"T:194.59 /200 B:55.71 /60 "+power+b"\r\n")
	require(unit.eeprom == image and len(unit.writes) == 360)


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = DeviceRecord(sections, entries, raw, offsets)
	for channel in (0, 1):
		with record.connected(channel, "tune") as trial:
			_, image, gains, _ = calibrate(trial, channel)
		with record.connected(channel, "reload", image, 0xff) as trial:
			restart(trial, channel, image, gains)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)
