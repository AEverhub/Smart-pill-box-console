# -*- coding: utf-8 -*-
# 智慧藥盒 設定檔 (韌體 V4.2 藍牙版，配合 App「智慧藥盒控制台」與 V3.1 機構)
# 一般只需要改這個檔案，main.py 不用動。
# 服藥時間、二步驟解鎖等都由 App 透過藍牙設定，不必寫在這裡。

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
PIN_HX_DT = 16            # HX711 DT
PIN_HX_SCK = 17           # HX711 SCK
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