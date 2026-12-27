.syntax unified
.cpu cortex-m3
.thumb

/* Each section replaces one contiguous sequence. The linker resolves all
 * calls against the image-specific address map emitted by optimize.py. */
.macro site name
	.section .site.\name,"ax",%progbits
	.balign 2
.endm

.macro single name
	site \name
	bl tower_sqrtf
.endm

.macro wide name, stack=0
	site \name
	.if \stack
	ldrd r2,r3,[sp,#0x88]
	.else
	mov r2,r8
	mov r3,r9
	.endif
	bl tower_height
	b.w resume_\name
.endm

single s1
single s2
single s3
single s4
single s5
single s6
single s7
single s8
single s9
wide d1
wide d2
wide d3
wide d4
wide d5
wide d6
wide d7,1
wide d8,1
wide d9,1

site check
	b.w fast_check
site begin
	b.w survey_with_progress
site accepted
	bl count_point

.section .text.count_point,"ax",%progbits
.thumb_func
count_point:
	strh.w r0,[r1,r9,lsl #1]
	mov r0,r6
	mov r1,r7
	b.w sample_accepted
