# YOLOCAM — ESP32-CAM + YOLO door viewer

[日本語](README.md)

An ESP32-CAM sits behind a door peephole and only serves images. A Linux server on the same LAN (Docker, no GPU) polls it every 3 seconds, runs YOLO11s person detection, and sends a photo to Discord or Telegram when a person appears in two consecutive frames.

| Folder | Contents |
|---|---|
| `firmware/CameraWebServer/` | Current firmware for JPEG-capable sensors (OV2640) |
| `firmware/DoorscopeMotion/` | Older on-camera motion detection for sensors without JPEG (GC2145), posts to ntfy |
| `server/` | Detection, notifications, Discord bot, health check, Docker Compose |
| `hardware/ir-illuminator/` | 940nm IR illuminator schematic (KiCad / PDF, design only) |

The board is an AI-Thinker ESP32-CAM. The pin table is in the [Japanese README](README.md#カメラのピン割り当て).

## Setup

Firmware (requires arduino-esp32 **3.x**):

```bash
cd firmware/CameraWebServer
cp secrets.h.example secrets.h      # Wi-Fi, optional static IP
arduino-cli compile --fqbn esp32:esp32:esp32cam .
arduino-cli upload  --fqbn esp32:esp32:esp32cam -p <PORT> .
```

Server:

```bash
cd server
cp .env.example .env                # camera URLs and notification target
docker compose up -d                # add --profile bot for the Discord bot
docker logs -f doorscope-subscriber
```

### Several cameras

List them in `.env`; all cameras are then polled in parallel. If `CAMERAS` is empty, the single `SNAP_URL` camera is used.

```bash
CAMERAS=entrance=http://192.168.1.151,back=http://192.168.1.152
```

Give each board its own IP. Confirmation, cooldown and offline alerts are tracked per camera. Snapshots go to `snapshots/<name>/` and MQTT topics to `emhealth/doorscope/<name>/...`. All cameras share one YOLO model and frames are inferred one at a time, so with many cameras use `yolo11n.pt` or a longer `POLL_INTERVAL`.

Discord commands: `/now`, `/status`, `/bright`, `/cam`, `/register`, `/menu`. With several cameras, pick one with the `camera` option (`/now` and `/status` default to all).

Face recognition is optional: it needs the `face_recognition` package, which is not installed by default.

## Notes

- The camera and the snapshot viewer have no authentication. Keep them on your LAN.
- The camera records visitors and passers-by, and snapshots are never deleted automatically. Check the rules that apply to you.

## License

Original code is MIT. `firmware/CameraWebServer/` derives from the Espressif [arduino-esp32](https://github.com/espressif/arduino-esp32) example and keeps its upstream license. [Ultralytics YOLO](https://github.com/ultralytics/ultralytics), used at runtime, is AGPL-3.0 or commercial.
