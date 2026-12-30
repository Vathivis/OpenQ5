#include "program_file.h"

int q5_stream_open(Q5Stream *s, Q5FatVolume *v, uint32_t first, uint32_t size) {
	s->file.volume = 0;
#if OPENQ5_REVISION >= 9
	s->line = s->first_byte = s->code = s->group = s->previous = 0;
#endif
	if (!v || v->type != Q5_FAT32 || v->drive != 1 || v->dirty || !size ||
			!v->cluster_size || v->cluster_size > 128 || (v->cluster_size & (v->cluster_size-1)) ||
			v->entries < 3 || v->entries > 0x0ffffff0 || first < 2 || first >= v->entries)
		return 0;
	s->left = 1+(size-1)/(512u*v->cluster_size);
	if (s->left > v->entries-2)
		return 0;
	s->file.volume = v;
	s->file.id = v->id;
	s->file.flags = Q5_FILE_READ;
	s->file.start = s->check = first;
	s->file.size = size;
	s->file.sector = s->file.position = s->file.cluster = 0;
	s->consumed = s->length = s->offset = 0;
	return 1;
}

static enum Q5FileMode error(Q5Stream *s, Q5Executor *x) {
	s->file.volume = 0;
	q5_exec_stop(x, Q5_RUN_SOURCE, s->consumed);
	return Q5_STREAM_ERROR;
}

static enum Q5FileMode verify(Q5Stream *s, Q5Executor *x) {
	// Require exactly as many clusters as the size needs. A loop or
	// an early end marker must fail before dispatching the first line.
	Q5FatVolume *v = s->file.volume;
	uint32_t next = q5_fat_get(v, s->check);
	--s->left;
	if (s->left) {
		if (next < 2 || next >= v->entries)
			return error(s, x);
		s->check = next;
	} else if (next < 0x0ffffff8 || next > 0x0fffffff) {
		return error(s, x);
	}
	return Q5_STREAM_CHAIN;
}

#if OPENQ5_REVISION >= 9
// Count physical lines independently of the optional N field. A CR and
// LF can cross a block, a sector or an in-file pause. Keep the current
// command visible while its motion, dwell or temperature wait runs.
static int consume(Q5Stream *s, Q5Executor *x, unsigned now, int byte) {
	if (byte >= 0) {
		if (!s->consumed || s->previous == '\n' || (s->previous == '\r' && byte != '\n')) {
			++s->line;
			s->first_byte = s->consumed;
			s->group = s->code = 0;
		}
		s->previous = byte;
		++s->consumed;
	}
	int ok = q5_exec_byte(x, now, byte);
	const Q5GCode *cmd = &x->reader.command;
	if ((byte < 0 || byte == '\n' || byte == '\r') && cmd->group) {
		s->group = cmd->group;
		s->code = cmd->code;
	}
	return ok;
}
#endif

enum Q5FileMode q5_stream_pump(Q5Stream *s, Q5Executor *x, unsigned now) {
	Q5File *f = &s->file;
	if (x->mode == Q5_RUN_DONE)
		return Q5_STREAM_END;
	if (x->mode == Q5_RUN_STOP || q5_file_validate(f) || f->flags != Q5_FILE_READ ||
			f->volume->dirty || f->volume->type != Q5_FAT32)
		return error(s, x);
	if (!q5_heat_guard(&x->heat, now, 0)) {
		q5_exec_stop(x, Q5_RUN_TEMPERATURE, x->heat.fault);
		return Q5_STREAM_ERROR;
	}
	if (x->mode != Q5_RUN_IDLE)
		return Q5_STREAM_WAIT;
	if (s->left)
		return verify(s, x);
	if (s->offset == s->length) {
		if (s->consumed == f->size) {
#if OPENQ5_REVISION >= 9
			if (!consume(s, x, now, -1))
#else
			if (!q5_exec_byte(x, now, -1))
#endif
				return Q5_STREAM_ERROR;
			return x->mode == Q5_RUN_DONE ? Q5_STREAM_END : Q5_STREAM_WAIT;
		}
		uint32_t count = f->size-s->consumed;
		if (count > sizeof(s->block))
			count = sizeof(s->block);
		uint32_t done;
		if (q5_file_read(f, s->block, count, &done) || done != count)
			return error(s, x);
		s->length = done;
		s->offset = 0;
	}
	while (s->offset < s->length) {
		int byte = s->block[s->offset++];
#if OPENQ5_REVISION >= 9
		if (!consume(s, x, now, byte))
#else
		++s->consumed;
		if (!q5_exec_byte(x, now, byte))
#endif
			return Q5_STREAM_ERROR;
		if (x->mode != Q5_RUN_IDLE)
			return Q5_STREAM_WAIT;
		if (byte == '\r' || byte == '\n')
			break;
	}
	return Q5_STREAM_READ;
}
