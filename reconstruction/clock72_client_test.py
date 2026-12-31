"""Check the DEV-23 WATCH clock readback and existing commands offline."""
from bench_client import ACTIONS, require
from fast_client_test import FAST_SEEK, no_contacts, refused
from relaxed_client_test import RelaxedBench, scan
from rings_client_test import HEIGHTS, hidden_on_failure, ring_rows
import usb_client as usb

RELEASE = "dev-23"
PRIOR = "dev-22"
CLOCK = "CLOCK HSE PLL9 CFGR:1934858 BRR:78 TICKS:9"
LOCKED = "CHECKING LOCKED"
DONE = "DONE TIMER 0 LOCKED RESET"
ABORT = "ABORT TIMER 0 LOCKED RESET"


def stopped_watch(wire):
	require(not wire.pulses and DONE not in wire.reports and
		not any(row.startswith("After restart") for row in wire.reports), "Refused WATCH reached completion")


def watch():
	sampling = scan(elapsed=525, slow=0)
	rows = [LOCKED, CLOCK, sampling, DONE]
	wire = RelaxedBench("watch", rows, release=RELEASE)
	wire.run()
	require(wire.actions == ["BENCH WATCH"] and wire.resets == 1 and not wire.input and not wire.pulses,
		"Wrong WATCH request, restart or heartbeat count")
	require([row for row in wire.reports if row in rows] == rows[1:], "Wrong WATCH report or order")
	require("After restart IWDG FLAG SET" in wire.reports, "WATCH did not verify the restart flag")
	for readback in (
			CLOCK.replace("HSE", "HSI"), CLOCK.replace("PLL9", "PLL8"), CLOCK.replace("1934858", "1934859"),
			CLOCK.replace("78", "79"), CLOCK.replace("TICKS:9", "TICKS:8"), CLOCK.replace("BRR:78 ", ""),
			CLOCK.removesuffix(" TICKS:9"), CLOCK.replace("CFGR:1934858 ", ""), CLOCK.replace("PLL9 ", ""),
			CLOCK.replace("HSE ", ""), CLOCK.replace("1934858", "01934858"), CLOCK+" ", " "+CLOCK,
			CLOCK+" EXTRA", "CLOCK HSE PLL9 BRR:78 CFGR:1934858 TICKS:9"):
		bad = RelaxedBench("watch", [LOCKED, readback, sampling, DONE], release=RELEASE)
		no_contacts(bad, error="72 MHz clock readback")
		require(readback not in bad.reports, "Invalid CLOCK was reported as a successful WATCH")
		stopped_watch(bad)
	for damaged, error in (
			([LOCKED, sampling, DONE], "72 MHz clock readback"),
			([LOCKED, sampling, ABORT], "72 MHz clock readback"),
			([LOCKED, sampling, CLOCK, DONE], "72 MHz clock readback"),
			([LOCKED, CLOCK, CLOCK, sampling, DONE], "Cold input check failed or incomplete"),
			([LOCKED, "Error:Bench blocked CLOCK"], "Error:Bench blocked CLOCK"),
			([LOCKED, CLOCK, scan(guard="ADC TIMEOUT"), DONE], "ADC TIMEOUT"),
			([LOCKED, CLOCK, sampling, ABORT], "Timer did not start")):
		bad = RelaxedBench("watch", damaged, release=RELEASE)
		no_contacts(bad, error=error)
		stopped_watch(bad)

	legacy = RelaxedBench("watch", [LOCKED, sampling, DONE], release=PRIOR)
	legacy.run()
	require(legacy.resets == 1 and legacy.actions == ["BENCH WATCH"] and sampling in legacy.reports,
		"DEV-22 WATCH protocol changed")
	no_contacts(RelaxedBench("watch", rows, release=PRIOR), error="Cold input check failed or incomplete")
	print("PASS DEV-23 exact WATCH readback, malformed and missing fields, refusal, and DEV-22 WATCH")


def watch_aborts():
	for reason in ("CLOCK", "ADC DMA", "PANEL"):
		guard = scan(windows=0, single=0, elapsed=0, diff=0, slow=0, guard=reason)
		wire = RelaxedBench("watch", [LOCKED, guard, ABORT], release=RELEASE)
		no_contacts(wire, error=f"Cold input guard failed. {reason}")
		require(wire.reports[-2:] == [guard, ABORT] and CLOCK not in wire.reports,
			"Lost the DEV-23 WATCH guard or final lock report")
		stopped_watch(wire)
	broken = RelaxedBench("watch", [LOCKED, guard, DONE], release=RELEASE)
	no_contacts(broken, error="Missing WATCH abort report")
	require(broken.reports[-1] == guard and ABORT not in broken.reports, "Invalid WATCH abort report was shown")
	stopped_watch(broken)
	print("PASS DEV-23 post-watchdog clock, DMA and panel abort reports without a retry")


class DmaBench(RelaxedBench):
	def send(self, line):
		require(line == "ADC DMA?" and not self.input, "Unexpected DMA request")
		self.actions.append(line)
		self.input.extend((row+"\r\n").encode("ascii") for row in [*self.rows, "ok"])


def retained_actions():
	require(ACTIONS[RELEASE] == ACTIONS[PRIOR], "DEV-23 bench actions differ from DEV-22")
	rows = ring_rows()
	wire = RelaxedBench("rings", rows, release=RELEASE, cold=(23.9, 18.8))
	require(wire.run() == HEIGHTS and wire.actions == ["BENCH RINGS"] and wire.resets == 1 and not wire.input,
		"DEV-23 ring survey did not return 208 samples")
	require([row for row in wire.reports if row.startswith(("ROW ", "RING "))] == rows[12:-3],
		"DEV-23 ring survey reports are out of order")
	bad = rows.copy()
	bad[11] = bad[11].replace("XY:191217", "XY:191218")
	hidden_on_failure(RelaxedBench("rings", bad, release=RELEASE), error="Unexpected grid approach, path or return")
	abort = [*rows[:11], "RINGS IN:14802 XY:1 DOWN:0 UP:0 OUT:0 COUNT:0", FAST_SEEK,
		scan(windows=39000, guard="GRID INPUT"), "ABORT GROUPS 38568 LOCKED RESET"]
	wire = RelaxedBench("rings", abort, release=RELEASE)
	hidden_on_failure(wire, error="Motion stopped")
	require(wire.resets == 1 and abort[-2] in wire.reports and abort[-1] in wire.reports, "Missing guarded abort")
	good = "DMA PAIRS:16 TOOL:3936 BED:3944"
	wire = DmaBench("dma", [good], release=RELEASE)
	require(wire.run() == (3936, 3944) and wire.actions == ["ADC DMA?"] and not wire.input and not wire.resets,
		"Wrong DEV-23 locked DMA reply")
	for malformed in ([], [good, good], [good.replace("16", "8")], [good.replace("3936", "3")], [good+" EXTRA"]):
		wire = DmaBench("dma", malformed, release=RELEASE)
		refused(wire.run, "Invalid DMA sensor report")
		require(wire.actions == ["ADC DMA?"] and not wire.resets, "Repeated or missing DMA query")
	print("PASS DEV-23 retained actions, 208-point ring survey, guarded abort and locked DMA")


def verify():
	identity = "FIRMWARE_NAME:OpenQ5 F103 DEV-23"
	meta = usb.RELEASES.get(RELEASE)
	require(meta is not None, "Missing pinned DEV-23 release")
	require(meta.identity == identity, "Wrong DEV-23 firmware identity")
	watch()
	watch_aborts()
	retained_actions()


if __name__ == "__main__":
	verify()
