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
	uint32_t start = file->position;
	uint32_t written;
	if (!q5_file_write(file, buffer, used, &written) && written == used)
		return 1;
	// On a full disk the FAT routine can return success for part of a
	// line. This writer only appends. Keep that prefix outside the file
	// when M29 closes it. A failed upload accepts no more data.
	file->position = file->size = start;
	return 0;
}

int openq5_record_command(const OpenQ5Record *request) {
	Q5PrintState *job = request->print_state;
	if (job != Q5_PRINT_STATE || !job->recording || !Q5_COMMAND_QUEUE->pending ||
			request->slot != Q5_COMMAND_QUEUE->slots)
		return 0;
	if (job->recording == OPENQ5_DISCARD_UPLOAD) {
		// The open failed. There is no upload handle to close. A
		// different reader can still own the descriptor. Only the end
		// marker or a reset permits serial execution again.
		if (request->end)
			job->recording = 0;
		q5_error_line("SD recording failed");
		return 1;
	}
	Q5File *file = &job->file;
	int failed = file->flags & Q5_FILE_ERROR;
	if (request->end) {
		// The caller echoes the pending M29 after this reply.
		// File sync clears CHANGED before it writes the directory.
		// A retry after that write failed must flush the saved window
		// before close releases the last lock.
		Q5FatVolume *volume = file->volume;
		int retry = failed && !(file->flags & Q5_FILE_CHANGED) && volume &&
			volume->dirty && volume->sector == file->dir_sector;
		if ((retry && (q5_file_validate(file) || q5_fat_sync(volume))) || q5_file_close(file))
			failed = 1;
		else
			job->recording = 0;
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
