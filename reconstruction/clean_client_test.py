"""Check one fixed cleaning request, its heartbeat and the shutdown report."""
from bench_client import ACTIONS, WARM_SUCCESS, require
from hotend_client_test import Bench, DONE, WARM_READINGS, damage, hotend_rows, reject


class Cleaning(Bench):
	def __init__(self, rows, release, **options):
		super().__init__("clean", rows, release=release, before=WARM_READINGS,
			after=(183.0, 60.0), preflight=WARM_SUCCESS, **options)
		self.ready_at = None

	def read_until(self, sep, limit):
		block = super().read_until(sep, limit)
		if block == b"WAIT USB CLEAN\r\n":
			require(self.ready_at is None and not self.pulses, "Early cleaning heartbeat")
			self.ready_at = self.now
		return block

	def write(self, data):
		require(self.ready_at is not None, "Cleaning before USB handshake")
		return super().write(data)


def replay(rows, release):
	wire = Cleaning(rows, release)
	wire.run()
	require(wire.actions == ["BENCH CLEAN"] and wire.pulses and
		wire.ready_at <= wire.pulses[0] < wire.ready_at+0.5 and wire.pulses[-1] <= wire.locked_at,
		"Missing heartbeat or unexpected second request")
	require(wire.resets == 1 and wire.final_inputs and wire.reports[-2] == DONE and
		wire.reports[-1].startswith("Nozzle peak") and not wire.input, "Missing final lock check")
	require(any("Probe off. Heatsink fan on." in row for row in wire.reports), "Missing cleaning notice")
	require(not any("local hold" in row for row in wire.reports), "Unexpected panel approval")


def verify(release="dev-29c"):
	rows = hotend_rows(direct=True)
	ordinary = rows.copy()
	rows[2] = "WAIT USB CLEAN"
	replay(rows, release)
	reject(Cleaning(rows, "dev-29"), "Invalid action", started=False)
	reject(Cleaning(rows, release, fail="trial"), "confirmed", started=False)
	reject(Cleaning(rows, release, fail="flag"), "locked timer", started=False)
	reject(Cleaning(ordinary, release), "Missing USB cleaning request")
	for action in ("hotend", "feed", "feed10", "fancheck"):
		reject(Bench(action, rows, release=release), "Missing panel confirmation")
	reject(Cleaning(rows, release, fail="short"), "Heartbeat write failed")
	reject(Cleaning(rows, release, silence=7), "Missing or incomplete")
	reject(Cleaning(rows, release, fail="reset-power"), "temperature or power")
	reject(Cleaning(damage(rows, -1, "GROUPS 0", "GROUPS 1"), release), "missing nozzle lock")
	reject(Cleaning(damage(rows, -3, "OFF:150100", "OFF:150099"), release), "Missing nozzle hold")
	reject(Cleaning(damage(rows, 7, "FAN:0", "FAN:1"), release), "Part fan active")
	require("clean" not in ACTIONS["dev-29"], "Cleaning added to the earlier application")
	print("PASS", release, "one USB cleaning request, local approval on other modes and shutdown failures", flush=True)
