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
// At each poll site the stock code passes R4 through to the edit handlers.
// The C calls carry those values explicitly, regardless of register allocation.
enum {
	Q5_UI_FROM_MAIN = 0x200028b5,
	Q5_UI_FROM_RECEIVER = 0x20002440,
	Q5_UI_FROM_AUTOTUNE = 0x2000ce08
};
void q5_poll_ui_event(int inherited);

#endif
