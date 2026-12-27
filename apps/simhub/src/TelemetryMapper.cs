using GameReaderCommon;
using SimHub.Plugins;
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace WaveshareRaceDisplay
{
    public sealed class CarSnapshot
    {
        public int Id;
        public int Position;
        public string Number;
        public string Driver;
        public int Completed;
        public double Progress;
        public int LapsDown;
        public double GapSeconds;
        public double LastLapSeconds;
        public double BestLapSeconds;
        public bool IsPlayer;
    }

    public sealed class TelemetrySnapshot
    {
        public bool Active;
        public bool IsReplay;
        public string GameName;
        public string TrackDisplayName;
        public string TrackConfig;
        public string TrackField;
        public int MapCoverage;
        public int IRacingTrackId;
        public int NumericTrackId;
        public bool IsSpaGp;
        public double ElapsedSeconds;
        public int PlayerId;
        public double? FuelLiters;
        public double? WaterTempC;
        public double? OilTempC;
        public int? PitState;
        public double?[] TirePressureKpa;
        public double?[] TireTempC;
        public double?[] TireWearPct;
        public double? SpeedKmh;
        public int? Gear;
        public double? Rpm;
        public double? ShiftRpm;
        public double? BlinkRpm;
        public double? CurrentLapSeconds;
        public double? LastLapSeconds;
        public double? BestLapSeconds;
        public int? TcLevel;
        public int? AbsLevel;
        public double? BatteryPct;
        public double? VoltageV;
        public double? ThrottlePct, BrakePct, BiasPct, AbsActive, DeltaSeconds;
        public double? PitLimitKmh, Limiter, Flags, FirstRpm, Lap, TimeLeft, LapsLeft;
        public bool IsDemo;
        public List<CarSnapshot> Cars;
        public string Packet;

        public TelemetrySnapshot()
        {
            GameName = "";
            TrackDisplayName = "";
            TrackConfig = "";
            TrackField = "523";
            PlayerId = -1;
            TirePressureKpa = new double?[4];
            TireTempC = new double?[4];
            TireWearPct = new double?[4];
            Cars = new List<CarSnapshot>();
            Packet = TelemetryMapper.WaitPacket;
        }
    }

    public sealed class TelemetryMapper
    {
        public const string WaitPacket = "RACE1|523|0|-1";

        public const string Firmware = "2.1.0-pitwall";
        private const string Drive19 = "1.9.0-drive20";
        public static int Protocol(string version)
        {
            if (version==Firmware || version==Drive19) return 6;
            return version=="1.8.0-drive20" || version=="1.7.0-drive" || version=="1.6.0-drive" ? 5 : 4;
        }
        public static bool HasThreePanels(string version)
        {
            return version==Firmware || version==Drive19 || version=="1.8.0-drive20" || version=="1.7.0-drive";
        }
        public static int CarLimit(string version)
        {
            return version==Firmware || version==Drive19 || version=="1.8.0-drive20" || version=="1.7.0-grid20" ? 20 : 8;
        }

        // Keep the browser's full 20 entries independent of the connected
        // board. Re-select around the player before down-converting the USB copy.
        public static string ForBoard(string packet, string version, bool hasMap)
        {
            if (string.IsNullOrEmpty(packet)) return WaitPacket;
            bool extended=packet.StartsWith("RACE6|",StringComparison.Ordinal) ||
                          packet.StartsWith("REPLAY6|",StringComparison.Ordinal);
            if (!extended && !packet.StartsWith("RACE5|",StringComparison.Ordinal) &&
                !packet.StartsWith("REPLAY5|",StringComparison.Ordinal)) return packet;
            int proto=Protocol(version);
            int limit=CarLimit(version);
            string[] f=packet.Split('|');
            if (f.Length<7) return WaitPacket;
            if (extended && proto<6) {
                int end=f[6].LastIndexOf(',');
                if (end<0) return WaitPacket;
                f[6]=f[6].Substring(0,end);
                f[0]=f[0]=="REPLAY6"?"REPLAY5":"RACE5";
            }
            bool v5=proto>=5;
            if (!v5) f[0]=f[0]=="REPLAY5"?"REPLAY4":"RACE4";
            if (!hasMap && f[1].StartsWith("523:",StringComparison.Ordinal)) f[1]="523";
            int n=f.Length-7;
            StringBuilder sb=new StringBuilder(packet.Length);
            sb.Append(string.Join("|",f,0,v5?7:6));
            if (n>limit) {
                string prefix=f[3]+",";
                int own=-1;
                for (int i=0;i<n;i++)
                    if (f[7+i].StartsWith(prefix,StringComparison.Ordinal)) { own=i; break; }
                int start=Math.Min(Math.Max(1,own-(limit-1)/2),n-(limit-1));
                sb.Append('|').Append(f[7]);
                sb.Append('|').Append(string.Join("|",f,7+start,limit-1));
            } else if (n>0) sb.Append('|').Append(string.Join("|",f,7,n));
            return sb.ToString();
        }

        private static readonly string[] IRacingWheels = new string[] { "LF", "RF", "LR", "RR" };

        private Guid _lastSessionId = Guid.Empty;
        private DateTime _sessionStartUtc = DateTime.UtcNow;
        private double _lastFuel = -1.0;
        private DateTime _pitStationarySinceUtc = DateTime.MinValue;
        private bool _wasRefueling = false;

        public TelemetrySnapshot Build(PluginManager pluginManager, ref GameData data,
            bool preferRawTelemetry, bool boardSupportsDynamicMap, CompiledTrackMap activeMap)
        {
            return Build(pluginManager, ref data, preferRawTelemetry, boardSupportsDynamicMap, activeMap, 20);
        }

        public TelemetrySnapshot Build(PluginManager pluginManager, ref GameData data,
            bool preferRawTelemetry, bool boardSupportsDynamicMap, CompiledTrackMap activeMap, int maxCars)
        {
            if (maxCars < 1) maxCars = 8;
            if (maxCars > 20) maxCars = 20;
            TelemetrySnapshot snap = new TelemetrySnapshot();

            if (!data.GameRunning || data.NewData == null)
            {
                snap.Active = false;
                snap.GameName = data.GameName ?? "";
                snap.Packet = WaitPacket;
                return snap;
            }

            StatusDataBase nd = data.NewData;
            string gameName = data.GameName ?? "";
            bool isIRacing = string.Equals(gameName, "IRacing", StringComparison.OrdinalIgnoreCase);

            if (data.SessionId != Guid.Empty && data.SessionId != _lastSessionId)
            {
                _lastSessionId = data.SessionId;
                _sessionStartUtc = DateTime.UtcNow;
                _lastFuel = -1.0;
                _pitStationarySinceUtc = DateTime.MinValue;
                _wasRefueling = false;
            }

            string trackDisplay = BuildTrackDisplayName(nd);
            string trackConfig = SanitizeLabel(nd.TrackConfig, 30, "");
            if (string.IsNullOrEmpty(trackDisplay))
            {
                snap.Active = false;
                snap.GameName = gameName;
                snap.Packet = WaitPacket;
                return snap;
            }

            bool isSpaGp = TrackMapService.IsSpaGrandPrix(nd.TrackId, nd.TrackName, nd.TrackConfig);
            int numericTrackId = isSpaGp
                ? 523
                : TrackMapService.ComputeTrackId(gameName, nd.TrackId, nd.TrackConfig, trackDisplay);

            if (isIRacing)
            {
                var sdkId=pluginManager==null ? null : TryGetRawDouble(pluginManager,"DataCorePlugin.GameRawData.SessionData.WeekendInfo.TrackID");
                int rawId=sdkId.HasValue && sdkId.Value>0 && sdkId.Value<int.MaxValue ? (int)sdkId.Value : 0;
                int explicitId;
                if (int.TryParse(nd.TrackId,out explicitId) && explicitId>0) rawId=explicitId;
                var layout=CircuitLibrary.Match(gameName,nd,rawId);
                snap.IRacingTrackId=layout!=null ? layout.Id : rawId;
                if (snap.IRacingTrackId>0)
                {
                    numericTrackId=snap.IRacingTrackId;
                    isSpaGp=numericTrackId==523;
                }
            }

            // If connected board is legacy 1.5.2 (no MAP1 support) and we're at Spa GP,
            // emit "523" so the built-in Spa map is displayed. Otherwise emit "<id>:<name>".
            string trackField;
            if (isSpaGp && !boardSupportsDynamicMap)
            {
                trackField = "523";
            }
            else
            {
                trackField = numericTrackId.ToString(CultureInfo.InvariantCulture) + ":" + SanitizeLabel(trackDisplay, 63, "Circuit");
            }

            double elapsed = nd.GuessedElaspedGameTime.TotalSeconds;
            if (!IsFinite(elapsed) || elapsed <= 0.0 || elapsed > 1e8)
            {
                elapsed = Math.Max(0.0, (DateTime.UtcNow - _sessionStartUtc).TotalSeconds);
            }
            if (elapsed > 1e8) elapsed = 1e8;

            bool isReplay = data.GameReplay || nd.IsGameReplay;
            bool isRace = IsRaceSession(nd.SessionTypeName);

            int playerId;
            List<CarSnapshot> cars = BuildCarRows(nd, isRace, maxCars, out playerId);

            bool inMenuOrSpectating = data.GameInMenu || nd.Spectating;
            int? pitState = DeterminePitState(pluginManager, gameName, isIRacing, nd, preferRawTelemetry, inMenuOrSpectating);
            bool vehicleActive = playerId >= 0 && (!inMenuOrSpectating || (pitState.HasValue && pitState.Value >= 1));

            snap.Active = true;
            snap.IsReplay = isReplay;
            snap.GameName = gameName;
            snap.TrackDisplayName = trackDisplay;
            snap.TrackConfig = trackConfig;
            snap.TrackField = trackField;
            snap.NumericTrackId = numericTrackId;
            snap.IsSpaGp = isSpaGp;
            snap.ElapsedSeconds = elapsed;
            snap.PlayerId = playerId;
            snap.Cars = cars;

            if (vehicleActive)
            {
                PopulateVehicleAndWheel(pluginManager, gameName, isIRacing, nd, preferRawTelemetry, pitState, snap);
                PopulateDrive(pluginManager, isIRacing, preferRawTelemetry, nd, snap);
            }

            snap.Packet = FormatPacket(snap);
            return snap;
        }

        private void PopulateVehicleAndWheel(PluginManager pm, string gameName, bool isIRacing,
            StatusDataBase nd, bool preferRaw, int? pitState, TelemetrySnapshot snap)
        {
            // --- Fuel (Liters) ---
            double fuelL = ConvertFuelToLiters(nd.Fuel, nd.FuelUnit);
            bool hasFuelChannel = nd.MaxFuel > 0.0 || fuelL > 0.0;
            snap.FuelLiters = hasFuelChannel ? ClampNullable(fuelL, 0.0, 2000.0) : null;

            // --- Water & Oil Temperature (°C) ---
            bool engineActive = nd.Rpms > 100.0 || nd.SpeedKmh > 1.0 || nd.EngineStarted > 0;
            double waterC = ConvertTempToCelsius(nd.WaterTemperature, nd.TemperatureUnit);
            if (Math.Abs(waterC) < 1e-6)
            {
                double? rawWater = TryGetGameWaterTemp(pm, gameName, preferRaw);
                if (rawWater.HasValue) waterC = rawWater.Value;
            }
            snap.WaterTempC = (Math.Abs(waterC) < 1e-6 && engineActive) ? null : ClampNullable(waterC, -100.0, 350.0);

            double oilC = ConvertTempToCelsius(nd.OilTemperature, nd.TemperatureUnit);
            if (Math.Abs(oilC) < 1e-6)
            {
                double? rawOil = TryGetGameOilTemp(pm, gameName, preferRaw);
                if (rawOil.HasValue) oilC = rawOil.Value;
            }
            snap.OilTempC = (Math.Abs(oilC) < 1e-6 && engineActive) ? null : ClampNullable(oilC, -100.0, 350.0);

            snap.PitState = pitState;

            // --- Four Tires (LF, RF, LR, RR) ---
            double[] simHubPress = new double[]
            {
                nd.TyrePressureFrontLeft, nd.TyrePressureFrontRight,
                nd.TyrePressureRearLeft, nd.TyrePressureRearRight
            };
            double[] simHubTempMid = new double[]
            {
                nd.TyreTemperatureFrontLeftMiddle, nd.TyreTemperatureFrontRightMiddle,
                nd.TyreTemperatureRearLeftMiddle, nd.TyreTemperatureRearRightMiddle
            };
            double[] simHubTempAvg = new double[]
            {
                nd.TyreTemperatureFrontLeft, nd.TyreTemperatureFrontRight,
                nd.TyreTemperatureRearLeft, nd.TyreTemperatureRearRight
            };
            double[] simHubWear = new double[]
            {
                nd.TyreWearFrontLeft, nd.TyreWearFrontRight,
                nd.TyreWearRearLeft, nd.TyreWearRearRight
            };

            bool allWearZero = simHubWear[0] <= 0.0 && simHubWear[1] <= 0.0 &&
                               simHubWear[2] <= 0.0 && simHubWear[3] <= 0.0;
            bool likelyUnsupportedWear = allWearZero && nd.CompletedLaps <= 0 && nd.StintOdo < 500.0;

            for (int i = 0; i < 4; i++)
            {
                // Pressure (kPa)
                double? pressKpa = null;
                if (isIRacing && preferRaw && pm != null)
                {
                    // iRacing live operating pressure only (never substitute cold garage pressure)
                    double? rawP = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Telemetry." + IRacingWheels[i] + "pressure");
                    if (rawP.HasValue && rawP.Value > 0.0)
                        pressKpa = ClampNullable(rawP.Value, 0.0, 2000.0);
                }
                else
                {
                    if (IsFinite(simHubPress[i]) && simHubPress[i] > 0.0)
                    {
                        double kpa = ConvertPressureToKpa(simHubPress[i], nd.TyrePressureUnit);
                        pressKpa = ClampNullable(kpa, 0.0, 2000.0);
                    }
                }
                snap.TirePressureKpa[i] = pressKpa;

                // Carcass / Core / Middle Temp (°C)
                double? tempC = null;
                if (isIRacing && preferRaw && pm != null)
                {
                    double? rawT = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Telemetry." + IRacingWheels[i] + "tempCM");
                    if (rawT.HasValue)
                        tempC = ClampNullable(rawT.Value, -100.0, 350.0);
                }
                if (!tempC.HasValue)
                {
                    double rawSimT = (IsFinite(simHubTempMid[i]) && Math.Abs(simHubTempMid[i]) > 1e-6)
                        ? simHubTempMid[i] : simHubTempAvg[i];
                    if (IsFinite(rawSimT) && Math.Abs(rawSimT) > 1e-6)
                    {
                        tempC = ClampNullable(ConvertTempToCelsius(rawSimT, nd.TemperatureUnit), -100.0, 350.0);
                    }
                }
                snap.TireTempC[i] = tempC;

                // Minimum Remaining Tread (%)
                double? wearPct = null;
                if (isIRacing && preferRaw && pm != null)
                {
                    string w = IRacingWheels[i];
                    double? wL = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Telemetry." + w + "wearL");
                    double? wM = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Telemetry." + w + "wearM");
                    double? wR = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Telemetry." + w + "wearR");
                    if (wL.HasValue && wM.HasValue && wR.HasValue &&
                        wL.Value >= 0.0 && wL.Value <= 1.0 &&
                        wM.Value >= 0.0 && wM.Value <= 1.0 &&
                        wR.Value >= 0.0 && wR.Value <= 1.0)
                    {
                        wearPct = ClampNullable(100.0 * Math.Min(wL.Value, Math.Min(wM.Value, wR.Value)), 0.0, 100.0);
                    }
                }
                if (!wearPct.HasValue && !likelyUnsupportedWear && IsFinite(simHubWear[i]) && simHubWear[i] >= 0.0)
                {
                    wearPct = ClampNullable(simHubWear[i], 0.0, 100.0);
                }
                snap.TireWearPct[i] = wearPct;
            }

            // --- Wheel Block (12 fields) ---
            snap.SpeedKmh = ClampNullable(nd.SpeedKmh, 0.0, 1200.0);
            snap.Gear = ParseGear(nd.Gear);
            snap.Rpm = ClampNullable(nd.Rpms, 0.0, 40000.0);

            double? shiftRpm, blinkRpm;
            ResolveShiftAndBlinkRpm(pm, gameName, isIRacing, nd, preferRaw, out shiftRpm, out blinkRpm);
            snap.ShiftRpm = shiftRpm;
            snap.BlinkRpm = blinkRpm;

            double curLap = nd.CurrentLapTime.TotalSeconds;
            snap.CurrentLapSeconds = (IsFinite(curLap) && curLap >= 0.0 && curLap < 86400.0) ? (double?)curLap : null;

            double lastLap = nd.LastLapTime.TotalSeconds;
            snap.LastLapSeconds = (IsFinite(lastLap) && lastLap > 0.0 && lastLap < 86400.0) ? (double?)lastLap : null;

            double bestLap = nd.BestLapTime.TotalSeconds;
            snap.BestLapSeconds = (IsFinite(bestLap) && bestLap > 0.0 && bestLap < 86400.0) ? (double?)bestLap : null;

            // TC & ABS (game-aware so unequipped cars cleanly show '--' instead of false 0)
            int? tc, abs;
            ResolveTcAndAbs(pm, gameName, isIRacing, nd, preferRaw, out tc, out abs);
            snap.TcLevel = tc;
            snap.AbsLevel = abs;

            // Battery SOC / ERS / Virtual Energy (%)
            snap.BatteryPct = ResolveBatterySoc(pm, gameName, isIRacing, nd, preferRaw);

            // Low-voltage electrical system (V)
            snap.VoltageV = ResolveSystemVoltage(pm, gameName, isIRacing, preferRaw);
        }

        private int? DeterminePitState(PluginManager pm, string gameName, bool isIRacing,
            StatusDataBase nd, bool preferRaw, bool inMenuOrSpectating)
        {
            if (isIRacing && preferRaw && pm != null)
            {
                bool? pitActive = TryGetRawBool(pm, "DataCorePlugin.GameRawData.Telemetry.PitstopActive");
                if (pitActive.HasValue && pitActive.Value) return 3;
                bool? inStall = TryGetRawBool(pm, "DataCorePlugin.GameRawData.Telemetry.PlayerCarInPitStall");
                if (inStall.HasValue && inStall.Value) return 2;
                bool? onRoad = TryGetRawBool(pm, "DataCorePlugin.GameRawData.Telemetry.OnPitRoad");
                if (onRoad.HasValue && onRoad.Value) return 1;
                bool? onTrack = TryGetRawBool(pm, "DataCorePlugin.GameRawData.Telemetry.IsOnTrack");
                if (onTrack.HasValue && onTrack.Value && (!onRoad.HasValue || !onRoad.Value)) return 0;
            }

            // Assetto Corsa EVO (verified ACSharedMemory.ACEVO.Reader.ACEVORawData.Graphics)
            if (preferRaw && pm != null && string.Equals(gameName, "AssettoCorsaEVO", StringComparison.OrdinalIgnoreCase))
            {
                bool? inBox = TryGetRawBool(pm, "DataCorePlugin.GameRawData.Graphics.is_in_pit_box");
                bool? inLane = TryGetRawBool(pm, "DataCorePlugin.GameRawData.Graphics.is_in_pit_lane");
                if (inBox.HasValue && inBox.Value)
                    return nd.SpeedKmh < 1.5 ? 2 : 2;
                if (inLane.HasValue && inLane.Value)
                    return 1;
            }

            // rFactor 2 / LMU exact mPitState (verified RfactorReader.RF2.LMUWrapV2.CurrentPlayer.mPitState)
            // 0=none, 1=request, 2=entering, 3=stopped/service, 4=exiting
            if (preferRaw && pm != null &&
                (string.Equals(gameName, "LMU", StringComparison.OrdinalIgnoreCase) ||
                 string.Equals(gameName, "RFactor2", StringComparison.OrdinalIgnoreCase)))
            {
                double? mPit = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.CurrentPlayer.mPitState");
                if (mPit.HasValue)
                {
                    int ps = (int)Math.Round(mPit.Value);
                    if (ps == 3) return 3;
                    if (ps == 2 || ps == 4) return 1;
                }
            }

            // AMS2 / PCars2 mPitMode (verified PCarsSharedMemory.AMS2.Models.AMS2APIStruct.mPitMode)
            // 0=none, 1=entering, 2=in pit, 3=exiting, 4=garage
            if (preferRaw && pm != null &&
                (string.Equals(gameName, "Automobilista2", StringComparison.OrdinalIgnoreCase) ||
                 string.Equals(gameName, "PCars2", StringComparison.OrdinalIgnoreCase)))
            {
                double? pMode = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.mPitMode");
                if (pMode.HasValue)
                {
                    int pmVal = (int)Math.Round(pMode.Value);
                    if (pmVal == 2) return nd.SpeedKmh < 1.0 ? 3 : 2;
                    if (pmVal == 1 || pmVal == 3) return 1;
                }
            }

            // RRRE PitState (verified R3E.Data.Shared: 0=none, 1=entered, 2=stopped, 3=exiting; PitAction > 0 = servicing)
            if (preferRaw && pm != null && string.Equals(gameName, "RRRE", StringComparison.OrdinalIgnoreCase))
            {
                double? pitAct = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.PitAction");
                if (pitAct.HasValue && pitAct.Value > 0.5) return 3;
                double? rrPit = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.PitState");
                if (rrPit.HasValue)
                {
                    int rp = (int)Math.Round(rrPit.Value);
                    if (rp == 2) return 2;
                    if (rp == 1 || rp == 3) return 1;
                }
            }

            // Generic multi-game pit state heuristic using SimHub StatusDataBase
            bool inPit = nd.IsInPit > 0;
            bool inPitLane = nd.IsInPitLane > 0;
            bool stopped = nd.SpeedKmh < 1.5;

            double fuelL = ConvertFuelToLiters(nd.Fuel, nd.FuelUnit);
            bool refuelingNow = _lastFuel >= 0.0 && (fuelL - _lastFuel) > 0.03;
            _lastFuel = fuelL;

            if (inPit && stopped)
            {
                if (_pitStationarySinceUtc == DateTime.MinValue)
                    _pitStationarySinceUtc = DateTime.UtcNow;
                if (refuelingNow) _wasRefueling = true;
                if (_wasRefueling || (DateTime.UtcNow - _pitStationarySinceUtc).TotalSeconds >= 1.5)
                    return 3; // In service
                return 2; // Pit box
            }
            else
            {
                _pitStationarySinceUtc = DateTime.MinValue;
                _wasRefueling = false;
            }

            if (inPit) return 2;
            if (inPitLane) return 1;
            if (!inMenuOrSpectating) return 0;
            return null;
        }

        private static void ResolveTcAndAbs(PluginManager pm, string gameName, bool isIRacing,
            StatusDataBase nd, bool preferRaw, out int? tc, out int? abs)
        {
            tc = null;
            abs = null;

            if (preferRaw && pm != null)
            {
                if (isIRacing)
                {
                    // iRacing: only report TC/ABS when the car actually publishes dcTractionControl / dcABS
                    double? rawTc = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Telemetry.dcTractionControl");
                    if (rawTc.HasValue && rawTc.Value >= 0.0 && rawTc.Value <= 99.0) tc = (int)Math.Round(rawTc.Value);
                    double? rawAbs = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Telemetry.dcABS");
                    if (rawAbs.HasValue && rawAbs.Value >= 0.0 && rawAbs.Value <= 99.0) abs = (int)Math.Round(rawAbs.Value);
                    return;
                }

                if (string.Equals(gameName, "AssettoCorsaCompetizione", StringComparison.OrdinalIgnoreCase))
                {
                    double? gTc = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Graphics.TC");
                    double? gAbs = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Graphics.ABS");
                    if (gTc.HasValue && gTc.Value >= 0.0 && gTc.Value <= 99.0) tc = (int)Math.Round(gTc.Value);
                    if (gAbs.HasValue && gAbs.Value >= 0.0 && gAbs.Value <= 99.0) abs = (int)Math.Round(gAbs.Value);
                }
                else if (string.Equals(gameName, "LMU", StringComparison.OrdinalIgnoreCase))
                {
                    // Verified RfactorReader.LMU.TelemInfoV01: mTC/mTCMax, mABS/mABSMax
                    double? tcMax = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.PlayerNativeTelemetry.mTCMax");
                    double? rawTc = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.PlayerNativeTelemetry.mTC");
                    if (rawTc.HasValue && rawTc.Value >= 0.0 && rawTc.Value <= 99.0 && (!tcMax.HasValue || tcMax.Value > 0.0))
                        tc = (int)Math.Round(rawTc.Value);
                    double? absMax = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.PlayerNativeTelemetry.mABSMax");
                    double? rawAbs = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.PlayerNativeTelemetry.mABS");
                    if (rawAbs.HasValue && rawAbs.Value >= 0.0 && rawAbs.Value <= 99.0 && (!absMax.HasValue || absMax.Value > 0.0))
                        abs = (int)Math.Round(rawAbs.Value);
                }
                else if (string.Equals(gameName, "RRRE", StringComparison.OrdinalIgnoreCase))
                {
                    // Verified R3E.Data.Shared: TractionControlSetting / AbsSetting (-1 = not available)
                    double? rTc = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.TractionControlSetting");
                    double? rAbs = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.AbsSetting");
                    if (rTc.HasValue && rTc.Value >= 0.0 && rTc.Value <= 99.0) tc = (int)Math.Round(rTc.Value);
                    if (rAbs.HasValue && rAbs.Value >= 0.0 && rAbs.Value <= 99.0) abs = (int)Math.Round(rAbs.Value);
                    if (rTc.HasValue && rTc.Value < 0.0 && rAbs.HasValue && rAbs.Value < 0.0) return;
                }
            }

            if (!tc.HasValue && nd.TCLevel >= 0 && nd.TCLevel <= 99) tc = nd.TCLevel;
            if (!abs.HasValue && nd.ABSLevel >= 0 && nd.ABSLevel <= 99) abs = nd.ABSLevel;
        }

        private static void ResolveShiftAndBlinkRpm(PluginManager pm, string gameName, bool isIRacing,
            StatusDataBase nd, bool preferRaw, out double? shiftRpm, out double? blinkRpm)
        {
            shiftRpm = null;
            blinkRpm = null;

            if (preferRaw && pm != null)
            {
                if (isIRacing)
                {
                    double? rawShift = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.SessionData.DriverInfo.DriverCarSLShiftRPM");
                    double? rawBlink = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.SessionData.DriverInfo.DriverCarSLBlinkRPM");
                    if (rawShift.HasValue && rawShift.Value > 500.0 && rawShift.Value < 40000.0) shiftRpm = rawShift.Value;
                    if (rawBlink.HasValue && rawBlink.Value > 500.0 && rawBlink.Value < 40000.0) blinkRpm = rawBlink.Value;
                }
                else if (string.Equals(gameName, "GranTurismo7", StringComparison.OrdinalIgnoreCase) ||
                         string.Equals(gameName, "GranTurismoSport", StringComparison.OrdinalIgnoreCase))
                {
                    // Verified GTReader.GT7LatestPacket: MinAlertRPM / MaxAlertRPM
                    double? minAlert = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.MinAlertRPM");
                    double? maxAlert = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.MaxAlertRPM");
                    if (minAlert.HasValue && minAlert.Value > 500.0 && minAlert.Value < 40000.0) shiftRpm = minAlert.Value;
                    if (maxAlert.HasValue && maxAlert.Value > 500.0 && maxAlert.Value < 40000.0) blinkRpm = maxAlert.Value;
                }
            }

            double maxRpm = (IsFinite(nd.MaxRpm) && nd.MaxRpm > 500.0 && nd.MaxRpm < 40000.0) ? nd.MaxRpm : 0.0;
            double upperGuard = maxRpm > 0.0 ? Math.Max(maxRpm * 1.15, 19500.0) : 19500.0;

            if (!blinkRpm.HasValue)
            {
                double[] candidates = new double[]
                {
                    nd.CarSettings_CurrentGearRedLineRPM,
                    nd.CarSettings_RedLineRPM,
                    nd.Redline,
                    nd.MaxRpm
                };
                for (int i = 0; i < candidates.Length; i++)
                {
                    double c = candidates[i];
                    if (IsFinite(c) && c > 500.0 && c < upperGuard)
                    {
                        blinkRpm = c;
                        break;
                    }
                }
            }

            if (!shiftRpm.HasValue)
            {
                double sl1 = nd.CarSettings_RPMShiftLight1;
                if (IsFinite(sl1))
                {
                    if (sl1 > 500.0 && sl1 < upperGuard)
                        shiftRpm = sl1;
                    else if (sl1 > 0.5 && sl1 <= 1.0 && blinkRpm.HasValue)
                        shiftRpm = blinkRpm.Value * sl1;
                    else if (sl1 > 50.0 && sl1 <= 100.0 && blinkRpm.HasValue)
                        shiftRpm = blinkRpm.Value * (sl1 / 100.0);
                }
            }

            if (!shiftRpm.HasValue && blinkRpm.HasValue)
            {
                shiftRpm = blinkRpm.Value * 0.94;
            }
        }

        private static double? ResolveBatterySoc(PluginManager pm, string gameName, bool isIRacing,
            StatusDataBase nd, bool preferRaw)
        {
            if (preferRaw && pm != null)
            {
                if (isIRacing)
                {
                    double? ers = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Telemetry.EnergyERSBatteryPct");
                    if (ers.HasValue && ers.Value >= 0.0)
                    {
                        double pct = ers.Value <= 1.0 ? ers.Value * 100.0 : ers.Value;
                        return ClampNullable(pct, 0.0, 100.0);
                    }
                }
                else if (string.Equals(gameName, "AssettoCorsaEVO", StringComparison.OrdinalIgnoreCase))
                {
                    // Verified ACSharedMemory.ACEVO.Reader.ACEVORawData: Graphics.kers_charge_perc / Physics.kersCharge
                    bool? hasKers = TryGetRawBool(pm, "DataCorePlugin.GameRawData.Graphics.has_kers");
                    double? kPerc = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Graphics.kers_charge_perc");
                    if (kPerc.HasValue && (kPerc.Value > 0.0 || (hasKers.HasValue && hasKers.Value)))
                        return ClampNullable(kPerc.Value <= 1.0 ? kPerc.Value * 100.0 : kPerc.Value, 0.0, 100.0);
                    double? pKers = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Physics.kersCharge");
                    if (pKers.HasValue && pKers.Value > 0.0)
                        return ClampNullable(pKers.Value <= 1.0 ? pKers.Value * 100.0 : pKers.Value, 0.0, 100.0);
                }
                else if (string.Equals(gameName, "LMU", StringComparison.OrdinalIgnoreCase) ||
                         string.Equals(gameName, "RFactor2", StringComparison.OrdinalIgnoreCase))
                {
                    // Verified RfactorReader.RF2.LMUWrapV2: CurrentPlayerTelemetry.mBatteryChargeFraction & PlayerNativeTelemetry.mVirtualEnergy
                    double? bat = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.CurrentPlayerTelemetry.mBatteryChargeFraction");
                    if (!bat.HasValue || bat.Value <= 0.0)
                        bat = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.PlayerNativeTelemetry.mBatteryChargeFraction");
                    if (bat.HasValue && bat.Value > 0.0)
                        return ClampNullable(bat.Value <= 1.0 ? bat.Value * 100.0 : bat.Value, 0.0, 100.0);
                }
                else if (string.Equals(gameName, "AssettoCorsa", StringComparison.OrdinalIgnoreCase))
                {
                    // Verified ACSharedMemory.Reader.ACRawData: Physics.KersCharge & StaticInfo.HasERS/HasKERS
                    double? kers = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Physics.KersCharge");
                    if (kers.HasValue && kers.Value > 0.0)
                        return ClampNullable(kers.Value <= 1.0 ? kers.Value * 100.0 : kers.Value, 0.0, 100.0);
                }
                else if (string.Equals(gameName, "RRRE", StringComparison.OrdinalIgnoreCase))
                {
                    // Verified R3E.Data.Shared.BatterySoC (-1 when not equipped)
                    double? soc = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.BatterySoC");
                    if (soc.HasValue && soc.Value >= 0.0)
                        return ClampNullable(soc.Value <= 1.0 ? soc.Value * 100.0 : soc.Value, 0.0, 100.0);
                }
            }

            if (IsFinite(nd.ERSPercent) && (nd.ERSMax > 0.0 || nd.ERSPercent > 0.0))
            {
                double pct = nd.ERSPercent;
                if (pct > 0.0 && pct <= 1.0 && nd.ERSMax > 1.0 && nd.ERSStored > 1.0)
                    pct *= 100.0;
                return ClampNullable(pct, 0.0, 100.0);
            }

            return null;
        }

        private static double? ResolveSystemVoltage(PluginManager pm, string gameName, bool isIRacing, bool preferRaw)
        {
            if (!preferRaw || pm == null) return null;

            if (isIRacing)
            {
                // Verified iRacingSDK.Telemetry.Voltage
                double? v = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Telemetry.Voltage");
                if (v.HasValue && v.Value > 0.0) return ClampNullable(v.Value, 0.0, 100.0);
            }
            else if (string.Equals(gameName, "AssettoCorsaEVO", StringComparison.OrdinalIgnoreCase))
            {
                // Verified ACSharedMemory.ACEVO.Reader.ACEVORawData.Graphics.battery_voltage
                double? v = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Graphics.battery_voltage");
                if (v.HasValue && v.Value > 0.0) return ClampNullable(v.Value, 0.0, 100.0);
            }
            else if (string.Equals(gameName, "ETS2", StringComparison.OrdinalIgnoreCase) ||
                     string.Equals(gameName, "ATS", StringComparison.OrdinalIgnoreCase))
            {
                // Verified SCSSdkClient.Object.SCSTelemetry.TruckValues.CurrentValues.DashboardValues.BatteryVoltage
                double? v = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.TruckValues.CurrentValues.DashboardValues.BatteryVoltage");
                if (v.HasValue && v.Value > 0.0) return ClampNullable(v.Value, 0.0, 100.0);
            }

            return null;
        }

        private static double? TryGetGameWaterTemp(PluginManager pm, string gameName, bool preferRaw)
        {
            if (!preferRaw || pm == null) return null;
            if (string.Equals(gameName, "AssettoCorsaCompetizione", StringComparison.OrdinalIgnoreCase))
            {
                // Verified ACSharedMemory.ACC.Reader.ACCRawData.Physics.waterTemperature
                double? v = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Physics.waterTemperature");
                if (v.HasValue && Math.Abs(v.Value) > 1e-6) return v.Value;
            }
            else if (string.Equals(gameName, "AssettoCorsaEVO", StringComparison.OrdinalIgnoreCase))
            {
                // Verified ACEVORawData.Graphics.water_temperature_c / Physics.waterTemp
                double? v = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Graphics.water_temperature_c");
                if (!v.HasValue || Math.Abs(v.Value) < 1e-6)
                    v = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Physics.waterTemp");
                if (v.HasValue && Math.Abs(v.Value) > 1e-6) return v.Value;
            }
            else if (string.Equals(gameName, "LMU", StringComparison.OrdinalIgnoreCase) ||
                     string.Equals(gameName, "RFactor2", StringComparison.OrdinalIgnoreCase))
            {
                double? v = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.CurrentPlayerTelemetry.mEngineWaterTemp");
                if (v.HasValue && Math.Abs(v.Value) > 1e-6) return v.Value;
            }
            else if (string.Equals(gameName, "Automobilista2", StringComparison.OrdinalIgnoreCase) ||
                     string.Equals(gameName, "PCars2", StringComparison.OrdinalIgnoreCase))
            {
                double? v = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.mWaterTempCelsius");
                if (v.HasValue && Math.Abs(v.Value) > 1e-6) return v.Value;
            }
            else if (string.Equals(gameName, "RRRE", StringComparison.OrdinalIgnoreCase))
            {
                double? v = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.EngineWaterTemp");
                if (v.HasValue && Math.Abs(v.Value) > 1e-6) return v.Value;
            }
            else if (string.Equals(gameName, "IRacing", StringComparison.OrdinalIgnoreCase))
            {
                double? v = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Telemetry.WaterTemp");
                if (v.HasValue && Math.Abs(v.Value) > 1e-6) return v.Value;
            }
            return null;
        }

        private static double? TryGetGameOilTemp(PluginManager pm, string gameName, bool preferRaw)
        {
            if (!preferRaw || pm == null) return null;
            if (string.Equals(gameName, "IRacing", StringComparison.OrdinalIgnoreCase))
            {
                double? v = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Telemetry.OilTemp");
                if (v.HasValue && Math.Abs(v.Value) > 1e-6) return v.Value;
            }
            else if (string.Equals(gameName, "AssettoCorsaEVO", StringComparison.OrdinalIgnoreCase))
            {
                // Verified ACEVORawData.Graphics.oil_temperature_c
                double? v = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.Graphics.oil_temperature_c");
                if (v.HasValue && Math.Abs(v.Value) > 1e-6) return v.Value;
            }
            else if (string.Equals(gameName, "LMU", StringComparison.OrdinalIgnoreCase) ||
                     string.Equals(gameName, "RFactor2", StringComparison.OrdinalIgnoreCase))
            {
                double? v = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.CurrentPlayerTelemetry.mEngineOilTemp");
                if (v.HasValue && Math.Abs(v.Value) > 1e-6) return v.Value;
            }
            else if (string.Equals(gameName, "Automobilista2", StringComparison.OrdinalIgnoreCase) ||
                     string.Equals(gameName, "PCars2", StringComparison.OrdinalIgnoreCase))
            {
                double? v = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.mOilTempCelsius");
                if (v.HasValue && Math.Abs(v.Value) > 1e-6) return v.Value;
            }
            else if (string.Equals(gameName, "RRRE", StringComparison.OrdinalIgnoreCase))
            {
                double? v = TryGetRawDouble(pm, "DataCorePlugin.GameRawData.EngineOilTemp");
                if (v.HasValue && Math.Abs(v.Value) > 1e-6) return v.Value;
            }
            return null;
        }

        // An explicit total permits an unambiguous count of the laps AFTER
        // the current lap. Without it, use a positive counter from the game.
        // SimHub defaults many unsupported integer channels to zero.
        private static double? ResolveLapsLeft(double? lap, double? total, double? remaining)
        {
            if (total.HasValue && total.Value >= 32767) return null;
            if (total.HasValue && total.Value >= 1 && total.Value == Math.Truncate(total.Value)
                && lap.HasValue && lap.Value > 0 && lap.Value <= total.Value)
                return total.Value - lap.Value;
            if (remaining.HasValue && remaining.Value > 0 && remaining.Value < 32767
                && remaining.Value == Math.Truncate(remaining.Value))
                return remaining;
            return null;
        }

        private static void PopulateSession(PluginManager pm, bool isIRacing, bool preferRaw,
            StatusDataBase nd, TelemetrySnapshot s)
        {
            if (nd.CurrentLap>0) s.Lap = ClampNullable(nd.CurrentLap,1,100000);
            double? total=nd.TotalLaps, remaining=nd.RemainingLaps;
            double? seconds=nd.SessionTimeLeft.TotalSeconds>0 ? (double?)nd.SessionTimeLeft.TotalSeconds : null;
            if (isIRacing && preferRaw && pm!=null)
            {
                const string raw="DataCorePlugin.GameRawData.Telemetry.";
                double? rawLap=TryGetRawDouble(pm,raw+"Lap");
                if (rawLap.HasValue && rawLap.Value>=0 && rawLap.Value<=100000 &&
                    rawLap.Value==Math.Truncate(rawLap.Value)) s.Lap=rawLap;
                double? rawTotal=TryGetRawDouble(pm,raw+"SessionLapsTotal");
                if (rawTotal.HasValue && rawTotal.Value>0) total=rawTotal;
                double? rawLeft=TryGetRawDouble(pm,raw+"SessionLapsRemainEx") ??
                                TryGetRawDouble(pm,raw+"SessionLapsRemain");
                if (rawLeft.HasValue && rawLeft.Value>=0) remaining=rawLeft;
                double? duration=TryGetRawDouble(pm,raw+"SessionTimeTotal");
                if (duration>=604800) seconds=null;
                else {
                    double? rawTime=TryGetRawDouble(pm,raw+"SessionTimeRemain");
                    if (rawTime.HasValue && rawTime.Value>=0) seconds=rawTime;
                }
            }
            if (seconds.HasValue) s.TimeLeft=ClampNullable(Math.Ceiling(seconds.Value),0,604799);
            if (IsRaceSession(nd.SessionTypeName) || string.IsNullOrWhiteSpace(nd.SessionTypeName))
                s.LapsLeft=ResolveLapsLeft(s.Lap,total,remaining);
        }

        // Drive channels and race limits share the same wheel and tyre sample.
        // A missing channel is '?' on the wire. Do not substitute a personal
        // lap delta for a race gap, or a cold garage pressure for a hot tyre.
        private static void PopulateDrive(PluginManager pm, bool isIRacing, bool preferRaw,
            StatusDataBase nd, TelemetrySnapshot s)
        {
            s.ThrottlePct = ClampNullable(nd.Throttle,0,100);
            s.BrakePct = ClampNullable(nd.Brake,0,100);
            if (nd.BrakeBias > 0)
                s.BiasPct = ClampNullable(nd.BrakeBias <= 1 ? nd.BrakeBias*100 : nd.BrakeBias,0,100);
            s.AbsActive = ClampNullable(nd.ABSActive,0,1);
            if (nd.DeltaToSessionBest.HasValue && s.BestLapSeconds.HasValue)
                s.DeltaSeconds = ClampNullable(nd.DeltaToSessionBest.Value,-86400,86400);
            if (nd.PitLimiterSpeedMs.HasValue && nd.PitLimiterSpeedMs.Value>0)
                s.PitLimitKmh = ClampNullable(nd.PitLimiterSpeedMs.Value*3.6,1,1200);
            s.Limiter = ClampNullable(nd.PitLimiterOn,0,1);
            PopulateSession(pm,isIRacing,preferRaw,nd,s);

            if (!isIRacing || !preferRaw || pm==null) return;
            const string raw="DataCorePlugin.GameRawData.Telemetry.";
            double? value=TryGetRawDouble(pm,raw+"dcBrakeBias");
            if (value.HasValue) s.BiasPct=ClampNullable(value.Value,0,100) ?? s.BiasPct;
            bool? abs=TryGetRawBool(pm,raw+"BrakeABSactive");
            if (abs.HasValue) s.AbsActive=abs.Value ? 1 : 0;
            bool? ok=TryGetRawBool(pm,raw+"LapDeltaToSessionBestLap_OK");
            if (ok==false) s.DeltaSeconds=null;
            if (ok==true) {
                value=TryGetRawDouble(pm,raw+"LapDeltaToSessionBestLap");
                if (value.HasValue) s.DeltaSeconds=ClampNullable(value.Value,-86400,86400);
            }
            value=TryGetRawDouble(pm,"DataCorePlugin.GameRawData.SessionData.DriverInfo.DriverCarSLFirstRPM");
            if (value.HasValue) s.FirstRpm=ClampNullable(value.Value,1,40000);
            value=TryGetRawDouble(pm,raw+"EngineWarnings");
            if (value.HasValue && value>=0 && value<=uint.MaxValue)
                s.Limiter=(((uint)value.Value & 0x10u)!=0) ? 1 : 0;
            value=TryGetRawDouble(pm,raw+"SessionFlags");
            if (value.HasValue && value>=int.MinValue && value<=uint.MaxValue)
                s.Flags=unchecked((uint)(long)value.Value);
            value=TryGetRawDouble(pm,raw+"ThrottleRaw");
            if (value.HasValue) s.ThrottlePct=ClampNullable(100*value.Value,0,100) ?? s.ThrottlePct;
            value=TryGetRawDouble(pm,raw+"BrakeRaw");
            if (value.HasValue) s.BrakePct=ClampNullable(100*value.Value,0,100) ?? s.BrakePct;
        }

        private static void AppendDrive(StringBuilder sb, TelemetrySnapshot s)
        {
            sb.Append('|'); AppendOpt(sb,s.ThrottlePct,"0");
            sb.Append(','); AppendOpt(sb,s.BrakePct,"0");
            sb.Append(','); AppendOpt(sb,s.BiasPct,"0.0");
            sb.Append(','); AppendOpt(sb,s.AbsActive,"0");
            sb.Append(','); AppendOpt(sb,s.DeltaSeconds,"0.000");
            sb.Append(','); AppendOpt(sb,s.PitLimitKmh,"0");
            sb.Append(','); AppendOpt(sb,s.Limiter,"0");
            sb.Append(','); AppendOpt(sb,s.Flags,"0");
            sb.Append(','); AppendOpt(sb,s.FirstRpm,"0");
            sb.Append(','); AppendOpt(sb,s.Lap,"0");
            sb.Append(','); AppendOpt(sb,s.TimeLeft.HasValue ? Math.Ceiling(s.TimeLeft.Value) : (double?)null,"0");
            if (s.LapsLeft.HasValue) { sb.Append(','); AppendOpt(sb,s.LapsLeft,"0"); }
        }

        private static List<CarSnapshot> SelectCars(List<CarSnapshot> rows, int limit)
        {
            if (rows.Count<=limit) return rows;
            int own=rows.FindIndex(delegate(CarSnapshot car) { return car.IsPlayer; });
            if (limit==1) return rows.GetRange(Math.Max(0,own),1);
            int width=limit-1;
            int start=Math.Min(Math.Max(1,own-width/2),rows.Count-width);
            List<CarSnapshot> selected=new List<CarSnapshot>(limit);
            selected.Add(rows[0]);
            selected.AddRange(rows.GetRange(start,width));
            return selected;
        }

        private static List<CarSnapshot> BuildCarRows(StatusDataBase nd, bool isRace, int maxCars, out int playerId)
        {
            List<CarSnapshot> rows = new List<CarSnapshot>();
            playerId = -1;

            List<Opponent> ops = nd.Opponents;
            if (ops != null && ops.Count > 0)
            {
                int nextId = 0;
                for (int i = 0; i < ops.Count && nextId < 64; i++)
                {
                    Opponent op = ops[i];
                    if (op == null) continue;
                    if (!op.IsConnected && !op.IsPlayer) continue;

                    int pos = op.Position > 0 ? op.Position : op.LivePosition;
                    if (pos < 0 || pos > 64) pos = 0;

                    double progress = -1.0;
                    if (op.TrackPositionPercent.HasValue)
                        progress = TrackMapService.NormalizeProgress(op.TrackPositionPercent.Value);
                    else if (op.TrackPositionPercentRaw.HasValue)
                        progress = TrackMapService.NormalizeProgress(op.TrackPositionPercentRaw.Value);

                    if (op.IsPlayer && progress < 0.0)
                        progress = TrackMapService.PlayerProgress(nd);

                    if (pos == 0 && progress < 0.0 && !op.IsPlayer) continue;

                    int completed = -1;
                    if (op.CurrentLap.HasValue && op.CurrentLap.Value > 0)
                        completed = Math.Max(0, op.CurrentLap.Value - 1);
                    else if (op.IsPlayer && nd.CompletedLaps >= 0)
                        completed = nd.CompletedLaps;
                    else if (op.IsPlayer && nd.CurrentLap > 0)
                        completed = nd.CurrentLap - 1;
                    if (completed > 100000) completed = 100000;

                    double lastS = op.LastLapTime.TotalSeconds;
                    if (op.IsPlayer && (lastS <= 0.0 || lastS >= 86400.0)) lastS = nd.LastLapTime.TotalSeconds;
                    if (!IsFinite(lastS) || lastS <= 0.0 || lastS >= 86400.0) lastS = -1.0;

                    double bestS = op.BestLapTime.TotalSeconds;
                    if (op.IsPlayer && (bestS <= 0.0 || bestS >= 86400.0)) bestS = nd.BestLapTime.TotalSeconds;
                    if (!IsFinite(bestS) || bestS <= 0.0 || bestS >= 86400.0) bestS = -1.0;

                    double gapS = -1.0;
                    if (isRace)
                    {
                        double? rawGap = op.GaptoLeader;
                        if (!rawGap.HasValue || !IsFinite(rawGap.Value) || rawGap.Value < 0.0 || rawGap.Value > 1e7)
                            rawGap=op.GaptoLeaderSimHub;
                        if (rawGap.HasValue && IsFinite(rawGap.Value) && rawGap.Value >= 0.0 && rawGap.Value <= 1e7)
                            gapS = rawGap.Value;
                    }

                    int lapsDown = -1;
                    if (isRace && op.LapsToLeader.HasValue && op.LapsToLeader.Value >= 0 && op.LapsToLeader.Value <= 100000)
                        lapsDown = op.LapsToLeader.Value;

                    int id = nextId++;
                    if (op.IsPlayer) playerId = id;

                    string carNum = SanitizeLabel(op.CarNumber, 7, (pos > 0 ? pos : (id + 1)).ToString(CultureInfo.InvariantCulture));
                    string drv = SanitizeLabel(!string.IsNullOrWhiteSpace(op.ShortName) ? op.ShortName : op.Name, 19,
                        op.IsPlayer ? SanitizeLabel(nd.PlayerName, 19, "Player") : "Driver");

                    rows.Add(new CarSnapshot
                    {
                        Id = id,
                        Position = pos,
                        Number = carNum,
                        Driver = drv,
                        Completed = completed,
                        Progress = progress,
                        LapsDown = lapsDown,
                        GapSeconds = gapS,
                        LastLapSeconds = lastS,
                        BestLapSeconds = bestS,
                        IsPlayer = op.IsPlayer
                    });
                }
            }

            if (rows.Count == 0)
            {
                double progress = TrackMapService.PlayerProgress(nd);
                int pos = nd.Position > 0 ? nd.Position : (nd.PlayerLeaderboardPosition > 0 ? nd.PlayerLeaderboardPosition : 1);
                if (pos > 64) pos = 0;
                int completed = nd.CompletedLaps >= 0 ? nd.CompletedLaps : Math.Max(0, nd.CurrentLap - 1);
                double lastS = (IsFinite(nd.LastLapTime.TotalSeconds) && nd.LastLapTime.TotalSeconds > 0.0 && nd.LastLapTime.TotalSeconds < 86400.0)
                    ? nd.LastLapTime.TotalSeconds : -1.0;
                double bestS = (IsFinite(nd.BestLapTime.TotalSeconds) && nd.BestLapTime.TotalSeconds > 0.0 && nd.BestLapTime.TotalSeconds < 86400.0)
                    ? nd.BestLapTime.TotalSeconds : -1.0;

                playerId = 0;
                rows.Add(new CarSnapshot
                {
                    Id = 0,
                    Position = pos,
                    Number = "1",
                    Driver = SanitizeLabel(nd.PlayerName, 19, "Player"),
                    Completed = Math.Min(100000, Math.Max(-1, completed)),
                    Progress = progress,
                    LapsDown = isRace && pos == 1 ? 0 : -1,
                    GapSeconds = isRace && pos == 1 ? 0.0 : -1.0,
                    LastLapSeconds = lastS,
                    BestLapSeconds = bestS,
                    IsPlayer = true
                });
            }

            // Enforce race_packet.c invariant: duplicate official positions become unclassified (0)
            Dictionary<int, int> posCounts = new Dictionary<int, int>();
            for (int i = 0; i < rows.Count; i++)
            {
                int p = rows[i].Position;
                if (p > 0)
                {
                    int c;
                    posCounts[p] = posCounts.TryGetValue(p, out c) ? (c + 1) : 1;
                }
            }
            for (int i = 0; i < rows.Count; i++)
            {
                int p = rows[i].Position;
                if (p > 0 && posCounts[p] > 1) rows[i].Position = 0;
            }

            rows.Sort(delegate(CarSnapshot a, CarSnapshot b)
            {
                int pa = a.Position > 0 ? a.Position : 1000;
                int pb = b.Position > 0 ? b.Position : 1000;
                int cmp = pa.CompareTo(pb);
                return cmp != 0 ? cmp : a.Id.CompareTo(b.Id);
            });

            List<CarSnapshot> selected = SelectCars(rows,maxCars);

            CarSnapshot leader = (rows.Count > 0 && rows[0].Position == 1) ? rows[0] : null;
            for (int i = 0; i < selected.Count; i++)
            {
                CarSnapshot r = selected[i];
                if (!isRace || leader == null || r.Position == 0)
                {
                    r.LapsDown = -1;
                    r.GapSeconds = -1.0;
                }
                else if (r == leader || r.Position == 1)
                {
                    r.LapsDown = 0;
                    r.GapSeconds = 0.0;
                }
                else
                {
                    if (r.LapsDown < 0 && leader.Completed >= 0 && r.Completed >= 0 &&
                        leader.Progress >= 0.0 && r.Progress >= 0.0)
                    {
                        double dist = (leader.Completed - r.Completed) + (leader.Progress - r.Progress);
                        r.LapsDown = Math.Max(0, (int)Math.Floor(dist));
                    }
                }
            }

            return selected;
        }

        public static string FormatPacket(TelemetrySnapshot s)
        {
            if (!s.Active) return WaitPacket;
            const int maxCars=20;
            StringBuilder sb = new StringBuilder(1800);
            sb.Append((s.IsReplay || s.IsDemo) ? "REPLAY" : "RACE");
            sb.Append(s.LapsLeft.HasValue ? "6|" : "5|");
            sb.Append(s.TrackField);
            sb.Append('|');
            sb.Append(s.ElapsedSeconds.ToString("0.000", CultureInfo.InvariantCulture));
            sb.Append('|');
            sb.Append(s.PlayerId.ToString(CultureInfo.InvariantCulture));
            sb.Append('|');

            // Pit status block (16 CSV values)
            AppendOpt(sb, s.FuelLiters, "0.00"); sb.Append(',');
            AppendOpt(sb, s.WaterTempC, "0.0"); sb.Append(',');
            AppendOpt(sb, s.OilTempC, "0.0"); sb.Append(',');
            sb.Append(s.PitState.HasValue ? s.PitState.Value.ToString(CultureInfo.InvariantCulture) : "?");
            for (int i = 0; i < 4; i++)
            {
                sb.Append(','); AppendOpt(sb, s.TirePressureKpa[i], "0.0");
                sb.Append(','); AppendOpt(sb, s.TireTempC[i], "0.0");
                sb.Append(','); AppendOpt(sb, s.TireWearPct[i], "0.0");
            }

            sb.Append('|');

            // Wheel block (12 CSV values)
            AppendOpt(sb, s.SpeedKmh, "0.0"); sb.Append(',');
            sb.Append(s.Gear.HasValue ? s.Gear.Value.ToString(CultureInfo.InvariantCulture) : "?"); sb.Append(',');
            AppendOpt(sb, s.Rpm, "0"); sb.Append(',');
            AppendOpt(sb, s.ShiftRpm, "0"); sb.Append(',');
            AppendOpt(sb, s.BlinkRpm, "0"); sb.Append(',');
            AppendOpt(sb, s.CurrentLapSeconds, "0.000"); sb.Append(',');
            AppendOpt(sb, s.LastLapSeconds, "0.000"); sb.Append(',');
            AppendOpt(sb, s.BestLapSeconds, "0.000"); sb.Append(',');
            sb.Append(s.TcLevel.HasValue ? s.TcLevel.Value.ToString(CultureInfo.InvariantCulture) : "?"); sb.Append(',');
            sb.Append(s.AbsLevel.HasValue ? s.AbsLevel.Value.ToString(CultureInfo.InvariantCulture) : "?"); sb.Append(',');
            AppendOpt(sb, s.BatteryPct, "0.0"); sb.Append(',');
            AppendOpt(sb, s.VoltageV, "0.00");
            AppendDrive(sb,s);

            for (int i = 0; i < s.Cars.Count && i < maxCars; i++)
            {
                CarSnapshot r = s.Cars[i];
                sb.Append('|');
                sb.Append(r.Id.ToString(CultureInfo.InvariantCulture)); sb.Append(',');
                sb.Append(r.Position.ToString(CultureInfo.InvariantCulture)); sb.Append(',');
                sb.Append(r.Number); sb.Append(',');
                sb.Append(r.Driver); sb.Append(',');
                sb.Append(r.Completed.ToString(CultureInfo.InvariantCulture)); sb.Append(',');
                sb.Append(r.Progress.ToString("0.000000", CultureInfo.InvariantCulture)); sb.Append(',');
                sb.Append(r.LapsDown.ToString(CultureInfo.InvariantCulture)); sb.Append(',');
                sb.Append(r.GapSeconds.ToString("0.000", CultureInfo.InvariantCulture)); sb.Append(',');
                sb.Append(r.LastLapSeconds.ToString("0.000", CultureInfo.InvariantCulture)); sb.Append(',');
                sb.Append(r.BestLapSeconds.ToString("0.000", CultureInfo.InvariantCulture));
            }

            string result = sb.ToString();
            const int maxBytes = 3064;
            if (result.Length > maxBytes) return WaitPacket;
            return result;
        }

        public static string BuildTrackDisplayName(StatusDataBase nd)
        {
            string withCfg = SanitizeLabel(nd.TrackNameWithConfig, 63, "");
            if (!string.IsNullOrEmpty(withCfg)) return withCfg;
            string name = SanitizeLabel(nd.TrackName, 63, "");
            if (string.IsNullOrEmpty(name)) name = SanitizeLabel(nd.TrackId, 63, "");
            if (string.IsNullOrEmpty(name)) name = SanitizeLabel(nd.TrackCode, 63, "");
            string cfg = SanitizeLabel(nd.TrackConfig, 30, "");
            if (!string.IsNullOrEmpty(name) && !string.IsNullOrEmpty(cfg) &&
                !name.EndsWith(cfg, StringComparison.OrdinalIgnoreCase))
            {
                int maxName = Math.Max(10, 60 - cfg.Length);
                if (name.Length > maxName) name = name.Substring(0, maxName).TrimEnd();
                name = name + " - " + cfg;
            }
            return SanitizeLabel(name, 63, "");
        }

        public static string SanitizeLabel(string raw, int maxLen, string fallback)
        {
            if (string.IsNullOrWhiteSpace(raw)) return fallback;
            string norm = raw.Normalize(NormalizationForm.FormKD);
            StringBuilder sb = new StringBuilder(Math.Min(norm.Length, maxLen));
            bool lastSpace = true;
            for (int i = 0; i < norm.Length; i++)
            {
                char c = norm[i];
                if (c >= 32 && c < 127 && c != '|' && c != ',')
                {
                    if (c == ' ')
                    {
                        if (!lastSpace)
                        {
                            sb.Append(' ');
                            lastSpace = true;
                        }
                    }
                    else
                    {
                        sb.Append(c);
                        lastSpace = false;
                    }
                }
                else
                {
                    if (!lastSpace && sb.Length > 0)
                    {
                        sb.Append(' ');
                        lastSpace = true;
                    }
                }
            }
            string clean = sb.ToString().Trim();
            if (clean.Length > maxLen) clean = clean.Substring(0, maxLen).TrimEnd();
            return clean.Length > 0 ? clean : fallback;
        }

        private static bool IsRaceSession(string sessionTypeName)
        {
            if (string.IsNullOrWhiteSpace(sessionTypeName)) return false;
            string s = sessionTypeName.ToLowerInvariant();
            if (s.IndexOf("practice", StringComparison.Ordinal) >= 0 ||
                s.IndexOf("qualif", StringComparison.Ordinal) >= 0 ||
                s.IndexOf("hotlap", StringComparison.Ordinal) >= 0 ||
                s.IndexOf("test", StringComparison.Ordinal) >= 0 ||
                s.IndexOf("warmup", StringComparison.Ordinal) >= 0)
                return false;
            return s.IndexOf("race", StringComparison.Ordinal) >= 0 ||
                   s.IndexOf("sprint", StringComparison.Ordinal) >= 0 ||
                   s.IndexOf("feature", StringComparison.Ordinal) >= 0 ||
                   s.IndexOf("heat", StringComparison.Ordinal) >= 0;
        }

        private static int? ParseGear(string gear)
        {
            if (string.IsNullOrWhiteSpace(gear)) return null;
            string g = gear.Trim().ToUpperInvariant();
            if (g == "R" || g == "-1") return -1;
            if (g == "N" || g == "0") return 0;
            int num;
            if (int.TryParse(g, NumberStyles.Integer, CultureInfo.InvariantCulture, out num))
            {
                if (num >= -1 && num <= 15) return num;
            }
            return null;
        }

        private static double ConvertFuelToLiters(double value, string unit)
        {
            if (!IsFinite(value)) return double.NaN;
            if (!string.IsNullOrEmpty(unit))
            {
                string u = unit.Trim().ToLowerInvariant();
                if (u.IndexOf("imp", StringComparison.Ordinal) >= 0 && u.IndexOf("gal", StringComparison.Ordinal) >= 0)
                    return value * 4.54609;
                if (u.IndexOf("gal", StringComparison.Ordinal) >= 0)
                    return value * 3.785411784;
            }
            return value;
        }

        private static double ConvertTempToCelsius(double value, string unit)
        {
            if (!IsFinite(value)) return double.NaN;
            if (!string.IsNullOrEmpty(unit))
            {
                string u = unit.Trim().ToLowerInvariant();
                if (u == "f" || u == "°f" || u.IndexOf("fahren", StringComparison.Ordinal) >= 0)
                    return (value - 32.0) * 5.0 / 9.0;
            }
            return value;
        }

        private static double ConvertPressureToKpa(double value, string unit)
        {
            if (!IsFinite(value) || value <= 0.0) return double.NaN;
            if (!string.IsNullOrEmpty(unit))
            {
                string u = unit.Trim().ToLowerInvariant();
                if (u.IndexOf("psi", StringComparison.Ordinal) >= 0) return value * 6.89475729;
                if (u.IndexOf("bar", StringComparison.Ordinal) >= 0) return value * 100.0;
                if (u.IndexOf("kpa", StringComparison.Ordinal) >= 0) return value;
            }
            if (value <= 5.5) return value * 100.0;
            if (value <= 65.0) return value * 6.89475729;
            return value;
        }

        private static double? ClampNullable(double v, double min, double max)
        {
            if (!IsFinite(v) || v < min || v > max) return null;
            return v;
        }

        private static void AppendOpt(StringBuilder sb, double? value, string fmt)
        {
            if (!value.HasValue || !IsFinite(value.Value)) sb.Append('?');
            else sb.Append(value.Value.ToString(fmt, CultureInfo.InvariantCulture));
        }

        private static double? TryGetRawDouble(PluginManager pm, string propertyName)
        {
            try
            {
                object obj = pm.GetPropertyValue(propertyName);
                if (obj == null) return null;
                if (obj is double) return (double)obj;
                if (obj is float) return (double)(float)obj;
                if (obj is int) return (double)(int)obj;
                if (obj is long) return (double)(long)obj;
                if (obj is short) return (double)(short)obj;
                if (obj is byte) return (double)(byte)obj;
                if (obj is bool) return ((bool)obj) ? 1.0 : 0.0;
                double parsed;
                if (double.TryParse(Convert.ToString(obj, CultureInfo.InvariantCulture),
                    NumberStyles.Float, CultureInfo.InvariantCulture, out parsed))
                    return parsed;
            }
            catch
            {
            }
            return null;
        }

        private static bool? TryGetRawBool(PluginManager pm, string propertyName)
        {
            try
            {
                object obj = pm.GetPropertyValue(propertyName);
                if (obj == null) return null;
                if (obj is bool) return (bool)obj;
                double? d = TryGetRawDouble(pm, propertyName);
                if (d.HasValue) return Math.Abs(d.Value) > 0.5;
            }
            catch
            {
            }
            return null;
        }

        private static bool IsFinite(double v)
        {
            return !double.IsNaN(v) && !double.IsInfinity(v);
        }
    }
}
