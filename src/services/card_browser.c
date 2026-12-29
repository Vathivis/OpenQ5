// Test implementation of the missing scanner. The mapped caller owns the
// cursor, direction and page number. The scanner owns the per-page counter.
#include "card_browser.h"
#include "report.h"
#include "sd_browser_page.h"
#include "sd_list.h"
#ifdef OPENQ5_SIMULATED_PANEL
#include "simulated_stop.h"
#endif
#ifdef OPENQ5_FILE_PANEL
#include "card_job.h"
#include "command_queue.h"
#include "display_dialog.h"
#include "display_home.h"
#include "display_navigation.h"
#endif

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
#ifdef OPENQ5_FILE_PANEL
	// A partial page is unreliable in either direction. Do not align
	// it as a valid last page or enter the empty directory delay.
	if (result == IO_ERROR)
		return OPENQ5_DIRECTORY_ERROR;
#endif
	unsigned rows = Q5_U8(Q5_BROWSER_ROWS);
	if (!reverse) {
		if (result == IO_ERROR)
			result = END;
		// A short redraw creates fewer buttons than the preceding page.
		// Retire the other paths. With no redraw the old rows stay live.
		if (result == END && rows && rows < ROWS) {
			Q5PrintState *job = Q5_PRINT_STATE;
			q5_clear_bytes(job->names + rows, (ROWS - rows) * PATH_BYTES);
			q5_clear_bytes(job->types + rows, ROWS - rows);
		}
		return result;
	}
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

void openq5_browse(int reverse) {
	Q5_U8(Q5_BROWSER_STATUS) = scan_page(reverse);
}

#ifdef OPENQ5_FILE_PANEL
void openq5_clear_browser(void) {
	Q5PrintState *job = Q5_PRINT_STATE;
	job->position = job->size = 0;
	job->rows = 0;
	job->browser_cursor = job->browser_count = 0;
	q5_clear_bytes(job->path, sizeof(job->path));
	q5_clear_bytes(job->names, sizeof(job->names));
	q5_clear_bytes(job->types, sizeof(job->types));
	q5_clear_bytes((void *)(Q5_BROWSER + 0x13c), 150);
	q5_text_encoding_default();
	if (Q5_U8(Q5_MENU_ID) == 2) {
		// A directory scan can fail before the list window exists.
		browser_clear();
		Q5_U8(Q5_MENU_FROM) = 2;
	} else {
		q5_menu_clear();
	}
	Q5_U8(Q5_DIALOG) = 0;
	Q5_U16(Q5_DIALOG_WINDOW) = 0;
	Q5_U16(Q5_CONFIRM) = Q5_U16(Q5_CANCEL) = 0;
	Q5_U16(Q5_BROWSER_WINDOW) = 0;
	Q5_U8(Q5_BROWSER_DEPTH) = Q5_U8(Q5_BROWSER_REVERSE) = 0;
	q5_clear_bytes((void *)Q5_BROWSER_LEVELS, 120);
	q5_menu_01();
}

void openq5_cancel_browser(void) {
	// Stop before changing pages. A serial command may already be in
	// the queue, and an idle M23 may still hold a file on this volume.
#ifdef OPENQ5_SIMULATED_PANEL
	openq5_request_stop();
	openq5_finish_stop();
	q5_error_line("SD directory read failed");
#else
	Q5_COMMAND_QUEUE->fatal = "SD directory read failed";
	if (!openq5_release_card(Q5_PRINT_STATE))
		Q5_COMMAND_QUEUE->fatal = "SD directory close failed";
	openq5_clear_browser();
	q5_error_line(Q5_COMMAND_QUEUE->fatal);
#endif
}
#endif
