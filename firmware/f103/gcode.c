// Stream parser for the native application. The comparison build keeps
// its original one-slot queue and permissive number scanner.
#include "gcode.h"

static int upper(int c) {
	return c >= 'a' && c <= 'z' ? c-'a'+'A' : c;
}

static int digit(int c) {
	return c >= '0' && c <= '9';
}

static char *space(char *p) {
	while (*p == ' ' || *p == '\t')
		++p;
	return p;
}

static int integer(char **input, unsigned maximum, uint32_t *out) {
	char *p = space(*input);
	if (!digit(*p))
		return 0;
	uint32_t n = 0;
	do {
		unsigned d = *p++-'0';
		if (n > (maximum-d)/10)
			return 0;
		n = n*10+d;
	} while (digit(*p));
	*out = n;
	*input = p;
	return 1;
}

// Arguments use 1/10000 in the requested units. Preserve small E moves
// and round the fifth decimal digit away from zero. G-code words can be
// adjacent. An E therefore starts an extruder word, never an exponent.
static int numeric(char **input, int32_t *out) {
	char *p = space(*input);
	int negative = *p == '-';
	if (negative || *p == '+')
		++p;
	uint32_t whole = 0;
	int digits = digit(*p);
	if (digits && !integer(&p, INT32_MAX/Q5_SCALE, &whole))
		return 0;
	unsigned value = whole*Q5_SCALE;
	if (*p == '.') {
		++p;
		digits |= digit(*p);
		unsigned weight = Q5_SCALE/10;
		while (digit(*p) && weight) {
			value += (*p++-'0')*weight;
			weight /= 10;
		}
		if (digit(*p)) {
			value += *p >= '5';
			while (digit(*p))
				++p;
		}
	}
	if (!digits || value > INT32_MAX)
		return 0;
	*out = negative ? -(int32_t)value : (int32_t)value;
	*input = p;
	return 1;
}

static int text_command(unsigned m) {
	switch (m) {
	case 20: case 23: case 28: case 29: case 30: case 32: case 36: case 117:
		return 1;
	default:
		return 0;
	}
}

static int checksum(char *line) {
	unsigned sum = 0;
	for (char *p = line; *p; ++p) {
		if (*p == '*') {
			*p++ = 0;
			uint32_t given;
			return integer(&p, 255, &given) && !*space(p) && sum == given;
		}
		sum ^= (uint8_t)*p;
	}
	return 1;
}

static int fields(Q5GCode *cmd, char *p) {
	p = space(p);
	if (cmd->group == 'M' && text_command(cmd->code)) {
		unsigned length = 0;
		while (*p)
			cmd->text[length++] = *p++;
		while (length && (cmd->text[length-1] == ' ' || cmd->text[length-1] == '\t'))
			--length;
		cmd->text[length] = 0;
		return 1;
	}
	while (*p) {
		if (*p == '(') {
			// A bracketed comment ends the line on the original Q5.
			break;
		}
		int letter = upper(*p++);
		if (letter < 'A' || letter > 'Z' || letter == 'M' || letter == 'G' ||
				(letter == 'N' && !(cmd->group == 'M' && cmd->code == 110)) ||
				(cmd->present & Q5_ARG(letter)))
			return 0;
		int32_t value = 0;
		p = space(p);
		// G28 can name individual axes without a numeric value.
		if (!(cmd->group == 'G' && cmd->code == 28 && letter >= 'X' &&
				(!*p || (upper(*p) >= 'A' && upper(*p) <= 'Z')))) {
			if (!numeric(&p, &value))
				return 0;
		}
		cmd->argument[letter-'A'] = value;
		cmd->present |= Q5_ARG(letter);
		p = space(p);
	}
	return 1;
}

static enum Q5Input parse(Q5Reader *reader) {
	Q5GCode *cmd = &reader->command;
	char *line = reader->buffer;
	int checked = checksum(line);
	char *p = space(line);
	if (!*p || *p == '(' || *p == '%')
		return checked ? Q5_COMMENT : Q5_RESEND;
	int numbered = upper(*p) == 'N';
	if (numbered) {
		++p;
		if (!integer(&p, UINT32_MAX, &cmd->number))
			return Q5_INVALID;
		p = space(p);
	}
	int group = upper(*p++);
	uint32_t code;
	if ((group != 'G' && group != 'M' && group != 'T') || !integer(&p, 65535, &code))
		return Q5_INVALID;
	// Never defer a recognizable stop behind a line-number error.
	if (group == 'M' && (code == 112 || code == 81)) {
		cmd->group = group;
		cmd->code = code;
		return Q5_HALT;
	}
	if (!checked)
		return Q5_RESEND;
	cmd->group = group;
	cmd->code = code;
	if (!fields(cmd, p))
		return Q5_INVALID;
	if (group == 'M' && code == 110) {
		if (cmd->present & Q5_ARG('N')) {
			int n = cmd->argument['N'-'A'];
			if (n < 0 || n%Q5_SCALE)
				return Q5_INVALID;
			reader->last = n/Q5_SCALE;
		} else {
			reader->last = cmd->number;
		}
	} else if (numbered) {
		// Match the low-halfword sequence and forty-line repeat
		// window in the recovered serial receiver.
		if ((uint16_t)(reader->last+1) != (uint16_t)cmd->number)
			return (uint16_t)(reader->last-cmd->number) < 40 ? Q5_DUPLICATE : Q5_RESEND;
		reader->last = cmd->number;
	}
	return Q5_COMMAND;
}

enum Q5Input q5_read_code(Q5Reader *reader, int byte) {
	if (byte != -1 && byte != '\n' && byte != '\r') {
		if (byte == ';')
			reader->comment = 1;
		if (!reader->comment) {
			if ((byte != '\t' && (byte < 32 || byte > 126)) || reader->used >= Q5_LINE_BYTES-1)
				reader->overflow = 1;
			else if (!reader->overflow)
				reader->buffer[reader->used++] = byte;
		}
		return Q5_PENDING;
	}
	Q5GCode *cmd = &reader->command;
	cmd->number = cmd->present = cmd->code = cmd->group = 0;
	cmd->text[0] = 0;
	reader->buffer[reader->used] = 0;
	enum Q5Input result = reader->overflow ? Q5_INVALID : parse(reader);
	reader->used = reader->overflow = reader->comment = 0;
	if (result != Q5_COMMAND && result != Q5_HALT) {
		cmd->group = 0;
		cmd->present = 0;
	}
	return result;
}
