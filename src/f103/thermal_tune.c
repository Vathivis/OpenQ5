#include "thermal_tune.h"
#include "display_print.h"
#include "thermal_report.h"
#include "thermal_sensor.h"
#include "config.h"
#include "display_navigation.h"
#include "display_pointer.h"
#include "interrupts.h"
#include "limits.h"
#ifdef OPENQ5_STOP_GUARD
#include "simulated_stop.h"
#endif
#include "numbers.h"
#include "report.h"
#include "single.h"
#include "single_runtime.h"
#include "state.h"

#define TOOLS ((int8_t)Q5_U8(Q5_CONFIG + 0x74))
#define TUNING Q5_U8(Q5_HEATERS + 0x21)
#define DUTY(h) Q5_U8(Q5_DUTY + Q5_U8(h))
#define LIMIT(h) Q5_U8((h) + 0x28)

typedef struct {
	uint32_t start_heat, start_cool, heat_time;
	int heating, completed;
	int bias, amplitude;
	float minimum, maximum;
	float kp, ki, kd;
} Tune;

#ifdef OPENQ5_CHECK_SAMPLES
static int grant_tuning(uintptr_t heater, float target, unsigned channel);
#endif

static int start_tuning(uintptr_t heater, uint8_t channel, float target) {
	q5_info_line("PID Autotune start");
	int bed = Q5_U8(Q5_CONFIG + 0x75) == 1;
	for (int i = 0; i < TOOLS + bed; ++i) {
		uintptr_t h = Q5_U32(Q5_HEATERS + 4*i);
		Q5_F32(h + 12) = 0;
		DUTY(h) = 0;
	}
#ifdef OPENQ5_CHECK_SAMPLES
	if (!grant_tuning(heater, target, channel))
		return 0;
#else
	(void)target;
	TUNING = channel;
	DUTY(heater) = LIMIT(heater);
#endif
	if (channel < TOOLS) {
		uintptr_t fan = Q5_EXTRUDERS + Q5_EXTRUDER_BYTES*channel + 0x90;
		Q5_U8(fan + 1) = Q5_U8(fan);
		Q5_U8(Q5_EXTRUDERS + 0x91) = Q5_U8(Q5_EXTRUDERS + 0x90);
	}
	return 1;
}

static void gains(Tune *t, int32_t period) {
	float span = q5_float_subtract(t->maximum, t->minimum);
	double magnitude = q5_int_to_double(t->amplitude)*4.0;
	float ku = q5_double_to_float(magnitude / (q5_float_to_double(span)*3.14159));
	float tu = q5_float_divide(q5_int_to_float(period), 1000);
	q5_report_prefix(" Ku: ", ku, 2);
	q5_report_suffix(" Tu: ", tu, 2);

	t->kp = q5_double_to_float(q5_float_to_double(ku)*0.6);
	t->ki = q5_float_divide(q5_float_multiply(2, t->kp), tu);
	t->kd = q5_float_multiply(q5_float_multiply(t->kp, tu), 0.125f);
	q5_output(" Classic PID");
	q5_report_suffix(" Kp: ", t->kp, 2);
	q5_report_suffix(" Ki: ", t->ki, 2);
	q5_report_suffix(" Kd: ", t->kd, 2);
}

static void adjust(Tune *t, uint32_t cool_time, int limit) {
	int32_t period = t->heat_time + cool_time;
	// Stock multiplies in 32 bits before the signed division.
	int32_t weighted = t->amplitude * (t->heat_time - cool_time);
	int32_t change = period ? weighted / period : 0;
	t->bias = (int32_t)((uint32_t)t->bias + change);
	if (t->bias < 20)
		t->bias = 20;
	else if (t->bias > limit - 20)
		t->bias = limit - 20;
	t->amplitude = t->bias > limit/2 ? limit - 1 - t->bias : t->bias;
	q5_label_int(" bias: ", t->bias);
	q5_label_int(" d: ", t->amplitude);
	q5_report_prefix(" min: ", t->minimum, 2);
	q5_report_suffix(" max: ", t->maximum, 2);
	if (t->completed >= 3)
		gains(t, period);
}

static void regulate(Tune *t, uintptr_t heater, float target, float current, int tool, uint32_t now) {
	if (t->maximum < current)
		t->maximum = current;
	if (!(t->minimum < current))
		t->minimum = current;
	if (t->heating) {
		uint32_t elapsed = now - t->start_heat;
		if (!(target < current) || elapsed <= (tool ? 2500u : 1500u))
			return;
		t->heating = 0;
		DUTY(heater) = t->bias - t->amplitude;
		t->start_cool = now;
		t->heat_time = elapsed;
		t->maximum = target;
	} else if (current < target) {
		uint32_t elapsed = now - t->start_cool;
		if (elapsed <= (tool ? 5000u : 3000u))
			return;
		t->heating = 1;
		t->start_heat = now;
		if (t->completed)
			adjust(t, elapsed, LIMIT(heater));
		DUTY(heater) = t->bias + t->amplitude;
		++t->completed;
		t->minimum = target;
	}
}

#ifdef OPENQ5_CHECK_SAMPLES
// Only the one-tool service simulation uses this path. Tune with the
// most recent complete ADC window. Check both channels, even when only
// one output is selected. Normal heater control does not run in this loop.
static int read_for_tuning(void) {
	for (unsigned i = 0; i < 2; ++i) {
		uintptr_t heater = Q5_U32(Q5_HEATERS + 4*i);
		q5_read_temperature(heater);
		if (openq5_stopped())
			return 0;
		float reading = Q5_F32(heater + 8);
		float limit = Q5_F32(Q5_CONFIG + 0x64 + 4*i);
		if (!(reading >= -10 && reading <= limit)) {
			openq5_request_stop();
			q5_error_line("PID Autotune sensor out of range");
			return 0;
		}
	}
	return 1;
}

static int check_start(uintptr_t heater, float target, unsigned channel) {
	OPENQ5_STOP->samples_changed = 0;
	if (!OPENQ5_STOP->samples_ready) {
		q5_error_line("PID Autotune waiting for temperature samples");
		return 0;
	}
	if (!read_for_tuning())
		return 0;
	float limit = Q5_F32(Q5_CONFIG + 0x64 + 4*channel);
	if (!(target > 0 && target <= limit && Q5_F32(heater + 8) < target)) {
		q5_error_line("PID Autotune target out of range");
		return 0;
	}
	return 1;
}

static int grant_tuning(uintptr_t heater, float target, unsigned channel) {
	// Sending the start line can span a filter update. Check that pair
	// before requesting power. If it changes again, leave the outputs off.
	if (OPENQ5_STOP->samples_changed && !check_start(heater, target, channel))
		return 0;
	// Only the final decision and the two stores need to be indivisible.
	// Do not mask interrupts during a conversion or serial output.
	uint32_t mask;
	__asm__ volatile ("mrs %0, primask\ncpsid i" : "=r"(mask) :: "memory");
	int ready = !OPENQ5_STOP->samples_changed && !openq5_stopped();
	if (ready) {
		TUNING = channel;
		DUTY(heater) = LIMIT(heater);
	}
	__asm__ volatile ("msr primask, %0" :: "r"(mask) : "memory");
	if (!ready && !openq5_stopped())
		q5_error_line("PID Autotune waiting for temperature samples");
	return ready;
}
#endif

// 0x30734. The initial reading precedes the UI calls. Stock finishes
// when the number of completed heating cycles exceeds the request.
void q5_pid_autotune(uintptr_t heater, float target, uint8_t channel, int cycles, int save) {
#ifdef OPENQ5_CHECK_SAMPLES
	// Release an earlier pulse before the first read or reply.
	openq5_drop_heater_outputs();
	q5_clear_heater_targets();
	if (!check_start(heater, target, channel))
		return;
#endif
	uint32_t report = q5_millis();
	int half = LIMIT(heater) / 2;
	Tune t = {
		.start_heat = report, .start_cool = report, .heating = 1,
		.bias = half, .amplitude = half, .minimum = 20, .maximum = 20
	};
	if (cycles < 5)
		cycles = 5;
	if (cycles > 20)
		cycles = 20;
	if (!start_tuning(heater, channel, target))
		return;
	for (;;) {
#ifdef OPENQ5_STOP_GUARD
		if (openq5_stopped())
			break;
#endif
		q5_watchdog_reload();
#ifdef OPENQ5_CHECK_SAMPLES
		if (!read_for_tuning())
			break;
#else
		q5_read_temperature(heater);
#endif
		float current = Q5_F32(heater + 8);
		uint32_t now = q5_millis();
		regulate(&t, heater, target, current, channel < TOOLS, now);
		if (q5_float_add(target, 40) < current) {
#ifdef OPENQ5_CHECK_SAMPLES
			openq5_request_stop();
#endif
			q5_error_line("PID Autotune failed! Temperature too high");
			break;
		}
		if (now - report > 1000) {
			report = now;
			q5_report_temperature(0);
		}
		if ((now - t.start_heat) + (now - t.start_cool) > 1200000) {
#ifdef OPENQ5_CHECK_SAMPLES
			openq5_request_stop();
#endif
			q5_error_line("PID Autotune failed! timeout");
			break;
		}
		if (t.completed > cycles) {
#ifdef OPENQ5_CHECK_SAMPLES
			openq5_drop_heater_outputs();
#endif
			q5_info_line("PID Autotune finished ! Place the Kp, Ki and Kd constants in the Configuration.h or EEPROM");
			q5_clear_heater_targets();
			if (save) {
				Q5_F32(heater + 0x1c) = t.kp;
				Q5_F32(heater + 0x20) = t.ki;
				Q5_F32(heater + 0x24) = t.kd;
				Q5_U8(heater + 3) = 1;
				q5_settings_store(0);
			}
			return;
		}
		q5_touch_map();
		q5_gui_pump();
		q5_poll_ui_event(Q5_UI_FROM_AUTOTUNE);
	}
	q5_clear_heater_targets();
}
