#include "display_driver.h"

// 0x5ecc0. The final method in the LCD table returns without changing state.
void q5_display_noop(void) {
}
