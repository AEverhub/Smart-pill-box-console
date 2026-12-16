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