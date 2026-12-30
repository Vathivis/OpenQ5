// PC-only adapter for the unmodified DEV-13 survey and file interpreter.
// The only host operations are a read from the selected file and a report.
#ifndef __wasm32__
#error This adapter belongs to the offline 32-bit WebAssembly target
#endif
#include "../firmware/f103/controller.h"

__attribute__((import_module("model"), import_name("report")))
void emit_line(const char *text);

void q5_line(const char *text) {
	emit_line(text);
}

__attribute__((import_module("model"), import_name("read")))
int read_bytes(uint32_t offset, uint8_t *out, unsigned count);

static Q5State app;
static Q5FatVolume volume;
static unsigned size, opened, writes;
static uint8_t profile[128];

// Named fields from the same test Q5 as native_delta_test.py. The nozzle
// and bed gains match the linked ARM board model. No EEPROM file is used.
const char *q5_inspect_settings(Q5Machine *m) {
	*m = (Q5Machine){
		.steps = {80000, 80000, 80000, 367000}, .length = {105000, 105000, 218529},
		.probe = {0, 0, 18500}, .rod = 214100, .radius = 106900, .printable = 105000,
		.home = {30000, 30000, 30000}, .angle = {210000, 330000, 90000},
		.offset = {26, 18, 0}, .drive = 3, .hotend = 1, .bed = 1,
		.invert = {0, 0, 0, 1}, .direction = {1, 1, 1}
	};
	return 0;
}

int q5_saved_heat(Q5HeatGain gain[2]) {
	gain[0] = (Q5HeatGain){1, 255, 24000, 880, 80000};
	gain[1] = (Q5HeatGain){0, 255, 196000, 33020, 290000};
	return 1;
}

const char *q5_inspect_heat(Q5HeatGain gain[2]) {
	q5_saved_heat(gain);
	return 0;
}

// No GPIO, USB, timer, display or card driver is linked here.
int usb_safe(void) {
	return !writes;
}

int q5_timing_busy(void) {
	return 0;
}

int q5_equal(const char *a, const char *b) {
	while (*a && *a == *b) {
		++a;
		++b;
	}
	return *a == *b;
}

void q5_card(Q5State *state) {
	// This adapter uses a temporary survey and never mounts a real card.
	state->stopped = 1;
}

unsigned q5_disk_status(unsigned drive) {
	return drive == 1 && opened ? 4 : 1;
}

unsigned q5_disk_write(unsigned drive, const void *input, uint32_t sector, unsigned count) {
	(void)drive;
	(void)input;
	(void)sector;
	(void)count;
	++writes;
	return 4;
}

unsigned q5_disk_read(unsigned drive, void *target, uint32_t sector, unsigned count) {
	if (q5_disk_status(drive) != 4 || count != 1 || sector < volume.fat_base)
		return 1;
	uint8_t *p = target;
	for (unsigned i = 0; i < Q5_SECTOR_SIZE; ++i)
		p[i] = 0;
	if (sector < volume.data_base) {
		// Directory cluster 2, then one contiguous chain from cluster 3.
		unsigned first = (sector-volume.fat_base)*128;
		for (unsigned i = 0; i < 128 && first+i < volume.entries; ++i) {
			unsigned c = first+i;
			unsigned next = c < 3 || c+1 == volume.entries ? 0x0fffffff : c+1;
			q5_fat_put32(p+4*i, next);
		}
		return 0;
	}
	unsigned index = sector-volume.data_base-1;
	if (index >= volume.entries-3)
		return 1;
	unsigned offset = index*Q5_SECTOR_SIZE;
	unsigned length = size-offset;
	if (length > Q5_SECTOR_SIZE)
		length = Q5_SECTOR_SIZE;
	return read_bytes(offset, p, length) ? 0 : 1;
}

const char *q5_job_open(Q5State *state, Q5Stream *stream, unsigned index) {
	if (opened || state != &app || index || !size)
		return "FILE UNAVAILABLE";
	unsigned sectors = 1+(size-1)/Q5_SECTOR_SIZE;
	unsigned fat = (sectors+3+127)/128;
	volume = (Q5FatVolume){
		.type = Q5_FAT32, .drive = 1, .cluster_size = 1, .copies = 1, .id = 1,
		.entries = sectors+3, .fat_size = fat, .fat_base = 32, .root = 2,
		.data_base = 32+fat, .sector = UINT32_MAX
	};
	opened = q5_stream_open(stream, &volume, 3, size);
	return opened ? 0 : "FILE UNAVAILABLE";
}

void q5_job_close(void) {
	opened = 0;
}

__attribute__((export_name("profile"))) uint8_t *profile_bytes(void) {
	return profile;
}

static void evaluate(void) {
	while (q5_sim_active() && q5_sim_view()->state != Q5_HELD)
		q5_sim_service(&app);
	q5_sim_command(&app, "SIM?");
	q5_sim_command(&app, "SIM LINE?");
	q5_sim_command(&app, "SIM MAP?");
	q5_sim_command(&app, "SIM QUEUE?");
}

// One fresh instance per file. A pause is a result, never permission to
// continue. The host can explicitly resume the virtual job.
__attribute__((export_name("start"))) int start(unsigned bytes, unsigned config, unsigned correct) {
	if (size || !bytes || correct > 1 || (!config && correct))
		return 0;
	size = bytes;
	app.files = 1;
	append(app.jobs[0].alias, "PLATE000.GCO");
	app.profile = (Q5Profile){10, 0, "DEFAULT"};
	if (config) {
		if (!q5_parse(&app.profile, profile, config) ||
				!q5_sim_grid(&app, app.profile.grid, app.profile.rim))
			return 0;
		evaluate();
		if (q5_sim_view()->state != Q5_FINISHED || !q5_sim_enable(&app, correct))
			return 0;
	}
	if (!q5_sim_start(&app, Q5_FILE, 0))
		return 0;
	evaluate();
	return writes || app.stopped ? 0 : (int)q5_sim_view()->state;
}

__attribute__((export_name("resume"))) int resume(void) {
	if (q5_sim_view()->state != Q5_HELD || !opened || writes)
		return 0;
	q5_sim_toggle();
	evaluate();
	return writes || app.stopped ? 0 : (int)q5_sim_view()->state;
}
