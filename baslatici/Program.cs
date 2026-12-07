// Köprü Lazer: one exe for the whole show.
//   - starts the local server (server.py) hidden if it isn't running
//   - GAME window: its own borderless full-screen window (no title bar for TikTok LIVE Studio to show),
//     rendered on the NVIDIA GPU, at the screen's refresh rate (144 Hz on this laptop)
//   - PANEL window: a normal window of the same exe, on top; the game keeps running behind it
//   - keys in the game window: N = sharp mode (picture turned sideways = full 1080x1920 detail), Alt+F4 = close
//   - closing the game closes everything and stops the server it started
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Win32;

namespace KopruLazer
{
    static class Program
    {
        public const int PORT = 8765;
        public static string Root;                 // the köprü folder (where server.py is)
        static Process server;

        [STAThread]
        static void Main()
        {
            using var mutex = new Mutex(true, "KopruLazerExe", out bool fresh);
            if (!fresh) return;                                     // already running
            Application.SetHighDpiMode(HighDpiMode.PerMonitorV2);
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try
            {
                Root = FindRoot();
                PreferNvidia();
                bool started = StartServer();
                var game = new GameForm();
                game.FormClosed += (s, e) => { if (started) StopServer(); };
                Application.Run(game);
            }
            catch (Exception e)
            {
                MessageBox.Show("Köprü Lazer başlatılamadı:\n" + e.Message, "Köprü Lazer", MessageBoxButtons.OK, MessageBoxIcon.Error);
                StopServer();
            }
        }

        // the exe can live in the köprü folder or in a subfolder of it
        static string FindRoot()
        {
            var d = new DirectoryInfo(AppContext.BaseDirectory);
            for (int i = 0; i < 4 && d != null; i++, d = d.Parent)
                if (File.Exists(Path.Combine(d.FullName, "server.py"))) return d.FullName;
            throw new Exception("server.py bulunamadı. KopruLazer.exe köprü klasöründe olmalı.");
        }

        // Windows "graphics performance preference" = high performance (the NVIDIA card) for this exe and for the
        // WebView2 engine processes that actually draw the game. Per user, no admin needed.
        static void PreferNvidia()
        {
            try
            {
                using var k = Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\DirectX\UserGpuPreferences");
                k.SetValue(Environment.ProcessPath, "GpuPreference=2;");
                foreach (var baseDir in new[] { @"C:\Program Files (x86)\Microsoft\EdgeWebView\Application", @"C:\Program Files\Microsoft\EdgeWebView\Application" })
                    if (Directory.Exists(baseDir))
                        foreach (var exe in Directory.GetFiles(baseDir, "msedgewebview2.exe", SearchOption.AllDirectories))
                            k.SetValue(exe, "GpuPreference=2;");
            }
            catch { }
        }

        public static bool PortOpen()
        {
            try
            {
                using var c = new TcpClient();
                var r = c.BeginConnect("127.0.0.1", PORT, null, null);
                return r.AsyncWaitHandle.WaitOne(300) && c.Connected;
            }
            catch { return false; }
        }

        static bool StartServer()
        {
            if (PortOpen()) return false;
            var psi = new ProcessStartInfo("cmd.exe", "/c py server.py > sunucu_kaydi.txt 2>&1")
            { WorkingDirectory = Root, CreateNoWindow = true, UseShellExecute = false, WindowStyle = ProcessWindowStyle.Hidden };
            server = Process.Start(psi);
            for (int i = 0; i < 80 && !PortOpen(); i++) Thread.Sleep(250);
            if (!PortOpen()) throw new Exception("Sunucu açılmadı. Ayrıntı: sunucu_kaydi.txt");
            return true;
        }

        static void StopServer()
        {
            try
            {
                if (server != null && !server.HasExited)
                    Process.Start(new ProcessStartInfo("taskkill", "/T /F /PID " + server.Id) { CreateNoWindow = true, UseShellExecute = false })?.WaitForExit(5000);
            }
            catch { }
        }

        static Task<CoreWebView2Environment> env;
        static DateTime envReset = DateTime.MinValue;
        // after the browser engine itself died, its environment is dead too: the next Env() makes a fresh one
        public static void ResetEnv()
        {
            if ((DateTime.Now - envReset).TotalSeconds < 10) return;     // the game and the panel both ask: once is enough
            envReset = DateTime.Now;
            env = null;
        }

        // what the game window had to do to stay on screen, next to what the game itself reports (olaylar.txt)
        public static void Log(string what)
        {
            try { File.AppendAllText(Path.Combine(Root, "olaylar.txt"), DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "  [oyun penceresi] " + what + Environment.NewLine); }
            catch { }
        }

        public static Task<CoreWebView2Environment> Env()
        {
            if (env != null) return env;
            var opts = new CoreWebView2EnvironmentOptions(
                "--force_high_performance_gpu --ignore-gpu-blocklist --enable-gpu-rasterization --enable-zero-copy"
                + " --disable-background-timer-throttling --disable-renderer-backgrounding --disable-backgrounding-occluded-windows"
                + " --disable-features=CalculateNativeWinOcclusion --autoplay-policy=no-user-gesture-required");
            string data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "KopruLazer", "webview");
            env = CoreWebView2Environment.CreateAsync(null, data, opts);
            return env;
        }
    }

    // the stage: borderless, covering the whole screen, nothing but the game
    // It keeps itself alive during a long live show:
    //   - a crashed page, GPU process or frame is reloaded at once (the server keeps the text on the bridge)
    //   - if the browser engine itself dies, the view is built again from scratch
    //   - every 5 s it asks the game how many frames it has drawn: no answer, or no progress for 15 s = reload
    class GameForm : Form
    {
        WebView2 web;
        PanelForm panel;
        readonly System.Windows.Forms.Timer watch = new System.Windows.Forms.Timer { Interval = 5000 };
        long lastFrames = -1;
        int stuck = 0, recent = 0;
        bool checking = false, rebuilding = false;
        DateTime lastRecover = DateTime.MinValue, loadedAt = DateTime.Now;

        public GameForm()
        {
            Text = "Köprü Lazer Oyun";
            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.Manual;
            FitGame(false);
            BackColor = Color.Black;
            Load += async (s, e) =>
            {
                await CreateWeb();
                // the panel opens a moment later, on top of the game
                var t = new System.Windows.Forms.Timer { Interval = 900 };
                t.Tick += (o, a) => { t.Stop(); OpenPanel(); };
                t.Start();
                watch.Tick += async (o, a) => await Watch();
                watch.Start();
            };
            FormClosing += (s, e) => { watch.Stop(); try { panel?.Close(); } catch { } };
        }

        async Task CreateWeb()
        {
            if (web != null) { Controls.Remove(web); try { web.Dispose(); } catch { } }
            web = new WebView2 { DefaultBackgroundColor = Color.Black, Dock = DockStyle.Fill };
            Controls.Add(web);
            await web.EnsureCoreWebView2Async(await Program.Env());
            var cw = web.CoreWebView2;
            cw.Settings.AreDefaultContextMenusEnabled = false;
            cw.Settings.IsStatusBarEnabled = false;
            cw.Settings.IsZoomControlEnabled = false;
            cw.Settings.AreBrowserAcceleratorKeysEnabled = false;
            cw.WebMessageReceived += (o, a) =>
            {
                string m = a.TryGetWebMessageAsString();
                if (m == "kapat") Close();
                else if (m == "yan:1") FitGame(true);
                else if (m == "yan:0") FitGame(false);
            };
            cw.ProcessFailed += (o, a) => OnFailed(a.ProcessFailedKind);
            cw.Navigate($"http://localhost:{Program.PORT}/#exe");
            loadedAt = DateTime.Now; lastFrames = -1; stuck = 0;
        }

        void OnFailed(CoreWebView2ProcessFailedKind kind)
        {
            Program.Log("cokme: " + kind);
            BeginInvoke(new Action(async () =>
            {
                if (kind == CoreWebView2ProcessFailedKind.BrowserProcessExited) await Rebuild("tarayici motoru kapandi");
                else if (kind == CoreWebView2ProcessFailedKind.RenderProcessExited || kind == CoreWebView2ProcessFailedKind.RenderProcessUnresponsive
                      || kind == CoreWebView2ProcessFailedKind.FrameRenderProcessExited || kind == CoreWebView2ProcessFailedKind.GpuProcessExited)
                    await Recover(kind.ToString());
            }));
        }

        async Task Recover(string why)
        {
            if (rebuilding) return;
            recent = (DateTime.Now - lastRecover).TotalSeconds < 90 ? recent + 1 : 1;
            lastRecover = DateTime.Now;
            if (recent >= 3) { await Rebuild("yenilemek yetmedi (" + why + ")"); return; }   // reloading again and again doesn't help: start over
            Program.Log("yenileniyor: " + why);
            try { web.CoreWebView2.Reload(); loadedAt = DateTime.Now; lastFrames = -1; stuck = 0; }
            catch (Exception ex) { await Rebuild("yenilenemedi: " + ex.Message); }
        }

        async Task Rebuild(string why)
        {
            if (rebuilding) return;
            rebuilding = true;
            Program.Log("goruntu bastan kuruluyor: " + why);
            try
            {
                Program.ResetEnv();
                await Task.Delay(1500);                 // let the dead engine finish going away
                await CreateWeb();
                recent = 0;
            }
            catch (Exception ex) { Program.Log("bastan kurulamadi: " + ex.Message); }
            finally { rebuilding = false; }
        }

        async Task Watch()
        {
            if (checking || rebuilding || web?.CoreWebView2 == null || WindowState == FormWindowState.Minimized) return;
            if ((DateTime.Now - loadedAt).TotalSeconds < 20) return;      // still starting
            checking = true;
            try
            {
                var ask = web.CoreWebView2.ExecuteScriptAsync("window.__kopruFrames === undefined ? -1 : window.__kopruFrames");
                if (await Task.WhenAny(ask, Task.Delay(8000)) != ask) { await Recover("oyun cevap vermiyor"); return; }
                long f = long.TryParse(ask.Result, out var v) ? v : -1;
                if (f < 0) { if (++stuck >= 4) await Recover("oyun yuklenmedi"); }            // e.g. the server was down when it loaded
                else if (f == lastFrames) { if (++stuck >= 3) await Recover("oyun dondu"); }
                else stuck = 0;
                lastFrames = f;
            }
            catch (Exception ex) { Program.Log("izleme: " + ex.Message); }
            finally { checking = false; }
        }

        // normal: exactly the 9:16 game picture at the left edge (TikTok captures it without cropping)
        // sharp mode: the whole screen (the picture is turned sideways, full detail)
        void FitGame(bool sideways)
        {
            var b = Screen.PrimaryScreen.Bounds;
            Bounds = sideways ? b : new Rectangle(b.Left, b.Top, (int)Math.Ceiling(b.Height * 9.0 / 16.0), b.Height);
        }

        public void OpenPanel()
        {
            if (panel == null || panel.IsDisposed) panel = new PanelForm(this);
            panel.Show();
            panel.Activate();
        }
    }

    // the admin panel: a normal window you can move, resize and minimise (it comes back by itself after a crash too)
    class PanelForm : Form
    {
        WebView2 web;
        readonly GameForm owner;
        bool rebuilding = false;

        public PanelForm(GameForm owner)
        {
            this.owner = owner;
            Text = "Köprü Lazer Panel";
            StartPosition = FormStartPosition.Manual;
            // right of the game picture (the game is 9:16 on the left, as tall as the screen)
            var wa = Screen.PrimaryScreen.WorkingArea;
            int gameW = (int)Math.Ceiling(Screen.PrimaryScreen.Bounds.Height * 9.0 / 16.0);
            Bounds = new Rectangle(wa.Left + gameW, wa.Top, wa.Width - gameW, wa.Height);
            BackColor = Color.FromArgb(7, 8, 12);
            Load += async (s, e) => await CreateWeb();
        }

        async Task CreateWeb()
        {
            if (web != null) { Controls.Remove(web); try { web.Dispose(); } catch { } }
            web = new WebView2 { DefaultBackgroundColor = BackColor, Dock = DockStyle.Fill };
            Controls.Add(web);
            await web.EnsureCoreWebView2Async(await Program.Env());
            web.CoreWebView2.Settings.IsStatusBarEnabled = false;
            web.CoreWebView2.NewWindowRequested += (o, a) => { a.Handled = true; owner.Activate(); };   // "Oyun ekranı ↗" just brings the game forward
            web.CoreWebView2.ProcessFailed += (o, a) => BeginInvoke(new Action(async () =>
            {
                if (a.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited)
                {
                    if (rebuilding) return;
                    rebuilding = true;
                    try { Program.ResetEnv(); await Task.Delay(2500); await CreateWeb(); } catch { } finally { rebuilding = false; }
                }
                else if (a.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited || a.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessUnresponsive)
                    try { web.CoreWebView2.Reload(); } catch { }
            }));
            web.CoreWebView2.Navigate($"http://localhost:{Program.PORT}/panel.html");
        }
    }
}
