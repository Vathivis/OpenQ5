// The board uses the reconstructed FAT reader and file listing code with
// a bounded SDIO adapter. No code in this target can transmit an SD block.
#include "firmware.h"
#ifdef OPENQ5_CONTROLLER
#include "controller.h"
#endif
#include "../../src/f103/sd_list.h"
#include "../../src/f103/sd_file.h"

static Q5State *session;
static uint32_t first_sector, sectors;
static unsigned remaining;
static Q5FatVolume volume;
static uint16_t name_buffer[256];
static uint32_t scratch[128];

unsigned q5_disk_status(unsigned drive) {
	return drive == 1 && session ? 4 : 1;
}

unsigned q5_disk_write(unsigned drive, const void *data, uint32_t sector, unsigned count) {
	(void)drive;
	(void)data;
	(void)sector;
	(void)count;
	return 4;
}

unsigned q5_disk_read(unsigned drive, void *target, uint32_t sector, unsigned count) {
	if (drive != 1 || !session || !count || count > remaining ||
			sector-first_sector >= sectors || count > sectors-(sector-first_sector))
		return 1;
	remaining -= count;
	uint8_t *p = target;
	while (count--) {
		if (diag_sector(sector++, scratch))
			return 1;
		for (unsigned i = 0; i < 512; ++i)
			*p++ = ((const uint8_t *)scratch)[i];
	}
	return 0;
}

static int upper(int c) {
	return c >= 'a' && c <= 'z' ? c-'a'+'A' : c;
}

#if OPENQ5_REVISION >= 14
static int bin_extension(unsigned a, unsigned b, unsigned c) {
	return upper(a) == 'B' && upper(b) == 'I' && upper(c) == 'N';
}

// A reset passes through the SD loader. Inspect the on-card names
// before the panel drops a row or shortens it to its printable alias.
void openq5_check_update_name(const Q5FatDirectory *dir) {
	if (!session || session->update_pending)
		return;
	const uint8_t *alias = dir->entry;
	if (bin_extension(alias[8], alias[9], alias[10])) {
		session->update_pending = 1;
		return;
	}
	if (dir->long_index == UINT16_MAX)
		return;
	const uint16_t *end = dir->long_name;
	while (*end)
		++end;
	if (end-dir->long_name >= 4 && end[-4] == '.' && bin_extension(end[-3], end[-2], end[-1]))
		session->update_pending = 1;
}
#endif

static int equal_name(const char *name, const char *expected) {
	while (*name && upper(*name) == *expected) {
		++name;
		++expected;
	}
	return !*name && !*expected;
}

static const char *extension_of(const char *s) {
	const char *extension = "";
	while (*s) {
		if (*s++ == '.')
			extension = s;
	}
	return extension;
}

static int job_name(const char *s) {
	const char *extension = extension_of(s);
	return equal_name(extension, "GCODE") || equal_name(extension, "GCO") ||
		equal_name(extension, "G") || equal_name(extension, "GC");
}

static const char *mount(const uint8_t *b, uint32_t *buffer) {
	if (q5_fat_get16(b+510) != 0xaa55)
		return "SD NO SIGNATURE";
	first_sector = 0;
	sectors = UINT32_MAX;
	if (q5_fat_get16(b+11) != 512 || (b[0] != 0xeb && b[0] != 0xe9)) {
		const uint8_t *part = b+446;
		unsigned i = 0;
		while (i < 4 && part[4] != 0x0b && part[4] != 0x0c) {
			part += 16;
			++i;
		}
		if (i == 4)
			return "SD NEED FAT32";
		first_sector = q5_fat_get32(part+8);
		sectors = q5_fat_get32(part+12);
		if (!first_sector || !sectors || sectors-1 > UINT32_MAX-first_sector)
			return "SD BAD PARTITION";
		const char *error = diag_sector(first_sector, buffer);
		if (error)
			return error;
	}
	uint32_t total = q5_fat_get32(b+32), size = q5_fat_get32(b+36), root = q5_fat_get32(b+44);
	unsigned spc = b[13], reserved = q5_fat_get16(b+14), copies = b[16];
	unsigned flags = q5_fat_get16(b+40), active = flags & 0x80 ? flags & 15 : 0;
	if (q5_fat_get16(b+510) != 0xaa55 || q5_fat_get16(b+11) != 512 || q5_fat_get16(b+17) ||
			q5_fat_get16(b+19) || q5_fat_get16(b+22) || q5_fat_get16(b+42) || !spc || spc > 128 ||
			(spc & (spc-1)) || !reserved || !copies || copies > 2 || active >= copies || !size ||
			total > sectors || total <= reserved || size > (total-reserved)/copies)
		return "SD BAD FAT32";
	uint32_t start = reserved+copies*size;
	uint32_t count = (total-start)/spc;
	if (count < 65525 || count > 0x0fffffee || size <= (count+1)/128 || root-2 >= count)
		return "SD BAD CAPACITY";
	sectors = total;
	volume.type = Q5_FAT32;
	volume.drive = 1;
	volume.cluster_size = spc;
	volume.copies = copies;
	volume.fat_base = first_sector+reserved+active*size;
	volume.fat_size = size;
	volume.data_base = first_sector+start;
	volume.entries = count+2;
	volume.root = root;
	volume.sector = 0;
	volume.dirty = 0;
	++volume.id;
	return 0;
}

static const char *directory(Q5State *app, DiagCard *summary) {
	Q5FatDirectory dir;
	dir.volume = &volume;
	dir.start = 0;
	dir.long_name = name_buffer;
	if (q5_fat_dir_seek(&dir, 0))
		return "SD ROOT ERROR";
	char long_name[64];
	Q5FileInfo info;
	info.long_name = (uint8_t *)long_name;
	info.capacity = sizeof(long_name);
	uint32_t cluster, bytes = 0, config = 0;
	unsigned count = 0;
	for (;;) {
		unsigned status = openq5_next_entry(&dir, &info, &cluster);
		if (status == 4)
			break;
		if (status)
			return "SD DIRECTORY ERROR";
		const char *alias = (char *)info.name;
		const char *name = *long_name ? long_name : alias;
#if OPENQ5_REVISION < 14
		// A watchdog reset passes through the SD loader. Check both
		// names before skipping hidden entries. Never open an update.
		if (equal_name(extension_of(alias), "BIN") || equal_name(extension_of(name), "BIN"))
			app->update_pending = 1;
#endif
		if (info.attributes & 0x1e)
			continue;
		++count;
		if (equal_name(alias, "Q5.CFG")) {
			if (config || !equal_name(name, "Q5.CFG") || !info.size ||
					info.size > 128 || cluster < 2 || cluster >= volume.entries)
				return "Q5.CFG INVALID";
			config = cluster;
			bytes = info.size;
		} else if (job_name(name) && info.size && cluster >= 2 && cluster < volume.entries) {
			if (app->files == Q5_FILES) {
				++app->more;
				continue;
			}
			Q5Job *job = app->jobs+app->files++;
			append(job->name, name);
			append(job->alias, alias);
			job->cluster = cluster;
			job->bytes = info.size;
		}
	}
	number(append(summary->root, "FAT32 ROOT FILES "), count);
	number(append(summary->sample, "GCODE FILES "), app->files+app->more);
	if (!config) {
		append(summary->file, "Q5.CFG ABSENT");
		return 0;
	}
	Q5File file;
	file.volume = &volume;
	file.id = volume.id;
	file.flags = Q5_FILE_READ;
	file.start = config;
	file.sector = file.position = 0;
	file.size = bytes;
	uint8_t fields[128];
	uint32_t done;
	if (q5_file_read(&file, fields, bytes, &done) || done != bytes)
		return "Q5.CFG READ ERROR";
	if (!q5_parse(&app->profile, fields, done))
		return "Q5.CFG INVALID";
	append(number(append(summary->file, "Q5.CFG "), done), " BYTES");
	return 0;
}

// Called by the board SDIO driver while the card is selected.
const char *diag_volume(DiagCard *summary, uint32_t *buffer) {
	if (!session)
		return "SD NO SESSION";
	const char *error = mount((const uint8_t *)buffer, buffer);
	if (!error)
		error = directory(session, summary);
	if (error) {
		session->files = session->more = 0;
		return error;
	}
	return "SD READY";
}

void q5_card(Q5State *app) {
#ifdef OPENQ5_TIMED
	if (q5_timing_busy())
		return;
#endif
#ifdef OPENQ5_CONTROLLER
	if (session || app->trial || app->stopped)
		return;
#endif
	DiagCard *card = &app->io.card;
	app->files = app->more = 0;
	app->update_pending = 0;
	card->root[0] = card->file[0] = card->sample[0] = 0;
	card->status = "READING SD";
	q5_ui_update(app);
	remaining = 128;
	session = app;
	card->status = diag_sd_read(card);
	session = 0;
	// Never silently keep a different card's profile after a failed read.
	if (q5_equal(card->status, "SD READY")) {
		if (q5_equal(card->file, "Q5.CFG ABSENT"))
			app->profile = (Q5Profile){10, 0, "DEFAULT"};
	} else {
		app->profile = (Q5Profile){0, 0, "UNAVAILABLE"};
	}
	q5_ui_update(app);
}

#ifdef OPENQ5_CONTROLLER
void q5_job_close(void) {
	if (session) {
		q5_read_end();
		session = 0;
		remaining = 0;
	}
}

const char *q5_job_open(Q5State *app, Q5Stream *stream, unsigned index) {
	if (session || app->stopped || app->trial || !usb_safe() || index >= app->files)
		return "FILE UNAVAILABLE";
	// Keep the identity seen when the operator selected the row. The
	// same row number on a newly inserted card is not enough.
	const Q5Job *entry = app->jobs+index;
	char alias[13], name[64];
	append(alias, entry->alias);
	append(name, entry->name);
	uint32_t cluster = entry->cluster, bytes = entry->bytes;
	app->files = app->more = 0;
	app->update_pending = 0;
	DiagCard *card = &app->io.card;
	card->root[0] = card->file[0] = card->sample[0] = 0;
	remaining = 128;
	session = app;
	card->status = q5_read_start(card);
	if (!q5_equal(card->status, "SD READY")) {
		app->profile = (Q5Profile){0, 0, "UNAVAILABLE"};
		q5_job_close();
		return card->status;
	}
	if (q5_equal(card->file, "Q5.CFG ABSENT"))
		app->profile = (Q5Profile){10, 0, "DEFAULT"};
	if (index >= app->files || !q5_equal(alias, entry->alias) || !q5_equal(name, entry->name) ||
			cluster != entry->cluster || bytes != entry->bytes ||
			!q5_stream_open(stream, &volume, cluster, bytes)) {
		q5_job_close();
		return "FILE CHANGED";
	}
	// One data read and at most two FAT reads per sector, including
	// verification. No more directory lookups until the preview ends.
	remaining = 3*(1+(bytes-1)/512);
	return 0;
}
#endif
