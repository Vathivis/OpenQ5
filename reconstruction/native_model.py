"""Link native algorithms at a test address. No original ROM or board I/O."""
import build
from firmware_f103 import NATIVE, OUT
from machine import Machine, require


class Algorithms:
	def __init__(self, group, *units):
		work = OUT/group
		work.mkdir(parents=True, exist_ok=True)
		objects = []
		for unit in units:
			obj = work/(unit+".o")
			build.zig("clang", *build.FLAGS, "-mno-unaligned-access", "-DOPENQ5_NATIVE",
				"-c", NATIVE/(unit+".c"), "-o", obj)
			objects.append(obj)
		path = work/"check.elf"
		build.zig("ld.lld", "--fatal-warnings", "--no-undefined", "--entry=0",
			"-Ttext="+hex(build.CODE), "-o", path, *objects)
		_, sections, self.entries = build.read_link(path)
		self.m = Machine(sections, {})

	def call(self, name, *args, limit=200000):
		registers = [0x45800000+97*i for i in range(13)]
		result, = self.m.run(self.entries["q5_"+name], args, registers, 1, limit, 1)
		require(not self.m.events, "Unexpected I/O", name)
		return result

	def memory(self, start, size):
		return bytes(self.m.cpu.mem_read(start, size))

	def set(self, start, data):
		self.m.cpu.mem_write(start, data)
