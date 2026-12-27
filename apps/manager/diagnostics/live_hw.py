"""Verify live telemetry shared memory against same-tick replies from the ESP32."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
WORK = ROOT / "build/tests/manager"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from board_live_qa import Board, Sample, TIRE_KEYS, WHEEL_KEYS, DRIVE_KEYS, VERSION, json_reply, PANEL_COUNT, LAP_PANEL
from telemetry import WAIT, battery_unit, display_text, live_sdk, make_packet

FIELD_LIMITS = {"fuel": (0, 2000, .00501), "water": (-100, 350, .05001), "oil": (-100, 350, .05001)}
for i, key in enumerate(TIRE_KEYS):
    FIELD_LIMITS[key] = ((0, 2000, .05001), (-100, 350, .05001), (0, 100, .05001))[i % 3]
FIELD_LIMITS.update({
    "speed_kmh": (0,1200,.05001), "gear": (-1,15,0), "rpm": (0,40000,.50001),
    "shift_rpm": (0,40000,.50001), "blink_rpm": (0,40000,.50001),
    "current_lap_s": (0,86400,.000501), "last_lap_s": (0,86400,.000501), "best_lap_s": (0,86400,.000501),
    "tc_level": (0,99,0), "abs_level": (0,99,0), "battery_pct": (0,100,.05001), "voltage_v": (0,100,.00501),
    "throttle_pct": (0,100,.50001), "brake_pct": (0,100,.50001), "bias_pct": (0,100,.05001),
    "abs_active": (0,1,0), "delta_s": (-86400,86400,.000501), "pit_limit_kph": (1,1200,.50001),
    "limiter": (0,1,0), "flags": (0,0xffffffff,0), "first_rpm": (1,40000,.50001),
    "lap": (0,100000,0), "time_left_s": (0,604799,.50001)
})


def number(value, low, high):
    if type(value) in (int, float) and math.isfinite(value) and low <= value <= high:
        return value
    return None


def wheel_reference(get, driver_info, soc_unit):
    """Independently interpret the unrounded values from the frozen input tick."""
    speed = number(get("Speed"), 0, 1200/3.6)
    reference = {"speed_kmh": None if speed is None else speed*3.6}
    for key, channel in (
            ("gear","Gear"), ("rpm","RPM"), ("current_lap_s","LapCurrentLapTime"),
            ("last_lap_s","LapLastLapTime"), ("best_lap_s","LapBestLapTime"),
            ("tc_level","dcTractionControl"), ("abs_level","dcABS"), ("voltage_v","Voltage")):
        value = number(get(channel), *FIELD_LIMITS[key][:2])
        if value is not None and key in ("gear","tc_level","abs_level") and value != int(value):
            value = None
        if value == 0 and key in ("last_lap_s","best_lap_s"):
            value = None
        reference[key] = value
    for key, entry in (("shift_rpm","DriverCarSLShiftRPM"),("blink_rpm","DriverCarSLBlinkRPM")):
        value = number(driver_info.get(entry), 0, 40000)
        reference[key] = value if value and value > 0 else None
    unit = soc_unit.strip().lower() if isinstance(soc_unit, str) else ""
    soc = get("EnergyERSBatteryPct")
    if unit in ("%", "fraction", "0..1"):
        fraction = number(soc,0,1)
        reference["battery_pct"] = None if fraction is None else 100*fraction
    elif unit in ("0..100", "0..100%", "percent points"):
        reference["battery_pct"] = number(soc,0,100)
    else:
        reference["battery_pct"] = None
    return reference


def driving_reference(get, weekend, drivers):
    """Interpret the frozen SDK values independently of the host driving encoder."""
    inputs = {}
    for key, channel in (("throttle_pct", "Throttle"), ("brake_pct", "Brake")):
        raw = number(get(channel+"Raw"), -.000001, 1.000001)
        if raw is None:
            raw = number(get(channel), -.000001, 1.000001)
        inputs[key] = None if raw is None else min(100, max(0, raw*100))
    inputs["bias_pct"] = number(get("dcBrakeBias"), 0, 100)
    active = get("BrakeABSactive")
    inputs["abs_active"] = int(active) if active in (0, 1) else None
    inputs["delta_s"] = (number(get("LapDeltaToSessionBestLap"), -86400, 86400)
                         if get("LapDeltaToSessionBestLap_OK")==1 else None)
    speed = str(weekend.get("TrackPitSpeedLimit","")).strip().lower()
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*(km/h|kph|kmh|mph)", speed)
    inputs["pit_limit_kph"] = None if not match else number(
        float(match[1]) * (1.609344 if match[2]=="mph" else 1), 1, 1200)
    warnings = number(get("EngineWarnings"), 0, 0xffffffff)
    toggle = get("dcPitSpeedLimiterToggle")
    if warnings is not None and int(warnings)==warnings:
        inputs["limiter"] = (int(warnings) >> 4) & 1
    else:
        inputs["limiter"] = int(toggle) if toggle in (0, 1) else None
    for key, channel in (("flags","SessionFlags"), ("lap","Lap")):
        raw = number(get(channel), *FIELD_LIMITS[key][:2])
        inputs[key] = raw if raw is not None and raw==int(raw) else None
    inputs["first_rpm"] = number(drivers.get("DriverCarSLFirstRPM"), 1, 40000)
    remaining = number(get("SessionTimeRemain"), 0, 604800)
    inputs["time_left_s"] = (remaining if remaining is not None and remaining<604799.5
                             and get("SessionTimeTotal")!=604800 else None)
    return inputs


def snapshot(sdk):
    if not sdk.is_initialized:
        sdk.startup()
    if not sdk.is_initialized or not sdk.is_connected:
        if sdk.is_initialized:
            sdk.shutdown()
        return None, "SDK disconnected"
    revision = sdk.session_info_update
    sdk.freeze_var_buffer_latest()
    try:
        tick = sdk.frozen_tick
        if tick is None: return None, "No stable simulator tick"
        get = sdk.__getitem__
        weekend = get("WeekendInfo") or {}
        if get("IsReplayPlaying") or str(weekend.get("SimMode","")).strip().lower()=="replay":
            return None, "Simulator is playing a replay"
        player = number(get("PlayerCarIdx"),0,63)
        session = number(get("SessionTime"),0,1e8)
        if player is None or session is None: return None, "No player or session time"
        pit_flags = [get(k) for k in ("OnPitRoad","PlayerCarInPitStall","PitstopActive")]
        if get("IsOnTrack") != 1 and 1 not in pit_flags:
            return None, "No active player car (enter cockpit or pit stall)"
        drivers = get("DriverInfo") or {}
        soc_unit = battery_unit(sdk)
        data, description = make_packet(get, weekend, drivers, get("SessionInfo") or {}, soc_unit)
        if data == WAIT or not data.startswith(b"RACE5|"):
            return None, description
        # Extract the reference from unrounded SDK memory, separately from the wire encoder.
        raw = {k:number(get(ch), *FIELD_LIMITS[k][:2]) for k,ch in (
                  ("fuel","FuelLevel"),("oil","OilTemp"),("water","WaterTemp"))}
        for i, wheel in enumerate(("LF","RF","LR","RR")):
            p,c,w = TIRE_KEYS[3*i:3*i+3]
            raw[p] = number(get(wheel+"pressure"),0,2000)
            raw[c] = number(get(wheel+"tempCM"),-100,350)
            bands = [number(get(wheel+"wear"+lane),0,1) for lane in ("L","M","R")]
            raw[w] = None if None in bands else 100*min(bands)
        if all(v is None for v in raw.values()):
            return None, "Player car has no pit readings"
        wheel = wheel_reference(get, drivers, soc_unit)
        if wheel["rpm"] is None and wheel["speed_kmh"] is None:
            return None, "Player car has no speed or engine speed"
        raw.update(wheel)
        raw.update(driving_reference(get, weekend, drivers))
        # v5 fills missing scalar lap times only if this driver's row made the packet.
        if any(col.split(b",", 1)[0] == str(int(player)).encode("ascii") for col in data.split(b"|")[7:]):
            for key, channel in (("last_lap_s", "CarIdxLastLapTime"), ("best_lap_s", "CarIdxBestLapTime")):
                times = get(channel)
                if raw[key] is None and isinstance(times, (list, tuple)) and int(player)<len(times):
                    candidate = number(times[int(player)], 0, 86400)
                    if candidate is not None and 0 < round(candidate,3) < 86400:
                        raw[key] = candidate
        row = Sample.decode(0, data)
        if get("PitstopActive") == 1: pit = 3
        elif get("PlayerCarInPitStall") == 1: pit = 2
        elif get("OnPitRoad") == 1: pit = 1
        elif get("OnPitRoad") == 0 and get("IsOnTrack") == 1: pit = 0
        else: pit = -1
        if revision != sdk.session_info_update:
            return None, "Session metadata changed during capture"
        return dict(tick=tick, session=session, sample=row, pit=pit, raw=raw,
                    track=display_text(weekend.get("TrackDisplayName") or weekend.get("TrackName") or "Track",""),
                    layout=display_text(weekend.get("TrackConfigName") or "","") or None, session_num=get("SessionNum"),
                    track_id=weekend.get("TrackID"), player_idx=player), None
    finally:
        sdk.unfreeze_var_buffer_latest()


def compare_raw(obs, reply, tires, wheel, drive, channels):
    if reply.source!="LIVE" or reply.page!=LAP_PANEL or reply.pit!=obs["pit"] or reply.version != VERSION:
        raise ValueError(f"Wrong source/page/pit state: {reply}")
    if abs(obs["session"] - reply.session) > .000501:
        raise ValueError(f"Different simulator tick times: {obs['session']} vs {reply.session}")
    actual = {"oil":reply.oil,"water":reply.water,"fuel":reply.fuel,
              **dict(zip(TIRE_KEYS,tires,strict=True)), **dict(zip(WHEEL_KEYS,wheel,strict=True)),
              **dict(zip(DRIVE_KEYS,drive,strict=True))}
    for key, value in obs["raw"].items():
        got=actual[key]
        stats=channels.setdefault(key,{"valid":0,"unavailable":0,"min":None,"max":None,"max_abs_error":None})
        if value is None:
            if not math.isnan(got): raise ValueError(f"{key}: board displayed {got} for missing SDK channel")
            stats["unavailable"] += 1
        else:
            diff = abs(value-got)
            if not math.isfinite(diff) or diff > FIELD_LIMITS[key][2]:
                raise ValueError(f"{key}: raw SDK {value}, board {got} at {obs['session']}")
            stats["valid"] += 1
            stats["min"] = value if stats["min"] is None else min(stats["min"],value)
            stats["max"] = value if stats["max"] is None else max(stats["max"],value)
            stats["max_abs_error"] = diff if stats["max_abs_error"] is None else max(stats["max_abs_error"],diff)


def test_live(args, result):
    import serial
    from serial.tools import list_ports
    sdk = live_sdk()
    try:
        end=time.monotonic()+args.wait_game
        previous=None
        printed=None
        # Keep the port unclaimed until a valid, advancing game session is available.
        while True:
            obs,reason=snapshot(sdk)
            if obs:
                if previous and obs["tick"] != previous["tick"] and obs["session"] > previous["session"]:
                    break
                previous=obs
                reason="Waiting for a second distinct game tick"
            if printed!=reason:
                print(reason, flush=True)
                printed=reason
            if time.monotonic()>=end: raise TimeoutError("Live check not started: "+str(reason))
            time.sleep(.1 if obs else .5)
        dev=next((p for p in list_ports.comports() if p.device.casefold()==args.port.casefold()),None)
        if dev is None or (dev.vid,dev.pid)!=(0x303a,0x1001):
            raise RuntimeError(f"{args.port} does not identify the native ESP32 USB port")
        result.update(usb_serial=dev.serial_number,track=obs["track"],layout=obs["layout"],
                      track_id=obs["track_id"],session_num=obs["session_num"],player_idx=obs["player_idx"])
        link=serial.Serial(port=None,baudrate=115200,timeout=.04,write_timeout=.5)
        link.dtr=link.rts=False
        link.port=dev.device
        with link:
            board=Board(link)
            board.send(b"\n")
            initial=board.get(timeout=5)
            result["initial_board"]=json_reply(initial)
            page=initial.page
            while page != LAP_PANEL:
                page = (page+1)%PANEL_COUNT
                board.get(lambda r:r.page==page,command=b"NAV1|NEXT\n")
            channels=result["channels"]={}
            pitfalls,rosters,skips=Counter(),Counter(),Counter()
            rtts=[]
            start=time.monotonic()
            last_time=first_time=last_tick=None
            while time.monotonic()-start < args.seconds:
                t0=time.monotonic()
                obs,reason=snapshot(sdk)
                if obs is None:
                    skips[reason]+=1
                elif obs["track_id"]!=result["track_id"] or obs["session_num"]!=result["session_num"]:
                    raise ValueError("Simulation track or session changed mid-test")
                elif last_tick==obs["tick"] or last_time==obs["session"]:
                    skips["Repeated SDK time or tick"]+=1
                else:
                    if last_time is not None and obs["session"] < last_time:
                        raise ValueError("Simulator session clock moved backwards")
                    start_send=time.monotonic()
                    ack,_,tires,wheel,drive=board.wait_for_sample(obs["sample"],LAP_PANEL)
                    rtts.append((time.monotonic()-start_send)*1000)
                    compare_raw(obs,ack,tires,wheel,drive,channels)
                    if first_time is None:
                        first_time=obs["session"]
                        result["first_board"]=json_reply(ack)
                    last_time,last_tick=obs["session"],obs["tick"]
                    result["last_board"]=json_reply(ack)
                    pitfalls[ack.pit]+=1
                    rosters[ack.cars]+=1
                    result["frames_verified"]+=1
                    if result["frames_verified"]%40==0:
                        print(result["frames_verified"],"fresh LIVE frames verified",flush=True)
                time.sleep(max(0,t0+.05-time.monotonic()))
            span=last_time-first_time if last_time is not None else 0
            result.update(session_span_s=span,wall_s=time.monotonic()-start,skipped=dict(skips),
                          pit_state_counts=dict(pitfalls),roster_size_counts=dict(rosters),
                          status_requeries=board.requeries,
                          ack_ms={"median":statistics.median(rtts),"max":max(rtts)} if rtts else None)
            if result["frames_verified"]<30 or span < max(2.5,args.seconds*.70):
                raise ValueError(f"Insufficient sustained LIVE data: {result['frames_verified']} advancing frames / {span:.2f} game seconds")
            result["result"]="passed"
    finally:
        sdk.shutdown()


def selftest():
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from board_live_qa import Reply
    fake=MagicMock()
    fake.is_initialized=fake.is_connected=True
    fake.session_info_update=1
    fake.frozen_tick=821
    fake._var_headers_dict={"EnergyERSBatteryPct":SimpleNamespace(unit="%")}
    data={"WeekendInfo":{"TrackID":523,"TrackConfigName":"Grand Prix","TrackPitSpeedLimit":"45 mph"},"SessionInfo":{},
          "DriverInfo":{"Drivers":[{"CarIdx":0,"CarNumber":"8"}],"DriverCarSLShiftRPM":6200,
                        "DriverCarSLBlinkRPM":6850,"DriverCarSLFirstRPM":5500},
          "PlayerCarIdx":0,"SessionTime":5.2341,"Gear":0,"Speed":0.0,"RPM":821.99,"dcTractionControl":3,
          "dcABS":0,"LapCurrentLapTime":8.12368,"LapLastLapTime":-1,"LapBestLapTime":110.897,"Voltage":13.442,
          "EnergyERSBatteryPct":.6349,
          "Throttle":1.00000012,"Brake":.5049,"dcBrakeBias":51.03,"BrakeABSactive":True,
          "LapDeltaToSessionBestLap_OK":True,"LapDeltaToSessionBestLap":-.0843,
          "EngineWarnings":16,"SessionFlags":0x80040004,"Lap":5,"SessionTimeRemain":90.33,
          "IsOnTrack":True,"OnPitRoad":False,"OilTemp":90.261,"FuelLevel":41.126,"LapDistPct":.2,
          "LFwearL":.905,"LFwearM":.923,"LFwearR":.914,"LFtempCM":65.12}
    fake.__getitem__.side_effect=data.get
    obs,reason=snapshot(fake)
    assert obs is not None,reason
    s=obs["sample"]
    stats={}
    reply=Reply(VERSION,LAP_PANEL,"LIVE",s.cars,s.pit,s.session,s.oil,s.water,s.fuel)
    compare_raw(obs,reply,s.tires,s.wheel,s.drive,stats)
    assert s.drive == (100,50,51.0,1,-.084,72,1,0x80040004,5500,5,90)
    assert all(stats[k]["valid"]==1 for k in DRIVE_KEYS)
    data.update(LapDeltaToSessionBestLap_OK=False, SessionTimeRemain=604800, CarIdxLastLapTime=[120.5042])
    obs,_=snapshot(fake)
    assert obs["raw"]["last_lap_s"]==120.5042 and obs["sample"].wheel[6]==120.504
    assert obs["raw"]["delta_s"] is None and obs["raw"]["time_left_s"] is None
    assert math.isnan(obs["sample"].drive[4]) and math.isnan(obs["sample"].drive[-1])
    assert stats["LF_tread_pct"]["valid"]==stats["RR_pressure_kpa"]["unavailable"]==1
    assert stats["speed_kmh"]["max"]==stats["gear"]["min"]==0 and stats["abs_level"]["max"]==0
    assert stats["voltage_v"]["valid"]==stats["battery_pct"]["valid"]==stats["last_lap_s"]["unavailable"]==1
    assert abs(stats["battery_pct"]["max"]-63.49)<1e-6 and abs(stats["rpm"]["max"]-821.99)<1e-6
    fake._var_headers_dict.clear()
    data.update(Gear=-1, Speed=12.4, dcTractionControl=3.5, LapCurrentLapTime=0, LapLastLapTime=89.1234)
    obs,_=snapshot(fake)
    assert obs["raw"]["battery_pct"] is None and obs["raw"]["gear"]==-1 and obs["raw"]["tc_level"] is None
    assert obs["raw"]["current_lap_s"]==0 and obs["raw"]["last_lap_s"]==89.1234
    # An unexpected board value must fail rather than satisfy the independent reference.
    values=list(s.wheel)
    values[WHEEL_KEYS.index("gear")]=9
    try: compare_raw({**obs,"raw":{"gear":-1}},reply,s.tires,values,s.drive,{})
    except ValueError: pass
    else: raise AssertionError("Incorrect gear accepted")
    data["IsReplayPlaying"]=True
    assert snapshot(fake)[0] is None
    data["IsReplayPlaying"]=False
    data["IsOnTrack"]=False
    assert snapshot(fake)[0] is None
    data["PlayerCarInPitStall"]=True
    assert snapshot(fake)[0]["pit"]==2
    fake.is_connected=False
    assert snapshot(fake)[0] is None
    print("PASS v5 frozen SDK fixture, 11 drive fields, 12 wheel fields, tires, lap fallback, replay rejection and missing channels")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port",default="COM5")
    p.add_argument("--seconds",type=float,default=17)
    p.add_argument("--wait-game",type=float,default=45)
    p.add_argument("--out",type=Path,default=WORK/"live-hw-results.json")
    p.add_argument("--self-test",action="store_true")
    args=p.parse_args()
    if args.self_test:
        selftest()
        return
    if args.seconds<4 or args.wait_game<1: p.error("--seconds >= 4 and --wait-game >= 1 required")
    result={"result":"failed","port":args.port,"frames_verified":0,"started":datetime.now(timezone.utc).isoformat()}
    try:
        test_live(args,result)
    except Exception as e:
        result["error"]=display_text(e)
        raise SystemExit(result["error"]) from None
    finally:
        result["finished"]=datetime.now(timezone.utc).isoformat()
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n",encoding="utf-8")
        print(result["result"],display_text(args.out),flush=True)


if __name__=="__main__":
    main()
