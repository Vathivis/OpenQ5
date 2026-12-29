#include "sd_resume.h"
#include "sd_print_state.h"
#include "sd_receiver_io.h"
#include "sd_stream.h"
#include "command.h"
#include "interrupts.h"
#include "numbers.h"
#include "runtime.h"

#define HEAD Q5_U8(0x20002440)
#define SLOT ((Q5Command *)0x200024bc)
#define UNSET 100000000

static void reset_queue(void) {
	q5_fill_backward((void *)0x2000244c, 96, 0);
	q5_fill_bytes(SLOT, sizeof(*SLOT), 0);
	HEAD = 0;
	Q5_U8(0x20002441) = 0;
	Q5_U8(0x20002442) = 0;
	Q5_U8(0x20002447) = 0;
}

int q5_resume_print(void *print) {
	Q5PrintState *job = print;
	__asm__ volatile ("cpsid i" ::: "memory");
	uint32_t previous = job->position;
	job->active = 1;
	do {
		Q5Command *slot = SLOT + HEAD;
		slot->x = UNSET;
		slot->y = UNSET;
		slot->e = UNSET;
		q5_receive_commands();
		Q5Command *command = q5_peek_command();
		if (command) {
			q5_finish_command(command);
			// Only a queued command advances the saved restart offset.
			uint32_t restart = previous;
			previous = job->position;
			if (q5_float_to_int(command->x) < UNSET &&
					q5_float_to_int(command->y) < UNSET &&
					q5_float_to_int(command->e) < UNSET) {
				Q5_F32(0x200020ec) = command->x;
				Q5_F32(0x200020f0) = command->y;
				Q5_F32(0x200020f8) = command->e;
				job->active = 0;
				reset_queue();
				job->position = restart;
				unsigned status = q5_file_seek(&job->file, restart);
				__asm__ volatile ("cpsie i" ::: "memory");
#ifdef OPENQ5_CHECK_RECOVERY
				if (status || job->file.position != restart)
					return -1;
#else
				(void)status;
#endif
				return 0;
			}
		}
		q5_watchdog_reload();
	} while (job->active);
	__asm__ volatile ("cpsie i" ::: "memory");
	return -1;
}
