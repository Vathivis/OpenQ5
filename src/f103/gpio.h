#ifndef OPENQ5_GPIO_H
#define OPENQ5_GPIO_H

#include <stdint.h>

enum { Q5_PIN_COUNT = 89 };

typedef struct {
	uint16_t pins;
	// LDRSB at 0x2a86a extends this byte before the mode bits are set.
	int8_t speed;
	uint8_t mode;
} Q5GpioConfig;

int q5_gpio_input_bit(uintptr_t port, uint16_t mask);
void q5_gpio_set(uintptr_t port, uint16_t mask);
void q5_gpio_clear(uintptr_t port, uint16_t mask);
void q5_gpio_configure(uintptr_t port, const Q5GpioConfig *config);
void q5_pin_remap(uint32_t mapping, int enable);
void q5_pin_mode(unsigned pin, unsigned mode);
void q5_pin_write(unsigned pin, unsigned value);
int q5_pin_read(unsigned pin);
void q5_output_mode(unsigned pin, unsigned mode);
void q5_write_output(unsigned pin, int value);
int q5_read_input(unsigned pin);
void q5_nv_gpio_init(void);

#endif
