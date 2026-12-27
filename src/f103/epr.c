/* Printer settings reports read the live EEPROM mirror. */
#include "epr.h"
#include "report.h"
#include "report_io.h"
#include "state.h"

// Most EEPROM fields are unaligned. Read each in its original width.
typedef union __attribute__((packed)) {
	uint8_t byte;
	int16_t half;
	int32_t word;
	float real;
} Field;

static const volatile Field *field(int offset) {
	return (const volatile Field *)(uintptr_t)(Q5_MIRROR + (uint32_t)offset);
}

// 0x587e4
void q5_report_byte(uint8_t value) {
	if (BUFFERED)
		q5_buffer_write(2, &value, 1);
	else
		q5_serial_byte(Q5_CONSOLE, value);
}

// 0x37e38. The six tool blocks start at 200 with a stride of 100.
void q5_epr_tool(int offset) {
	if ((uint32_t)offset - 200 < 600) {
		q5_label_int("Extr.", 1 + (offset - 200)/100);
		q5_report_byte(' ');
	}
}

static void begin(const char *kind, int offset) {
	q5_label_int(kind, offset);
	q5_report_byte(' ');
}

static void end(int offset, const char *label) {
	q5_report_byte(' ');
	q5_epr_tool(offset);
	q5_output(label);
}

// 0x37fd4
void q5_epr_byte(int offset, const char *label) {
	begin("EPR:0 ", offset);
	q5_print_int(field(offset)->byte);
	end(offset, label);
}

// 0x37f68
void q5_epr_int16(int offset, const char *label) {
	begin("EPR:1 ", offset);
	q5_print_int(field(offset)->half);
	end(offset, label);
}

// 0x37ef8
void q5_epr_int32(int offset, const char *label) {
	begin("EPR:2 ", offset);
	q5_print_int(field(offset)->word);
	end(offset, label);
}

// 0x37e88
void q5_epr_float(int offset, const char *label, uint8_t precision) {
	begin("EPR:3 ", offset);
	q5_print_float(field(offset)->real, precision);
	end(offset, label);
}
