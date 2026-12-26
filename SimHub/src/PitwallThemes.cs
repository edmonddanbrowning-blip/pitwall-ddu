using System;
using System.IO;
using Newtonsoft.Json;

namespace WaveshareRaceDisplay
{
    internal sealed class PitwallTheme
    {
        public string Id { get; set; }
        public string Name { get; set; }
        public string Team { get; set; }
        public string[] Colors { get; set; }
        public string[] Stripes { get; set; }

        public static readonly PitwallTheme[] All = Load();
        private static PitwallTheme[] Load()
        {
            using (var stream = typeof(PitwallTheme).Assembly.GetManifestResourceStream("WaveshareRaceDisplay.themes.json"))
            using (var reader = new StreamReader(stream))
                return JsonConvert.DeserializeObject<PitwallTheme[]>(reader.ReadToEnd());
        }

        public static int Find(string name)
        {
            for (int i=0; i<All.Length; i++) if (All[i].Id==name) return i;
            return -1;
        }
        public static string Normalize(string name)
        {
            return Find(name)>=0 ? name : All[0].Id;
        }
    }

    // Guarded by BoardSerialTransport's lock. This is a last-selection-wins
    // channel. A flurry of choices must never fill the page navigation queue.
    internal sealed class ThemeLink
    {
        public string Wanted = "redbull";
        public string Confirmed = "";
        public string Storage = "";
        private DateTime _next;
        private DateTime _seen;
        private bool _query = true;

        public void Reset()
        {
            Confirmed = Storage = "";
            _next = _seen = DateTime.MinValue;
            _query = true;
        }

        public void Select(string id)
        {
            id = PitwallTheme.Normalize(id);
            if (id==Wanted) return;
            Wanted=id;
            _next=DateTime.MinValue;
        }

        public bool Current(DateTime now)
        {
            return Confirmed.Length>0 && (now-_seen).TotalSeconds<6;
        }

        public string Poll(string version,DateTime now)
        {
            if (version!=TelemetryMapper.Firmware || now<_next) return null;
            if (_query)
            {
                _query=false;
                _next=now.AddMilliseconds(550);
                return "RACETHEME?";
            }
            if (Confirmed!=Wanted)
            {
                _next=now.AddMilliseconds(850);
                return "THEME1|"+Wanted;
            }
            _next=now.AddMilliseconds(Storage=="PENDING" ? 580 : 2400);
            return "RACETHEME?";
        }

        public bool Accept(string reply,DateTime now)
        {
            if (!reply.StartsWith("RACETHEME|",StringComparison.Ordinal)) return false;
            string[] fields=reply.Split('|');
            if (fields.Length!=3 || PitwallTheme.Find(fields[1])<0 ||
                (fields[2]!="PENDING" && fields[2]!="SAVED" && fields[2]!="RAM")) return false;
            bool changed=fields[1]!=Confirmed || fields[2]!=Storage;
            Confirmed=fields[1];
            Storage=fields[2];
            _seen=now;
            _next=now.AddMilliseconds(Confirmed!=Wanted ? 60 : Storage=="PENDING" ? 580 : 2400);
            return changed;
        }
    }
}
