#include "termination.h"

// 0x72650. The runtime reports the same reason for all exit statuses.
// Repeat the debugger request if execution resumes after the breakpoint.
_Noreturn void q5_runtime_exit(int status) {
	(void)status;
	for (;;) {
		register unsigned operation __asm__("r0") = 0x18;
		register unsigned reason __asm__("r1") = 0x20026;
		__asm__ volatile ("bkpt #0xab" : "+r"(operation), "+r"(reason) : : "memory");
	}
}

// 0x7264a
_Noreturn void q5_startup_error(void) {
	q5_runtime_exit(1);
}

// 0x73056
_Noreturn void q5_application_exit(int status) {
	q5_runtime_exit(status);
}
