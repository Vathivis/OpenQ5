#include "sd_resume.h"
#include "sd_print_state.h"
#include "sd_reopen_io.h"
#include "sd_open.h"
#include "sd_stream.h"
#include "report.h"
#include "runtime.h"

#define SELECTED_PATH ((char *)0x20002268)
#define MENU_DEPTH Q5_U8(0x2000c1f2)

static void reset_menu(uint8_t screen) {
	MENU_DEPTH = 0;
	q5_clear_backward((void *)0x2000c1c0, 50);
	Q5_U8(0x2000c1c0 + (int8_t)MENU_DEPTH) = screen;
}

void q5_resume_reopen(void *print) {
	Q5PrintState *job = print;
	q5_copy_bytes(SELECTED_PATH, (const void *)Q5_RESUME_RECORD->path, 32);
	job->next_position = (uintptr_t)job->history;
	if (!job->active && job->mounted) {
		q5_file_close(&job->file);
#ifndef OPENQ5_CONFIRM_RECOVERY
		if (!q5_file_open(&job->file, SELECTED_PATH, Q5_FILE_READ)) {
			// The message always reads the global file, even for another context.
			q5_label_uint_line(" Size:", Q5_PRINT_STATE->file.size);
			job->position = 0;
			job->size = job->file.size;
			q5_output("File selected");
			q5_resume_position(print);
			q5_file_seek(&job->file, job->position);
			if (Q5_RESUME_RECORD->marker == Q5_RESUME_SCAN && q5_resume_print(print) < 0) {
				reset_menu(1);
				q5_menu_01();
				return;
			}
			Q5_PRINT_STATUS = 4;
			reset_menu(3);
			q5_menu_06();
			return;
		}
		q5_output("file.open failed");
#endif
	}
	// The separate confirmation build reaches dialog 2 before opening
	// a job or restoring its heater targets, even on a readable card.
	reset_menu(1);
	q5_dialog_screen(2);
}
