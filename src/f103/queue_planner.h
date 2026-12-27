#ifndef OPENQ5_QUEUE_PLANNER_H
#define OPENQ5_QUEUE_PLANNER_H

#include "step_queue.h"

#define STEP_TAIL Q5_U32(0x20000cdc)
#define MOVE_JUNCTION(m) Q5_F32((m) + 0x54)
#define MOVE_ENTRY(m) Q5_F32((m) + 0x58)
#define MOVE_EXIT(m) Q5_F32((m) + 0x5c)
#define MOVE_MINIMUM(m) Q5_F32((m) + 0x60)
#define MOVE_SPEED(m) Q5_F32((m) + 0x48)
#define MOVE_ENERGY(m) Q5_F32((m) + 0x50)

static inline unsigned queue_next(unsigned index) {
	return index == 7 ? 0 : index + 1;
}

static inline unsigned queue_prev(unsigned index) {
	return index == 0 ? 7 : index - 1;
}

static inline uintptr_t queue_slot(unsigned index) {
	return 0x20000000u + index*0x198u;
}

void q5_queue_unlock(void);
void q5_queue_lock(void);
void q5_plan_queue(void);

#endif
