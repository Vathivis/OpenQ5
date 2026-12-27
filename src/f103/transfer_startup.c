#include "transfer_startup.h"
#include "transfer_update.h"
#include "transfer_status.h"
#include "sd_open.h"
#include "sd_stream.h"
#include "sd_remove.h"
#include "sd_rename.h"
#include "clocks.h"
#include "gpio.h"
#include "interrupts.h"
#include "display_navigation.h"
#include "display_dialog.h"

enum { GPIO_A = 0x40010800, GPIO_C = 0x40011000, RESET = 0x20, SELECT = 0x100, READY = 0x80 };

static const char *const paths[] = {"1:/MksWifi.bin", "1:/MksWifi_Web.bin", "1:/MksWifi_WebView.bin"};

static void configure(uintptr_t port, uint16_t pins, uint8_t mode) {
	Q5GpioConfig config = {pins, 3, mode};
	q5_gpio_configure(port, &config);
}

static void wait_ticks(uint32_t start, uint32_t duration) {
	uint32_t now = start;
	while (q5_tick_difference(now, start) < duration)
		now = q5_tick_count();
}

static void reset_module(int transfer) {
	configure(GPIO_A, SELECT, 0x10);
	uint32_t start = q5_tick_count();
	q5_gpio_clear(GPIO_A, RESET);
	if (transfer) {
		q5_gpio_clear(GPIO_A, SELECT);
	} else {
		q5_gpio_set(GPIO_A, SELECT);
		configure(GPIO_A, SELECT, 4);
	}
	wait_ticks(start, 500);
	q5_gpio_set(GPIO_A, RESET);
}

// 0x4e584. The previous status survives an unsuccessful open or empty file.
int q5_wifi_update(unsigned image) {
	Q5WifiUpdate *job = Q5_WIFI_UPDATE;
	job->limit = 9;
	reset_module(1);
	if (image > 2)
		return -1;
	if (!q5_file_open(&job->file, paths[image], Q5_FILE_READ)) {
		job->size = job->file.size;
		if (job->size) {
			q5_file_seek(&job->file, 0);
			job->offset = image == 2 ? 0x100000 : 0;
			job->attempts = 0;
			job->state = Q5_WIFI_CONNECT;
		} else {
			q5_file_close(&job->file);
		}
	}
	while (job->state) {
		q5_wifi_update_step();
		q5_watchdog_reload();
	}
	reset_module(0);
	return job->error ? -1 : 0;
}

// 0x2c730. Only the first file that opens is considered at startup.
void q5_wifi_startup(void) {
	Q5_U8(Q5_TRANSFER_BASE + 0xb0d) = 0;
	q5_apb2_clock(0x14, 1);
	configure(GPIO_C, READY, 0x10);
	q5_gpio_set(GPIO_C, READY);
	configure(GPIO_A, SELECT, 4);
	configure(GPIO_A, RESET, 0x10);
	q5_gpio_set(GPIO_A, RESET);
	Q5_TRANSFER_STATE = 0;
	q5_gpio_set(GPIO_C, READY);
	uint32_t start = q5_tick_count();
	q5_gpio_clear(GPIO_A, RESET);
	wait_ticks(start, 500);
	q5_gpio_set(GPIO_A, RESET);

	for (unsigned image = 0; image < 3; ++image) {
		Q5File *file = &Q5_WIFI_UPDATE->file;
		if (q5_file_open(file, paths[image], Q5_FILE_READ))
			continue;
		q5_file_close(file);
		wait_ticks(q5_tick_count(), 2000);
		if (q5_usart1_available() < 20)
			return;
		q5_menu_clear();
		q5_dialog_screen(image == 2 ? 4 : 3);
		if (q5_wifi_update(image) >= 0) {
			const char *current = image == 2 ? "1:/MKS_WEB_CONTROL_CUR" : "1:/MKS_WIFI_CUR";
			q5_fat_unlink(current);
			q5_fat_rename(paths[image], current + 2);
		}
		q5_menu_back();
		return;
	}
}
