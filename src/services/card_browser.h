#ifndef OPENQ5_CARD_BROWSER_H
#define OPENQ5_CARD_BROWSER_H

void openq5_browse(int reverse);

#ifdef OPENQ5_INSPECTION_PANEL
enum { OPENQ5_DIRECTORY_ERROR = 3 };
void openq5_clear_browser(void);
void openq5_cancel_browser(void);
#endif

#endif
