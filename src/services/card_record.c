// The original writer is missing. Store the visible input line and LF.
// This preserves precision, letter case and the receiver's text handling.
#include "card_record.h"
#include "command_queue.h"
#include "report.h"
#include "sd_open.h"
#include "sd_stream.h"

int openq5_begin_record(Q5PrintState *job, const char *path) {
	if (q5_file_open(&job->file, path, Q5_FILE_WRITE | Q5_CREATE_ALWAYS))
		return 0;
	job->position = job->size = 0;
	job->recording = 1;
	return 1;
}

static int write_line(Q5File *file) {
	char buffer[sizeof(Q5_COMMAND_QUEUE->line)];
	unsigned used = 0;
	while (used < sizeof(buffer) && Q5_COMMAND_QUEUE->line[used]) {
		buffer[used] = Q5_COMMAND_QUEUE->line[used];
		++used;
	}
	if (used == sizeof(buffer))
		return 0;
	buffer[used++] = '\n';
	uint32_t written;
	return !q5_file_write(file, buffer, used, &written) && written == used;
}

int openq5_record_command(const OpenQ5Record *request) {
	Q5PrintState *job = request->print_state;
	if (job != Q5_PRINT_STATE || !job->recording || !Q5_COMMAND_QUEUE->pending ||
			request->slot != Q5_COMMAND_QUEUE->slots)
		return 0;
	Q5File *file = &job->file;
	int failed = file->flags & Q5_FILE_ERROR;
	if (request->end) {
		// The caller echoes the pending M29 after this reply.
		if (!q5_file_close(file))
			job->recording = 0;
		else
			failed = 1;
	} else if (!failed && !write_line(file)) {
		failed = 1;
	}
	if (failed) {
		// Do not dispatch the rest of a failed upload as printer commands.
		// Keep consuming records until the host explicitly ends the file.
		file->flags |= Q5_FILE_ERROR;
		q5_error_line("SD recording failed");
	}
	return 1;
}
