// Test implementation of the missing scanner. The mapped caller owns the
// cursor, direction and page number. The scanner owns the per-page counter.
#include "boundaries.h"
#include "report.h"
#include "sd_browser_page.h"
#include "sd_list.h"
#include "sd_open.h"
#include "sd_print_state.h"

enum { SKIP = 0, ACCEPT = 1, END = 2, IO_ERROR = 3, ROWS = 5, PATH_BYTES = 200 };

// Test policy. Compare ASCII extensions case insensitively.
static int printable(const uint8_t *name) {
	const uint8_t *ext = q5_string_last(name, '.');
	if (!ext)
		return 0;
	const char *wanted = "gcode";
	unsigned i = 0;
	while (ext[1+i]) {
		unsigned c = ext[1+i];
		if (c >= 'A' && c <= 'Z')
			c += 'a' - 'A';
		if (c != (unsigned)wanted[i])
			return 0;
		++i;
	}
	return i == 1 || i == 3 || i == 5;
}

static unsigned scan(unsigned cursor) {
	const char *folder = (const char *)Q5_BROWSER_PATH;
	Q5FatDirectory dir;
	if (q5_directory_open(&dir, folder))
		return IO_ERROR;
	uint8_t label[512];
	Q5FileInfo info = { .long_name = label, .capacity = sizeof(label) };
	// The FAT entry index includes long names and deleted slots. Count
	// successful records instead. Rewind for each request in this fixture.
	do {
		if (q5_directory_read(&dir, &info))
			return IO_ERROR;
		if (!info.name[0])
			return END;
	} while (cursor--);
	int directory = (info.attributes & 16) != 0;
	const uint8_t *name = label[0] ? label : info.name;
	if (directory ? Q5_U8(Q5_BROWSER_DEPTH) >= 9 : !printable(name))
		return SKIP;
	// A folder is copied to 100 bytes. The file dialog needs space for
	// one inserted line break and the trailing NUL in another 100 bytes.
	unsigned prefix = q5_string_length(folder);
	unsigned length = q5_string_length((const char *)name);
	if (prefix + 1 + length > (directory ? 99u : 98u))
		return SKIP;
	unsigned row = Q5_U8(Q5_BROWSER_ROWS);
	if (row >= ROWS)
		return END;
	uint8_t *path = (uint8_t *)(Q5_BROWSER_NAMES + PATH_BYTES * row);
	q5_copy_bytes(path, folder, prefix);
	path[prefix] = '/';
	q5_copy_bytes(path + prefix + 1, name, length + 1);
	Q5_U8(Q5_BROWSER_TYPES + row) = directory;
	Q5_U8(Q5_BROWSER_ROWS) = row + 1;
	return ACCEPT;
}

// On Back the caller draws slot four first, even after deletions. Move a
// short page towards that end in descending order to preserve each source.
static void align_previous(unsigned rows) {
	unsigned gap = ROWS - rows;
	while (rows) {
		unsigned slot = --rows;
		q5_copy_bytes((void *)(Q5_BROWSER_NAMES + PATH_BYTES * (slot + gap)),
			(const void *)(Q5_BROWSER_NAMES + PATH_BYTES * slot), PATH_BYTES);
		Q5_U8(Q5_BROWSER_TYPES + slot + gap) = Q5_U8(Q5_BROWSER_TYPES + slot);
	}
	q5_fill_bytes((void *)Q5_BROWSER_NAMES, gap * PATH_BYTES, 0);
	q5_fill_bytes((void *)Q5_BROWSER_TYPES, gap, 0);
}

static unsigned scan_page(int reverse) {
	unsigned cursor = Q5_U32(Q5_BROWSER_CURSOR);
	// PREVIOUS requests index zero again after its last hit. Keep the hit
	// and end replies separate so the caller records the last cursor.
	int finished = reverse && Q5_U32(Q5_BROWSER_COUNT);
	Q5_U32(Q5_BROWSER_COUNT) = 0;
	unsigned result = finished ? END : scan(cursor);
	if (!reverse)
		return result == IO_ERROR ? END : result;
	unsigned rows = Q5_U8(Q5_BROWSER_ROWS);
	if (result != IO_ERROR) {
		// If records vanished on page two, the old indices may be past EOF.
		if (cursor)
			return result == END ? SKIP : result;
		if (result == ACCEPT) {
			Q5_U32(Q5_BROWSER_COUNT) = rows < ROWS;
			return ACCEPT;
		}
	}
	if (rows && rows < ROWS)
		align_previous(rows);
	return END;
}

// Normal selection and start are separate requests. An accepted selection
// has a real file handle. Its FAT success code is zero, unlike the dialog.
static int select_job(OpenQ5Selection *request) {
	Q5PrintState *job = request->print_state;
	if (job != Q5_PRINT_STATE || request->mode || !request->path)
		return 0;
	request->result = 0;
	if (!job->file.volume && !q5_file_open(&job->file, request->path, Q5_FILE_READ)) {
		job->size = job->file.size;
		job->position = 0;
		request->result = 1;
	}
	return 1;
}

int openq5_resume(OpenQ5Boundary site, void *state) {
	if (site == OPENQ5_CONSTRUCTOR)
		return state == 0;
	if (site == OPENQ5_DIALOG_SELECT)
		return select_job(state);
	if (state != Q5_PRINT_STATE)
		return 0;
	switch (site) {
	case OPENQ5_CONFIG_FILE:
		Q5_U8(Q5_CONFIG + 4) = 3;
		return 1;
	case OPENQ5_PRINT_SETUP:
		return q5_volume_register(1, &Q5_PRINT_STATE->volume) == 0;
	case OPENQ5_PRINT_POLL:
		return 1;
	case OPENQ5_DIALOG_START:
		if (!Q5_PRINT_STATE->file.volume)
			return 0;
		// The only known history initializer is in the recovery path.
		// Give normal commands the same 20-slot history before activation.
		Q5_U32((uintptr_t)state + 0x940) = (uintptr_t)state + 0x8f0;
		Q5_PRINT_STATE->active = 1;
		return 1;
	case OPENQ5_BROWSER_SCAN:
	case OPENQ5_BROWSER_NEXT:
	case OPENQ5_BROWSER_PREVIOUS:
		Q5_U8(Q5_BROWSER_STATUS) = scan_page(site == OPENQ5_BROWSER_PREVIOUS);
		return 1;
	default:
		return 0;
	}
}
