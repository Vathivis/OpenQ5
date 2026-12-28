#ifndef OPENQ5_REPORT_H
#define OPENQ5_REPORT_H

#include <stdint.h>

unsigned q5_string_length(const char *text);
char *q5_string_copy(char *dest, const char *src);
char *q5_string_append(char *dest, const char *src);
void q5_print_text(const char *text);
void q5_print_string(const char *text);
void q5_output(const char *text);
void q5_output_pair(const char *first, const char *second);
void q5_config_line(const char *text);
void q5_warning_text(const char *text);
void q5_warning_line(const char *text);
void q5_info_line(const char *text);
void q5_error_line(const char *text);
void q5_print_uint(uint32_t value);
void q5_print_int(int32_t value);
void q5_label_int(const char *label, int32_t value);
void q5_label_uint(const char *label, uint32_t value);
void q5_label_int_line(const char *label, int32_t value);
void q5_label_uint_line(const char *label, uint32_t value);
void q5_config_int_line(const char *label, int32_t value);
void q5_print_float(float value, uint8_t precision);
void q5_report_prefix(const char *label, float value, uint8_t precision);
void q5_report_suffix(const char *label, float value, uint8_t precision);
void q5_config_float_line(const char *label, float value, uint8_t precision);
void q5_report_array(const char *label, const float *values, unsigned count, uint8_t precision);

#endif
