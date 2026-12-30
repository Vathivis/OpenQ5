// Board boundary for the RAM-only interpreter. This module has no motor,
// fan or heater writes. The real temperature display remains independent.
#include "controller.h"

static Q5Preview view;
static Q5Machine machine;
static Q5Stream stream;
static const char *error;
static unsigned pending, selected;
static char title[32];
#if OPENQ5_REVISION >= 9
// Only the file model can consume this copy. A scan in progress lives
// in view.map, so a failed scan cannot destroy the last complete one.
static Q5Survey saved;
static unsigned use_grid;
#endif
#ifdef OPENQ5_TIMED
static unsigned override_grid, override_rim;
#endif

const Q5Preview *q5_sim_view(void) {
	return &view;
}

int q5_sim_active(void) {
	return pending || view.state == Q5_RUNNING || view.state == Q5_HELD;
}

const char *q5_sim_title(void) {
	return *title ? title : "PROGRAM PREVIEW";
}

const char *q5_sim_status(void) {
	if (pending)
		return "READING SETTINGS";
	if (error)
		return error;
	switch (view.state) {
	case Q5_HELD:
		return "PAUSED";
	case Q5_FINISHED:
		return "COMPLETE";
	case Q5_CANCELLED:
		return "CANCELLED";
	case Q5_REJECTED:
		switch (view.exec.fault) {
		case Q5_RUN_MACHINE: return "CHECK GEOMETRY";
		case Q5_RUN_SYNTAX: return "BAD LINE";
		case Q5_RUN_UNKNOWN: return "UNKNOWN COMMAND";
		case Q5_RUN_PARAMETER: return "BAD PARAMETER";
#if OPENQ5_REVISION >= 9
		case Q5_RUN_POSITION:
			switch (view.exec.detail) {
			case Q5_COLD: return "COLD EXTRUSION";
			case Q5_NOT_HOMED: return "POSITION UNKNOWN";
			case Q5_LIMIT: return "MOVE LIMIT";
			default: return "MOVE REJECTED";
			}
		case Q5_RUN_TEMPERATURE:
			switch (view.exec.detail) {
			case Q5_HEAT_OK: return "EXTRUSION TEMP LOST";
			case Q5_HEAT_LIMIT: return "MODEL TEMP LIMIT";
			case Q5_HEAT_SLOW: return "MODEL HEAT TOO SLOW";
			case Q5_HEAT_LOST: return "MODEL TEMP LOST";
			case Q5_HEAT_HIGH: return "MODEL TEMP HIGH";
			default: return "MODEL TEMP FAULT";
			}
#else
		case Q5_RUN_POSITION: return "MOVE REJECTED";
		case Q5_RUN_TEMPERATURE: return "MODEL TEMP FAULT";
#endif
		case Q5_RUN_SWITCH: return "MODEL LIMIT";
		case Q5_RUN_TIMING: return "MODEL TIMEOUT";
		case Q5_RUN_CANCEL: return "STOP COMMAND";
		case Q5_RUN_SOURCE: return "FILE ERROR";
#if OPENQ5_REVISION >= 9
		case Q5_RUN_PROBE: return view.exec.detail == 323 ? "NO MODEL GRID" : "PROBE REQUIRED";
#else
		case Q5_RUN_PROBE: return "PROBE REQUIRED";
#endif
		default: return "INVALID PROFILE";
		}
	case Q5_RUNNING:
		switch (view.exec.mode) {
		case Q5_RUN_HOME: return "HOMING MODEL";
		case Q5_RUN_FEED: return "TRACING PATH";
		case Q5_RUN_HEAT: return "MODELING HEAT";
		case Q5_RUN_DWELL: return "DWELL";
		case Q5_RUN_LEVEL: return "MODELING GRID";
		default: return "READING PROGRAM";
		}
	default: return "READY";
	}
}

#if OPENQ5_REVISION >= 9
int q5_sim_line(char text[48]) {
	if (view.source != Q5_FILE || !view.file || pending)
		return 0;
	const Q5Stream *s = view.file;
	if (view.exec.fault == Q5_RUN_SOURCE) {
		number(append(text, "FILE OFFSET "), s->consumed);
		return 1;
	}
	if (!s->line)
		return 0;
	char *p = number(append(text, "LINE "), s->line);
	p = number(append(p, " OFFSET "), s->first_byte);
	if (s->group) {
		*p++ = ' ';
		*p++ = s->group;
		number(p, s->code);
	}
	return 1;
}
#endif

unsigned q5_sim_progress(void) {
	if (pending || view.state == Q5_UNUSED)
		return 0;
	if (view.state == Q5_FINISHED)
		return 100;
	unsigned done = view.exec.commands, total = 24;
	if (view.source == Q5_GRID) {
		done = view.contacts;
		total = view.grid*view.grid;
	} else if (view.source == Q5_FILE) {
		done = view.cursor;
		total = stream.file.size;
	}
	if (!total)
		return 0;
	if (total > UINT32_MAX/100) {
		done /= 100;
		total /= 100;
	}
	unsigned percent = done*100/total;
	return percent >= 100 ? 99 : percent;
}

void q5_sim_stop(void) {
	if (pending) {
		pending = 0;
		view.state = Q5_CANCELLED;
	} else {
		q5_preview_cancel(&view);
	}
	q5_job_close();
}

void q5_sim_toggle(void) {
	if (!pending && view.state == Q5_HELD) {
		if (!q5_preview_continue(&view))
			q5_job_close();
	} else if (!pending) {
		q5_preview_pause(&view);
	}
}

int q5_sim_start(Q5State *app, enum Q5PreviewSource source, unsigned file) {
#ifdef OPENQ5_TIMED
	if (q5_timing_busy())
		return 0;
#endif
	if (app->stopped || app->trial || !usb_safe() || q5_sim_active() ||
			(source == Q5_FILE && file >= app->files))
		return 0;
	unsigned char *bytes = (unsigned char *)&view;
	for (unsigned i = 0; i < sizeof(view); ++i)
		bytes[i] = 0;
	view.source = source;
#ifdef OPENQ5_TIMED
	override_grid = override_rim = 0;
#endif
	selected = file;
	error = 0;
	append(title, source == Q5_FILE ? app->jobs[file].alias :
		source == Q5_GRID ? "G33 SURVEY" : "DEMO JOB");
	pending = 1;
	return 1;
}

#ifdef OPENQ5_TIMED
int q5_sim_grid(Q5State *app, unsigned grid, unsigned rim) {
	Q5Node test;
	if (!q5_grid_point(grid, rim, 0, &test) || !q5_sim_start(app, Q5_GRID, 0))
		return 0;
	override_grid = grid;
	override_rim = rim;
	char *end = number(append(title, "GRID "), grid);
	end = number(append(end, "X"), grid);
	number(append(end, " RIM "), rim);
	return 1;
}

// Use the same keys, permitted values and duplicate checks as Q5.CFG.
// Serial uses a space between fields because a newline ends the request.
static int temporary(Q5State *app, const char *line) {
	const char *prefix = "SIM PROFILE ";
	while (*prefix)
		if (*line++ != *prefix++)
			return 0;
	uint8_t bytes[128];
	unsigned n = 0;
	while (*line && n < sizeof(bytes)) {
		bytes[n++] = *line == ' ' ? '\n' : *line;
		++line;
	}
	Q5Profile settings;
	if (!n || *line || bytes[n-1] == '\n' || !q5_parse(&settings, bytes, n))
		q5_line("Error:Invalid profile");
	else if (!q5_sim_grid(app, settings.grid, settings.rim))
		q5_line("Error:Simulation unavailable");
	else {
		q5_line("SIM ONLY QUEUED");
		q5_line("ok");
	}
	return 1;
}
#endif

#if OPENQ5_REVISION >= 9
const Q5Map *q5_sim_map(void) {
	return saved.map[0].grid ? &saved.map[0] : 0;
}

unsigned q5_sim_enabled(void) {
	return use_grid;
}

int q5_sim_enable(const Q5State *app, unsigned enabled) {
	if (enabled > 1 || !q5_sim_map() || app->stopped || app->trial || !usb_safe() ||
			q5_sim_active() || q5_timing_busy())
		return 0;
	use_grid = enabled;
	return 1;
}

static void remember_grid(void) {
	if (view.source != Q5_GRID || view.state != Q5_FINISHED || view.exec.mode != Q5_RUN_DONE ||
			view.exec.probe || view.exec.survey != &view.map || !q5_survey_ready(&view.map))
		return;
	const Q5Map *map = &view.map.map[view.map.active];
	if (map->grid != view.grid || map->rim != view.rim || view.contacts != view.grid*view.grid)
		return;
	Q5Map *dest = &saved.map[0];
	for (unsigned i = 0; i < view.contacts; ++i)
		dest->height[i] = map->height[i];
	dest->rim = map->rim;
	dest->grid = map->grid;
	use_grid = 0;
}

static void map_report(void) {
	const Q5Map *map = q5_sim_map();
	if (!map) {
		q5_line("SIM GRID NONE");
		return;
	}
	char text[64];
	char *p = number(append(text, "SIM GRID "), map->grid);
	p = number(append(p, "X"), map->grid);
	p = number(append(p, " RIM "), map->rim);
	p = append(p, use_grid ? " NEXT ON" : " NEXT OFF");
	append(p, view.source != Q5_FILE || view.exec.available != &saved ? " FILE NONE" :
		view.exec.survey ? " FILE ON" : " FILE OFF");
	q5_line(text);
}
#endif

static void start(Q5State *app) {
	pending = 0;
	error = q5_inspect_settings(&machine);
	if (!error && view.source == Q5_GRID) {
#ifdef OPENQ5_TIMED
		if (!override_grid)
#endif
			q5_card(app);
	}
#if OPENQ5_REVISION >= 9
	// Decode gains from the same checked record as the geometry.
	// Reject bad settings before opening the card stream.
	Q5HeatGain gain[2];
	if (!error && view.source == Q5_FILE && !q5_saved_heat(gain))
		error = "EEPROM HEATER PROFILE";
#endif
	if (!error && view.source == Q5_FILE)
		error = q5_job_open(app, &stream, selected);
	if (error) {
		view.state = Q5_REJECTED;
		return;
	}
	unsigned grid = app->profile.grid, rim = app->profile.rim;
#ifdef OPENQ5_TIMED
	if (override_grid) {
		grid = override_grid;
		rim = override_rim;
	}
#endif
#if OPENQ5_REVISION >= 9
	if (view.source == Q5_FILE) {
		if (!q5_preview_with_heat(&view, &machine, Q5_FILE, grid, rim, &stream, gain)) {
			q5_job_close();
		} else if (q5_sim_map() && !q5_exec_map(&view.exec, &saved, use_grid)) {
			q5_exec_stop(&view.exec, Q5_RUN_PROBE, Q5_LEVEL_SETTINGS);
			error = "INVALID MODEL GRID";
			view.state = Q5_REJECTED;
			q5_job_close();
		}
		return;
	}
#endif
	if (!q5_preview_begin(&view, &machine, view.source, grid, rim,
			view.source == Q5_FILE ? &stream : 0))
		q5_job_close();
}

void q5_sim_service(Q5State *app) {
	if (!q5_sim_active())
		return;
	if (app->stopped || app->trial || !usb_safe()) {
		q5_sim_stop();
		return;
	}
	if (pending) {
		start(app);
		return;
	}
	// Bound work per main-loop pass. Return to serial input and the
	// physical ADC after a single line, FAT operation or motion batch.
	for (unsigned i = 0; i < 16 && view.state == Q5_RUNNING; ++i) {
		unsigned mode = view.exec.mode;
		q5_preview_step(&view);
		if (mode == Q5_RUN_IDLE || view.exec.mode == Q5_RUN_IDLE)
			break;
	}
	if (!q5_sim_active()) {
#if OPENQ5_REVISION >= 9
		remember_grid();
#endif
		q5_job_close();
	}
}

static void summary(void) {
	char text[116];
	char *p = append(append(text, "SIM ONLY "), q5_sim_title());
	append(append(p, " / "), q5_sim_status());
	q5_line(text);
	p = number(append(text, "STATE "), view.state);
	p = number(append(p, " COMMANDS "), view.exec.commands);
	p = number(append(p, " TICKS "), view.ticks);
	p = number(append(p, " MS "), view.total_ms+view.sub_us/1000);
	p = number(append(p, " CONTACTS "), view.contacts);
	number(append(p, " BYTES "), view.cursor);
	q5_line(text);
	p = append(text, "SIM STEPS XYZE");
	for (unsigned i = 0; i < 4; ++i)
		p = number(append(p, " "), view.steps[i]);
	q5_line(text);
	p = number(append(text, "FAULT "), view.exec.fault);
	number(append(p, " DETAIL "), view.exec.detail);
	q5_line(text);
}

#ifdef OPENQ5_BUFFERED
static void queue_report(void) {
	char text[116];
	const Q5PulseQueue *q = &view.queue;
	char *p = number(append(text, "SIM QUEUE MOVES "), view.moves);
	p = number(append(p, " FILLS "), view.fills);
	p = number(append(p, " COMPARES "), view.compares);
	p = number(append(p, " EVENTS "), view.events);
	p = number(append(p, " DEPTH "), q->exec ? q5_pulses_count(q) : 0);
	number(append(p, " FAULT "), q->fault);
	q5_line(text);
}
#endif

static void gains(const Q5HeatGain gain[2]) {
	for (unsigned i = 0; i < 2; ++i) {
		const Q5HeatGain *g = gain+i;
		char line[110];
		char *p = number(append(line, i ? "BED MODE " : "TOOL MODE "), g->mode);
		p = number(append(p, " MAX "), g->maximum);
		p = number(append(p, " PID X1000 "), g->kp);
		p = number(append(p, " "), g->ki);
		number(append(p, " "), g->kd);
		q5_line(line);
	}
}

int q5_sim_command(Q5State *app, const char *line) {
#ifdef OPENQ5_TIMED
	if (temporary(app, line))
		return 1;
#endif
	if (q5_equal(line, "SIM?")) {
		summary();
#ifdef OPENQ5_BUFFERED
	} else if (q5_equal(line, "SIM QUEUE?")) {
		queue_report();
#endif
#if OPENQ5_REVISION >= 9
	} else if (q5_equal(line, "SIM MAP?")) {
		map_report();
	} else if (q5_equal(line, "SIM MAP ON") || q5_equal(line, "SIM MAP OFF")) {
		if (!q5_sim_enable(app, q5_equal(line, "SIM MAP ON"))) {
			q5_line(q5_sim_map() ? "Error:Simulation unavailable" : "Error:No completed model grid");
			return 1;
		}
		map_report();
	} else if (q5_equal(line, "SIM LINE?")) {
		char location[48];
		q5_line(q5_sim_line(location) ? location : "NO SD LINE");
#endif
	} else if (q5_equal(line, "SIM DEMO") || q5_equal(line, "SIM GRID")) {
		if (!q5_sim_start(app, line[4] == 'G' ? Q5_GRID : Q5_DEMO, 0)) {
			q5_line("Error:Simulation unavailable");
			return 1;
		}
		q5_line("SIM ONLY QUEUED");
	} else if (q5_equal(line, "SIM CANCEL")) {
		q5_sim_stop();
	} else if (q5_equal(line, "SIM PAUSE") || q5_equal(line, "SIM RESUME")) {
		if (pending || view.state != (line[4] == 'P' ? Q5_RUNNING : Q5_HELD)) {
			q5_line("Error:Simulation state");
			return 1;
		}
		q5_sim_toggle();
	} else if (q5_equal(line, "HEATCFG?")) {
		if (app->trial || q5_sim_active()) {
			q5_line("Error:Settings busy");
			return 1;
		}
		q5_line("EEPROM CHECKING");
		Q5HeatGain pair[2];
		const char *issue = q5_inspect_heat(pair);
		if (issue) {
			q5_line(issue);
			q5_line("Error:Heater settings unavailable");
			return 1;
		}
		q5_line("SAVED ONLY / OUTPUTS LOCKED");
		gains(pair);
	} else {
		return 0;
	}
	q5_line("ok");
	return 1;
}
