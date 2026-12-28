// Test-only description of the requests for the extra index, not a GPIO driver.
// The addresses are output data. No access is made through any of them.
#include <stdint.h>

enum Operation { CLOCK, OUTPUT, INPUT };
typedef struct {
	uint32_t address;
	uint32_t word;
	uint32_t result;
} PinTrace;

void openq5_missing_pin_trace(unsigned operation, unsigned value, uint32_t reply, PinTrace *trace);

void openq5_missing_pin_trace(unsigned operation, unsigned value, uint32_t reply, PinTrace *trace) {
	// The first two words at 0x6fedc are zero. The third is not a valid
	// per-port enable. It comes from bytes after the last real entry.
	const uint32_t port = 0;
	const uint32_t mask = 0;
	if (operation == CLOCK) {
		trace->address = 0x40021018;
		trace->word = reply | 0x20202020u;
		// With mask zero neither half of the GPIO bank is selected.
	} else if (operation == OUTPUT) {
		trace->address = port + (value == 1 ? 0x10 : 0x14);
		trace->word = mask;
	} else if (operation == INPUT) {
		trace->address = port + 8;
		trace->word = reply;
		// Conditional on a completed read.
		trace->result = (reply & mask) != 0;
	}
}
