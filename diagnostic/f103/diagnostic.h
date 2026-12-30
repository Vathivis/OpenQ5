#ifndef OPENQ5_DIAGNOSTIC_H
#define OPENQ5_DIAGNOSTIC_H

#include <stdint.h>

#define REG32(address) (*(volatile uint32_t *)(uintptr_t)(address))
#define REG16(address) (*(volatile uint16_t *)(uintptr_t)(address))
#define BIT(index) (1u << (index))
#define RCC 0x40021000u
#define AHB REG32(RCC + 0x14)
#define APB2 REG32(RCC + 0x18)
#define APB1 REG32(RCC + 0x1c)
#define GPIOA 0x40010800u
#define GPIOB 0x40010c00u
#define GPIOC 0x40011000u
#define GPIOD 0x40011400u
#define GPIOE 0x40011800u
#define BSRR(port) REG32((port) + 0x10)

static inline void pin_mode(uint32_t port, unsigned pin, unsigned mode) {
	uint32_t control = port + (pin >= 8 ? 4u : 0u);
	unsigned shift = (pin & 7) * 4;
	REG32(control) = (REG32(control) & ~(15u << shift)) | (mode << shift);
}

int diag_inhibit(void);
void diag_release_io(void);
_Noreturn void diag_fault(void);
_Noreturn void diag_main(void);

enum { HISTORY = 32, INVALID_TEMP = -32768 };

typedef struct {
	int16_t min, max, recent[HISTORY];
	unsigned valid;
	char range[36];
} DiagHistory;

typedef struct {
	const char *status;
	char root[32], file[32], sample[32];
} DiagCard;

typedef struct {
	char tool[32], bed[32], touch[32];
	int16_t temperature[2];
	uint16_t x, y;
	int touch_error;
	DiagHistory history[2];
	unsigned samples, seconds;
	char time[20], input[4][26], chip[25], flash[25], clock[25], lcd[25];
	DiagCard card;
} DiagReadings;

char *append(char *p, const char *text);
char *number(char *p, unsigned value);
char *decimal(char *p, int tenths);
void diag_delay_us(uint32_t microseconds);
void diag_sensors_start(void);
void diag_temperatures(DiagReadings *readings);
void diag_touch(DiagReadings *readings);
void diag_inputs(DiagReadings *readings);
void diag_identify(DiagReadings *readings, const char *lcd);
void diag_history(DiagReadings *readings);
void diag_time(DiagReadings *readings);
const char *diag_panel_start(void);
int diag_panel_present(void);
void diag_panel_update(const DiagReadings *readings);
void diag_navigate(DiagReadings *readings);
typedef struct { int x, y; } Point;
enum { IDLE, TAP, HOLD, TIMED_OUT };
void diag_touch_init(unsigned lcd);
unsigned diag_gesture(const DiagReadings *r, Point *point);
void diag_begin_targets(unsigned now);
int diag_next_target(unsigned now);
Point diag_target(void);
unsigned diag_target_number(void);
const char *diag_pixels(const DiagReadings *r);
const char *diag_alignment(void);
const char *diag_mapping(void);
const char *diag_pattern(void);
void diag_scan(DiagReadings *readings, int files);
const char *diag_sd_read(DiagCard *files);
const char *diag_sector(uint32_t lba, uint32_t *buffer);
const char *diag_volume(DiagCard *files, uint32_t *buffer);

#endif
