# Stationary nozzle cleaning

DEV-29C adds one USB action called `clean`. **This action starts heating without a screen prompt.** The nozzle target is 215 °C. The board keeps both extruders, the towers, the bed heater and the part blower off. The heatsink fan must already be running. Remove the detachable probe before use. An open probe input cannot distinguish a disconnected probe from a released switch.

The PC sends one `BENCH CLEAN` after it verifies the application, the idle power report, the locked checks and the watchdog reset. The board displays the stop control. It then asks for the first heartbeat with `WAIT USB CLEAN`. It must receive a fresh heartbeat within 500 ms. A queued byte during sampling, a missing heartbeat, a touch, an invalid sensor or a failed output check prevents heating. A trial application rejects the request. The usual nozzle and feed commands still require the local hold and release.

The nozzle uses the [same regulator](../firmware/f103/hotend_control.c) as the stationary hotend check. After settling it holds for 30 seconds. It turns off, checks for cooling for 20 seconds, locks the outputs and restarts. Touch the screen to stop early. There is no automatic retry. The nozzle can remain hot after the restart.

## Offline verification

Run `uv run --python 3.15t reconstruction/controller_package.py --clean` to build the two DEV-29C slots and run the [linked ARM tests](../reconstruction/clean_board_test.py), [PC checks](../reconstruction/clean_client_test.py) and USB recovery tests. This uses simulated peripherals. The package stays in the local build folder. DEV-29C requires confirmed DEV-29 for installation.

The linked test distinguishes a USB heartbeat from a physical touch. It inspects the active pins, regulator target, ADC conversions, watchdog service and shutdown. It tests interruption by touch, a stop byte, a missing link, invalid ADC data and incorrect output readback. The PC validates the live report and the final lock and restart. These results do not measure the physical nozzle temperature.
