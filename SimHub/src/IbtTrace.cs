using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;

namespace WaveshareRaceDisplay
{
    // iRacing disk SDK v2. Read the variable table, never assume vehicle-specific offsets.
    // Only the route (lap fraction and positions relative to the track) survives this reader.
    internal sealed class IbtTrace
    {
        public int Id, Meters;
        public string Path, Venue, Layout;
        public int[] Samples;

        private static bool ReadBlock(Stream s,byte[] data,int count)
        {
            int pos=0;
            while(pos<count)
            {
                int n=s.Read(data,pos,count-pos);
                if (n==0) return false;
                pos+=n;
            }
            return true;
        }
        private static int Int(byte[] data,int offset) { return BitConverter.ToInt32(data,offset); }
        private static string Get(Dictionary<string,string> fields,string key)
        {
            string value;
            return fields.TryGetValue(key,out value) ? value : "";
        }
        private static double Number(Dictionary<string,string> fields,string key)
        {
            double n;
            return double.TryParse(Get(fields,key).Split(' ')[0],NumberStyles.Float,CultureInfo.InvariantCulture,out n) ? n : double.NaN;
        }
        private static int Field(Dictionary<string,int> fields,string name)
        {
            int n;
            return fields.TryGetValue(name,out n) ? n : -1;
        }

        internal static IbtTrace Read(string file,Func<bool> cancelled)
        {
            using (var stream=new FileStream(file,FileMode.Open,FileAccess.Read,FileShare.Read|FileShare.Delete,
                                              65536,FileOptions.SequentialScan))
            {
                byte[] header=new byte[144];
                if (!ReadBlock(stream,header,144) || Int(header,0)!=2) return null;
                int yamlBytes=Int(header,16), yaml=Int(header,20), vars=Int(header,24), table=Int(header,28);
                int stride=Int(header,36), data=Int(header,52), count=Int(header,140);
                if (yamlBytes<1 || yamlBytes>8*1024*1024 || yaml<144 || yaml+(long)yamlBytes>stream.Length ||
                    table<144 || vars<3 || vars>8192 || table+144L*vars>stream.Length ||
                    data<144 || count<1 || stride<20 || stride>1048576 || data+(long)count*stride>stream.Length) return null;
                stream.Position=table;
                var row=new byte[144];
                var offsets=new Dictionary<string,int>();
                for(int i=0;i<vars;i++)
                {
                    if (!ReadBlock(stream,row,144)) return null;
                    int type=Int(row,0), offset=Int(row,4);
                    if (Int(row,8)!=1 || offset<0 || offset>stride-(type==5 ? 8 : type==1 ? 1 : 4)) continue;
                    string name=Encoding.ASCII.GetString(row,16,32).TrimEnd('\0');
                    if ((type==5 && (name=="Lat" || name=="Lon")) ||
                        (type==4 && (name=="LapDistPct" || name=="Speed")) ||
                        (type==1 && (name=="OnPitRoad" || name=="IsOnTrack")) ||
                        (type==2 && name=="PlayerTrackSurface")) offsets[name]=offset;
                }
                int lat=Field(offsets,"Lat"),lon=Field(offsets,"Lon"),pct=Field(offsets,"LapDistPct"),speed=Field(offsets,"Speed"),
                    pit=Field(offsets,"OnPitRoad"),on=Field(offsets,"IsOnTrack"),surface=Field(offsets,"PlayerTrackSurface");
                if (lat<0 || lon<0 || pct<0 || speed<0 || (pit<0 && surface<0)) return null;

                // Only WeekendInfo is needed. Do not cache YAML, car numbers, names or session identifiers.
                int length=Math.Min(32768,yamlBytes);
                byte[] meta=new byte[length];
                stream.Position=yaml;
                if (!ReadBlock(stream,meta,length)) return null;
                var fields=new Dictionary<string,string>();
                bool weekend=false;
                using (var input=new StringReader(Encoding.GetEncoding(1252).GetString(meta)))
                {
                    string line;
                    while((line=input.ReadLine())!=null)
                    {
                        if (!weekend) { weekend=line.Trim()=="WeekendInfo:"; continue; }
                        if (line.Length==0) continue;
                        if (!char.IsWhiteSpace(line[0])) break;
                        int sep=line.IndexOf(':');
                        if (sep<1 || sep>45 || line.Length>300) continue;
                        string key=line.Substring(0,sep).Trim();
                        if (key.StartsWith("Track",StringComparison.Ordinal))
                            fields[key]=line.Substring(sep+1).Trim().Trim('"','\'','\0');
                    }
                }
                int id;
                if (!int.TryParse(Get(fields,"TrackID"),out id) || id<=0 || id>9999999) return null;
                string path=Get(fields,"TrackName");
                double originX=Number(fields,"TrackLongitude"), originY=Number(fields,"TrackLatitude");
                double meters=Number(fields,"TrackLength")*1000;
                if (path.Length==0 || !(Math.Abs(originX)<=180 && Math.Abs(originY)<90 && meters>=25 && meters<500000)) return null;

                int[] positions=new int[256*3];
                var errors=new double[256];
                double east=111320*Math.Cos(originY*Math.PI/180);
                stream.Position=data;
                var chunk=new byte[Math.Max(1,65536/stride)*stride];
                while (count>0)
                {
                    if (cancelled()) return null;
                    int n=Math.Min(count,chunk.Length/stride);
                    if (!ReadBlock(stream,chunk,n*stride)) return null;
                    count-=n;
                    for(int j=0;j<n*stride;j+=stride)
                    {
                        if ((pit>=0 && chunk[j+pit]!=0) || (on>=0 && chunk[j+on]==0) ||
                            (surface>=0 && Int(chunk,j+surface)!=3)) continue;
                        double v=BitConverter.ToSingle(chunk,j+speed), p=BitConverter.ToSingle(chunk,j+pct);
                        if (!(v>=2 && v<190 && p>=0 && p<=1)) continue;
                        double x=(BitConverter.ToDouble(chunk,j+lon)-originX)*east;
                        double y=(originY-BitConverter.ToDouble(chunk,j+lat))*111132;
                        if (!(Math.Abs(x)<100000 && Math.Abs(y)<100000)) continue;
                        int k=Math.Min(255,(int)(p*256)), a=3*k;
                        double err=p*256-k;
                        if (positions[a]!=0 && err>=errors[k]) continue;
                        errors[k]=err;
                        positions[a]=1+(int)Math.Round(1000000*p);
                        positions[a+1]=(int)Math.Round(x*100);
                        positions[a+2]=(int)Math.Round(y*100);
                    }
                }
                var packed=new List<int>();
                for (int i=0;i<positions.Length;i+=3)
                    if (positions[i]!=0)
                    {
                        packed.Add(positions[i]-1);
                        packed.Add(positions[i+1]);
                        packed.Add(positions[i+2]);
                    }
                return new IbtTrace { Id=id,Path=path,Venue=Get(fields,"TrackDisplayName"),Layout=Get(fields,"TrackConfigName"),
                                      Meters=(int)Math.Round(meters),Samples=packed.ToArray() };
            }
        }

        internal static PitwallCircuit Merge(List<IbtTrace> traces)
        {
            if (traces.Count==0) return null;
            var head=traces[0]; // newest usable segment
            var bins=new TrackMapService.RawSample[256];
            var seen=new bool[256];
            foreach(var trace in traces)
            {
                if (trace.Id!=head.Id || trace.Path!=head.Path || trace.Samples==null ||
                    Math.Abs(trace.Meters-head.Meters)>Math.Max(20,head.Meters*.01)) continue;
                for(int i=0;i+2<trace.Samples.Length;i+=3)
                {
                    double p=trace.Samples[i]*1e-6;
                    if (!(p>=0 && p<=1)) continue;
                    // The index stores millionths of a lap. Rounding an exact 1/256
                    // boundary down by half a unit must not move it to the preceding bin.
                    int bin=Math.Min(255,(int)(256*(p+.000000500001)));
                    if (seen[bin] && bins[bin].P<=p) continue;
                    bins[bin]=new TrackMapService.RawSample { P=p,X=trace.Samples[i+1]*.01,Z=trace.Samples[i+2]*.01 };
                    seen[bin]=true;
                }
            }
            var samples=new List<TrackMapService.RawSample>();
            for(int i=0;i<seen.Length;i++) if (seen[i]) samples.Add(bins[i]);
            if (samples.Count<238 || samples[0].P>.012 || samples[samples.Count-1].P<.987) return null;
            double distance=0;
            for(int i=1;i<samples.Count;i++)
            {
                var a=samples[i-1]; var b=samples[i];
                double dp=b.P-a.P;
                double ds=Math.Sqrt((b.X-a.X)*(b.X-a.X)+(b.Z-a.Z)*(b.Z-a.Z));
                if (dp>.021 || ds>Math.Max(32,head.Meters*dp*2+20)) return null;
                distance+=ds;
            }
            if (distance<.70*head.Meters || distance>1.45*head.Meters) return null;
            var points=TrackMapService.CompilePoints(samples,false);
            return PitwallCircuit.FromLocal(head.Id,head.Path,head.Venue,head.Layout,head.Meters,"iRacing IBT",points);
        }
    }
}
