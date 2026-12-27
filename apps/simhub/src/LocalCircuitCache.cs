using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using GameReaderCommon;
using Newtonsoft.Json;

namespace WaveshareRaceDisplay
{
    // Replace a complete, read-only index at once. The WPF, HTTP and game threads
    // never wait for a .shtl file to open or for a disk-telemetry recording to finish.
    public sealed class CircuitIndex
    {
        private readonly Dictionary<int,PitwallCircuit> _id=new Dictionary<int,PitwallCircuit>();
        private readonly Dictionary<string,PitwallCircuit> _layout=new Dictionary<string,PitwallCircuit>();
        private readonly List<PitwallCircuit> _local=new List<PitwallCircuit>();
        private readonly List<PitwallCircuit> _all=new List<PitwallCircuit>();
        internal static readonly CircuitIndex Default=new CircuitIndex(new List<PitwallCircuit>());
        public int Count { get { return _all.Count; } }
        public int LocalCount { get { return _local.Count; } }
        public int IbtCount { get; private set; }
        public int Version { get; internal set; }

        internal CircuitIndex(List<PitwallCircuit> sources)
        {
            // Callers supply routes in priority order. Merge duplicates by the
            // actual numeric TrackID, or an exact directory/configuration pair.
            foreach(var route in sources)
            {
                if (route==null || _id.ContainsKey(route.Id)) continue;
                string key=route.LocalKey+TrackIdentity.Key(route.RealLayout);
                if (route.Synthetic && _layout.ContainsKey(key)) continue;
                _id.Add(route.Id,route);
                _local.Add(route);
                if (route.Source=="iRacing IBT") IbtCount++;
                AddKey(key,route);
                AddKey(route.LocalKey+TrackIdentity.Key(route.Layout),route);
                AddKey(TrackIdentity.Key(route.Name),route);
                if (string.IsNullOrEmpty(route.RealLayout) || route.LocalKey.EndsWith(TrackIdentity.Key(route.RealLayout),StringComparison.Ordinal))
                    AddKey(route.LocalKey,route);
            }
            Comparison<PitwallCircuit> sort=delegate(PitwallCircuit a,PitwallCircuit b)
            {
                int byName=string.Compare(a.Name,b.Name,StringComparison.OrdinalIgnoreCase);
                return byName==0 ? a.Id.CompareTo(b.Id) : byName;
            };
            _local.Sort(sort);
            _all.AddRange(_local);
            foreach(var c in CircuitLibrary.Search(""))
                if (!_id.ContainsKey(c.Id)) _all.Add(c);
            _all.Sort(sort);
        }
        private void AddKey(string key,PitwallCircuit circuit)
        {
            if (key.Length==0) return;
            PitwallCircuit prior;
            if (_layout.TryGetValue(key,out prior) && prior!=circuit) _layout[key]=null;
            else _layout[key]=circuit;
        }
        public List<PitwallCircuit> Search(string query,bool localOnly)
        {
            return CircuitLibrary.Filter(localOnly ? _local : _all,query);
        }
        public PitwallCircuit Find(int id)
        {
            PitwallCircuit c;
            return _id.TryGetValue(id,out c) ? c : CircuitLibrary.Find(id);
        }
        internal PitwallCircuit Match(StatusDataBase frame,int wireId)
        {
            PitwallCircuit c;
            if (_id.TryGetValue(wireId,out c))
            {
                double length=frame.ReportedTrackLength>0 ? frame.ReportedTrackLength : frame.TrackLength;
                if (length>100 && c.Meters>100 && Math.Abs(length-c.Meters)>Math.Max(100,c.Meters*.075)) return null;
                return c;
            }
            // A new SDK ID may correspond to an exact local map lacking a numeric ID.
            // Never substitute a different known SDK layout on the strength of a name.
            string cfg=TrackIdentity.Key(frame.TrackConfig);
            if ((!_layout.TryGetValue(TrackIdentity.Key(frame.TrackId)+cfg,out c) || c==null) &&
                (!_layout.TryGetValue(TrackIdentity.Key(frame.TrackName)+cfg,out c) || c==null)) return null;
            if (wireId>0 && wireId<=9999999 && (!c.Synthetic || CircuitLibrary.Find(wireId)!=null)) return null;
            double reported=frame.ReportedTrackLength>0 ? frame.ReportedTrackLength : frame.TrackLength;
            return reported>100 && c.Meters>100 && Math.Abs(reported-c.Meters)>Math.Max(100,c.Meters*.075) ? null : c;
        }
    }

    public sealed class LocalCircuitCache : IDisposable
    {
        private readonly string _root,_telemetry,_indexFile;
        private readonly ManualResetEvent _stop=new ManualResetEvent(false);
        private Thread _thread;
        private volatile CircuitIndex _current=CircuitIndex.Default;
        private volatile bool _scanning;
        private int _version;
        private bool _loaded;
        private readonly Dictionary<string,Entry> _files=new Dictionary<string,Entry>(StringComparer.OrdinalIgnoreCase);
        private Dictionary<string,IbtTrace> _saved;
        private readonly string _extraFile;
        private long _extraStamp=-1, _extraSize=-1;
        private List<PitwallCircuit> _extra=new List<PitwallCircuit>();
        private sealed class Entry
        {
            internal long Stamp,Size;
            internal string Fingerprint;
            internal PitwallCircuit Map;
            internal IbtTrace Trace;
        }

        public LocalCircuitCache(string simHubRoot,string telemetry,string indexFile)
        {
            _root=simHubRoot??"";
            _telemetry=telemetry??"";
            _indexFile=indexFile??"";
            if (_indexFile!="")
                _extraFile=Path.Combine(Path.GetDirectoryName(Path.GetFullPath(_indexFile)),"extra-circuits.json.gz");
        }
        public CircuitIndex Current { get { return _current; } }
        public bool Scanning { get { return _scanning; } }
        public void Start()
        {
            if (_thread!=null) return;
            _thread=new Thread(Worker) { IsBackground=true,Name="Pitwall.LocalMaps",Priority=ThreadPriority.BelowNormal };
            _thread.Start();
        }
        private void Worker()
        {
            do
            {
                try { Refresh(); }
                catch (Exception) { /* Keep the last complete snapshot while a directory is unavailable. */ }
            } while (!_stop.WaitOne(5000));
        }
        public void Dispose()
        {
            _stop.Set();
            if (_thread==null || _thread.Join(1500)) _stop.Dispose();
        }

        private static void Collect(string directory,string pattern,List<FileInfo> files)
        {
            if (string.IsNullOrWhiteSpace(directory) || !Directory.Exists(directory)) return;
            try
            {
                foreach(var f in new DirectoryInfo(directory).EnumerateFiles(pattern,SearchOption.TopDirectoryOnly))
                    if ((f.Attributes&FileAttributes.ReparsePoint)==0 &&
                        string.Equals(f.Extension,pattern.Substring(1),StringComparison.OrdinalIgnoreCase)) files.Add(f);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
        private static string Fingerprint(FileInfo file,SHA256 hasher)
        {
            string key=file.Name+"|"+file.LastWriteTimeUtc.Ticks.ToString(CultureInfo.InvariantCulture)+"|"+
                       file.Length.ToString(CultureInfo.InvariantCulture);
            return Convert.ToBase64String(hasher.ComputeHash(Encoding.UTF8.GetBytes(key)));
        }

        // Optional user-provided layout archive, read on the worker only. A full
        // old catalog can be copied here without replacing any built-in route.
        // Never persist imported points in the IBT index or rewrite the input.
        private bool RefreshExtras()
        {
            if (string.IsNullOrEmpty(_extraFile)) return false;
            var file=new FileInfo(_extraFile);
            bool present=file.Exists && (file.Attributes & FileAttributes.ReparsePoint)==0;
            long size=present ? file.Length : -1, stamp=present ? file.LastWriteTimeUtc.Ticks : -1;
            if (stamp==_extraStamp && size==_extraSize) return false;
            if (present && (DateTime.UtcNow-file.LastWriteTimeUtc).TotalSeconds<2) return false;
            var found=new List<PitwallCircuit>();
            if (size>0 && size<=4*1024*1024)
            {
                try
                {
                    using(var input=file.OpenRead())
                    using(var zip=new GZipStream(input,CompressionMode.Decompress))
                    using(var raw=new MemoryStream())
                    {
                        var block=new byte[16384];
                        int n;
                        while ((n=zip.Read(block,0,block.Length))>0)
                        {
                            if (raw.Length+n>8*1024*1024) throw new InvalidDataException("Layout file too large");
                            raw.Write(block,0,n);
                        }
                        raw.Position=0;
                        using(var reader=new StreamReader(raw,Encoding.UTF8))
                        using(var json=new JsonTextReader(reader) { MaxDepth=8, DateParseHandling=DateParseHandling.None })
                        {
                            var serializer=new JsonSerializer { TypeNameHandling=TypeNameHandling.None };
                            if (!json.Read() || json.TokenType!=JsonToken.StartArray)
                                throw new InvalidDataException("Expected a list of layouts");
                            var ids=new HashSet<int>();
                            while (json.Read() && json.TokenType!=JsonToken.EndArray)
                            {
                                if (json.TokenType!=JsonToken.StartObject)
                                    throw new InvalidDataException("Invalid layout");
                                var item=serializer.Deserialize<PitwallCircuit>(json);
                                if (!ValidExtra(item) || !ids.Add(item.Id)) continue;
                                item.Source="Pitwall Local File";
                                item.Layout=item.Layout??"";
                                item.LocalKey=TrackIdentity.Key(item.Path);
                                item.RealLayout=item.Layout;
                                item.SearchKey=TrackIdentity.Key(item.Name+" "+item.Path+" "+item.Layout);
                                found.Add(item);
                                if (found.Count>2000) throw new InvalidDataException("Too many layouts");
                            }
                            if (json.TokenType!=JsonToken.EndArray || json.Read())
                                throw new InvalidDataException("Incomplete layout array");
                        }
                    }
                }
                catch (InvalidDataException) { found.Clear(); }
                catch (JsonException) { found.Clear(); }
                catch (ArgumentException) { found.Clear(); }
                catch (IOException) { return false; }
                catch (UnauthorizedAccessException) { return false; }
                file.Refresh();
                if (!file.Exists || stamp!=file.LastWriteTimeUtc.Ticks || size!=file.Length) return false;
            }
            bool changed=found.Count!=0 || _extra.Count!=0;
            _extra=found;
            _extraStamp=stamp;
            _extraSize=size;
            return changed;
        }

        private static bool ValidExtra(PitwallCircuit item)
        {
            if (item==null || item.Id<=0 || item.Id>9999999 || CircuitLibrary.Find(item.Id)!=null ||
                item.Coordinates==null || item.Coordinates.Length!=512 || item.Meters<0 ||
                string.IsNullOrWhiteSpace(item.Path) || TrackIdentity.Key(item.Path)=="" ||
                string.IsNullOrWhiteSpace(item.Name) || string.IsNullOrWhiteSpace(item.Venue)) return false;
            foreach(string word in new[]{item.Path,item.Venue,item.Layout??"",item.Name})
            {
                if (word.Length>200 || word.Contains("|")) return false;
                foreach(char c in word) if (char.IsControl(c)) return false;
            }
            int minX=12000,minY=12000,maxX=0,maxY=0;
            for (int i=0;i<512;i+=2)
            {
                int x=item.Coordinates[i],y=item.Coordinates[i+1];
                if (x<0 || y<0 || x>12000 || y>12000) return false;
                minX=Math.Min(minX,x); minY=Math.Min(minY,y);
                maxX=Math.Max(maxX,x); maxY=Math.Max(maxY,y);
            }
            return minX==0 && minY==0 && maxX>0 && maxY>0 && Math.Max(maxX,maxY)==12000;
        }

        // Synchronous entry for the dedicated worker and fixture tests only.
        public void Refresh()
        {
            var files=new List<FileInfo>();
            if (_root!="")
            {
                string data=Path.Combine(_root,"PluginsData","IRacing");
                Collect(Path.Combine(data,"MapRecords"),"*.shtl",files);
                Collect(Path.Combine(data,"MapRecordsCloud"),"*.shtl",files);
            }
            int maps=files.Count;
            Collect(_telemetry,"*.ibt",files);
            var present=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            bool changed=!_loaded,write=false;
            try
            {
                if (!_loaded) { _scanning=true; _saved=LoadIndex(); }
                using(var sha=SHA256.Create())
                {
                    for(int i=0;i<files.Count;i++)
                    {
                        if (_stop.WaitOne(0)) return;
                        var f=files[i];
                        string path=f.FullName;
                        present.Add(path);
                        try
                        {
                            long size=f.Length, stamp=f.LastWriteTimeUtc.Ticks;
                            Entry prior;
                            if (_files.TryGetValue(path,out prior) && prior.Stamp==stamp && prior.Size==size) continue;
                            // Ignore files still being written. They will be reconsidered on the next scan.
                            if ((DateTime.UtcNow-f.LastWriteTimeUtc).TotalSeconds<2) continue;
                            _scanning=true;
                            var item=new Entry { Size=size,Stamp=stamp };
                            if (i<maps)
                                item.Map=TrackMapService.ReadLocalCircuit(path,string.Equals(f.Directory.Name,"MapRecordsCloud",StringComparison.OrdinalIgnoreCase));
                            else
                            {
                                item.Fingerprint=Fingerprint(f,sha);
                                if (_saved==null || !_saved.TryGetValue(item.Fingerprint,out item.Trace))
                                {
                                    item.Trace=IbtTrace.Read(path,delegate { return _stop.WaitOne(0); });
                                    write=true;
                                }
                            }
                            f.Refresh();
                            if (!f.Exists || size!=f.Length || stamp!=f.LastWriteTimeUtc.Ticks) continue;
                            _files[path]=item;
                            changed=true;
                        }
                        catch (IOException) { /* Retry files that are locked or were just moved. */ }
                        catch (Exception) { /* A malformed new file must not shadow another valid route. */
                            if (_files.Remove(path)) changed=true;
                        }
                    }
                }
                if (_stop.WaitOne(0)) return;
                foreach(string missing in new List<string>(_files.Keys))
                    if (!present.Contains(missing))
                    {
                        if (_files[missing].Fingerprint!=null) write=true;
                        _files.Remove(missing);
                        changed=true;
                    }
                if (RefreshExtras()) changed=true;
                if (changed)
                {
                    var grouped=new Dictionary<int,List<IbtTrace>>();
                    var candidates=new List<PitwallCircuit>();
                    var cloud=new List<PitwallCircuit>();
                    var entries=new List<Entry>(_files.Values);
                    entries.Sort((a,b)=>b.Stamp.CompareTo(a.Stamp));
                    foreach(var e in entries)
                    {
                        if (e.Map!=null) (e.Map.Source=="SimHub Cloud Cache" ? cloud : candidates).Add(e.Map);
                        if (e.Trace==null || e.Trace.Samples==null || e.Trace.Samples.Length==0) continue;
                        List<IbtTrace> group;
                        if (!grouped.TryGetValue(e.Trace.Id,out group)) grouped.Add(e.Trace.Id,group=new List<IbtTrace>());
                        group.Add(e.Trace);
                    }
                    var routes=new List<PitwallCircuit>();
                    foreach(var group in grouped.Values)
                    {
                        var map=IbtTrace.Merge(group);
                        if (map!=null)
                        {
                            var previous=_current.Find(map.Id);
                            if (previous!=null && previous.Source==map.Source && previous.Name==map.Name &&
                                previous.Path==map.Path && previous.Meters==map.Meters &&
                                previous.Coordinates.Length==512 && map.Coordinates.Length==512)
                            {
                                int k=0;
                                while (k<512 && previous.Coordinates[k]==map.Coordinates[k]) ++k;
                                if (k==512) map=previous;
                            }
                            routes.Add(map);
                        }
                    }
                    routes.AddRange(candidates);
                    routes.AddRange(cloud);
                    routes.AddRange(_extra);
                    var next=new CircuitIndex(routes) { Version=++_version };
                    _current=next;
                }
                if (!_loaded && _saved!=null && _saved.Count!=files.Count-maps) write=true;
                _loaded=true;
                _saved=null;
                if (write && !_stop.WaitOne(0)) SaveIndex();
            }
            finally { _scanning=false; }
        }

        // Only route samples and metadata fingerprints are stored. Never copy a .ibt,
        // its file name, a driver/session record or any original latitude/longitude.
        private Dictionary<string,IbtTrace> LoadIndex()
        {
            if (string.IsNullOrEmpty(_indexFile) || !File.Exists(_indexFile)) return null;
            try
            {
                using(var source=File.OpenRead(_indexFile))
                using(var zip=new GZipStream(source,CompressionMode.Decompress))
                using(var reader=new StreamReader(zip,Encoding.UTF8))
                using(var json=new JsonTextReader(reader))
                    return new JsonSerializer().Deserialize<Dictionary<string,IbtTrace>>(json);
            }
            catch { return null; }
        }
        private void SaveIndex()
        {
            if (string.IsNullOrEmpty(_indexFile)) return;
            string temp=_indexFile+"."+Guid.NewGuid().ToString("N")+".tmp";
            try
            {
                var all=new Dictionary<string,IbtTrace>();
                foreach(Entry e in _files.Values) if (e.Fingerprint!=null) all[e.Fingerprint]=e.Trace;
                Directory.CreateDirectory(Path.GetDirectoryName(_indexFile));
                using(var dest=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
                using(var zip=new GZipStream(dest,CompressionMode.Compress))
                using(var writer=new StreamWriter(zip,new UTF8Encoding(false)))
                using(var json=new JsonTextWriter(writer))
                    new JsonSerializer().Serialize(json,all);
                if (File.Exists(_indexFile)) File.Replace(temp,_indexFile,null);
                else File.Move(temp,_indexFile);
            }
            catch { /* Read-only profile: keep the in-memory catalog available. */ }
            finally { try { if (File.Exists(temp)) File.Delete(temp); } catch { } }
        }
    }
}
