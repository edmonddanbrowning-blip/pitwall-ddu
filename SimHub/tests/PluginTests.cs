using GameReaderCommon;
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Text;
using WaveshareRaceDisplay;

namespace PluginTests
{
    internal sealed class MockStatus : StatusDataBase
    {
        public override object GetRawDataObject() { return null; }
    }

    internal static partial class Program
    {
        private static int _passed = 0;
        private static int _failed = 0;

        private static void Check(bool cond, string msg)
        {
            if (cond) { _passed++; }
            else
            {
                _failed++;
                Console.WriteLine("FAIL: " + msg);
            }
        }

        private static void SetProp(object obj, string name, object val)
        {
            Type t = obj.GetType();
            while (t != null)
            {
                PropertyInfo p = t.GetProperty(name, BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance | BindingFlags.DeclaredOnly);
                if (p != null)
                {
                    MethodInfo setter = p.GetSetMethod(true);
                    if (setter != null)
                    {
                        setter.Invoke(obj, new object[] { val });
                        return;
                    }
                    FieldInfo bf = t.GetField("<" + name + ">k__BackingField", BindingFlags.NonPublic | BindingFlags.Instance);
                    if (bf != null)
                    {
                        bf.SetValue(obj, val);
                        return;
                    }
                }
                FieldInfo f = t.GetField(name, BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance | BindingFlags.DeclaredOnly);
                if (f != null)
                {
                    f.SetValue(obj, val);
                    return;
                }
                t = t.BaseType;
            }
            throw new InvalidOperationException("Cannot set " + name + " on " + obj.GetType().FullName);
        }

        [STAThread]
        private static int Main(string[] args)
        {
            try { return RunTests(args); }
            catch (Exception ex)
            {
                Console.WriteLine("EXCEPTION: " + ex.GetType().FullName + ": " + ex.Message);
                if (ex.InnerException != null) Console.WriteLine("INNER: " + ex.InnerException.GetType().FullName + ": " + ex.InnerException.Message);
                Console.WriteLine(ex.StackTrace);
                return 99;
            }
        }

        private static int RunTests(string[] args)
        {
            string simHubDir = args.Length > 0 ? args[0] : @"C:\Program Files (x86)\SimHub";
            string outFixture = args.Length > 1 ? args[1] : "generated_packets.txt";

            List<string> lines = new List<string>();

            // 1. Test real SimHub .shtl track map files
            string mapDir = Path.Combine(simHubDir, "PluginsData", "IRacing", "MapRecords");
            if (Directory.Exists(mapDir))
            {
                string[] files = Directory.GetFiles(mapDir, "*.shtl");
                Console.WriteLine("Local SimHub tracks available: " + files.Length);
                int rev = 1;
                foreach (string f in files)
                {
                    string baseName = Path.GetFileNameWithoutExtension(f);
                    bool isSpa = TrackMapService.IsSpaGrandPrix(baseName, baseName, "");
                    int tid = isSpa ? 523 : TrackMapService.ComputeTrackId("IRacing", baseName, "", baseName);
                    CompiledTrackMap map = TrackMapService.CompileFromShtlFile(
                        f, tid, baseName, "Test SHTL", isSpa, true, rev++);
                    Check(map != null, "Compiled SHTL: " + baseName);
                    if (map != null)
                    {
                        Check(map.Points.Length == 256, baseName + " has 256 points");
                        Check(map.MapPackets.Length == 4, baseName + " splits into 4 MAP1 chunks");
                        int minX = 1000, maxX = 0, minY = 628, maxY = 0;
                        foreach (TrackPoint pt in map.Points)
                        {
                            Check(pt.X >= 0 && pt.X <= 1000 && pt.Y >= 0 && pt.Y <= 628,
                                baseName + " point in bounds");
                            if (pt.X < minX) minX = pt.X;
                            if (pt.X > maxX) maxX = pt.X;
                            if (pt.Y < minY) minY = pt.Y;
                            if (pt.Y > maxY) maxY = pt.Y;
                        }
                        Check((maxX - minX) >= 300 && (maxY - minY) >= 200,
                            baseName + " fills canvas well: span=(" + (maxX - minX) + "," + (maxY - minY) + ")");
                        foreach (string chunk in map.MapPackets)
                        {
                            Check(chunk.Length < 700, baseName + " chunk length < 700 (" + chunk.Length + ")");
                            lines.Add(chunk);
                        }
                        Console.WriteLine(string.Format(CultureInfo.InvariantCulture,
                            "MAP OK: {0} -> ID={1}, span=({2}..{3}, {4}..{5}), p[0]=({6},{7}), chunks={8}",
                            baseName, map.TrackId, minX, maxX, minY, maxY,
                            map.Points[0].X, map.Points[0].Y, map.MapPackets.Length));
                    }
                }
            }

            // Keep the packet integration test meaningful on an empty installation.
            if (lines.Count == 0)
            {
                foreach (int id in new[] {168, 398, 498, 523})
                {
                    var layout=CircuitLibrary.Find(id);
                    var fallback=layout.Compile(id,layout.Name,true,1);
                    Check(fallback.MapPackets.Length==4, "Fallback fixture " + id);
                    lines.AddRange(fallback.MapPackets);
                }
            }

            // 2. Test multi-game TelemetryMapper scenarios
            TelemetryMapper mapper = new TelemetryMapper();

            // Scenario A: ACC at Monza (PSI tire pressure, 24 cars, player P23 outside top 20, duplicate pos bug, CJK name)
            {
                GameData gd = MakeGameData("AssettoCorsaCompetizione", "monza", "Monza", "GP", "Race", true);
                StatusDataBase nd = gd.NewData;
                SetProp(nd, "TyrePressureUnit", "Psi");
                SetProp(nd, "TemperatureUnit", "C");
                SetProp(nd, "FuelUnit", "Liters");
                SetProp(nd, "Fuel", 48.25); SetProp(nd, "MaxFuel", 120.0);
                SetProp(nd, "WaterTemperature", 88.4); SetProp(nd, "OilTemperature", 102.1);
                SetProp(nd, "TyrePressureFrontLeft", 26.8); SetProp(nd, "TyrePressureFrontRight", 27.1);
                SetProp(nd, "TyrePressureRearLeft", 26.5); SetProp(nd, "TyrePressureRearRight", 26.9);
                SetProp(nd, "TyreTemperatureFrontLeftMiddle", 82.0); SetProp(nd, "TyreTemperatureFrontRightMiddle", 85.0);
                SetProp(nd, "TyreTemperatureRearLeftMiddle", 79.0); SetProp(nd, "TyreTemperatureRearRightMiddle", 81.0);
                SetProp(nd, "TyreWearFrontLeft", 92.5); SetProp(nd, "TyreWearFrontRight", 91.0);
                SetProp(nd, "TyreWearRearLeft", 94.0); SetProp(nd, "TyreWearRearRight", 93.2);
                SetProp(nd, "SpeedKmh", 271.4); SetProp(nd, "Gear", "5"); SetProp(nd, "Rpms", 7350.0);
                SetProp(nd, "MaxRpm", 7750.0);
                SetProp(nd, "Redline", 7600.0);
                SetProp(nd, "CurrentLapTime", TimeSpan.FromSeconds(52.345));
                SetProp(nd, "LastLapTime", TimeSpan.FromSeconds(107.891));
                SetProp(nd, "BestLapTime", TimeSpan.FromSeconds(107.123));
                SetProp(nd, "TCLevel", 3); SetProp(nd, "ABSLevel", 4);
                List<Opponent> ops = new List<Opponent>();
                for (int i = 1; i <= 24; i++)
                {
                    Opponent op = new Opponent();
                    SetProp(op, "IsConnected", true);
                    SetProp(op, "Position", (i == 4) ? 3 : i); // duplicate pos 3 test!
                    SetProp(op, "CarNumber", (i * 3).ToString(CultureInfo.InvariantCulture));
                    SetProp(op, "ShortName", (i == 23) ? "测试车手 Max, |Verstappen|" : ("Driver " + i));
                    SetProp(op, "CurrentLap", (int?)6);
                    SetProp(op, "TrackPositionPercent", (double?)((25 - i) * 0.038));
                    SetProp(op, "GaptoLeader", (double?)((i - 1) * 0.85));
                    SetProp(op, "LapsToLeader", (int?)0);
                    SetProp(op, "LastLapTime", TimeSpan.FromSeconds(108.0 + i * 0.1));
                    SetProp(op, "BestLapTime", TimeSpan.FromSeconds(107.0 + i * 0.1));
                    SetProp(op, "IsPlayer", (i == 23));
                    ops.Add(op);
                }
                SetProp(nd, "Opponents", ops);

                TelemetrySnapshot snap = mapper.Build(null, ref gd, false, true, null, 20);
                Check(snap.Active, "ACC Monza active");
                Check(snap.Cars.Count == 20, "ACC Monza selects 20 cars (got " + snap.Cars.Count + ")");
                bool playerKept = false;
                foreach (CarSnapshot c in snap.Cars) if (c.IsPlayer) playerKept = true;
                Check(playerKept, "ACC Monza keeps P23 player inside 20-car grid");
                Check(snap.TirePressureKpa[0].HasValue && Math.Abs(snap.TirePressureKpa[0].Value - 184.8) < 1.0,
                    "ACC PSI->kPa conversion accurate: " + snap.TirePressureKpa[0]);
                Check(snap.BlinkRpm.HasValue && Math.Abs(snap.BlinkRpm.Value - 7600.0) < 1.0,
                    "ACC uses 7600 redline: " + snap.BlinkRpm);
                Check(snap.Packet.StartsWith("RACE5|"), "ACC emits RACE5");
                lines.Add(snap.Packet);
            }

            // Scenario B: LMU at Le Mans (Bar tire pressure, Fahrenheit temps, Gallons fuel, Hybrid ERS, Pit box)
            {
                GameData gd = MakeGameData("LMU", "lemans", "Circuit de la Sarthe", "24h", "Qualifying", true);
                StatusDataBase nd = gd.NewData;
                SetProp(nd, "TyrePressureUnit", "Bar");
                SetProp(nd, "TemperatureUnit", "F");
                SetProp(nd, "FuelUnit", "US Gallons");
                SetProp(nd, "Fuel", 10.0); SetProp(nd, "MaxFuel", 25.0);
                SetProp(nd, "WaterTemperature", 194.0); // 90 C
                SetProp(nd, "OilTemperature", 212.0);   // 100 C
                SetProp(nd, "IsInPit", 1); SetProp(nd, "IsInPitLane", 1); SetProp(nd, "SpeedKmh", 45.0);
                SetProp(nd, "TyrePressureFrontLeft", 1.85); SetProp(nd, "TyrePressureFrontRight", 1.86);
                SetProp(nd, "TyrePressureRearLeft", 1.80); SetProp(nd, "TyrePressureRearRight", 1.81);
                SetProp(nd, "TyreTemperatureFrontLeftMiddle", 176.0); // 80 C
                SetProp(nd, "TyreTemperatureFrontRightMiddle", 176.0);
                SetProp(nd, "TyreTemperatureRearLeftMiddle", 176.0);
                SetProp(nd, "TyreTemperatureRearRightMiddle", 176.0);
                SetProp(nd, "TyreWearFrontLeft", 88.0); SetProp(nd, "TyreWearFrontRight", 87.0);
                SetProp(nd, "TyreWearRearLeft", 89.0); SetProp(nd, "TyreWearRearRight", 88.5);
                SetProp(nd, "Gear", "1"); SetProp(nd, "Rpms", 3200.0); SetProp(nd, "MaxRpm", 8500.0); SetProp(nd, "Redline", 8200.0);
                SetProp(nd, "ERSMax", 4.0); SetProp(nd, "ERSPercent", 73.5);
                SetProp(nd, "TCLevel", 2); SetProp(nd, "ABSLevel", 0);

                TelemetrySnapshot snap = mapper.Build(null, ref gd, false, true, null);
                Check(snap.FuelLiters.HasValue && Math.Abs(snap.FuelLiters.Value - 37.85) < 0.2,
                    "LMU Gallons->Liters accurate");
                Check(snap.WaterTempC.HasValue && Math.Abs(snap.WaterTempC.Value - 90.0) < 0.2,
                    "LMU F->C accurate");
                Check(snap.TirePressureKpa[0].HasValue && Math.Abs(snap.TirePressureKpa[0].Value - 185.0) < 0.2,
                    "LMU Bar->kPa accurate");
                Check(snap.BatteryPct.HasValue && Math.Abs(snap.BatteryPct.Value - 73.5) < 0.1,
                    "LMU ERS SOC accurate");
                Check(snap.PitState.HasValue && snap.PitState.Value == 2, "LMU Pit box detected");
                Check(snap.Cars.Count == 1 && snap.Cars[0].IsPlayer, "LMU solo player synthesized");
                lines.Add(snap.Packet);
            }

            // Scenario C: iRacing at Spa GP on legacy 1.5.2 board (emits 523) AND dynamic 1.6.0 board (emits 523:Spa...)
            {
                GameData gd = MakeGameData("IRacing", "spa 2024 up", "Circuit de Spa-Francorchamps", "Grand Prix", "Race", true);
                SetProp(gd.NewData, "SpeedKmh", 212.0);
                SetProp(gd.NewData, "Gear", "4");
                SetProp(gd.NewData, "Rpms", 6800.0);
                SetProp(gd.NewData, "Redline", 7100.0);
                TelemetrySnapshot legacySnap = mapper.Build(null, ref gd, false, false, null);
                TelemetrySnapshot dynamicSnap = mapper.Build(null, ref gd, false, true, null);
                Check(legacySnap.TrackField == "523", "Spa legacy board emits 523: " + legacySnap.TrackField);
                Check(dynamicSnap.TrackField.StartsWith("523:"), "Spa dynamic board emits 523:<name>: " + dynamicSnap.TrackField);
                lines.Add(legacySnap.Packet);
                lines.Add(dynamicSnap.Packet);
            }

            // Scenario D: AC / AC EVO / RRRE / AMS2 / F12024 / GT7 / EA WRC / rF2 sweep
            string[] extraGames = new string[]
            {
                "AssettoCorsa", "AssettoCorsaEVO", "RRRE", "Automobilista2", "F12024", "GranTurismo7", "EAWRC23", "RFactor2"
            };
            foreach (string g in extraGames)
            {
                GameData gd = MakeGameData(g, "suzuka", "Suzuka Circuit", "GP", "Race", true);
                SetProp(gd.NewData, "SpeedKmh", 185.5);
                SetProp(gd.NewData, "Gear", "R");
                SetProp(gd.NewData, "Rpms", 5500.0);
                SetProp(gd.NewData, "MaxRpm", 8000.0);
                SetProp(gd.NewData, "TrackPositionPercent", 0.42);
                TelemetrySnapshot snap = mapper.Build(null, ref gd, false, true, null);
                Check(snap.Active && snap.Gear == -1 && snap.Packet.StartsWith("RACE5|"), g + " RACE5 valid");
                lines.Add(snap.Packet);
            }

            // Scenario E: Replay mode
            {
                GameData gd = MakeGameData("IRacing", "nurburgring combined", "Nurburgring Combined", "", "Practice", true);
                SetProp(gd, "GameReplay", true);
                SetProp(gd.NewData, "SpeedKmh", 150.0);
                SetProp(gd.NewData, "Gear", "N");
                SetProp(gd.NewData, "Rpms", 2400.0);
                SetProp(gd.NewData, "Redline", 7200.0);
                TelemetrySnapshot snap = mapper.Build(null, ref gd, false, true, null);
                Check(snap.Packet.StartsWith("REPLAY5|"), "Replay emits REPLAY5");
                lines.Add(snap.Packet);
            }

            // Lap-limited, timed, unlimited and practice sessions, with one
            // mapper instance to catch stale limits carried across sessions.
            var cases=new[] {
                new[]{5,12,8,900,7}, new[]{12,12,1,0,0},
                new[]{9,0,3,0,3}, new[]{3,0,0,786,-1},
                new[]{3,32767,32766,3601,-1}, new[]{0,0,0,0,-1},
                new[]{6,0,32767,604800,-1}, new[]{2,32766,0,59,32764},
                new[]{5,12,7,1200,-1} // Practice
            };
            for (int c=0;c<cases.Length;c++){
                int[] values=cases[c];
                GameData gd=MakeGameData("IRacing","limits","Session","Limits",c==cases.Length-1?"Practice":"Race",true);
                SetProp(gd,"GameReplay",c==1);
                StatusDataBase nd=gd.NewData;
                SetProp(nd,"SpeedKmh",164.5);
                SetProp(nd,"Gear","3");
                SetProp(nd,"Rpms",6450.0);
                SetProp(nd,"Redline",7500.0);
                SetProp(nd,"CurrentLap",values[0]);
                SetProp(nd,"CompletedLaps",Math.Max(0,values[0]-1));
                SetProp(nd,"TotalLaps",values[1]);
                SetProp(nd,"RemainingLaps",values[2]);
                SetProp(nd,"SessionTimeLeft",TimeSpan.FromSeconds(values[3]));
                var snap=mapper.Build(null,ref gd,false,true,null,20);
                string key=c==1?"REPLAY":"RACE";
                bool count=values[4]>=0;
                Check(snap.Packet.StartsWith(key+(count?"6|":"5|")),"Session wire "+c);
                Check(count ? snap.LapsLeft==values[4] : !snap.LapsLeft.HasValue,"Remaining laps "+c);
                Check(values[3]>0 && values[3]<604800 ? snap.TimeLeft==values[3] : !snap.TimeLeft.HasValue,"Remaining time "+c);
                Check(!snap.Lap.HasValue || snap.Lap==values[0],"Current lap "+c);
                string v6=TelemetryMapper.ForBoard(snap.Packet,TelemetryMapper.Firmware,true);
                string v5=TelemetryMapper.ForBoard(snap.Packet,"1.8.0-drive20",true);
                string v4=TelemetryMapper.ForBoard(snap.Packet,"1.7.0-grid20",true);
                Check(v6==snap.Packet,"Current firmware unchanged "+c);
                Check(v5.StartsWith(key+"5|") && v5.Split('|')[6].Split(',').Length==11,"Legacy v5 "+c);
                Check(v4.StartsWith(key+"4|") && v4.Split('|')[6]==v5.Split('|')[7],"Legacy v4 "+c);
                Check(v5.Split('|')[7]==snap.Packet.Split('|')[7],"Player kept "+c);
                lines.Add(snap.Packet);
            }

            // A shuffled 64-car race exercises selection around every possible
            // position and both eight- and twenty-car wire formats.
            for (int rank=1;rank<=64;rank++)
            {
                GameData gd=MakeGameData("IRacing","test","Test","GP","Race",true);
                StatusDataBase nd=gd.NewData;
                SetProp(nd,"SpeedKmh",180.0);
                SetProp(nd,"Gear","4");
                SetProp(nd,"Rpms",6432.0);
                SetProp(nd,"Redline",7300.0);
                SetProp(nd,"CurrentLap",7);
                SetProp(nd,"BrakeBias",51.4);
                SetProp(nd,"ABSActive",1);
                SetProp(nd,"BestLapTime",TimeSpan.FromSeconds(139.0));
                SetProp(nd,"DeltaToSessionBest",(double?)(-0.129));
                SetProp(nd,"PitLimiterSpeedMs",(double?)20.0);
                SetProp(nd,"SessionTimeLeft",TimeSpan.FromSeconds(123));
                SetProp(nd,"TotalLaps",18);
                List<Opponent> roster=new List<Opponent>();
                for(int i=0;i<64;i++){
                    int pos=(i*13+23)%64+1;
                    Opponent r=new Opponent();
                    SetProp(r,"IsPlayer",pos==rank);
                    SetProp(r,"IsConnected",true);
                    SetProp(r,"Position",pos);
                    SetProp(r,"ShortName","Driver "+pos.ToString("00",CultureInfo.InvariantCulture));
                    SetProp(r,"CarNumber",i.ToString("000",CultureInfo.InvariantCulture));
                    SetProp(r,"CurrentLap",(int?)7);
                    SetProp(r,"GaptoLeader",(double?)((pos-1)*0.625));
                    SetProp(r,"TrackPositionPercent",(double?)(.92-pos/256.0));
                    roster.Add(r);
                }
                SetProp(nd,"Opponents",roster);
                TelemetrySnapshot s=mapper.Build(null,ref gd,false,true,null,20);
                Check(s.Cars.Count==20 && s.Cars[0].Position==1 && s.Cars.Exists(delegate(CarSnapshot c) {
                    return c.IsPlayer && c.Position==rank;
                }),"Leader + player retained at rank "+rank);
                string drive=s.Packet.Split('|')[6];
                Check(drive.Contains(",51.4,1,-0.129,72,") && drive.EndsWith(",7,123,11"),"Driving values "+drive);
                foreach(string fw in new string[]{TelemetryMapper.Firmware,"1.9.0-drive20","1.8.0-drive20","1.7.0-grid20","1.7.0-drive","1.6.0-drive","1.5.2-car","","1.9.0-drive20-beta"}){
                    bool v6=fw==TelemetryMapper.Firmware || fw=="1.9.0-drive20";
                    int cap=v6 || fw=="1.8.0-drive20" || fw=="1.7.0-grid20"?20:8;
                    bool v5=v6 || fw=="1.8.0-drive20" || fw=="1.7.0-drive" || fw=="1.6.0-drive";
                    string wire=TelemetryMapper.ForBoard(s.Packet,fw,cap==20);
                    string[] fields=wire.Split('|');
                    Check(fields.Length==(v5?7:6)+cap && fields[0]==(v6?"RACE6":v5?"RACE5":"RACE4"),"Wire "+fw);
                    if (v5) Check(fields[6].Split(',').Length==(v6?12:11),"Drive CSV length "+fw);
                    bool found=false; int last=0;
                    for(int j=v5?7:6;j<fields.Length;j++){
                        string[] row=fields[j].Split(',');
                        int pos=int.Parse(row[1],CultureInfo.InvariantCulture);
                        Check(last<pos && (last!=0 || pos==1),"Ascending positions");
                        if(row[0]==fields[3]) found=pos==rank;
                        last=pos;
                    }
                    Check(found,"Lost player at "+rank+" / "+fw);
                    if (rank==55) lines.Add(wire);
                }
                lines.Add(s.Packet);
            }
            Check(TelemetryMapper.ForBoard(TelemetryMapper.WaitPacket,"",false)==TelemetryMapper.WaitPacket,"Unchanged wait frame");

            CheckLocalCache(Path.GetDirectoryName(Path.GetFullPath(outFixture)));
            CheckCircuits(simHubDir,Path.GetDirectoryName(Path.GetFullPath(outFixture)));
            File.WriteAllLines(outFixture, lines.ToArray(), Encoding.ASCII);
            Console.WriteLine(string.Format(CultureInfo.InvariantCulture,
                "C# Tests Complete: {0} passed, {1} failed. Wrote {2} protocol lines to {3}",
                _passed, _failed, lines.Count, outFixture));
            return _failed == 0 ? 0 : 1;
        }

        private static void CheckCircuits(string simHubDir,string output)
        {
            var maps=CircuitLibrary.Search("");
            Check(maps.Count==389,"Offline layout count");
            Check(CircuitLibrary.Search("铃鹿").Count>=3 && CircuitLibrary.Search("#523").Count==1,"Circuit search");
            Check(CircuitLibrary.Search("斯帕").Count==7 && CircuitLibrary.Search("Spa").Count==7 && CircuitLibrary.Search("Spa GP").Count==2,"Spa word boundary and GP abbreviation");
            Check(CircuitLibrary.Search("纽北").Count==6 && CircuitLibrary.Search("纽博格林").Count==12,"Nordschleife and combined layouts");
            var service=new TrackMapService("");
            var mapper=new TelemetryMapper();
            var sent=new List<string>();
            foreach(var item in maps)
            {
                GameData gd=MakeGameData("IRacing",item.Path,item.Path,item.Layout,"Race",true);
                var nd=gd.NewData;
                SetProp(nd,"SpeedKmh",180.0); SetProp(nd,"Gear","4"); SetProp(nd,"Rpms",6432.0);
                SetProp(nd,"TrackPositionPercent",.142);
                var matched=CircuitLibrary.Match("IRacing",nd,0);
                Check(matched!=null && matched.Id==item.Id,"Track path "+item.Path+" expected "+item.Id+" got "+(matched==null ? "-" : matched.Id.ToString()));
                Check(CircuitLibrary.Match("LMU",nd,0)==null,"Wrong game "+item.Id);
                Check(CircuitLibrary.Match("IRacing",nd,1000001)==null,"Unrecognized raw ID "+item.Id);
                Check(CircuitLibrary.Match("IRacing",nd,item.Id)==item,"Raw ID "+item.Id);
                var snap=mapper.Build(null,ref gd,false,true,null,20);
                Check(snap.NumericTrackId==item.Id,"Mapper id "+item.Id);
                var map=service.Update(null,"IRacing",nd,snap.TrackDisplayName,snap.NumericTrackId,snap.IsSpaGp,true);
                Check(map!=null && map.LibraryId==item.Id && map.TrackId==item.Id && map.MapPackets.Length==4,"Map lookup "+item.Id);
                if(map==null) continue;
                for(int i=0;i<4;i++) Check(map.MapPackets[i].StartsWith("MAP1|"+item.Id+"|256|"+(64*i)+"|"),"MAP1 chunk "+i);
                foreach(bool rotate in new[]{true,false})
                {
                    var trace=item.Compile(item.Id,item.Name,rotate,5).Points;
                    bool valid=trace.Length==256;
                    foreach(TrackPoint p in trace) valid &= p.X>=0 && p.X<=1000 && p.Y>=0 && p.Y<=628;
                    Check(valid, "Out of bounds "+item.Id);
                    int dx=trace[0].X-trace[255].X,dy=trace[0].Y-trace[255].Y;
                    Check((dx*dx+dy*dy>40000)==item.Open,"Endpoint "+item.Id);
                }
                sent.AddRange(map.MapPackets);sent.Add(snap.Packet);
                SetProp(nd,"TrackId",item.Id.ToString(CultureInfo.InvariantCulture));
                Check(CircuitLibrary.Match("IRacing",nd,0)==item,"Numeric key "+item.Id);
            }
            File.WriteAllLines(Path.Combine(output,"all-layouts.txt"),sent.ToArray(),Encoding.ASCII);
            Console.WriteLine("Circuit catalog: "+maps.Count+" layouts, "+sent.Count+" MAP1 + telemetry lines");
            var local=new TrackMapService(simHubDir);
            // A shared layout suffix is not a track identity.
            foreach(string cfg in new[]{"Grand Prix","South","International","Combined"})
            {
                GameData unknown=MakeGameData("IRacing","unknown venue","Different Venue",cfg,"Race",true);
                var snap=mapper.Build(null,ref unknown,false,true,null);
                Check(local.Update(null,"IRacing",unknown.NewData,snap.TrackDisplayName,snap.NumericTrackId,false,true)==null,"False match "+cfg);
            }
            Check(!TrackMapService.IsSpaGrandPrix("test","Spain","Grand Prix") && !TrackMapService.IsSpaGrandPrix("spa 2024 combined","Spa","Endurance"),"Invalid Spa match");
            foreach(var c in new[]{"knockhill international|International","nurburgring combined|","spa 2024 up|Grand Prix","virginia 2022 south|South"})
            {
                var parts=c.Split('|');
                GameData gd=MakeGameData("IRacing",parts[0],parts[0],parts[1],"Race",true);
                var snap=mapper.Build(null,ref gd,false,true,null);
                var m=local.Update(null,"IRacing",gd.NewData,snap.TrackDisplayName,snap.NumericTrackId,snap.IsSpaGp,true);
                Check(m!=null && m.TrackId==snap.NumericTrackId,"Known layout "+c);
                Console.WriteLine("Source "+c+" -> "+(m!=null ? m.Source : "none"));
            }
            // Simulate a car going round a previously unknown circuit. Do not bridge missing sectors.
            foreach(bool relative in new[]{false,true})
            {
                var gd=MakeGameData("OtherGame","test brand new","Brand New",relative?"Reverse":"Regular","Race",true);
                var nd=gd.NewData;
                SetProp(nd,"SpeedKmh",171.0);
                int tid=relative ? 712123 : 712124;
                CompiledTrackMap learned=null;
                for(int i=0;i<256;i++)
                {
                    double a=(relative?-1:1)*Math.PI*2*i/256;
                    SetProp(nd,"TrackPositionPercent",(double)i/256);
                    SetProp(nd,relative?"RelativeCarCoordinates":"CarCoordinates",new double[]{120*Math.Cos(a),0,66*Math.Sin(a)});
                    learned=local.Update(null,"OtherGame",nd,"Brand New",tid,false,true);
                    if (i==224) Check(learned==null,"Partial lap must not invent closing section");
                }
                Check(learned!=null && learned.TrackId==tid && learned.Source=="Live Recorded","Automatic map from full lap");
                local.Reset();
                Check(local.CurrentMap==null && local.RecordedPercent==0,"Reset map when game exits");
                Check(local.Update(null,"OtherGame",nd,"Brand New",tid,false,true)!=null,"Reuse in-session learned route");
            }
            // Exercise the production update method with an unstarted serial transport.
            var plugin=new WaveshareRaceDisplayPlugin();
            var transport=new BoardSerialTransport();
            BindingFlags flags=BindingFlags.NonPublic | BindingFlags.Instance;
            plugin.GetType().GetField("_mapService",flags).SetValue(plugin,new TrackMapService(""));
            plugin.GetType().GetField("_mapper",flags).SetValue(plugin,new TelemetryMapper());
            plugin.GetType().GetField("_transport",flags).SetValue(plugin,transport);
            plugin.SimulateCircuit(523);
            Check(plugin.IsSimulationRunning,"Demo before real telemetry");
            foreach(int id in new[]{501,502,503,504,498,509,510,398,399,523})
            {
                var item=CircuitLibrary.Find(id);
                var frame=MakeGameData("IRacing",item.Path,item.Path,item.Layout,"Practice",true);
                plugin.DataUpdate(null,ref frame);
                var shown=plugin.GetCurrentTrackMap();
                Check(!plugin.IsSimulationRunning && shown!=null && shown.TrackId==id && plugin.GetLatestTelemetry().NumericTrackId==id,"First frame automatic switch "+id);
                plugin.SimulateCircuit(523);
                Check(!plugin.IsSimulationRunning,"Cannot override game");
            }
            var noMap=MakeGameData("IRacing","brandnew","Unknown GP","Grand Prix","Race",true);
            plugin.DataUpdate(null,ref noMap);
            Check(plugin.GetCurrentTrackMap()==null && plugin.GetLatestTelemetry().Active,"No stale map on new circuit");
            noMap=MakeGameData("IRacing","","","","",false);
            plugin.DataUpdate(null,ref noMap);
            Check(plugin.GetCurrentTrackMap()==null && plugin.GetLatestTelemetry().Packet==TelemetryMapper.WaitPacket,"Idle clears stale map");
            transport.Dispose();
        }

        private static GameData MakeGameData(string gameName, string trackId, string trackName,
            string trackConfig, string sessionType, bool running)
        {
            GameData gd = new GameData();
            SetProp(gd, "GameName", gameName);
            SetProp(gd, "GameRunning", running);
            SetProp(gd, "SessionId", Guid.NewGuid());
            MockStatus nd = new MockStatus();
            gd.NewData = nd;
            SetProp(nd, "TrackId", trackId);
            SetProp(nd, "TrackName", trackName);
            SetProp(nd, "TrackConfig", trackConfig);
            SetProp(nd, "SessionTypeName", sessionType);
            SetProp(nd, "GuessedElaspedGameTime", TimeSpan.FromSeconds(123.456));
            SetProp(nd, "PlayerName", "Max Verstappen");
            return gd;
        }
    }
}
