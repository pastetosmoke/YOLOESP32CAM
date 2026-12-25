"""Camera list shared by subscriber.py and discord_bot.py.

CAMERAS=entrance=http://192.168.1.151,back=http://192.168.1.152
If CAMERAS is empty, one unnamed camera is built from SNAP_URL / ESP32_CTRL_URL.
"""
import os
import re

SAVE_DIR = os.getenv('SAVE_DIR', '/snapshots')


class Camera:
    def __init__(self, name, snap_url, ctrl_url):
        self.name = name
        self.snap_url = snap_url
        self.ctrl_url = ctrl_url
        self.status_url = ctrl_url.rsplit('/', 1)[0] + '/status'
        self.host = ctrl_url.split('//')[-1].split('/')[0]
        # The unnamed single camera keeps the original paths and MQTT topics
        self.save_dir = os.path.join(SAVE_DIR, name) if name else SAVE_DIR
        self.label = f'Doorscope/{name}' if name else 'Doorscope'
        self.topic = f'emhealth/doorscope/{name}' if name else 'emhealth/doorscope'


def load_cameras():
    spec = os.getenv('CAMERAS', '').strip()
    if not spec:
        snap = os.getenv('SNAP_URL', '') or '{}/api/{}/latest.jpg'.format(
            os.getenv('FRIGATE_URL', 'http://frigate:5000'),
            os.getenv('CAMERA_NAME', 'doorscope'))
        ctrl = os.getenv('ESP32_CTRL_URL', '') or 'http://192.168.1.151/control'
        return [Camera('', snap, ctrl)]
    cams, seen = [], set()
    for item in filter(None, (s.strip() for s in spec.split(','))):
        name, sep, url = (p.strip() for p in item.partition('='))
        if not sep or not re.fullmatch(r'https?://[^/\s]+/?', url):
            raise SystemExit(f'CAMERAS: expected name=http://host, got "{item}"')
        if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,19}', name) or name == 'known_faces':
            raise SystemExit(f'CAMERAS: invalid name "{name}" (use a-z 0-9 _ -, up to 20 characters)')
        if name in seen:
            raise SystemExit(f'CAMERAS: duplicate name "{name}"')
        seen.add(name)
        url = url.rstrip('/')
        cams.append(Camera(name, f'{url}/capture', f'{url}/control'))
    if len(cams) > 25:
        raise SystemExit('CAMERAS: up to 25 cameras are supported')
    return cams


def valid_face_name(name):
    """Face names become directory names, so reject path separators and dot names."""
    return bool(name) and len(name) <= 50 and not name.startswith('.') and not re.search(r'[/\\\x00]', name)
