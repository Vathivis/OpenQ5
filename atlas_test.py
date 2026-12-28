# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "capstone==5.0.6", "unicorn==2.1.4"]
# ///
"""Check the index and execute the original G/M selectors without executing handlers."""
from collections import defaultdict
from pathlib import Path
import sys
import unittest

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB, CS_MODE_MCLASS
import unicorn as un
from unicorn import arm_const as reg
from atlas import SELECTORS, analyze, commands, query, source, stock, table, trace

class Analysis(unittest.TestCase):
	def test_decode_guards(self):
		md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
		# A predicated return must leave its alternate path reachable.
		roots = defaultdict(set, {0: {'example'}})
		sizes, flow, _, _ = trace(md, bytes.fromhex('08bf 7047 7047'), 0, roots)
		self.assertEqual(set(sizes), {0, 2, 4})
		self.assertIn(('next', 4), flow[2])
		self.assertEqual(flow[4], [('return', None)])
		# A missing or mismatched bounds check cannot establish a table size.
		guard = [('cmp', 'r0, #1'), ('bhi', '#0x20')]
		self.assertFalse(table(bytes(6), 0, 'tbb', '[pc, r0]', []))
		self.assertFalse(table(bytes(6), 0, 'tbb', '[pc, r1]', guard))
		self.assertFalse(table(bytes(6), 0, 'tbh', '[pc, r0, lsl #1]', guard))
		self.assertEqual(table(bytes(4)+b'\1\2', 0, 'tbb', '[pc, r0]', guard), [6, 8])
		frame = [guard[0], ('it', 'hi'), ('b', '#0x20'), ('push', '{lr}'), ('sub', 'sp, #4')]
		self.assertEqual(table(bytes(4)+b'\1\2', 0, 'tbb', '[pc, r0]', frame), [6, 8])
		for slot, change in [(1, ('it', 'lo')), (3, ('mov', 'r0, r1')), (4, ('sub', 'r0, #4'))]:
			modified = frame.copy()
			modified[slot] = change
			self.assertFalse(table(bytes(6), 0, 'tbb', '[pc, r0]', modified))
		with self.assertRaises(ValueError):
			commands(md, bytes.fromhex('7047'), 0, 'G')

	def test_images(self):
		for info in source:
			board = info[3]
			with self.subTest(board=board):
				raw = stock(directory, info)
				report = analyze(raw, board)
				self.assertEqual(report['sha256'], info[1])
				self.check_graph(report)
				self.check_selectors(raw, report)

	def check_graph(self, report):
		f103 = report['board'] == 'F103'
		blocks = {b['start']: b for b in report['blocks']}
		functions = {f['entry']: f for f in report['functions']}
		names = {f['name']: f for f in functions.values() if f['name']}
		self.assertEqual(names['reset_handler']['entry'], report['vectors'][0])
		self.assertEqual(len(report['commands']), 105)
		self.assertEqual(report['commands']['G33'], 0x11c42 if f103 else 0x148bc)
		self.assertEqual(report['commands']['M323'], 0x145c4 if f103 else 0x165f6)
		self.assertEqual(set(blocks), {s for f in functions.values() for s in f['blocks']})
		self.assertTrue(all(f['entry'] in f['blocks'] for f in functions.values()))
		self.assertEqual(sum(report['coverage'].values()), report['size'])
		self.assertEqual(len(report['ram']),len(set(field['name'] for field in report['ram'])))
		for field in report['ram']:
			addr = field['address']
			self.assertTrue(0x20000000<=addr<report['initial_sp'])
			self.assertEqual(list(query(report,hex(addr))),list(query(report,field['name'])))
			self.assertEqual(len(list(query(report,field['name']))),field['direct_loads']+2)
		if f103:
			self.assertEqual(blocks[0x73118]['edges'], [('call', 0x73038)])
			self.assertEqual(blocks[0x73118]['end'], 0x73124)
			self.assertFalse(any(0x73124 <= pc < 0x73150 for pc in blocks))
			self.assertEqual(blocks[0x72658]['edges'], [('trap', None), ('next', 0x7265e)])
			self.assertEqual(blocks[0x7265e]['edges'], [('branch', 0x72658)])
			parts = {f['entry']: f for f in report['fragments']}
			self.assertEqual(set(parts), {0x8004, 0x8084, 0x9538})
			self.assertFalse(set(parts) & set(functions))
			self.assertEqual(report['coverage']['fragment'], 5332)
			self.assertEqual(len(report['fragment_blocks']), 390)
			self.assertEqual(set(b['start'] for b in report['fragment_blocks']),
				{p for part in parts.values() for p in part['blocks']})
			self.assertEqual({pc for pc, _ in parts[0x8084]['exits']},
				{0x94c6, 0x94d0, 0x94f6, 0x950e, 0x9520, 0x952a, 0x9534})
			self.assertIn('0x9538 config_finish_file', '\n'.join(query(report, 'fat_rename')))
			self.assertIn('0x9534 external branch', '\n'.join(query(report, 'config_line_tail')))
			menus = next(targets for pc, op, targets in report['tables'] if pc == 0x2db7c and op == 'tbb')
			self.assertEqual((len(menus), len(set(menus)), menus.count(0x2dc48)), (34, 29, 6))
			self.assertTrue(set(menus) <= set(names['menu_clear']['blocks']))
			self.assertIn('0x349ec','\n'.join(query(report,'remaining_probe_steps')))
			self.assertIn('stepper_timer','\n'.join(query(report,'tim2_irq')))
		self.assertNotIn('conflict', report['coverage'])
		end = 0
		for start, stop, _ in report['ranges']:
			self.assertEqual(start, end)
			end = stop
		self.assertEqual(end, report['size'])
		end = 0
		for b in blocks.values():
			self.assertGreaterEqual(b['start'], end)
			end = b['end']
			for kind, dest in b['edges']:
				if dest is not None and dest not in blocks:
					self.assertTrue(f103 and kind == 'call' and 0x130 <= dest < 0x8000)
		for parent, children in [('dispatch_command', ['dispatch_g', 'dispatch_m']),
			('dispatch_g', ['survey_entry', 'mesh_edit', 'mesh_list', 'mesh_reset', 'g32_level']),
			('survey_entry', ['survey']), ('survey', ['probe_start', 'probe_measure', 'probe_end'])]:
			self.assertTrue({names[k]['entry'] for k in children} <= {t for _, t, _ in names[parent]['calls']})
		self.assertIn((report['commands']['M115'], 0x147c4 if f103 else 0x16980),
			{(site, slot) for site, slot, _ in report['literals']})
		self.assertTrue(any(len(targets) == 81 for _, op, targets in report['tables'] if op == 'tbh'))
		survey = '\n'.join(query(report, 'G33'))
		for name in ['mesh_list', 'mesh_reset', 'mesh_edit', 'survey_entry']:
			self.assertIn(name, survey)
		self.assertNotIn('g32_level', survey)
		self.assertIn('dispatch_g', '\n'.join(query(report, 'survey_entry')))
		self.assertIn('literal', '\n'.join(query(report, '0x147c4' if f103 else '0x16980')))
		with self.assertRaises(ValueError):
			list(query(report, 'M9999'))

	def check_selectors(self, raw, report):
		board, origin = report['board'], report['base']
		cpu = un.Uc(un.UC_ARCH_ARM, un.UC_MODE_THUMB | un.UC_MODE_MCLASS)
		cpu.mem_map(origin, (len(raw)+4095) & ~4095)
		start = 0x8000 if board == 'F103' else 0
		cpu.mem_write(origin+start, raw[start:])
		# Stop at the first instruction after the comparison chain. No command runs.
		stop = lambda cpu, pc, size, data: cpu.emu_stop()
		ends = (0x11478, 0x12cb8) if board == 'F103' else (0x142c8, 0x15614)
		for key, start, end in zip('GM', SELECTORS[board], ends):
			hook = cpu.hook_add(un.UC_HOOK_CODE, stop, None, origin+end, origin+len(raw)-1)
			for value in [*range(1001), 65535]:
				cpu.reg_write(reg.UC_ARM_REG_R0, value)
				cpu.emu_start((origin+start)|1, origin+len(raw), count=256)
				expected = report['commands'].get(key+str(value), report['defaults'][key])
				self.assertEqual(cpu.reg_read(reg.UC_ARM_REG_PC)-origin, expected, (board, key, value))
			cpu.hook_del(hook)

if __name__ == '__main__':
	directory = Path(sys.argv.pop(1))
	unittest.main()
