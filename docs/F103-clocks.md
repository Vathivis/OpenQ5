# Q5 CPU and timer clocks

**OpenQ5 starts at 8 MHz. DEV-23 and DEV-24 select [72 MHz](#dev-23-at-72-mhz) during fast bench tests. DEV-18 through DEV-22 use [64 MHz](#dev-18-fast-clock) for those tests.** The reconstructed stock Q5 startup normally selects 72 MHz. The internal oscillator and CPU frequency limit are specified in the [STM32F103xE datasheet](https://www.st.com/resource/en/datasheet/cd00191185.pdf#page=1). All rates here are nominal.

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

## DEV-18 fast clock

The [bench clock](../firmware/f103/bench_clock.c) changes only during a locked watchdog test or an approved motion test. The idle application, USB updater, SD check and touch prompt still use 8 MHz. The controller starts the independent watchdog with outputs locked. It waits for the last serial byte to finish. It then disables SDIO and ADC1, sets two flash wait states and enables prefetch. It keeps the display controller clock enabled. The [RCC registers](https://www.st.com/resource/en/reference_manual/cd00171190.pdf#page=111) select HSI divided by two and multiplied by 16.

| Clock | Idle | Fast test |
| --- | ---: | ---: |
| CPU and AHB | 8 MHz | 64 MHz |
| APB1 for USART3 and SPI2 | 8 MHz | 8 MHz |
| APB2 | 8 MHz | 64 MHz |
| ADC1 | 4 MHz | 10.67 MHz |
| SysTick counter | 1 MHz | 8 MHz |

The [clock tree](https://www.st.com/resource/en/reference_manual/rm0008-.pdf#page=93) gives these nominal rates. The firmware checks the configuration registers. It counts eight timer ticks per microsecond and keeps the fractional remainder between polls. The 24-bit counter wraps every 2.097152 seconds. The tests exercise that wrap while the watchdog runs.

The controller recalibrates ADC1 and selects 55.5 sample cycles on each thermistor. Each reading needs 12.5 more cycles for conversion. At 10.67 MHz the 16 fresh pairs need about 204 µs for conversion alone. See the [STM32F103 ADC specifications](https://www.st.com/resource/en/datasheet/cd00191185.pdf#page=106). The controller times the full scan, including the panel check. DEV-18 and DEV-19 stop above 525 µs. [DEV-20](F103-bed-grid.md#dev-20-timing-and-homing) records a warning above 525 µs and stops above 1,250 µs. A bench request first checks 160 windows with the outputs off. Motion also requires a fresh USB heartbeat after the clock change.

The [reference driver](../firmware/f103/reference.c) limits the rate to one rising step group per 625 µs at 80 steps/mm. DEV-18 and DEV-19 also limit the homing delay to one scheduled interval or 1,000 µs, whichever is shorter. DEV-20 measures the next interval from the step output timestamp and allows up to 2,500 µs of delay. A late step cannot shorten the next ramp or slow approach interval.

The independent watchdog still uses a divider of 16 and 3,600 counts. Its 30–60 kHz clock gives a nominal timeout range of 0.96–1.92 s. See the [STM32F103xE datasheet, table 26](https://www.st.com/resource/en/datasheet/stm32f103ze.pdf#page=63). Only verified progress can refresh the watchdog during motion. The controller locks the outputs at the end of the test. The watchdog resets it before the normal command loop can run again.

On the Q5, [DEV-18 in slot B](F103-bed-grid.md#dev-18-on-the-q5) completed both locked scans. The longest window took 2,822 µs at the idle clock and 404 µs at the fast clock. Each scan used 160 windows. The controller reported a watchdog reset, open inputs and no errors or dropped bytes on USART3. The clock rates come from the register settings. These tests did not measure the oscillator or motor speed.

[DEV-20](F103-bed-grid.md#dev-20-on-the-q5) repeated these checks with 160 windows at each clock. The longest windows took 2,778 µs and 398 µs respectively.

[DEV-21](F103-bed-grid.md#fast-home-from-the-rear-edge) matched those two maximum times with the motors off. During the first approach the 22,570 full-rate intervals averaged 681.81 µs. At 80 pulses/mm that gives a nominal 18.334 mm/s on a moving tower. The maximum delay before a step was 62 µs. The controller reported no slow scans or late steps above the warning thresholds.

During the [DEV-21 center check](F103-bed-grid.md#fast-center-check), 30,161 full-rate leveling intervals took 19,943,544 µs. The [full grid](F103-bed-grid.md#full-grid-on-the-q5) recorded 157,792 such intervals in 107,181,766 µs. That gives 18.904 and 18.402 mm/s respectively at 80 pulses/mm. These figures describe step groups at the fast setting. The velocity of the head also depends on which towers moved and on the path.

## DEV-22 ADC transfers

DEV-22 reads the tool on ADC1 input 11 and the bed on input 10. The [driver](../firmware/f103/adc_dma.c) uses DMA1 channel 1 for the 16-pair checks during locked sampling and motion. The STM32F103 shares that channel with two timer requests. The firmware leaves both timer requests disabled. [ST RM0008, ADC scan](https://www.st.com/resource/en/reference_manual/cd00171190.pdf#page=227) and [DMA request mapping](https://www.st.com/resource/en/reference_manual/cd00171190.pdf#page=281).

One transfer fills 32 halfwords in RAM. The ADC runs two 16-conversion sequences. While the first sequence runs, the CPU reads the touch panel. After the half-transfer flag and count agree, the CPU starts the second sequence and processes the first eight pairs. It requires the complete flag and zero remaining transfers before it reads the last eight pairs. The controller checks every raw reading and uses the existing reduction for both channels.

An incomplete transfer, a DMA error or an electrical limit prevents the next pulse. The driver invalidates the buffer before each check, disables the channel before clearing flags and switches off its clock on exit. A transfer failure powers down ADC1 and latches a fault until reinitialization. The driver uses aligned 32-bit register accesses and clears individual flags with the channel disabled. See [ST ES0340](https://www.st.com/resource/en/errata_sheet/es0340-stm32f101xcde-stm32f103xcde-device-errata-stmicroelectronics.pdf#page=13).

The conversion time alone is 2,016 µs at idle and 204 µs on the fast clock. The full window also includes transfer setup, touch, data processing and checks. DMA does not change the commanded motion rates. Startup, `M105`, the 64-pair check before motion and `ADC?` retain polling for a separate comparison. The USB1 monitor is unchanged.

With DEV-22 confirmed and the outputs locked, `ADC DMA?` returns one fresh set of 16 filtered pairs as two ADC counts. This PC command checks the release, lock state, pair count and both results. Replace the port name if necessary.

```powershell
uv run --offline --python 3.15t reconstruction/bench_client.py dma --release dev-22 --port COM7
```

### DMA results on the Q5

On DEV-22 the PC alternated 16 DMA requests with 16 calibrated polling checks at 8 MHz. The ADC used 239.5 sample cycles for both. Each DMA result used 16 pairs. Each polling result used 64 pairs.

| Input | Mean DMA count | Mean polled count | Largest absolute difference between adjacent results |
| --- | ---: | ---: | ---: |
| Nozzle | 3933.2500 | 3931.9375 | 6 |
| Bed | 3939.8750 | 3939.2500 | 9 |

The windows used different samples at different times. This comparison checks the two acquisition methods on a cold machine. It does not calibrate the thermistors.

| Locked check, 160 windows per run | DEV-21 polling | DEV-22 DMA | Reduction in maximum time |
| --- | ---: | ---: | ---: |
| Idle at 8 MHz | 2,778 µs | 2,412 µs | 13.2% |
| Fast at 64 MHz | 398 µs | 274 µs | 31.2% |

Each value is the longest complete sensor and touch check in that run. There were no slow-window warnings or serial errors on DEV-22. The watchdog restarted the controller with the outputs locked.

## DEV-23 at 72 MHz

The [bench clock code](../firmware/f103/bench_clock.c) uses the Q5 external 8 MHz crystal and the same ×9 multiplier as [stock startup](../src/f103/platform.c). The CPU and AHB run at the nominal maximum specified for the [STM32F103xE](https://www.st.com/resource/en/datasheet/cd00191185.pdf#page=13). The firmware keeps the internal clock on. It waits for the crystal and PLL, selects two flash wait states with prefetch and checks the clock selection. The outputs stay off until the checks pass.

| Peripheral | Fast clock or setting | Use |
| --- | ---: | --- |
| APB1 | 9 MHz | HCLK divided by eight |
| USART3 | BRR 78 | About 115,385 baud for the 115,200 baud USB adapter |
| SPI2 | 562.5 kHz | Touch input at APB1 divided by 16 |
| APB2 | 72 MHz | ADC clock source |
| ADC1 | 12 MHz | 32 conversions at 68 cycles each take about 181.3 µs |
| SysTick | 9 MHz | Nine counts per microsecond, wrap every 1.864 seconds |

The firmware still schedules a minimum of 625 µs between step groups. The [PC client](../reconstruction/bench_client.py) requires `CLOCK HSE PLL9 CFGR:1934858 BRR:78 TICKS:9` before it accepts the locked watchdog result. The controller reads the clock selection and serial divider from the registers. The tick count is the conversion factor in the firmware. These checks do not measure oscillator error.

A failed clock switch or ADC calibration stops the test. The PC reports a guard and locked abort when the serial link can carry them. It sends no retry. Startup, the USB1 monitor, idle commands, the SD check and the panel prompt always use the original clock.

### DEV-23 hardware result

The [Q5 in slot A](F103-bed-grid.md#dev-23-on-the-q5) reported `HSI 8MHZ  00000000` before and after the watchdog test. The PC received these lines during the fast test at 115,200 baud.

```text
CLOCK HSE PLL9 CFGR:1934858 BRR:78 TICKS:9
WINDOWS 160 SINGLE 0 MAXUS 243 D10 25 SLOW 0 LATE 0 LAGUS 0 GUARD OK
DONE TIMER 0 LOCKED RESET
```

All 160 checks at each speed passed. The longest window took 2,413 µs at idle and **243 µs at 72 MHz**. The fast maximum decreased by 11.3% from DEV-22 with DMA and by 38.9% from DEV-21 with polling. These are maximum times for a complete sensor and touch check. They do not predict the duration of a survey.

The controller reported the independent watchdog reset. The serial port reported zero errors and zero dropped bytes. Both heater targets and power readings stayed at zero. The test did not move the printer.

## Why the idle settings stay separate

The original idle clock settings would give a 9 MHz SysTick source and a 9 MHz TIM2 counter at 72 MHz. The stock application uses other divisors. The native TIM2 simulation still requires the 8 MHz idle configuration.

The SD clock divider of 38 gives 200 kHz from 8 MHz. The same divider would give 1.8 MHz from 72 MHz, above the card identification limit. DEV-18 completes the SD check before changing clocks. See [ST's SDIO clock register](https://www.st.com/resource/en/reference_manual/rm0008-stm32f103xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=608).

USART3 connects to the USB serial adapter. The application uses divisor 69 for the 115,200 baud setting at 8 MHz. DEV-18 keeps that divisor. The PC must receive a complete report and verify the restart.

## Evidence

The [DEV-12 hardware run](F103-full-home.md#dev-12-hardware-result) passed the bench check, which requires a zero clock configuration register and SysTick settings for the 1 MHz count. USB status checks on the idle Q5 returned `HSI 8MHZ  00000000` on DEV-12 B at sequence 14 and DEV-14 A at sequence 15. This identifies the clock source and divider settings. It does not measure frequency error.

The [DEV-14 measurements on the Q5](F103-timing.md#dev-14-timer-measurements-on-the-q5) cover 5,092 timed events with the outputs locked. The maximum handler time was 82 µs. The longest interval between sensor samples was 109,835 µs.

The [offline test](../reconstruction/clock_profile_test.py) boots both slots for each revision. It reads clock registers and the application report, starts and cancels a virtual timing run, checks a simulated SD read and returns to the application through the USB monitor. The six cases check that flash stays unchanged and the output locks stay active.

```powershell
uv run --offline --python 3.15t reconstruction/clock_profile_test.py
```
