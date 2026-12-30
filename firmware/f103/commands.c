#include "firmware.h"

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
