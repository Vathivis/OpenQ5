#ifndef OPENQ5_REGISTERS_H
#define OPENQ5_REGISTERS_H

#include <stdint.h>

// Access width and order matter for peripheral registers and shared state.
#define Q5_U8(a)  (*(volatile uint8_t *)(uintptr_t)(a))
#define Q5_U16(a) (*(volatile uint16_t *)(uintptr_t)(a))
#define Q5_U32(a) (*(volatile uint32_t *)(uintptr_t)(a))
#define Q5_I32(a) (*(volatile int32_t *)(uintptr_t)(a))
#define Q5_F32(a) (*(volatile float *)(uintptr_t)(a))

#endif
