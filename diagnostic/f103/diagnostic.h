#ifndef OPENQ5_DIAGNOSTIC_H
#define OPENQ5_DIAGNOSTIC_H

#include <stdint.h>

#define REG32(address) (*(volatile uint32_t *)(uintptr_t)(address))
#define REG16(address) (*(volatile uint16_t *)(uintptr_t)(address))
#define BIT(index) (1u << (index))
#define RCC 0x40021000u
#define AHB REG32(RCC + 0x14)
#define APB2 REG32(RCC + 0x18)
#define APB1 REG32(RCC + 0x1c)
#define GPIOA 0x40010800u
#define GPIOB 0x40010c00u
#define GPIOC 0x40011000u
#define GPIOD 0x40011400u
#define GPIOE 0x40011800u
#define BSRR(port) REG32((port) + 0x10)

static inline void pin_mode(uint32_t port, unsigned pin, unsigned mode) {
	uint32_t control = port + (pin >= 8 ? 4u : 0u);
	unsigned shift = (pin & 7) * 4;
	REG32(control) = (REG32(control) & ~(15u << shift)) | (mode << shift);
}

int diag_inhibit(void);
void diag_release_io(void);
_Noreturn void diag_fault(void);
_Noreturn void diag_main(void);

typedef struct {
	char tool[32], bed[32], touch[32];
} DiagReadings;

void diag_delay_us(uint32_t microseconds);
void diag_sensors_start(void);
void diag_temperatures(DiagReadings *readings);
void diag_touch(DiagReadings *readings);
const char *diag_panel_start(void);
int diag_panel_present(void);
void diag_panel_update(const DiagReadings *readings, const char *card);
const char *diag_sd_read(void);

#endif
