# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4"]
# ///
"""Drive the stock Q5 leveling screen and its command service in emulation."""
import argparse
import json
from pathlib import Path
from unicorn import UC_HOOK_CODE
from unicorn import arm_const as reg
from community_test import IMAGE, positions
from leveling import Controller, OUT, SP, automatic_commands, listing, memory
from mesh_build import base, sha, source, stock
import mesh_test as q
from mesh_test import D, E, check, pack
import sd_fixture as sd

LEVEL = 0x20002300
DIALOG = 0x2000cd6c
MESSAGE = 0x2000d000
POINTER = 0x200028a0
BUFFER = 0x20001974
SPI = 0x40003800
# The UI supplies window and widget handles. Drawing, fonts, text selection,
# invalidation and deletion have no hardware behind them in this test.
CREATE = {0x44ea4,0x49f9c,0x4a85a,0x4ab28,0x4ae5a}
DISPLAY = {0x2c9c0,0x443f2,0x450c4,0x2ebc4,0x2c9c4,0x2c9c8,0x2d870,0x2db60,
	0x39404,0x395a8,0x39604,0x49ff4,0x4a03c,0x4a060,0x4a084,0x4a0a4,
	0x4a8d8,0x4a90a,0x4a92a,0x4a94a,0x4ab9c,0x4aea2,0x4b086,0x4b0a4,0x4b0c4}


class Screen:
	def __init__(self,c,commands):
		self.c = c
		self.windows = []
		self.handles = {}
		self.sent = []
		self.macro = (";".join(commands)+";").encode("ascii")
		check(len(self.macro)<201 and all(len(line)<95 for line in commands))
		self.flash = self.macro.ljust(201,b"\0")
		c.cpu.mem_write(0x2000a22c+0xc1,b"\1\5")
		# Use the stock polled SPI path. Only the peripheral status, response
		# bytes and graphical primitives are supplied by the test.
		c.cpu.mem_map(0x40010000,0x1000)
		c.cpu.mem_write(SPI+8,pack("H",3))
		for off in CREATE|DISPLAY:
			c.cpu.hook_add(UC_HOOK_CODE,self.render,off,base+off,base+off)
		c.cpu.hook_add(UC_HOOK_CODE,self.receive,None,base+0x42c14,base+0x42c14)

	def receive(self,cpu,pc,size,user):
		n = len(self.sent)
		check(cpu.reg_read(reg.UC_ARM_REG_R0)==SPI and n<205)
		self.sent.append(self.c.read(SPI+12,"H")[0])
		cpu.mem_write(SPI+12,pack("H",self.flash[n-4] if n>=4 else 0))

	def render(self,cpu,pc,size,offset):
		result = int(offset==0x443f2)
		if offset in CREATE:
			result = len(self.handles)+1
			self.handles[result] = offset
			if offset==0x44ea4:
				stack = cpu.reg_read(reg.UC_ARM_REG_SP)
				self.windows.append(self.c.read(stack+4,"I")[0]-base-1)
		cpu.reg_write(reg.UC_ARM_REG_R0,result)
		cpu.reg_write(reg.UC_ARM_REG_PC,cpu.reg_read(reg.UC_ARM_REG_LR))

	def release(self,field):
		handle = self.c.read(field,"h")[0]
		check(handle in self.handles)
		self.c.cpu.mem_write(MESSAGE,pack("IHhI",0x26,0,handle,2))
		self.c.m.call(self.windows[-1]+0x7c,MESSAGE)

	def open(self,*,icon=False):
		self.c.m.call(0x54bda+0x7c)
		check(self.windows==[0x549f8] and self.c.read(0x2000288e,"B")== (0x1d,))
		self.release(LEVEL+(0xf8 if icon else 8))
		check(self.windows==[0x549f8,0x25960])
		check(self.c.read(DIALOG,"B")== (17,) and self.c.read(0x2000288e,"B")== (0x15,))
		check(not self.c.reads and not self.sent)

	def reply(self,confirm):
		self.release(DIALOG+(12 if confirm else 14))
		check(self.windows==[0x549f8,0x25960,0x549f8])
		check(self.c.read(0x2000288e,"B")== (0x1d,))
		check(not self.c.m.moves and not self.c.m.probes and not self.c.m.writes)
		return self.c.serial.decode("ascii").splitlines()

	def run(self,commands,raw):
		c = self.c
		check(self.sent==[3,0,14,180]+[165]*201)
		check(c.read(POINTER,"I")== (BUFFER,) and c.cpu.mem_read(BUFFER,201)==self.flash)
		batches = []
		for _ in range(len(commands)+5):
			batch = c.generated()
			if not batch:
				break
			batches.append(batch)
			for cmd in batch:
				out = c.dispatch(cmd)
				check(not any(s.startswith(("fatal:","Error:","Warning:")) for s in out),cmd,out[:2])
				if cmd=="G33":
					if raw:
						check(len(c.contacts)==21 and sum(s.startswith("G33 X") for s in out)==25)
					else:
						check(c.contacts==positions(9,True) and len(listing(out))==81)
					check(c.read(0x2000cb5e,"B")== (1,))
		memory(c)
		check(c.read(POINTER,"I")== (BUFFER+len(self.macro),))
		check(c.read(E+893,"3h")== (20,0,10) and c.read(D+0x28,"B")== (1,))
		check([b[0] for b in batches if len(b)==1]==commands)
		check([b for b in batches if len(b)>1]==[
			["G28","G1 Z50","G1 X-80 Y-48","G30"],["G1 X80 Y-48","G30"],
			["G1 X0 Y90","G30","G28"],["M206 T1 P893 S20","M206 T1 P895 S0","M206 T1 P897 S10"]])
		return batches


def interrupted(commands):
	"""An error must not release the rest of the menu sequence to the command queue."""
	results = {}
	for target,reason in (("G30","missing"),("G32 S2","missing"),("G33","missing"),
			("G33","stuck"),("G33","disk"),("G33","bad")):
		c = Controller(b"grid=5\n")
		c.dispatch("M500")
		c.m.writes.clear()
		c.serial.clear()
		ui = Screen(c,commands)
		ui.open()
		check(ui.reply(True)==["Q5 grid=5"])
		done = []
		for _ in range(len(commands)+5):
			batch = c.generated()
			check(batch,"Macro stopped before the test",target,reason)
			for cmd in batch:
				if cmd==target:
					check(cmd==batch[-1])
					break
				c.dispatch(cmd)
				done.append(cmd)
			else:
				continue
			break
		else:
			raise AssertionError("Missing command "+target)
		if reason in ("disk","bad"):
			c.reads = sd.attach(c.m,b"grid=11" if reason=="bad" else b"grid=5",fat32=True,
				fail=sd.FILE32 if reason=="disk" else None)
		else:
			c.fault = reason
		before = bytes(c.m.nv)
		writes = len(c.m.writes)
		output = c.dispatch(target)
		if reason in ("disk","bad"):
			check(output==["Q5: Q5.CFG error"] and not c.segments and not c.contacts)
		else:
			check(any(s.startswith("fatal:") for s in output),target,reason,output[:4])
		for _ in range(4):
			check(not c.generated(),"Macro continued after an error",target,reason)
		check(before==c.m.nv and len(c.m.writes)==writes)
		if target=="G30":
			# The original G30 handler clears the entire SPI text buffer.
			check(not any(c.cpu.mem_read(BUFFER,201)))
		else:
			check(c.read(POINTER,"I")== (0x2000ce80,) and c.read(LEVEL+2,"B")== (0,))
			check(c.cpu.mem_read(BUFFER,201)==ui.flash)
		results[target+" "+reason] = dict(prior_commands=done,prior_writes=writes,messages=output[:4])
	# A manual refusal must not redirect a pointer outside the leveling buffer.
	for addr in (BUFFER-1,BUFFER,BUFFER+200,BUFFER+201,0x2000ce80):
		c = Controller(b"grid=11")
		c.cpu.mem_write(POINTER,pack("I",addr))
		check(c.dispatch("G33")==["Q5: Q5.CFG error"])
		expected = 0x2000ce80 if BUFFER<=addr<BUFFER+201 else addr
		check(c.read(POINTER,"I")== (expected,))
	return results


def verify(directory):
	raw = stock(directory,source[0])
	commands = automatic_commands(directory)
	config = b"grid=9\nrim=89\n"
	report = {}
	for kind in ("stock","valid","cancel","bad","disk","absent","retry","disabled","invalid_height"):
		c = Controller(b"grid=11" if kind in ("bad","retry") else None if kind=="absent" else config,
			fail_sector=sd.FILE32 if kind=="disk" else None)
		if kind=="stock":
			c.use_stock(raw)
		c.dispatch("M500")
		c.m.writes.clear()
		c.serial.clear()
		if kind=="disabled":
			c.cpu.mem_write(0x2000a504,b"\0")
		if kind=="invalid_height":
			c.cpu.mem_write(E+0x328,pack("f",1.5))
		before = bytes(c.m.nv)
		ui = Screen(c,commands)
		ui.open(icon=kind in ("valid","disk"))
		result = ui.reply(kind!="cancel")
		check(bytes(c.m.nv)==before)
		report[kind] = dict(reply=result,reads=list(c.reads),windows=ui.windows.copy(),spi_bytes=len(ui.sent))
		if kind in ("cancel","bad","disk","retry","disabled","invalid_height"):
			check(not ui.sent and c.read(POINTER,"I")== (0x2000ce80,) and not c.generated())
			if kind=="cancel":
				check(not result and not c.reads)
			elif kind in ("disabled","invalid_height"):
				check(result==["Q5 setup error"] and not c.reads and c.read(LEVEL+2,"B")== (0,))
			else:
				check(result==["Q5: Q5.CFG error"] and c.read(LEVEL+2,"B")== (0,))
			if kind!="retry":
				continue
			# After a file error the next press must open the leveling confirmation again.
			c.reads = sd.attach(c.m,config,fat32=True)
			c.serial.clear()
			ui.release(LEVEL+8)
			check(c.read(DIALOG,"B")== (17,))
			ui.release(DIALOG+12)
			check(ui.sent and c.read(POINTER,"I")== (BUFFER,))
			continue
		if kind=="absent":
			check(result==["Q5: Q5.CFG absent","Q5 grid=10"] and ui.sent)
			continue
		if kind=="valid":
			check(result==["Q5 rim=89 grid=9"] and c.reads[-1]==sd.FILE32)
		else:
			check(not result and not c.reads)
		c.reads.clear()
		batches = ui.run(commands,kind=="stock")
		check(c.reads==([sd.FILE32] if kind=="valid" else []))
		report[kind].update(batches=batches,probes=len(c.m.probes),queue_reads=c.reads)
	check(report["valid"]["batches"]==report["stock"]["batches"])
	report["interrupted"] = interrupted(commands)
	report["image"] = sha(Path(IMAGE[3]+".candidate").read_bytes())
	OUT.mkdir(exist_ok=True,parents=True)
	(OUT/"touch.json").write_text(json.dumps(report,indent="\t")+"\n",encoding="utf-8")
	print("PASS original and patched menu callbacks, polled SPI, macro, G333, G32 and G33")
	print("PASS cancel, disabled probe, invalid height, bad config, disk error, absent file and retry")
	print("PASS menu cancellation after probe failure, late file errors and pointer bounds")


if __name__=="__main__":
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("directory",type=Path)
	q.S = SP
	verify(parser.parse_args().directory)
