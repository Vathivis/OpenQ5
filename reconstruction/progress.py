"""Derive the public function lists and README from the two indexes and actual test runs."""
from collections import Counter, defaultdict
import csv
from io import StringIO
from pathlib import Path

from machine import require

START = "<!-- openq5:progress -->"
END = "<!-- /openq5:progress -->"

# Keep incomplete entry points visible without counting them as tested rewrites.
PARTIAL = {
	"q5_config_init": "The OpenQ5 C reader adds 111 fields to the 31 visible checks. The original entry and other keys are missing.",
	"q5_printer_setup": "Startup, M21 and action 1017 share a destination. OpenQ5 mounts a card. The original service is missing.",
	"q5_main_loop": "OpenQ5 polls and records in C. The original control policy, stored format and close behavior are missing.",
	"q5_drain_commands": "The two recording calls match the main loop. The original effects and a normal caller are unknown.",
	"q5_dispatch_m": "OpenQ5 implements ten SD requests. Tests of the original callers require supplied replies.",
	"q5_fatal_stop": "OpenQ5 clears heater targets before closing an active file. Original service effects are unknown.",
	"q5_qr_encode": "Version 2 placement changes motion fields on the idle screen. Tests for versions 5 through 13 stop before placement.",
	"q5_startup_constructors": "The wrapper returns the original record pointer. Tests supply the third constructor effects before serial setup.",
	"q5_ui_action": "Actions 1016 and 1017 share targets with M22 and M21. The original release and mount effects are unknown.",
	**{"q5_" + name: ("C rejects pin 89 before a stock clock write. Unknown modes reuse two stack bytes in stock."
		if name.endswith("_mode") else "C rejects pin 89. The original low-address bus response is unknown.")
		for name in ("pin_mode", "pin_write", "pin_read", "output_mode", "write_output", "read_input")},
	"q5_receive_commands": "A failed reopen or second short read calls the same missing poll as the main loop. OpenQ5 handles queued actions.",
	"q5_browser_event": "An alternate C scanner supports both directions and short pages. The original scanner is missing.",
	"q5_browser_page": "The alternate C scanner reads FAT directories. The original filter and scan body are missing.",
	"q5_dialog_event": "A C provider opens and starts a selected job. The comparison still supplies selection and recovery replies.",
	"q5_read_temperature": "Six types reference absent tables. Conditional loads are tested in isolation. C stops before the first read.",
}


def code_size(index, functions):
	"""Count shared blocks only once. The atlas partitions the instruction ranges."""
	starts = {start for f in functions for start in f["blocks"]}
	return sum(b["end"] - b["start"] for b in index["blocks"] if b["start"] in starts)


def render(indexes, owners, counts, flows, connected):
	require(set(counts) == set(owners) and all(counts.values()), "Missing comparisons")
	require(PARTIAL.keys() <= owners.keys(), "Unknown partial function", PARTIAL.keys() - owners.keys())
	complete = owners.keys() - PARTIAL.keys()
	visits = Counter(connected["visits"])
	require(visits and visits.keys() <= owners.keys() and all(n > 0 for n in visits.values()),
		"Unknown connected board function", visits.keys() - owners.keys())
	redirects = Counter()
	linked = Counter()
	for run in flows:
		redirects.update(run["redirected"])
		linked.update(run["linked"])
	require(redirects and redirects.keys() <= complete and all(n > 0 for n in redirects.values()),
		"Unknown or partial command test functions", redirects.keys() - complete)
	require(redirects <= linked and linked.keys() <= complete and all(n > 0 for n in linked.values()),
		"Inconsistent linked command test functions", linked.keys() - complete)
	rows, files = [], {}
	by_module = defaultdict(list)
	for index in indexes:
		board = index["board"]
		entries = index["functions"]
		named = [f["name"] for f in entries if f["name"]]
		require(len(set(named)) == len(named), board, "Duplicate name")
		require(len({f["entry"] for f in entries}) == len(entries), board, "Duplicate entry")
		table = StringIO()
		writer = csv.writer(table, lineterminator="\n")
		header = ["File offset", "Flash address", "Name", "Status", "Source", "Comparisons"]
		if board == "F103":
			header.extend(["Direct stock check", "In shared build", "Command redirects", "Open direct calls",
				"Command entry visits", "Connected reset visits"])
		writer.writerow(header)
		implemented = {f["entry"] for f in entries if f["name"] and "q5_"+f["name"] in complete}
		verified = 0
		for f in sorted(entries, key=lambda x: x["entry"]):
			offset, label = f["entry"], f["name"] or ""
			symbol = "q5_" + label
			status, path, cases = "named" if label else "candidate", "", ""
			if board == "F103" and symbol in owners:
				status, path, cases = "rewritten", owners[symbol].as_posix(), counts[symbol]
				if symbol in PARTIAL:
					status = "partial"
				else:
					by_module[path].append((label, cases))
					verified += 1
			row = [f"0x{offset:05x}", f"0x{index['base'] + offset:08x}", label, status, path, cases]
			if board == "F103":
				check = "passed" if symbol in complete else "partial" if symbol in PARTIAL else ""
				calls = {target for _, target, _ in f["calls"] if target is not None}
				pending = " ".join(f"0x{target:05x}" for target in sorted(calls - implemented) if target >= 0x8000)
				row.extend([check, "yes" if path else "", redirects[symbol] or "", pending,
					linked[symbol] or "", visits[symbol] or ""])
			writer.writerow(row)
		target = Path("docs") / (board + ".csv")
		files[target] = table.getvalue()
		rows.append(f"| [{board}]({target.as_posix()}) | {len(entries):,} | {len(named):,} | {verified:,} |")
	require(sum(map(len, by_module.values())) == len(complete), "Entry missing from the index")
	main = next(index for index in indexes if index["board"] == "F103")
	named = [f for f in main["functions"] if f["name"]]
	rewritten = [f for f in named if "q5_"+f["name"] in complete]
	lines = [
		START,
		"| Board and function list | Candidate functions | Recovered names | Tested C rewrites |",
		"| --- | ---: | ---: | ---: |", *rows, "",
		"Each column includes the entries in the next column. A name describes the inferred purpose. "
		"A rewrite must compile for ARM and pass direct comparisons with the original function. "
		"The counts do not measure how much work remains.", "",
		f"The F103 function index identifies **{main['coverage']['code']:,} bytes** of instructions. "
		f"Named functions cover {code_size(main, named):,} of these bytes. "
		f"Functions with C rewrites cover {code_size(main, rewritten):,}. "
		"Each shared block counts once. These numbers describe the original code, not test coverage.", "",
		f"The [SD settings parser](docs/RECONSTRUCTION.md#sd-settings-parser) adds "
		f"{main['coverage']['fragment']:,} instruction bytes in {len(main['fragments'])} separate blocks of code. "
		"Their tests run independently. The missing entry keeps them outside the function count.", "",
		f"The [data map](docs/F103-data.csv) covers the other {main['coverage']['unknown']:,} bytes in the mapped "
		"application. It separates structures, possible text and unclassified ranges. "
		"See [data checks](docs/RECONSTRUCTION.md#application-data) for the limits.", "",
		"| F103 verification stage | Functions |",
		"| --- | ---: |",
		f"| Identified by name | {len(named):,} |",
		f"| C implementation in the shared build, including partial entries | {len(owners):,} |",
		f"| Partial implementations | {len(PARTIAL):,} |",
		f"| Complete rewrites with passing independent stock comparisons | {len(complete):,} |",
		f"| Called directly from stock code in the command tests | {len(redirects):,} |",
		f"| Complete C functions reached in the command tests without stock flash | {len(linked):,} |",
		f"| Complete C functions reached from reset with simulated services | {len(complete & visits.keys()):,} |",
		f"| Partial C functions reached from reset with simulated services | {len(PARTIAL.keys() & visits.keys()):,} |",
		"| Verified in a complete standalone application | 0 |", "",
		f"The complete count includes {len(by_module['src/f103/default_irq.c'])} "
		"[default interrupt handlers](src/f103/default_irq.c). Each has its own vector and test. "
		"Five return immediately. The other 46 stay in a loop.", "",
		"The [G-code tests](reconstruction/command_check.py) run the original application, a version with "
		f"calls redirected to **{len(redirects)} rewrites**, and the linked C code alone. They compare "
		f"{sum(r['commands'] for r in flows):,} commands, {sum(r['segments'] for r in flows):,} motion segments, "
		f"{sum(r['queued'] for r in flows):,} queue records and {sum(r['contacts'] for r in flows):,} "
		"simulated probe contacts across both tower calculation modes.", "",
		f"The [connected board tests](docs/RECONSTRUCTION.md#connected-reset-and-serial-commands) run "
		f"{connected['commands']:,} serial commands across {connected['starts']} starts. They compare RAM, EEPROM, "
		"serial output and simulated peripheral operations. The tests supply missing service responses. "
		"The command and reset tests reach some of the same entries. Do not add the two counts.", "",
		"The [service list](docs/F103-services.csv) shows the 27 direct calls out of the application and "
		"one indirect constructor call. Each row has a test of the caller with supplied replies. "
		"Several sites can call the same missing service.", "",
		"Run the [independent tests](docs/RECONSTRUCTION.md#test-without-a-firmware-archive) "
		"with `uv run --python 3.15.3 reconstruction/run.py --self-test`. It needs no original firmware. "
		"The [reset check](reconstruction/boot_check.py) covers all 76 vector words and startup through the "
		"first two constructors. The third constructor remains unresolved. The [display test]"
		"(reconstruction/display_panel_linked.py) checks startup and navigation with simulated resources. "
		"The command tests start separately with simulated printer settings.", "",
		"| F103 source | Rewrites | Comparisons |",
		"| --- | ---: | ---: |",
	]
	for path, functions in sorted(by_module.items()):
		lines.append(f"| [{Path(path).stem}]({path}) | {len(functions)} | {sum(n for _, n in functions):,} |")
	lines += [f"| **Total** | **{len(complete)}** | **{sum(counts[k] for k in complete):,}** |"]
	gaps = defaultdict(list)
	for name, reason in PARTIAL.items():
		gaps[reason].append(name)
	if gaps:
		lines += ["", "The totals exclude the following partial implementations.", ""]
	for reason, names in gaps.items():
		links = ", ".join(f"[`{name}`]({owners[name].as_posix()})" for name in names)
		tests = sum(counts[name] for name in names)
		lines.append(f"- {links} ({tests:,} comparisons). {reason}")
	lines.append(END)
	readme = Path("README.md")
	text = readme.read_text(encoding="utf-8")
	require(text.count(START) == text.count(END) == 1 and text.index(START) < text.index(END),
		"Missing or duplicated tracker delimiters")
	files[readme] = text[:text.index(START)] + "\n".join(lines) + text[text.index(END) + len(END):]
	return files


def sync(files, update):
	stale = []
	for path, expected in files.items():
		if not path.exists() or path.read_text(encoding="utf-8") != expected:
			if update:
				path.write_text(expected, encoding="utf-8", newline="\n")
			else:
				stale.append(str(path))
	if stale:
		raise SystemExit("Run with --update to refresh " + ", ".join(stale))
