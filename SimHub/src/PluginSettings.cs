using System;

namespace WaveshareRaceDisplay
{
    public class PluginSettings
    {
        public string Theme { get; set; }
        public string PortName { get; set; }
        public bool AutoConnect { get; set; }
        public int SendRateHz { get; set; }
        public bool SendDynamicMap { get; set; }
        public bool AutoRotateMap { get; set; }
        public bool EnableWebPreview { get; set; }
        public int WebPreviewPort { get; set; }
        public bool PreferRawGameTelemetry { get; set; }

        public PluginSettings()
        {
            Theme = "redbull";
            PortName = "";
            AutoConnect = true;
            SendRateHz = 15;
            SendDynamicMap = true;
            AutoRotateMap = true;
            EnableWebPreview = true;
            WebPreviewPort = 47684;
            PreferRawGameTelemetry = true;
        }

        public void Normalize()
        {
            Theme = PitwallTheme.Normalize(Theme);
            if (PortName == null) PortName = "";
            PortName = PortName.Trim();
            if (SendRateHz < 5) SendRateHz = 5;
            if (SendRateHz > 30) SendRateHz = 30;
            if (WebPreviewPort < 1024 || WebPreviewPort > 65535) WebPreviewPort = 47684;
        }
    }
}
