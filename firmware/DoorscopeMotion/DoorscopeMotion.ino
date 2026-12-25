// Doorscope motion-by-frame-difference -> single JPEG -> ntfy (no continuous stream)
// Target: AI-Thinker ESP32-CAM with RHYX/GC2145 (no HW JPEG; software JPEG only on motion)
#include <Arduino.h>
#include "esp_camera.h"
#include "img_converters.h"
#include <WiFi.h>
#include <HTTPClient.h>
#include "esp_system.h"

// ===== WiFi =====
#include "secrets.h"  // copy secrets.h.example to secrets.h

// ===== ntfy =====
// NTFY_HOST is defined in secrets.h
const int NTFY_PORT = 8095;
const char *NTFY_TOPIC = "doorscope";

// ===== motion tuning =====
const int CAPTURE_INTERVAL_MS = 800;  // how often we sample a frame
const int PIX_DELTA = 14;             // per-sample brightness change to count as "changed"
const int MOVE_COUNT = 45;            // how many changed samples => motion
const unsigned long COOLDOWN_MS = 20000;  // min gap between alerts

// QVGA 320x240, sample every 8px -> 40 x 30 = 1200 samples
#define FRAME_W 320
#define FRAME_H 240
#define STEP 8
#define NX (FRAME_W / STEP)
#define NY (FRAME_H / STEP)
#define NSAMP (NX * NY)

static uint8_t prevSamp[NSAMP];
static bool havePrev = false;
unsigned long lastSent = 0;

// ===== AI-Thinker ESP32-CAM pin map =====
#define PWDN_GPIO_NUM 32
#define RESET_GPIO_NUM -1
#define XCLK_GPIO_NUM 0
#define SIOD_GPIO_NUM 26
#define SIOC_GPIO_NUM 27
#define Y9_GPIO_NUM 35
#define Y8_GPIO_NUM 34
#define Y7_GPIO_NUM 39
#define Y6_GPIO_NUM 36
#define Y5_GPIO_NUM 21
#define Y4_GPIO_NUM 19
#define Y3_GPIO_NUM 18
#define Y2_GPIO_NUM 5
#define VSYNC_GPIO_NUM 25
#define HREF_GPIO_NUM 23
#define PCLK_GPIO_NUM 22

bool initCamera() {
  camera_config_t config;
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;
  config.pin_d0 = Y2_GPIO_NUM;
  config.pin_d1 = Y3_GPIO_NUM;
  config.pin_d2 = Y4_GPIO_NUM;
  config.pin_d3 = Y5_GPIO_NUM;
  config.pin_d4 = Y6_GPIO_NUM;
  config.pin_d5 = Y7_GPIO_NUM;
  config.pin_d6 = Y8_GPIO_NUM;
  config.pin_d7 = Y9_GPIO_NUM;
  config.pin_xclk = XCLK_GPIO_NUM;
  config.pin_pclk = PCLK_GPIO_NUM;
  config.pin_vsync = VSYNC_GPIO_NUM;
  config.pin_href = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn = PWDN_GPIO_NUM;
  config.pin_reset = RESET_GPIO_NUM;
  config.xclk_freq_hz = 20000000;
#ifdef USE_OV2640
  config.pixel_format = PIXFORMAT_GRAYSCALE;  // OV2640: 1 byte/px, efficient for motion diff
#else
  config.pixel_format = PIXFORMAT_RGB565;     // RHYX fallback: no HW JPEG
#endif
  config.frame_size = FRAMESIZE_QVGA;         // 320x240
  config.fb_location = CAMERA_FB_IN_PSRAM;
  config.fb_count = 2;
  config.grab_mode = CAMERA_GRAB_LATEST;
  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("Camera init failed: 0x%x\n", err);
    return false;
  }
  return true;
}

// sample one luma byte per STEP grid point into out[]; returns sample count
int buildSamples(camera_fb_t *fb, uint8_t *out) {
  int w = (int)fb->width;
  int h = (int)fb->height;
  int k = 0;
  for (int y = 0; y < h && k < NSAMP; y += STEP) {
    for (int x = 0; x < w && k < NSAMP; x += STEP) {
#ifdef USE_OV2640
      // GRAYSCALE: 1 byte per pixel
      out[k++] = fb->buf[(size_t)y * w + x];
#else
      // RGB565: 2 bytes per pixel, use low byte as brightness proxy
      out[k++] = fb->buf[((size_t)y * w + x) * 2];
#endif
    }
  }
  return k;
}

int diffSamples(const uint8_t *a, const uint8_t *b, int count) {
  int changed = 0;
  for (int i = 0; i < count; i++) {
    int d = (int)a[i] - (int)b[i];
    if (d < 0) d = -d;
    if (d > PIX_DELTA) changed++;
  }
  return changed;
}

void sendSnapshot(camera_fb_t *fb) {
  if (WiFi.status() != WL_CONNECTED) return;
  uint8_t *jpg = NULL;
  size_t jpg_len = 0;
#ifdef USE_OV2640
  // GRAYSCALE -> JPEG via software (OV2640 still benefits from proper luma data)
  if (!frame2jpg(fb, 80, &jpg, &jpg_len)) {
#else
  if (!frame2jpg(fb, 80, &jpg, &jpg_len)) {
#endif
    Serial.println("jpg convert failed");
    return;
  }
  HTTPClient http;
  String url = String("http://") + NTFY_HOST + ":" + NTFY_PORT + "/" + NTFY_TOPIC;
  http.begin(url);
  http.addHeader("Content-Type", "image/jpeg");
  http.addHeader("Filename", "doorscope.jpg");
  http.addHeader("Title", "Doorscope");
  http.addHeader("Message", "motion detected");
  http.addHeader("Tags", "rotating_light");
  http.addHeader("Priority", "high");
  int code = http.POST(jpg, jpg_len);
  Serial.printf("ntfy POST %u bytes -> HTTP %d\n", (unsigned)jpg_len, code);
  http.end();
  free(jpg);
}

void connectWiFi() {
  WiFi.setTxPower(WIFI_POWER_8_5dBm);  // reduce current draw for USB-TTL power
  WiFi.mode(WIFI_STA);
  WiFi.begin(ssid, password);
  Serial.print("WiFi connecting");
  unsigned long t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 20000) {
    delay(500);
    Serial.print(".");
  }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("IP: ");
    Serial.println(WiFi.localIP());
  }
}

void setup() {
  Serial.begin(115200);
  Serial.println();
  Serial.printf("Reset reason: %d\n", (int)esp_reset_reason());
  if (!initCamera()) Serial.println("WARNING: camera not ready");
  connectWiFi();
  Serial.println("Ready. Watching for motion...");
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) connectWiFi();

  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) {
    delay(CAPTURE_INTERVAL_MS);
    return;
  }

  static uint8_t cur[NSAMP];
  int n = buildSamples(fb, cur);

  if (havePrev) {
    int changed = diffSamples(cur, prevSamp, n);
    if (changed > MOVE_COUNT && (millis() - lastSent > COOLDOWN_MS)) {
      lastSent = millis();
      Serial.printf("Motion (%d/%d changed) -> sending photo\n", changed, n);
      sendSnapshot(fb);
    }
  }
  memcpy(prevSamp, cur, n);
  havePrev = true;

  esp_camera_fb_return(fb);
  delay(CAPTURE_INTERVAL_MS);
}
