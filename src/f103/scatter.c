#include "scatter.h"
#include "initial_state.h"
#include "startup.h"
#include "termination.h"

// 0x223aa. Size is a multiple of four. Bit zero selects a base-relative start.
const uint32_t *q5_clear_regions(const uint32_t *record, uintptr_t base) {
	while (*record) {
		uint32_t size = *record++;
		uintptr_t address = *record++;
		if (address & 1)
			address += base - 1;
		for (uint32_t i = 0; i < size; i += 4)
			*(uint32_t *)(address + i) = 0;
	}
	return record + 1;
}

// 0x72484. A valid input table provides at least one more byte.
unsigned q5_initial_byte(Q5Scatter *input) {
	while (input->cursor == input->limit) {
		const uint32_t *range = input->next;
		input->cursor = (uintptr_t)range + range[0];
		input->limit = input->cursor + range[1];
		input->next += 2;
	}
	return *(const uint8_t *)input->cursor++;
}

// 0x724a6. Skip empty destinations. Exhaustion is a fatal startup error.
void q5_initial_store(Q5Scatter *output, unsigned value, uintptr_t base) {
	while (output->cursor == output->limit) {
		if (output->next == output->end)
			q5_startup_error();
		const uint32_t *range = output->next;
		output->cursor = range[0] + (output->relative ? base : 0);
		output->limit = output->cursor + range[1];
		output->next += 2;
	}
	*(uint8_t *)output->cursor++ = (uint8_t)value;
}

// A match can begin in a previous destination and extend into bytes being
// written. The original search uses the addresses in the table as stored.
static void copy_match(Q5Scatter *output, unsigned distance, unsigned length, uintptr_t base) {
	const uint32_t *next = output->next;
	uintptr_t read = output->cursor;
	uintptr_t end = output->limit;
	while (read - next[-2] < distance) {
		distance -= read - next[-2];
		next -= 2;
		read = end = next[-2] + next[-1];
	}
	read -= distance;
	while (length--) {
		while (read == end) {
			read = next[0];
			end = read + next[1];
			next += 2;
		}
		q5_initial_store(output, *(const uint8_t *)read++, base);
	}
}

// 0x724e6. Expand the compiler's RAM initialization records. The two counts
// give the number of descriptor words. The low bit of the second is a flag.
const uint32_t *q5_expand_regions(const uint32_t *record, uintptr_t base) {
	const uint32_t *sources = record + 2;
	const uint32_t *destinations = sources + (record[0] & ~1u);
	const uint32_t *end = destinations + (record[1] & ~1u);
	Q5Scatter input = {sources, destinations, 0, 0, 0};
	Q5Scatter output = {destinations, end, 0, 0, record[1] & 1};
	while (output.next != end || output.cursor != output.limit) {
		unsigned code = q5_initial_byte(&input);
		unsigned literals = code & 3;
		if (!literals)
			literals = 3 + q5_initial_byte(&input);
		unsigned match = code >> 4;
		if (match == 15)
			match += q5_initial_byte(&input);
		while (--literals)
			q5_initial_store(&output, q5_initial_byte(&input), base);
		if (match) {
			unsigned low = q5_initial_byte(&input);
			unsigned high = (code >> 2) & 3;
			if (high == 3)
				high = q5_initial_byte(&input);
			copy_match(&output, low + (high << 8), match + 2, base);
		}
	}
	return end;
}

// 0x72ef0. The independent program uses the reconstructed initial values.
// The comparison can also exercise the original compressed input format.
void q5_load_runtime(const uint8_t *initial_data) {
	const uint32_t clear[] = {0xa5d4, 0x200028b8, 0};
	q5_clear_regions(clear, 0);
	if (initial_data) {
		uint32_t init[] = {2, 2, 0, 0x216, 0x20000000, 0x28b6};
		init[2] = (uintptr_t)initial_data - (uintptr_t)&init[2];
		q5_expand_regions(init, 0);
	} else {
		initial_globals();
	}
	// The last record is the constructor list handler at file offset
	// 0x72f8c. The following address is a cursor only, never read here.
	q5_startup_constructors((const uint32_t *)(0x08007000 + 0x72f90));
}
