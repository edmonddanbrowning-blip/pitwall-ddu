using System;
using System.Globalization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;

namespace WaveshareRaceDisplay
{
    internal sealed class CircuitOption
    {
        private readonly PitwallCircuit _circuit;
        private StreamGeometry _shape;
        public CircuitOption(PitwallCircuit circuit) { _circuit=circuit; }
        public int Id { get { return _circuit.Id; } }
        public string Venue { get { return _circuit.Venue; } }
        public string Source { get { return _circuit.Source=="iRacing IBT" ? "遥测" : _circuit.Local ? "本机" : "内置"; } }
        public Brush SourceColor { get { return _circuit.Local ? Brushes.MediumAquamarine : Brushes.LightSlateGray; } }
        public string Title { get { return _circuit.Name+" · "+(_circuit.Local ? _circuit.Source : "Pitwall 内置赛道"); } }
        public string Detail
        {
            get
            {
                string info=_circuit.Layout??"";
                if (!_circuit.Synthetic) info+=(info.Length==0 ? "" : "   ·   ")+"#"+Id.ToString(CultureInfo.InvariantCulture);
                if (_circuit.Meters>0) info+=(info.Length==0 ? "" : "   ·   ")+(_circuit.Meters/1000.0).ToString("0.00",CultureInfo.InvariantCulture)+" km";
                return info=="" ? "SimHub 地图" : info;
            }
        }
        public Geometry Shape
        {
            get
            {
                if (_shape!=null) return _shape;
                int[] xy=_circuit.Coordinates;
                var path=new StreamGeometry();
                using (var c=path.Open())
                {
                    c.BeginFigure(new Point(xy[0],xy[1]),false,!_circuit.Open);
                    for (int i=2;i<xy.Length;i+=2) c.LineTo(new Point(xy[i],xy[i+1]),true,false);
                }
                path.Freeze();
                return _shape=path;
            }
        }
        public override string ToString() { return Title; }
    }

    public sealed partial class SettingsControl
    {
        private CircuitIndex _visibleIndex;
        private bool _localOnly;
        private TextBox _circuitQuery;
        private ListBox _circuitResults;

        private void BuildCircuitPicker()
        {
            _circuitQuery=Find<TextBox>("LibrarySearch");
            _circuitResults=Find<ListBox>("LibraryResults");
            Btn("LibraryOpen").Click+=delegate {
                if (_plugin.GameRunning) return;
                Show("LibraryPanel",true);
                RefreshCircuitPicker();
                _circuitQuery.Focus();
                _circuitQuery.SelectAll();
            };
            Btn("LibraryLocal").Click+=delegate { _localOnly=!_localOnly; SearchCircuits(); };
            Btn("LibraryClose").Click+=delegate { CloseCircuitPicker(); };
            Btn("LibraryPlay").Click+=delegate { PlaySelection(); };
            _circuitQuery.TextChanged+=delegate { SearchCircuits(); };
            _circuitResults.SelectionChanged+=delegate { Btn("LibraryPlay").IsEnabled=_circuitResults.SelectedItem!=null && !_plugin.GameRunning; };
            _circuitResults.MouseDoubleClick+=delegate(object sender,MouseButtonEventArgs e) {
                if (e.ChangedButton==MouseButton.Left &&
                    ItemsControl.ContainerFromElement(_circuitResults,e.OriginalSource as DependencyObject) is ListBoxItem)
                { PlaySelection(); e.Handled=true; }
            };
            Find<Border>("LibraryPanel").PreviewKeyDown+=delegate(object sender,KeyEventArgs e) {
                if (e.Key==Key.Escape) { CloseCircuitPicker(); e.Handled=true; }
                else if (e.Key==Key.Return && (_circuitResults.IsKeyboardFocusWithin || _circuitQuery.IsKeyboardFocusWithin))
                { PlaySelection(); e.Handled=true; }
                else if (e.Key==Key.Down && _circuitQuery.IsKeyboardFocusWithin && _circuitResults.SelectedItem!=null)
                {
                    _circuitResults.Focus();
                    var first=_circuitResults.ItemContainerGenerator.ContainerFromIndex(_circuitResults.SelectedIndex) as ListBoxItem;
                    if (first!=null) first.Focus();
                    e.Handled=true;
                }
            };
        }

        private void CloseCircuitPicker()
        {
            Show("LibraryPanel",false);
            if (Btn("LibraryOpen").IsEnabled) Btn("LibraryOpen").Focus();
        }

        private void RefreshCircuitPicker()
        {
            if (Find<Border>("LibraryPanel").Visibility!=Visibility.Visible) return;
            if (_visibleIndex!=_plugin.Circuits)
            {
                var previous=_circuitResults.SelectedItem as CircuitOption;
                SearchCircuits();
                if (previous!=null)
                    foreach(CircuitOption option in _circuitResults.Items)
                        if (option.Id==previous.Id)
                        {
                            _circuitResults.SelectedItem=option;
                            _circuitResults.ScrollIntoView(option);
                            break;
                        }
            }
            Label("LibraryFoot",_plugin.ScanningCircuits ? "正在检查本机赛道缓存…" : "优先本机缓存，自动跟随游戏");
        }

        private void SearchCircuits()
        {
            string q=_circuitQuery.Text;
            _visibleIndex=_plugin.Circuits;
            var entries=_visibleIndex.Search(q,_localOnly).ConvertAll(c=>new CircuitOption(c));
            int count=_localOnly ? _visibleIndex.LocalCount : _visibleIndex.Count;
            Label("LibraryCount",entries.Count==count ? count+" 个布局" : entries.Count+" / "+count);
            Btn("LibraryLocal").Content=_localOnly ? "显示全部" : "本机 "+_visibleIndex.LocalCount;
            Label("LibraryEmpty",_localOnly && count==0 ? "暂无完整的本机赛道，新增地图后会自动加载" : "没有匹配的布局，试试英文名或赛道编号");
            Show("LibraryHint",q.Length==0);
            Show("LibraryEmpty",entries.Count==0);
            _circuitResults.ItemsSource=entries;
            _circuitResults.SelectedIndex=entries.Count==0 ? -1 : 0;
            if (entries.Count!=0) _circuitResults.ScrollIntoView(entries[0]);
            Btn("LibraryPlay").IsEnabled=entries.Count!=0 && !_plugin.GameRunning;
        }

        private void PlaySelection()
        {
            var item=_circuitResults.SelectedItem as CircuitOption;
            if (item==null || _plugin.GameRunning || !Btn("LibraryOpen").IsEnabled) return;
            CloseCircuitPicker();
            _plugin.SimulateCircuit(item.Id);
            RefreshState();
        }
    }
}
