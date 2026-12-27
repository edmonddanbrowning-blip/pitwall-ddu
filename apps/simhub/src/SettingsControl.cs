using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Threading;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace WaveshareRaceDisplay
{
    public sealed partial class SettingsControl : UserControl
    {
        private static readonly string[] Pages = { "本车圈速", "车手差距", "赛道位置" };
        private static readonly string[] Legacy = { "赛道图", "圈速计时", "进站状态", "车轮状态" };
        private static readonly string[] Illustrations = { "timing.png", "gaps.png", "positions.png" };
        private static readonly string[] Options = { "AutoConnect", "SyncMap", "Rotate", "Raw", "WebEnabled" };
        private readonly DashboardRenderer _dashboard = new DashboardRenderer();
        private readonly BitmapImage[] _images = new BitmapImage[Pages.Length];
        private readonly WaveshareRaceDisplayPlugin _plugin;
        private readonly DispatcherTimer _timer;
        private readonly Border _shell;
        private readonly TrackMonitor _monitor;
        private readonly List<int> _rates = new List<int>();
        private readonly ComboBox _ports;
        private readonly ComboBox _rate;
        private bool _loading;
        private bool _searching;
        private int _tab;
        private int _page;
        private int _previousColumns;
        private DateTime _messageUntil, _copiedUntil, _nextLogs;
        private string _lastLog = "";

        public SettingsControl(WaveshareRaceDisplayPlugin plugin)
        {
            _plugin = plugin;
            HorizontalAlignment = HorizontalAlignment.Stretch;
            HorizontalContentAlignment = HorizontalAlignment.Stretch;
            VerticalContentAlignment = VerticalAlignment.Top;
            Padding = new Thickness(0);
            using (Stream ui = Resource("Pitwall.xaml"))
                _shell = (Border)XamlReader.Load(ui);
            Content = _shell;
            _ports = Find<ComboBox>("Ports");
            _rate = Find<ComboBox>("Rates");
            _monitor = new TrackMonitor((PointCollection)_shell.Resources["Spa"]);
            Find<Grid>("Track").Children.Add(_monitor);
            BuildCircuitPicker();
            Find<Image>("Mark").Source = plugin.PictureIcon;
            Label("Release","v" + WaveshareRaceDisplayPlugin.Version);
            _shell.SizeChanged += delegate { Reflow(_shell.ActualWidth); };
            Find<RadioButton>("OverviewTab").Checked += delegate { Select(0); };
            Find<RadioButton>("SetupTab").Checked += delegate { Select(1); };
            Find<RadioButton>("LogsTab").Checked += delegate { Select(2); };
            Find<RadioButton>("ThemesTab").Checked += delegate { Select(3); };
            Btn("ThemeQuick").Click += delegate { Find<RadioButton>("ThemesTab").IsChecked=true; };
            Find<RadioButton>("SampleTiming").Checked += delegate { ThemeSample(0); };
            Find<RadioButton>("SampleGaps").Checked += delegate { ThemeSample(1); };
            Find<RadioButton>("SampleMap").Checked += delegate { ThemeSample(2); };
            Btn("Web").Click += OpenWeb;
            Btn("Previous").Click += delegate { Step(false); };
            Btn("Next").Click += delegate { Step(true); };
            Btn("Simulate").Click += delegate
            {
                var frame = _plugin.GetLatestTelemetry();
                if (frame.Active && !frame.IsDemo) return;
                _plugin.ToggleOrCycleSimulation();
                RefreshState();
            };
            Btn("Stop").Click += delegate { _plugin.StopSimulation(); RefreshState(); };
            Btn("Resend").Click += delegate { _plugin.ForceResendMap(); Notify("已请求重新发送当前赛道图",false); };
            Btn("Refresh").Click += delegate { RefreshPorts(); };
            Btn("Connect").Click += ToggleConnection;
            Btn("Copy").Click += CopyLogs;
            _ports.SelectionChanged += PortSelected;
            _rate.SelectionChanged += SettingsChanged;
            foreach (string option in Options) Find<CheckBox>(option).Click += SettingsChanged;

            _timer = new DispatcherTimer(DispatcherPriority.Background,Dispatcher);
            _timer.Interval = TimeSpan.FromMilliseconds(160);
            _timer.Tick += delegate
            {
                if (!IsVisible) return;
                RefreshState();
                int ms = _tab == 0 && _plugin.GetLatestTelemetry().Active ? 66 : 160;
                if (_timer.Interval.TotalMilliseconds != ms) _timer.Interval = TimeSpan.FromMilliseconds(ms);
            };
            Loaded += delegate { LoadOptions(); if (_tab == 1) RefreshPorts(); RefreshState(); _timer.Start(); };
            Unloaded += delegate { _timer.Stop(); };
            LoadOptions();
            RefreshState();
        }

        private static Stream Resource(string name)
        {
            var stream = typeof(SettingsControl).Assembly.GetManifestResourceStream("WaveshareRaceDisplay." + name);
            if (stream == null) throw new InvalidOperationException("Missing Pitwall resource " + name);
            return stream;
        }

        private T Find<T>(string name) where T : FrameworkElement { return (T)_shell.FindName(name); }
        private Button Btn(string name) { return Find<Button>(name); }
        private Brush Paint(string name) { return (Brush)_shell.Resources[name]; }
        private void Label(string name,string value)
        {
            var block = Find<TextBlock>(name);
            if (block.Text != value) block.Text = value;
        }
        private void Show(string name, bool show)
        {
            Find<FrameworkElement>(name).Visibility = show ? Visibility.Visible : Visibility.Collapsed;
        }

        private void Select(int tab)
        {
            _tab = tab;
            Show("Overview",tab == 0);
            Show("Setup",tab == 1);
            Show("Logs",tab == 2);
            Show("Themes",tab == 3);
            Show("MessageBar",false);
            if (tab == 1) { LoadOptions(); RefreshPorts(); }
            if (tab == 2) _nextLogs = DateTime.MinValue;
            RefreshState();
        }

        private void Reflow(double width)
        {
            if (width <= 0) return;
            bool small = width < 865;
            bool stacked = width < 920;
            int mode = (small ? 1 : 2) + (stacked ? 0 : 2) + (width < 515 ? 4 : 0);
            if (mode == _previousColumns) return;
            _previousColumns = mode;
            var tabs = Find<StackPanel>("Tabs");
            Grid.SetRow(tabs,small ? 1 : 0);
            Grid.SetColumn(tabs,small ? 0 : 1);
            Grid.SetColumnSpan(tabs,small ? 3 : 1);
            Show("Release",width >= 515);
            bool compact = width<515;
            string[] tabNames={"OverviewTab","ThemesTab","SetupTab","LogsTab"};
            string[] shortLabels={"总览","主题","设置","日志"};
            string[] fullLabels={"仪表总览","仪表主题","设备设置","诊断日志"};
            for(int i=0;i<tabNames.Length;i++)
            {
                var tab=Find<RadioButton>(tabNames[i]);
                tab.MinWidth=compact ? 70 : 100;
                tab.Content=compact ? shortLabels[i] : fullLabels[i];
                tab.Margin=new Thickness(compact ? 1 : 4,0,compact ? 1 : 4,0);
            }
            StackCards("ThemeLibrary","ThemeDisplay",0,stacked);
            Find<Border>("ThemeLibrary").Height=stacked ? 431 : 520;
            Find<Border>("ThemeDisplay").Height=compact ? 380 : 520;
            Find<UniformGrid>("StatusStrip").Columns = stacked ? 2 : 4;
            Find<UniformGrid>("Stats").Columns = small ? 2 : 4;
            StackCards("CircuitCard","DisplayCard",1,stacked);
            StackCards("PortCard","OptionsCard",0,stacked);
            Find<Border>("CircuitCard").Height = stacked ? 390 : 448;
            Find<Border>("DisplayCard").Height = 448;
            Label("LibraryTitle",compact ? "赛道库" : "iRacing 赛道库");
            Show("ResendLabel",!compact);
            Find<FrameworkElement>("ResendIcon").Margin=new Thickness(0,0,compact ? 0 : 7,0);
            foreach(string control in new[]{"Resend","Stop","Simulate","LibraryOpen"})
                Btn(control).Padding=new Thickness(compact ? 8 : 12,0,compact ? 8 : 12,0);
        }

        private void StackCards(string first,string second,int row,bool stacked)
        {
            var left = Find<Border>(first);
            var right = Find<Border>(second);
            Grid.SetColumnSpan(left,stacked ? 3 : 1);
            Grid.SetColumn(right,stacked ? 0 : 2);
            Grid.SetColumnSpan(right,stacked ? 3 : 1);
            Grid.SetRow(right,stacked ? row+1 : row);
            right.Margin = new Thickness(0,stacked ? 14 : 0,0,0);
        }

        private void Notify(string message, bool error)
        {
            Label("Message",message);
            Find<TextBlock>("Message").Foreground = Paint(error ? "Alert" : "Mint");
            _messageUntil = DateTime.UtcNow.AddSeconds(error ? 6 : 2.6);
            Show("MessageBar",true);
        }

        private void LoadOptions()
        {
            var s = _plugin.Settings ?? new PluginSettings();
            _loading = true;
            try
            {
                Find<CheckBox>("AutoConnect").IsChecked = s.AutoConnect;
                Find<CheckBox>("SyncMap").IsChecked = s.SendDynamicMap;
                Find<CheckBox>("Rotate").IsChecked = s.AutoRotateMap;
                Find<CheckBox>("Raw").IsChecked = s.PreferRawGameTelemetry;
                Find<CheckBox>("WebEnabled").IsChecked = s.EnableWebPreview;
                _rates.Clear();
                _rates.AddRange(new int[] { 10, 15, 20, 30 });
                if (!_rates.Contains(s.SendRateHz)) { _rates.Add(s.SendRateHz); _rates.Sort(); }
                _rate.Items.Clear();
                foreach (int value in _rates) _rate.Items.Add(value + " Hz");
                _rate.SelectedIndex = _rates.IndexOf(s.SendRateHz);
            }
            finally { _loading = false; }
        }

        private void RefreshPorts()
        {
            if (_searching) return;
            _searching = true;
            Btn("Refresh").IsEnabled = false;
            Label("PortTip","正在查找 USB 串口…");
            // WMI can take seconds on machines with many USB devices. Never block SimHub's UI.
            ThreadPool.QueueUserWorkItem(delegate
            {
                List<SerialPortEntry> found = BoardSerialTransport.EnumeratePorts();
                Dispatcher.BeginInvoke(new Action(delegate { ShowPorts(found); }));
            });
        }

        private void ShowPorts(List<SerialPortEntry> found)
        {
            string desired = _plugin.Settings == null ? "" : _plugin.Settings.PortName;
            _loading = true;
            try
            {
                _ports.Items.Clear();
                foreach (var entry in found)
                {
                    _ports.Items.Add(entry);
                    if (string.Equals(entry.PortName,desired,StringComparison.OrdinalIgnoreCase)) _ports.SelectedItem = entry;
                }
                if (_ports.SelectedIndex < 0 && !string.IsNullOrEmpty(desired))
                {
                    var missing = new SerialPortEntry { PortName = desired, DisplayName = desired + "（离线）" };
                    _ports.Items.Add(missing);
                    _ports.SelectedItem = missing;
                }
                if (_ports.SelectedIndex < 0 && _ports.Items.Count > 0) _ports.SelectedIndex = 0;
            }
            finally
            {
                _searching = false;
                _loading = false;
                Btn("Refresh").IsEnabled = true;
            }
            RefreshState();
        }

        private void PortSelected(object sender,SelectionChangedEventArgs e)
        {
            if (_loading || _plugin.Settings == null) return;
            var entry = _ports.SelectedItem as SerialPortEntry;
            if (entry == null || _plugin.Settings.PortName == entry.PortName) return;
            _plugin.Settings.PortName = entry.PortName;
            _plugin.ApplySettings();
            RefreshState();
        }

        private bool Checked(string name) { return Find<CheckBox>(name).IsChecked == true; }

        private void SettingsChanged(object sender,RoutedEventArgs e)
        {
            if (_loading || _plugin.Settings == null) return;
            var s = _plugin.Settings;
            s.AutoConnect = Checked("AutoConnect");
            s.SendDynamicMap = Checked("SyncMap");
            s.AutoRotateMap = Checked("Rotate");
            s.PreferRawGameTelemetry = Checked("Raw");
            s.EnableWebPreview = Checked("WebEnabled");
            if (_rate.SelectedIndex >= 0 && _rate.SelectedIndex < _rates.Count)
                s.SendRateHz = _rates[_rate.SelectedIndex];
            _plugin.ApplySettings();
            RefreshState();
        }

        private void ToggleConnection(object sender, RoutedEventArgs e)
        {
            if (_plugin.Settings == null) return;
            if (_plugin.GetBoardStatus().Connected)
            {
                Find<CheckBox>("AutoConnect").IsChecked = false;
                _plugin.DisconnectPort();
            }
            else
            {
                var port = _ports.SelectedItem as SerialPortEntry;
                if (port != null) _plugin.ConnectPort(port.PortName);
            }
            RefreshState();
        }

        private void OpenWeb(object sender,RoutedEventArgs e)
        {
            if (_plugin.Settings == null || !_plugin.Settings.EnableWebPreview) return;
            string url = _plugin.EnsureWebPreviewStarted();
            if (string.IsNullOrEmpty(url))
            {
                Notify("本机预览启动失败，请检查端口 " + _plugin.Settings.WebPreviewPort + " 是否被占用。",true);
                return;
            }
            try { Process.Start(url); }
            catch { Notify("无法打开浏览器，请访问 " + url,true); }
        }

        private void CopyLogs(object sender,RoutedEventArgs e)
        {
            if (string.IsNullOrEmpty(_lastLog)) return;
            try
            {
                Clipboard.SetText(_lastLog);
                Label("CopyLabel","已复制");
                _copiedUntil = DateTime.UtcNow.AddSeconds(2);
            }
            catch { Notify("剪贴板正忙，请稍后重试。",true); }
        }

        private void Step(bool next)
        {
            var board = _plugin.GetBoardStatus();
            if (!board.BoardOnline) _page = (_page+Pages.Length+(next ? 1 : -1))%Pages.Length;
            _plugin.TriggerPageStep(next);
            RefreshState();
        }

        private void UpdatePage(BoardStatusSnapshot board,TelemetrySnapshot session,CompiledTrackMap map)
        {
            bool legacy = board.BoardOnline && !string.IsNullOrEmpty(board.FirmwareVersion) &&
                !TelemetryMapper.HasThreePanels(board.FirmwareVersion);
            string[] names = legacy ? Legacy : Pages;
            bool confirmed = board.BoardOnline && board.BoardPage >= 0 && board.BoardPage < names.Length;
            if (confirmed) _page = board.BoardPage;
            if (_page >= names.Length) _page = 0;
            string caption = names[_page];
            Label("Page",caption);
            Label("PageIndex",(_page+1).ToString("00",CultureInfo.InvariantCulture));
            Label("PageTotal","/ " + names.Length.ToString("00",CultureInfo.InvariantCulture));
            bool live = !legacy && session != null;
            Label("Illustration",legacy ? "兼容模式" : live ? (session.IsDemo ? "模拟数据" : session.IsReplay ? "回放数据" : "实时遥测") :
                confirmed ? "布局示意" : "离线预览");
            string tip = confirmed ? " · 同步到设备和网页" : " · 预览页面";
            Btn("Previous").ToolTip = "上一页" + tip;
            Btn("Next").ToolTip = "下一页" + tip;
            Show("PageImage",!legacy);
            Show("LegacyLabel",legacy);
            if (legacy) { Label("LegacyLabel",caption); return; }

            var image = Find<Image>("PageImage");
            ImageSource source = live ? _dashboard.Update(session,map,_themeIndex,_page) : null;
            if (live && source == null)
            {
                Label("Illustration","仅布局示意");
                image.ToolTip = (_dashboard.Problem ?? "实时预览不可用") + "。请复制完整插件包并重启 SimHub。";
            }
            else image.ToolTip = null;
            string description = source == null ? caption + " · 布局示意" : _dashboard.Labels;
            if (AutomationProperties.GetName(image)!=description) AutomationProperties.SetName(image,description);
            // Keep the bezel, dimensions and page controls mounted through every transition.
            ImageSource next = source ?? SampleImage(_page);
            if (!ReferenceEquals(next,image.Source)) image.Source = next;
        }

        private void RefreshState()
        {
            RenderState(_plugin.GetBoardStatus(), _plugin.GetLatestTelemetry(), _plugin.GetCurrentTrackMap(),
                        _plugin.IsSimulationRunning, _plugin.WebPreviewRunning);
        }

        private static string Or(string value,string fallback)
        {
            return string.IsNullOrWhiteSpace(value) ? fallback : value;
        }

        private static string DemoTitle(CompiledTrackMap map)
        {
            if (map.LibraryId>0) return map.DisplayName;
            // SimHub cache files sometimes repeat the layout as both a name and a suffix.
            string name = map.DisplayName.Replace('_',' ').Trim();
            int dash = name.LastIndexOf('-');
            if (dash>0 && dash<name.Length-1 && name.Substring(0,dash).EndsWith(" "+name.Substring(dash+1),StringComparison.OrdinalIgnoreCase))
                name = name.Substring(0,dash);
            return CultureInfo.InvariantCulture.TextInfo.ToTitleCase(name);
        }

        private void RenderState(BoardStatusSnapshot board,TelemetrySnapshot snap,CompiledTrackMap map,
                                 bool simulating,bool webRunning)
        {
            var settings = _plugin.Settings ?? new PluginSettings();
            var now = DateTime.UtcNow;
            if (now >= _messageUntil) Show("MessageBar",false);
            Btn("Web").IsEnabled = settings.EnableWebPreview;
            Btn("Web").ToolTip = settings.EnableWebPreview ? "打开实时网页仪表" : "在设备设置里启用本机网页预览";
            ToolTipService.SetShowOnDisabled(Btn("Web"),true);
            PaintTheme(settings.Theme);
            if (_tab==3) { ShowThemeStatus(board); return; }
            string status = board.BoardOnline ? "已连接" : board.Connected ? "等待应答" : "未连接";
            string portName = Or(board.PortName,settings.PortName);
            string statePaint = board.BoardOnline ? "Mint" : board.Connected || !string.IsNullOrEmpty(board.LastError) ? "Alert" : "Dim";
            if (_tab == 1)
            {
                Label("LinkState",status + "  " + portName);
                Find<TextBlock>("LinkState").Foreground = Paint(statePaint);
                Btn("Connect").Content = board.Connected ? "断开连接" : "连接设备";
                Btn("Connect").IsEnabled = board.Connected || (!_searching && _ports.SelectedIndex >= 0);
                if (!_searching)
                {
                    string hint = board.Connected
                        ? "断开连接会同时关闭自动连接。"
                        : _ports.Items.Count == 0 ? "没有找到串口，接入设备后请刷新。"
                        : "选择设备串口后即可连接。";
                    if (!board.BoardOnline && !string.IsNullOrEmpty(board.LastError)) hint = board.LastError;
                    Label("PortTip",hint);
                    Find<TextBlock>("PortTip").Foreground = Paint(!board.BoardOnline && !string.IsNullOrEmpty(board.LastError) ? "Alert" : "Dim");
                }
                Label("WebEndpoint",!settings.EnableWebPreview ? "开启后可在浏览器查看实时仪表" :
                    webRunning ? "http://127.0.0.1:" + settings.WebPreviewPort + "/" :
                    "端口 " + settings.WebPreviewPort + " 未启动，可点网页预览重试");
                Find<TextBlock>("WebEndpoint").Foreground = Paint(settings.EnableWebPreview && !webRunning ? "Alert" : "Dim");
                return;
            }

            if (_tab == 2)
            {
                Label("Frames",board.FramesSent.ToString("N0",CultureInfo.InvariantCulture));
                Label("Maps",board.MapsSent.ToString("N0",CultureInfo.InvariantCulture));
                Label("LastReply",board.LastReplyUtc == DateTime.MinValue ? "—" : board.LastReplyUtc.ToLocalTime().ToString("HH:mm:ss"));
                Label("CarCount",board.BoardOnline ? board.BoardCarCount.ToString() : "—");
                Label("DeviceLine",status + "   " + portName + (board.BoardOnline ?
                    "    ·    " + board.FirmwareVersion + "    ·    " + board.BoardSource +
                    "    ·    " + (board.SupportsDynamicMap ? "支持动态地图" : "等待地图能力确认") : ""));
                string info = map == null ? "等待赛道数据" : map.DisplayName + "    ·    " + map.Source +
                    "    ·    " + map.Points.Length + " 点    ·    ID " + map.TrackId;
                if (board.BoardOnline && board.BoardMapTrackId > 0)
                    info += "    ·    设备 ID " + board.BoardMapTrackId + "（" + board.BoardMapPointCount + " 点）";
                Label("MapLine",info);
                Label("ErrorLine",Or(board.LastError,"无"));
                Find<TextBlock>("ErrorLine").Foreground = Paint(string.IsNullOrEmpty(board.LastError) ? "Mint" : "Alert");
                if (now >= _copiedUntil) Label("CopyLabel","复制日志");
                if (now >= _nextLogs)
                {
                    _nextLogs = now.AddMilliseconds(600);
                    RenderLog(_plugin.GetTransportLogs());
                }
                return;
            }

            bool active = snap != null && snap.Active && (!snap.IsDemo || simulating);
            bool demo = simulating || (active && snap.IsDemo);
            bool idle = !active && !demo;
            bool ready = !idle && map != null && map.Points.Length > 2 &&
                         (!active || snap.NumericTrackId==0 || snap.NumericTrackId==map.TrackId);
            string game = snap == null ? "" : Or(snap.GameName,"");
            if (game.Equals("iracing",StringComparison.OrdinalIgnoreCase)) game = "iRacing";
            Label("Connection",status);
            Label("ConnectionDetail",portName);
            Find<TextBlock>("Connection").Foreground = Paint(statePaint);
            Find<System.Windows.Shapes.Path>("LinkGlyph").Stroke = Paint(statePaint);
            var tile = Find<Border>("LinkTile");
            if (!(tile.Tag is bool) || (bool)tile.Tag != board.BoardOnline)
            {
                tile.Background = new SolidColorBrush(board.BoardOnline ? Color.FromRgb(28,48,44) : Color.FromRgb(33,37,43));
                tile.Tag = board.BoardOnline;
            }
            string mode = idle ? "等待游戏" : demo ? "模拟中" : snap.IsReplay ? "回放中" : "实况";
            Label("Game",mode);
            int cars = active && snap.Cars != null ? snap.Cars.Count : 0;
            Label("GameDetail",demo ? cars + " 辆车" : game);
            Find<TextBlock>("Game").Foreground = Paint(idle ? "White" : demo ? "Sky" : "Mint");
            Label("Rate",settings.SendRateHz.ToString());
            Label("Firmware",Or(board.FirmwareVersion,"—"));
            string circuit = idle ? "Spa-Francorchamps" : ready ? (demo ? DemoTitle(map) : map.DisplayName) :
                active ? Or(snap.TrackDisplayName,"当前赛道") : "正在载入赛道";
            Label("Circuit",circuit);
            Find<TextBlock>("Circuit").ToolTip = circuit;
            Label("Feed",idle ? "示例赛道" : demo ? "模拟赛道" : snap.IsReplay ? "回放" : "实时赛道");
            if (ready)
            {
                if (map.Source=="iRacing IBT") Label("Feed",demo ? "模拟 · 遥测图" : "iRacing 本机");
                else if (map.Source=="SimHub Disk Cache" || map.Source=="SimHub Cloud Cache") Label("Feed",demo ? "模拟 · 本机图" : "本机缓存");
                else if (map.Source=="Pitwall iRacing") Label("Feed",demo ? "模拟 · 内置图" : "内置地图");
                Find<TextBlock>("Feed").ToolTip=map.Source=="iRacing IBT" ? "按 iRacing 本机遥测记录的圈内进度还原" :
                    map.Source=="SimHub Cloud Cache" ? "SimHub 本机缓存的云端赛道" :
                    map.Source=="Live Recorded" ? "根据游戏车辆坐标采集" :
                    map.Source=="SimHub Disk Cache" ? "SimHub 本机赛道缓存" :
                    map.Source=="Pitwall iRacing" ? "Pitwall 本机赛道库" : "SimHub 当前赛道图";
            }
            else Find<TextBlock>("Feed").ToolTip=null;
            Find<TextBlock>("Feed").Foreground = Paint(idle ? "Dim" : demo ? "Sky" : "Mint");
            Show("Legend",ready && cars > 0);
            Show("IdleIndicator",idle);
            Show("AwaitMap",!idle && !ready);
            if (!idle && !ready)
            {
                int captured=snap!=null ? snap.MapCoverage : 0;
                Label("MapWaitTitle",captured>0 ? "正在采集赛道   "+captured+"%" : "等待赛道图");
                Label("MapWaitDetail",captured>0 ? "继续行驶，覆盖全圈后自动显示路线" : "等待 SimHub 提供赛道图或车辆坐标");
            }
            Label("MapNote",idle ? "进入赛道后自动更新" : ready && active && snap.Lap>0 ?
                "第 " + snap.Lap.Value.ToString("0",CultureInfo.InvariantCulture) + " 圈" : ready ? cars + " 辆车" : "");
            _monitor.SetData(ready ? map : null,active ? snap : null,idle);

            bool canCycle = simulating && _plugin.CanCycleSimulation;
            Show("Simulate",!simulating || canCycle);
            Show("Stop",simulating);
            Show("PlaySymbol",!simulating);
            bool canPlay=(idle || simulating) && !_plugin.GameRunning;
            Btn("Simulate").IsEnabled = canPlay;
            Btn("LibraryOpen").IsEnabled=canPlay;
            if (!canPlay) Show("LibraryPanel",false);
            else RefreshCircuitPicker();
            Btn("LibraryOpen").ToolTip=canPlay ? "搜索 iRacing 离线赛道，选择布局进行模拟" : "游戏已接管地图，退出游戏后可模拟";
            ToolTipService.SetShowOnDisabled(Btn("LibraryOpen"),true);
            Label("PlayLabel",simulating ? "切换赛道" : "开始模拟");
            AutomationProperties.SetName(Btn("Simulate"),simulating ? "切换赛道" : "开始模拟");
            Btn("Simulate").ToolTip = simulating ? "使用下一条本地缓存赛道" :
                active ? "退出游戏后可模拟" : "在仪表和网页中试跑 20 辆车。进入游戏后自动停止模拟。";
            ToolTipService.SetShowOnDisabled(Btn("Simulate"),true);
            string blocked = !board.BoardOnline ? "请先连接设备" : !settings.SendDynamicMap ? "请先在设备设置中打开同步赛道图" :
                             !ready ? "尚未加载赛道图" : "";
            Btn("Resend").IsEnabled = blocked.Length == 0;
            Btn("Resend").ToolTip = blocked.Length == 0 ? "将当前赛道图重新发送给仪表" : blocked;
            ToolTipService.SetShowOnDisabled(Btn("Resend"),true);
            UpdatePage(board,active ? snap : null,ready ? map : null);
        }

        private void RenderLog(string[] entries)
        {
            Btn("Copy").IsEnabled = entries.Length != 0;
            var box = Find<TextBox>("LogBox");
            string log = string.Join(Environment.NewLine,entries);
            if (log == _lastLog && box.Text.Length != 0) return;
            _lastLog = log;
            bool follow = box.VerticalOffset+box.ViewportHeight >= box.ExtentHeight-2;
            double offset = box.VerticalOffset;
            box.Text = entries.Length == 0 ? "暂无串口日志" : log;
            if (follow) box.ScrollToEnd();
            else box.ScrollToVerticalOffset(offset);
        }
    }
}
