#ifndef OPENQ5_LCD_BUS_H
#define OPENQ5_LCD_BUS_H

#include <stdint.h>

void q5_lcd_begin(void);
void q5_lcd_data(uint16_t word);
void q5_lcd_window(uint16_t x, uint16_t y, uint16_t width, uint16_t height);
void q5_lcd_cursor(uint16_t x, uint16_t y);
uint16_t q5_lcd_read(uint16_t x, uint16_t y);
void q5_lcd_pixel(uint16_t x, uint16_t y, uint16_t color);

#endif
