using GameReaderCommon;
using SimHub.Plugins;
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Threading;
using System.Windows.Controls;
using System.Windows.Media;

[assembly: System.Reflection.AssemblyVersion("2.1.1.0")]
[assembly: System.Reflection.AssemblyFileVersion("2.1.1.0")]
[assembly: System.Reflection.AssemblyInformationalVersion("2.1.1")]
[assembly: System.Reflection.AssemblyTitle("Pitwall")]
[assembly: System.Reflection.AssemblyProduct("Pitwall")]
namespace WaveshareRaceDisplay
{
    [PluginDescription("切换十套赛车主题，在微雪 7 英寸仪表上查看实时遥测、车手差距和赛道位置。")]
    [PluginAuthor("Pitwall")]
    [PluginName("Pitwall 赛车仪表")]
    public class WaveshareRaceDisplayPlugin : IPlugin, IDataPlugin, IWPFSettingsV2
    {
        public const string Version = "2.1.1";
        public bool WebPreviewRunning { get { return _httpPreview != null && _httpPreview.IsRunning; } }
        public bool CanCycleSimulation { get { lock (_simLock) { return _simTracks.Count > 1 || (_simLibrary!=null && _simLibrary.Count>1); } } }

        public PluginManager PluginManager { get; set; }
        public PluginSettings Settings { get; private set; }

        private string _simHubRoot = "";
        private TrackMapService _mapService;
        private TelemetryMapper _mapper;
        private BoardSerialTransport _transport;
        private PreviewHttpServer _httpPreview;

        private readonly object _stateLock = new object();
        private TelemetrySnapshot _latestSnapshot = new TelemetrySnapshot();
        private ImageSource _icon;

        // Built-in interactive multi-track simulation mode for offline verification
        private readonly object _simLock = new object();
        private volatile bool _simActive = false;
        private volatile bool _gameRunning;
        public bool GameRunning { get { return _gameRunning; } }
        private LocalCircuitCache _localCache;
        private CircuitIndex _simIndex;
        public CircuitIndex Circuits { get { return _localCache==null ? CircuitIndex.Default : _localCache.Current; } }
        public bool ScanningCircuits { get { return _localCache!=null && _localCache.Scanning; } }
        private List<PitwallCircuit> _simLibrary;
        private int _simRevision=9000;
        private Thread _simThread;
        private List<CompiledTrackMap> _simTracks = new List<CompiledTrackMap>();
        private int _simTrackIndex = 0;
        private CompiledTrackMap _simCurrentMap = null;
        private DateTime _simStartUtc = DateTime.UtcNow;

        public ImageSource PictureIcon
        {
            get
            {
                if (_icon == null) _icon = CreateSidebarIcon();
                return _icon;
            }
        }

        public string LeftMenuTitle
        {
            get { return "Pitwall 赛车仪表"; }
        }

        public bool IsSimulationRunning
        {
            get { return _simActive; }
        }

        public void Init(PluginManager pluginManager)
        {
            PluginManager = pluginManager;
            SimHub.Logging.Current.Info("WaveshareRaceDisplayPlugin: Initializing Pitwall 2.1.1");

            Settings = this.ReadCommonSettings<PluginSettings>("GeneralSettings",
                delegate { return new PluginSettings(); });
            if (Settings == null) Settings = new PluginSettings();
            Settings.Normalize();

            _simHubRoot = ResolveSimHubRoot();
            var documents=Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
            var profile=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            _localCache=new LocalCircuitCache(_simHubRoot,
                documents=="" ? "" : Path.Combine(documents,"iRacing","telemetry"),
                profile=="" ? "" : Path.Combine(profile,"Pitwall","iracing-routes-v1.json.gz"));
            _localCache.Start();
            _mapService = new TrackMapService(_simHubRoot,_localCache);
            _mapper = new TelemetryMapper();
            _transport = new BoardSerialTransport();
            _transport.Start(Settings);

            _httpPreview = new PreviewHttpServer();
            _httpPreview.CircuitCache=_localCache;
            _httpPreview.SetTheme(Settings.Theme);
            if (Settings.EnableWebPreview)
            {
                _httpPreview.Start(Settings.WebPreviewPort, TriggerPageStep);
            }

            // Expose SimHub Actions (bindable to any wheel button / rotary / button box in Controls & Events)
            this.AddAction("NextPage", delegate(PluginManager pm, string actionName)
            {
                TriggerPageStep(true);
            });
            this.AddAction("PrevPage", delegate(PluginManager pm, string actionName)
            {
                TriggerPageStep(false);
            });
            this.AddAction("NextTheme", delegate(PluginManager pm, string actionName) { StepTheme(1); });
            this.AddAction("PrevTheme", delegate(PluginManager pm, string actionName) { StepTheme(-1); });
            this.AddAction("NextCircuit",delegate(PluginManager pm,string actionName) { ToggleOrCycleSimulation(); });
            this.AddAction("StopSimulation",delegate(PluginManager pm,string actionName) { StopSimulation(); });
            this.AddAction("ResendTrackMap", delegate(PluginManager pm, string actionName)
            {
                ForceResendMap();
            });
            this.AddAction("ReconnectBoard", delegate(PluginManager pm, string actionName)
            {
                if (Settings != null && !string.IsNullOrEmpty(Settings.PortName))
                    ConnectPort(Settings.PortName);
            });

            // Expose SimHub properties for dashboards / diagnostics
            this.AttachDelegate("Connected", delegate { return GetBoardStatus().Connected; });
            this.AttachDelegate("BoardOnline", delegate { return GetBoardStatus().BoardOnline; });
            this.AttachDelegate("BoardFirmware", delegate { return GetBoardStatus().FirmwareVersion; });
            this.AttachDelegate("Theme", delegate { return Settings.Theme; });
            this.AttachDelegate("BoardTheme", delegate { return GetBoardStatus().BoardTheme; });
            this.AttachDelegate("BoardPage", delegate { return GetBoardStatus().BoardPage; });
            this.AttachDelegate("BoardSupportsDynamicMap", delegate { return GetBoardStatus().SupportsDynamicMap; });
            this.AttachDelegate("ActiveGame", delegate { return GetLatestTelemetry().GameName; });
            this.AttachDelegate("ActiveTrack", delegate { return GetLatestTelemetry().TrackDisplayName; });
            this.AttachDelegate("IRacingLocalLayouts",delegate { return Circuits.LocalCount; });
            this.AttachDelegate("IRacingLayouts",delegate { return Circuits.Count; });
            this.AttachDelegate("MapSource", delegate
            {
                CompiledTrackMap m = GetCurrentTrackMap();
                return m != null ? m.Source : "";
            });
            this.AttachDelegate("FramesSent", delegate { return GetBoardStatus().FramesSent; });
            this.AttachDelegate("LastError", delegate { return GetBoardStatus().LastError; });
        }

        public void DataUpdate(PluginManager pluginManager, ref GameData data)
        {
            if (_mapper == null || _transport == null || _mapService == null) return;

            try
            {
                // If a real game starts running, automatically hand over from offline test simulation
                _gameRunning=data.GameRunning;
                if (data.GameRunning && _simActive)
                {
                    StopSimulation();
                }
                if (_simActive) return;

                PluginSettings settings = Settings ?? new PluginSettings();
                // Identity comes from the current telemetry frame, never the demo list.
                // Publish its geometry and data together, even on the very first frame of a layout.
                TelemetrySnapshot snap = _mapper.Build(pluginManager, ref data,
                    settings.PreferRawGameTelemetry, true, null, 20);
                CompiledTrackMap activeMap = null;
                if (snap.Active && data.NewData!=null)
                {
                    activeMap = _mapService.Update(pluginManager,snap.GameName,data.NewData,snap.TrackDisplayName,
                        snap.NumericTrackId,snap.IsSpaGp,settings.AutoRotateMap);
                    snap.MapCoverage = _mapService.RecordedPercent;
                    if (activeMap==null && snap.IsSpaGp)
                    {
                        snap.TrackField="523";
                        snap.Packet=TelemetryMapper.FormatPacket(snap);
                    }
                }
                else _mapService.Reset();

                lock (_stateLock)
                {
                    _latestSnapshot = snap;
                }

                _transport.UpdateTelemetry(snap.Packet,activeMap);

                if (_httpPreview != null && _httpPreview.IsRunning)
                {
                    _httpPreview.UpdateState(snap, activeMap, _transport.GetStatus());
                }
            }
            catch (Exception ex)
            {
                SimHub.Logging.Current.Error("WaveshareRaceDisplayPlugin DataUpdate error: " + ex.Message);
            }
        }

        private void RefreshSimulationIndex()
        {
            CircuitIndex index=Circuits;
            if (_simIndex==index) return;
            _simIndex=index;
            _simLibrary=index.Search("",true);
            foreach(var item in index.Search("",false))
                if (!item.Local) _simLibrary.Add(item);
            if (_simCurrentMap==null || _simCurrentMap.LibraryId==0) return;
            int i=_simLibrary.FindIndex(c=>c.Id==_simCurrentMap.LibraryId);
            if (i<0) return;
            _simTrackIndex=_simTracks.Count+i;
            var route=_simLibrary[i];
            var updated=route.Compile(route.Id,route.Name,Settings==null || Settings.AutoRotateMap,_simRevision+1);
            if (updated!=null && (_simCurrentMap.Source!=updated.Source ||
                string.Join("",_simCurrentMap.MapPackets)!=string.Join("",updated.MapPackets)))
            { _simCurrentMap=updated; ++_simRevision; }
        }

        public void ToggleOrCycleSimulation() { SimulateCircuit(0); }

        public void SimulateCircuit(int id)
        {
            lock (_simLock)
            {
                if (_gameRunning) return;
                RefreshSimulationIndex();
                if (!_simActive && id==0) LoadSimTracksUnsafe();
                int count=_simTracks.Count+_simLibrary.Count;
                if (id>0)
                {
                    int index=_simLibrary.FindIndex(delegate(PitwallCircuit c) { return c.Id==id; });
                    if (index<0) return;
                    _simTrackIndex=_simTracks.Count+index;
                }
                else _simTrackIndex=_simActive ? (_simTrackIndex+1)%count : 0;
                if (_simTrackIndex<_simTracks.Count) _simCurrentMap=_simTracks[_simTrackIndex];
                else
                {
                    var circuit=_simLibrary[_simTrackIndex-_simTracks.Count];
                    _simCurrentMap=circuit.Compile(circuit.Id,circuit.Name,Settings==null||Settings.AutoRotateMap,++_simRevision);
                }
                if (!_simActive)
                {
                    _simStartUtc=DateTime.UtcNow;
                    _simActive=true;
                    _simThread=new Thread(SimulationLoop);
                    _simThread.IsBackground=true;
                    _simThread.Name="PitwallSimulation";
                    _simThread.Start();
                }
            }
        }

        public void StopSimulation()
        {
            Thread t;
            lock (_simLock)
            {
                _simActive = false;
                t = _simThread;
                _simThread = null;
                _simCurrentMap = null;
            }
            if (t != null && t.IsAlive)
            {
                try { t.Join(500); } catch { }
                var idle=new TelemetrySnapshot();
                lock (_stateLock) { _latestSnapshot=idle; }
                if (_transport!=null) _transport.UpdateTelemetry(TelemetryMapper.WaitPacket,null);
                if (_httpPreview!=null) _httpPreview.UpdateState(idle,null,GetBoardStatus());
            }
        }

        private void LoadSimTracksUnsafe()
        {
            _simTracks.Clear();
            bool autoRot = Settings == null || Settings.AutoRotateMap;
            var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            try
            {
                string pluginsData = Path.Combine(_simHubRoot, "PluginsData");
                if (Directory.Exists(pluginsData))
                {
                    string[] gameDirs = Directory.GetDirectories(pluginsData);
                    for (int g = 0; g < gameDirs.Length; g++)
                    {
                        if (_localCache!=null && string.Equals(Path.GetFileName(gameDirs[g]),"IRacing",StringComparison.OrdinalIgnoreCase))
                            continue; // Already merged with the iRacing library.
                        string[] mapDirs = new string[]
                        {
                            Path.Combine(gameDirs[g], "MapRecords"),
                            Path.Combine(gameDirs[g], "MapRecordsCloud")
                        };
                        for (int d = 0; d < mapDirs.Length; d++)
                        {
                            if (!Directory.Exists(mapDirs[d])) continue;
                            string[] files = Directory.GetFiles(mapDirs[d], "*.shtl");
                            for (int i = 0; i < files.Length; i++)
                            {
                                string name = Path.GetFileNameWithoutExtension(files[i]);
                                if (d==1) name=TrackIdentity.WithoutLength(name);
                                string key=gameDirs[g]+"|"+name;
                                if (seen.Contains(key)) continue;
                                bool isSpa = TrackMapService.IsSpaGrandPrix(name, name, "");
                                int tid = isSpa ? 523 : TrackMapService.ComputeTrackId("SimTest", name, "", name);
                                try {
                                    var m=TrackMapService.CompileFromShtlFile(files[i],tid,
                                        TelemetryMapper.SanitizeLabel(name,63,"Circuit"),"SimHub SHTL 实测",
                                        isSpa,autoRot,++_simRevision);
                                    if(m!=null) { _simTracks.Add(m);seen.Add(key); }
                                } catch { /* Try other cache records, even if this file is incomplete. */ }
                            }
                        }
                    }
                }
            }
            catch { }

        }

        private void SimulationLoop()
        {
            string[] nums = new string[]
            {
                "1", "4", "16", "44", "81", "63", "55", "14", "10", "31",
                "22", "23", "27", "18", "30", "87", "12", "5", "6", "77"
            };
            string[] names = new string[]
            {
                "M. Verstappen", "L. Norris", "C. Leclerc", "L. Hamilton", "O. Piastri",
                "G. Russell", "C. Sainz", "F. Alonso", "P. Gasly", "E. Ocon",
                "Y. Tsunoda", "A. Albon", "N. Hulkenberg", "L. Stroll", "L. Lawson",
                "O. Bearman", "K. Antonelli", "G. Bortoleto", "I. Hadjar", "V. Bottas"
            };

            while (_simActive)
            {
                try
                {
                    CompiledTrackMap map;
                    lock (_simLock) { RefreshSimulationIndex(); map = _simCurrentMap; }
                    if (map == null) { Thread.Sleep(100); continue; }

                    int carCount = nums.Length;
                    const int player = 9;

                    double t = (DateTime.UtcNow - _simStartUtc).TotalSeconds;
                    double speed = 175.0 + 95.0 * Math.Sin(t * 0.45);
                    int gear = speed < 90 ? 2 : (speed < 130 ? 3 : (speed < 175 ? 4 : (speed < 225 ? 5 : 6)));
                    double rpm = 4800.0 + 2500.0 * ((speed % 48.0) / 48.0);
                    double distance = 4.68 + t / 104.0;
                    double lapProg = distance - Math.Floor(distance);

                    TelemetrySnapshot snap = new TelemetrySnapshot();
                    snap.Active = true;
                    snap.IsReplay = false;
                    snap.IsDemo = true;
                    snap.GameName = "SimHub Test";
                    snap.TrackDisplayName = map.DisplayName;
                    snap.NumericTrackId = map.TrackId;
                    snap.IsSpaGp = map.IsSpaGp;
                    snap.IRacingTrackId=map.LibraryId;
                    snap.TrackField = map.TrackId.ToString(CultureInfo.InvariantCulture) + ":" + TelemetryMapper.SanitizeLabel(map.DisplayName,63,"Circuit");
                    snap.ElapsedSeconds = t;
                    snap.PlayerId = player;
                    snap.BiasPct = 51.0;
                    snap.AbsActive = 0;
                    snap.DeltaSeconds = 0.64*Math.Sin(t*0.25);
                    snap.FirstRpm = 5600;
                    snap.Lap = Math.Floor(distance)+1;
                    if ((map.Revision & 1)==1) snap.LapsLeft=Math.Max(0,12-snap.Lap.Value);
                    else snap.TimeLeft=Math.Max(0,Math.Ceiling(1200-t));
                    snap.Limiter=0;
                    snap.FuelLiters = Math.Max(5.0, 58.4 - t * 0.03);
                    snap.WaterTempC = 88.0 + 3.0 * Math.Sin(t * 0.2);
                    snap.OilTempC = 103.0 + 4.0 * Math.Sin(t * 0.2);
                    snap.PitState = 0;
                    for (int w = 0; w < 4; w++)
                    {
                        snap.TirePressureKpa[w] = 182.0 + w * 0.6 + 1.2 * Math.Sin(t * 0.3 + w);
                        snap.TireTempC[w] = 81.0 + w * 1.5 + 3.0 * Math.Sin(t * 0.25 + w);
                        snap.TireWearPct[w] = Math.Max(20.0, 94.5 - w * 0.7 - t * 0.01);
                    }
                    snap.SpeedKmh = speed;
                    snap.Gear = gear;
                    snap.Rpm = rpm;
                    snap.ShiftRpm = 6900.0;
                    snap.BlinkRpm = 7400.0;
                    snap.CurrentLapSeconds = lapProg*104.0;
                    snap.LastLapSeconds = 104.238;
                    snap.BestLapSeconds = 103.612;
                    snap.TcLevel = 3;
                    snap.AbsLevel = 2;
                    snap.BatteryPct = 68.5;
                    snap.VoltageV = 13.60;

                    for (int i = 0; i < carCount; i++)
                    {
                        double gap=(i-player)*4.7+0.14*(Math.Sin(t+i)-Math.Sin(t+player));
                        double carDist=distance-gap/104.0;
                        double p=carDist-Math.Floor(carDist);
                        snap.Cars.Add(new CarSnapshot
                        {
                            Id = i,
                            Position = i + 1,
                            Number = nums[i],
                            Driver = names[i],
                            Completed = (int)Math.Floor(carDist),
                            Progress = p,
                            LapsDown = 0,
                            GapSeconds = i*4.7+0.14*(Math.Sin(t+i)-Math.Sin(t)),
                            LastLapSeconds = 104.2 + i * 0.19,
                            BestLapSeconds = 103.6 + i * 0.16,
                            IsPlayer = (i == player)
                        });
                    }

                    snap.Packet = TelemetryMapper.FormatPacket(snap);

                    lock (_stateLock) { _latestSnapshot = snap; }
                    if (_transport != null)
                    {
                        _transport.UpdateTelemetry(snap.Packet,map);
                    }
                    if (_httpPreview != null && _httpPreview.IsRunning)
                    {
                        _httpPreview.UpdateState(snap, map, _transport != null ? _transport.GetStatus() : new BoardStatusSnapshot());
                    }
                }
                catch { }
                Thread.Sleep(80);
            }
        }

        public void End(PluginManager pluginManager)
        {
            SimHub.Logging.Current.Info("WaveshareRaceDisplayPlugin: Stopping");
            StopSimulation();
            if (_localCache!=null) { _localCache.Dispose();_localCache=null; }
            if (Settings != null)
            {
                try { this.SaveCommonSettings("GeneralSettings", Settings); }
                catch { }
            }
            if (_httpPreview != null)
            {
                _httpPreview.Dispose();
                _httpPreview = null;
            }
            if (_transport != null)
            {
                _transport.Dispose();
                _transport = null;
            }
        }

        public System.Windows.Controls.Control GetWPFSettingsControl(PluginManager pluginManager)
        {
            return new SettingsControl(this);
        }

        public void ApplySettings()
        {
            if (Settings == null) return;
            Settings.Normalize();
            try { this.SaveCommonSettings("GeneralSettings", Settings); }
            catch { }

            if (_transport != null) _transport.ApplySettings(Settings);

            if (_httpPreview != null)
            {
                _httpPreview.SetTheme(Settings.Theme);
                if (Settings.EnableWebPreview && !_httpPreview.IsRunning)
                    _httpPreview.Start(Settings.WebPreviewPort, TriggerPageStep);
                else if (!Settings.EnableWebPreview && _httpPreview.IsRunning)
                    _httpPreview.Stop();
            }
        }

        public void SelectTheme(string id)
        {
            if (Settings==null || Settings.Theme==id || PitwallTheme.Find(id)<0) return;
            Settings.Theme=id;
            ApplySettings();
        }

        public void StepTheme(int step)
        {
            if (Settings==null || (step!=1 && step!=-1)) return;
            int length=PitwallTheme.All.Length;
            int next=(PitwallTheme.Find(Settings.Theme)+step+length)%length;
            SelectTheme(PitwallTheme.All[next].Id);
        }

        public void ConnectPort(string portName)
        {
            if (Settings != null)
            {
                Settings.PortName = portName ?? "";
                try { this.SaveCommonSettings("GeneralSettings", Settings); }
                catch { }
            }
            if (_transport != null) _transport.RequestConnect(portName);
        }

        public void DisconnectPort()
        {
            if (Settings != null)
            {
                Settings.AutoConnect = false;
                try { this.SaveCommonSettings("GeneralSettings", Settings); }
                catch { }
            }
            if (_transport != null) _transport.RequestDisconnect();
        }

        public void TriggerPageStep(bool next)
        {
            if (_transport != null) _transport.EnqueueNavigation(next);
            if (_httpPreview != null) _httpPreview.NotifyNavStep(next);
        }

        public void ForceResendMap()
        {
            if (_transport != null) _transport.ForceResendMap();
        }

        public string EnsureWebPreviewStarted()
        {
            if (Settings == null || _httpPreview == null) return "";
            if (!_httpPreview.IsRunning)
            {
                Settings.EnableWebPreview = true;
                _httpPreview.Start(Settings.WebPreviewPort, TriggerPageStep);
            }
            return _httpPreview.IsRunning ? _httpPreview.BaseUrl : "";
        }

        public BoardStatusSnapshot GetBoardStatus()
        {
            return _transport != null ? _transport.GetStatus() : new BoardStatusSnapshot();
        }

        public TelemetrySnapshot GetLatestTelemetry()
        {
            lock (_stateLock) { return _latestSnapshot; }
        }

        public CompiledTrackMap GetCurrentTrackMap()
        {
            if (_simActive)
            {
                lock (_simLock) { return _simCurrentMap; }
            }
            return _mapService != null ? _mapService.CurrentMap : null;
        }

        public string[] GetTransportLogs()
        {
            return _transport != null ? _transport.GetLogs() : new string[0];
        }

        private static string ResolveSimHubRoot()
        {
            try
            {
                string asmPath = typeof(PluginManager).Assembly.Location;
                if (!string.IsNullOrEmpty(asmPath))
                {
                    string dir = Path.GetDirectoryName(asmPath);
                    if (!string.IsNullOrEmpty(dir) && Directory.Exists(dir)) return dir;
                }
            }
            catch { }

            string env = Environment.GetEnvironmentVariable("SIMHUB_INSTALL_PATH");
            if (!string.IsNullOrEmpty(env) && Directory.Exists(env)) return env;
            return AppDomain.CurrentDomain.BaseDirectory;
        }

        private static ImageSource CreateSidebarIcon()
        {
            // A slanted, chequered P stays legible when SimHub makes icons monochrome.
            var mark = new DrawingGroup();
            using (DrawingContext dc = mark.Open())
            {
                dc.DrawRectangle(Brushes.Transparent,null,new System.Windows.Rect(0,0,32,32));
                dc.DrawGeometry(Brushes.White,null,Geometry.Parse("M0,29 L7,3 H23 L21,9 H12 L10.8,14 H20 L18.4,20 H9 L6.5,29 Z"));
                var accent=new SolidColorBrush(Color.FromRgb(255,214,0));
                dc.DrawGeometry(accent,null,Geometry.Parse("M24.7,3 H31 L29.5,9 H23.2 Z M21.8,14 H28.1 L26.6,20 H20.3 Z M21,9 H23.2 L21.8,14 H20 Z"));
                dc.DrawGeometry(Brushes.White,null,Geometry.Parse("M26,9 H32 L30.6,14 H24.6 Z"));
            }
            var icon = new DrawingImage(mark);
            icon.Freeze();
            return icon;
        }
    }
}
