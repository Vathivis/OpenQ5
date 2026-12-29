"""M110 and split input while the service discards a refused upload."""
from collections import Counter

from machine import require
from sd_board_open_attempt import begin, check_attempt
from sd_board_reject_split import sequence
from sd_board_swap import ORIGINAL, card
from sd_provider_drain import boot
from sd_provider_open_attempt import RECORD_ERROR, REQUEST_ERROR


def verify(sections, entries):
	total = Counter()
	for index, k in enumerate((1000, 5000, 90000)):
		for draining in (False, True):
			v = card(ORIGINAL, clusters=k)
			b = boot(sections, entries, v)
			mark = begin([b], index)
			before = b.visits.copy()
			total.update(sequence([b], draining, REQUEST_ERROR, RECORD_ERROR))
			check_attempt(b, mark, index)
			for name in ("q5_file_close", "q5_file_write", "q5_file_sync", "q5_fat_sync"):
				require(b.visits[name] == before[name])
			require(not b.played and b.visits["q5_file_open"] == before["q5_file_open"]+1)
			b.check()
			total.update(faults=1, sdio=len(b.served))
	return dict(total)
