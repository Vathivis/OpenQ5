#include "gpio.h"
#include "clocks.h"
#include "registers.h"

// Q5 pin number to GPIO port and bit. Port A starts at zero.
// PB10 and PB11 have two logical numbers. Pin 32 is the PA11 probe.
enum { A = 0, B = 16, C = 32, D = 48, E = 64, F = 80, G = 96 };
static const uint8_t pins[] = {
	A+10, A+9, D+10, D+11, D+12, D+13, D+14, D+15, C+6, C+7,
	C+8, C+9, E+0, E+1, C+10, C+11, D+5, D+6, D+8, D+9,
	B+7, B+6, A+8, A+15, C+12, D+2, D+3, D+4, D+7, B+3,
	B+4, A+12, A+11, B+5, B+8, B+9, B+12, E+15, E+14, E+13,
	E+12, E+11, E+10, E+9, E+8, E+7, B+2, E+6, E+5, E+4,
	E+3, E+2, A+7, A+6, C+0, C+1, C+2, C+3, A+0, A+1,
	A+2, A+3, C+4, C+5, B+0, B+1, A+4, A+5, D+0, D+1,
	B+11, B+10, B+14, B+15, B+13, F+6, F+8, F+9, F+11, G+8,
	G+10, G+13, G+14, G+15, F+7, G+9, F+10, B+10, B+11
};
_Static_assert(sizeof(pins) == Q5_PIN_COUNT, "F103 logical pin count");

static uintptr_t port_for(unsigned pin) {
	return 0x40010800u + (pins[pin] / 16u) * 0x400u;
}

static uint16_t bit_for(unsigned pin) {
	return 1u << (pins[pin] % 16);
}

int q5_gpio_input_bit(uintptr_t port, uint16_t mask) {
	return (Q5_U32(port + 8) & mask) != 0;
}

void q5_gpio_set(uintptr_t port, uint16_t mask) {
	Q5_U32(port + 0x10) = mask;
}

void q5_gpio_clear(uintptr_t port, uint16_t mask) {
	Q5_U32(port + 0x14) = mask;
}

// Adapt one half of a GPIO bank at a time. Pull direction is selected
// before the new mode is written to the control register.
void q5_gpio_configure(uintptr_t port, const Q5GpioConfig *config) {
	uint32_t nibble = config->mode & 15;
	if (config->mode & 0x10)
		nibble |= config->speed;
	for (unsigned half = 0; half < 2; ++half) {
		if (!(config->pins & (0xffu << (8 * half))))
			continue;
		uintptr_t control = port + 4 * half;
		uint32_t state = Q5_U32(control);
		for (unsigned i = 0; i < 8; ++i) {
			uint16_t pin = 1u << (8 * half + i);
			if (!(pin & config->pins))
				continue;
			state = (state & ~(15u << (4 * i))) | (nibble << (4 * i));
			if (config->mode == 0x28)
				q5_gpio_clear(port, pin);
			if (config->mode == 0x48)
				q5_gpio_set(port, pin);
		}
		Q5_U32(control) = state;
	}
}

// 0x2ab30. The top bit selects the second mapping register. Bits 20
// and 21 distinguish the two-bit fields and the debug port selection.
void q5_pin_remap(uint32_t mapping, int enable) {
	uintptr_t reg = (mapping & 0x80000000u) ? 0x4001001c : 0x40010004;
	uint32_t value = Q5_U32(reg);
	unsigned shift = ((mapping >> 21) & 15) * 16;
	uint32_t mask = shift < 32 ? (mapping & 0xffffu) << shift : 0;
	if ((mapping & 0x300000) == 0x300000) {
		Q5_U32(0x40010004) &= ~0x0f000000u;
		value &= ~0x0f000000u;
	} else {
		uint32_t clear = mapping & 0x100000 ? 3u << ((mapping >> 16) & 15) : mask;
		value = (value & ~clear) | 0x0f000000u;
	}
	Q5_U32(reg) = enable ? value | mask : value;
}

void q5_pin_mode(unsigned pin, unsigned mode) {
	static const uint8_t modes[] = {4, 0x10, 0x48, 0x28, 0x18, 0x1c, 0};
	if (pin >= sizeof(pins) || mode >= sizeof(modes))
		return;
	q5_apb2_clock(4u << (pins[pin] / 16), 1);
	Q5GpioConfig config = { bit_for(pin), 3, modes[mode] };
	q5_gpio_configure(port_for(pin), &config);
}

void q5_pin_write(unsigned pin, unsigned value) {
	if (pin >= sizeof(pins))
		return;
	if (value == 1)
		q5_gpio_set(port_for(pin), bit_for(pin));
	else
		q5_gpio_clear(port_for(pin), bit_for(pin));
}

int q5_pin_read(unsigned pin) {
	return pin < sizeof(pins) && q5_gpio_input_bit(port_for(pin), bit_for(pin));
}

// The output library uses a second set of entry points and the same pin table.
void q5_output_mode(unsigned pin, unsigned mode) {
	q5_pin_mode(pin, mode);
}

void q5_write_output(unsigned pin, int value) {
	q5_pin_write(pin, value);
}

int q5_read_input(unsigned pin) {
	return q5_pin_read(pin);
}

void q5_nv_gpio_init(void) {
	const Q5GpioConfig config = { 0xc0, 3, 0x10 };
	q5_apb2_clock(8, 1);
	q5_gpio_configure(0x40010c00, &config);
	q5_gpio_set(0x40010c00, 0xc0);
}
