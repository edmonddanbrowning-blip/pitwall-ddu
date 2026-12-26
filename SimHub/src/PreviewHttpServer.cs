using Newtonsoft.Json;
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Net;
using System.Text;
using System.Threading;

namespace WaveshareRaceDisplay
{
    public sealed class PreviewHttpServer : IDisposable
    {
        public LocalCircuitCache CircuitCache { get; set; }
        private readonly object _lock = new object();
        private HttpListener _listener;
        private Thread _thread;
        private volatile bool _running = false;
        private int _port = 47684;
        private string _epoch = Guid.NewGuid().ToString("N").Substring(0, 16);
        private int _navCount = 0;

        private TelemetrySnapshot _latestSnapshot = new TelemetrySnapshot();
        private CompiledTrackMap _latestMap = null;
        private BoardStatusSnapshot _latestBoard = new BoardStatusSnapshot();
        private Action<bool> _onNavigate;
        private volatile string _theme="redbull";
        public void SetTheme(string id) { _theme=PitwallTheme.Normalize(id); }
        private readonly string _previewHtml=LoadPreview();
        private DateTime _lastFrame=DateTime.MinValue;

        public string BaseUrl
        {
            get { return "http://127.0.0.1:" + _port.ToString(CultureInfo.InvariantCulture) + "/"; }
        }

        public bool IsRunning { get { return _running; } }

        public void Start(int port, Action<bool> onNavigate)
        {
            Stop();
            _port = port;
            _onNavigate = onNavigate;
            try
            {
                HttpListener listener = new HttpListener();
                listener.Prefixes.Add("http://127.0.0.1:" + port.ToString(CultureInfo.InvariantCulture) + "/");
                listener.Start();
                _listener = listener;
                _running = true;
                _thread = new Thread(ListenLoop);
                _thread.IsBackground = true;
                _thread.Name = "WavesharePreviewHttp";
                _thread.Start();
            }
            catch
            {
                _running = false;
            }
        }

        public void UpdateState(TelemetrySnapshot snapshot, CompiledTrackMap map, BoardStatusSnapshot board)
        {
            lock (_lock)
            {
                if (snapshot != null) {
                    _latestSnapshot = snapshot;
                    _lastFrame=DateTime.UtcNow;
                }
                _latestMap = map;
                if (board != null) _latestBoard = board;
            }
        }

        public void NotifyNavStep(bool next)
        {
            lock (_lock)
            {
                _navCount += next ? 1 : -1;
            }
        }

        public void Stop()
        {
            _running = false;
            HttpListener listener = _listener;
            _listener = null;
            if (listener != null)
            {
                try { listener.Stop(); } catch { }
                try { listener.Close(); } catch { }
            }
            if (_thread != null && _thread.IsAlive)
            {
                try { _thread.Join(800); } catch { }
            }
            _thread = null;
        }

        public void Dispose()
        {
            Stop();
        }

        private void ListenLoop()
        {
            while (_running && _listener != null)
            {
                try
                {
                    HttpListenerContext ctx = _listener.GetContext();
                    HandleContext(ctx);
                }
                catch
                {
                    if (!_running) break;
                }
            }
        }

        private void HandleContext(HttpListenerContext ctx)
        {
            try
            {
                string path = ctx.Request.Url != null ? ctx.Request.Url.AbsolutePath : "/";
                ctx.Response.Headers["Cache-Control"] = "no-store";

                ctx.Response.Headers["X-Race-Version"]=TelemetryMapper.Firmware;
                ctx.Response.Headers["X-Pitwall-Version"]=WaveshareRaceDisplayPlugin.Version;
                string theme=_theme;
                ctx.Response.Headers["X-Pitwall-Theme"]=theme;
                if (path == "/" || path == "/index.html" || path == "/lvgl")
                {
                    WriteResponse(ctx.Response, 200, "text/html; charset=utf-8", _previewHtml);
                }
                else if (path == "/frame")
                {
                    string packet;
                    int nav;
                    int mapRev = 0, mapId=0;
                    bool demo;
                    lock (_lock)
                    {
                        bool fresh=(DateTime.UtcNow-_lastFrame).TotalSeconds<=2;
                        packet = fresh ? _latestSnapshot.Packet : TelemetryMapper.WaitPacket;
                        demo=fresh && _latestSnapshot.IsDemo;
                        nav = _navCount;
                        if (fresh && _latestMap != null) {
                            mapRev=_latestMap.Revision;
                            mapId=_latestMap.TrackId;
                        }
                    }
                    ctx.Response.Headers["X-Race-Map-Id"]=mapId.ToString(CultureInfo.InvariantCulture);
                    ctx.Response.Headers["X-Race-Demo"]=demo?"1":"0";
                    ctx.Response.Headers["X-Race-Nav-Session"] = _epoch;
                    ctx.Response.Headers["X-Race-Nav-Count"] = nav.ToString(CultureInfo.InvariantCulture);
                    ctx.Response.Headers["X-Race-Map-Revision"] = mapRev.ToString(CultureInfo.InvariantCulture);
                    WriteResponse(ctx.Response, 200, "text/plain; charset=us-ascii", packet);
                }
                else if (path == "/map-packets")
                {
                    CompiledTrackMap map;
                    lock (_lock) { map = _latestMap; }
                    ctx.Response.Headers["X-Race-Map-Revision"]=(map!=null?map.Revision:0).ToString(CultureInfo.InvariantCulture);
                    string body = (map != null && map.MapPackets != null && map.MapPackets.Length > 0)
                        ? string.Join("\n", map.MapPackets) + "\n"
                        : "";
                    WriteResponse(ctx.Response, 200, "text/plain; charset=us-ascii", body);
                }
                else if (path == "/state")
                {
                    TelemetrySnapshot snap;
                    CompiledTrackMap map;
                    BoardStatusSnapshot board;
                    int nav;
                    lock (_lock)
                    {
                        snap = _latestSnapshot;
                        map = _latestMap;
                        board = _latestBoard;
                        nav = _navCount;
                    }
                    Dictionary<string, object> payload = new Dictionary<string, object>();
                    payload["theme"] = theme;
                    var cache=CircuitCache;
                    var index=cache!=null ? cache.Current : CircuitIndex.Default;
                    payload["iRacingLayouts"] = index.Count;
                    payload["iRacingBuiltIn"] = CircuitLibrary.Count;
                    payload["iRacingLocalLayouts"] = index.LocalCount;
                    payload["iRacingIbtLayouts"] = index.IbtCount;
                    payload["iRacingCacheRevision"] = index.Version;
                    payload["iRacingScanning"] = cache!=null && cache.Scanning;
                    payload["nav"] = nav;
                    payload["epoch"] = _epoch;
                    payload["telemetry"] = snap;
                    payload["board"] = board;
                    if (map != null)
                    {
                        Dictionary<string, object> m = new Dictionary<string, object>();
                        m["trackId"] = map.TrackId;
                        m["name"] = map.DisplayName;
                        m["source"] = map.Source;
                        m["libraryId"] = map.LibraryId;
                        m["revision"] = map.Revision;
                        int[][] pts = new int[map.Points.Length][];
                        for (int i = 0; i < map.Points.Length; i++)
                            pts[i] = new int[] { map.Points[i].X, map.Points[i].Y };
                        m["points"] = pts;
                        payload["map"] = m;
                    }
                    else
                    {
                        payload["map"] = null;
                    }
                    string json = JsonConvert.SerializeObject(payload);
                    WriteResponse(ctx.Response, 200, "application/json; charset=utf-8", json);
                }
                else if (path == "/nav")
                {
                    if (ctx.Request.HttpMethod!="POST" || ctx.Request.Headers["X-Race-Nav-Session"]!=_epoch) {
                        WriteResponse(ctx.Response,403,"text/plain","Navigation requires the current preview session.");
                        return;
                    }
                    string dir = ctx.Request.QueryString["dir"];
                    if (dir == "next" || dir == "prev")
                    {
                        bool next = (dir == "next");
                        if (_onNavigate != null) _onNavigate(next);
                        else NotifyNavStep(next);
                        WriteResponse(ctx.Response, 200, "application/json", "{\"ok\":true}");
                    }
                    else
                    {
                        WriteResponse(ctx.Response, 400, "application/json", "{\"ok\":false}");
                    }
                }
                else
                {
                    WriteResponse(ctx.Response, 404, "text/plain", "Not Found");
                }
            }
            catch
            {
                try { ctx.Response.Abort(); } catch { }
            }
        }

        private static void WriteResponse(HttpListenerResponse resp, int status, string contentType, string body)
        {
            byte[] bytes = Encoding.UTF8.GetBytes(body ?? "");
            resp.StatusCode = status;
            resp.ContentType = contentType;
            resp.ContentLength64 = bytes.Length;
            resp.OutputStream.Write(bytes, 0, bytes.Length);
            resp.OutputStream.Close();
        }

        private static string LoadPreview()
        {
            var assembly=typeof(PreviewHttpServer).Assembly;
            // A self-contained fallback keeps the SimHub entry usable even if
            // the external preview was omitted or has a different release.
            using (Stream stream=assembly.GetManifestResourceStream("WaveshareRaceDisplay.lvgl.html"))
            {
                if (stream==null) throw new InvalidOperationException("Missing driving display resource.");
                using (StreamReader input=new StreamReader(stream,Encoding.UTF8))
                    return input.ReadToEnd().Replace("<!-- SIMHUB_HOST -->","<meta name=\"simhub-preview\" content=\"2.1.0\">");
            }
        }
    }
}
