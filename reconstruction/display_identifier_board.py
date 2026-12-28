"""Compare UART status identifiers, touch navigation and cached QR output."""
from board_link import PRINT_POLL, TIM4, compare
from display_leveling import PAGE, UI
from display_link_test import STATE, TEXT, FLAGS, REQUEST
from display_network_linked import ICONS, UART, PanelPixels, check_pixels, frame as sent, object_at
from display_prompts import DIALOG
from display_qr_grid_test import GRID, COUNT, SIZE, WORDS
from display_qr_test import check_parity
from display_resources_linked import ROM
from display_targets_board import interactive, press
from machine import require
from transfer_buffer import frame
from transfer_status import ADDRESS, DEVICE, NETWORK, SERVER, status

STRINGS = {0x54474: "%s", 0x4a514: "-", 0x26114: ""}
ALPHA = b"ABCD"*5
LOWER = b"abcd"*5


def packet(boards, identifier, mode=18, split=None):
	payload = status(name=b"Node", key=b"Test", server=mode, device=identifier)
	wire = frame(0, payload)
	b = boards[-1]
	before = bytes(b.m.cpu.mem_read(TEXT, 21))
	visits = b.visits["q5_transfer_status"]
	for index, part in enumerate([wire[:split], wire[split:]] if split else [wire]):
		for board in boards:
			m = board.m
			m.events.clear()
			for byte in part:
				m.write(UART, 0xa0, 2)
				m.write(UART+4, byte, 2)
				board.interrupt("usart1_irq")
			m.write(UART, 0x80, 2)
			board.respond()
			board.run_to_poll(board.resume)
		compare(boards, ("status", len(identifier), len(part)))
		if split and not index:
			require(bytes(m.cpu.mem_read(TEXT, 21)) == before)
			require(b.visits["q5_transfer_status"] == visits)
	require(b.visits["q5_transfer_status"] == visits+1)
	require(TEXT == DEVICE and SERVER == STATE and m.read(STATE, 1) == mode)
	require(m.string(ADDRESS) == b"192.168.3.2" and m.string(NETWORK) == b"Node")
	expected = identifier+b"\0" if len(identifier) == 20 else before
	require(m.cpu.mem_read(TEXT, 21) == expected)


def enter(boards):
	# A configuration input enables the optional network button.
	for b in boards:
		b.m.write(UI+0x219, 1, 1)
	press(boards, 180, 125, 12)
	press(boards, 180, 160, 22)
	press(boards, 180, 160, 23)


def periodic(boards):
	# Five heater service intervals cause one display refresh. Supply
	# TIM4 updates and periodic SysTick interrupts at polling boundaries.
	b = boards[-1]
	old = b.visits["q5_menu_23_refresh"]
	for cycle in range(5):
		for board in boards:
			m = board.m
			m.events.clear()
			for i in range(390):
				m.write(TIM4+16, 1, 2)
				board.interrupt("tim4_irq")
				if i % 4 == 3:
					board.interrupt("systick_irq")
			board.respond()
			board.run_to_poll(board.resume)
		compare(boards, ("refresh", cycle))
	require(b.visits["q5_menu_23_refresh"] == old+1)


def large(m, left):
	# Stock uses a 21-byte stride even for a 25-cell code. Its 150-pixel
	# square ends on row 204. The ID overwrites part of the last five rows.
	pixels = PanelPixels().apply(m.events)
	grid = m.cpu.mem_read(GRID, 529)
	require(set(grid) == {0, 1})
	for x in range(40, 190):
		for y in range(55, 205):
			dark = grid[21*((x-40)//6)+(y-55)//6]
			if y >= 200 and left <= x < left+100 and (x-left)%5 < 4:
				code = LOWER[(x-left)//5]
				row = m.read(ROM+0x100+5*(code-32)+y-200, 1)
				dark = row & (0x80 >> ((x-left)%5))
			require(pixels.pixel(x, y) == (0 if dark else 0xffff), x, y, dark, pixels.pixel(x, y))


def verify_board(sections, entries, raw=None, offsets=None):
	with interactive(sections, entries, raw, offsets, ICONS, STRINGS) as boards:
		b = boards[-1]
		m = b.m
		packet(boards, b"A"*19)
		packet(boards, ALPHA, split=13)
		packet(boards, b"B"*21)
		enter(boards)
		require(m.read(SIZE) == 21 and m.read(COUNT) == 26 and b.visits["q5_qr_encode"] == 1)
		matrix = check_pixels(m)
		check_parity(m.cpu.mem_read(WORDS, 26), 7)
		press(boards, 265, 160, 22)
		packet(boards, LOWER)
		press(boards, 180, 160, 23)
		require(check_pixels(m) == matrix and m.string(TEXT) == LOWER and b.visits["q5_qr_encode"] == 1)
		packet(boards, bytes(20), mode=16)
		periodic(boards)
		require(m.read(object_at(m, m.read(REQUEST, 2))+28, 2) & 16)
		require(b.visits["q5_qr_encode"] == 1)
		require(m.read(FLAGS+1, 1) == 0 and m.read(FLAGS+2, 1) == 16)
		packet(boards, LOWER, split=22)
		periodic(boards)
		require(m.read(FLAGS+1, 1) == 1 and m.read(FLAGS+2, 1) == 18)
		require(not m.read(object_at(m, m.read(REQUEST, 2))+28, 2) & 16)
		require(m.read(SIZE) == 25 and m.read(COUNT) == 44 and b.visits["q5_qr_encode"] == 2)
		check_parity(m.cpu.mem_read(WORDS, 44), 10)
		large(m, 10)
		# The generated square covers the two generator pointers. Do not
		# fabricate replacement tables or start another uncached encode.
		require(m.read(GRID+0x1bc+4*7) == 0x01010101)
		require(m.read(GRID+0x1bc+4*10) == 0)
		press(boards, 265, 160, 22)
		press(boards, 180, 160, 23)
		large(m, 15)
		for x, confirmed in ((210, False), (100, True)):
			press(boards, 260, 90, 21)
			require(m.read(DIALOG, 1) == 6)
			press(boards, x, 135, 23)
			require(sent(m) == (frame(5, b"") if confirmed else b""))
			require(m.read(FLAGS, 1) == confirmed and b.visits["q5_qr_encode"] == 2)
			large(m, 15)
		for page in (22, 12, 1):
			press(boards, 265, 160, page)
		return b.stages.count(PRINT_POLL)
