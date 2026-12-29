#ifndef OPENQ5_SIMULATED_STOP_H
#define OPENQ5_SIMULATED_STOP_H

#include <stdint.h>

// State for the stop experiment only. The test stack grows down from
// 0x2000f690. Reserve the last 128 bytes of simulated SRAM above it.
typedef struct {
	volatile uint8_t stopped, handled, length, comment;
	uint8_t line[96];
	volatile uint8_t samples_ready, samples_changed;
	volatile uint8_t sensor_fault;
	uint16_t minimum[2], maximum;
} OpenQ5Stop;
_Static_assert(sizeof(OpenQ5Stop) <= 128, "Stop state exceeds emulator reservation");
#define OPENQ5_STOP ((OpenQ5Stop *)0x2000ff80)

static inline int openq5_stopped(void) {
	return OPENQ5_STOP->stopped;
}

void openq5_stop_init(void);
void openq5_prepare_sample_limits(void);
void openq5_check_power(void);
void openq5_drop_heater_outputs(void);
void openq5_stop_input(uint8_t value);
void openq5_request_stop(void);
void openq5_finish_stop(void);

#endif
