#!/usr/bin/env python3
"""Doorscope Discord bot: slash-command control for the ESP32-CAM door viewer.

Runs beside doorscope-subscriber (which owns polling, YOLO and notifications)
and only issues camera control calls / reads the shared snapshot directory.
"""
import io
import os
import glob
import time
import shutil
import asyncio
import datetime

import requests
import discord
from discord import app_commands
from PIL import Image, ImageDraw

TOKEN        = os.getenv('DISCORD_BOT_TOKEN', '')
GUILD_ID     = int(os.getenv('DISCORD_GUILD_ID', '0'))
SNAP_URL     = os.getenv('SNAP_URL', 'http://192.168.1.151/capture')
ESP32_CTRL_URL = os.getenv('ESP32_CTRL_URL', 'http://192.168.1.151/control')
SNAP_TIMEOUT = float(os.getenv('SNAP_TIMEOUT', '10'))
SAVE_DIR     = os.getenv('SAVE_DIR', '/snapshots')
JST          = datetime.timezone(datetime.timedelta(hours=9))

_started_at = time.time()

_FRAMESIZES = {0: '96x96', 1: 'QQVGA', 2: 'QCIF', 3: 'HQVGA', 4: '240x240',
               5: 'QVGA', 6: 'CIF', 7: 'HVGA', 8: 'VGA', 9: 'SVGA',
               10: 'XGA', 11: 'HD', 12: 'SXGA', 13: 'UXGA'}

# Same values as subscriber.configure_esp32_camera(); keep the two in sync
STANDARD_SETTINGS = [
    ('aec', 1), ('agc', 1), ('aec2', 0), ('ae_level', 2), ('brightness', 1),
    ('gainceiling', 3), ('awb', 1), ('awb_gain', 1), ('wb_mode', 0),
    ('raw_gma', 1), ('lenc', 1), ('dcw', 1), ('bpc', 1), ('wpc', 1),
    ('special_effect', 0), ('saturation', 0), ('contrast', 0),
]


def stamp_timestamp(data, when=None):
    """Burn a JST timestamp into the bottom-left corner, return JPEG bytes."""
    try:
        img = Image.open(io.BytesIO(data)).convert('RGB')
        ts = (when or datetime.datetime.now(JST)).strftime('%Y-%m-%d %H:%M:%S')
        d = ImageDraw.Draw(img)
        x, y = 6, img.height - 16
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            d.text((x + dx, y + dy), ts, fill=(0, 0, 0))
        d.text((x, y), ts, fill=(255, 255, 255))
        buf = io.BytesIO()
        img.save(buf, format='JPEG', quality=88)
        return buf.getvalue()
    except Exception as e:
        print(f'stamp error: {e}', flush=True)
        return data


def capture():
    """Return (jpeg_bytes, source) where source is 'live' or 'cache Ns'."""
    try:
        r = requests.get(SNAP_URL, timeout=SNAP_TIMEOUT)
        if r.status_code == 200 and len(r.content) > 1000:
            return stamp_timestamp(r.content), 'live'
    except Exception as e:
        print(f'capture error: {e}', flush=True)
    shots = [p for p in glob.glob(os.path.join(SAVE_DIR, '*.jpg'))
             if not os.path.basename(p).startswith('.')]
    if shots:
        latest = max(shots, key=os.path.getmtime)
        age = int(time.time() - os.path.getmtime(latest))
        with open(latest, 'rb') as f:
            return f.read(), f'cache {age}s'
    return None, 'none'


def esp32_set(var, val):
    try:
        r = requests.get(ESP32_CTRL_URL, params={'var': var, 'val': val}, timeout=6)
        return r.status_code == 200
    except Exception as e:
        print(f'esp32_set {var}={val} error: {e}', flush=True)
        return False


def esp32_status():
    url = ESP32_CTRL_URL.rsplit('/', 1)[0] + '/status'
    try:
        r = requests.get(url, timeout=SNAP_TIMEOUT)
        if r.status_code == 200:
            return r.json()
    except Exception as e:
        print(f'esp32 status error: {e}', flush=True)
    return None


def latest_snapshot_age():
    shots = [p for p in glob.glob(os.path.join(SAVE_DIR, '*.jpg'))
             if not os.path.basename(p).startswith('.')]
    if not shots:
        return None
    return int(time.time() - max(os.path.getmtime(p) for p in shots))


def build_status_text():
    ts = datetime.datetime.now(JST).strftime('%H:%M:%S')
    cam_host = ESP32_CTRL_URL.split('//')[1].split('/')[0]
    st = esp32_status()
    if st is not None:
        fs = st.get('framesize')
        cam = (f'ESP32 ({cam_host}): online\n'
               f'  解像度={_FRAMESIZES.get(fs, fs)} JPEG品質={st.get("quality")}\n'
               f'  brightness={st.get("brightness")} ae_level={st.get("ae_level")} '
               f'contrast={st.get("contrast")} saturation={st.get("saturation")}\n'
               f'  露出: aec={st.get("aec")} aec_value={st.get("aec_value")} '
               f'ゲイン: agc={st.get("agc")} gainceiling={st.get("gainceiling")}\n'
               f'  awb={st.get("awb")} vflip={st.get("vflip")} hmirror={st.get("hmirror")}')
    else:
        cam = f'ESP32 ({cam_host}): 応答なし'
    age = latest_snapshot_age()
    snap = f'{age}s前' if age is not None else 'なし'
    up_min = int((time.time() - _started_at) / 60)
    return (f'```\n[Doorscope status]  {ts}\n'
            f'{cam}\n'
            f'最新スナップショット: {snap} (subscriberの保存)\n'
            f'bot uptime: {up_min}min\n```')


def register_face(name):
    shots = [p for p in glob.glob(os.path.join(SAVE_DIR, '*.jpg'))
             if not os.path.basename(p).startswith('.')]
    if not shots:
        return '登録できる画像がありません'
    latest = max(shots, key=os.path.getmtime)
    known_dir = os.path.join(SAVE_DIR, 'known_faces', name)
    os.makedirs(known_dir, exist_ok=True)
    shutil.copy(latest, os.path.join(known_dir, os.path.basename(latest)))
    # subscriber watches this flag and reloads its face encodings
    with open(os.path.join(SAVE_DIR, '.faces_dirty'), 'w') as f:
        f.write(str(time.time()))
    return f'{name} を登録しました（{os.path.basename(latest)}）。次回から [Known: {name}] と表示されます'


class Bot(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        await self.sync_commands()

    async def sync_commands(self):
        """Guild sync is instant but needs the bot to already be in the guild;
        fall back to a global sync so the bot still runs before it is invited."""
        if GUILD_ID:
            guild = discord.Object(id=GUILD_ID)
            try:
                self.tree.copy_global_to(guild=guild)
                await self.tree.sync(guild=guild)
                print(f'Slash commands synced to guild {GUILD_ID}', flush=True)
                return
            except discord.HTTPException as e:
                print(f'Guild sync failed ({e}) - bot not invited yet?', flush=True)
        try:
            await self.tree.sync()
            print('Slash commands synced globally (propagation takes up to 1h)', flush=True)
        except discord.HTTPException as e:
            print(f'Global sync failed: {e}', flush=True)

    async def on_ready(self):
        print(f'Logged in as {self.user} (guilds: {[g.id for g in self.guilds]})', flush=True)

    async def on_guild_join(self, guild):
        print(f'Joined guild {guild.id}', flush=True)
        if not GUILD_ID or guild.id == GUILD_ID:
            await self.sync_commands()


client = Bot()


def allowed(interaction):
    return not GUILD_ID or interaction.guild_id == GUILD_ID


async def send_photo(interaction, caption):
    data, source = await asyncio.to_thread(capture)
    if data is None:
        await interaction.followup.send(f'{caption}\n画像取得失敗（カメラ無応答・キャッシュなし）')
        return
    ts = datetime.datetime.now(JST).strftime('%H:%M:%S')
    note = '' if source == 'live' else f'  ({source}前のキャッシュ)'
    fname = f'doorscope_{datetime.datetime.now(JST).strftime("%Y%m%d_%H%M%S")}.jpg'
    await interaction.followup.send(f'{caption}  {ts}{note}',
                                    file=discord.File(io.BytesIO(data), filename=fname))


@client.tree.command(name='now', description='今すぐ写真を撮る')
async def cmd_now(interaction: discord.Interaction):
    if not allowed(interaction):
        return
    await interaction.response.defer()
    await send_photo(interaction, '[Doorscope] now')


@client.tree.command(name='status', description='カメラとセンサーの状態を表示')
async def cmd_status(interaction: discord.Interaction):
    if not allowed(interaction):
        return
    await interaction.response.defer()
    text = await asyncio.to_thread(build_status_text)
    await interaction.followup.send(text)


@client.tree.command(name='bright', description='明るさ設定 (-2〜2)')
@app_commands.describe(level='マイナス=暗く、プラス=明るく')
@app_commands.choices(level=[app_commands.Choice(name=str(n), value=n) for n in (-2, -1, 0, 1, 2)])
async def cmd_bright(interaction: discord.Interaction, level: app_commands.Choice[int]):
    if not allowed(interaction):
        return
    await interaction.response.defer()
    lvl = level.value
    ok_b = await asyncio.to_thread(esp32_set, 'brightness', lvl)
    ok_a = await asyncio.to_thread(esp32_set, 'ae_level', lvl)
    state = 'ok' if (ok_b and ok_a) else ('一部失敗' if (ok_b or ok_a) else '失敗(カメラ無応答)')
    await interaction.followup.send(f'明るさ設定: brightness={lvl} ae_level={lvl} ({state})')
    if ok_b or ok_a:
        await asyncio.sleep(2)  # let AE settle before the confirmation shot
        await send_photo(interaction, '[Doorscope] 確認')


@client.tree.command(name='cam', description='センサー設定 <var> <val>')
@app_commands.describe(var='例: contrast, gainceiling, framesize', val='設定値')
async def cmd_cam(interaction: discord.Interaction, var: str, val: str):
    if not allowed(interaction):
        return
    await interaction.response.defer()
    ok = await asyncio.to_thread(esp32_set, var, val)
    await interaction.followup.send(f'/cam {var}={val} ({"ok" if ok else "失敗"})')
    if ok:
        await asyncio.sleep(2)
        await send_photo(interaction, '[Doorscope] 確認')


@client.tree.command(name='register', description='最新画像を既知の顔として登録')
@app_commands.describe(name='登録する人物名')
async def cmd_register(interaction: discord.Interaction, name: str):
    if not allowed(interaction):
        return
    await interaction.response.defer()
    msg = await asyncio.to_thread(register_face, name)
    await interaction.followup.send(f'[Doorscope] {msg}')


class MenuView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=300)

    async def _apply(self, interaction, var, val, label):
        await interaction.response.defer()
        ok = await asyncio.to_thread(esp32_set, var, val)
        await interaction.followup.send(f'{label} ({"ok" if ok else "失敗"})')
        if ok:
            await asyncio.sleep(2)
            await send_photo(interaction, '[Doorscope] 確認')

    async def _brightness(self, interaction, lvl):
        await interaction.response.defer()
        await asyncio.to_thread(esp32_set, 'brightness', lvl)
        ok = await asyncio.to_thread(esp32_set, 'ae_level', lvl)
        await interaction.followup.send(f'明るさ {lvl:+d} ({"ok" if ok else "失敗"})')
        if ok:
            await asyncio.sleep(2)
            await send_photo(interaction, '[Doorscope] 確認')

    @discord.ui.button(label='📷 今すぐ撮影', style=discord.ButtonStyle.primary, row=0)
    async def b_now(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        await send_photo(interaction, '[Doorscope] now')

    @discord.ui.button(label='📊 ステータス', style=discord.ButtonStyle.secondary, row=0)
    async def b_status(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        await interaction.followup.send(await asyncio.to_thread(build_status_text))

    @discord.ui.button(label='暗く -1', style=discord.ButtonStyle.secondary, row=1)
    async def b_dark(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._brightness(interaction, -1)

    @discord.ui.button(label='明るく +1', style=discord.ButtonStyle.secondary, row=1)
    async def b_bright(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._brightness(interaction, 1)

    @discord.ui.button(label='ゲイン 中(16x)', style=discord.ButtonStyle.secondary, row=2)
    async def b_gain3(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._apply(interaction, 'gainceiling', 3, 'gainceiling=3 (16x)')

    @discord.ui.button(label='ゲイン 高(32x)', style=discord.ButtonStyle.secondary, row=2)
    async def b_gain4(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._apply(interaction, 'gainceiling', 4, 'gainceiling=4 (32x)')

    @discord.ui.button(label='解像度 QVGA', style=discord.ButtonStyle.secondary, row=3)
    async def b_qvga(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._apply(interaction, 'framesize', 5, 'framesize=QVGA')

    @discord.ui.button(label='解像度 VGA', style=discord.ButtonStyle.secondary, row=3)
    async def b_vga(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._apply(interaction, 'framesize', 8, 'framesize=VGA')

    @discord.ui.button(label='♻ 標準設定に戻す', style=discord.ButtonStyle.danger, row=4)
    async def b_reset(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        ok = 0
        for var, val in STANDARD_SETTINGS:
            if await asyncio.to_thread(esp32_set, var, val):
                ok += 1
        await interaction.followup.send(f'標準設定を再適用しました ({ok}/{len(STANDARD_SETTINGS)})')
        await asyncio.sleep(2)
        await send_photo(interaction, '[Doorscope] 確認')


@client.tree.command(name='menu', description='ボタン操作メニューを開く')
async def cmd_menu(interaction: discord.Interaction):
    if not allowed(interaction):
        return
    await interaction.response.send_message('[Doorscope] 操作メニュー', view=MenuView())


if __name__ == '__main__':
    if not TOKEN:
        raise SystemExit('DISCORD_BOT_TOKEN is not set')
    client.run(TOKEN)
