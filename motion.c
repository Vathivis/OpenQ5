/* F103 soft-float ABI. These helpers apply only at the identified tower sites. */
typedef unsigned int u32;
typedef unsigned short u16;
extern u32 original_sqrtf(u32 bits);
extern double original_sqrt(double value);

/* Positive normal binary32. Use the vendor path for every other bit pattern.
 * Normalize so the target mantissa is sqrt(n * 2^23) in [2^23, 2^24).
 * First solve at 16 bits, then refine at 24 bits. All products use unsigned
 * wrap where only the low 32 bits of the difference are needed. */
u32 tower_sqrtf(u32 bits) {
	u32 e = bits >> 23;
	if (e - 1 >= 254)
		return original_sqrtf(bits);
	u32 n = (bits & 0x7fffff) | 0x800000;
	if (!(e & 1))
		n <<= 1;
	u32 a = n << 7;
	u32 s = (65536u + (a >> 16)) >> 1;
	for (unsigned i = 0; i < 3; ++i)
		s = (s + a / s) >> 1;
	int residual = (int)(a - s*s);
	u32 y = (s << 8) + residual * 128 / (int)s;
	/* Compare to the two half-integer boundaries without a 64-bit divide. */
	int r = (int)((n << 23) - y*y);
	if (r > (int)y)
		++y;
	else if (r <= -(int)y)
		--y;
	return (((e + 125) >> 1) << 23) + y;
}

/* Return floor(sqrt(n)). Start at a power of two above the root.
 * The stopping test also covers values one below a perfect square. */
static u32 root(u32 n) {
	if (!n)
		return 0;
	u32 s = 1u << (16 - __builtin_clz(n)/2);
	for (;;) {
		u32 next = (s + n/s) >> 1;
		if (next >= s)
			return s;
		s = next;
	}
}

/* The double path subtracts squared integer step counts from an unsigned
 * squared rod length. Both arguments are exact integers at these sites.
 * Keep the original result for the large values near conversion limits. */
int tower_height(double squared, double offset) {
	union { double d; u32 w[2]; } a = {squared}, z = {offset};
	if (a.w[1] >= 0x41e00000 || (z.w[1] & 0x7fffffff) >= 0x41d00000)
		return (int)(original_sqrt(squared) + offset);
	u32 n = (int)squared;
	u32 h = root(n);
	int result = (int)offset + (int)h;
	/* The original conversion truncates toward zero, even below Z zero. */
	return result + (result < 0 && h*h != n);
}

/* Retain the complete 46-word check on every lookup, including volatile
 * read order. Share loop control across eight consecutive words. */
u16 fast_check(const volatile u16 *data) {
	u32 sum = 17;
	#pragma clang loop unroll(disable)
	for (unsigned i = 0; i < 40; i += 8) {
		#pragma clang loop unroll(full)
		for (unsigned j = 0; j < 8; ++j)
			sum = sum*31 + data[i+j];
	}
	#pragma clang loop unroll(full)
	for (unsigned i = 40; i < 46; ++i)
		sum = sum*31 + data[i];
	return sum;
}
