// Time the real planner through TIM2 CC1. No channel output or alternate
// function pin is enabled. Record each event in RAM instead of pulsing GPIO.
#include "timing.h"
#include "pulse_clock.h"
#include "controller.h"
#include "bench.h"
#include "serial.h"

#define TIM2 0x40000000u
#define TCR1 REG32(TIM2)
#define TDIER REG32(TIM2+0x0c)
#define TSR REG32(TIM2+0x10)
#define TEGR REG32(TIM2+0x14)
#define TCCMR1 REG32(TIM2+0x18)
#define TCCER REG32(TIM2+0x20)
#define TCNT REG32(TIM2+0x24)
#define TPSC REG32(TIM2+0x28)
#define TARR REG32(TIM2+0x2c)
#define TCCR1 REG32(TIM2+0x34)
#define RESET1 REG32(RCC+0x10)
#define ISER0 REG32(0xe000e100)
#define ICER0 REG32(0xe000e180)
#define ICPR0 REG32(0xe000e280)
#define PRIORITY28 (*(volatile uint8_t *)0xe000e41cu)
#define TIMER_IRQ BIT(28)
#define CC1 BIT(1)
#define TICKS REG32(0xe000e018)

enum Phase { TIMER_IDLE, QUEUED, PRIMING, ACTIVE, FINISH, COMPLETE, FAILED };
static volatile enum Phase phase;
enum Example { EXAMPLE_PATH, EXAMPLE_FAST, EXAMPLE_ARC };
static unsigned example, start, epoch, steps[4], elapsed, peak, refills, samples;
static volatile unsigned sampled;
static Q5PulseClock clock;
static Q5PulseQueue queue;
static Q5Executor run;
static Q5Machine machine;
static const char *issue;

int q5_timing_busy(void) {
	return phase >= QUEUED && phase <= FINISH;
}

static unsigned micros(void) {
	return (start-TICKS) & Q5_CLOCK_MASK;
}

static void halt(void) {
	TDIER = 0;
	TCR1 = 0;
	TSR = 0;
	ICER0 = TIMER_IRQ;
	ICPR0 = TIMER_IRQ;
	__asm volatile ("dsb" ::: "memory");
	phase = FINISH;
}

// Only the IRQ consumes events. All geometry, EEPROM access, ADC work,
// serial messages and display updates remain in the foreground.
void q5_tim2_irq(void) {
	if (phase != ACTIVE) {
		ICER0 = TIMER_IRQ;
		ICPR0 = TIMER_IRQ;
		return;
	}
	unsigned at = micros();
	unsigned status = TSR;
	TSR = 0;
	if (!(status & CC1) || TCCER || at-sampled > 125000 || at > 4000000) {
		q5_clock_abort(&clock, at-sampled > 125000 ? Q5_PULSE_COLD : Q5_PULSE_LATE);
		halt();
		return;
	}
	enum Q5ClockMode mode = q5_clock_at(&clock, at-epoch, q5_open_inputs() ? 0 : 1, 0);
	if (mode == Q5_CLOCK_EVENT) {
		unsigned mask = clock.step;
		// Reject any extruder event, including one with no tower step.
		if (mask & ~7u) {
			q5_clock_abort(&clock, Q5_PULSE_BAD_PLAN);
			halt();
			return;
		}
#if OPENQ5_REVISION >= 6
		// These three additions run at every event, up to 5 kHz.
		#pragma clang loop unroll(full)
#endif
		for (unsigned i = 0; i < 3; ++i)
			steps[i] += (mask >> i) & 1;
		mode = q5_clock_ack(&clock, micros()-epoch, mask, q5_open_inputs() ? 0 : 1);
	}
	if (mode == Q5_CLOCK_WAIT) {
		TCCR1 = clock.compare;
		unsigned ahead = (clock.compare-TCNT) & 65535;
		if (ahead < 8 || ahead > Q5_CLOCK_SLICE) {
			q5_clock_abort(&clock, Q5_PULSE_LATE);
			halt();
		}
	} else {
		halt();
	}
	unsigned used = micros()-at;
	elapsed = at-epoch+used;
	if (used > peak)
		peak = used;
}

static void close_timer(void) {
	// Interrupt delivery has stopped. Tear down the peripheral before
	// any handoff to USB1 or a caller that gates the APB1 clock.
	RESET1 |= BIT(0);
	RESET1 &= ~BIT(0);
	APB1 &= ~BIT(0);
}

void q5_timing_cancel(void) {
	if (!q5_timing_busy())
		return;
	mask_irqs();
	if (phase == ACTIVE)
		halt();
	if (phase == FINISH)
		close_timer();
	if (queue.exec) {
		q5_clock_abort(&clock, Q5_PULSE_STOP);
		q5_pulses_end(&queue, 0, Q5_HOME_CANCEL);
	}
	issue = "CANCELLED";
	phase = FAILED;
	unmask_irqs();
}

static const char *prepare(Q5State *app) {
	if (app->stopped || app->trial || !usb_safe() || !q5_open_inputs() ||
			REG32(RCC+4) != 0 || (REG32(0xe000e010) & 7) != 1 ||
			REG32(0xe000e014) != Q5_CLOCK_MASK || (APB1 & BIT(0)))
		return "BOARD";
	const char *error = q5_inspect_settings(&machine);
	if (error)
		return error;
	Q5HeatGain gain[2];
	if (!q5_saved_heat(gain))
		return "HEAT SETTINGS";
	Q5Point position = {0, 0, 10*Q5_UNITS};
	if (!q5_exec_init(&run, &machine, gain, 0, 400, 0) ||
			!q5_locate(&run.position, &run.delta, &machine, &position))
		return "GEOMETRY";
	q5_sense(app);
	if (!q5_cold(app) || !q5_exec_sample(&run, 0, app->io.temperature[0], app->io.temperature[1], 0))
		return "SENSOR";
	// Wait for two more independent ADC pairs in the foreground.
	start = TICKS;
	sampled = 0;
	samples = 1;
	return 0;
}

static const char *path(void) {
	unsigned now = sampled/1000;
	// Only these fixed, non-extruding examples can enter the queue.
	const char *line = example ? "G1 Z50 F12000\n" : "G1 X18 Y-5 Z9 F1800\n";
#ifdef OPENQ5_ARCS
	if (example == EXAMPLE_ARC)
		line = "M220 S150\nG3 I4 F1200\n";
#endif
	while (*line)
		if (!q5_exec_byte(&run, now, *line++))
			return "PATH";
	if (run.travel.extrusion || !q5_pulses_begin(&queue, &run) ||
			!q5_pulses_fill(&queue, Q5_PULSES, now))
		return "QUEUE";
	if (micros()-sampled > 100000)
		return "PLAN DEADLINE";
	clock.mode = Q5_CLOCK_OFF;
	if (!q5_clock_begin(&clock, &queue, 0))
		return "TIMER";
	if (!usb_safe() || !q5_open_inputs() || q5_rx_errors() || q5_rx_drops())
		return "INPUTS";
	return 0;
}

static void arm(void) {
	mask_irqs();
	ICER0 = TIMER_IRQ;
	APB1 |= BIT(0);
	(void)APB1;
	RESET1 |= BIT(0);
	RESET1 &= ~BIT(0);
	TCR1 = BIT(2); // URS. Do not request an interrupt on software update.
	TDIER = TCCER = TCCMR1 = 0;
	TPSC = 7;
	TARR = 65535;
	TEGR = BIT(0);
	TCCR1 = clock.compare;
	TSR = 0;
	ICPR0 = TIMER_IRQ;
	PRIORITY28 = 0x40; // above USART3
	TDIER = CC1;
	ISER0 = TIMER_IRQ;
	phase = ACTIVE;
	epoch = micros();
	TCR1 = BIT(2) | BIT(0);
	unmask_irqs();
}

static void fail(const char *error) {
	q5_timing_cancel();
	issue = error;
	phase = FAILED;
}

#if OPENQ5_REVISION >= 7
// The full scan needs time even if a status line is already in flight.
// The check must never send a line of its own. It can run between lines
// or while the receiver waits for a partial request.
static unsigned longest_gap, longest_scan, during_io;

static int sample_due(Q5State *app, unsigned *now, int serial) {
	unsigned age = *now-sampled;
	if (age < 95000)
		return 1;
	if (age > 125000 || *now > 4000000) {
		fail("DEADLINE");
		return 0;
	}
	unsigned begin = *now;
	q5_sense(app);
	*now = micros();
	age = *now-sampled;
	if (age > longest_gap)
		longest_gap = age;
	if (*now-begin > longest_scan)
		longest_scan = *now-begin;
	if (age > 125000 || *now > 4000000) {
		fail("DEADLINE");
		return 0;
	}
	if (!q5_cold(app) || !q5_exec_sample(&run, *now/1000, app->io.temperature[0],
			app->io.temperature[1], 0)) {
		fail("SENSOR");
		return 0;
	}
	sampled = *now;
	++samples;
	during_io += serial;
	return 1;
}

void q5_timing_io(Q5State *app) {
	if (phase == PRIMING || phase == ACTIVE) {
		unsigned now = micros();
		sample_due(app, &now, 1);
	}
}

static void ages(void) {
	char line[88];
	char *p = number(append(line, "SAMPLE GAP US "), longest_gap);
	p = number(append(p, " READ US "), longest_scan);
	number(append(p, " DURING IO "), during_io);
	q5_line(line);
}
#endif

void q5_timing_service(Q5State *app) {
	if (phase == QUEUED) {
		const char *error = prepare(app);
		if (error)
			fail(error);
		else
			phase = PRIMING;
		return;
	}
	if (phase == PRIMING || phase == ACTIVE) {
		if (!usb_safe() || app->stopped || app->trial || q5_rx_errors() || q5_rx_drops()) {
			fail("INHIBIT");
			return;
		}
		unsigned now = micros();
#if OPENQ5_REVISION >= 7
		if (!sample_due(app, &now, 0))
			return;
#else
		if (now > 4000000 || now-sampled > 125000) {
			fail("DEADLINE");
			return;
		}
		if (now-sampled >= 95000) {
			q5_sense(app);
			now = micros();
			if (!q5_cold(app) || !q5_exec_sample(&run, now/1000, app->io.temperature[0],
					app->io.temperature[1], 0)) {
				fail("SENSOR");
				return;
			}
			sampled = now;
			++samples;
		}
#endif
		if (phase == PRIMING) {
			if (samples >= 3) {
				const char *error = path();
				if (error)
					fail(error);
				else
					arm();
			}
			return;
		}
		if (q5_pulses_count(&queue) <= Q5_PULSES-16 && !queue.sealed) {
			++refills;
			if (!q5_pulses_fill(&queue, 16, now/1000) && phase == ACTIVE) {
				fail("REFILL");
				return;
			}
		}
	}
	if (phase == FINISH) {
		close_timer();
		int done = q5_pulses_end(&queue, micros()/1000, q5_open_inputs() ? 0 : 1);
		if (!done || clock.mode != Q5_CLOCK_DONE || !usb_safe() || run.mode != Q5_RUN_IDLE) {
			issue = "INTERRUPT";
			phase = FAILED;
		} else {
			phase = COMPLETE;
		}
	}
}

static void send_report(const Q5PulseClock *ticks, const unsigned *duration, const unsigned *cost,
		const unsigned totals[4], const unsigned *fault) {
	const char *state = issue ? issue : phase == COMPLETE ? "COMPLETE" :
		phase == TIMER_IDLE ? "READY" : "RUNNING";
#if OPENQ5_REVISION >= 7
	// The serial loop can collect another pair before the last line.
	unsigned pairs = samples;
#endif
	char line[116];
	const char *name = example ? "TIMING ONLY FAST / " : "TIMING ONLY PATH / ";
#ifdef OPENQ5_ARCS
	if (example == EXAMPLE_ARC)
		name = "TIMING ONLY ARC / ";
#endif
	append(append(line, name), state);
	q5_line(line);
	char *p = number(append(line, "EVENTS "), ticks->events);
	p = number(append(p, " IRQ "), ticks->interrupts);
	p = number(append(p, " US "), *duration);
	p = number(append(p, " LATE "), ticks->worst_us);
	number(append(p, " ISR "), *cost);
	q5_line(line);
	p = append(line, "MODEL STEPS XYZE");
	for (unsigned i = 0; i < 4; ++i)
		p = number(append(p, " "), totals[i]);
	q5_line(line);
	p = number(append(line, "REFILLS "), refills);
#if OPENQ5_REVISION >= 7
	p = number(append(p, " SAMPLES "), pairs);
#else
	p = number(append(p, " SAMPLES "), samples);
#endif
	number(append(p, " FAULT "), *fault);
	q5_line(line);
}

static void report(void) {
#if OPENQ5_REVISION >= 6
	// TIM2 can fire between any two UART writes. Freeze only the values
	// that the interrupt changes. Do all formatting and I/O unmasked.
	Q5PulseClock ticks;
	unsigned totals[4];
	mask_irqs();
	ticks.events = clock.events;
	ticks.interrupts = clock.interrupts;
	ticks.worst_us = clock.worst_us;
	unsigned duration = elapsed, cost = peak, fault = queue.fault;
	for (unsigned i = 0; i < 4; ++i)
		totals[i] = steps[i];
	unmask_irqs();
	send_report(&ticks, &duration, &cost, totals, &fault);
#else
	// Reproduce the pinned DEV-05 binary with its original live reads.
	send_report(&clock, &elapsed, &peak, steps, &queue.fault);
#endif
}

int q5_timing_command(Q5State *app, const char *line) {
	if (q5_equal(line, "TIMING?")) {
		report();
#if OPENQ5_REVISION >= 7
	} else if (q5_equal(line, "TIMING AGE?")) {
		ages();
#endif
	} else if (q5_equal(line, "TIMING CANCEL")) {
		q5_timing_cancel();
	} else if (q5_equal(line, "TIMING PATH") || q5_equal(line, "TIMING FAST")
#ifdef OPENQ5_ARCS
			|| q5_equal(line, "TIMING ARC")
#endif
			) {
		if (app->stopped || app->trial || !usb_safe() || q5_sim_active() || q5_timing_busy()) {
			q5_line("Error:Timing unavailable");
			return 1;
		}
		example = line[7] == 'F' ? EXAMPLE_FAST : EXAMPLE_PATH;
#ifdef OPENQ5_ARCS
		if (line[7] == 'A')
			example = EXAMPLE_ARC;
#endif
		for (unsigned i = 0; i < 4; ++i)
			steps[i] = 0;
		issue = 0;
		peak = elapsed = refills = samples = queue.fault = clock.events = clock.interrupts = clock.worst_us = 0;
#if OPENQ5_REVISION >= 7
		longest_gap = longest_scan = during_io = 0;
#endif
		phase = QUEUED;
		q5_line("TIMING ONLY QUEUED");
	} else {
		return 0;
	}
	q5_line("ok");
	return 1;
}
