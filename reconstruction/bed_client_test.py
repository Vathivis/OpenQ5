"""Exercise hot survey admission, measurement release and malformed thermal replies offline."""
from bench_client import ACTIONS, require
from relaxed_client_test import RelaxedBench, scan
from rings_client_test import HEIGHTS, hidden_on_failure, ring_rows


def hot_rows():
	rows = ring_rows()
	thermal = []
	for ms in range(100, 1080000, 5000):
		points = min(208, max(0, (ms-320000)//3500))
		temp = min(650, 150+ms//250)
		on = int(400 <= ms < 125000)
		thermal.append(f"HEAT MS:{ms} T:165 B:{temp} ON:{on} N:{points}")
	summary = ("BED MS:1080000 BASE:150 T:165 B:650 PEAK:655 ON:400000 RUN:310000 "
		"MIN:645 MAX:655 SUM:5005650 N:7701 GAP:105")
	return [*rows[:6], *thermal, summary, *rows[6:]]


def check_rows():
	live = [f"HEAT MS:{ms} T:165 B:{150+min(30, ms//300)} ON:{int(400 <= ms < 10000)} N:0"
		for ms in range(100, 20000, 1000)]
	summary = ("BED MS:20000 BASE:150 T:165 B:180 PEAK:180 ON:9600 RUN:0 "
		"MIN:0 MAX:0 SUM:0 N:0 GAP:100")
	return [*ring_rows()[:6], *live, summary, scan(windows=5000, elapsed=350, slow=0),
		"DONE GROUPS 0 LOCKED RESET"]


def wire(rows, *, action="hotrings", after=(17.2, 63.0), release="dev-25"):
	return RelaxedBench(action, rows, release=release, cold=(16.6, 15.0), after=after)


def replay_check(rows):
	b = wire(rows, action="checkbed", after=(16.5, 19.0))
	require(b.run() is None and b.actions == ["BENCH CHECKBED"] and b.resets == 1 and not b.input,
		"Check did not finish locked")
	require(any(line.startswith("Bed response ") for line in b.reports), "No stationary response")


def verify():
	require(not any(action in ACTIONS["dev-24"] for action in ("checkbed", "hotrings")),
		"Cold firmware must not accept heating")
	rows = hot_rows()
	b = wire(rows)
	require(b.run() == HEIGHTS and b.actions == ["BENCH HOTRINGS"] and b.resets == 1 and not b.input,
		"Verified contacts missing after restart")
	require(any(line.startswith("Verified 208 heated") for line in b.reports), "Missing heated measurement count")
	summary = next(i for i, row in enumerate(rows) if row.startswith("BED MS:"))
	for old, new in (("MIN:645", "MIN:629"), ("MAX:655", "MAX:671"), ("SUM:5005650", "SUM:0"),
			("RUN:310000", "RUN:179999"), ("GAP:105", "GAP:126"), ("ON:400000", "ON:0"),
			("N:7701", "N:10"), ("N:7701", "N:7701 EXTRA")):
		bad = rows.copy()
		bad[summary] = bad[summary].replace(old, new)
		hidden_on_failure(wire(bad))
	for i in (6, 50, summary-1, summary, summary+6, summary+21, len(rows)-2):
		hidden_on_failure(wire(rows[:i]+rows[i+1:]))
		hidden_on_failure(wire(rows[:i]+rows[i:i+1]+rows[i:]))
	for i, old, new in ((6, "ON:0", "ON:3"), (10, "N:0", "N:1"),
			(summary-1, "N:208", "N:0"), (summary-1, "B:650", "B:676")):
		bad = rows.copy()
		bad[i] = bad[i].replace(old, new)
		require(bad != rows, "Mutation had no effect")
		hidden_on_failure(wire(bad))
	for after in ((15, 50), (15, 70), (42, 64)):
		hidden_on_failure(wire(rows, after=after))
	hidden_on_failure(wire(ring_rows(), action="rings"), error="Check temperatures after contact")
	hidden_on_failure(wire(rows, release="dev-24"), started=False)
	rows = check_rows()
	replay_check(rows)
	for i, old, new in ((-3, "ON:9600", "ON:10001"), (-1, "GROUPS 0", "GROUPS 1"),
			(-3, "B:180", "B:152"), (-2, "GUARD OK", "GUARD ADC RAIL")):
		bad = rows.copy()
		bad[i] = bad[i].replace(old, new)
		require(bad != rows, "Mutation had no effect")
		hidden_on_failure(wire(bad, action="checkbed", after=(16.6, 18.0)))
	print("PASS PC bed response, 208 heated contacts, incomplete stream, bad soak, drift, post-reset checks", flush=True)


if __name__ == "__main__":
	verify()
