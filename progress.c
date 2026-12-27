/* F103 leveling menu. Let the normal UI loop repaint the existing button.
 * No global progress state, framebuffer writes or synthetic touch events. */
typedef unsigned char u8;
typedef signed short i16;
extern int preflight(void *context);
extern int is_window(int handle);
extern void set_label(int handle, const char *text);

static void display(unsigned done) {
	if (*(volatile u8 *)0x2000288e != 0x1d || /* current screen */
		*(volatile u8 *)0x2000a2ed != 1 ||   /* automatic layout */
		!*(volatile u8 *)0x2000a419 ||       /* labels enabled */
		*(volatile u8 *)0x20002302 != 1)     /* auto-level selected */
		return;
	int button = *(volatile i16 *)0x20002308;
	const char *label = *(const char *volatile *)0x2000ac3c;
	if (!button || !label || !is_window(button))
		return;
	if (done > 77) {
		set_label(button, label);
		return;
	}
	char count[] = "00/77";
	count[0] += done / 10;
	count[1] += done % 10;
	set_label(button, count);
}

int survey_with_progress(void *context) {
	display(0);
	int result = preflight(context);
	display(78);
	return result;
}

/* Probe order is left to right from row 8 down to row 0. */
void sample_accepted(unsigned x, unsigned y) {
	display((8-y)*9 + x - (y < 8) - (y == 0));
}
