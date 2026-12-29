// The original writer is missing. Store the visible input line and LF.
// This preserves precision, letter case and the receiver's text handling.
#include "card_record.h"
#include "command_queue.h"
#include "report.h"
#include "sd_open.h"
#include "sd_stream.h"

int openq5_begin_record(Q5PrintState *job, const char *path) {
	// The command adapter has already qualified the path and released
	// any idle selection. Never overwrite an existing descriptor here.
	if (job != Q5_PRINT_STATE || !path || !*path || job->recording || job->active || job->file.volume)
		return 0;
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

// Operation results indicate success. The caller still owns the slot.
int openq5_write_record(Q5PrintState *job, const void *slot) {
	if (job != Q5_PRINT_STATE || job->recording != 1 || !Q5_COMMAND_QUEUE->pending ||
			slot != Q5_COMMAND_QUEUE->slots)
		return 0;
	Q5File *file = &job->file;
	if (file->flags & Q5_FILE_ERROR)
		return 0;
	if (write_line(file))
		return 1;
	// Consume later upload lines until an explicit M29.
	file->flags |= Q5_FILE_ERROR;
	return 0;
}

int openq5_end_record(Q5PrintState *job) {
	if (job != Q5_PRINT_STATE || !job->recording)
		return 0;
	if (job->recording == OPENQ5_DISCARD_UPLOAD) {
		// A refused M28 has no writer. A reader can own the descriptor.
		job->recording = 0;
		return 0;
	}
	Q5File *file = &job->file;
	int failed = file->flags & Q5_FILE_ERROR;
	// Sync clears CHANGED before it writes the directory. On retry
	// flush that saved sector before close releases the last lock.
	Q5FatVolume *volume = file->volume;
	int retry = failed && !(file->flags & Q5_FILE_CHANGED) && volume &&
		volume->dirty && volume->sector == file->dir_sector;
	if ((retry && (q5_file_validate(file) || q5_fat_sync(volume))) || q5_file_close(file)) {
		file->flags |= Q5_FILE_ERROR;
		return 0;
	}
	job->recording = 0;
	return !failed;
}

int openq5_record_command(const OpenQ5Record *request) {
	if (!request || request->print_state != Q5_PRINT_STATE || !Q5_PRINT_STATE->recording ||
			!Q5_COMMAND_QUEUE->pending || request->slot != Q5_COMMAND_QUEUE->slots)
		return 0;
	Q5PrintState *job = request->print_state;
	int ok = request->end ? openq5_end_record(job) : openq5_write_record(job, request->slot);
	if (!ok)
		q5_error_line("SD recording failed");
	// Both continuations echo and finish the same pending command.
	return 1;
}
