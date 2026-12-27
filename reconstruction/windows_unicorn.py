"""Build the pinned Unicorn bindings for free-threaded CPython 3.15 on Windows x64."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import sysconfig
import tarfile
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1] / "build/python-3.15t"
SOURCE = "unicorn-2.1.4.tar.gz"
WINDOWS = "unicorn-2.1.4-cp37-abi3-win_amd64.whl"
DIGESTS = {
	SOURCE: "00567a70e323f749b419cd86bee4f9115beab7ebba32194581c090cbb7c59cff",
	WINDOWS: "d7107500c64ce5c168fbff6bef9485b5db1350050036f4cea568650cf8bdbdf5",
}


def package(name):
	path = ROOT / name
	if path.exists():
		data = path.read_bytes()
	else:
		with urlopen("https://pypi.org/pypi/unicorn/2.1.4/json", timeout=30) as response:
			files = json.load(response)["urls"]
		url = next(item["url"] for item in files if item["filename"] == name)
		with urlopen(url, timeout=90) as response:
			data = response.read()
	if sha256(data).hexdigest() != DIGESTS[name]:
		raise ValueError(f"Unexpected digest for {name}")
	if not path.exists():
		path.write_bytes(data)
	return path


def main():
	print(sys.executable, sys.version, flush=True)
	if (sys.version_info[:2] != (3, 15) or sysconfig.get_platform() != "win-amd64"
			or not sysconfig.get_config_var("Py_GIL_DISABLED")):
		raise SystemExit("This helper is only for free-threaded Python 3.15 on Windows x64.")
	ROOT.mkdir(parents=True, exist_ok=True)
	source = package(SOURCE)
	wheel = package(WINDOWS)
	with tarfile.open(source) as archive:
		archive.extractall(ROOT, filter="data")
	project = ROOT / "unicorn-2.1.4"
	# Use the upstream prebuilt directory for the two native engine files.
	# Build the Python bindings from source with the active interpreter.
	prebuilt = project / "prebuilt"
	prebuilt.mkdir(exist_ok=True)
	with ZipFile(wheel) as files:
		for name in ("unicorn.dll", "unicorn.lib"):
			(prebuilt / name).write_bytes(files.read("unicorn/lib/" + name))
	subprocess.run(["uv", "build", "--wheel", "--python", sys.executable,
		"--config-setting=--build-option=--py-limited-api=",
		"--out-dir", ROOT / "wheels", project], check=True)


if __name__ == "__main__":
	main()
