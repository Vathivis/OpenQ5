"""Check all G dispatch paths, including early exits, measurement faults and stored adjustments."""
from itertools import product
from struct import pack, unpack

from unicorn import arm_const as arm

from machine import require
from bed import FLAGS, MATRIX, MOTION as D
from command_support_test import PRINT, UI
from kinematics import CONFIG, DERIVED, MIRROR
from thermal_targets_test import TABLE, TOOLS, TICK, DEBUG, bits
import reports
import settings

SLOT = 0x20004000
STAMP = 0x20000cc4
PENDING = 0x20000ce0
XYZ, E, S, P = 56, 64, 1024, 2048
# Argument counts include the words on the caller's stack. Ignore unused registers.
CALLS = dict(linear_move=1, delta_queue=3, survey_move=2, arc_move=1, firmware_retract=3,
	home_axes=3, home_cartesian=3, probe_start=1, probe_end=0, probe_measure=4, probe_max=0,
	probe_move=8, seek_towers=1, move_to=5, move_to_real=6, update_kinematics=0,
	settings_store=1, sample_endstops=0, fatal_stop=1, fatal_report=0, g32_level=1,
	survey_entry=0, mesh_list=1, mesh_edit=4, mesh_reset=0, select_extruder=1,
	set_hotend_target=4, receive_commands=0, gui_pump=0, touch_map=0, manage_heaters=0,
	periodic_temperature_report=0, refresh_screen=0, transfer_poll=0, wake_display=0)
SERVICES = (*CALLS, "nv_write", "nv_read", "buffer_write")


def setup(pair, tools=2, delta=True, leveling=True, buffered=True, samples=(), ok=True,
		linear=True, upper=218.25, tick=12345678, increment=1):
	pair.reset()
	settings.configure(pair)
	reports.configure(pair, buffered)
	pair.write(TICK, tick)
	pair.write(STAMP, 0x22222222)
	pair.write(CONFIG+4, 3 if delta else 0, 1)
	pair.write(CONFIG+0x74, tools & 255, 1)
	pair.write(DERIVED+0x7e, int(delta), 1)
	pair.write(DERIVED+0x88, bits(3.75))
	pair.write(DERIVED+0x94, bits(1.25))
	pair.write(MIRROR+0x330, pack("<7f", -10, -20, 10, -20, 0, 20, 86))
	pair.write(MIRROR+0x375, bits(106.5))
	pair.write(FLAGS, 32 if leveling else 0, 1)
	pair.write(MATRIX, pack("<9f", 1, 0, 0, 0, 1, 0, 0, 0, 1))
	pair.write(D+0x2c, pack("<8f", 80, 90, 100, 367, 1/80, 1/90, 1/100, 1/367))
	pair.write(D+0x8c, pack("<4i", 160, -360, 500, 35))
	pair.write(D+0xbc, pack("<3f", 60, 70, 80))
	pair.write(D+0xc8, pack("<3i", 600, 700, 800))
	pair.write(D+0xd8, pack("<3f", 2, -4, 5))
	pair.write(D+0xf0, pack("<3f", 1, 2, 3))
	pair.write(D+0x184, 20000)
	pair.write(D+0x190, 100)
	pair.write(D+0x198, pack("<6f", 3, 0, 4, 200, 5, 65))
	pair.write(D+0x1c0, pack("<3f", -3, 4, 1))
	pair.write(TABLE+0x24, TOOLS + (tools > 1)*0x9c)
	for i in range(tools):
		base = TOOLS + 0x9c*i
		pair.write(base, i, 1)
		pair.write(base+12, 123+i)
		pair.write(base+0x38, pack("<ff", -2 if i%2 else 25, (-1, 210, 40, 0, 40.1, 12)[i]))

	def service(name, n):
		def invoke(m, *args):
			if n > 4:
				sp = m.cpu.reg_read(arm.UC_ARM_REG_SP)
				args += unpack(f"<{n-4}I", m.cpu.mem_read(sp, (n-4)*4))
			values = args[:n]
			if name == "fatal_stop":
				values = (m.string(args[0]),)
			m.events.append((name, *values))
			if name == "receive_commands":
				m.write(TICK, (m.read(TICK)+increment) & 0xffffffff)
				m.write(PENDING, max(0, m.read(PENDING)-1))
			if name == "linear_move":
				return int(linear)
			if name == "probe_measure":
				i = sum(e[0] == name for e in m.events)-1
				return bits(samples[i] if i < len(samples) else 5.25)
			if name == "probe_max":
				return bits(upper)
			if name in ("probe_end", "move_to_real", "move_to", "survey_entry"):
				m.write(D+0x1ac, bits(20))
			if name == "select_extruder":
				m.write(TABLE+0x24, TOOLS+0x9c*args[0])
			return int(ok)
		return invoke

	for name, count in CALLS.items():
		pair.mock(name, service(name, count))


def run(pair, g, fields=0, extra=0, *, x=1.5, y=-2.75, z=3, e=0.25, s=0, p=0, r=0, script=0, skip=False):
	pair.write(SLOT, pack("<6H5f2i3f", fields | 4, extra, 0, 0, g, 0, x, y, z, e, 90, s, p, 0, 0, r))
	pair.write(SLOT+0x59, script, 1)
	try:
		pair.call("dispatch_g", SLOT, limit=1200000)
	except AssertionError as error:
		raise AssertionError(g, fields, extra, x, y, z, s, p, r, *error.args) from error
	m = pair.original
	require(m.read(STAMP) == (0x22222222 if skip else m.read(TICK)), g, m.read(STAMP))
	return [event for event in m.events if event[0] in CALLS]


def motion(pair):
	for g, height, s, delta, proceed, ok in product((0, 1), (0, 3, 4), (None, 0, -1), (0, 1), (0, 1), (0, 1)):
		setup(pair, delta=delta, linear=proceed, ok=ok)
		pair.write(PRINT+0x46c, 1, 1)
		pair.write(PRINT+0x460, 87654)
		pair.write(PRINT+0x940, PRINT+0x93c)
		pair.write(UI+0x1dc, bits(height))
		pair.write(UI+0x1d8, 1, 1)
		events = run(pair, g, S if s is not None else 0, s=s or 0, skip=height>3)
		require(pair.original.read(PRINT+0x93c) == 87654)
		expected = [("linear_move", SLOT)]
		if proceed:
			expected.append(("delta_queue", 0, 1, 1) if delta else ("survey_move", 0, 1))
		require(events == ([] if height>3 else expected))
		require((b"returns error" in reports.output(pair.original)) == (height<=3 and proceed and delta and not ok))
	for g in (2, 3):
		setup(pair)
		require(run(pair, g) == [("arc_move", SLOT)])
	for g, count, s in product((10, 11), (-1, 0, 1, 2, 6), (None, -1, 0, 1, 255)):
		setup(pair, tools=count)
		active = pair.original.read(TABLE+0x24)
		events = run(pair, g, S if s is not None else 0, s=s or 0)
		require(events == ([("firmware_retract", active, g==10, count>1 and (s or 0)>0)] if count>0 else []))
	for pending, flags, tick in product((0, 2), (0, S, P, S|P), (0, 0xfffffffe)):
		setup(pair, tick=tick, increment=250)
		pair.write(PENDING, pending)
		pair.write(0x20001cd9, 99, 1)
		pair.write(0x2000ce86, 1, 1)
		pair.write(0x2000ce85, 1, 1)
		pair.write(0x200028b5, 1, 1)
		events = run(pair, 4, flags, s=1, p=500)
		require(events.count(("receive_commands",)) == pending+(5 if flags & S else 3 if flags & P else 1))
		require(events.count(("manage_heaters",)) == 1)
	for g, script in product((20, 21, 90, 91, 135, 333, 8, 65535), (0, 1, 2)):
		setup(pair, buffered=script!=2)
		pair.write(DEBUG, 4 if script else 0, 1)
		pair.write(D+0x108, bytes([1, 0, 1]))
		run(pair, g, script=script)
	for fields, inches in product(range(16), (0, 1)):
		setup(pair)
		pair.write(D+0x108, inches, 1)
		run(pair, 92, fields*8)


def homing(pair):
	for axes, delta, resume, stage, pending in product(range(16), (0, 1), (0, 1, 2), (1, 2), (0, 1)):
		setup(pair, delta=delta)
		pair.write(UI+0x1d8, resume, 1)
		pair.write(0x20002302, 1, 1)
		pair.write(0x2000cb5e, stage, 1)
		pair.write(0x2000c72c, pending, 1)
		events = run(pair, 28, axes*8)
		mask = axes or 7
		expected = ("home_axes" if delta else "home_cartesian", mask&1, (mask>>1)&1, (mask>>2)&1)
		require(events == ([] if resume==1 or axes==8 else [expected]))
		require(pair.original.read(D+0x98) == (0 if resume!=1 and axes&8 else 35))


def probes(pair):
	for delta, switches, restore, s, failure in product((0, 1), (0, 1), (0, 1), (None, -1, 0, 1, 2), range(-1, 4)):
		heights = [4.1, 4.25, 4.3125]
		if failure in range(3):
			heights[failure] = -888
		setup(pair, delta=delta, leveling=restore, samples=heights, upper=-888 if failure==3 else 218)
		pair.write(DERIVED+11, switches, 1)
		events = run(pair, 29, S if s is not None else 0, s=s or 0)
		m = pair.original
		measured = [e[1:] for e in events if e[0] == "probe_measure"]
		count = failure+1 if failure in range(3) else 3
		require(measured == [(1, 0, 1, 0), (0, 0, 1, 1), (0, 1, 1, 1)][:count])
		failed = failure in range(3) or bool(failure==3 and switches and not delta and s)
		require((("settings_store", 0) in events) == (s==2 and not failed))
		require((("fatal_stop", b"G29 leveling failed!") in events) == failed)
		require(("probe_end",) in events and m.read(D+0x1ac)==bits(65))
		require(bool(m.read(FLAGS, 1)&32) == (restore and failure not in range(3)))
	for mode, failed in product((None, -1, 0, 1, 2, 3, 4, 257), (False, True)):
		setup(pair, samples=[-888 if failed else 8.5])
		pair.write(0x2000cd98, b"\x7e"*20)
		pair.write(0x20001974, b"\x7e"*201)
		events = run(pair, 30, P if mode is not None else 0, p=mode or 0)
		flags = 3 if mode is None else mode
		require(events[0] == ("probe_measure", flags&1, (flags>>1)&1, 1, 1))
		require((("fatal_report",) in events) == failed)
		require((pair.original.read(0x2000cd98, 20)==0) == failed)
		require((pair.original.read(0x20001974, 201)==0) == failed)
	for enabled, stable, buffered in product((0, 1, 2), (0, 128, 255), (0, 1)):
		setup(pair, buffered=buffered)
		pair.write(CONFIG+0xbc, enabled, 1)
		pair.write(D+0x1e8, stable)
		require(run(pair, 31) == [("sample_endstops",)]*2)
		require((b"H " in reports.output(pair.original)) == bool(enabled==1 and stable&128))
	for ok in (0, 1):
		setup(pair, ok=ok)
		require(run(pair, 32, S, s=2) == [("g32_level", SLOT)]+([] if ok else
			[("fatal_stop", b"G32 leveling failed!"), ("fatal_report",)]))
	for flags, extra, ok, stage in product(range(8), (0, 4, 512, 516), (0, 1), (0, 2)):
		setup(pair, ok=ok)
		pair.write(0x20002302, 1, 1)
		pair.write(0x2000cb5e, stage, 1)
		events = run(pair, 33, flags*8, extra)
		if extra&512:
			require(events == [("mesh_list", D)])
		elif extra&4:
			require(events == [("mesh_reset",)])
		elif flags:
			require(bool(events) == (flags==7))
			require((b"define X, Y and Z" in reports.output(pair.original)) == (flags!=7))
		else:
			require(events[0] == ("survey_entry",))
			require(pair.original.read(D+0x1ac) == bits(65 if ok else 20))
			require(pair.original.read(0x2000cb5e, 1) == (stage or ok))


def calibration(pair):
	for delta, flags, height, radius in product((0, 1), range(8), (0, 19.99, 20, 20.01), (0, 4)):
		setup(pair, delta=delta)
		pair.write(D+0xe0, bits(height))
		events = run(pair, 100, flags*8, radius, x=10, y=-10.00001, z=2.75, r=0.25)
		require(bool(events) == (height<20))
		if height<20:
			require(events[-1][0] == "move_to")
			changed = {e[1] for e in pair.original.events if e[0] == "store"} - {104}
			if radius:
				require(changed == ({0x375} if delta and not flags else set()))
			else:
				require(changed == ({0x85} if flags&1 and delta else set()) | ({0x8d} if flags&4 else set()))
	for delta, single, center, r in product((0, 1), (0, 1), (0, 1, 2), (-10.001, -10, -1.5, 0, 10, 10.001)):
		setup(pair, delta=delta)
		pair.write(FLAGS, single*128, 1)
		pair.write(0x20002054, bits(12345678) if single else 12345678)
		pair.write(D+0xd8, pack("<2f", int(center==1), int(center==2)))
		events = run(pair, 100, extra=4, r=r)
		require((("update_kinematics",) in events) == bool(delta and abs(r)<=10 and (r or not center)))
	for delta, restore, g, s, left in product((0, 1), (0, 1), (131, 132, 133), (None, -1, 0, 1, 2),
			((1000, 2000, 3000), (999, 999, 999), (645, 17, -234), (-2000, -9000, -65535))):
		setup(pair, delta=delta, leveling=restore)
		pair.write(0x20002080, pack("<3i", *left))
		events = run(pair, g, S if s is not None else 0, s=s or 0)
		if g==131:
			require(events[0][0]=="move_to_real" and pair.original.read(D+0x1ac)==bits(65))
			continue
		require(events[-1] == ("home_axes", 1, 1, 1))
		stored = [e[1] for e in pair.original.events if e[0]=="store" and e[1]!=104]
		require(stored == ([0x37d, 0x37f, 0x381] if g==132 and (s or 0)>0 else []))


def tools(pair):
	setup(pair)
	pair.write(TOOLS+0x38, bits(-2))
	events = run(pair, 134)
	require(("set_hotend_target", 0, 0, 0, 1) in events)
	require(("set_hotend_target", bits(-1), 0, 0, 0) in events)
	for count, ref, selected, offset in product((0, 1, 2, 3, 5, 6), (0, 1), (None, -2, 0, 1, 2, 7), (0, 0.125)):
		setup(pair, tools=count, samples=[7+0.002*(i%4) for i in range(18)])
		flags = (P if ref else 0) | (S if selected is not None else 0) | (32 if offset else 0)
		events = run(pair, 134, flags, p=ref, s=selected or 0, z=offset)
		require((("settings_store", 0) in events) == (count>=2))
		if count>=2:
			require(events.count(("probe_end",)) == 1 and pair.original.read(TABLE+0x24)==TOOLS+0x9c)
	for fault in range(9):
		setup(pair, tools=3, samples=[-888 if i==fault else 3.75 for i in range(9)])
		events = run(pair, 134)
		require(events.count(("probe_measure", 0, 0, 1, 1)) == fault+1)
		require(("settings_store", 0) not in events and ("probe_end",) in events)
	for spread in (-0.051, -0.05, -0.049, 0, 0.049, 0.05, 0.051):
		setup(pair, samples=[0, 0, 0, spread, 0, 0])
		events = run(pair, 134)
		require((("settings_store", 0) in events) == (abs(spread)<0.05))


def boundaries(pair):
	# A wait can expire the screen timer, service a heater and wake the panel.
	for g, pending, elapsed, due in product((4, 134), (0, 1, 2), (1, 2), (0, 1)):
		setup(pair, increment=500)
		pair.write(PENDING, pending)
		pair.write(0x20001cd9, 99, 1)
		pair.write(0x2000ce86, due, 1)
		pair.write(0x2000ce85, 1, 1)
		pair.write(0x200028b5, 1, 1)
		pair.write(0x2000a41a, 1, 1)
		pair.write(0x2000a41c, 2)
		pair.write(0x2000cbd4, elapsed)
		pair.write(0x2000ce88, 1, 1)
		events = run(pair, g)
		require(events.count(("wake_display",)) == int(pending>0 or g==4))
	# Test invalid position reports after rotation, including infinities.
	for g, axis, bad in product((29, 135), range(3), (0x7f800000, 0x7fc12345)):
		setup(pair, leveling=False)
		pair.write(D+0x3c+4*axis, bad)
		run(pair, g)
	for x, y, z in product((-11, -1), (-10, 4), (0, 11)):
		setup(pair)
		run(pair, 100, XYZ, x=x, y=y, z=z)
		require(0x89 in [e[1] for e in pair.original.events if e[0]=="store"])
	# The first trim matches the saved value. No checksum write is due yet.
	setup(pair)
	checksum = sum(pair.original.cpu.mem_read(MIRROR, 1100)) & 255
	pair.write(MIRROR+104, checksum, 1)
	run(pair, 132, S, s=1)
	require([e[1] for e in pair.original.events if e[0]=="store"] == [0x37d, 0x37f, 0x381])


def verify(pair):
	with pair.intercept(*SERVICES):
		motion(pair)
		homing(pair)
		probes(pair)
		calibration(pair)
		tools(pair)
		boundaries(pair)
