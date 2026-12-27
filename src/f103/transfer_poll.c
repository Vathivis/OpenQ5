#include "transfer_poll.h"
#include "clocks.h"
#include "display_navigation.h"
#include "display_pointer.h"
#include "dma.h"
#include "gpio.h"
#include "interrupts.h"
#include "runtime.h"
#include "sd_browser_page_io.h"
#include "sd_remove.h"
#include "sd_reopen_io.h"
#include "spi.h"
#include "timers.h"
#include "transfer_receive.h"
#include "transfer_serial.h"

enum {
	GPIO_C = 0x40011000, PAUSE_PIN = 1u << 7,
	USART1 = 0x40013800, RX_BUFFER = 0x2000a644,
	CHANNEL = Q5_DMA1 + 0x58, HALF = 1u << 18, COMPLETE = 1u << 17,
	SLOTS = 16, BLOCK = 1024, STORAGE = 0x200028b8
};

#define SLOT(i) Q5_U32(Q5_TRANSFER_BASE + 0x380 + 4*(i))
#define FILLED(i) Q5_U8(Q5_TRANSFER_BASE + 0x3c4 + (i))
#define READER Q5_U8(Q5_TRANSFER_BASE + 0x3d4)
#define WRITER Q5_U8(Q5_TRANSFER_BASE + 0x3d5)
#define DMA_PHASE Q5_U8(Q5_TRANSFER_BASE + 0xb0d)
#define LAST_BLOCK Q5_U32(Q5_TRANSFER_BASE + 0xb24)
#define CURRENT_TICK Q5_U32(Q5_TRANSFER_BASE + 0xb28)

// 0x42d8a. The controller selection bit is included in the write.
void q5_dma_clear(uint32_t mask) {
	uintptr_t base = (mask & (1u << 28)) ? Q5_DMA2 : Q5_DMA1;
	Q5_U32(base + 4) = mask;
}

static void allow_input(void) {
	if (Q5_UPLOAD_FAILURE != 1)
		q5_gpio_clear(GPIO_C, PAUSE_PIN);
}

// A full queue leaves the completed DMA block in place. The poll loop
// tries again after releasing a slot. Only that retry restores phase 1.
static void stage_block(int interrupt) {
	unsigned index = WRITER;
	if (FILLED(index)) {
		q5_gpio_set(GPIO_C, PAUSE_PIN);
		if (interrupt)
			DMA_PHASE = 2;
		return;
	}

	q5_copy_bytes((void *)SLOT(index), (const void *)RX_BUFFER, BLOCK);
	FILLED(index) = 1;
	WRITER = (index + 1) % SLOTS;
	if (!interrupt)
		DMA_PHASE = 1;

	Q5_U32(CHANNEL) &= ~1u;
	Q5_U32(CHANNEL + 12) = RX_BUFFER;
	Q5_U32(CHANNEL + 4) = 0;
	Q5_U32(CHANNEL + 4) = BLOCK;
	Q5_U32(Q5_DMA1 + 4) = 0xf0000;
	Q5_U32(CHANNEL) |= 1;
	allow_input();
}

// 0x2c668. DMA1 channel 5, vector slot 31.
void q5_transfer_dma_irq(void) {
	if (q5_dma_flag(HALF)) {
		q5_dma_clear(HALF);
		q5_gpio_set(GPIO_C, PAUSE_PIN);
	}
	if (q5_dma_flag(COMPLETE)) {
		q5_dma_clear(COMPLETE);
		if (!DMA_PHASE)
			DMA_PHASE = 1;
		stage_block(1);
	}
}

static void wait_ticks(unsigned count) {
	uint32_t start = q5_tick_count(), now = start;
	while (q5_tick_difference(now, start) < count)
		now = q5_tick_count();
}

static void start_dma(void) {
	// SPI2 and USART1 share the channel and the 16 KiB staging area.
	q5_spi_dma_mode(0);
	q5_serial_stop(Q5_TRANSFER_PORT);
	q5_serial_start(Q5_TRANSFER_PORT, 1958400, 0);
	wait_ticks(10);
	q5_usart1_flush();
	q5_usart1_reset();
	q5_ahb_clock(1, 1);
	q5_priority_group(0x700);
	const uint8_t irq[] = {15, 0, 0, 1};
	q5_nvic_init(irq);
	q5_dma_reset(CHANNEL);
	const Q5DmaConfig config = {
		.peripheral = USART1 + 4, .memory = RX_BUFFER, .count = BLOCK,
		.memory_increment = 0x80, .priority = 0x3000
	};
	q5_dma_configure(CHANNEL, &config);
	q5_dma_interrupts(CHANNEL, 6, 1);
	q5_dma_enable(CHANNEL, 1);
	q5_uart_dma_enable(USART1, 0x40, 1);
	for (unsigned i = 0; i < SLOTS; ++i) {
		SLOT(i) = STORAGE + i * BLOCK;
		FILLED(i) = 0;
	}
	q5_clear_backward((void *)SLOT(0), SLOTS * BLOCK);
	READER = 0;
	WRITER = 0;
	wait_ticks(10);
	LAST_BLOCK = 0;
}

static void finish_dma(void) {
	if (Q5_TRANSFER_STATE == 16)
		Q5_TRANSFER_STATE = 14;
	q5_timer_interrupt_enable(0x40000000, 1, 1);
	q5_timer_interrupt_enable(0x40000800, 1, 1);
	q5_timer_interrupt_enable(0x40000c00, 1, 1);
	q5_file_close(Q5_UPLOAD_FILE);
	if (Q5_UPLOAD_RESULT != 3) {
		Q5_UPLOAD_FAILURE = 1;
		Q5_UPLOAD_FAILED_AT = q5_tick_count();
		q5_fat_unlink((const char *)Q5_UPLOAD_PATH);
	}
	wait_ticks(200);
	q5_gpio_set(GPIO_C, PAUSE_PIN);
	q5_dma_reset(CHANNEL);
	q5_dma_interrupts(CHANNEL, 6, 0);
	q5_uart_dma_enable(USART1, 0x40, 0);
	q5_spi_dma_mode(1);
	q5_serial_stop(Q5_TRANSFER_PORT);
	q5_serial_start(Q5_TRANSFER_PORT, 115200, 1);
	allow_input();
	q5_menu_clear();
	q5_dialog_screen(5);
}

static void poll_dma(uint8_t *packet) {
	unsigned index = READER;
	int consumed = FILLED(index) == 1;
	if (consumed) {
		q5_copy_bytes(packet, (const void *)SLOT(index), BLOCK);
		FILLED(index) = 0;
		READER = (index + 1) % SLOTS;
		q5_transfer_receive(packet, BLOCK);
		if (Q5_TRANSFER_STATE == 14)
			finish_dma();
	}
	if (DMA_PHASE == 2)
		stage_block(0);
	if (consumed) {
		LAST_BLOCK = q5_tick_count();
	} else {
		uint32_t now = q5_tick_count(), last = LAST_BLOCK;
		CURRENT_TICK = now;
		if (last && q5_tick_difference(now, last) > 4500) {
			Q5_TRANSFER_STATE = 14;
			Q5_UPLOAD_RESULT = 2;
			finish_dma();
		}
	}
}

// 0x2c1e8. A single call services the UI until the upload leaves state 16.
void q5_transfer_poll(void) {
	uint8_t packet[BLOCK];
	do {
		if (Q5_TRANSFER_STATE == 16) {
			poll_dma(packet);
		} else {
			unsigned n = q5_usart1_read(packet, BLOCK);
			if ((int)n > 0) {
				q5_transfer_receive(packet, n);
				if (Q5_TRANSFER_STATE == 16)
					start_dma();
				allow_input();
			}
		}
		if (Q5_UPLOAD_FAILURE == 1) {
			Q5_UPLOAD_CHECKED_AT = q5_tick_count();
			if (q5_tick_difference(Q5_UPLOAD_CHECKED_AT, Q5_UPLOAD_FAILED_AT) > 10500) {
				Q5_UPLOAD_FAILURE = 0;
				q5_gpio_clear(GPIO_C, PAUSE_PIN);
			}
		}
		q5_touch_map();
		q5_gui_pump();
		q5_watchdog_reload();
	} while (Q5_TRANSFER_STATE == 16);
}
