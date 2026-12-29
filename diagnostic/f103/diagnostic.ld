/* Independent STM32F103VE application. No bootloader or vendor input. */
ENTRY(diag_reset)
MEMORY {
	FLASH (rx) : ORIGIN = 0x08007000, LENGTH = 0x73800
	RAM (rw) : ORIGIN = 0x20000000, LENGTH = 64K
}
__stack_top = 0x2000f690;
__stack_limit = __stack_top - 8K;
/* Never map the ELF headers into the board's bootloader pages. */
PHDRS {
	vectors PT_LOAD FLAGS(4);
	code PT_LOAD FLAGS(5);
	constants PT_LOAD FLAGS(4);
	ram PT_LOAD FLAGS(6);
}
SECTIONS {
	.vectors ORIGIN(FLASH) : {
		KEEP(*(.vectors))
	} > FLASH :vectors
	/* Reserve the interval outside the mapped application. It contains
	   no code or data. The raw local test file uses erased-byte fill. */
	.text 0x0800f000 : {
		KEEP(*(.text.entry))
		*(.text .text.*)
		. = ALIGN(4);
	} > FLASH :code
	.rodata : {
		*(.rodata .rodata.*)
		. = ALIGN(4);
		__image_end = .;
	} > FLASH :constants
	.data : { *(.data .data.*) } > RAM :ram
	.bss (NOLOAD) : {
		. = ALIGN(4);
		__bss_start = .;
		*(.bss .bss.* COMMON)
		. = ALIGN(4);
		__bss_end = .;
	} > RAM :ram
	/DISCARD/ : { *(.ARM.exidx* .ARM.extab* .comment .note*) }
}
ASSERT(SIZEOF(.vectors) == 76 * 4, "Expected 76 F103 vectors")
ASSERT(SIZEOF(.data) == 0, "Startup only accepts zero-initialized RAM")
ASSERT(__bss_end <= __stack_limit, "Diagnostic globals overlap stack")
ASSERT(__image_end <= ORIGIN(FLASH) + LENGTH(FLASH), "Diagnostic exceeds application area")
