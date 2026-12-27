#include "sd_config_report.h"
#include "report.h"
#include "sd_browser_page.h"
#include "single.h"
#include "state.h"

static void machine_options(void) {
	q5_config_int_line("InputBuffer:", 95);
	q5_config_int_line("NumExtruder:", (int8_t)Q5_U8(Q5_CONFIG + 0x74));
	q5_config_int_line("MixingExtruder:", 0);
	q5_config_int_line("HeatedBed:", (int8_t)Q5_U8(Q5_CONFIG + 0x75));
	q5_config_int_line("SDCard:", 1);
	q5_config_int_line("Fan:", 1);
	q5_config_line("Fan2:0");
	q5_config_int_line("LCD:", 0);
	q5_config_int_line("SoftwarePowerSwitch:", 0);
	q5_config_int_line("XHomeDir:", (int8_t)Q5_U8(Q5_CONFIG + 0x7c));
	q5_config_int_line("YHomeDir:", (int8_t)Q5_U8(Q5_CONFIG + 0x7d));
	q5_config_int_line("ZHomeDir:", (int8_t)Q5_U8(Q5_CONFIG + 0x7e));
	q5_config_int_line("SupportG10G11:", 1);
	q5_config_int_line("SupportLocalFilamentchange:", 1);
	q5_config_int_line("CaseLights:", 0);
	q5_config_int_line("ZProbe:", Q5_PROBE_ENABLED);
	q5_config_int_line("Autolevel:", 1);
	q5_config_int_line("EEPROM:", 1);
	q5_config_int_line("PrintlineCache:", 8);
	q5_config_float_line("JerkXY:", Q5_F32(Q5_MOTION + 0x1b8), 2);
	q5_config_int_line("KeepAliveInterval:", 2000);
	if (Q5_U8(Q5_CONFIG + 4) != 3)
		q5_config_float_line("JerkZ:", Q5_F32(Q5_MOTION + 0x1bc), 2);
}

static void motion_options(void) {
	static const char *const retract[] = {
		"RetractionLength:", "RetractionLongLength:", "RetractionSpeed:", "RetractionZLift:",
		"RetractionUndoExtraLength:", "RetractionUndoExtraLongLength:", "RetractionUndoSpeed:"
	};
	static const char *const minimum[] = {"XMin:", "YMin:", "ZMin:"};
	static const char *const maximum[] = {"XMax:", "YMax:", "ZMax:"};
	static const char *const size[] = {"XSize:", "YSize:", "ZSize:"};
	static const char *const print[] = {"XPrintAccel:", "YPrintAccel:", "ZPrintAccel:"};
	static const char *const travel[] = {"XTravelAccel:", "YTravelAccel:", "ZTravelAccel:"};
	for (int i = 0; i < 7; ++i)
		q5_config_float_line(retract[i], Q5_F32(Q5_MIRROR + 0x3e0 + 4*i), 2);
	for (int i = 0; i < 3; ++i)
		q5_config_float_line(minimum[i], Q5_F32(Q5_MOTION + 0x198 + 8*i), 2);
	for (int i = 0; i < 3; ++i) {
		float low = Q5_F32(Q5_MOTION + 0x198 + 8*i);
		float span = Q5_F32(Q5_MOTION + 0x194 + 8*i);
		q5_config_float_line(maximum[i], q5_float_add(low, span), 2);
	}
	for (int i = 0; i < 3; ++i)
		q5_config_float_line(size[i], Q5_F32(Q5_MOTION + 0x194 + 8*i), 2);
	for (int i = 0; i < 3; ++i)
		q5_config_float_line(print[i], Q5_F32(Q5_MOTION + 0x4c + 4*i), 2);
	for (int i = 0; i < 3; ++i)
		q5_config_float_line(travel[i], Q5_F32(Q5_MOTION + 0x5c + 4*i), 2);
	q5_config_line(Q5_U8(Q5_CONFIG + 4) == 3 ? "PrinterType:Delta" : "PrinterType:Cartesian");
	q5_config_float_line("MaxBedTemp:", Q5_F32(Q5_CONFIG + 0x68), 2);
}

static void tool_option(int tool, const char *label, uintptr_t address) {
	q5_print_text("Config:");
	q5_label_int("Extr.", tool);
	q5_print_text(":");
	q5_report_suffix(label, Q5_F32(address), 2);
}

// 0x18c8c. The signed count is read again after each tool.
void q5_report_config(void) {
	machine_options();
	motion_options();
	for (int i = 0; i < (int8_t)Q5_U8(Q5_CONFIG + 0x74); ++i) {
		uintptr_t tool = Q5_EXTRUDERS + Q5_EXTRUDER_BYTES*i;
		tool_option(i + 1, "Jerk:", tool + 0x20);
		tool_option(i + 1, "MaxSpeed:", tool + 0x18);
		tool_option(i + 1, "Acceleration:", tool + 0x1c);
		tool_option(i + 1, "Diameter:", tool + 0x94);
		tool_option(i + 1, "MaxTemp:", Q5_CONFIG + 0x64);
	}
}

// 0x5ef20. This second entry has the same byte and terminator rules as 0x592c0.
uint8_t *q5_path_last(const uint8_t *text, int ch) {
	return q5_string_last(text, ch);
}
