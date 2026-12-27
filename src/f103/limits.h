#ifndef OPENQ5_LIMITS_H
#define OPENQ5_LIMITS_H

#include <stdint.h>

void q5_sample_endstops(void);
void q5_report_endstops(void);
void q5_load_axis_settings(void);
void q5_clamp_destination(void);
void q5_set_debug_level(uint8_t level);
void q5_toggle_debug_echo(void);
void q5_toggle_debug_info(void);
void q5_toggle_debug_errors(void);
void q5_toggle_debug_dry_run(void);
void q5_clear_heater_targets(void);
void q5_set_fan_duty(uint8_t duty);
void q5_report_printer_mode(void);

#endif
