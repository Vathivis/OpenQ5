#include "thermal_channels.h"
#include "single_runtime.h"
#include "state.h"

#define TOOLS ((int8_t)Q5_U8(Q5_CONFIG + 0x74))
#define BED_FLAG Q5_U8(Q5_CONFIG + 0x75)
#define ADC_FIELD(i, field) Q5_U8(Q5_DERIVED + 0x15 + 3*(i) + (field))
#define ADC_SEQUENCE(i) Q5_U8(0x2000cdcc + (i))

static uint8_t tool_inputs(void) {
	uint8_t count = 0;
	for (unsigned i = 0; i < 6; ++i)
		count += ADC_FIELD(i, 0);
	return count;
}

// 0x2ebf8. Each channel has an enable byte, sample index and input pin.
// Only the first two tool records and the bed are updated here.
void q5_assign_adc_channels(void) {
	for (int i = 0; i < 2; ++i) {
		int enabled = TOOLS > i && Q5_U8(Q5_CONFIG + 5 + i) <= 100;
		ADC_FIELD(i, 0) = enabled;
		ADC_FIELD(i, 1) = enabled ? (i ? ADC_FIELD(0, 0) : 0) : i + 1;
		if (enabled)
			ADC_FIELD(i, 2) = i + 1;
	}
	int bed = BED_FLAG && Q5_U8(Q5_CONFIG + 7) <= 100;
	ADC_FIELD(6, 0) = bed;
	ADC_FIELD(6, 1) = bed ? ADC_FIELD(0, 0) + ADC_FIELD(1, 0) : 0;
	if (bed)
		ADC_FIELD(6, 2) = 0;
	Q5_U8(Q5_DERIVED + 0x2b) = 0;
	Q5_U8(Q5_DERIVED + 0x2d) = 0;
	unsigned count = tool_inputs();
	count += ADC_FIELD(6, 0);
	count += Q5_U8(Q5_DERIVED + 0x2b);
	count += Q5_U8(Q5_DERIVED + 0x2d);
	Q5_U8(Q5_DERIVED + 0x14) = count;

	// Stock copies the first N slots in reverse order, even with holes.
	unsigned tools = tool_inputs();
	if (tools <= 6)
		for (unsigned i = tools; i > 0; --i)
			ADC_SEQUENCE(i-1) = ADC_FIELD(i-1, 2);
	if (BED_FLAG && Q5_U8(Q5_CONFIG + 7) <= 100)
		ADC_SEQUENCE(tools) = ADC_FIELD(6, 2);
}

static void reset_readings(uintptr_t heater) {
	Q5_U16(heater + 4) = 0;
	for (unsigned offset = 8; offset <= 0x14; offset += 4)
		Q5_U32(heater + offset) = 0;
}

static void reset_history(uintptr_t heater) {
	Q5_U32(heater + 0x2c) = 0;
	Q5_U32(heater + 0x30) = 0;
	Q5_U8(heater + 0x34) = 0;
	for (unsigned i = 0; i < 4; ++i)
		Q5_U32(heater + 0x38 + 4*i) = 0;
	Q5_U8(heater + 0x48) = 0;
	Q5_U32(heater + 0x4c) = 0;
	Q5_U32(heater + 0x50) = 0;
}

static void init_tool(unsigned i) {
	uintptr_t tool = Q5_EXTRUDERS + Q5_EXTRUDER_BYTES*i;
	Q5_U8(tool) = i;
	for (unsigned axis = 0; axis < 3; ++axis)
		Q5_U32(tool + 4 + 4*axis) = Q5_U32(Q5_CONFIG + 0x140 + 12*i + 4*axis);
	Q5_U32(tool + 0x10) = Q5_U32(Q5_CONFIG + 0x18 + 4*i);
	Q5_U8(tool + 0x14) = i ? 255 : 29;
	Q5_U8(tool + 0x15) = Q5_U8(Q5_CONFIG + 0xfc + i);
	Q5_U32(tool + 0x18) = Q5_U32(Q5_CONFIG + 0x2c + 4*i);
	Q5_U32(tool + 0x1c) = Q5_U32(Q5_CONFIG + 0x40 + 4*i);
	Q5_F32(tool + 0x20) = i ? 40 : 20;
	Q5_U32(tool + 0x24) = 0;
	Q5_U16(tool + 0x28) = 1;
	Q5_U16(tool + 0x2a) = 150;
	Q5_U16(tool + 0x2c) = 0;

	uintptr_t heater = tool + 0x30;
	Q5_U8(heater) = i;
	Q5_U8(heater + 1) = Q5_U8(Q5_CONFIG + 5 + i);
	Q5_U8(heater + 2) = ADC_FIELD(i, 1);
	Q5_U8(heater + 3) = Q5_U8(Q5_CONFIG + 0x10d + i);
	reset_readings(heater);
	Q5_U8(heater + 0x18) = Q5_U8(Q5_CONFIG + (i ? 0x10f : 0xfe));
	Q5_U8(heater + 0x19) = Q5_U8(Q5_CONFIG + (i ? 0x110 : 0xff));
	for (unsigned gain = 0; gain < 3; ++gain)
		Q5_U32(heater + 0x1c + 4*gain) = Q5_U32(Q5_CONFIG + 0x100 + 20*i + 4*gain);
	Q5_U8(heater + 0x28) = Q5_U8(Q5_CONFIG + 0x10c + 20*i);
	reset_history(heater);
	Q5_U32(heater + 0x54) = 60000;

	// Both default tool scripts point to the same empty string in stock.
	Q5_U32(tool + 0x88) = Q5_EMPTY_TOOL_SCRIPT;
	Q5_U32(tool + 0x8c) = Q5_EMPTY_TOOL_SCRIPT;
	Q5_U8(tool + 0x90) = 255;
	Q5_U8(tool + 0x91) = 0;
	Q5_U32(tool + 0x94) = 0;
	Q5_U8(tool + 0x98) = 0;
}

static void init_bed(void) {
	Q5_U8(Q5_BED) = TOOLS;
	Q5_U8(Q5_BED + 1) = Q5_U8(Q5_CONFIG + 7);
	Q5_U8(Q5_BED + 2) = ADC_FIELD(6, 1);
	Q5_U8(Q5_BED + 0x19) = 80;
	Q5_U8(Q5_BED + 3) = 0;
	reset_readings(Q5_BED);
	Q5_U8(Q5_BED + 0x18) = 255;
	Q5_F32(Q5_BED + 0x1c) = 196;
	Q5_U8(Q5_BED + 0x28) = 255;
	Q5_F32(Q5_BED + 0x20) = 33.02f;
	reset_history(Q5_BED);
	Q5_F32(Q5_BED + 0x24) = 290;
	Q5_U32(Q5_BED + 0x54) = 600000;
}

// 0x3103c. The table supports six tools. The initializer supports two.
void q5_init_heater_channels(void) {
	int count = TOOLS;
	if (count == 2)
		init_tool(1);
	if (count == 1 || count == 2)
		init_tool(0);
	if (BED_FLAG == 1)
		init_bed();
	count = TOOLS;
	if (count <= 6)
		for (int i = count - 1; i >= 0; --i)
			Q5_U32(Q5_HEATERS + 4*i) = Q5_EXTRUDERS + Q5_EXTRUDER_BYTES*i + 0x30;
	if (BED_FLAG == 1)
		Q5_U32(Q5_HEATERS + 4*TOOLS) = Q5_BED;
}

// 0x2ffb4. The table can point to a different controller than Q5_BED.
float q5_bed_temperature(void) {
	if (BED_FLAG != 1)
		return -1;
	return Q5_F32(Q5_U32(Q5_HEATERS + 4*TOOLS) + 8);
}

void q5_clear_heater_errors(void) {
	for (unsigned i = 0; i < Q5_U8(Q5_DERIVED + 0x34); ++i) {
		uintptr_t heater = Q5_U32(Q5_HEATERS + 4*i);
		Q5_U8(heater + 0x48) &= 0xe6;
	}
}

// 0x2f946. Keep both limits unchanged for non-PID control and zero gain.
void q5_heater_integral_limits(uintptr_t heater) {
	if (Q5_U8(heater + 3) == 1) {
		float gain = Q5_F32(heater + 0x20);
		if (gain != 0) {
			// Stock division preserves signaling NaNs and overflows one exponent earlier.
			Q5_F32(heater + 0x2c) = q5_float_divide(Q5_U8(heater + 0x18)*10.0f, gain);
			Q5_F32(heater + 0x30) = q5_float_divide(Q5_U8(heater + 0x19)*10.0f, Q5_F32(heater + 0x20));
		}
	}
}
