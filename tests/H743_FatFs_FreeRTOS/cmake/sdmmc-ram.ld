/* RAM is AXI SRAM in the STM32CubeMX linker script. */
SECTIONS
{
  .sdmmc (NOLOAD) : ALIGN(32)
  {
    *(.sdmmc)
  } > RAM
}
