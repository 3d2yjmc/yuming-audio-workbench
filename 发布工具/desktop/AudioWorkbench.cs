using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: AssemblyTitle("屿明音频工作台")]
[assembly: AssemblyProduct("屿明音频工作台")]
[assembly: AssemblyVersion("3.0.0.0")]

internal sealed class AudioWorkbench : Form
{
    const string Caption = "屿明音频工作台";
    const string AppIdentity = "Yuming.AudioWorkbench.Desktop";
    static string windowKey;
    static int openMessage;
    static readonly string DesktopDir = AppDomain.CurrentDomain.BaseDirectory;
    readonly WebView2 browser = new WebView2 { Dock = DockStyle.Fill };
    int port;
    bool editFilm, ready;

    [DllImport("shell32.dll", CharSet=CharSet.Unicode)]
    static extern int SetCurrentProcessExplicitAppUserModelID(string value);
    [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr mode);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int RegisterWindowMessage(string name);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern bool SetProp(IntPtr window,string key,IntPtr value);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern IntPtr GetProp(IntPtr window,string key);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern IntPtr RemoveProp(IntPtr window,string key);
    delegate bool EnumCallback(IntPtr window,IntPtr data);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumCallback callback,IntPtr data);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window,out uint pid);
    [DllImport("user32.dll")] static extern bool AllowSetForegroundWindow(uint pid);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr window,int id,IntPtr w,IntPtr l);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")] static extern bool ShowWindowAsync(IntPtr window,int cmd);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr window);

    static DirectoryInfo Installation()
    {
        var release = new DirectoryInfo(DesktopDir).Parent;
        return release.Parent.Name == ".workbench-releases" ? release.Parent.Parent : release.Parent;
    }

    static void Foreground(IntPtr window)
    {
        if (IsIconic(window)) ShowWindowAsync(window,9);
        SetForegroundWindow(window);
    }

    static bool Forward(int port, bool film)
    {
        for (int attempt=0; attempt<100; attempt++)
        {
            IntPtr found = IntPtr.Zero;
            EnumWindows(delegate(IntPtr window,IntPtr unused) {
                if (GetProp(window, windowKey) == IntPtr.Zero) return true;
                found = window;
                return false;
            },IntPtr.Zero);
            if (found != IntPtr.Zero)
            {
                uint pid;
                GetWindowThreadProcessId(found,out pid);
                AllowSetForegroundWindow(pid);
                Foreground(found);
                return PostMessage(found,openMessage,new IntPtr(port),new IntPtr(film ? 1 : 0));
            }
            Thread.Sleep(50);
        }
        return false;
    }

    [STAThread] static int Main(string[] args)
    {
        try
        {
            var root = Installation();
            if (args.Length == 0)
            {
                Process.Start(new ProcessStartInfo(Path.Combine(root.FullName,"start.bat")) {
                    WorkingDirectory=root.FullName, UseShellExecute=true });
                return 0;
            }
            int port;
            if (!int.TryParse(args[0],out port) || port<1 || port>65535 ||
                args.Length>2 || (args.Length==2 && args[1]!="--film"))
                throw new ArgumentException("请从工作台启动入口打开。");
            bool film = args.Length==2;
            using (var sha=SHA256.Create())
                windowKey = AppIdentity+"."+BitConverter.ToString(sha.ComputeHash(
                    Encoding.UTF8.GetBytes(root.FullName.ToLowerInvariant()))).Replace("-","");
            openMessage = RegisterWindowMessage(windowKey+".Open");
            SetCurrentProcessExplicitAppUserModelID(AppIdentity);
            bool first;
            using (var mutex = new Mutex(true,@"Local\"+windowKey,out first))
            {
                if (!first) {
                    if (!Forward(port,film)) throw new InvalidOperationException("已有工作台窗口未响应，请重新打开工作台。");
                    return 0;
                }
                SetProcessDpiAwarenessContext(new IntPtr(-4));
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new AudioWorkbench(port,film));
            }
            return 0;
        }
        catch(Exception error) { MessageBox.Show(error.GetBaseException().Message,Caption); return 1; }
    }

    AudioWorkbench(int initialPort, bool film)
    {
        port = initialPort;
        editFilm = film;
        Text = Caption;
        Icon = new Icon(Path.Combine(DesktopDir,"audio.ico"));
        StartPosition = FormStartPosition.CenterScreen;
        var screen = Screen.FromPoint(Cursor.Position).WorkingArea;
        using (var desktop = Graphics.FromHwnd(IntPtr.Zero)) {
            float scale = desktop.DpiX / 96f;
            Size = new Size(Math.Min((int)(1440*scale),screen.Width),Math.Min((int)(920*scale),screen.Height));
            MinimumSize = new Size(Math.Min((int)(720*scale),screen.Width),Math.Min((int)(480*scale),screen.Height));
        }
        ShowInTaskbar = true;
        Controls.Add(browser);
    }

    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        SetProp(Handle,windowKey,new IntPtr(1));
    }

    protected override void OnHandleDestroyed(EventArgs e)
    {
        RemoveProp(Handle,windowKey);
        base.OnHandleDestroyed(e);
    }

    protected override void WndProc(ref Message message)
    {
        if (message.Msg==openMessage)
        {
            long next=message.WParam.ToInt64();
            if (next>0 && next<=65535)
            {
                port=(int)next;
                editFilm=message.LParam==new IntPtr(1);
                Foreground(Handle);
                NavigateToWorkspace();
            }
            return;
        }
        base.WndProc(ref message);
    }

    protected override async void OnShown(EventArgs e)
    {
        base.OnShown(e);
        Foreground(Handle);
        try
        {
            CoreWebView2Environment.SetLoaderDllFolderPath(DesktopDir);
            string profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "YumingAudioWorkbench","WebView",windowKey);
            var environment = await CoreWebView2Environment.CreateAsync(null,profile);
            if (IsDisposed) return;
            await browser.EnsureCoreWebView2Async(environment);
            if (IsDisposed) return;
            var web = browser.CoreWebView2;
            web.Settings.AreHostObjectsAllowed = false;
            web.Settings.IsWebMessageEnabled = false;
            web.NavigationStarting += delegate(object sender,CoreWebView2NavigationStartingEventArgs nav) {
                Uri target;
                nav.Cancel = !Uri.TryCreate(nav.Uri,UriKind.Absolute,out target) ||
                    target.Scheme!="http" || target.Host!="127.0.0.1" || target.Port!=port;
            };
            web.NewWindowRequested += delegate(object sender,CoreWebView2NewWindowRequestedEventArgs request) {
                request.Handled = true;
                Uri target;
                if (request.IsUserInitiated && Uri.TryCreate(request.Uri,UriKind.Absolute,out target) && target.Scheme=="https")
                    Process.Start(new ProcessStartInfo(target.AbsoluteUri){UseShellExecute=true});
            };
            web.DocumentTitleChanged += delegate {
                Text=web.DocumentTitle.Contains(Caption) ? web.DocumentTitle : Caption;
            };
            ready=true;
            NavigateToWorkspace();
            BeginInvoke(new Action(UpdateLauncherIcons));
        }
        catch(Exception error)
        {
            if (IsDisposed) return;
            MessageBox.Show(this,"无法打开工作台窗口。请确认本机已安装 Microsoft Edge WebView2 运行时。\n"+error.GetBaseException().Message,Caption);
            Close();
        }
    }

    void NavigateToWorkspace()
    {
        if (!ready) return;
        var target = new Uri("http://127.0.0.1:"+port+"/"+(editFilm ? "#film-edit" : ""));
        if (browser.Source!=null && browser.Source.GetLeftPart(UriPartial.Path)==target.GetLeftPart(UriPartial.Path) &&
            (!editFilm || browser.Source.Fragment==target.Fragment)) return;
        browser.CoreWebView2.Navigate(target.AbsoluteUri);
    }

    static void UpdateLauncherIcons()
    {
        try
        {
            string root=Installation().FullName;
            string desktop=Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
            string icon=Path.Combine(DesktopDir,"audio.ico")+",0";
            dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell",true));
            foreach (string file in Directory.EnumerateFiles(desktop,"*屿明音频工作台*.lnk"))
            {
                try
                {
                    dynamic link=shell.CreateShortcut(file);
                    string target=link.TargetPath;
                    if ((String.Equals(target,Path.Combine(root,"启动屿明音频工作台.cmd"),StringComparison.OrdinalIgnoreCase) ||
                         String.Equals(target,Path.Combine(root,"start.bat"),StringComparison.OrdinalIgnoreCase)) &&
                        !String.Equals((string)link.IconLocation,icon,StringComparison.OrdinalIgnoreCase))
                    {
                        link.IconLocation=icon;
                        link.Save();
                    }
                }
                catch (COMException) { /* A shortcut can be read-only. */ }
            }
        }
        catch (Exception) { /* Desktop shortcuts are optional, including on managed PCs. */ }
    }
}
