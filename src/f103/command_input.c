#include "command.h"
#include "command_io.h"
#include "numbers.h"
#include "numeric_input.h"
#include "report.h"
#include "state.h"

#define TEXT_IN_USE Q5_U8(0x20002445)
#define FORMAT_ERRORS Q5_U8(0x20002448)
#define LINE_NUMBER Q5_U32(0x200024b0)

enum {
	HAS_M = 2, HAS_G = 4, HAS_TOOL = 0x200,
	HAS_COMMAND = HAS_M | HAS_G | HAS_TOOL,
	EXTENDED = 0x1000, HAS_TEXT = 0x8000
};

static const char *spaces(const char *p) {
	while (*p == ' ')
		++p;
	return p;
}

static int32_t integer(const char *p) {
	const char *end;
	p = spaces(p);
	int32_t value = q5_parse_int(p, &end, 10, NULL);
	return p == end ? 0 : value;
}

static float decimal(const char *p) {
	const char *end;
	p = spaces(p);
	float value = q5_double_to_float(q5_parse_double(p, &end, 0));
	return p == end ? 0.0f : value;
}

static int text_command(uint16_t code) {
	switch (code) {
	case 20: case 23: case 28: case 29: case 30: case 32: case 36: case 117:
		return 1;
	default:
		return 0;
	}
}

static char *capture_text(Q5Command *cmd, char *p) {
	while (*p >= '0' && *p <= '9')
		++p;
	while (*p == ' ')
		++p;
	cmd->text = p;
	while (*p && *p != '*' && (*p != ' ' || cmd->m == 20 || cmd->m == 117))
		++p;
	*p = 0;
	TEXT_IN_USE = 1;
	cmd->fields |= HAS_TEXT;
	return p;
}

// The script, serial and SD paths all scan one letter at a time. Number
// conversion leaves the scan position unchanged, even for an empty field.
static int parse_fields(Q5Command *cmd, char *line, uint8_t script) {
	cmd->fields = 0;
	cmd->extra = 0;
	cmd->from_script = script;
	char *p = line;
	const char *checked = line;
	while (*p && *p != '(' && *p != '%') {
		unsigned letter = (uint8_t)*p++;
		if (letter >= 'a' && letter <= 'z')
			letter -= 'a' - 'A';
		switch (letter) {
		case 'N':
			LINE_NUMBER = integer(p);
			cmd->fields |= 1;
			cmd->line = LINE_NUMBER;
			break;
		case 'G':
			cmd->g = integer(p);
			cmd->fields |= HAS_G;
			if (cmd->g > 255)
				cmd->fields |= EXTENDED;
			break;
		case 'M':
			cmd->m = integer(p);
			cmd->fields |= HAS_M;
			if (cmd->m > 255)
				cmd->fields |= EXTENDED;
			else if (text_command(cmd->m))
				p = capture_text(cmd, p);
			break;
		case 'T': cmd->tool = integer(p); cmd->fields |= HAS_TOOL; break;
		case 'S': cmd->s = integer(p); cmd->fields |= 0x400; break;
		case 'P': cmd->p = integer(p); cmd->fields |= 0x800; break;
		case 'X': cmd->x = decimal(p); cmd->fields |= 8; break;
		case 'Y': cmd->y = decimal(p); cmd->fields |= 16; break;
		case 'Z': cmd->z = decimal(p); cmd->fields |= 32; break;
		case 'E': cmd->e = decimal(p); cmd->fields |= 64; break;
		case 'F': cmd->f = decimal(p); cmd->fields |= 256; break;
		case 'I': cmd->i = decimal(p); cmd->extra |= 1; break;
		case 'J': cmd->j = decimal(p); cmd->extra |= 2; break;
		case 'R': cmd->r = decimal(p); cmd->extra |= 4; break;
		case 'D': case 'C': case 'H': case 'A':
		case 'B': case 'K': case 'L': case 'O': {
			// Stock sets distinct flags but stores these eight values at offset 0x34.
			static const uint16_t flags[] = {
				['D'-'A'] = 8, ['C'-'A'] = 16, ['H'-'A'] = 32, ['A'-'A'] = 64,
				['B'-'A'] = 128, ['K'-'A'] = 256, ['L'-'A'] = 512, ['O'-'A'] = 1024
			};
			cmd->argument = decimal(p);
			cmd->extra |= flags[letter-'A'];
			break;
		}
		case '*': {
			uint8_t expected = integer(p);
			uint8_t actual = 0;
			while (checked != p-1)
				actual ^= (uint8_t)*checked++;
			if (actual != expected) {
				if (Q5_DEBUG & 4)
					q5_error_line("Wrong checksum");
				return 0;
			}
			break;
		}
		}
		if (cmd->extra)
			cmd->fields |= EXTENDED;
	}
	if ((cmd->extra & 0x8000) || !(cmd->fields & HAS_COMMAND)) {
		++FORMAT_ERRORS;
		if (Q5_DEBUG & 4)
			q5_error_line("Format error");
		return FORMAT_ERRORS >= 3;
	}
	FORMAT_ERRORS = 0;
	return 1;
}

// 0x26fd4. A 79-byte fragment is processed even without a line ending.
void q5_ascii_command(const char *text) {
	char line[80];
	Q5Command command = {0};
	unsigned char current;
	do {
		unsigned length = 0;
		int comment = 0;
		do {
			current = *text++;
			if (!current || current == '\n')
				break;
			if (current == ';')
				comment = 1;
			else if (!comment)
				line[length++] = current;
		} while (length < sizeof(line)-1);
		if (length) {
			line[length] = 0;
			if (parse_fields(&command, line, 1) && (command.fields & HAS_COMMAND)) {
				q5_dispatch_command(&command);
				q5_idle_service();
			}
		}
	} while (current);
}
