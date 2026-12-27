#include "transfer_receive.h"
#include "transfer_helpers.h"
#include "transfer_startup.h"
#include "sd_print_state.h"
#include "sd_open.h"
#include "sd_remove.h"
#include "sd_stream.h"
#include "sd_block_io.h"
#include "sd_reopen_io.h"
#include "display_navigation.h"
#include "display_print.h"
#include "format.h"
#include "interrupts.h"
#include "numbers.h"
#include "report.h"
#include "runtime.h"
#include "thermal_channels.h"
#include "timers.h"

enum { RECEIVE_SIZE = 1024, PRINT_TIME = 0x2000c828 };

#define TEXT(s) ((const uint8_t *)(s))
#define PRINT_STATUS Q5_U8(0x20009a24)
#define ACTIVE_TOOL Q5_U32(0x20001748)
#define TOOL_COUNT ((int8_t)Q5_U8(Q5_CONFIG + 0x74))
#define LINE_READ Q5_U32(Q5_TRANSFER_BASE + 0x314)
#define LINE_WRITE Q5_U32(Q5_TRANSFER_BASE + 0x318)
#define RECEIVE ((uint8_t *)(Q5_TRANSFER_BASE + 0x70c))
#define RECEIVED Q5_U16(Q5_TRANSFER_BASE + 0xb0e)
#define UPLOAD_DATA ((uint8_t *)(Q5_TRANSFER_BASE + 4))
#define UPLOAD_USED Q5_U32(Q5_TRANSFER_BASE + 0x204)
#define UPLOAD_NAME ((uint8_t *)(Q5_TRANSFER_BASE + 0x208))
#define UPLOAD_START Q5_U32(Q5_TRANSFER_BASE + 0x22c)
#define UPLOAD_END Q5_U32(Q5_TRANSFER_BASE + 0x230)
#define UPLOAD_SEQUENCE Q5_U32(Q5_TRANSFER_BASE + 0xb20)

static unsigned length(const uint8_t *text) {
	return q5_string_length((const char *)text);
}

static void temperatures(uint8_t *reply) {
	reply[0] = 0;
	if (TOOL_COUNT >= 1) {
		uintptr_t tool = ACTIVE_TOOL;
		int current = q5_float_to_int(Q5_F32(tool + 0x38));
		int target = q5_float_to_int(Q5_F32(tool + 0x3c));
		q5_format(reply, TEXT("T:%d /%d"), current, target);
		if (Q5_U8(Q5_CONFIG + 7) && Q5_U8(Q5_CONFIG + 0x75) == 1) {
			float bed = q5_bed_temperature();
			int power = Q5_U8(Q5_DUTY + Q5_U8(Q5_BED));
			int setpoint = q5_float_to_int(Q5_F32(Q5_BED + 12));
			q5_format(reply + length(reply), TEXT(" B:%d /%d B@:%d"), q5_float_to_int(bed), setpoint, power);
		}
	}
	uint8_t channel = Q5_U8(0x20001745);
	if (channel == 0xff)
		channel = Q5_U8(ACTIVE_TOOL);
	q5_format(reply + length(reply), TEXT(" @:%d"), Q5_U8(Q5_DUTY + channel));
	if (TOOL_COUNT >= 2) {
		for (int i = 0; i < TOOL_COUNT; ++i) {
			uintptr_t tool = Q5_EXTRUDERS + i * Q5_EXTRUDER_BYTES;
			int target = q5_float_to_int(Q5_F32(tool + 0x3c));
			int current = q5_float_to_int(Q5_F32(tool + 0x38));
			q5_format(reply + length(reply), TEXT(" T%d:%d /%d"), i, current, target);
			q5_format(reply + length(reply), TEXT(" @%d:%d"), i, Q5_U8(Q5_DUTY + Q5_U8(tool + 0x30)));
		}
	}
	q5_string_append((char *)reply, "\n");
}

static void queue_line(const uint8_t *line) {
	if (Q5_U8(0x20002449) < 6)
		return;
	unsigned read = LINE_READ, write = LINE_WRITE;
	unsigned free = read + (write >= read ? Q5_RX_CAPACITY : 0) - write - 1;
	unsigned n = length(line);
	if (n > free)
		return;
	for (unsigned i = 0; i < n; ++i) {
		Q5_U8(Q5_TRANSFER_BASE + 0x2b4 + LINE_WRITE) = line[i];
		LINE_WRITE = (LINE_WRITE + 1) % Q5_RX_CAPACITY;
	}
}

static int printing(void) {
	return PRINT_STATUS == 1 || PRINT_STATUS == 2;
}

static void command(const uint8_t *line) {
	const uint8_t *cmd = line;
	if (line[0] == 'N') {
		const uint8_t *space = q5_string_find(line, TEXT(" "));
		if (space)
			cmd = space + 1;
	}
	if (!q5_string_find(cmd, TEXT("\n")) || (!q5_string_find(cmd, TEXT("G")) &&
			!q5_string_find(cmd, TEXT("M")) && !q5_string_find(cmd, TEXT("T"))))
		return;

	uint8_t reply[256];
	if (q5_string_find(cmd, TEXT("M991"))) {
		temperatures(reply);
	} else if (q5_string_find(cmd, TEXT("M997"))) {
		switch (PRINT_STATUS) {
		case 0: q5_buffer_write(2, "M997 IDLE\n", 10); break;
		case 1: q5_buffer_write(2, "M997 PRINTING\n", 14); break;
		case 2: q5_buffer_write(2, "M997 PAUSE\n", 11); break;
		}
		return;
	} else if (q5_string_find(cmd, TEXT("M996"))) {
		q5_wifi_update(0);
		return;
	} else if (q5_string_find(cmd, TEXT("M995"))) {
		q5_wifi_update(1);
		return;
	} else if (q5_string_find(cmd, TEXT("M994"))) {
		// The guard checks the current path, but the reply uses the selected name.
		if (!printing() || q5_string_length((const char *)0x2000957c) >= 101)
			return;
		q5_format(reply, TEXT("M994 %s;%d\n"), (const uint8_t *)0x20002268, (int)Q5_PRINT_STATE->size);
	} else if (q5_string_find(cmd, TEXT("M993")) || q5_string_find(cmd, TEXT("M26"))) {
		if (printing()) {
			q5_fat_unlink((const char *)0x20001ce0);
			Q5_U8(0x200027e8) |= 4;
			q5_print_time_stop();
			q5_menu_clear();
			q5_menu_01();
		}
		return;
	} else if (q5_string_find(cmd, TEXT("M992"))) {
		if (!printing())
			return;
		q5_format(reply, TEXT("M992 %d:%d:%d\n"), Q5_U16(PRINT_TIME), Q5_U8(PRINT_TIME + 2),
			(int8_t)Q5_U8(PRINT_TIME + 3));
	} else if (q5_string_find(cmd, TEXT("M27"))) {
		int64_t remainder;
		int64_t percent = q5_int64_divmod((int64_t)Q5_PRINT_STATE->position * 100,
			Q5_PRINT_STATE->size, &remainder);
		q5_format(reply, TEXT("M27 %d\n"), (int32_t)percent);
	} else {
		// Preserve the original line number when the command goes to the queue.
		queue_line(line);
		return;
	}
	q5_buffer_write(2, reply, length(reply));
}

static void commands(const uint8_t *payload, unsigned count) {
	if (!count)
		return;
	for (;;) {
		const uint8_t *end = q5_string_find(payload, TEXT("\n"));
		if (!end || end <= payload)
			return;
		unsigned size = end - payload + 1;
		if (size <= 100) {
			uint8_t line[101];
			q5_copy_bytes(line, payload, size);
			line[size] = 0;
			command(line);
		}
		do {
			++end;
		} while (*end == '\r' || *end == '\n');
		payload = end;
	}
}

// The size and sequence fields in the incoming protocol can be unaligned.
static uint32_t word(const uint8_t *data) {
	uint32_t n;
	__builtin_memcpy(&n, data, sizeof(n));
	return n;
}

static void open_upload(const uint8_t *payload, unsigned count) {
	unsigned name_size = payload[0];
	if (count != name_size + 5)
		return;
	Q5_U32(Q5_TRANSFER_BASE + 0x228) = word(payload + 1);
	q5_clear_bytes(UPLOAD_NAME, 30);
	q5_copy_bytes(UPLOAD_NAME, payload + 5, name_size);
	q5_clear_bytes(UPLOAD_DATA, 512);
	if (length(UPLOAD_NAME) >= 51)
		return;

	UPLOAD_USED = 0;
	Q5_U32(Q5_TRANSFER_BASE) = (uintptr_t)Q5_UPLOAD_FILE;
	UPLOAD_SEQUENCE = UINT32_MAX;
	Q5_UPLOAD_FAILURE = 0;
	Q5_UPLOAD_FAILED_AT = 0;
	Q5_UPLOAD_CHECKED_AT = 0;
	q5_clear_bytes(Q5_UPLOAD_PATH, 50);
	q5_format(Q5_UPLOAD_PATH, TEXT("1:/%s"), UPLOAD_NAME);
	q5_sd_init();
	q5_file_close(&Q5_PRINT_STATE->file);
	uint32_t start = q5_tick_count(), now = start;
	while (q5_tick_difference(now, start) < 1000)
		now = q5_tick_count();
	if (q5_file_open(Q5_UPLOAD_FILE, (const char *)Q5_UPLOAD_PATH, Q5_FILE_WRITE | Q5_CREATE_ALWAYS)) {
		q5_menu_clear();
		Q5_UPLOAD_RESULT = 2;
		Q5_UPLOAD_FAILURE = 1;
		Q5_UPLOAD_FAILED_AT = q5_tick_count();
		q5_dialog_screen(5);
		return;
	}
	Q5_TRANSFER_STATE = 16;
	Q5_UPLOAD_RESULT = 1;
	q5_menu_clear();
	q5_dialog_screen(5);
	UPLOAD_START = q5_tick_count();
	q5_timer_interrupt_enable(0x40000000, 1, 0);
	q5_timer_interrupt_enable(0x40000800, 1, 0);
	q5_timer_interrupt_enable(0x40000c00, 1, 0);
}

static void discard_upload_data(void) {
	q5_clear_bytes(UPLOAD_DATA, 512);
	UPLOAD_USED = 0;
}

static int write_upload_data(void) {
	Q5File *file = (Q5File *)Q5_U32(Q5_TRANSFER_BASE);
	uint32_t written;
	if (q5_file_write(file, UPLOAD_DATA, UPLOAD_USED, &written) || written != UPLOAD_USED)
		return 0;
	discard_upload_data();
	return 1;
}

static void upload_data(const uint8_t *payload, unsigned count) {
	uint32_t sequence = word(payload);
	if ((sequence & 0x7fffffffu) != UPLOAD_SEQUENCE + 1)
		goto failed;
	for (unsigned i = 4; i < count; ++i) {
		UPLOAD_DATA[UPLOAD_USED] = payload[i];
		++UPLOAD_USED;
		if ((int32_t)UPLOAD_USED >= 512 && !write_upload_data())
			goto failed;
	}
	UPLOAD_SEQUENCE = sequence;
	if (!(sequence & 0x80000000u))
		return;
	// Even a full last sector is followed by a zero-length write.
	if (!write_upload_data())
		goto failed;
	Q5_TRANSFER_STATE = 14;
	Q5_UPLOAD_RESULT = 3;
	UPLOAD_END = q5_tick_count();
	uint32_t seconds = q5_tick_difference(UPLOAD_END, UPLOAD_START) / 1000;
	Q5_U32(Q5_TRANSFER_BASE + 0xb14) = seconds ? seconds : 1;
	Q5_U32(Q5_TRANSFER_BASE + 0xb18) = Q5_UPLOAD_FILE->size;
	return;
failed:
	discard_upload_data();
	Q5_TRANSFER_STATE = 14;
	Q5_UPLOAD_RESULT = 2;
}

static int contains(const uint8_t *data, unsigned count, uint8_t value) {
	for (unsigned i = 0; i < count; ++i)
		if (data[i] == value)
			return 1;
	return 0;
}

// 0x2b1d0. The poller supplies at most 1024 bytes per call. The original
// tests for a delimiter anywhere, then checks the position from the header.
void q5_transfer_receive(const uint8_t *input, unsigned count) {
	int remaining = (int16_t)count;
	if (remaining < 1)
		return;
	const uint8_t *end = input + count;
	for (;;) {
		const uint8_t *next = end - remaining;
		if (RECEIVED) {
			unsigned free = RECEIVE_SIZE - RECEIVED;
			unsigned n = (unsigned)remaining < free ? (unsigned)remaining : free;
			q5_copy_bytes(RECEIVE + RECEIVED, next, n);
			RECEIVED += n;
			remaining -= n;
		} else {
			while (next < end && *next != 0xa5)
				++next;
			if (next == end)
				return;
			q5_clear_bytes(RECEIVE, RECEIVE_SIZE);
			q5_copy_bytes(RECEIVE, next, end - next);
			RECEIVED = end - next;
			remaining = 0;
		}

		if (!contains(RECEIVE, RECEIVED, 0xfc))
			break;
		unsigned channel = RECEIVE[1];
		unsigned size = RECEIVE[2] | (RECEIVE[3] << 8);
		if (channel > 3 || size + 4 > RECEIVE_SIZE)
			goto reset;
		uint8_t *payload = RECEIVE + 4;
		if (payload[size] != 0xfc)
			break;
		switch (channel) {
		case 0: q5_transfer_status(payload, size); break;
		case 1: commands(payload, size); break;
		case 2: open_upload(payload, size); break;
		case 3: upload_data(payload, size); break;
		}

		unsigned used = RECEIVED, consumed = size + 5;
		if (used <= consumed) {
			if (used == consumed)
				q5_clear_bytes(RECEIVE, used);
			RECEIVED = 0;
		} else {
			unsigned left = used - consumed;
			for (unsigned i = 0; i < left; ++i)
				RECEIVE[i] = RECEIVE[consumed + i];
			q5_clear_backward(RECEIVE + left, consumed);
			RECEIVED = left;
			if (!contains(RECEIVE, left, 0xa5))
				goto reset;
			if (contains(RECEIVE, left, 0xfc))
				continue;
		}
		if (remaining < 1)
			return;
	}
	if (RECEIVED < RECEIVE_SIZE)
		return;
reset:
	q5_clear_bytes(RECEIVE, RECEIVE_SIZE);
	RECEIVED = 0;
}
