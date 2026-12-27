#ifndef OPENQ5_DISPLAY_PRINT_H
#define OPENQ5_DISPLAY_PRINT_H

void q5_print_time_reset(void);
void q5_print_time_start(void);
void q5_print_time_stop(void);
void q5_print_time_label(void);
void q5_print_tool_labels(void);
void q5_print_fan_label(void);
void q5_print_bed_label(void);
void q5_print_progress(void);
void q5_poll_ui_event(void);

#endif
