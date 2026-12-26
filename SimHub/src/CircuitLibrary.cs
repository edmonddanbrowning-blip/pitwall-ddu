using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using GameReaderCommon;
using Newtonsoft.Json;

namespace WaveshareRaceDisplay
{
    // Geometry only. Never appends to, changes or replaces SimHub's own map database.
    public sealed class PitwallCircuit
    {
        public int Id { get; set; }
        public string Path { get; set; }
        public string Venue { get; set; }
        public string Layout { get; set; }
        public string Name { get; set; }
        public int Meters { get; set; }
        public string Source { get; set; }
        public bool Open { get; set; }
        public string[] Aliases { get; set; }
        internal string SearchKey;
        [JsonProperty("points")] internal int[] Coordinates { get; set; }
        public string Title { get { return Name+"   ·   #"+Id.ToString(CultureInfo.InvariantCulture); } }
        public override string ToString() { return Title; }

        internal bool Local { get { return Source=="iRacing IBT" || Source=="SimHub Disk Cache" || Source=="SimHub Cloud Cache" || Source=="Live Recorded" || Source=="Pitwall Local File"; } }
        internal string LocalKey,RealLayout;
        internal bool Synthetic;
        internal static PitwallCircuit FromLocal(int id,string path,string venue,string layout,int meters,string source,TrackPoint[] points)
        {
            if (points==null || points.Length!=256 || string.IsNullOrWhiteSpace(path)) return null;
            layout=layout??"";
            string originalLayout=layout;
            string key=TrackIdentity.Key(path);
            if (key=="") return null;
            var known=id>0 ? CircuitLibrary.Find(id) : CircuitLibrary.FindPath(path,layout);
            if (known!=null && meters>0 && Math.Abs(known.Meters-meters)>Math.Max(100,known.Meters*.075))
            {
                if (id>0) return null;
                known=null;
            }
            if (known!=null)
            {
                id=known.Id;
                if (string.IsNullOrWhiteSpace(venue) || TrackIdentity.Key(venue)==key) venue=known.Venue;
                if (layout=="" || !string.IsNullOrWhiteSpace(known.Layout)) layout=known.Layout;
                if (meters<=0) meters=known.Meters;
            }
            if (string.IsNullOrWhiteSpace(venue)) venue=path;
            string name=venue;
            if (layout.Length>0 && !TrackIdentity.Key(venue).EndsWith(TrackIdentity.Key(layout),StringComparison.Ordinal))
                name+=" - "+layout;
            if (known!=null) name=known.Name;
            bool generated=id<=0;
            if (generated) id=TrackMapService.ComputeTrackId("IRacingLocal",key,TrackIdentity.Key(layout),"") | 0x40000000;
            int minX=1000,maxX=0,minY=628,maxY=0;
            foreach(var p in points) { minX=Math.Min(minX,p.X); maxX=Math.Max(maxX,p.X); minY=Math.Min(minY,p.Y); maxY=Math.Max(maxY,p.Y); }
            double size=Math.Max(maxX-minX,maxY-minY);
            if (size<12 || minX==maxX || minY==maxY) return null;
            int[] coords=new int[512];
            for(int i=0;i<256;i++)
            {
                coords[2*i]=(int)Math.Round(12000.0*(points[i].X-minX)/size);
                coords[2*i+1]=(int)Math.Round(12000.0*(points[i].Y-minY)/size);
            }
            int dx=points[255].X-points[0].X,dy=points[255].Y-points[0].Y;
            return new PitwallCircuit { Id=id, Path=path, Venue=venue, Name=name, Layout=layout, Meters=meters,
                Source=source, Open=dx*dx+dy*dy>40000, Coordinates=coords, Synthetic=generated,
                LocalKey=key, RealLayout=originalLayout, SearchKey=TrackIdentity.Key(name+" "+path+" "+layout) };
        }

        public CompiledTrackMap Compile(int wireId, string display, bool rotate, int revision)
        {
            var points=new TrackPoint[TrackMapService.SampleCount];
            if (Coordinates==null || Coordinates.Length!=2*points.Length) return null;
            int w=0,h=0;
            for(int i=0;i<Coordinates.Length;i+=2) {
                w=Math.Max(w,Coordinates[i]);
                h=Math.Max(h,Coordinates[i+1]);
            }
            if (Math.Max(w,h)!=12000) return null;
            bool turn=rotate && h>1.05*w;
            double width=turn ? h : w, height=turn ? w : h;
            double scale=Math.Min(1000.0/Math.Max(width,1),628.0/Math.Max(height,1));
            for(int i=0;i<points.Length;i++)
            {
                int x=Coordinates[2*i],y=Coordinates[2*i+1];
                double u=turn ? y : x, v=turn ? w-x : y;
                points[i]=new TrackPoint((int)Math.Round(500+scale*(u-width*.5)),(int)Math.Round(314+scale*(v-height*.5)));
            }
            var compiled=new CompiledTrackMap(wireId,Path,display,Local ? Source : "Pitwall iRacing",Id==523,points,revision);
            compiled.LibraryId=Id;
            return compiled;
        }
    }

    public static class CircuitLibrary
    {
        private static readonly Dictionary<int,PitwallCircuit> ByNumber=new Dictionary<int,PitwallCircuit>();
        private static readonly Dictionary<string,PitwallCircuit> ByPath=new Dictionary<string,PitwallCircuit>();
        private static readonly Dictionary<string,PitwallCircuit> ByLabel=new Dictionary<string,PitwallCircuit>();
        private static readonly List<PitwallCircuit> Entries=new List<PitwallCircuit>();
        static CircuitLibrary()
        {
            using(var input=typeof(CircuitLibrary).Assembly.GetManifestResourceStream("WaveshareRaceDisplay.iracing.json.gz"))
            using(var zip=new GZipStream(input,CompressionMode.Decompress))
            using(var reader=new StreamReader(zip))
            using(var json=new JsonTextReader(reader))
            {
                var records=new JsonSerializer().Deserialize<PitwallCircuit[]>(json);
                foreach(var item in records)
                {
                    if (item.Id<1 || item.Coordinates==null || item.Coordinates.Length!=512) continue;
                    string path=TrackIdentity.Key(item.Path);
                    ByNumber.Add(item.Id,item);
                    ByPath.Add(path,item);
                    Index(item.Name,item);
                    if(item.Aliases!=null) foreach(string name in item.Aliases) Index(name,item);
                    item.SearchKey=TrackIdentity.Key(item.Name+" "+item.Path+" "+item.Layout);
                    Entries.Add(item);
                }
            }
            Entries.Sort(delegate(PitwallCircuit a,PitwallCircuit b){
                int cmp=string.Compare(a.Name,b.Name,StringComparison.OrdinalIgnoreCase);
                return cmp!=0 ? cmp : a.Id.CompareTo(b.Id);
            });
        }
        private static void Index(string label,PitwallCircuit item)
        {
            string key=TrackIdentity.Key(label);
            if (key=="") return;
            PitwallCircuit previous;
            if (ByLabel.TryGetValue(key,out previous) && previous!=item) ByLabel[key]=null;
            else ByLabel[key]=item;
        }

        public static int Count { get { return Entries.Count; } }
        public static PitwallCircuit Find(int id)
        {
            PitwallCircuit entry;
            return ByNumber.TryGetValue(id,out entry) ? entry : null;
        }
        internal static PitwallCircuit FindPath(string path,string layout)
        {
            string key=TrackIdentity.Key(path),cfg=TrackIdentity.Key(layout);
            if (key.Length==0) return null;
            PitwallCircuit entry;
            if (cfg!="" && ByPath.TryGetValue(key+cfg,out entry)) return entry;
            if (ByPath.TryGetValue(key,out entry))
            {
                string original=TrackIdentity.Key(entry.Layout);
                if (cfg=="" || original==cfg || key.EndsWith(cfg,StringComparison.Ordinal) ||
                    (cfg=="grandprix" && (original=="grandprixpits" || original=="gp")) ||
                    (cfg=="gp" && (original=="grandprix" || original=="grandprixpits")) ||
                    (cfg.Length>=3 && (original==cfg+"course" || original==cfg+"circuit"))) return entry;
            }
            if (ByLabel.TryGetValue(key+cfg,out entry) && entry!=null) return entry;
            return null;
        }

        private static readonly Dictionary<string,string> Shortcuts = new Dictionary<string,string>
        {
            {"斯帕","spa"},{"纽北","nordschleife"},{"纽博格林","nurburgring"},{"铃鹿","suzuka"},{"蒙扎","monza"},
            {"勒芒","lemans"},{"富士","fuji"},{"筑波","tsukuba"},{"冈山","okayama"},{"银石","silverstone"},
            {"夏洛特","charlotte"},{"墨西哥城","mexicocity"},{"维吉尼亚","virginia"},{"保罗里卡尔","paulricard"},
            {"戴通纳","daytona"},{"代托纳","daytona"},{"巴塞罗那","barcelona"},{"红牛环","redbullring"},
            {"伊莫拉","imola"},{"巴瑟斯特","bathurst"},{"拉古纳","lagunaseca"},{"美洲赛道","cota"},
            {"美国之路","roadamerica"},{"奥顿公园","oulton"},{"蒙特雷","lagunaseca"},{"华盛顿山","mtwashington"},
            {"霍根海姆","hockenheim"},{"迈阿密","miami"},{"赞德沃特","zandvoort"}
        };
        private static bool ContainsTerm(PitwallCircuit item,string part)
        {
            // Short names must not straddle two words ("Motorsports Park" is not Spa).
            if (part=="spa")
                return item.Path.StartsWith("spa ",StringComparison.OrdinalIgnoreCase) || item.SearchKey.Contains("spafrancorchamps");
            if (part=="nordschleife" && item.SearchKey.Contains("nurburgringcombined")) return true;
            if (part=="gp" && item.SearchKey.Contains("grandprix")) return true;
            return item.SearchKey.Contains(part) || item.Id.ToString(CultureInfo.InvariantCulture).Contains(part);
        }

        public static List<PitwallCircuit> Search(string query)
        {
            return Filter(Entries,query);
        }
        internal static List<PitwallCircuit> Filter(List<PitwallCircuit> source,string query)
        {
            var list=new List<PitwallCircuit>();
            query=(query??"").Trim().Replace("·","").Replace("＃","#");
            foreach(var pair in Shortcuts)
                if (query.Contains(pair.Key)) query=query.Replace(pair.Key,pair.Value+" ");
            string q=TrackIdentity.Key(query);
            int id;
            if (int.TryParse(q,out id))
            {
                var exact=source.Find(c=>c.Id==id);
                if (exact!=null) list.Add(exact);
            }
            if (query.StartsWith("#",StringComparison.Ordinal) && id>0) return list;
            string[] terms=(query??"").Split(new[]{' ','-','/','\\','_'},StringSplitOptions.RemoveEmptyEntries);
            for(int i=0;i<terms.Length;i++) terms[i]=TrackIdentity.Key(terms[i]);
            foreach(var item in source)
            {
                if (item.Id==id) continue;
                bool hit=true;
                foreach(string part in terms)
                    if (!ContainsTerm(item,part)) { hit=false;break; }
                if (hit) list.Add(item);
            }
            return list;
        }

        public static PitwallCircuit Match(string game,StatusDataBase data,int rawId)
        {
            if (!string.Equals(game,"IRacing",StringComparison.OrdinalIgnoreCase) || data==null) return null;
            string path=TrackIdentity.Key(data.TrackId), name=TrackIdentity.Key(data.TrackName);
            string cfg=TrackIdentity.Key(data.TrackConfig);
            PitwallCircuit entry;
            int num;
            // An explicit but not-yet-indexed TrackID must not silently use another year's layout.
            if (int.TryParse(data.TrackId,out num) && num>0) return Find(num);
            if (rawId>0) return Find(rawId);
            entry=FindPath(path,cfg);
            if (entry!=null) return entry;
            // SimHub's iRacing reader sometimes places TrackName (the directory)
            // in TrackName instead of TrackId. Avoid guessing a configuration by venue.
            entry=FindPath(name,cfg);
            if (entry!=null) return entry;
            if (ByLabel.TryGetValue(TrackIdentity.Key(data.TrackNameWithConfig),out entry)) return entry;
            if (cfg.Length>0 && ByLabel.TryGetValue(name+cfg,out entry)) return entry;
            if (cfg=="" && ByLabel.TryGetValue(name,out entry)) return entry;
            return null;
        }
    }
}
