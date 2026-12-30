#include "firmware.h"

// Q5.CFG is a local, read-only survey profile. Parse the complete file
// into a temporary object before changing a setting. No printer commands.
int q5_parse(Q5Profile *profile, const uint8_t *text, unsigned length) {
	if (!length || length > 128)
		return 0;
	unsigned grid = 0, rim = 0, i = 0;
	while (i < length) {
		char key[6];
		unsigned n = 0;
		while (i < length && text[i] >= 'a' && text[i] <= 'z' && n < 5)
			key[n++] = text[i++];
		key[n] = 0;
		if (!n || i == length || text[i++] != '=')
			return 0;
		unsigned value = 0;
		while (i < length && text[i] >= '0' && text[i] <= '9') {
			value = value*10 + text[i++]-'0';
			if (value > 99)
				return 0;
		}
		if (q5_equal(key, "grid") && !grid && value >= 5 && value <= 13)
			grid = value;
		else if (q5_equal(key, "rim") && !rim && value == 89)
			rim = value;
		else
			return 0;
		if (i < length) {
			if (text[i] == '\r')
				++i;
			if (i == length || text[i++] != '\n')
				return 0;
		}
	}
	if (!grid)
		return 0;
	*profile = (Q5Profile){grid, rim, "Q5.CFG"};
	return 1;
}
