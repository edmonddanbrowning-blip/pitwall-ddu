using System;
using System.Collections.Generic;
using System.Globalization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;

namespace WaveshareRaceDisplay
{
    // Present the selected panel using the same snapshot as the map. Never populate
    // missing game fields from a demo frame, and never interpret a best lap as a gap.
    public sealed partial class SettingsControl
    {
        private readonly Border[] _leds = new Border[16];
        private readonly Border[] _rows = new Border[7];
        private readonly TextBlock[,] _fields = new TextBlock[7,4];
        private static readonly CultureInfo Invariant = CultureInfo.InvariantCulture;

        private void BuildSessionPanel()
        {
            var leds = Find<UniformGrid>("ShiftLights");
            for (int i=0; i<_leds.Length; i++)
            {
                var light = new Border { CornerRadius = new CornerRadius(1.5), Margin = new Thickness(2,0,2,0) };
                leds.Children.Add(light);
                _leds[i] = light;
            }
            var table = Find<UniformGrid>("Drivers");
            for (int row=0; row<_rows.Length; row++)
            {
                var grid = new Grid();
                var strip = new Border { Child = grid, CornerRadius = new CornerRadius(4), Padding = new Thickness(9,0,9,0) };
                table.Children.Add(strip);
                _rows[row] = strip;
                foreach (int width in new int[]{48,52,0,86})
                    grid.ColumnDefinitions.Add(new ColumnDefinition { Width = width == 0 ? new GridLength(1,GridUnitType.Star) : new GridLength(width) });
                for (int col=0; col<4; col++)
                {
                    var cell = new TextBlock { FontSize=14, VerticalAlignment=VerticalAlignment.Center, TextTrimming=TextTrimming.CharacterEllipsis };
                    if (col == 3) cell.HorizontalAlignment = HorizontalAlignment.Right;
                    Grid.SetColumn(cell,col);
                    grid.Children.Add(cell);
                    _fields[row,col] = cell;
                }
            }
        }

        private static bool Number(double? n)
        {
            return n.HasValue && !(double.IsNaN(n.Value) || double.IsInfinity(n.Value));
        }

        private static string Value(double? n)
        {
            return Number(n) && n >= 0 ? n.Value.ToString("0",Invariant) : "—";
        }

        private static string LapText(double? seconds,bool running)
        {
            if (!Number(seconds) || seconds<0 || seconds>=86400 || (!running && seconds==0)) return "—";
            int ms=(int)Math.Round(seconds.Value*1000);
            return string.Format(Invariant,"{0}:{1:00}.{2:000}",ms/60000,ms/1000%60,ms%1000);
        }

        private static string Signed(double diff)
        {
            if (!Number(diff)) return "—";
            if (Math.Abs(diff)<.0005) return "0.000";
            string fmt = Math.Abs(diff)<100 ? "0.000" : Math.Abs(diff)<10000 ? "0.0" : "0";
            return (diff>0?"+":"")+diff.ToString(fmt,Invariant);
        }

        // Match the relative table on the drive firmware. A full lap of separation
        // is shown in laps. Same-lap times must share the same race leader.
        internal static string Gap(CarSnapshot car, CarSnapshot me)
        {
            if (me == null || car == null) return "—";
            if (me == car) return "0.000";
            if (car.Position<=0 || me.Position<=0) return "—";
            bool haveTimes = car.GapSeconds>=0 && me.GapSeconds>=0;
            bool haveLaps = car.LapsDown>=0 && me.LapsDown>=0;
            int laps = 0;
            if ((haveTimes || haveLaps) && car.Completed>=0 && me.Completed>=0 &&
                car.Progress>=0 && car.Progress<=1 && me.Progress>=0 && me.Progress<=1)
                laps = (int)((me.Completed-car.Completed)+(me.Progress-car.Progress));
            else if (haveLaps) laps=car.LapsDown-me.LapsDown;
            if (laps != 0) return (laps > 0 ? "+" : "")+laps.ToString(Invariant)+"L";
            return haveTimes ? Signed(car.GapSeconds-me.GapSeconds) : "—";
        }

        private void RenderSession(TelemetrySnapshot snap)
        {
            Label("Speed",Value(snap.SpeedKmh));
            Label("Gear",!snap.Gear.HasValue ? "—" : snap.Gear<0 ? "R" : snap.Gear==0 ? "N" : snap.Gear.Value.ToString(Invariant));
            Label("Rpm",Value(snap.Rpm));
            double shift = snap.ShiftRpm>0 ? snap.ShiftRpm.Value : snap.BlinkRpm.GetValueOrDefault();
            double start = snap.FirstRpm>0 && snap.FirstRpm<shift ? snap.FirstRpm.Value : 0;
            int lit=0;
            if (shift>start && snap.Rpm>=start)
            {
                double ratio = Math.Min(1,(snap.Rpm.Value-start)/(shift-start));
                lit = start>0 ? 1+(int)(ratio*15) : (int)(ratio*16);
            }
            for (int i=0; i<_leds.Length;i++)
                _leds[i].Background = Paint(i>=lit ? "Rule" : i<6 ? "Mint" : i<12 ? "ShiftYellow" : "Coral");
            Show("LapData",_page==0);
            Show("DriverData",_page==1);
            Show("PositionData",_page==2);
            var cars = snap.Cars;
            int own = cars == null ? -1 : cars.FindIndex(delegate(CarSnapshot c){return c!=null && c.IsPlayer;});
            var me = own>=0 ? cars[own] : null;
            double? lap = snap.Lap;
            if (!Number(lap) && me!=null && me.Completed>=0) lap=me.Completed+1;
            bool finish = ((int)snap.Flags.GetValueOrDefault() & 1) != 0;
            string remaining = "—", caption = "比赛剩余";
            if (Number(snap.LapsLeft) && snap.LapsLeft>=0)
            {
                caption = "剩余圈数";
                remaining = Value(finish ? 0 : snap.LapsLeft);
            }
            else if (Number(snap.TimeLeft) && snap.TimeLeft>=0)
            {
                caption = "剩余时间";
                int s = finish ? 0 : (int)Math.Ceiling(snap.TimeLeft.Value);
                remaining = (s>=3600 ? s/3600+":" : "")+string.Format(Invariant,"{0:00}:{1:00}",s/60%60,s%60);
            }
            if (_page==0)
            {
                Label("CurrentLapCaption",lap>0 ? "第 "+Value(lap)+" 圈" : "本圈");
                Label("CurrentLap",LapText(snap.CurrentLapSeconds,true));
                Label("LastLap",LapText(snap.LastLapSeconds,false));
                Label("BestLap",LapText(snap.BestLapSeconds,false));
                Label("Delta",Number(snap.DeltaSeconds) ? Signed(snap.DeltaSeconds.Value)+" s" : "—");
                Find<TextBlock>("Delta").Foreground = Paint(snap.DeltaSeconds<0 ? "Mint" : snap.DeltaSeconds>0 ? "Coral" : "White");
            }
            if (_page==1) RenderOrder(cars,own,me);
            if (_page==2)
            {
                Label("Rank",me!=null && me.Position>0 ? "P"+me.Position.ToString("00",Invariant) : "P —");
                bool known = me!=null && me.Progress>=0 && me.Progress<=1;
                Label("Progress","单圈进度   "+(known ? (me.Progress*100).ToString("0.0",Invariant)+"%" : "—"));
                ((ScaleTransform)Find<Border>("PositionFill").RenderTransform).ScaleX = known ? me.Progress : 0;
                Label("LapNumber",Value(lap));
                Label("RemainingCaption",caption);
                Label("Remaining",remaining);
            }
        }

        private void RenderOrder(List<CarSnapshot> cars,int own,CarSnapshot me)
        {
            int count = cars==null ? 0 : cars.Count;
            Show("NoDrivers",count==0);
            int first = Math.Max(1,Math.Min(own-3,count-6));
            for (int row=0;row<7;row++)
            {
                int index = row==0 || own<0 || count<=7 ? row : first+row-1;
                var car = index<count ? cars[index] : null;
                _rows[row].Visibility = car==null ? Visibility.Hidden : Visibility.Visible;
                if (car==null) continue;
                _rows[row].Background = car==me ? Paint("Selection") : row%2==1 ? Paint("Panel") : Brushes.Transparent;
                _fields[row,0].Text = car.Position>0 ? car.Position.ToString("00",Invariant) : "—";
                _fields[row,1].Text = Or(car.Number,"—");
                _fields[row,2].Text = Or(car.Driver,"—");
                _fields[row,2].ToolTip = car.Driver;
                _fields[row,3].Text = Gap(car,me);
                for (int col=0;col<4;col++)
                    _fields[row,col].Foreground = Paint(car==me ? "Accent" : col==0 && car.Position==1 ? "Coral" :
                        col==1 ? "Dim" : col==3 && _fields[row,col].Text.StartsWith("-") ? "Sky" : "White");
            }
        }
    }
}
