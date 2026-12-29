#ifndef OPENQ5_CARD_BROWSER_H
#define OPENQ5_CARD_BROWSER_H

void openq5_browse(int reverse);

enum { OPENQ5_DIRECTORY_ERROR = 3 };
#ifdef OPENQ5_INSPECTION_PANEL
void openq5_clear_browser(void);
void openq5_cancel_browser(void);
#endif

#endif
