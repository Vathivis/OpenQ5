#ifndef OPENQ5_FEED_CONTROL_H
#define OPENQ5_FEED_CONTROL_H

#include "hotend_control.h"

// A single fixed positive E0 feed during the 215 C hold.
// No planner input, pin access or host-selected distance.
enum { Q5_FEED_STEPS = 367, Q5_FEED_PERIOD_MS = 4 };

#if OPENQ5_REVISION >= 29
static inline unsigned q5_feed_count(const Q5Hotend *h) {
	return h->feeding == 10 ? 10*Q5_FEED_STEPS : Q5_FEED_STEPS;
}
#else
#define q5_feed_count(h) Q5_FEED_STEPS
#endif

enum Q5FeedAction { Q5_FEED_WAIT, Q5_FEED_ENABLE, Q5_FEED_PULSE, Q5_FEED_TEMP, Q5_FEED_TIME };

typedef struct {
	unsigned steps, start, end, low, high;
	int minimum;
	unsigned enabled;
} Q5FeedCheck;

enum Q5FeedAction q5_feed_check_next(const Q5FeedCheck *f, const Q5Hotend *h, int window);
void q5_feed_record(Q5FeedCheck *f, const Q5Hotend *h);

#endif
