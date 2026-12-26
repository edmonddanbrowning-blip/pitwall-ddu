using GameReaderCommon;
using Newtonsoft.Json.Linq;
using SimHub.Plugins;
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Text;

namespace WaveshareRaceDisplay
{
    public struct TrackPoint
    {
        public int X;
        public int Y;

        public TrackPoint(int x, int y)
        {
            X = x;
            Y = y;
        }
    }

    public sealed class CompiledTrackMap
    {
        public int TrackId { get; private set; }
        public int LibraryId { get; internal set; }
        public string TrackKey { get; private set; }
        public string DisplayName { get; private set; }
        public string Source { get; private set; }
        public bool IsSpaGp { get; private set; }
        public TrackPoint[] Points { get; private set; }
        public string[] MapPackets { get; private set; }
        public int Revision { get; private set; }

        public CompiledTrackMap(int trackId, string trackKey, string displayName, string source,
            bool isSpaGp, TrackPoint[] points, int revision)
        {
            TrackId = trackId;
            TrackKey = trackKey ?? "";
            DisplayName = displayName ?? "Circuit";
            Source = source ?? "";
            IsSpaGp = isSpaGp;
            Points = points ?? new TrackPoint[0];
            Revision = revision;
            MapPackets = BuildMapPackets(trackId, Points);
        }

        public static string[] BuildMapPackets(int trackId, TrackPoint[] points)
        {
            if (trackId <= 0 || points == null || points.Length < 32)
                return new string[0];

            const int chunkSize = 64;
            int total = points.Length;
            List<string> chunks = new List<string>();
            StringBuilder sb = new StringBuilder(600);
            for (int offset = 0; offset < total; offset += chunkSize)
            {
                sb.Length = 0;
                sb.Append("MAP1|");
                sb.Append(trackId.ToString(CultureInfo.InvariantCulture));
                sb.Append('|');
                sb.Append(total.ToString(CultureInfo.InvariantCulture));
                sb.Append('|');
                sb.Append(offset.ToString(CultureInfo.InvariantCulture));
                sb.Append('|');
                int end = Math.Min(total, offset + chunkSize);
                for (int i = offset; i < end; i++)
                {
                    if (i > offset) sb.Append(';');
                    sb.Append(points[i].X.ToString(CultureInfo.InvariantCulture));
                    sb.Append(',');
                    sb.Append(points[i].Y.ToString(CultureInfo.InvariantCulture));
                }
                chunks.Add(sb.ToString());
            }
            return chunks.ToArray();
        }
    }

    public sealed class TrackMapService
    {
        public const int SampleCount = 256;
        public const int CanvasWidth = 1000;
        public const int CanvasHeight = 628;

        internal struct RawSample
        {
            public double X;
            public double Z;
            public double P;
        }

        private readonly object _lock = new object();
        private string _simHubRoot;
        private readonly LocalCircuitCache _localCache;
        private CircuitIndex _checkedIndex;
        private PitwallCircuit _localSelection;
        private string _currentTrackKey = "";
        private Guid _lastActiveRecordId = Guid.Empty;
        private int _lastActivePointCount = 0;
        private int _revision = 0;
        private DateTime _lastDiskScanUtc = DateTime.MinValue;
        private CompiledTrackMap _currentMap = null;
        private bool _lastAutoRotate = true;
        private TrackIdentity _identity;
        private DateTime _lastLookupUtc=DateTime.MinValue;
        private string _lastActiveKey="";
        private TrackPoint[] _lastActivePoints;
        private bool _useRelative;
        private readonly Dictionary<string,TrackPoint[]> _learned =
            new Dictionary<string,TrackPoint[]>(StringComparer.OrdinalIgnoreCase);

        // Live lap fallback recorder for modded/unmapped tracks
        private readonly RawSample[] _liveBuckets = new RawSample[SampleCount];
        private readonly bool[] _liveFilled = new bool[SampleCount];
        private int _liveFilledCount = 0;
        private DateTime _lastLiveCompileUtc = DateTime.MinValue;

        public TrackMapService(string simHubRoot) : this(simHubRoot,null) { }
        public TrackMapService(string simHubRoot,LocalCircuitCache cache)
        {
            _simHubRoot = simHubRoot ?? "";
            _localCache=cache;
        }

        public CompiledTrackMap CurrentMap
        {
            get { lock (_lock) { return _currentMap; } }
        }

        public void Reset()
        {
            lock (_lock)
            {
                _currentTrackKey = "";
                _identity = null;
                _lastActivePointCount = 0;
                _currentMap = null;
                ResetLiveRecorderUnsafe();
            }
        }

        private void ResetLiveRecorderUnsafe()
        {
            Array.Clear(_liveFilled, 0, _liveFilled.Length);
            _liveFilledCount = 0;
            _lastLiveCompileUtc = DateTime.MinValue;
        }

        public static int ComputeTrackId(string gameName, string trackId, string trackConfig, string displayName)
        {
            string key = ((gameName ?? "") + "|" + (trackId ?? "") + "|" + (trackConfig ?? "") + "|" + (displayName ?? ""))
                .Trim().ToLowerInvariant();
            if (key.Length == 0) return 1;

            unchecked
            {
                uint hash = 2166136261u;
                for (int i = 0; i < key.Length; i++)
                {
                    hash ^= (uint)key[i];
                    hash *= 16777619u;
                }
                int id = (int)(hash & 0x7FFFFFFFu);
                if (id <= 0) id = 1;
                if (id == 523) id = 524;
                return id;
            }
        }

        public static bool IsSpaGrandPrix(string trackId, string trackName, string trackConfig)
        {
            string combined=((trackId??"")+" "+(trackName??"")+" "+(trackConfig??"")).ToLowerInvariant();
            if (!System.Text.RegularExpressions.Regex.IsMatch(combined,@"(?:^|[^a-z0-9])spa(?:$|[^a-z0-9])|spafrancorchamps")) return false;
            foreach(string alternate in new[]{"kart","historic","classic","1966","1970","rallycross","endurance","reverse","short","combined"})
                if (combined.Contains(alternate)) return false;
            if (System.Text.RegularExpressions.Regex.IsMatch(combined,@"\brx\b")) return false;
            string cfg=TrackIdentity.Key(trackConfig);
            return cfg=="" || cfg=="grandprix" || cfg=="gp" || cfg=="grandprix2024" || cfg=="2024grandprix";
        }

        public int RecordedPercent
        {
            get { lock (_lock) { return _liveFilledCount*100/SampleCount; } }
        }

        public CompiledTrackMap Update(PluginManager pluginManager, string gameName, StatusDataBase newData,
            string trackDisplayName, int numericTrackId, bool isSpaGp, bool autoRotate)
        {
            if (newData==null) { Reset(); return null; }
            string trackKey = (gameName ?? "")+"|"+(newData.TrackId ?? "")+"|"+(newData.TrackName ?? "")+"|"+
                              (newData.TrackConfig ?? "")+"|"+trackDisplayName+"|"+numericTrackId;
            lock (_lock)
            {
                bool changed=!string.Equals(trackKey,_currentTrackKey,StringComparison.OrdinalIgnoreCase);
                DateTime now=DateTime.UtcNow;
                if (changed || _lastAutoRotate!=autoRotate)
                {
                    if (changed) ResetLiveRecorderUnsafe();
                    _currentTrackKey=trackKey;
                    _lastAutoRotate=autoRotate;
                    _currentMap=null;
                    _checkedIndex=null;
                    _localSelection=null;
                    _lastDiskScanUtc=_lastLookupUtc=_lastLiveCompileUtc=DateTime.MinValue;
                    _identity=new TrackIdentity(gameName,newData);
                    _lastActivePointCount=0;
                    string cacheKey=trackKey+(autoRotate?"|rotate":"|fixed");
                    TrackPoint[] remembered;
                    if (_learned.TryGetValue(cacheKey,out remembered))
                        _currentMap=new CompiledTrackMap(numericTrackId,trackKey,trackDisplayName,"Live Recorded",isSpaGp,remembered,++_revision);
                }

                bool indexed=_localCache!=null && string.Equals(gameName,"IRacing",StringComparison.OrdinalIgnoreCase);
                if (indexed)
                {
                    var index=_localCache.Current;
                    if (_checkedIndex!=index)
                    {
                        var choice=index.Match(newData,numericTrackId);
                        if (choice!=_localSelection)
                        {
                            // Replacing or removing a local file also invalidates its old revision.
                            if (_localSelection!=null && _currentMap!=null && _currentMap.Source==_localSelection.Source)
                                _currentMap=null;
                            _localSelection=choice;
                        }
                        _checkedIndex=index;
                    }
                    if (_localSelection!=null && _localSelection.Source=="iRacing IBT")
                        return UseLocal(numericTrackId,trackDisplayName,autoRotate);
                }
                // Sample every frame. Only the expensive map lookup is throttled.
                if (pluginManager!=null && (now-_lastLookupUtc).TotalMilliseconds>=650)
                {
                    _lastLookupUtc=now;
                    try
                    {
                        var map=ReadActive(pluginManager.GetSimHubActiveMapLayoutRecord(),trackKey,trackDisplayName,
                                           numericTrackId,isSpaGp,autoRotate);
                        if (map!=null) _currentMap=map;
                    }
                    catch { /* A map can be in the process of loading. Try the exact cache entry instead. */ }
                }
                if (_currentMap!=null && _currentMap.Source=="SimHub Active Map") return _currentMap;
                if (_localSelection!=null) return UseLocal(numericTrackId,trackDisplayName,autoRotate);
                if (!indexed && (_currentMap==null || _currentMap.Source=="Live Recorded" || _currentMap.Source=="Pitwall iRacing") &&
                    (now-_lastDiskScanUtc).TotalSeconds>=4)
                {
                    _lastDiskScanUtc=now;
                    var disk=TryLoadFromDiskCache(gameName,trackKey,trackDisplayName,numericTrackId,isSpaGp,autoRotate);
                    if (disk!=null) _currentMap=disk;
                }
                if (_currentMap==null && string.Equals(gameName,"IRacing",StringComparison.OrdinalIgnoreCase))
                {
                    PitwallCircuit circuit=CircuitLibrary.Find(numericTrackId);
                    if (circuit!=null)
                        _currentMap=circuit.Compile(numericTrackId,trackDisplayName,autoRotate,++_revision);
                }
                if (_currentMap==null || _currentMap.Source=="Pitwall iRacing")
                    TryRecordLiveCoordinate(newData,trackKey,trackDisplayName,numericTrackId,isSpaGp,autoRotate);
                return _currentMap;
            }
        }

        private CompiledTrackMap UseLocal(int trackId,string name,bool rotate)
        {
            if (_currentMap==null || _currentMap.Source!=_localSelection.Source || _currentMap.LibraryId!=_localSelection.Id)
                _currentMap=_localSelection.Compile(trackId,name,rotate,++_revision);
            return _currentMap;
        }

        private CompiledTrackMap ReadActive(IMapLayoutRecord record,string trackKey,string displayName,
            int trackId,bool isSpaGp,bool autoRotate)
        {
            if (record==null || _identity==null) return null;
            Guid id=record.InstanceId;
            // SimHub may briefly return the previous session's active instance.
            bool same=id!=Guid.Empty && id==_lastActiveRecordId;
            bool anonymousOk=!same || string.Equals(trackKey,_lastActiveKey,StringComparison.OrdinalIgnoreCase);
            var live=record as DataRecordBase;
            if (same && anonymousOk && _currentMap!=null && _currentMap.Source=="SimHub Active Map" &&
                (live==null || live.CarCoordinates==null || live.CarCoordinates.Count==_lastActivePointCount))
                return _currentMap;
            List<RawSample> samples;
            if (live!=null && live.CarCoordinates!=null && live.CarCoordinates.Count>=24)
            {
                if (!_identity.AcceptRecord(live.GameCode,live.TrackName,live.TrackDisplayName,live.TrackConfig,
                                            live.ReportedTrackLength,anonymousOk)) return null;
                samples=ConvertPositionItems(live.CarCoordinates);
            }
            else
            {
                JObject source=ReadRecord(record.GetBytes());
                if (!AcceptMetadata(source,anonymousOk)) return null;
                samples=ParseSamples(source);
            }
            if (samples==null || samples.Count<24 || !CoversLap(samples)) return null;
            TrackPoint[] points=CompilePoints(samples,autoRotate);
            if (points==null) return null;
            // Metadata-free cloud records can be rewrapped in a different InstanceId.
            bool anonymous=live==null || (string.IsNullOrEmpty(live.TrackName) && string.IsNullOrEmpty(live.TrackDisplayName));
            if (anonymous && _lastActivePoints!=null && !string.Equals(_lastActiveKey,trackKey,StringComparison.OrdinalIgnoreCase)
                && SamePoints(points,_lastActivePoints)) return null;
            if (_currentMap!=null && _currentMap.Source=="SimHub Active Map" && SamePoints(points,_currentMap.Points)) return _currentMap;
            _lastActiveKey=trackKey;
            _lastActiveRecordId=id;
            _lastActivePointCount=live!=null && live.CarCoordinates!=null ? live.CarCoordinates.Count : samples.Count;
            _lastActivePoints=points;
            return new CompiledTrackMap(trackId,trackKey,displayName,"SimHub Active Map",isSpaGp,points,++_revision);
        }

        private static bool SamePoints(TrackPoint[] a,TrackPoint[] b)
        {
            if (a.Length!=b.Length) return false;
            for (int i=0;i<a.Length;i++) if (a[i].X!=b[i].X || a[i].Y!=b[i].Y) return false;
            return true;
        }

        private bool AcceptMetadata(JObject obj,bool allowAnonymous)
        {
            return obj!=null && _identity.AcceptRecord((string)obj["GameCode"],(string)obj["TrackName"],
                (string)obj["TrackDisplayName"],(string)obj["TrackConfig"],(double?)obj["ReportedTrackLength"]??0,allowAnonymous);
        }

        private static bool CoversLap(List<RawSample> samples)
        {
            // Don't close an incomplete live map with a long straight over the unobserved part.
            var seen=new bool[32]; int count=0;
            foreach(var pt in samples)
            {
                double p=NormalizeProgress(pt.P);
                if (p<0) continue;
                int bin=Math.Min(31,(int)(32*p));
                if (!seen[bin]) { seen[bin]=true;count++; }
            }
            if (count<24) return false;
            for (int i=0;i<32;i++) if (!seen[i] && !seen[(i+1)%32]) return false;
            return true;
        }

        private static List<RawSample> ConvertPositionItems(List<PositionItem> items)
        {
            List<RawSample> result = new List<RawSample>(items.Count);
            for (int i = 0; i < items.Count; i++)
            {
                PositionItem item = items[i];
                if (item == null || item.Value == null || item.Value.Length < 3) continue;
                double x = item.Value[0];
                double z = item.Value[2];
                double p = item.TrackPositionPercent;
                if (!IsFinite(x) || !IsFinite(z)) continue;
                if (!IsFinite(p)) p = 0.0;
                result.Add(new RawSample { X = x, Z = z, P = p });
            }
            return result;
        }

        public static CompiledTrackMap CompileFromShtlFile(string filePath, int trackId, string displayName,
            string source, bool isSpaGp, bool autoRotate, int revision)
        {
            byte[] bytes = File.ReadAllBytes(filePath);
            List<RawSample> samples = ParseSamples(ReadRecord(bytes));
            if (samples == null || samples.Count < 16) return null;
            TrackPoint[] pts = CompilePoints(samples, autoRotate);
            if (pts == null || pts.Length != SampleCount) return null;
            return new CompiledTrackMap(trackId, filePath, displayName, source, isSpaGp, pts, revision);
        }

        // Imports metadata and the matching path as one unit. A filename is the only
        // available identifier for some cloud records. Never match just a layout suffix.
        internal static PitwallCircuit ReadLocalCircuit(string path,bool cloud)
        {
            var file=new FileInfo(path);
            if (file.Length<20 || file.Length>16*1024*1024) return null;
            var obj=ReadRecord(File.ReadAllBytes(path));
            if (obj==null) return null;
            string game=TrackIdentity.Key((string)obj["GameCode"]);
            if (game.Length!=0 && game!="iracing") return null;
            string stem=Path.GetFileNameWithoutExtension(path);
            if (cloud) stem=TrackIdentity.WithoutLength(stem);
            string track=((string)obj["TrackName"]??"").Trim(), config=((string)obj["TrackConfig"]??"").Trim();
            string key=TrackIdentity.Key(stem);
            if (track.Length==0)
            {
                track=stem;
                if (config=="" && CircuitLibrary.FindPath(stem,"")==null)
                {
                    int dash=stem.LastIndexOf('-');
                    if (dash>0 && dash<stem.Length-1)
                    {
                        string prefix=stem.Substring(0,dash).Trim(), suffix=stem.Substring(dash+1).Trim();
                        if (CircuitLibrary.FindPath(prefix,suffix)!=null || TrackIdentity.Key(prefix).EndsWith(TrackIdentity.Key(suffix),StringComparison.Ordinal))
                        { track=prefix;config=suffix; }
                    }
                }
            }
            else if (key!=TrackIdentity.Key(track) && key!=TrackIdentity.Key(track+config) &&
                key!=TrackIdentity.Key((string)obj["TrackDisplayName"])) return null;
            var samples=ParseSamples(obj);
            if (samples==null || !CoversLap(samples)) return null;
            var points=CompilePoints(samples,false);
            int meters=(int)Math.Round((double?)obj["ReportedTrackLength"]??0);
            if (meters<0 || meters>500000) return null;
            int id;
            if (!int.TryParse((string)(obj["TrackID"]??obj["TrackId"]),out id) || id<1 || id>9999999) id=0;
            var c=PitwallCircuit.FromLocal(id,track,track,config,meters,cloud ? "SimHub Cloud Cache" : "SimHub Disk Cache",points);
            if (c!=null) c.RealLayout=config;
            return c;
        }

        private static JObject ReadRecord(byte[] bytes)
        {
            if (bytes == null || bytes.Length < 2) return null;
            string json;
            if (bytes[0] == 0x1F && bytes[1] == 0x8B)
            {
                using (MemoryStream ms = new MemoryStream(bytes))
                using (GZipStream gz = new GZipStream(ms, CompressionMode.Decompress))
                using (StreamReader sr = new StreamReader(gz, Encoding.UTF8))
                {
                    var text=new StringBuilder();
                    var chars=new char[8192];
                    int read;
                    while ((read=sr.Read(chars,0,chars.Length))>0)
                    {
                        if (text.Length+read>24*1024*1024) return null;
                        text.Append(chars,0,read);
                    }
                    json=text.ToString();
                }
            }
            else
            {
                json = Encoding.UTF8.GetString(bytes);
            }

            if (string.IsNullOrWhiteSpace(json)) return null;
            return JObject.Parse(json);
        }

        private static List<RawSample> ParseSamples(JObject root)
        {
            if (root==null) return null;
            JArray coords = root["CarCoordinates"] as JArray;
            if (coords == null || coords.Count < 16) return null;

            List<RawSample> list = new List<RawSample>(coords.Count);
            for (int i = 0; i < coords.Count; i++)
            {
                JObject pt = coords[i] as JObject;
                if (pt == null) continue;
                JArray val = pt["Value"] as JArray;
                if (val == null || val.Count < 3) continue;
                double x = val[0].Value<double>();
                double z = val[2].Value<double>();
                double p = 0.0;
                JToken pTok = pt["p"] ?? pt["TrackPositionPercent"];
                if (pTok != null && pTok.Type != JTokenType.Null)
                {
                    p = pTok.Value<double>();
                }
                if (!IsFinite(x) || !IsFinite(z)) continue;
                if (!IsFinite(p)) p = 0.0;
                list.Add(new RawSample { X = x, Z = z, P = p });
            }
            return list;
        }

        private CompiledTrackMap TryLoadFromDiskCache(string gameName, string trackKey, string displayName,
                                                       int numericTrackId, bool isSpaGp, bool autoRotate)
        {
            if (string.IsNullOrEmpty(_simHubRoot) || string.IsNullOrWhiteSpace(gameName) ||
                gameName=="." || gameName==".." || gameName.IndexOfAny(Path.GetInvalidFileNameChars())>=0) return null;
            foreach(string folder in new[]{"MapRecords","MapRecordsCloud"})
            {
                string directory=Path.Combine(_simHubRoot,"PluginsData",gameName,folder);
                if (!Directory.Exists(directory)) continue;
                string[] files;
                try { files=Directory.GetFiles(directory,"*.shtl"); }
                catch { continue; }
                foreach(string file in files)
                {
                    // Cloud filenames end with the recorded length. The rest must
                    // still match the exact layout; "Grand Prix" alone never qualifies.
                    if (!_identity.Filename(Path.GetFileNameWithoutExtension(file),folder=="MapRecordsCloud")) continue;
                    try
                    {
                        JObject obj=ReadRecord(File.ReadAllBytes(file));
                        if (!AcceptMetadata(obj,true)) continue;
                        var samples=ParseSamples(obj);
                        if (samples==null || samples.Count<16) continue;
                        var points=CompilePoints(samples,autoRotate);
                        if (points!=null)
                            return new CompiledTrackMap(numericTrackId,trackKey,displayName,"SimHub Disk Cache",isSpaGp,points,++_revision);
                    }
                    catch { /* A damaged or locked local file must not shadow a valid cloud copy. */ }
                }
            }
            return null;
        }

        public static double PlayerProgress(StatusDataBase data)
        {
            double p=NormalizeProgress(data.TrackPositionPercent);
            double meters=data.ReportedTrackLength>0 ? data.ReportedTrackLength : data.TrackLength;
            double distance=data.TrackPositionMeters;
            if (meters>=100 && IsFinite(distance) && distance>0 && distance<=meters && (p<=0 || data.TrackPositionPercent>1.001))
                return distance/meters;
            return p;
        }

        private static bool ValidPosition(double[] coord)
        {
            return coord!=null && coord.Length>=3 && IsFinite(coord[0]) && IsFinite(coord[2]) &&
                   (Math.Abs(coord[0])>1e-6 || Math.Abs(coord[2])>1e-6);
        }

        private void TryRecordLiveCoordinate(StatusDataBase newData, string trackKey, string displayName,
            int numericTrackId, bool isSpaGp, bool autoRotate)
        {
            if (!IsFinite(newData.SpeedKmh) || newData.SpeedKmh<5 || newData.IsInPit>0 || newData.IsInPitLane>0) return;
            double p=PlayerProgress(newData);
            if (p<0) return;
            // Keep the coordinate system fixed for the entire trace.
            if (_liveFilledCount==0) _useRelative=!ValidPosition(newData.CarCoordinates);
            double[] coords=_useRelative ? newData.RelativeCarCoordinates : newData.CarCoordinates;
            if (!ValidPosition(coords)) return;
            int bucket=Math.Min(SampleCount-1,(int)Math.Floor(p*SampleCount));
            bool added=!_liveFilled[bucket];
            if (added) { _liveFilled[bucket]=true; _liveFilledCount++; }
            _liveBuckets[bucket]=new RawSample { X=coords[0], Z=coords[2], P=p };
            if (_liveFilledCount<SampleCount*4/5 || (!added && (DateTime.UtcNow-_lastLiveCompileUtc).TotalSeconds<2)) return;
            // Include the start/finish wrap when looking for gaps.
            for (int i=0,gap=0;i<SampleCount+8;i++)
            {
                gap=_liveFilled[i%SampleCount] ? 0 : gap+1;
                if (gap>8) return;
            }
            _lastLiveCompileUtc=DateTime.UtcNow;
            var collected=new List<RawSample>(_liveFilledCount);
            for(int i=0;i<SampleCount;i++) if (_liveFilled[i]) collected.Add(_liveBuckets[i]);
            TrackPoint[] pts=CompilePoints(collected,autoRotate);
            if (pts==null) return;
            _learned[trackKey+(autoRotate?"|rotate":"|fixed")]=pts;
            _currentMap=new CompiledTrackMap(numericTrackId,trackKey,displayName,"Live Recorded",isSpaGp,pts,++_revision);
        }

        public static double NormalizeProgress(double raw)
        {
            if (!IsFinite(raw) || raw < 0.0) return -1.0;
            if (raw > 1.001 && raw <= 100.0) raw /= 100.0;
            if (raw < 0.0) raw = 0.0;
            if (raw > 1.0) raw = raw - Math.Floor(raw);
            return raw;
        }

        internal static TrackPoint[] CompilePoints(List<RawSample> input, bool autoRotate)
        {
            if (input == null || input.Count < 16) return null;

            // Filter exact origin glitches if track is away from origin
            List<RawSample> clean = new List<RawSample>(input.Count);
            int nonOrigin = 0;
            for (int i = 0; i < input.Count; i++)
            {
                if (Math.Abs(input[i].X) > 1e-4 || Math.Abs(input[i].Z) > 1e-4) nonOrigin++;
            }
            bool dropOrigin = nonOrigin > input.Count / 2;
            for (int i = 0; i < input.Count; i++)
            {
                RawSample s = input[i];
                if (!IsFinite(s.X) || !IsFinite(s.Z)) continue;
                if (dropOrigin && Math.Abs(s.X) < 1e-4 && Math.Abs(s.Z) < 1e-4) continue;
                double p = NormalizeProgress(s.P);
                clean.Add(new RawSample { X = s.X, Z = s.Z, P = p >= 0.0 ? p : 0.0 });
            }
            if (clean.Count < 16) return null;

            // Check whether TrackPositionPercent spans the lap
            double minP = double.MaxValue, maxP = double.MinValue;
            for (int i = 0; i < clean.Count; i++)
            {
                if (clean[i].P < minP) minP = clean[i].P;
                if (clean[i].P > maxP) maxP = clean[i].P;
            }
            bool hasValidProgress = (maxP - minP) >= 0.65;

            double[] sampledX = new double[SampleCount];
            double[] sampledZ = new double[SampleCount];

            if (hasValidProgress)
            {
                clean.Sort(delegate(RawSample a, RawSample b) { return a.P.CompareTo(b.P); });

                // Deduplicate very close p values
                List<RawSample> dedup = new List<RawSample>(clean.Count);
                for (int i = 0; i < clean.Count; i++)
                {
                    if (dedup.Count == 0 || clean[i].P - dedup[dedup.Count - 1].P >= 0.00015)
                        dedup.Add(clean[i]);
                }
                if (dedup.Count < 16) dedup = clean;

                int n = dedup.Count;
                for (int k = 0; k < SampleCount; k++)
                {
                    double targetP = (double)k / SampleCount;
                    InterpolateByProgress(dedup, n, targetP, out sampledX[k], out sampledZ[k]);
                }
            }
            else
            {
                // Fallback: resample uniformly by cumulative 2D arc length
                double[] cum = new double[clean.Count];
                cum[0] = 0.0;
                for (int i = 1; i < clean.Count; i++)
                {
                    double dx = clean[i].X - clean[i - 1].X;
                    double dz = clean[i].Z - clean[i - 1].Z;
                    cum[i] = cum[i - 1] + Math.Sqrt(dx * dx + dz * dz);
                }
                double totalLen = cum[clean.Count - 1];
                if (totalLen < 1.0) return null;

                int idx = 0;
                for (int k = 0; k < SampleCount; k++)
                {
                    double targetDist = totalLen * k / SampleCount;
                    while (idx + 1 < clean.Count && cum[idx + 1] < targetDist) idx++;
                    int next = Math.Min(idx + 1, clean.Count - 1);
                    double seg = cum[next] - cum[idx];
                    double t = seg > 1e-6 ? (targetDist - cum[idx]) / seg : 0.0;
                    sampledX[k] = clean[idx].X + t * (clean[next].X - clean[idx].X);
                    sampledZ[k] = clean[idx].Z + t * (clean[next].Z - clean[idx].Z);
                }
            }

            // Determine bounding box and optimal landscape orientation
            double minX = double.MaxValue, maxX = double.MinValue;
            double minZ = double.MaxValue, maxZ = double.MinValue;
            for (int k = 0; k < SampleCount; k++)
            {
                if (sampledX[k] < minX) minX = sampledX[k];
                if (sampledX[k] > maxX) maxX = sampledX[k];
                if (sampledZ[k] < minZ) minZ = sampledZ[k];
                if (sampledZ[k] > maxZ) maxZ = sampledZ[k];
            }
            double spanX = maxX - minX;
            double spanZ = maxZ - minZ;
            if (spanX < 1e-3 && spanZ < 1e-3) return null;

            bool rotate90 = autoRotate && (spanZ > spanX * 1.05);

            double[] uArr = new double[SampleCount];
            double[] vArr = new double[SampleCount];
            double minU = double.MaxValue, maxU = double.MinValue;
            double minV = double.MaxValue, maxV = double.MinValue;

            for (int k = 0; k < SampleCount; k++)
            {
                // When rotating portrait circuits (spanZ > spanX), use (u = Z, v = -X)
                // which matches the original Spa 2024 GP orientation in spa_trace.inc.
                double u = rotate90 ? sampledZ[k] : sampledX[k];
                double v = rotate90 ? -sampledX[k] : sampledZ[k];
                uArr[k] = u;
                vArr[k] = v;
                if (u < minU) minU = u;
                if (u > maxU) maxU = u;
                if (v < minV) minV = v;
                if (v > maxV) maxV = v;
            }

            double spanU = Math.Max(1e-3, maxU - minU);
            double spanV = Math.Max(1e-3, maxV - minV);
            double scale = Math.Min(CanvasWidth / spanU, CanvasHeight / spanV);
            double offsetU = (CanvasWidth - spanU * scale) * 0.5;
            double offsetV = (CanvasHeight - spanV * scale) * 0.5;

            TrackPoint[] pts = new TrackPoint[SampleCount];
            for (int k = 0; k < SampleCount; k++)
            {
                int px = (int)Math.Round(offsetU + (uArr[k] - minU) * scale);
                int py = (int)Math.Round(offsetV + (vArr[k] - minV) * scale);
                if (px < 0) px = 0;
                if (px > CanvasWidth) px = CanvasWidth;
                if (py < 0) py = 0;
                if (py > CanvasHeight) py = CanvasHeight;
                pts[k] = new TrackPoint(px, py);
            }
            return pts;
        }

        private static void InterpolateByProgress(List<RawSample> sorted, int n, double targetP,
            out double outX, out double outZ)
        {
            if (targetP <= sorted[0].P || targetP >= sorted[n - 1].P)
            {
                // Wrap seamlessly across start/finish line (p = 1.0 -> 0.0)
                RawSample a = sorted[n - 1];
                RawSample b = sorted[0];
                double span = (1.0 - a.P) + b.P;
                double delta = targetP >= a.P ? (targetP - a.P) : ((1.0 - a.P) + targetP);
                double t = span > 1e-6 ? delta / span : 0.0;
                if (t < 0.0) t = 0.0;
                if (t > 1.0) t = 1.0;
                outX = a.X + t * (b.X - a.X);
                outZ = a.Z + t * (b.Z - a.Z);
                return;
            }

            int lo = 0, hi = n - 1;
            while (hi - lo > 1)
            {
                int mid = (lo + hi) >> 1;
                if (sorted[mid].P <= targetP) lo = mid;
                else hi = mid;
            }
            RawSample p0 = sorted[lo];
            RawSample p1 = sorted[hi];
            double seg = p1.P - p0.P;
            double frac = seg > 1e-6 ? (targetP - p0.P) / seg : 0.0;
            outX = p0.X + frac * (p1.X - p0.X);
            outZ = p0.Z + frac * (p1.Z - p0.Z);
        }

        private static bool IsFinite(double v)
        {
            return !double.IsNaN(v) && !double.IsInfinity(v);
        }
    }
}
