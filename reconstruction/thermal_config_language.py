"""Cross the mapped startup callers with distinct language and panel inputs."""
from itertools import product
from struct import pack_into
from types import SimpleNamespace

import application_test as app
from board_link import CONFIG_FILE
from display_titles_test import CATALOG
from machine import require
import sd_config_init as c
from sd_config_init import MIRROR, UI
import sd_spi_setup as spi
from startup_services import answer
from transfer import DATA, STATUS

# The touch calibration call receives Y1 before Y0.
TOUCH = {
	0x9341: ((400, 3836, 212, 3805), (3836, 400, 3805, 212)),
	0x8989: ((389, 3518, 3770, 284), (3518, 389, 284, 3770)),
	0x1505: ((395, 3867, 3855, 179), (3518, 389, 284, 3770)),
	0x8552: ((352, 3924, 201, 3840), (3924, 352, 3840, 201)),
	0x9325: ((3518, 389, 3770, 284),)*2,
}
SERVICES = tuple(k for k in app.SERVICES if k not in ("config_init", "language_labels", "spi_read"))+("nv_write",)
DIRECTION = 0x104e
BLOCKS = ((0x600000, 4), (0, 4), (DIRECTION, 1))


def boot(pair, image, candidate, orientation, panel):
	pair.reset()
	pair.write(app.CPU_HZ, 72000000)
	pair.write(CATALOG, b"\xe7"*1000)
	chips = {m: bytearray(image) for m in pair.machines}
	# Deliberately use the opposite orientation in the simulated service.
	temporary = 0 if orientation == 0xee else 0xee
	selected = candidate if not image[0x7a4] and candidate else image[0x608]

	def reply(m):
		require(m.read(UI+0x84, 1) == image[0x608] and m.read(UI+0x1ed, 1) == image[0x7a4])
		m.write(UI+0x85, candidate, 1)
		m.write(UI+0x218, temporary, 1)
		return 0xffffffff

	def handler(name):
		def run(m, a, b, size, d):
			args = ()
			if name == "nv_read":
				require(size == 256 and b == MIRROR+a and a in range(0, 2048, 256))
				m.write(b, bytes(chips[m][a:a+size]))
				args = (a,)
			elif name == "nv_write":
				require(a == 0x608 and size == 1 and m.read(b, 1) == selected)
				chips[m][a] = selected
				args = (a, selected)
			elif name == "gui_init":
				require(m.read(UI+0x218, 1) == orientation)
				m.write(0x20009a26, panel, 2)
			elif name == "touch_calibrate":
				args = (a, b, size, d)
			m.events.append((name, *args))
			return 0
		return run

	for name in SERVICES:
		pair.mock(name, handler(name))
	replies = bytearray()
	for (_, size), value in zip(BLOCKS, (0x123456, c.MARK, orientation), strict=True):
		replies.extend(bytes(4)+value.to_bytes(size, "little"))
	pair.feed(STATUS, [3, 3]*len(replies))
	pair.feed(DATA, replies)
	with answer(pair, CONFIG_FILE, reply):
		require(pair.call("main", results=1, limit=500000) == 0)
	m = pair.original
	expected = bytearray(image)
	expected[0x608] = selected
	require(all(chip == expected for chip in chips.values()))
	require(m.cpu.mem_read(MIRROR, 2048) == expected and m.read(UI+0x84, 1) == selected)
	require(m.read(UI+0x218, 1) == orientation and m.read(UI+0x85, 1) == candidate)
	# nv_gpio_init also writes GPIOB before the card request.
	start = m.events.index(("service", CONFIG_FILE))
	finish = m.events.index(("gui_init",))
	bus = [e for e in m.events[start:finish] if e[0] == "write"]
	require(spi.transactions(SimpleNamespace(events=bus)) ==
		[b"\x03"+address.to_bytes(3, "big")+b"\xa5"*size for address, size in BLOCKS])
	require([e[1] for e in m.events if e[0] == "nv_read"] == list(range(0, 2048, 256)))
	writes = [e for e in m.events if e[0] == "nv_write"]
	require(writes == ([("nv_write", 0x608, selected)] if candidate and not image[0x7a4] else []))
	require(("touch_calibrate", *TOUCH[panel][orientation == 0xee]) in m.events)
	require(m.events.count(("service", CONFIG_FILE)) == 1 and m.events[-1] == ("main_loop",))
	count = sum(m.read(CATALOG+4*i) != 0xe7e7e7e7 for i in range(250))
	require(count == (211 if selected in (1, 2, 3) else 202 if selected in (6, 7, 10, 12) else 50), count)
	return chips[m], bytes(m.cpu.mem_read(CATALOG, 1000))


def verify(pair):
	with pair.intercept(*SERVICES):
		for panel, multi, candidate, orientation in product(TOUCH, (0, 1),
				(0, 1, 2, 3, 4, 6, 7, 10, 12, 0x80, 255), (0, 0xed, 0xee, 0xef)):
			image = bytearray(2048)
			pack_into("<I", image, c.VERSION, c.CURRENT)
			pack_into("<I", image, c.PROBE, c.MAGIC)
			image[0x608] = 7
			image[0x7a4] = multi
			chip, catalog = boot(pair, image, candidate, orientation, panel)
			# Retain the actual EEPROM transfer. A second boot receives no
			# code from the service and a different simulated SPI byte.
			after, labels = boot(pair, chip, 0, 0 if orientation == 0xee else 0xee, panel)
			require(after == chip and labels == catalog)
