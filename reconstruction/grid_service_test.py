"""Exercise G32 and G33 through the serial receiver after reading the SD profile."""
from struct import pack, unpack

from unicorn import arm_const as arm

from machine import REGS, require
from probe_test import CONTACT, FLAGS, PLANNED, REMAINING, SWITCH, TOWER, bits
from profile_provider_test import CONFIG, MIRROR, UI, ProfileBoard, Volume, card, Independent
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_mount import NAMES
from sd_profile import PATH
from thermal_board_axes import FIELDS as AXES, MOTION
from thermal_board_geometry import FIELDS as GEOMETRY, POINTS
from thermal_plane_test import CURRENT, number


class Profile(ProfileBoard):
	executable = "application_services.elf"

	def configuration(self):
		# The reader selects delta mode from the file after this check.
		require(self.m.read(CONFIG+4, 1) == 0)


class Contacts(Profile):
	"""A simulated bed 320 steps below the start of each probe stroke."""
	motion = ("home_axes", "move_to", "move_to_real", "probe_move", "sample_endstops", "wait_motion")
	devices = (*Profile.devices, *motion)

	def device(self, u, pc, width, name):
		if name not in self.motion:
			return super().device(u, pc, width, name)
		m = self.m
		x, y, z, e = (u.reg_read(r) for r in REGS[:4])
		self.calls[name] += 1
		if name == "home_axes":
			self.homes.append((x, y, z))
		elif name in ("move_to", "move_to_real"):
			if x != bits(999999) and y != bits(999999):
				self.travel.append((number(x), number(y)))
			for axis, word in enumerate((x, y, z)):
				if word != bits(999999):
					m.write(CURRENT+4*axis, word)
					m.write(PLANNED+4*axis, round(80*number(word)) & 0xffffffff)
		elif name == "sample_endstops":
			m.write(SWITCH, 0)
		elif name == "probe_move":
			require(x == y == e == 0)
			m.write(PLANNED+8, (m.read(PLANNED+8)+z) & 0xffffffff)
			for axis in range(3):
				at = TOWER+4*axis
				m.write(at, (m.read(at)+z) & 0xffffffff)
			if m.read(FLAGS, 1) & 64:
				require(m.read(REMAINING) == 0xffffffff and z > 0x80000000)
				self.points.append(unpack("<ff", u.mem_read(CURRENT, 8)))
				left = (-z-320) & 0xffffffff
				m.write(REMAINING, left)
				m.write(CONTACT, (m.read(TOWER+8)+left) & 0xffffffff)
		u.reg_write(REGS[0], 1)
		u.reg_write(arm.UC_ARM_REG_PC, u.reg_read(arm.UC_ARM_REG_LR))

	def check_path(self, line, expected, homes):
		self.travel, self.points, self.homes = [], [], []
		self.send(line)
		require(self.homes == [(1, 1, 1)]*homes)
		require(self.points == self.travel == expected, line, self.points, self.travel, expected)
		require(self.uart[-1].count(b"Z-probe:22.00 ") == len(expected), line, self.uart[-1][:80])
		require(b"Error:" not in self.uart[-1])
		return len(expected)


def boot(sections, entries, data, *, delta, writes=0, cls=Profile):
	fs, _ = card(Independent(sections, entries), 7000, 2, data)
	b = cls(sections, entries, bytes(2048), delta)
	b.attach_card(Volume(7000, 1, 0), 2, fs.disks[0].blocks, False)
	b.start(0x5a)
	require(b.opens == [(name, 1) for name in (PATH, *NAMES)])
	require(b.m.read(VOLUMES+4) == VOLUME and not b.m.read(LOCKS))
	require(b.calls["spi_write"] == writes and b.disk.blocks == fs.disks[0].blocks)
	return b


def check_motion(b, scales, minimum):
	require(b.u.mem_read(MOTION+0x2c, 16) == pack("<4f", *scales))
	require(b.m.read(UI+0x27c) == bits(minimum))
	b.send(b"M114\n")
	require(b.uart[-1].endswith(b"X:0.00 Y:0.00 Z:0.000 E:0.0000\r\n"))
	b.send(b"M360\n")
	require(b"Config:NumExtruder:1\r\n" in b.uart[-1])
	b.send(b"M205\n")
	require((b"EPR:3 11 %.4f " % scales[2]) in b.uart[-1])
	require((b"EPR:3 200 %.3f Extr.1 steps per mm" % scales[3]) in b.uart[-1])


def layouts(sections, entries, original_profile):
	# A square with independent X and Y edges gives an exact reference
	# for both spacings. The Q5 profile instead uses three probe positions.
	cases = [(1, 3, 86), (1, 5, 64), (0, 5, 86)]
	total = []
	for option in cases + ([None] if original_profile is not None else []):
		if option is None:
			method, size, radius = 0, 5, 86
			coords = POINTS
			data = original_profile
		else:
			method, size, radius = option
			coords = (-20, -20, 20, -20, -20, 20)
			values = {f.key: f.profile for f in (*AXES, *GEOMETRY)}
			values.update(BED_LEVELING_METHOD=method, BED_LEVELING_GRID_SIZE=size, cfg_G33_delta_radius=radius)
			for i, value in enumerate(coords):
				values[f"Z_PROBE_{'XY'[i%2]}{1+i//2}"] = value
			data = "".join(f">{name} {value}\n" for name, value in values.items()).encode()
		b = boot(sections, entries, data, delta=True, writes=5 if option is None else 0, cls=Contacts)
		check_motion(b, (80, 80, 80, 367), 175 if option is None else 150)
		require(b.m.read(UI+0x2d9, 1) == method and b.m.read(UI+0x304) == bits(size))
		require(b.u.mem_read(MIRROR+0x330, 24) == pack("<6f", *coords))
		require(b.m.read(UI+0x374) == b.m.read(MIRROR+0x7e1) == radius)
		if method:
			axis = range(-20, 21, 40//(size-1))
			path = [(x, y) for x in axis for y in axis]
		else:
			path = list(zip(coords[::2], coords[1::2]))
		count = b.check_path(b"G32 S0\n", path, 2)
		require(b"plane: a = " in b.uart[-1])
		axis = (-radius, -radius//2, 0, radius//2, radius)
		path = [(x, y) for y in reversed(axis) for x in axis if abs(x) != radius or abs(y) != radius]
		contacts = b.check_path(b"G33\n", path, 0)
		require(b.uart[-1].count(b"G33 X") == 25)
		total.append((count, contacts))
	return total
