# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4"]
# ///
"""Exercise the original F103 file functions on sparse FAT16 and FAT32 volumes."""
import struct

from unicorn import UC_HOOK_CODE
from unicorn import arm_const as reg
from mesh_build import base, source

VOLUME = 0x20009308  # F103 card context 0x200090e0 + 0x228, see file offset 0x28ee6.
ROOT = 33
FILE = 34
PARTITION = 2048
FSINFO = PARTITION+1
ROOT32 = PARTITION+32+2*1024
FILE32 = ROOT32+1

def fat32_headers():
	# A 64 MiB LBA partition. One sector per cluster, 32 reserved sectors, two FATs.
	mbr = bytearray(512)
	mbr[450] = 0x0c
	struct.pack_into('<II', mbr, 454, PARTITION, 131072)
	mbr[510:] = b'\x55\xaa'
	boot = bytearray(512)
	boot[:11] = b'\xeb\x58\x90MSDOS5.0'
	struct.pack_into('<HBHBHHBHHHIIIHHIHH', boot, 11,
		512, 1, 32, 2, 0, 0, 0xf8, 0, 63, 255, PARTITION, 131072, 1024, 0, 0, 2, 1, 6)
	boot[82:90] = b'FAT32   '
	boot[510:] = b'\x55\xaa'
	info = bytearray(512)
	info[:4] = b'RRaA'
	struct.pack_into('<4sII', info, 484, b'rrAa', 0xffffffff, 0xffffffff)
	info[510:] = b'\x55\xaa'
	return {0: bytes(mbr), PARTITION: bytes(boot), FSINFO: bytes(info)}

def volume(data, fat32):
	"""Return a volume descriptor and the sector bytes for either ARM engine."""
	if data is not None and len(data) > 512:
		raise ValueError('Expected a single sector or None')
	fs = bytearray(0x234)
	if fat32:
		# Registration only. The first file_open mounts the partition.
		sectors = fat32_headers()
		directory, file, cluster = ROOT32, FILE32, 3
	else:
		# Already mounted. One reserved sector, a 32-sector FAT and 16 root entries.
		struct.pack_into('<BBBBxxHH', fs, 0, 2, 1, 1, 1, 1, 16)
		struct.pack_into('<7I', fs, 0x18, 8192, 32, 0, 1, ROOT, FILE, 0)
		sectors = {}
		directory, file, cluster = ROOT, FILE, 2
	root = bytearray(512)
	if data is not None:
		root[:11] = b'Q5      CFG'
		root[11] = 0x20
		struct.pack_into('<HI', root, 26, cluster, len(data))
	sectors[directory] = bytes(root)
	sectors[file] = bytes(data or b'').ljust(512, b'\0')
	return bytes(fs), sectors

def attach(machine, data, *, fail=None, fat32=False, disk=None):
	"""Register drive 1. Return a live list of requested sectors."""
	if machine.f4:
		raise ValueError('Expected F103')
	cpu = machine.m
	fs, sectors = volume(data, fat32) if disk is None else disk
	if fail is not None and fail not in sectors:
		raise ValueError('Fault outside the test volume')
	# Run the real registration routine with the same arguments as the
	# stock recovery path. No assumption about normal boot timing is needed.
	if machine.call(0xb18c,1,VOLUME)!=0 or cpu.mem_read(0x2000b3c8,4)!=struct.pack('<I',VOLUME):
		raise AssertionError('Drive 1 registration failed')
	cpu.mem_write(VOLUME, fs)
	reads = []
	def initialize(cpu, pc, size, user):
		# The original drive initializer tests the drive and calls this hardware routine.
		cpu.reg_write(reg.UC_ARM_REG_PC, cpu.reg_read(reg.UC_ARM_REG_LR))
	def reject_write(cpu, pc, size, user):
		raise AssertionError("Unexpected write to the simulated SD card")
	def read(cpu, pc, size, user):
		drive, buf, lba, count = (cpu.reg_read(r) for r in
			(reg.UC_ARM_REG_R0, reg.UC_ARM_REG_R1, reg.UC_ARM_REG_R2, reg.UC_ARM_REG_R3))
		reads.append(lba)
		if drive != 1 or count != 1 or lba not in sectors:
			raise AssertionError(('Unexpected sector request', drive, buf, lba, count))
		if lba != fail:
			cpu.mem_write(buf, sectors[lba])
		cpu.reg_write(reg.UC_ARM_REG_R0, int(lba == fail))
		cpu.reg_write(reg.UC_ARM_REG_PC, cpu.reg_read(reg.UC_ARM_REG_LR))
	for hook in getattr(machine, '_sd_hooks', ()):
		cpu.hook_del(hook)
	machine._sd_hooks = [cpu.hook_add(UC_HOOK_CODE, func, None, base+off, base+off)
		for off, func in ((0x29d56, read), (0x29d78, reject_write), (0x396d4, initialize))]
	return reads

def large_card(data,partitioned=True):
	# A sparse FAT32 volume with a full first directory cluster, a
	# noncontiguous second cluster, other files and deleted entries.
	start = PARTITION if partitioned else 0
	sector_count = 7600000
	spc = 8
	fat_size = 7500
	fat_start = start+32
	root = fat_start+2*fat_size
	def cluster(n):
		return root+(n-2)*spc
	headers = fat32_headers()
	sectors = {}
	if partitioned:
		mbr = bytearray(headers[0])
		struct.pack_into("<II",mbr,454,start,sector_count)
		sectors[0] = bytes(mbr)
	boot = bytearray(headers[PARTITION])
	boot[13] = spc
	struct.pack_into("<III",boot,28,start,sector_count,fat_size)
	sectors[start] = bytes(boot)
	sectors[start+1] = headers[FSINFO]
	entries = bytearray(512)
	for k,v in ((0,0x0ffffff8),(1,0x0fffffff),(2,9),(9,0x0fffffff),(40,0x0fffffff),
			(5,0x0fffffff),(6,0x0fffffff)):
		struct.pack_into("<I",entries,k*4,v)
	sectors[fat_start] = sectors[fat_start+fat_size] = bytes(entries)
	trash = b"\xe5"+bytes(31)
	first = bytearray(trash*16)
	def entry(name,number,size,attr=32):
		return struct.pack("<11sB14xHI",name,attr,number,size)
	for index,filename in enumerate((b"FRONT   GCO",b"REAR    GCO")):
		first[32*index:32*index+32] = entry(filename,5+index,36)
		sectors[cluster(5+index)] = (b"G1 X1 Y2\n"*4).ljust(512,b"\0")
	sectors[root] = bytes(first)
	for i in range(1,spc):
		sectors[root+i] = trash*16
	last = bytearray(512)
	last[:32] = entry(b"Q5      CFG",40,len(data),0x21)
	sectors[cluster(9)] = bytes(last)
	sectors[cluster(40)] = bytes(data).ljust(512,b"\0")
	return (bytes(0x234),sectors),[root+i for i in range(spc)]+[fat_start,cluster(9),cluster(40)]


def test_large_card():
	import mesh_test as q
	q.MODE = 0x2000a44c
	image = (*source[0][:3],"build/F103-community")
	data = b"grid=9\nrim=89\n"
	for partitioned in (False,True):
		disk,sequence = large_card(data,partitioned)
		for count in (0,1,2):
			m = q.Machine(image)
			cpu = m.m
			reads = attach(m,None,disk=disk)
			objects = (VOLUME-0x228,0x2000d300)
			name,buf,done = 0x20002268,0x2000d900,0x2000da00
			for i in range(count):
				if i==0:
					# Reproduce the registration and reopen instructions
					# of the card recovery path with their real argument addresses.
					q.check(m.call(0xb18c,1,0)==0)
					cpu.mem_write(name,b"1:/FRONT.GCO\0")
					cpu.reg_write(reg.UC_ARM_REG_R6,objects[0])
					cpu.reg_write(reg.UC_ARM_REG_SP,0x2000f690)
					cpu.emu_start(base+0x28ee7,base+0x28efc,count=500000)
					q.check(cpu.reg_read(reg.UC_ARM_REG_PC)==base+0x28efc)
					q.check(cpu.reg_read(reg.UC_ARM_REG_R0)==0)
					q.check(cpu.mem_read(0x2000b3c8,4)==q.pack("I",VOLUME))
				else:
					cpu.mem_write(name,b"1:/REAR.GCO\0")
					q.check(m.call(0xb1d0,objects[1],name,1)==0)
				q.check(m.call(0xb938,objects[i],buf,3,done)==0)
				q.check(cpu.mem_read(buf,3)==b"G1 " and cpu.mem_read(done,4)==q.pack("I",3))
			before = bytes(cpu.mem_read(0x2000b3a8,12*count)) if count else b""
			q.check(m.call("configured")== (25 if count<2 else 0))
			if count:
				q.check(before==cpu.mem_read(0x2000b3a8,12*count))
			expected = sequence if count<2 else sequence[:-1]
			q.check([s for s in reads if s in sequence]==expected)
			for obj in objects[:count]:
				q.check(m.call(0xb938,obj,buf,6,done)==0)
				q.check(cpu.mem_read(buf,6)==b"X1 Y2\n" and cpu.mem_read(done,4)==q.pack("I",6))
				q.check(m.call(0xc490,obj)==0)
			q.check(m.call("configured")==25 and not m.writes)
			# The FS field is cleared on close. The directory index can remain.
			for i in range(2):
				q.check(cpu.mem_read(0x2000b3a8+12*i,4)==bytes(4))
		for failed in sequence[1:]:
			m = q.Machine(image)
			reads = attach(m,None,disk=disk,fail=failed)
			q.check(m.call("configured")==0 and reads[-1]==failed,failed,reads)
	print("PASS FAT32 partition and whole disk, fragmented root, media recovery, open streams and sector faults")


def test_files():
	import mesh_test as q
	q.MODE = 0x2000a44c
	info = (*source[0][:3], 'build/F103-community')
	valid = b'grid=9\nrim=89\n'
	limit = b'grid='+b'0'*57+b'9\n'  # Valid 64-byte prefix if an oversized read is truncated.
	def run(fat32, data, fail, expected, sectors, opened):
		machine = q.Machine(info)
		reads = attach(machine, data, fail=fail, fat32=fat32)
		calls = []
		def observe(cpu, pc, size, offset):
			calls.append((offset, cpu.reg_read(reg.UC_ARM_REG_R0), cpu.reg_read(reg.UC_ARM_REG_R2)))
		for offset in (0xb1d0, 0xb938, 0xc490):
			machine.m.hook_add(UC_HOOK_CODE, observe, offset, base+offset, base+offset)
		actual = machine.call('configured')
		q.check(actual == expected and reads == sectors, fat32, data, fail, actual, reads)
		q.check([c[0] for c in calls] == ([0xb1d0, 0xb938, 0xc490] if opened else [0xb1d0]))
		q.check(len({c[1] for c in calls}) == 1 and calls[0][2] == 1)
		q.check(not opened or calls[1][2] == 65)
		q.check(not any(machine.m.mem_read(0x2000b3a8, 24)), 'File lock was not released')
		q.check(not machine.writes and not machine.moves)
		if data == valid and fail is None:
			# The second open must reuse the mounted volume and cached directory.
			q.check(machine.m.mem_read(VOLUME, 1)[0] == (3 if fat32 else 2))
			reads.clear()
			q.check(machine.call('configured') == expected and reads == [sectors[-1]])
	header = [0, PARTITION, FSINFO]
	for fat32, root, file in [(False, ROOT, FILE), (True, ROOT32, FILE32)]:
		directory = (header if fat32 else []) + [root]
		for data, fail, result in [
			(valid, None, 25), (None, None, 10), (b'', None, 0), (b'grid=10\r\n', None, 10),
			(limit, None, 9), (limit+b'!', None, 0), (valid, root, 0), (valid, file, 0),
		]:
			opened = data is not None and fail != root
			run(fat32, data, fail, result, directory+([file] if opened and data else []), opened)
	run(True, valid, 0, 0, [0], False)
	run(True, valid, PARTITION, 0, [0, PARTITION], False)
	# Stock ignores an unavailable free-space hint for this read-only operation.
	run(True, valid, FSINFO, 25, header+[ROOT32, FILE32], True)
	print('PASS F103 FAT16 and FAT32, first-open mount, repeat read, file limits and sector errors')
	test_large_card()

if __name__ == '__main__':
	test_files()
