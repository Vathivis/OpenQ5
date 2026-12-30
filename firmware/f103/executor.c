// Stream execution for the offline board model. A rejected operation
// cancels the entire program. Never skip a failed move and continue.
#include "executor.h"

#define ARG(letter) Q5_ARG(letter)
#define VALUE(letter) (cmd->argument[(letter)-'A'])

int q5_exec_stop(Q5Executor *x, enum Q5RunFault fault, unsigned detail) {
	if (x->mode == Q5_RUN_LEVEL)
		q5_level_abort(&x->level);
	if (x->mode != Q5_RUN_STOP) {
		x->mode = Q5_RUN_STOP;
		x->fault = fault;
		x->detail = detail;
	}
	q5_heat_guard(&x->heat, x->heat.at, 1);
	x->position.located = x->travel.ready = 0;
	x->feed.travel = 0;
	x->step = x->positive = x->delay_us = x->fan = 0;
	return 0;
}

static int temperature_error(Q5Executor *x) {
	return q5_exec_stop(x, Q5_RUN_TEMPERATURE, x->heat.fault);
}

#if OPENQ5_REVISION >= 9
int q5_exec_map(Q5Executor *x, const Q5Survey *survey, unsigned enabled) {
	if (x->mode != Q5_RUN_IDLE || x->commands || x->reader.used || x->reader.comment ||
			x->reader.overflow || x->position.located || x->available || x->probe ||
			enabled > 1 || !q5_survey_ready(survey))
		return 0;
	x->available = survey;
	x->survey = enabled ? survey : 0;
	return 1;
}
#endif

int q5_exec_init(Q5Executor *x, const Q5Machine *m, const Q5HeatGain gain[2],
		const Q5Survey *survey, unsigned limit, unsigned now) {
	// No use of the C runtime or uninitialized startup RAM.
	unsigned char *p = (unsigned char *)x;
	for (unsigned i = 0; i < sizeof(*x); ++i)
		p[i] = 0;
	if (!q5_heat_init(&x->heat, gain, now))
		return temperature_error(x);
	if (!q5_delta_setup(&x->delta, m) || !limit || limit > (unsigned)x->delta.height+2*Q5_UNITS ||
			m->hotend != 1 || m->bed != 1 || m->probe_high ||
			!q5_home_begin(&x->home, &x->delta, m, limit))
		return q5_exec_stop(x, Q5_RUN_MACHINE, 0);
	x->machine = m;
#if OPENQ5_REVISION >= 9
	if (survey && !q5_exec_map(x, survey, 1))
		return q5_exec_stop(x, Q5_RUN_PROBE, Q5_LEVEL_SETTINGS);
#else
	x->survey = survey;
#endif
	x->home_limit = limit;
	x->position.feed = 1800;
	x->position.acceleration = 300;
#ifdef OPENQ5_OVERRIDES
	x->adjustment.speed = x->adjustment.flow = 100;
#endif
	return 1;
}

static int live(Q5Executor *x, unsigned now) {
	if (x->mode == Q5_RUN_STOP || x->mode == Q5_RUN_DONE)
		return 0;
	if (!q5_heat_guard(&x->heat, now, 0))
		return temperature_error(x);
#if OPENQ5_REVISION >= 14
	// The survey owns the physical position until probe removal.
	// Expiry during removal must prevent detach from restoring it.
	if (x->mode == Q5_RUN_REMOVE && x->idle_ms && now-x->activity >= x->idle_ms)
		return q5_exec_stop(x, Q5_RUN_POSITION, Q5_NOT_HOMED);
#endif
#if OPENQ5_REVISION >= 9
	// A dwell or temperature wait can outlast the stepper timeout.
	// Never infer a known position from the next move after expiry.
	if (x->idle_ms && x->position.located && x->mode != Q5_RUN_FEED &&
			x->mode != Q5_RUN_LEVEL && now-x->activity >= x->idle_ms)
		x->position.located = 0;
#endif
	if ((x->mode == Q5_RUN_PAUSED && now-x->started >= 60000) ||
			(x->mode == Q5_RUN_HEAT && now-x->started >= 300000))
		return q5_exec_stop(x, Q5_RUN_TIMING, x->mode);
	return 1;
}

static int cold(const Q5Executor *x);

int q5_exec_sample(Q5Executor *x, unsigned now, int tool, int bed, unsigned bad) {
	if (!live(x, now))
		return 0;
	if (!q5_heat_sample(&x->heat, now, tool, bed, bad))
		return temperature_error(x);
	if (x->probe && !cold(x))
		return q5_exec_stop(x, Q5_RUN_PROBE, Q5_LEVEL_INPUTS);
	if (x->mode == Q5_RUN_FEED && x->travel.extrusion && !q5_extrusion_ready(&x->heat, now))
		return temperature_error(x);
	return 1;
}

static void wait_for_resume(Q5Executor *x, unsigned now) {
	x->started = now;
	x->mode = Q5_RUN_PAUSED;
}

static int finish(Q5Executor *x, unsigned now) {
#if OPENQ5_REVISION >= 9
	if (x->mode == Q5_RUN_HOME || x->mode == Q5_RUN_FEED ||
			(OPENQ5_REVISION < 14 && x->mode == Q5_RUN_REMOVE))
		x->activity = now;
#endif
	x->delay_us = 0;
	if (x->eof) {
		if (!q5_heat_set(&x->heat, 0, 0, now) || !q5_heat_set(&x->heat, 1, 0, now))
			return temperature_error(x);
		x->position.located = x->fan = 0;
		x->mode = Q5_RUN_DONE;
#if OPENQ5_REVISION >= 14
		// An unterminated final pause still needs one resume.
		// The end-of-file shutdown above takes effect immediately.
		if (x->pause)
			wait_for_resume(x, now);
#endif
	} else if (x->pause) {
		wait_for_resume(x, now);
	} else {
		x->mode = Q5_RUN_IDLE;
	}
	return 1;
}

// Apply only the logical Z shift to an already known physical point.
// The next path adds the same correction back at the starting sample.
static int logical(Q5Executor *x, Q5Point *p) {
	int correction;
	if (x->survey) {
		if (x->survey->active > 1 || !q5_survey_correction(x->survey, p->x, p->y, &correction))
			return 0;
		p->z -= correction;
	}
	return p->z >= 0 && p->z <= x->delta.height;
}

static int cold(const Q5Executor *x) {
	const Q5Thermal *t = &x->heat;
	int a = t->temperature[0], b = t->temperature[1];
	return !t->fault && t->samples >= 3 && !t->target[0] && !t->target[1] &&
		!t->duty[0] && !t->duty[1] && a >= 120 && a <= 320 && b >= 120 && b <= 320 &&
		a-b <= 50 && b-a <= 50;
}

int q5_exec_attach(Q5Executor *x, Q5Survey *memory, unsigned grid, unsigned rim, unsigned now) {
	Q5Node test;
	if (!live(x, now) || x->mode != Q5_RUN_IDLE || x->reader.used || x->reader.comment ||
			x->reader.overflow || x->probe || !memory || memory->active > 1 ||
			(x->survey && x->survey != memory) || !cold(x) || !q5_grid_point(grid, rim, 0, &test) ||
			!x->position.located || x->position.xyz[2]%(Q5_SCALE/Q5_UNITS) ||
			x->position.xyz[0] || x->position.xyz[1])
		return 0;
	x->probe = memory;
	x->grid = grid;
	x->rim = rim;
	return 1;
}

static int measure(Q5Executor *x) {
	if (!x->probe || !cold(x))
		return q5_exec_stop(x, Q5_RUN_PROBE, Q5_LEVEL_SETTINGS);
#if OPENQ5_REVISION >= 14
	// A slow G33 line can cross the timeout after probe attachment.
	if (!x->position.located)
		return q5_exec_stop(x, Q5_RUN_POSITION, Q5_NOT_HOMED);
#endif
	Q5Point p = {0, 0, x->position.xyz[2]/(Q5_SCALE/Q5_UNITS)};
	if (x->survey) {
		int correction;
		if (!q5_survey_correction(x->survey, 0, 0, &correction))
			return q5_exec_stop(x, Q5_RUN_PROBE, Q5_LEVEL_SETTINGS);
		p.z += correction;
	}
	x->position.located = 0;
	if (!q5_level_begin(&x->level, x->probe, &x->delta, x->machine, &p, x->grid, x->rim))
		return q5_exec_stop(x, Q5_RUN_PROBE, x->level.fault);
	x->mode = Q5_RUN_LEVEL;
	x->delay_us = x->level.delay_us;
	return 1;
}

static int survey_tick(Q5Executor *x, unsigned inputs, unsigned elapsed_us) {
	if (!q5_level_tick(&x->level, inputs, elapsed_us))
		return q5_exec_stop(x, Q5_RUN_PROBE, x->level.fault);
	x->step = x->level.step;
	x->positive = x->level.positive;
	x->delay_us = x->level.delay_us;
	if (x->level.phase == Q5_LEVEL_COMPLETE) {
		x->survey = x->probe;
#if OPENQ5_REVISION >= 9
		x->available = x->probe;
#endif
		x->mode = Q5_RUN_REMOVE;
	}
	return 1;
}

int q5_exec_detach(Q5Executor *x, unsigned inputs, unsigned now) {
	if (!live(x, now) || x->mode != Q5_RUN_REMOVE || inputs || !cold(x))
		return 0;
	Q5Point point = x->level.position;
	if (!logical(x, &point))
		return q5_exec_stop(x, Q5_RUN_PROBE, Q5_LEVEL_SETTINGS);
	x->position.xyz[0] = x->position.xyz[1] = 0;
	x->position.xyz[2] = point.z*(Q5_SCALE/Q5_UNITS);
	x->position.located = 1;
	x->probe = 0;
	return finish(x, now);
}

int q5_exec_pause(Q5Executor *x, unsigned now) {
	if (!live(x, now))
		return 0;
	x->pause = 1;
	if (x->mode == Q5_RUN_IDLE)
		return finish(x, now);
	return 1;
}

int q5_exec_resume(Q5Executor *x, unsigned now) {
	if (!live(x, now) || x->mode != Q5_RUN_PAUSED)
		return 0;
	x->pause = 0;
	return finish(x, now);
}

static int rejected(Q5Executor *x, const Q5GCode *cmd) {
	return q5_exec_stop(x, Q5_RUN_PARAMETER, cmd->code);
}

static int temperature(Q5Executor *x, const Q5GCode *cmd, unsigned now) {
	unsigned bed = cmd->code == 140 || cmd->code == 190;
	int wait = cmd->code == 109 || cmd->code == 190;
	unsigned allowed = ARG('S') | (bed ? 0 : ARG('T')) | (wait ? ARG('R') : 0);
	int both = (cmd->present & ARG('R')) != 0;
	if ((cmd->present & ~allowed) || ((cmd->present & ARG('T')) && VALUE('T')) ||
			!!(cmd->present & ARG('S')) == both)
		return rejected(x, cmd);
	int target = both ? VALUE('R') : VALUE('S');
	if (target < 0 || target%1000)
		return rejected(x, cmd);
	target /= 1000;
	if (!q5_heat_set(&x->heat, bed, target, now))
		return temperature_error(x);
	if (!wait || !target || (!both && x->heat.temperature[bed] > target+10) ||
			q5_heat_ready(&x->heat, bed, now))
		return finish(x, now);
	x->started = now;
	x->mode = Q5_RUN_HEAT;
	x->waiting = bed;
	return 1;
}

static int controls(Q5Executor *x, const Q5GCode *cmd, unsigned now) {
	switch (cmd->code) {
#ifdef OPENQ5_OVERRIDES
	case 220: case 221:
		if (!q5_override_set(&x->adjustment, cmd))
			return rejected(x, cmd);
		break;
#endif
#if OPENQ5_REVISION >= 9
	case 323: {
		// The stock P1 form stores the flag. The file model has no
		// persistent settings. Reject writes and unsupported fields.
		if ((cmd->present & ~(ARG('S') | ARG('P'))) ||
				((cmd->present & ARG('P')) && VALUE('P')))
			return rejected(x, cmd);
		if (!(cmd->present & ARG('S')))
			break;
		if (VALUE('S')%Q5_SCALE)
			return rejected(x, cmd);
		int enable = VALUE('S') >= Q5_SCALE;
		if (enable == (x->survey != 0))
			break;
		if (!x->available)
			return q5_exec_stop(x, Q5_RUN_PROBE, cmd->code);
		if (!q5_change_correction(&x->position, &x->delta, x->available, enable))
			return q5_exec_stop(x, Q5_RUN_POSITION, Q5_LIMIT);
		x->survey = enable ? x->available : 0;
		break;
	}
#endif
	case 104: case 109: case 140: case 190:
		return temperature(x, cmd, now);
	case 0: case 1: case 25:
		if (cmd->present)
			return rejected(x, cmd);
		x->pause = 1;
		break;
	case 18: case 84:
#if OPENQ5_REVISION >= 9
		if (cmd->present == ARG('S')) {
			if (VALUE('S') < 0 || VALUE('S')%Q5_SCALE)
				return rejected(x, cmd);
			x->idle_ms = (unsigned)(VALUE('S')/Q5_SCALE)*1000;
			x->activity = now;
			break;
		}
#endif
		if (cmd->present)
			return rejected(x, cmd);
		x->position.located = 0;
		break;
	case 106: case 107: {
		unsigned allowed = ARG('P') | (cmd->code == 106 ? ARG('S') : 0);
#if OPENQ5_REVISION >= 9
		// The Q5 Cura profile selects T0 when it turns the fan off.
		if (cmd->code == 107 && (cmd->present & ARG('T')) && !VALUE('T'))
			allowed |= ARG('T');
#endif
		if ((cmd->present & ~allowed) || ((cmd->present & ARG('P')) && VALUE('P')))
			return rejected(x, cmd);
		int speed = cmd->present & ARG('S') ? VALUE('S') : 255*Q5_SCALE;
		if (speed < 0 || speed > 255*Q5_SCALE || speed%Q5_SCALE)
			return rejected(x, cmd);
		x->fan = cmd->code == 107 ? 0 : speed/Q5_SCALE;
		break;
	}
	case 110:
		if (cmd->present & ~ARG('N'))
			return rejected(x, cmd);
		break;
	case 117: {
		unsigned n = 0;
		while (n < sizeof(x->message)-1 && cmd->text[n]) {
			x->message[n] = cmd->text[n];
			++n;
		}
		x->message[n] = 0;
		break;
	}
	case 400: // This interpreter already waits for every move.
#if OPENQ5_REVISION >= 9
		// The Q5 OrcaSlicer profile uses this exact form to pause.
		if (cmd->present == ARG('U') && VALUE('U') == Q5_SCALE) {
			x->pause = 1;
			break;
		}
#endif
		if (cmd->present)
			return rejected(x, cmd);
		break;
	default:
		return q5_exec_stop(x, Q5_RUN_UNKNOWN, cmd->code);
	}
	return finish(x, now);
}

static int queue(Q5Executor *x, unsigned now) {
	int rc = q5_feed_next(&x->feed, &x->position, 0, q5_extrusion_ready(&x->heat, now));
	if (rc < 0)
		return q5_exec_stop(x, Q5_RUN_POSITION, Q5_LIMIT);
	if (!rc) {
#if OPENQ5_REVISION >= 9
		if (x->lifting) {
			x->lifting = 0;
			x->position.located = 0;
			x->delay_us = x->home.delay_us;
			x->mode = Q5_RUN_HOME;
			return 1;
		}
#endif
#ifdef OPENQ5_OVERRIDES
		// The feed scheduler consumed the scaled rate. Keep the requested
		// F for later lines, including a change back to 100 percent.
		x->position.feed = x->adjustment.programmed;
#endif
		return finish(x, now);
	}
	x->delay_us = x->feed.delay_us;
	x->mode = Q5_RUN_FEED;
	return 1;
}

static int command(Q5Executor *x, const Q5GCode *cmd, unsigned now) {
	++x->commands;
	if (cmd->group == 'G' && cmd->code == 33)
		return cmd->present ? rejected(x, cmd) : measure(x);
	if (x->probe)
		return q5_exec_stop(x, Q5_RUN_PROBE, Q5_LEVEL_INPUTS);
	if (cmd->group == 'T')
		return !cmd->code && !cmd->present ? finish(x, now) : rejected(x, cmd);
	if (cmd->group == 'M' && cmd->code != 82 && cmd->code != 83)
		return controls(x, cmd, now);
	if (cmd->group == 'G' && cmd->code == 4) {
		if (cmd->present != ARG('S') && cmd->present != ARG('P'))
			return rejected(x, cmd);
		int seconds = cmd->present == ARG('S');
		int n = seconds ? VALUE('S') : VALUE('P');
		unsigned scale = seconds ? 10 : Q5_SCALE;
		if (n < 0 || n%scale)
			return rejected(x, cmd);
		x->duration = n/scale;
		x->started = now;
		x->mode = Q5_RUN_DWELL;
		return 1;
	}
	if (cmd->group == 'G' && cmd->code == 28) {
		if (cmd->present & ~(ARG('X') | ARG('Y') | ARG('Z')))
			return rejected(x, cmd);
		if (!q5_home_begin(&x->home, &x->delta, x->machine, x->home_limit))
			return q5_exec_stop(x, Q5_RUN_MACHINE, x->home.fault);
#if OPENQ5_REVISION >= 9
		if (x->model_lift && x->position.located && x->home_limit == (unsigned)x->delta.height+2*Q5_UNITS) {
			enum Q5Plan lift = q5_rehome_lift(&x->travel, &x->position, &x->delta,
				x->survey, x->machine->home[2]*60/1000);
			if (lift == Q5_LINE && q5_feed_begin(&x->feed, &x->travel)) {
				x->lifting = 1;
				return queue(x, now);
			}
			if (lift != Q5_MODAL)
				return q5_exec_stop(x, Q5_RUN_POSITION, Q5_LIMIT);
		}
#endif
		x->position.located = 0;
		x->delay_us = x->home.delay_us;
		x->mode = Q5_RUN_HOME;
		return 1;
	}
	enum Q5Plan result = q5_travel(&x->travel, &x->position, cmd, &x->delta, x->survey,
		q5_extrusion_ready(&x->heat, now));
#ifdef OPENQ5_OVERRIDES
	if (result == Q5_LINE)
		result = q5_override_line(&x->adjustment, &x->travel);
#endif
	if (result == Q5_MODAL && q5_commit_travel(&x->position, &x->travel))
		return finish(x, now);
	if (result == Q5_LINE && q5_feed_begin(&x->feed, &x->travel))
		return queue(x, now);
	if (result == Q5_UNSUPPORTED)
		return q5_exec_stop(x, Q5_RUN_UNKNOWN, cmd->code);
	if (result == Q5_FORMAT)
		return rejected(x, cmd);
	return q5_exec_stop(x, Q5_RUN_POSITION, result);
}

int q5_exec_byte(Q5Executor *x, unsigned now, int byte) {
	if (!live(x, now))
		return 0;
	if (x->mode != Q5_RUN_IDLE || x->eof || byte < -1 || byte > 255)
		return q5_exec_stop(x, Q5_RUN_SOURCE, x->mode);
	x->step = x->positive = 0;
	x->eof = byte == -1;
	enum Q5Input result = q5_read_code(&x->reader, byte);
	if (result == Q5_HALT)
		return q5_exec_stop(x, Q5_RUN_CANCEL, x->reader.command.code);
	if (result == Q5_COMMAND) {
		if (x->heat.samples < 3)
			return q5_exec_stop(x, Q5_RUN_TEMPERATURE, Q5_HEAT_INPUT);
		return command(x, &x->reader.command, now);
	}
	if (result == Q5_PENDING || result == Q5_COMMENT)
		return x->eof ? finish(x, now) : 1;
	// A file has no serial peer to resend a line. Do not mask a
	// numbering error, even when it looks like a duplicate packet.
	return q5_exec_stop(x, Q5_RUN_SYNTAX, result);
}

static int home(Q5Executor *x, unsigned now, unsigned inputs, unsigned elapsed_us) {
	enum Q5HomePhase phase = q5_home_tick(&x->home, inputs, elapsed_us);
	if (phase == Q5_HOME_FAILED)
		return q5_exec_stop(x, x->home.fault == Q5_HOME_TIME ? Q5_RUN_TIMING : Q5_RUN_SWITCH,
			x->home.fault);
	x->step = x->home.step;
	x->positive = x->home.positive ? 7 : 0;
	x->delay_us = x->home.delay_us;
	if (phase != Q5_HOME_DONE)
		return 1;
	Q5Point p;
	Q5Position prior = x->position;
	if (!q5_home_position(&x->home, &p) || !logical(x, &p) ||
			!q5_locate(&x->position, &x->delta, x->machine, &p))
		return q5_exec_stop(x, Q5_RUN_POSITION, Q5_NOT_HOMED);
	x->position.e = prior.e;
	x->position.relative = prior.relative;
	x->position.relative_e = prior.relative_e;
	x->position.inches = prior.inches;
	x->position.feed = prior.feed;
	return finish(x, now);
}

int q5_exec_tick(Q5Executor *x, unsigned now, unsigned inputs, unsigned elapsed_us) {
	x->step = x->positive = 0;
	if (!live(x, now))
		return 0;
	if (inputs & Q5_HOME_CANCEL)
		return q5_exec_stop(x, Q5_RUN_CANCEL, inputs);
	if (x->mode == Q5_RUN_LEVEL) {
		int ok = survey_tick(x, inputs, elapsed_us);
#if OPENQ5_REVISION >= 14
		// Keep the last tower step time during settling and probe removal.
		if (ok && x->step)
			x->activity = now;
#endif
		return ok;
	}
	if (x->mode == Q5_RUN_HOME)
		return home(x, now, inputs, elapsed_us);
	if (inputs)
		return q5_exec_stop(x, Q5_RUN_SWITCH, inputs);
	switch (x->mode) {
	case Q5_RUN_FEED:
		if (elapsed_us < x->delay_us || elapsed_us-x->delay_us > Q5_MIN_TICK_US)
			return q5_exec_stop(x, Q5_RUN_TIMING, x->mode);
		x->step = x->feed.step;
		x->positive = x->feed.positive;
		return queue(x, now);
	case Q5_RUN_HEAT:
		return q5_heat_ready(&x->heat, x->waiting, now) ? finish(x, now) : 1;
	case Q5_RUN_DWELL:
		return now-x->started >= x->duration ? finish(x, now) : 1;
	case Q5_RUN_PAUSED: case Q5_RUN_IDLE: case Q5_RUN_REMOVE:
		return 1;
	default:
		return q5_exec_stop(x, Q5_RUN_MACHINE, x->mode);
	}
}
