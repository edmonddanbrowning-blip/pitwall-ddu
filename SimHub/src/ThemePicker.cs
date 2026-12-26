using System;
using System.Globalization;
using System.IO;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Shapes;

namespace WaveshareRaceDisplay
{
    public sealed partial class SettingsControl
    {
        private readonly RadioButton[] _themeButtons = new RadioButton[PitwallTheme.All.Length];
        private int _themeIndex=-1;
        private int _samplePage;
        private bool _paintingTheme;

        private static Color ColorOf(string rgb)
        {
            uint c=uint.Parse(rgb,NumberStyles.HexNumber,CultureInfo.InvariantCulture);
            return Color.FromRgb((byte)(c>>16),(byte)(c>>8),(byte)c);
        }

        private static SolidColorBrush Solid(Color c)
        {
            var brush = new SolidColorBrush(c);
            brush.Freeze();
            return brush;
        }

        private static SolidColorBrush Tint(Color c,double amount)
        {
            return Solid(Color.FromRgb((byte)(28+(c.R-28)*amount),(byte)(32+(c.G-32)*amount),(byte)(37+(c.B-37)*amount)));
        }

        private static BitmapImage ReadPreview(int index,int page,bool badge)
        {
            string prefix=index==0 ? "" : PitwallTheme.All[index].Id+"-";
            using (Stream stream=Resource(prefix+Illustrations[page]))
            {
                var image=new BitmapImage();
                image.BeginInit();
                image.CacheOption=BitmapCacheOption.OnLoad;
                if (badge) image.SourceRect=new Int32Rect(0,0,149,74);
                image.StreamSource=stream;
                image.EndInit();
                image.Freeze();
                return image;
            }
        }

        // Keep only the currently selected theme's three large previews in memory.
        private ImageSource SampleImage(int page)
        {
            if (_images[page]==null) _images[page]=ReadPreview(_themeIndex,page,false);
            return _images[page];
        }

        private static string ShortName(PitwallTheme theme)
        {
            return theme.Id=="nissan" ? "日产" : theme.Name;
        }

        private void BuildChoices()
        {
            var grid=Find<UniformGrid>("ThemeOptions");
            if (grid.Children.Count!=0) return;
            for (int i=0; i<PitwallTheme.All.Length; i++)
            {
                int index=i;
                var theme=PitwallTheme.All[index];
                var choice=new RadioButton {
                    Style=(Style)_shell.Resources["LiveryOption"], ToolTip=theme.Name+"   ·   "+theme.Team,
                    Tag=theme.Id, HorizontalContentAlignment=HorizontalAlignment.Stretch
                };
                AutomationProperties.SetName(choice,theme.Name+" "+theme.Team);
                var tile=new Grid();
                tile.ColumnDefinitions.Add(new ColumnDefinition { Width=new GridLength(1.13,GridUnitType.Star) });
                tile.ColumnDefinitions.Add(new ColumnDefinition { Width=new GridLength(1,GridUnitType.Star) });
                var badge=new Image {
                    Source=ReadPreview(index,0,true), MaxHeight=55, MaxWidth=111, Stretch=Stretch.Uniform,
                    VerticalAlignment=VerticalAlignment.Center
                };
                RenderOptions.SetBitmapScalingMode(badge,BitmapScalingMode.HighQuality);
                tile.Children.Add(badge);
                var caption=new StackPanel { VerticalAlignment=VerticalAlignment.Center, Margin=new Thickness(10,0,0,0) };
                caption.Children.Add(new TextBlock { Text=ShortName(theme),FontWeight=FontWeights.DemiBold,FontSize=15 });
                var strip=new Grid { Height=5,MaxWidth=61,Margin=new Thickness(1,9,1,0),
                    RenderTransform=new SkewTransform(-16,0) };
                var swatches=new string[]{theme.Colors[6],theme.Stripes[0],theme.Stripes[1],theme.Stripes[2]};
                if (index==0) swatches=new string[]{"FCD700","EB243B","244781","B2C6DF"};
                for(int n=0;n<swatches.Length;n++)
                {
                    strip.ColumnDefinitions.Add(new ColumnDefinition());
                    var patch=new Border { Background=Solid(ColorOf(swatches[n])),Margin=new Thickness(0,0,2,0) };
                    Grid.SetColumn(patch,n);
                    strip.Children.Add(patch);
                }
                caption.Children.Add(strip);
                Grid.SetColumn(caption,1);
                tile.Children.Add(caption);
                choice.Content=tile;
                choice.Checked+=delegate
                {
                    if (_paintingTheme) return;
                    _plugin.SelectTheme(PitwallTheme.All[index].Id);
                    RefreshState();
                };
                _themeButtons[index]=choice;
                grid.Children.Add(choice);
            }
        }

        private void ThemeSample(int page)
        {
            _samplePage=page;
            if (_themeIndex>=0) Find<Image>("ThemeSample").Source=SampleImage(page);
        }

        private void PaintTheme(string id)
        {
            int index=Math.Max(0,PitwallTheme.Find(id));
            if (_themeIndex!=index)
            {
                _themeIndex=index;
                var theme=PitwallTheme.All[index];
                Color c=ColorOf(theme.Colors[6]);
                _shell.Resources["Accent"]=Solid(c);
                _shell.Resources["Selection"]=Tint(c,.13);
                _shell.Resources["AccentEdge"]=Tint(c,.36);
                _monitor.SetAccent(c);
                Array.Clear(_images,0,_images.Length);
                _lastImage=-1;
                Label("ActiveTheme",ShortName(theme));
                Label("ThemeTitle",theme.Team);
                Find<TextBlock>("ThemeTitle").ToolTip=theme.Team;
                Find<Image>("ThemeSample").Source=null;
            }
            if (_tab!=3) return;
            BuildChoices();
            if (_themeButtons[index].IsChecked!=true)
            {
                _paintingTheme=true;
                try { _themeButtons[index].IsChecked=true; }
                finally { _paintingTheme=false; }
            }
            if (Find<Image>("ThemeSample").Source==null) ThemeSample(_samplePage);
        }

        private void ShowThemeStatus(BoardStatusSnapshot board)
        {
            string status, paint;
            if (!board.BoardOnline)
            {
                status="已在电脑选择，设备连接后自动应用";
                paint="Dim";
            }
            else if (!board.SupportsThemes)
            {
                status="当前固件不支持主题，请升级到 2.1.0 再同步";
                paint="Alert";
            }
            else if (board.BoardTheme!=PitwallTheme.All[_themeIndex].Id)
            {
                status="等待 "+board.PortName+" 确认主题";
                paint="Sky";
            }
            else
            {
                bool saved=board.ThemeStorage=="SAVED";
                bool ram=board.ThemeStorage=="RAM";
                status="已同步到 "+board.PortName+(saved ? "   ·   已保存到仪表" : ram ? "   ·   设备暂时无法保存" : "   ·   正在保存");
                paint=ram?"Alert":"Mint";
            }
            Label("ThemeStatus",status);
            Find<Ellipse>("ThemeDot").Fill=Paint(paint);
        }
    }
}
