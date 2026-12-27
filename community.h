/* F103 only. A low nibble holds the width. Bit 4 moves the second ring
 * to 89 mm. The committed record is the only source of geometry at print time. */
#include "config.h"

/* Downward probe searches only. The stock code requests twice the full
 * Z range. Keep a little more than the maximum accepted +/-2 mm sample
 * below the configured trigger height. Leave four steps for rounding and
 * sampling. An invalid starting position must never request movement. */
extern void probe_move(int x,int y,int z,int e,float speed,int wait,int endstops,int flags);

STAGE int probe_floor(void) {
	union value { float height; u32 bits; };
	union value probe={*(const volatile float *)(EEPROM+0x328)};
	if (probe.bits>0x43520000 || *(const volatile u8 *)0x2000a504u!=1) return 0;
	return (int)(probe.height*80.0f)-(LIMIT+4);
}

STAGE int checked_floor(void) {
	/* TIM2 selects the delta handler only for the exact value one. */
	if (!hardware() || *(const volatile u8 *)0x2000a622u!=1) return 0;
	int stop=probe_floor();
	return stop>0 ? stop : 0;
}

STAGE int drop_distance(void) {
	int stop=checked_floor();
	u32 position=*(const volatile u32 *)0x20001facu;
	u32 distance=position-(u32)stop;
	return stop && distance<=600 ? (int)distance : 0;
}

STAGE void start_drop(int distance) {
	probe_move(0,0,-distance,0,*(const volatile float *)(EEPROM+0x32c),1,1,1);
}

STAGE void bounded_drop(void) {
	volatile u8 *const flags=(volatile u8 *)0x20002024u;
	volatile int *const remaining=(volatile int *)0x20002080u;
	*remaining=-1;
	int distance=drop_distance();
	if (distance) {
		*flags|=0x40;
		start_drop(distance);
	}
	*flags&=~0x40;
}

/* probe_start only lowers the tool if Z is high. A lower start would
 * combine the lift with the first XY move. Check the planned Z in steps. */
STAGE int safe_start(void) {
	int stop=checked_floor();
	int z=*(const volatile int *)0x20001facu;
	return stop && !*(const volatile u8 *)0x2000cda8u && z>=stop+(LIMIT+4)+5*80;
}

STAGE float coord(int x,int y,unsigned layout) {
	int n=(layout&15)-1;
	int i=2*x-n, j=2*y-n;
	int a=__builtin_abs(i), b=__builtin_abs(j);
	int k=a>b?a:b;
	if (!k) return 0;
	/* Find floor(|i| * radius / hypot(i,j)) in motor steps. Compare
	 * squares so no floating-point rounding can move a node outward.
	 * The largest numerator is 9*9*7600 and each result fits 13 bits. */
	int edge=(layout&16) && k<n;
	int d=edge?n-2:n;
	u32 numerator=a*k*(edge?7120:7600);
	u32 divisor=d*d*(i*i+j*j);
	typedef unsigned long long u64;
	u64 square=(u64)numerator*numerator;
	int s=0;
	for (int bit=4096; bit; bit>>=1) {
		int t=s|bit;
		if ((u64)(t*t)*divisor<=square) s=t;
	}
	return (float)(i<0?-s:s)*0.0125f;
}

static unsigned radius(int x,int y) {
	u32 n=(u32)x*x+(u32)y*y;
	if (!n) return 0;
	if (n>=7600u*7600u) return 7600;
	u32 r=1u<<(16-__builtin_clz(n)/2);
	for (;;) {
		u32 t=(r+n/r)/2;
		if (t>=r) return r;
		r=t;
	}
}

/* Use equal spacing through 89 mm, then one narrow interval to 95 mm. */
static int span(unsigned r,unsigned layout) {
	unsigned half=((layout&15)-1)*64;
	if (layout&16) {
		/* Truncating both coordinates inward can reduce floor(radius)
		 * by two steps. The narrow outer interval would lose one unit. */
		if (r>=7598) return half;
		if (r>=7120) return half-128+((r-7120)*128+240)/480;
		return (r*(half-128)+3560)/7120;
	}
	return (r*half+3800)/7600;
}

static int axis(int x,int extent,int s,int center) {
	int d=(__builtin_abs(x)*s+extent/2)/extent;
	return x<0?center-d:center+d;
}

STAGE int logical(int x,int y,unsigned layout,int *uv) {
	int n=layout&15, center=(n-1)*64;
	int ax=__builtin_abs(x), ay=__builtin_abs(y);
	int extent=ax>ay?ax:ay;
	if (!extent) extent=1;
	int s=span(radius(x,y),layout);
	uv[0]=axis(x,extent,s,center);
	uv[1]=axis(y,extent,s,center);
	return n;
}

static int mix(int a,int b,int f) {
	return a+(((b-a)*f+64)>>7);
}

STAGE int lookup10(int x,int y) {
	int uv[2];
	int n=logical(x,y,profile(),uv);
	int i=uv[0]>>7, j=uv[1]>>7;
	if (i==n-1) i--;
	if (j==n-1) j--;
	int k=i+j*n, f=uv[0]-i*128;
	int a=mix(sample_at(k),sample_at(k+1),f);
	int b=mix(sample_at(k+n),sample_at(k+n+1),f);
	int z=mix(a,b,uv[1]-j*128);
	return fits(z)?z:0;
}

/* Stock G33 L prints columns, with the five rows unrolled. Reuse its
 * entry point and keep the original units for each drive mode. */
static const volatile float *const units=(const volatile float *)0x20001f54u;

static __attribute__((noinline)) float legacy_axis(const int *state,int axis,int i) {
	if (*MODE==3) return (i*state[2]-state[3])*units[2];
	return (i*state[4+2*axis]+state[5+2*axis])*units[axis];
}

STAGE void legacy_list(const int *state) {
	struct __attribute__((packed)) Sample { int steps; };
	const volatile struct Sample *z=(const volatile struct Sample *)(EEPROM+0x546);
	for (int x=0; x<5; ++x)
		for (int y=0; y<5; ++y) {
			prefix("G33 X",legacy_axis(state,0,x),2);
			prefix(" Y",legacy_axis(state,1,y),2);
			suffix(" Z",z[y*5+x].steps*units[2],3);
		}
}

STAGE void list(void) {
	if (!valid()) {
		output("Q5: no valid map");
		return;
	}
	unsigned layout=SLOT[0]==TEN?profile():0;
	int n=layout?(layout&15):9;
	for (int x=0; x<n; ++x)
		for (int y=0; y<n; ++y) {
			prefix("G33 X",layout?coord(x,y,layout):(float)((x-4)*19),4);
			prefix(" Y",layout?coord(y,x,layout):(float)((y-4)*19),4);
			int z=layout?sample_at(y*n+x):sample9(y*n+x);
			suffix(" Z",(float)z*0.0125f,3);
		}
}

int storemap(const i16 *data,unsigned layout);

STAGE void clear(void) {
	i16 z[100];
	for (int i=0; i<100; ++i) z[i]=0;
	output(storemap(z,previous())?"Q5 reset":"Q5 reset failed");
}

STAGE void adjust(float x,float y,float dz) {
	union number { float f; u32 u; };
	if (!valid() || SLOT[0]!=TEN || (((union number){dz}).u&0x7fffffffu)>0x40000000u ||
		(((union number){x}).u&0x7fffffffu)>0x42c80000u ||
		(((union number){y}).u&0x7fffffffu)>0x42c80000u) return;
	unsigned layout=profile();
	int uv[2];
	int n=logical((int)(x*80),(int)(y*80),layout,uv);
	i16 z[100];
	for (int i=0; i<n*n; ++i) z[i]=sample_at(i);
	z[((uv[1]+64)>>7)*n+((uv[0]+64)>>7)]+=(int)(dz*80);
	if (!storemap(z,layout)) output("Q5 edit failed");
}
