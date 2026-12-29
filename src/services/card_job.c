// OpenQ5 service implementation for the emulator. These are choices for
// absent routines. They have no original function addresses.
#include "card_job.h"
#ifdef OPENQ5_INSPECTION_PANEL
#include "card_browser.h"
#include "display_menu.h"
#include "inspection_panel.h"
#endif
#include "simulated_stop.h"
#ifdef OPENQ5_SIMULATED_PANEL
#include "inspection_panel.h"
#endif
#include "card_record.h"
#include "command_queue.h"
#include "display_print.h"
#include "limits.h"
#include "nv.h"
#include "report.h"
#include "report_io.h"
#include "sd_list.h"
#include "sd_mount.h"
#include "sd_open.h"
#include "sd_remove.h"
#include "transfer_buffer.h"
#include "transfer_helpers.h"

#define REQUESTS Q5_U8(0x200027e8)
#define STATUS Q5_PRINT_STATUS
#define SELECTED ((char *)0x20002268)
#define CARD_NAME Q5_PRINT_STATE->path

enum { RUNNING = 1, PAUSED = 2, RECOVERED = 4 };
enum { PAUSE = 1, RESUME = 2, STOP = 4 };

int openq5_register_card(Q5PrintState *job) {
	// Register only once. Registering the same volume a second time
	// invalidates handles and forces a complete mount.
	return Q5_FAT_VOLUMES[1] == &job->volume || !q5_volume_register(1, &job->volume);
}

static int close_job(Q5PrintState *job) {
	job->active = 0;
	STATUS = 0;
	q5_print_time_stop();
#ifdef OPENQ5_STOP_GUARD
	if (job->recording == 1 && openq5_stopped()) {
		// An earlier M29 can leave a dirty directory sector. Use the
		// writer's sync path. A past error has its own report. Only
		// a still-open writer means the stop could not close the file.
		(void)openq5_end_record(job);
		return !job->recording;
	}
#endif
	return !job->file.volume || !q5_file_close(&job->file);
}

int openq5_job_busy(const Q5PrintState *job) {
	return job->active || job->recording || STATUS == PAUSED || STATUS == RECOVERED;
}

// Only remove the recovery record from the registered print volume.
// Do not retry an arbitrary delete or switch volumes on an I/O error.
static int recovery_record_clear(int remove) {
	Q5FatVolume *volume = &Q5_PRINT_STATE->volume;
	if (Q5_FAT_VOLUMES[1] != volume || !volume->type ||
			volume->drive != 1 || (q5_disk_status(1) & 5))
		return 0;
	uint8_t alias[12];
	Q5FatDirectory dir = {.volume = volume, .short_name = alias, .long_name = Q5_FAT_LONG_NAME};
	const uint8_t *name = (const uint8_t *)"/mks_pft.sys";
	unsigned status = q5_fat_walk(&dir, name);
	if (status == 1 && !volume->dirty)
		status = q5_fat_walk(&dir, name);
	if (status == 4)
		return !volume->dirty;
	if (!remove || status || !dir.entry || (dir.entry[11] & 0x11) || q5_fat_check_lock(&dir, 2))
		return 0;
	uint32_t cluster = q5_fat_entry_cluster(volume, dir.entry);
	if (q5_fat_erase_entry(&dir))
		return 0;
	// A second unlink would see the deleted entry in RAM. Retry the
	// sector before releasing the chain, while its head is still known.
	if (q5_fat_flush(volume) && q5_fat_flush(volume))
		return 0;
	if (cluster && q5_fat_release(volume, cluster))
		return 0;
	return !q5_fat_sync(volume);
}

int openq5_remove_recovery(void) {
	return recovery_record_clear(1);
}

#if defined(OPENQ5_PROTECT_RECOVERY_MEDIA) && !defined(OPENQ5_INSPECT_JOB)
// The card record contains temperatures and offsets, but no name.
// Only a fresh start can associate the selected file with the next
// record. Never pair a new name with a surviving older record.
static int save_job_name(void) {
	const volatile Q5ResumeRecord *record = Q5_RESUME_RECORD;
	if (record->marker == 0xa7 || record->marker == Q5_RESUME_SCAN || !recovery_record_clear(0))
		return 0;
	uint8_t name[sizeof(record->path)] = {0};
	unsigned length = q5_string_length(SELECTED);
	if (!length)
		return 0;
	if (length < sizeof(name)) {
		for (unsigned i = 0; i < length; ++i)
			name[i] = SELECTED[i];
	} else {
		// A partial name could identify a different file on restart.
		// A blank name disables this job's card record in the main loop.
		q5_output("SD recovery disabled: path too long");
	}
	for (unsigned i = 0; i < sizeof(name); ++i) {
		if (record->path[i] == name[i])
			continue;
		enum { CELL = 0x44c + offsetof(Q5ResumeRecord, path) };
		q5_nv_write(CELL, name, sizeof(name));
		q5_nv_read(CELL, (void *)(Q5_MIRROR + CELL), sizeof(name));
		for (unsigned j = 0; j < sizeof(name); ++j)
			if (record->path[j] != name[j])
				return 0;
		break;
	}
	return 1;
}
#endif

static int release_idle_file(Q5PrintState *job) {
	if (openq5_job_busy(job))
		return 0;
	return !job->file.volume || !q5_file_close(&job->file);
}

#ifdef OPENQ5_GUARD_SELECTION
int openq5_clear_selection(Q5PrintState *job) {
	// The panel caption and the retry name share a buffer. An earlier
	// M23 reader must not survive the next change of that name.
	if (!release_idle_file(job))
		return 0;
	job->position = job->size = 0;
	SELECTED[0] = 0;
	return 1;
}
#endif

int openq5_select_job(Q5PrintState *job, const char *path) {
	// Recovery can restore saved targets without passing through Start.
	// Refuse before closing an idle reader or opening another job.
#ifdef OPENQ5_STOP_GUARD
	if (openq5_stopped())
		return 0;
#endif
	if (job != Q5_PRINT_STATE || Q5_COMMAND_QUEUE->fatal || (REQUESTS & (PAUSE | STOP)))
		return 0;
	if (!path || !*path || !release_idle_file(job))
		return 0;
	job->position = job->size = 0;
	if (q5_file_open(&job->file, path, Q5_FILE_READ)) {
		// Dialog 2 reuses its path for a retry. A serial selection
		// has a separate path and no longer owns the previous reader.
		if (path != SELECTED)
			SELECTED[0] = 0;
		return 0;
	}
	job->size = job->file.size;
	job->mounted = 1;
	// M23 copies the path in its continuation. The file dialog already
	// points at SELECTED. M32 needs its own copy for the retry path.
	if (path != SELECTED)
		q5_string_copy(SELECTED, path);
	return 1;
}

static int reader_ready(const Q5PrintState *job) {
	const Q5File *file = &job->file;
	if (!job->mounted || file->volume != &job->volume || Q5_FAT_VOLUMES[1] != file->volume ||
			file->volume->drive != 1 || file->flags != Q5_FILE_READ || q5_file_validate(file))
		return 0;
	// A failed close can leave a non-null file. Check its reader lock
	// before starting the timer or associating a new recovery name.
	unsigned index = file->lock - 1;
	if (index >= 2 || file->position > file->size)
		return 0;
	const Q5FatLock *lock = &Q5_FAT_LOCKS[index];
	return lock->volume == file->volume && lock->holders && lock->holders < 0x100;
}

int openq5_start_job(Q5PrintState *job) {
	if (job != Q5_PRINT_STATE)
		return 0;
	// M24 and Resume post the same bit. A refused attempt must consume
	// the request too, even if a failed reopen left no file handle.
	REQUESTS &= ~RESUME;
#ifdef OPENQ5_STOP_GUARD
	if (openq5_stopped())
		return 0;
#endif
	if ((REQUESTS & (PAUSE | STOP)) || Q5_COMMAND_QUEUE->fatal || job->recording || !reader_ready(job))
		return 0;
	if (!job->active && STATUS != PAUSED && STATUS != RECOVERED) {
#if defined(OPENQ5_PROTECT_RECOVERY_MEDIA) && !defined(OPENQ5_INSPECT_JOB)
		if (!save_job_name()) {
			close_job(job);
			return 0;
		}
#endif
		// Follow the history layout used by q5_resume_reopen. Reset the
		// cursor only for a fresh job, never on a pause or an idle poll.
		job->next_position = (uintptr_t)job->history;
	}
	STATUS = RUNNING;
	job->active = 1;
	return 1;
}

int openq5_job_poll(Q5PrintState *job) {
#ifdef OPENQ5_STOP_GUARD
	if (openq5_stopped()) {
		openq5_finish_stop();
		return 1;
	}
#endif
	// Touch handlers set requests after this iteration has read its line.
	// Act before the next read. An ordinary pause keeps both offsets.
	unsigned flags = REQUESTS & (PAUSE | RESUME | STOP);
	if (!flags)
		return 1;
	REQUESTS &= ~flags;
	if (flags & STOP) {
		int closed;
		if (job->recording == 1) {
			// Stop can arrive after M28 but before M29. Preserve a
			// failed close for retry. A closed writer has no handle,
			// but trailing serial input still belongs to the upload.
			job->active = 0;
			STATUS = 0;
			q5_print_time_stop();
			closed = openq5_end_record(job);
			if (!job->recording)
				job->recording = OPENQ5_DISCARD_UPLOAD;
		} else {
			closed = close_job(job);
		}
		// Stop already removed the recovery file. Close alone would
		// leave this job eligible for recovery at the next startup.
		// Use the same completion marker as Cancel and EOF.
		if (Q5_RESUME_RECORD->marker == Q5_RESUME_SCAN) {
			uint8_t finished = 0xa9;
			q5_nv_write(0x44c, &finished, 1);
			Q5_U8(Q5_MIRROR + 0x44c) = finished;
		}
		return closed;
	}
	if (flags & PAUSE) {
		if (job->active) {
			job->active = 0;
			STATUS = PAUSED;
#ifdef OPENQ5_SIMULATED_PANEL
			q5_print_time_stop();
			openq5_panel_pause(1);
#endif
		}
	} else if (STATUS == PAUSED || STATUS == RECOVERED) {
#ifdef OPENQ5_SIMULATED_PANEL
		if (!openq5_start_job(job))
			return 0;
		q5_print_time_start();
		openq5_panel_pause(0);
#else
		return openq5_start_job(job);
#endif
	}
	return 1;
}

int openq5_pause_job(Q5PrintState *job) {
	if (job != Q5_PRINT_STATE)
		return 0;
	// M25 already posts PAUSE for a running file. Keep the same
	// priority for direct calls and for a pending resume or stop.
	REQUESTS |= PAUSE;
	return openq5_job_poll(job);
}

int openq5_report_progress(Q5PrintState *job) {
	if (job != Q5_PRINT_STATE)
		return 0;
	if (job->active || STATUS == PAUSED) {
		q5_label_uint("SD printing byte ", job->position);
		q5_label_uint_line("/", job->size);
	} else {
		q5_output("Not SD printing");
	}
	return 1;
}

int openq5_prepare_card(Q5PrintState *job) {
	// The comparison link continues with the volume that supplied its
	// profile. The independent startup and explicit mounts refresh it.
	Q5FatDirectory dir;
	job->mounted = openq5_register_card(job) && !q5_directory_open(&dir, "1:");
	return job->mounted;
}

int openq5_mount_card(Q5PrintState *job) {
	// M21 and action 1017 request the current medium. A cached directory
	// can belong to a card that was removed without an earlier M22.
	if (job != Q5_PRINT_STATE || openq5_job_busy(job))
		return 0;
	if (job->file.volume)
		return reader_ready(job);
	if (q5_volume_register(1, &job->volume))
		return 0;
	return openq5_prepare_card(job);
}

static int unregister_card(Q5PrintState *job) {
	if (q5_volume_register(1, 0))
		return 0;
	job->mounted = 0;
	return 1;
}

int openq5_release_card(Q5PrintState *job) {
	if (job != Q5_PRINT_STATE || job->recording)
		return 0;
	int closed = close_job(job);
	if (!closed) {
		// A stale read handle cannot be closed again. Report its error
		// but let M22 release the old locks so M21 can mount a new card.
		// A writer or a pending metadata change must stay available.
		if (job->file.volume != &job->volume || job->file.flags != Q5_FILE_READ ||
				job->volume.dirty || Q5_FAT_VOLUMES[1] != &job->volume)
			return 0;
		job->file.volume = NULL;
	}
	if (!unregister_card(job))
		return 0;
	// Never carry an old pause or resume into a newly mounted job.
	// A posted stop still belongs to the foreground poll.
	REQUESTS &= ~(PAUSE | RESUME);
	return closed;
}

int openq5_abort_print(Q5PrintState *job) {
	if (job != Q5_PRINT_STATE)
		return 0;
	// End any latched pulse before file I/O. Use the effective bed
	// setting here, after the optional startup override. Inspection
	// EOF also comes through here, so never post a stop.
	q5_clear_heater_targets();
	unsigned tools = Q5_U8(Q5_CONFIG + 0x74);
	int bed = Q5_U8(Q5_CONFIG + 0x75) == 1;
	if (tools == 1 && bed)
		openq5_drop_heater_outputs();
	else if (tools == 1 || tools == 2)
		openq5_reset_heater_pwm(bed ? tools : 0);
	REQUESTS &= ~(PAUSE | RESUME | STOP);
	return close_job(job);
}

#ifdef OPENQ5_INSPECT_JOB
// File inspection never creates or removes a recovery record. A stop
// blocks new jobs until reset. Status reports remain available.
void openq5_finish_inspection(int stopped) {
	if (stopped)
		Q5_COMMAND_QUEUE->fatal = "Inspection stopped";
	int closed = openq5_abort_print(Q5_PRINT_STATE);
#ifdef OPENQ5_INSPECTION_PANEL
	if (stopped && Q5_U8(Q5_MENU_ID) != 3) {
		// A pending touch must not revive the dialog or scan the
		// directory on a stopped card. The job page keeps its offset.
		closed = closed && unregister_card(Q5_PRINT_STATE);
		openq5_clear_browser();
	} else {
		openq5_panel_finish(closed && !stopped);
	}
#endif
	if (!closed) {
		Q5_COMMAND_QUEUE->fatal = "Inspection close failed";
		q5_error_line(Q5_COMMAND_QUEUE->fatal);
	} else if (stopped) {
		q5_error_line(Q5_COMMAND_QUEUE->fatal);
	} else {
		q5_output("File inspection complete");
	}
}
#endif

int openq5_list_files(const char *folder) {
	Q5FatDirectory dir;
	if (!folder || q5_directory_open(&dir, folder))
		return 0;
	uint8_t label[512];
	Q5FileInfo info = { .long_name = label, .capacity = sizeof(label) };
	q5_output("Begin file list");
	unsigned error;
	while (!(error = q5_directory_read(&dir, &info)) && info.name[0]) {
		uint8_t *name = label[0] ? label : info.name;
#ifdef OPENQ5_GUARD_SELECTION
		// A host can split a name at a space. Offer the actual FAT
		// alias, including the suffix for each colliding name.
		if (q5_string_find(name, (const uint8_t *)" "))
			name = info.name;
#endif
		if (BUFFERED) {
			// Leave room for LF. A short alias identifies the same FAT entry.
			if (q5_string_length((const char *)name) >= Q5_TRANSFER_PAYLOAD)
				name = info.name;
			// Channel 2 drops status lines starting with wait or busy.
			// FAT lookup ignores ASCII case. Change only this local copy.
			if (q5_string_find(name, (const uint8_t *)"wait") == name ||
					q5_string_find(name, (const uint8_t *)"busy") == name)
				name[0] -= 'a' - 'A';
		}
		q5_output((const char *)name);
	}
	q5_output("End file list");
	return !error;
}

// The auxiliary UART can pass a full drive name. The primary UART
// usually passes a name relative to the card root.
static int card_path(char *path, const char *name) {
	if (!name || !*name)
		return 0;
	if (name[1] == ':') {
		if (name[0] != '1')
			return 0;
		name += 2;
	}
	if (*name == '/' || *name == '\\')
		++name;
	if (!*name || q5_string_length(name) > 96)
		return 0;
	q5_string_copy(path, "1:/");
	q5_string_append(path, name);
	return 1;
}

int openq5_remove_file(Q5PrintState *job, const char *name) {
	char path[100];
	if (job != Q5_PRINT_STATE || !card_path(path, name) || !release_idle_file(job))
		return 0;
	// The stock unlink operation also accepts empty directories. M30 is
	// a file request. Resolve short and long names before allowing it.
	uint8_t alias[12];
	Q5FatDirectory dir = {.short_name = alias, .long_name = Q5_FAT_LONG_NAME};
	if (Q5_FAT_VOLUMES[1] != &job->volume || q5_fat_mount(1, 1, &dir.volume) ||
			q5_fat_walk(&dir, (const uint8_t *)path + 2) || !dir.entry || (dir.entry[11] & 0x10))
		return 0;
	if (!q5_fat_unlink(path))
		return 1;
	// A failed metadata write can leave a deletion in the FAT window.
	// Force the next lookup to read the card. Do not retry the deletion
	// on a later upload or promise to undo sectors already written.
	if (job->volume.dirty) {
		job->volume.dirty = 0;
		job->volume.type = 0;
		job->mounted = 0;
	}
	return 0;
}

int openq5_start_named(Q5PrintState *job, const char *name) {
	char path[100];
	if (!card_path(path, name) || !openq5_select_job(job, path))
		return 0;
	if (!openq5_start_job(job)) {
		// A surviving recovery record can make Start close the new
		// file. Keep a reader that is still open available for retry.
		if (!job->file.volume) {
			job->size = 0;
			SELECTED[0] = 0;
		}
		return 0;
	}
	q5_print_time_reset();
	q5_print_time_start();
	return 1;
}

void openq5_decline_upload(Q5PrintState *job) {
	// Consume the rejected serial stream through M29. A file command
	// must never put the other input stream into discard mode.
	if (!job->recording && Q5_COMMAND_QUEUE->pending && !Q5_COMMAND_QUEUE->slots->from_script)
		job->recording = OPENQ5_DISCARD_UPLOAD;
}

int openq5_card_command(const OpenQ5CardCommand *request, int reject_uploads) {
	Q5PrintState *job = request->print_state;
	char path[100];
	if (job != Q5_PRINT_STATE || request->mode)
		return 0;
	// Return 1 when the service handled the request, even on an ordinary
	// FAT failure. Returning 0 tells the mapped caller to halt at the gap.
	int ok;
	switch (request->command) {
	case 20:
		ok = openq5_list_files(request->path);
		break;
	case 21:
		ok = openq5_mount_card(job);
		break;
	case 22:
		ok = openq5_release_card(job);
		break;
	case 23:
		ok = openq5_select_job(job, request->path);
		if (ok) {
			q5_label_uint_line(" Size:", job->size);
			q5_output("File selected");
		} else {
			// The mapped caller always copies CARD_NAME. A failed open
			// cleared SELECTED. An earlier refusal kept its old value.
			q5_string_copy(CARD_NAME, SELECTED);
		}
		break;
	case 24:
		ok = openq5_start_job(job);
		// The caller uses the ready byte to enter the print screen.
		if (!ok)
			job->mounted = 0;
		break;
	case 25:
		ok = openq5_pause_job(job);
		break;
	case 27:
		ok = openq5_report_progress(job);
		break;
	case 28:
		ok = card_path(path, request->path) && release_idle_file(job) && openq5_begin_record(job, path);
		if (!ok && reject_uploads)
			openq5_decline_upload(job);
		break;
	case 30:
		ok = openq5_remove_file(job, request->path);
		break;
	case 32:
		ok = openq5_start_named(job, request->path);
		break;
	default:
		return 0;
	}
	if (!ok)
		q5_error_line("SD request failed");
	return 1;
}
