/* Configuration and EEPROM defaults for the stock F103 application. */
#include "config.h"
#include "interrupts.h"
#include "kinematics.h"
#include "numbers.h"
#include "position.h"
#include "report.h"
#include "services.h"
#include "settings.h"
#include "state.h"
#include "travel.h"

#define CONFIG_BYTE(offset) Q5_U8(Q5_CONFIG + (offset))
#define DERIVED_BYTE(offset) Q5_U8(Q5_DERIVED + (offset))
#define DERIVED_WORD(offset) Q5_U32(Q5_DERIVED + (offset))

// 0x3f9e8. The caller supplies an existing block, not necessarily zeroed.
void q5_derive_config(void) {
	uint8_t mode = CONFIG_BYTE(4);
	DERIVED_BYTE(0x7e) = mode >= 3 && mode <= 5;
	for (unsigned i = 0; i < 18; ++i)
		DERIVED_BYTE(i) = CONFIG_BYTE(0x98+i);

	int8_t extruders = CONFIG_BYTE(0x74);
	if (extruders >= 1) {
		uint8_t type = CONFIG_BYTE(5);
		if (type == 101 || type == 102)
			DERIVED_BYTE(0x12 + type - 101) = 1;
	}
	for (unsigned i = 0; i < 4; ++i)
		DERIVED_BYTE(0x30+i) = extruders + i + 1;
	DERIVED_BYTE(0x34) = extruders + (CONFIG_BYTE(0x75) == 1);

	if (mode == 3) {
		DERIVED_WORD(0x38) = Q5_U32(Q5_CONFIG + 0xb4);
		Q5_F32(Q5_DERIVED + 0x3c) = 210;
		Q5_F32(Q5_DERIVED + 0x40) = 330;
		Q5_F32(Q5_DERIVED + 0x44) = 90;
		for (unsigned i = 0; i < 3; ++i)
			DERIVED_WORD(0x48+4*i) = 0;
		static const uint8_t fields[] = {0xac, 0xb8, 0xdc, 0xe0, 0xb0};
		for (unsigned i = 0; i < sizeof(fields); ++i)
			DERIVED_WORD(0x60+4*i) = Q5_U32(Q5_CONFIG + fields[i]);
		DERIVED_WORD(0x74) = 0;
		for (unsigned i = 0; i < 3; ++i)
			Q5_U16(Q5_DERIVED + 0x78 + 2*i) = 0;
	}
	static const float defaults[] = {5, 5, 2, 1, 1, 0};
	for (unsigned i = 0; i < 6; ++i)
		Q5_F32(Q5_DERIVED + 0x80 + 4*i) = defaults[i];
}

static void store_byte(unsigned offset, uint8_t value) {
	q5_nv_write(offset, &value, 1);
	Q5_U8(Q5_MIRROR + offset) = value;
}

// The EEPROM layout packs words at odd offsets.
struct __attribute__((packed)) Halfword { uint16_t bits; };
struct __attribute__((packed)) Word { uint32_t bits; };

static void store_short(unsigned offset, uint16_t value) {
	q5_nv_write(offset, &value, 2);
	((volatile struct Halfword *)(Q5_MIRROR + offset))->bits = value;
}

static void zero_triple(unsigned offset) {
	for (unsigned i = 0; i < 3; ++i)
		q5_nv_int32(offset + 4*i, 0);
}

static void probe_points(int reset_offset) {
	q5_nv_int32(0x328, Q5_I32(Q5_CONFIG + 0xc0));
	q5_nv_int32(0x32c, Q5_I32(Q5_CONFIG + 0xec));
	q5_nv_int32(0x348, Q5_I32(Q5_CONFIG + 0xf0));
	q5_nv_int32(0x320, 0);
	q5_nv_int32(0x324, 0);
	if (reset_offset)
		q5_nv_int32(0x400, 0);
	for (unsigned i = 0; i < 6; ++i)
		q5_nv_int32(0x330+4*i, Q5_I32(Q5_CONFIG + 0xc4 + 4*i));
}

static void delta_defaults(unsigned version) {
	if (version < 4 && DERIVED_BYTE(0x7e) == 1) {
		store_short(0x379, 180);
		store_short(0x37b, 70);
	}
	if (CONFIG_BYTE(4) != 3)
		return;
	if (version < 4) {
		q5_nv_int32(0x371, DERIVED_WORD(0x38));
		q5_nv_int32(0x375, Q5_I32(Q5_CONFIG + 0xe4));
		for (unsigned i = 0; i < 3; ++i)
			store_short(0x37d+2*i, Q5_U16(Q5_DERIVED + 0x78 + 2*i));
	}
	if (version < 5)
		for (unsigned i = 0; i < 3; ++i)
			q5_nv_int32(0x385+4*i, DERIVED_WORD(0x3c+4*i));
	if (version < 6)
		for (unsigned i = 0; i < 3; ++i)
			q5_nv_int32(0x391+4*i, DERIVED_WORD(0x48+4*i));
	if (version < 7) {
		q5_nv_int32(0x39d, DERIVED_WORD(0x60));
		for (unsigned i = 0; i < 3; ++i)
			q5_nv_int32(0x3a5+4*i, DERIVED_WORD(0x54+4*i));
	}
}

static void version_12_defaults(void) {
	q5_nv_float(0x3e0, 3);
	q5_nv_float(0x3e4, 13);
	q5_nv_float(0x3e8, 40);
	zero_triple(0x3ec);
	q5_nv_float(0x3f8, 20);
	store_byte(0x3fc, 0);
}

// 0x356a4. Retain the original transaction order, including repeated
// clears. The defaults do not replace the 25 mesh readings at 0x546.
void q5_store_probe_defaults(void) {
	probe_points(1);
	zero_triple(0x3d0);
	q5_nv_float(0x3a1, 5);
	Q5_U32(Q5_MOTION + 0x12c) = Q5_U32(Q5_MIRROR + 0x400);
	delta_defaults(0);
	zero_triple(0x3d0);
	store_byte(0x3dc, 0);
	version_12_defaults();
	zero_triple(0x40c);
	q5_nv_int32(0x408, 0);
}

static void save_words(unsigned offset, uintptr_t source, unsigned words) {
	for (unsigned i = 0; i < words; ++i)
		q5_nv_int32(offset+4*i, Q5_I32(source + 4*i));
}

static void save_bed(void) {
	if (CONFIG_BYTE(0x75) == 1) {
		store_byte(0x6a, Q5_U8(Q5_BED + 3));
		store_byte(0x6b, Q5_U8(Q5_BED + 0x18));
		store_byte(0x7c, Q5_U8(Q5_BED + 0x19));
		save_words(0x6c, Q5_BED + 0x1c, 3);
		store_byte(0x78, Q5_U8(Q5_BED + 0x28));
	} else {
		store_byte(0x6a, 0);
		store_byte(0x6b, 255);
		store_byte(0x7c, 80);
		q5_nv_float(0x6c, 196);
		q5_nv_float(0x70, 33.02f);
		q5_nv_float(0x74, 290);
		store_byte(0x78, 255);
	}
}

// Each 156-byte extruder in RAM has a 100-byte settings record.
static void save_extruder(unsigned index) {
	uintptr_t tool = Q5_EXTRUDERS + Q5_EXTRUDER_BYTES*index;
	unsigned at = 200 + 100*index;
	q5_watchdog_reload();
	q5_nv_int32(at, Q5_I32(tool + 0x10));
	q5_nv_int32(at+4, Q5_I32(tool + 0x18));
	q5_nv_int32(at+8, Q5_I32(tool + 0x20));
	q5_nv_int32(at+12, Q5_I32(tool + 0x1c));
	store_byte(at+16, Q5_U8(tool + 0x33));
	store_byte(at+17, Q5_U8(tool + 0x48));
	store_byte(at+45, Q5_U8(tool + 0x49));
	save_words(at+18, tool + 0x4c, 3);
	store_byte(at+30, Q5_U8(tool + 0x58));
	save_words(at+31, tool + 4, 2);
	q5_nv_int32(at+90, Q5_I32(tool + 12));
	store_short(at+39, Q5_U16(tool + 0x28));
	store_short(at+50, Q5_U16(tool + 0x2a));
	store_short(at+52, Q5_U16(tool + 0x2c));
	store_byte(at+54, Q5_U8(tool + 0x90));
	q5_nv_int32(at+41, 0);
	q5_nv_int32(at+46, 0);
}

// These fields are in a different order in the EEPROM and motion block.
static const uint16_t travel_fields[] = {0x198, 0x1a0, 0x1a8, 0x194, 0x19c, 0x1a4};

// 0x34d70. M500 preserves the calibration. A reset also writes defaults.
void q5_settings_store(unsigned reset) {
	q5_nv_int32(0x4b, Q5_I32(0x20000cd0));
	save_words(0x4f, 0x20000cc8, 2);
	save_words(3, Q5_MOTION + 0x2c, 3);
	save_words(0x0f, Q5_MOTION + 0xac, 3);
	save_words(0x1b, Q5_MOTION + 0xbc, 3);
	q5_nv_int32(0x27, Q5_I32(Q5_MOTION + 0x1b8));
	if (CONFIG_BYTE(4) != 3)
		q5_nv_int32(0x2f, Q5_I32(Q5_MOTION + 0x1bc));
	save_words(0x33, Q5_MOTION + 0x4c, 3);
	save_words(0x3f, Q5_MOTION + 0x5c, 3);
	save_bed();
	for (unsigned i = 0; i < 6; ++i)
		q5_nv_int32(0x85+4*i, Q5_I32(Q5_MOTION + travel_fields[i]));
	if (DERIVED_BYTE(0x7e) == 1)
		q5_nv_int32(0x375, Q5_I32(Q5_MOTION + 0x148));
	zero_triple(0x9d);
	store_byte(0x370, (Q5_MOTION_FLAGS >> 5) & 1);
	save_words(0x34c, Q5_ROTATION, 9);
	for (int i = 0; i < (int8_t)CONFIG_BYTE(0x74); ++i)
		save_extruder(i);
	if (reset) {
		q5_nv_int32(0x7d, 0);
		q5_nv_int32(0x81, 0);
		q5_store_probe_defaults();
	}
	store_byte(0x69, 16);
	store_byte(Q5_CHECKSUM_OFFSET, q5_settings_checksum());
}

static uint8_t read_byte(unsigned offset) {
	return Q5_U8(Q5_MIRROR + offset);
}

static uint16_t read_short(unsigned offset) {
	return ((const volatile struct Halfword *)(Q5_MIRROR + offset))->bits;
}

static uint32_t read_word(unsigned offset) {
	return ((const volatile struct Word *)(Q5_MIRROR + offset))->bits;
}

static void load_words(unsigned offset, uintptr_t destination, unsigned count) {
	for (unsigned i = 0; i < count; ++i)
		Q5_U32(destination + 4*i) = read_word(offset+4*i);
}

// 0x2f7f0. Limit the bed controller's integral term only in PID mode.
void q5_bed_integral_limits(void) {
	if (CONFIG_BYTE(0x75) != 1 || Q5_U8(Q5_BED + 3) != 1 || Q5_F32(Q5_BED + 0x20) == 0)
		return;
	for (unsigned i = 0; i < 2; ++i)
		Q5_F32(Q5_BED + 0x2c + 4*i) = (Q5_U8(Q5_BED + 0x18 + i) * 10.0f) / Q5_F32(Q5_BED + 0x20);
}

static void load_bed(void) {
	Q5_U8(Q5_BED + 3) = read_byte(0x6a);
	Q5_U8(Q5_BED + 0x18) = read_byte(0x6b);
	Q5_U8(Q5_BED + 0x19) = read_byte(0x7c);
	load_words(0x6c, Q5_BED + 0x1c, 3);
	Q5_U8(Q5_BED + 0x28) = read_byte(0x78);
}

static void load_extruder(unsigned index, unsigned version) {
	uintptr_t tool = Q5_EXTRUDERS + Q5_EXTRUDER_BYTES*index;
	unsigned at = 200 + 100*index;
	q5_watchdog_reload();
	Q5_U32(tool + 0x10) = read_word(at);
	Q5_U32(tool + 0x18) = read_word(at+4);
	Q5_U32(tool + 0x20) = read_word(at+8);
	Q5_U32(tool + 0x1c) = read_word(at+12);
	Q5_U8(tool + 0x33) = read_byte(at+16);
	Q5_U8(tool + 0x48) = read_byte(at+17);
	Q5_U8(tool + 0x49) = read_byte(at+45);
	load_words(at+18, tool + 0x4c, 3);
	Q5_U8(tool + 0x58) = read_byte(at+30);
	load_words(at+31, tool + 4, 2);
	Q5_U16(tool + 0x28) = read_short(at+39);
	Q5_U16(tool + 0x2a) = read_short(at+50);
	Q5_U16(tool + 0x2c) = read_short(at+52);
	if (version >= 2)
		Q5_U8(tool + 0x90) = read_byte(at+54);
	if (version < 13)
		q5_nv_int32(at+90, Q5_I32(tool + 12));
	Q5_U32(tool + 12) = read_word(at+90);
}

static void load_rotation(void) {
	load_words(0x34c, Q5_ROTATION, 9);
	if (q5_float_class(Q5_F32(Q5_ROTATION)) == Q5_NAN) {
		// The fallback matrix is in a separate RAM area beyond the EEPROM buffer.
		for (unsigned i = 0; i < 9; ++i)
			Q5_U32(Q5_ROTATION + 4*i) = Q5_U32(0x2000a758 + 4*i);
	}
	float sum = 0;
	for (unsigned i = 0; i < 9; ++i) {
		float x = Q5_F32(Q5_ROTATION + 4*i);
		sum += q5_float_class(x) == Q5_NAN ? 10.0f : x*x;
	}
	if (sum < 2.7f || sum >= 3.3000002f)
		q5_reset_rotation(0);
	q5_set_autolevel(read_byte(0x370) != 0);
	q5_report_array("Transformation matrix:", (const float *)Q5_ROTATION, 9, 6);
}

static void upgrade_settings(unsigned version) {
	q5_info_line("Protocol version changed, upgrading");
	if (version < 3)
		probe_points(0);
	delta_defaults(version);
	if (version < 8)
		q5_nv_float(0x3a1, 5);
	if (version < 10)
		zero_triple(0x3d0);
	if (version < 11)
		store_byte(0x3dc, 0);
	if (version < 12)
		version_12_defaults();
	if (version < 14)
		q5_nv_int32(0x400, 0);
	if (version < 15)
		store_byte(0x404, 254);
	if (version < 16) {
		zero_triple(0x40c);
		q5_nv_float(0x408, 100);
	}
	q5_settings_store(0);
}

// 0x35cf4. The argument selects whether to reload the extruders as well.
void q5_settings_load(uint8_t load_extruders) {
	unsigned version = read_byte(0x69);
	Q5_U32(0x20000cd0) = read_word(0x4b);
	load_words(0x4f, 0x20000cc8, 2);
	load_words(3, Q5_MOTION + 0x2c, 3);
	load_words(0x0f, Q5_MOTION + 0xac, 3);
	load_words(0x1b, Q5_MOTION + 0xbc, 3);
	Q5_U32(Q5_MOTION + 0x1b8) = read_word(0x27);
	if (CONFIG_BYTE(4) != 3)
		Q5_U32(Q5_MOTION + 0x1bc) = read_word(0x2f);
	load_words(0x33, Q5_MOTION + 0x4c, 3);
	load_words(0x3f, Q5_MOTION + 0x5c, 3);
	if (CONFIG_BYTE(0x75) == 1)
		load_bed();
	for (unsigned i = 0; i < 6; ++i)
		Q5_U32(Q5_MOTION + travel_fields[i]) = read_word(0x85+4*i);
	if (DERIVED_BYTE(0x7e) == 1)
		Q5_U32(Q5_MOTION + 0x148) = read_word(0x375);
	if (version >= 3)
		load_rotation();
	if (load_extruders)
		for (int i = 0; i < (int8_t)CONFIG_BYTE(0x74); ++i)
			load_extruder(i, version);
	if (version != 16)
		upgrade_settings(version);
	Q5_U32(Q5_MOTION + 0x12c) = read_word(0x400);
	q5_update_kinematics();
	q5_bed_integral_limits();
}

// 0x36660. A missing marker and a failed checksum take different reset paths.
void q5_settings_init(void) {
	uint8_t sum = q5_settings_checksum();
	uint8_t previous = read_byte(Q5_CHECKSUM_OFFSET);
	if (read_byte(0) == 1 && sum == previous) {
		q5_settings_load(1);
		return;
	}
	store_byte(0, 1);
	q5_store_probe_defaults();
	q5_settings_store(sum != previous);
}

// 0x34a40. The caller must supply a valid EEPROM offset in P.
// Reload the affected tool records only for the range 200 through 799.
void q5_m206_update(uintptr_t command) {
	enum { X = 8, T = 512, S = 1024, P = 2048 };
	uint16_t fields = Q5_U16(command);
	unsigned at = Q5_U32(command + 0x24);
	if ((fields & (T | P)) == (T | P)) {
		uint8_t type = Q5_U8(command + 0x58);
		if (type == 3 && (fields & X))
			q5_nv_float(at, Q5_F32(command + 0x0c));
		else if (fields & S) {
			int32_t value = Q5_I32(command + 0x20);
			if (type == 0)
				store_byte(at, value);
			else if (type == 1)
				store_short(at, value);
			else if (type == 2)
				q5_nv_int32(at, value);
		}
	}
	q5_refresh_checksum();
	q5_settings_load(at - 200u < 600u);
	q5_select_extruder(Q5_U8(Q5_U32(Q5_HEATERS + 0x24)));
}

static void factory_tool(unsigned index) {
	uintptr_t tool = Q5_EXTRUDERS + index * Q5_EXTRUDER_BYTES;
	unsigned pid = index ? 0x114 : 0x100;
	unsigned pos = index ? 0x14c : 0x140;
	Q5_U32(tool + 0x10) = Q5_U32(Q5_CONFIG + 0x18 + 4*index);
	Q5_U32(tool + 0x18) = Q5_U32(Q5_CONFIG + 0x2c + 4*index);
	Q5_F32(tool + 0x20) = index ? 40.0f : 20.0f;
	Q5_U32(tool + 0x1c) = Q5_U32(Q5_CONFIG + 0x40 + 4*index);
	Q5_U8(tool + 0x33) = CONFIG_BYTE(0x10d + index);
	Q5_U8(tool + 0x48) = CONFIG_BYTE(index ? 0x10f : 0xfe);
	Q5_U8(tool + 0x49) = CONFIG_BYTE(index ? 0x110 : 0xff);
	for (unsigned i = 0; i < 3; ++i)
		Q5_U32(tool + 0x4c + 4*i) = Q5_U32(Q5_CONFIG + pid + 4*i);
	Q5_U8(tool + 0x58) = CONFIG_BYTE(pid + 12);
	Q5_U32(tool + 8) = Q5_U32(Q5_CONFIG + pos + 4);
	Q5_U32(tool + 4) = Q5_U32(Q5_CONFIG + pos);
	Q5_U16(tool + 0x28) = 1;
	Q5_U16(tool + 0x2a) = 150;
	Q5_U16(tool + 0x2c) = 0;
	Q5_U8(tool + 0x90) = 255;
}

static void factory_axes(unsigned target, unsigned source) {
	for (unsigned i = 0; i < 3; ++i)
		Q5_U32(Q5_MOTION + target + 4*i) = Q5_U32(Q5_CONFIG + source + 4*i);
}

// 0x34b06. M502 repeats the probe writes after clearing the rotation.
void q5_factory_reset(void) {
	q5_store_probe_defaults();
	q5_refresh_checksum();
	Q5_U32(0x20000cd0) = 115200;
	Q5_U32(0x20000cc8) = 0;
	Q5_U32(0x20000ccc) = 360000;
	factory_axes(0x2c, 0x0c);
	Q5_STEPS_PER_MM(3) = 1.0f;
	factory_axes(0xac, 0x20);
	factory_axes(0xbc, 0x54);
	Q5_F32(Q5_MOTION + 0x1b8) = 20;
	if (CONFIG_BYTE(4) != 3)
		Q5_F32(Q5_MOTION + 0x1bc) = 0.3f;
	factory_axes(0x4c, 0x34);
	factory_axes(0x5c, 0x48);
	if (CONFIG_BYTE(0x75) == 1) {
		Q5_U8(Q5_BED + 0x19) = 80;
		Q5_F32(Q5_BED + 0x1c) = 196;
		Q5_U8(Q5_BED + 3) = 0;
		Q5_F32(Q5_BED + 0x20) = 33.02f;
		Q5_U8(Q5_BED + 0x18) = 255;
		Q5_U8(Q5_BED + 0x28) = 255;
		Q5_F32(Q5_BED + 0x24) = 290;
	}
	// Configuration has lengths first. EEPROM stores the three origins first.
	for (unsigned i = 0; i < 3; ++i)
		Q5_U32(Q5_MOTION + 0x194 + 8*i) = Q5_U32(Q5_CONFIG + 0x80 + 4*i);
	for (unsigned i = 0; i < 3; ++i)
		Q5_U32(Q5_MOTION + 0x198 + 8*i) = Q5_U32(Q5_CONFIG + 0x8c + 4*i);
	if (DERIVED_BYTE(0x7e) == 1)
		Q5_U32(Q5_MOTION + 0x148) = CONFIG_BYTE(4) == 3 ? Q5_U32(Q5_CONFIG + 0xe4) : 0;
	if ((int8_t)CONFIG_BYTE(0x74) >= 1)
		factory_tool(0);
	if ((int8_t)CONFIG_BYTE(0x74) >= 2)
		factory_tool(1);
	q5_set_autolevel(0);
	q5_reset_rotation(1);
	q5_store_probe_defaults();
	q5_update_kinematics();
	q5_select_extruder(Q5_U8(Q5_U32(Q5_HEATERS + 0x24)));
	q5_bed_integral_limits();
	q5_info_line("Configuration reset to defaults.");
}
