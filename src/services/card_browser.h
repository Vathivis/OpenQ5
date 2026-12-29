#ifndef OPENQ5_CARD_BROWSER_H
#define OPENQ5_CARD_BROWSER_H

void openq5_browse(int reverse);

enum { OPENQ5_DIRECTORY_ERROR = 3 };
#if defined(OPENQ5_FILE_PANEL) || defined(OPENQ5_SIMULATED_PANEL)
void openq5_clear_browser(void);
void openq5_cancel_browser(void);
#endif

#endif
