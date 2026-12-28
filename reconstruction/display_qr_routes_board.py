"""Audit the mapped QR callers and exercise a first draw on an unchanged screen."""
from struct import unpack_from

import atlas
from board_link import PRINT_POLL
from display_identifier_board import ICONS, STRINGS, enter, packet, periodic, large, LOWER
from display_link_test import TEXT, FLAGS, STATE
from display_qr_data_test import BITS
from display_qr_grid_test import COUNT, SIZE, WORDS
from display_qr_test import VERSION, check_parity
from display_targets_board import interactive, press
from machine import FLASH, require
from transfer_status import DEVICE, BASE


def audit(raw):
	index = atlas.analyze(raw, "F103")
	blocks = index["blocks"] + index["fragment_blocks"]
	for target, expected in ((0x59d14, {0x4a298, 0x4a450, 0x4a5ce, 0x4a6a6}), (0x5ab10, {0x59d44})):
		refs = {(b["site"], kind) for b in blocks for kind, address in b["edges"] if address == target}
		require(refs == {(site, "call") for site in expected}, hex(target), refs)
		require(raw.find((FLASH+target+1).to_bytes(4, "little"), 0x8000) == -1)
	literal = {pc: value for pc, _, value in index["literals"]}
	require(literal[0x4a294] == literal[0x4a44c] == DEVICE)
	require(literal[0x4a51c] == STATE and STATE+0x68 == DEVICE)
	require(literal[0x2aecc] == BASE and BASE+0x29c == DEVICE)
	# At level zero the two-byte capacity starts four bytes into each record.
	base = literal[0x59d3a] - FLASH
	def capacity(version):
		return unpack_from("<H", raw, base+74*version+4)[0]
	require([capacity(n) for n in (1, 2, 4)] == [19, 34, 80])
	# Even if every byte had a separate header, no mode costs over 20
	# bits per input byte in group 0. This needs no optimizer assumption.
	require(20*20 <= 8*capacity(4) and 23*20 <= 8*capacity(4))


def verify_board(sections, entries, raw=None, offsets=None):
	if raw is not None:
		audit(raw)
	with interactive(sections, entries, raw, offsets, ICONS, STRINGS, 0xee, fill=0xab) as boards:
		b = boards[-1]
		m = b.m
		require(m.cpu.mem_read(TEXT, 21) == bytes(21))
		packet(boards, bytes(20))
		enter(boards)
		require(m.read(FLAGS+1, 1) == 0 and b.visits["q5_qr_encode"] == 1)
		# The constructor draws the status. The first periodic update stores
		# the previous state even when there is no identifier to draw.
		require(m.read(STATE, 1) == 18 and m.read(FLAGS+2, 1) != 18)
		periodic(boards)
		require(m.read(STATE, 1) == m.read(FLAGS+2, 1) == 18)
		require(not b.visits["q5_qr_payload"])
		packet(boards, LOWER)
		require(m.read(FLAGS+1, 1) == 0)
		periodic(boards)
		require(b.visits["q5_qr_encode"] == 2 and b.visits["q5_qr_payload"] == 1)
		require(m.read(BITS) == 176 and m.read(VERSION) == 2)
		require(m.read(SIZE) == 25 and m.read(COUNT) == 44)
		check_parity(m.cpu.mem_read(WORDS, 44), 10)
		large(m, 10)
		periodic(boards)
		require(b.visits["q5_qr_encode"] == 2 and m.read(FLAGS+1, 1) == 1)
		for page in (22, 12, 1):
			press(boards, 265, 160, page)
		return b.stages.count(PRINT_POLL)
