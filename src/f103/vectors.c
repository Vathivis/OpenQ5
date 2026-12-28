#include "boundaries.h"
#include "default_irq.h"
#include "interrupts.h"
#include "platform.h"
#include "sd_card.h"
#include "serial.h"
#include "timers.h"
#include "transfer_poll.h"

// The emulator enters through this vector with no argument in R0.
// A null initializer selects the globals defined in initial_state.h.
_Noreturn void openq5_entry(void);
_Noreturn void openq5_entry(void) {
	q5_reset_handler(0);
}

// Keep the isolated comparisons at the first missing call. Only the
// connected emulator fixture supplies a response and requests continuation.
int openq5_resume(OpenQ5Boundary site, void *state) {
	(void)site;
	(void)state;
	return 0;
}

// Test link only. The handler addresses belong to the independently linked
// application. Reserved slots have the implicit zero initializer.
_Alignas(512) const uintptr_t openq5_vectors[76] = {
	[0] = 0x2000f690,
	[1] = (uintptr_t)openq5_entry,
	[2] = (uintptr_t)q5_nmi_irq,
	[3] = (uintptr_t)q5_hard_fault_irq,
	[4] = (uintptr_t)q5_memory_fault_irq,
	[5] = (uintptr_t)q5_bus_fault_irq,
	[6] = (uintptr_t)q5_usage_fault_irq,
	[11] = (uintptr_t)q5_svc_irq,
	[12] = (uintptr_t)q5_debug_monitor_irq,
	[14] = (uintptr_t)q5_pendsv_irq,
	[15] = (uintptr_t)q5_systick_irq,
	[16] = (uintptr_t)q5_wwdg_irq,
	[17] = (uintptr_t)q5_pvd_irq,
	[18] = (uintptr_t)q5_tamper_irq,
	[19] = (uintptr_t)q5_rtc_irq,
	[20] = (uintptr_t)q5_flash_irq,
	[21] = (uintptr_t)q5_rcc_irq,
	[22] = (uintptr_t)q5_exti0_irq,
	[23] = (uintptr_t)q5_exti1_irq,
	[24] = (uintptr_t)q5_exti2_irq,
	[25] = (uintptr_t)q5_exti3_irq,
	[26] = (uintptr_t)q5_exti4_irq,
	[27] = (uintptr_t)q5_dma1_channel1_irq,
	[28] = (uintptr_t)q5_dma1_channel2_irq,
	[29] = (uintptr_t)q5_dma1_channel3_irq,
	[30] = (uintptr_t)q5_dma1_channel4_irq,
	[31] = (uintptr_t)q5_transfer_dma_irq,
	[32] = (uintptr_t)q5_dma1_channel6_irq,
	[33] = (uintptr_t)q5_dma1_channel7_irq,
	[34] = (uintptr_t)q5_adc1_2_irq,
	[35] = (uintptr_t)q5_usb_hp_can1_tx_irq,
	[36] = (uintptr_t)q5_usb_lp_can1_rx0_irq,
	[37] = (uintptr_t)q5_can1_rx1_irq,
	[38] = (uintptr_t)q5_can1_sce_irq,
	[39] = (uintptr_t)q5_exti9_5_irq,
	[40] = (uintptr_t)q5_tim1_brk_irq,
	[41] = (uintptr_t)q5_tim1_up_irq,
	[42] = (uintptr_t)q5_tim1_trg_com_irq,
	[43] = (uintptr_t)q5_tim1_cc_irq,
	[44] = (uintptr_t)q5_tim2_irq,
	[45] = (uintptr_t)q5_tim3_irq,
	[46] = (uintptr_t)q5_tim4_irq,
	[47] = (uintptr_t)q5_i2c1_ev_irq,
	[48] = (uintptr_t)q5_i2c1_er_irq,
	[49] = (uintptr_t)q5_i2c2_ev_irq,
	[50] = (uintptr_t)q5_i2c2_er_irq,
	[51] = (uintptr_t)q5_spi1_irq,
	[52] = (uintptr_t)q5_spi2_irq,
	[53] = (uintptr_t)q5_usart1_irq,
	[54] = (uintptr_t)q5_usart2_irq,
	[55] = (uintptr_t)q5_usart3_irq,
	[56] = (uintptr_t)q5_exti15_10_irq,
	[57] = (uintptr_t)q5_rtc_alarm_irq,
	[58] = (uintptr_t)q5_usbwakeup_irq,
	[59] = (uintptr_t)q5_tim8_brk_irq,
	[60] = (uintptr_t)q5_tim8_up_irq,
	[61] = (uintptr_t)q5_tim8_trg_com_irq,
	[62] = (uintptr_t)q5_tim8_cc_irq,
	[63] = (uintptr_t)q5_adc3_irq,
	[64] = (uintptr_t)q5_fsmc_irq,
	[65] = (uintptr_t)q5_sdio_irq,
	[66] = (uintptr_t)q5_tim5_irq,
	[67] = (uintptr_t)q5_spi3_irq,
	[68] = (uintptr_t)q5_uart4_irq,
	[69] = (uintptr_t)q5_uart5_irq,
	[70] = (uintptr_t)q5_tim6_irq,
	[71] = (uintptr_t)q5_tim7_irq,
	[72] = (uintptr_t)q5_dma2_channel1_irq,
	[73] = (uintptr_t)q5_dma2_channel2_irq,
	[74] = (uintptr_t)q5_dma2_channel3_irq,
	[75] = (uintptr_t)q5_dma2_channel4_5_irq,
};
