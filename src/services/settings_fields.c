// Input mapping for the OpenQ5 emulator. Test both sides of each mapping
// independently of this table. It describes live values, not an EEPROM
// layout or the conversion rules of the missing portion of the reader.
#include "settings_reader.h"
#include "display_menu.h"
#include "numbers.h"
#include "numeric_input.h"
#include "state.h"

enum Format { BYTE, SIGNED_BYTE, WORD, FLOAT };

typedef struct {
	const char *key;
	uint16_t offset;
	uint8_t format;
} Setting;

static const Setting settings[] = {
	{"cfg_have_ups_device", 0x093, BYTE},
	{"cfg_print_over_auto_close", 0x09f, BYTE},
	// Controls the menu item, independently of Wi-Fi startup.
	{"cfg_enble_wifi", 0x219, BYTE},
	// Temperatures, filament changes and controllers.
	{"NUM_EXTRUDER", 0x290, BYTE},
	{"HAVE_HEATED_BED", 0x291, BYTE},
	{"EXT0_TEMPSENSOR_TYPE", 0x221, BYTE},
	{"EXT1_TEMPSENSOR_TYPE", 0x222, BYTE},
	{"HEATED_BED_SENSOR_TYPE", 0x223, BYTE},
	{"MIN_EXTRUDER_TEMP", 0x27c, FLOAT},
	{"MAX_EXTRUDER_TEMP", 0x280, FLOAT},
	{"MAX_HEATED_BED_TEMP", 0x284, FLOAT},
	{"cfg_ui_set_maxtemp", 0x288, FLOAT},
	{"cfg_ui_set_heated_bed_temp", 0x28c, FLOAT},
	{"cfg_filament_load_length", 0x0a8, WORD},
	{"cfg_filament_load_speed", 0x0a0, WORD},
	{"cfg_filament_load_limit_temperature", 0x0b0, WORD},
	{"cfg_filament_unload_length", 0x0ac, WORD},
	{"cfg_filament_unload_speed", 0x0a4, WORD},
	{"cfg_filament_unload_limit_temperature", 0x0b4, WORD},
	{"EXT0_HEAT_MANAGER", 0x329, BYTE},
	{"EXT0_PID_P", 0x31c, FLOAT},
	{"EXT0_PID_I", 0x320, FLOAT},
	{"EXT0_PID_D", 0x324, FLOAT},
	{"EXT1_HEAT_MANAGER", 0x32a, BYTE},
	{"EXT1_PID_P", 0x330, FLOAT},
	{"EXT1_PID_I", 0x334, FLOAT},
	{"EXT1_PID_D", 0x338, FLOAT},
	// Only the Q5 profile supplies these four key names.
	{"EXT0_PID_INTEGRAL_DRIVE_MAX", 0x31a, BYTE},
	{"EXT0_PID_INTEGRAL_DRIVE_MIN", 0x31b, BYTE},
	{"EXT1_PID_INTEGRAL_DRIVE_MAX", 0x32b, BYTE},
	{"EXT1_PID_INTEGRAL_DRIVE_MIN", 0x32c, BYTE},
	// Geometry, motor limits, travel and tools.
	{"DRIVE_SYSTEM", 0x220, BYTE},
	{"XAXIS_STEPS_PER_MM", 0x228, FLOAT},
	{"YAXIS_STEPS_PER_MM", 0x22c, FLOAT},
	{"ZAXIS_STEPS_PER_MM", 0x230, FLOAT},
	{"MAX_FEEDRATE_X", 0x23c, FLOAT},
	{"MAX_FEEDRATE_Y", 0x240, FLOAT},
	{"MAX_FEEDRATE_Z", 0x244, FLOAT},
	{"MAX_ACCELERATION_UNITS_PER_SQ_SECOND_X", 0x250, FLOAT},
	{"MAX_ACCELERATION_UNITS_PER_SQ_SECOND_Y", 0x254, FLOAT},
	{"MAX_ACCELERATION_UNITS_PER_SQ_SECOND_Z", 0x258, FLOAT},
	{"MAX_TRAVEL_ACCELERATION_UNITS_PER_SQ_SECOND_X", 0x264, FLOAT},
	{"MAX_TRAVEL_ACCELERATION_UNITS_PER_SQ_SECOND_Y", 0x268, FLOAT},
	{"MAX_TRAVEL_ACCELERATION_UNITS_PER_SQ_SECOND_Z", 0x26c, FLOAT},
	{"HOMING_FEEDRATE_X", 0x270, FLOAT},
	{"HOMING_FEEDRATE_Y", 0x274, FLOAT},
	{"HOMING_FEEDRATE_Z", 0x278, FLOAT},
	{"X_MAX_LENGTH", 0x29c, FLOAT},
	{"X_MIN_POS", 0x2a8, FLOAT},
	{"Y_MAX_LENGTH", 0x2a0, FLOAT},
	{"Y_MIN_POS", 0x2ac, FLOAT},
	{"Z_MAX_LENGTH", 0x2a4, FLOAT},
	{"Z_MIN_POS", 0x2b0, FLOAT},
	{"EXT0_STEPS_PER_MM", 0x234, FLOAT},
	{"MAX_FEEDRATE_EXT0", 0x248, FLOAT},
	{"MAX_ACCELERATION_EXT0", 0x25c, FLOAT},
	{"EXT1_STEPS_PER_MM", 0x238, FLOAT},
	{"MAX_FEEDRATE_EXT1", 0x24c, FLOAT},
	{"MAX_ACCELERATION_EXT1", 0x260, FLOAT},
	// Delta geometry and probe locations. Polarity and G33 radius use the recovered tail.
	{"DELTA_MAX_RADIUS", 0x2c8, FLOAT},
	{"PRINTER_RADIUS", 0x2cc, FLOAT},
	{"DELTA_DIAGONAL_ROD", 0x2d0, FLOAT},
	{"DELTA_FLOOR_SAFETY_MARGIN_MM", 0x2d4, FLOAT},
	{"FEATURE_Z_PROBE", 0x2d8, BYTE},
	{"BED_LEVELING_METHOD", 0x2d9, BYTE},
	{"Z_PROBE_HEIGHT", 0x2dc, FLOAT},
	{"Z_PROBE_X1", 0x2e0, FLOAT},
	{"Z_PROBE_Y1", 0x2e4, FLOAT},
	{"Z_PROBE_X2", 0x2e8, FLOAT},
	{"Z_PROBE_Y2", 0x2ec, FLOAT},
	{"Z_PROBE_X3", 0x2f0, FLOAT},
	{"Z_PROBE_Y3", 0x2f4, FLOAT},
	{"END_EFFECTOR_HORIZONTAL_OFFSET", 0x2f8, FLOAT},
	{"CARRIAGE_HORIZONTAL_OFFSET", 0x2fc, FLOAT},
	{"ROD_RADIUS", 0x300, FLOAT},
	{"BED_LEVELING_GRID_SIZE", 0x304, FLOAT},
	{"Z_PROBE_SPEED", 0x308, FLOAT},
	{"Z_PROBE_XY_SPEED", 0x30c, FLOAT},
	// Physical and software endstops.
	{"ENDSTOP_X_MIN_INVERTING", 0x2b4, BYTE},
	{"ENDSTOP_Y_MIN_INVERTING", 0x2b5, BYTE},
	{"ENDSTOP_Z_MIN_INVERTING", 0x2b6, BYTE},
	{"ENDSTOP_X_MAX_INVERTING", 0x2b7, BYTE},
	{"ENDSTOP_Y_MAX_INVERTING", 0x2b8, BYTE},
	{"ENDSTOP_Z_MAX_INVERTING", 0x2b9, BYTE},
	{"MIN_HARDWARE_ENDSTOP_X", 0x2ba, BYTE},
	{"MIN_HARDWARE_ENDSTOP_Y", 0x2bb, BYTE},
	{"MIN_HARDWARE_ENDSTOP_Z", 0x2bc, BYTE},
	{"MAX_HARDWARE_ENDSTOP_X", 0x2bd, BYTE},
	{"MAX_HARDWARE_ENDSTOP_Y", 0x2be, BYTE},
	{"MAX_HARDWARE_ENDSTOP_Z", 0x2bf, BYTE},
	{"min_software_endstop_x", 0x2c0, BYTE},
	{"min_software_endstop_y", 0x2c1, BYTE},
	{"min_software_endstop_z", 0x2c2, BYTE},
	{"max_software_endstop_x", 0x2c3, BYTE},
	{"max_software_endstop_y", 0x2c4, BYTE},
	{"max_software_endstop_z", 0x2c5, BYTE},
	// Motor polarity and homing. The recovered tail owns the dual drivers.
	{"INVERT_X_DIR", 0x292, BYTE},
	{"X_ENABLE_ON", 0x315, BYTE},
	{"INVERT_Y_DIR", 0x293, BYTE},
	{"Y_ENABLE_ON", 0x316, BYTE},
	{"INVERT_Z_DIR", 0x294, BYTE},
	{"Z_ENABLE_ON", 0x317, BYTE},
	{"EXT0_INVERSE", 0x295, BYTE},
	{"EXT0_ENABLE_ON", 0x318, BYTE},
	{"EXT1_INVERSE", 0x296, BYTE},
	{"EXT1_ENABLE_ON", 0x319, BYTE},
	{"X_HOME_DIR", 0x298, SIGNED_BYTE},
	{"Y_HOME_DIR", 0x299, SIGNED_BYTE},
	{"Z_HOME_DIR", 0x29a, SIGNED_BYTE},
	{"HOMING_ORDER", 0x297, BYTE},
	{"STEPPER_HIGH_DELAY", 0x310, WORD},
};

static int space(char c) {
	return c == ' ' || c == '\t';
}

static int complete(const char *text, const char *end) {
	if (text == end)
		return 0;
	while (space(*end))
		++end;
	return !*end || *end == '#' || *end == '\r' || *end == '\n';
}

static int integer_start(const char *text, unsigned format) {
	// The shared parsers accept additional whitespace and signs. The
	// file format allows at most one sign with a digit directly after it.
	if (*text == '+' || (format == SIGNED_BYTE && *text == '-'))
		++text;
	return *text >= '0' && *text <= '9';
}

static void apply(const Setting *field, const char *text) {
	uintptr_t address = Q5_UI + field->offset;
	const char *end;
	int error = 0;
	if (field->format == FLOAT) {
		double decimal = q5_parse_double_checked(text, &end, 0, &error);
		if (error || !complete(text, end))
			return;
		float value = q5_double_to_float(decimal);
		if (q5_float_class(value) <= Q5_ZERO)
			Q5_F32(address) = value;
	} else if (!integer_start(text, field->format)) {
		return;
	} else if (field->format == SIGNED_BYTE) {
		int32_t value = q5_parse_int(text, &end, 10, &error);
		if (!error && complete(text, end) && value >= INT8_MIN && value <= INT8_MAX)
			Q5_U8(address) = (uint8_t)value;
	} else {
		uint32_t value = q5_parse_uint_checked(text, &end, 10, &error);
		if (error || !complete(text, end))
			return;
		if (field->format == WORD)
			Q5_U32(address) = value;
		else if (value <= UINT8_MAX)
			Q5_U8(address) = value;
	}
}

void openq5_apply_setting(const uint8_t *line) {
	if (*line != '>')
		return;
	for (unsigned i = 0; i < sizeof(settings)/sizeof(settings[0]); ++i) {
		const char *key = settings[i].key;
		const char *p = (const char *)line + 1;
		while (*key && *key == *p) {
			++p;
			++key;
		}
		if (*key || (!space(*p) && *p != ':'))
			continue;
		while (space(*p))
			++p;
		if (*p == ':')
			++p;
		while (space(*p))
			++p;
		apply(&settings[i], p);
		return;
	}
}
