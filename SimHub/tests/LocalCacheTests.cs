using System;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Text;
using System.Threading;
using WaveshareRaceDisplay;

namespace PluginTests
{
    internal static partial class Program
    {
        private static void WriteMap(string file,string name,string layout,int meters,double ratio,int points)
        {
            var sb=new StringBuilder();
            sb.Append("{\"TrackName\":\""+name+"\",\"TrackConfig\":\""+layout+"\",\"GameCode\":\"IRacing\",\"ReportedTrackLength\":"+meters+",\"CarCoordinates\":[");
            for(int i=0;i<points;i++)
            {
                double t=i*Math.PI/128;
                if(i!=0) sb.Append(',');
                sb.AppendFormat(CultureInfo.InvariantCulture,"{{\"p\":{0},\"Value\":[{1},0,{2}]}}",i/256.0,100*Math.Cos(t),ratio*100*Math.Sin(t));
            }
            File.WriteAllText(file,sb.Append("]}").ToString());
            File.SetLastWriteTimeUtc(file,DateTime.UtcNow.AddMinutes(-1));
        }
        private static void Put(byte[] buf,int pos,int val) { Buffer.BlockCopy(BitConverter.GetBytes(val),0,buf,pos,4); }
        private static void WriteIbt(string path,int offset,int samples,bool pit)
        {
            string[] names={"Lat","Lon","LapDistPct","Speed","OnPitRoad","PlayerTrackSurface"};
            int[] types={5,5,4,4,1,2}, offsets={0,8,16,20,24,25};
            byte[] yaml=Encoding.ASCII.GetBytes("---\nWeekendInfo:\n  TrackName: north new\n  TrackID: 88776\n  TrackLength: 6.283 km\n  TrackDisplayName: North Shore\n  TrackConfigName: GP\n  TrackLatitude: 30.0000 m\n  TrackLongitude: 15.0000 m\nDriverInfo:\n  UserName: DoNotCache\n");
            int session=144+names.Length*144, start=session+yaml.Length;
            var head=new byte[start];
            Put(head,0,2);Put(head,8,60);Put(head,16,yaml.Length);Put(head,20,session);
            Put(head,24,names.Length);Put(head,28,144);Put(head,32,1);Put(head,36,29);
            Put(head,52,start);Put(head,140,samples);
            for(int i=0;i<names.Length;i++)
            {
                int k=(i+1)*144;
                Put(head,k,types[i]); Put(head,k+4,offsets[i]); Put(head,k+8,1);
                Encoding.ASCII.GetBytes(names[i]).CopyTo(head,k+16);
            }
            yaml.CopyTo(head,session);
            using(var w=new BinaryWriter(File.Create(path)))
            {
                w.Write(head);
                for(int i=offset;i<offset+samples;i++)
                {
                    double t=i*Math.PI/128;
                    w.Write(30+Math.Sin(t)*1000/111132);
                    w.Write(15+Math.Cos(t)*1000/(111320*Math.Cos(Math.PI/6)));
                    w.Write((float)(i/256.0));
                    w.Write(48f); w.Write(pit); w.Write(3);
                }
            }
            File.SetLastWriteTimeUtc(path,DateTime.UtcNow.AddMinutes(-1));
        }

        private static void WriteExtras(string path, bool valid)
        {
            var points=new int[512];
            for(int i=0;i<256;i++)
            {
                points[2*i]=(int)Math.Round(6000+6000*Math.Cos(Math.PI*i/128));
                points[2*i+1]=(int)Math.Round(3000+3000*Math.Sin(Math.PI*i/128));
            }
            var routes=new object[] {
                new { id=168, path="wrong", name="ignore", venue="ignore", points=points },
                new { id=88880, path="bad", name="malformed", venue="invalid", points=new int[512] },
                new { id=88881, path="private gp", venue="Private", layout="GP", name="Private GP", meters=4050, points=points },
                new { id=88881, path="other", venue="Duplicate", name="Other", points=points }
            };
            using(var file=File.Create(path))
            using(var zip=new GZipStream(file,CompressionMode.Compress))
            using(var writer=new StreamWriter(zip))
                writer.Write(valid ? Newtonsoft.Json.JsonConvert.SerializeObject(routes) : "[{");
            File.SetLastWriteTimeUtc(path,DateTime.UtcNow.AddMinutes(-1));
        }

        private static void CheckLocalCache(string output)
        {
            string root=Directory.CreateDirectory(Path.Combine(output,"local-"+Guid.NewGuid().ToString("N"))).FullName;
            string disk=Directory.CreateDirectory(Path.Combine(root,"PluginsData","IRacing","MapRecords")).FullName;
            string cloud=Directory.CreateDirectory(Path.Combine(root,"PluginsData","IRacing","MapRecordsCloud")).FullName;
            string telemetry=Directory.CreateDirectory(Path.Combine(root,"telemetry")).FullName;
            string index=Path.Combine(root,"routes.json.gz");
            string map=Path.Combine(disk,"suzuka grandprix-Grand Prix.shtl");
            string fallback=Path.Combine(cloud,"suzuka grandprix-Grand Prix-5808.shtl");
            var gd=MakeGameData("IRacing","suzuka grandprix","Suzuka","Grand Prix","Race",true);
            using(var cache=new LocalCircuitCache(root,telemetry,index))
            {
                var service=new TrackMapService(root,cache);
                Func<CompiledTrackMap> update=delegate { return service.Update(null,"IRacing",gd.NewData,"Suzuka",168,false,true); };
                cache.Refresh();
                Check(cache.Current.LocalCount==0 && update().Source=="Pitwall iRacing","Default map when no user cache");
                int revision=cache.Current.Version;
                cache.Refresh();
                Check(cache.Current.Version==revision,"Rescan untouched directory");
                string extra=Path.Combine(root,"extra-circuits.json.gz");
                WriteExtras(extra,true);
                cache.Refresh();
                Check(cache.Current.Count==CircuitLibrary.Count+1 && cache.Current.LocalCount==1 &&
                    cache.Current.Find(88880)==null && cache.Current.Find(168)==CircuitLibrary.Find(168),
                    "A private file extends without overriding, duplicating or accepting malformed routes");
                var sample=MakeGameData("IRacing","private gp","Private","GP","Race",true);
                var own=service.Update(null,"IRacing",sample.NewData,"Private GP",88881,false,true);
                Check(own!=null && own.Source=="Pitwall Local File" && own.MapPackets.Length==4,"Imported route");
                var savedRevision=cache.Current.Version;
                cache.Refresh();
                Check(savedRevision==cache.Current.Version,"Unchanged private archive");
                WriteExtras(extra,false);
                cache.Refresh();
                Check(cache.Current.LocalCount==0 && service.Update(null,"IRacing",sample.NewData,"Private GP",88881,false,true)==null,
                    "Broken private archive clears old map");
                WriteExtras(extra,true);
                cache.Refresh();
                Check(cache.Current.Find(88881)!=null,"Valid replacement restores local map");
                File.Delete(extra);
                cache.Refresh();
                Check(cache.Current.LocalCount==0 && cache.Current.Find(88881)==null,"Removed private archive");
                WriteMap(fallback,"suzuka grandprix","Grand Prix",5808,.92,256);
                cache.Refresh();
                Check(cache.Current.LocalCount==1 && update().Source=="SimHub Cloud Cache","New cached cloud file while driving");
                WriteMap(map,"suzuka grandprix","Grand Prix",5808,.58,256);
                cache.Refresh();
                var fromDisk=update();
                Check(fromDisk.Source=="SimHub Disk Cache" && cache.Current.LocalCount==1 && cache.Current.Count==CircuitLibrary.Count,"Local file supersedes cloud");
                Check(update()==fromDisk,"No unnecessary transfer");
                WriteMap(map,"suzuka grandprix","Grand Prix",5808,.74,256);
                File.SetLastWriteTimeUtc(map,DateTime.UtcNow.AddMinutes(-2));
                cache.Refresh();
                var changed=update();
                Check(changed.Revision>fromDisk.Revision && changed.MapPackets[0]!=fromDisk.MapPackets[0],"Replacement map updates the same track");
                WriteMap(map,"suzuka grandprix","Grand Prix",5808,.5,64);
                cache.Refresh();
                Check(update().Source=="SimHub Cloud Cache","Incomplete local map is not a lap");
                File.WriteAllText(map,"malformed partial data ...");
                File.SetLastWriteTimeUtc(map,DateTime.UtcNow.AddMinutes(-1));
                cache.Refresh();
                Check(update().Source=="SimHub Cloud Cache","Broken local map cannot shadow another source");
                File.Delete(fallback);
                cache.Refresh();
                Check(update().Source=="Pitwall iRacing","Cache removal restores built-in route without restart");
                string novel=Path.Combine(disk,"newroad west-West.shtl");
                WriteMap(novel,"newroad west","West",5400,.78,256);
                cache.Refresh();
                var unknown=MakeGameData("IRacing","newroad west","New Road","West","Race",true);
                var newMap=service.Update(null,"IRacing",unknown.NewData,"New Road",112345679,false,true);
                Check(newMap!=null && newMap.Source=="SimHub Disk Cache" && cache.Current.Count==CircuitLibrary.Count+1 && cache.Current.Search("newroad",true).Count==1,"Entirely new track");
                var bySdk=service.Update(null,"IRacing",unknown.NewData,"New Road",88777,false,true);
                Check(bySdk!=null && bySdk.TrackId==88777,"New exact local route with an explicit unknown SDK id");
                Check(service.Update(null,"IRacing",unknown.NewData,"New Road",168,false,true).Source=="Pitwall iRacing","Do not remap a different built-in id");
                var east=MakeGameData("IRacing","newroad west","New Road","East","Race",true);
                Check(service.Update(null,"IRacing",east.NewData,"New Road East",112345682,false,true)==null,"No local route for different layout");
                string one=Path.Combine(telemetry,"first.ibt"), two=Path.Combine(telemetry,"second.ibt");
                WriteIbt(one,0,128,false);
                WriteIbt(two,128,128,true);
                cache.Refresh();
                Check(cache.Current.IbtCount==0,"Ignore pit lane and missing half laps");
                WriteIbt(two,128,128,false);
                File.SetLastWriteTimeUtc(two,DateTime.UtcNow.AddMinutes(-2));
                cache.Refresh();
                Check(cache.Current.IbtCount==1 && cache.Current.Count==CircuitLibrary.Count+2 && cache.Current.Search("#88776",true).Count==1,"Merge two partial telemetry recordings");
                var north=MakeGameData("IRacing","88776","North Shore","GP","Race",true);
                var next=service.Update(null,"IRacing",north.NewData,"North Shore",88776,false,true);
                Check(next!=null && next.Source=="iRacing IBT" && next.MapPackets.Length==4,"Native recording for future TrackID");
                Check(service.Update(null,"LMU",north.NewData,"North Shore",88776,false,true)==null,"iRacing cache stays in iRacing");
                Check(File.Exists(index),"Persistent index");
            }
            using(var other=new LocalCircuitCache(root,telemetry,index))
            {
                other.Refresh();
                Check(other.Current.LocalCount==2 && other.Current.IbtCount==1,"Load index on restart");
            }
            File.WriteAllText(index,"broken index");
            using(var recovered=new LocalCircuitCache(root,telemetry,index))
            {
                recovered.Refresh();
                Check(recovered.Current.IbtCount==1,"Recover corrupt index");
                recovered.Start();
                Thread.Sleep(150);
                WriteMap(map,"suzuka grandprix","Grand Prix",5808,.92,256);
                for(int t=0;t<125 && recovered.Current.LocalCount!=3;t++) Thread.Sleep(60);
                Check(recovered.Current.LocalCount==3,"Automatic discovery by background worker without manual refresh");
            }
            Console.WriteLine("Automatic cache test: new, changed, damaged, partial, duplicate, removed, restart, future TrackID");
        }
    }
}
