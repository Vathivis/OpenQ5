/* Link one identical source set at either slot's vector address. */
ENTRY(diag_reset)
MEMORY {
	FLASH (rx) : ORIGIN = SLOT + 0x200, LENGTH = 0x33e00
	RAM (rw) : ORIGIN = 0x20000000, LENGTH = 64K
}
ASSERT(SLOT == 0x08012000 || SLOT == 0x08046000, "Unknown Q5 slot")
__stack_top = 0x2000f690;
__stack_limit = __stack_top - 8K;
PHDRS {
	vectors PT_LOAD FLAGS(4);
	code PT_LOAD FLAGS(5);
	constants PT_LOAD FLAGS(4);
	ram PT_LOAD FLAGS(6);
}
SECTIONS {
	.vectors ORIGIN(FLASH) : {
		KEEP(*(.vectors))
		KEEP(*(.contract))
	} > FLASH :vectors
	.text ORIGIN(FLASH) + 0x200 : {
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
ASSERT(SIZEOF(.vectors) == 312 && SIZEOF(.data) == 0, "Invalid USB application")
ASSERT(__bss_end <= __stack_limit, "USB globals overlap stack")
