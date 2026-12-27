using System;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace WaveshareRaceDisplay
{
    // The board, browser and settings pane consume the same ASCII frames.
    // The native renderer owns a single LVGL scene per process. The lock also
    // protects a second view reopening while the previous one is unloading.
    internal sealed class DashboardRenderer
    {
        private const int Width = 800, Height = 480, Stride = Width * 2;
        private const DllImportSearchPath Search = DllImportSearchPath.AssemblyDirectory | DllImportSearchPath.System32;
        private const CallingConvention Cdecl = CallingConvention.Cdecl;
        private static readonly object Sync = new object();
        private static CompiledTrackMap _loadedMap;
        private static readonly byte[] Wait = Encoding.ASCII.GetBytes(TelemetryMapper.WaitPacket);

        private static class X64
        {
            private const string Dll = "Pitwall.Dashboard.x64.dll";
            [DefaultDllImportSearchPaths(Search), DllImport(Dll, CallingConvention=Cdecl)]
            internal static extern int pitwall_track(byte[] packet, int size);
            [DefaultDllImportSearchPaths(Search), DllImport(Dll, CallingConvention=Cdecl)]
            internal static extern IntPtr pitwall_render(byte[] packet, int size, int theme, int page, uint now);
            [DefaultDllImportSearchPaths(Search), DllImport(Dll, CallingConvention=Cdecl)]
            internal static extern int pitwall_labels([Out] byte[] buffer, int capacity);
        }

        private static class X86
        {
            private const string Dll = "Pitwall.Dashboard.x86.dll";
            [DefaultDllImportSearchPaths(Search), DllImport(Dll, CallingConvention=Cdecl)]
            internal static extern int pitwall_track(byte[] packet, int size);
            [DefaultDllImportSearchPaths(Search), DllImport(Dll, CallingConvention=Cdecl)]
            internal static extern IntPtr pitwall_render(byte[] packet, int size, int theme, int page, uint now);
            [DefaultDllImportSearchPaths(Search), DllImport(Dll, CallingConvention=Cdecl)]
            internal static extern int pitwall_labels([Out] byte[] buffer, int capacity);
        }

        private readonly byte[] _labels = new byte[4096];
        private WriteableBitmap _frame;
        private string _packet;
        private int _page, _theme;
        private CompiledTrackMap _map;
        internal string Labels { get; private set; }
        internal string Problem { get; private set; }

        private static int Track(byte[] bytes)
        {
            int count = bytes == null ? 0 : bytes.Length;
            return Environment.Is64BitProcess ? X64.pitwall_track(bytes, count) : X86.pitwall_track(bytes, count);
        }

        private static void LoadMap(CompiledTrackMap map)
        {
            if (ReferenceEquals(map, _loadedMap)) return;
            Track(null);
            _loadedMap = null;
            if (map == null) return;
            int id = 0;
            foreach (string packet in map.MapPackets)
            {
                id = Track(Encoding.ASCII.GetBytes(packet));
                if (id < 0) break;
            }
            if (id == map.TrackId && id > 0) _loadedMap = map;
            else Track(null);
        }

        private static IntPtr Draw(byte[] data, int theme, int page)
        {
            uint now = unchecked((uint)Environment.TickCount);
            return Environment.Is64BitProcess
                ? X64.pitwall_render(data, data.Length, theme, page, now)
                : X86.pitwall_render(data, data.Length, theme, page, now);
        }

        internal ImageSource Update(TelemetrySnapshot session, CompiledTrackMap map, int theme, int page)
        {
            if (Problem != null) return null;
            string packet = session.Packet ?? TelemetryMapper.WaitPacket;
            if (_frame != null && ReferenceEquals(packet, _packet) && ReferenceEquals(map, _map) &&
                theme == _theme && page == _page) return _frame;
            try
            {
                lock (Sync)
                {
                    LoadMap(map);
                    IntPtr pixels = Draw(Encoding.ASCII.GetBytes(packet), theme, page);
                    // Never leave the last car's numbers on screen after an invalid frame.
                    if (pixels == IntPtr.Zero) pixels = Draw(Wait, theme, page);
                    if (pixels == IntPtr.Zero) return null;
                    if (_frame == null)
                        _frame = new WriteableBitmap(Width, Height, 96, 96, PixelFormats.Bgr565, null);
                    _frame.WritePixels(new Int32Rect(0, 0, Width, Height), pixels, Stride * Height, Stride);
                    int length = Environment.Is64BitProcess ? X64.pitwall_labels(_labels, _labels.Length)
                                                              : X86.pitwall_labels(_labels, _labels.Length);
                    Labels = Encoding.UTF8.GetString(_labels, 0, length);
                    _packet = packet;
                    _page = page;
                    _theme = theme;
                    _map = map;
                    return _frame;
                }
            }
            catch (DllNotFoundException) { Problem = "缺少实时预览组件"; }
            catch (BadImageFormatException) { Problem = "预览组件架构不匹配"; }
            catch (EntryPointNotFoundException) { Problem = "预览组件版本不匹配"; }
            return null;
        }
    }
}
