using System;
using System.Drawing;
using System.IO;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.8")]
[assembly: System.Reflection.AssemblyTitle("FateLoom WebView2 Experimental")]

internal sealed class Shell : Form
{
    const string Title = "织命录 · FateLoom (WebView2 实验版)";
    static readonly string Data = Path.Combine(Environment.GetFolderPath(
        Environment.SpecialFolder.LocalApplicationData), "FateLoom-WebView2-Experimental");
    readonly Engine engine;
    readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill };
    bool closing;

    Shell(Engine engine)
    {
        this.engine = engine;
        Text = Title + " · 正在启动…";
        StartPosition = FormStartPosition.CenterScreen;
        Size = new Size(1350, 900);
        MinimumSize = new Size(920, 650);
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Controls.Add(view);
        FormClosing += (s, e) => closing = true;
        Shown += Start;
    }

    void Protect(CoreWebView2 core)
    {
        var window = engine.Window;
        core.Settings.AreHostObjectsAllowed = false;
        core.Settings.IsWebMessageEnabled = false;
        core.Settings.AreDevToolsEnabled = false;
        core.Settings.AreBrowserAcceleratorKeysEnabled = false;
        core.Settings.AreDefaultContextMenusEnabled = false;
        core.Settings.IsPasswordAutosaveEnabled = false;
        core.Settings.IsGeneralAutofillEnabled = false;
        core.PermissionRequested += (s, e) => e.State = CoreWebView2PermissionState.Deny;
        core.NewWindowRequested += (s, e) => e.Handled = true;
        core.LaunchingExternalUriScheme += (s, e) => e.Cancel = true;
        core.NavigationStarting += (s, e) => e.Cancel = !window.Allows(e.Uri);
        core.FrameNavigationStarting += (s, e) => e.Cancel = !window.Allows(e.Uri);
        core.WebResourceRequested += (s, e) => {
            var request = e.Request;
            var header = closing || engine.Stopped ? null : window.HeaderFor(request.Uri);
            if (header != null)
            {
                request.Headers.SetHeader(WindowProtocol.Header, header);
                return;
            }
            // A redirect may carry headers from an earlier request. Never forward it.
            e.Response = core.Environment.CreateWebResourceResponse(null, 403, "Forbidden", "Cache-Control: no-store");
            if (request.Headers.Contains(WindowProtocol.Header)) request.Headers.RemoveHeader(WindowProtocol.Header);
        };
        core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All,
            CoreWebView2WebResourceRequestSourceKinds.All);
    }

    async void Start(object sender, EventArgs args)
    {
        try
        {
            var options = new CoreWebView2EnvironmentOptions("--no-proxy-server");
            var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(Data, "window"), options);
            if (closing) return;
            await view.EnsureCoreWebView2Async(env);
            if (closing) return;
            Protect(view.CoreWebView2);
            await engine.StartAsync();
            if (closing) return;
            Text = Title;
            bool firstPage = true;
            view.CoreWebView2.NavigationCompleted += (s, e) => {
                if (!firstPage) return;
                firstPage = false;
                if (!e.IsSuccess || e.HttpStatusCode >= 400)
                    BeginInvoke(new Action(() => Fail("无法打开作品工作台。")));
            };
            view.CoreWebView2.Navigate(engine.Window.Home);
        }
        catch (Exception ex)
        {
            if (!closing) Fail("请检查程序文件和 WebView2 Runtime 版本。\n" + ex.Message);
        }
    }

    void Fail(string message)
    {
        if (closing) return;
        closing = true;
        MessageBox.Show(this, message + "\n日志目录 " + Path.Combine(Data, "logs"), Title,
                        MessageBoxButtons.OK, MessageBoxIcon.Error);
        Close();
    }

    [STAThread]
    static int Main()
    {
        bool first;
        using (var mutex = new Mutex(true, @"Local\FateLoom.WebView2.Experimental", out first))
        {
            if (!first) return 0;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            string baseDir = AppDomain.CurrentDomain.BaseDirectory;
            try
            {
                WindowProtocol.ConfigureProfile(Path.Combine(Data, "window"));
                CoreWebView2Environment.SetLoaderDllFolderPath(baseDir);
                if (string.IsNullOrEmpty(CoreWebView2Environment.GetAvailableBrowserVersionString()))
                    throw new InvalidOperationException();
            }
            catch (Exception)
            {
                MessageBox.Show("未检测到可用的 Microsoft Edge WebView2 Runtime。请手动安装或更新微软官方的 x64 Evergreen 运行时，并确认已完整解压程序。实验版不会自动下载或安装组件。",
                    "FateLoom · 需要 WebView2 Runtime", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return 2;
            }
            try
            {
                using (var engine = new Engine(Path.Combine(baseDir, "resources", "engine"), Data))
                using (var shell = new Shell(engine))
                using (var timer = new System.Windows.Forms.Timer { Interval = 500 })
                {
                    timer.Tick += (s, e) => { if (engine.Stopped) shell.Fail("本地引擎已退出。"); };
                    timer.Start();
                    Application.Run(shell);
                }
            }
            catch (Exception ex)
            {
                MessageBox.Show(ex.Message, Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
            return 0;
        }
    }
}
