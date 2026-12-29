#include "thermal_control.h"
#ifdef OPENQ5_STOP_GUARD
#include "simulated_stop.h"
#endif
#include "thermal_channels.h"
#include "thermal_report.h"
#include "thermal_sensor.h"
#include "interrupts.h"
#include "limits.h"
#include "numbers.h"
#include "report.h"
#include "single.h"
#include "state.h"

#define TOOLS ((int8_t)Q5_U8(Q5_CONFIG + 0x74))
#define HEATERS Q5_U8(Q5_DERIVED + 0x34)
#define HEATER(i) Q5_U32(Q5_HEATERS + 4*(i))
#define ERROR_COUNT Q5_U8(Q5_HEATERS + 0x20)
#define TUNING Q5_U8(Q5_HEATERS + 0x21)
#define LIMIT Q5_F32(Q5_CONFIG + 0x64)
#define NOTICE(offset) Q5_U8(0x2000a22c + (offset))

#define MODE(h) Q5_U8((h) + 3)
#define CURRENT(h) Q5_F32((h) + 8)
#define TARGET(h) Q5_F32((h) + 12)
#define LAST_SWITCH(h) Q5_U32((h) + 0x10)
#define INTEGRAL(h) Q5_F32((h) + 0x14)
#define KP(h) Q5_F32((h) + 0x1c)
#define KI(h) Q5_F32((h) + 0x20)
#define KD(h) Q5_F32((h) + 0x24)
#define POWER_LIMIT(h) Q5_U8((h) + 0x28)
#define INDEX(h) Q5_U8((h) + 0x34)
#define HISTORY(h, i) Q5_F32((h) + 0x38 + 4*(i))
#define FLAGS(h) Q5_U8((h) + 0x48)
#define WATCH_START(h) Q5_U32((h) + 0x4c)
#define BASELINE(h) Q5_F32((h) + 0x50)
#define INTERVAL(h) Q5_U32((h) + 0x54)
#define DUTY(h) Q5_U8(Q5_DUTY + Q5_U8(h))

enum {
	NOTIFY = 1, WATCH_RISE = 2, WATCH_HOLD = 4, SENSOR_FAULT = 8, DECOUPLED = 16,
	WATCH = WATCH_RISE | WATCH_HOLD, HEATER_ERROR = 4, DRY_RUN = 8
};

typedef struct {
	uint32_t now;
	int error, shutdown;
} Cycle;

static void latch_fault(Cycle *cycle, int report) {
	if (Q5_MOTION_FLAGS & HEATER_ERROR)
		return;
	Q5_MOTION_FLAGS |= HEATER_ERROR;
	cycle->shutdown = 1;
	q5_set_debug_level(Q5_DEBUG | DRY_RUN);
	if (report)
		q5_report_heater_error();
}

// Sensor errors share one counter. The eleventh bad reading latches
// the error. A good pass removes only one count, regardless of tool count.
static void check_range(Cycle *cycle, uintptr_t h, int index) {
	float current = CURRENT(h);
	int outside = current < -10 || LIMIT < current;
	if (!outside) {
		if (index != TOOLS)
			return;
		float maximum = Q5_F32(Q5_CONFIG + 0x68);
		if (!(maximum < q5_bed_temperature()) || Q5_U8(Q5_CONFIG + 0x75) != 1)
			return;
	}
	cycle->error = 1;
	uint8_t count = ERROR_COUNT;
	if (count < 10) {
		ERROR_COUNT = count + 1;
		return;
	}
	FLAGS(h) |= SENSOR_FAULT;
#ifdef OPENQ5_STOP_GUARD
	// Serial fault reporting can block. Drop both outputs first.
	openq5_request_stop();
#endif
	if (!outside)
		q5_error_line("Heated bed exceeded max temperature!");
	latch_fault(cycle, 1);
	if (!outside)
		NOTICE(0xf9) = 1;
	else if (CURRENT(h) < -10)
		NOTICE(index ? 0xf8 : 0xf5) = 1;
	else if (LIMIT < CURRENT(h))
		NOTICE(0xf6) = 1;
}

static void start_watch(uintptr_t h, unsigned mode, uint32_t now) {
	WATCH_START(h) = now;
	BASELINE(h) = mode == WATCH_RISE ? CURRENT(h) : TARGET(h);
	FLAGS(h) = (FLAGS(h) & ~WATCH) | mode;
}

static void check_coupling(Cycle *cycle, uintptr_t h, int index) {
	if (cycle->error || !INTERVAL(h) || INTERVAL(h) >= cycle->now - WATCH_START(h))
		return;
	uint8_t flags = FLAGS(h);
	if (!(flags & WATCH) || !(Q5_U8(Q5_MOTION + 0x10d) & 64))
		return;

	if (flags & WATCH_RISE) {
		if (!(q5_float_subtract(CURRENT(h), BASELINE(h)) < 1)) {
			FLAGS(h) = flags & ~WATCH;
			start_watch(h, WATCH_RISE, cycle->now);
			return;
		}
	} else if (!(__builtin_fabsf(q5_float_subtract(CURRENT(h), TARGET(h))) >= 0x1.900002p5f)) {
		WATCH_START(h) = cycle->now - INTERVAL(h) + 1000;
		return;
	}

	cycle->error = 1;
	uint8_t count = ERROR_COUNT + 1;
	ERROR_COUNT = count;
	if (count < 11)
		return;
	FLAGS(h) |= DECOUPLED;
#ifdef OPENQ5_STOP_GUARD
	openq5_request_stop();
#endif
	latch_fault(cycle, 0);
	q5_error_line("One heater seems decoupled from thermistor - disabling all for safety!");
	if (flags & WATCH_RISE) {
		q5_report_prefix("Error:Temp. raised to slow. Rise = ", q5_float_subtract(CURRENT(h), BASELINE(h)), 2);
		q5_label_int(" after ", cycle->now - WATCH_START(h));
		q5_output(" ms");
		NOTICE(index ? 0xfa : 0xf7) = 1;
	} else {
		q5_report_prefix("Error:Could not hold temperature ", BASELINE(h), 2);
		q5_report_prefix(" measured ", CURRENT(h), 2);
		q5_output(" deg. C");
	}
}

static uint8_t pid(uintptr_t h, float error) {
	float proportional = q5_float_multiply(KP(h), error);
	float integral = q5_float_add(INTEGRAL(h), error);
	float lower = Q5_F32(h + 0x30);
	if (integral < lower)
		integral = lower;
	else {
		float upper = Q5_F32(h + 0x2c);
		if (upper < integral)
			integral = upper;
	}
	INTEGRAL(h) = integral;
	// Stock widens only the P + 0.1 * I stage before adding D.
	float scaled = q5_float_multiply(KI(h), INTEGRAL(h));
	double sum = q5_double_add(q5_float_to_double(scaled)*0.1, q5_float_to_double(proportional));
	float delta = q5_float_subtract(HISTORY(h, INDEX(h)), CURRENT(h));
	float derivative = q5_float_multiply(q5_float_multiply(delta, KD(h)), 3.333f);
	int power = q5_float_to_int(q5_float_add(derivative, q5_double_to_float(sum)));
	if (power < 0)
		return 0;
	uint8_t maximum = POWER_LIMIT(h);
	return power < maximum ? power : maximum;
}

// Mode 3 estimates the rate from the same history and compares the
// projected temperature to the target. It uses a different output cap.
static uint8_t predictive(uintptr_t h) {
	double previous = q5_float_to_double(INTEGRAL(h))*3;
	float difference = q5_float_subtract(CURRENT(h), HISTORY(h, INDEX(h)));
	float rate = q5_double_to_float(q5_float_to_double(difference)*3.333);
	double sum = q5_double_add(q5_float_to_double(rate), previous);
	float filtered = q5_double_to_float(sum*0.25);
	INTEGRAL(h) = filtered;
	float projected = q5_float_add(q5_float_multiply(filtered, KP(h)), CURRENT(h));
	return TARGET(h) < projected ? 0 : Q5_U8(h + 0x18);
}

static void control(uintptr_t h, uint32_t now, int warming) {
	uint8_t slot = INDEX(h);
	INDEX(h) = slot + 1;
	HISTORY(h, slot) = CURRENT(h);
	INDEX(h) &= 3;

	float current = CURRENT(h), target = TARGET(h);
	float error = q5_float_subtract(target, current);
	uint8_t power = 0;
	if (target < 20) {
		FLAGS(h) &= ~WATCH;
	} else if (error >= 0x1.400002p4f) {
		power = POWER_LIMIT(h);
		if (!(FLAGS(h) & WATCH_RISE))
			start_watch(h, WATCH_RISE, now);
	} else if (!(error < -20)) {
		unsigned mode = MODE(h);
		if (mode == 1 || mode == 3) {
			if (!(FLAGS(h) & WATCH_HOLD) && !(q5_float_add(__builtin_fabsf(error), 1) >= 0x1.900002p5f))
				start_watch(h, WATCH_HOLD, now);
			power = mode == 1 ? pid(h, error) : predictive(h);
		} else {
			if (mode == 2) {
				if (now - LAST_SWITCH(h) <= 5000)
					return;
				LAST_SWITCH(h) = now;
			}
			if (warming) {
				power = POWER_LIMIT(h);
				if (!(FLAGS(h) & WATCH_RISE))
					start_watch(h, WATCH_RISE, now);
			} else {
				FLAGS(h) &= ~WATCH;
			}
		}
	}
	DUTY(h) = LIMIT < CURRENT(h) ? 0 : power;
}

// 0x2ed10. Sampling continues for the channel under autotune. Its
// duty belongs to the tuning routine until normal control resumes.
void q5_manage_heaters(void) {
	q5_watchdog_reload();
#ifdef OPENQ5_CHECK_SAMPLES
	openq5_check_power();
#endif
	Cycle cycle = {.now = q5_millis()};
	for (int i = 0; i < HEATERS; ++i) {
		uintptr_t h = HEATER(i);
		q5_read_temperature(h);
#ifdef OPENQ5_STOP_GUARD
		if (openq5_stopped()) {
			TARGET(h) = 0;
			DUTY(h) = 0;
			continue;
		}
#endif
		if (i < TOOLS) {
			uintptr_t fan = Q5_EXTRUDERS + Q5_EXTRUDER_BYTES*i + 0x90;
			Q5_U8(fan + 1) = CURRENT(h) < 50 && TARGET(h) < 50 ? 0 : Q5_U8(fan);
		}
		if (i == TUNING)
			continue;
		check_range(&cycle, h, i);
		if (Q5_MOTION_FLAGS & HEATER_ERROR)
			continue;
		int warming = !(CURRENT(h) >= TARGET(h));
		if (!warming && (FLAGS(h) & NOTIFY)) {
			q5_temperature_reached(50*(i+1), 3);
			FLAGS(h) &= ~NOTIFY;
		}
		check_coupling(&cycle, h, i);
		control(h, cycle.now, warming);
	}
	if (!cycle.error && ERROR_COUNT)
		--ERROR_COUNT;
	if (cycle.shutdown) {
		q5_output("Disabling all heaters due to detected sensor defect.");
		for (unsigned i = 0; i < HEATERS; ++i) {
			uintptr_t h = HEATER(i);
			TARGET(h) = 0;
			DUTY(h) = 0;
		}
		q5_set_debug_level(Q5_DEBUG | DRY_RUN);
		NOTICE(0xf4) = 1;
	}
}
