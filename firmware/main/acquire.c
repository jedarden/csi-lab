/* Original CSI Lab acquisition code. Vendor APIs: ESP-IDF v5.4.4. */
#include <inttypes.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "sdkconfig.h"
#if CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
#include "driver/usb_serial_jtag.h"
#include "driver/usb_serial_jtag_vfs.h"
#elif CONFIG_ESP_CONSOLE_UART_DEFAULT || CONFIG_ESP_CONSOLE_UART_CUSTOM
#include "driver/uart.h"
#include "driver/uart_vfs.h"
#else
#error "CSI Lab requires a UART or USB Serial/JTAG primary console"
#endif
#include "esp_err.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"

#define CONSOLE_TX_BYTES 8192
#define CONSOLE_RX_BYTES 256

/* Select by the configured primary console, not the chip: an S3 may use UART.
 * SDK startup has already selected the console pins. Keep that routing. */
static uint32_t setup_console(void)
{
#if CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
    usb_serial_jtag_driver_config_t usb = {
        .tx_buffer_size = CONSOLE_TX_BYTES,
        .rx_buffer_size = CONSOLE_RX_BYTES,
    };
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb));
    usb_serial_jtag_vfs_set_tx_line_endings(ESP_LINE_ENDINGS_LF);
    usb_serial_jtag_vfs_use_driver();
    return 0; /* Native USB has no physical UART baud rate. */
#else
    const uart_port_t port = CONFIG_ESP_CONSOLE_UART_NUM;
    const uart_config_t uart = {
        .baud_rate = CONFIG_ESP_CONSOLE_UART_BAUDRATE,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    ESP_ERROR_CHECK(uart_driver_install(port, CONSOLE_RX_BYTES,
                                       CONSOLE_TX_BYTES, 0, NULL, 0));
    ESP_ERROR_CHECK(uart_param_config(port, &uart));
    ESP_ERROR_CHECK(uart_vfs_dev_port_set_tx_line_endings(port, ESP_LINE_ENDINGS_LF)
                    == 0 ? ESP_OK : ESP_FAIL);
    uart_vfs_dev_use_driver(port);
    uint32_t actual_baud = 0;
    ESP_ERROR_CHECK(uart_get_baudrate(port, &actual_baud));
    return actual_baud;
#endif
}

static const char *TAG = "csi_lab";
static const char *HEADER =
    "type,id,mac,rssi,rate,sig_mode,mcs,bandwidth,smoothing,not_sounding,"
    "aggregation,stbc,fec_coding,sgi,noise_floor,ampdu_cnt,channel,"
    "secondary_channel,local_timestamp,ant,sig_len,rx_state,len,first_word,data";

typedef struct {
    uint32_t id;
    wifi_pkt_rx_ctrl_t rx;
    uint8_t mac[6];
    uint16_t len;
    bool first_word_invalid;
    int8_t samples[CONFIG_CSI_LAB_MAX_BYTES];
} csi_record_t;

static QueueHandle_t records;
static uint8_t source_mac[6];
static bool filter_source;
static _Atomic uint32_t candidates;
static _Atomic uint32_t filtered;
static _Atomic uint32_t invalid;
static _Atomic uint32_t oversized;
static _Atomic uint32_t queue_drops;

/* No formatting, logging, allocation, or wait in the Wi-Fi task callback.
 * SDK-owned pointers expire on return, so copy metadata and raw bytes now. */
static void receive_csi(void *ctx, wifi_csi_info_t *info)
{
    (void)ctx;
    const uint32_t id = atomic_fetch_add_explicit(&candidates, 1, memory_order_relaxed);
    if (info == NULL || info->buf == NULL || info->len == 0) {
        atomic_fetch_add_explicit(&invalid, 1, memory_order_relaxed);
        return;
    }
    if (filter_source && memcmp(source_mac, info->mac, sizeof(source_mac)) != 0) {
        atomic_fetch_add_explicit(&filtered, 1, memory_order_relaxed);
        return;
    }
    if (info->len > CONFIG_CSI_LAB_MAX_BYTES) {
        atomic_fetch_add_explicit(&oversized, 1, memory_order_relaxed);
        return;
    }
    csi_record_t record = {
        .id = id,
        .rx = info->rx_ctrl,
        .len = info->len,
        .first_word_invalid = info->first_word_invalid,
    };
    memcpy(record.mac, info->mac, sizeof(record.mac));
    memcpy(record.samples, info->buf, info->len);
    if (xQueueSend(records, &record, 0) != pdTRUE) {
        atomic_fetch_add_explicit(&queue_drops, 1, memory_order_relaxed);
    }
}

/* Validate the whole string before starting Wi-Fi. sscanf alone would accept
 * variable-width octets or trailing text, making a mistyped filter surprising. */
static bool parse_source(void)
{
    const char *text = CONFIG_CSI_LAB_SOURCE_MAC;
    if (text[0] == '\0') {
        filter_source = false;
        return true;
    }
    if (strlen(text) != 17) {
        return false;
    }
    for (size_t i = 0; i < sizeof(source_mac); ++i) {
        const char pair[3] = {text[i * 3], text[i * 3 + 1], '\0'};
        if (strspn(pair, "0123456789abcdefABCDEF") != 2 ||
            (i < 5 && text[i * 3 + 2] != ':')) {
            return false;
        }
        source_mac[i] = (uint8_t)strtoul(pair, NULL, 16);
    }
    filter_source = true;
    return true;
}

static bool emit_record(const csi_record_t *record)
{
    /* Each signed byte needs at most four characters and a separator.
     * One bounded line write keeps application diagnostics out of CSV rows. */
    static char line[CONFIG_CSI_LAB_MAX_BYTES * 5 + 768];
    const wifi_pkt_rx_ctrl_t *rx = &record->rx;
    int used = snprintf(line, sizeof(line),
        "CSI_DATA,%" PRIu32 ",%02x:%02x:%02x:%02x:%02x:%02x,"
        "%d,%u,%u,%u,%u,%u,%u,%u,%u,%u,%u,%d,%u,%u,%u,%" PRIu32 ",%u,%u,%u,%u,%u,\"[",
        record->id, record->mac[0], record->mac[1], record->mac[2],
        record->mac[3], record->mac[4], record->mac[5],
        (int)rx->rssi, (unsigned)rx->rate, (unsigned)rx->sig_mode,
        (unsigned)rx->mcs, (unsigned)rx->cwb, (unsigned)rx->smoothing,
        (unsigned)rx->not_sounding, (unsigned)rx->aggregation,
        (unsigned)rx->stbc, (unsigned)rx->fec_coding, (unsigned)rx->sgi,
        (int)rx->noise_floor, (unsigned)rx->ampdu_cnt, (unsigned)rx->channel,
        (unsigned)rx->secondary_channel, (uint32_t)rx->timestamp,
        (unsigned)rx->ant, (unsigned)rx->sig_len, (unsigned)rx->rx_state,
        (unsigned)record->len, (unsigned)record->first_word_invalid);
    if (used < 0 || (size_t)used >= sizeof(line)) {
        return false;
    }
    for (size_t i = 0; i < record->len; ++i) {
        const int n = snprintf(line + used, sizeof(line) - used,
                               "%s%d", i == 0 ? "" : ",", (int)record->samples[i]);
        if (n < 0 || (size_t)n >= sizeof(line) - used) {
            return false;
        }
        used += n;
    }
    const int n = snprintf(line + used, sizeof(line) - used, "]\"\n");
    if (n < 0 || (size_t)n >= sizeof(line) - used) {
        return false;
    }
    used += n;
    return fwrite(line, 1, used, stdout) == (size_t)used;
}

static void export_records(void *ctx)
{
    (void)ctx;
    csi_record_t record;
    uint32_t emitted = 0;
    uint32_t output_errors = 0;
    unsigned processed_since_pause = 0;
    int64_t next_status = 0;
    const int64_t interval_us = CONFIG_CSI_LAB_STATUS_SECONDS * INT64_C(1000000);
    for (;;) {
        const int64_t now = esp_timer_get_time();
        if (now >= next_status) {
            puts(HEADER);
            ESP_LOGI(TAG, "candidates=%" PRIu32 " emitted=%" PRIu32
                     " filtered=%" PRIu32 " invalid=%" PRIu32
                     " oversized=%" PRIu32 " queue_drops=%" PRIu32
                     " output_errors=%" PRIu32 " queued=%u",
                     atomic_load_explicit(&candidates, memory_order_relaxed), emitted,
                     atomic_load_explicit(&filtered, memory_order_relaxed),
                     atomic_load_explicit(&invalid, memory_order_relaxed),
                     atomic_load_explicit(&oversized, memory_order_relaxed),
                     atomic_load_explicit(&queue_drops, memory_order_relaxed),
                     output_errors, (unsigned)uxQueueMessagesWaiting(records));
            fflush(stdout);
            next_status = now + interval_us;
        }
        if (xQueueReceive(records, &record, pdMS_TO_TICKS(100)) == pdTRUE) {
            if (emit_record(&record)) {
                ++emitted;
            } else {
                ++output_errors;
            }
            /* A continuously ready exporter can starve the idle task even
             * when UART/USB calls sometimes block. Give it a real scheduler
             * tick after at most eight dequeued records, including failures.
             * One millisecond can round to zero at the configured tick rate;
             * taskYIELD also does not let a lower-priority idle task run. */
            if (++processed_since_pause == 8) {
                vTaskDelay(1);
                processed_since_pause = 0;
            }
        }
    }
}

void app_main(void)
{
    /* Switch stdout/stderr from the default busy-waiting console VFS path to the
     * SDK interrupt-driven driver before starting tasks that write to it.
     * Output tasks may block on host backpressure; the Wi-Fi callback
     * still uses a bounded record queue and a zero-wait send. */
    const uint32_t console_baud = setup_console();

    if (!parse_source()) {
        ESP_LOGE(TAG, "Invalid source MAC; radio remains uninitialized");
        return;
    }
    records = xQueueCreate(CONFIG_CSI_LAB_QUEUE_DEPTH, sizeof(csi_record_t));
    if (records == NULL ||
        xTaskCreate(export_records, "csi_export", 8192, NULL, 4, NULL) != pdPASS) {
        ESP_LOGE(TAG, "Cannot allocate bounded exporter; radio remains uninitialized");
        return;
    }

    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    init.nvs_enable = false;
    ESP_ERROR_CHECK(esp_wifi_init(&init));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_start());
    ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));
    ESP_ERROR_CHECK(esp_wifi_set_bandwidth(WIFI_IF_STA, WIFI_BW_HT20));
    ESP_ERROR_CHECK(esp_wifi_set_channel(CONFIG_CSI_LAB_CHANNEL, WIFI_SECOND_CHAN_NONE));
    const wifi_promiscuous_filter_t frames = {
        .filter_mask = WIFI_PROMIS_FILTER_MASK_MGMT | WIFI_PROMIS_FILTER_MASK_DATA,
    };
    ESP_ERROR_CHECK(esp_wifi_set_promiscuous_filter(&frames));
    const wifi_csi_config_t csi = {
        .lltf_en = true,
        .htltf_en = true,
        .stbc_htltf2_en = true,
        .ltf_merge_en = false,
        .channel_filter_en = false,
        .manu_scale = false,
        .shift = 0,
    };
    ESP_ERROR_CHECK(esp_wifi_set_csi_rx_cb(receive_csi, NULL));
    ESP_ERROR_CHECK(esp_wifi_set_csi_config(&csi));
    ESP_ERROR_CHECK(esp_wifi_set_csi(true));
    ESP_ERROR_CHECK(esp_wifi_set_promiscuous(true));
    ESP_LOGI(TAG, "original acquisition v0.1.3 target=%s console=%s uart=%d baud=%" PRIu32
             " channel=%d source_filter=%s max_bytes=%d queue=%d tx=%u rx=%u",
             CONFIG_IDF_TARGET,
#if CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
             "usb-serial-jtag", -1,
#else
             "uart", CONFIG_ESP_CONSOLE_UART_NUM,
#endif
             console_baud,
             CONFIG_CSI_LAB_CHANNEL, filter_source ? "enabled" : "accept-all",
             CONFIG_CSI_LAB_MAX_BYTES, CONFIG_CSI_LAB_QUEUE_DEPTH,
             (unsigned)CONSOLE_TX_BYTES, (unsigned)CONSOLE_RX_BYTES);
    /* No connect, active scan, AP mode, transmission or sensing model. */
}
