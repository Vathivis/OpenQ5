#include "thermal_report.h"
#include "thermal_channels.h"
#include "interrupts.h"
#include "numbers.h"
#include "report.h"
#include "report_io.h"
#include "state.h"

#define TOOLS ((int8_t)Q5_U8(Q5_CONFIG + 0x74))
#define ACTIVE Q5_U32(Q5_HEATERS + 0x24)

static void raw_reading(int channel, uintptr_t heater) {
	q5_label_int(" RAW", channel);
	q5_label_int(":", 4092 - (int16_t)Q5_U16(heater + 4));
}

// 0x10cf8. Include the active tool first, then the optional bed and
// power levels. During autotune the primary duty follows its channel.
void q5_report_temperature(int raw) {
	q5_watchdog_reload();
	if (TOOLS < 1)
		return;
	float current = Q5_F32(ACTIVE + 0x38);
	uint8_t bed_type = Q5_U8(Q5_CONFIG + 7);
	q5_report_prefix("T:", current, 2);
	q5_report_prefix(" /", Q5_F32(ACTIVE + 0x3c), 0);
	if (bed_type && (Q5_U8(Q5_CONFIG + 0x75) == 1)) {
		q5_report_prefix(" B:", q5_bed_temperature(), 2);
		q5_report_prefix(" /", Q5_F32(Q5_BED + 12), 0);
		if (raw)
			raw_reading(TOOLS, Q5_BED);
		q5_label_int(" B@:", Q5_U8(Q5_DUTY + Q5_U8(Q5_BED)));
	}
	uint8_t channel = Q5_U8(Q5_HEATERS + 0x21);
	if (channel == 255)
		channel = Q5_U8(ACTIVE);
	q5_label_int(" @:", Q5_U8(Q5_DUTY + channel));
	if (TOOLS >= 2) {
		for (int i = 0; i < TOOLS; ++i) {
			uintptr_t heater = Q5_EXTRUDERS + Q5_EXTRUDER_BYTES*i + 0x30;
			q5_label_int(" T", i);
			q5_report_prefix(":", Q5_F32(heater + 8), 2);
			q5_report_prefix(" /", Q5_F32(heater + 12), 0);
			q5_label_int(" @", i);
			q5_label_int(":", Q5_U8(Q5_DUTY + Q5_U8(heater)));
			if (raw)
				raw_reading(i, heater);
		}
	} else if (TOOLS == 1 && raw) {
		raw_reading(0, Q5_EXTRUDERS + 0x30);
	}
	q5_newline();
}

void q5_periodic_temperature_report(void) {
	q5_report_temperature(0);
}

// 0x30d9a. Report the latched fault and the current sensor status
// independently. The repeated tool count read also exists in stock.
int q5_report_heater_error(void) {
	if (!(Q5_MOTION_FLAGS & 4))
		return 0;
	for (unsigned i = 0; i < Q5_U8(Q5_DERIVED + 0x34); ++i) {
		if ((int)i == TOOLS)
			q5_print_text("heated bed");
		else if ((int)i != TOOLS)
			q5_print_text("Other:");
		else if (Q5_U8(Q5_CONFIG + 0x75) == 1)
			q5_label_int("extruder ", i);
		uintptr_t heater = Q5_U32(Q5_HEATERS + 4*i);
		int32_t degrees = q5_float_to_int(Q5_F32(heater + 8));
		q5_print_text(degrees < -10 || degrees > 300 ? ": temp sensor defect" : ": working");
		if (Q5_U8(heater + 0x48) & 8)
			q5_print_text(" marked defect");
		if (Q5_U8(heater + 0x48) & 16)
			q5_print_text(" marked decoupled");
		q5_newline();
	}
	q5_error_line("Printer set into dry run mode until restart!");
	return 1;
}
