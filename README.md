# YOLOCAM — ESP32-CAM + YOLO ドアスコープカメラ

玄関ドアの覗き穴にESP32-CAMを付け、人が映ったときだけDiscord（またはTelegram）に写真を送るシステムです。
ESP32-CAMは画像を返すだけで、YOLOの推論は同じLAN内のLinuxサーバー（Docker、GPU不要）で行います。

[English](README.en.md)

```mermaid
flowchart LR
  CAM["ESP32-CAM<br/>CameraWebServer"] -- "GET /capture（3秒ごと）" --> SUB["doorscope-subscriber<br/>YOLO11s"]
  SUB -- "写真付き通知" --> DC["Discord webhook / Telegram"]
  SUB --> SNAP[("snapshots/")]
  SUB -- "検知統計" --> MQTT["mosquitto (MQTT)"]
  BOT["doorscope-discord<br/>スラッシュコマンド"] -- "/control, /capture" --> CAM
  SNAP --> BOT
```

## 構成

| フォルダ | 内容 |
|---|---|
| `firmware/CameraWebServer/` | 現行ファーム。`/capture` `/control` `/status` を提供 |
| `firmware/DoorscopeMotion/` | 旧ファーム。カメラ側でフレーム差分を取り、ntfyへ直接送信（JPEG非対応センサー用） |
| `server/` | YOLO検知・通知、Discord bot、死活監視、Docker Compose |
| `hardware/ir-illuminator/` | 940nm赤外線照明の回路図（KiCad / PDF、設計のみ） |

## カメラモジュール

| 項目 | 内容 |
|---|---|
| ボード | AI-Thinker ESP32-CAM（ESP32-D0WD、Flash 4MB、PSRAMあり） |
| センサー | OV2640（ハードウェアJPEGあり）→ `CameraWebServer` |
| | GC2145 / RHYX M21-45（JPEGなし）→ `DoorscopeMotion` |
| 給電 | ESP32-CAM-MB経由のUSB 5V |
| 無線 | 2.4GHz Wi-Fiのみ |
| ボード設定 | `esp32:esp32:esp32cam` |

### カメラのピン割り当て

| 信号 | GPIO | 信号 | GPIO |
|---|---|---|---|
| PWDN | 32 | Y9 (D7) | 35 |
| RESET | 未接続 | Y8 (D6) | 34 |
| XCLK | 0 | Y7 (D5) | 39 |
| SIOD (SDA) | 26 | Y6 (D4) | 36 |
| SIOC (SCL) | 27 | Y5 (D3) | 21 |
| VSYNC | 25 | Y4 (D2) | 19 |
| HREF | 23 | Y3 (D1) | 18 |
| PCLK | 22 | Y2 (D0) | 5 |
| フラッシュLED | 4 | | |

### 赤外線照明

940nm LED 24個を3直列＋56Ωの8列で並べ、USB 5Vで駆動します（設計値は合計約150mA）。IRカットフィルターのないNoIRレンズが必要です。

## セットアップ

### 1. ファームウェア

`CameraWebServer` にはarduino-esp32 **3.x** が必要です（2.xでは `ledcAttach` がなくコンパイルできません）。

```bash
cd firmware/CameraWebServer
cp secrets.h.example secrets.h      # Wi-Fiと、必要なら固定IPを記入
arduino-cli compile --fqbn esp32:esp32:esp32cam .
arduino-cli upload  --fqbn esp32:esp32:esp32cam -p <PORT> .
```

自動で書き込みモードに入らないときは、BOOTを押したままRSTを押して離し、BOOTを離します。

### 2. サーバー

```bash
cd server
cp .env.example .env                # カメラのURLと通知先を記入
docker compose up -d                # Discord botも使うなら --profile bot を付ける
docker logs -f doorscope-subscriber
```

初回はパッケージとYOLOモデルを取得するため、起動に時間がかかります。

顔認識（`[Known: 名前]` 表示）は任意機能です。`face_recognition` はdlibのビルドが必要なため標準では入れておらず、その場合は `[Unknown person 1.00]` と表示されます。

### 3. 死活監視（任意）

カメラとコンテナを確認し、状態が変わったときだけDiscordに通知します。`jq` が必要です。

```cron
*/5 * * * * CAM_URL=http://192.168.1.151/capture /path/to/server/doorscope_watch.sh
```

## Discordコマンド

| コマンド | 動作 |
|---|---|
| `/now` | 今すぐ撮影 |
| `/status` | カメラとセンサーの状態 |
| `/bright` | 明るさ（-2〜2） |
| `/cam <var> <val>` | センサー設定を直接変更 |
| `/register <name>` | 最新画像を既知の顔として登録 |
| `/menu` | ボタン操作メニュー |

## 検知の調整

| 変数 | 既定値 | 意味 |
|---|---|---|
| `NOTIFY_MIN_CONF` | 0.45 | YOLOの信頼度のしきい値 |
| `YOLO_CONFIRM_FRAMES` | 2 | この回数連続で検知したら通知（夜間の単発誤検知対策） |
| `POLL_INTERVAL` | 3 | 撮影間隔（秒）。長くすると取りこぼしが増える |
| `NOTIFY_COOLDOWN` | 60 | 通知の最短間隔（秒） |
| `YOLO_MODEL` | yolo11s.pt | 軽くするなら `yolo11n.pt` |

## うまくいかないとき

- **数時間でWi-Fiが不安定になる**: 2.4GHzのチャンネル混雑を確認します。この環境では空いているチャンネルへの変更とHT20化で解消しました。
- **`/status` のレジスタ値がすべて0**: センサーのリボンケーブルの接触不良が考えられます。挿し直してください。
- **検知しているのに通知だけ来ない**: ホストのDNSを変更した後は `docker restart doorscope-subscriber` を試します。

## 注意

- カメラとスナップショット閲覧画面には認証がありません。LAN内だけで使い、インターネットに公開しないでください。
- 玄関先の来訪者や通行人が映ります。撮影範囲と画像の保存期間に配慮してください（自動削除はありません）。

## ライセンス

自作部分はMIT Licenseです。`firmware/CameraWebServer/` はEspressifの [arduino-esp32](https://github.com/espressif/arduino-esp32) のサンプルが元で、上流のライセンスに従います。実行時に使う [Ultralytics YOLO](https://github.com/ultralytics/ultralytics) はAGPL-3.0または商用ライセンスです。
