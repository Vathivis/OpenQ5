# Q5 CPU and timer clocks

**The native OpenQ5 controller uses an 8 MHz CPU clock.** The reconstructed stock Q5 startup normally selects 72 MHz. The internal oscillator and CPU frequency limit are specified in the [STM32F103xE datasheet](https://www.st.com/resource/en/datasheet/cd00191185.pdf#page=1). All rates here are nominal.

## What runs today

[Native startup](../firmware/f103/main.c) calls the [diagnostic clock setup](../diagnostic/f103/board.c). It selects the internal high-speed oscillator (HSI), waits for the switch, turns off the external oscillator (HSE) and multiplier (PLL), and clears the clock configuration register. This keeps the application independent of the external crystal during bring-up. The [USB1 monitor](../diagnostic/f103/usb/port.c) calls the same routine on entry.

[Stock startup](../src/f103/platform.c) first enables HSI, then tries HSE. If HSE is ready it sets the flash latency, divides the APB1 clock by two, multiplies the external 8 MHz input by nine and selects the PLL. Otherwise it keeps HSI. The [clock calculation](../src/f103/clocks.c) and [startup tests](../reconstruction/platform_test.py) cover these two outcomes. The table uses the normal case with HSE ready.

| Rate or setting | Native DEV-12 through DEV-14 | Stock Q5 2.5 reconstruction |
| --- | --- | --- |
| CPU and AHB | 8 MHz | 72 MHz |
| APB1 and APB2 | 8 MHz and 8 MHz | 36 MHz and 72 MHz |
| SysTick | 1 MHz counter, read by software | 72 MHz counter, reload 71,999 for a 1 kHz interrupt |
| TIM2 | 1 MHz counter for timed simulations | 10 kHz initial counter, 2 kHz initial update |
| ADC1 during sampling | 4 MHz | 12 MHz |

The [native timer](../firmware/f103/timing.c) divides 8 MHz by eight. The [stock timer](../src/f103/timer_setup.c) divides a 72 MHz timer input by 7,200 and starts with five counts per update. The two programs also use different [SysTick settings](../src/f103/application.c) and [ADC settings](../src/f103/thermal_adc.c). The clock relationships are in [ST RM0008](https://www.st.com/resource/en/reference_manual/rm0008-.pdf#page=93) and the [device clock diagram](https://www.st.com/resource/en/datasheet/cd00191185.pdf#page=13).

The 8 MHz CPU has 8,000 clock cycles per millisecond. A 72 MHz CPU has 72,000. The difference matters for computation, display work and interrupts. It does not scale a programmed feed rate by nine. The [homing test](../firmware/f103/bench.c) uses SysTick for its intervals. TIM2 runs a separate simulation with the physical outputs disabled.

## What a speed change would affect

Raising the CPU clock alone would break timekeeping. For example, on the 72 MHz clock tree the current SysTick source and TIM2 divider would each give 9 MHz. Those are hypothetical rates. The stock program sets different divisors. Both the bench and timed tests currently reject a different clock configuration.

A future change must account for flash wait states, oscillator failures, elapsed time and wraparound, sensor sample intervals, watchdog deadlines, pulse widths, display and EEPROM delays, touch SPI and SD startup. The SD clock divider of 38 gives 200 kHz from 8 MHz. The same divider would give 1.8 MHz from 72 MHz, above the card identification limit. See [ST's SDIO clock register](https://www.st.com/resource/en/reference_manual/rm0008-stm32f103xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=608).

USART3 connects to the USB serial adapter. The application uses divisor 69 for the 115,200 baud setting at 8 MHz. Changing APB1 requires a new divisor. A future application must also return to the existing monitor and preserve its own clock and serial settings on the next boot.

## Evidence

The [DEV-12 hardware run](F103-full-home.md#dev-12-hardware-result) passed the bench check, which requires a zero clock configuration register and SysTick settings for the 1 MHz count. USB status checks on the idle Q5 returned `HSI 8MHZ  00000000` on DEV-12 B at sequence 14 and DEV-14 A at sequence 15. This identifies the clock source and divider settings. It does not measure frequency error.

The [DEV-14 measurements on the Q5](F103-timing.md#dev-14-timer-measurements-on-the-q5) cover 5,092 timed events with the outputs locked. The maximum handler time was 82 µs. The longest interval between sensor samples was 109,835 µs.

The [offline test](../reconstruction/clock_profile_test.py) boots both slots for each revision. It reads clock registers and the application report, starts and cancels a virtual timing run, checks a simulated SD read and returns to the application through the USB monitor. The six cases check that flash stays unchanged and the output locks stay active.

```powershell
uv run --offline --python 3.15t reconstruction/clock_profile_test.py
```
