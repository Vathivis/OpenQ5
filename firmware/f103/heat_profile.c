// The nozzle record starts at 200, the bed record at 106. The two
// gain triplets and the output caps are inside the version 16 checksum.
#include "temperature.h"
#include "profile_number.h"
#include "../../src/f103/settings.h"

int q5_heat_settings(const uint8_t *e, Q5HeatGain gain[2]) {
	gain[0].maximum = gain[1].maximum = 0;
	if (e[0] != 1 || e[105] != 16 || q5_settings_sum(e) != e[Q5_CHECKSUM_OFFSET])
		return 0;
	Q5HeatGain pair[2];
	for (unsigned i = 0; i < 2; ++i) {
		const uint8_t *p = e+(i ? 106 : 216);
		Q5HeatGain *g = &pair[i];
		g->mode = p[0];
		g->maximum = p[14];
		if (!milli(p+2, &g->kp) || !milli(p+6, &g->ki) || !milli(p+10, &g->kd))
			return 0;
	}
	Q5Thermal check;
	if (!q5_heat_init(&check, pair, 0))
		return 0;
	gain[0] = pair[0];
	gain[1] = pair[1];
	return 1;
}
