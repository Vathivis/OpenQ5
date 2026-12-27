# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4"]
# ///
"""Isolate conditional Thumb stores and compare the instrumented SD survey with a control."""
import json
from pathlib import Path
import unicorn as un
from unicorn import arm_const as reg
from mesh_build import base, source
import mesh_test as q
from patches import NAME
from sd_fixture import attach, PARTITION, FSINFO, ROOT32, FILE32


def diagnostic(memory):
	# A standalone Thumb example. R7 must be cleared after the return.
	cpu = un.Uc(un.UC_ARCH_ARM,un.UC_MODE_THUMB|un.UC_MODE_MCLASS)
	cpu.ctl_set_cpu_model(reg.UC_CPU_ARM_CORTEX_M3)
	cpu.mem_map(0x1000,0x2000)
	# movs r1,0 / it eq / strbeq r2,[r0] / movs r1,1 / bx lr
	cpu.mem_write(0x1000,bytes.fromhex("0021 08bf 0270 0121 7047"))
	# movs r7,0 / mov r0,r7
	cpu.mem_write(0x1100,bytes.fromhex("0027 3846"))
	cpu.reg_write(reg.UC_ARM_REG_R0,0x2900)
	cpu.reg_write(reg.UC_ARM_REG_R2,0xa5)
	cpu.reg_write(reg.UC_ARM_REG_R7,7)
	cpu.reg_write(reg.UC_ARM_REG_LR,0x1101)
	state = []
	def observe(cpu,pc,size,user):
		if pc == 0x1100:
			state.append(cpu.reg_read(reg.UC_ARM_REG_XPSR)&0x0600fc00)
	if memory:
		cpu.hook_add(un.UC_HOOK_MEM_WRITE,lambda *args:None)
	cpu.hook_add(un.UC_HOOK_BLOCK,observe)
	cpu.emu_start(0x1001,0x1104,count=20)
	q.check(cpu.mem_read(0x2900,1)==b"\xa5" and len(state)==1)
	return dict(it_bits=hex(state[0]),r7=cpu.reg_read(reg.UC_ARM_REG_R7))


def survey(memory,blocks):
	m = q.Machine((*source[0][:3], NAME))
	reads = attach(m,b"grid=9\nrim=89\n",fat32=True)
	bottom = 0x2000ce8c
	top = int.from_bytes(m.binary[:4],"little")
	m.m.mem_write(bottom,b"\xa7"*(top-bottom))
	lowest = top
	flags = []
	def observe(cpu,pc,size,user):
		nonlocal lowest
		lowest = min(lowest,cpu.reg_read(reg.UC_ARM_REG_SP))
		if pc == base+0xacbc:
			flags.append(hex(cpu.reg_read(reg.UC_ARM_REG_XPSR)&0x0600fc00))
	if memory:
		m.m.hook_add(un.UC_HOOK_MEM_WRITE,lambda *args:None)
	if blocks:
		m.m.hook_add(un.UC_HOOK_BLOCK,observe)
	original = q.S
	try:
		q.S = top
		q.check(m.survey()==1)
	finally:
		q.S = original
	fill = bytes(m.m.mem_read(bottom,top-bottom))
	return dict(image=m.report["output"],reads=reads,probes=len(m.probes),it_bits=flags,stack_sp=top-lowest if blocks else None,
		stack_written=len(fill.lstrip(b"\xa7"))), (m.moves,m.lines,m.messages,m.nv)


def run():
	q.MODE = 0x2000a44c
	control = diagnostic(False)
	q.check(control==dict(it_bits="0x0",r7=0),control)
	traced = diagnostic(True)
	raw,baseline = survey(False,False)
	block,instrumented = survey(False,True)
	q.check(raw["reads"]==[0,PARTITION,FSINFO,ROOT32,FILE32] and raw["probes"]==81)
	q.check(baseline==instrumented and block["reads"]==raw["reads"] and block["it_bits"]==["0x0"])
	q.check(0<raw["stack_written"]==block["stack_written"]<=block["stack_sp"]<0x2804)
	# Do not require future Unicorn versions to retain the observed defect.
	memory,_ = survey(True,True)
	report = dict(image=raw["image"],unicorn=un.__version__,control=control,write_callback=traced,
		survey=raw,blocks=block,diagnostic_only=memory)
	path = Path("build/community/trace.json")
	path.parent.mkdir(exist_ok=True,parents=True)
	path.write_text(json.dumps(report,indent="\t")+"\n",encoding="utf-8")
	print("PASS survey control and block trace match, stack bytes written",raw["stack_written"],
		"maximum depth at block entries",block["stack_sp"])
	print("Diagnostic only, memory write callback",traced,"survey count",memory["probes"])


if __name__=="__main__":
	run()
