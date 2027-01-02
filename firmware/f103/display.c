// The same FSMC wiring and panel setup as the installed DIAG-02.
// Keep its source intact so both recovery slots stay reproducible.
#include "firmware.h"
#include "survey.h"
#include "bench.h"
#ifdef OPENQ5_CONTROLLER
#include "controller.h"
#endif
#include "../../diagnostic/f103/touch.c"
#include "../../src/independent/home_font.h"

#define COMMAND REG16(0x6001fffe)
#define DATA REG16(0x60020000)
#define BCR REG32(0xa0000000)
#define BTR REG32(0xa0000004)

enum {
	BACKGROUND = 0x08e4, HEADER = 0x11a7, LINE = 0x222b,
	WHITE = 0xf7de, MUTED = 0x9df8, MINT = 0x572f, AMBER = 0xfe8a
};

static unsigned display;
static char identification[5];

static void bus_pins(uint32_t port, uint16_t pins) {
	for (unsigned pin = 0; pin < 16; ++pin)
		if (pins & BIT(pin))
			pin_mode(port, pin, 11);
}

static unsigned read_id(unsigned command) {
	COMMAND = command;
	(void)DATA;
	(void)DATA;
	unsigned high = DATA & 255;
	return (high << 8) | (DATA & 255);
}

static void coordinate(unsigned n) {
	DATA = n >> 8;
	DATA = n & 255;
}

static void window(unsigned x, unsigned y, unsigned w, unsigned h) {
	COMMAND = 0x2a;
	coordinate(x);
	coordinate(x+w-1);
	COMMAND = 0x2b;
	coordinate(y);
	coordinate(y+h-1);
	COMMAND = 0x2c;
}

static void box(unsigned x, unsigned y, unsigned w, unsigned h, uint16_t color) {
	window(x, y, w, h);
	for (unsigned left = w*h; left; --left)
		DATA = color;
}

static void label(unsigned x, unsigned y, unsigned size, const char *text, uint16_t ink, uint16_t bg) {
	while (*text && x+size*6 <= 320) {
		unsigned c = (uint8_t)*text++;
		if (c >= 'a' && c <= 'z')
			c -= 'a'-'A';
		if (c < ' ' || c > 'Z')
			c = '?';
		window(x, y, 6*size, 7*size);
		for (unsigned i = 0; i < 7; ++i) {
			uint8_t row = home_glyphs[c-' '][i];
			for (unsigned sy = 0; sy < size; ++sy)
				for (unsigned j = 0; j < 6; ++j)
					for (unsigned sx = 0; sx < size; ++sx)
						DATA = row & (0x80 >> j) ? ink : bg;
		}
		x += size*6;
	}
}

const char *diag_panel_start(void) {
	AHB |= BIT(8);
	(void)AHB;
	BSRR(GPIOD) = BIT(13+16);  // backlight off
	BSRR(GPIOC) = BIT(6+16);
	pin_mode(GPIOD, 13, 2);
	pin_mode(GPIOC, 6, 2);
	BCR = 0;
	// FSMC D0..15, A16, NOE, NWE and NE1. Exclude every motor pin.
	bus_pins(GPIOD, 0xcfb3);
	bus_pins(GPIOE, 0xff80);  // D4..D12. Leave PE5 and PE6 unchanged.
	// Nine nominal 8 MHz cycles. The mapped 72 MHz build uses 75.
	BTR = (7u << 8) | 2u;
	BCR = BIT(12) | BIT(4) | BIT(0);  // 16-bit SRAM bus, asynchronous, no WAIT
	diag_delay_us(10000);
	BSRR(GPIOC) = BIT(6);
	diag_delay_us(120000);
	display = read_id(0xd3);
	if (display != 0x9341)
		display = read_id(4);
	static const char hex[] = "0123456789ABCDEF";
	for (unsigned i = 0; i < 4; ++i)
		identification[i] = hex[(display >> (12-4*i)) & 15];
	diag_touch_init(display);
	if (display != 0x9341 && display != 0x8552) {
		display = 0;
		BCR = 0;
		return identification;
	}
	COMMAND = 0x11;  // leave sleep
	diag_delay_us(120000);
	// Use the Q5's reversed landscape setting on both controllers.
	// Change both address directions and keep the original color order.
	COMMAND = 0x36;
	DATA = display == 0x9341 ? 0x28 : 0x64;
	COMMAND = 0x3a;
	DATA = display == 0x9341 ? 0x55 : 5;
	COMMAND = 0x29;

	return identification;
}

int diag_panel_present(void) {
	return display != 0;
}

static uint16_t colors[12];
static char previous[12][48];

static void field(unsigned row, unsigned x, unsigned y, unsigned size, unsigned cells,
		const char *text, uint16_t color, uint16_t bg) {
	for (unsigned i = 0; i < cells; ++i) {
		char c = *text ? *text++ : ' ';
		if (previous[row][i] != c || color != colors[row]) {
			char glyph[] = {c, 0};
			label(x+i*6*size, y, size, glyph, color, bg);
			previous[row][i] = c;
		}
	}
	colors[row] = color;
}

enum Page {
	HOME, THERMAL, MEDIA, SWITCHES, SURVEY, SYSTEM, ALIGN
#ifdef OPENQ5_CONTROLLER
	, SIMULATION, SELECTED
#ifdef OPENQ5_TIMED
	, GRID_EDITOR
#endif
#endif
};
enum { DANGER = 0xfaca, ACCENT = 0x4e39, DARK = 0x1126 };
static enum Page page;
static unsigned first_file;
static int redraw, was_stopped;
static unsigned shown_grid, shown_rim;

static void button(unsigned x, unsigned y, const char *name) {
	box(x, y, 147, 38, HEADER);
	box(x, y, 3, 38, ACCENT);
	label(x+13, y+12, 2, name, WHITE, HEADER);
}

static void target_mark(void) {
	Point p = diag_target();
	box(p.x-14, p.y-1, 29, 3, MINT);
	box(p.x-1, p.y-14, 3, 29, MINT);
	box(p.x-2, p.y-2, 5, 5, WHITE);
	char text[16];
	append(number(append(text, "TAP "), diag_target_number()), " / 5");
	label(112, 74, 2, text, WHITE, BACKGROUND);
}

#ifdef OPENQ5_CONTROLLER
static unsigned selected_file, previous_actions, previous_bar;
static int was_trial;

static void simulation(Q5State *app) {
	const Q5Preview *v = q5_sim_view();
	unsigned active = q5_sim_active(), progress = q5_sim_progress();
	unsigned actions = app->stopped || app->trial ? 0 :
		active ? (v->state == Q5_HELD ? 2 : 1) : 3;
	const char *status = app->stopped ? "STOPPED" : app->trial ? "TRIAL LOCK" : q5_sim_status();
	uint16_t ink = v->state == Q5_REJECTED || app->stopped ? DANGER :
		v->state == Q5_FINISHED ? MINT : v->state == Q5_HELD ? AMBER : WHITE;
	field(0, 12, 47, 1, 38, q5_sim_title(), ACCENT, BACKGROUND);
	field(1, 12, 64, 2, 24, status, ink, BACKGROUND);
	char text[48];
	append(number(text, progress), "%");
	field(2, 273, 47, 1, 5, text, WHITE, BACKGROUND);
	unsigned pixels = progress*296/100;
	unsigned bar = (pixels << 16) | ink;
	if (previous_bar != bar) {
		previous_bar = bar;
		if (pixels)
			box(12, 90, pixels, 6, ink);
		if (pixels < 296)
			box(12+pixels, 90, 296-pixels, 6, LINE);
	}
	if (v->state == Q5_UNUSED && !active) {
		field(3, 12, 109, 1, 46, "SIMULATED SWITCHES AND TEMPERATURES", WHITE, BACKGROUND);
		field(4, 12, 128, 1, 46, "USE SD FILES TO PREVIEW A JOB.", MUTED, BACKGROUND);
		field(5, 12, 147, 1, 46, "NO MOTION, HEAT OR PRINTING.", AMBER, BACKGROUND);
	} else {
		char *p = number(append(text, "COMMANDS "), v->exec.commands);
		p = number(append(p, "    TIME "), v->total_ms/1000);
#if OPENQ5_REVISION >= 9
		if (v->source == Q5_FILE && v->exec.available)
			append(p, v->exec.survey ? " S GRID ON" : " S GRID OFF");
		else
#endif
			append(p, " S");
		field(3, 12, 109, 1, 46, text, WHITE, BACKGROUND);
#if OPENQ5_REVISION >= 9
		if (!q5_sim_line(text))
#endif
		{
			p = number(append(text, "EVENTS "), v->ticks);
			number(append(p, "    CONTACTS "), v->contacts);
		}
		field(4, 12, 128, 1, 46, text, WHITE, BACKGROUND);
		if (v->state == Q5_REJECTED) {
			p = number(append(text, "FAULT "), v->exec.fault);
			number(append(p, "    DETAIL "), v->exec.detail);
		} else {
			p = decimal(append(text, "MODEL ONLY   T "), v->exec.heat.temperature[0]);
			append(decimal(append(p, " C    B "), v->exec.heat.temperature[1]), " C");
		}
		field(5, 12, 147, 1, 46, text, AMBER, BACKGROUND);
	}
	if (previous_actions != actions) {
		previous_actions = actions;
		box(9, 168, 302, 38, BACKGROUND);
		if (actions) {
			button(9, 168, actions == 3 ? "DEMO JOB" : actions == 2 ? "RESUME" : "PAUSE");
			button(164, 168, actions == 3 ? "GRID TEST" : "CANCEL");
		}
	}
}

#if OPENQ5_REVISION >= 9
static unsigned shown_enabled;
#endif

static void selected(Q5State *app) {
#if OPENQ5_REVISION >= 9
	const Q5Map *map = q5_sim_map();
	shown_grid = map ? map->grid : 0;
	shown_rim = map ? map->rim : 0;
	shown_enabled = q5_sim_enabled();
#endif
	if (selected_file >= app->files) {
		label(12, 65, 2, "FILE UNAVAILABLE", DANGER, BACKGROUND);
		return;
	}
	const Q5Job *job = app->jobs+selected_file;
	label(12, 51, 1, "READ-ONLY FILE PREVIEW", ACCENT, BACKGROUND);
	label(12, 70, 2, job->alias, WHITE, BACKGROUND);
	char text[32];
	append(number(text, job->bytes), " BYTES");
	label(12, 98, 1, text, MUTED, BACKGROUND);
#if OPENQ5_REVISION >= 9
	if (map) {
		char *p = number(append(text, "MODEL GRID "), map->grid);
		p = number(append(p, "X"), map->grid);
		append(p, map->rim ? " RIM 89" : " AUTO");
		label(12, 123, 1, text, WHITE, BACKGROUND);
		label(12, 142, 1, "PRINTER STAYS IDLE.", AMBER, BACKGROUND);
		if (!app->stopped && !app->trial)
			button(164, 119, shown_enabled ? "GRID ON" : "GRID OFF");
	} else
#endif
	{
		label(12, 121, 1, "SIMULATED MOVEMENT AND TEMPERATURES.", WHITE, BACKGROUND);
		label(12, 140, 1, "THE PRINTER WILL STAY IDLE.", AMBER, BACKGROUND);
	}
	button(9, 168, "BACK");
	if (!app->stopped && !app->trial)
		button(164, 168, "SIMULATE");
}
#endif

static void frame(Q5State *app) {
	static const char *const titles[] = {
		"OPENQ5", "TEMPERATURE", "SD FILES", "ENDSTOPS", "BED PROFILE", "CONTROLLER"
#ifdef OPENQ5_CONTROLLER
		, "", "SIMULATION", "SD FILE"
#ifdef OPENQ5_TIMED
		, "GRID PREVIEW"
#endif
#endif
	};
	for (unsigned i = 0; i < 12; ++i)
		previous[i][0] = 0, colors[i] = 0;
	box(0, 0, 320, 240, BACKGROUND);
	if (page == ALIGN) {
		target_mark();
		return;
	}
	box(0, 0, 320, 34, DARK);
	box(0, 0, 4, 34, MINT);
	label(12, 10, 2, titles[page], WHITE, DARK);
	if (page == HOME) {
		label(96, 14, 1, Q5_SCREEN_ID, ACCENT, DARK);
		for (unsigned i = 0; i < 2; ++i) {
			unsigned x = i ? 164 : 9;
			box(x, 43, 147, 72, HEADER);
			box(x, 43, 147, 3, i ? ACCENT : AMBER);
			label(x+12, 55, 2, i ? "BED" : "NOZZLE", MUTED, HEADER);
			label(x+123, 80, 2, "C", WHITE, HEADER);
		}
		button(9, 123, "SD FILES");
		button(164, 123, "ENDSTOPS");
		button(9, 168, "PROFILE");
		button(164, 168, "SYSTEM");
	} else {
		label(236, 10, 2, "< HOME", MINT, DARK);
#ifdef OPENQ5_CONTROLLER
		if (page == SIMULATION)
			previous_actions = previous_bar = ~0u;
		if (page == SELECTED)
			selected(app);
#ifdef OPENQ5_TIMED
		if (page == SURVEY && !app->trial && !app->stopped)
			button(164, 168, "TRY GRID");
#endif
#endif
		if (page == MEDIA) {
			button(9, 168, "RESCAN");
			button(164, 168, "NEXT");
		} else if (page == SYSTEM) {
			button(9, 168, "ALIGN");
			button(164, 168, "STOP");
		} else if (page == THERMAL) {
			label(12, 48, 1, "HOT END   /   PC1", AMBER, BACKGROUND);
			label(12, 123, 1, "BED   /   PC0", ACCENT, BACKGROUND);
		}
	}
	box(0, 213, 320, 27, DARK);
	label(10, 223, 1, app->stopped ? "STOPPED   RESET REQUIRED" : "HEAT AND MOTION LOCKED",
		app->stopped ? DANGER : AMBER, DARK);
#ifdef OPENQ5_CONTROLLER
	if (page == HOME && !app->trial && !app->stopped) {
		box(190, 213, 130, 27, HEADER);
		label(207, 220, 2, "SIMULATE", MINT, HEADER);
	} else
#endif
		label(256, 223, 1, "READ ONLY", MUTED, DARK);
}

static void thermal(Q5State *app) {
	for (unsigned i = 0; i < 2; ++i) {
		unsigned y = i ? 140 : 65;
		field(2*i, 12, y, 2, 25, i ? app->io.bed : app->io.tool,
			app->io.temperature[i] == INVALID_TEMP ? DANGER : WHITE, BACKGROUND);
		field(2*i+1, 12, y+25, 1, 36, app->io.history[i].range, MUTED, BACKGROUND);
	}
}

static void overview(Q5State *app) {
	for (unsigned i = 0; i < 2; ++i) {
		int t = app->io.temperature[i];
		char text[16];
		if (t == INVALID_TEMP)
			append(text, "FAULT");
		else
			decimal(text, t);
		field(i, i ? 176 : 21, 78, 3, 6, text, t == INVALID_TEMP ? DANGER : WHITE, HEADER);
	}
	field(2, 204, 10, 2, 9, app->io.time, WHITE, DARK);
	field(3, 150, 14, 1, 7, app->trial ? "TRIAL" : app->slot == SLOT_A ? "SLOT A" : "SLOT B",
		app->trial ? AMBER : MINT, DARK);
}

static void files(Q5State *app) {
	if (first_file >= app->files)
		first_file = 0;
	field(0, 12, 44, 1, 46, app->io.card.status, ACCENT, BACKGROUND);
	for (unsigned i = 0; i < 4; ++i) {
		unsigned n = first_file+i;
		const char *name = n < app->files ? app->jobs[n].name :
			i || app->files ? "" : "NO GCODE FILES";
		field(i+1, 12, 62+i*24, 2, 25, name, WHITE, BACKGROUND);
	}
}

static void survey(Q5State *app) {
	const Q5Profile *config = &app->profile;
	char text[22];
	char *end = number(text, config->grid);
	number(append(end, " X "), config->grid);
	field(0, 170, 61, 2, 12, config->grid ? text : "NO PROFILE", WHITE, BACKGROUND);
	append(number(text, config->grid*config->grid), " POINTS");
	field(1, 170, 88, 2, 12, text, ACCENT, BACKGROUND);
	field(2, 170, 116, 1, 23, config->rim ? "RINGS 89 / 95 MM" : "RADIUS 95 MM", MUTED, BACKGROUND);
	field(3, 170, 135, 1, 23, config->source, WHITE, BACKGROUND);
	field(4, 170, 154, 1, 24, app->io.card.status, MUTED, BACKGROUND);
#ifndef OPENQ5_TIMED
	field(5, 170, 180, 1, 23, "PREVIEW ONLY", AMBER, BACKGROUND);
#endif
}

static void plot(const Q5Profile *config) {
	shown_grid = config->grid;
	shown_rim = config->rim;
	if (!shown_grid)
		return;
	// Outline and nodes use the same physical axes as the serial preview.
	int x = 75;
	for (int y = 0; y <= 75; ++y) {
		int prior = x;
		while (x*x+y*y > 75*75)
			--x;
		for (int dy = -1; dy <= 1; dy += 2) {
			box(84+x, 123+dy*y, prior-x+1, 1, LINE);
			box(84-prior, 123+dy*y, prior-x+1, 1, LINE);
		}
	}
	Q5Node node;
	for (unsigned i = 0; q5_grid_point(shown_grid, shown_rim, i, &node); ++i) {
		int px = 84+node.x*72/Q5_OUTER;
		int py = 123-node.y*72/Q5_OUTER;
		box(px-1, py-1, 3, 3, i ? MINT : AMBER);
	}
}

#ifdef OPENQ5_TIMED
static Q5Profile manual;

static void grid_editor(const Q5State *app) {
	plot(&manual);
	unsigned n = manual.grid;
	char text[28];
	char *end = number(text, n);
	number(append(end, "X"), n);
	unsigned offset = n > 9 ? 0 : 12;
	box(165, 44, 37, 38, HEADER);
	box(276, 44, 35, 38, HEADER);
	label(177, 56, 2, "-", MINT, HEADER);
	label(287, 56, 2, "+", MINT, HEADER);
	label(209+offset, 56, 2, text, WHITE, BACKGROUND);
	append(number(text, n*n), " POINTS");
	label(167, 91, 1, text, ACCENT, BACKGROUND);
	label(248, 91, 1, "RAM ONLY", AMBER, BACKGROUND);
	box(165, 107, 146, 40, HEADER);
	label(176, 113, 1, "SECOND RING", MUTED, HEADER);
	label(176, 127, 2, manual.rim ? "89 MM" : "AUTO", WHITE, HEADER);
	label(167, 153, 1, "OUTER RING 95 MM", MUTED, BACKGROUND);
	if (!app->trial && !app->stopped)
		button(164, 168, "SIMULATE");
}
#endif

void q5_ui_update(Q5State *app) {
	if (!display)
		return;
#ifdef OPENQ5_CONTROLLER
	// A rescan can move a different job into the same row. Discard the
	// confirmation page before replacing the catalog, including via USB.
	if (page == SELECTED && q5_equal(app->io.card.status, "READING SD")) {
		page = MEDIA;
		redraw = 1;
	}
#if OPENQ5_REVISION >= 9
	if (page == SELECTED) {
		const Q5Map *map = q5_sim_map();
		if (shown_grid != (map ? map->grid : 0) || shown_rim != (map ? map->rim : 0) ||
				shown_enabled != q5_sim_enabled())
			redraw = 1;
	}
#endif
	if (was_trial != app->trial) {
		was_trial = app->trial;
		redraw = 1;
	}
#endif
	if (redraw || app->stopped != was_stopped ||
			(page == SURVEY && (shown_grid != app->profile.grid || shown_rim != app->profile.rim))) {
		redraw = 0;
		was_stopped = app->stopped;
		frame(app);
		if (page == SURVEY)
			plot(&app->profile);
#ifdef OPENQ5_TIMED
		if (page == GRID_EDITOR)
			grid_editor(app);
#endif
	}
	switch (page) {
	case HOME:
		overview(app);
		break;
	case MEDIA:
		files(app);
		break;
	case THERMAL:
		thermal(app);
		break;
	case SWITCHES:
		for (unsigned i = 0; i < 4; ++i) {
			char counts[44];
			q5_counts(counts, &app->switches, i);
			field(i, 12, 45+42*i, 2, 25, app->io.input[i], WHITE, BACKGROUND);
			field(i+4, 12, 66+42*i, 1, 40, counts, MUTED, BACKGROUND);
		}
		break;
	case SURVEY:
		survey(app);
		break;
	case SYSTEM:
		field(0, 12, 48, 2, 25, app->io.chip, WHITE, BACKGROUND);
		field(1, 12, 72, 2, 25, app->io.lcd, WHITE, BACKGROUND);
		field(2, 12, 96, 2, 25, app->io.flash, WHITE, BACKGROUND);
		field(3, 12, 123, 1, 44, diag_mapping(), MUTED, BACKGROUND);
		field(4, 12, 143, 1, 44, diag_alignment(), MINT, BACKGROUND);
		break;
#ifdef OPENQ5_CONTROLLER
	case SIMULATION:
		simulation(app);
		break;
	case SELECTED:
#ifdef OPENQ5_TIMED
	case GRID_EDITOR:
#endif
		break;
#endif
	case ALIGN:
		break;
	}
}

void q5_ui_start(Q5State *app) {
	const char *lcd = diag_panel_start();
	diag_identify(&app->io, lcd);
	if (!display)
		return;
	// The five-target check on this Q5 found transposed touch wiring.
	current.swap = display == 0x8552;
	describe();
	redraw = 1;
	q5_ui_update(app);
	BSRR(GPIOD) = BIT(13);
}

static void show(enum Page next) {
	page = next;
	redraw = 1;
}

void q5_ui_touch(Q5State *app) {
	Point p;
	unsigned event = diag_gesture(&app->io, &p);
	if (page == ALIGN) {
		if (event == TIMED_OUT || (event == TAP && diag_next_target(app->io.seconds)))
			show(SYSTEM);
		else if (event == TAP)
			redraw = 1;
		return;
	}
	if (event == HOLD) {
		diag_begin_targets(app->io.seconds);
		show(ALIGN);
		return;
	}
	if (event != TAP || (unsigned)p.x > 319 || (unsigned)p.y > 239)
		return;
	if (page != HOME && p.y < 40 && p.x >= 215) {
		show(HOME);
		return;
	}
#ifdef OPENQ5_CONTROLLER
#ifdef OPENQ5_TIMED
	if (page == GRID_EDITOR && !app->stopped && !app->trial) {
		if (p.x < 164 || p.x >= 311)
			return;
		if (p.y >= 44 && p.y < 82) {
			if (p.x < 202 && manual.grid > 5)
				--manual.grid;
			else if (p.x >= 276 && manual.grid < 13)
				++manual.grid;
			else
				return;
			redraw = 1;
		} else if (p.y >= 107 && p.y < 147) {
			manual.rim = manual.rim ? 0 : 89;
			redraw = 1;
		} else if (p.y >= 168 && p.y < 206) {
			if (q5_sim_active() || q5_sim_grid(app, manual.grid, manual.rim))
				show(SIMULATION);
		}
		return;
	}
#endif
	if (page == HOME && p.x >= 190 && p.y >= 213 && !app->stopped && !app->trial) {
		show(SIMULATION);
		return;
	}
#if OPENQ5_REVISION >= 9
	if (page == SELECTED && p.x >= 164 && p.x < 311 && p.y >= 119 && p.y < 157) {
		if (q5_sim_map() && shown_enabled == q5_sim_enabled() && shown_grid &&
				q5_sim_enable(app, !shown_enabled))
			redraw = 1;
		return;
	}
#endif
	if (page == MEDIA && p.y >= 56 && p.y < 152 && !app->stopped && !app->trial) {
		selected_file = first_file+(p.y-56)/24;
		if (selected_file < app->files)
			show(SELECTED);
		return;
	}
#endif
	if (p.x < 9 || p.x >= 311 || (p.x >= 156 && p.x < 164))
		return;
	int right = p.x >= 164;
	if (page == HOME && p.y >= 43 && p.y < 115) {
		show(THERMAL);
	} else if (page == HOME && p.y >= 123 && p.y < 161) {
#ifdef OPENQ5_CONTROLLER
		if (!right && q5_sim_active()) {
			show(SIMULATION);
			return;
		}
#endif
		show(right ? SWITCHES : MEDIA);
		if (!right && !app->stopped)
			q5_card(app);
	} else if (p.y >= 168 && p.y < 206) {
		if (page == HOME) {
			show(right ? SYSTEM : SURVEY);
#ifdef OPENQ5_CONTROLLER
#ifdef OPENQ5_TIMED
		} else if (page == SURVEY && right && !app->stopped && !app->trial) {
			manual = app->profile;
			if (!manual.grid)
				manual.grid = 10;
			show(GRID_EDITOR);
#endif
		} else if (page == SIMULATION && !app->stopped && !app->trial) {
			if (!q5_sim_active())
				q5_sim_start(app, right ? Q5_GRID : Q5_DEMO, 0);
			else if (right)
				q5_sim_stop();
			else
				q5_sim_toggle();
		} else if (page == SELECTED) {
			if (!right)
				show(MEDIA);
			else if (q5_sim_start(app, Q5_FILE, selected_file))
				show(SIMULATION);
#endif
		} else if (page == MEDIA && right && app->files > 4) {
			first_file += 4;
		} else if (page == MEDIA && !right && !app->stopped) {
			q5_card(app);
		} else if (page == SYSTEM && right) {
			q5_stop(app);
		} else if (page == SYSTEM && !right) {
			diag_begin_targets(app->io.seconds);
			show(ALIGN);
		}
	}
}

int q5_bench_panel(void) {
	return display == 0x8552 && !calibrating;
}

// Use the painted button bounds for both drawing and touch recognition.
enum {
	CANCEL_X = 9, HOLD_X = 164, BUTTON_Y = 155, BUTTON_WIDTH = 147, BUTTON_HEIGHT = 48
};

int q5_bench_touch(const DiagReadings *r) {
#if OPENQ5_REVISION >= 24
	if (r->touch_error)
		return Q5_PANEL_FAULT;
	if (!r->x && !r->y)
		return Q5_PANEL_CLEAR;
	Point p = convert(&current, (Point){r->x, r->y});
	if (p.y >= BUTTON_Y && p.y < BUTTON_Y+BUTTON_HEIGHT) {
		if (p.x >= CANCEL_X && p.x < CANCEL_X+BUTTON_WIDTH)
			return Q5_PANEL_CANCEL;
		if (p.x >= HOLD_X && p.x < HOLD_X+BUTTON_WIDTH)
			return Q5_PANEL_HOLD;
	}
	return Q5_PANEL_OTHER;
#else
	if (r->touch_error)
		return -1;
	if (!r->x && !r->y)
		return 0;
	Point p = convert(&current, (Point){r->x, r->y});
	return p.x >= 164 && p.x < 311 && p.y >= 155 && p.y < 203 ? 1 : -1;
#endif
}

#if OPENQ5_REVISION >= 28
static int show_nozzle, fan_only;

// The prompt still uses the normal 8 MHz panel setup. Its temperatures
// are the same readings that qualify the next hold or release.
void q5_bench_temperatures(int tool, int bed) {
	if (!show_nozzle)
		return;
	char value[8];
	decimal(value, tool);
	field(0, 60, 104, 2, 5, value, WHITE, BACKGROUND);
	decimal(value, bed);
	field(1, 204, 104, 2, 5, value, WHITE, BACKGROUND);
}

// Change the bus timing only with the drivers off, before starting the
// regulator at 72 MHz. DATAST=71 keeps a 1 us data phase.
int q5_bench_display_fast(void) {
	const unsigned timing = (71u << 8) | 15u;
	const unsigned mode = BIT(12) | BIT(4) | BIT(0);
	if (!show_nozzle || !q5_bench_panel() || (BCR & mode) != mode)
		return 0;
	BCR = 0;
	(void)BCR;
	BTR = timing;
	BCR = mode;
	return (BCR & mode) == mode && (BTR & 0xff0f) == timing;
}

static const struct {
	uint16_t x, y, size, cells, ink;
} live_field[] = {
	{12, 68, 3, 5, WHITE}, {172, 68, 3, 5, WHITE},
	{12, 102, 2, 12, AMBER}, {172, 102, 2, 11, MINT}
};

static void live_screen(void) {
	box(0, 34, 320, 119, BACKGROUND);
	label(12, 44, 2, "NOZZLE C", ACCENT, BACKGROUND);
	label(172, 44, 2, "BED C", ACCENT, BACKGROUND);
	label(12, 131, 1, "KEEP CLEAR UNTIL RESET. NOZZLE MAY BE HOT.", AMBER, BACKGROUND);
	for (unsigned r = 0; r < 4; ++r)
		for (unsigned i = 0; i < live_field[r].cells; ++i)
			previous[r][i] = ' ';
}

// Use a snapshot from the control loop. Never start a second ADC read
// for the display. One changed character per pass leaves time for the
// next input, link and thermal checks even when all digits change.
void q5_bench_live(unsigned at, int tool, int bed, const char *phase) {
	static unsigned frame, row, cell;
	static char text[4][13];
	if (!frame || row == 4) {
		if (at == frame)
			return;
		frame = at;
		decimal(text[0], tool);
		decimal(text[1], bed);
		append(text[2], fan_only || q5_equal(phase, "COOLING") ? "HEAT OFF" : "TARGET 215 C");
		append(text[3], phase);
		row = 0;
	}
	while (row < 4) {
		unsigned r = row, i = cell, size = live_field[r].size;
		char c = text[r][i];
		if (!c) {
			c = ' ';
			text[r][i+1] = 0;
		}
		if (++cell == live_field[r].cells) {
			cell = 0;
			++row;
		}
		if (previous[r][i] == c)
			continue;
		char glyph[] = {c, 0};
		label(live_field[r].x+i*6*size, live_field[r].y, size, glyph, live_field[r].ink, BACKGROUND);
		previous[r][i] = c;
		break;
	}
}
#endif

void q5_bench_prompt(int release) {
	box(HOLD_X, BUTTON_Y, BUTTON_WIDTH, BUTTON_HEIGHT, release ? MINT : AMBER);
	label(185, 172, 2, release ? "RELEASE" : "HOLD 1 S", BACKGROUND, release ? MINT : AMBER);
}

void q5_bench_screen(enum Q5Check which) {
#if OPENQ5_REVISION >= 28
	fan_only = which == FANCHECK;
	show_nozzle = fan_only || q5_feed_mm(which) || which == HOTEND;
#ifdef Q5_USB_CLEAN
	if (which == CLEAN_NOZZLE) {
		show_nozzle = 1;
		box(0, 0, 320, 240, BACKGROUND);
		box(0, 0, 320, 34, DARK);
		label(12, 10, 2, "CLEAN NOZZLE / 215 C", AMBER, DARK);
		label(12, 220, 1, "PROBE OFF. HEATSINK FAN ON. NO MOTION. 30 S HOLD.", ACCENT, BACKGROUND);
		return;
	}
#endif
#endif
	box(0, 0, 320, 240, BACKGROUND);
	box(0, 0, 320, 34, DARK);
	label(12, 10, 2, "SUPERVISED TEST", WHITE, DARK);
#ifdef OPENQ5_REFERENCE
	(void)which;
#if OPENQ5_REVISION >= 15
#if OPENQ5_REVISION >= 16
#if OPENQ5_REVISION >= 22
#if OPENQ5_REVISION >= 27
	if (q5_feed_mm(which)) {
#if OPENQ5_REVISION >= 29
		label(12, 50, 2, which == FEED10 ? "FEED 10 MM / 215 C" : "FEED 1 MM / 215 C", AMBER, BACKGROUND);
#else
		label(12, 50, 2, "FEED 1 MM / 215 C", AMBER, BACKGROUND);
#endif
		label(12, 71, 1, "PROBE OFF. HEATSINK FAN ON. HEAD STAYS STILL.", WHITE, BACKGROUND);
	} else
#endif
#if OPENQ5_REVISION >= 26
	if (which == FANCHECK) {
		label(12, 50, 2, "FAN CHECK / 8 S", AMBER, BACKGROUND);
		label(12, 71, 1, "WATCH BOTH FANS. HEAT AND MOTORS OFF.", WHITE, BACKGROUND);
	} else if (which == HOTEND) {
#if OPENQ5_REVISION >= 28
		label(12, 50, 2, "NOZZLE / 215 C", AMBER, BACKGROUND);
#else
		label(12, 50, 2, "NOZZLE 60 THEN 215 C", AMBER, BACKGROUND);
#endif
		label(12, 71, 1, "PROBE OFF. HEATSINK FAN ON. NO MOTION.", WHITE, BACKGROUND);
	} else
#endif
#if OPENQ5_REVISION >= 25
	if (which == BEDCHECK) {
		label(12, 50, 2, "BED CHECK / NO MOTION", AMBER, BACKGROUND);
		label(12, 71, 1, "BED HEAT UP TO 10 S. 30 C TARGET. NOZZLE OFF.", WHITE, BACKGROUND);
	} else if (which == HOTRINGS) {
		label(12, 50, 2, "BED 65 C / 208 POINTS", AMBER, BACKGROUND);
		label(12, 71, 1, "FIT PROBE. MOTION AFTER UP TO 15 MIN OF HEAT.", WHITE, BACKGROUND);
	} else
#endif
	if (which == RINGS) {
		label(12, 50, 2, "PROBE 208 POINTS", AMBER, BACKGROUND);
		label(12, 71, 1, "FIT PROBE. 100 INNER, 3 RINGS. TWO CONTACTS EACH.", WHITE, BACKGROUND);
	} else
#endif
	if (which == GRID) {
#if OPENQ5_REVISION >= 17
		label(12, 50, 2, "PROBE 10 X 10", AMBER, BACKGROUND);
		label(12, 71, 1, "FIT PROBE. 100 POINTS, TWO CONTACTS EACH.", WHITE, BACKGROUND);
#else
		label(12, 50, 2, "PROBE 5 X 5", AMBER, BACKGROUND);
		label(12, 71, 1, "PROBE REQUIRED. HOME, 25 POINTS, RETURN.", WHITE, BACKGROUND);
#endif
	} else
#endif
	if (which == CENTER) {
		label(12, 50, 2, "CENTER PROBE", AMBER, BACKGROUND);
#if OPENQ5_REVISION >= 17
		label(12, 71, 1, "FIT PROBE. FAST, BACK OFF, SLOW, RETURN.", WHITE, BACKGROUND);
#else
		label(12, 71, 1, "FIT PROBE. HOME, TOUCH BED AND RETURN.", WHITE, BACKGROUND);
#endif
	} else {
		label(12, 50, 2, "TWO PASS HOME", AMBER, BACKGROUND);
		label(12, 71, 1, "CHECK SWITCHES TWICE. TRIM AND LOWER 10 MM.", WHITE, BACKGROUND);
	}
#elif OPENQ5_REVISION >= 13
	label(12, 50, 2, "TWO PASS HOME", AMBER, BACKGROUND);
	label(12, 71, 1, "CHECK SWITCHES TWICE. TRIM AND LOWER 10 MM.", WHITE, BACKGROUND);
#elif OPENQ5_REVISION >= 10
	label(12, 50, 2, "HOME THEN DOWN 10 MM", AMBER, BACKGROUND);
#if OPENQ5_REVISION >= 11
	label(12, 71, 1, "EACH TOWER STOPS AT ITS OWN SWITCH", WHITE, BACKGROUND);
#else
	label(12, 71, 1, "MAX UP MM   X 8   Y 16   Z 4", WHITE, BACKGROUND);
#endif
#else
	label(12, 50, 2, "TOWER HOMING TEST", AMBER, BACKGROUND);
#endif
#elif defined(OPENQ5_DESCENT)
	(void)which;
	label(12, 50, 2, "LOWER 2 MM", AMBER, BACKGROUND);
#else
	label(12, 50, 2, which == LOWER ? "LOWER 0.5 MM" :
		which == NOZZLE ? "NOZZLE PULSE 0.4 S" : "BED PULSE 0.7 S", AMBER, BACKGROUND);
#endif
	label(12, 84, 1, "KEEP CLEAR. STAY AT THE POWER SWITCH.", WHITE, BACKGROUND);
#if OPENQ5_REVISION >= 28
	if (show_nozzle) {
		colors[0] = colors[1] = 0;
		label(12, 104, 2, "NOZ       C BED       C", ACCENT, BACKGROUND);
		label(12, 128, 1, "HOLD UNTIL GREEN. RELEASE TO START.", WHITE, BACKGROUND);
	} else
#endif
	{
		label(12, 104, 1, "HOLD UNTIL GREEN. RELEASE TO START.", WHITE, BACKGROUND);
		label(12, 124, 1, "TOUCH AGAIN TO STOP. RESET FOLLOWS.", MUTED, BACKGROUND);
	}
	box(CANCEL_X, BUTTON_Y, BUTTON_WIDTH, BUTTON_HEIGHT, HEADER);
	label(44, 172, 2, "CANCEL", WHITE, HEADER);
	q5_bench_prompt(0);
	label(12, 220, 1, "ONE TEST ONLY    /    NO PRINTING", ACCENT, BACKGROUND);
}

void q5_bench_running(void) {
#ifdef OPENQ5_REFERENCE
#if OPENQ5_REVISION >= 28
	if (show_nozzle)
		live_screen();
	else
#endif
	{
		box(12, 104, 296, 12, BACKGROUND);
#if OPENQ5_REVISION >= 26
		label(12, 104, 1, "KEEP CLEAR UNTIL RESET. BED OR NOZZLE MAY BE HOT.", AMBER, BACKGROUND);
#elif OPENQ5_REVISION >= 25
		label(12, 104, 1, "KEEP CLEAR UNTIL RESET. BED MAY BE HOT.", AMBER, BACKGROUND);
#elif OPENQ5_REVISION >= 15
		label(12, 104, 1, "KEEP CLEAR UNTIL THE MOTORS STOP.", AMBER, BACKGROUND);
#elif OPENQ5_REVISION >= 13
		label(12, 104, 1, "TWO APPROACHES THEN DOWN WITH OFFSETS.", AMBER, BACKGROUND);
#elif OPENQ5_REVISION >= 10
		label(12, 104, 1, "EACH TOWER UP. THEN ALL DOWN 10 MM.", AMBER, BACKGROUND);
#else
		label(12, 104, 1, "TWO MOVES UP AND DOWN. KEEP CLEAR.", AMBER, BACKGROUND);
#endif
	}
#endif
	box(9, 155, 302, 48, DANGER);
	label(40, 172, 2, "TOUCH SCREEN TO STOP", BACKGROUND, DANGER);
}

void q5_bench_exit(void) {
	show(HOME);
}
