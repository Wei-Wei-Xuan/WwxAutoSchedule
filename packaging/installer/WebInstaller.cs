using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Net.Http;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

// Wwx 自动课表 —— 小型联网安装器
// 体积只有几十 KB：安装时从 GitHub Release 下载最新的 update_vX.Y.zip，
// 校验 SHA-256 后解压安装，创建快捷方式与卸载项。
// 与 Installer.cs 的区别：不携带 117 MB 负载，永远装最新版。
static class Program
{
    const string Repo = "Wei-Wei-Xuan/WwxAutoSchedule";
    const string AppName = "Wwx 自动课表";
    const string AppVersion = "8.0";
    const string RegKey = @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\WwxAutoSchedule";

    static string DefaultDirPath()
    {
        // 8.0：与离线安装器一致，装到 ProgramData 并授予 Users Modify，
        // 否则主程序的静默自动更新没有权限替换安装目录。
        string baseDir = Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData);
        return Path.Combine(baseDir, "WwxAutoSchedule");
    }

    [STAThread]
    static void Main(string[] args)
    {
        ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;

        string dir = DefaultDirPath();
        bool silent = false;
        foreach (var a in args)
        {
            if (a.Equals("/S", StringComparison.OrdinalIgnoreCase) ||
                a.Equals("/SILENT", StringComparison.OrdinalIgnoreCase)) silent = true;
            if (a.StartsWith("/D=", StringComparison.OrdinalIgnoreCase))
                dir = a.Substring(3).Trim('"');
        }

        if (silent)
        {
            try { Install(dir, null); Environment.Exit(0); }
            catch (Exception ex)
            {
                try { File.WriteAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "wwx_webinstall_error.txt"), ex.ToString()); } catch { }
                Environment.Exit(1);
            }
        }

        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new SetupForm(dir));
    }

    public static void Install(string targetDir, IProgress<string> progress)
    {
        Trace("install start, target=" + targetDir);
        // 记住旧安装位置，装好新位置后再清理（避免两份程序/旧权限目录）
        string previousDir = null;
        try
        {
            using (var key = Registry.LocalMachine.OpenSubKey(RegKey))
            {
                if (key != null) previousDir = key.GetValue("InstallLocation") as string;
            }
        }
        catch { }
        Report(progress, "正在获取最新版本信息…");
        Release rel = FetchLatest();
        Trace("latest version=" + rel.Version + " size=" + rel.Size);
        Report(progress, "最新版本 v" + rel.Version + "（" + (rel.Size / 1048576.0).ToString("0.0") + " MB）");

        string zip = MakeWorkFile(".wwx_download_", ".zip");
        Trace("download to " + zip);
        try
        {
            Download(rel.AssetUrl, zip, rel.Size, progress);
            Trace("download done");
            Report(progress, "校验安装包…");
            string actual = Sha256File(zip);
            if (!string.IsNullOrEmpty(rel.Sha256) && !string.Equals(actual, rel.Sha256, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("安装包校验失败（SHA-256 不匹配），已中止。");

            if (!Directory.Exists(targetDir)) Directory.CreateDirectory(targetDir);
            KillRunning(targetDir);
            Report(progress, "写入程序文件…");
            ExtractZip(zip, targetDir, p => Report(progress, "写入程序文件… " + p + "%"));
            Trace("extract done");
        }
        finally
        {
            try { if (File.Exists(zip)) File.Delete(zip); } catch { }
        }

        WriteUninstaller(targetDir);
        Trace("uninstaller written");
        GrantUsersModify(targetDir);
        Report(progress, "创建快捷方式…");
        string exe = Path.Combine(targetDir, "main.exe");
        CreateShortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonPrograms), AppName + ".lnk"), exe, targetDir);
        CreateShortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonDesktopDirectory), AppName + ".lnk"), exe, targetDir);

        Report(progress, "写入卸载信息…");
        WriteRegistry(targetDir);

        // 8.0：装好新位置后清理旧目录（Program Files / 上次自选目录），
        // 并清掉待安装的旧更新包，避免新装好的程序又被旧包替换。
        Report(progress, "清理旧版本目录…");
        RemovePreviousInstall(targetDir, previousDir);
        ClearPendingUpdate();

        Trace("install done");
        Report(progress, "安装完成。");
    }

    static void Trace(string message)
    {
        try
        {
            File.AppendAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "wwx_webinstall_trace.txt"),
                DateTime.Now.ToString("HH:mm:ss") + " " + message + "\r\n");
        }
        catch { }
    }

    static HttpClient NewClient(int seconds)
    {
        // 关掉系统代理自动探测：部分机器上 WPAD 探测会无限挂起
        var handler = new HttpClientHandler
        {
            UseProxy = false,
            AutomaticDecompression = DecompressionMethods.GZip | DecompressionMethods.Deflate,
        };
        var client = new HttpClient(handler);
        client.Timeout = TimeSpan.FromSeconds(seconds);
        client.DefaultRequestHeaders.UserAgent.ParseAdd("WwxAutoSchedule-WebSetup");
        return client;
    }

    // ---------- GitHub ----------
    class Release
    {
        public string Version;
        public string AssetUrl;
        public long Size;
        public string Sha256;
    }

    static Release FetchLatest()
    {
        string api = "https://api.github.com/repos/" + Repo + "/releases/latest";
        using (var client = NewClient(30))
        {
            client.DefaultRequestHeaders.Accept.ParseAdd("application/vnd.github+json");
            string json = client.GetStringAsync(api).Result;
            Trace("api ok, " + json.Length + " bytes");

            var ser = new JavaScriptSerializer();
            var root = ser.Deserialize<Dictionary<string, object>>(json);
            string tag = root.ContainsKey("tag_name") ? Convert.ToString(root["tag_name"]) : "";
            var assets = root.ContainsKey("assets") ? root["assets"] as ArrayList : null;
            if (assets == null) throw new InvalidDataException("发布信息里没有资产列表");

            var re = new Regex(@"^update_v\d+(\.\d+)*\.zip$", RegexOptions.IgnoreCase);
            foreach (var item in assets)
            {
                var a = item as Dictionary<string, object>;
                if (a == null) continue;
                string name = a.ContainsKey("name") ? Convert.ToString(a["name"]) : "";
                if (!re.IsMatch(name)) continue;

                var rel = new Release();
                rel.Version = tag.TrimStart('v', 'V');
                rel.AssetUrl = a.ContainsKey("url") ? Convert.ToString(a["url"]) : "";
                rel.Size = a.ContainsKey("size") ? Convert.ToInt64(a["size"]) : 0;
                string digest = a.ContainsKey("digest") ? Convert.ToString(a["digest"]) : "";
                if (!string.IsNullOrEmpty(digest) && digest.StartsWith("sha256:", StringComparison.OrdinalIgnoreCase))
                    rel.Sha256 = digest.Substring(7).ToLowerInvariant();
                if (string.IsNullOrEmpty(rel.AssetUrl))
                    throw new InvalidDataException("资产缺少 API 地址");
                return rel;
            }
            throw new InvalidDataException("这个 Release 里没有 update_v*.zip");
        }
    }

    static void Download(string assetApiUrl, string dest, long expectedSize, IProgress<string> progress)
    {
        // 单流下载：兼容性最好（多连接版在本机被安全软件干扰，代码保留但不启用）
        DownloadSingle(assetApiUrl, dest, expectedSize, progress);
    }

    // 一次资产接口请求，拿 302 的 CDN 签名地址（所有 curl 分段复用）
    static string GetSignedUrl(string assetApiUrl)
    {
        var handler = new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false };
        using (var client = new HttpClient(handler))
        {
            client.Timeout = TimeSpan.FromSeconds(30);
            var req = new HttpRequestMessage(HttpMethod.Get, assetApiUrl);
            req.Headers.Accept.ParseAdd("application/octet-stream");
            req.Headers.UserAgent.ParseAdd("WwxAutoSchedule-WebSetup");
            using (var resp = client.SendAsync(req).Result)
            {
                int code = (int)resp.StatusCode;
                if (code >= 300 && code < 400 && resp.Headers.Location != null)
                    return resp.Headers.Location.ToString();
                throw new IOException("资产接口返回 HTTP " + code);
            }
        }
    }

    // 用系统自带 curl.exe 做 8 路 Range 并发；单连接被限速时能快 5-8 倍
    static void DownloadWithCurl(string curl, string signed, string dest, long size, IProgress<string> progress)
    {
        int seg = 8;
        long segSize = (size + seg - 1) / seg;
        string partsDir = Path.Combine(Path.GetDirectoryName(dest), "wwx_parts_" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(partsDir);
        var procs = new List<Process>();
        var paths = new List<string>();
        string cfg = Path.Combine(partsDir, "req.cfg");
        File.WriteAllText(cfg, "url = \"" + signed + "\"\r\n", new UTF8Encoding(false));
        try
        {
            for (int i = 0; i < seg; i++)
            {
                long start = i * segSize;
                long end = Math.Min(size - 1, start + segSize - 1);
                if (start > end) break;
                string part = Path.Combine(partsDir, "p" + i);
                paths.Add(part);
                var psi = new ProcessStartInfo(curl)
                {
                    Arguments = "-s -L --retry 2 --max-time 900 -K \"" + cfg + "\" -r " +
                                start + "-" + end + " -o \"" + part + "\"",
                    CreateNoWindow = true,
                    UseShellExecute = false,
                    WindowStyle = ProcessWindowStyle.Hidden,
                };
                var proc = Process.Start(psi);
                procs.Add(proc);
            }

            int lastPct = -1;
            while (true)
            {
                bool alive = false;
                foreach (var p in procs) if (!p.HasExited) alive = true;
                long done = 0;
                foreach (var path in paths)
                {
                    try { if (File.Exists(path)) done += new FileInfo(path).Length; } catch { }
                }
                if (size > 0)
                {
                    int pct = (int)(done * 100 / size);
                    if (pct != lastPct)
                    {
                        lastPct = pct;
                        Report(progress, "下载安装包… " + pct + "%");
                    }
                }
                if (!alive) break;
                Thread.Sleep(500);
            }
            foreach (var p in procs)
            {
                p.WaitForExit();
                if (p.ExitCode != 0)
                {
                    Trace("curl exit " + p.ExitCode);
                    throw new IOException("curl 退出码 " + p.ExitCode);
                }
            }

            using (var dst = new FileStream(dest, FileMode.Create, FileAccess.Write))
            {
                foreach (var path in paths)
                {
                    using (var src = File.OpenRead(path)) src.CopyTo(dst);
                }
            }
            if (new FileInfo(dest).Length != size) throw new IOException("下载大小不符");
            Trace("curl download done");
        }
        finally
        {
            try { Directory.Delete(partsDir, true); } catch { }
        }
    }

    // 兜底：单流下载（并发被环境拦截时用，慢但能成）
    static void DownloadSingle(string assetApiUrl, string dest, long expectedSize, IProgress<string> progress)
    {
        using (var wc = new WebClient())
        {
            wc.Headers.Add("User-Agent", "WwxAutoSchedule-WebSetup");
            wc.Headers.Add("Accept", "application/octet-stream");
            wc.DownloadProgressChanged += (s, e) =>
            {
                if (e.TotalBytesToReceive > 0)
                    Report(progress, "下载安装包… " + e.ProgressPercentage + "%");
            };
            Trace("single download start");
            var task = wc.DownloadFileTaskAsync(new Uri(assetApiUrl), dest);
            while (!task.Wait(1000)) { }
            if (task.IsFaulted)
                throw new IOException("下载失败：" + (task.Exception != null ? task.Exception.GetBaseException().Message : "未知错误"));
            Trace("single download done");
        }
    }

    static string Sha256File(string path)
    {
        using (var sha = SHA256.Create())
        using (var fs = File.OpenRead(path))
        {
            byte[] hash = sha.ComputeHash(fs);
            var sb = new StringBuilder();
            foreach (byte b in hash) sb.Append(b.ToString("x2"));
            return sb.ToString();
        }
    }

    // ---------- 安装 ----------
    static string MakeWorkFile(string prefix, string ext)
    {
        string name = prefix + Guid.NewGuid().ToString("N") + ext;
        var candidates = new[]
        {
            AppDomain.CurrentDomain.BaseDirectory,
            Path.GetTempPath(),
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        };
        foreach (var dir in candidates)
        {
            try
            {
                if (string.IsNullOrEmpty(dir)) continue;
                string path = Path.Combine(dir, name);
                using (var f = new FileStream(path, FileMode.CreateNew, FileAccess.Write)) { }
                return path;
            }
            catch { }
        }
        throw new IOException("找不到可写的临时目录");
    }

    static void GrantUsersModify(string dir)
    {
        try
        {
            var psi = new ProcessStartInfo("icacls.exe",
                "\"" + dir + "\" /grant *S-1-5-32-545:(OI)(CI)M /T /C /Q")
            {
                CreateNoWindow = true,
                UseShellExecute = false,
                WindowStyle = ProcessWindowStyle.Hidden
            };
            using (var p = Process.Start(psi))
            {
                if (p != null) p.WaitForExit(20000);
            }
        }
        catch { }
    }

    static void RemovePreviousInstall(string targetDir, string previousDir)
    {
        string targetFull;
        try { targetFull = Path.GetFullPath(targetDir).TrimEnd('\\'); }
        catch { return; }

        var candidates = new List<string>();
        if (!string.IsNullOrEmpty(previousDir)) candidates.Add(previousDir);
        try
        {
            candidates.Add(Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                "WwxAutoSchedule"));
        }
        catch { }

        foreach (var dir in candidates)
        {
            try
            {
                if (string.IsNullOrEmpty(dir) || !Directory.Exists(dir)) continue;
                if (string.Equals(Path.GetFullPath(dir).TrimEnd('\\'), targetFull,
                                  StringComparison.OrdinalIgnoreCase)) continue;
                KillRunning(dir);
                Thread.Sleep(600);
                for (int i = 0; i < 3; i++)
                {
                    try { Directory.Delete(dir, true); break; }
                    catch { Thread.Sleep(600); }
                }
            }
            catch { }
        }
    }

    static void ClearPendingUpdate()
    {
        try
        {
            string data = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                "WwxAutoSchedule", "update");
            if (!Directory.Exists(data)) return;
            foreach (var name in new[] { "meta.json", "applied.json", "install_attempts.json",
                                         "last_failure.json", ".inflight" })
            {
                try { File.Delete(Path.Combine(data, name)); } catch { }
            }
            foreach (var f in Directory.GetFiles(data, "update_v*.zip*"))
            {
                try { File.Delete(f); } catch { }
            }
            try { Directory.Delete(Path.Combine(data, "download"), true); } catch { }
        }
        catch { }
    }

    static void KillRunning(string targetDir)    {
        foreach (var p in Process.GetProcessesByName("main"))
        {
            try
            {
                if (p.MainModule != null && p.MainModule.FileName.StartsWith(targetDir, StringComparison.OrdinalIgnoreCase))
                    p.Kill();
            }
            catch { }
        }
    }

    static void ExtractZip(string zipPath, string targetDir, Action<int> onPercent)
    {
        using (var zip = ZipFile.OpenRead(zipPath))
        {
            int total = zip.Entries.Count;
            int i = 0;
            foreach (var e in zip.Entries)
            {
                string dest = Path.Combine(targetDir, e.FullName.Replace('/', '\\'));
                if (string.IsNullOrEmpty(e.Name)) Directory.CreateDirectory(dest);
                else
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(dest));
                    e.ExtractToFile(dest, true);
                }
                i++;
                if (onPercent != null) onPercent((int)(i * 100L / total));
            }
        }
    }

    static void WriteUninstaller(string targetDir)
    {
        using (var s = Assembly.GetExecutingAssembly().GetManifestResourceStream("Uninstaller.exe"))
        {
            if (s == null) throw new InvalidDataException("安装器缺少卸载组件");
            using (var f = new FileStream(Path.Combine(targetDir, "uninstall.exe"), FileMode.Create, FileAccess.Write))
                s.CopyTo(f);
        }
    }

    static void WriteRegistry(string targetDir)
    {
        try
        {
            using (var key = Registry.LocalMachine.CreateSubKey(RegKey))
            {
                key.SetValue("DisplayName", AppName);
                key.SetValue("DisplayVersion", AppVersion);
                key.SetValue("Publisher", "Wwx");
                key.SetValue("InstallLocation", targetDir);
                key.SetValue("DisplayIcon", Path.Combine(targetDir, "main.exe"));
                key.SetValue("UninstallString", "\"" + Path.Combine(targetDir, "uninstall.exe") + "\"");
                key.SetValue("NoModify", 1, RegistryValueKind.DWord);
                key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
            }
        }
        catch { /* 非管理员环境下写不了 HKLM，不影响文件安装 */ }
    }

    static void CreateShortcut(string lnkPath, string target, string workDir)
    {
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(lnkPath));
            object shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
            object lnk = shell.GetType().InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { lnkPath });
            Type t = lnk.GetType();
            t.InvokeMember("TargetPath", BindingFlags.SetProperty, null, lnk, new object[] { target });
            t.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, lnk, new object[] { workDir });
            t.InvokeMember("IconLocation", BindingFlags.SetProperty, null, lnk, new object[] { target + ",0" });
            t.InvokeMember("Description", BindingFlags.SetProperty, null, lnk, new object[] { AppName });
            t.InvokeMember("Save", BindingFlags.InvokeMethod, null, lnk, null);
        }
        catch { }
    }

    static void Report(IProgress<string> progress, string text)
    {
        if (progress != null) progress.Report(text);
    }
}

class SetupForm : Form
{
    readonly string _defaultDir;
    TextBox _dirBox;
    Button _installBtn;
    ProgressBar _bar;
    Label _status;

    public SetupForm(string defaultDir)
    {
        _defaultDir = defaultDir;
        Text = "Wwx 自动课表 在线安装程序";
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(540, 270);
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        MinimizeBox = false;
        BackColor = Color.White;

        var title = new Label
        {
            Text = "Wwx 自动课表  在线安装",
            Font = new Font("Microsoft YaHei", 14, FontStyle.Bold),
            Location = new Point(20, 18),
            AutoSize = true
        };
        var desc = new Label
        {
            Text = "将自动下载 GitHub 上最新版本，并安装到下面的目录。\n需要联网；安装包约 117 MB。",
            Location = new Point(22, 55),
            AutoSize = true,
            ForeColor = Color.DimGray
        };
        _dirBox = new TextBox { Text = _defaultDir, Location = new Point(22, 95), Width = 400 };
        var browse = new Button { Text = "浏览…", Location = new Point(430, 93), Width = 78 };
        browse.Click += (s, e) =>
        {
            using (var d = new FolderBrowserDialog())
            {
                d.SelectedPath = _dirBox.Text;
                if (d.ShowDialog() == DialogResult.OK) _dirBox.Text = d.SelectedPath;
            }
        };
        _installBtn = new Button { Text = "安装", Location = new Point(340, 215), Width = 80, Height = 32 };
        _installBtn.Click += (s, e) => StartInstall();
        var cancel = new Button { Text = "取消", Location = new Point(428, 215), Width = 80, Height = 32 };
        cancel.Click += (s, e) => Close();
        _bar = new ProgressBar { Location = new Point(22, 140), Width = 486, Height = 18 };
        _status = new Label { Text = "准备就绪", Location = new Point(22, 170), AutoSize = true };

        Controls.AddRange(new Control[] { title, desc, _dirBox, browse, _bar, _status, _installBtn, cancel });
    }

    void StartInstall()
    {
        _installBtn.Enabled = false;
        string dir = _dirBox.Text.Trim();
        var progress = new Progress<string>(msg =>
        {
            _status.Text = msg;
            var parts = msg.Split(' ');
            int pct;
            if (int.TryParse(parts[parts.Length - 1].TrimEnd('%'), out pct))
                _bar.Value = Math.Min(100, Math.Max(0, pct));
        });
        var t = new Thread(() =>
        {
            try
            {
                Program.Install(dir, progress);
                BeginInvoke(new Action(() =>
                {
                    _bar.Value = 100;
                    MessageBox.Show(this, "安装完成！\n\n程序目录：" + dir + "\n\n桌面和开始菜单已创建快捷方式。",
                        "Wwx 自动课表", MessageBoxButtons.OK, MessageBoxIcon.Information);
                    Close();
                }));
            }
            catch (Exception ex)
            {
                BeginInvoke(new Action(() =>
                {
                    MessageBox.Show(this, "安装失败：\n" + ex.Message + "\n\n请检查网络后重试。",
                        "Wwx 自动课表", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    _installBtn.Enabled = true;
                    _status.Text = "安装失败";
                }));
            }
        });
        t.IsBackground = true;
        t.Start();
    }
}
