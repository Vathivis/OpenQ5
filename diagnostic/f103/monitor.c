// Only observe GPIO inputs, factory part information and current clock settings.
#include "diagnostic.h"

void diag_inputs(DiagReadings *r) {
	static const char *const pins[] = {"X     PA15", "Y     PA12", "Z     PC4 ", "PROBE PA11"};
	unsigned a = REG32(GPIOA+8), c = REG32(GPIOC+8);
	unsigned state[] = {a & BIT(15), a & BIT(12), c & BIT(4), a & BIT(11)};
	for (unsigned i = 0; i < 4; ++i) {
		char *p = append(r->input[i], pins[i]);
		p = append(p, state[i] ? "  HIGH  " : "  LOW   ");
		append(p, (!!state[i] != (i == 3)) ? "ACTIVE" : "OPEN");
	}
}

static char *hexadecimal(char *p, unsigned value, unsigned digits) {
	while (digits--)
		*p++ = "0123456789ABCDEF"[(value >> (4*digits)) & 15];
	*p = 0;
	return p;
}

void diag_identify(DiagReadings *r, const char *lcd) {
	unsigned id = REG32(0xe0042000);
	char *p = hexadecimal(append(r->chip, "MCU "), id, 3);
	hexadecimal(append(p, "   REV "), id >> 16, 4);
	p = number(append(r->flash, "FLASH "), REG16(0x1ffff7e0));
	append(p, " KIB");
	// Nominal clock only. Include raw CFGR even if the source is unexpected.
	unsigned cfg = REG32(RCC+4);
	p = append(r->clock, (cfg & 0x3ffc) ? "CHECK CFGR " : "HSI 8MHZ  ");
	hexadecimal(p, cfg, 8);
	p = append(append(r->lcd, "LCD ID:"), lcd);
	append(p, diag_panel_present() ? " 320X240" : " UNSUPPORTED");
}

void diag_history(DiagReadings *r) {
	for (unsigned i = 0; i < 2; ++i) {
		DiagHistory *h = &r->history[i];
		int t = r->temperature[i];
		h->recent[r->samples % HISTORY] = t;
		if (t == INVALID_TEMP) {
			if (!h->valid)
				append(h->range, "NO VALID SAMPLES");
			continue;
		}
		if (!h->valid || t < h->min)
			h->min = t;
		if (!h->valid || t > h->max)
			h->max = t;
		++h->valid;
		char *p = decimal(append(h->range, "MIN "), h->min);
		p = decimal(append(p, "  MAX "), h->max);
		decimal(append(p, "  SPAN "), h->max-h->min);
	}
	++r->samples;
}

static char *pair(char *p, unsigned value) {
	*p++ = '0'+value/10;
	*p++ = '0'+value%10;
	*p = 0;
	return p;
}

void diag_time(DiagReadings *r) {
	unsigned s = r->seconds;
	char *p = r->time;
	if (s < 36000)
		*p++ = '0';
	p = number(p, s/3600);
	*p++ = ':';
	p = pair(p, s/60%60);
	*p++ = ':';
	pair(p, s%60);
}
