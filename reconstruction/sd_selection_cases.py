"""Two equal-length, valid test jobs on separate cluster chains."""
from sd_board_swap import card
from sd_files import link
from sd_names import short_entry

OTHER = b"1:/SECOND.GCO"
JOBS = (b"M106 S45\n;".ljust(511, b".")+b"\nM106 S75\nM114\n",
	b"M106 S48\n;".ljust(511, b".")+b"\nM106 S67\nM114\n")


def media(clusters):
	first, second = JOBS
	vol = card(first, clusters=clusters)
	root = bytearray(vol.blocks[vol.root])
	root[64:96] = short_entry(b"SECOND  GCO", 8, len(second))
	vol.blocks[vol.root] = bytes(root)
	fat = bytearray(vol.blocks[vol.first])
	link(fat, vol.fat, 8, 9)
	link(fat, vol.fat, 9, 0xfffffff)
	vol.blocks[vol.first] = vol.blocks[vol.first+vol.width] = bytes(fat)
	vol.blocks[vol.data+6] = second[:512]
	vol.blocks[vol.data+7] = second[512:].ljust(512, b"\0")
	return vol
