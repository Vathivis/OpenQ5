#include "display_storage.h"
#include "display_menu.h"
#include "runtime.h"

enum { POOL = 0x200068b8, MEMORY = POOL + 0x4a4, CAPACITY = 0x1800, HANDLES = 193 };

typedef struct {
	int16_t offset, size;
	uint8_t next, previous;
} Block;

typedef struct {
	int32_t used, available, min_available;
	int16_t bytes, free_bytes, min_bytes, reserved;
	Block block[HANDLES + 1];
	uint8_t initialized;
} Pool;

static Pool *const pool = (Pool *)POOL;

_Static_assert(sizeof(Block) == 6, "Handle record size");
_Static_assert(__builtin_offsetof(Pool, initialized) == 0x4a0, "Pool layout");

static void init_pool(void) {
	pool->available = pool->min_available = HANDLES;
	pool->free_bytes = pool->min_bytes = CAPACITY;
	pool->used = pool->bytes = 0;
	pool->block[0].size = 4;
	pool->block[0].offset = pool->block[0].next = 0;
	pool->initialized = 1;
}

// Select the first suitable hole. When no hole fits, slide smaller gaps
// out of the list in address order. Live references are handles.
static int find_space(int size) {
	Block *list = pool->block;
	int before = 0;
	while (list[before].next) {
		int next = list[before].next;
		if (list[next].offset - list[before].offset - list[before].size >= size)
			return before;
		before = next;
	}
	if (CAPACITY - list[before].offset - list[before].size >= size)
		return before;
	before = 0;
	while (list[before].next) {
		int next = list[before].next;
		int gap = list[next].offset - list[before].offset - list[before].size;
		if (gap && gap < size) {
			uint8_t *start = (uint8_t *)(MEMORY + list[next].offset);
			for (int i = 0; i < list[next].size; ++i)
				start[i - gap] = start[i];
			list[next].offset -= gap;
		}
		before = next;
	}
	return CAPACITY - list[before].offset - list[before].size >= size ? before : -1;
}

int q5_gui_reserve(int count) {
	if (!pool->initialized)
		init_pool();
	int size = (int16_t)(((unsigned)count + 3) & ~3u);
	if (pool->free_bytes < size)
		return 0;
	Block *list = pool->block;
	int handle = 1;
	while (handle <= HANDLES && list[handle].size)
		++handle;
	if (handle > HANDLES)
		return 0;
	int before = find_space(size);
	if (before < 0)
		return 0;
	int next = list[before].next;
	list[handle].size = size;
	list[handle].offset = list[before].offset + list[before].size;
	list[handle].next = next;
	if (next)
		list[next].previous = handle;
	list[handle].previous = before;
	list[before].next = handle;
	++pool->used;
	if (--pool->available < pool->min_available)
		pool->min_available = pool->available;
	pool->bytes += size;
	pool->free_bytes -= size;
	if (pool->free_bytes < pool->min_bytes)
		pool->min_bytes = pool->free_bytes;
	return handle;
}

int q5_gui_allocate(int count) {
	return count ? q5_gui_reserve(count) : 0;
}

int q5_gui_calloc(int count) {
	int h = q5_gui_allocate(count);
	if (h)
		q5_clear_bytes(q5_gui_object(h), count);
	return h;
}

void q5_gui_free(int handle) {
	if (!handle)
		return;
	Block *list = pool->block;
	Block *block = list + handle;
	if (!block->size)
		return;
	pool->free_bytes += block->size;
	pool->bytes -= block->size;
	block->size = 0;
	list[block->previous].next = block->next;
	if (block->next)
		list[block->next].previous = block->previous;
	++pool->available;
	--pool->used;
}

void q5_gui_release(int16_t *slot) {
	q5_gui_free(*slot);
	*slot = 0;
}

int q5_gui_text_length(const uint8_t *text) {
	if (!text)
		return -1;
	int count = 0;
	while (text[count])
		++count;
	return count;
}

int q5_gui_text_changed(int handle, const uint8_t *text) {
	static const uint8_t empty[2] = {0, 0};
	const uint8_t *old = q5_gui_object(handle);
	if (!old)
		old = empty;
	if (!text)
		text = empty;
	do {
		if (*old++ != *text++)
			return 1;
	} while (*old);
	return *text != 0;
}

int q5_copy_label(int16_t *slot, const uint8_t *text) {
	if (!q5_gui_text_changed(*slot, text))
		return 0;
	int count = q5_gui_text_length(text) + 1;
	int h = q5_gui_allocate((int16_t)count);
	if (!h)
		return 0;
	q5_copy_bytes(q5_gui_object(h), text, count);
	q5_gui_release(slot);
	*slot = h;
	return 1;
}

int q5_gui_bitmap(uintptr_t bitmap, int x, int y) {
	int handle = q5_gui_calloc(12);
	if (handle) {
		uintptr_t object = (uintptr_t)q5_gui_object(handle);
		Q5_U32(object) = Q5_RESOURCE(0x59cd8);
		Q5_U32(object + 4) = bitmap;
		Q5_U16(object + 8) = x;
		Q5_U16(object + 10) = y;
	}
	return handle;
}
