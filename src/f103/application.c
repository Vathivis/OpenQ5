#include "application.h"
#ifdef OPENQ5_STOP_GUARD
#include "simulated_stop.h"
#endif
#include "clocks.h"
#include "config.h"
#include "display_assets.h"
#include "display_dialog.h"
#include "display_home.h"
#include "display_menu.h"
#include "display_navigation.h"
#include "display_navigation_io.h"
#include "display_pointer.h"
#include "display_start.h"
#include "display_titles.h"
#include "gpio.h"
#include "interrupts.h"
#include "limits.h"
#include "numbers.h"
#include "platform.h"
#ifdef OPENQ5_COLD_START
#include "../independent/home_panel.h"
#endif
#ifdef OPENQ5_INSPECTION_PANEL
#include "../independent/inspection_resources.h"
#endif
#include "numeric_arithmetic.h"
#include "numeric_convert.h"
#include "report.h"
#include "sd_block_io.h"
#include "sd_name_io.h"
#include "sd_print_state.h"
#include "sd_resume.h"
#include "sd_resume_file.h"
#include "services.h"
#include "state.h"
#include "thermal_channels.h"
#include "transfer_buffer.h"
#include "transfer_serial.h"
#include "transfer_startup.h"

// 0x2a518. A zero quotient or a reload wider than 24 bits stops startup.
void q5_systick_init(uint32_t rate) {
	uint32_t cpu_hz = Q5_U32(0x20002854);
	uint32_t reload = (rate ? cpu_hz / rate : 0) - 1;
	if (reload >= 0x1000000) {
		for (;;) {}
	}
	Q5_U32(0xe000e014) = reload;
	Q5_U8(0xe000ed23) = 0xf0;
	Q5_U32(0xe000e018) = 0;
	Q5_U32(0xe000e010) = 7;
}

// 0x09b24. The bit-band alias is written high, then low.
void q5_pulse_startup_pins(void) {
	q5_pin_mode(58, 1);
	q5_pin_mode(86, 1);
	Q5_U32(0x42240198) = 1;
	Q5_U32(0x42240198) = 0;
}

static void board_setup(void) {
	q5_apb2_clock(1, 1);
	q5_pin_remap(0x300200, 1);
	q5_apb2_clock(0x5c, 1);
	q5_gpio_configure(0x40011000, &(Q5GpioConfig){0x20, 3, 0x10});
	q5_gpio_clear(0x40011000, 0x20);
	q5_gpio_configure(0x40010800, &(Q5GpioConfig){4, 3, 0x48});
	q5_gpio_configure(0x40010800, &(Q5GpioConfig){8, 3, 0x10});
	q5_gpio_set(0x40010800, 8);
	q5_gpio_configure(0x40010800, &(Q5GpioConfig){16, 3, 0x48});
	q5_gpio_configure(0x40010800, &(Q5GpioConfig){2, 3, 0x48});
	q5_gpio_configure(0x40011800, &(Q5GpioConfig){0x60, 3, 0x10});
	q5_gpio_set(0x40011800, 0x20);
	q5_gpio_set(0x40011800, 0x40);
	q5_widget_ids_init();
#ifdef OPENQ5_COLD_START
	q5_vector_base((uintptr_t)openq5_vectors, 0);
#else
	q5_vector_base(0x08000000, 0x7000);
#endif
	q5_ahb_clock(0x100, 1);
	q5_ahb_clock(0x40, 1);
	q5_spi_init();
	q5_sd_init();
	q5_nv_gpio_init();
	for (unsigned offset = 0; offset < 0x800; offset += 256)
		q5_nv_read(offset, (void *)(Q5_MIRROR + offset), 256);
	q5_config_init();
}

static void touch_range(unsigned x0, unsigned x1, unsigned y0, unsigned y1) {
	Q5_U8(Q5_UI + 0x88) = 0;
	Q5_U16(Q5_UI + 0x8a) = x0;
	Q5_U16(Q5_UI + 0x8c) = x1;
	Q5_U16(Q5_UI + 0x8e) = y0;
	Q5_U16(Q5_UI + 0x90) = y1;
}

static void display_setup(void) {
	q5_spi_read((void *)(Q5_UI + 0x218), 0x104e, 1);
	q5_gui_init();
	touch_range(3518, 389, 284, 3770);
	uint16_t panel = Q5_U16(Q5_LCD_IDENTIFIER);
	if (panel == 0x9341 || panel == 0x8552) {
		int reverse = Q5_U8(Q5_UI + 0x218) == 0xee;
		unsigned x0 = panel == 0x9341 ? 400 : 352;
		unsigned x1 = panel == 0x9341 ? 3836 : 3924;
		unsigned y0 = panel == 0x9341 ? 3805 : 3840;
		unsigned y1 = panel == 0x9341 ? 212 : 201;
		if (reverse)
			touch_range(x1, x0, y1, y0);
		else
			touch_range(x0, x1, y0, y1);
	} else if (panel == 0x8989 || panel == 0x1505) {
		if (Q5_U8(Q5_UI + 0x218) == 0xee)
			touch_range(3518, 389, 3770, 284);
		else if (panel == 0x8989)
			touch_range(389, 3518, 284, 3770);
		else
			touch_range(395, 3867, 179, 3855);
	}
	q5_screen_image();
	q5_gpio_set(0x40011400, 0x2000);
	q5_text_encoding_default();
	for (unsigned i = 0; i < 2; ++i) {
		double scaled = q5_double_multiply(q5_uint_to_double(Q5_U32(Q5_UI + 0xa8 + 4*i)), 60);
		double quotient = q5_double_divide(scaled, q5_uint_to_double(Q5_U32(Q5_UI + 0xa0 + 4*i)));
		Q5_U32(Q5_UI + 0xb8 + 4*i) = q5_double_to_uint(q5_double_add(quotient, 0.5));
	}
}

// 0x22876. The resume marker is read after the startup file and language
// settings. The selected display mode can override the first screen.
int q5_main(void) {
#ifdef OPENQ5_STOP_GUARD
	openq5_stop_init();
#endif
	board_setup();
	display_setup();
	if (Q5_U8(Q5_UI + 0x1ec) == 1) {
		Q5_U8(Q5_CONFIG + 0x75) = 1;
		Q5_F32(Q5_CONFIG + 0x60) = 5;
	}
	q5_derive_config();
	q5_load_axis_settings();
	q5_assign_adc_channels();
	q5_init_heater_channels();
#ifdef OPENQ5_CHECK_SAMPLES
	openq5_prepare_sample_limits();
#endif
	q5_systick_init(1000);
	Q5_U32(0x20000cd0) = 115200;
	q5_serial_start(Q5_CONSOLE, 115200, 1);
	q5_serial_start(Q5_TRANSFER_PORT, 115200, 1);
	q5_output("start");
	q5_printer_setup();
	q5_menu_defaults();
	q5_wifi_startup();
	q5_touch_calibrate((int16_t)Q5_U16(Q5_UI + 0x8a), (int16_t)Q5_U16(Q5_UI + 0x8c),
		(int16_t)Q5_U16(Q5_UI + 0x90), (int16_t)Q5_U16(Q5_UI + 0x8e));
	q5_load_resume_file();
	q5_language_labels();
#ifdef OPENQ5_COLD_START
	openq5_home_labels();
#ifdef OPENQ5_INSPECTION_PANEL
	openq5_inspection_labels();
#endif
#endif
	uint8_t marker = Q5_U8(Q5_MIRROR + 0x44c);
	if (marker == 0xa8 || marker == 0xa7) {
		q5_gpio_set(0x40011000, 0x20);
		Q5_U8(0x2000cba5) = 1;
		Q5_U32(0x2000cbb8) = 0;
		Q5_U16(0x2000c828) = Q5_U16(Q5_MIRROR + 0x496);
		Q5_U8(0x2000c82a) = Q5_U8(Q5_MIRROR + 0x49a);
		q5_resume_reopen(Q5_PRINT_STATE);
	} else {
		q5_menu_01();
	}
	q5_pulse_startup_pins();
	if (Q5_U8(Q5_UI + 0x1ec) == 1) {
		q5_menu_clear();
		q5_menu_30();
	}
	Q5_U8(0x2000cbad) = 0;
	Q5_U32(0x2000cbd4) = 0;
	q5_main_loop();
	return 0;
}
