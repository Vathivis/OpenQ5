"""Run panel adjustment buttons through the UI queue in the main loop."""
from contextlib import contextmanager, ExitStack
from unittest.mock import patch

import atlas
import board_devices
from board_link import PRINT_POLL, compare
from display_confirm import ACTIONS
from display_flash_linked import SETTINGS
from display_leveling import PAGE, UI
from display_network_linked import object_at
from display_panel_linked import HOME_SMALL, HOME_KEYS, TOOL_KEYS, image_counts
from display_print_test import bits
from display_reset_board import TouchFlash, touch
from display_resources_linked import PanelResources, ROM
from machine import FLASH, Machine, require

PRESET = (0x48eb8, 0x48ecc, 0x48edc)
HEAT = (0x51eac, 0x51eb8, 0x51ec4, 0x51ed4, 0x51f44, 0x51f54, 0x51f64, 0x51ef4, 0x51f0c, 0x51f24)
FAN = (0x52cf4, 0x52d00, 0x52d0c, 0x52d20, 0x52d34, 0x52d44)
FORMATS = {
	0x48ea8: "", 0x48e70: "Hot", 0x48eec: "T%u %d/%d", 0x48ef8: "B %d/%d",
	0x51ee4: "", 0x51e6c: "T%u", 0x51e70: "Bed", 0x51f3c: "%d/%d",
	0x52ce8: "", 0x52cb0: "Fan", 0x52cb4: "%u", 0x52cb8: "Off",
	0x528cc: "Fan", 0x528d0: "%u", 0x528d4: "Off",
}
TOOL, BED = 0x20001360, 0x200016d8
SPEED = 0x2000202a


@contextmanager
def interactive(sections, entries, raw, offsets, icons, strings, orientation=0, files=None,
		image=bytes(2048), fill=0x66):
	"""Use the board test's devices. Add PA7 touch replies to its SPI2 port."""
	resources = PanelResources(Machine(sections, {}), entries)
	data = {FLASH+0x254c8: b"%u\0"}
	data.update({FLASH+k: v.encode()+b"\0" for k, v in strings.items()})
	keys = dict.fromkeys(TOOL_KEYS+(0x49b2c,)+icons)
	sizes = [(name, 78, 104) for name in keys]
	named = {FLASH+k: b"A\0" for k in HOME_SMALL+HOME_KEYS+tuple(keys)}
	validate(resources, {**data, **named}, raw)
	boards = [board_devices.Devices(sections, entries, image, True)]
	if raw is not None:
		stock = {name: FLASH+off for name, off in offsets.items()}
		boards.insert(0, board_devices.Devices(None, stock, image, True, raw))
	with ExitStack() as stack:
		for b in boards:
			def device(m, directory):
				b.bus = TouchFlash(m, directory)
				return b.bus

			# Restore the module's factory before the CPU runs.
			with patch.object(board_devices, "SerialFlash", device):
				stack.enter_context(b.attach(resources, orientation, labels=data, icons=sizes, files=files))
			b.start(fill)
			require(not b.calls and b.m.read(PAGE, 1) == 1)
			if not any(image):
				board_devices.check_start(b, orientation, True)
		compare(boards, "UI reset")
		for b in boards:
			b.send(b"M115\n")
		compare(boards, "UI ready")
		image_counts(boards[-1].m, 3, 4, 78*104)
		yield boards
		for b in boards:
			require(b.bus.touch is None and not b.bus.axis and not b.calls)


def validate(resources, data, raw):
	"""Keep synthetic data outside instructions, literals and branch tables."""
	if raw is None:
		return
	index = atlas.analyze(raw, "F103")
	protected = bytearray(len(raw))
	for start, end, kind in index["ranges"]:
		if kind != "unknown":
			protected[start:end] = b"\1"*(end-start)
	for address, payload in {**resources.data, **data}.items():
		if address >= ROM:
			continue
		start = address-FLASH
		end = start+len(payload)
		require(0x8000 <= start < end <= len(raw))
		require(not any(protected[start:end]), "Display resource overlaps program", hex(start), len(payload))


def caption(m, slot):
	window = object_at(m, m.read(slot, 2))
	return m.string(object_at(m, m.read(window+40, 2)))


def press(boards, x, y, page, action=None):
	b = boards[-1]
	m = b.m
	head = m.read(ACTIONS+40, 1)
	require(head == m.read(ACTIONS+41, 1))
	before = b.visits["q5_ui_action"]
	touch(boards, x, y, page)
	count = int(action is not None)
	new = (head + count) % 20
	require(m.read(ACTIONS+40, 2) == new*257, hex(m.read(ACTIONS+40, 2)), x, y, page, action)
	require(b.visits["q5_ui_action"] == before + count)
	if count:
		require(m.read(ACTIONS+2*head, 2) == action, action, m.read(ACTIONS+2*head, 2))


def presets(boards):
	m = boards[-1].m
	press(boards, 30, 125, 32)
	for x, y, action, tool, bed in ((0, 0, None, 180, 50), (30, 60, 5006, 210, 50), (30, 160, 5007, 0, 0)):
		if action:
			press(boards, x, y, 32, action)
			require(m.read(TOOL) == bits(tool) and m.read(BED) == bits(bed))
		require(m.read(UI+0x4c) == bits(tool) and m.read(UI+0x54) == bits(bed))
		require(caption(m, 0x2000ca2e) == f"T1 0/{tool}".encode())
		require(caption(m, 0x2000ca30) == f"B 0/{bed}".encode())
	require(m.read(SPEED, 1) == m.read(UI+0x71, 1) == 255)
	press(boards, 265, 160, 1)


def temperatures(boards):
	m = boards[-1].m
	press(boards, 110, 125, 31)
	press(boards, 30, 60, 9)
	for x, y, action, step, bed, value in (
		(30, 60, 108, 1, False, 1), (265, 60, 109, 1, False, 0),
		(110, 160, None, 5, False, 0), (30, 60, 108, 5, False, 5),
		(180, 160, 1082, 5, False, 0), (30, 160, None, 5, True, 0),
		(30, 60, 110, 5, True, 5), (265, 60, 111, 5, True, 0),
		(110, 160, None, 10, True, 0), (30, 60, 110, 10, True, 10),
		(180, 160, 1081, 10, True, 0), (110, 160, None, 1, True, 0),
	):
		press(boards, x, y, 9, action)
		require(m.read(UI+0x6f, 1) == step and m.read(UI+0x6e, 1) == bed)
		require(m.read(UI+(0x54 if bed else 0x4c)) == m.read(BED if bed else TOOL) == bits(value))
		require(caption(m, 0x2000c592) == f"0/{value}".encode())
		require(caption(m, 0x2000c594) == (b"Bed" if bed else b"T1"))
	press(boards, 265, 160, 31)
	press(boards, 265, 160, 1)


def fan(boards):
	m = boards[-1].m
	press(boards, 180, 125, 12)
	press(boards, 30, 60, 8)
	for x, y, action, value in (
		(30, 60, 112, 255), (110, 160, 1052, 128), (30, 60, 112, 129), (265, 60, 113, 128),
		(180, 160, 1050, 0), (265, 60, 113, 0), (30, 160, 1054, 255),
		(265, 60, 113, 254), (30, 60, 112, 255), (180, 160, 1050, 0),
	):
		press(boards, x, y, 8, action)
		require(m.read(UI+0x71, 1) == m.read(SPEED, 1) == value)
		require(caption(m, 0x2000c462) == (str(value).encode() if value else b"Off"))
		require(caption(m, 0x2000c464) == b"Fan")
	press(boards, 265, 160, 12)
	press(boards, 265, 160, 1)


def verify_board(sections, entries, raw=None, offsets=None):
	with interactive(sections, entries, raw, offsets, PRESET+HEAT+SETTINGS+FAN, FORMATS, 0xee) as boards:
		presets(boards)
		temperatures(boards)
		fan(boards)
		b = boards[-1]
		require(b.visits["q5_ui_action"] == 20)
		require(b.m.read(ACTIONS+40, 2) == 0 and b.m.read(PAGE, 1) == 1)
		return b.stages.count(PRINT_POLL)
