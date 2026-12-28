#ifndef OPENQ5_DISPLAY_REQUEST_BLOCKS_H
#define OPENQ5_DISPLAY_REQUEST_BLOCKS_H

#include "display_dialog.h"
#include "display_job.h"
#include "runtime.h"
#include "sd_print_state.h"
#include "sd_resume.h"
#include "sd_stream.h"
#include "state.h"

// These are local continuations of 0x25960, not new firmware entries.
// Each test starts with its own register inputs at the indicated offset.
// The original file requests are outside the mapped application.

// 0x25a44. A nonzero input leads to a second external request at 0x25a50.
__attribute__((used, retain)) static void display_start_ready(int available) {
	if (available)
		Q5_U8(Q5_DIALOG + 1) = 0;
}

// 0x25a54 only releases the local frame.
__attribute__((used, retain)) static void display_start_done(void) {
}

static void display_root(unsigned page) {
	Q5_U8(Q5_MENU_DEPTH) = 0;
	q5_clear_backward((void *)Q5_MENU_STACK, 50);
	Q5_U8(Q5_MENU_STACK) = page;
}

// 0x25a6c. The seek uses the position read by the preceding service.
__attribute__((used, retain)) static void display_resume_ready(int available) {
	if (!available) {
		display_root(1);
		q5_dialog_screen(2);
		return;
	}
	Q5PrintState *job = Q5_PRINT_STATE;
	q5_resume_position(job);
	q5_file_seek(&job->file, job->position);
	if (Q5_RESUME_RECORD->marker == Q5_RESUME_SCAN && q5_resume_print(job) < 0) {
		display_root(1);
		return;
	}
	Q5_PRINT_STATUS = 4;
	display_root(3);
	q5_menu_06();
}

#endif
