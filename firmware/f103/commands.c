#include "firmware.h"
#ifdef OPENQ5_CONTROLLER
#include "controller.h"
#endif
#include "serial.h"
#include "machine_profile.h"
#include "survey.h"
#include "bench.h"
#ifdef OPENQ5_TIMED
#include "timing.h"
#endif

static void measurements(const char *label, const Q5Sample *sample) {
	char line[88];
	char *p = append(line, label);
	for (unsigned i = 0; i < 2; ++i) {
		p = number(append(p, i ? " B:" : " T:"), sample->value[i]);
		p = number(append(p, " ["), sample->minimum[i]);
		p = number(append(p, ".."), sample->maximum[i]);
		p = append(p, "]");
	}
	if (sample->rail)
		append(p, " RANGE");
	q5_line(line);
}

static void temperatures(Q5State *app) {
	q5_sense(app);
	DiagReadings *r = &app->io;
	if (r->temperature[0] == INVALID_TEMP || r->temperature[1] == INVALID_TEMP) {
		q5_line("Error:Temperature unavailable");
		q5_line(r->tool);
		q5_line(r->bed);
		return;
	}
	char line[72];
	char *p = decimal(append(line, "ok T:"), r->temperature[0]);
	p = decimal(append(p, " /0.0 B:"), r->temperature[1]);
	append(p, " /0.0 @:0 B@:0");
	q5_line(line);
}

static void inputs(DiagReadings *r) {
	diag_inputs(r);
	for (unsigned i = 0; i < 4; ++i)
		q5_line(r->input[i]);
}

void q5_switches(Q5State *app) {
	diag_inputs(&app->io);
	unsigned a = REG32(GPIOA+8), c = REG32(GPIOC+8);
	unsigned active = !!(a & BIT(15)) | (!!(a & BIT(12)) << 1) |
		(!!(c & BIT(4)) << 2) | (!(a & BIT(11)) << 3);
	Q5Switches *sw = &app->switches;
	if (!sw->seen) {
		sw->seen = 1;
		sw->stable = active;
	}
	// Count a change only after two matching background samples.
	// These are display statistics. Never use them for a motion limit.
	unsigned changed = (sw->stable ^ active) & ~(active ^ sw->prior);
	for (unsigned i = 0; i < 4; ++i) {
		if (changed & BIT(i)) {
			if (active & BIT(i))
				++sw->hits[i];
			else
				++sw->releases[i];
		}
	}
	sw->prior = active;
	sw->stable ^= changed;
}

char *q5_counts(char *p, const Q5Switches *sw, unsigned i) {
	p = number(append(p, "HITS "), sw->hits[i]);
	return number(append(p, "  RELEASES "), sw->releases[i]);
}

static void switch_report(const Q5Switches *sw) {
	static const char *const label[] = {"X ", "Y ", "Z ", "PROBE "};
	char line[64];
	for (unsigned i = 0; i < 4; ++i) {
		char *p = append(line, label[i]);
		q5_counts(append(p, sw->stable & BIT(i) ? "ACTIVE " : "OPEN "), sw, i);
		q5_line(line);
	}
}

static char *signed_steps(char *p, int value) {
	if (value < 0)
		*p++ = '-';
	return number(p, value < 0 ? -value : value);
}

static void preview(const Q5Profile *config) {
	Q5Node point;
	char text[80];
	if (!q5_grid_point(config->grid, config->rim, 0, &point)) {
		q5_line("NO PROFILE");
		return;
	}
	q5_line("PREVIEW ONLY 80 UNITS/MM");
	for (unsigned i = 0; q5_grid_point(config->grid, config->rim, i, &point); ++i) {
		char *p = number(append(text, "NODE "), point.index);
		p = signed_steps(append(p, " X:"), point.x);
		signed_steps(append(p, " Y:"), point.y);
		q5_line(text);
	}
}

static void configuration(const Q5State *app) {
	char line[72];
	const Q5Profile *config = &app->profile;
	char *p = number(append(line, "Q5 grid="), config->grid);
	p = number(append(p, " rim="), config->rim);
	append(append(p, " source="), config->source);
	q5_line(line);
}

static void card(const Q5State *app) {
	const DiagCard *c = &app->io.card;
	q5_line(c->status);
	if (c->root[0])
		q5_line(c->root);
	if (c->file[0])
		q5_line(c->file);
	if (c->sample[0])
		q5_line(c->sample);
	configuration(app);
}

static void report(Q5State *app) {
	DiagReadings *r = &app->io;
	q5_line(Q5_ID);
	q5_line(Q5_LOCKS);
	q5_line(app->stopped ? "STOPPED" : "IDLE");
	q5_line(r->time);
	q5_line(r->chip);
	q5_line(r->flash);
	q5_line(r->lcd);
	q5_line(r->clock);
	inputs(r);
	q5_sense(app);
	q5_line(r->tool);
	q5_line(r->bed);
	q5_line(r->touch);
	q5_line(diag_mapping());
	q5_line(diag_alignment());
	card(app);
}

void q5_request(Q5State *app, const char *line) {
	if (q5_equal(line, "M115")) {
		q5_line(Q5_ID);
	} else if (q5_equal(line, "CHECK?")) {
		q5_line(q5_ready(app) ? "READY LOCKED ADC:OK PANEL:OK" : "NOT READY");
	} else if (q5_equal(line, "STATUS")) {
		q5_line(app->stopped ? "STOPPED HEAT:LOCKED MOTION:LOCKED WRITES:OFF" : Q5_LOCKS);
	} else if (q5_equal(line, "M112") || q5_equal(line, "M81")) {
		q5_stop(app);
		q5_line("Error:Stopped. Outputs locked.");
		return;
	} else if (q5_equal(line, "M105")) {
		temperatures(app);
		return;
	} else if (q5_equal(line, "UART?")) {
		char stats[72];
		char *p = number(append(stats, "UART RX:"), q5_rx_count());
		p = number(append(p, " ERR:"), q5_rx_errors());
		number(append(p, " DROP:"), q5_rx_drops());
		q5_line(stats);
	} else if (q5_equal(line, "SWITCHES?")) {
		switch_report(&app->switches);
	} else if (q5_equal(line, "M119")) {
		inputs(&app->io);
	} else if (q5_equal(line, "M114")) {
		q5_line("Position unknown. Not homed.");
	} else if (q5_equal(line, "M503")) {
		configuration(app);
	} else if (q5_equal(line, "REPORT?")) {
		report(app);
	} else if (app->stopped) {
		q5_line("Error:Stopped. Reset required.");
		return;
#ifdef OPENQ5_CONTROLLER
#ifdef OPENQ5_TIMED
	} else if (q5_timing_command(app, line)) {
		return;
	} else if (q5_timing_busy()) {
		q5_line("Error:Timing busy");
		return;
#endif
	} else if (q5_sim_command(app, line)) {
		return;
	} else if (app->trial && (q5_equal(line, "M20") || q5_equal(line, "M21") ||
			q5_equal(line, "FILES?") || q5_equal(line, "SD?"))) {
		q5_line("Error:Trial active");
		return;
	} else if (q5_sim_active() && !(q5_equal(line, "GRID?") || q5_equal(line, "RESET?"))) {
		q5_line("Error:Simulation busy");
		return;
#endif
	} else if (q5_equal(line, "RESET?")) {
		q5_reset_report();
	} else if (q5_equal(line, "BENCH?") || q5_equal(line, "PATH?")) {
		q5_bench_check(app, *line == 'P');
		return;
#if OPENQ5_REVISION >= 8
	} else if (q5_equal(line, "BENCH SENSE")) {
		if (app->trial) {
			q5_line("Error:Trial active");
			return;
		}
		q5_bench_sense(app);
		return;
#endif
#ifdef Q5_USB_CLEAN
	} else if (q5_equal(line, "BENCH CLEAN")) {
		if (app->trial) {
			q5_line("Error:Trial active");
			return;
		}
		q5_bench_request(app, CLEAN_NOZZLE);
		return;
#endif
#if OPENQ5_REVISION >= 29
	} else if (q5_equal(line, "BENCH FEED10")) {
		if (app->trial) {
			q5_line("Error:Trial active");
			return;
		}
		q5_bench_request(app, FEED10);
		return;
#endif
#if OPENQ5_REVISION >= 27
	} else if (q5_equal(line, "BENCH FEED")) {
		if (app->trial) {
			q5_line("Error:Trial active");
			return;
		}
		q5_bench_request(app, FEED);
		return;
#endif
#if OPENQ5_REVISION >= 26
	} else if (q5_equal(line, "BENCH FANCHECK") || q5_equal(line, "BENCH HOTEND")) {
		if (app->trial) {
			q5_line("Error:Trial active");
			return;
		}
		q5_bench_request(app, line[6] == 'F' ? FANCHECK : HOTEND);
		return;
#endif
#if OPENQ5_REVISION >= 25
	} else if (q5_equal(line, "BENCH CHECKBED") || q5_equal(line, "BENCH HOTRINGS")) {
		if (app->trial) {
			q5_line("Error:Trial active");
			return;
		}
		q5_bench_request(app, line[6] == 'C' ? BEDCHECK : HOTRINGS);
		return;
#endif
#if OPENQ5_REVISION >= 22
	} else if (q5_equal(line, "BENCH RINGS")) {
		if (app->trial) {
			q5_line("Error:Trial active");
			return;
		}
		q5_bench_request(app, RINGS);
		return;
#endif
#if OPENQ5_REVISION >= 16
	} else if (q5_equal(line, "BENCH GRID")) {
		if (app->trial) {
			q5_line("Error:Trial active");
			return;
		}
		q5_bench_request(app, GRID);
		return;
#endif
#if OPENQ5_REVISION >= 15
	} else if (q5_equal(line, "BENCH CENTER")) {
		if (app->trial) {
			q5_line("Error:Trial active");
			return;
		}
		q5_bench_request(app, CENTER);
		return;
#endif
#if OPENQ5_REVISION >= 7
#ifdef OPENQ5_REFERENCE
	} else if (q5_equal(line, "BENCH WATCH") || q5_equal(line, "BENCH REFERENCE")) {
#else
	} else if (q5_equal(line, "BENCH WATCH") || q5_equal(line, "BENCH DESCEND")) {
#endif
		if (app->trial) {
			q5_line("Error:Trial active");
			return;
		}
#ifdef OPENQ5_REFERENCE
		q5_bench_request(app, line[6] == 'W' ? TIMER : REFERENCE);
#else
		q5_bench_request(app, line[6] == 'W' ? TIMER : LOWER);
#endif
		return;
#elif !defined(OPENQ5_CONTROLLER)
	} else if (q5_equal(line, "BENCH TIMER")) {
		q5_bench_request(app, TIMER);
		return;
	} else if (q5_equal(line, "BENCH LOWER")) {
		q5_bench_request(app, LOWER);
		return;
	} else if (q5_equal(line, "BENCH NOZZLE")) {
		q5_bench_request(app, NOZZLE);
		return;
	} else if (q5_equal(line, "BENCH BED")) {
		q5_bench_request(app, BED);
		return;
#endif
	} else if (q5_equal(line, "GRID?")) {
		preview(&app->profile);
	} else if (q5_equal(line, "SETTINGS?")) {
		if (app->trial) {
			q5_line("Error:Trial active");
			return;
		}
		q5_line("EEPROM CHECKING");
		q5_report_settings();
#if OPENQ5_REVISION >= 18
	} else if (q5_equal(line, "SPEEDS?")) {
		if (app->trial) {
			q5_line("Error:Trial active");
			return;
		}
		q5_report_speeds();
#endif
#if OPENQ5_REVISION >= 22
	} else if (q5_equal(line, "ADC DMA?")) {
		if (app->trial || !usb_safe()) {
			q5_line(app->trial ? "Error:Trial active" : "Error:Output lock");
			return;
		}
		Q5DmaSample sample;
		const char *error = q5_dma_sense(0, &sample);
		if (error) {
			q5_line(error);
			q5_line("Error:ADC DMA failed");
			return;
		}
		char text[48];
		char *p = number(append(text, "DMA PAIRS:16 TOOL:"), sample.value[0]);
		number(append(p, " BED:"), sample.value[1]);
		q5_line(text);
#endif
	} else if (q5_equal(line, "ADC?")) {
		Q5Comparison result;
		const char *error = q5_adc_compare(&result);
		q5_sense(app);
		if (error) {
			q5_line(error);
			q5_line("Error:ADC comparison failed");
			return;
		}
		measurements("RAW 239.5", &result.raw);
		measurements("CAL 239.5", &result.calibrated);
		measurements("CAL 55.5", &result.shorter);
		char reference[24];
		number(append(reference, "VREFINT ADC:"), result.reference);
		q5_line(reference);
		q5_line(app->io.tool);
		q5_line(app->io.bed);
	} else if (q5_equal(line, "M21") || q5_equal(line, "SD?") || q5_equal(line, "FILES?")) {
		q5_line("SD CHECKING FAT32");
		q5_card(app);
		card(app);
	} else if (q5_equal(line, "M20")) {
		q5_card(app);
		if (!q5_equal(app->io.card.status, "SD READY")) {
			q5_line(app->io.card.status);
			q5_line("Error:Card unavailable");
			return;
		}
		q5_line("Begin file list");
		for (unsigned i = 0; i < app->files; ++i)
			q5_line(app->jobs[i].alias);
		q5_line("End file list");
		if (app->more)
			q5_line("Warning:List truncated");
	} else {
		q5_line("Error:Command disabled");
		return;
	}
	q5_line("ok");
}
