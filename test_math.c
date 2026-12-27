/* Standalone host check. No vendor firmware or board I/O is linked. */
#include "motion.c"

#if defined(_MSC_VER) && defined(Q5_NO_CRT)
int _fltused = 0;
#endif

typedef unsigned long long u64;
u32 original_sqrtf(u32 x) { (void)x; return 0; }
double original_sqrt(double x) { (void)x; return 0; }

int main(void) {
	/* Both exponent parities and all possible 23-bit fraction fields.
	 * A correct result lies strictly between the two half-step boundaries.
	 * The scaled integer radicand cannot equal an odd square. */
	for (u32 bits = 127u << 23; bits < (129u << 23); ++bits) {
		u32 mantissa = 0x800000 | (bits & 0x7fffff);
		u64 four_n = (u64)mantissa << (25 + ((bits >> 23) == 128));
		u32 value = tower_sqrtf(bits);
		if (value < (127u << 23) || value > (128u << 23))
			return 1;
		u64 twice = 2ull * (value - (126u << 23));
		if ((twice-1)*(twice-1) >= four_n || (twice+1)*(twice+1) <= four_n)
			return 2;
	}
	for (u32 h = 1; h <= 46340; ++h) {
		u32 n = h*h;
		if (root(n-1) != h-1 || root(n) != h || root(n+1) != h)
			return 3;
		if (tower_height(n-1, -(double)h) != (h == 1 ? -1 : 0) ||
			tower_height(n, -(double)h-1) != -1 || tower_height(n+1, -(double)h-1) != 0)
			return 4;
	}
	return 0;
}
