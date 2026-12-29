#ifndef OPENQ5_TEST_INSPECTION_PANEL_H
#define OPENQ5_TEST_INSPECTION_PANEL_H

#include <stdint.h>

// The two independent file panels share selection and acknowledgement.
void openq5_panel_prompt(void);
int openq5_panel_confirm(unsigned event);
void openq5_panel_begin(void);
void openq5_panel_pause(int pause);
void openq5_panel_finish(int success);
const uint8_t *openq5_panel_activity(const uint8_t *normal);
void openq5_panel_released(void);
void openq5_panel_position(int x, int y);
int openq5_panel_dismiss(unsigned event);
#ifdef OPENQ5_SIMULATED_PANEL
void openq5_panel_control(unsigned event);
#endif

#endif
