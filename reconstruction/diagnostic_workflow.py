"""Operate the linked diagnostic using only simulated touch, time, pins and serial."""
from diagnostic_card import filesystem
from diagnostic_f103 import OUT, check

A, C = 0x40010808, 0x40011008
POINTS = ((24, 24), (295, 24), (295, 215), (24, 215), (160, 120))


def contact(b, x=0, y=0, samples=2):
	b.sensors.touch.update({0xd0: x, 0x90: y})
	for _ in range(samples):
		b.advance()


def raw_tap(b, x, y):
	contact(b, x, y)
	contact(b)


def normal(b, x, y):
	left, right, top, bottom = (3836, 400, 212, 3805) if b.panel.identifier == 0x9341 else (3924, 352, 201, 3840)
	return round(left+(right-left)*x/319), round(top+(bottom-top)*y/239)


def tap(b, x, y):
	raw_tap(b, *normal(b, x, y))


def report(b):
	count = b.card.starts
	reply = b.exchange(b"REPORT?\n").decode("ascii")
	check(reply.startswith("FIRMWARE_NAME:OpenQ5 F103 DIAG-02 TOOLS UNVERIFIED\r\n"))
	check("HEAT:LOCKED MOTION:LOCKED WRITES:OFF" in reply and reply.endswith("\r\nok\r\n"))
	check(count == b.card.starts)
	return reply


def capture(b, name):
	check(b.panel.remaining == 0 and None not in b.panel.screen)
	dest = OUT/"pages"
	dest.mkdir(exist_ok=True)
	(dest/(name+".png")).write_bytes(b.panel.png())


def check_buttons(b):
	# A brief spike, a drag, or a failed transfer during a press must not
	# select the button on release. The first second keeps the same timer.
	home = b.panel.png()
	contact(b, *normal(b, 223, 123), samples=1)
	contact(b)
	contact(b, *normal(b, 223, 123))
	contact(b, *normal(b, 70, 70), samples=1)
	contact(b)
	contact(b, *normal(b, 223, 123))
	b.sensors.stuck = "busy"
	b.advance()
	b.sensors.stuck = ""
	contact(b)
	check(home == b.panel.png() and not b.card.starts, "Unintended menu action")


def pages(b):
	check_buttons(b)
	top = b.panel.screen[40*320:200*320]
	tap(b, 80, 68)
	b.sensors.inputs.update({11: 3869, 10: 4016})
	b.advance(250000)
	b.sensors.inputs.update({11: 0, 10: 4095})
	b.advance(250000)
	b.sensors.inputs.update({11: 3912, 10: 3948})
	b.advance(250000)
	series = report(b)
	check("MIN 25.0  MAX 30.1  SPAN 5.1" in series and "MIN -1.1  MAX 20.0  SPAN 21.1" in series, series)
	check(0xf9e8 in b.panel.screen, "Missing invalid sample marker")
	for i in range(34):
		b.sensors.inputs.update({11: 3900+i%5*4, 10: 3928+i%8*4})
		b.advance(250000)
	check(0xf9e8 not in b.panel.screen, "Old sample did not expire")
	capture(b, "temperatures")
	tap(b, 60, 211)
	check(b.panel.screen[44*320:70*320] == top[4*320:30*320])
	tap(b, 222, 68)
	previous = b.panel.png()
	for mask in range(16):
		b.put(A, ((mask & 1) << 15) | ((mask & 2) << 11) | ((mask & 8) << 8), 4)
		b.put(C, (mask & 4) << 2, 4)
		b.advance()
		reply = report(b)
		for index, name in enumerate(("X     PA15", "Y     PA12", "Z     PC4 ", "PROBE PA11")):
			high = bool(mask & (1 << index))
			line = name+("  HIGH  " if high else "  LOW   ")+("ACTIVE" if high != (index == 3) else "OPEN")
			check(line+"\r\n" in reply, mask, name)
		check(b.panel.png() != previous, "Switch page did not update")
		previous = b.panel.png()
		if mask == 10:
			capture(b, "endstops")
	tap(b, 60, 211)
	tap(b, 234, 117)
	check(not b.card.starts, "Opening SD page accessed media")
	b.card.scenario = "hc"
	filesystem(b.card)
	tap(b, 217, 213)
	check(b.card.starts == 1 and "Q5.CFG 512 B  LF 2" in report(b))
	capture(b, "sd")
	b.card.scenario = "empty"
	tap(b, 217, 213)
	reply = report(b)
	check(b.card.starts == 2 and "SD NO V2 RESPONSE" in reply and "Q5.CFG" not in reply)
	tap(b, 60, 211)
	tap(b, 80, 176)
	reply = report(b)
	check("MCU 414   REV 1003" in reply and "FLASH 512 KIB" in reply and "HSI 8MHZ  00000000" in reply)
	check("LCD ID:%04X 320X240" % b.panel.identifier in reply)
	capture(b, "hardware")
	tap(b, 60, 211)
	tap(b, 225, 176)
	screen = b.panel.screen
	check("PATTERN SHOWN / CHECK BY EYE" in report(b))
	check(screen[80*320+16:80*320+304:36] == [65535,65504,2047,2016,63519,63488,31,0])
	for y, end in ((119, 65535), (136, 63488), (152, 2016), (168, 31)):
		scale = screen[y*320+16:y*320+304:9]
		check(scale == sorted(set(scale)) and scale[0] == 0 and scale[-1] == end)
	capture(b, "display")
	tap(b, 60, 211)
	tap(b, 70, 120)
	check("DEFAULT MAP" in report(b))
	capture(b, "touch")
	tap(b, 210, 211)
	for i, (x, y) in enumerate(POINTS):
		check(b.panel.screen[y*320+x] == 0xf7de)
		if i == 0:
			capture(b, "target")
		tap(b, x, y)
	check("PASS / RAM ONLY\r\nXY  X REV  Y FWD" in report(b))
	contact(b, *normal(b, 150, 100))
	position = report(b)
	check("PIXEL X:150 Y:100" in position, position)
	capture(b, "aligned")
	contact(b)
	tap(b, 60, 211)
	check(b.card.starts == 2 and b.panel.screen[44*320:70*320] == top[4*320:30*320])


def calibration(b):
	# Long press must work without the initial map. Do not count the
	# press used to enter this screen as the first target.
	contact(b, 2100, 1800, 40)
	contact(b)
	check("TAP FIVE TARGETS" in report(b))
	def swapped(x, y):
		return 3800-14*y, 300+10*x
	for p in POINTS:
		raw_tap(b, *swapped(*p))
	check("PASS / RAM ONLY\r\nSWAP XY  X FWD  Y REV" in report(b))
	raw_tap(b, *swapped(220, 210))
	for p in (*POINTS[:4], (95, 160)):
		raw_tap(b, *swapped(*p))
	check("FAIL / MAP UNCHANGED\r\nSWAP XY  X FWD  Y REV" in report(b))
	raw_tap(b, *swapped(220, 210))
	for _ in range(5):
		raw_tap(b, 2110, 1350)
	check("FAIL / MAP UNCHANGED" in report(b))
	raw_tap(b, *swapped(220, 210))
	b.advance(15000000)
	b.advance(15000000)
	check("TIMEOUT / MAP UNCHANGED" in report(b))
	raw_tap(b, *swapped(225, 174))
	check("PATTERN SHOWN" in report(b) and not b.card.starts)


def tests(board, raw, names):
	for lcd in (0x8552, 0x9341):
		b = board(raw, names, display=lcd)
		b.exchange()
		pages(b)
		b = board(raw, names, display=lcd)
		b.exchange()
		calibration(b)
	b = board(raw, names)
	b.put(0x1ffff7e0, 256, 2)
	b.put(0xe0042000, 0x20030418, 4)
	b.sensors.failed = 1
	b.exchange()
	boot = report(b)
	check("UPTIME 00:00:00" in boot and "MCU 418   REV 2003" in boot and "FLASH 256 KIB" in boot)
	check("NO VALID SAMPLES" in boot and "DEFAULT MAP" in boot and not b.card.starts)
	for _ in range(4):
		b.advance(15500000)
	check("UPTIME 00:01:02" in report(b))
	check(not b.panel.pixels)
	return dict(panels=2, pages=6, switch_combinations=16, map_checks_per_panel=5,
		wrap_seconds=62, timed_samples=32, read_only=True)
