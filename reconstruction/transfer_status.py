"""Compare incoming status records and the acknowledged or repeated settings."""
from itertools import product
from random import Random

from machine import require
from transfer_buffer import BASE, FRAME, INPUT, UI, USED, frame, sent, serial_ready

STATE, ADDRESS, VERSION = BASE+0xb0c, BASE+0xb2c, BASE+0xb3c
NETWORK, KEY, MODE = BASE+0x31c, BASE+0x33c, BASE+0x37c
SERVER, HOST, PORT_NUMBER, DEVICE = BASE+0x234, BASE+0x236, BASE+0x298, BASE+0x29c
PENDING, SERVER_PENDING = 0x2000ce5c, 0x2000ce60


def field(text):
	return bytes([len(text)])+text


def status(address=b"\xc0\xa8\x03\x02", state=10, mode=3, name=b"test", key=b"key", server=0x13,
		host=b"test.local", port=8080, device=b"0123456789abcdefghij", version=b"2.5"):
	return (address+b"\x99\x88"+bytes([state, mode])+field(name)+field(key)+bytes([server])+
		field(host)+port.to_bytes(2, "little")+field(device)+field(version))


def stored(m, addr, size):
	return bytes(m.cpu.mem_read(addr, size))


def unpack(pair, rng):
	pair.write(PENDING, 0)
	pair.write(SERVER_PENDING, 0)
	pair.call("transfer_status", 0, 0)
	for i in range(512):
		address = bytes(4) if not i else b"\xff"*4 if i == 1 else rng.randbytes(4)
		state, mode, server = i & 255, rng.randrange(256), rng.choice((0, 0x0f, 0x10, 0x90, 0xff))
		port = rng.randrange(65536)
		def value(n):
			return rng.randbytes(rng.choice((0, 1, n-1, n, n+1, 255)))
		name, key, host, device, version = (value(n) for n in (32, 64, 96, 20, 20))
		record = status(address, state, mode, name, key, server, host, port, device, version)
		m = pair.original
		before = {a: stored(m, a, n) for a, n in ((NETWORK, 32), (KEY, 64), (HOST, 96),
			(DEVICE, 21), (VERSION, 20))}
		previous_port = m.read(PORT_NUMBER)
		pair.write(INPUT, record)
		pair.call("transfer_status", INPUT, (len(record), 1, 0x10000, 0xffffffff)[i % 4])
		require(m.string(ADDRESS) == b".".join(str(v).encode() for v in address))
		require(m.read(STATE, 1) == {10: 14, 14: 20}.get(state, 0))
		require(m.read(MODE) == mode and m.read(SERVER, 1) == server)
		require(m.read(PORT_NUMBER) == (port if server else previous_port))
		for a, data, update in ((NETWORK, name, len(name) < 32), (KEY, key, len(name) < 32 and len(key) < 64),
				(HOST, host, server and len(host) < 96), (DEVICE, device, len(device) == 20),
				(VERSION, version, len(version) < 20)):
			n = len(before[a])
			require(stored(m, a, n) == (data.ljust(n, b"\0") if update else before[a]))


def acknowledge(pair):
	for network_flag, host_flag, change, server in product((0, 1, 2), (0, 1, 0xffffffff), range(9), (0x10, 0xff)):
		mode = 4 if change == 1 else 3
		name = b"other" if change in (2, 7) else b"test"
		key = b"sample" if change == 3 else b"key"
		host_mode = 2 if change == 4 else (1 if server == 0x10 else 255)
		host = b"other.local" if change in (5, 7) else b"test.local"
		port = 1234 if change == 6 else 8080+(65536 if change == 8 else 0)
		pair.write(UI+0x112, name+b"\0")
		pair.write(UI+0x132, key+b"\0")
		pair.write(UI+0x172, bytes([mode, host_mode])+host+b"\0")
		pair.write(UI+0x1d4, port)
		pair.write(PENDING, network_flag)
		pair.write(SERVER_PENDING, host_flag)
		pair.write(USED, 5)
		pair.write(FRAME, b"\x99"*256)
		record = status(server=server)
		pair.write(INPUT, record)
		pair.call("transfer_status", INPUT, len(record))
		expected = b""
		if network_flag == 1:
			if change in (1, 2, 3, 7):
				expected += frame(0, bytes([mode])+field(name)+field(key))
			else:
				network_flag = 0
		if host_flag == 1:
			if change in (4, 5, 6, 7, 8):
				expected += frame(4, bytes([10 if host_mode == 1 else 5])+field(host)+(port & 65535).to_bytes(2, "little"))
			else:
				host_flag = 0
		m = pair.original
		require(m.read(PENDING) == network_flag and m.read(SERVER_PENDING) == host_flag)
		require(sent(m) == expected and m.read(USED) == (0 if expected else 5))


def verify(pair):
	rng = Random(0x2aebc)
	pair.reset(rng.randbytes(65536))
	serial_ready(pair)
	unpack(pair, rng)
	acknowledge(pair)
