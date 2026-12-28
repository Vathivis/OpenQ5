#include "report.h"
#include "numbers.h"
#include "report_io.h"

unsigned q5_string_length(const char *text) {
	unsigned count = 0;
	while (text[count])
		++count;
	return count;
}

char *q5_string_copy(char *dest, const char *src) {
	char *p = dest;
	do {
		*p++ = *src;
	} while (*src++);
	return dest;
}

char *q5_string_append(char *dest, const char *src) {
	q5_string_copy(dest + q5_string_length(dest), src);
	return dest;
}

void q5_print_text(const char *text) {
	if (BUFFERED) {
		if (text)
			q5_buffer_write(2, text, q5_string_length(text));
	} else {
		while (*text)
			q5_serial_byte(Q5_CONSOLE, (uint8_t)*text++);
	}
}

void q5_print_string(const char *text) {
	q5_print_text(text);
}

void q5_output(const char *text) {
	q5_print_text(text);
	q5_newline();
}

// 0x23454. The buffered route skips null pointers and ends with LF.
// The serial route requires two valid strings and ends with CRLF.
void q5_output_pair(const char *first, const char *second) {
	q5_print_text(first);
	q5_output(second);
}

void q5_config_line(const char *text) {
	q5_print_text("Config:");
	q5_output(text);
}

void q5_warning_text(const char *text) {
	q5_print_text("Warning:");
	q5_print_text(text);
}

void q5_warning_line(const char *text) {
	q5_warning_text(text);
	q5_newline();
}

void q5_info_line(const char *text) {
	q5_print_text("Info:");
	q5_output(text);
}

void q5_error_line(const char *text) {
	q5_print_text("Error:");
	q5_output(text);
}

void q5_print_uint(uint32_t value) {
	char digits[11];
	char *p = &digits[10];
	*p = 0;
	do {
		*--p = '0' + value % 10;
		value /= 10;
	} while (value);
	q5_print_string(p);
}

void q5_print_int(int32_t value) {
	uint32_t magnitude = (uint32_t)value;
	if (value < 0) {
		q5_print_text("-");
		magnitude = 0u - magnitude;
	}
	q5_print_uint(magnitude);
}

void q5_label_int(const char *label, int32_t value) {
	q5_print_text(label);
	q5_print_int(value);
}

void q5_label_uint(const char *label, uint32_t value) {
	q5_print_text(label);
	q5_print_uint(value);
}

void q5_label_int_line(const char *label, int32_t value) {
	q5_label_int(label, value);
	q5_newline();
}

void q5_label_uint_line(const char *label, uint32_t value) {
	q5_label_uint(label, value);
	q5_newline();
}

void q5_config_int_line(const char *label, int32_t value) {
	q5_print_text("Config:");
	q5_label_int_line(label, value);
}

// 0x238d0. Round before taking the integer part. Each digit depends
// on the previous single-precision remainder, including its rounding.
void q5_print_float(float value, uint8_t precision) {
	int kind = q5_float_class(value);
	if (kind == Q5_NAN || kind == Q5_INFINITY) {
		q5_print_text(kind == Q5_NAN ? "NAN" : "INF");
		return;
	}
	if (value < 0) {
		q5_print_text("-");
		value = -value;
	}
	float rounding = 0.5f;
	for (unsigned i = 0; i < precision; ++i)
		rounding /= 10.0f;
	value += rounding;
	uint32_t whole = q5_float_to_uint(value);
	float remaining = value - (float)whole;
	q5_print_uint(whole);
	if (precision)
		q5_print_text(".");
	for (unsigned i = 0; i < precision; ++i) {
		remaining *= 10.0f;
		int32_t digit = q5_float_to_int(remaining);
		q5_print_int(digit);
		remaining -= (float)digit;
	}
}

void q5_report_prefix(const char *label, float value, uint8_t precision) {
	q5_print_text(label);
	q5_print_float(value, precision);
}

void q5_report_suffix(const char *label, float value, uint8_t precision) {
	q5_report_prefix(label, value, precision);
	q5_newline();
}

void q5_config_float_line(const char *label, float value, uint8_t precision) {
	q5_print_text("Config:");
	q5_report_suffix(label, value, precision);
}

void q5_report_array(const char *label, const float *values, unsigned count, uint8_t precision) {
	q5_print_text(label);
	for (unsigned i = 0; i < count; ++i) {
		q5_print_text(" ");
		q5_print_float(values[i], precision);
	}
	q5_newline();
}
