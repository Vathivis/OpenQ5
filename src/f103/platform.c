#include "platform.h"
#include "registers.h"
#include "scatter.h"
#include "services.h"
#include "termination.h"

#define RCC_CR Q5_U32(0x40021000)
#define RCC_CFGR Q5_U32(0x40021004)
#define RCC_CIR Q5_U32(0x40021008)
#define FLASH_ACR Q5_U32(0x40022000)
#define SCB_VTOR Q5_U32(0xe000ed08)

// 0x72bbc. The reset path starts on the internal oscillator. On timeout it
// retains that source. The PLL and clock switch waits have no timeout.
void q5_clock_startup(void) {
	RCC_CR |= 1;
	RCC_CFGR &= 0xf8ff0000;
	RCC_CR &= 0xfef6ffff;
	RCC_CR &= ~0x40000u;
	RCC_CFGR &= ~0x7f0000u;
	RCC_CIR = 0x9f0000;
	RCC_CR |= 0x10000;
	for (unsigned i = 0; i < 0x500; ++i) {
		if (RCC_CR & 0x20000)
			break;
	}
	if (RCC_CR & 0x20000) {
		FLASH_ACR |= 0x10;
		FLASH_ACR &= ~3u;
		FLASH_ACR |= 2;
		// Two unmodified writes precede the APB1 prescaler change.
		RCC_CFGR = RCC_CFGR;
		RCC_CFGR = RCC_CFGR;
		RCC_CFGR |= 0x400;
		RCC_CFGR &= ~0x3f0000u;
		RCC_CFGR |= 0x1d0000;
		RCC_CR |= 0x1000000;
		while (!(RCC_CR & 0x2000000)) {}
		RCC_CFGR &= ~3u;
		RCC_CFGR |= 2;
		while ((RCC_CFGR & 12) != 8) {}
	}
#if defined(OPENQ5_COLD_START) || defined(OPENQ5_SIMULATED_BOARD)
	SCB_VTOR = (uintptr_t)openq5_vectors;
#else
	SCB_VTOR = 0x08000000;
#endif
}

// 0x73052
int q5_runtime_required(void) {
	return 1;
}

// 0x73038. The original does not expect the application to return.
_Noreturn void q5_application_start(const uint8_t *initial_data) {
	if (q5_runtime_required())
		q5_load_runtime(initial_data);
	q5_application_exit(q5_main());
}

// 0x730e0. A null argument selects the C globals at reset.
_Noreturn void q5_reset_handler(const uint8_t *initial_data) {
	q5_clock_startup();
	q5_application_start(initial_data);
}
