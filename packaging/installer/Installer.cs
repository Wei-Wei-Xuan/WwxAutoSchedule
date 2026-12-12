using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

// Wwx 自动课表 —— 自研安装器（单文件 EXE 尾部携带 ZIP 负载）
// 之所以不用 Inno/NSIS：本机及部分被安全软件改过的 Windows 上，第三方安装器
// 在创建目录/写文件时会被拒绝（Error 5），而 .NET 进程直接写文件正常。
static class Program
{
    const string AppName = "Wwx 自动课表";
    const string AppVersion = "8.0";
    const string RegKey = @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\WwxAutoSchedule";

    static string DefaultDirPath()
    {
        // 8.0：安装位置从 Program Files 改到 ProgramData。
        // 原因：自动更新需要"把整个安装目录改名 → 换上新目录"，这要求对**父目录**有写权限；
        // Program Files 只有管理员能写，普通用户令牌下更新 100% 失败，旧版会因此
        // 陷入"启动→装→失败→再启动"的死循环。ProgramData 允许 Users 建子目录，
        // 再显式授予 Modify 权限，普通用户也能完成自更新。
        string baseDir = Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData);
        return Path.Combine(baseDir, "WwxAutoSchedule");
    }

    static void KillProcessesUnder(string dir)
    {
        foreach (var p in Process.GetProcessesByName("main"))
        {
            try
            {
                if (p.MainModule != null && p.MainModule.FileName.StartsWith(dir, StringComparison.OrdinalIgnoreCase))
                    p.Kill();
            }
            catch { }
        }
    }

    // 重装时清掉"待安装更新"状态：否则新装好的程序第一次启动会把旧包里
    // 待安装的 update_vX.zip 再装一遍，可能把刚修好的版本又换回旧构建。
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

    // 让普通用户也能改写安装目录（自动更新要重命名目录 + 写入新文件）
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

        var candidates = new System.Collections.Generic.List<string>();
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

                KillProcessesUnder(dir);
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

    [STAThread]
    static void Main(string[] args)
    {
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
                string text = ex.ToString();
                try { File.WriteAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "wwx_setup_error.txt"), text); } catch { }
                try { File.WriteAllText(Path.Combine(Path.GetTempPath(), "wwx_setup_error.txt"), text); } catch { }
                Environment.Exit(1);
            }
        }

        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new SetupForm(dir));
    }

    public static void Install(string targetDir, IProgress<string> progress)
    {
        Report(progress, "准备安装目录…");
        // 先记住旧安装位置（卸载表），装好新位置后再清理旧目录
        string previousDir = null;
        try
        {
            using (var key = Registry.LocalMachine.OpenSubKey(RegKey))
            {
                if (key != null) previousDir = key.GetValue("InstallLocation") as string;
            }
        }
        catch { }

        if (!Directory.Exists(targetDir)) Directory.CreateDirectory(targetDir);

        // 关掉正在运行的旧版本（只关目标目录里的）
        KillProcessesUnder(targetDir);

        string self = Assembly.GetExecutingAssembly().Location;
        string tempZip = MakeWorkFile(".wwx_payload_", ".zip");
        try
        {
            Report(progress, "解出安装负载…");
            ExtractPayload(self, tempZip, p => Report(progress, "解出安装负载… " + p + "%"));

            Report(progress, "写入程序文件…");
            ExtractZip(tempZip, targetDir, p => Report(progress, "写入程序文件… " + p + "%"));
        }
        finally
        {
            try { if (File.Exists(tempZip)) File.Delete(tempZip); } catch { }
        }

        Report(progress, "写入卸载程序…");
        WriteUninstaller(targetDir);

        // 关键：授予普通用户 Modify，主程序才能自己完成后续的静默更新
        Report(progress, "设置自动更新权限…");
        GrantUsersModify(targetDir);

        Report(progress, "创建快捷方式…");
        string exe = Path.Combine(targetDir, "main.exe");
        CreateShortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonPrograms), AppName + ".lnk"), exe, targetDir);
        CreateShortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonDesktopDirectory), AppName + ".lnk"), exe, targetDir);

        Report(progress, "写入卸载信息…");
        WriteRegistry(targetDir);

        // 新位置装好之后再清旧位置（Program Files / 上次自选目录），
        // 这样中途失败也不会把用户原来的程序删掉。
        Report(progress, "清理旧版本目录…");
        RemovePreviousInstall(targetDir, previousDir);
        ClearPendingUpdate();

        Report(progress, "安装完成。");
    }

    // 有些机器上 %TEMP% 对安装器不可写（安全软件/策略），优先用安装包所在目录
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

    static void Report(IProgress<string> progress, string text)
    {
        if (progress != null) progress.Report(text);
    }

    // 读取 exe 尾部 8 字节长度，再把前面的 zip 负载复制到临时文件
    static void ExtractPayload(string self, string tempZip, Action<int> onPercent)
    {
        using (var fs = new FileStream(self, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            if (fs.Length < 16) throw new InvalidDataException("安装器文件不完整");
            fs.Seek(-8, SeekOrigin.End);
            var lenBuf = new byte[8];
            fs.Read(lenBuf, 0, 8);
            long len = BitConverter.ToInt64(lenBuf, 0);
            long start = fs.Length - 8 - len;
            if (start <= 0 || len <= 0) throw new InvalidDataException("安装负载损坏");

            fs.Seek(start, SeekOrigin.Begin);
            using (var outFs = new FileStream(tempZip, FileMode.Create, FileAccess.Write))
            {
                var buf = new byte[1024 * 1024];
                long done = 0;
                int last = -1;
                while (done < len)
                {
                    int n = fs.Read(buf, 0, (int)Math.Min(buf.Length, len - done));
                    if (n <= 0) break;
                    outFs.Write(buf, 0, n);
                    done += n;
                    int pct = (int)(done * 100 / len);
                    if (pct != last) { last = pct; if (onPercent != null) onPercent(pct); }
                }
            }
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
                if (string.IsNullOrEmpty(e.Name))
                {
                    Directory.CreateDirectory(dest);
                }
                else
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(dest));
                    e.ExtractToFile(dest, true);
                }
                i++;
                int pct = (int)(i * 100L / total);
                if (onPercent != null) onPercent(pct);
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
            try
            {
                long size = 0;
                foreach (var f in Directory.GetFiles(targetDir, "*", SearchOption.AllDirectories)) size += new FileInfo(f).Length;
                key.SetValue("EstimatedSize", (int)(size / 1024), RegistryValueKind.DWord);
            }
            catch { }
        }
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
        Text = "Wwx 自动课表 安装程序";
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(520, 260);
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        MinimizeBox = false;
        BackColor = Color.White;

        var title = new Label
        {
            Text = "Wwx 自动课表  v8.0",
            Font = new Font("Microsoft YaHei", 14, FontStyle.Bold),
            Location = new Point(20, 18),
            AutoSize = true
        };
        var desc = new Label
        {
            Text = "将安装到下面的目录，并创建开始菜单和桌面快捷方式。",
            Location = new Point(22, 55),
            AutoSize = true,
            ForeColor = Color.DimGray
        };
        _dirBox = new TextBox { Text = _defaultDir, Location = new Point(22, 85), Width = 390 };
        var browse = new Button { Text = "浏览…", Location = new Point(420, 83), Width = 78 };
        browse.Click += (s, e) =>
        {
            using (var d = new FolderBrowserDialog())
            {
                d.SelectedPath = _dirBox.Text;
                if (d.ShowDialog() == DialogResult.OK) _dirBox.Text = d.SelectedPath;
            }
        };
        _installBtn = new Button { Text = "安装", Location = new Point(330, 205), Width = 80, Height = 32 };
        _installBtn.Click += (s, e) => StartInstall();
        var cancel = new Button { Text = "取消", Location = new Point(418, 205), Width = 80, Height = 32 };
        cancel.Click += (s, e) => Close();
        _bar = new ProgressBar { Location = new Point(22, 130), Width = 476, Height = 18 };
        _status = new Label { Text = "准备就绪", Location = new Point(22, 155), AutoSize = true };

        Controls.AddRange(new Control[] { title, desc, _dirBox, browse, _bar, _status, _installBtn, cancel });
    }

    void StartInstall()
    {
        _installBtn.Enabled = false;
        string dir = _dirBox.Text.Trim();
        var progress = new Progress<string>(msg =>
        {
            _status.Text = msg;
            if (msg.Contains("写入程序文件") || msg.Contains("解出安装负载"))
            {
                var parts = msg.Split(' ');
                int pct;
                if (int.TryParse(parts[parts.Length - 1].TrimEnd('%'), out pct)) _bar.Value = Math.Min(100, Math.Max(0, pct));
            }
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
                    MessageBox.Show(this, "安装失败：\n" + ex.Message, "Wwx 自动课表",
                        MessageBoxButtons.OK, MessageBoxIcon.Error);
                    _installBtn.Enabled = true;
                }));
            }
        });
        t.IsBackground = true;
        t.Start();
    }
}
