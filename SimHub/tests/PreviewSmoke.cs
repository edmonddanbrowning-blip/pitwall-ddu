using System;
using System.Text;
using System.Net;
using System.Net.Sockets;
using System.IO;
using System.Reflection;
using System.Threading;
using System.Globalization;
using WaveshareRaceDisplay;

class PreviewSmoke
{
    static void Check(bool state,string detail)
    {
        if (!state) throw new InvalidOperationException(detail);
    }
    static void Set(WaveshareRaceDisplayPlugin plugin,string name,object value)
    {
        plugin.GetType().GetField(name,BindingFlags.Instance|BindingFlags.NonPublic).SetValue(plugin,value);
    }
    [STAThread]
    static int Main(string[] args)
    {
        try { Run(args); return 0; }
        catch(Exception e){ Console.WriteLine(e); return 1; }
    }
    static void Run(string[] args)
    {
        var plugin=new WaveshareRaceDisplayPlugin();
        var settings=plugin.GetWPFSettingsControl(null);
        Check(settings!=null,"No WPF settings");
        Console.WriteLine("WPF settings: "+settings.GetType().Name);
        Set(plugin,"_simHubRoot",args[0]);
        TcpListener probe=new TcpListener(IPAddress.Loopback,0);
        probe.Start();
        int port=((IPEndPoint)probe.LocalEndpoint).Port;
        probe.Stop();
        using (var server=new PreviewHttpServer())
        using (var client=new WebClient())
        {
            try {
                Set(plugin,"_httpPreview",server);
                server.Start(port,plugin.TriggerPageStep);
                Check(server.IsRunning,"Unable to serve localhost preview");
                client.Encoding=Encoding.UTF8;
                client.Proxy=null;
                string url=server.BaseUrl;
                string html=client.DownloadString(url);
                Check(html.Contains("simhub-preview") && html.Contains("grid_size") && html.Contains("2.1.0") && html.Contains("X-Pitwall-Theme"),"Wrong layout");
                Check(html==client.DownloadString(url+"lvgl"),"Different secondary preview");
                Check(client.DownloadString(url+"frame")==TelemetryMapper.WaitPacket,"Expected wait");
                string key=client.ResponseHeaders["X-Race-Nav-Session"];
                Check(client.ResponseHeaders["X-Race-Version"]==TelemetryMapper.Firmware,"Missing revision");
                Check(client.ResponseHeaders["X-Pitwall-Version"]==WaveshareRaceDisplayPlugin.Version,"Missing UI version");
                Check(client.ResponseHeaders["X-Race-Nav-Count"]=="0","Navigation baseline");
                Check(client.ResponseHeaders["X-Pitwall-Theme"]=="redbull","Initial theme");
                server.SetTheme("bmw");
                client.DownloadString(url+"frame");
                Check(client.ResponseHeaders["X-Pitwall-Theme"]=="bmw","Web theme update");
                Check(client.DownloadString(url+"state").Contains("\"theme\":\"bmw\""),"State theme update");
                server.SetTheme("redbull");
                client.Headers["X-Race-Nav-Session"]=key;
                client.UploadString(url+"nav?dir=next","POST","");
                client.DownloadString(url+"frame");
                Check(client.ResponseHeaders["X-Race-Nav-Count"]=="1","Preview navigation");
                plugin.TriggerPageStep(false);
                client.DownloadString(url+"frame");
                Check(client.ResponseHeaders["X-Race-Nav-Count"]=="0","Wheel navigation");
                plugin.ToggleOrCycleSimulation();
                for(int i=0;i<100 && !plugin.GetLatestTelemetry().IsDemo;i++) Thread.Sleep(25);
                string packet=client.DownloadString(url+"frame");
                Check((packet.StartsWith("REPLAY6|") || packet.StartsWith("REPLAY5|")) && packet.Split('|').Length==27 && client.ResponseHeaders["X-Race-Demo"]=="1","Test grid missing");
                var map=plugin.GetCurrentTrackMap();
                Check(map!=null && map.Points.Length==256,"Map missing");
                string[] session=packet.Split('|')[6].Split(',');
                Check(session[9]=="5" && (session.Length==12 ? session[11]=="7" : session[10]!="?"),"Simulation race limits");
                string mapPackets=client.DownloadString(url+"map-packets");
                Check(mapPackets.Split(new[]{'\n'},StringSplitOptions.RemoveEmptyEntries).Length==4,"Expected four map chunks");
                Check(client.DownloadString(url+"state").Contains("\"telemetry\""),"State missing");
                Console.WriteLine("HTTP preview: "+url+" OK. 20-car plugin demo + MAP1 + Next/Prev");
                if (args.Length>1) {
                    // Synthetic test data only, from this isolated test server.
                    File.WriteAllText(Path.Combine(args[1],"frame-demo.txt"),packet,Encoding.ASCII);
                    File.WriteAllText(Path.Combine(args[1],"demo-map.txt"),mapPackets,Encoding.ASCII);
                }
                plugin.ToggleOrCycleSimulation();
                var next=plugin.GetCurrentTrackMap();
                if (next!=null && next.Revision!=map.Revision) {
                    for(int i=0;i<100;i++) {
                        packet=client.DownloadString(url+"frame");
                        if (packet.Split('|')[1].StartsWith(next.TrackId.ToString(CultureInfo.InvariantCulture)+":")) break;
                        Thread.Sleep(25);
                    }
                    string[] limits=packet.Split('|')[6].Split(',');
                    Check(limits[9]=="5" && (limits.Length==12 ? limits[11]=="7" : limits[10]!="?"),"Next circuit limits");
                    Check(limits.Length!=session.Length || (next.Revision&1)==(map.Revision&1),"Wrong timing mode after changing tracks");
                    Console.WriteLine("Next layout: "+(limits.Length==12?"LAPS LEFT ":"TIME LEFT ")+limits[limits.Length-1]);
                    if (args.Length>1) {
                        File.WriteAllText(Path.Combine(args[1],"frame-next.txt"),packet,Encoding.ASCII);
                        File.WriteAllText(Path.Combine(args[1],"next-map.txt"),client.DownloadString(url+"map-packets"),Encoding.ASCII);
                    }
                }
                plugin.StopSimulation();
                Thread.Sleep(2050);
                Check(client.DownloadString(url+"frame")==TelemetryMapper.WaitPacket,"Stale frame not cleared");
                Console.WriteLine("PASS returning to WAIT");
            }
            finally { plugin.StopSimulation(); server.Stop(); }
        }
    }
}
