set(console_drivers esp_driver_uart)
# IDF expands component requirements before console Kconfig is available.
# Only S3 has the USB peripheral among our two supported targets. The C source
# still selects its active driver using the actual primary console config.
if(IDF_TARGET STREQUAL "esp32s3")
    list(APPEND console_drivers esp_driver_usb_serial_jtag)
endif()
idf_component_register(SRCS "acquire.c" INCLUDE_DIRS "."
    PRIV_REQUIRES esp_wifi esp_event esp_netif esp_timer ${console_drivers})
