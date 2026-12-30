// AI 비서 보드 프로그램 — Waveshare ESP32-S3-Touch-LCD-1.54
// 보드는 귀·입·화면만 맡고, 생각과 기능은 PC 의 AI 비서가 맡음. 통신 규격은 PC 쪽 boardlink.py 참고.
#include <Arduino.h>
#include <Preferences.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include <Wire.h>
#include "driver/i2s_std.h"
#include "driver/rtc_io.h"
#include "driver/spi_master.h"
#include "esp_heap_caps.h"
#include "esp_lcd_panel_io.h"
#include "esp_lcd_panel_ops.h"
#include "esp_lcd_panel_vendor.h"
#include "freertos/stream_buffer.h"
#include "mbedtls/base64.h"
#include "mbedtls/md.h"
#include "miniz.h"
#include "es7210.h"
#include "es8311.h"
#include "offline_screens.h"
#include "esp_system.h"
#include "lwip/sockets.h"

#define FW_VERSION "0.3.2"
static const int PORT = 8770, RATE = 24000, MCLK_X = 512;
enum { P_BATADC = 1, P_BATEN = 2, P_CHG = 3, P_PLUS = 4, P_PWR = 5, P_PA = 7, P_MCLK = 8, P_BCLK = 9, P_WS = 10, P_DIN = 11, P_DOUT = 12,
       P_BOOT = 0, P_CS = 21, P_SCLK = 38, P_MOSI = 39, P_LRST = 40, P_SCL = 41, P_SDA = 42, P_DC = 45, P_BL = 46, P_TRST = 47, P_TINT = 48 };
static const size_t MAX_MSG = 131072, FRAME = 240 * 240 * 2, STRIP = 240 * 24 * 2;

static Preferences prefs;
static WiFiServer server(PORT);
static WiFiClient client;
static WiFiUDP udp;
static volatile int sock = -1;          // 보내기 전용 (받기는 client, netTask 에서만)
static volatile uint32_t drops = 0, links = 0;
static const char *lastEnd = "-";
static volatile int sendErr = 0, wifiWhy = 0;   // 마지막 보내기 오류, 마지막 와이파이 끊김 이유
static volatile uint32_t wifiDrops = 0;
static SemaphoreHandle_t sendLock;
static volatile bool authed = false, micOn = false, flushAudio = false, touchIrq = false, cfgChanged = false, turningOff = false;
static String ssid, pass;
static uint8_t key[32];
static bool haveKey = false;
static uint8_t *msgBuf, *frameBuf, *dma[2];
static tinfl_decompressor *inflator;
static esp_lcd_panel_handle_t panel;
static i2s_chan_handle_t tx, rx;
static StreamBufferHandle_t audioBuf;

// ───────── 화면 ─────────
static void displayInit() {
  spi_bus_config_t bus = {};
  bus.sclk_io_num = P_SCLK; bus.mosi_io_num = P_MOSI; bus.miso_io_num = -1; bus.quadwp_io_num = -1; bus.quadhd_io_num = -1;
  bus.max_transfer_sz = STRIP;
  ESP_ERROR_CHECK(spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_CH_AUTO));
  esp_lcd_panel_io_handle_t io;
  esp_lcd_panel_io_spi_config_t ic = {};
  ic.cs_gpio_num = P_CS; ic.dc_gpio_num = P_DC; ic.spi_mode = 3; ic.pclk_hz = 40000000; ic.trans_queue_depth = 4;
  ic.lcd_cmd_bits = 8; ic.lcd_param_bits = 8;
  ESP_ERROR_CHECK(esp_lcd_new_panel_io_spi((esp_lcd_spi_bus_handle_t)SPI2_HOST, &ic, &io));
  esp_lcd_panel_dev_config_t pc = {};
  pc.reset_gpio_num = P_LRST; pc.rgb_ele_order = LCD_RGB_ELEMENT_ORDER_RGB; pc.bits_per_pixel = 16;
  ESP_ERROR_CHECK(esp_lcd_new_panel_st7789(io, &pc, &panel));
  esp_lcd_panel_reset(panel);
  esp_lcd_panel_init(panel);
  esp_lcd_panel_invert_color(panel, true);
  for (auto &d : dma) d = (uint8_t *)heap_caps_malloc(STRIP, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL);
  ledcAttach(P_BL, 5000, 10);
  ledcWrite(P_BL, 0);
}

static void brightness(int pct) { ledcWrite(P_BL, constrain(pct, 0, 100) * 1023 / 100); }

static void draw(int x, int y, int w, int h, const uint8_t *px) {
  static int turn = 0;
  const int step = STRIP / (w * 2);
  for (int row = 0; row < h; row += step) {
    int n = min(step, h - row);
    uint8_t *b = dma[turn ^= 1];  // 앞 조각이 전송되는 동안 다른 칸에 준비 (다음 명령 때 드라이버가 앞 전송을 기다림)
    memcpy(b, px + row * w * 2, n * w * 2);
    esp_lcd_panel_draw_bitmap(panel, x, y + row, x + w, y + row + n, b);
  }
}

static bool drawPacked(const uint8_t *p, size_t len) {
  if (len < 5) return false;
  int x = p[0], y = p[1], w = p[2], h = p[3];
  if (!w || !h || x + w > 240 || y + h > 240) return false;
  size_t in = len - 4, out = FRAME;
  tinfl_init(inflator);
  tinfl_status st = tinfl_decompress(inflator, p + 4, &in, frameBuf, frameBuf, &out,
                                     TINFL_FLAG_PARSE_ZLIB_HEADER | TINFL_FLAG_USING_NON_WRAPPING_OUTPUT_BUF);
  if (st != TINFL_STATUS_DONE || out != (size_t)w * h * 2) return false;
  draw(x, y, w, h, frameBuf);
  return true;
}

static const uint8_t *shown = nullptr;
static void offline(const uint8_t *img, size_t len) {
  if (shown == img) return;
  shown = img;
  drawPacked(img, len);
  brightness(60);
}
#define OFFLINE(n) offline(SCREEN_##n, sizeof(SCREEN_##n))

// ───────── 소리 ─────────
static void audioInit() {
  pinMode(P_PA, OUTPUT);
  digitalWrite(P_PA, LOW);
  i2s_chan_config_t cc = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
  cc.auto_clear = true;
  ESP_ERROR_CHECK(i2s_new_channel(&cc, &tx, &rx));
  i2s_std_config_t sc = {};
  sc.clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(RATE);
  sc.clk_cfg.mclk_multiple = I2S_MCLK_MULTIPLE_512;  // ES7210 은 24kHz 에서 12.288MHz 가 필요
  sc.slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_STEREO);
  sc.gpio_cfg.mclk = (gpio_num_t)P_MCLK; sc.gpio_cfg.bclk = (gpio_num_t)P_BCLK; sc.gpio_cfg.ws = (gpio_num_t)P_WS;
  sc.gpio_cfg.dout = (gpio_num_t)P_DOUT; sc.gpio_cfg.din = (gpio_num_t)P_DIN;
  ESP_ERROR_CHECK(i2s_channel_init_std_mode(tx, &sc));
  ESP_ERROR_CHECK(i2s_channel_init_std_mode(rx, &sc));
  i2s_channel_enable(tx);
  i2s_channel_enable(rx);

  es8311_handle_t dac = es8311_create((i2c_port_t)0, ES8311_ADDRESS_0);
  es8311_clock_config_t clk = {};
  clk.mclk_from_mclk_pin = true; clk.mclk_frequency = RATE * MCLK_X; clk.sample_frequency = RATE;
  if (es8311_init(dac, &clk, ES8311_RESOLUTION_16, ES8311_RESOLUTION_16) != ESP_OK) Serial.println("es8311 fail");
  es8311_voice_volume_set(dac, 80, nullptr);
  es8311_microphone_config(dac, false);

  es7210_dev_handle_t adc;
  es7210_i2c_config_t ac = {};
  ac.i2c_addr = ES7210_ADDRRES_00;
  es7210_codec_config_t cfg = {};
  cfg.sample_rate_hz = RATE; cfg.mclk_ratio = MCLK_X; cfg.i2s_format = ES7210_I2S_FMT_I2S; cfg.bit_width = ES7210_I2S_BITS_16B;
  cfg.mic_bias = ES7210_MIC_BIAS_2V87; cfg.mic_gain = ES7210_MIC_GAIN_30DB;
  if (es7210_new_codec(&ac, &adc) != ESP_OK || es7210_config_codec(adc, &cfg) != ESP_OK || es7210_config_volume(adc, 0) != ESP_OK)
    Serial.println("es7210 fail");
}

static void speakerTask(void *) {
  static int16_t mono[240], st[480];
  uint32_t last = 0;
  bool pa = false;
  for (;;) {
    if (flushAudio) {
      while (xStreamBufferReceive(audioBuf, mono, sizeof mono, 0)) {}
      flushAudio = false;
    }
    size_t n = xStreamBufferReceive(audioBuf, mono, sizeof mono, pdMS_TO_TICKS(10));
    if (n) {
      if (!pa) { digitalWrite(P_PA, HIGH); pa = true; }
      last = millis();
      for (size_t i = 0; i < n / 2; i++) st[2 * i] = st[2 * i + 1] = mono[i];
      size_t w;
      i2s_channel_write(tx, st, n * 2, &w, portMAX_DELAY);
    } else if (pa && millis() - last > 800) {  // 쉴 때 앰프를 꺼 잡음과 전지 소모를 줄임
      digitalWrite(P_PA, LOW);
      pa = false;
    }
  }
}

static void sendMsg(char kind, const uint8_t *data, size_t len) {
  static uint8_t out[2048];
  if (len > sizeof out - 5) return;
  xSemaphoreTake(sendLock, portMAX_DELAY);
  if (sock >= 0) {
    out[0] = kind;
    uint32_t n = len;
    memcpy(out + 1, &n, 4);
    memcpy(out + 5, data, len);
    size_t done = 0, all = len + 5;
    uint32_t t = millis();
    while (done < all) {
      int r = send(sock, out + done, all - done, MSG_DONTWAIT);
      if (r > 0) { done += r; continue; }
      if (r < 0 && errno != EAGAIN && errno != EWOULDBLOCK) { sendErr = errno; shutdown(sock, SHUT_RDWR); break; }
      if (!done && kind == 'M' && millis() - t > 200) { drops++; break; }   // PC 가 바쁘면 소리 한 조각만 버리고 연결은 지킴
      if (millis() - t > 5000) { sendErr = -1; shutdown(sock, SHUT_RDWR); break; }
      vTaskDelay(pdMS_TO_TICKS(5));
    }
  }
  xSemaphoreGive(sendLock);
}

static void micTask(void *) {
  static int16_t st[960], mono[480];
  for (;;) {
    size_t n = 0;
    if (i2s_channel_read(rx, st, sizeof st, &n, 1000) != ESP_OK) continue;
    if (!micOn || !authed) continue;
    for (size_t i = 0; i < n / 4; i++) mono[i] = st[2 * i];
    sendMsg('M', (uint8_t *)mono, n / 2);
  }
}

// ───────── 연결 ─────────
static void sign(const char *who, const uint8_t *a, const uint8_t *b, uint8_t *out) {
  mbedtls_md_context_t c;
  mbedtls_md_init(&c);
  mbedtls_md_setup(&c, mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), 1);
  mbedtls_md_hmac_starts(&c, key, 32);
  mbedtls_md_hmac_update(&c, (const uint8_t *)who, strlen(who));
  mbedtls_md_hmac_update(&c, a, 16);
  mbedtls_md_hmac_update(&c, b, 16);
  mbedtls_md_hmac_finish(&c, out);
  mbedtls_md_free(&c);
}

static bool readN(uint8_t *p, size_t n, uint32_t ms) {
  uint32_t t = millis();
  while (n) {
    int a = client.available();
    if (a > 0) {
      int r = client.read(p, min((size_t)a, n));
      if (r <= 0) return false;
      p += r; n -= r;
      t = millis();
    } else {
      if (!client.connected() || cfgChanged || turningOff || millis() - t > ms) return false;
      vTaskDelay(1);
    }
  }
  return true;
}

static bool readMsg(char &kind, uint32_t &len, uint32_t limit, uint32_t ms) {
  uint8_t h[5];
  if (!readN(h, 5, ms)) return false;
  kind = h[0];
  memcpy(&len, h + 1, 4);
  return len <= limit && readN(msgBuf, len, ms);
}

static bool handshake() {
  uint8_t hello[16 + sizeof FW_VERSION - 1], want[32];
  esp_fill_random(hello, 16);
  memcpy(hello + 16, FW_VERSION, sizeof FW_VERSION - 1);
  sendMsg('H', hello, sizeof hello);
  char k; uint32_t n;
  if (!readMsg(k, n, 64, 3000) || k != 'h' || n != 48) return false;
  sign("pc", hello, msgBuf, want);
  uint8_t diff = 0;
  for (int i = 0; i < 32; i++) diff |= want[i] ^ msgBuf[16 + i];
  if (diff) return false;
  sign("board", msgBuf, hello, want);
  sendMsg('a', want, 32);
  return true;
}

static void serve() {
  client.setNoDelay(true);
  sock = client.fd();
  links++;
  if (handshake()) {
    authed = true;
    shown = nullptr;
    char k; uint32_t n;
    while (readMsg(k, n, MAX_MSG, 8000)) {
      switch (k) {
        case 'D': drawPacked(msgBuf, n); break;
        case 'B': if (n) brightness(msgBuf[0]); break;
        case 'L': micOn = n && msgBuf[0]; break;
        case 'A': xStreamBufferSend(audioBuf, msgBuf, n & ~1u, pdMS_TO_TICKS(500)); break;
        case 'F':
          flushAudio = true;
          for (int i = 0; flushAudio && i < 60; i++) vTaskDelay(1);
          break;
      }
    }
  }
  lastEnd = !authed ? "auth" : client.connected() ? "timeout" : "closed";
  authed = micOn = false;
  flushAudio = true;
  xSemaphoreTake(sendLock, portMAX_DELAY);
  sock = -1;
  client.stop();
  xSemaphoreGive(sendLock);
}

static void netTask(void *) {
  uint32_t since = 0;
  bool up = false;
  cfgChanged = true;
  for (;;) {
    if (turningOff) {
      OFFLINE(BYE);
      vTaskDelay(portMAX_DELAY);
    }
    if (cfgChanged) {
      cfgChanged = false;
      up = false;
      since = millis();
      WiFi.disconnect();
      if (ssid.length()) WiFi.begin(ssid.c_str(), pass.c_str());
    }
    if (!ssid.length() || !haveKey) {
      OFFLINE(SETUP);
      vTaskDelay(100);
      continue;
    }
    if (WiFi.status() != WL_CONNECTED) {
      if (up) { up = false; since = millis(); server.end(); udp.stop(); }
      if (shown != SCREEN_NOWIFI) OFFLINE(WIFI);
      if (millis() - since > 20000) {
        OFFLINE(NOWIFI);
        since = millis();
        WiFi.disconnect();
        WiFi.begin(ssid.c_str(), pass.c_str());
      }
      vTaskDelay(100);
      continue;
    }
    if (!up) {
      up = true;
      server.begin();
      udp.begin(PORT);
    }
    OFFLINE(PC);
    if (udp.parsePacket() > 0) {
      char q[9] = {};
      udp.read(q, 8);
      if (!strcmp(q, "AIBISEO?")) {
        udp.beginPacket(udp.remoteIP(), udp.remotePort());
        udp.write((const uint8_t *)"AIBISEO!", 8);
        udp.endPacket();
      }
    }
    WiFiClient c = server.accept();
    if (c) {
      client = c;
      serve();
    }
    vTaskDelay(10);
  }
}

// ───────── 터치 · 단추 · 전원 · USB 설정 ─────────
static void IRAM_ATTR onTouch() { touchIrq = true; }

static void touchInit() {
  pinMode(P_TRST, OUTPUT);
  digitalWrite(P_TRST, LOW); delay(10);
  digitalWrite(P_TRST, HIGH); delay(60);
  Wire.beginTransmission(0x15); Wire.write(0xFE); Wire.write(1); Wire.endTransmission();  // 저절로 잠들지 않게
  pinMode(P_TINT, INPUT_PULLUP);
  attachInterrupt(P_TINT, onTouch, FALLING);
}

static void pollTouch() {
  static bool down = false;
  static uint32_t last = 0;
  if (!touchIrq && !(down && millis() - last > 80)) return;
  touchIrq = false;
  last = millis();
  uint8_t d[5] = {};
  Wire.beginTransmission(0x15);
  Wire.write(2);
  bool ok = Wire.endTransmission() == 0 && Wire.requestFrom(0x15, 5) == 5;
  if (ok) for (auto &v : d) v = Wire.read();
  static uint8_t x = 0, y = 0, miss = 0;
  bool now = ok && (d[0] & 0x0F) > 0 && (d[0] & 0x0F) < 6;
  if (now) { x = d[2]; y = d[4]; miss = 0; }
  else if (down && ++miss < 2) { touchIrq = false; return; }  // 한 번 못 읽은 것은 손을 뗀 것으로 보지 않음
  if (now == down) return;
  down = now;
  miss = 0;
  uint8_t m[3] = {now, x, y};
  if (authed) sendMsg('T', m, 3);
}

static void sleepNow() {
  rtc_gpio_pullup_en((gpio_num_t)P_PWR);  // USB 로 전기가 들어오면 깊은 잠 → 가운데 단추로 깨움
  rtc_gpio_pulldown_dis((gpio_num_t)P_PWR);
  esp_sleep_enable_ext0_wakeup((gpio_num_t)P_PWR, 0);
  esp_deep_sleep_start();
}

static void powerOff() {
  turningOff = true;
  delay(1200);
  brightness(0);
  while (digitalRead(P_PWR) == LOW) delay(10);
  digitalWrite(P_BATEN, LOW);   // 전지로 쓰던 중이면 여기서 꺼짐
  delay(500);
  sleepNow();
}

static void sendKey(uint8_t id, uint8_t clicks) {
  if (Serial) Serial.printf("KEY %d %d pc=%d\n", id, clicks, authed);
  uint8_t m[2] = {id, clicks};
  if (authed) sendMsg('K', m, 2);
}

static void pollButtons() {
  struct Btn { uint8_t pin, id; bool down, sent; uint32_t t; };
  static Btn b[] = {{P_PWR, 0, true, true, 0}, {P_PLUS, 1, false, false, 0}, {P_BOOT, 2, false, false, 0}};  // 켤 때 누르고 있던 것은 무시
  static uint32_t clickAt = 0;   // 가운데를 한 번 누른 뒤 두 번째를 기다리는 중
  for (auto &k : b) {
    bool now = digitalRead(k.pin) == LOW;
    uint32_t held = millis() - k.t;
    if (now && !k.down && held > 30) {
      k.down = true; k.sent = false; k.t = millis();
      if (k.id) sendKey(k.id, 1);                      // 음량: 누르는 즉시
    } else if (!now && k.down && held > 30) {
      if (!k.id && !k.sent) {
        if (clickAt) { clickAt = 0; sendKey(0, 2); }
        else clickAt = millis() | 1;
      }
      k.down = false; k.t = millis();
    } else if (now && k.down && !k.id && !k.sent && held > 3000) {
      k.sent = true; clickAt = 0; powerOff();
    } else if (now && k.down && k.id && held > 500) {  // 음량: 누르고 있으면 계속
      k.t = millis() - 250; sendKey(k.id, 1);
    }
  }
  if (clickAt && !b[0].down && millis() - clickAt > 350) { clickAt = 0; sendKey(0, 1); }
}

static bool unb64(const char *s, String &out) {
  out = "";
  if (!strcmp(s, "-")) return true;
  uint8_t b[100]; size_t n;
  if (mbedtls_base64_decode(b, sizeof b - 1, &n, (const uint8_t *)s, strlen(s))) return false;
  b[n] = 0;
  out = (char *)b;
  return true;
}

static void info(const char *what) {
  const char *w = !ssid.length() ? "none" : WiFi.status() == WL_CONNECTED ? "ok" : "fail";
  Serial.printf("AIBISEO %s ver=%s wifi=%s ip=%s rssi=%d pc=%d up=%lus reset=%d links=%lu end=%s drops=%lu heap=%lu senderr=%d wifidrops=%lu why=%d\n", what, FW_VERSION, w, WiFi.localIP().toString().c_str(), WiFi.RSSI(), authed,
                millis() / 1000, esp_reset_reason(), links, lastEnd, drops, (unsigned long)ESP.getFreeHeap(), sendErr, wifiDrops, wifiWhy);
}

static void pollUsb() {
  static char line[400];
  static size_t n = 0;
  while (Serial.available()) {
    char c = Serial.read();
    if (c != '\n') { if (n < sizeof line - 1) line[n++] = c; continue; }
    line[n] = 0; n = 0;
    if (!strncmp(line, "INFO", 4)) info("info");
    else if (!strncmp(line, "CFG ", 4)) {
      char a[160], b[160], k[65];
      String s, p;
      if (sscanf(line + 4, "%159s %159s %64s", a, b, k) != 3 || strlen(k) != 64 || !unb64(a, s) || !unb64(b, p) || !s.length()) { info("bad"); continue; }
      for (int i = 0; i < 32; i++) { char h[3] = {k[2 * i], k[2 * i + 1], 0}; key[i] = strtoul(h, nullptr, 16); }
      prefs.putString("ssid", s); prefs.putString("pass", p); prefs.putBytes("key", key, 32);
      if (s != ssid || p != pass || !haveKey) cfgChanged = true;
      ssid = s; pass = p; haveKey = true;
      info("saved");
    }
  }
}

void setup() {
  pinMode(P_BATEN, OUTPUT);
  rtc_gpio_deinit((gpio_num_t)P_PWR);
  pinMode(P_PWR, INPUT_PULLUP);
  delay(5);
  if (digitalRead(P_PWR) == LOW) {  // 가운데 단추로 켜는 중: 3초를 채워야 켜짐 (전지는 손을 떼면 저절로 꺼짐)
    while (digitalRead(P_PWR) == LOW && millis() < 2800) delay(10);
    if (millis() < 2800) { digitalWrite(P_BATEN, LOW); delay(100); sleepNow(); }
  }
  digitalWrite(P_BATEN, HIGH);      // 전지 전원 유지
  pinMode(P_CHG, INPUT_PULLUP);
  for (int p : {P_PWR, P_PLUS, P_BOOT}) pinMode(p, INPUT_PULLUP);
  Serial.setRxBufferSize(1024);
  Serial.begin(115200);
  Serial.setTxTimeoutMs(50);
  sendLock = xSemaphoreCreateMutex();
  msgBuf = (uint8_t *)ps_malloc(MAX_MSG);
  frameBuf = (uint8_t *)ps_malloc(FRAME);
  inflator = (tinfl_decompressor *)malloc(sizeof(tinfl_decompressor));
  audioBuf = xStreamBufferCreateWithCaps(RATE * 2 * 3, 1, MALLOC_CAP_SPIRAM);
  if (!msgBuf || !frameBuf || !inflator || !audioBuf) { Serial.println("AIBISEO memory fail"); return; }
  prefs.begin("aibiseo");
  ssid = prefs.getString("ssid", "");
  pass = prefs.getString("pass", "");
  haveKey = prefs.getBytes("key", key, 32) == 32;
  displayInit();
  Wire.begin(P_SDA, P_SCL, 400000);
  touchInit();
  audioInit();
  WiFi.persistent(false);
  WiFi.onEvent([](arduino_event_id_t, arduino_event_info_t i) { wifiDrops++; wifiWhy = i.wifi_sta_disconnected.reason; }, ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  xTaskCreatePinnedToCore(netTask, "net", 10240, nullptr, 4, nullptr, 0);
  xTaskCreatePinnedToCore(speakerTask, "spk", 4096, nullptr, 10, nullptr, 1);
  xTaskCreatePinnedToCore(micTask, "mic", 4096, nullptr, 9, nullptr, 1);
  esp_lcd_panel_disp_on_off(panel, true);
}

void loop() {
  static uint32_t bat = 0;
  pollTouch();
  pollButtons();
  pollUsb();
  if (authed && millis() - bat > 3000) {
    bat = millis();
    uint16_t mv = analogReadMilliVolts(P_BATADC) * 3;
    uint8_t m[3] = {(uint8_t)mv, (uint8_t)(mv >> 8), digitalRead(P_CHG) == LOW};
    sendMsg('b', m, 3);
  }
  delay(5);
}
