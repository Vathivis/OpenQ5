.syntax unified
.cpu cortex-m4
.fpu fpv4-sp-d16
.thumb
.macro fn name
	.section .text.\name,"ax",%progbits
	.balign 2
	.global \name
	.thumb_func
\name:
.endm

fn list_call
	bl report
fn reset_call
	bl clear
fn begin
	bl preflight
fn frame
	sub sp,#176
fn probes
	b.w start_grid
fn index9
	add.w r8,r5,r5,lsl #3
	add r8,r6
	b.w convert_steps
fn capture
	b.w save_sample
fn unframe
	add sp,#176
fn select_map
	b.w lookup
fn edit_point
	b.w point

/* The F407 version uses the hard-float ABI. s16/s19 hold the next
 * target and s17/s18 contain the original height and probe correction.
 * Keep the original motion call, probe call and step conversion. */
fn preflight
	push {r4,lr}
	bl ready
	cmp r0,#0
	pop {r4,lr}
	bne.w survey
	bx lr

fn start_grid
	movs r5,#8
row:
	movs r6,#0
column:
	cmp r6,#0
	it ne
	cmpne r6,#8
	bne sample
	cmp r5,#0
	it ne
	cmpne r5,#8
	beq next_sample
sample:
	mov r0,r6
	bl coord
	vmov.f32 s19,s0
	mov r0,r5
	bl coord
	vmov.f32 s16,s0
	b.w motion
	.global save_sample
	.thumb_func
save_sample:
	add r0,r1,#160
	cmp r0,#320
	bhi.w fail
	add r0,sp,#8
	strh.w r1,[r0,r8,lsl #1]
next_sample:
	adds r6,#1
	cmp r6,#9
	blt column
	subs r5,#1
	bpl row
	bl probe_end
	movs r0,#0
	bl restore
	add r0,sp,#8
	bl finish
	cmp r0,#0
	beq.w unframe
	bl list
	b.w activate

fn lookup
	ldr r0,=0x200084bc
	ldrh r0,[r0]
	movw r1,#0x3951
	cmp r0,r1
	beq dense
	movw r1,#0x9159
	cmp r0,r1
	beq dense
	ldr r0,=0x200089fc
	b.w original_lookup
dense:
	mov r0,r6
	mov r1,r7
	bl interpolate
	b.w fade
	.ltorg

fn report
	ldr r1,=0x200084bc
	ldrh r1,[r1]
	movw r2,#0x3951
	cmp r1,r2
	beq.w list
	movw r2,#0x9159
	cmp r1,r2
	beq.w list
	b.w legacy_list
	.ltorg

	.section .rodata.build,"a",%progbits
	.global identity
identity:
	.asciz "FIRMWARE_NAME:Robin Q5-2.6-GRID9-F407"

/* Keep the user's existing configuration. The About screen has already cleared
 * its 201-byte buffer. Copy the build label, including its terminator. */
fn about_call
	bl about
fn about
	ldr r1,=version_text
	movs r2,#0
1:
	ldrb r3,[r1,r2]
	strb r3,[r0,r2]
	adds r2,#1
	cmp r3,#0
	bne 1b
	bx lr
	.ltorg
