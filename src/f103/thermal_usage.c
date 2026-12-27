#include "thermal_usage.h"
#include "interrupts.h"
#include "numbers.h"
#include "report.h"
#include "settings.h"
#include "state.h"

#define USAGE_FLAGS Q5_U8(Q5_MOTION + 0x10e)
#define START_TIME Q5_U32(Q5_MOTION + 0x1cc)
#define FILAMENT_MM Q5_F32(Q5_MOTION + 0x1d0)

enum { TIME_OFFSET = 0x7d, LENGTH_OFFSET = 0x81, USAGE_SAVED = 4 };

struct __attribute__((packed)) Usage {
	uint32_t seconds;
	float meters;
};

static const volatile struct Usage *const usage = (const volatile struct Usage *)(Q5_MIRROR + TIME_OFFSET);

static uint32_t elapsed_seconds(void) {
	uint32_t now = q5_millis();
	return (now - START_TIME) / 1000;
}

static float total_length(float saved, float current) {
	double meters = q5_float_to_double(current) * 0.001;
	return q5_double_to_float(q5_double_add(q5_float_to_double(saved), meters));
}

// 0x10ffc. Add time since the last start if a hotend is still targeted.
void q5_report_print_usage(void) {
	float meters = total_length(usage->meters, FILAMENT_MM);
	q5_report_prefix("Printed filament:", meters, 2);
	q5_print_text("m ");
	int active = 0;
	for (int i = 0; i < (int8_t)Q5_U8(Q5_CONFIG + 0x74); ++i) {
		uintptr_t heater = Q5_U32(Q5_HEATERS + 4*i);
		if (Q5_F32(heater + 12) > 15)
			active = 1;
	}
	uint32_t elapsed = active ? elapsed_seconds() : 0;
	int32_t seconds = (int32_t)(usage->seconds + elapsed);
	q5_label_int("Printing time:", seconds / 86400);
	q5_label_int(" days ", seconds % 86400 / 3600);
	q5_label_int(" hours ", seconds % 3600 / 60);
	q5_output(" min");
}

// 0x366ae. The last hotend stopped. Save time and length once.
// The following report still adds the current length to the new total.
void q5_store_print_usage(void) {
	if (FILAMENT_MM == 0 || (USAGE_FLAGS & USAGE_SAVED))
		return;
	uint32_t elapsed = elapsed_seconds();
	q5_nv_int32(TIME_OFFSET, (int32_t)(usage->seconds + elapsed));
	q5_nv_float(LENGTH_OFFSET, total_length(usage->meters, FILAMENT_MM));
	USAGE_FLAGS |= USAGE_SAVED;
	START_TIME = q5_millis();
	q5_refresh_checksum();
	q5_report_print_usage();
}
