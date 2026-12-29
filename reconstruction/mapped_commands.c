// Test-only ARM adapters. These package arguments for the linked service.
// Neither a service result nor an output field comes from the test harness.
#include "boundaries.h"
#include "command_queue.h"

int mapped_poll(void *job);
int mapped_retry(void *job);
int mapped_main_write(void *job, const void *slot);
int mapped_main_end(void *job);
int mapped_drain_write(void *job, const void *slot);
int mapped_drain_end(void *job);
int mapped_m20(void *job, const char *path);
int mapped_m21(void *job);
int mapped_m22(void *job);
int mapped_m23(void *job, const char *path, unsigned mode);
int mapped_m24(void *job);
int mapped_m25(void *job);
int mapped_m27(void *job);
int mapped_m28(void *job, const char *path);
int mapped_m30(void *job, const char *path);
int mapped_m32(void *job, const char *path);

int mapped_poll(void *job) {
	return openq5_resume(OPENQ5_PRINT_POLL, job);
}

int mapped_retry(void *job) {
	return openq5_resume(OPENQ5_INPUT_RETRY, job);
}

static int record(OpenQ5Boundary site, void *job, const void *slot, unsigned end) {
	OpenQ5Record request = {job, slot, end};
	return openq5_resume(site, &request);
}

// M29 takes only the job in R0. At this point the Q5 callers retain
// the single current queue slot in R7 (main) or R4 (drain).
int mapped_main_write(void *job, const void *slot) {
	return record(OPENQ5_MAIN_RECORD, job, slot, 0);
}

int mapped_main_end(void *job) {
	return record(OPENQ5_MAIN_RECORD, job, Q5_COMMAND_QUEUE->slots, 1);
}

int mapped_drain_write(void *job, const void *slot) {
	return record(OPENQ5_DRAIN_RECORD, job, slot, 0);
}

int mapped_drain_end(void *job) {
	return record(OPENQ5_DRAIN_RECORD, job, Q5_COMMAND_QUEUE->slots, 1);
}

static int card(void *job, const char *path, unsigned mode, unsigned command) {
	OpenQ5CardCommand request = {job, path, mode, command};
	return openq5_resume(OPENQ5_CARD_COMMAND, &request);
}

int mapped_m20(void *job, const char *path) {
	return card(job, path, 0, 20);
}

int mapped_m21(void *job) {
	return card(job, 0, 0, 21);
}

int mapped_m22(void *job) {
	return card(job, 0, 0, 22);
}

int mapped_m23(void *job, const char *path, unsigned mode) {
	return card(job, path, mode, 23);
}

int mapped_m24(void *job) {
	return card(job, 0, 0, 24);
}

int mapped_m25(void *job) {
	return card(job, 0, 0, 25);
}

int mapped_m27(void *job) {
	return card(job, 0, 0, 27);
}

int mapped_m28(void *job, const char *path) {
	return card(job, path, 0, 28);
}

int mapped_m30(void *job, const char *path) {
	return card(job, path, 0, 30);
}

int mapped_m32(void *job, const char *path) {
	return card(job, path, 0, 32);
}
