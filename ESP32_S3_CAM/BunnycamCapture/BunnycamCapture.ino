#include "esp_camera.h"
#include <HTTPClient.h>
#include <WiFi.h>

#include "secrets.h"

#if defined(BUNNYCAM_CAMERA2)
#undef DEVICE_ID
#define DEVICE_ID "bunnycam-cam-2"
#endif

namespace {

constexpr uint32_t CAPTURE_INTERVAL_MS = 30000;
constexpr uint32_t WIFI_CONNECT_TIMEOUT_MS = 15000;
constexpr size_t MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
constexpr uint32_t WB_CALIBRATION_START_DELAY_MS = 120000;
constexpr uint32_t WB_SETTLE_MS = 1200;

struct ColorTestPreset {
  int wbMode;
  int saturation;
  const char *tag;
};

constexpr ColorTestPreset COLOR_TEST_PRESETS[] = {
    {0, 0, "cal_auto"},
    {0, -1, "cal_sat_m1"},
    {0, -2, "cal_sat_m2"},
    {3, 0, "cal_office"},
    {4, 0, "cal_home"},
    {1, 0, "cal_sunny"},
    {2, 0, "cal_cloudy"},
};
#if !defined(BUNNYCAM_COLOR_CALIBRATION)
constexpr size_t COLOR_TEST_PRESET_COUNT =
    sizeof(COLOR_TEST_PRESETS) / sizeof(COLOR_TEST_PRESETS[0]);
size_t colorTestIndex = 0;
bool colorTestFinished = false;
#endif

// DFRobot's onboard camera LED is GPIO3. Keep it in one state for every frame.
constexpr int CAMERA_LED_PIN = 3;

#if defined(BUNNYCAM_COLOR_CALIBRATION)
constexpr int CAMERA_IR_PIN = 47;
constexpr uint32_t DARK_CHANGEOVER_MS = 90000;
constexpr int CALIBRATION_PAIRS = 3;
#endif

// DFR1154 camera pin definitions.
constexpr int PWDN_GPIO_NUM = -1;
constexpr int RESET_GPIO_NUM = -1;
constexpr int XCLK_GPIO_NUM = 5;
constexpr int Y9_GPIO_NUM = 4;
constexpr int Y8_GPIO_NUM = 6;
constexpr int Y7_GPIO_NUM = 7;
constexpr int Y6_GPIO_NUM = 14;
constexpr int Y5_GPIO_NUM = 17;
constexpr int Y4_GPIO_NUM = 21;
constexpr int Y3_GPIO_NUM = 18;
constexpr int Y2_GPIO_NUM = 16;
constexpr int VSYNC_GPIO_NUM = 1;
constexpr int HREF_GPIO_NUM = 2;
constexpr int PCLK_GPIO_NUM = 15;
constexpr int SIOD_GPIO_NUM = 8;
constexpr int SIOC_GPIO_NUM = 9;

bool initCamera() {
  camera_config_t config = {};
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
  config.pixel_format = PIXFORMAT_JPEG;
  config.frame_size = FRAMESIZE_UXGA;
  config.jpeg_quality = 10;
  config.fb_count = 2;
  config.fb_location = CAMERA_FB_IN_PSRAM;
  config.grab_mode = CAMERA_GRAB_LATEST;

  const esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("Camera init failed: 0x%x\n", err);
    return false;
  }

  sensor_t *sensor = esp_camera_sensor_get();
  if (sensor) {
    Serial.printf("Camera sensor PID: 0x%04x\n", sensor->id.PID);
    // The camera is mounted upside down; both flips rotate the image 180°.
    sensor->set_vflip(sensor, 1);
    sensor->set_hmirror(sensor, 1);
    // The fixed indoor/outdoor presets looked greener in the comparison set.
    sensor->set_whitebal(sensor, 1);
    sensor->set_awb_gain(sensor, 1);
    sensor->set_wb_mode(sensor, 0);
    if (sensor->id.PID == OV3660_PID) {
      sensor->set_brightness(sensor, 1);
      sensor->set_saturation(sensor, -2);
    }
  }

  Serial.println("Camera ready");
  return true;
}

bool connectWiFi() {
  if (WiFi.status() == WL_CONNECTED) {
    return true;
  }

  Serial.println("Connecting to configured Wi-Fi network");
  WiFi.disconnect();
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  const uint32_t startedAt = millis();
  while (WiFi.status() != WL_CONNECTED &&
         millis() - startedAt < WIFI_CONNECT_TIMEOUT_MS) {
    delay(250);
  }

  if (WiFi.status() != WL_CONNECTED) {
    Serial.printf("Wi-Fi unavailable (status %d); will retry next cycle\n", WiFi.status());
    return false;
  }

  Serial.print("Connected; IP: ");
  Serial.println(WiFi.localIP());
  return true;
}

void scanConfiguredNetwork() {
  Serial.println("Scanning for configured 2.4 GHz network...");
  const int count = WiFi.scanNetworks();
  if (count < 0) {
    Serial.printf("Wi-Fi scan failed (status %d)\n", count);
    return;
  }

  bool found = false;
  int strongestRssi = -127;
  for (int i = 0; i < count; ++i) {
    if (WiFi.SSID(i).equals(WIFI_SSID)) {
      found = true;
      const int rssi = WiFi.RSSI(i);
      if (rssi > strongestRssi) {
        strongestRssi = rssi;
      }
    }
  }

  if (found) {
    Serial.printf("Configured network visible: yes (%d dBm)\n", strongestRssi);
  } else {
    Serial.println("Configured network visible: no");
  }
  WiFi.scanDelete();
}

void sendImage(const camera_fb_t *frame, const char *imageType) {
  if (!connectWiFi()) {
    return;
  }
  if (frame->len > MAX_UPLOAD_BYTES) {
    Serial.printf("Image too large for Pi upload limit: %u bytes\n", frame->len);
    return;
  }

  const String url = String(SERVER_URL) + "?device=" + DEVICE_ID + "&type=" + imageType;
  HTTPClient http;
  http.setConnectTimeout(5000);
  http.setTimeout(10000);

  if (!http.begin(url)) {
    Serial.println("Could not start HTTP request");
    return;
  }

  http.addHeader("Content-Type", "image/jpeg");
  const int status = http.POST(frame->buf, frame->len);
  if (status > 0) {
    Serial.printf("Uploaded %u bytes; HTTP %d\n", frame->len, status);
  } else {
    Serial.printf("Upload failed: %s\n", http.errorToString(status).c_str());
  }
  http.end();
}

void captureAndSend(const char *imageType) {
  camera_fb_t *frame = esp_camera_fb_get();
  if (!frame) {
    Serial.println("Camera returned no frame");
    return;
  }

  Serial.printf("Captured %ux%u, %u bytes\n", frame->width, frame->height, frame->len);
  sendImage(frame, imageType);
  esp_camera_fb_return(frame);
}

void applyColorTestPreset(const ColorTestPreset &preset) {
  sensor_t *sensor = esp_camera_sensor_get();
  if (!sensor) {
    return;
  }

  if (preset.wbMode == 0) {
    sensor->set_wb_mode(sensor, 0);
    sensor->set_awb_gain(sensor, 1);
    sensor->set_whitebal(sensor, 1);
  } else {
    sensor->set_whitebal(sensor, 0);
    sensor->set_awb_gain(sensor, 0);
    sensor->set_wb_mode(sensor, preset.wbMode);
  }
  sensor->set_saturation(sensor, preset.saturation);
  Serial.printf("Color comparison: %s\n", preset.tag);
}

#if defined(BUNNYCAM_COLOR_CALIBRATION)
void captureCalibrationPairs(const char *normalTag, const char *reducedTag) {
  const ColorTestPreset presets[] = {{0, 0, normalTag}, {0, -2, reducedTag}};
  for (int pair = 0; pair < CALIBRATION_PAIRS; ++pair) {
    for (const ColorTestPreset &preset : presets) {
      applyColorTestPreset(preset);
      delay(WB_SETTLE_MS);
      // Flush queued frames captured before the sensor settings changed.
      for (int i = 0; i < 2; ++i) {
        camera_fb_t *stale = esp_camera_fb_get();
        if (stale) {
          esp_camera_fb_return(stale);
        }
      }
      captureAndSend(preset.tag);
    }
  }
}

void runColorCalibration() {
  Serial.println("Color check: keep room lights on during the initial 120-second wait.");
  delay(WB_CALIBRATION_START_DELAY_MS);
  digitalWrite(CAMERA_LED_PIN, LOW);
  captureCalibrationPairs("cal_lit_sat0", "cal_lit_sat_m2");

  digitalWrite(CAMERA_LED_PIN, HIGH);
  Serial.println("Lit captures complete. Turn room lights off now. Dark captures begin in 90 seconds.");
  delay(DARK_CHANGEOVER_MS);
  digitalWrite(CAMERA_LED_PIN, LOW);
  captureCalibrationPairs("cal_dark_sat0", "cal_dark_sat_m2");

  applyColorTestPreset(COLOR_TEST_PRESETS[0]);
  digitalWrite(CAMERA_LED_PIN, HIGH);
  Serial.println("Color check complete. Regular uploads resumed; IR remains off.");
}
#endif

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(1000);

#if defined(BUNNYCAM_COLOR_CALIBRATION)
  pinMode(CAMERA_IR_PIN, OUTPUT);
  digitalWrite(CAMERA_IR_PIN, LOW);
#endif
  pinMode(CAMERA_LED_PIN, OUTPUT);
  digitalWrite(CAMERA_LED_PIN, HIGH);

  if (!initCamera()) {
    while (true) {
      delay(1000);
    }
  }

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  scanConfiguredNetwork();
  connectWiFi();
#if defined(BUNNYCAM_COLOR_CALIBRATION)
  runColorCalibration();
#else
  Serial.println("Color comparison starts in 120 seconds; return camera to its lit position");
  delay(WB_CALIBRATION_START_DELAY_MS);
#endif
}

void loop() {
#if !defined(BUNNYCAM_COLOR_CALIBRATION)
  if (!colorTestFinished && colorTestIndex < COLOR_TEST_PRESET_COUNT) {
    const ColorTestPreset &preset = COLOR_TEST_PRESETS[colorTestIndex++];
    applyColorTestPreset(preset);
    delay(WB_SETTLE_MS);
    captureAndSend(preset.tag);
    return;
  }

  if (!colorTestFinished) {
    applyColorTestPreset(COLOR_TEST_PRESETS[0]);
    colorTestFinished = true;
  }
#endif

  captureAndSend("sample");
  delay(CAPTURE_INTERVAL_MS);
}
