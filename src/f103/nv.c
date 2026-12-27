#include "nv.h"
#include "state.h"

// PB6 is the clock. PB7 changes direction between the data and acknowledge cycles.
#define PB_CONFIG Q5_U32(0x40010c00)
#define SDA_IN Q5_U32(0x4221811c)
#define SCL Q5_U32(0x42218198)
#define SDA Q5_U32(0x4221819c)
#define DELAY_COUNTER Q5_U16(Q5_MIRROR + 0x800)

enum {
	DATA_OUT = 0x30000000u,
	DATA_IN = 0x80000000u
};

static void data_mode(uint32_t mode) {
	PB_CONFIG &= 0x0fffffffu;
	PB_CONFIG |= mode;
}

static void delay(unsigned cycles, uint16_t ticks) {
	// Stock leaves the shared 16-bit delay counter at 0xffff.
	volatile unsigned remaining = cycles;
	while (remaining--) {
		DELAY_COUNTER = ticks;
		while (DELAY_COUNTER--) {
		}
	}
}

static void start(void) {
	data_mode(DATA_OUT);
	SDA = 1;
	SCL = 1;
	delay(4, 5);
	SDA = 0;
	delay(4, 5);
	SCL = 0;
}

static void stop(void) {
	data_mode(DATA_OUT);
	SCL = 0;
	SDA = 0;
	delay(4, 5);
	SCL = 1;
	SDA = 1;
	delay(4, 5);
}

void q5_nv_send_byte(uint8_t value) {
	data_mode(DATA_OUT);
	SCL = 0;
	for (unsigned bit = 0x80; bit; bit >>= 1) {
		SDA = (value & bit) != 0;
		delay(2, 5);
		SCL = 1;
		delay(2, 5);
		SCL = 0;
		delay(2, 5);
	}
}

uint8_t q5_nv_receive_byte(unsigned acknowledge) {
	data_mode(DATA_IN);
	uint8_t value = 0;
	for (unsigned i = 0; i < 8; ++i) {
		SCL = 0;
		delay(2, 5);
		SCL = 1;
		value = (value << 1) | (SDA_IN != 0);
		delay(1, 5);
	}
	SCL = 0;
	data_mode(DATA_OUT);
	SDA = !acknowledge;
	delay(2, 5);
	SCL = 1;
	delay(2, 5);
	SCL = 0;
	return value;
}

static void send(uint8_t value) {
	q5_nv_send_byte(value);
	data_mode(DATA_IN);
	SDA = 1;
	delay(1, 5);
	SCL = 1;
	delay(1, 5);
	for (unsigned i = 0; i < 251; ++i) {
		if (!SDA_IN) {
			SCL = 0;
			return;
		}
	}
	// The stock timeout issues a stop. The caller still sends the next byte.
	stop();
}

static void select_address(uint16_t offset) {
	start();
	send(0xa0 + 2 * (offset >> 8));
	send((uint8_t)offset);
}

void q5_nv_read(uint16_t offset, void *data, unsigned count) {
	uint8_t *out = data;
	while (count--) {
		select_address(offset++);
		start();
		send(0xa1);
		uint8_t value = q5_nv_receive_byte(0);
		stop();
		*out++ = value;
	}
}

void q5_nv_write(uint16_t offset, const void *data, unsigned count) {
	const uint8_t *in = data;
	while (count--) {
		uint8_t value = *in++;
		select_address(offset++);
		send(value);
		stop();
		delay(5, 5000);
	}
}
