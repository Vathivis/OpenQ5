# /// script
# requires-python = ">=3.15"
# dependencies = ["pyserial==3.5"]
# ///
"""PC side of the OpenQ5 USB1 update. No device action on import."""
from argparse import ArgumentParser
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re
from struct import unpack_from
import time
from zipfile import ZipFile
from zlib import crc32

FIRMWARE = "FIRMWARE_NAME:OpenQ5 F103 DIAG-02 TOOLS UNVERIFIED"
LOCKS = "DIAG ONLY HEAT:LOCKED MOTION:LOCKED WRITES:OFF"
BASE = {"A": 0x08012200, "B": 0x08046200}
MAX_SIZE = 0x33e00
BUNDLE = Path("build/usb-f103/OpenQ5-F103-USB1-UNVERIFIED.zip")
# Only reviewed, matched pairs. No command-line override for an arbitrary binary.
APPROVED = {
	"A": "df92dd1bf9c86ff6819bfe4d4c98462ec3619247dbddf02a665d372e36096229",
	"B": "666126e48d4970f5293a38742780a4d586dfbe3762a28bc71148676893885c0b",
}


# Size and CRC identify the installed slot reported by the resident
# monitor. Only an independently checked SHA-256 pair can be sent.
@dataclass(frozen=True)
class Release:
	identity: str
	path: Path
	hashes: dict[str, str]
	length: int
	crcs: dict[str, int]


RELEASES = {
	"usb1": Release(FIRMWARE, BUNDLE, APPROVED, 15432, {"A": 0xdf8068bb, "B": 0x2ae01c44}),
	"dev-01": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-01", Path("build/openq5-f103/OpenQ5-F103-DEV-01.zip"), {
		"A": "e88afa71874df51b154c7fef116f97a61fc62d93a22b4c8517d29894a54e236a",
		"B": "eed4ff5cd125b6f52ac2b3cc84c48ef12b35f425df294bc5e0e26520646a2a9b",
	}, 19228, {"A": 0x88fed147, "B": 0x6b50b3f5}),
	"dev-02": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-02", Path("build/openq5-f103/OpenQ5-F103-DEV-02.zip"), {
		"A": "934ae3aae938d4077bbfc751f424b0fd86e5f3ba344df5a0b3738ca070cc901a",
		"B": "bbc277013a9706b3419c9377229fd5dda856ebf1faf5dc6551d52ee758157276",
	}, 23312, {"A": 0x7bc1f81d, "B": 0x1193b824}),
	"dev-03": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-03", Path("build/openq5-f103/OpenQ5-F103-DEV-03.zip"), {
		"A": "ede640c3010eabf84d257e02e913bc56d56c2e6a8a79337ca1b399fe40d76e0f",
		"B": "0dda34858392ba39f3598604670a921c14af92cd1746698b0355a05290bb083f",
	}, 30300, {"A": 0xe1ab8ac2, "B": 0x19d23791}),
	"dev-04": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-04",
		Path("build/openq5-f103/controller/OpenQ5-F103-DEV-04.zip"), {
			"A": "216c85d30325180349c50cdbf4dc596565437916b4c80ef1b08d5a8a48fecfef",
			"B": "cf12ab1308cd0d02ce19ac128b1f1f932d4dbfbce7c0ce06071d5317702828d0",
		}, 43716, {"A": 0xe7cbc216, "B": 0xab4055b1}),
	"dev-05": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-05",
		Path("build/openq5-f103/timed/OpenQ5-F103-DEV-05.zip"), {
			"A": "903ae7736199d2d64b9cfaf1654018b4095ea681e914044ad77711be50074261",
			"B": "8648121603596b191acaf6ee75150b611f35f9afbb8232dbdee8c2f6532fc74b",
		}, 48792, {"A": 0xa672c938, "B": 0x1694015f}),
	"dev-06": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-06",
		Path("build/openq5-f103/dev06/OpenQ5-F103-DEV-06.zip"), {
			"A": "d45d3e7b8ef452820ef2d43724ba36c23984a6f95448132997c54202a5596c35",
			"B": "a9d6a2421d57f001e691a6cd03b8472731f98ad10578b8599b05992aed72038c",
		}, 50936, {"A": 0x3ad0a36b, "B": 0x4da92550}),
	"dev-07": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-07",
		Path("build/openq5-f103/dev07/OpenQ5-F103-DEV-07.zip"), {
			"A": "9dd39d68473d7acc0312218a19c2a00c285e798feb97fb1d96109627e8d20f8e",
			"B": "72a1824df3346ebd503ca8ffb613743622374bb9bdda6ee749898b32c112e75c",
		}, 53968, {"A": 0xbdd48b7c, "B": 0xc6974286}),
	"dev-08": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-08",
		Path("build/openq5-f103/dev08/OpenQ5-F103-DEV-08.zip"), {
			"A": "a23d219bdd4a8d2070dfa9e896c184e85e1aab0c11f52ae6b2e8c86ca228dce8",
			"B": "40563ea33e96beb3341acd8e67f7830ed28f4a9005c72f7cd709e17bf2e3f896",
		}, 55108, {"A": 0x1430e6ac, "B": 0xf101197d}),
	"dev-09": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-09",
		Path("build/openq5-f103/dev09/OpenQ5-F103-DEV-09.zip"), {
			"A": "54a703694ff2d3f9843d5636cfb2199162c5f84ef244ab8657dc10ff5bc99b22",
			"B": "716f3c12761db1255e138711f66548910f2555288e382b09389d82035c6c5483",
		}, 60196, {"A": 0xeb5bf907, "B": 0xc3442ed3}),
	"dev-10": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-10",
		Path("build/openq5-f103/dev10/OpenQ5-F103-DEV-10.zip"), {
			"A": "452708a794f512f95143a33a48ef74ba4f293c2197138ffffb9348e6f995f9ff",
			"B": "31602204d8a5debc970694488e5fae325e62da41b145d1c012bd48bea4ac62c3",
		}, 60476, {"A": 0x9e3a7a82, "B": 0x998759de}),
	"dev-11": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-11",
		Path("build/openq5-f103/dev11/OpenQ5-F103-DEV-11.zip"), {
			"A": "30bf0cca498041de45d5365a1124a2eeed23dab02d9b3ec0211609f06dd03848",
			"B": "39612de5d8f24af863d5a86ab2ceff861c00a99a54ccf6796d7b71cccba25dc2",
		}, 60636, {"A": 0xf20bf120, "B": 0xb89bebc1}),
	"dev-12": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-12",
		Path("build/openq5-f103/dev12/OpenQ5-F103-DEV-12.zip"), {
			"A": "12030883e92de021ad7a9dbba158a2120d872294215ec664d15acbba6c7112a9",
			"B": "50d3276a49353eb372711fb4a540fd422b6ccb90dc775919dfd7d36a736cda89",
		}, 60744, {"A": 0xf7473f25, "B": 0xcf8fbc28}),
	"dev-13": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-13",
		Path("build/openq5-f103/dev13/OpenQ5-F103-DEV-13.zip"), {
			"A": "a4af9807253058897772858fd2251ff0c2a7889c3b1e11c60306d93da559162b",
			"B": "4badeda973c94d3cb4ae3366ad90b59469c963cd6a1daf9823d43e0396bbf733",
		}, 61200, {"A": 0x5ce94faa, "B": 0xb7441c32}),
	"dev-14": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-14",
		Path("build/openq5-f103/dev14/OpenQ5-F103-DEV-14.zip"), {
			"A": "f83def5d48197ef975231f010d6b5c1baedf35040673d76aea106a54dfc3fc63",
			"B": "84878b6a9b17c3e01773f91bba2eebc1d36c41abafe53ea8382f50d2e23db3a8",
		}, 61864, {"A": 0x557be844, "B": 0x1bd14744}),
	"dev-15": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-15",
		Path("build/openq5-f103/dev15/OpenQ5-F103-DEV-15.zip"), {
			"A": "62c96faa48e6b7049d4843481fd0233404c57fb790dd3f47ec0481f9314c1eb8",
			"B": "9f57b5a7992070049fc1ba38d2ba7e7003e5494cd8556f9a5338dbee5580c6c9",
		}, 63268, {"A": 0x803d2936, "B": 0x7186b944}),
	"dev-16": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-16",
		Path("build/openq5-f103/dev16/OpenQ5-F103-DEV-16.zip"), {
			"A": "9f875b2298d467938d23c10d83cfaa806847adec9f6a7805d2ac77d609ad23a3",
			"B": "e08ef681431eee4cca0e628c80a7088f3d498254042430dd00f7a82de1a3eba6",
		}, 67264, {"A": 0x6cd9aee2, "B": 0x82632046}),
	"dev-17": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-17",
		Path("build/openq5-f103/dev17/OpenQ5-F103-DEV-17.zip"), {
			"A": "b7c93c8b3797fb167b59536d55e393a347ff8177dfafe7ebee8b3ec42864b802",
			"B": "a7cef814cb866e357f0b23f01f7c50d21629b4f4ae8b955d3a89405821c3807a",
		}, 68104, {"A": 0xa12c1cbd, "B": 0xe18c3f8a}),
	"dev-18": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-18",
		Path("build/openq5-f103/dev18/OpenQ5-F103-DEV-18.zip"), {
			"A": "57a0d5c6be57c1de538cfb99c82ceefaab4ec8a4323daa65c71e2160953bda9b",
			"B": "d58a11a4e153ae9088005326e61c3d1ccf98baa546116f5e444f6a9b4877c04c",
		}, 70404, {"A": 0x557f2877, "B": 0x8cf6e07e}),
	"dev-19": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-19",
		Path("build/openq5-f103/dev19/OpenQ5-F103-DEV-19.zip"), {
			"A": "be6d4cbaa23a3260de55ebb48ab5016a62b6ce8879eb083113be168fabc3fe95",
			"B": "2d2ffcdaf18167b4a00025bfa26048269e9cb593ee4e5ff5a7a5a178e23fe786",
		}, 70656, {"A": 0xb0c7cef7, "B": 0x2697106d}),
	"dev-20": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-20",
		Path("build/openq5-f103/dev20/OpenQ5-F103-DEV-20.zip"), {
			"A": "a361e8eb1d708adc0479e59654ed9c378b13a7d7c0b148ee4e34dce9ebe1a496",
			"B": "e3de96d1b8874cacd6a8e134ba9795fdca797b5983ac529a321c9a32e8a69f93",
		}, 70928, {"A": 0x976d425f, "B": 0x4011e373}),
	"dev-21": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-21",
		Path("build/openq5-f103/dev21/OpenQ5-F103-DEV-21.zip"), {
			"A": "af0f6b8456af423b1fe6b6d5cabe21fe1adf8bbb43baab0f75a07dbc6124ab24",
			"B": "a148655a55bcd748369156b4587aaf4c1e295448f95973055afa1e71de151c10",
		}, 70928, {"A": 0xbdd311ce, "B": 0x6aafb0e2}),
	"dev-22": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-22",
		Path("build/openq5-f103/dev22/OpenQ5-F103-DEV-22.zip"), {
			"A": "401c91d626352a3f0739d415a3f95c1639452283088a419f847109b5d713a8a2",
			"B": "1c40ac493756ee31ddb9610e6aeffcf420a6ebd6e948ca0231afffcab7dda268",
		}, 73600, {"A": 0x6c8a2d91, "B": 0x689a00a8}),
	"dev-23": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-23",
		Path("build/openq5-f103/dev23/OpenQ5-F103-DEV-23.zip"), {
			"A": "776f5bea3e81cc9518fa4678028adc63ddedb2e2d28826618ed3a425cf73393a",
			"B": "52676b6d0ba9400c0ccc10ac8c2d97783217eee9e59aa0e24fa9af8bbbc42fe4",
		}, 73828, {"A": 0x2021a007, "B": 0x19d61430}),
	"dev-24": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-24",
		Path("build/openq5-f103/dev24/OpenQ5-F103-DEV-24.zip"), {
			"A": "f6986802ef6e50ae02d0903f3201eaa67ffdb81235b6afb973d2315ceacb0ff7",
			"B": "d8694826d320c67942c716dd73dc2e8917973eda6549b9b7ba36d49c3e2d4cb8",
		}, 73824, {"A": 0x576b2f80, "B": 0x596f563f}),
	"dev-25": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-25",
		Path("build/openq5-f103/dev25/OpenQ5-F103-DEV-25.zip"), {
			"A": "dd2aac7165f157a4455f43b497b0e8286cba9671555269a83fa090489cc7e171",
			"B": "67489b58fe83e627fb6c378e4a90c401368b6e88c83555856fa4f5bb272a240f",
		}, 76692, {"A": 0xb6705a03, "B": 0x6952fdd5}),
	"dev-26": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-26",
		Path("build/openq5-f103/dev26/OpenQ5-F103-DEV-26.zip"), {
			"A": "af3e999b03f98987eb8caeffbefdc0ee1bfbc7d49dd37d83040cb3a8bf79c45a",
			"B": "2153bc972760c672f73dbd2ec2acd8e403d6d07643e432a81aa033e5ea0e7932",
		}, 79676, {"A": 0xe41c0961, "B": 0x467b1c21}),
	"dev-27": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-27",
		Path("build/openq5-f103/dev27/OpenQ5-F103-DEV-27.zip"), {
			"A": "dddf99f3f5161619ea978553d6505450dd0898a59f9a09823b5f1af50983c39f",
			"B": "6b98b834bb4d2f5983896c355a9b35e5acd5563e562909730d227372ec190b80",
		}, 80864, {"A": 0x0bdf0c2d, "B": 0x8b22a20d}),
	"dev-28": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-28",
		Path("build/openq5-f103/dev28/OpenQ5-F103-DEV-28.zip"), {
			"A": "21ef36f9408397c75b58b275c94caacbd8d49542b07784032122e47a5ff21e91",
			"B": "1f78a5686b57a1d2eb66b49aae3157db1796a04dd42b136bb8b4feaa606e9a86",
		}, 82404, {"A": 0xd5651059, "B": 0xecbd0a75}),
	"dev-29": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-29",
		Path("build/openq5-f103/dev29/OpenQ5-F103-DEV-29.zip"), {
			"A": "b8a58ea1babe50233d8eb0e4ff55614ab911c8118a97e7a62bef38fe0adfc504",
			"B": "623823527102557912264ebce50ed9957c9dc7c6968fc1656f7283abce2e3055",
		}, 82672, {"A": 0xbed15a2d, "B": 0x6f8956e0}),
	"dev-29c": Release("FIRMWARE_NAME:OpenQ5 F103 DEV-29C",
		Path("build/openq5-f103/dev29c/OpenQ5-F103-DEV-29C.zip"), {
			"A": "a88e28a49db26f947b430f5a64b39a68b16a1b80401fcafc594cc6d7ef537d48",
			"B": "ab9ed0402670fced9cdb004d489d23f9831a026de5dee25849972d43412c11f6",
		}, 83048, {"A": 0xbcc0ddc9, "B": 0x1457261b}),
}


class UpdateError(Exception):
	pass


def require(condition, reason):
	if not condition:
		raise UpdateError(reason)


def validate(slot, data, release="usb1"):
	require(release in RELEASES and slot in BASE, "Unknown release or slot")
	build = RELEASES[release]
	require(516 <= len(data) <= MAX_SIZE and len(data)%4 == 0, "Invalid application length")
	v = unpack_from("<78I", data)
	start = BASE[slot]
	require(v[0] == 0x2000f690 and v[1] == start+513 and v[76:] == (0x31513546, start),
		"Wrong Q5 ABI or slot")
	for i in range(1, 76):
		if i in (7, 8, 9, 10, 13):
			require(v[i] == 0, "Nonzero reserved vector")
		else:
			require(v[i] & 1 and start+512 <= v[i] < start+len(data), "Vector outside executable")
	require(sha256(data).hexdigest() == build.hashes[slot], "Application has not passed this release review")
	require((len(data), crc32(data)) == (build.length, build.crcs[slot]), "Release metadata mismatch")


def load_bundle(path=None, *, release="usb1"):
	require(release in RELEASES, "Unknown release")
	with ZipFile(RELEASES[release].path if path is None else path) as archive:
		require(sorted(archive.namelist()) == ["A.slot", "B.slot"], "Expected exactly two Q5 slots")
		require(all(516 <= entry.file_size <= MAX_SIZE for entry in archive.infolist()), "Invalid slot size")
		slots = {slot: archive.read(slot+".slot") for slot in BASE}
	for slot, data in slots.items():
		validate(slot, data, release)
	return slots


@dataclass(frozen=True)
class Image:
	slot: str
	sequence: int
	length: int
	crc: int

	def fields(self):
		return f"{self.slot}{self.sequence:08X}{self.length:08X}{self.crc:08X}"


def packet(body):
	return "!"+body+f"{crc32(body.encode('ascii')):08X}"


def decode(text):
	require(text != "OQ5/1 BOOT NO VALID SLOT", "NO VALID SLOT. Use the independent Q5 SD recovery image")
	match = re.fullmatch(r"OQ5/1 (BOOT|APP) ([AB]) ([0-9A-F]{8}) ([0-9A-F]{8}) ([0-9A-F]{8}) (OK|TRIAL)", text)
	require(match, f"Unexpected USB status line {text!r}")
	mode, slot, seq, length, crc, state = match.groups()
	item = Image(slot, int(seq, 16), int(length, 16), int(crc, 16))
	require(0 < item.sequence and 516 <= item.length <= MAX_SIZE and item.length%4 == 0, "Invalid metadata")
	return mode, item, state


def info(link):
	return decode(link.request("Q5?"))


def identify(image):
	matches = [name for name, entry in RELEASES.items()
		if (entry.length, entry.crcs[image.slot]) == (image.length, image.crc)]
	require(len(matches) == 1, "Unknown or ambiguous installed application")
	return matches[0]


def healthy(link, image=None, *, trial=False):
	release = identify(image) if image is not None else "usb1"
	require(link.request("M115") == RELEASES[release].identity, "Unexpected application identity")
	status = link.request("STATUS")
	if status == "STOPPED HEAT:LOCKED MOTION:LOCKED WRITES:OFF":
		raise UpdateError("Controller stopped with heat and motion locked. Reset required.")
	require(status == LOCKS, "Diagnostic lock report missing")
	if trial and release != "usb1":
		require(link.request("CHECK?") == "READY LOCKED ADC:OK PANEL:OK", "Trial did not pass board checks")


def status(link):
	try:
		mode, image, state = info(link)
	except UpdateError as error:
		# Only the explicit legacy reply permits an M115/STATUS fallback.
		# USB1 has the same Tools identity and can also lose a serial reply.
		if str(error) != "Error:Diagnostic only":
			raise
		healthy(link)
		return "DIAG-02 Tools is online. USB updater unavailable. One SD bootstrap is required."
	return (f"OpenQ5 USB {mode} {image.slot} sequence {image.sequence} "
		f"{image.length} bytes CRC {image.crc:08X} {state}")


def monitor(link, current):
	try:
		link.request("Q5ENTER", transition=True)
	except TimeoutError:
		# A transition can lose its greeting. Query state before proceeding.
		pass
	require(info(link) == ("BOOT", current, "OK"), "Updater did not select the expected default")


def run_default(link, expected):
	try:
		link.request("Q5RUN", transition=True)
	except TimeoutError:
		# The application can start even when the greeting is lost.
		# Query it without sending a second start request.
		pass
	require(info(link) == ("APP", expected, "OK"), "Default application did not start")
	healthy(link, expected)


def recover(link, previous=None):
	"""Leave a reachable monitor or unconfirmed trial. Never erase or commit."""
	mode, item, state = info(link)
	if mode == "APP" and state == "TRIAL":
		try:
			link.request("Q5ENTER", transition=True)
		except TimeoutError:
			pass
		mode, item, state = info(link)
		require(mode == "BOOT", "Cannot leave trial over USB")
	require(state == "OK" and (previous is None or item == previous), "Default changed. Check status")
	if mode == "BOOT":
		run_default(link, item)
	else:
		healthy(link, item)
	return item


def transfer(link, target, data, write, progress=None):
	op = "W" if write else "V"
	require(link.request(packet(op+target.fields())) == "OK "+op, "Transfer not accepted")
	for offset in range(0, len(data), 256):
		part = data[offset:offset+256]
		line = packet(f"D{offset:08X}"+part.hex().upper())
		end = offset+len(part)
		for attempt in range(3):
			try:
				reply = link.request(line)
			except TimeoutError:
				if attempt == 2:
					raise
				continue
			require(reply == f"OK D {end:08X}", "Wrong block acknowledgement")
			break
		if progress:
			progress(end, len(data))
	expected = ("STAGED " if write else "CHECKED ")+f"{target.crc:08X}"
	require(link.request(packet("F"+target.fields())) == expected, "Final checksum mismatch")


def confirm_trial(link, target):
	# A reply can be lost, damaged or replaced by the boot greeting
	# after the confirmation word is written. Query the actual state.
	for attempt in range(2):
		try:
			link.request(packet("K"+target.fields()))
			timed_out = False
		except TimeoutError:
			timed_out = True
		observed = info(link)
		if observed in (("APP", target, "OK"), ("BOOT", target, "OK")):
			return observed[0]
		# Only a timeout with the unchanged, healthy trial allows a retry.
		require(timed_out and not attempt and observed == ("APP", target, "TRIAL"),
			"Expected confirmed image not observed")
		healthy(link, target, trial=True)
		require(info(link) == observed, "Trial changed before confirmation retry")


def update(link, slots, *, install=False, progress=None, release="usb1"):
	# A RAM pass exercises the whole transport before any erase or program command.
	for slot in BASE:
		validate(slot, slots[slot], release)
	mode, current, state = info(link)
	require(state == "OK" and current.sequence < 0xffffffff, "Unconfirmed application or exhausted counter")
	source = identify(current)
	# If the final reply is lost after confirmation, a second install
	# would erase the retained recovery slot. Check before entering USB1.
	previous = {"dev-14": "dev-12", "dev-15": "dev-14", "dev-16": "dev-15", "dev-17": "dev-15",
		"dev-18": "dev-17", "dev-19": "dev-18", "dev-20": "dev-19", "dev-21": "dev-20",
		"dev-22": "dev-21", "dev-23": "dev-22", "dev-24": "dev-23", "dev-25": "dev-24",
		"dev-26": "dev-25", "dev-27": "dev-26", "dev-28": "dev-27", "dev-29": "dev-28",
		"dev-29c": "dev-29"}.get(release)
	if install and previous:
		require(source == previous,
			f"{release.upper()} install requires confirmed {previous.upper()}. Check status before retrying.")
	if mode == "APP":
		healthy(link, current)
		monitor(link, current)
	other = "B" if current.slot == "A" else "A"
	data = slots[other]
	target = Image(other, current.sequence+1, len(data), crc32(data))
	transfer(link, target, data, False, progress)
	if not install:
		run_default(link, current)
		return current
	require(info(link) == ("BOOT", current, "OK"), "Default changed during RAM test")
	transfer(link, target, data, True, progress)
	try:
		link.request(packet("T"+target.fields()), transition=True)
		require(info(link) == ("APP", target, "TRIAL"), "Wrong trial image")
		healthy(link, target, trial=True)
	except (TimeoutError, UpdateError) as error:
		recover(link, current)
		raise UpdateError("Trial failed. Previous application restarted and verified") from error
	# If the board reset after the write, the selector has already
	# checked both slots. Always start and verify its selected default.
	mode = confirm_trial(link, target)
	try:
		if mode == "APP":
			monitor(link, target)
		run_default(link, target)
	except (UpdateError, OSError) as error:
		# Selection was verified. The restart still needs its own proof.
		# Another install could overwrite the previous working slot.
		raise UpdateError(f"Confirmed {target.slot}{target.sequence}. Restart check failed. "
			f"Do not reinstall. {error}") from error
	return target


class SerialLink:
	def __init__(self, port, pause=time.sleep, *, quick_blocks=False, block_writes=False):
		require(not block_writes or port.stopbits == 2, "USB block writes require two stop bits")
		self.port = port
		self.pause = pause
		self.quick_blocks = quick_blocks
		self.block_writes = block_writes

	def slow_down(self):
		# Keep the fallback through the flash pass. Do not reopen the
		# port or change its framing while the monitor has a transfer.
		self.quick_blocks = self.block_writes
		self.block_writes = False

	def send(self, line):
		# With two stop bits the CH340 can send a complete data line.
		# Commands and confirmation retain their measured pacing.
		if self.block_writes and line.startswith("!D"):
			data = (line+"\n").encode("ascii")
			require(self.port.write(data) == len(data), "Short USB block write")
			return
		delay = 0.0024 if line.startswith("!") else 0.0012
		# The short confirmation goes to the running touch application.
		# Its first 2.4 ms transfer timed out. A 0.65 ms interval succeeded.
		if line.startswith("!K") or (self.quick_blocks and line.startswith("!D")):
			delay = 0.00065
		for byte in line.encode("ascii"):
			require(self.port.write(bytes([byte])) == 1, "Short USB write")
			self.pause(delay)
		require(self.port.write(b"\n") == 1, "Missing USB line ending")

	def request(self, line, *, transition=False):
		query = line in ("Q5?", "M115", "STATUS", "CHECK?")
		for attempt in range(8):
			self.send(line)
			rejected_line = False
			# The application checks both slots with interrupts off during
			# confirmation. A premature Q5? can receive the delayed OK K.
			timeout = 8 if line.startswith("!K") else 5 if transition else 3
			deadline = time.monotonic()+timeout
			lines = []
			partial = bytearray()
			while time.monotonic() < deadline:
				raw = self.port.read_until(b"\n", 156)
				if not raw:
					if query and not partial:
						break
					continue
				# A serial read can time out in the middle of a valid line,
				# especially when the monitor first checks the entire slot.
				partial.extend(raw)
				require(len(partial) <= 156, "Overlong USB response")
				if not partial.endswith(b"\n"):
					continue
				try:
					row = partial.decode("ascii").strip()
				except UnicodeDecodeError as error:
					raise UpdateError("Unexpected USB encoding") from error
				partial.clear()
				if not row:
					continue
				if row.startswith(("ERR", "Error:")):
					if row in ("ERR LINE", "Error:Invalid line"):
						# The receiver rejected the entire line before dispatch.
						rejected_line = True
						break
					raise UpdateError(row)
				if transition:
					if row.startswith("OQ5/1 "):
						return row
					require(row == LOCKS or any(row == build.identity for build in RELEASES.values()),
						"Unexpected handoff text")
				elif line in ("M115", "STATUS", "CHECK?"):
					if row == "ok":
						require(len(lines) == 1, "Invalid application response")
						return lines[0]
					lines.append(row)
					require(len(lines) <= 1, "Unsolicited application text")
				else:
					return row
			if rejected_line:
				if line.startswith("!D"):
					self.slow_down()
				require(attempt < 7, "Repeated serial line errors")
				self.pause(0.13)
				continue
			# Only read queries are safe to repeat after an uncertain reply.
			# The transfer code separately handles duplicate data blocks.
			if not query:
				if line.startswith("!D"):
					self.slow_down()
				break
			self.pause(0.13)
			self.port.write(b"\n")
			self.pause(0.09)
			self.port.reset_input_buffer()
		raise TimeoutError(f"USB response incomplete ({len(partial)} trailing bytes)")


def update_link(device, *, mode="block"):
	"""Configure a closed port so DTR and RTS stay off when it opens."""
	import serial
	require(mode in ("block", "quick", "slow"), "Unknown USB transfer mode")
	stopbits = serial.STOPBITS_TWO if mode == "block" else serial.STOPBITS_ONE
	port = serial.Serial(port=None, baudrate=115200, stopbits=stopbits, timeout=0.25, write_timeout=2)
	port.dtr = port.rts = False
	port.port = device
	return SerialLink(port, quick_blocks=mode == "quick", block_writes=mode == "block")


def main():
	from serial.tools.list_ports import comports
	parser = ArgumentParser(description=__doc__, allow_abbrev=False)
	parser.add_argument("action", choices=("status", "check", "install", "recover"))
	parser.add_argument("--port", required=True, help="Q5 CH340 port, for example COM7")
	parser.add_argument("--release", choices=RELEASES, default="usb1", help="Reviewed slot pair for check or install")
	pacing = parser.add_mutually_exclusive_group()
	pacing.add_argument("--quick-blocks", dest="mode", action="store_const", const="quick",
		help="Use legacy 8N1 with a 0.65 ms data delay instead of default 8N2 block writes.")
	pacing.add_argument("--slow-blocks", dest="mode", action="store_const", const="slow",
		help="Use original 8N1 with a 2.4 ms data delay.")
	args = parser.parse_args()
	slots = load_bundle(release=args.release) if args.action in ("install", "check") else None
	found = [p for p in comports() if p.device.casefold() == args.port.casefold()
		and (p.vid, p.pid) == (0x1a86, 0x7523)]
	require(len(found) == 1, "Specified Q5 CH340 port not present")
	mode = (args.mode or "block") if slots else "slow"
	link = update_link(found[0].device, mode=mode)
	with link.port as port:
		# Leave time for the startup monitor and diagnostic display.
		time.sleep(3.2)
		port.reset_input_buffer()
		if args.action == "recover":
			print("Confirmed default", recover(link))
			return
		if args.action == "status":
			print(status(link))
			return
		started = time.monotonic()
		phase = "RAM"
		def progress(n, total):
			nonlocal phase
			if n == total or n%4096 == 0:
				elapsed = time.monotonic()-started
				print(f"{phase} {n} of {total} bytes, {elapsed:.1f} s total", flush=True)
			if n == total:
				phase = "Flash"
		result = update(link, slots, install=args.action == "install", progress=progress, release=args.release)
		print("Confirmed default" if args.action == "install" else "RAM check passed. Default unchanged.", result)


if __name__ == "__main__":
	try:
		main()
	except (UpdateError, OSError) as exc:
		raise SystemExit(f"Stopped. Check the current status. {exc}") from exc
