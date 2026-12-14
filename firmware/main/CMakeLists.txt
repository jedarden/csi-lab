idf_component_register(SRCS "acquire.c" INCLUDE_DIRS "."
    PRIV_REQUIRES esp_wifi esp_event esp_netif esp_timer esp_driver_usb_serial_jtag)
