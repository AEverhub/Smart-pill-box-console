# -*- coding: utf-8 -*-
# 智慧藥盒 主程式 V4.3 藍牙版 (MicroPython / ESP32)
# 配合 Android App「智慧藥盒控制台」。單一檔案：設定請改下方「設定區」(class C)。
#
# V4.3 變更：BLE 先啟動 (避免 heap 碎片化導致 active(True) ETIMEDOUT)、HX711 改腳位 GPIO18/19 (ESP32-DevKit-32E 未拉出 GPIO16/17)
# V4.2 變更：config.py 併入 main.py，ESP32 上只要放這一個檔案
# 手動「立即投藥」在結果加 man=1 標記 (App 服藥陪伴不計分)
# V4.1 變更 (配合 V3.1 機構，藍牙協定完全不變)
# - SV1/SV2 角度改為機構實測可轉範圍 (舊的 60° 會撞到閘門/上蓋板)
# - 伺服加軟限位 + 反向旗標 (SV1_REVERSE / SV2_REVERSE)
# - 新增 REPL 工具 servo_setup() / servo_dir_test()，裝臂前先確認轉向
# - PIR (HC-SR501) 開機暖機 PIR_WARMUP_S 秒，暖機完才解鎖喝水口
#
# 流程
# 待機：水質每 5 秒量一次。<280 可飲用 / 280~320 水質不佳 / >=320 聲光報警 (LED 長亮 + 蜂鳴器長響)
# 時間到：前 3 分鐘內水質異常 -> 鎖住不轉，等 App 按「解除鎖定」
# -> 暫停水質監測 -> SV3 順時針轉到該格 -> SV2 開閘落藥 -> 3 秒後記錄第一次重量
# -> (二步驟解鎖時等 App 遠端開啟) -> SV1 解鎖喝水口 -> 聲光 響3秒停0.5秒
# -> 期間紅外線有偵測到人就記錄
# 用藥結束：蓋好蓋子在 App 按「鎖定水杯」-> SV1 上鎖 -> 量剩餘重量
# 綠 = 正常服藥 / 黃 = 沒偵測到人 (可能異常) / 紅 = 隔網仍有藥 (未正常服藥)
# 紅色且自用端：聲光 響1秒停0.5秒 直到 App 解除 -> 重新開啟水質監測
#
# 藍牙：Nordic UART Service，每則訊息一行 JSON (以 \n 結尾)。

FW_VERSION = "4.3"


# ======================================================================
# 設定區 (原 config.py)
# ======================================================================
class C:
    """設定區：一般只需要改這裡。服藥時間、二步驟解鎖等由 App 透過藍牙設定。"""

    # ---------------- 藍牙 ----------------
    BLE_NAME_PREFIX = "SmartPillbox"   # 廣播名稱 = SmartPillbox-XXXX (XXXX = MAC 末 4 碼)

    # ---------------- Wi-Fi 對時 (選用) ----------------
    # 時間平常由 App 連線時同步。若藥盒斷電重開時手機不在旁邊，
    # 可填 Wi-Fi 讓藥盒自己用 NTP 對時，避免沒有時間無法按時投藥。
    WIFI_SSID = ""
    WIFI_PASSWORD = ""

    # ---------------- 腳位 (依圖紙) ----------------
    PIN_SV1_CUP_LOCK = 25     # SV1 喝水口鎖鉤
    PIN_SV2_GATE = 26         # SV2 投藥閘門
    PIN_SV3_DISK = 27         # SV3 藥盤 (360° 連續旋轉)
    PIN_PIR = 23              # HC-SR501 人體紅外線
    PIN_TDS = 33              # TDS 模組類比輸出 (ADC1)
    PIN_HX_DT = 18            # HX711 DT (DevKit-32E 未拉出 GPIO16，改用 D18)
    PIN_HX_SCK = 19           # HX711 SCK (DevKit-32E 未拉出 GPIO17，改用 D19)
    PIN_LED_RED = 21          # 提醒燈，H = 亮
    PIN_BUZ_DRIVE = 15        # 蜂鳴器高側開關 GPIO15 -> Q2 -> Q1
    PIN_BUZ_RETURN = 32       # 蜂鳴器回路 (必須保持 LOW)

    # ---------------- 藥盤 ----------------
    SLOTS_TOTAL = 10          # 10 格，第 0 格永遠空著 (待機時停在投藥孔上方)
    SLOTS_USABLE = 9          # 可裝藥 9 格 (第 1~9 格)

    DISK_STOP_US = 1500       # SV3 停止脈寬 (實測微調到舵機完全不動)
    DISK_CW_US = 1300         # 順時針脈寬 (方向相反改 1700)
    DISK_MS_PER_SLOT = 260    # 轉 36° (一格) 所需毫秒，用 calibrate_disk() 校正

    # ---------------- SV1 / SV2 角度 (V3.1 機構，經 3D 干涉掃描驗證) ----------------
    # 角度約定：90° = 手臂安裝零位；數字變小 = 從上往下看「順時針」。
    # 組裝順序：先用 servo_dir_test() 確認轉向 -> 用 servo_setup() 停在 90° -> 再裝手臂。
    #
    # 機構實測可轉範圍 (相對 90°，順時針為正)：
    # SV1 鎖鉤：順時針 15°~50° 可離開掀蓋鉤爪且不撞閘門；逆時針超過 8° 會撞上蓋板立柱
    # SV2 閘門：順時針 42°~64° 才完全離開投藥孔；逆時針超過 28° 會撞藥盤伺服
    # 取各範圍中間值當動作角度，兩端留給組裝誤差。

    # SV1 喝水口鎖鉤
    CUP_LOCKED_DEG = 90       # 鎖住 (鉤爪卡在掀蓋下)
    CUP_UNLOCKED_DEG = 55     # 解鎖 = 順時針 35°
    CUP_MIN_DEG = 40          # 軟限位下限 (順時針 50°)，超出會被夾住
    CUP_MAX_DEG = 95          # 軟限位上限 (逆時針 5°)

    # SV2 投藥閘門
    GATE_CLOSED_DEG = 90      # 蓋住投藥孔
    GATE_OPEN_DEG = 37        # 打開 = 順時針 53°
    GATE_MIN_DEG = 28         # 軟限位下限 (順時針 62°)
    GATE_MAX_DEG = 95         # 軟限位上限 (逆時針 5°)
    GATE_OPEN_S = 2.0         # 閘門打開秒數

    SERVO_MOVE_S = 0.6        # 伺服轉到定位所需時間 (SG90 約 0.1 s/60°，留餘裕)

    # 若 servo_dir_test() 顯示轉向相反，把對應旗標改 True (軟限位仍以邏輯角度計算)
    SV1_REVERSE = False
    SV2_REVERSE = False

    # ---------------- 紅外線 PIR ----------------
    PIR_WARMUP_S = 60         # HC-SR501 開機暖機 30~60 秒，暖機期間不採信、也不解鎖喝水口

    # ---------------- 測重 (HX711 + 隔網托盤) ----------------
    HX_SCALE = 420.0          # 每 1 g 的 raw 讀值，用 calibrate_scale() 求出
    PILL_MIN_G = 0.15         # 判定「隔網上有藥」的最小重量 (g)
    STABLE_TOL_G = 0.05       # 連續讀值最大波動 (g) 才算穩定
    DROP_SETTLE_S = 3         # 藥落入隔網後等幾秒記錄第一次重量
    END_SETTLE_S = 2          # 鎖上水杯後等幾秒再量剩餘重量
    RESIDUE_RATIO = 0.6       # 結束時重量 >= 第一次重量 × 此比例 (且 >= PILL_MIN_G) = 藥還在
                              # (用比例是為了不把隔網沾到的水珠誤判成藥)

    # ---------------- 水質 TDS ----------------
    TDS_INTERVAL_S = 5        # 監測期間每幾秒量一次
    TDS_GOOD_MAX = 280        # 低於此值 = 可飲用
    TDS_ALARM_PPM = 320       # 高於等於此值 = 聲光報警；280~320 = 水質不佳
    TDS_CONFIRM_N = 2         # 連續幾次超標才報警 / 連續幾次正常才解除 (防雜訊)
    TDS_DRY_V = 0.05          # 電壓低於此值 = 探頭不在水中 (不報警)
    PRECHECK_S = 180          # 投藥前幾秒內出現水質異常就鎖住不投 (3 分鐘)
    WATER_TEMP_C = 25.0       # 沒有溫度感測器，固定 25°C 補償

    # ---------------- 時程 ----------------
    SCHED_POLL_S = 5          # 每幾秒檢查一次時程
    LATE_MAX_MIN = 60         # 斷電/關機錯過時間：超過幾分鐘就不補投，標記「錯過」

    # ---------------- 聲光節奏 ----------------
    REMIND_ON_S = 3.0         # 服藥時間 (喝水口解鎖後)：響亮 3 秒
    REMIND_OFF_S = 0.5        # 停 0.5 秒
    RED_ON_S = 1.0            # 未正常服藥 (自用端)：響亮 1 秒
    RED_OFF_S = 0.5           # 停 0.5 秒
    STATUS_EVERY_S = 5        # 每幾秒回報一次狀態給 App

    # ---------------- 檔案 ----------------
    STATE_FILE = "state.json"
    EVENT_FILE = "events.json"
    EVENT_KEEP = 40           # 保留最近幾筆事件 (App 重新連線時補傳)
    TDS_LOG = "tds.csv"       # 每分鐘一筆水質紀錄 (App 重新連線時補傳)
    TDS_LOG_MAX = 90000       # 約 3 天，超過改名為 .old

import gc
import json
import os
import time
import struct

try:
    import asyncio
except ImportError:
    import uasyncio as asyncio

import machine
from machine import Pin, PWM, ADC
import bluetooth
from micropython import const


# ======================================================================
# 時間 (全部用 Unix 秒，與手機一致)
# ======================================================================
EPOCH_OFS = 946684800 if time.gmtime(0)[0] == 2000 else 0


def unix():
    return int(time.time()) + EPOCH_OFS


def time_ok():
    return unix() > 1700000000          # 2023 年以後 = 已對時


def set_unix(u):
    t = time.gmtime(int(u) - EPOCH_OFS)
    machine.RTC().datetime((t[0], t[1], t[2], t[6], t[3], t[4], t[5], 0))


def median(v):
    s = sorted(v)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def _exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def _save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f)
    try:
        os.remove(path)
    except OSError:
        pass
    os.rename(tmp, path)


def _load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default



# ======================================================================
# 狀態保存 (斷電後不會重複投藥，也能接續用藥流程)
# ======================================================================
# sst 每格狀態：0 待投 / 1 已完成 / 2 錯過 / 3 投藥失敗 / 4 投藥中
class Store:
    def __init__(self):
        self.d = {
            "pos": 0,               # 目前在投藥孔上方的格子 0~9
            "sch": [0] * C.SLOTS_USABLE,   # 第 1~9 格服藥時間 (Unix 秒, 0 = 未設定)
            "sst": [0] * C.SLOTS_USABLE,
            "two": False,           # 二步驟解鎖 (由監管者遠端開喝水口)
            "pa": False,            # 水質不佳 (280~320) 也視為異常
            "rb": True,             # 未正常服藥時啟動聲光 (自用端 True)
            "ra": False,            # 紅色警報中
            "evid": 0,
            "hxo": 0,               # HX711 歸零值
            "act": None,            # 進行中的用藥 {s, ts, t0, w1, b, pir, open}
        }
        saved = _load_json(C.STATE_FILE, {})
        for k in self.d:
            if k in saved:
                self.d[k] = saved[k]
        self.save()

    def save(self):
        _save_json(C.STATE_FILE, self.d)


class EventLog:
    def __init__(self, store):
        self.store = store
        self.items = _load_json(C.EVENT_FILE, [])

    def add(self, kind, data):
        d = self.store.d
        d["evid"] += 1
        e = {"id": d["evid"], "t": unix(), "k": kind}
        for k in data:
            e[k] = data[k]
        self.items.append(e)
        if len(self.items) > C.EVENT_KEEP:
            self.items = self.items[-C.EVENT_KEEP:]
        self.store.save()
        _save_json(C.EVENT_FILE, self.items)
        return e

    def after(self, eid):
        return [e for e in self.items if e["id"] > eid]


# ======================================================================
# 硬體
# ======================================================================
class Servo:
    """SG90 角度舵機，50 Hz，0.5~2.4 ms。 angle(deg) 的 deg 是「邏輯角度」：機構以 90° 為手臂安裝零位， 角度變小 = 從上往下看順時針。lo/hi 是軟限位，超出範圍會被夾住， 避免鎖臂/閘門撞到上蓋板或其他零件。reverse=True 時整個鏡射 (180-deg)， 用於舵機實際轉向與假設相反的情況。 """

    def __init__(self, pin, min_us=500, max_us=2400, lo=0, hi=180, reverse=False):
        self.pwm = PWM(Pin(pin), freq=50)
        self.min_us, self.max_us = min_us, max_us
        self.lo, self.hi, self.reverse = lo, hi, reverse

    def pulse_us(self, us):
        self.pwm.duty_ns(int(us * 1000))

    def raw_angle(self, deg):
        deg = max(0, min(180, deg))
        self.pulse_us(self.min_us + (self.max_us - self.min_us) * deg / 180)

    def angle(self, deg):
        deg = max(self.lo, min(self.hi, deg))
        if self.reverse:
            deg = 180 - deg
        self.raw_angle(deg)

    def release(self):
        self.pwm.duty_ns(0)


class Disk:
    """SV3：360° 連續旋轉舵機，以時間控制順時針轉 N 格 (每格 36°)。"""

    def __init__(self, pin):
        self.servo = Servo(pin)
        self.servo.release()

    async def step_cw(self, slots=1):
        for _ in range(slots):
            self.servo.pulse_us(C.DISK_CW_US)
            await asyncio.sleep(C.DISK_MS_PER_SLOT / 1000)
            self.servo.pulse_us(C.DISK_STOP_US)
            await asyncio.sleep(0.25)
        self.servo.release()


class HX711:
    """HX711 24-bit，通道 A 增益 128。讀值等待改為非阻塞，不會卡住藍牙與聲光。"""

    def __init__(self, dt, sck):
        self.dt = Pin(dt, Pin.IN)
        self.sck = Pin(sck, Pin.OUT, value=0)
        self.offset = 0
        self.scale = C.HX_SCALE
        self.ok = True

    def _shift(self):
        v = 0
        irq = machine.disable_irq()
        try:
            for _ in range(24):
                self.sck.value(1)
                self.sck.value(0)
                v = (v << 1) | self.dt.value()
            self.sck.value(1)
            self.sck.value(0)
        finally:
            machine.enable_irq(irq)
        if v & 0x800000:
            v -= 0x1000000
        return v

    async def raw(self):
        t0 = time.ticks_ms()
        while self.dt.value() != 0:
            if time.ticks_diff(time.ticks_ms(), t0) > 600:
                self.ok = False
                raise OSError("HX711 no response")
            await asyncio.sleep(0.01)
        self.ok = True
        return self._shift()

    async def raw_median(self, n=7):
        vals = []
        for _ in range(n):
            vals.append(await self.raw())
        return median(vals)

    async def tare(self):
        self.offset = await self.raw_median(15)
        return self.offset

    async def grams(self, n=7):
        return (await self.raw_median(n) - self.offset) / self.scale

    async def grams_stable(self, tries=12):
        last = []
        for _ in range(tries):
            last.append(await self.grams())
            last = last[-3:]
            if len(last) == 3 and max(last) - min(last) < C.STABLE_TOL_G:
                return median(last)
            await asyncio.sleep(0.2)
        return median(last)


class Buzzer:
    """GPIO15 -> Q2 -> Q1(5V 高側) -> BZ1 -> GPIO32。GPIO32 一律 LOW 當回路。"""

    def __init__(self, drive, ret):
        self.ret = Pin(ret, Pin.OUT, value=0)
        self.drive = Pin(drive, Pin.OUT, value=0)

    def set(self, on):
        self.ret.value(0)
        self.drive.value(1 if on else 0)


class TDSSensor:
    def __init__(self, pin):
        self.adc = ADC(Pin(pin))
        self.adc.atten(ADC.ATTN_11DB)

    def volts(self, n=15):
        vals = []
        for _ in range(n):
            if hasattr(self.adc, "read_uv"):
                vals.append(self.adc.read_uv() / 1000000)
            else:
                vals.append(self.adc.read() * 3.3 / 4095)
            time.sleep_ms(3)
        return median(vals)

    def ppm(self, v):
        comp = 1.0 + 0.02 * (C.WATER_TEMP_C - 25.0)
        vc = v / comp
        return max(0.0, (133.42 * vc ** 3 - 255.86 * vc ** 2 + 857.39 * vc) * 0.5)


class Indicator:
    """LED + 蜂鳴器同步。模式：off / steady (水質報警) / remind (服藥) / red (未正常服藥)。"""

    def __init__(self, led, buzzer):
        self.led = led
        self.buzzer = buzzer
        self.mode = "off"
        self.beeps = 0

    def _out(self, on):
        self.led.value(1 if on else 0)
        self.buzzer.set(on)

    async def run(self):
        last = None
        t0 = time.ticks_ms()
        while True:
            m = self.mode
            if m != last:
                last = m
                t0 = time.ticks_ms()
            if m == "steady":
                self._out(True)
            elif m == "remind" or m == "red":
                on_s, off_s = ((C.REMIND_ON_S, C.REMIND_OFF_S) if m == "remind"
                               else (C.RED_ON_S, C.RED_OFF_S))
                period = int((on_s + off_s) * 1000)
                ph = time.ticks_diff(time.ticks_ms(), t0) % period
                self._out(ph < on_s * 1000)
            elif self.beeps > 0:
                self._out(True)
                await asyncio.sleep(0.12)
                self._out(False)
                await asyncio.sleep(0.15)
                self.beeps -= 1
                continue
            else:
                self._out(False)
            await asyncio.sleep(0.05)


# ======================================================================
# 藍牙 (Nordic UART Service)
# ======================================================================
_IRQ_CONNECT = const(1)
_IRQ_DISCONNECT = const(2)
_IRQ_WRITE = const(3)
_IRQ_MTU = const(21)
_F_READ = const(0x0002)
_F_WRITE_NR = const(0x0004)
_F_WRITE = const(0x0008)
_F_NOTIFY = const(0x0010)

_NUS = bluetooth.UUID("6E400001-B5A3-F393-E0A9-E50E24DCCA9E")
_NUS_TX = (bluetooth.UUID("6E400003-B5A3-F393-E0A9-E50E24DCCA9E"), _F_READ | _F_NOTIFY)
_NUS_RX = (bluetooth.UUID("6E400002-B5A3-F393-E0A9-E50E24DCCA9E"), _F_WRITE | _F_WRITE_NR)


def _adv(adv_type, value):
    return struct.pack("BB", len(value) + 1, adv_type) + value


class BleLink:
    def __init__(self):
        self.ble = bluetooth.BLE()
        gc.collect()
        try:
            self.ble.active(True)
        except OSError:
            time.sleep(0.5)
            gc.collect()
            self.ble.active(True)
        try:
            import ubinascii
            mac = self.ble.config("mac")[1]
            tail = ubinascii.hexlify(mac[-2:]).decode().upper()
        except Exception:
            tail = "0000"
        self.name = "%s-%s" % (C.BLE_NAME_PREFIX, tail)
        try:
            self.ble.config(gap_name=self.name)
        except Exception:
            pass
        try:
            self.ble.config(mtu=247)
        except Exception:
            pass
        self.ble.irq(self._irq)
        ((self.h_tx, self.h_rx),) = self.ble.gatts_register_services(((_NUS, (_NUS_TX, _NUS_RX)),))
        self.ble.gatts_set_buffer(self.h_rx, 512, True)
        self.conns = {}               # conn_handle -> mtu
        self.rx = bytearray()
        self.just_connected = False
        self.lock = asyncio.Lock()
        self.advertise()

    def advertise(self):
        adv = _adv(0x01, b"\x06") + _adv(0x07, bytes(_NUS))
        resp = _adv(0x09, self.name.encode())
        try:
            self.ble.gap_advertise(200000, adv_data=adv, resp_data=resp)
        except Exception as e:
            print("advertise error", e)

    def _irq(self, event, data):
        if event == _IRQ_CONNECT:
            conn = data[0]
            self.conns[conn] = 23
            self.just_connected = True
        elif event == _IRQ_DISCONNECT:
            conn = data[0]
            if conn in self.conns:
                del self.conns[conn]
            self.rx = bytearray()
            self.advertise()
        elif event == _IRQ_WRITE:
            conn, handle = data[0], data[1]
            if handle == self.h_rx:
                self.rx += self.ble.gatts_read(self.h_rx)
        elif event == _IRQ_MTU:
            conn, mtu = data[0], data[1]
            self.conns[conn] = mtu

    def connected(self):
        return len(self.conns) > 0

    def take_lines(self):
        out = []
        while True:
            buf = bytes(self.rx)
            i = buf.find(b"\n")
            if i < 0:
                if len(buf) > 2048:          # 異常資料，丟棄
                    self.rx = bytearray()
                break
            line = buf[:i]
            self.rx = bytearray(buf[i + 1:])
            if line.strip():
                out.append(line)
        return out

    async def send(self, obj):
        if not self.conns:
            return
        data = (json.dumps(obj) + "\n").encode()
        async with self.lock:
            for conn in list(self.conns):
                n = max(20, self.conns.get(conn, 23) - 3)
                for i in range(0, len(data), n):
                    chunk = data[i:i + n]
                    for _ in range(5):
                        try:
                            self.ble.gatts_notify(conn, self.h_tx, chunk)
                            break
                        except OSError:
                            await asyncio.sleep(0.03)
                        except Exception:
                            break
                    await asyncio.sleep(0.008)


# ======================================================================
# 藥盒主控
# ======================================================================
class PillBox:
    def __init__(self):
        self.ble = BleLink()
        self.st = Store()
        self.ev = EventLog(self.st)
        self.cup = Servo(C.PIN_SV1_CUP_LOCK, lo=C.CUP_MIN_DEG, hi=C.CUP_MAX_DEG, reverse=C.SV1_REVERSE)
        self.gate = Servo(C.PIN_SV2_GATE, lo=C.GATE_MIN_DEG, hi=C.GATE_MAX_DEG, reverse=C.SV2_REVERSE)
        self.disk = Disk(C.PIN_SV3_DISK)
        self.scale = HX711(C.PIN_HX_DT, C.PIN_HX_SCK)
        self.scale.offset = self.st.d.get("hxo", 0)
        self.pir = Pin(C.PIN_PIR, Pin.IN)
        self.t_boot = time.ticks_ms()          # PIR 暖機起算
        self.led = Pin(C.PIN_LED_RED, Pin.OUT, value=0)
        self.buzzer = Buzzer(C.PIN_BUZ_DRIVE, C.PIN_BUZ_RETURN)
        self.tds = TDSSensor(C.PIN_TDS)
        self.ind = Indicator(self.led, self.buzzer)

        self.phase = "idle"       # idle / blocked / dispensing / wait_open / drinking
        self.cur = 0              # 進行中的格子 1~9
        self.ppm = 0.0
        self.wq = 0               # -1 探頭不在水中 / 0 可飲用 / 1 不佳 / 2 報警
        self.water_alarm = False
        self.last_abn = -10 ** 9  # 最後一次水質異常的時間
        self.hi_n = 0
        self.lo_n = 0
        self.cup_locked = True
        self.pir_now = 0
        self.w = 0.0
        self.dose_task = None
        self.dirty = True
        self.ev_unblock = asyncio.Event()
        self.ev_open = asyncio.Event()
        self.ev_end = asyncio.Event()

    # ---------- 共用 ----------
    def changed(self):
        self.dirty = True
        d = self.st.d
        if d["ra"] and d["rb"]:
            self.ind.mode = "red"
        elif self.water_alarm:
            self.ind.mode = "steady"
        elif self.phase == "drinking":
            self.ind.mode = "remind"
        else:
            self.ind.mode = "off"

    async def emit(self, kind, **data):
        e = self.ev.add(kind, data)
        print("EV", e)
        m = dict(e)
        m["e"] = "ev"
        await self.ble.send(m)
        self.dirty = True
        return e

    def status(self):
        d = self.st.d
        return {
            "e": "st", "v": FW_VERSION, "ph": self.phase, "cur": self.cur,
            "p": int(self.ppm + 0.5), "wq": self.wq, "wa": 1 if self.water_alarm else 0,
            "pos": d["pos"], "sch": d["sch"], "sst": d["sst"],
            "lk": 1 if self.cup_locked else 0, "pir": self.pir_now, "w": round(self.w, 2),
            "ra": 1 if d["ra"] else 0, "two": 1 if d["two"] else 0, "pa": 1 if d["pa"] else 0,
            "ta": 1 if time_ok() else 0, "t": unix(), "eid": d["evid"],
            "hx": 1 if self.scale.ok else 0,
        }

    async def set_gate(self, open_):
        self.gate.angle(C.GATE_OPEN_DEG if open_ else C.GATE_CLOSED_DEG)
        await asyncio.sleep(C.SERVO_MOVE_S)
        self.gate.release()

    async def set_cup(self, locked):
        self.cup.angle(C.CUP_LOCKED_DEG if locked else C.CUP_UNLOCKED_DEG)
        await asyncio.sleep(C.SERVO_MOVE_S)
        self.cup.release()
        self.cup_locked = locked
        self.changed()

    def pir_ready(self):
        return time.ticks_diff(time.ticks_ms(), self.t_boot) >= C.PIR_WARMUP_S * 1000

    def pir_read(self):
        """暖機期間 HC-SR501 輸出不可信，一律當成沒偵測到。"""
        return 1 if (self.pir_ready() and self.pir.value()) else 0

    async def weigh(self, base=0.0):
        try:
            return await self.scale.grams_stable() - base
        except OSError:
            return 0.0

    async def tare(self):
        try:
            self.st.d["hxo"] = await self.scale.tare()
            self.st.save()
            return True
        except OSError:
            return False

    def water_abnormal_recent(self):
        return self.water_alarm or (unix() - self.last_abn <= C.PRECHECK_S)

    # ---------- 開機 ----------
    async def boot(self):
        await self.set_gate(False)
        act = self.st.d["act"]
        if act and act.get("w1", 0) > 0:
            # 斷電前正在用藥：接續流程
            await self.set_cup(not act.get("open"))
            self.dose_task = asyncio.create_task(self._resume(act))
        else:
            if act:
                # 斷電時正在轉盤/落藥：該格標記失敗
                s = act["s"]
                self.st.d["sst"][s - 1] = 3
                self.st.d["act"] = None
                self.st.save()
                await self.emit("fail", s=s, w=0, why="power")
            await self.set_cup(True)
            await self.tare()
        self.ind.beeps += 1
        print("BOOT", self.ble.name, "time_ok=%s" % time_ok())

    # ---------- 投藥流程 ----------
    def start_dose(self, k, ts, manual=False):
        self.dose_task = asyncio.create_task(self._dose(k, ts, manual))

    async def _dose(self, k, ts, manual=False):
        d = self.st.d
        try:
            self.cur = k
            # 1) 前 3 分鐘水質異常 -> 鎖住不轉
            if self.water_abnormal_recent():
                self.phase = "blocked"
                self.ev_unblock.clear()
                self.changed()
                await self.emit("blocked", s=k, ts=ts, p=int(self.ppm + 0.5))
                await self.ev_unblock.wait()
                await self.emit("unblocked", s=k)

            # 2) 開始投藥：暫停水質監測
            self.phase = "dispensing"
            self.water_alarm = False
            self.changed()
            await self.emit("due", s=k, ts=ts)
            if not self.cup_locked:
                await self.set_cup(True)
            await self.set_gate(False)

            w0 = await self.weigh()
            base = 0.0
            if w0 >= C.PILL_MIN_G:
                base = w0                      # 隔網上還有上次的藥：相對量測
                await self.emit("residue", s=k, w=round(w0, 2))
            else:
                await self.tare()

            steps = (k - d["pos"]) % C.SLOTS_TOTAL
            d["pos"] = k
            d["sst"][k - 1] = 4
            d["act"] = {"s": k, "ts": ts, "t0": unix(), "w1": 0, "b": base, "pir": 0, "open": 0,
                        "man": 1 if manual else 0}
            self.st.save()
            if steps:
                await self.disk.step_cw(steps)

            # 3) 開閘落藥，3 秒後記錄第一次重量 (沒落下再試一次)
            w1 = await self._drop(base)
            if w1 < C.PILL_MIN_G:
                w1 = await self._drop(base)
            if w1 < C.PILL_MIN_G:
                d["sst"][k - 1] = 3
                d["act"] = None
                self.st.save()
                self.ind.beeps += 5
                await self.emit("fail", s=k, w=round(w1, 2), why="nopill")
                return
            d["act"]["w1"] = round(w1, 3)
            self.st.save()
            await self.emit("dropped", s=k, w1=round(w1, 2))

            await self._drink(d["act"])
        finally:
            self.phase = "idle"
            self.cur = 0
            self.dose_task = None
            self.changed()

    async def _drop(self, base):
        await self.set_gate(True)
        await asyncio.sleep(C.GATE_OPEN_S)
        await self.set_gate(False)
        await asyncio.sleep(C.DROP_SETTLE_S)
        return await self.weigh(base)

    async def _resume(self, act):
        try:
            self.cur = act["s"]
            await self.emit("resume", s=act["s"])
            await self._drink(act)
        finally:
            self.phase = "idle"
            self.cur = 0
            self.dose_task = None
            self.changed()

    async def _drink(self, act):
        d = self.st.d
        k = act["s"]
        # 4) 二步驟解鎖：等監管者遠端開啟
        if d["two"] and not act["open"]:
            self.phase = "wait_open"
            self.ev_open.clear()
            self.changed()
            await self.emit("wait_open", s=k)
            await self.ev_open.wait()

        # 紅外線還在暖機 (剛開機) -> 等暖機完，避免漏掉第一次偵測
        while not self.pir_ready():
            await asyncio.sleep(0.5)

        # 5) 解鎖喝水口，開始服藥提醒 (響3秒停0.5秒) 與紅外線偵測
        if self.cup_locked:
            await self.set_cup(False)
        act["open"] = 1
        self.st.save()
        self.ev_end.clear()
        self.phase = "drinking"
        self.changed()
        await self.emit("open", s=k)

        last_w = time.ticks_ms()
        while not self.ev_end.is_set():
            if self.pir_read():
                self.pir_now = 1
                if not act["pir"]:
                    act["pir"] = 1
                    self.st.save()
                    self.dirty = True
            else:
                self.pir_now = 0
            if time.ticks_diff(time.ticks_ms(), last_w) > 3000:
                last_w = time.ticks_ms()
                try:
                    self.w = await self.scale.grams(3) - act.get("b", 0)
                except OSError:
                    pass
            await asyncio.sleep(0.2)

        # 6) 用藥結束：上鎖 -> 量剩餘重量 -> 判定
        await self.set_cup(True)
        self.phase = "dispensing"
        self.changed()
        await asyncio.sleep(C.END_SETTLE_S)
        w2 = await self.weigh(act.get("b", 0))
        self.w = w2
        w1 = act["w1"]
        red = w2 >= C.PILL_MIN_G and w2 >= w1 * C.RESIDUE_RATIO
        r = "r" if red else ("g" if act["pir"] else "y")
        d["sst"][k - 1] = 1
        d["act"] = None
        if red:
            d["ra"] = True
        self.st.save()
        await self.emit("end", s=k, ts=act["ts"], t0=act["t0"], w1=round(w1, 2),
                        w2=round(w2, 2), pir=act["pir"], r=r, man=act.get("man", 0))

        # 7) 9 格都用完 (沒有待投或錯過的藥) -> 轉回空格待機
        if not [x for x in d["sst"] if x in (0, 2)]:
            steps = (0 - d["pos"]) % C.SLOTS_TOTAL
            if steps:
                await self.disk.step_cw(steps)
            d["pos"] = 0
            self.st.save()
            self.ind.beeps += 3
            await self.emit("empty")

    # ---------- 背景任務 ----------
    async def task_scheduler(self):
        while True:
            await asyncio.sleep(C.SCHED_POLL_S)
            if not time_ok() or self.phase != "idle" or self.dose_task:
                continue
            d = self.st.d
            now = unix()
            for i in range(C.SLOTS_USABLE):
                t = d["sch"][i]
                if d["sst"][i] != 0 or t <= 0 or now < t:
                    continue
                if now - t > C.LATE_MAX_MIN * 60:
                    d["sst"][i] = 2
                    self.st.save()
                    await self.emit("missed", s=i + 1, ts=t)
                    continue
                self.start_dose(i + 1, t)
                break

    async def task_tds(self):
        last_min = -1
        while True:
            monitoring = self.phase in ("idle", "blocked")
            if monitoring:
                self._measure_water()
            now = unix()
            if time_ok() and now // 60 != last_min:
                last_min = now // 60
                rec = [now, int(self.ppm + 0.5) if monitoring else 0, 0 if monitoring else 1]
                self._log_tds(rec)
                await self.ble.send({"e": "th", "d": [rec]})
            await asyncio.sleep(C.TDS_INTERVAL_S)

    def _measure_water(self):
        d = self.st.d
        try:
            v = self.tds.volts()
        except Exception:
            return
        old_wq, old_alarm = self.wq, self.water_alarm
        if v < C.TDS_DRY_V:
            self.ppm = 0.0
            self.wq = -1
            self.hi_n = 0
            self.lo_n += 1
            if self.water_alarm and self.lo_n >= C.TDS_CONFIRM_N:
                self.water_alarm = False
        else:
            self.ppm = self.tds.ppm(v)
            if self.ppm >= C.TDS_ALARM_PPM or (d["pa"] and self.ppm >= C.TDS_GOOD_MAX):
                self.last_abn = unix()
            if self.ppm >= C.TDS_ALARM_PPM:
                self.hi_n += 1
                self.lo_n = 0
            else:
                self.lo_n += 1
                self.hi_n = 0
            if not self.water_alarm and self.hi_n >= C.TDS_CONFIRM_N:
                self.water_alarm = True
            elif self.water_alarm and self.lo_n >= C.TDS_CONFIRM_N:
                self.water_alarm = False
            if self.water_alarm:
                self.wq = 2
            elif self.ppm >= C.TDS_GOOD_MAX:
                self.wq = 1
            else:
                self.wq = 0
        p = int(self.ppm + 0.5)
        if self.water_alarm and not old_alarm:
            asyncio.create_task(self.emit("water_alarm", p=p))
        elif old_alarm and not self.water_alarm:
            asyncio.create_task(self.emit("water_ok", p=p))
        elif self.wq == 1 and old_wq == 0:
            asyncio.create_task(self.emit("water_poor", p=p))
        if old_wq != self.wq or old_alarm != self.water_alarm:
            self.changed()

    def _log_tds(self, rec):
        try:
            if _exists(C.TDS_LOG) and os.stat(C.TDS_LOG)[6] > C.TDS_LOG_MAX:
                try:
                    os.remove(C.TDS_LOG + ".old")
                except OSError:
                    pass
                os.rename(C.TDS_LOG, C.TDS_LOG + ".old")
            with open(C.TDS_LOG, "a") as f:
                f.write("%d,%d,%d\n" % (rec[0], rec[1], rec[2]))
        except OSError as e:
            print("tds log error", e)

    async def task_status(self):
        last = time.ticks_ms()
        while True:
            if self.ble.just_connected:
                self.ble.just_connected = False
                self.dirty = True
            if self.ble.connected() and (
                    self.dirty or time.ticks_diff(time.ticks_ms(), last) > C.STATUS_EVERY_S * 1000):
                self.dirty = False
                last = time.ticks_ms()
                await self.ble.send(self.status())
            await asyncio.sleep(0.2)

    async def task_ble_rx(self):
        while True:
            for line in self.ble.take_lines():
                try:
                    m = json.loads(line)
                except ValueError:
                    await self.ble.send({"e": "ack", "c": "?", "ok": 0, "m": "bad json"})
                    continue
                try:
                    await self.on_cmd(m)
                except Exception as e:
                    await self.ble.send({"e": "ack", "c": m.get("c", "?"), "ok": 0, "m": str(e)})
            await asyncio.sleep(0.05)

    # ---------- App 指令 ----------
    async def on_cmd(self, m):
        c = m.get("c")
        d = self.st.d
        ok, msg = 1, ""
        idle = self.phase == "idle" and not self.dose_task

        if c == "hello":
            if m.get("t"):
                set_unix(m["t"])
            if "rb" in m:
                d["rb"] = bool(m["rb"])
                self.st.save()
        elif c == "sched":
            s = [int(x) for x in m.get("s", [])]
            if len(s) != C.SLOTS_USABLE:
                ok, msg = 0, "need 9 slots"
            else:
                for i in range(C.SLOTS_USABLE):
                    if s[i] != d["sch"][i]:
                        d["sch"][i] = s[i]
                        if d["sst"][i] in (0, 2):     # 待投/錯過 的格子可以改時間
                            d["sst"][i] = 0
                self.st.save()
        elif c == "cfg":
            for k in ("two", "pa", "rb"):
                if k in m:
                    d[k] = bool(m[k])
            self.st.save()
        elif c == "unblock":
            if self.phase == "blocked":
                self.ev_unblock.set()
            else:
                ok, msg = 0, "not blocked"
        elif c == "open":
            if self.phase == "wait_open":
                self.ev_open.set()
            else:
                ok, msg = 0, "not waiting"
        elif c == "end":
            if self.phase == "drinking":
                self.ev_end.set()
            else:
                ok, msg = 0, "not drinking"
        elif c == "ack":
            d["ra"] = False
            self.st.save()
        elif c == "now":
            k = 0
            for i in range(C.SLOTS_USABLE):
                if d["sst"][i] in (0, 2):
                    k = i + 1
                    break
            if not idle:
                ok, msg = 0, "busy"
            elif not k:
                ok, msg = 0, "empty"
            else:
                d["sst"][k - 1] = 0
                self.start_dose(k, unix(), manual=True)   # 手動投藥：不計入陪伴成長點數
        elif c == "refill":
            if not idle:
                ok, msg = 0, "busy"
            else:
                d["sst"] = [0] * C.SLOTS_USABLE
                d["sch"] = [0] * C.SLOTS_USABLE
                d["ra"] = False
                self.st.save()
                await self.emit("refill")
        elif c == "tare":
            if not idle:
                ok, msg = 0, "busy"
            else:
                ok = 1 if await self.tare() else 0
        elif c == "spout":
            if not idle:
                ok, msg = 0, "busy"
            else:
                await self.set_cup(not m.get("open"))
        elif c == "test":
            if not idle:
                ok, msg = 0, "busy"
            else:
                part = m.get("part")
                if part == "sv1":
                    await self.set_cup(False)
                    await asyncio.sleep(1)
                    await self.set_cup(True)
                elif part == "sv2":
                    await self.set_gate(True)
                    await asyncio.sleep(1)
                    await self.set_gate(False)
                elif part == "sv3":
                    await self.disk.step_cw(1)
                    await self.disk.step_cw(C.SLOTS_TOTAL - 1)
                elif part == "beep":
                    self.ind.beeps += 2
                elif part == "weight":
                    self.w = await self.weigh()
                else:
                    ok, msg = 0, "unknown part"
        elif c == "sync":
            for e in self.ev.after(int(m.get("ev", 0))):
                x = dict(e)
                x["e"] = "ev"
                await self.ble.send(x)
            await self._send_tds_after(int(m.get("td", 0)))
            await self.ble.send({"e": "synced"})
        elif c == "get":
            pass
        else:
            ok, msg = 0, "unknown"
        self.changed()
        await self.ble.send({"e": "ack", "c": c, "ok": ok, "m": msg})

    async def _send_tds_after(self, after):
        batch = []
        for path in (C.TDS_LOG + ".old", C.TDS_LOG):
            if not _exists(path):
                continue
            with open(path) as f:
                for line in f:
                    try:
                        a = [int(x) for x in line.strip().split(",")]
                    except ValueError:
                        continue
                    if len(a) == 3 and a[0] > after:
                        batch.append(a)
                        if len(batch) >= 10:
                            await self.ble.send({"e": "th", "d": batch})
                            batch = []
        if batch:
            await self.ble.send({"e": "th", "d": batch})

    async def run(self):
        await self.boot()
        asyncio.create_task(self.ind.run())
        asyncio.create_task(self.task_tds())
        asyncio.create_task(self.task_scheduler())
        asyncio.create_task(self.task_status())
        asyncio.create_task(self.task_ble_rx())
        while True:
            await asyncio.sleep(3600)


# ======================================================================
# Wi-Fi 對時 (選用)
# ======================================================================
def sync_time():
    if not C.WIFI_SSID:
        return
    try:
        import network
        import ntptime
        sta = network.WLAN(network.STA_IF)
        sta.active(True)
        if not sta.isconnected():
            sta.connect(C.WIFI_SSID, C.WIFI_PASSWORD)
            for _ in range(40):
                if sta.isconnected():
                    break
                time.sleep(0.5)
        ntptime.settime()
        print("NTP ok")
    except Exception as e:
        print("NTP fail", e)


# ======================================================================
# REPL 工具 (在 Thonny 下方 Shell 輸入，先按 Ctrl+C 停止主程式)
# ======================================================================
def calibrate_scale(known_g=10.0):
    """1) 隔網淨空執行 2) 依提示放上已知重量 (例如 10 g 砝碼)。"""
    async def _c():
        hx = HX711(C.PIN_HX_DT, C.PIN_HX_SCK)
        await hx.tare()
        input("放上 %.1f g 的物體後按 Enter..." % known_g)
        raw = await hx.raw_median(21) - hx.offset
        print("HX_SCALE =", round(raw / known_g, 2), " <- 填回 main.py 設定區")
    asyncio.run(_c())


def calibrate_disk(slots=1):
    """測試 SV3 轉 N 格，觀察是否剛好 36°×N，再調 DISK_MS_PER_SLOT。"""
    asyncio.run(Disk(C.PIN_SV3_DISK).step_cw(slots))


def servo_setup():
    """【組裝第 1 步】SV1、SV2 都轉到 90° 並保持通電，此時才裝鎖臂 / 閘門。 手臂要裝成「組裝說明」圖上的靜止位置：鎖臂卡住掀蓋鉤爪、閘門蓋住投藥孔。 裝好後在 Shell 按 Ctrl+C 結束，再用 servo_dir_test() 確認轉向。"""
    s1 = Servo(C.PIN_SV1_CUP_LOCK)
    s2 = Servo(C.PIN_SV2_GATE)
    s1.raw_angle(90)
    s2.raw_angle(90)
    print("SV1、SV2 已轉到 90° 並保持。現在裝鎖臂與閘門；完成後按 Ctrl+C。")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        s1.release()
        s2.release()
        print("已放開")


def servo_dir_test():
    """【組裝第 0 步 / 裝臂「之前」】只裝舵盤、不要裝鎖臂和閘門。 各舵機先到 90°，再轉到 70° (小角度)，請從「上方往下看」舵盤： 應該是順時針轉 20°。若是逆時針就回答 n，工具會告訴你要改哪個旗標。"""
    for name, pin, flag in (("SV1 鎖鉤", C.PIN_SV1_CUP_LOCK, "SV1_REVERSE"),
                            ("SV2 閘門", C.PIN_SV2_GATE, "SV2_REVERSE")):
        s = Servo(pin)
        s.raw_angle(90)
        time.sleep(1)
        s.raw_angle(70)
        time.sleep(1)
        ans = input("%s：從上往下看，舵盤是『順時針』轉了嗎？(y/n) " % name).strip().lower()
        s.raw_angle(90)
        time.sleep(0.8)
        s.release()
        if ans.startswith("y"):
            print(" OK，%s 維持目前設定 (main.py 設定區的 %s = False)。" % (name, flag))
        else:
            print(" 轉向相反 -> 請把 main.py 設定區的 %s 改成 True，再重新測試一次。" % flag)


def reset_state():
    """清除所有狀態 (時程、格子狀態、事件)。藥盤須先手動轉回第 0 格。"""
    for p in (C.STATE_FILE, C.EVENT_FILE, C.TDS_LOG, C.TDS_LOG + ".old"):
        try:
            os.remove(p)
        except OSError:
            pass
    print("已清除，請重新開機")


def main():
    sync_time()
    asyncio.run(PillBox().run())


if __name__ == "__main__":
    main()
