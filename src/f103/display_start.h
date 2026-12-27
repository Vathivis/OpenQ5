#ifndef OPENQ5_DISPLAY_START_H
#define OPENQ5_DISPLAY_START_H

void q5_desktop_init(void);
int q5_gui_init(void);
void q5_widget_ids_init(void);
int q5_draw_init(void);
void q5_draw_before_clear(void);
void q5_lcd_after_clear(void);
int q5_lcd_start(void);

#endif
