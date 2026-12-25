#!/usr/bin/env python3
import sys, os, pathlib, shutil

try:
    import face_recognition
    FACE_RECOGNITION_AVAILABLE = True
except ImportError:
    FACE_RECOGNITION_AVAILABLE = False

_cv2_qt = pathlib.Path('/usr/local/lib/python3.12/site-packages/cv2/qt')
if _cv2_qt.exists():
    shutil.rmtree(str(_cv2_qt), ignore_errors=True)
    print('Removed stale cv2/qt dir', flush=True)

try:
    import cv2 as _cv2_check
    assert hasattr(_cv2_check, 'resize'), 'broken'
    print(f'cv2 OK {_cv2_check.__version__}', flush=True)
except Exception as _cv2_err:
    print(f'cv2 import failed ({_cv2_err}), activating PIL shim', flush=True)
    import types, io
    import numpy as _np
    _cv2 = types.ModuleType('cv2')
    _cv2.__version__ = '4.10.0'
    _cv2.INTER_NEAREST = 0;  _cv2.INTER_LINEAR = 1;  _cv2.INTER_CUBIC = 2
    _cv2.INTER_AREA = 3;     _cv2.INTER_LANCZOS4 = 4
    _cv2.BORDER_CONSTANT = 0; _cv2.BORDER_REPLICATE = 1; _cv2.BORDER_REFLECT = 4
    _cv2.COLOR_BGR2RGB = 4;  _cv2.COLOR_RGB2BGR = 3;  _cv2.COLOR_BGR2GRAY = 6
    _cv2.COLOR_GRAY2BGR = 8; _cv2.COLOR_BGRA2BGR = 24; _cv2.COLOR_BGRA2RGB = 56
    _cv2.IMREAD_COLOR = 1;   _cv2.IMREAD_GRAYSCALE = 0; _cv2.IMREAD_UNCHANGED = -1
    _cv2.IMWRITE_JPEG_QUALITY = 1; _cv2.FILLED = -1
    _cv2.CAP_PROP_FRAME_COUNT = 7; _cv2.CAP_PROP_FPS = 5
    _cv2.CAP_PROP_FRAME_WIDTH = 3; _cv2.CAP_PROP_FRAME_HEIGHT = 4
    def _imread(path, flags=None):
        try:
            from PIL import Image
            mode = 'L' if flags == 0 else 'RGB'
            arr = _np.array(Image.open(path).convert(mode))
            return arr if arr.ndim == 2 else arr[:, :, ::-1].copy()
        except Exception:
            return None
    def _imdecode(buf, flags=None):
        try:
            from PIL import Image
            data = bytes(buf) if isinstance(buf, _np.ndarray) else bytes(buf)
            mode = 'L' if flags == 0 else 'RGB'
            arr = _np.array(Image.open(io.BytesIO(data)).convert(mode))
            return arr if arr.ndim == 2 else arr[:, :, ::-1].copy()
        except Exception:
            return None
    def _imencode(ext, img, params=None):
        try:
            from PIL import Image
            arr = img[:, :, ::-1] if img.ndim == 3 else img
            buf = io.BytesIO()
            fmt = ext.lstrip('.').upper()
            if fmt == 'JPG': fmt = 'JPEG'
            Image.fromarray(arr.astype(_np.uint8)).save(buf, format=fmt)
            return True, _np.frombuffer(buf.getvalue(), dtype=_np.uint8)
        except Exception:
            return False, None
    def _resize(src, dsize, dst=None, fx=None, fy=None, interpolation=None):
        try:
            from PIL import Image
            if dsize and dsize[0] > 0 and dsize[1] > 0:
                w, h = int(dsize[0]), int(dsize[1])
            elif fx is not None and fy is not None:
                h, w = int(src.shape[0] * fy), int(src.shape[1] * fx)
            else:
                return src
            pil = Image.fromarray(src.astype(_np.uint8))
            return _np.array(pil.resize((w, h), Image.BILINEAR))
        except Exception:
            return src
    def _cvtColor(src, code, **kw):
        try:
            if code in (3, 4):
                return src[:, :, ::-1].copy()
            elif code == 6:
                b, g, r = (src[:, :, i].astype(float) for i in range(3))
                return (0.114 * b + 0.587 * g + 0.299 * r).astype(_np.uint8)
            elif code == 8:
                return _np.stack([src, src, src], axis=2)
            elif code == 24:
                return src[:, :, :3].copy()
        except Exception:
            pass
        return src
    def _copyMakeBorder(src, top, bottom, left, right, borderType=None, dst=None, value=None):
        try:
            fill = value if hasattr(value, '__len__') else (114 if value is None else int(value))
            if src.ndim == 3:
                h, w, c = src.shape
                result = _np.empty((h + top + bottom, w + left + right, c), dtype=src.dtype)
                if hasattr(fill, '__len__'):
                    for ch in range(c):
                        result[:, :, ch] = fill[ch] if ch < len(fill) else 114
                else:
                    result[:] = fill
                result[top:top + h, left:left + w] = src
            else:
                h, w = src.shape
                v = fill[0] if hasattr(fill, '__len__') else fill
                result = _np.full((h + top + bottom, w + left + right), v, dtype=src.dtype)
                result[top:top + h, left:left + w] = src
            return result
        except Exception:
            return src
    class _VideoCapture:
        def __init__(self, *a): pass
        def isOpened(self): return False
        def read(self): return False, None
        def get(self, p): return 0.0
        def set(self, p, v): return False
        def release(self): pass
    _cv2.imread = _imread;         _cv2.imdecode = _imdecode;   _cv2.imencode = _imencode
    _cv2.resize = _resize;         _cv2.cvtColor = _cvtColor;   _cv2.copyMakeBorder = _copyMakeBorder
    _cv2.rectangle  = lambda img, *a, **kw: img
    _cv2.putText    = lambda img, *a, **kw: img
    _cv2.getTextSize = lambda *a: ((100, 20), 5)
    _cv2.line       = lambda img, *a, **kw: img
    _cv2.circle     = lambda img, *a, **kw: img
    _cv2.fillPoly   = lambda img, *a, **kw: img
    _cv2.VideoCapture = _VideoCapture
    sys.modules['cv2'] = _cv2

import json, time, requests, threading, hashlib
from datetime import datetime, timezone, timedelta
JST = timezone(timedelta(hours=9))
import paho.mqtt.client as mqtt
from cameras import load_cameras, valid_face_name


def _mqtt_auth(_c):
    """MQTT_USER が設定されていれば認証情報を渡す。未設定なら匿名接続のまま。"""
    _u = os.environ.get("MQTT_USER")
    if _u:
        _c.username_pw_set(_u, os.environ.get("MQTT_PASS"))

MQTT_HOST = os.getenv('MQTT_HOST', 'mosquitto')
MQTT_PORT = int(os.getenv('MQTT_PORT', '1883'))
SAVE_DIR  = os.getenv('SAVE_DIR',  '/snapshots')
MODEL_DIR = os.getenv('MODEL_DIR', '/model')

pathlib.Path(SAVE_DIR).mkdir(parents=True, exist_ok=True)
pathlib.Path(MODEL_DIR).mkdir(parents=True, exist_ok=True)

CAMERAS          = load_cameras()
for _c in CAMERAS:
    pathlib.Path(_c.save_dir).mkdir(parents=True, exist_ok=True)
POLL_INTERVAL    = float(os.getenv('POLL_INTERVAL', '2'))  # Reduced from 5s for faster motion capture
SNAP_TIMEOUT     = float(os.getenv('SNAP_TIMEOUT', '10'))
SAVE_COOLDOWN    = int(os.getenv('SAVE_COOLDOWN', '20'))

TELEGRAM_TOKEN   = os.getenv('TELEGRAM_TOKEN', '')
TELEGRAM_CHAT_ID = os.getenv('TELEGRAM_CHAT_ID', '')
TG_API           = f'https://api.telegram.org/bot{TELEGRAM_TOKEN}'
DISCORD_WEBHOOK  = os.getenv('DISCORD_WEBHOOK', '')
NOTIFY_LABELS    = set(os.getenv('NOTIFY_LABELS', 'person').split(','))
NOTIFY_MIN_CONF  = float(os.getenv('NOTIFY_MIN_CONF', '0.25'))
NOTIFY_COOLDOWN  = int(os.getenv('NOTIFY_COOLDOWN', '60'))

# YOLO: yolov8n は夜間ノイズで誤検出が多く、閾値0.20では person が20〜38%で頻発した。
# YOLO11s へ更新し、推論段階で閾値(NOTIFY_MIN_CONF)と person クラス(0)のみに絞る。
YOLO_MODEL       = os.getenv('YOLO_MODEL', 'yolo11s.pt')
YOLO_PERSON_ONLY = os.getenv('YOLO_PERSON_ONLY', '1') == '1'
# 連続フレーム確認: 単発の誤検知(夜間の舗装路をpersonと誤認 等)で通知しないため、
# 同じラベルが CONFIRM_FRAMES 回連続で閾値以上になった時だけ通知する。
CONFIRM_FRAMES   = int(os.getenv('YOLO_CONFIRM_FRAMES', '2'))

# Send Telegram offline alert if no new frames for this many seconds
OFFLINE_ALERT_AFTER = int(os.getenv('OFFLINE_ALERT_AFTER', '120'))


class CamState:
    """Per-camera runtime state; each camera is polled by its own thread."""
    def __init__(self):
        self.last_notify = 0.0
        self.last_live_frame = time.time()
        self.offline_alerted = False
        self.streak = {}

STATE = {c.name: CamState() for c in CAMERAS}

# One model is shared by all cameras, so inference runs one frame at a time
_infer_lock = threading.RLock()

_yolo = None
_yolo_next_attempt = 0.0
_YOLO_RETRY_S = 300

def get_yolo():
    with _infer_lock:
        return _load_yolo()

def _load_yolo():
    global _yolo, _yolo_next_attempt
    if _yolo is not None:
        return _yolo
    now = time.time()
    if now < _yolo_next_attempt:
        return None
    _yolo_next_attempt = now + _YOLO_RETRY_S
    try:
        from ultralytics import YOLO
        model_path = os.path.join(MODEL_DIR, YOLO_MODEL)
        print(f'Loading YOLO from {model_path} ...', flush=True)
        _yolo = YOLO(model_path)
        print('YOLO loaded', flush=True)
    except Exception as e:
        print(f'YOLO load failed (retry in {_YOLO_RETRY_S}s): {e}', flush=True)
    return _yolo

def run_yolo(image_path):
    model = get_yolo()
    if model is None:
        return {}, []
    try:
        kwargs = {'verbose': False, 'conf': NOTIFY_MIN_CONF}
        if YOLO_PERSON_ONLY:
            kwargs['classes'] = [0]
        with _infer_lock:
            results = model(image_path, **kwargs)
        detections = {}
        boxes = []
        for r in results:
            for box in r.boxes:
                cls_name = model.names[int(box.cls)]
                conf = float(box.conf)
                if cls_name not in detections or detections[cls_name] < conf:
                    detections[cls_name] = conf
                x1, y1, x2, y2 = (int(v) for v in box.xyxy[0])
                boxes.append((cls_name, conf, x1, y1, x2, y2))
        if detections:
            print(f'YOLO detected: {detections}', flush=True)
        return detections, boxes
    except Exception as e:
        print(f'YOLO inference error: {e}', flush=True)
        return {}, []

def confirm_detections(detections, _streak):
    """Keep only labels detected for CONFIRM_FRAMES consecutive frames."""
    confirmed = {}
    for label in NOTIFY_LABELS:
        v = detections.get(label, 0.0)
        if v >= NOTIFY_MIN_CONF:
            _streak[label] = _streak.get(label, 0) + 1
        else:
            _streak[label] = 0
        if _streak[label] >= CONFIRM_FRAMES:
            confirmed[label] = v
    return confirmed

def draw_boxes(path, boxes):
    """Draw notify-label detection boxes (person etc.) onto the JPEG in place."""
    targets = [b for b in boxes if b[0] in NOTIFY_LABELS]
    if not targets:
        return
    try:
        import cv2
        img = cv2.imread(path)
        if img is None:
            return
        for cls, conf, x1, y1, x2, y2 in targets:
            cv2.rectangle(img, (x1, y1), (x2, y2), (0, 255, 0), 2)
            label = f'{cls} {conf:.0%}'
            org = (x1, max(14, y1 - 6))
            cv2.putText(img, label, org, cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(img, label, org, cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 0), 1, cv2.LINE_AA)
        cv2.imwrite(path, img, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    except Exception as e:
        print(f'draw_boxes error: {e}', flush=True)

def stamp_timestamp(path, when=None):
    """Burn a JST timestamp into the bottom-left corner of a JPEG (in place)."""
    try:
        import cv2
        img = cv2.imread(path)
        if img is None:
            return
        ts = (when or datetime.now(JST)).strftime('%Y-%m-%d %H:%M:%S')
        org = (6, img.shape[0] - 8)
        cv2.putText(img, ts, org, cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(img, ts, org, cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.imwrite(path, img, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    except Exception as e:
        # PIL shim lacks putText/imwrite — skip stamping rather than fail
        print(f'stamp error: {e}', flush=True)

_known_faces_cache = {}

def load_known_faces():
    """Load known faces from /snapshots/known_faces/ directory"""
    if not FACE_RECOGNITION_AVAILABLE:
        return {}
    global _known_faces_cache
    known_dir = os.path.join(SAVE_DIR, 'known_faces')
    if not os.path.exists(known_dir):
        return _known_faces_cache

    _known_faces_cache = {}
    for name_dir in os.listdir(known_dir):
        person_path = os.path.join(known_dir, name_dir)
        if not os.path.isdir(person_path):
            continue
        encodings = []
        for img_file in os.listdir(person_path):
            if not img_file.lower().endswith(('.jpg', '.png')):
                continue
            try:
                img = face_recognition.load_image_file(os.path.join(person_path, img_file))
                faces = face_recognition.face_encodings(img)
                encodings.extend(faces)
            except Exception as e:
                print(f'Face load error {name_dir}/{img_file}: {e}', flush=True)
        if encodings:
            _known_faces_cache[name_dir] = encodings
    return _known_faces_cache

def recognize_face(image_path, tolerance=0.6):
    with _infer_lock:
        return _recognize_face(image_path, tolerance)

def _recognize_face(image_path, tolerance):
    """Recognize face in image, return (name, distance) or (None, 1.0)"""
    if not FACE_RECOGNITION_AVAILABLE:
        return None, 1.0
    try:
        if not _known_faces_cache:
            load_known_faces()

        img = face_recognition.load_image_file(image_path)
        face_locations = face_recognition.face_locations(img)
        face_encodings = face_recognition.face_encodings(img, face_locations)

        if not face_encodings:
            return None, 1.0

        # Use first detected face
        test_encoding = face_encodings[0]

        best_name = None
        best_distance = 1.0

        for name, known_encodings in _known_faces_cache.items():
            distances = face_recognition.face_distance(known_encodings, test_encoding)
            min_distance = min(distances) if distances.size > 0 else 1.0
            if min_distance < best_distance:
                best_distance = min_distance
                best_name = name

        if best_distance < tolerance:
            return best_name, best_distance
        return None, best_distance
    except Exception as e:
        print(f'Face recognition error: {e}', flush=True)
        return None, 1.0

def send_telegram(text=None, image_path=None, caption=None):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        print(f'Telegram: token or chat_id missing', flush=True)
        return False
    try:
        if image_path:
            print(f'Telegram: sending photo from {image_path} with caption "{caption}"', flush=True)
            with open(image_path, 'rb') as img_f:
                resp = requests.post(
                    f'https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendPhoto',
                    data={'chat_id': TELEGRAM_CHAT_ID, 'caption': caption or ''},
                    files={'photo': img_f},
                    timeout=15,
                )
        else:
            print(f'Telegram: sending message "{text}"', flush=True)
            resp = requests.post(
                f'https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage',
                data={'chat_id': TELEGRAM_CHAT_ID, 'text': text or ''},
                timeout=10,
            )
        if resp.status_code == 200:
            print(f'Telegram: sent OK', flush=True)
            return True
        else:
            print(f'Telegram: status {resp.status_code}, response {resp.text[:200]}', flush=True)
            return False
    except Exception as e:
        print(f'Telegram error: {e}', flush=True)
        return False

def send_discord(text=None, image_path=None, caption=None):
    if not DISCORD_WEBHOOK:
        print('Discord: webhook url missing', flush=True)
        return False
    content = (caption if image_path else text) or ''
    try:
        if image_path:
            print(f'Discord: sending photo from {image_path} with content "{content}"', flush=True)
            with open(image_path, 'rb') as img_f:
                resp = requests.post(
                    DISCORD_WEBHOOK,
                    data={'content': content[:2000]},
                    files={'file': (os.path.basename(image_path), img_f, 'image/jpeg')},
                    timeout=20,
                )
        else:
            print(f'Discord: sending message "{content}"', flush=True)
            resp = requests.post(
                DISCORD_WEBHOOK,
                json={'content': content[:2000]},
                timeout=15,
            )
        if resp.status_code in (200, 204):
            print('Discord: sent OK', flush=True)
            return True
        print(f'Discord: status {resp.status_code}, response {resp.text[:200]}', flush=True)
        return False
    except Exception as e:
        print(f'Discord error: {e}', flush=True)
        return False

def send_notify(text=None, image_path=None, caption=None):
    if DISCORD_WEBHOOK:
        return send_discord(text=text, image_path=image_path, caption=caption)
    return send_telegram(text=text, image_path=image_path, caption=caption)

def notify_phone(cam, save_path, detections):
    st = STATE[cam.name]
    triggered = {k: v for k, v in detections.items()
                 if k in NOTIFY_LABELS and v >= NOTIFY_MIN_CONF}
    if not triggered:
        return
    now = time.time()
    if now - st.last_notify < NOTIFY_COOLDOWN:
        print(f'[{cam.label}] Notify cooldown ({int(NOTIFY_COOLDOWN-(now-st.last_notify))}s)', flush=True)
        return
    st.last_notify = now
    label_str = ', '.join(f'{k}({v:.0%})' for k, v in triggered.items())

    # Face recognition for person detection
    face_label = ''
    if 'person' in triggered:
        name, distance = recognize_face(save_path)
        if name:
            face_label = f' [Known: {name} {distance:.2f}]'
        else:
            face_label = f' [Unknown person {distance:.2f}]'
        print(f'Face recognition: {face_label}', flush=True)

    caption = f'{cam.label}: {label_str}{face_label}  {time.strftime("%H:%M:%S")}'
    ok = send_notify(image_path=save_path, caption=caption)
    print(f'[{cam.label}] Notify: {label_str}{face_label} ({"ok" if ok else "fail"})', flush=True)

_started_at = time.time()

def select_cameras(name):
    """Cameras matching name; all of them if no name is given; None if unknown."""
    if not name:
        return CAMERAS
    found = [c for c in CAMERAS if c.name == name.lower()]
    if not found:
        send_notify(text=f'カメラ "{name}" はありません: {", ".join(c.name for c in CAMERAS)}')
        return None
    return found

def select_one(name):
    """Settings must go to one specific camera."""
    cams = select_cameras(name)
    if cams and len(cams) > 1:
        send_notify(text=f'カメラ名を付けてください: {", ".join(c.name for c in CAMERAS)}')
        return None
    return cams[0] if cams else None

def handle_now(cam):
    ts = datetime.now(JST).strftime('%H:%M:%S')
    path = os.path.join(cam.save_dir, '.now_tmp.jpg')
    try:
        resp = requests.get(cam.snap_url, timeout=SNAP_TIMEOUT)
        if resp.status_code == 200 and len(resp.content) > 1000:
            with open(path, 'wb') as f:
                f.write(resp.content)
            stamp_timestamp(path)
            send_notify(image_path=path, caption=f'{cam.label} now  {ts}')
            print('TG /now: fresh frame sent', flush=True)
            return
    except Exception as e:
        print(f'TG /now capture error: {e}', flush=True)
    # Fresh capture failed: fall back to the last polled frame
    tmp = os.path.join(cam.save_dir, '.poll_tmp.jpg')
    if os.path.exists(tmp):
        age = int(time.time() - os.path.getmtime(tmp))
        send_notify(image_path=tmp, caption=f'{cam.label} ({age}s前のキャッシュ)  {ts}')
        print('TG /now: cached frame sent', flush=True)
    else:
        send_notify(text=f'[{cam.label}] 画像取得失敗  {ts}')

def esp32_set(cam, var, val):
    try:
        r = requests.get(cam.ctrl_url, params={'var': var, 'val': val}, timeout=6)
        return r.status_code == 200
    except Exception as e:
        print(f'esp32_set {var}={val} error: {e}', flush=True)
        return False

def handle_bright(cam, arg):
    try:
        lvl = int(arg)
        assert -2 <= lvl <= 2
    except Exception:
        send_notify(text='使い方: /bright -2〜2  (マイナス=暗く、プラス=明るく)')
        return
    ok_b = esp32_set(cam, 'brightness', lvl)
    ok_a = esp32_set(cam, 'ae_level', lvl)
    state = 'ok' if (ok_b and ok_a) else ('一部失敗' if (ok_b or ok_a) else '失敗(カメラ無応答)')
    send_notify(text=f'[{cam.label}] 明るさ設定: brightness={lvl} ae_level={lvl} ({state})')
    print(f'TG /bright {lvl}: {state}', flush=True)
    if ok_b or ok_a:
        time.sleep(2)  # let AE settle before the confirmation shot
        handle_now(cam)

def handle_cam(cam, var, val):
    ok = esp32_set(cam, var, val)
    send_notify(text=f'[{cam.label}] /cam {var}={val} ({"ok" if ok else "失敗"})')
    print(f'TG /cam {var}={val}: {"ok" if ok else "fail"}', flush=True)
    if ok:
        time.sleep(2)
        handle_now(cam)

_FRAMESIZES = {0: '96x96', 1: 'QQVGA', 2: 'QCIF', 3: 'HQVGA', 4: '240x240',
               5: 'QVGA', 6: 'CIF', 7: 'HVGA', 8: 'VGA', 9: 'SVGA',
               10: 'XGA', 11: 'HD', 12: 'SXGA', 13: 'UXGA'}

def get_esp32_status(cam):
    try:
        r = requests.get(cam.status_url, timeout=SNAP_TIMEOUT)
        if r.status_code == 200:
            return r.json()
    except Exception as e:
        print(f'esp32 status error: {e}', flush=True)
    return None

def handle_status(cam):
    ts = datetime.now(JST).strftime('%H:%M:%S')
    frame_age = int(time.time() - STATE[cam.name].last_live_frame)
    up_min = int((time.time() - _started_at) / 60)
    yolo_state = 'loaded' if _yolo is not None else 'not loaded'
    st = get_esp32_status(cam)
    if st is not None:
        fs = st.get('framesize')
        cam_text = (f'ESP32 ({cam.host}): online\n'
               f'  解像度={_FRAMESIZES.get(fs, fs)} JPEG品質={st.get("quality")}\n'
               f'  brightness={st.get("brightness")} ae_level={st.get("ae_level")} '
               f'contrast={st.get("contrast")} saturation={st.get("saturation")}\n'
               f'  露出: aec={st.get("aec")} aec_value={st.get("aec_value")} '
               f'ゲイン: agc={st.get("agc")} gainceiling={st.get("gainceiling")}\n'
               f'  awb={st.get("awb")} vflip={st.get("vflip")} hmirror={st.get("hmirror")}')
    else:
        cam_text = f'ESP32 ({cam.host}): 応答なし'
    msg = (f'[{cam.label} status]  {ts}\n'
           f'{cam_text}\n'
           f'last frame: {frame_age}s ago\n'
           f'YOLO: {yolo_state}\n'
           f'subscriber uptime: {up_min}min')
    send_notify(text=msg)

def send_menu(cam):
    kb = {'inline_keyboard': [
        [{'text': '📷 今すぐ撮影', 'callback_data': f'{cam.name}|now'},
         {'text': '📊 ステータス', 'callback_data': f'{cam.name}|status'}],
        [{'text': '── 明るさ ──', 'callback_data': 'noop'}],
        [{'text': '-2', 'callback_data': f'{cam.name}|bright:-2'},
         {'text': '-1', 'callback_data': f'{cam.name}|bright:-1'},
         {'text': '0',  'callback_data': f'{cam.name}|bright:0'},
         {'text': '+1', 'callback_data': f'{cam.name}|bright:1'},
         {'text': '+2', 'callback_data': f'{cam.name}|bright:2'}],
        [{'text': '── ゲイン上限(夜間感度) ──', 'callback_data': 'noop'}],
        [{'text': '低(8x)',  'callback_data': f'{cam.name}|gain:2'},
         {'text': '中(16x)', 'callback_data': f'{cam.name}|gain:3'},
         {'text': '高(32x)', 'callback_data': f'{cam.name}|gain:4'}],
        [{'text': '── 解像度 ──', 'callback_data': 'noop'}],
        [{'text': 'QVGA', 'callback_data': f'{cam.name}|fs:5'},
         {'text': 'CIF',  'callback_data': f'{cam.name}|fs:6'},
         {'text': 'VGA',  'callback_data': f'{cam.name}|fs:8'},
         {'text': 'SVGA', 'callback_data': f'{cam.name}|fs:9'}],
        [{'text': '🔧 標準設定に戻す', 'callback_data': f'{cam.name}|reapply'}],
    ]}
    try:
        requests.post(f'{TG_API}/sendMessage', json={
            'chat_id': TELEGRAM_CHAT_ID,
            'text': f'[{cam.label} 設定メニュー]',
            'reply_markup': kb,
        }, timeout=10)
    except Exception as e:
        print(f'TG menu error: {e}', flush=True)

def handle_callback(cb):
    cbid = cb.get('id', '')
    data = cb.get('data', '')
    chat_id = str(((cb.get('message') or {}).get('chat') or {}).get('id', ''))
    try:
        requests.post(f'{TG_API}/answerCallbackQuery',
                      json={'callback_query_id': cbid}, timeout=10)
    except Exception:
        pass
    if chat_id != str(TELEGRAM_CHAT_ID) or data == 'noop':
        return
    print(f'TG menu tap: {data}', flush=True)
    cam_name, _, data = data.partition('|')
    cam = next((c for c in CAMERAS if c.name == cam_name), None)
    if cam is None:
        return
    if data == 'now':
        handle_now(cam)
    elif data == 'status':
        handle_status(cam)
    elif data.startswith('bright:'):
        handle_bright(cam, data.split(':', 1)[1])
    elif data.startswith('gain:'):
        handle_cam(cam, 'gainceiling', data.split(':', 1)[1])
    elif data.startswith('fs:'):
        handle_cam(cam, 'framesize', data.split(':', 1)[1])
    elif data == 'reapply':
        configure_esp32_camera(cam)
        send_notify(text=f'[{cam.label}] 標準設定を再適用しました')
        time.sleep(2)
        handle_now(cam)

def handle_register(cam, name):
    """Register latest detection image as known face"""
    if not valid_face_name(name):
        send_notify(text='Usage: /register <name>  Example: /register Alice')
        return

    import glob as glob_mod
    snapshots = glob_mod.glob(os.path.join(cam.save_dir, '*.jpg'))
    if not snapshots:
        send_notify(text='No detection images available')
        return

    latest = max(snapshots, key=os.path.getmtime)
    known_dir = os.path.join(SAVE_DIR, 'known_faces', name)
    os.makedirs(known_dir, exist_ok=True)

    import shutil
    dest = os.path.join(known_dir, os.path.basename(latest))
    shutil.copy(latest, dest)

    with _infer_lock:
        load_known_faces()

    msg = f'[{cam.label}] {name} registered. Next visit will show [Known: {name}]'
    send_notify(text=msg)
    print(f'Face registered: {name}', flush=True)

def register_bot_commands():
    cmds = [
        {'command': 'menu',   'description': '設定メニューを開く'},
        {'command': 'now',    'description': '今すぐ写真を撮る'},
        {'command': 'status', 'description': 'カメラの状態を表示'},
        {'command': 'bright', 'description': '明るさ設定 (-2〜2)'},
        {'command': 'register', 'description': '人物を登録 <name>'},
        {'command': 'cam',    'description': 'センサー設定 <var> <val>'},
    ]
    try:
        requests.post(f'{TG_API}/setMyCommands', json={'commands': cmds}, timeout=10)
    except Exception:
        pass

def telegram_command_loop():
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return
    api = f'https://api.telegram.org/bot{TELEGRAM_TOKEN}'
    offset = 0
    # Skip any backlog accumulated while the subscriber was down
    try:
        r = requests.get(f'{api}/getUpdates', params={'offset': -1, 'timeout': 0}, timeout=10).json()
        if r.get('result'):
            offset = r['result'][-1]['update_id'] + 1
    except Exception:
        pass
    register_bot_commands()
    print('Telegram command listener started (/menu, /now, /status, /bright, /cam)', flush=True)
    while True:
        try:
            r = requests.get(f'{api}/getUpdates',
                             params={'offset': offset, 'timeout': 10}, timeout=15).json()
            for upd in r.get('result', []):
                offset = upd['update_id'] + 1
                if 'callback_query' in upd:
                    handle_callback(upd['callback_query'])
                    continue
                msg = upd.get('message') or {}
                chat_id = str((msg.get('chat') or {}).get('id', ''))
                if chat_id != str(TELEGRAM_CHAT_ID):
                    continue
                parts = (msg.get('text') or '').strip().split()
                if not parts:
                    continue
                cmd = parts[0].lower().split('@')[0]
                args = parts[1:]
                if cmd == '/menu':
                    for cam in select_cameras(args[0] if args else '') or []:
                        send_menu(cam)
                elif cmd == '/now':
                    for cam in select_cameras(args[0] if args else '') or []:
                        handle_now(cam)
                elif cmd == '/status':
                    for cam in select_cameras(args[0] if args else '') or []:
                        handle_status(cam)
                elif cmd == '/bright':
                    cam = select_one(args[1] if len(args) > 1 else '')
                    if cam:
                        handle_bright(cam, args[0] if args else '')
                elif cmd == '/register':
                    cam = select_one(args[1] if len(args) > 1 else '')
                    if cam:
                        handle_register(cam, args[0] if args else '')
                elif cmd == '/cam':
                    if len(args) >= 2:
                        cam = select_one(args[2] if len(args) > 2 else '')
                        if cam:
                            handle_cam(cam, args[0], args[1])
                    else:
                        send_notify(text='使い方: /cam <var> <val> [カメラ名]  例: /cam contrast 1')
        except Exception as e:
            print(f'TG poll error: {e}', flush=True)

def check_offline_alert(cam):
    st = STATE[cam.name]
    stale_secs = time.time() - st.last_live_frame
    if stale_secs > OFFLINE_ALERT_AFTER and not st.offline_alerted:
        mins = int(stale_secs / 60)
        msg = f'[{cam.label}] Camera offline: no new frames for {mins} min ({time.strftime("%H:%M:%S")})'
        ok = send_notify(text=msg)
        print(f'[{cam.label}] Offline alert sent ({"ok" if ok else "fail"})', flush=True)
        st.offline_alerted = True
    elif stale_secs <= OFFLINE_ALERT_AFTER:
        st.offline_alerted = False

_faces_flag = os.path.join(SAVE_DIR, '.faces_dirty')
_faces_flag_mtime = 0.0

def check_faces_reload():
    """Reload known faces when the Discord bot registers one."""
    global _faces_flag_mtime
    try:
        m = os.path.getmtime(_faces_flag)
    except OSError:
        return
    if m != _faces_flag_mtime:
        _faces_flag_mtime = m
        with _infer_lock:
            names = load_known_faces()
        print(f'Known faces reloaded: {list(names)}', flush=True)

def make_mqtt():
    c = mqtt.Client()
    _mqtt_auth(c)
    while True:
        try:
            c.connect(MQTT_HOST, MQTT_PORT, 60)
            c.loop_start()
            print(f'MQTT connected to {MQTT_HOST}:{MQTT_PORT}', flush=True)
            return c
        except Exception as e:
            print(f'MQTT connect failed: {e}, retrying...', flush=True)
            time.sleep(5)

def configure_esp32_camera(cam):
    # Minimal settings: just raise AEC target brightness, leave everything else on auto
    settings = [
        ('aec',            1),  # auto exposure on
        ('agc',            1),  # auto gain on
        ('aec2',           0),  # night-mode OFF (causes long exposure / freeze)
        ('ae_level',       2),  # brighter target
        ('brightness',     1),  # post-AE brightness lift
        ('gainceiling',    3),  # max gain 16x (5+ is too noisy at night)
        ('awb',            1),  # auto white balance
        ('awb_gain',       1),  # AWB gain on
        ('wb_mode',        0),  # white balance mode: auto
        ('raw_gma',        1),  # gamma correction on
        ('lenc',           1),  # lens shading correction on
        ('dcw',            1),  # downsize crop on
        ('bpc',            1),  # black pixel correction
        ('wpc',            1),  # white pixel correction
        ('special_effect', 0),  # no color effect
        ('saturation',     0),  # neutral saturation
        ('contrast',       0),  # neutral contrast
    ]
    ok = 0
    for var, val in settings:
        try:
            r = requests.get(cam.ctrl_url, params={'var': var, 'val': val}, timeout=3)
            if r.status_code == 200:
                ok += 1
        except Exception:
            pass
    print(f'[{cam.label}] Camera low-light config: {ok}/{len(settings)} settings applied', flush=True)


def poll_camera(cam, mq):
    st = STATE[cam.name]
    print(f'[{cam.label}] Polling {cam.snap_url} every {POLL_INTERVAL}s', flush=True)
    configure_esp32_camera(cam)

    last_save = 0.0
    last_hash = ''
    tmp_path = os.path.join(cam.save_dir, '.poll_tmp.jpg')
    stale_logged = False

    while True:
        try:
            now = time.time()
            check_offline_alert(cam)
            resp = requests.get(cam.snap_url, timeout=SNAP_TIMEOUT)
            if resp.status_code == 200 and len(resp.content) > 1000:
                frame_hash = hashlib.md5(resp.content).hexdigest()
                if frame_hash == last_hash:
                    # Stale frame: camera frozen or offline
                    if not stale_logged:
                        print(f'[{cam.label}] Stale frame (md5={frame_hash[:8]}), camera may be offline', flush=True)
                        stale_logged = True
                    time.sleep(POLL_INTERVAL)
                    continue
                # New frame received
                stale_logged = False
                last_hash = frame_hash
                # Camera coming back after a gap likely rebooted and lost its
                # sensor settings — reapply them
                if now - st.last_live_frame > 60:
                    print(f'[{cam.label}] Camera recovered after {int(now - st.last_live_frame)}s gap, reapplying settings', flush=True)
                    configure_esp32_camera(cam)
                st.last_live_frame = now
                with open(tmp_path, 'wb') as f:
                    f.write(resp.content)
                detections, det_boxes = run_yolo(tmp_path)
                confirmed = confirm_detections(detections, st.streak)
                draw_boxes(tmp_path, [b for b in det_boxes if b[0] in confirmed])
                stamp_timestamp(tmp_path)  # after YOLO so the text can't affect detection
                # Always print detections for visibility
                det_str = ' '.join(f'{k}={v:.2f}' for k, v in detections.items()) if detections else '-'
                if detections:
                    print(f'[{cam.label}] YOLO: {det_str}', flush=True)
                mq.publish(f'{cam.topic}/motion', json.dumps({'motion': 1}))
                if detections:
                    for cls, conf in detections.items():
                        mq.publish(f'{cam.topic}/yolo/{cls.replace(" ","_")}',
                                   json.dumps({'confidence': round(conf, 2), 'detected': 1}))
                else:
                    mq.publish(f'{cam.topic}/yolo/none',
                               json.dumps({'confidence': 0.0, 'detected': 1}))
                # 連続フレーム確認済みの検知だけ通知する。確認済みなら保存クールダウンを
                # 飛ばして必ず保存する(notify_phone側に別のクールダウンがある)
                if confirmed:
                    print(f'[{cam.label}] Confirmed ({CONFIRM_FRAMES} frames): {confirmed}', flush=True)
                if confirmed or now - last_save >= SAVE_COOLDOWN:
                    last_save = now
                    ts = datetime.fromtimestamp(now, tz=JST).strftime('%Y%m%d_%H%M%S')
                    rid = os.urandom(4).hex()
                    save_path = os.path.join(cam.save_dir, f'{ts}_{rid}.jpg')
                    import shutil; shutil.copy(tmp_path, save_path)
                    print(f'[{cam.label}] Saved {save_path} ({len(resp.content)}b) det={det_str}', flush=True)
                    if confirmed:
                        notify_phone(cam, save_path, confirmed)
            else:
                print(f'[{cam.label}] Poll: {resp.status_code} {len(resp.content)}b', flush=True)
        except Exception as e:
            print(f'[{cam.label}] Poll error: {e}', flush=True)
        time.sleep(POLL_INTERVAL)


def main():
    mq = make_mqtt()
    threading.Thread(target=get_yolo, daemon=True, name='yolo-warmup').start()
    threading.Thread(target=telegram_command_loop, daemon=True, name='tg-cmd').start()
    print(f'{len(CAMERAS)} camera(s), NOTIFY_MIN_CONF={NOTIFY_MIN_CONF} '
          f'NOTIFY_COOLDOWN={NOTIFY_COOLDOWN}s SAVE_COOLDOWN={SAVE_COOLDOWN}s', flush=True)
    for cam in CAMERAS:
        threading.Thread(target=poll_camera, args=(cam, mq), daemon=True,
                         name=f'poll-{cam.name or "camera"}').start()
    while True:
        try:
            check_faces_reload()
        except Exception as e:
            print(f'Face reload error: {e}', flush=True)
        time.sleep(POLL_INTERVAL)

if __name__ == '__main__':
    main()
