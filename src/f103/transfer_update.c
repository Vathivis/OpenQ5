#include "transfer_update.h"
#include "transfer_packet.h"
#include "transfer_serial.h"
#include "transfer_buffer.h"
#include "interrupts.h"
#include "runtime.h"

_Static_assert(offsetof(Q5WifiUpdate, state) == 0x230, "update phase");
_Static_assert(offsetof(Q5WifiUpdate, error) == 0x24c, "update result");

static void connect(Q5WifiUpdate *job) {
	if (job->attempts == job->limit * 4) {
		job->error = 2;
		job->state = Q5_WIFI_CLOSE;
		return;
	}
	if (q5_usart1_available() < 20) {
		job->state = Q5_WIFI_CLOSE;
		return;
	}
	for (unsigned i = 0; i < 2; ++i) {
		q5_serial_stop(Q5_TRANSFER_PORT);
		q5_serial_start(Q5_TRANSFER_PORT, 115200, 1);
	}
	q5_usart1_flush();
	job->started = job->last = q5_millis();
	job->state = Q5_WIFI_SYNC;
}

static void synchronize(Q5WifiUpdate *job) {
	if (q5_millis() - job->last < 50 || q5_millis() - job->started < 500)
		return;
	uint8_t request[36] = {7, 7, 0x12, 0x20};
	q5_fill_bytes(request + 4, 32, 0x55);
	q5_transfer_send(8, 0, request, sizeof(request));
	uint32_t length;
	int status = q5_transfer_reply(8, 0, &length, 5000);
	if (!status && length != 2)
		status = 3;
	// Only the first receiver checks the length. On a command mismatch
	// the firmware polls for another reply up to ten times.
	for (unsigned i = 0; i < 10 && status == 6; ++i)
		status = q5_transfer_reply(8, 0, &length, 5000);
	if (!status) {
		while (!q5_transfer_reply(8, 0, &length, 500) && length == 2) {
			// Discard duplicate acknowledgements.
		}
	}
	job->last = q5_millis();
	if (!status)
		job->state = Q5_WIFI_BEGIN;
	else if (++job->attempts % 3 == 0)
		job->state = Q5_WIFI_CONNECT;
}

static void begin(Q5WifiUpdate *job) {
	if (q5_millis() - job->last < 15)
		return;
	uint32_t sectors = (job->size + 4095) >> 12;
	uint32_t first = 16 - ((job->offset >> 12) & 15);
	if (first > sectors)
		first = sectors;
	uint32_t count = sectors < 2 * first ? (sectors + 1) / 2 : sectors - first;
	job->error = q5_transfer_begin(job->offset, count << 12);
	if (job->error) {
		job->state = Q5_WIFI_CLOSE;
		return;
	}
	job->block = 0;
	job->progress = 5;
	job->last = q5_millis();
	job->state = Q5_WIFI_DATA;
}

static int send_block(Q5WifiUpdate *job) {
	struct {
		uint32_t size, sequence, reserved[2];
		uint8_t data[1024];
	} packet;
	packet.size = sizeof(packet.data);
	packet.sequence = job->block;
	packet.reserved[0] = packet.reserved[1] = 0;
	uint32_t count;
	q5_file_read(&job->file, packet.data, sizeof(packet.data), &count);
	if (count != sizeof(packet.data)) {
		if (job->file.position != job->size)
			return 4;
		q5_fill_backward(packet.data + count, sizeof(packet.data) - count, 0xff);
	}
	uint8_t check = 0xef;
	for (unsigned i = 0; i < sizeof(packet.data); ++i)
		check ^= packet.data[i];

	int status = 0;
	for (unsigned i = 0; i < 3; ++i) {
		q5_transfer_send(3, check, (const uint8_t *)&packet, sizeof(packet));
		uint32_t length;
		status = q5_transfer_reply(3, 0, &length, 200);
		if (!status) {
			if (length == 2)
				break;
			status = 3;
		}
	}
	return status;
}

static void transfer_data(Q5WifiUpdate *job) {
	if (q5_millis() - job->last < 15)
		return;
	uint32_t blocks = (job->size + 1023) >> 10;
	if (job->block >= blocks) {
		job->state = Q5_WIFI_CLOSE;
		return;
	}
	job->error = send_block(job);
	job->last = q5_millis();
	if (job->error)
		job->state = Q5_WIFI_CLOSE;
	// The original increments even on failure. Progress uses the old index.
	uint32_t percent = job->block++ * 100 / blocks;
	if (percent >= job->progress)
		job->progress += 5;
}

// 0x4e160. One state transition per call from the SD transfer loop.
void q5_wifi_update_step(void) {
	Q5WifiUpdate *job = Q5_WIFI_UPDATE;
	switch (job->state) {
	case Q5_WIFI_CONNECT: connect(job); break;
	case Q5_WIFI_SYNC: synchronize(job); break;
	case Q5_WIFI_BEGIN: begin(job); break;
	case Q5_WIFI_DATA: transfer_data(job); break;
	case Q5_WIFI_CLOSE:
		q5_file_close(&job->file);
		job->state = Q5_WIFI_IDLE;
		break;
	}
}
