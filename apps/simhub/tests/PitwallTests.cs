using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using WaveshareRaceDisplay;

// Render the real plugin control without launching SimHub or opening a serial port.
internal static class PitwallTests
{
    private static SettingsControl view;
    private static Border root;
    private static string folder;
    private static int checks;
    private const BindingFlags Private = BindingFlags.Instance|BindingFlags.NonPublic;

    private static void Check(bool state,string detail)
    {
        if (!state) throw new InvalidOperationException(detail);
        checks++;
    }
    private static void Call(string method,params object[] args)
    {
        typeof(SettingsControl).GetMethod(method,Private).Invoke(view,args);
    }
    private static T Get<T>(string name) where T:FrameworkElement { return (T)root.FindName(name); }
    private static string Label(string name) { return Get<TextBlock>(name).Text; }
    private static void Press(string name)
    {
        var button = Get<Button>(name);
        Check(button.IsEnabled && button.Visibility == Visibility.Visible,"Unavailable button " + name);
        button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    }
    private static void Render(string file, int width)
    {
        var size = new Size(width,double.PositiveInfinity);
        for (int pass=0; pass<3; pass++)
        {
            view.Measure(size);
            view.Arrange(new Rect(0,0,width,view.DesiredSize.Height));
            view.UpdateLayout();
        }
        int height = (int)Math.Ceiling(view.ActualHeight);
        Check(view.DesiredSize.Width <= width+1, file+" horizontally clipped: "+view.DesiredSize.Width);
        Check(height>250 && height<1700,file+" unexpected height "+height);
        if(width>=960) Check(height<=655,file+" should fit at normal size");
        var image = new RenderTargetBitmap(width,height,96,96,PixelFormats.Pbgra32);
        image.Render(view);
        var encoder = new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(image));
        using (var stream = File.Create(Path.Combine(folder,file+".png"))) encoder.Save(stream);
        Console.WriteLine("WPF {0}: {1}x{2}",file,width,height);
    }
    private static string Dashboard()
    {
        var image = Get<Image>("PageImage");
        var bitmap = image.Source as WriteableBitmap;
        Check(Get<FrameworkElement>("IllustratedDisplay").Visibility==Visibility.Visible &&
              image.Visibility==Visibility.Visible && bitmap!=null && bitmap.PixelWidth==800 &&
              bitmap.PixelHeight==480 && bitmap.Format==PixelFormats.Bgr565, "Full live dashboard missing");
        return System.Windows.Automation.AutomationProperties.GetName(image).Replace('\n','|');
    }
    private static byte[] Pixels()
    {
        var data = new byte[800*480*2];
        ((BitmapSource)Get<Image>("PageImage").Source).CopyPixels(data,1600,0);
        return data;
    }
    private static void ComparePages(byte[] first,byte[] second)
    {
        int changed = 0;
        for (int y=0;y<480;y++) for (int x=0;x<800;x++)
        {
            int i = 2*(y*800+x);
            if (first[i]==second[i] && first[i+1]==second[i+1]) continue;
            if (x<544 || y<106 || y>=341) throw new Exception("Fixed dashboard content moved at "+x+","+y);
            changed++;
        }
        Check(changed>1000,"No change in the selected right-hand panel");
    }
    private static void CheckThemeLink()
    {
        Type t=typeof(SettingsControl).Assembly.GetType("WaveshareRaceDisplay.ThemeLink",true);
        object link=Activator.CreateInstance(t);
        DateTime now=new DateTime(2026,12,1,0,0,0,DateTimeKind.Utc);
        string fw=TelemetryMapper.Firmware;
        Func<string,int,string> poll=(version,ms)=>(string)t.GetMethod("Poll").Invoke(link,new object[]{version,now.AddMilliseconds(ms)});
        Action<string> pick=id=>t.GetMethod("Select").Invoke(link,new object[]{id});
        Func<string,int,bool> ack=(line,ms)=>(bool)t.GetMethod("Accept").Invoke(link,new object[]{line,now.AddMilliseconds(ms)});
        Func<int,bool> current=ms=>(bool)t.GetMethod("Current").Invoke(link,new object[]{now.AddMilliseconds(ms)});
        pick("honda");
        Check(poll("1.9.0-drive20",0)==null && poll(fw+"-beta",1)==null,"Old firmware should not receive theme commands");
        Check(poll(fw,2)=="RACETHEME?" && poll(fw,3)==null,"Query when connected");
        Check(!ack("RACETHEME|honda|SAVED|junk",4) && !ack("RACETHEME|unknown|RAM",5)
              && !ack("RACETHEME|honda|XX",6) && !current(7),"Unexpected reply must not enable sync");
        Check(ack("RACETHEME|redbull|SAVED",10) && poll(fw,80)=="THEME1|honda","Initial sync");
        pick("toyota"); pick("mazda"); pick("bmw");
        Check(poll(fw,81)=="THEME1|bmw" && poll(fw,82)==null,"Send latest selection only");
        Check(ack("RACETHEME|honda|PENDING",90) && poll(fw,160)=="THEME1|bmw","Stale reply recovery");
        Check(poll(fw,1020)=="THEME1|bmw","Retry after lost acknowledgement");
        Check(ack("RACETHEME|bmw|PENDING",1025) && poll(fw,1620)=="RACETHEME?","Verify delayed persistence");
        Check(ack("RACETHEME|bmw|SAVED",1630) && current(1640) && poll(fw,1700)==null,"Stable theme");
        Check(!ack("RACETHEME|bmw|SAVED",4200) && current(8300) && !current(10500),"Repeated reply refreshes status");
        t.GetMethod("Reset").Invoke(link,new object[0]);
        Check(!current(11000) && poll(fw,11001)=="RACETHEME?" && poll(fw,11600)=="THEME1|bmw","Reconnect preserves preference");
    }

    [STAThread]
    public static int Main(string[] args)
    {
        var plugin = new WaveshareRaceDisplayPlugin();
        try
        {
            CheckThemeLink();
            folder = args[1];
            var settings = new PluginSettings { PortName = "COM5" };
            plugin.GetType().GetProperty("Settings").SetValue(plugin,settings,null);
            plugin.GetType().GetField("_simHubRoot",Private).SetValue(plugin,args[0]);
            view = (SettingsControl)plugin.GetWPFSettingsControl(null);
            root = (Border)view.Content;
            Check(plugin.LeftMenuTitle == "Pitwall 赛车仪表" && plugin.PictureIcon.IsFrozen,"Sidebar name or vector icon");
            Check(typeof(SettingsControl).Assembly.GetName().Version.ToString()=="2.1.1.0","Assembly version");
            var board = new BoardStatusSnapshot
            {
                PortName = "COM5", BoardSource = "LIVE", Connected = true, BoardOnline = true,
                SupportsDynamicMap = true, FirmwareVersion = TelemetryMapper.Firmware, BoardPage = 0
            };
            var idle = new TelemetrySnapshot{ GameName = "IRacing" };
            Call("RenderState",board,idle,null,false,true);
            Check(Label("Connection")=="已连接" && Label("Game")=="等待游戏", "Idle is not live");
            Check(Label("Feed")=="示例赛道" && Label("Page")=="本车圈速","Idle track and timing");
            Render("Overview",1350);
            Render("Medium",970);
            Render("Compact",690);
            Render("Phone",420);
            using(var cache=new LocalCircuitCache(args[0],args.Length>2 ? args[2] : "",""))
            {
                plugin.GetType().GetField("_localCache",Private).SetValue(plugin,cache);
                cache.Refresh();
                Press("LibraryOpen");
                Press("LibraryLocal");
                Check(Get<ListBox>("LibraryResults").Items.Count==cache.Current.LocalCount,"Local filter");
                Render("LibraryLocal",1350);
                if (cache.Current.LocalCount>0)
                {
                    Press("LibraryPlay");
                    for(int tick=0;tick<100 && !plugin.GetLatestTelemetry().IsDemo;tick++) Thread.Sleep(15);
                    Check(plugin.GetCurrentTrackMap().Source!="Pitwall iRacing","Local route used for simulation");
                    Call("RenderState",board,plugin.GetLatestTelemetry(),plugin.GetCurrentTrackMap(),true,true);
                    Render("LocalMap",1350);
                    Press("Stop"); Press("LibraryOpen");
                }
                Press("LibraryLocal");
                Check(Get<ListBox>("LibraryResults").Items.Count==cache.Current.Count,"Merged list");
                Press("LibraryClose");
                Call("RenderState",board,idle,null,false,true);
                Press("LibraryOpen");
                Render("LibraryIndex",1350);
                Press("LibraryClose");
                plugin.GetType().GetField("_localCache",Private).SetValue(plugin,null);
            }
            Press("LibraryOpen");
            var results=Get<ListBox>("LibraryResults");
            var search=Get<TextBox>("LibrarySearch");
            Check(results.Items.Count==CircuitLibrary.Count && !plugin.IsSimulationRunning,"All offline tracks");
            Render("LibraryAll",1350);
            search.Text="斯帕";
            Check(results.Items.Count==7,"Spa search must not include Motorsports Park");
            search.Text="纽北";
            Check(results.Items.Count==6,"Nordschleife includes Combined and excludes the separate GP circuit");
            search.Text="铃鹿";
            Check(results.Items.Count==5 && !plugin.IsSimulationRunning,"Local circuit names");
            Render("Library",1350);
            Render("LibrarySmall",420);
            search.Text="#999991";
            Check(results.Items.Count==0 && !Get<Button>("LibraryPlay").IsEnabled,"Empty results");
            Press("LibraryClose");
            Check(Get<Border>("LibraryPanel").Visibility==Visibility.Collapsed && !plugin.IsSimulationRunning,"Search is read only");
            Press("ThemeQuick");
            var options=Get<System.Windows.Controls.Primitives.UniformGrid>("ThemeOptions");
            Check(options.Children.Count==10 && Get<Grid>("Themes").Visibility==Visibility.Visible,"Theme library");
            Check(Label("ThemeStatus").Contains("连接后"),"Offline theme");
            Call("RenderState",board,idle,null,false,true);
            Check(Label("ThemeStatus").Contains("升级"),"Legacy status");
            board.SupportsThemes=true;
            string[] ids={"redbull","bmw","mercedes","honda","toyota","porsche","mazda","nissan","ferrari","mclaren"};
            var previews=new HashSet<uint>();
            for(int i=0; i<ids.Length;i++)
            {
                var option=(RadioButton)options.Children[i];
                option.IsChecked=true;
                Check(settings.Theme==ids[i] && (string)option.Tag==ids[i],"Selected theme "+i);
                Call("RenderState",board,idle,null,false,true);
                Check(Label("ThemeStatus").Contains("等待"),"False acknowledgement");
                board.BoardTheme=ids[i]; board.ThemeStorage="PENDING";
                Call("RenderState",board,idle,null,false,true);
                Check(Label("ThemeStatus").Contains("正在保存"),"Pending storage");
                board.ThemeStorage="RAM";
                Call("RenderState",board,idle,null,false,true);
                Check(Label("ThemeStatus").Contains("无法保存"),"Device RAM fallback");
                board.ThemeStorage="SAVED";
                Call("RenderState",board,idle,null,false,true);
                Check(Label("ThemeStatus").Contains("已保存到仪表"),"Saved state");
                foreach(var radio in new string[]{"SampleTiming","SampleGaps","SampleMap"})
                {
                    Get<RadioButton>(radio).IsChecked=true;
                    var image=(BitmapSource)Get<Image>("ThemeSample").Source;
                    Check(image.PixelWidth==800 && image.PixelHeight==480, "Livery reference size");
                    var rgba=new FormatConvertedBitmap(image,PixelFormats.Bgra32,null,0);
                    byte[] px=new byte[800*480*4];
                    rgba.CopyPixels(px,800*4,0);
                    uint hash=2166136261;
                    unchecked {foreach(byte b in px)hash=(hash^b)*16777619;}
                    Check(previews.Add(hash),"Repeated theme or panel "+i);
                }
                Get<RadioButton>("SampleTiming").IsChecked=true;
                if(i==1) {
                    Render("Themes",1350);
                    Render("ThemeMedium",970);
                    Render("ThemeSmall",420);
                }
                if(i==8) Render("Ferrari",1350);
            }
            plugin.StepTheme(1); Check(settings.Theme=="redbull","Next theme wrap");
            plugin.StepTheme(-1); Check(settings.Theme=="mclaren","Previous theme wrap");
            plugin.SelectTheme("bad"); Check(settings.Theme=="mclaren","Rejected theme");
            plugin.SelectTheme("redbull");
            board.BoardTheme="redbull";
            Get<RadioButton>("OverviewTab").IsChecked=true;
            Call("RenderState",board,idle,null,false,true);
            Check(Label("ActiveTheme")=="红牛" && Get<Grid>("Themes").Visibility==Visibility.Collapsed,"Return from theme library");
            var images = new List<ImageSource>();
            for(int index=0; index<3; index++)
            {
                board.BoardPage=index;
                Call("RenderState",board,idle,null,false,true);
                Check(Label("PageIndex")=="0"+(1+index),"Physical page index");
                var src=Get<Image>("PageImage").Source;
                Check(src!=null && !images.Contains(src),"Missing unique screen "+index);
                images.Add(src);
            }
            var live = new TelemetrySnapshot { Active=true, GameName="IRacing", TrackDisplayName="Monza" };
            Call("RenderState",board,live,null,false,true);
            Check(Label("Circuit")=="Monza" && Get<StackPanel>("AwaitMap").Visibility==Visibility.Visible,"Wrong live circuit");
            Check(!Get<Button>("Simulate").IsEnabled && !Get<Button>("LibraryOpen").IsEnabled, "Demo during gameplay");
            Render("AwaitMap",970);
            board.FirmwareVersion="1.7.0-grid20"; board.BoardPage=3;
            Call("RenderState",board,idle,null,false,true);
            Check(Label("PageTotal")=="/ 04" && Label("Page")=="车轮状态","Legacy firmware");
            var offline = new BoardStatusSnapshot();
            Call("RenderState",offline,idle,null,false,true);
            Check(Label("Page")=="本车圈速" && Label("Connection")=="未连接","Disconnected state");
            Press("Previous"); Check(Label("Page")=="赛道位置","Offline reverse wrap");
            Press("Next"); Check(Label("Page")=="本车圈速","Offline forward wrap");
            Press("Simulate");
            for(int i=0;i<100 && !plugin.GetLatestTelemetry().IsDemo;i++) Thread.Sleep(25);
            var map = plugin.GetCurrentTrackMap();
            var demo = plugin.GetLatestTelemetry();
            board.FirmwareVersion=TelemetryMapper.Firmware; board.BoardPage=1;
            Check(demo.Active && demo.IsDemo && demo.Cars.Count==20 && map!=null,"Demo data");
            board.FramesSent=1680; board.MapsSent=1; board.BoardCarCount=20;
            board.BoardMapTrackId=map.TrackId; board.BoardMapPointCount=map.Points.Length;
            board.LastReplyUtc=new DateTime(2026,12,26,10,0,25,DateTimeKind.Utc);
            Call("RenderState",board,demo,map,true,true);
            Check(Label("Game")=="模拟中" && Label("Page")=="车手差距","Demo panel");
            string relative = Dashboard();
            string speedLabel = "|"+demo.Gear+"|km/h|";
            int speedStart = relative.IndexOf(speedLabel, StringComparison.Ordinal);
            int speed;
            Check(speedStart>=0 && int.TryParse(relative.Substring(speedStart+speedLabel.Length).Split('|')[0],out speed)
                  && Math.Abs(speed-demo.SpeedKmh.Value)<=.56, "Telemetry values: "+relative);
            Check(relative.Contains("|LF|FRONT|") && relative.Contains("|RF|FRONT|") &&
                  relative.Contains("|LR|REAR|") && relative.Contains("|RR|REAR|"), "Front/rear tire rows");
            Check(relative.Contains("|10|31|E. Ocon|0.000|"), "Player relative row: "+relative);
            Check(relative.Contains("|01|") && relative.Contains("|-") && relative.Contains("|+"),"Relative direction");
            var firstImage=Get<Image>("PageImage").Source;
            var relativePixels=Pixels();
            Render("Simulation",1350);
            Render("SimulationSmall",465);
            board.BoardPage=0;
            Call("RenderState",board,demo,map,true,true);
            Check(Dashboard().Contains("|LAST|1:44.238|BEST|1:43.612|"),"Lap times: "+Dashboard());
            var timingPixels=Pixels();
            ComparePages(relativePixels,timingPixels);
            Render("Timing",1350);
            board.BoardPage=2;
            Call("RenderState",board,demo,map,true,true);
            Check(ReferenceEquals(firstImage,Get<Image>("PageImage").Source),"Reuse the same framebuffer");
            Check(Dashboard().Contains("|POS|P10|LAP|05|") && Dashboard().Contains("|YOU  #31|"),"Position details: "+Dashboard());
            ComparePages(relativePixels,Pixels());
            ComparePages(timingPixels,Pixels());
            Render("Position",1350);
            var race = new TelemetrySnapshot { Active=true, LapsLeft=7, TimeLeft=300.1, Gear=-1,
                Rpm=null, Lap=5, PlayerId=0, TrackDisplayName="Change", TrackField="142:Change" };
            race.Packet=TelemetryMapper.FormatPacket(race);
            Call("RenderState",board,race,null,false,false);
            Check(Dashboard().Contains("|LAPS LEFT|07|") && Dashboard().Contains("|R|km/h|--|RPM|--|") &&
                  Dashboard().Contains("|LF|FRONT|--|"),"Remaining laps and unavailable data: "+Dashboard());
            race.LapsLeft=null; race.TimeLeft=3660.1; race.Gear=0;
            race.Packet=TelemetryMapper.FormatPacket(race);
            Call("RenderState",board,race,null,false,true);
            Check(Dashboard().Contains("|TIME LEFT|1:01:01|") && Dashboard().Contains("|N|km/h|"),"Countdown rounding and neutral: "+Dashboard());
            race.Flags=1; race.NumericTrackId=map.TrackId+1;
            race.Packet=TelemetryMapper.FormatPacket(race);
            Call("RenderState",board,race,map,false,true);
            Check(Dashboard().Contains("|TIME LEFT|00:00|") && Label("Circuit")=="Change" && !Get<Button>("Resend").IsEnabled,"Finish and stale map");
            board.BoardPage=1;
            var car=new CarSnapshot{Id=1,Number="17",Driver="Opponent",Position=2, Completed=4, Progress=.6, LapsDown=-1, GapSeconds=-1};
            var player=new CarSnapshot{Id=0,Number="31",Driver="Home",Position=1, Completed=5, Progress=.4, LapsDown=-1, GapSeconds=-1, IsPlayer=true};
            race.Cars.Add(player); race.Cars.Add(car);
            race.Packet=TelemetryMapper.FormatPacket(race);
            Call("RenderState",board,race,null,false,true);
            Check(Dashboard().Contains("|Opponent|--|"),"Do not invent unavailable gaps: "+Dashboard());
            car.GapSeconds=16.25; player.GapSeconds=0;
            race.Packet=TelemetryMapper.FormatPacket(race);
            Call("RenderState",board,race,null,false,true);
            Check(Dashboard().Contains("|Opponent|+16.250|"),"Partial lap separation");
            player.Progress=.7;
            race.Packet=TelemetryMapper.FormatPacket(race);
            Call("RenderState",board,race,null,false,true);
            Check(Dashboard().Contains("|Opponent|+1L|"),"Lapped car");
            race.Packet="bad-frame";
            Call("RenderState",board,race,null,false,true);
            Check(Dashboard().Contains("WAITING FOR SESSION") && !Dashboard().Contains("Opponent"),"Invalid frames replace stale data");
            foreach (string id in ids)
            {
                plugin.SelectTheme(id);
                Call("RenderState",board,demo,map,true,false);
                Check(Dashboard().Contains("|E. Ocon|0.000|") && Label("PageIndex")=="02","Live theme "+id);
            }
            plugin.SelectTheme("redbull");
            Call("RenderState",board,demo,map,true,true);
            if(plugin.CanCycleSimulation)
            {
                Press("Simulate");
                Check(plugin.GetCurrentTrackMap()!=map,"Track change");
            }
            Press("Stop"); Check(!plugin.IsSimulationRunning && Label("Game")=="等待游戏","Return from simulation");
            Check(Get<FrameworkElement>("IllustratedDisplay").Visibility==Visibility.Visible &&
                  Get<Image>("PageImage").Source is BitmapImage && Label("PageIndex")=="02","Idle illustration and page");
            Press("LibraryOpen");
            search.Text="#498";
            Check(results.Items.Count==1,"Search by exact TrackID");
            Press("LibraryPlay");
            for(int tick=0;tick<100 && !plugin.GetLatestTelemetry().IsDemo;tick++) Thread.Sleep(15);
            var selected=plugin.GetCurrentTrackMap();
            Check(selected!=null && selected.LibraryId==498 && plugin.GetLatestTelemetry().IsDemo && Get<Border>("LibraryPanel").Visibility==Visibility.Collapsed,"Play library result");
            Call("RenderState",board,plugin.GetLatestTelemetry(),selected,true,true);
            Check(Label("Circuit").Contains("Mugello"),"Library circuit name");
            Render("LibraryDemo",1350);
            Render("LibraryDemoSmall",420);
            Press("LibraryOpen");
            search.Text="Spa 2024 up";
            Check(results.Items.Count>0,"Search by directory");
            Press("LibraryPlay");
            Check(plugin.GetCurrentTrackMap().LibraryId==523,"Change from library to Spa");
            Press("Stop");
            board.BoardPage=2;
            foreach(var clustered in demo.Cars) clustered.Progress=0.15;
            demo.Cars[2].Progress=double.NaN;
            Call("RenderState",board,demo,map,true,true);
            Render("Pack",970);

            Get<RadioButton>("SetupTab").IsChecked=true;
            Call("ShowPorts",new List<SerialPortEntry> { new SerialPortEntry { PortName="COM5",DisplayName="USB 串行设备 (COM5)" } });
            Call("RenderState",board,idle,null,false,true);
            Check(Get<ComboBox>("Rates").Text=="15 Hz","Saved target frequency");
            Check(Get<CheckBox>("AutoConnect").IsChecked==true && Get<ComboBox>("Ports").SelectedIndex==0,"Stored port");
            Render("Setup",1350);
            Render("SetupCompact",465);
            settings.SendRateHz=17; settings.EnableWebPreview=false;
            Call("LoadOptions");
            Call("RenderState",offline,idle,null,false,false);
            Check(Get<ComboBox>("Rates").Text=="17 Hz" && !Get<Button>("Web").IsEnabled,"Preserve custom rate and preview opt-out");
            settings.EnableWebPreview=true; settings.SendRateHz=15;
            Get<RadioButton>("LogsTab").IsChecked=true;
            Call("RenderState",board,demo,map,true,true);
            Call("RenderLog", (object)new string[]{"18:00:20  已连接串口 COM5 (115200, DTR/RTS=OFF)","18:00:20  开发板已应答，固件 2.1.0-pitwall","18:00:21  检测到动态赛道地图固件支持 (RACEMAP OK)","18:00:23  发送指令: NAV1|NEXT"});
            Check(Label("CarCount")=="20" && Get<Button>("Copy").IsEnabled,"Diagnostics");
            Render("Logs",1350);
            Call("RenderLog", (object)new string[0]);
            Check(!Get<Button>("Copy").IsEnabled,"Empty log");
            Check(settings.PortName=="COM5" && settings.AutoConnect,"Viewing changed the settings");
            Console.WriteLine("Pitwall 赛车仪表: {0} UI checks passed",checks);
            return 0;
        }
        catch(Exception ex) { Console.Error.WriteLine(ex); return 1; }
        finally { plugin.StopSimulation(); }
    }
}
