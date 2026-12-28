"""Check the eleventh sensor request during the recovery file's sector write."""
from contextlib import ExitStack
from itertools import product
from pathlib import Path
from struct import unpack_from

from unicorn import arm_const as arm

from machine import FLASH, require
from sd_board_devices import CardDevices, EMPTY
from sd_board_irq import plan
from sd_board_mount import ENABLE, SAVED_Z, Volume, compare, models
from thermal_board_display_interrupt import FAULT, FaultRecord, h, pwm, start_fault, unchanged
from thermal_board_eeprom import DeviceTrial, ThermalDevices
from thermal_board_incoming import timers
from thermal_board_test import TIM4, ThermalBoard, bits, periodic

REFERENCE = Path(__file__).with_name("thermal_board_card_interrupt.tsv")
RECORD = b"P:0|T0:200.00|B:65.00|FanSp:0|h:0|m:0|Z:1.00|F:25.00|C:0|".ljust(100, b"\0")


class CardThermal(CardDevices):
	elapsed = ThermalBoard.elapsed
	watch = ThermalDevices.watch
	at_irq = None

	def schedule(self, u, pc, width, user):
		# Keep the entire SDIO interrupt model. Stop just before entry
		# or just after restoring the interrupted foreground context.
		if self.at_irq is not None:
			index, after = self.at_irq
			entering = self.pending and not self.suspended
			returning = self.suspended and pc == self.return_pc
			if len(self.served) == index and (returning if after else entering):
				if after:
					super().schedule(u, pc, width, user)
				self.at_irq = None
				self.yielded = pc
				u.emu_stop()
				return
		super().schedule(u, pc, width, user)

	def run_to_poll(self, start):
		if self.at_irq is None:
			return super().run_to_poll(start)
		index, after = self.at_irq
		self.yielded = None
		self.paused = False
		self.u.emu_start(start, 0, **self.limits)
		require(self.yielded and self.u.reg_read(arm.UC_ARM_REG_PC) == self.yielded)
		require(not self.u.reg_read(arm.UC_ARM_REG_PRIMASK))
		require(self.clock.count[TIM4] == 4173 and not self.m.read(periodic.DUE, 1))
		require(len(self.served) == len(self.disk.transfers) == index+after)
		timers(self, *FAULT[self.channel])
		require(self.clock.count[TIM4] == 4290 and self.m.read(periodic.DUE, 1))
		require(len(self.served) == len(self.disk.transfers) == index+after)
		unchanged(self.m, self.channel)
		super().run_to_poll(self.yielded | 1)


def mounted(record, pool, channel, after, failed):
	volume = Volume(90000, 2, 2048)
	index = len(volume.mount_reads())+2
	boards = []
	for code, functions, raw in models(*record.arguments):
		unit = CardThermal(code, functions, bytes(2048), True, raw)
		unit.attach_irq(volume, 2, volume.blocks, index if failed else None, 2)
		labels = {**EMPTY, FLASH+0x254c8: b"%3d\0"}
		pool.enter_context(unit.attach(record.resources, 0xee, labels=labels))
		unit.start(0x5a)
		unit.watch()
		unit.check()
		unit.channel = channel
		boards.append(unit)
	compare(boards, "mount")
	label = ("after" if after else "before")+(" CRC error" if failed else " completion")
	trial = DeviceTrial(boards, record.rows, f"{channel}\t{label}")
	record.trials.append(trial)
	return trial, index


def transfer(trial, index, channel, after, failed):
	start_fault(trial, channel, 10)
	for unit in trial.boards:
		# Same explicit save-enable input as the mounted SD tests.
		require(not unit.m.read(ENABLE, 1))
		unit.m.write(ENABLE, 1, 1)
	require(not trial.send("G1 Z1 F1500") and trial.pulses() == (400, 400, 400, 0))
	for unit in trial.boards:
		require(unit.disk.blocks == unit.volume.blocks and len(unit.served) == index-2)
		unit.at_irq = index, after

	old = (b"T:25.00 /200 B:500.00 /65 B@:0 @:255\r\n" if channel
		else b"T:-50.88 /200 B:25.00 /65 B@:255 @:255\r\n")
	response = trial.send("M105")
	require(response.startswith(old) and b"Disabling all heaters" in response)
	compare(trial.boards, "save and shutdown")
	for unit in trial.boards:
		unit.check()
		m, disk, volume = unit.m, unit.disk, unit.volume
		require(unit.at_irq is None and not unit.writes)
		require(m.read(SAVED_Z) == bits(1) and m.read(h.DEBUG, 1) == 14)
		require(not m.read(h.DUTY, 2) and m.read(pwm.LATCH, 2) == (255 if channel else 65535))
		require(not m.read(h.FIRST+12) and not m.read(h.BED+12))
		ops, sector = plan(volume, index if failed else None)
		require(disk.transfers == [(w, s, 1, failed and i == index) for i, (w, s) in enumerate(ops)])
		entry = disk.blocks[volume.root][32:64]
		require(entry[:11] == b"MKS_PFT SYS" and unpack_from("<I", entry, 28)[0] == (0 if failed else 100))
		if failed:
			require(sector not in disk.blocks)
		else:
			require(disk.blocks[sector][:100] == RECORD)
	stopped = (b"T:25.00 /0 B:500.00 /0 B@:0 @:0\r\n" if channel
		else b"T:-50.88 /0 B:25.00 /0 B@:0 @:0\r\n")
	require(trial.send("M105") == stopped)
	require(not trial.control(*FAULT[channel]) and not trial.m.read(pwm.LATCH, 2))
	compare(trial.boards, "next heater pass")
	for unit in trial.boards:
		unit.check()
		require(len(unit.served) == (7 if failed else 12))


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = FaultRecord(sections, entries, raw, offsets)
	for channel, after, failed in product((0, 1), (False, True), (False, True)):
		with ExitStack() as pool:
			trial, index = mounted(record, pool, channel, after, failed)
			transfer(trial, index, channel, after, failed)
	result = record.finish(REFERENCE, update)
	result["sdio_irq"] = sum(len(t.unit.served) for t in record.trials)
	return result


def self_test(sections, entries):
	return verify(sections, entries)
