.syntax unified
.cpu cortex-m3
.thumb

.section .vectors, "a", %progbits
.balign 512
.global diag_vectors
.type diag_vectors, %object
diag_vectors:
	.word __stack_top, diag_reset
	.rept 5
	.word diag_fault
	.endr
	.word 0, 0, 0, 0
	.word diag_fault, diag_fault, 0, diag_fault, diag_fault
#ifdef OPENQ5_TIMED
	.rept 28
	.word diag_fault
	.endr
	.word q5_tim2_irq
	.rept 10
#else
	.rept 39
#endif
	.word diag_fault
	.endr
	.word q5_usart3_irq
	.rept 20
	.word diag_fault
	.endr
.size diag_vectors, .-diag_vectors

.section .text.entry, "ax", %progbits
.global diag_reset
.type diag_reset, %function
.thumb_func
diag_reset:
	cpsid i
	ldr r0, =__stack_top
	msr msp, r0
	movs r0, #0
	msr control, r0
	msr basepri, r0
	msr faultmask, r0
	isb
	ldr r0, =0xe000ed08
	ldr r1, =diag_vectors
	str r1, [r0]
	dsb
	isb
	bl diag_inhibit
	cmp r0, #0
	beq diag_fault
	ldr r0, =__bss_start
	ldr r1, =__bss_end
	movs r2, #0
1:
	cmp r0, r1
	bhs 2f
	str r2, [r0], #4
	b 1b
2:
	bl diag_main
	b diag_fault
.size diag_reset, .-diag_reset

.global diag_fault
.type diag_fault, %function
.thumb_func
diag_fault:
	cpsid i
	ldr r0, =__stack_top
	msr msp, r0
3:
	bl diag_inhibit
	cmp r0, #0
	beq 3b
	bl diag_release_io
	b 3b
.size diag_fault, .-diag_fault
.ltorg
