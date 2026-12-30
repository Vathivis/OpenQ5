// Read the named version 16 fields recovered in config.c and
// settings_report.c. This inspection has no side effects on live limits.
#include "machine_profile.h"
#include "firmware.h"
#include "../../src/f103/settings.h"

static unsigned word(const uint8_t *p) {
	return p[0] | p[1] << 8 | p[2] << 16 | (unsigned)p[3] << 24;
}

// Decode a stored little-endian binary32 into thousandths. Round ties
// away from zero. Reject non-finite and unreasonably large values.
static int milli(const uint8_t *p, int32_t *target) {
	unsigned raw = word(p);
	unsigned exponent = (raw >> 23) & 255;
	if (exponent > 141)
		return 0;
	if (exponent < 116) {
		*target = 0;
		return 1;
	}
	// 1000 = 125 * 2^3. Folding the factor of eight into the shift
	// keeps the 24-bit significand and the rounding term within 32 bits.
	unsigned shift = 147-exponent;
	unsigned mantissa = (raw & 0x7fffff) | 0x800000;
	int32_t value = (mantissa*125 + (1u << (shift-1))) >> shift;
	*target = raw >> 31 ? -value : value;
	return 1;
}

const char *q5_decode_settings(const uint8_t *e, Q5Machine *m) {
	if (e[0] != 1)
		return "EEPROM NO MARKER";
	if (q5_settings_sum(e) != e[Q5_CHECKSUM_OFFSET])
		return "EEPROM CHECKSUM";
	if (e[0x69] != 16)
		return "EEPROM VERSION";
	if (!milli(e+881, &m->rod) || !milli(e+885, &m->radius) || !milli(e+925, &m->printable) ||
			!milli(e+200, &m->steps[3]) || !milli(e+0x400, &m->lift))
		return "EEPROM NUMBER";
	m->drive = e[0x66c];
	m->hotend = e[0x670];
	m->bed = e[0x678];
	m->probe_high = e[0x7a8];
	for (unsigned i = 0; i < 4; ++i) {
		m->invert[i] = e[0x6a0+4*i];
		m->enable[i] = e[0x6c4+4*i];
	}
	for (unsigned i = 0; i < 3; ++i) {
		const uint8_t *p = e+4*i;
		if (!milli(p+3, &m->steps[i]) || !milli(p+145, &m->length[i]) || !milli(p+800, &m->probe[i]) ||
				!milli(p+27, &m->home[i]) || !milli(p+901, &m->angle[i]) ||
				!milli(p+913, &m->tower_radius[i]) || !milli(p+933, &m->rod_adjust[i]))
			return "EEPROM NUMBER";
		m->offset[i] = (int16_t)(e[893+2*i] | e[894+2*i] << 8);
		m->direction[i] = p[0x6b8];
		m->dual[i] = p[0x78c];
	}
	return 0;
}

static char *integer(char *p, int value) {
	if (value < 0)
		*p++ = '-';
	return number(p, value < 0 ? -value : value);
}

static char *fixed(char *p, int value) {
	if (value < 0) {
		*p++ = '-';
		value = -value;
	}
	p = number(p, value/1000);
	*p++ = '.';
	*p++ = '0'+value/100%10;
	*p++ = '0'+value/10%10;
	*p++ = '0'+value%10;
	*p = 0;
	return p;
}

static void values(const char *label, const int32_t *data, unsigned count) {
	char line[80];
	char *p = append(line, label);
	for (unsigned i = 0; i < count; ++i)
		p = fixed(append(p, " "), data[i]);
	q5_line(line);
}

static void flags(const char *label, const uint8_t *data, unsigned count) {
	char line[64];
	char *p = append(line, label);
	for (unsigned i = 0; i < count; ++i)
		p = integer(append(p, " "), (int8_t)data[i]);
	q5_line(line);
}

void q5_report_settings(void) {
	Q5Machine m;
	const char *error = q5_inspect_settings(&m);
	if (error) {
		q5_line(error);
		return;
	}
	q5_line("EEPROM 16 CHECKSUM OK READ ONLY");
	char line[88];
	char *p = number(append(line, "DRIVE "), m.drive);
	p = number(append(p, " SENSOR T:"), m.hotend);
	p = number(append(p, " B:"), m.bed);
	number(append(p, " PROBE HIGH:"), m.probe_high);
	q5_line(line);
	flags("DIR INVERT XYZE", m.invert, 4);
	flags("ENABLE ON XYZE", m.enable, 4);
	flags("HOME DIR XYZ", m.direction, 3);
	flags("DUAL XYZ", m.dual, 3);
	values("STEPS/MM XYZE", m.steps, 4);
	values("LENGTH XYZ", m.length, 3);
	values("HOME MM/S XYZ", m.home, 3);
	values("PROBE XYZ", m.probe, 3);
	p = fixed(append(line, "ROD "), m.rod);
	p = fixed(append(p, " RADIUS "), m.radius);
	p = fixed(append(p, " PRINTABLE "), m.printable);
	fixed(append(p, " LIFT "), m.lift);
	q5_line(line);
	values("ANGLE XYZ", m.angle, 3);
	values("RADIUS TRIM XYZ", m.tower_radius, 3);
	values("ROD TRIM XYZ", m.rod_adjust, 3);
	p = append(line, "ENDSTOP STEPS XYZ");
	for (unsigned i = 0; i < 3; ++i)
		p = integer(append(p, " "), m.offset[i]);
	q5_line(line);
}
