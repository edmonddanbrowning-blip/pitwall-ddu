using System;
using System.Globalization;
using System.Text;
using System.Text.RegularExpressions;
using GameReaderCommon;

namespace WaveshareRaceDisplay
{
    // A configuration such as "GP", "South" or "International" is never a venue.
    // Match the whole venue and layout, not a score based on common substrings.
    internal sealed class TrackIdentity
    {
        private readonly string _game, _id, _name, _layout, _display, _configuredId;
        private readonly double _meters;
        private static readonly Regex Distance = new Regex(@"-(\d{3,6}(?:[.,]\d+)?)$", RegexOptions.CultureInvariant);

        public TrackIdentity(string game, StatusDataBase nd)
        {
            _game=Key(game);
            _id=Key(nd.TrackId);
            _name=Key(nd.TrackName);
            _display=Key(nd.TrackNameWithConfig);
            _configuredId=Key(nd.TrackIdWithConfig);
            _layout=Layout(nd.TrackConfig);
            _meters=nd.ReportedTrackLength>0 ? nd.ReportedTrackLength : nd.TrackLength;
        }

        internal static string Key(string value)
        {
            if (string.IsNullOrWhiteSpace(value)) return "";
            var result=new StringBuilder();
            foreach(char c in value.Normalize(NormalizationForm.FormKD))
                if (char.IsLetterOrDigit(c)) result.Append(char.ToLowerInvariant(c));
            return result.ToString();
        }

        private static string Layout(string value)
        {
            string k=Key(value);
            return k=="gp" ? "grandprix" : k;
        }

        private bool BaseName(string k)
        {
            return k.Length>0 && (k==_id || k==_name);
        }
        private bool MatchFull(string k)
        {
            if (k.Length==0 || (_id.Length==0 && _name.Length==0)) return false;
            if (_layout.Length==0) return BaseName(k) || k==_display || k==_configuredId;
            if ((_id.Length>0 && k==_id+_layout) || (_name.Length>0 && k==_name+_layout)) return true;
            if (_layout=="grandprix" && ((_id.Length>0 && k==_id+"gp") || (_name.Length>0 && k==_name+"gp"))) return true;
            if (k==_layout) return false;
            if (BaseName(k)) return k.EndsWith(_layout,StringComparison.Ordinal);
            return k==_display || k==_configuredId;
        }

        public bool LengthMatches(double meters)
        {
            return !(_meters>=100 && meters>=100) || Math.Abs(_meters-meters)<=Math.Max(70,_meters*.035);
        }
        public bool AcceptRecord(string game, string name, string display, string layout, double length, bool anonymous)
        {
            string cfg=Layout(layout);
            if (!string.IsNullOrWhiteSpace(game) && Key(game)!=_game) return false;
            if (!LengthMatches(length)) return false;
            if (cfg.Length>0 && cfg!=_layout) return false;
            string key=Key(name), label=Key(display);
            if (key.Length==0 && label.Length==0) return anonymous;
            if (key.Length>0 && !BaseName(key) && !MatchFull(key)) return false;
            if (cfg.Length>0 && (BaseName(key) || BaseName(label))) return true;
            return MatchFull(key) || MatchFull(label);
        }

        internal static string WithoutLength(string stem)
        {
            return Distance.Replace(stem,"");
        }
        public bool Filename(string stem, bool cloud)
        {
            if (MatchFull(Key(stem))) return true;
            if (!cloud) return false;
            Match suffix=Distance.Match(stem);
            double length;
            return suffix.Success && double.TryParse(suffix.Groups[1].Value.Replace(',','.'), NumberStyles.AllowDecimalPoint,
                CultureInfo.InvariantCulture,out length) && LengthMatches(length) &&
                MatchFull(Key(stem.Substring(0,suffix.Index)));
        }
    }
}
