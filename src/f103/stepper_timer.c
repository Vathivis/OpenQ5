#include "stepper_timer.h"
#include "step_queue.h"
#include "step_delta.h"
#include "step_linear.h"
#include "timers.h"

// 0x0f050. The queue interval is in units of 1/50 microsecond.
// The idle branch services one Z correction or ticks down the delay.
void q5_stepper_timer(void) {
	uint32_t interval;
	if (STEP_COUNT) {
		interval = Q5_U8(Q5_DERIVED + 0x7e) == 1 ? q5_step_delta_queue() : q5_step_linear_queue();
		q5_enable_interrupts();
	} else if (STEP_PENDING) {
		q5_babystep();
		interval = STEP_INTERVAL;
	} else {
		if (Q5_U32(0x20000cd4))
			--Q5_U32(0x20000cd4);
		interval = 10000;
	}

	uint32_t guard;
	q5_enter_critical(&guard, 0);
	if (interval < 625)
		interval = 625;
	q5_timer_set_interval((Q5Timer *)0x2000bab0, interval / 50);
	q5_leave_critical();
}
