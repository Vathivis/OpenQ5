#ifndef OPENQ5_CONFIG_H
#define OPENQ5_CONFIG_H

#include <stdint.h>

void q5_derive_config(void);
void q5_store_probe_defaults(void);
void q5_settings_store(unsigned reset);
void q5_bed_integral_limits(void);
void q5_settings_load(uint8_t load_extruders);
void q5_settings_init(void);
void q5_m206_update(uintptr_t command);
void q5_factory_reset(void);

#endif
