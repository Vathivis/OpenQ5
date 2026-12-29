#include "command.h"
#include "boundaries.h"
#include "thermal_periodic.h"
#include "command_queue.h"
#include "display_navigation.h"
#include "display_pointer.h"
#include "display_print.h"
#include "gpio.h"
#include "interrupts.h"
#include "numbers.h"
#include "numeric_input.h"
#include "report.h"
#include "report_io.h"
#include "runtime.h"
#include "sd_block_io.h"
#include "sd_open.h"
#include "sd_print_state.h"
#include "sd_receiver_io.h"
#include "sd_remove.h"
#include "sd_stream.h"
#include "state.h"
#if defined(OPENQ5_INSPECT_JOB) || defined(OPENQ5_SIMULATED_BOARD)
#include "card_job.h"
#endif
#ifdef OPENQ5_SIMULATED_BOARD
#include "display_home.h"
#include "simulated_stop.h"
#include "step_queue.h"
#endif
#ifdef OPENQ5_SIMULATED_PANEL
#include "inspection_panel.h"
#endif

#define TEXT_IN_USE Q5_COMMAND_QUEUE->text_in_use
#define FORMAT_ERRORS Q5_COMMAND_QUEUE->errors
#define LINE_NUMBER Q5_COMMAND_QUEUE->line_number

enum {
	HAS_M = 2, HAS_G = 4, HAS_TOOL = 0x200,
	HAS_COMMAND = HAS_M | HAS_G | HAS_TOOL,
	EXTENDED = 0x1000, HAS_TEXT = 0x8000
};

static const char *spaces(const char *p) {
	while (*p == ' ')
		++p;
	return p;
}

static int32_t integer(const char *p) {
	const char *end;
	p = spaces(p);
	int32_t value = q5_parse_int(p, &end, 10, NULL);
	return p == end ? 0 : value;
}

static float decimal(const char *p) {
	const char *end;
	p = spaces(p);
	float value = q5_double_to_float(q5_parse_double(p, &end, 0));
	return p == end ? 0.0f : value;
}

static int text_command(uint16_t code) {
	switch (code) {
	case 20: case 23: case 28: case 29: case 30: case 32: case 36: case 117:
		return 1;
	default:
		return 0;
	}
}

#ifdef OPENQ5_GUARD_SELECTION
static int file_name_command(int32_t code) {
	return code == 23 || code == 28 || code == 30 || code == 32;
}

// The primary port and job files use ':' between commands. In a file
// argument the first colon after a drive digit belongs to the path.
static int drive_prefix(const char *line, const char *colon) {
	const char *p = spaces(line);
	if (*p == 'N' || *p == 'n') {
		++p;
		while (*p >= '0' && *p <= '9')
			++p;
		p = spaces(p);
	}
	if (*p != 'M' && *p != 'm')
		return 0;
	int32_t code = integer(++p);
	if (code != 20 && !file_name_command(code))
		return 0;
	while (*p >= '0' && *p <= '9')
		++p;
	p = spaces(p);
	return *p >= '0' && *p <= '9' && p + 1 == colon;
}
#endif

static int separator(char *line, unsigned index) {
	if (line[index] != ':')
		return 0;
#ifdef OPENQ5_GUARD_SELECTION
	return !drive_prefix(line, line + index);
#else
	return 1;
#endif
}

static char *capture_text(Q5Command *cmd, char *p) {
	while (*p >= '0' && *p <= '9')
		++p;
	while (*p == ' ')
		++p;
	cmd->text = p;
	int keep_spaces = cmd->m == 20 || cmd->m == 117;
#ifdef OPENQ5_GUARD_SELECTION
	// A shorter file with the same first word may exist. Never open,
	// overwrite or remove that file in place of the requested name.
	keep_spaces |= file_name_command(cmd->m);
#endif
	while (*p && *p != '*' && (*p != ' ' || keep_spaces))
		++p;
#ifdef OPENQ5_GUARD_SELECTION
	if (file_name_command(cmd->m))
		while (p > cmd->text && p[-1] == ' ')
			--p;
#endif
	*p = 0;
	TEXT_IN_USE = 1;
	cmd->fields |= HAS_TEXT;
	return p;
}

// The script, serial and SD paths all scan one letter at a time. Number
// conversion leaves the scan position unchanged, even for an empty field.
static int parse_fields(Q5Command *cmd, char *line, uint8_t script) {
	cmd->fields = 0;
	cmd->extra = 0;
	cmd->from_script = script;
	char *p = line;
	const char *checked = line;
	while (*p && *p != '(' && *p != '%') {
		unsigned letter = (uint8_t)*p++;
		if (letter >= 'a' && letter <= 'z')
			letter -= 'a' - 'A';
		switch (letter) {
		case 'N':
			LINE_NUMBER = integer(p);
			cmd->fields |= 1;
			cmd->line = LINE_NUMBER;
			break;
		case 'G':
			cmd->g = integer(p);
			cmd->fields |= HAS_G;
			if (cmd->g > 255)
				cmd->fields |= EXTENDED;
			break;
		case 'M':
			cmd->m = integer(p);
			cmd->fields |= HAS_M;
			if (cmd->m > 255)
				cmd->fields |= EXTENDED;
			else if (text_command(cmd->m))
				p = capture_text(cmd, p);
			break;
		case 'T': cmd->tool = integer(p); cmd->fields |= HAS_TOOL; break;
		case 'S': cmd->s = integer(p); cmd->fields |= 0x400; break;
		case 'P': cmd->p = integer(p); cmd->fields |= 0x800; break;
		case 'X': cmd->x = decimal(p); cmd->fields |= 8; break;
		case 'Y': cmd->y = decimal(p); cmd->fields |= 16; break;
		case 'Z': cmd->z = decimal(p); cmd->fields |= 32; break;
		case 'E': cmd->e = decimal(p); cmd->fields |= 64; break;
		case 'F': cmd->f = decimal(p); cmd->fields |= 256; break;
		case 'I': cmd->i = decimal(p); cmd->extra |= 1; break;
		case 'J': cmd->j = decimal(p); cmd->extra |= 2; break;
		case 'R': cmd->r = decimal(p); cmd->extra |= 4; break;
		case 'D': case 'C': case 'H': case 'A':
		case 'B': case 'K': case 'L': case 'O': {
			// Stock sets distinct flags but stores these eight values at offset 0x34.
			static const uint16_t flags[] = {
				['D'-'A'] = 8, ['C'-'A'] = 16, ['H'-'A'] = 32, ['A'-'A'] = 64,
				['B'-'A'] = 128, ['K'-'A'] = 256, ['L'-'A'] = 512, ['O'-'A'] = 1024
			};
			cmd->argument = decimal(p);
			cmd->extra |= flags[letter-'A'];
			break;
		}
		case '*': {
			uint8_t expected = integer(p);
			uint8_t actual = 0;
			while (checked != p-1)
				actual ^= (uint8_t)*checked++;
			if (actual != expected) {
				if (Q5_DEBUG & 4)
					q5_error_line("Wrong checksum");
				return 0;
			}
			break;
		}
		}
		if (cmd->extra)
			cmd->fields |= EXTENDED;
	}
	if ((cmd->extra & 0x8000) || !(cmd->fields & HAS_COMMAND)) {
		++FORMAT_ERRORS;
		if (Q5_DEBUG & 4)
			q5_error_line("Format error");
		return FORMAT_ERRORS >= 3;
	}
	FORMAT_ERRORS = 0;
	return 1;
}

// 0x26fd4. A 79-byte fragment is processed even without a line ending.
void q5_ascii_command(const char *text) {
	// Both default tool records retain the original empty string token.
	if ((uintptr_t)text == Q5_EMPTY_TOOL_SCRIPT)
		return;
	char line[80];
	Q5Command command = {0};
	unsigned char current;
	do {
		unsigned length = 0;
		int comment = 0;
		do {
			current = *text++;
			if (!current || current == '\n')
				break;
			if (current == ';')
				comment = 1;
			else if (!comment)
				line[length++] = current;
		} while (length < sizeof(line)-1);
		if (length) {
			line[length] = 0;
			if (parse_fields(&command, line, 1) && (command.fields & HAS_COMMAND)) {
				q5_dispatch_command(&command);
				q5_idle_service();
			}
		}
	} while (current);
}

// Serial input uses one shared slot and one last accepted line number.
// The second ring stores its read cursor before its write cursor.
#define AUX_QUEUE ((Q5ReceiveQueue *)0x20008810)
#define INPUT Q5_COMMAND_QUEUE

static void resend(void) {
	q5_serial_discard(Q5_CONSOLE);
	INPUT->length = 0;
	INPUT->resends = 14;
	q5_newline();
	q5_label_uint_line("Resend:", INPUT->last_line + 1);
	q5_output("ok");
}

static void check_idle(uint32_t now) {
	uint32_t age = now - INPUT->last_data;
	if ((INPUT->resends >= 0 || INPUT->length) && age > 200) {
		resend();
		INPUT->last_data = now;
	} else if (!INPUT->pending && age > 1000) {
		q5_output("wait");
		INPUT->last_data = now;
		if (INPUT->waits < 6)
			++INPUT->waits;
	}
}

static int accept_number(void) {
	uint32_t expected = INPUT->last_line + 1;
	uint32_t received = INPUT->line_number;
	if ((uint16_t)expected == (uint16_t)received) {
		INPUT->last_line = received;
		return 1;
	}
	// The repeat window and the next-number test use only the low halfword.
	if ((uint16_t)(INPUT->last_line - received) >= 40) {
		if (INPUT->resends < 0) {
			if (Q5_DEBUG & 4) {
				q5_label_uint("Error:expected line ", expected);
				q5_label_uint_line(" got ", received);
			}
			resend();
			return 0;
		}
		--INPUT->resends;
	}
	INPUT->length = 0;
	q5_label_uint_line("skip ", received);
	q5_output("ok");
	return 0;
}

static void publish(void) {
	INPUT->tail = 0;
	++INPUT->pending;
}

static void serial_line(void) {
	Q5Command *cmd = INPUT->slots + INPUT->tail;
	if (!parse_fields(cmd, INPUT->line, 0)) {
		resend();
		return;
	}
#ifdef OPENQ5_INSPECT_JOB
	// A parsed stop must take effect even if the host and printer
	// disagree about the next line number. No SD line may follow it.
	if ((cmd->fields & HAS_M) && (cmd->m == 112 || cmd->m == 81)) {
		openq5_finish_inspection(1);
		if ((cmd->fields & 1) && !accept_number())
			return;
		q5_label_uint_line("ok ", INPUT->line_number);
	} else
#endif
	if ((cmd->fields & HAS_M) && cmd->m == 110) {
		INPUT->last_line = INPUT->line_number;
		q5_output("ok");
	} else {
		if ((cmd->fields & HAS_M) && cmd->m == 112)
			q5_m112_notify();
		if ((cmd->fields & 1) && !accept_number())
			return;
#ifdef OPENQ5_INSPECT_JOB
		if (INPUT->fatal && !((cmd->fields & HAS_M) &&
				(cmd->m == 105 || cmd->m == 114 || cmd->m == 115))) {
			q5_error_line("Inspection stopped. Reset required");
		} else {
			publish();
		}
#else
		if (INPUT->fatal && !((cmd->fields & HAS_M) && cmd->m == 999)) {
			q5_print_text("fatal:");
			q5_print_text(INPUT->fatal);
			q5_output(" Printer stopped and heaters disabled due to this error. Fix error and restart with M999.");
		} else {
			publish();
		}
#endif
		q5_label_uint_line("ok ", INPUT->line_number);
	}
	INPUT->resends = -1;
	INPUT->length = 0;
}

static int serial_character(uint8_t byte, int primary) {
	unsigned index = INPUT->length;
	INPUT->line[index] = byte;
	INPUT->length = index + 1;
	if (!index && !byte) {
		INPUT->length = 0;
		return 0;
	}
	if (!byte || byte == '\n' || byte == '\r' || (primary && !INPUT->comment && separator(INPUT->line, index))) {
		INPUT->line[index] = 0;
		INPUT->comment = 0;
		if (!index) {
			INPUT->length = 0;
			return 0;
		}
		serial_line();
		return 1;
	}
	if (byte == ';')
		INPUT->comment = 1;
	if (INPUT->comment)
		INPUT->length = index;
	if (primary && INPUT->length == sizeof(INPUT->line)) {
		resend();
		return 1;
	}
	return 0;
}

static int serial_input(uint32_t now) {
	if (!q5_serial_available(Q5_CONSOLE))
		check_idle(now);
	while (q5_serial_available(Q5_CONSOLE) && INPUT->length < sizeof(INPUT->line)) {
		INPUT->waits = 0;
		BUFFERED = 0;
		INPUT->last_data = now;
		if (serial_character(q5_serial_read(Q5_CONSOLE), 1))
			return 1;
	}
	BUFFERED = INPUT->waits >= 6;
	if (BUFFERED) {
		while (INPUT->length < sizeof(INPUT->line)) {
			unsigned read = AUX_QUEUE->head;
			if (read == AUX_QUEUE->tail)
				break;
			uint8_t byte = AUX_QUEUE->bytes[read];
			AUX_QUEUE->head = (read + 1) % Q5_RX_CAPACITY;
			if (serial_character(byte, 0))
				return 1;
		}
	}
	return 0;
}

static void finish_file(Q5PrintState *job) {
#ifdef OPENQ5_INSPECT_JOB
	INPUT->length = INPUT->comment = 0;
	openq5_finish_inspection(0);
	return;
#elif defined(OPENQ5_SIMULATED_BOARD)
	// A move can still be in the timer queue after the last byte.
	// Keep polling so a stop can interrupt it. Never report success
	// while a heater is requested or the reader still owns a lock.
	if (STEP_COUNT)
		return;
	openq5_drop_heater_outputs();
	if (!openq5_abort_print(job)) {
		openq5_request_stop();
		q5_error_line("SD close failed");
		return;
	}
	// A sensor or serial interrupt can stop the job during the close
	// or the redraw. Keep its recovery record until the final check.
	INPUT->length = INPUT->comment = 0;
	if (openq5_stopped())
		return;
#ifdef OPENQ5_SIMULATED_PANEL
	openq5_panel_finish(!openq5_stopped());
#else
	q5_home_message();
#endif
	if (openq5_stopped())
		return;
#endif
	job->active = 0;
	q5_output("Done printing file");
	INPUT->length = INPUT->comment = 0;
	uint8_t marker = 0xa9;
	q5_nv_write(0x44c, &marker, 1);
	Q5_U8(Q5_MIRROR + 0x44c) = marker;
	q5_print_text("mks Done");
	q5_newline();
	Q5_PRINT_STATUS = 0;
	if (Q5_U8(Q5_CONFIG + 0xf8) == 1) {
		Q5_U8(Q5_CONFIG + 0xf8) = 0;
		q5_gpio_clear(0x40010800, 8);
	}
	q5_fat_unlink((const char *)0x20001ce0);
	if (Q5_U8(0x2000a22c + 0x1d8) == 1)
		Q5_U8(0x2000a22c + 0x1d8) = 0;
}

static int read_file_byte(Q5PrintState *job, uint8_t *byte) {
	uint32_t count = 0;
	uint32_t data = UINT32_MAX;
#ifdef OPENQ5_SIMULATED_BOARD
	// Never seek back into a file by name after a failed transfer.
	// A different card could now have an unrelated file at that path.
	if (q5_file_read(&job->file, &data, 1, &count) || count != 1 || data == UINT32_MAX) {
		openq5_request_stop();
		INPUT->length = INPUT->comment = 0;
		q5_error_line("SD read failed");
		return 0;
	}
#else
	q5_file_read(&job->file, &data, 1, &count);
	// A byte of 0xff leaves the sentinel unchanged, just like a short read.
	if (data == UINT32_MAX) {
#ifdef OPENQ5_INSPECT_JOB
		// Stop on a short read or sentinel. Do not retry by name on
		// replacement media with the position from a different file.
		INPUT->length = INPUT->comment = 0;
		openq5_finish_inspection(1);
		return 0;
#endif
		while (job->active) {
			q5_file_close(&job->file);
			q5_sd_init();
			q5_volume_register(1, &job->volume);
			if (!q5_file_open(&job->file, (const char *)0x20002268, 1)) {
				q5_clear_backward(INPUT->line, sizeof(INPUT->line));
				q5_file_seek(&job->file, job->position - INPUT->length);
				INPUT->length = 0;
				q5_file_read(&job->file, &data, 1, &count);
				if (data != UINT32_MAX)
					break;
			}
			q5_idle_service();
			q5_touch_map();
			q5_gui_pump();
			q5_poll_ui_event(Q5_UI_FROM_RECEIVER);
			// 0x28ed2. Recheck the active flag after every supplied reply.
			if (!openq5_resume(OPENQ5_INPUT_RETRY, job))
				return 0;
		}
		if (!job->active) {
			INPUT->comment = INPUT->length = 0;
			return 0;
		}
	}
#endif
	*byte = data;
	return 1;
}

static void file_input(Q5PrintState *job) {
	if (!job->active || job->active >= 100 || INPUT->length)
		return;
	while (job->position < job->size && INPUT->length < sizeof(INPUT->line)) {
		INPUT->last_data = q5_millis();
		uint8_t byte;
		if (!read_file_byte(job, &byte))
			return;
		++job->position;
		unsigned length = INPUT->length + 1;
		INPUT->line[length-1] = byte;
		INPUT->length = length;
		if (byte == '\n' || byte == '\r' || (!INPUT->comment && separator(INPUT->line, length - 1))) {
			INPUT->line[length-1] = 0;
		} else if (job->position == job->size || length >= sizeof(INPUT->line)-1) {
			INPUT->line[length - (byte == ':')] = 0;
		} else {
			if (byte == ';')
				INPUT->comment = 1;
			if (INPUT->comment)
				--INPUT->length;
			continue;
		}
		INPUT->comment = 0;
		if (length == 1) {
			INPUT->length = 0;
			continue;
		}
		Q5Command *cmd = INPUT->slots + INPUT->tail;
		if (parse_fields(cmd, INPUT->line, 1))
			publish();
		INPUT->length = 0;
		if (job->active == 2)
			job->active = 0;
		return;
	}
	finish_file(job);
}

// 0x27924. A pending command owns both the slot and its text buffer.
void q5_receive_commands(void) {
	if (INPUT->pending || (INPUT->text_in_use && INPUT->pending))
		return;
	INPUT->text_in_use = 0;
	if (!serial_input(q5_millis()))
		file_input(Q5_PRINT_STATE);
}
