.syntax unified
.cpu cortex-m3
.thumb
.section .contract, "a", %progbits
.word 0x31513546
.word diag_vectors

.section .text.usb_jump, "ax", %progbits
.global usb_jump
.type usb_jump, %function
.thumb_func
usb_jump:
	cpsid i
	ldr r1, [r0, #4]
	dsb
	isb
	bx r1
.size usb_jump, .-usb_jump
