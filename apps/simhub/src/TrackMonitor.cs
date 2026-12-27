using System;
using System.Collections.Generic;
using System.Globalization;
using System.Windows;
using System.Windows.Media;

namespace WaveshareRaceDisplay
{
    // A single retained visual instead of 20 separate controls performing layout on each frame.
    internal sealed class TrackMonitor : FrameworkElement
    {
        private static readonly Brush Player = Solid(252,215,0);
        private static readonly Brush Leader = Solid(255,132,122);
        private static readonly Brush Other = Solid(216,225,235);
        private static readonly Brush Dark = Solid(10,14,17);
        private Pen _halo;
        private static readonly Pen Edge = Stroke(Solid(8,13,14),9);
        private Pen _sampleLine;
        private static readonly Pen Live = Stroke(Solid(161,180,193),4);
        private static readonly Pen Pin = Stroke(Dark,1.8);
        private static readonly Pen Flag = Stroke(Brushes.White,1.6);
        private static readonly Pen LeaderLine = Stroke(Solid(211,224,236),1.1);
        private static readonly Typeface NumberFace = new Typeface(new FontFamily("Segoe UI"),FontStyles.Normal,FontWeights.Bold,FontStretches.Normal);
        private readonly PointCollection _sample;
        private CompiledTrackMap _map;
        private TelemetrySnapshot _frame;
        private bool _idle;
        private Point[] _path;
        private bool _openCourse;
        private Size _size;
        private StreamGeometry _geometry;
        private readonly List<CarSnapshot> _placed = new List<CarSnapshot>(20);
        private readonly List<Point> _used = new List<Point>(20);
        private readonly Dictionary<string,FormattedText> _numbers = new Dictionary<string,FormattedText>();
        private double _pixelsPerDip;

        public TrackMonitor(PointCollection sample)
        {
            _sample = sample;
            SnapsToDevicePixels = false;
            IsHitTestVisible = false;
        }

        public void SetAccent(Color c)
        {
            _halo=Stroke(new SolidColorBrush(Color.FromArgb(25,c.R,c.G,c.B)),15);
            _sampleLine=Stroke(Solid(c.R,c.G,c.B),4.2);
            InvalidateVisual();
        }

        private static SolidColorBrush Solid(byte r,byte g,byte b)
        {
            var brush = new SolidColorBrush(Color.FromRgb(r,g,b));
            brush.Freeze();
            return brush;
        }

        private static Pen Stroke(Brush color,double width)
        {
            var pen = new Pen(color,width) { LineJoin = PenLineJoin.Round };
            pen.Freeze();
            return pen;
        }

        public void SetData(CompiledTrackMap map, TelemetrySnapshot frame, bool idle)
        {
            if (_map == map && _idle == idle && (idle || _frame == frame)) return;
            if (_map != map || _idle != idle) _geometry = null;
            _map = map;
            _frame = frame;
            _idle = idle;
            InvalidateVisual();
        }

        private void FitTrack()
        {
            _size = RenderSize;
            _geometry = null;
            int count = _idle ? _sample.Count : (_map == null ? 0 : _map.Points.Length);
            if (count < 3 || _size.Width < 100 || _size.Height < 90) return;
            _path = new Point[count];
            Rect bounds = Rect.Empty;
            for (int i=0; i<count; i++)
            {
                _path[i] = _idle ? _sample[i] : new Point(_map.Points[i].X, _map.Points[i].Y);
                bounds.Union(_path[i]);
            }
            _openCourse=!_idle && count>=128 && (_path[0]-_path[count-1]).LengthSquared>200*200;
            if (bounds.Width < 1 || bounds.Height < 1) return;
            double scale = Math.Min((_size.Width-56)/bounds.Width, (_size.Height-48)/bounds.Height);
            double x0 = (_size.Width-bounds.Width*scale)/2 - bounds.X*scale;
            double y0 = (_size.Height-bounds.Height*scale)/2 - bounds.Y*scale;
            _geometry = new StreamGeometry();
            using (StreamGeometryContext stream = _geometry.Open())
            {
                for (int i=0; i<count; i++)
                {
                    Point p = _path[i];
                    _path[i] = new Point(x0 + scale*p.X, y0 + scale*p.Y);
                    if (i == 0) stream.BeginFigure(_path[i],false,!_openCourse);
                    else stream.LineTo(_path[i],true,true);
                }
            }
            _geometry.Freeze();
        }

        protected override void OnRender(DrawingContext dc)
        {
            if (_geometry == null || _size != RenderSize) FitTrack();
            if (_geometry == null) return;
            if (_idle) dc.DrawGeometry(null,_halo,_geometry);
            dc.DrawGeometry(null,Edge,_geometry);
            dc.DrawGeometry(null,_idle ? _sampleLine : Live,_geometry);

            Point start = _path[0];
            // Anchor the flag to the actual start line, including maps whose start is at the top.
            bool flagAbove=start.Y>=29 && !(start.Y<54 && start.X<169);
            double fy = flagAbove ? start.Y-26 : start.Y+14;
            double fx = start.X - 1;
            dc.DrawLine(Flag, start, new Point(fx,fy));
            dc.DrawEllipse(Dark, Flag, start, 4,4);
            for (int k=0; k<12; k++)
            {
                Rect square = new Rect(fx+4*(k%4),fy+4*(k/4),4,4);
                dc.DrawRectangle((k+k/4)%2 == 0 ? Brushes.White : Dark,null,square);
            }
            if (_idle || _frame == null || _frame.Cars == null) return;
            double density = VisualTreeHelper.GetDpi(this).PixelsPerDip;
            if (_pixelsPerDip != density)
            {
                _pixelsPerDip = density;
                _numbers.Clear();
            }
            // Give the player and the race leader first choice of space.
            _flagBounds=new Rect(fx-13,fy-13,42,38);
            _used.Clear();
            _placed.Clear();
            for (int priority=0; priority<3; priority++)
            {
                foreach (CarSnapshot car in _frame.Cars)
                {
                    if (car == null || (car.IsPlayer ? 0 : car.Position == 1 ? 1 : 2) != priority) continue;
                    if (!(car.Progress >= 0 && car.Progress <= 1)) continue;
                    double pos = _openCourse ? Math.Max(0,Math.Min(1,car.Progress))*(_path.Length-1) : car.Progress*_path.Length;
                    int a = ((int)pos)%_path.Length;
                    Point anchor = _path[a] + (pos-Math.Floor(pos))*(_path[(a+1)%_path.Length]-_path[a]);
                    Point center = Place(anchor);
                    _used.Add(center);
                    if (center != anchor)
                    {
                        dc.DrawLine(LeaderLine,anchor,center);
                        dc.DrawEllipse(Other,null,anchor,2,2);
                    }
                    _placed.Add(car);
                    if (_used.Count == 20) break;
                }
                if (_used.Count == 20) break;
            }
            // Never draw another car's connector over a number, especially on the grid.
            for (int i=_used.Count-1; i>=0; i--)
            {
                var car = _placed[i];
                Point center = _used[i];
                double radius = car.IsPlayer ? 13 : 11;
                dc.DrawEllipse(car.IsPlayer ? Player : car.Position == 1 ? Leader : Other, Pin, center, radius, radius);
                string label = string.IsNullOrWhiteSpace(car.Number) ? "?" : car.Number;
                if (label.Length > 4) label = label.Substring(0,4);
                FormattedText text;
                if (!_numbers.TryGetValue(label,out text))
                {
                    if (_numbers.Count > 128) _numbers.Clear();
                    text = new FormattedText(label,CultureInfo.InvariantCulture,FlowDirection.LeftToRight,
                        NumberFace,label.Length <= 2 ? 11.5 : label.Length == 3 ? 9 : 7.5,Dark,_pixelsPerDip);
                    _numbers.Add(label,text);
                }
                dc.DrawText(text,new Point(center.X-text.Width/2,center.Y-text.Height/2-.5));
            }
        }

        private Rect _flagBounds;
        private Point Place(Point p)
        {
            if (Free(p)) return p;
            // Tightly grouped cars retain a leader line to their real position.
            for (int row=1; row<=5; row++)
            {
                int slots = 8*row;
                for (int part=0; part<slots; part++)
                {
                    double a = 2*Math.PI*part/slots;
                    Point q = new Point(p.X+25*row*Math.Cos(a),p.Y+25*row*Math.Sin(a));
                    if (Free(q)) return q;
                }
            }
            return p;
        }

        private bool Free(Point p)
        {
            if (_flagBounds.Contains(p)) return false;
            if (p.X < 14 || p.Y < 14 || p.X > _size.Width-14 || p.Y > _size.Height-14) return false;
            if (p.Y < 34 && p.X < 160 || p.Y > _size.Height-38 && p.X > _size.Width-108) return false;
            for (int i=0; i<_used.Count; i++)
                if ((_used[i]-p).LengthSquared < 24*24) return false;
            return true;
        }
    }
}
