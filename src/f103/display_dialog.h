#ifndef OPENQ5_DISPLAY_DIALOG_H
#define OPENQ5_DISPLAY_DIALOG_H

#include "display_menu.h"

enum {
	Q5_DIALOG = 0x2000cd6c, Q5_DIALOG_WINDOW = Q5_DIALOG + 4,
	Q5_CONFIRM = Q5_DIALOG + 12, Q5_CANCEL = Q5_DIALOG + 14
};

int q5_widget_id(void);
void q5_text_encoding_file(void);
void q5_text_encoding_default(void);
void q5_dialog_screen(unsigned type);

#endif
