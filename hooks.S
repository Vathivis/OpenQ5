.syntax unified
.cpu cortex-m3
.thumb
#ifdef GRID10
#define FRAME_SIZE 236
#define WIDTH 10
#else
#define FRAME_SIZE 204
#define WIDTH 9
#endif
.macro fn name
	.section .text.\name,"ax",%progbits
	.balign 2
	.global \name
	.thumb_func
\name:
.endm

fn begin
	b.w preflight

fn preflight
#ifdef COMMUNITY
	/* Keep one immutable layout in the caller frame. The stock prologue
	 * saves nine registers and reserves FRAME_SIZE bytes below this. */
	push {r0,r1,r4,lr}
	bl ready
	cbz r0,unsafe_start
	bl safe_start
	cbnz r0,check_file
unsafe_start:
	ldr r0,=check_error
	bl output
	movs r0,#0
	b refuse
check_file:
	bl configured
	cbz r0,refuse
	str r0,[sp,#4]
	ldr r0,[sp]
	bl survey
	/* Only an attempted survey can trigger the fatal response.
	 * On failure R1 carries the original "G33 failed!" string. */
	ldr r1,=0x08078730
	b complete
refuse:
	movs r1,#0
complete:
	add sp,#8
	pop {r4,pc}
	.ltorg

fn survey_error
	/* A refusal skips the fatal stop. Both paths cancel the macro. */
	mov r0,r1
	.short 0xb118 /* cbz r0, 0x11ca0 */

fn level_error
	b.w cancel_level

/* Preserve the fatal reason until M999. The stock G30 and G32/G33
 * handlers clear it immediately after printing the error. Keep their
 * following cleanup code, including the G30 menu buffer reset. */
fn latch_probe
	nop.w
fn latch_level
	nop.w

/* The relative lift uses the last G-code coordinates, which can differ
 * from the probe position. Go directly to wait_motion in fatal_stop.
 * The caller still records the reason and checks for an active SD job.
 * Pass zero to stop_machine to request both motor and heater shutdown.
 * The stock M999 S test command also uses this same fatal path. */
fn skip_recovery_move
	.short 0xe012 /* b.n 0x29b80 from 0x29b58 */
fn stop_heaters
	movs r0,#0

fn cancel_level
	/* Only detach the automatic menu buffer. Leave the file stream,
	 * other command sources and any active G333 service alone. */
	ldr r1,=0x200028a0
	ldr r2,[r1]
	ldr r3,=0x20001974
	subs r2,r2,r3
	cmp r2,#201
	bhs 1f
	ldr r2,=0x2000ce80
	str r2,[r1]
	ldr r1,=0x20002302
	movs r2,#0
	strb r2,[r1]
1:
	b.w level_return
	.ltorg

	.section .rodata.check_error,"a",%progbits
check_error:
	.asciz "Q5 setup error"

fn query_call
	bl query_config

fn menu_call
	b.w check_menu
fn check_menu
	bl checked_floor
	cmp r0,#0
	beq.w menu_error
	b.w menu_gate

/* Preserve the tower pointer loaded by each inlined plane measurement.
 * The next stock instruction reads the remaining search steps. */
.macro plane_call label
fn \label
	bl bounded_drop
	b.w \label\()_return
.endm
plane_call plane_a
plane_call plane_b
plane_call plane_c
plane_call plane_d
plane_call plane_e
plane_call plane_f
plane_call plane_g

/* Other plane measurements and the shared G30/G33 measurement. */
.macro drop_call label
fn \label
	bl bounded_drop
.endm
drop_call drop_4
drop_call drop_measure

/* Confirmation of automatic leveling. The unmodified macro starts G28
 * and G333 before G33 can reject a bad card. On a file error, clear
 * the pending button state and return through the normal screen code
 * without reading or publishing the macro. G33 checks the file again. */
fn menu_gate
	bl configured
	cmp r0,#0
	beq.w menu_abort
	ldr r6,=0x20001974
	b.w menu_resume
	.ltorg
fn menu_error
	ldr r0,=check_error
	bl output
	movs r0,#0
	b.w menu_abort
	.ltorg
fn menu_abort
	ldr r1,=0x20002302
	strb r0,[r1]
	b.w menu_return
	.ltorg

fn query_config
	/* M115 has already printed the firmware identity. Reproduce the
	 * displaced EEPROM load into R4. Only S1 requests a fresh SD read. */
	ldr r4,=0x20009a28
	ldrh r0,[r7]
	lsls r0,r0,#21
	bpl ordinary
	ldr r0,[r7,#32]
	cmp r0,#1
	beq.w configured
ordinary:
	bx lr
	.ltorg
#define LAYOUT_OFFSET (FRAME_SIZE+36+4)
#else
	push {r4,lr}
	mov r4,r0
	bl ready
	cbz r0,refuse
	mov r0,r4
	pop {r4,lr}
	b.w survey
refuse:
	pop {r4,pc}
#endif

/* Stock locals occupy 36 bytes. Preserve the stock stack alignment. */
fn frame
	sub sp,#FRAME_SIZE

fn probes
#ifdef COMMUNITY
	ldrb r7,[sp,#LAYOUT_OFFSET]
	and r7,r7,#15
	subs r7,#1
#else
	movs r7,#(WIDTH-1)
#endif
	mov r0,r6
	bl __aeabi_i2f
	str r0,[sp,#32]
row:
	movs r6,#0
#ifdef COMMUNITY
	ldr r2,[sp,#LAYOUT_OFFSET]
	and r0,r2,#15
	mul r9,r7,r0
column:
	mov r0,r6
	mov r1,r7
	bl coord
	mov r11,r0
	mov r0,r7
	mov r1,r6
	ldr r2,[sp,#LAYOUT_OFFSET]
#elif defined(GRID10)
	movs r0,#10
	mul r9,r7,r0
column:
	mov r0,r6
	mov r1,r7
	bl coord
	mov r11,r0
	mov r0,r7
	mov r1,r6
#else
	add r9,r7,r7,lsl #3
column:
	cmp r6,#0
	it ne
	cmpne r6,#8
	bne sample
	cmp r7,#0
	it ne
	cmpne r7,#8
	beq.w advance
sample:
	mov r0,r6
	bl coord
	mov r11,r0
	mov r0,r7
#endif
	bl coord
	b.w motion

/* The stock delta queue error branch printed a warning and continued.
 * Redirect it from 0x1a010 to the normal probe failure exit at 0x1a032. */
fn failed_move
	.short 0xe00f

fn failed_frame
	add sp,#FRAME_SIZE

fn capture
	add r1,r0,#160
	cmp r1,#320
	bhi.w fail
	add r1,sp,#36
	strh.w r0,[r1,r9,lsl #1]
	.global advance
	.thumb_func
advance:
	adds r6,#1
	add.w r9,r9,#1
#ifdef COMMUNITY
	ldr r2,[sp,#LAYOUT_OFFSET]
	and r1,r2,#15
	cmp r6,r1
#else
	cmp r6,#WIDTH
#endif
	blt.w column
	subs r7,#1
	bpl.w row
	bl probe_end
	movs r0,#0
	bl restore
	add r0,sp,#36
#ifdef COMMUNITY
	ldr r1,[sp,#LAYOUT_OFFSET]
	bl storemap
#else
	bl finish
#endif
	cbz r0,abort
	bl list
	b.w activate
abort:
	movs r0,#0
	b.w failed_frame

fn normal_frame
	add sp,#FRAME_SIZE

fn select_map
	b.w lookup

/* Preserve the native 5x5 lookup until the first successful calibration.
 * Keep the existing enable checks and Z fade on both paths. */
fn lookup
	ldr r7,=0x20009f08
	ldrh r0,[r7]
#ifdef GRID10
	cbz r0,legacy
	movw r7,#0xffff
	cmp r0,r7
	bne dense
legacy:
#else
	movw r7,#0x3951
	cmp r0,r7
	beq dense
	movw r7,#0x9159
	cmp r0,r7
	beq dense
#endif
	ldr r7,=0x2000a448
	b.w original_lookup
dense:
	mov r0,r1
	mov r1,r2
	bl interpolate
	mov lr,#0
	b.w fade
	.ltorg

fn list_call
	bl report
fn reset_call
#ifdef COMMUNITY
	b.w clear
#else
	bl clear
#endif
fn report
	ldr r1,=0x20009f08
	ldrh r1,[r1]
#ifdef GRID10
	cbz r1,legacy_report
	movw r2,#0xffff
	cmp r1,r2
	bne.w list
legacy_report:
#else
	movw r2,#0x3951
	cmp r1,r2
	beq.w list
	movw r2,#0x9159
	cmp r1,r2
	beq.w list
#endif
	b.w legacy_list
	.ltorg

/* Read-only identification through M115. */
	.section .rodata.build,"a",%progbits
	.global identity
identity:
#ifdef COMMUNITY
	.ascii "FIRMWARE_NAME:Robin Q5-2.8-CFG-"
#elif defined(GRID10)
	.ascii "FIRMWARE_NAME:Robin Q5-2.6-GRID10-"
#else
	.ascii "FIRMWARE_NAME:Robin Q5-2.6-GRID9-"
#endif
	.asciz BUILD_ID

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
