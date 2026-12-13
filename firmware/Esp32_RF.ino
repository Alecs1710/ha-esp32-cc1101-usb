#include <SPI.h>
#include <ELECHOUSE_CC1101_SRC_DRV.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <freertos/queue.h>
#include "EspRCSwitch.h"

#define FW_VERSION "4.0.0"
#define UART_BAUD_RATE 460800

// Hardware Pin Configuration
const int pinSCK     = 18; // White
const int pinMISO    = 19; // Purple
const int pinMOSI    = 23; // Blue
const int pinCSN     = 5;  // Yellow
const int pinGDO0_TX = 16; // Green (TX modulation)
const int pinGDO2_RX = 17; // 8th wire (demodulated RX signal)

#define MAX_EDGES 512
#define MAX_LINE 4096 // a tx_raw command with MAX_EDGES pulses fits

enum TxCmdType {
  CMD_TX_CODE = 1,
  CMD_TX_RAW  = 2,
  CMD_RECONFIG = 3,
  CMD_RESET   = 4
};

struct TxCommand {
  uint8_t cmd_type;
  uint64_t code;
  uint8_t bits;
  uint8_t protocol;
  bool inverted;
  uint16_t pulse_len;
  int repeats;
  int gap;
  uint16_t pulse_count;
  uint16_t pulses[MAX_EDGES];
};

QueueHandle_t tx_cmd_queue = NULL;
TaskHandle_t commTaskHandle = NULL;

// Radio Configuration State (Shared/Volatile)
volatile float current_freq = 433.92;
volatile byte current_mod = 2; // 2 = ASK/OOK, 0 = 2-FSK
volatile float current_bw = 650.0;
volatile int current_pa = 10;
volatile int default_repeats = 6;
volatile int rx_mode = 0; // 0 = Decoded Only, 1 = All, 2 = Learn Mode
volatile int min_rssi_threshold = -75;
volatile int min_consecutive_repeats = 1;

// What the radio last said. Only core 1 talks to the radio: two cores on its SPI bus at once would garble both.
volatile byte radio_state = 0;
volatile bool chip_detected = false;

EspRCSwitch mySwitch;
unsigned long last_watchdog_millis = 0;

// Duplicate filter state (OpenMQTTGateway isAduplicate pattern)
uint64_t last_rx_code = 0;
unsigned int last_rx_bits = 0;
unsigned long last_rx_time_ms = 0;
#define DUPLICATE_AVOID_MS 150

// ==========================================
// MESSAGES TO HOME ASSISTANT
// ==========================================

// Writes a line in one piece. Both cores write; in several pieces their lines would end up mixed.
void sendLine(String line) {
  line += "\r\n";
  Serial.print(line);
}

void sendError(const char* message) {
  sendLine(String("{\"event\":\"error\",\"message\":\"") + message + "\"}");
}

void sendStatus(const char* event) {
  String s;
  s.reserve(320);
  s += "{\"event\":\"";
  s += event;
  s += "\",\"status\":\"ok\",\"version\":\"" FW_VERSION "\",\"chip_detected\":";
  s += chip_detected ? "true" : "false";
  s += ",\"freq\":";
  s += String((float)current_freq, 2);
  s += ",\"mod\":";
  s += String((int)current_mod);
  s += ",\"bw\":";
  s += String((float)current_bw, 1);
  s += ",\"pa\":";
  s += String((int)current_pa);
  s += ",\"min_rssi\":";
  s += String((int)min_rssi_threshold);
  s += ",\"min_repeats\":";
  s += String((int)min_consecutive_repeats);
  s += ",\"rx_mode\":";
  s += String((int)rx_mode);
  s += ",\"baud\":";
  s += String((int)UART_BAUD_RATE);
  s += ",\"core_pipeline\":\"dual\",\"radio_state\":";
  s += String((int)radio_state);
  s += "}";
  sendLine(s);
}

void appendPulses(String& line, const unsigned int* pulses, unsigned int count) {
  line += ",\"raw\":\"";
  for (unsigned int i = 0; i < count; i++) {
    if (i > 0) line += ",";
    line += String(pulses[i]);
  }
  line += "\"}";
}

// ==========================================
// CORE 1: HARDWARE & RADIO CONTROL PLANE
// ==========================================

byte getRadioState() {
  radio_state = ELECHOUSE_cc1101.SpiReadStatus(0xF5) & 0x1F;
  return radio_state;
}

void applyRadioConfig() {
  ELECHOUSE_cc1101.setSidle(); // Crucial: Must be in IDLE state for CC1101 to re-lock PLL to new frequency!
  ELECHOUSE_cc1101.setMHZ(current_freq);
  ELECHOUSE_cc1101.setModulation(current_mod);
  ELECHOUSE_cc1101.setRxBW(current_bw);
  ELECHOUSE_cc1101.setPA(current_pa);
  ELECHOUSE_cc1101.SetRx();
}

void setupRadio() {
  ELECHOUSE_cc1101.setSpiPin(pinSCK, pinMISO, pinMOSI, pinCSN);
  ELECHOUSE_cc1101.setGDO(pinGDO0_TX, pinGDO2_RX);
  ELECHOUSE_cc1101.Init();

  ELECHOUSE_cc1101.setCCMode(0);               // Asynchronous serial mode
  ELECHOUSE_cc1101.setModulation(current_mod); // ASK/OOK default
  ELECHOUSE_cc1101.setMHZ(current_freq);
  ELECHOUSE_cc1101.setRxBW(current_bw);
  ELECHOUSE_cc1101.setPA(current_pa);

  ELECHOUSE_cc1101.SetRx();
  chip_detected = ELECHOUSE_cc1101.getCC1101();
  getRadioState();
}

void backToReceiving() {
  ELECHOUSE_cc1101.setSidle();
  ELECHOUSE_cc1101.SpiStrobe(0x3A); // SFRX - Flush RX FIFO
  ELECHOUSE_cc1101.SpiStrobe(0x3B); // SFTX - Flush TX FIFO
  ELECHOUSE_cc1101.SetRx();
}

// The CC1101 calibrates before it transmits (about 0.8 ms). Anything sent before it is ready is lost, so the first
// frame would go out without its start.
void startTransmitting() {
  ELECHOUSE_cc1101.SetTx();
  unsigned long start = micros();
  while (getRadioState() != 19 && micros() - start < 5000) { // 19 is TX
    delayMicroseconds(50);
  }
}

// Forward declaration of Core 0 Task Loop
void commTaskLoop(void* pvParameters);

void setup() {
  Serial.setRxBufferSize(MAX_LINE);
  Serial.begin(UART_BAUD_RATE);
  delay(300);

  pinMode(pinGDO2_RX, INPUT);
  pinMode(pinGDO0_TX, OUTPUT);
  digitalWrite(pinGDO0_TX, LOW);

  setupRadio();

  // Attach rock-solid RCSwitch receiver engine with 2.2ms separation & repeat verification
  mySwitch.enableReceive(pinGDO2_RX);
  mySwitch.enableTransmit(pinGDO0_TX);

  // Initialize FreeRTOS Command Queue
  tx_cmd_queue = xQueueCreate(4, sizeof(TxCommand));

  // Spawn Core 0 Communication Worker Task
  xTaskCreatePinnedToCore(
    commTaskLoop,
    "comm_task",
    8192,
    NULL,
    1,
    &commTaskHandle,
    0
  );

  sendStatus("ready");
}

volatile int active_carrier_peak_rssi = -120;
unsigned long last_rssi_sample_micros = 0;

void loop() {
  // Actively track peak RSSI while carrier pulses are incoming
  if (mySwitch.isReceiving()) {
    unsigned long now_us = micros();
    if (now_us - last_rssi_sample_micros >= 250) {
      last_rssi_sample_micros = now_us;
      int cur_rssi = ELECHOUSE_cc1101.getRssi();
      if (cur_rssi > active_carrier_peak_rssi) {
        active_carrier_peak_rssi = cur_rssi;
      }
    }
  }

  // 1. Check for incoming decoded RF packet
  static ReceivedCode rx;
  if (mySwitch.take(rx)) {
    int rssi = (active_carrier_peak_rssi > -120) ? active_carrier_peak_rssi : ELECHOUSE_cc1101.getRssi();
    active_carrier_peak_rssi = -120; // reset for next packet

    // Squelch filter: drop signals below user-configured sensitivity threshold
    if (rssi < min_rssi_threshold) {
      return;
    }

    // Consecutive repeats filter: if min_consecutive_repeats > 1, require N identical codes within 800ms
    static uint64_t candidate_code = 0;
    static unsigned int candidate_count = 0;
    static unsigned long last_candidate_ms = 0;

    if (rx.value == candidate_code && (millis() - last_candidate_ms) < 800) {
      candidate_count++;
    } else {
      candidate_code = rx.value;
      candidate_count = 1;
    }
    last_candidate_ms = millis();

    if (candidate_count < (unsigned int)min_consecutive_repeats) {
      return;
    }

    // Trailing fragment and duplicate suppression:
    // If a long code was just received within 400ms, ignore lower-bit fragments
    bool is_trailing_fragment = (last_rx_bits >= 32 && rx.bits < last_rx_bits && (millis() - last_rx_time_ms) < 400);
    bool is_duplicate = (rx.value == last_rx_code && (millis() - last_rx_time_ms) < DUPLICATE_AVOID_MS);

    if (!is_trailing_fragment && !is_duplicate) {
      last_rx_code = rx.value;
      last_rx_bits = rx.bits;
      last_rx_time_ms = millis();

      String line;
      line.reserve(1024);
      line += "{\"event\":\"rx_code\",\"code\":";
      line += String((unsigned long long)rx.value);
      line += ",\"bits\":";
      line += String(rx.bits);
      line += ",\"protocol\":";
      line += String(rx.protocol);
      line += ",\"pulse_length\":";
      line += String(rx.pulseLength);
      if (rx.inverted) line += ",\"inv\":1";
      line += ",\"rssi\":";
      line += String(rssi);
      line += ",\"freq\":";
      line += String((float)current_freq, 2);
      appendPulses(line, rx.timings, rx.changes);
      sendLine(line);
    }
  } else if (mySwitch.rawAvailable()) {
    unsigned int raw_count = mySwitch.getRawChangeCount();
    int rssi = (active_carrier_peak_rssi > -120) ? active_carrier_peak_rssi : ELECHOUSE_cc1101.getRssi();
    active_carrier_peak_rssi = -120;

    // In rx_mode 0 ("Decoded Only (Clean)"), raw bursts are NEVER emitted to serial port!
    // They are only emitted in rx_mode 1 ("All (Decoded + Raw)") and rx_mode 2 ("Learn Mode")
    if ((rx_mode == 1 || rx_mode == 2) && raw_count >= 16 && rssi >= min_rssi_threshold && (millis() - last_rx_time_ms) > 200) {
      last_rx_time_ms = millis();
      String line;
      line.reserve(1024);
      line += "{\"event\":\"rx_raw\",\"count\":";
      line += String(raw_count);
      line += ",\"rssi\":";
      line += String(rssi);
      line += ",\"freq\":";
      line += String((float)current_freq, 2);
      appendPulses(line, mySwitch.getRawTimings(), raw_count);
      sendLine(line);
    }

    mySwitch.resetRawAvailable();
  }

  // Clear lingering peak RSSI if transmission ended with no frame
  if (active_carrier_peak_rssi > -120 && !mySwitch.isReceiving() && (micros() - last_rssi_sample_micros) > 50000) {
    active_carrier_peak_rssi = -120;
  }

  // 2. Transmit commands from Core 0
  static TxCommand tx_cmd;
  if (xQueueReceive(tx_cmd_queue, &tx_cmd, 0) == pdTRUE) {
    mySwitch.disableReceive();

    if (tx_cmd.cmd_type == CMD_TX_CODE) {
      startTransmitting();
      mySwitch.setProtocol(tx_cmd.protocol, tx_cmd.pulse_len, tx_cmd.inverted);
      mySwitch.setRepeatTransmit(tx_cmd.repeats);
      mySwitch.send(tx_cmd.code, tx_cmd.bits);
      backToReceiving();
      mySwitch.enableReceive(pinGDO2_RX);

      sendLine("{\"event\":\"tx_complete\",\"status\":\"ok\"}");
    } else if (tx_cmd.cmd_type == CMD_TX_RAW) {
      startTransmitting();

      for (int r = 0; r < tx_cmd.repeats; r++) {
        bool state = HIGH;
        for (uint16_t i = 0; i < tx_cmd.pulse_count; i++) {
          digitalWrite(pinGDO0_TX, state);
          delayMicroseconds(tx_cmd.pulses[i]);
          state = !state;
        }
        digitalWrite(pinGDO0_TX, LOW);
        if (r < tx_cmd.repeats - 1) {
          delayMicroseconds(tx_cmd.gap);
        }
      }

      digitalWrite(pinGDO0_TX, LOW);
      backToReceiving();
      mySwitch.enableReceive(pinGDO2_RX);

      sendLine("{\"event\":\"tx_complete\",\"status\":\"ok\"}");
    } else if (tx_cmd.cmd_type == CMD_RECONFIG) {
      applyRadioConfig();
      mySwitch.enableReceive(pinGDO2_RX);
    } else if (tx_cmd.cmd_type == CMD_RESET) {
      setupRadio();
      mySwitch.enableReceive(pinGDO2_RX);
    }
  }

  // 3. HARDWARE WATCHDOG: ENSURE CC1101 IS ALWAYS IN RX & RECOVER FROM ANOMALIES
  // Runs every 30ms during idle periods. Recovery sequence takes < 0.1ms (8us SPI + 80us PLL lock).
  if (millis() - last_watchdog_millis > 30) {
    last_watchdog_millis = millis();
    chip_detected = ELECHOUSE_cc1101.getCC1101();
    byte state = getRadioState();
    if (state != 13 && state != 19) { // 13 is RX, 19 is TX
      backToReceiving();
    }
  }
}

// ==========================================
// CORE 0 TASK: ASYNC SERIAL & COMMAND PARSER
// ==========================================

// CRC-16/CCITT-FALSE, the same as Python's binascii.crc_hqx(line, 0xFFFF).
uint16_t crc16(const char* data, size_t length) {
  uint16_t crc = 0xFFFF;
  while (length--) {
    crc ^= (uint16_t)(uint8_t)*data++ << 8;
    for (int i = 0; i < 8; i++) {
      crc = (crc & 0x8000) ? (crc << 1) ^ 0x1021 : crc << 1;
    }
  }
  return crc;
}

// Where the value of a key starts in a command, or NULL.
const char* valueOf(const char* cmd, const char* key) {
  char quoted[24];
  snprintf(quoted, sizeof(quoted), "\"%s\":", key);
  const char* at = strstr(cmd, quoted);
  return at ? at + strlen(quoted) : NULL;
}

long intValue(const char* cmd, const char* key, long otherwise) {
  const char* value = valueOf(cmd, key);
  return value ? atol(value) : otherwise;
}

bool mentions(const char* cmd, const char* word) {
  char quoted[24];
  snprintf(quoted, sizeof(quoted), "\"%s\"", word);
  return strstr(cmd, quoted) != NULL;
}

// Reads "350,1050,350". False if there is no pulse in it.
bool readPulses(const char* text, TxCommand& tx_cmd) {
  tx_cmd.pulse_count = 0;
  while (tx_cmd.pulse_count < MAX_EDGES) {
    char* end;
    long us = labs(strtol(text, &end, 10));
    if (end == text) break;
    tx_cmd.pulses[tx_cmd.pulse_count++] = us > 65535 ? 65535 : us;
    while (*end == ' ') end++;
    if (*end != ',') break;
    text = end + 1;
  }
  return tx_cmd.pulse_count > 0;
}

// Used by core 0 only. Not on its stack: it is over 1 KB.
static TxCommand next_cmd;

void enqueue(uint8_t type) {
  next_cmd.cmd_type = type;
  if (next_cmd.repeats <= 0) next_cmd.repeats = default_repeats;
  if (xQueueSend(tx_cmd_queue, &next_cmd, pdMS_TO_TICKS(1500)) != pdTRUE) sendError("busy");
}

void parseJsonCommand(const char* cmd) {
  if (mentions(cmd, "ping")) {
    sendLine("{\"event\":\"pong\",\"status\":\"ok\",\"version\":\"" FW_VERSION "\"}");
    return;
  }

  if (mentions(cmd, "bootloader") || mentions(cmd, "flash")) {
    sendLine("{\"event\":\"bootloader\",\"status\":\"entering\"}");
    Serial.flush();
    delay(100);
    #if defined(RTC_CNTL_FORCE_DOWNLOAD_BOOT) && defined(RTC_CNTL_OPTION1_REG)
    REG_WRITE(RTC_CNTL_OPTION1_REG, RTC_CNTL_FORCE_DOWNLOAD_BOOT);
    #endif
    pinMode(0, OUTPUT);
    digitalWrite(0, LOW);
    delay(50);
    esp_restart();
    return;
  }

  if (mentions(cmd, "get_status") || mentions(cmd, "get_config") || mentions(cmd, "status")) {
    sendStatus("status");
    return;
  }

  if (mentions(cmd, "reset")) {
    enqueue(CMD_RESET);
    return;
  }

  if (mentions(cmd, "set_config") || mentions(cmd, "reconfig")) {
    const char* value = valueOf(cmd, "freq");
    if (value) {
      float freq = atof(value);
      if (freq >= 300.0 && freq <= 928.0) current_freq = freq;
    }
    value = valueOf(cmd, "bw");
    if (value) {
      float bw = atof(value);
      if (bw >= 58.0 && bw <= 812.0) current_bw = bw;
    }
    long mod = intValue(cmd, "mod", -1);
    if (mod == 0 || mod == 2) current_mod = mod;
    long pa = intValue(cmd, "pa", 99);
    if (pa >= -30 && pa <= 10) current_pa = pa;
    min_rssi_threshold = intValue(cmd, "min_rssi", min_rssi_threshold);
    long min_repeats = intValue(cmd, "min_repeats", min_consecutive_repeats);
    min_consecutive_repeats = min_repeats < 1 ? 1 : min_repeats;
    long mode = intValue(cmd, "rx_mode", -1);
    if (mode >= 0 && mode <= 2) rx_mode = mode;

    enqueue(CMD_RECONFIG);
    sendStatus("config_updated");
    return;
  }

  if (mentions(cmd, "tx_code")) {
    const char* code = valueOf(cmd, "code");
    long bits = intValue(cmd, "bits", 24);
    long pulse_len = intValue(cmd, "pulse_length", 350);
    if (code && bits >= 1 && bits <= 64 && pulse_len >= 1 && pulse_len <= 65535) {
      next_cmd.code = strtoull(code, NULL, 10);
      next_cmd.bits = bits;
      next_cmd.protocol = intValue(cmd, "protocol", 1);
      next_cmd.pulse_len = pulse_len;
      next_cmd.inverted = intValue(cmd, "inv", 0) != 0;
      next_cmd.repeats = intValue(cmd, "repeats", default_repeats);
      enqueue(CMD_TX_CODE);
      return;
    }
  }

  if (mentions(cmd, "tx_raw")) {
    const char* pulses = valueOf(cmd, "pulses");
    if (pulses) pulses = strchr(pulses, '[');
    if (pulses && readPulses(pulses + 1, next_cmd)) {
      next_cmd.gap = intValue(cmd, "gap", 8250);
      next_cmd.repeats = intValue(cmd, "repeats", default_repeats);
      enqueue(CMD_TX_RAW);
      return;
    }
  }

  sendError("unknown_command");
}

// Home Assistant ends a command with its checksum: {json}*CRC. If a character got lost or changed on the way, the
// checksum is wrong and nothing is done: a damaged code would be another button's. Without a checksum (typed by
// hand, or an older integration) the command must at least be complete.
void handleLine(char* line, size_t length) {
  while (length > 0 && isspace((uint8_t)line[length - 1])) line[--length] = 0;
  if (length == 0) return;

  if (line[0] == '{') {
    char* end = strrchr(line, '}');
    if (!end || (end[1] != 0 && end[1] != '*')) {
      sendError("incomplete_command");
      return;
    }
    if (end[1] == '*') {
      size_t json_length = end + 1 - line;
      if (strlen(end + 2) != 4 || strtoul(end + 2, NULL, 16) != crc16(line, json_length)) {
        sendError("bad_checksum");
        return;
      }
      end[1] = 0;
    }
    parseJsonCommand(line);
  } else if (strncmp(line, "TX:", 3) == 0 && readPulses(line + 3, next_cmd)) {
    next_cmd.gap = 8250;
    next_cmd.repeats = default_repeats;
    enqueue(CMD_TX_RAW);
  } else {
    sendError("incomplete_command"); // the start of the line got lost
  }
}

void commTaskLoop(void* pvParameters) {
  static char line[MAX_LINE];
  size_t length = 0;
  bool too_long = false;

  while (true) {
    // A line is only used once its end has arrived, however long that takes.
    while (Serial.available()) {
      char c = Serial.read();
      if (c != '\n') {
        if (length < MAX_LINE - 1) line[length++] = c;
        else too_long = true;
        continue;
      }
      line[length] = 0;
      if (too_long) sendError("incomplete_command");
      else handleLine(line, length);
      length = 0;
      too_long = false;
    }

    vTaskDelay(pdMS_TO_TICKS(1));
  }
}
