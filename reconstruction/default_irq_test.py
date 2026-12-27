"""Validate each exception slot and every peripheral vector with a default handler."""
from random import Random

import unicorn as uc
from unicorn import arm_const as arm

from machine import DATA, REGS, SP, SRAM, require
from terminal import compare_stop

# These numbers include the first 16 system entries.
SLOTS = {
	2: "nmi_irq",
	3: "hard_fault_irq",
	4: "memory_fault_irq",
	5: "bus_fault_irq",
	6: "usage_fault_irq",
	11: "svc_irq",
	12: "debug_monitor_irq",
	14: "pendsv_irq",
	16: "wwdg_irq",
	17: "pvd_irq",
	18: "tamper_irq",
	19: "rtc_irq",
	20: "flash_irq",
	21: "rcc_irq",
	27: "dma1_channel1_irq",
	28: "dma1_channel2_irq",
	29: "dma1_channel3_irq",
	30: "dma1_channel4_irq",
	32: "dma1_channel6_irq",
	33: "dma1_channel7_irq",
	34: "adc1_2_irq",
	35: "usb_hp_can1_tx_irq",
	36: "usb_lp_can1_rx0_irq",
	37: "can1_rx1_irq",
	38: "can1_sce_irq",
	40: "tim1_brk_irq",
	41: "tim1_up_irq",
	42: "tim1_trg_com_irq",
	43: "tim1_cc_irq",
	47: "i2c1_ev_irq",
	48: "i2c1_er_irq",
	49: "i2c2_ev_irq",
	50: "i2c2_er_irq",
	51: "spi1_irq",
	52: "spi2_irq",
	54: "usart2_irq",
	57: "rtc_alarm_irq",
	58: "usbwakeup_irq",
	59: "tim8_brk_irq",
	60: "tim8_up_irq",
	61: "tim8_trg_com_irq",
	62: "tim8_cc_irq",
	63: "adc3_irq",
	64: "fsmc_irq",
	67: "spi3_irq",
	68: "uart4_irq",
	69: "uart5_irq",
	72: "dma2_channel1_irq",
	73: "dma2_channel2_irq",
	74: "dma2_channel3_irq",
	75: "dma2_channel4_5_irq",
}
RETURNS = {2, 3, 11, 12, 14}


def stationary(m, entry, handles):
	visits = []
	def cycle(cpu, pc, size, data):
		require(pc == entry, "Default handler left its entry", hex(pc), hex(entry))
		visits.append(pc)
		if len(visits) == 16:
			cpu.emu_stop()

	def check():
		require(len(visits) == 16 and not m.events)
		require(m.cpu.reg_read(arm.UC_ARM_REG_SP) == SP)
		m.events.append(("stopped", *(m.cpu.reg_read(reg) for reg in REGS)))

	handles.append(m.cpu.hook_add(uc.UC_HOOK_CODE, cycle, None, entry, entry))
	return check


def verify(pair, vectors):
	require(len(vectors) == 75 and len(SLOTS) == 51)
	covered = {pair.offsets[name] for name in pair.entries}
	require(all(offset in covered for offset in vectors if offset), "Unimplemented vector")
	require({i+1 for i, offset in enumerate(vectors) if offset and offset >= 0x730ac and i} == SLOTS.keys())
	rng = Random(0x73150)
	ram = rng.randbytes(65536)
	pair.reset(ram)
	for slot, name in SLOTS.items():
		require(vectors[slot-1] == pair.offsets["q5_"+name], "IRQ vector", slot, name)
		for mask in (0, 1):
			for _ in range(3):
				args = tuple(rng.getrandbits(32) for i in range(4))
				if slot in RETURNS:
					require(pair.call(name, *args, results=4, masked=mask) == args)
					require(not pair.original.events)
				else:
					compare_stop(pair, name, args, stationary, masked=mask)
				require(pair.original.cpu.reg_read(arm.UC_ARM_REG_PRIMASK) == mask)
	require(pair.original.cpu.mem_read(SRAM, DATA) == ram[:DATA])
