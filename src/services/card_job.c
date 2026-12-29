// OpenQ5 service implementation for the emulator. These are choices for
// absent routines. They have no original function addresses.
#include "card_job.h"
#ifdef OPENQ5_INSPECTION_PANEL
#include "card_browser.h"
#include "display_menu.h"
#include "inspection_panel.h"
#endif
#ifdef OPENQ5_STOP_GUARD
#include "simulated_stop.h"
#endif
#include "card_record.h"
#include "command_queue.h"
#include "display_print.h"
#include "limits.h"
#include "nv.h"
#include "report.h"
#include "sd_list.h"
#include "sd_mount.h"
#include "sd_open.h"
#include "sd_remove.h"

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
	if (!path || !*path || !release_idle_file(job))
		return 0;
	job->position = job->size = 0;
	if (q5_file_open(&job->file, path, Q5_FILE_READ))
		return 0;
	job->size = job->file.size;
	job->mounted = 1;
	// M23 copies the path in its continuation. The file dialog already
	// points at SELECTED. M32 needs its own copy for the retry path.
	if (path != SELECTED)
		q5_string_copy(SELECTED, path);
	return 1;
}

int openq5_start_job(Q5PrintState *job) {
	// M24 and Resume post the same bit. A refused attempt must consume
	// the request too, even if a failed reopen left no file handle.
	REQUESTS &= ~RESUME;
	if (!job->file.volume || !(job->file.flags & Q5_FILE_READ))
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
		int closed = close_job(job);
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
		}
	} else if (STATUS == PAUSED || STATUS == RECOVERED) {
		return openq5_start_job(job);
	}
	return 1;
}

int openq5_mount_card(Q5PrintState *job) {
	Q5FatDirectory dir;
	job->mounted = openq5_register_card(job) && !q5_directory_open(&dir, "1:");
	return job->mounted;
}

static int unregister_card(Q5PrintState *job) {
	if (q5_volume_register(1, 0))
		return 0;
	job->mounted = 0;
	return 1;
}

int openq5_release_card(Q5PrintState *job) {
	return !job->recording && close_job(job) && unregister_card(job);
}

int openq5_abort_print(Q5PrintState *job) {
	// OpenQ5 policy for the missing active-file hook. A file close alone
	// leaves the targets and PWM requests in place through the motor stop.
	// Clear them before any storage I/O. Preserve the recovery evidence.
	q5_clear_heater_targets();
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

static int list_files(const char *folder) {
	Q5FatDirectory dir;
	if (!folder || q5_directory_open(&dir, folder))
		return 0;
	uint8_t label[512];
	Q5FileInfo info = { .long_name = label, .capacity = sizeof(label) };
	q5_output("Begin file list");
	unsigned error;
	while (!(error = q5_directory_read(&dir, &info)) && info.name[0])
		q5_output((const char *)(label[0] ? label : info.name));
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

static int run_named(Q5PrintState *job, const char *name) {
	char path[100];
	if (!card_path(path, name) || !openq5_select_job(job, path) || !openq5_start_job(job))
		return 0;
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
		ok = list_files(request->path);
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
		} else if (job->file.volume || job->active || STATUS == PAUSED || STATUS == RECOVERED) {
			// The mapped continuation copies CARD_NAME unconditionally.
			// Keep the current retry path when we refuse a new selection.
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
		// The mapped M25 caller sets the pause flag for a running job.
		ok = openq5_job_poll(job);
		break;
	case 27:
		if (job->active || STATUS == PAUSED) {
			q5_label_uint("SD printing byte ", job->position);
			q5_label_uint_line("/", job->size);
		} else {
			q5_output("Not SD printing");
		}
		return 1;
	case 28:
	case 30:
		ok = card_path(path, request->path) && release_idle_file(job);
		if (ok)
			ok = request->command == 28 ? openq5_begin_record(job, path) : !q5_fat_unlink(path);
		if (!ok && reject_uploads && request->command == 28)
			openq5_decline_upload(job);
		break;
	case 32:
		ok = run_named(job, request->path);
		break;
	default:
		return 0;
	}
	if (!ok)
		q5_error_line("SD request failed");
	return 1;
}
