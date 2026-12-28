"""Check the temperature used by file commands on the print screen."""
from contextlib import ExitStack
from pathlib import Path
from struct import pack, unpack

from unicorn.arm_const import UC_ARM_REG_PRIMASK

from display_leveling import PAGE
from display_targets_board import validate
from machine import FLASH, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import ROOT, boot, call, directory, paint, scratch
from sd_board_complete import foreground
from sd_board_mount import models
from sd_board_resume import DONE, JOB
from sd_board_select import DialogPanel, DialogBoard, choose, confirm
from sd_board_swap import card, LENGTH
from sd_browser_event import SELECTED
from sd_files import FILE, POSITION
from sd_open import CFG, SAMPLE
from sd_position import ACTIVE, OFFSET
import storage_replies as service
from thermal_board_display_interrupt import FaultRecord
from thermal_board_eeprom import ThermalDevices, DeviceTrial
from thermal_board_profile import check_profile, profile, settings
from thermal_board_test import IRQS, ROOM, SYSTICK, TIM4, bits, h, link, periodic, pwm

REFERENCE = Path(__file__).with_name("thermal_board_print.tsv")
HISTORY, CURSOR = FILE+0x8f0, FILE+0x940
MOVE = b"G1 E0.1 F600\n"
REPORT = b"M105\n"
JOB_LINES = [b"M83\n"]+[REPORT, MOVE]*16+[MOVE]*5


def select_job(stack, record, image, data):
	panel = DialogPanel(*record.arguments[:2])
	label = {FLASH+0x2e0d0: b"Pr\0"}
	validate(panel.resources, label, record.arguments[2])
	panel.extra.update(label)
	volume = card(data)

	def retained(code, table, blank, delta, raw):
		return DialogBoard(code, table, image, delta, raw)

	boards = boot(stack, models(*record.arguments), panel, volume, retained)
	for unit in boards:
		ThermalDevices.watch(unit)
	t = DeviceTrial(boards, record.rows, "0\tprint")
	settings(t, image)
	record.trials.append(t)
	items = directory(boards, ROOT, [(CFG, SAMPLE), (JOB, data)])
	paint(boards, (270, 125), service.PAGE, ROOT, 0, items, 0)
	choose(boards, (103, 70), JOB)
	confirm(boards, JOB, 1)
	t.commands = 2  # M114 after boot and after confirming the file
	with scratch(boards):
		call(boards, 0, "file_open", FILE, SELECTED, 1)
	for unit in boards:
		m = unit.m
		require(m.read(FILE+12) == len(data) and m.read(LOCKS) == VOLUME)
		require(not m.read(FILE+ACTIVE, 1) and not m.read(FILE+OFFSET))
		require(not m.read(LENGTH) and not m.read(POSITION) and not m.read(CURSOR))
		# Supply three inputs after the missing select and start services.
		# Use the first file-position slot from q5_resume_reopen. Without
		# the cursor the very first G1 would attempt a store at address 0.
		m.write(LENGTH, m.read(FILE+12))
		m.write(FILE+ACTIVE, 1, 1)
		m.write(CURSOR, HISTORY)
	t.check("job inputs")
	return t


def due(t, interval, adc):
	for unit in t.boards:
		m = unit.m
		m.events.clear()
		require(not m.read(periodic.DUE, 1) and not unit.u.reg_read(UC_ARM_REG_PRIMASK))
		m.write(pwm.SAMPLES, pack("<4H", adc, 13, ROOM, 27))
		while unit.clock.count[TIM4] < 390*interval:
			base = unit.clock.first()
			if base != SYSTICK:
				m.write(base+16, 1, 2)
			unit.interrupt(IRQS[base])
			unit.clock.advance(m, base)
		# The three touches in the SD fixture already ran 276 SysTicks.
		require(m.read(h.TICK) == 776+unit.clock.now//72000)
		require(m.read(periodic.DUE, 1) and m.read(pwm.FILTERED, 2) == adc)
	t.check(f"TIM4 {interval} {adc}")


def run(t):
	m, unit = t.m, t.unit
	start = len(unit.disk.transfers)
	before = unit.visits["q5_dispatch_command"]
	offset = moves = position = 0
	history = [0]*20
	reading = 0
	for i, line in enumerate(JOB_LINES):
		# The command precedes the pending controller pass in this loop.
		# M105 reads the new value and the next G1 sees that same value.
		if i < 32 and i % 2 == 0:
			interval = i//2+1
			adc = 680 if interval == 8 else 684
			due(t, interval, adc)
		foreground(t.boards, line)
		out = t.check(f"file {i} {line.decode().strip()}")
		require(unit.visits["q5_dispatch_command"] == before+i+1)
		offset += len(line)
		require(m.read(POSITION) == m.read(FILE+OFFSET) == offset)
		require(m.read(PAGE, 1) == 3 and m.read(FILE+ACTIVE, 1))
		require(not m.read(periodic.DUE, 1) and not m.read(h.DUTY, 2))
		if i < 32 and i % 2 == 0:
			measured = unpack("<f", m.cpu.mem_read(h.FIRST+8, 4))[0]
			if interval == 1:
				base = measured
			if interval != 8:
				require(measured == base+int(interval in (5, 15)))
			require(m.read(h.FIRST+4, 2) == 4092-adc and m.read(h.BED+8) == bits(25))
			reading = {5: 17588, 8: 17520, 15: 17588}.get(interval, 17488)
			require(unit.visits["q5_print_tool_labels"] == 1+(interval >= 5)+(interval >= 15))
		if line == REPORT:
			expected = f"T:{reading//100}.{reading%100:02d} /0 B:25.00 /0 B@:0 @:0\r\n"
			require(out == expected.encode())
		else:
			require(not out)
		if line == MOVE:
			history[moves%20] = offset
			moves += 1
		pulses = 36 if i in (10, 16, 30) else 0
		position += pulses
		require(t.pulses() == (0, 0, 0, pulses))
		require(m.read(link.line.PLANNED+12) == position)
		require(m.read(CURSOR) == HISTORY+4*(moves%20))
		require(m.cpu.mem_read(HISTORY, 80) == pack("<20I", *history))
	require(not unit.writes and moves == 21 and position == 108)
	foreground(t.boards, "EOF")
	require(t.check("EOF") == DONE)
	require(not m.read(FILE+ACTIVE, 1) and m.read(POSITION) == offset)
	require(unit.writes == [(0x44c, 0, 0xa9)])
	for board in t.boards:
		board.check()
		require(board.disk.blocks == board.volume.blocks)
		require(board.disk.transfers[start:] == [(False, board.volume.data+3, 1, False)])
		require(not board.masked and not board.calls)


def verify(sections, entries, raw=None, offsets=None, update=False):
	record = FaultRecord(sections, entries, raw, offsets)
	image = profile(record)
	with ExitStack() as stack:
		t = select_job(stack, record, image, b"".join(JOB_LINES))
		run(t)
	result = record.finish(REFERENCE, update)
	result.update(file_commands=len(JOB_LINES), touches=3, sdio_irq=len(t.unit.served))
	return result


def self_test(sections, entries):
	return verify(sections, entries)
