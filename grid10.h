/* F103 GRID10. Logical coordinates are odd integers from -9 through +9.
 * Each square ring maps to a circle of radius 95 * max(|i|,|j|) / 9 mm.
 * Positive X in steps, rounded inward. The host checks every table entry. */
#ifndef COMMUNITY
static const u16 steps[5][5] = {
	{597,801,828,835,839},
	{2403,1791,2172,2328,2403},
	{4140,3620,2985,3435,3690},
	{5851,5433,4810,4179,4665},
	{7553,7209,6643,5999,5374}
};
STAGE float coord(int x,int y) {
	int v=steps[x<5?4-x:x-5][y<5?4-y:y-5];
	return (float)(x<5?-v:v)*0.0125f;
}
#endif

/* Preserve the 96-byte reservation. 700 bits of samples, then scale and
 * format tag. Choose the smallest scale that fits the full survey. */
#ifdef COMMUNITY
static int pack10(Record *p,const i16 *z,unsigned layout) {
	int n=layout&15;
	int count=n*n;
#else
static int pack10(Record *p,const i16 *z) {
	const int count=100;
#endif
	int scale=1;
	for (int i=0; i<count; ++i) {
		int a=__builtin_abs(z[i]);
		if (a>LIMIT) return 0;
		if (a>63*scale) scale=a>126?3:2;
	}
	for (int i=0; i<44; ++i) p->words[i]=0;
	for (int i=0; i<count; ++i) {
		int v=z[i], j=i*7/8;
		int n=(v+(v<0?-scale/2:scale/2))/scale;
		unsigned bits=(unsigned)(n+64)<<(i*7%8);
		p->bytes[j]|=(u8)bits;
		p->bytes[j+1]|=(u8)(bits>>8);
	}
	p->words[44]=scale;
#ifdef COMMUNITY
	p->words[45]=0x1030u+layout;
#else
	p->words[45]=TAG;
#endif
	return 1;
}
STAGE int sample_at(unsigned i) {
	const volatile u8 *p=(const volatile u8 *)DATA+i*7/8;
	int n=((p[0]|(p[1]<<8))>>(i*7%8))&127;
	return (n-64)*SLOT[46];
}

#ifdef COMMUNITY
#include "community.h"
#else
/* Invert the ring transform. One cell is 128 units. At the rim hold the
 * correction on the same ray. The origin lies between four inner nodes. */
static int axis10(int v,int extent,int r) {
	int n=(__builtin_abs(v)*r+extent/2)/extent;
	return v<0?576-n:576+n;
}
STAGE void logical(int x,int y,int *u,int *v) {
	int ax=__builtin_abs(x), ay=__builtin_abs(y);
	int extent=ax>ay?ax:ay;
	if (!extent) extent=1;
	u32 n=(u32)x*x+(u32)y*y;
	u32 r=7600;
	if (n && n<7600u*7600u) {
		r=1u<<(16-__builtin_clz(n)/2);
		for (;;) {
			u32 t=(r+n/r)/2;
			if (t>=r) break;
			r=t;
		}
	}
	int span=n?(r*576+3800)/7600:0;
	*u=axis10(x,extent,span);
	*v=axis10(y,extent,span);
}
static int mix10(int a,int b,int f) {
	return a+(((b-a)*f+64)>>7);
}
STAGE int lookup10(int x,int y) {
	int u,v;
	logical(x,y,&u,&v);
	int i=u<1152?u>>7:8, j=v<1152?v>>7:8;
	int k=i+j*10, f=u-i*128;
	int a=mix10(sample_at(k),sample_at(k+1),f);
	int b=mix10(sample_at(k+10),sample_at(k+11),f);
	int z=mix10(a,b,v-j*128);
	return fits(z)?z:0;
}

int storemap(const i16 *data);
STAGE void list(void) {
	if (!valid()) {
		output("Q5: no valid map");
		return;
	}
	int n=SLOT[0]==TEN?10:9;
	for (int x=0; x<n; ++x)
		for (int y=0; y<n; ++y) {
			prefix("G33 X",n==10?coord(x,y):(float)((x-4)*19),4);
			prefix(" Y",n==10?coord(y,x):(float)((y-4)*19),4);
			int z=n==10?sample_at(y*10+x):sample9(y*9+x);
			suffix(" Z",(float)z*0.0125f,3);
		}
}
STAGE void clear(void) {
	i16 z[100];
	for (int i=0; i<100; ++i) z[i]=0;
	output(storemap(z)?"Q5 10x10 reset":"Q5 10x10 reset failed");
}
STAGE void adjust(float x,float y,float dz) {
	union number { float f; u32 u; };
	if (!valid() || SLOT[0]!=TEN || (((union number){dz}).u&0x7fffffffu)>0x40000000u ||
		(((union number){x}).u&0x7fffffffu)>0x42c80000u ||
		(((union number){y}).u&0x7fffffffu)>0x42c80000u) return;
	int u,v;
	logical((int)(x*80),(int)(y*80),&u,&v);
	i16 z[100];
	for (int i=0; i<100; ++i) z[i]=sample_at(i);
	z[((v+64)>>7)*10+((u+64)>>7)]+=(int)(dz*80);
	if (!storemap(z)) output("Q5 10x10 edit failed");
}
#endif
