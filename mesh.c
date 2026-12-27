/* Q5 delta only. Use the ABI of the selected target for the vendor calls. */
typedef unsigned char u8;
typedef unsigned short u16;
typedef signed short i16;
typedef unsigned int u32;
#define STAGE __attribute__((noinline,used))
/* Mirror of EEPROM 0x4e0..0x53f. The stock 100-byte table starts at 0x546. */
#ifdef F407
#define EEPROM 0x20007fdcu
#define AXES ((volatile u32 *)0x2000b93cu)
#define MODE ((volatile u8 *)0x20008a00u)
#else
#define EEPROM 0x20009a28u
#define AXES ((volatile u32 *)0x20001f44u)
#define MODE ((volatile u8 *)0x2000a44cu)
#endif
#define SLOT ((volatile u16 *)(EEPROM+0x4e0u))
#define DATA (SLOT+2)
#define MARK 0x3951u
#define BUSY 0x9159u
#define LIMIT 160 /* Reject measured corrections beyond +/- 2 mm. */
#define STEP 1520 /* 19 mm between neighboring nodes at 80 steps/mm. */
extern void write_nv(unsigned offset, const void *buf, unsigned count);
extern void read_nv(unsigned offset, void *buf, unsigned count);
extern void output(const char *msg);
extern void prefix(const char *label, float value, int digits);
extern void suffix(const char *label, float value, int digits);

static int fits(int z) {
	return z >= -LIMIT && z <= LIMIT;
}
static int hardware(void) {
	return *MODE == 3 && AXES[0] == 0x42a00000 &&
		AXES[1] == 0x42a00000 && AXES[2] == 0x42a00000 &&
		*(volatile u32 *)(EEPROM+0x320) == 0 && *(volatile u32 *)(EEPROM+0x324) == 0;
}
#ifdef GRID10
/* A complete GRID10 map looks like a recoverable, uncommitted map to 2.6
 * GRID9. That build can probe again without decoding the new samples. */
#define TEN BUSY
#define COMMITTED TEN
#define SAVING 0xa10au
#define TAG 0x103au
#ifdef COMMUNITY
/* Standard grids 0x1035..3a (including GRID10), edge grids 0x1045..4a. */
static unsigned profile(void) {
	unsigned p = SLOT[47]-0x1030u;
	return (p & ~16u)-5u <= 5u ? p : 0;
}
#define KNOWN_TAG (profile() != 0)
#else
#define KNOWN_TAG (SLOT[47] == TAG)
#endif
static int sample9(unsigned i) {
#else
STAGE int sample_at(unsigned i) {
#endif
	const volatile u8 *p = (const volatile u8 *)DATA;
	return (int)p[i]-(((p[81+i/8]>>(i%8))&1)*256);
}
static u16 check(const volatile u16 *z) {
	u32 sum = 17;
#ifdef COMMUNITY
	/* Read pairs without an index calculation in the print loop. */
	for (unsigned i=0; i<23; ++i) {
		sum = sum*31 + *z++;
		sum = sum*31 + *z++;
	}
#else
#ifdef GRID10
	/* Keep all 46 reads in order, with fewer loop branches. */
	#pragma clang loop unroll_count(8)
#endif
	for (unsigned i=0; i<46; ++i)
		sum = sum*31 + (u16)z[i];
#endif
	return sum;
}
STAGE int valid(void) {
#ifdef GRID10
	return (SLOT[0] == MARK || (SLOT[0] == TEN && KNOWN_TAG &&
		SLOT[46] >= 1 && SLOT[46] <= 3)) && hardware() && SLOT[1] == check(DATA);
#else
	return SLOT[0] == MARK && hardware() && SLOT[1] == check(DATA);
#endif
}
STAGE int ready(void) {
	if (!hardware()) return 0;
	u16 first = SLOT[0];
#ifdef GRID10
	if (first == SAVING) return 1;
#ifdef COMMUNITY
	/* The F103 driver writes the low byte first. Accept a split marker
	 * for a new survey only if the untouched data still match its source.
	 * A split marker never passes valid() or enables interpolation. */
	if (first == 0x390a || first == 0x910a || first == 0xa159 || first == 0xa151)
		return SLOT[1] == check(DATA);
	if (first == 0x000a || first == 0xa100) first = 0;
	if (first == 0xff0a || first == 0xa1ff) first = 65535;
#endif
	if (first == TEN && KNOWN_TAG) return valid();
#endif
	if (first == MARK) return valid();
	if (first == BUSY) return SLOT[1] == 0 || SLOT[1] == 65535 || SLOT[1] == check(DATA) || SLOT[1] == BUSY;
	if (first != 0 && first != 65535) return 0;
	for (int i=1; i<48; ++i)
		if (SLOT[i] != first) return 0;
	return 1;
}
static int put(int i, u16 v) {
	u16 actual = ~v;
	unsigned offset = 0x4e0 + i*2;
	write_nv(offset, &v, 2);
	read_nv(offset, &actual, 2);
	SLOT[i] = actual;
	return actual == v;
}
typedef union { u16 words[46]; u8 bytes[92]; } Record;
#ifdef GRID10
#include "grid10.h"
#else
#define SAVING BUSY
#define COMMITTED MARK
#endif
#ifdef COMMUNITY
STAGE int storemap(const i16 *data,unsigned layout) {
	if ((layout & ~16u)-5u > 5u) return 0;
#else
STAGE int storemap(const i16 *data) {
#endif
	if (!ready()) return 0;
	Record packed;
#ifdef COMMUNITY
	if (!pack10(&packed,data,layout)) return 0;
#elif defined(GRID10)
	if (!pack10(&packed,data)) return 0;
#else
	for (int i=81; i<92; ++i) packed.bytes[i]=0;
	for (int i=0; i<81; ++i) {
		if (!fits(data[i])) return 0;
		packed.bytes[i]=(u8)data[i];
		if (data[i]<0) packed.bytes[81+i/8]|=(u8)(1u<<(i%8));
	}
#endif
	/* A fresh device must have the same blank value in EEPROM and its RAM mirror. */
	for (int i=0; i<48; ++i) {
		u16 actual = ~SLOT[i];
		read_nv(0x4e0+i*2, &actual, 2);
		if (actual != SLOT[i]) return 0;
	}
	if (!put(0, SAVING) || !put(1, BUSY)) return 0;
	for (int i=0; i<46; ++i)
		if (!put(i+2, packed.words[i])) return 0;
	return put(1,check(packed.words)) && put(0,COMMITTED) && valid();
}
#ifndef COMMUNITY
STAGE int finish(i16 *z) {
#ifndef GRID10
	for (int y=0; y<=8; y+=8)
		for (int x=0; x<=8; x+=8) {
			int k=y*9+x, dx=x?-1:1, dy=y?-9:9;
			/* Average the two linear extrapolations, as on the original delta. */
			z[k]=(2*(z[k+dx]+z[k+dy])-z[k+dx*2]-z[k+dy*2])/2;
		}
#endif
	return storemap(z);
}
#endif
#ifndef GRID10
STAGE float coord(int idx) {
	return (float)((idx-4)*19);
}
STAGE void list(void) {
	if (!valid()) {
		output("Q5 9x9: no valid map");
		return;
	}
	for (int x=0; x<9; ++x)
		for (int y=0; y<9; ++y) {
			prefix("G33 X",coord(x),2);
			prefix(" Y",coord(y),2);
			suffix(" Z",(float)sample_at(y*9+x)*0.0125f,3);
		}
}
STAGE void clear(void) {
	i16 z[81];
	for (int i=0; i<81; ++i) z[i]=0;
	output(storemap(z)?"Q5 9x9 reset":"Q5 9x9 reset failed");
}
#endif
static int clamp(int x, int max) {
	if (x<0) return 0;
	if (x>max) return max;
	return x;
}
#ifndef GRID10
STAGE void adjust(float x,float y,float dz) {
	union number { float f; u32 u; };
	/* G33 XYZ and the manual position screen pass a relative correction. */
	if (!valid() || (((union number){dz}).u & 0x7fffffffu)>0x40000000u ||
		(((union number){x}).u & 0x7fffffffu)>0x42c80000u ||
		(((union number){y}).u & 0x7fffffffu)>0x42c80000u) return;
	int ix=clamp(((int)(x*80)+STEP*4+STEP/2)/STEP,8);
	int iy=clamp(((int)(y*80)+STEP*4+STEP/2)/STEP,8);
	i16 z[81];
	for (int i=0; i<81; ++i) z[i]=sample_at(i);
	z[iy*9+ix]+=(int)(dz*80);
	if (!storemap(z)) output("Q5 9x9 edit failed");
}
#endif
STAGE void point(void *context,float x,float y,float dz) {
	(void)context;
	adjust(x,y,dz);
}
static int along(int a,int b,int frac) {
	return a+(b-a)*frac/STEP;
}
STAGE int interpolate(int x,int y) {
	if (!valid()) return 0;
#ifdef GRID10
	if (SLOT[0] == TEN) return lookup10(x,y);
#else
#define sample9 sample_at
#endif
	/* Hold the edge correction beyond the measured square. */
	x=clamp(x+4*STEP,8*STEP);
	y=clamp(y+4*STEP,8*STEP);
	int i=clamp(x/STEP,7),j=clamp(y/STEP,7);
	int k=j*9+i,fx=x-i*STEP,fy=y-j*STEP;
	int z=along(along(sample9(k),sample9(k+1),fx),along(sample9(k+9),sample9(k+10),fx),fy);
	return fits(z)?z:0;
}
