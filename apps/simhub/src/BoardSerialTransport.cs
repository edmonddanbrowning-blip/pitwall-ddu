using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO.Ports;
using System.Management;
using System.Text;
using System.Threading;

namespace WaveshareRaceDisplay
{
    public sealed class SerialPortEntry
    {
        public string PortName { get; set; }
        public string DisplayName { get; set; }
        public override string ToString() { return DisplayName; }
    }

    public sealed class BoardStatusSnapshot
    {
        public bool Connected;
        public string PortName;
        public string FirmwareVersion;
        public int BoardPage;
        public string BoardSource;
        public int BoardCarCount;
        public bool BoardOnline;
        public string RequestedTheme;
        public string BoardTheme;
        public string ThemeStorage;
        public bool SupportsThemes;
        public bool SupportsDynamicMap;
        public int BoardMapTrackId;
        public int BoardMapPointCount;
        public long FramesSent;
        public long MapsSent;
        public string LastError;
        public DateTime LastReplyUtc;
    }

    public sealed class BoardSerialTransport : IDisposable
    {
        private readonly ThemeLink _themes = new ThemeLink();
        private readonly object _lock = new object();
        private readonly Queue<string> _priorityQueue = new Queue<string>();
        private readonly List<string> _logs = new List<string>();
        private readonly ManualResetEvent _wakeEvent = new ManualResetEvent(false);

        private Thread _worker;
        private volatile bool _stopping = false;

        private string _desiredPort = "";
        private bool _autoConnect = true;
        private int _sendRateHz = 15;
        private bool _sendDynamicMap = true;
        private bool _manualConnectRequested = false;
        private bool _manualDisconnectRequested = false;
        private bool _forceResendMap = false;

        private string _latestPacket = TelemetryMapper.WaitPacket;
        private DateTime _latestPacketUtc = DateTime.MinValue;
        private CompiledTrackMap _latestMap = null;

        // Live board state
        private SerialPort _port = null;
        private string _openPortName = "";
        private readonly StringBuilder _rxBuffer = new StringBuilder(1024);
        private string _firmware = "";
        private int _boardPage = -1;
        private string _boardSource = "";
        private int _boardCarCount = 0;
        private bool _supportsDynamicMap = false;
        private int _boardMapTrackId = 0;
        private int _boardMapPoints = 0;
        private DateTime _lastReplyUtc = DateTime.MinValue;
        private DateTime _connectedAtUtc = DateTime.MinValue;
        private long _framesSent = 0;
        private long _mapsSent = 0;
        private string _lastError = "";

        private int _lastSentMapRevision = -1;
        private int _lastSentMapId;
        private DateTime _lastMapSendUtc = DateTime.MinValue;
        private DateTime _lastTelemetrySendUtc = DateTime.MinValue;
        private DateTime _lastInfoQueryUtc = DateTime.MinValue;
        private DateTime _lastMapQueryUtc = DateTime.MinValue;
        private DateTime _lastReconnectAttemptUtc = DateTime.MinValue;

        public void Start(PluginSettings settings)
        {
            ApplySettings(settings);
            _stopping = false;
            _worker = new Thread(WorkerLoop);
            _worker.IsBackground = true;
            _worker.Name = "WaveshareRaceDisplaySerial";
            _worker.Start();
        }

        public void ApplySettings(PluginSettings settings)
        {
            if (settings == null) return;
            lock (_lock)
            {
                string nextPort = (settings.PortName ?? "").Trim();
                bool portChanged = !string.Equals(nextPort, _desiredPort, StringComparison.OrdinalIgnoreCase);
                _desiredPort = nextPort;
                _autoConnect = settings.AutoConnect;
                _themes.Select(settings.Theme);
                _sendRateHz = Math.Max(5, Math.Min(30, settings.SendRateHz));
                _sendDynamicMap = settings.SendDynamicMap;
                if (portChanged && _port != null)
                {
                    _manualDisconnectRequested = true;
                }
            }
            _wakeEvent.Set();
        }

        public void RequestConnect(string portName)
        {
            lock (_lock)
            {
                _desiredPort = (portName ?? "").Trim();
                _manualConnectRequested = true;
                _manualDisconnectRequested = false;
                _lastError = "";
            }
            _wakeEvent.Set();
        }

        public void RequestDisconnect()
        {
            lock (_lock)
            {
                _manualDisconnectRequested = true;
                _manualConnectRequested = false;
                _autoConnect = false;
            }
            _wakeEvent.Set();
        }

        public void EnqueueNavigation(bool next)
        {
            lock (_lock)
            {
                if (_port!=null && _port.IsOpen && _priorityQueue.Count < 16)
                    _priorityQueue.Enqueue(next ? "NAV1|NEXT" : "NAV1|PREV");
            }
            _wakeEvent.Set();
        }

        public void ForceResendMap()
        {
            lock (_lock)
            {
                _forceResendMap = true;
            }
            _wakeEvent.Set();
        }

        public void UpdateTelemetry(string packet)
        {
            if (string.IsNullOrEmpty(packet)) return;
            lock (_lock)
            {
                _latestPacket = packet;
                _latestPacketUtc = DateTime.UtcNow;
            }
        }

        public void UpdateTelemetry(string packet,CompiledTrackMap map)
        {
            lock (_lock)
            {
                _latestPacket=string.IsNullOrEmpty(packet) ? TelemetryMapper.WaitPacket : packet;
                _latestPacketUtc=DateTime.UtcNow;
                if (_latestMap!=map) { _latestMap=map; _wakeEvent.Set(); }
            }
        }

        public void UpdateTrackMap(CompiledTrackMap map)
        {
            lock (_lock)
            {
                bool changed = (map != null && (_latestMap == null || map.TrackId != _latestMap.TrackId || map.Revision != _latestMap.Revision));
                _latestMap = map;
                if (changed) _wakeEvent.Set();
            }
        }

        public bool BoardSupportsDynamicMap
        {
            get { lock (_lock) { return _supportsDynamicMap; } }
        }

        public int MaxSupportedCars
        {
            get
            {
                lock (_lock)
                {
                    if (_port==null || !_port.IsOpen) return 20;
                    return TelemetryMapper.CarLimit(FreshFirmware(DateTime.UtcNow));
                }
            }
        }

        private string FreshFirmware(DateTime now)
        {
            return (now-_lastReplyUtc).TotalSeconds<3.5 ? _firmware : "";
        }

        public BoardStatusSnapshot GetStatus()
        {
            lock (_lock)
            {
                DateTime now = DateTime.UtcNow;
                bool connected = _port != null && _port.IsOpen;
                bool online = connected && _lastReplyUtc != DateTime.MinValue && (now - _lastReplyUtc).TotalSeconds < 3.5;
                return new BoardStatusSnapshot
                {
                    Connected = connected,
                    PortName = connected ? _openPortName : _desiredPort,
                    FirmwareVersion = online ? _firmware : "",
                    RequestedTheme = _themes.Wanted,
                    SupportsThemes = online && _firmware==TelemetryMapper.Firmware,
                    BoardTheme = online && _themes.Current(now) ? _themes.Confirmed : "",
                    ThemeStorage = online && _themes.Current(now) ? _themes.Storage : "",
                    BoardPage = online ? _boardPage : -1,
                    BoardSource = online ? _boardSource : "",
                    BoardCarCount = online ? _boardCarCount : 0,
                    BoardOnline = online,
                    SupportsDynamicMap = online && _supportsDynamicMap,
                    BoardMapTrackId = online ? _boardMapTrackId : 0,
                    BoardMapPointCount = online ? _boardMapPoints : 0,
                    FramesSent = _framesSent,
                    MapsSent = _mapsSent,
                    LastError = _lastError,
                    LastReplyUtc = _lastReplyUtc
                };
            }
        }

        public string[] GetLogs()
        {
            lock (_lock)
            {
                return _logs.ToArray();
            }
        }

        private void AddLog(string msg)
        {
            string line = DateTime.Now.ToString("HH:mm:ss", CultureInfo.InvariantCulture) + "  " + msg;
            lock (_lock)
            {
                _logs.Add(line);
                if (_logs.Count > 60) _logs.RemoveAt(0);
            }
        }

        public static List<SerialPortEntry> EnumeratePorts()
        {
            string[] rawNames;
            try { rawNames = SerialPort.GetPortNames(); }
            catch { rawNames = new string[0]; }

            Dictionary<string, string> friendly = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            try
            {
                using (ManagementObjectSearcher searcher = new ManagementObjectSearcher(
                    "SELECT Name FROM Win32_PnPEntity WHERE Name LIKE '%(COM%'"))
                {
                    foreach (ManagementObject obj in searcher.Get())
                    {
                        string name = Convert.ToString(obj["Name"]);
                        if (string.IsNullOrEmpty(name)) continue;
                        int start = name.LastIndexOf("(COM", StringComparison.OrdinalIgnoreCase);
                        int end = start >= 0 ? name.IndexOf(')', start) : -1;
                        if (start >= 0 && end > start + 1)
                        {
                            string portKey = name.Substring(start + 1, end - start - 1).Trim();
                            friendly[portKey] = name.Trim();
                        }
                    }
                }
            }
            catch
            {
                // WMI optional; raw COM names still work
            }

            List<string> unique = new List<string>();
            HashSet<string> seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            for (int i = 0; i < rawNames.Length; i++)
            {
                string p = (rawNames[i] ?? "").Trim();
                if (p.Length > 0 && seen.Add(p)) unique.Add(p);
            }
            unique.Sort(delegate(string a, string b)
            {
                int na, nb;
                bool pa = int.TryParse(a.Length > 3 ? a.Substring(3) : "", out na);
                bool pb = int.TryParse(b.Length > 3 ? b.Substring(3) : "", out nb);
                if (pa && pb) return na.CompareTo(nb);
                return string.Compare(a, b, StringComparison.OrdinalIgnoreCase);
            });

            List<SerialPortEntry> result = new List<SerialPortEntry>(unique.Count);
            for (int i = 0; i < unique.Count; i++)
            {
                string port = unique[i];
                string desc;
                if (!friendly.TryGetValue(port, out desc)) desc = port;
                result.Add(new SerialPortEntry { PortName = port, DisplayName = desc });
            }
            return result;
        }

        private void WorkerLoop()
        {
            while (!_stopping)
            {
                try
                {
                    StepOnce();
                }
                catch (Exception ex)
                {
                    AddLog("串口循环异常: " + ex.Message);
                    ClosePortSafe("串口异常: " + ex.Message);
                    Thread.Sleep(500);
                }
                _wakeEvent.WaitOne(15);
                _wakeEvent.Reset();
            }
            ClosePortSafe("");
        }

        private void StepOnce()
        {
            DateTime now = DateTime.UtcNow;

            string desiredPort;
            bool autoConnect;
            bool manualConnect;
            bool manualDisconnect;
            int sendRateHz;
            bool sendDynamicMap;
            bool forceResendMap;
            string latestPacket;
            DateTime latestPacketUtc;
            CompiledTrackMap latestMap;

            lock (_lock)
            {
                desiredPort = _desiredPort;
                autoConnect = _autoConnect;
                manualConnect = _manualConnectRequested;
                manualDisconnect = _manualDisconnectRequested;
                sendRateHz = _sendRateHz;
                sendDynamicMap = _sendDynamicMap;
                forceResendMap = _forceResendMap;
                latestPacket = _latestPacket;
                latestPacketUtc = _latestPacketUtc;
                latestMap = _latestMap;
                _manualConnectRequested = false;
                _manualDisconnectRequested = false;
                _forceResendMap = false;
            }

            if (manualDisconnect && _port != null)
            {
                ClosePortSafe("");
                AddLog("已断开串口连接");
                return;
            }

            if (_port == null || !_port.IsOpen)
            {
                if (!string.IsNullOrEmpty(desiredPort) &&
                    (manualConnect || (autoConnect && (now - _lastReconnectAttemptUtc).TotalSeconds >= 2.0)))
                {
                    _lastReconnectAttemptUtc = now;
                    TryOpenPort(desiredPort);
                }
                return;
            }

            // 1. Drain any priority commands (e.g. NAV1|NEXT / NAV1|PREV) immediately
            while (true)
            {
                string cmd = null;
                lock (_lock)
                {
                    if (_priorityQueue.Count > 0) cmd = _priorityQueue.Dequeue();
                }
                if (cmd == null) break;
                if (!WriteLine(cmd)) return;
                AddLog("发送指令: " + cmd);
            }

            string version=FreshFirmware(now);
            string themeCommand;
            lock (_lock) themeCommand=_themes.Poll(version,now);
            if (themeCommand!=null && !WriteLine(themeCommand)) return;
            bool canMap=sendDynamicMap && _supportsDynamicMap && !string.IsNullOrEmpty(version);
            // 2. Send dynamic track map chunks if needed
            if (canMap && latestMap != null && latestMap.MapPackets != null && latestMap.MapPackets.Length > 0)
            {
                bool revChanged = latestMap.Revision != _lastSentMapRevision || latestMap.TrackId != _lastSentMapId;
                bool boardNeedsResync = _supportsDynamicMap && _boardMapTrackId != latestMap.TrackId &&
                                        (now - _lastMapSendUtc).TotalSeconds >= 2.5;
                if (forceResendMap || revChanged || boardNeedsResync)
                {
                    SendTrackMapChunks(latestMap);
                    if (_port == null || !_port.IsOpen) return;
                }
            }

            else if (_supportsDynamicMap && !string.IsNullOrEmpty(version) &&
                     (_lastSentMapId>0 || (_boardMapTrackId>0 && (now-_lastMapSendUtc).TotalSeconds>=2.5)))
            {
                // Never keep a simulated or previous layout on the device after a session switch.
                if (!WriteLine("MAP1|0|0|0|") || !WriteLine("RACEMAP?")) return;
                _lastSentMapRevision=-1;
                _lastSentMapId=0;
                _lastMapSendUtc=now;
            }

            // 3. Send telemetry frame at configured cadence
            bool stale = latestPacketUtc == DateTime.MinValue || (now - latestPacketUtc).TotalSeconds > 2.0;
            string frameToSend = stale ? TelemetryMapper.WaitPacket : latestPacket;
            double intervalMs = (frameToSend == TelemetryMapper.WaitPacket) ? 500.0 : (1000.0 / sendRateHz);
            if ((now - _lastTelemetrySendUtc).TotalMilliseconds >= intervalMs)
            {
                _lastTelemetrySendUtc = now;
                frameToSend = TelemetryMapper.ForBoard(frameToSend,version,canMap && latestMap!=null);
                if (!WriteLine(frameToSend)) return;
                if (frameToSend != TelemetryMapper.WaitPacket)
                {
                    lock (_lock) { _framesSent++; }
                }
            }

            // 4. Periodic board health & map-sync queries
            if ((now - _lastInfoQueryUtc).TotalSeconds >= 1.0)
            {
                _lastInfoQueryUtc = now;
                if (!WriteLine("RACEINFO?")) return;
            }
            if ((now - _lastMapQueryUtc).TotalSeconds >= 2.0)
            {
                _lastMapQueryUtc = now;
                if (!WriteLine("RACEMAP?")) return;
            }

            // 5. Read incoming replies
            ReadIncomingLines(now);
        }

        private void TryOpenPort(string portName)
        {
            try
            {
                SerialPort sp = new SerialPort();
                sp.PortName = portName;
                sp.BaudRate = 115200;
                sp.DataBits = 8;
                sp.Parity = Parity.None;
                sp.StopBits = StopBits.One;
                sp.Handshake = Handshake.None;
                // Keep DTR/RTS low so opening the ESP32-S3 native USB port never triggers reset
                sp.DtrEnable = false;
                sp.RtsEnable = false;
                sp.ReadTimeout = 50;
                sp.WriteTimeout = 300;
                sp.Encoding = Encoding.ASCII;
                sp.Open();

                lock (_lock)
                {
                    _port = sp;
                    _openPortName = portName;
                    _connectedAtUtc = DateTime.UtcNow;
                    _lastReplyUtc = DateTime.MinValue;
                    _firmware = "";
                    _themes.Reset();
                    _rxBuffer.Clear();
                    _boardPage = -1;
                    _boardSource = "";
                    _boardCarCount = 0;
                    _supportsDynamicMap = false;
                    _boardMapTrackId = 0;
                    _boardMapPoints = 0;
                    _lastSentMapRevision = -1;
                    _lastInfoQueryUtc = DateTime.MinValue;
                    _lastMapQueryUtc = DateTime.MinValue;
                    _lastError = "";
                }
                _rxBuffer.Length = 0;

                // Terminate any partial line left on board from previous disconnect
                WriteLine("");
                AddLog("已连接串口 " + portName + " (115200, DTR/RTS=Off)");
            }
            catch (Exception ex)
            {
                lock (_lock)
                {
                    _lastError = "无法打开 " + portName + ": " + ex.Message;
                }
                AddLog("打开 " + portName + " 失败: " + ex.Message);
            }
        }

        private void SendTrackMapChunks(CompiledTrackMap map)
        {
            string[] chunks = map.MapPackets;
            for (int i = 0; i < chunks.Length; i++)
            {
                if (!WriteLine(chunks[i])) return;
                // Gentle pacing keeps ESP32-S3 USB RX buffer & LVGL tick completely smooth
                if (i + 1 < chunks.Length) Thread.Sleep(12);
            }
            _lastSentMapRevision = map.Revision;
            _lastSentMapId = map.TrackId;
            _lastMapSendUtc = DateTime.UtcNow;
            lock (_lock) { _mapsSent++; }
            AddLog(string.Format(CultureInfo.InvariantCulture,
                "已下发赛道地图 [{0}] (ID={1}, {2}点, {3}包, 来源={4})",
                map.DisplayName, map.TrackId, map.Points.Length, chunks.Length, map.Source));
        }

        private bool WriteLine(string line)
        {
            SerialPort sp = _port;
            if (sp == null || !sp.IsOpen) return false;
            try
            {
                byte[] bytes = Encoding.ASCII.GetBytes((line ?? "") + "\n");
                sp.Write(bytes, 0, bytes.Length);
                return true;
            }
            catch (Exception ex)
            {
                AddLog("串口写入中断: " + ex.Message);
                ClosePortSafe("串口写入中断: " + ex.Message);
                return false;
            }
        }

        private void ReadIncomingLines(DateTime now)
        {
            SerialPort sp = _port;
            if (sp == null || !sp.IsOpen) return;
            try
            {
                int avail = sp.BytesToRead;
                if (avail <= 0) return;
                int toRead = Math.Min(avail, 4096);
                byte[] buf = new byte[toRead];
                int read = sp.Read(buf, 0, toRead);
                if (read <= 0) return;
                _rxBuffer.Append(Encoding.ASCII.GetString(buf, 0, read));

                while (true)
                {
                    string all = _rxBuffer.ToString();
                    int nl = all.IndexOf('\n');
                    if (nl < 0) break;
                    string line = all.Substring(0, nl).Trim('\r', ' ');
                    _rxBuffer.Remove(0, nl + 1);
                    if (line.Length > 0) ParseBoardReply(line, now);
                }

                if (_rxBuffer.Length > 2048)
                {
                    _rxBuffer.Remove(0, _rxBuffer.Length - 512);
                }
            }
            catch (Exception ex)
            {
                AddLog("串口读取中断: " + ex.Message);
                ClosePortSafe("串口读取中断: " + ex.Message);
            }
        }

        private void ParseBoardReply(string line, DateTime now)
        {
            int infoIdx = line.IndexOf("RACEINFO|", StringComparison.Ordinal);
            if (infoIdx >= 0)
            {
                string[] f = line.Substring(infoIdx + 9).Split('|');
                if (f.Length >= 9)
                {
                    int page, count;
                    if (int.TryParse(f[1], NumberStyles.Integer, CultureInfo.InvariantCulture, out page) &&
                        int.TryParse(f[3], NumberStyles.Integer, CultureInfo.InvariantCulture, out count))
                    {
                        int pageCount=TelemetryMapper.HasThreePanels(f[0]) ? 3 : 4;
                        if (page<0 || page>=pageCount || count<0 || count>TelemetryMapper.CarLimit(f[0]) ||
                            (f[2]!="LIVE" && f[2]!="REPLAY" && f[2]!="WAIT" && f[2]!="DEMO")) return;
                        bool firstOnline;
                        lock (_lock)
                        {
                            firstOnline = (_lastReplyUtc == DateTime.MinValue);
                            _firmware = f[0];
                            _boardPage = page;
                            _boardSource = f[2];
                            _boardCarCount = count;
                            _lastReplyUtc = now;
                        }
                        if (firstOnline)
                        {
                            AddLog("开发板已应答: 固件 " + f[0] + " / 当前页=" + page + " / 模式=" + f[2]);
                        }
                    }
                }
                return;
            }

            if (line.StartsWith("RACETHEME|",StringComparison.Ordinal))
            {
                bool changed;
                lock (_lock) changed=_firmware==TelemetryMapper.Firmware && _themes.Accept(line,now);
                if (changed) AddLog("仪表主题应答  " + line.Substring(10).Replace("|","  "));
                return;
            }
            int mapIdx = line.IndexOf("RACEMAP|", StringComparison.Ordinal);
            if (mapIdx >= 0)
            {
                string[] f = line.Substring(mapIdx + 8).Split('|');
                if (f.Length >= 3)
                {
                    int trackId, ptCount;
                    if (int.TryParse(f[0], NumberStyles.Integer, CultureInfo.InvariantCulture, out trackId) &&
                        int.TryParse(f[1], NumberStyles.Integer, CultureInfo.InvariantCulture, out ptCount))
                    {
                        bool firstMapAck;
                        lock (_lock)
                        {
                            firstMapAck = !_supportsDynamicMap;
                            _supportsDynamicMap = true;
                            _boardMapTrackId = trackId;
                            _boardMapPoints = ptCount;
                        }
                        if (firstMapAck)
                        {
                            AddLog("检测到动态赛道地图固件支持 (RACEMAP OK)");
                        }
                    }
                }
            }
        }

        private void ClosePortSafe(string error)
        {
            SerialPort sp;
            lock (_lock)
            {
                sp = _port;
                _port = null;
                _openPortName = "";
                _priorityQueue.Clear();
                _firmware = "";
                _themes.Reset();
                _rxBuffer.Clear();
                _boardPage = -1;
                _boardSource = "";
                _boardCarCount = 0;
                _supportsDynamicMap = false;
                _boardMapTrackId = 0;
                _boardMapPoints = 0;
                _lastReplyUtc = DateTime.MinValue;
                if (!string.IsNullOrEmpty(error)) _lastError = error;
            }
            if (sp != null)
            {
                try { if (sp.IsOpen) sp.Close(); } catch { }
                try { sp.Dispose(); } catch { }
            }
        }

        public void Dispose()
        {
            _stopping = true;
            _wakeEvent.Set();
            if (_worker != null && _worker.IsAlive)
            {
                try { _worker.Join(1500); } catch { }
            }
            ClosePortSafe("");
            try { _wakeEvent.Close(); } catch { }
        }
    }
}
