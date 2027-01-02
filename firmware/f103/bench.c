// Conditions for one supervised development test. These are deliberately
// narrower than the mechanical limits in the planner.
#include "bench.h"
#include "serial.h"
#if OPENQ5_REVISION >= 27
#include "feed_control.h"
static Q5FeedCheck feed_check;
#endif
#if OPENQ5_REVISION >= 26
#include "hotend_control.h"
#endif
#if OPENQ5_REVISION >= 25
#include "bed_control.h"
#endif
#if OPENQ5_REVISION >= 18
#include "bench_clock.h"
static int fast;
#endif
#ifdef OPENQ5_REFERENCE
#include "reference.h"
static Q5Reference reference;
#endif

int q5_open_inputs(void) {
	unsigned a = REG32(GPIOA+8), c = REG32(GPIOC+8);
	return (a & (BIT(15) | BIT(12) | BIT(11))) == BIT(11) && !(c & BIT(4));
}

int q5_cold(const Q5State *app) {
	int tool = app->io.temperature[0], bed = app->io.temperature[1];
#if OPENQ5_REVISION >= 19
	return !app->adc.rail && q5_cold_channels(tool, bed);
#else
	return !app->adc.rail && tool >= 120 && tool <= 320 && bed >= 120 && bed <= 320 &&
		tool-bed <= 50 && bed-tool <= 50;
#endif
}

// The stationary nozzle operations and the locked checks can start
// with residual heat. Keep cold-only admission for motion and the fan.
static int start_temperature(const Q5State *app, int warm) {
#if OPENQ5_REVISION >= 28
	if (warm)
		return !app->adc.rail && q5_nozzle_inputs(app->io.temperature[0], app->io.temperature[1]);
#else
	(void)warm;
#endif
	return q5_cold(app);
}

static int stock_wiring(const Q5Machine *m) {
	if (m->probe_high || m->hotend != 1 || m->bed != 1 || m->invert[3] != 1 || m->enable[3])
		return 0;
	for (unsigned i = 0; i < 3; ++i)
		if (m->invert[i] || m->enable[i] || m->direction[i] != 1 || m->dual[i])
			return 0;
	return 1;
}

// Survey preview uses the same path and scheduler as the tests. No motor
// code runs here. Include the approach from center and the return to center.
static int preview(const Q5Delta *d, const Q5Machine *m, Q5State *app) {
	if (m->probe[0] || m->probe[1] || m->probe[2] <= 0 || m->probe[2] > 30000)
		return 0;
	int z = m->probe[2]*Q5_UNITS/1000+5*Q5_UNITS;
	Q5Line line = {{0, 0, z}, {0, 0, z}, 2400, 300};
	Q5Path path;
	Q5Segment segment;
	Q5Node node;
	unsigned grid = app->profile.grid, count = grid*grid;
	unsigned segments = 0, ticks = 0, total = 0;
	for (unsigned i = 0; i <= count; ++i) {
		if (i < count) {
			if (!q5_grid_point(grid, app->profile.rim, i, &node))
				return 0;
			line.to.x = node.x;
			line.to.y = node.y;
		} else {
			line.to.x = line.to.y = 0;
		}
		if (!q5_path_begin(&path, d, 0, &line))
			return 0;
		int next;
		while ((next = q5_path_next(&path, &segment)) > 0) {
			Q5DDA dda;
			if (!q5_dda_begin(&dda, &segment) || UINT32_MAX-total < segment.micros)
				return 0;
			++segments;
			ticks += dda.count;
			total += segment.micros;
		}
		if (next || !usb_safe())
			return 0;
		line.from = line.to;
	}
	char report[96];
	char *p = number(append(report, "SIM ONLY NODES:"), count);
	p = number(append(p, " SEGMENTS:"), segments);
	p = number(append(p, " TICKS:"), ticks);
	number(append(p, " MS:"), total/1000);
	q5_line(report);
	return 1;
}

static int levels(int moving, int tool, int bed);
#ifdef Q5_USB_CLEAN
static int clear_panel(Q5State *app);
#endif

static const char *check(Q5State *app, int route, int warm) {
	if (app->stopped || app->trial || !usb_safe())
		return "INHIBIT";
	if (!q5_bench_panel() || REG16(0x1ffff7e0) != 512 || REG32(RCC+4) != 0 ||
			REG32(0xe000e014) != 0xffffff || (REG32(0xe000e010) & 7) != 1)
		return "BOARD";
	if (!q5_open_inputs())
		return "SWITCH OR PROBE";
	if (!levels(0, 0, 0) || (REG32(0xe0042004) & BIT(8)))
		return "PIN OR DEBUG";
	if (q5_rx_errors() || q5_rx_drops())
		return "SERIAL";
	q5_sense(app);
	if (!start_temperature(app, warm))
		return "SENSOR";
	q5_card(app);
	if (!q5_equal(app->io.card.status, "SD READY") || app->update_pending)
		return "CHECK SD BEFORE RESET";
	Q5Machine m;
	const char *error = q5_inspect_settings(&m);
	if (error)
		return error;
	if (!stock_wiring(&m))
		return "WIRING";
#if OPENQ5_REVISION >= 27
	if (route == 4) {
		feed_check.minimum = q5_saved_feed_min();
		if (m.steps[3] != 1000*Q5_FEED_STEPS || !feed_check.minimum)
			return "FEED PROFILE";
		route = 0;
	}
#endif
#if OPENQ5_REVISION >= 13
	// The path following alignment uses the same geometry after check returns.
	static Q5Delta d;
#else
	Q5Delta d;
#endif
	if (!q5_delta_setup(&d, &m))
		return "GEOMETRY";
#ifdef OPENQ5_REFERENCE
	if (!q5_reference_begin(&reference, &d, &m))
		return "REFERENCE PROFILE";
#endif
#if OPENQ5_REVISION >= 16
#if OPENQ5_REVISION >= 22
	if (route == 3) {
		if (!reference.center.valid || !q5_rings_arm(&reference.grid, &d, &m))
			return "RINGS PROFILE";
		route = 0;
	}
#endif
	if (route == 2) {
		if (!reference.center.valid || !q5_grid_arm(&reference.grid, &d, &m))
			return "GRID PROFILE";
		route = 0;
	}
#endif
	if (route && !preview(&d, &m, app))
		return "PATH";
	q5_sense(app);
	if (!start_temperature(app, warm) || !q5_open_inputs() || !usb_safe())
		return "STATE CHANGED";
	return 0;
}

static void block(const char *error) {
	char message[76];
	append(append(message, "Error:Bench blocked "), error);
	q5_line(message);
}

void q5_bench_check(Q5State *app, int route) {
	q5_line("CHECKING LOCKED");
	const char *error = check(app, route, !route);
	if (error)
		block(error);
	else {
#if OPENQ5_REVISION >= 28
		q5_line(q5_cold(app) ? "COLD INPUTS OPEN SETTINGS OK SD OK" : "INPUTS OPEN SETTINGS OK SD OK");
#else
		q5_line("COLD INPUTS OPEN SETTINGS OK SD OK");
#endif
		q5_line("ok");
	}
}

// A heartbeat is one period byte with no line terminator. All other
// input, including a framing error or the first byte of M112, cancels
// the request. This receiver runs only during a single bench session.
static unsigned micros(void) {
	return REG32(0xe000e018);
}

static unsigned since(unsigned start) {
#if OPENQ5_REVISION >= 18
	if (fast)
		return q5_bench_elapsed(start);
#endif
	return (start-micros()) & 0xffffff;
}

#if OPENQ5_REVISION >= 20
// Only absence of a heartbeat gets the longer grace period. A bad
// byte, a receive error or a panel stop still cancels immediately.
enum { LINK_US = 500000, RELEASE_LINK_US = LINK_US };
#else
enum { LINK_US = 150000 };
enum { RELEASE_LINK_US = 100000 };
#endif

static int connected(unsigned *last) {
	if (since(*last) >= LINK_US)
		return 0;
	for (unsigned i = 0; i < 16; ++i) {
		int byte = q5_rx_take();
		if (byte < 0)
			return since(*last) < LINK_US;
		if (byte != '.')
			return 0;
		*last = q5_rx_period_time();
	}
	return 0;
}

#if OPENQ5_REVISION >= 11
static const char *panel_error;
static int cancelled(const char *cause) {
	panel_error = cause;
	return 0;
}
#else
#define cancelled(cause) 0
#endif

#if OPENQ5_REVISION >= 21
enum { PANEL_WINDOW_US = 60000000 };
#else
enum { PANEL_WINDOW_US = 30000000 };
#endif

// Require an untouched panel, a new hold inside the marked rectangle
// and a release. No output is active while the prompt is open.
static int permission(Q5State *app, unsigned *heartbeat, int warm) {
	unsigned prior = micros(), elapsed = 0, touched = 0, clear = 0, release = 0;
	unsigned sample = 0, next_sensor = 0;
	*heartbeat = prior;
	q5_line("WAIT PANEL");
	while (elapsed < PANEL_WINDOW_US) {
		unsigned now = micros();
		elapsed += (prior-now) & 0xffffff;
		prior = now;
#if OPENQ5_REVISION >= 14
		if (elapsed >= PANEL_WINDOW_US)
			break;
#endif
#if OPENQ5_REVISION >= 11
		if (!connected(heartbeat))
			return cancelled("PANEL LINK");
		if (!q5_open_inputs())
			return cancelled("PANEL INPUT");
		if (!usb_safe())
			return cancelled("PANEL PINS");
#else
		if (!connected(heartbeat) || !q5_open_inputs() || !usb_safe())
			return 0;
#endif
		if (elapsed >= next_sensor) {
			q5_sense(app);
			if (!start_temperature(app, warm))
				return cancelled("PANEL SENSOR");
#if OPENQ5_REVISION >= 28
			q5_bench_temperatures(app->io.temperature[0], app->io.temperature[1]);
#endif
			next_sensor = elapsed+200000;
		}
		if (elapsed < sample)
			continue;
		sample = elapsed+40000;
		diag_touch(&app->io);
		int finger = q5_bench_touch(&app->io);
#if OPENQ5_REVISION >= 24
		if (finger == Q5_PANEL_FAULT)
			return cancelled("PANEL READ");
		if (finger == Q5_PANEL_CANCEL)
			return cancelled("PANEL CANCEL");
		if (finger == Q5_PANEL_HOLD && clear == 3 && !release) {
			if (touched < 26 && ++touched == 26)
				q5_bench_prompt(1);
		} else if (finger != Q5_PANEL_CLEAR) {
			// A drag, stray touch or interrupted release cannot start a
			// move. Wait for a new press without restarting the minute.
			if (touched == 26)
				q5_bench_prompt(0);
			clear = touched = release = 0;
		} else if (touched < 26) {
			// A short tap ends only the hold. Count this first clear read.
			if (touched)
				clear = touched = 0;
			if (clear < 3)
				++clear;
		} else {
#else
		if (finger < 0)
			return cancelled(app->io.touch_error ? "PANEL READ" : "PANEL CANCEL");
		if (clear < 3) {
			if (finger)
				return cancelled("PANEL HELD");
			++clear;
		} else if (finger) {
			if (release)
				return cancelled("PANEL RETOUCH");
			if (++touched == 26)
				q5_bench_prompt(1);
		} else if (touched) {
			if (touched < 26)
				return cancelled("PANEL SHORT HOLD");
#endif
			if (++release == 3) {
#if OPENQ5_REVISION >= 14
				// Check both limits at the end of the last touch read.
				// The loop timestamp precedes the sensor and touch work.
				unsigned end = micros();
				if (elapsed+((prior-end) & 0xffffff) >= PANEL_WINDOW_US)
					return cancelled("PANEL TIMEOUT");
				if (((*heartbeat-end) & 0xffffff) >= RELEASE_LINK_US)
					return cancelled("PANEL LINK");
				return 1;
#elif OPENQ5_REVISION >= 11
				if (since(*heartbeat) >= 100000)
					return cancelled("PANEL LINK");
				return 1;
#else
				return elapsed < PANEL_WINDOW_US && since(*heartbeat) < 100000;
#endif
			}
		}
	}
	return cancelled("PANEL TIMEOUT");
}

#ifdef Q5_USB_CLEAN
// Only the stationary CLEAN request uses this exchange. The PC must
// begin its heartbeat after the locked scans and the stop screen.
// A command left in a queue at disconnection cannot start the heater.
static int clean_link(Q5State *app, unsigned *heartbeat) {
	if (q5_rx_take() != -1)
		return cancelled("CLEAN SERIAL");
	q5_line("WAIT USB CLEAN");
	*heartbeat = micros();
	while (since(*heartbeat) < LINK_US) {
		if (!usb_safe() || !levels(0, 0, 0) || !q5_open_inputs() || !clear_panel(app))
			return cancelled("CLEAN STOP");
		int byte = q5_rx_take();
		if (byte < 0)
			continue;
		if (byte != '.' || q5_rx_errors() || q5_rx_drops() || since(*heartbeat) >= LINK_US)
			return cancelled("CLEAN LINK");
		*heartbeat = q5_rx_period_time();
		return connected(heartbeat) || cancelled("CLEAN LINK");
	}
	return cancelled("CLEAN LINK");
}
#endif

#define IWDG 0x40003000u
#define KEY REG32(IWDG)
#define DIVIDER REG32(IWDG+4)
#define RELOAD REG32(IWDG+8)
#define UPDATING REG32(IWDG+12)
#define RESET_STATUS REG32(RCC+0x24)

void q5_reset_report(void) {
	q5_line(RESET_STATUS & BIT(29) ? "IWDG FLAG SET" : "IWDG FLAG CLEAR");
}

#if OPENQ5_REVISION >= 25
// Even at 30 kHz the independent watchdog must expire before a full
// 24-bit SysTick wrap can make an old bed sample appear fresh. At
// LSI/16, 3200 counts allow 853 through 1707 ms (60 through 30 kHz).
enum { WATCH_RELOAD = 3199 };
_Static_assert((WATCH_RELOAD+1u)*16*300 < Q5_COUNTER_MASK+1u,
	"Watchdog must expire before a 9 MHz SysTick wrap");
#else
enum { WATCH_RELOAD = 3599 };
#endif
// Only checked progress can refresh the watchdog.
// Every armed test, even a successful one, ends in a hardware reset.
static int watchdog(void) {
	if (REG32(0xe0042004) & BIT(8))
		return 0;
	KEY = 0xcccc;
	KEY = 0x5555;
	DIVIDER = 2;
	RELOAD = WATCH_RELOAD;
	unsigned start = micros();
	for (unsigned i = 0; i < 80000; ++i) {
		if (!(UPDATING & 3) && DIVIDER == 2 && RELOAD == WATCH_RELOAD) {
			KEY = 0xaaaa;
			KEY = 0;
			__asm volatile ("dsb" ::: "memory");
			return 1;
		}
		if (since(start) > 40000)
			break;
	}
	return 0;
}

static int level(unsigned port, unsigned pin, unsigned high) {
	// Compare pin mode, output latch and digital input. This cannot
	// establish the voltage or load on the far side of the driver.
	unsigned mode = REG32(port+4*(pin/8)) >> (4*(pin%8));
	return (mode & 15) == 2 && !!(REG32(port+12) & BIT(pin)) == high &&
		!!(REG32(port+8) & BIT(pin)) == high;
}

#if OPENQ5_REVISION >= 27
static int output_levels(int moving, int tool, int bed, int extruding) {
#else
static int levels(int moving, int tool, int bed) {
	const int extruding = 0;
#endif
	return level(GPIOC, 3, tool) && level(GPIOA, 0, bed) && level(GPIOB, 0, 0) &&
		level(GPIOE, 4, !moving) && level(GPIOE, 1, !moving) && level(GPIOB, 8, !moving) &&
		level(GPIOB, 3, !extruding) && level(GPIOA, 3, 1) && level(GPIOE, 3, 0) &&
		level(GPIOE, 0, 0) && level(GPIOB, 5, 0) && level(GPIOD, 6, 0) && level(GPIOA, 6, 0);
}

#if OPENQ5_REVISION >= 27
static int levels(int moving, int tool, int bed) {
	return output_levels(moving, tool, bed, 0);
}
#endif

static int clear_panel(Q5State *app) {
	diag_touch(&app->io);
	return !app->io.touch_error && !app->io.x && !app->io.y;
}

#ifndef OPENQ5_REFERENCE
static int direction_down(void) {
	return level(GPIOE, 2, 0) && level(GPIOB, 9, 0) && level(GPIOB, 4, 0);
}
#endif

#if OPENQ5_REVISION >= 8
// The command parser cannot run during one of these checks. Keep the
// result until the outputs have been disabled and checked again.
static Q5ColdScan scan;
static const char *reason;

static void reset_scan(void) {
	scan.windows = scan.single = scan.longest = scan.difference = 0;
#if OPENQ5_REVISION >= 20
	scan.slow = scan.late = scan.lag_us = 0;
#endif
	reason = "OK";
}

static int refuse(const char *error) {
	reason = error;
	return 0;
}

static int measure(Q5State *app) {
	unsigned start = micros();
#if OPENQ5_REVISION >= 18
	if (fast && !q5_bench_clock_ready())
		return refuse("CLOCK");
#endif
#if OPENQ5_REVISION >= 22
	// Read touch while ADC1 transfers the first eight pairs.
	const char *error = q5_cold_window(&scan, &app->io);
#else
	const char *error = q5_cold_window(&scan);
#endif
	if (error)
		return refuse(error);
	if (q5_rx_errors() || q5_rx_drops())
		return refuse("SERIAL");
#if OPENQ5_REVISION >= 22
	if (app->io.touch_error || app->io.x || app->io.y)
#else
	if (!clear_panel(app))
#endif
		return refuse("PANEL");
	unsigned span = since(start);
	if (span > scan.longest)
		scan.longest = span;
#if OPENQ5_REVISION >= 20
	if (fast && span > Q5_FAST_SCAN_US) {
		++scan.slow;
		if (span > Q5_SCAN_STOP_US)
			return refuse("FAST SAMPLE TIME");
	}
#elif OPENQ5_REVISION >= 18
	if (fast && span > Q5_FAST_SCAN_US)
		return refuse("FAST SAMPLE TIME");
#endif
	if (span >= 4000)
		return refuse("SAMPLE TIME");
	return 1;
}

static void scan_result(void) {
#if OPENQ5_REVISION >= 20
	char text[156];
#else
	char text[116];
#endif
	char *p = number(append(text, "WINDOWS "), scan.windows);
	p = number(append(p, " SINGLE "), scan.single);
	p = number(append(p, " MAXUS "), scan.longest);
	p = number(append(p, " D10 "), scan.difference);
#if OPENQ5_REVISION >= 20
	p = number(append(p, " SLOW "), scan.slow);
	p = number(append(p, " LATE "), scan.late);
	p = number(append(p, " LAGUS "), scan.lag_us);
#endif
	append(append(p, " GUARD "), reason);
	q5_line(text);
}

// Exercise the same cold ADC, touch and time checks without configuring
// direction pins, starting the watchdog or enabling any drivers.
static int locked_scan(Q5State *app) {
	reset_scan();
	unsigned start = micros();
	for (unsigned i = 1; i <= 160; ++i) {
		if (!measure(app))
			return 0;
		do {
			if (!q5_open_inputs())
				return refuse("INPUT");
			if (!usb_safe() || !levels(0, 0, 0))
				return refuse("IDLE PINS");
			if (q5_rx_take() != -1) {
				q5_stop(app);
				return refuse("SERIAL");
			}
		} while (since(start) < i*4000);
		if (since(start) > i*4000+1000)
			return refuse("DEADLINE");
	}
	return 1;
}

void q5_bench_sense(Q5State *app) {
	q5_line("CHECKING LOCKED");
	const char *error = check(app, 0, 1);
	if (error) {
		block(error);
		return;
	}
	q5_line("SAMPLING LOCKED");
	int ok = locked_scan(app);
	if (!usb_safe() || !levels(0, 0, 0))
		diag_fault();
	scan_result();
	if (!ok)
		block(reason);
	else
		q5_line("ok");
}
#else
#define refuse(error) 0
#endif

#ifdef OPENQ5_REFERENCE
#if OPENQ5_REVISION >= 18
// The clock switch and ADC calibration happen with all outputs locked.
// Run 160 checks at the requested cadence. A motion test also needs
// fresh heartbeat bytes in the new time domain before any driver enable.
static int fast_locked_scan(Q5State *app, unsigned *heartbeat) {
	reset_scan();
	if (!q5_bench_fast_clock())
		return refuse("CLOCK");
	fast = 1;
	unsigned start = micros(), received = q5_rx_count();
	if (heartbeat)
		*heartbeat = start;
	for (unsigned i = 1; i <= 160; ++i) {
#if OPENQ5_REVISION >= 20
		// Time each acquisition from its own start. Do not accumulate
		// overruns or shorten a later check to catch up.
		unsigned sample_start = micros();
#endif
		if (!measure(app))
			return 0;
		do {
			if (!q5_open_inputs())
				return refuse("INPUT");
			if (!usb_safe() || !levels(0, 0, 0))
				return refuse("IDLE PINS");
			if (heartbeat) {
				if (!connected(heartbeat))
					return refuse("LINK");
			} else if (q5_rx_take() != -1) {
				return refuse("SERIAL");
			}
#if OPENQ5_REVISION >= 20
		} while (since(sample_start) < Q5_FAST_STEP_US);
		if (since(sample_start) > Q5_FAST_STEP_US+Q5_STEP_SLACK_US)
#else
		} while (since(start) < i*Q5_FAST_STEP_US);
		if (since(start) > i*Q5_FAST_STEP_US+1000)
#endif
			return refuse("DEADLINE");
	}
#if OPENQ5_REVISION >= 20
	// A clock change invalidates the previous receive timestamp. Keep
	// the drivers off until the first fresh heartbeat, up to LINK_US.
	while (heartbeat && q5_rx_count() == received) {
		if (!connected(heartbeat))
			return refuse("LINK");
		if (!q5_open_inputs() || !usb_safe() || !levels(0, 0, 0))
			return refuse("FAST CHECK");
		if (!clear_panel(app))
			return refuse("PANEL");
	}
#endif
	if (heartbeat && (q5_rx_count() == received || !connected(heartbeat)))
		return refuse("LINK");
	if (!q5_bench_clock_ready() || !q5_open_inputs() || !usb_safe() || !levels(0, 0, 0))
		return refuse("FAST CHECK");
	return 1;
}
#endif

#if OPENQ5_REVISION >= 25
// A single PA0 grant exists only inside an approved, watchdog-armed
// request. Cold motion still requires all heater pins to read low.
static Q5Bed bed;
static unsigned next_log;
static char live[68];
static const char *pending;

static int heated(enum Q5Check which) {
	return which == BEDCHECK || which == HOTRINGS;
}

// Never wait for UART TX during motion. Queue a short status line and
// send at most one byte per fresh DMA window. Drain it after shutdown.
static int bed_progress(void) {
	if (bed.ms >= next_log && bed.loop.samples) {
		if (pending)
			return refuse("BED SERIAL");
		char *p = number(append(live, "HEAT MS:"), bed.ms);
		p = number(append(p, " T:"), bed.tool);
		p = number(append(p, " B:"), bed.bed);
		p = number(append(p, " ON:"), bed.on);
		p = number(append(p, " N:"), reference.grid.level.count);
		append(p, "\r\n");
		pending = live;
		next_log = bed.ms+(bed.check ? 1000 : 5000);
	}
	if (pending && (REG16(0x40004800) & BIT(7))) {
		REG16(0x40004804) = *pending++;
		if (!*pending)
			pending = 0;
	}
	return 1;
}

static int regulate_bed(int moving) {
	unsigned prior = bed.on;
	if (!levels(moving, 0, prior))
		return refuse("BED PINS");
	const char *error = q5_bed_update(&bed, micros(), scan.tool, scan.bed);
	if (error)
		return refuse(error);
	if (bed.on != prior) {
		BSRR(GPIOA) = bed.on ? BIT(0) : BIT(16);
		q5_bench_delay_us(5);
		if (!levels(moving, 0, bed.on))
			return refuse("BED PINS");
	}
	return bed_progress();
}

static int warm_bed(Q5State *app, unsigned *heartbeat, int check_only) {
	const char *error = q5_bed_begin(&bed, micros(), app->io.temperature[0],
		app->io.temperature[1], check_only);
	if (error)
		return refuse(error);
	while (bed.stage == Q5_BED_WARM) {
		unsigned start = micros(), previous = bed.loop.at;
		if (!measure(app))
			return 0;
		if (!connected(heartbeat))
			return refuse("LINK");
		if (!q5_open_inputs())
			return refuse("INPUT");
		if (!regulate_bed(0))
			return 0;
		// Only a fresh, accepted control sample can refresh the watchdog.
		if (bed.loop.at != previous) {
			if (DIVIDER != 2 || RELOAD != WATCH_RELOAD || (REG32(0xe0042004) & BIT(8)))
				return refuse("WATCHDOG");
			KEY = 0xaaaa;
		}
		do {
			if (!connected(heartbeat))
				return refuse("LINK");
			if (!q5_open_inputs())
				return refuse("INPUT");
			if (!levels(0, 0, bed.on))
				return refuse("BED PINS");
		} while (since(start) < 4000);
	}
	if (check_only)
		return (bed.stage == Q5_BED_COMPLETE && !bed.on) || refuse("BED CHECK");
	return bed.stage == Q5_BED_RUN || refuse("BED NOT READY");
}

// Called only after checking the physical output locks. Temperature
// extrema, average inputs and sample count cover the entire moving phase.
static void bed_report(void) {
	if (pending)
		usb_send(pending);
	char text[156];
	char *p = number(append(text, "BED MS:"), bed.ms);
	p = number(append(p, " BASE:"), bed.cold_bed);
	p = number(append(p, " T:"), bed.tool);
	p = number(append(p, " B:"), bed.bed);
	p = number(append(p, " PEAK:"), bed.peak);
	p = number(append(p, " ON:"), bed.fired);
	p = number(append(p, " RUN:"), bed.start);
	p = number(append(p, " MIN:"), bed.low);
	p = number(append(p, " MAX:"), bed.high);
	p = number(append(p, " SUM:"), bed.sum);
	p = number(append(p, " N:"), bed.count);
	number(append(p, " GAP:"), bed.gap);
	q5_line(text);
}
#endif

#if OPENQ5_REVISION >= 26
static Q5Hotend hotend;
static int fan_output;

static int nozzle_check(enum Q5Check which) {
#if OPENQ5_REVISION >= 27
	if (q5_feed_mm(which))
		return 1;
#endif
	return which == FANCHECK || which == HOTEND;
}

static int nozzle_pins(void) {
#if OPENQ5_REVISION >= 27
	if (feed_check.enabled)
		return output_levels(0, hotend.on, 0, 1) && level(GPIOB, 1, 0) && level(GPIOD, 3, 0);
#endif
	return levels(0, hotend.on, 0) && level(GPIOB, 1, hotend.fan);
}

#if OPENQ5_REVISION >= 27
static void disable_feed(void) {
	BSRR(GPIOB) = BIT(3);
	BSRR(GPIOD) = BIT(22);
	feed_check.enabled = 0;
}

static int feed_output(unsigned *start) {
	enum Q5FeedAction action = q5_feed_check_next(&feed_check, &hotend, scan.tool);
	if (action == Q5_FEED_WAIT)
		return 1;
	if (action == Q5_FEED_TEMP)
		return refuse("FEED TEMP");
	if (action == Q5_FEED_TIME)
		return refuse("FEED TIME");
	if (!nozzle_pins())
		return refuse("FEED PINS");
	if (action == Q5_FEED_ENABLE) {
		// With E0 still disabled, preload forward (inverted DIR) and
		// verify STEP idle. The first rising edge needs another scan.
		BSRR(GPIOD) = BIT(19);
		if (REG32(GPIOD+12) & BIT(3))
			return refuse("FEED DIR");
		pin_mode(GPIOD, 3, 2);
		q5_bench_delay_us(5);
		if (!level(GPIOD, 3, 0) || !nozzle_pins())
			return refuse("FEED DIR");
		BSRR(GPIOB) = BIT(19);
		feed_check.enabled = 1;
	} else if (action == Q5_FEED_PULSE) {
		BSRR(GPIOD) = BIT(6);
		q5_feed_record(&feed_check, &hotend);
		q5_bench_delay_us(5);
		int high = level(GPIOD, 6, 1);
		BSRR(GPIOD) = BIT(22);
		q5_bench_delay_us(5);
		if (!high || !nozzle_pins())
			return refuse("FEED PINS");
		if (feed_check.steps == q5_feed_count(&hotend))
			disable_feed();
	} else {
		return refuse("FEED STATE");
	}
	// Start a full interval after each output, never catch up on delay.
	*start = micros();
	q5_bench_delay_us(5);
	return nozzle_pins() || refuse("FEED PINS");
}

static void feed_report(void) {
	char text[96];
	char *p = number(append(text, "FEED STEPS:"), feed_check.steps);
	p = number(append(p, " START:"), feed_check.start);
	p = number(append(p, " END:"), feed_check.end);
	p = number(append(p, " MIN:"), feed_check.low);
	number(append(p, " MAX:"), feed_check.high);
	q5_line(text);
}
#endif

static int nozzle_progress(void) {
	if (hotend.loop.at >= next_log && hotend.loop.samples) {
		if (pending)
			return refuse("NOZ SERIAL");
		char *p = number(append(live, "NOZ MS:"), hotend.loop.at);
		p = number(append(p, " T:"), hotend.tool);
		p = number(append(p, " B:"), hotend.bed);
		p = number(append(p, " ST:"), hotend.stage);
		p = number(append(p, " PWM:"), hotend.loop.duty[0]);
		p = number(append(p, " FAN:"), hotend.fan);
		append(p, "\r\n");
		pending = live;
		next_log = hotend.loop.at+1000;
	}
	if (pending && (REG16(0x40004800) & BIT(7))) {
		REG16(0x40004804) = *pending++;
		if (!*pending)
			pending = 0;
	}
	return 1;
}

#if OPENQ5_REVISION >= 28
static const char *nozzle_phase(void) {
	switch (hotend.stage) {
	case Q5_NOZ_FAN: return "FAN TEST";
	case Q5_NOZ_COOL: return "COOLING";
	case Q5_NOZ_HOLD:
		if (hotend.feeding)
			return feed_check.steps == q5_feed_count(&hotend) ? "FEED DONE" :
#if OPENQ5_REVISION >= 29
				hotend.feeding == 10 ? "FEED 10 MM" :
#endif
				"FEED 1 MM";
		return "HOLDING";
	default:
		if (!hotend.loop.target[0] && (hotend.base > 2100 || hotend.tool > 2150))
			return "WAIT COOL";
		return hotend.stable ? "SETTLING" : "HEATING";
	}
}
#endif

// Keep the bootloader's PB1 mode until the requested test starts.
// PC3 and PB1 are mutually exclusive. Only a fixed feed may enable E0.
// The tower drivers and the bed heater stay off for all nozzle checks.
#if OPENQ5_REVISION >= 27
static int run_hotend(Q5State *app, unsigned *heartbeat, enum Q5Check which) {
	int fan = which == FANCHECK;
#else
static int run_hotend(Q5State *app, unsigned *heartbeat, int fan) {
#endif
#if OPENQ5_REVISION >= 28
	if (!q5_bench_display_fast())
		return refuse("LCD TIMING");
#endif
	reset_scan();
	BSRR(GPIOB) = BIT(17);
	if (REG32(GPIOB+12) & BIT(1))
		return refuse("FAN LATCH");
	pin_mode(GPIOB, 1, 2);
	fan_output = 1;
	q5_bench_delay_us(5);
	q5_hotend_start(&hotend, fan, micros());
#if OPENQ5_REVISION >= 27
	hotend.feeding = q5_feed_mm(which);
#endif
	for (;;) {
		unsigned start = micros(), previous = hotend.loop.at;
		unsigned prior = hotend.on, blower = hotend.fan;
		if (!measure(app))
			return 0;
		if (!connected(heartbeat))
			return refuse("LINK");
		if (!q5_open_inputs())
			return refuse("INPUT");
		if (!nozzle_pins())
			return refuse("NOZ PINS");
		int result = q5_hotend_tick(&hotend, micros(), 1, scan.tool, scan.bed);
		if (!result)
			return refuse(hotend.error);
		if ((fan && hotend.on) || (!fan && hotend.fan))
			return refuse("NOZ MODE");
		if (prior != hotend.on)
			BSRR(GPIOC) = hotend.on ? BIT(3) : BIT(19);
		if (blower != hotend.fan)
			BSRR(GPIOB) = hotend.fan ? BIT(1) : BIT(17);
		if (prior != hotend.on || blower != hotend.fan) {
			q5_bench_delay_us(5);
			if (!nozzle_pins())
				return refuse("NOZ PINS");
		}
#if OPENQ5_REVISION >= 27
		if (q5_feed_mm(which) && !feed_output(&start))
			return 0;
#endif
		if (result == 2)
			return 1;
		if (!nozzle_progress())
			return 0;
#if OPENQ5_REVISION >= 28
		if (hotend.loop.samples)
			q5_bench_live(hotend.loop.at, hotend.tool, hotend.bed, nozzle_phase());
#endif
		if (hotend.loop.at != previous) {
			if (DIVIDER != 2 || RELOAD != WATCH_RELOAD || (REG32(0xe0042004) & BIT(8)))
				return refuse("WATCHDOG");
			KEY = 0xaaaa;
		}
		do {
			if (!connected(heartbeat))
				return refuse("LINK");
			if (!q5_open_inputs())
				return refuse("INPUT");
			if (!nozzle_pins())
				return refuse("NOZ PINS");
		} while (since(start) < 4000);
	}
}

static void nozzle_report(void) {
	if (pending)
		usb_send(pending);
	char text[192];
	char *p = number(append(text, "NOZZLE MS:"), hotend.ms);
	p = number(append(p, " BASE:"), hotend.base);
	p = number(append(p, " T:"), hotend.tool);
	p = number(append(p, " B:"), hotend.bed);
	p = number(append(p, " PEAK:"), hotend.peak);
	p = number(append(p, " ON:"), hotend.fired);
	p = number(append(p, " FAN:"), hotend.blown);
	p = number(append(p, " HOLD:"), hotend.hold);
	p = number(append(p, " OFF:"), hotend.off);
	p = number(append(p, " MIN:"), hotend.low);
	p = number(append(p, " MAX:"), hotend.high);
	p = number(append(p, " SUM:"), hotend.sum);
	p = number(append(p, " N:"), hotend.count);
	p = number(append(p, " GAP:"), hotend.gap);
	number(append(p, " CUT:"), hotend.at_off);
	q5_line(text);
}
#endif

int q5_bench_pin(unsigned port, unsigned pin, unsigned high) {
	return level(port, pin, high);
}

int q5_bench_pins(int moving) {
#if OPENQ5_REVISION >= 25
	if (bed.stage == Q5_BED_RUN)
		return levels(moving, 0, bed.on);
#endif
	return levels(moving, 0, 0);
}

#if OPENQ5_REVISION >= 20
static void record_lag(unsigned interval, unsigned lag) {
	// Count a tick only once, including any planning before the edge.
	// The old homing limit was the smaller of one period and 1 ms.
	if (lag > 1000 || lag > interval)
		++scan.late;
	if (lag > scan.lag_us)
		scan.lag_us = lag;
}
#endif

// A complete tower reference is longer than the watchdog timeout.
// Refresh only after 32 groups of verified pulses. A stalled controller,
// bad sample, late tick, lost link or any failed check cannot refresh it.
#if OPENQ5_REVISION >= 25
static int run_reference(Q5State *app, unsigned *heartbeat, unsigned *done, enum Q5Check which) {
#else
static int run_reference(Q5State *app, unsigned *heartbeat, unsigned *done) {
#endif
#if OPENQ5_REVISION >= 18
	if (!fast_locked_scan(app, heartbeat))
		return 0;
#if OPENQ5_REVISION >= 27
	if (nozzle_check(which))
		return run_hotend(app, heartbeat, which);
#elif OPENQ5_REVISION >= 26
	if (nozzle_check(which))
		return run_hotend(app, heartbeat, which == FANCHECK);
#endif
#if OPENQ5_REVISION >= 25
	if (heated(which)) {
		reset_scan();
		if (!warm_bed(app, heartbeat, which == BEDCHECK))
			return 0;
		if (which == BEDCHECK)
			return 1;
		if (!connected(heartbeat) || !q5_open_inputs() || !clear_panel(app))
			return refuse("BED HANDOFF");
	}
#endif
	reset_scan();
	unsigned fraction = 0;
#endif
	unsigned start = micros(), prior = start, progress = 0;
#if OPENQ5_REVISION >= 11
	unsigned previous = start, total = 0;
#if OPENQ5_REVISION >= 15
	unsigned measuring = 0;
#endif
#endif
	const char *error = q5_reference_start(&reference);
	if (error)
		return refuse(error);
#if OPENQ5_REVISION >= 13
	while (reference.home.phase != Q5_HOME_DONE || reference.travel_us) {
		unsigned interval = reference.travel_us ? reference.travel_us : reference.home.delay_us, now, elapsed;
#else
	while (reference.home.phase != Q5_HOME_DONE) {
		unsigned interval = reference.home.delay_us, now, elapsed;
#endif
		if (!measure(app))
			return 0;
#if OPENQ5_REVISION >= 25
		if (which == HOTRINGS) {
			if (bed.stage != Q5_BED_RUN || !connected(heartbeat))
				return refuse("BED LINK");
			if (!regulate_bed(1))
				return 0;
		}
#endif
		do {
			if (!connected(heartbeat))
				return refuse("LINK");
			error = q5_reference_poll(&reference);
			if (error)
				return refuse(error);
			now = micros();
#if OPENQ5_REVISION >= 11
			// Sum short intervals across the 24-bit timer wraps. At
			// 80 steps/mm even 232 mm up and 10 mm down fit in 120 s.
#if OPENQ5_REVISION >= 18
			// Retain fractional microseconds across polls and wraps
			// of the 24-bit AHB/8 counter.
			fraction += (previous-now) & Q5_COUNTER_MASK;
			total += fraction/Q5_FAST_TICKS;
			fraction %= Q5_FAST_TICKS;
#else
			total += (previous-now) & 0xffffff;
#endif
			previous = now;
#if OPENQ5_REVISION >= 16
			// All surveys need 29,604 transfer groups. The 208-point
			// route adds 191,217 XY and at most 249,600 probe groups.
			// Keep the total separate from the per-step deadline.
			if (!measuring && (reference.center.phase == Q5_CENTER_DOWN || reference.grid.stage)) {
				measuring = reference.grid.stage ? 2 : 1;
				total = 0;
			}
			if (total >= (measuring == 2 ? Q5_GRID_BUDGET_US : measuring ? 200000000u : 120000000u))
#elif OPENQ5_REVISION >= 15
			// The separate center stroke can take 30,484 groups at
			// 5 ms each. Start its timer only at the verified handoff.
			if (!measuring && reference.center.phase == Q5_CENTER_DOWN) {
				measuring = 1;
				total = 0;
			}
			if (total >= (measuring ? 200000000u : 120000000u))
#else
			if (total >= 120000000)
#endif
#else
			if (((start-now) & 0xffffff) >= 14000000)
#endif
				return refuse("TOTAL TIME");
#if OPENQ5_REVISION >= 18
			elapsed = ((prior-now) & Q5_COUNTER_MASK)/Q5_FAST_TICKS;
#else
			elapsed = (prior-now) & 0xffffff;
#endif
		} while (elapsed < interval);
#if OPENQ5_REVISION >= 20
		unsigned before = *done;
		reference.lag_us = elapsed-interval;
		if (reference.lag_us > Q5_STEP_SLACK_US) {
			record_lag(interval, reference.lag_us);
			return refuse("DEADLINE");
		}
#else
		if (elapsed > interval+1000)
			return refuse("DEADLINE");
#endif
		if (!connected(heartbeat))
			return refuse("LINK");
#if OPENQ5_REVISION >= 16
		reference.interval_start = prior;
#endif
		error = q5_reference_tick(&reference, elapsed, done);
#if OPENQ5_REVISION >= 20
		record_lag(interval, reference.lag_us);
#endif
		if (error)
			return refuse(error);
#if OPENQ5_REVISION >= 20
		// The planner may have taken time after the tick was due. Start
		// the next period at the real edge, even on a ramp or slow seek.
		// A stationary observation has no new edge.
		prior = *done == before ? now : q5_bench_last_edge();
		if (since(prior) > interval+Q5_STEP_SLACK_US)
#elif OPENQ5_REVISION >= 18
		prior = now;
		if (since(now) > interval)
#else
		// Start the next interval after both step ports have returned
		// low. A busy UART just before a pulse must not shorten the next gap.
		prior = micros();
		if (((now-prior) & 0xffffff) > interval)
#endif
			return refuse("DEADLINE");
		if (!connected(heartbeat))
			return refuse("LINK");
		if (*done-progress == 32) {
			if (DIVIDER != 2 || RELOAD != WATCH_RELOAD ||
					(REG32(0xe0042004) & BIT(8)))
				return refuse("WATCHDOG");
			KEY = 0xaaaa;
			progress = *done;
		}
	}
#if OPENQ5_REVISION >= 25
	if (!q5_bench_pins(1))
#else
	if (!levels(1, 0, 0))
#endif
		return refuse("FINAL PINS");
	return q5_open_inputs() || refuse("FINAL INPUT");
}
#else
// This direction check starts and ends with an unknown position.
// There is no upward move, automatic return or position assignment.
static int lower(Q5State *app, unsigned *heartbeat, unsigned *done) {
	Q5DDA dda;
#ifdef OPENQ5_DESCENT
	enum { STEPS = 160, INTERVAL = 4000 };
#else
	enum { STEPS = 40, INTERVAL = 10000 };
#endif
	const Q5Segment down = {{-STEPS, -STEPS, -STEPS}, INTERVAL*STEPS};
	if (!q5_dda_begin(&dda, &down) || dda.direction || dda.count != STEPS)
		return refuse("PLAN");
	BSRR(GPIOE) = BIT(2+16);
	BSRR(GPIOB) = BIT(9+16) | BIT(4+16);
	pin_mode(GPIOE, 2, 2);
	pin_mode(GPIOB, 9, 2);
	pin_mode(GPIOB, 4, 2);
	diag_delay_us(10);
	if (!direction_down())
		return refuse("DIRECTION");
	if (!levels(0, 0, 0))
		return refuse("IDLE PINS");
	if (!q5_open_inputs())
		return refuse("INPUT");
	if (!connected(heartbeat))
		return refuse("LINK");
	BSRR(GPIOE) = BIT(4+16) | BIT(1+16);
	BSRR(GPIOB) = BIT(8+16);
	unsigned start = micros();
	unsigned deadline = 0;
	while (*done < STEPS) {
		unsigned mask;
		unsigned interval = q5_dda_next(&dda, &mask);
		if (interval != INTERVAL || mask != 7)
			return refuse("PLAN");
		deadline += interval;
#if OPENQ5_REVISION >= 8
		if (!measure(app))
			return 0;
#else
#ifdef OPENQ5_DESCENT
		if (!q5_cold_pair() || q5_rx_errors() || q5_rx_drops())
			return 0;
#endif
		if (!clear_panel(app))
			return 0;
#endif
		do {
			if (!q5_open_inputs())
				return refuse("INPUT");
			if (!connected(heartbeat))
				return refuse("LINK");
			if (!direction_down())
				return refuse("DIRECTION");
			if (!levels(1, 0, 0))
				return refuse("ACTIVE PINS");
		} while (since(start) < deadline);
		if (since(start) > deadline+1000)
			return refuse("DEADLINE");
		if (!connected(heartbeat))
			return refuse("LINK");
		if (!q5_open_inputs())
			return refuse("INPUT");
		BSRR(GPIOE) = BIT(3) | BIT(0);
		BSRR(GPIOB) = BIT(5);
		diag_delay_us(5);
#ifdef OPENQ5_DESCENT
		int high = level(GPIOE, 3, 1) && level(GPIOE, 0, 1) && level(GPIOB, 5, 1);
#endif
		BSRR(GPIOE) = BIT(3+16) | BIT(0+16);
		BSRR(GPIOB) = BIT(5+16);
		++*done;
#ifdef OPENQ5_DESCENT
		diag_delay_us(5);
		if (!high)
			return refuse("STEP HIGH");
		if (!levels(1, 0, 0))
			return refuse("STEP LOW");
		if (!direction_down())
			return refuse("DIRECTION");
		if (!q5_open_inputs())
			return refuse("INPUT");
		if (!connected(heartbeat))
			return refuse("LINK");
#endif
	}
	diag_delay_us(10);
#if OPENQ5_REVISION >= 8
	if (!q5_open_inputs())
		return refuse("INPUT");
	if (!levels(1, 0, 0))
		return refuse("FINAL PINS");
	return 1;
#else
	return q5_open_inputs() && levels(1, 0, 0);
#endif
}

#endif

#if OPENQ5_REVISION < 7
// The two pulses are mutually exclusive. There is no temperature
// setpoint. Stop on a bad channel, a sharp change or a missed deadline.
static int heat(Q5State *app, unsigned *heartbeat, int tool, unsigned *done) {
	unsigned port = tool ? GPIOC : GPIOA, pin = tool ? 3 : 0;
	unsigned limit = tool ? 400000 : 700000;
	int before[2] = {app->io.temperature[0], app->io.temperature[1]};
	unsigned start = micros();
	BSRR(port) = BIT(pin);
	diag_delay_us(5);
	int ok = 0;
	for (;;) {
		if (!connected(heartbeat) || !q5_open_inputs() || !levels(0, tool, !tool) || !clear_panel(app))
			break;
		unsigned now = since(start);
		if (now >= limit-40000) {
			ok = now <= limit;
			break;
		}
		q5_sense(app);
		int t = app->io.temperature[0]-before[0], b = app->io.temperature[1]-before[1];
		if (!q5_cold(app) || t < -20 || t > (tool ? 40 : 20) || b < -20 || b > 20 ||
				since(start)-now > 40000)
			break;
	}
	BSRR(port) = BIT(pin+16);
	*done = since(start);
	return ok && *done <= limit;
}
#endif

#if OPENQ5_REVISION >= 16
#if OPENQ5_REVISION >= 22
static int ring_check(enum Q5Check which) {
#if OPENQ5_REVISION >= 25
	return which == RINGS || which == HOTRINGS;
#else
	return which == RINGS;
#endif
}

static int survey_check(enum Q5Check which) {
	return which == GRID || ring_check(which);
}
#else
#define survey_check(which) ((which) == GRID)
#endif

static void grid_report(const Q5GridCycle *g, int ok) {
	char text[104];
#if OPENQ5_REVISION >= 22
	char *p = number(append(text, g->route.rings ? "RINGS IN:" : "GRID IN:"), g->approach);
#else
	char *p = number(append(text, "GRID IN:"), g->approach);
#endif
	p = number(append(p, " XY:"), g->xy);
	p = number(append(p, " DOWN:"), g->down);
	p = number(append(p, " UP:"), g->up);
	p = number(append(p, " OUT:"), g->lift);
	number(append(p, " COUNT:"), ok ? g->level.count : 0);
	q5_line(text);
	if (!ok)
		return;
#if OPENQ5_REVISION >= 22
	if (g->route.rings) {
		unsigned index = 0;
		for (unsigned row = 0; row < 10; ++row) {
			p = number(append(text, "ROW "), row);
			for (unsigned col = 0; col < 10; ++col)
				p = number(append(p, col ? " " : " Z:"), q5_rings_height(g, index++));
			q5_line(text);
		}
		for (unsigned radius = 83; radius <= 95; radius += 6) {
			for (unsigned block = 0; block < 4; ++block) {
				p = number(append(text, "RING "), radius);
				p = number(append(p, " "), block);
				for (unsigned col = 0; col < 9; ++col)
					p = number(append(p, col ? " " : " Z:"), q5_rings_height(g, index++));
				q5_line(text);
			}
		}
		return;
	}
#endif
	const Q5Map *map = &g->draft.map[g->draft.active];
	for (unsigned row = 0; row < Q5_GRID_SIZE; ++row) {
		p = number(append(text, "ROW "), row);
		for (unsigned col = 0; col < Q5_GRID_SIZE; ++col) {
			int z = g->level.nominal+map->height[row*Q5_GRID_SIZE+col];
			p = number(append(p, col ? " " : " Z:"), z);
		}
		q5_line(text);
	}
}
#endif

static _Noreturn void finish(Q5State *app, int ok, enum Q5Check which, unsigned done) {
#if OPENQ5_REVISION >= 26
	if (nozzle_check(which)) {
		BSRR(GPIOC) = BIT(19);
		BSRR(GPIOB) = BIT(17);
#if OPENQ5_REVISION >= 27
		if (q5_feed_mm(which))
			disable_feed();
#endif
	}
#endif
#if OPENQ5_REVISION >= 25
	if (heated(which))
		BSRR(GPIOA) = BIT(16);
#endif
	q5_stop(app);
#if OPENQ5_REVISION >= 18
	diag_delay_us(10*Q5_FAST_TICKS);
#else
	diag_delay_us(10);
#endif
	if (!usb_safe() || !levels(0, 0, 0))
		diag_fault();
#if OPENQ5_REVISION >= 26
	if (nozzle_check(which)) {
		if (fan_output && !level(GPIOB, 1, 0))
			diag_fault();
		if (ok && (done || hotend.stage != Q5_NOZ_DONE || hotend.on || hotend.fan ||
				hotend.loop.target[0] || hotend.loop.duty[0] || !fan_output))
			ok = refuse("NOZ FINAL");
		nozzle_report();
#if OPENQ5_REVISION >= 27
		if (q5_feed_mm(which)) {
			done = feed_check.steps;
#if OPENQ5_REVISION >= 29
			if (ok && done != Q5_FEED_STEPS*q5_feed_mm(which))
#else
			if (ok && done != Q5_FEED_STEPS)
#endif
				ok = refuse("FEED FINAL");
			feed_report();
		}
#endif
		scan_result();
	}
#endif
#if OPENQ5_REVISION >= 25
	if (heated(which)) {
		if (ok && (which == BEDCHECK ? (done || bed.stage != Q5_BED_COMPLETE || bed.on) :
				(bed.stage != Q5_BED_RUN || !bed.count || bed.ms-bed.loop.at > 125)))
			ok = refuse("BED FINAL");
		bed_report();
		if (which == BEDCHECK)
			scan_result();
	}
#endif
#if OPENQ5_REVISION >= 23
	if (which == TIMER && ok)
		q5_bench_report_clock();
#endif
#if OPENQ5_REVISION >= 18
	if (which == TIMER)
		scan_result();
#endif
#ifdef OPENQ5_REFERENCE
#if OPENQ5_REVISION >= 16
#if OPENQ5_REVISION >= 22
	if (survey_check(which) && ok && reference.grid.route.rings != (unsigned)ring_check(which))
		ok = refuse("GRID MODE");
#endif
	if (survey_check(which) && ok && (!q5_grid_complete(&reference.grid) || !q5_open_inputs()))
		ok = refuse("GRID FINAL");
	if (which == REFERENCE || which == CENTER || survey_check(which)) {
#elif OPENQ5_REVISION >= 15
	if (which == REFERENCE || which == CENTER) {
#else
	if (which == REFERENCE) {
#endif
		q5_reference_report(&reference);
#if OPENQ5_REVISION >= 16
		if (survey_check(which))
			grid_report(&reference.grid, ok);
#endif
#if OPENQ5_REVISION >= 18
		q5_bench_report_time();
#endif
		scan_result();
	}
	const char *label = which == TIMER ? "TIMER " : "GROUPS ";
#elif defined(OPENQ5_DESCENT)
#if OPENQ5_REVISION >= 8
	if (which == LOWER)
		scan_result();
#endif
	const char *label = which == TIMER ? "TIMER " : "STEPS ";
#else
	if (done && (which == NOZZLE || which == BED)) {
		q5_sense(app);
		q5_line(app->io.tool);
		q5_line(app->io.bed);
	}
	const char *label = which == TIMER ? "TIMER " : which == LOWER ? "STEPS " : "HEAT US ";
#endif
	char result[72];
	char *p = append(result, ok ? "DONE " : "ABORT ");
	p = number(append(p, label), done);
	append(p, " LOCKED RESET");
	q5_line(result);
	// No command parser or return to USB1 with a live watchdog.
	for (;;)
		if (!usb_safe())
			diag_fault();
}

void q5_bench_request(Q5State *app, enum Q5Check which) {
	q5_line("CHECKING LOCKED");
#ifdef Q5_USB_CLEAN
	int cleaning = which == CLEAN_NOZZLE;
	if (cleaning)
		which = HOTEND;
#endif
#if OPENQ5_REVISION >= 28
	int warm = q5_feed_mm(which) || which == HOTEND || which == TIMER;
#else
	int warm = 0;
#endif
#if OPENQ5_REVISION >= 27
	const char *error = check(app, q5_feed_mm(which) ? 4 : ring_check(which) ? 3 : which == GRID ? 2 : 0, warm);
#elif OPENQ5_REVISION >= 22
	const char *error = check(app, ring_check(which) ? 3 : which == GRID ? 2 : 0, warm);
#elif OPENQ5_REVISION >= 16
	const char *error = check(app, which == GRID ? 2 : 0, warm);
#else
	const char *error = check(app, 0, warm);
#endif
	if (error || !levels(0, 0, 0) || (REG32(0xe0042004) & BIT(8)) || !clear_panel(app)) {
		block(error ? error : "PIN OR PANEL");
		return;
	}
	if (which == TIMER) {
		// Clear the old reset flags so the next reading can be attributed
		// to this test if the SD loader preserves the reset cause.
		RESET_STATUS |= BIT(24);
		int ready = watchdog();
#if OPENQ5_REVISION >= 18
		reset_scan();
		ready = ready ? fast_locked_scan(app, 0) : refuse("WATCHDOG");
#endif
		finish(app, ready, TIMER, 0);
	}
#if OPENQ5_REVISION >= 7
	// A locked watchdog check must have reset the board first.
	if (!(RESET_STATUS & BIT(29))) {
		block("WATCHDOG CHECK");
		return;
	}
#if OPENQ5_REVISION >= 15
#if OPENQ5_REVISION >= 16
	if (which == CENTER || survey_check(which)) {
#else
	if (which == CENTER) {
#endif
		// An unplugged active-low probe reads open. Check a manual
		// press and release since boot before asking for local approval.
		const Q5Switches *sw = &app->switches;
		if (!sw->hits[3] || sw->hits[3] != sw->releases[3] || sw->stable || sw->prior) {
			block("CHECK PROBE");
			return;
		}
		if (!reference.center.valid) {
			block("CENTER PROFILE");
			return;
		}
#if OPENQ5_REVISION >= 16
		reference.center.requested = which == CENTER;
#else
		reference.center.requested = 1;
#endif
#if OPENQ5_REVISION >= 26
	} else if (which != REFERENCE && which != BEDCHECK && !nozzle_check(which)) {
#elif OPENQ5_REVISION >= 25
	} else if (which != REFERENCE && which != BEDCHECK) {
#else
	} else if (which != REFERENCE) {
#endif
#elif defined(OPENQ5_REFERENCE)
	if (which != REFERENCE) {
#else
	if (which != LOWER) {
#endif
#else
	if (which != LOWER && which != NOZZLE && which != BED) {
#endif
		block("MODE");
		return;
	}
#if OPENQ5_REVISION >= 8
	q5_line("SAMPLING LOCKED");
	if (!locked_scan(app)) {
		q5_stop(app);
		scan_result();
		block(reason);
		return;
	}
	reset_scan();
#endif
	unsigned heartbeat;
#ifdef Q5_USB_CLEAN
	if (cleaning) {
		q5_bench_screen(CLEAN_NOZZLE);
		q5_bench_running();
		if (!clean_link(app, &heartbeat)) {
			q5_stop(app);
			q5_bench_exit();
			block(panel_error);
			return;
		}
	} else
#endif
	{
		q5_bench_screen(which);
		if (!permission(app, &heartbeat, warm)) {
			q5_stop(app);
			q5_bench_exit();
#if OPENQ5_REVISION >= 11
			block(panel_error);
#else
			block("CANCELLED");
#endif
			return;
		}
		q5_bench_running();
	}
	q5_sense(app);
	if (!start_temperature(app, warm) || !q5_open_inputs() || !levels(0, 0, 0) || !clear_panel(app) ||
			!connected(&heartbeat)) {
		q5_stop(app);
		q5_bench_exit();
		block("STATE CHANGED");
		return;
	}
	q5_line(app->io.tool);
	q5_line(app->io.bed);
#if OPENQ5_REVISION >= 7
	// Do not accept the previous test's flag as evidence for this one.
	RESET_STATUS |= BIT(24);
	if (RESET_STATUS & BIT(29)) {
		q5_stop(app);
		q5_bench_exit();
		block("RESET FLAGS");
		return;
	}
#endif
	q5_line("START");
	unsigned done = 0;
#if OPENQ5_REVISION >= 8
	int ok = 1;
	if (!watchdog())
		ok = refuse("WATCHDOG");
	else if (!connected(&heartbeat))
		ok = refuse("LINK");
	else if (!q5_open_inputs())
		ok = refuse("INPUT");
	else if (!levels(0, 0, 0))
		ok = refuse("IDLE PINS");
#else
	int ok = watchdog() && connected(&heartbeat) && q5_open_inputs() && levels(0, 0, 0);
#endif
	if (ok) {
#if OPENQ5_REVISION >= 25
		ok = run_reference(app, &heartbeat, &done, which);
#elif defined(OPENQ5_REFERENCE)
		ok = run_reference(app, &heartbeat, &done);
#elif defined(OPENQ5_DESCENT)
		ok = lower(app, &heartbeat, &done);
#else
		ok = which == LOWER ? lower(app, &heartbeat, &done) : heat(app, &heartbeat, which == NOZZLE, &done);
#endif
	}
	finish(app, ok, which, done);
}
