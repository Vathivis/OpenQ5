#ifndef OPENQ5_DISPLAY_CALLBACKS_H
#define OPENQ5_DISPLAY_CALLBACKS_H

#include "display_menu.h"
#include "display_grid.h"
#include "display_choices.h"
#include "display_actions.h"
#include "display_paint.h"
#include "display_print_page.h"
#include "display_home.h"
#include "display_jog.h"
#include "display_job.h"
#include "display_extrude.h"
#include "display_rates.h"
#include "display_heat.h"
#include "display_link.h"
#include "display_filament.h"
#include "display_preset.h"
#include "display_points.h"
#include "display_height.h"
#include "display_diagnostics.h"
#include "display_button.h"
#include "display_progress_event.h"
#include "sd_browser_event.h"

// The ABI stores original Thumb addresses in RAM. Resolve the known tokens
// to their C implementations and pass native application callbacks through.
static inline void display_callback(void (*handler)(Q5Message *), Q5Message *message) {
	switch ((uintptr_t)handler) {
	case Q5_CALLBACK(0x24f78): q5_menu_01_event(message); break;
	case Q5_CALLBACK(0x2e0e0): q5_menu_03_event(message); break;
	case Q5_CALLBACK(0x47fc4): q5_menu_04_event(message); break;
	case Q5_CALLBACK(0x4b1f4): q5_menu_05_event(message); break;
	case Q5_CALLBACK(0x26754): q5_menu_06_event(message); break;
	case Q5_CALLBACK(0x4b988): q5_menu_07_event(message); break;
	case Q5_CALLBACK(0x525a4): q5_menu_08_event(message); break;
	case Q5_CALLBACK(0x513a8): q5_menu_09_event(message); break;
	case Q5_CALLBACK(0x51f70): q5_menu_10_event(message); break;
	case Q5_CALLBACK(0x549f8): q5_level_event(message); break;
	case Q5_CALLBACK(0x25960): q5_dialog_event(message); break;
	case Q5_CALLBACK(0x49514): q5_menu_31_event(message); break;
	case Q5_CALLBACK(0x48f04): q5_menu_12_event(message); break;
	case Q5_CALLBACK(0x52d54): q5_menu_13_event(message); break;
	case Q5_CALLBACK(0x544cc): q5_menu_24_event(message); break;
	case Q5_CALLBACK(0x4c4a8): q5_menu_27_event(message); break;
	case Q5_CALLBACK(0x53098): q5_menu_14_event(message); break;
	case Q5_CALLBACK(0x53538): q5_menu_16_event(message); break;
	case Q5_CALLBACK(0x54194): q5_menu_22_event(message); break;
	case Q5_CALLBACK(0x4a0c8): q5_menu_23_event(message); break;
	case Q5_CALLBACK(0x4cd34): q5_menu_28_event(message); break;
	case Q5_CALLBACK(0x48864): q5_menu_32_event(message); break;
	case Q5_CALLBACK(0x55c14): q5_menu_33_event(message); break;
	case Q5_CALLBACK(0x55428): q5_menu_34_event(message); break;
	case Q5_CALLBACK(0x42410): q5_menu_30_event(message); break;
	case Q5_CALLBACK(0x5329c): q5_menu_15_event(message); break;
	case Q5_CALLBACK(0x53c84): q5_menu_17_event(message); break;
	case Q5_CALLBACK(0x53e68): q5_menu_18_event(message); break;
	case Q5_CALLBACK(0x465ee): q5_desktop_event(message); break;
	case Q5_CALLBACK(0x49eda): q5_button_event(message); break;
	case Q5_CALLBACK(0x4a7dc): q5_caption_event(message); break;
	case Q5_CALLBACK(0x4a974): q5_progress_event(message); break;
	case Q5_CALLBACK(0x46b9c): q5_browser_event(message); break;
	default: handler(message); break;
	}
}

#endif
