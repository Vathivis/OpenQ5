#ifndef OPENQ5_F103_FIRMWARE_H
#define OPENQ5_F103_FIRMWARE_H

#include "../../diagnostic/f103/diagnostic.h"
#include "../../diagnostic/f103/usb/slots.h"

#if defined(OPENQ5_CLEAN) || OPENQ5_REVISION >= 30
#define Q5_USB_CLEAN
#endif

#ifdef OPENQ5_CLEAN
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-29C"
#define Q5_SCREEN_ID "DEV 29C"
#elif OPENQ5_REVISION >= 29
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-29"
#define Q5_SCREEN_ID "DEV 29"
#elif OPENQ5_REVISION >= 28
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-28"
#define Q5_SCREEN_ID "DEV 28"
#elif OPENQ5_REVISION >= 27
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-27"
#define Q5_SCREEN_ID "DEV 27"
#elif OPENQ5_REVISION >= 26
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-26"
#define Q5_SCREEN_ID "DEV 26"
#elif OPENQ5_REVISION >= 25
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-25"
#define Q5_SCREEN_ID "DEV 25"
#elif OPENQ5_REVISION >= 24
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-24"
#define Q5_SCREEN_ID "DEV 24"
#elif OPENQ5_REVISION >= 23
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-23"
#define Q5_SCREEN_ID "DEV 23"
#elif OPENQ5_REVISION >= 22
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-22"
#define Q5_SCREEN_ID "DEV 22"
#elif OPENQ5_REVISION >= 21
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-21"
#define Q5_SCREEN_ID "DEV 21"
#elif OPENQ5_REVISION >= 20
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-20"
#define Q5_SCREEN_ID "DEV 20"
#elif OPENQ5_REVISION >= 19
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-19"
#define Q5_SCREEN_ID "DEV 19"
#elif OPENQ5_REVISION >= 18
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-18"
#define Q5_SCREEN_ID "DEV 18"
#elif OPENQ5_REVISION >= 17
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-17"
#define Q5_SCREEN_ID "DEV 17"
#elif OPENQ5_REVISION >= 16
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-16"
#define Q5_SCREEN_ID "DEV 16"
#elif OPENQ5_REVISION >= 15
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-15"
#define Q5_SCREEN_ID "DEV 15"
#elif OPENQ5_REVISION >= 14
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-14"
#define Q5_SCREEN_ID "DEV 14"
#elif OPENQ5_REVISION >= 13
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-13"
#define Q5_SCREEN_ID "DEV 13"
#elif OPENQ5_REVISION >= 12
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-12"
#define Q5_SCREEN_ID "DEV 12"
#elif OPENQ5_REVISION >= 11
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-11"
#define Q5_SCREEN_ID "DEV 11"
#elif OPENQ5_REVISION >= 10
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-10"
#define Q5_SCREEN_ID "DEV 10"
#elif defined(OPENQ5_REFERENCE)
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-09"
#define Q5_SCREEN_ID "DEV 09"
#elif OPENQ5_REVISION >= 8
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-08"
#define Q5_SCREEN_ID "DEV 08"
#elif defined(OPENQ5_DESCENT)
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-07"
#define Q5_SCREEN_ID "DEV 07"
#elif OPENQ5_REVISION >= 6
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-06"
#define Q5_SCREEN_ID "DEV 06"
#elif defined(OPENQ5_TIMED)
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-05"
#define Q5_SCREEN_ID "DEV 05"
#elif defined(OPENQ5_CONTROLLER)
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-04"
#define Q5_SCREEN_ID "DEV 04"
#else
#define Q5_ID "FIRMWARE_NAME:OpenQ5 F103 DEV-03"
#define Q5_SCREEN_ID "DEV 03"
#endif
#define Q5_LOCKS "DIAG ONLY HEAT:LOCKED MOTION:LOCKED WRITES:OFF"

typedef struct {
	uint16_t value[2], minimum[2], maximum[2];
	uint8_t rail;
} Q5Sample;

typedef struct {
	Q5Sample raw, calibrated, shorter;
	unsigned reference;
} Q5Comparison;

typedef struct {
	unsigned grid, rim;
	const char *source;
} Q5Profile;

enum { Q5_FILES = 32 };

typedef struct {
	char name[64], alias[13];
	uint32_t cluster, bytes;
} Q5Job;

typedef struct {
	uint8_t prior, stable, seen;
	unsigned hits[4], releases[4];
} Q5Switches;

typedef struct {
	DiagReadings io;
	Q5Switches switches;
	Q5Sample adc;
	Q5Profile profile;
	Q5Job jobs[Q5_FILES];
	unsigned files, more, slot, sequence;
	int trial, stopped, update_pending;
} Q5State;

const char *q5_adc_start(void);
const char *q5_adc_compare(Q5Comparison *result);
void q5_sense(Q5State *app);
#if OPENQ5_REVISION >= 8
typedef struct {
	unsigned windows, single, longest, difference;
#if OPENQ5_REVISION >= 20
	unsigned slow, late, lag_us;
#endif
#if OPENQ5_REVISION >= 25
	int tool, bed;
#endif
} Q5ColdScan;

#if OPENQ5_REVISION >= 19
// Cold diagnostics check each thermistor independently, in tenths of a degree.
static inline int q5_cold_channels(int tool, int bed) {
	return tool >= 120 && tool <= 320 && bed >= 120 && bed <= 320;
}
#endif
#if OPENQ5_REVISION >= 22
typedef struct {
	unsigned first[2], value[2], rail;
} Q5DmaSample;

int q5_adc_dma(DiagReadings *panel, Q5DmaSample *out);
const char *q5_dma_sense(DiagReadings *panel, Q5DmaSample *out);
const char *q5_cold_window(Q5ColdScan *stats, DiagReadings *panel);
#else
const char *q5_cold_window(Q5ColdScan *stats);
#endif
#elif defined(OPENQ5_DESCENT)
int q5_cold_pair(void);
#endif
int q5_parse(Q5Profile *profile, const uint8_t *text, unsigned length);
void q5_card(Q5State *app);
void q5_ui_start(Q5State *app);
void q5_ui_update(Q5State *app);
void q5_ui_touch(Q5State *app);
int q5_ready(Q5State *app);
void q5_stop(Q5State *app);
void q5_switches(Q5State *app);
char *q5_counts(char *buffer, const Q5Switches *switches, unsigned i);
void q5_request(Q5State *app, const char *line);
void q5_line(const char *text);
int q5_equal(const char *a, const char *b);

#endif
