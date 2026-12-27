#include "default_irq.h"

// Each vector has a separate entry in the application. Returning handlers
// do not clear a flag. The other entries branch to themselves indefinitely.
static inline _Noreturn void stop(void) {
	for (;;) {}
}

void q5_nmi_irq(void) { }
void q5_hard_fault_irq(void) { }
_Noreturn void q5_memory_fault_irq(void) { stop(); }
_Noreturn void q5_bus_fault_irq(void) { stop(); }
_Noreturn void q5_usage_fault_irq(void) { stop(); }
void q5_svc_irq(void) { }
void q5_debug_monitor_irq(void) { }
void q5_pendsv_irq(void) { }
_Noreturn void q5_wwdg_irq(void) { stop(); }
_Noreturn void q5_pvd_irq(void) { stop(); }
_Noreturn void q5_tamper_irq(void) { stop(); }
_Noreturn void q5_rtc_irq(void) { stop(); }
_Noreturn void q5_flash_irq(void) { stop(); }
_Noreturn void q5_rcc_irq(void) { stop(); }
_Noreturn void q5_dma1_channel1_irq(void) { stop(); }
_Noreturn void q5_dma1_channel2_irq(void) { stop(); }
_Noreturn void q5_dma1_channel3_irq(void) { stop(); }
_Noreturn void q5_dma1_channel4_irq(void) { stop(); }
_Noreturn void q5_dma1_channel6_irq(void) { stop(); }
_Noreturn void q5_dma1_channel7_irq(void) { stop(); }
_Noreturn void q5_adc1_2_irq(void) { stop(); }
_Noreturn void q5_usb_hp_can1_tx_irq(void) { stop(); }
_Noreturn void q5_usb_lp_can1_rx0_irq(void) { stop(); }
_Noreturn void q5_can1_rx1_irq(void) { stop(); }
_Noreturn void q5_can1_sce_irq(void) { stop(); }
_Noreturn void q5_tim1_brk_irq(void) { stop(); }
_Noreturn void q5_tim1_up_irq(void) { stop(); }
_Noreturn void q5_tim1_trg_com_irq(void) { stop(); }
_Noreturn void q5_tim1_cc_irq(void) { stop(); }
_Noreturn void q5_i2c1_ev_irq(void) { stop(); }
_Noreturn void q5_i2c1_er_irq(void) { stop(); }
_Noreturn void q5_i2c2_ev_irq(void) { stop(); }
_Noreturn void q5_i2c2_er_irq(void) { stop(); }
_Noreturn void q5_spi1_irq(void) { stop(); }
_Noreturn void q5_spi2_irq(void) { stop(); }
_Noreturn void q5_usart2_irq(void) { stop(); }
_Noreturn void q5_rtc_alarm_irq(void) { stop(); }
_Noreturn void q5_usbwakeup_irq(void) { stop(); }
_Noreturn void q5_tim8_brk_irq(void) { stop(); }
_Noreturn void q5_tim8_up_irq(void) { stop(); }
_Noreturn void q5_tim8_trg_com_irq(void) { stop(); }
_Noreturn void q5_tim8_cc_irq(void) { stop(); }
_Noreturn void q5_adc3_irq(void) { stop(); }
_Noreturn void q5_fsmc_irq(void) { stop(); }
_Noreturn void q5_spi3_irq(void) { stop(); }
_Noreturn void q5_uart4_irq(void) { stop(); }
_Noreturn void q5_uart5_irq(void) { stop(); }
_Noreturn void q5_dma2_channel1_irq(void) { stop(); }
_Noreturn void q5_dma2_channel2_irq(void) { stop(); }
_Noreturn void q5_dma2_channel3_irq(void) { stop(); }
_Noreturn void q5_dma2_channel4_5_irq(void) { stop(); }
