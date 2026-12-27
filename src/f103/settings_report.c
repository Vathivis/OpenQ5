/* Printer settings in the order expected by the stock console. */
#include "settings_report.h"
#include "epr.h"
#include "state.h"

#define DELTA (Q5_U8(Q5_CONFIG + 4) == 3)
#define TOOLS ((int8_t)Q5_U8(Q5_CONFIG + 0x74))

static void motion(void) {
	if (!DELTA) {
		q5_epr_float(3, "X-axis steps per mm", 4);
		q5_epr_float(7, "Y-axis steps per mm", 4);
	}
	q5_epr_float(11, DELTA ? "Steps per mm" : "Z-axis steps per mm", 4);
	if (!DELTA) {
		q5_epr_float(15, "X-axis max. feedrate [mm/s]", 3);
		q5_epr_float(19, "Y-axis max. feedrate [mm/s]", 3);
	}
	q5_epr_float(23, DELTA ? "Max. feedrate [mm/s]" : "Z-axis max. feedrate [mm/s]", 3);
	if (!DELTA) {
		q5_epr_float(27, "X-axis homing feedrate [mm/s]", 3);
		q5_epr_float(31, "Y-axis homing feedrate [mm/s]", 3);
	}
	q5_epr_float(35, DELTA ? "Homing feedrate [mm/s]" : "Z-axis homing feedrate [mm/s]", 3);
	q5_epr_float(39, "Max. jerk [mm/s]", 3);
	if (!DELTA)
		q5_epr_float(47, "Max. Z-jerk [mm/s]", 3);
	q5_epr_float(133, "X min pos [mm]", 3);
	q5_epr_float(137, "Y min pos [mm]", 3);
	q5_epr_float(141, "Z min pos [mm]", 3);
	q5_epr_float(145, "X max length [mm]", 3);
	q5_epr_float(149, "Y max length [mm]", 3);
	q5_epr_float(153, "Z max length [mm]", 3);
	if (Q5_U8(Q5_DERIVED + 0x7e) == 1) {
		q5_epr_int16(891, "Segments/s for travel");
		q5_epr_int16(889, "Segments/s for printing");
	}
}

static void delta(void) {
	q5_epr_float(59, "Acceleration [mm/s^2]", 3);
	q5_epr_float(71, "Travel acceleration [mm/s^2]", 3);
	q5_epr_float(881, "Diagonal rod length [mm]", 3);
	q5_epr_float(885, "Horizontal rod radius at 0,0 [mm]", 3);
	q5_epr_float(925, "Max printable radius [mm]", 3);
	q5_epr_int16(893, "Tower X endstop offset [steps]");
	q5_epr_int16(895, "Tower Y endstop offset [steps]");
	q5_epr_int16(897, "Tower Z endstop offset [steps]");
	q5_epr_float(901, "Alpha A(210):", 3);
	q5_epr_float(905, "Alpha B(330):", 3);
	q5_epr_float(909, "Alpha C(90):", 3);
	q5_epr_float(913, "Delta Radius A(0):", 3);
	q5_epr_float(917, "Delta Radius B(0):", 3);
	q5_epr_float(921, "Delta Radius C(0):", 3);
	q5_epr_float(933, "Corr. diagonal A [mm]", 3);
	q5_epr_float(937, "Corr. diagonal B [mm]", 3);
	q5_epr_float(941, "Corr. diagonal C [mm]", 3);
}

static void cartesian(void) {
	q5_epr_float(51, "X-axis acceleration [mm/s^2]", 3);
	q5_epr_float(55, "Y-axis acceleration [mm/s^2]", 3);
	q5_epr_float(59, "Z-axis acceleration [mm/s^2]", 3);
	q5_epr_float(63, "X-axis travel acceleration [mm/s^2]", 3);
	q5_epr_float(67, "Y-axis travel acceleration [mm/s^2]", 3);
	q5_epr_float(71, "Z-axis travel acceleration [mm/s^2]", 3);
}

static void probe(void) {
	q5_epr_float(808, "Z-probe height [mm]", 3);
	q5_epr_float(929, "Max. z-probe - bed dist. [mm]", 3);
	q5_epr_float(812, "Z-probe speed [mm/s]", 3);
	q5_epr_float(840, "Z-probe x-y-speed [mm/s]", 3);
	q5_epr_float(800, "Z-probe offset x [mm]", 3);
	q5_epr_float(804, "Z-probe offset y [mm]", 3);
	q5_epr_float(816, "Z-probe X1 [mm]", 3);
	q5_epr_float(820, "Z-probe Y1 [mm]", 3);
	q5_epr_float(824, "Z-probe X2 [mm]", 3);
	q5_epr_float(828, "Z-probe Y2 [mm]", 3);
	q5_epr_float(832, "Z-probe X3 [mm]", 3);
	q5_epr_float(836, "Z-probe Y3 [mm]", 3);
	q5_epr_float(1036, "Z-probe bending correction A [mm]", 3);
	q5_epr_float(1040, "Z-probe bending correction B [mm]", 3);
	q5_epr_float(1044, "Z-probe bending correction C [mm]", 3);
}

static void bed(void) {
	q5_epr_byte(106, "Bed Heat Manager [0-3]");
	q5_epr_byte(107, "Bed PID drive max");
	q5_epr_byte(124, "Bed PID drive min");
	q5_epr_float(108, "Bed PID P-gain", 3);
	q5_epr_float(112, "Bed PID I-gain", 3);
	q5_epr_float(116, "Bed PID D-gain", 3);
	q5_epr_byte(120, "Bed PID max value [0-255]");
}

static void retraction(void) {
	q5_epr_byte(1020, "Enable retraction conversion [0/1]");
	q5_epr_float(992, "Retraction length [mm]", 3);
	if (TOOLS >= 2)
		q5_epr_float(996, "Retraction length extruder switch [mm]", 3);
	q5_epr_float(1000, "Retraction speed [mm/s]", 3);
	q5_epr_float(1004, "Retraction z-lift [mm]", 3);
	q5_epr_float(1008, "Extra extrusion on undo retract [mm]", 3);
	if (TOOLS >= 2)
		q5_epr_float(1012, "Extra extrusion on undo switch retract [mm]", 3);
	q5_epr_float(1016, "Retraction undo speed", 3);
}

static void extruder(int base) {
	q5_epr_float(base, "steps per mm", 3);
	q5_epr_float(base + 4, "max. feedrate [mm/s]", 3);
	q5_epr_float(base + 8, "start feedrate [mm/s]", 3);
	q5_epr_float(base + 12, "acceleration [mm/s^2]", 3);
	q5_epr_byte(base + 16, "heat manager [0-3]");
	q5_epr_byte(base + 17, "PID drive max");
	q5_epr_byte(base + 45, "PID drive min");
	q5_epr_float(base + 18, "PID P-gain/dead-time", 4);
	q5_epr_float(base + 22, "PID I-gain", 4);
	q5_epr_float(base + 26, "PID D-gain", 4);
	q5_epr_byte(base + 30, "PID max value [0-255]");
	q5_epr_int32(base + 31, "X-offset [steps]");
	q5_epr_int32(base + 35, "Y-offset [steps]");
	q5_epr_int32(base + 90, "Z-offset [steps]");
	q5_epr_int16(base + 39, "temp. stabilize time [s]");
	q5_epr_int16(base + 50, "temp. for retraction when heating [C]");
	q5_epr_int16(base + 52, "distance to retract when heating [mm]");
	q5_epr_byte(base + 54, "extruder cooler speed [0-255]");
}

// 0x367fc. Most calls are inlined in stock. Reuse the typed EPR writers.
void q5_report_settings(void) {
	q5_epr_byte(1028, "Language");
	q5_epr_int32(75, "Baudrate");
	q5_epr_float(129, "Filament printed [m]", 3);
	q5_epr_int32(125, "Printer active [s]");
	q5_epr_int32(79, "Max. inactive time [ms,0=off]");
	q5_epr_int32(83, "Stop stepper after inactivity [ms,0=off]");
	motion();
	if (DELTA)
		delta();
	else
		cartesian();
	q5_epr_float(1024, "Coating thickness [mm]", 3);
	if (Q5_PROBE_ENABLED == 1)
		probe();
	q5_epr_byte(880, "Autolevel active (1/0)");
	if (Q5_U8(Q5_CONFIG + 0x75) == 1)
		bed();
	retraction();
	for (int i = 0; i < TOOLS; ++i)
		extruder(200 + i*100);
}
