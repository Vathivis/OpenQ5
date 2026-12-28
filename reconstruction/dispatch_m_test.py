"""Check M command selection, hardware requests, settings writes and the SD call boundaries."""
from itertools import product
from struct import pack

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import build
from dispatch_g_test import D, SLOT, PENDING, PRINT, STAMP, UI, XYZ, E, S, P, setup as setup_motion
from machine import FLASH, REGS, SP, require
from sd_browser_page import continuation
from terminal import compare_stop
from thermal_targets_test import TOOLS, TABLE, FIRST, BED, CONFIG, TICK, DEBUG, bits
from settings import MIRROR
import reports

F, T, TEXT = 256, 512, 0x8000
PATH = SLOT+0x100
NAME = PRINT+0x49c
CARD = 0x20009a24
FAN = 0x2000202a
FLAGS = 0x20002026
COUNTS = dict(output_mode=2, write_output=2, write_pwm=2, read_input=1,
	power_off_screen=0, stop_machine=1, pin_write=2, idle_service=0, pin_mode=2, pin_read=1,
	report_heater_error=0, set_bed_target=2, wait_heater=1, set_fan_duty=1, report_endstops=0,
	heater_integral_limits=1, pid_autotune=5, report_settings=0, m206_update=1,
	delta_towers=2, set_case_light=1, report_case_light=0, report_config=0,
	save_coordinates=0, restore_coordinates=5, settings_load=1, factory_reset=0,
	suspend_extruders=0, wait_hotends=0, probe_result=2, menu_clear=0, menu_03=0,
	menu_06=0, print_time_reset=0, print_time_start=0, print_time_stop=0)
COMMON = ("update_kinematics", "select_extruder", "set_hotend_target", "sample_endstops",
	"settings_store", "fatal_stop", "fatal_report", "receive_commands", "gui_pump", "touch_map",
	"wake_display", "manage_heaters", "periodic_temperature_report", "refresh_screen", "transfer_poll")
SERVICES = (*COUNTS, *COMMON, "buffer_write", "nv_read", "nv_write")


def setup(pair, tools=2, bed=1, failure=False, pending=0, buffered=True, delta=True):
	setup_motion(pair, tools, delta, buffered=buffered, tick=0xfffff210, increment=500)
	pair.write(CONFIG+0x75, bed, 1)
	pair.write(CONFIG+7, 1, 1)
	pair.write(TABLE+0x21, 255, 1)
	pair.write(PENDING, pending)
	pair.write(D+0x1b0, pack("<ii", 80, 95))
	pair.write(D+0x1cc, pack("<If", 100, 10000.25))
	pair.write(MIRROR+0x7d, pack("<If", 86400+123, 123.5))
	pair.write(MIRROR+0x3a5, pack("<3f", 0.1, 0.2, 0.3))
	pair.write(UI+0x9f, 1, 1)
	for i, heater in enumerate([FIRST+i*0x9c for i in range(tools)]+[BED]):
		pair.write(TABLE+4*i, heater)
		pair.write(heater, i, 1)
		pair.write(heater+8, pack("<ff", 49.5+i, 52))

	def service(name, n):
		def invoke(m, *args):
			if n==5:
				args += (m.read(m.cpu.reg_read(arm.UC_ARM_REG_SP)),)
			m.events.append((name, *args[:n]))
			if name=="report_heater_error":
				return int(failure)
			if name=="idle_service":
				m.write(TICK, (m.read(TICK)+5000) & 0xffffffff)
			if name=="pin_read":
				wanted = int(m.read(SLOT+32)!=0)
				return wanted ^ (sum(e[0]==name for e in m.events)<3)
			if name=="set_bed_target":
				m.write(BED+12, args[0])
			if name=="probe_result":
				return bits(-0.125)
			return 1
		return invoke

	for name, count in COUNTS.items():
		pair.mock(name, service(name, count))


def command(pair, code, fields=0, extra=0, *, s=1, p=2, tool=0, x=1.5, y=-2.25, z=3.75, e=2,
		f=26, r=2.5, argument=0.25, path=b"TEST.GCO"):
	pair.write(SLOT, pack("<6H5f2i4f", fields|2, extra, 0, code, 0, 0, x, y, z, e, f, s, p, 1.5, 0, r, argument))
	pair.write(SLOT+0x54, pack("<IB", PATH, tool))
	pair.write(PATH, path+b"\0")


def run(pair, code, fields=0, extra=0, **kwargs):
	command(pair, code, fields, extra, **kwargs)
	try:
		pair.call("dispatch_m", SLOT, limit=1200000)
	except AssertionError as error:
		raise AssertionError(code, fields, extra, kwargs, *error.args) from error
	return [e for e in pair.original.events if e[0] in COUNTS or e[0] in COMMON]


def selection(pair):
	# A recognized empty command stays silent even when the error channel is enabled.
	for code in (3, 4, 5, 26, 29, 80, 117, 350, 907, 908, 909, 910, 0, 6, 112, 998, 65535):
		for level in (0, 4):
			setup(pair)
			pair.write(DEBUG, level, 1)
			run(pair, code, XYZ|E|S|P)
			require(bool(reports.output(pair.original)) == bool(level and code in (0, 6, 112, 998, 65535)))
	for code in (20, 23, 28, 30, 32):
		setup(pair)
		pair.write(CARD, 1, 1)
		require(not run(pair, code))
	for code, flags, value in product((81, 82, 83, 84, 85, 203, 209, 281, 302, 355, 360, 400, 401,
			450, 451, 452, 453, 500, 501, 502, 601, 602, 603, 999), (0, S, P, S|P), (-1, 0, 1, 255)):
		setup(pair, pending=int(code in (84, 400, 602)), buffered=value!=255)
		pair.write(0x20002302, 1, 1)
		pair.write(0x2000cb5e, 1, 1)
		pair.write(FLAGS, 0xff, 1)
		pair.write(FAN-1, 1, 1)
		pair.write(UI+0x9f, value & 255, 1)
		events = run(pair, code, flags, s=value, p=value)
		if code==84:
			require((("stop_machine", 1) in events) == (not flags&S))
		if code==500:
			require(pair.original.read(0x2000cb5e, 1)==2)
		if code==999:
			require(events == ([("fatal_stop", b"Testing fatal error")] if flags&S else [("fatal_report",)]))


def pins(pair):
	blocked = {0, 1, 12, 13, 17, 23, 26, 29, 30, 31, 32, 33, 34, 35, 49, 50, 51, 57, 58, 62, 65, 70}
	for pin, value in product(range(-1, 91), (None, -1, 0, 128, 255, 256)):
		setup(pair)
		events = run(pair, 42, P | (S if value is not None else 0), s=value or 0, p=pin)
		if pin < 0 or pin in blocked or (value is not None and not 0<=value<=255):
			require(not events and b"Error:" in reports.output(pair.original))
		elif value is None:
			require(events==[("output_mode", pin, 2), ("read_input", pin)])
		else:
			require(events==[("output_mode", pin, 1), ("write_output", pin, value), ("write_pwm", pin, value)])
	setup(pair)
	require(not run(pair, 42))
	for fields, value, x in product((0, S, P, S|P, S|P|8), (0, 1, 9), (0, 1)):
		setup(pair)
		events = run(pair, 226, fields, s=value, p=45, x=x)
		require(events.count(("pin_read", 45)) == (3 if fields & (S|P)==(S|P) else 0))
	for mask, value in product(range(8), (None, 0, -1, 3, 100)):
		setup(pair)
		pair.write(CONFIG+0xf9, bytes((0, 1, 2)))
		events = run(pair, 99, mask*8 | (S if value is not None else 0), s=value or 0)
		require(sum(e[0]=="pin_write" for e in events)==2*mask.bit_count())

def thermal(pair):
	for code, tools, bed, fault, flags in product((104, 109, 140), (0, 1, 2), (0, 1), (0, 1, 2),
			(0, S, P, S|P, S|F, S|F|T, S|T)):
		setup(pair, tools=tools, bed=bed, failure=fault==1, pending=2)
		pair.write(DEBUG, 8 if fault==2 else 0, 1)
		events = run(pair, code, flags, s=185, tool=0)
		enabled = bool(not fault and (tools or code==140) and flags&S)
		require(any(e[0] in ("set_hotend_target", "set_bed_target") for e in events) == enabled)
		if enabled:
			require(events[-1][1] == bits(185))
		if fault==1:
			require(not any(e[0]=="receive_commands" for e in events))
	for code, tool, temp, rate in product((104, 109), (0, 1, 2, 255), (0, 205), (-1, 0, 0.01)):
		setup(pair, pending=2)
		events = run(pair, code, S|T|F, s=temp, tool=tool, f=rate)
		require(events[-1] == ("set_hotend_target", bits(temp), int(tool!=0), rate>0, code==109))
		require(events.count(("receive_commands",)) == (2 if not temp or code==109 else 0))
	for tools, bed, buffered, flags in product((0, 1, 2), (0, 1), (False, True), (0, 8)):
		for code in (105, 115, 116, 119):
			setup(pair, tools=tools, bed=bed, buffered=buffered, pending=1)
			events = run(pair, code, flags)
			if code==116:
				require(len(events)==tools+bed)
			elif code==119:
				require(events[-3:]==[("sample_endstops",)]*2+[("report_endstops",)])
			elif code==115:
				require(reports.output(pair.original).startswith(b"FIRMWARE_NAME:Robin"))
	for code, pending, override, old, target in product((106, 107), (0, 1), (0, 1, 2), (0, 109, 255),
			(None, -1, 0, 109, 255, 256, 511)):
		setup(pair, pending=pending)
		pair.write(FAN, old, 1)
		pair.write(FAN-1, override==1, 1)
		pair.write(FLAGS, (override==2)*8, 1)
		pair.write(UI+0x71, 77, 1)
		events = run(pair, code, S if target is not None else 0, s=target if target is not None else 17)
		if pending:
			require(not events)
		if code==106 and override==2:
			require(pair.original.read(UI+0x71, 1)==77)
	for code in (106, 107):
		setup(pair)
		pair.write(FAN, 85, 1)
		require(not run(pair, code, S|P, p=1, s=102))
		require(pair.original.read(FAN, 1)==85)
	for flags, selected, bed, tools in product((0, S, P, S|P), (-8, 0, 1, 8, 0x101), (0, 1, 2), (0, 1, 3)):
		setup(pair, tools=tools, bed=bed)
		pair.write(DEBUG, 8, 1)
		run(pair, 111, flags, s=selected, p=selected)


def bed_wait(pair):
	# A wait outside the tolerance must either reach the target or consume
	# the cancellation flag. The tick crosses wrap while a heater is pending.
	for enabled, dry, temp, target in product((0, 1), (0, 1), (15, 55, 59, 63), (0, 25, 26, 60)):
		setup(pair, bed=enabled, pending=2)
		pair.write(DEBUG, 8 if dry else 0, 1)
		pair.write(BED+8, bits(temp))
		pair.write(0x2000cd6d, 1, 1)
		run(pair, 190, S|F, s=target)
		heating = enabled and not dry and target>25 and target-temp>=5
		require(pair.original.read(0x2000cd6d, 1)==int(not heating))
	for count, present, buffered, cancel in product((0, 1, 2), (0, 1), (False, True), (False, True)):
		setup(pair, tools=count, buffered=buffered)
		pair.write(CONFIG+7, present, 1)
		pair.write(TABLE+0x21, 0 if present else 255, 1)
		pair.write(BED+8, pack("<2f", 15, 60))
		pair.write(0x2000ce86, 1, 1)
		pair.write(0x2000ce85, 1, 1)
		pair.write(0x200028b5, 1, 1)
		pair.write(0x20001cd9, 99, 1)
		pair.write(0x2000a41a, 1, 1)
		pair.write(0x2000a41c, 2)
		pair.write(0x2000cbd4, 2)
		pair.write(0x2000ce88, 1, 1)

		def heat(m, *_):
			m.write(TICK, (m.read(TICK)+1001)&0xffffffff)
			m.write(0x2000ce86, 1, 1)
			m.events.append(("heat",))
			if m.events.count(("heat",))==2:
				if cancel:
					m.write(0x2000cd6d, 1, 1)
				else:
					m.write(BED+8, bits(59.5))

		pair.mock("manage_heaters", heat)
		run(pair, 190)
		require(pair.original.events.count(("heat",))==2 and not pair.original.read(0x2000cd6d, 1))

def motion(pair):
	for delta, flags, code in product((False, True), range(16), (92, 201, 202, 207, 402, 890)):
		setup(pair, delta=delta)
		events = run(pair, code, flags*8 | (F if delta else 0))
		if code in (92, 201, 202):
			require(events[0] == ("update_kinematics",))
		if code==402:
			want = tuple((flags>>i)&1 for i in range(4))
			require(events==[("restore_coordinates", *want, bits(26 if delta else 65))])
		if code==890:
			require(bool(events)==(flags&3==3))
	for flags, extra in product(range(8), range(16)):
		setup(pair)
		events = run(pair, 665, flags*8, extra)
		primary = (0x7c5,) if extra&1 else (0x371,) if extra&8 else (0x734, 0x375) if extra&4 else ()
		towers = tuple(0x3a5+4*i for i in range(3) if flags & (1<<i))
		writes = tuple(e[1] for e in pair.original.events if e[0]=="store")
		require(writes == primary+towers)
		require(events.count(("update_kinematics",)) == (primary == (0x734, 0x375)))
		save = int(bool(primary) and not extra&1)
		require(events.count(("settings_store", 0)) == save+len(towers))
	for code, change in product((220, 221), (None, -1, 0, 24, 25, 99, 200, 201, 500, 501, 65535)):
		setup(pair)
		run(pair, code, S if change is not None else 0, s=change or 0)
		limit = 500 if code==220 else 200
		expected = 100 if change is None else min(limit, max(25, change))
		require(pair.original.read(D+(0x1b0 if code==220 else 0x1b4))==expected)
	for tool, extra, diameter in product((None, 0, 1, 2), (0, 4, 8, 12), (-1, 0, 1.75, 2.85)):
		setup(pair)
		run(pair, 200, T if tool is not None else 0, extra, tool=tool or 0, r=diameter, argument=-diameter)
		value = -diameter if extra&8 else diameter if extra&4 else 0
		addr = TOOLS + int(tool!=0)*0x9c+0x94
		require(pair.original.read(addr)==bits(value))
	for geometry, z in product((0, 1), (-3.5, 0, 18, float("inf"))):
		setup(pair, delta=geometry)
		pair.write(D+0xe0, bits(z))
		events = run(pair, 251)
		require(events[0]==("update_kinematics",) and events[-1]==("settings_store", 0))
	for bad, axis, inches in product((0, 0x7f800000, 0x7fc12345), (0, 1, 2), (0, 1)):
		setup(pair)
		pair.write(D+0xd8+axis*4, bad)
		pair.write(D+0x108, inches, 1)
		run(pair, 114)
		require((b"M114 " in reports.output(pair.original))==bool(bad))


def settings_and_pid(pair):
	for code, s, p, extra, bed in product((204, 303), (None, -1, 0, 1, 2, 255), (None, -1, 0, 1, 5),
			(0, 4), (0, 1)):
		setup(pair, bed=bed)
		flags = (S if s is not None else 0) | (P if p is not None else 0) | (XYZ if extra else 0)
		events = run(pair, code, flags, extra, s=s or 0, p=p or 0)
		if code==204:
			require(bool(events)==(s is None or s>=0 and (s<2 or bed)))
		else:
			channel = min(1+bed, max(p or 0, 0))
			require(events == [("pid_autotune", (FIRST, FIRST+0x9c, BED)[channel], bits(150 if s is None else s),
				channel, 2 if extra else 5, bool(extra))])
	for code, s, p in product((205, 206, 320, 321, 322, 323), (None, -1, 0, 1, 3), (None, 0, 1, 2)):
		setup(pair)
		pair.write(D+0x28, s==0, 1)
		flags = (S if s is not None else 0) | (P if p is not None else 0)
		events = run(pair, code, flags, s=s or 0, p=p or 0)
		if code in (320, 321, 322):
			require((("settings_store", 0) in events)==bool(s))


SITES = {20: 0x12cda, 21: 0x12ce8, 22: 0x12cf6, 23: 0x12d46, 24: 0x12d7e,
	25: 0x12dbc, 27: 0x12de0, 28: 0x12df8, 30: 0x12e10, 32: 0x12e28}


def card_requests(pair):
	# Compare the last mapped instruction and the named C stop. Do not execute a card request.
	with (build.OUT / "compare.elf").open("rb") as stream:
		symbol, = ELFFile(stream).get_section_by_name(".symtab").get_symbol_by_name("card_request")
		require(symbol["st_info"]["bind"] == "STB_LOCAL")
		stop = symbol["st_value"] & ~1

	def monitor(m, entry, handles):
		original = m is pair.original
		pc = FLASH+SITES[code] if original else stop
		handles.append(m.cpu.hook_add(uc.UC_HOOK_CODE, lambda cpu, *_: cpu.emu_stop(), None, pc, pc))

		def check():
			require(m.cpu.reg_read(arm.UC_ARM_REG_PC)==pc, "Wrong stop", code)
			state, arg, mode, number = (m.cpu.reg_read(reg) for reg in REGS[:4])
			require(state==PRINT, "Print state", code, hex(state))
			if original:
				require(m.cpu.reg_read(arm.UC_ARM_REG_SP)==SP-56)
			else:
				require(number==code and mode==0)
			if code==20:
				if fields&TEXT and path[1:2]==b":":
					require(arg==PATH)
				else:
					require(m.string(arg)==b"1:")
			elif code in (23, 28, 30, 32):
				require(arg==PATH and m.string(PATH)==expected)
				if code==23:
					require(mode==0 and m.string(NAME)==expected)
			elif code==25 or not original:
				require(arg==0)
		return check

	for code, status, fields, path in product(SITES, range(4), (0, TEXT),
			(b"", b"A", b"test.gco", b"0:/a.gco", b"1:/A", b"dir/1:/test.gco", b"x"*96)):
		if code==20 and status or code in (23, 28, 30, 32) and not fields:
			continue
		setup(pair)
		pair.write(CARD, status, 1)
		pair.write(NAME, b"z"*100)
		pair.write(0x200027e8, 0x80, 1)
		command(pair, code, fields, path=path)
		expected = b"1:/"+path if code==23 and b"1:" not in path else path
		compare_stop(pair, "dispatch_m", (SLOT,), monitor, limit=100000)
		bit = 2 if code==24 and status==2 else 1 if code==25 and status==1 else 0
		require(pair.original.read(0x200027e8, 1)==0x80|bit)
		require((("print_time_reset",) in pair.original.events)==(code==24 and status!=2))


def card_returns(pair):
	# Supply independent post-call state for each nontrivial continuation.
	with continuation(pair, "dispatch_m", 0x12d4a, "selected_file", {4: PRINT}, frame=56) as view:
		for name in (b"", b"1:/test.gco", b"A"*99):
			setup(pair)
			pair.write(NAME, name+b"\0")
			pair.write(0x20002268, b"z"*100)
			view.call("dispatch_m")
			require(pair.original.string(0x20002268)==name)
	for start, offset in ((1, 0x12d82), (0, 0x12dc0)):
		with continuation(pair, "dispatch_m", offset, "print_transition", {4: PRINT}, frame=56) as view:
			for active in (0, 1, 2, 255):
				setup(pair)
				pair.write(PRINT+0x46d, active, 1)
				view.call("dispatch_m", start)
				expected = [("menu_clear",), ("print_time_start",) if start else ("print_time_stop",),
					("menu_03",) if start else ("menu_06",)]
				require(pair.original.events == (expected if active else []))


def wait_services(pair):
	# Reach the UI timeout and the heater/report tick in each inlined motion wait.
	for code, due, enabled in product((84, 104, 109, 119, 190, 226, 400, 602), (1, 2), (0, 1)):
		setup(pair, pending=2)
		pair.write(UI+0x1ee, 1, 1)
		pair.write(UI+0x1f0, 2)
		pair.write(0x2000cbd4, due)
		pair.write(0x2000ce88, 1, 1)
		pair.write(0x2000ce86, 1, 1)
		pair.write(0x2000ce85, enabled, 1)
		pair.write(0x200028b5, 1, 1)
		pair.write(0x20001cd9, 99, 1)
		events = run(pair, code, P|S if code==226 else P, p=45)
		require(("wake_display",) in events and ("manage_heaters",) in events)
		require(events.count(("periodic_temperature_report",))==enabled)
	for saved, ready in product(range(3), range(3)):
		setup(pair)
		pair.write(0x20002302, ready, 1)
		pair.write(0x2000cb5e, saved, 1)
		run(pair, 500)
		require(pair.original.read(0x2000cb5e, 1)==(2 if saved==ready==1 else saved))


def edge_cases(pair):
	for flow in (-1, 25, 201):
		setup(pair)
		pair.write(D+0x1b4, flow & 0xffffffff)
		run(pair, 200, extra=4, r=1.75)
		require(pair.original.read(D+0x1b4)==min(max(flow, 25), 200))
		run(pair, 221, S, s=flow)
	for axis in range(3):
		setup(pair)
		pair.write(D+0x3c+4*axis, 0x7fc00000)
		run(pair, 251)
		require(b"M251 " in reports.output(pair.original))
	for temp, rate in product((29, 128, float("inf"), float("nan")), (None, -1, 0, 1, float("nan"))):
		setup(pair)
		pair.write(BED+8, bits(temp))
		pair.write(0x2000cd6d, 1, 1)
		events = run(pair, 190, S | (F if rate is not None else 0), s=65, f=rate or 0)
		require(events[0]==("set_bed_target", bits(65), bool(rate and rate>0)))


def verify(pair):
	with pair.intercept(*SERVICES):
		selection(pair)
		pins(pair)
		thermal(pair)
		bed_wait(pair)
		wait_services(pair)
		edge_cases(pair)
		motion(pair)
		settings_and_pid(pair)
		card_requests(pair)
		card_returns(pair)
