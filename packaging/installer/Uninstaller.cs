using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;
using Microsoft.Win32;

// Wwx 自动课表 —— 卸载程序（安装时由安装器写到 {app}\uninstall.exe）
static class Program
{
    [STAThread]
    static void Main(string[] args)
    {
        string dir = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        bool silent = args.Length > 0 &&
                      (args[0].Equals("/S", StringComparison.OrdinalIgnoreCase) ||
                       args[0].Equals("/SILENT", StringComparison.OrdinalIgnoreCase));

        if (!silent)
        {
            var r = MessageBox.Show("确定要卸载「Wwx 自动课表」吗？\n\n" + dir,
                "卸载 Wwx 自动课表", MessageBoxButtons.YesNo, MessageBoxIcon.Question);
            if (r != DialogResult.Yes) return;
        }

        try
        {
            foreach (var p in Process.GetProcessesByName("main"))
            {
                try
                {
                    if (p.MainModule != null &&
                        p.MainModule.FileName.StartsWith(dir, StringComparison.OrdinalIgnoreCase))
                        p.Kill();
                }
                catch { }
            }

            SafeDelete(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonPrograms), "Wwx 自动课表.lnk"));
            SafeDelete(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonDesktopDirectory), "Wwx 自动课表.lnk"));

            try
            {
                Registry.LocalMachine.DeleteSubKeyTree(
                    @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\WwxAutoSchedule", false);
            }
            catch { }

            string self = Assembly.GetExecutingAssembly().Location;
            foreach (var f in Directory.GetFiles(dir, "*", SearchOption.AllDirectories))
            {
                if (string.Equals(f, self, StringComparison.OrdinalIgnoreCase)) continue;
                try { File.Delete(f); } catch { }
            }

            // 自己删不掉自己：交给 cmd，等进程退出后删目录
            var psi = new ProcessStartInfo("cmd.exe",
                "/c ping 127.0.0.1 -n 3 >nul & rmdir /s /q \"" + dir + "\"")
            {
                CreateNoWindow = true,
                UseShellExecute = false,
                WindowStyle = ProcessWindowStyle.Hidden
            };
            Process.Start(psi);

            if (!silent)
                MessageBox.Show("已卸载。", "Wwx 自动课表", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }
        catch (Exception ex)
        {
            if (!silent)
                MessageBox.Show("卸载时出错：\n" + ex.Message, "Wwx 自动课表",
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    static void SafeDelete(string path)
    {
        try { if (File.Exists(path)) File.Delete(path); } catch { }
    }
}
