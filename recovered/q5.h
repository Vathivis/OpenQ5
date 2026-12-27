/* Independent models of selected Q5 code paths. These declarations describe
 * logical inputs, not the binary layout of vendor C++ objects. Units are
 * millimetres for plane fitting and motor steps for correction and motion. */
#ifndef Q5_RECOVERED_H
#define Q5_RECOVERED_H

#ifdef Q5_NO_CRT
typedef __INT32_TYPE__ int32_t;
typedef __UINT16_TYPE__ uint16_t;
typedef __UINT8_TYPE__ uint8_t;
#else
#include <stdint.h>
#endif

#ifdef _WIN32
#define API __declspec(dllexport)
#else
#define API
#endif

API int q5_settings_sum(const uint8_t bytes[1100]);
API int q5_endstop_offsets(const float distances[3],uint16_t out[3]);
API int q5_probe_plane(const float xyz[9],float plane[3],float basis[9]);
API void q5_fill_corners(int32_t z[25]);
API int q5_correction(const int32_t z[25],int x,int y,int h,int pitch,int start,int stop);
API int q5_update_due(int32_t cache[3],int z);
API int q5_towers(const int32_t centers[6],int rod,int x,int y,int z,int minimum,
	int single,int probing,int32_t output[3]);
#endif
