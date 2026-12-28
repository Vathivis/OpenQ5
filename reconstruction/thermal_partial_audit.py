"""Audit the mapped caller contracts of all seven thermal partials, with no case credit."""
from collections import Counter, defaultdict
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB

from machine import FLASH, require

# Counts include the six tail branches. They refer to mapped call sites,
# not execution counts and not necessarily distinct high-level operations.
CALLERS = {
	"read_temperature": dict(manage_heaters=1, pid_autotune=1),
	"pin_mode": dict(pulse_startup_pins=2, dispatch_m=1, printer_setup=26, init_extruders=4),
	"output_mode": dict(dispatch_m=2, serial_start=5, write_pwm=2),
	"pin_write": dict(dispatch_m=6, stop_machine=3, printer_setup=10, idle_service=3, babystep=29,
		step_delta_queue=30, step_linear_queue=55, suspend_extruders=1, init_extruders=2,
		set_extruder_step=1, clear_extruder_step=1, extruder_direction=1,
		enable_extruder=1, disable_extruders=1),
	"pin_read": dict(dispatch_m=1, sample_endstops=2, babystep=3),
	"write_output": dict(dispatch_m=1, enable_extruder=1, write_pwm=1, exti0_irq=1, exti4_irq=1),
	"read_input": dict(dispatch_m=1),
	"gpio_configure": dict(pin_mode=1, nv_gpio_init=1, main=6, spi_init=4, init_adc_dma=1,
		wifi_startup=3, output_mode=1, menu_30=7, wifi_update=3, lcd_init=7),
}
# Site to input source, instruction offset, operand read into R0.
DYNAMIC = {
	0x2ed9a: ("heater[i]", 0x2ed98, "r5"),
	0x308d6: ("tuning heater", 0x308d4, "[sp, #0x2c]"),
	0x12e7e: ("M42 P", 0x12e7c, "r5"),
	0x12e86: ("M42 P", 0x12e84, "r5"),
	0x12eb0: ("M42 P", 0x12eae, "r5"),
	0x12ec0: ("M42 P", 0x12ebe, "r5"),
	0x14092: ("M226 S", 0x14090, "r2"),
	0x1413e: ("M226 P", 0x1413c, "[r7, #0x24]"),
	0x2f690: ("signed tool enable", 0x2f680, "[r7]"),
	0x2f89c: ("signed tool enable", 0x2f892, "[r5, #0x14]"),
	0x2f8ac: ("signed tool enable", 0x2f8a6, "[r5, #0x14]"),
	0x3010c: ("signed tool enable", 0x30102, "[r1, #0x14]"),
	0x30130: ("signed tool enable", 0x30120, "[r5]"),
	0x382a2: ("PWM pin < 89", 0x382a0, "r7"),
	0x382c6: ("PWM pin < 89", 0x382c4, "r7"),
	0x38310: ("PWM pin < 89", 0x3830e, "r7"),
}
# Branch joins with more than one predecessor. The unset pin is −1.
JOINS = {
	0x2ca9e: (1, 14, 16, 71),
	0x3001e: (17, -1),
	0x30060: (17, -1),
	0x300d8: (26, -1),
}
# These are safe *inputs* to mapped callers. The unusual entries may
# retain a speed, or provide it on a distinct predecessor. Only bit 4
# of the encoding enables the speed read in gpio_configure.
ENCODINGS = {
	"nv_gpio_init": (0x10,),
	"main": (0x10, 0x48, 0x10, 0x48, 0x48, 0x10),
	"spi_init": (0x18, 0x48, 0x10, 0x10),
	"init_adc_dma": (0,),
	"wifi_startup": (0x10, 4, 0x10),
	"menu_30": (0x10, 4, 4, 4, 4, 4, 4),
	"wifi_update": (0x10, 0x10, 4),
	"lcd_init": (0x18, 0x18, 0x18, 0x18, 0x18, 0x10, 0x10),
}


def constant(ins, reg):
	for i in reversed(ins):
		prefix = reg+", #"
		if i.mnemonic.startswith("mov") and i.op_str.startswith(prefix):
			return int(i.op_str[len(prefix):], 0)
	return None


def source(site, ins, decode):
	if site in DYNAMIC:
		description, at, operand = DYNAMIC[site]
		i = decode(at)
		require(i.op_str == "r0, "+operand, site, i)
		if description.startswith("signed"):
			require(i.mnemonic.startswith("ldrsb"))
		return description
	if site in JOINS:
		return "/".join(map(str, JOINS[site]))
	pin = constant(ins, "r0")
	require(pin is not None and -1 <= pin < 89, hex(site), pin)
	return str(pin)


def mode(site, ins, decode):
	if site == 0x14092:
		# q5_float_equal supplies the condition. R1 starts at zero.
		require(decode(0x14086).op_str == "r1, #0")
		require(decode(0x1408c).mnemonic == "it" and decode(0x1408c).op_str == "ne")
		require(decode(0x1408e).op_str == "r1, #2")
		return "0/2"
	if site == 0x2ca9e:
		for at, pin in zip((0x2ca2e, 0x2ca52, 0x2ca76, 0x2ca9a), JOINS[site]):
			require(decode(at).op_str == "r1, #4" and constant([decode(at+2)], "r0") == pin)
		return "4"
	value = constant(ins, "r1")
	require(value in (0, 1, 2, 4), hex(site), value)
	return str(value)


def speeds(f, blocks, raw, cs):
	# The eight direct callers use one four-byte descriptor each. Track
	# immediate byte stores in address order, including those before the
	# APB clock call, and check each observed encoding independently.
	base = 4 if f["name"] == "lcd_init" else 0
	by_offset = {f"r0, [sp, #{base+i}]": i for i in (2, 3)}
	sites = {site for site, dest, kind in f["calls"] if dest == 0x2a85c}
	values = {}
	encodings = []
	for p in sorted(f["blocks"]):
		if p > max(sites):
			break
		require(p >= 0x8000)
		ins = list(cs.disasm(raw[p:blocks[p]], p))
		for pos, i in enumerate(ins):
			if i.mnemonic.startswith("strb") and i.op_str in by_offset:
				require(pos > 0)
				values[by_offset[i.op_str]] = constant([ins[pos-1]], "r0")
			if i.address in sites:
				encoding = values[3]
				encodings.append(encoding)
				if encoding & 0x10:
					require(values[2] == 3, f["name"], hex(i.address))
	require(tuple(encodings) == ENCODINGS[f["name"]], f["name"], encodings)


def mapped(index, raw):
	"""Emit one line per decoded edge. The script does not copy firmware data."""
	entries = {f["entry"]: f["name"] for f in index["functions"]}
	selected = {k: v for k, v in entries.items() if v in CALLERS}
	require(len(selected) == len(CALLERS))
	blocks = {b["start"]: b["end"] for b in index["blocks"]}
	counts = defaultdict(Counter)
	seen = set()
	count_tail = 0
	cs = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)

	def decode(at):
		require(at >= 0x8000)
		return next(cs.disasm(raw[at:at+4], at, count=1))

	for offset in selected:
		for thumb in (0, 1):
			require(raw.find((FLASH+offset+thumb).to_bytes(4, "little"), 0x8000) == -1,
				"Review address reference", hex(offset))
	for f in index["functions"]:
		caller = f["name"]
		if caller in ENCODINGS:
			speeds(f, blocks, raw, cs)
		for site, to, kind in sorted(f["calls"]):
			if to not in selected:
				continue
			target = selected[to]
			i = decode(site)
			require(site not in seen and i.size == 4 and i.op_str == f"#0x{to:x}", hex(site), i)
			require((kind, i.mnemonic) in (("call", "bl"), ("tail_candidate", "b.w")))
			count_tail += int(kind == "tail_candidate")
			seen.add(site)
			begin, = (a for a in f["blocks"] if a <= site < blocks[a])
			require(begin >= 0x8000)
			ins = list(cs.disasm(raw[begin:site], begin))
			if target == "gpio_configure":
				pin = "port"
				if caller in ENCODINGS:
					encoding = ENCODINGS[caller][counts[target][caller]]
					control = f"0x{encoding:02x}"
				else:
					require(caller in ("pin_mode", "output_mode"))
					control = "mode wrapper"
			else:
				pin = source(site, ins, decode)
				control = mode(site, ins, decode) if target.endswith("_mode") else "-"
			counts[target][caller] += 1
			yield f"0x{site:05x}\t{caller}\t{target}\t{kind}\t{pin}\t{control}"
	require(dict(counts) == CALLERS, counts)
	require(len(seen) == 234 and count_tail == 6)
	require(DYNAMIC.keys() <= seen and JOINS.keys() <= seen)
	require(decode(0x38286).op_str == "r7, #0x59" and decode(0x38288).op_str == "#0x38438")


def verify_index(index, raw):
	lines = list(mapped(index, raw))
	path = Path(__file__).with_name("thermal_partial_callers.tsv")
	require(path.read_text(encoding="utf-8").splitlines()[1:] == lines, "Caller inventory changed")
	return len(lines)
