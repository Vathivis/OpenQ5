/* Q5 F103 application 2.5. Physical offsets refer to the unmodified file.
 * The reference implementation is compiled separately from the patch. */
#include "q5.h"

#if defined(_WIN32) && defined(Q5_NO_CRT)
int _fltused;
#endif

/* 0x37db0. The stored checksum itself is excluded. */
int q5_settings_sum(const uint8_t bytes[1100]) {
	unsigned sum=0;
	for (unsigned i=0; i<0x44c; ++i)
		if (i!=0x68) sum+=bytes[i];
	return sum&255;
}

/* 0x2ce28, final G333 batch. Distances are the three reported G30 values.
 * A tied minimum produces no M206 commands, even when one value is higher. */
int q5_endstop_offsets(const float distances[3],uint16_t out[3]) {
	for (int i=0; i<3; ++i) {
		if (distances[i]<distances[(i+1)%3] && distances[i]<distances[(i+2)%3]) {
			for (int j=0; j<3; ++j)
				out[j]=(uint16_t)((distances[j]-distances[i])*100.0f);
			return 1;
		}
	}
	return 0;
}

static void normalize(float v[3]) {
	float length=__builtin_sqrtf((v[0]*v[0]+v[1]*v[1])+v[2]*v[2]);
	for (int i=0; i<3; ++i) v[i]/=length;
}

/* 0x31b94, 0x33904. Q5 three-point mode. Fit distance = ax + by + c.
 * Preserve the single-precision intermediate sums and the subtraction
 * of two plane heights one millimetre apart in the original G32 routine. */
int q5_probe_plane(const float xyz[9],float plane[3],float basis[9]) {
	float sx=0,sy=0,sz=0,xx=0,xy=0,yy=0,xz=0,yz=0;
	for (int i=0; i<3; ++i) {
		float x=xyz[3*i],y=xyz[3*i+1],z=xyz[3*i+2];
		xx+=x*x;
		xy+=x*y;
		yy+=y*y;
		sx+=x;
		sy+=y;
		xz+=x*z;
		yz+=y*z;
		sz+=z;
	}
	float aa=3*yy-sy*sy,ab=sx*sy-3*xy,ac=xy*sy-yy*sx;
	float bb=3*xx-sx*sx,bc=xy*sx-xx*sy,cc=yy*xx-xy*xy;
	float det=(xy*ab+xx*aa)+sx*ac;
	if (det==0) return 0;
	plane[0]=((yz*ab+sz*ac)+xz*aa)/det;
	plane[1]=((yz*bb+sz*bc)+xz*ab)/det;
	plane[2]=((yz*bc+sz*cc)+xz*ac)/det;
	float *vx=basis,*vy=basis+3,*normal=basis+6;
	normal[0]=(plane[0]+plane[2])-plane[2];
	normal[1]=(plane[1]+plane[2])-plane[2];
	normal[2]=1;
	normalize(normal);
	vx[0]=1;
	vx[1]=0;
	vx[2]=-normal[0]/normal[2];
	normalize(vx);
	for (int i=0; i<3; ++i) {
		int j=(i+1)%3,k=(i+2)%3;
		vy[i]=normal[j]*vx[k]-normal[k]*vx[j];
	}
	normalize(vy);
	return 1;
}

/* 0x1a016. Stock G33 extrapolates once along each edge and averages
 * the two results. The conversion to an integer truncates toward zero. */
void q5_fill_corners(int32_t z[25]) {
	for (int x=0; x<=4; x+=4)
		for (int y=0; y<=4; y+=4) {
			int k=x+5*y,dx=x?-1:1,dy=y?-5:5;
			z[k]=(2*(z[k+dx]+z[k+dy])-z[k+2*dx]-z[k+2*dy])/2;
		}
}

static int blend(int left,int right,int pos,int pitch) {
	return left+(right-left)*pos/pitch;
}

/* 0x1a534. Stock delta mode. The caller handles the enable and inhibit
 * bits. The indices saturate but the distances can exceed a cell width. */
int q5_correction(const int32_t z[25],int x,int y,int h,int pitch,int start,int stop) {
	if (h>stop) return 0;
	x+=2*pitch;
	y+=2*pitch;
	int i=x<0?0:x>=4*pitch?3:x/pitch;
	int j=y<0?0:y>=4*pitch?3:y/pitch;
	int k=5*j+i;
	int low=blend(z[k],z[k+1],x-i*pitch,pitch);
	int high=blend(z[k+5],z[k+6],x-i*pitch,pitch);
	int value=blend(low,high,y-j*pitch,pitch);
	if (h<=start || h<1) return value;
	return (int)((float)value*(stop-h)/(stop-start));
}

/* 0x1e580. Cache fields at 0x20002878 are age, last Z, correction.
 * The caller writes cache[2] from q5_correction when this returns one. */
int q5_update_due(int32_t cache[3],int z) {
	if (++cache[0]<15 && cache[1]==z) return 0;
	cache[0]=0;
	cache[1]=z;
	return 1;
}

/* 0x1e5b2 and 0x1e780. q5_towers takes an already corrected Z and the
 * nominal common rod length. Target the coordinates and limits of a Q5. */
int q5_towers(const int32_t centers[6],int rod,int x,int y,int z,int minimum,
		int single,int probing,int32_t output[3]) {
	for (int i=0; i<3; ++i) {
		int dx=centers[i*2]-x,dy=centers[i*2+1]-y;
		if (single) {
			float d=((float)(rod*rod)-(float)dy*dy)-(float)dx*dx;
			if (d<0) return 0;
			output[i]=(int)__builtin_floor((double)__builtin_sqrtf(d)+0.5+z);
		} else {
			double d=(double)rod*rod-(double)dy*dy-(double)dx*dx;
			if (d<0) return 0;
			output[i]=(int)(__builtin_sqrt(d)+z);
		}
		if (output[i]<minimum && !probing) return 0;
	}
	return 1;
}
