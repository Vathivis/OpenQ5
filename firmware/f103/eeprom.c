// Read the Q5 2 KiB settings chip via PB6 and PB7. The only transmitted
// bytes are the two device selections and one address byte per read.
#include "firmware.h"
#ifdef OPENQ5_CONTROLLER
#include "controller.h"
#endif
#include "machine_profile.h"
#if OPENQ5_REVISION >= 18
#include "profile_number.h"
#endif
#include "../../src/f103/settings.h"

enum { CLOCK = BIT(6), DATA = BIT(7), BUS = CLOCK | DATA };
#define LINES REG32(GPIOB+8)

static void drive_low(unsigned pins) {
	BSRR(GPIOB) = pins << 16;
	diag_delay_us(5);
}

static void release(unsigned pins) {
	BSRR(GPIOB) = pins;
	diag_delay_us(5);
}

static int high_clock(void) {
	release(CLOCK);
	for (unsigned i = 0; i < 128; ++i)
		if (LINES & CLOCK)
			return 1;
	return 0;
}

static int start(void) {
	release(DATA);
	if (!high_clock() || !(LINES & DATA))
		return 0;
	drive_low(DATA);
	drive_low(CLOCK);
	return 1;
}

static int stop(void) {
	drive_low(DATA);
	int ready = high_clock();
	release(DATA);
	return ready && (LINES & BUS) == BUS;
}

static int send_address(unsigned byte) {
	for (unsigned bit = 128; bit; bit >>= 1) {
		if (byte & bit)
			release(DATA);
		else
			drive_low(DATA);
		if (!high_clock() || !!(LINES & DATA) != !!(byte & bit)) {
			drive_low(CLOCK);
			return 0;
		}
		drive_low(CLOCK);
	}
	release(DATA);
	int ack = high_clock() && !(LINES & DATA);
	drive_low(CLOCK);
	return ack;
}

static int receive_byte(uint8_t *out, int more) {
	unsigned value = 0;
	release(DATA);
	for (unsigned i = 0; i < 8; ++i) {
		if (!high_clock()) {
			drive_low(CLOCK);
			return 0;
		}
		value = 2*value+!!(LINES & DATA);
		drive_low(CLOCK);
	}
	if (more)
		drive_low(DATA);
	int ready = high_clock();
	drive_low(CLOCK);
	release(DATA);
	*out = value;
	return ready;
}

// Random read with a repeated START. Never cross a 256-byte block in
// one transaction. End the last byte with NACK, then release the bus.
static int read_block(unsigned offset, uint8_t *buffer, unsigned count) {
	unsigned device = 0xa0 | ((offset >> 8) << 1);
	if (!count || offset >= 2048 || count > 256-(offset & 255) || !start())
		return 0;
	int success = send_address(device) && send_address(offset & 255) &&
		start() && send_address(device | 1);
	while (success && count) {
		--count;
		success = receive_byte(buffer++, count != 0);
	}
	return stop() && success;
}

static const char *read_fields(uint8_t *image) {
	if ((LINES & BUS) != BUS)
		return "EEPROM BUS BUSY";
	for (unsigned i = 0; i < Q5_SETTINGS_BYTES; i += 256) {
		unsigned count = Q5_SETTINGS_BYTES-i;
		if (!read_block(i, image+i, count > 256 ? 256 : count))
			return "EEPROM READ ERROR";
	}
	// The separate configuration copy has no EPR checksum. Require two
	// identical observations for sensor, driver and polarity fields.
	static const struct { uint16_t at, length; } groups[] = {
		{0x66c, 13}, {0x6a0, 49}, {0x78c, 9}, {0x7a8, 1},
#if OPENQ5_REVISION >= 27
		{0x68c, 13},  // Saved temperature limits and extruder count
#endif
	};
	uint8_t second[49];
	for (unsigned i = 0; i < sizeof(groups)/sizeof(*groups); ++i) {
		unsigned at = groups[i].at, length = groups[i].length;
		if (!read_block(at, image+at, length) || !read_block(at, second, length))
			return "EEPROM READ ERROR";
		for (unsigned j = 0; j < length; ++j)
			if (image[at+j] != second[j])
				return "EEPROM UNSTABLE";
	}
	return 0;
}

#ifdef OPENQ5_CONTROLLER
static uint8_t image[2048];

#if OPENQ5_REVISION >= 27
// Only use the twice-read fields after a successful settings check.
int q5_saved_feed_min(void) {
	int32_t low, high;
	if (image[0x698] != 1 || !milli(image+0x68c, &low) || !milli(image+0x690, &high) ||
			low <= 0 || low > 214000 || high < 215000)
		return 0;
	int minimum = (low+99)/100;
	return minimum < Q5_FEED_MIN ? Q5_FEED_MIN : minimum;
}
#endif

#ifdef OPENQ5_TIMED
int q5_saved_heat(Q5HeatGain gain[2]) {
	return q5_heat_settings(image, gain);
}
#endif

const char *q5_inspect_heat(Q5HeatGain gain[2]) {
	Q5Machine machine;
	const char *issue = q5_inspect_settings(&machine);
	if (issue)
		return issue;
	return q5_heat_settings(image, gain) ? 0 : "EEPROM HEATER PROFILE";
}
#endif

const char *q5_inspect_settings(Q5Machine *machine) {
#ifndef OPENQ5_CONTROLLER
	static uint8_t image[2048];
#endif
	if (!usb_safe())
		return "EEPROM INHIBIT";
	// Preload high, then select 2 MHz open drain. Never drive either
	// bus line high. Refuse a missing pull-up or a busy bus.
	BSRR(GPIOB) = BUS;
	pin_mode(GPIOB, 6, 6);
	pin_mode(GPIOB, 7, 6);
	diag_delay_us(10);
	const char *error = read_fields(image);
	release(BUS);
	pin_mode(GPIOB, 7, 4);
	pin_mode(GPIOB, 6, 4);
	return error ? error : q5_decode_settings(image, machine);
}

#if OPENQ5_REVISION >= 18
// Read the original saved feed rates for comparison only. The bench
// planner does not load any of these values as a speed override.
const char *q5_inspect_speeds(int32_t rates[3]) {
	Q5Machine machine;
	const char *error = q5_inspect_settings(&machine);
	if (error)
		return error;
	rates[0] = machine.home[2];
	if (!milli(image+0x348, &rates[1]) || !milli(image+0x32c, &rates[2]) ||
			rates[0] <= 0 || rates[1] <= 0 || rates[2] <= 0)
		return "EEPROM SPEEDS";
	return 0;
}
#endif
