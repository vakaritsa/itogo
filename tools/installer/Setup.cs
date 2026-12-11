// Установщик и удаление Itogo. Собирается build.ps1 встроенным в Windows csc.exe.
// Всё ставится в профиль пользователя, права администратора не нужны.
//   ItogoSetup.exe                         окно
//   ItogoSetup.exe /S [/D=папка] [/NOLINKS] без вопросов
//   Uninstall.exe [/S]                     удаление (тот же код, без архива внутри)
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("Itogo")]
[assembly: AssemblyProduct("Itogo")]
[assembly: AssemblyVersion("1.2.0.0")]

static class Setup
{
    const string App = "Itogo", Version = "1.2";
    const string Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\Itogo";
    // то, что принадлежит программе; config.json, voices.json, dictionary.json и logs — пользователю
    static readonly string[] Parts = { "python", "transcriber", "tools", "ffmpeg" };

    static string DefaultDir
    {
        get
        {
            return Path.Combine(Environment.GetFolderPath(
                Environment.SpecialFolder.LocalApplicationData), "Programs", App);
        }
    }

    [STAThread]
    static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        bool silent = args.Contains("/S", StringComparer.OrdinalIgnoreCase);
        bool links = !args.Contains("/NOLINKS", StringComparer.OrdinalIgnoreCase);
        string d = args.FirstOrDefault(a => a.StartsWith("/D=", StringComparison.OrdinalIgnoreCase));
        string dir = d == null ? DefaultDir : Path.GetFullPath(d.Substring(3));
        bool setup = Assembly.GetExecutingAssembly().GetManifestResourceNames().Contains("payload.zip");
        try
        {
            if (!setup) return Uninstall(args, silent);
            if (silent) { Install(dir, links, links, p => { }); return 0; }
            Application.Run(new Window(dir));
            return 0;
        }
        catch (Exception e)
        {
            if (!silent) MessageBox.Show(e.Message, App, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    // --- установка ---
    public static void Install(string dir, bool desktop, bool autostart, Action<int> progress)
    {
        if (Directory.Exists(dir) && Directory.EnumerateFileSystemEntries(dir).Any() && !IsOurs(dir))
            throw new Exception("Папка занята другими файлами:\n" + dir);
        StopApp(dir);
        Directory.CreateDirectory(dir);
        foreach (string p in Parts) Remove(Path.Combine(dir, p));
        string root = Path.GetFullPath(dir) + Path.DirectorySeparatorChar;
        using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
        using (var zip = new ZipArchive(s, ZipArchiveMode.Read))
        {
            int i = 0;
            foreach (ZipArchiveEntry e in zip.Entries)
            {
                string path = Path.GetFullPath(Path.Combine(dir, e.FullName));
                if (!path.StartsWith(root, StringComparison.OrdinalIgnoreCase)) continue;
                if (e.FullName.EndsWith("/")) Directory.CreateDirectory(path);
                else
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    e.ExtractToFile(path, true);
                }
                progress(++i * 100 / zip.Entries.Count);
            }
        }
        if (desktop || autostart)
        {
            Link(Environment.SpecialFolder.Programs, dir);
            if (desktop) Link(Environment.SpecialFolder.DesktopDirectory, dir);
            if (autostart) Link(Environment.SpecialFolder.Startup, dir);
            using (RegistryKey k = Registry.CurrentUser.CreateSubKey(Key))
            {
                k.SetValue("DisplayName", App);
                k.SetValue("DisplayVersion", Version);
                k.SetValue("Publisher", App);
                k.SetValue("DisplayIcon", Path.Combine(dir, "Itogo.exe"));
                k.SetValue("InstallLocation", dir);
                k.SetValue("UninstallString", "\"" + Path.Combine(dir, "Uninstall.exe") + "\"");
                k.SetValue("NoModify", 1);
                k.SetValue("NoRepair", 1);
            }
        }
    }

    static bool IsOurs(string dir)
    {
        return File.Exists(Path.Combine(dir, "Itogo.exe"))
            && File.Exists(Path.Combine(dir, "Uninstall.exe"));
    }

    static string LinkPath(Environment.SpecialFolder folder)
    {
        return Path.Combine(Environment.GetFolderPath(folder), App + ".lnk");
    }

    static void Link(Environment.SpecialFolder folder, string dir)
    {
        Type t = Type.GetTypeFromProgID("WScript.Shell");
        dynamic lnk = ((dynamic)Activator.CreateInstance(t)).CreateShortcut(LinkPath(folder));
        lnk.TargetPath = Path.Combine(dir, "Itogo.exe");
        lnk.WorkingDirectory = dir;
        lnk.Description = "Запись и итоги созвонов";
        lnk.Save();
    }

    public static bool HasWebView()
    {
        const string id = @"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}";
        foreach (string k in new[] { @"HKEY_LOCAL_MACHINE\SOFTWARE\WOW6432Node\" + id,
                                     @"HKEY_LOCAL_MACHINE\SOFTWARE\" + id,
                                     @"HKEY_CURRENT_USER\Software\" + id })
        {
            string v = Registry.GetValue(k, "pv", null) as string;
            if (!string.IsNullOrEmpty(v) && v != "0.0.0.0") return true;
        }
        return false;
    }

    // закрыть только ту копию, что запущена из этой папки
    static void StopApp(string dir)
    {
        string root = Path.GetFullPath(dir) + Path.DirectorySeparatorChar;
        foreach (string name in new[] { "pythonw", "python", "ffmpeg" })
            foreach (Process p in Process.GetProcessesByName(name))
                try
                {
                    if (p.MainModule.FileName.StartsWith(root, StringComparison.OrdinalIgnoreCase))
                    {
                        p.Kill();
                        p.WaitForExit(5000);
                    }
                }
                catch (Exception) { }          // чужой процесс, доступа нет
    }

    static void Remove(string dir)
    {
        for (int i = 0; Directory.Exists(dir); i++)
            try { Directory.Delete(dir, true); }
            catch (Exception) { if (i > 10) throw; Thread.Sleep(400); }
    }

    // --- удаление ---
    static int Uninstall(string[] args, bool silent)
    {
        string from = args.FirstOrDefault(a => a.StartsWith("/FROM=", StringComparison.OrdinalIgnoreCase));
        if (from == null)
        {
            string here = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
            if (!silent && MessageBox.Show("Удалить Itogo?\n\nВаши встречи останутся в папке с записями. "
                    + "Ключи, настройки, словарь и знакомые голоса будут удалены.", App,
                    MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return 0;
            // свой же exe из папки не удалить, поэтому дальше работает копия
            string copy = Path.Combine(Path.GetTempPath(), "ItogoUninstall.exe");
            File.Copy(Application.ExecutablePath, copy, true);
            Process p = Process.Start(new ProcessStartInfo(copy,
                "\"/FROM=" + here + "\"" + (silent ? " /S" : "")) { UseShellExecute = false });
            return 0;
        }
        string dir = from.Substring(6);
        Thread.Sleep(700);
        if (!IsOurs(dir)) return 1;
        StopApp(dir);
        foreach (string p in Parts) Remove(Path.Combine(dir, p));
        Remove(Path.Combine(dir, "logs"));
        foreach (string f in new[] { "config.json", "voices.json", "dictionary.json", "series.json",
                                     "THIRD_PARTY.txt", "Itogo.exe", "Uninstall.exe" })
            File.Delete(Path.Combine(dir, f));
        if (!Directory.EnumerateFileSystemEntries(dir).Any()) Directory.Delete(dir);
        using (RegistryKey k = Registry.CurrentUser.OpenSubKey(Key))
            if (k == null || !string.Equals(k.GetValue("InstallLocation") as string, dir,
                                            StringComparison.OrdinalIgnoreCase)) return 0;
        foreach (var f in new[] { Environment.SpecialFolder.Programs, Environment.SpecialFolder.Startup,
                                  Environment.SpecialFolder.DesktopDirectory }) File.Delete(LinkPath(f));
        Registry.CurrentUser.DeleteSubKey(Key, false);
        if (!silent) MessageBox.Show("Itogo удалён.", App);
        return 0;
    }

    class Window : Form
    {
        readonly string dir;
        readonly Button go = new Button();
        readonly CheckBox desktop = new CheckBox(), autostart = new CheckBox();
        readonly ProgressBar bar = new ProgressBar();
        readonly Label note = new Label();
        bool done, busy;

        public Window(string dir)
        {
            this.dir = dir;
            Text = App;
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            AutoScaleDimensions = new SizeF(96, 96);
            AutoScaleMode = AutoScaleMode.Dpi;
            ClientSize = new Size(460, 300);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.FromArgb(28, 28, 28);
            ForeColor = Color.White;
            Font = new Font("Segoe UI", 10);

            var logo = new PictureBox { Location = new Point(32, 28), Size = new Size(56, 56),
                SizeMode = PictureBoxSizeMode.Zoom, Image = new Icon(Assembly.GetExecutingAssembly()
                    .GetManifestResourceStream("app.ico"), 128, 128).ToBitmap() };
            var title = new Label { Text = App, Font = new Font("Segoe UI Semibold", 24),
                Location = new Point(98, 30), AutoSize = true };
            note.Text = "Записывает созвоны, расшифровывает и пишет итог.";
            note.Location = new Point(32, 100);
            note.Size = new Size(396, 46);
            desktop.Text = "Ярлык на рабочем столе";
            desktop.Location = new Point(34, 150);
            autostart.Text = "Запускать вместе с Windows";
            autostart.Location = new Point(34, 178);
            foreach (var c in new[] { desktop, autostart }) { c.Checked = true; c.AutoSize = true; }
            bar.Location = new Point(32, 166);
            bar.Size = new Size(396, 10);
            bar.Visible = false;
            go.Text = "Установить";
            go.Location = new Point(32, 232);
            go.Size = new Size(396, 42);
            go.FlatStyle = FlatStyle.Flat;
            go.FlatAppearance.BorderSize = 0;
            go.BackColor = Color.White;
            go.ForeColor = Color.FromArgb(28, 28, 28);
            go.Font = new Font("Segoe UI Semibold", 11);
            go.Click += Click;
            AcceptButton = go;
            Controls.AddRange(new Control[] { logo, title, note, desktop, autostart, bar, go });
            FormClosing += (s, e) => e.Cancel = busy;
        }

        new void Click(object s, EventArgs e)
        {
            if (done)
            {
                Process.Start(new ProcessStartInfo(Path.Combine(dir, "Itogo.exe")) { WorkingDirectory = dir });
                Close();
                return;
            }
            busy = true;
            go.Enabled = desktop.Visible = autostart.Visible = false;
            bar.Visible = true;
            note.Text = "Устанавливаю…";
            bool d = desktop.Checked, a = autostart.Checked;
            var work = new Thread(() =>
            {
                string error = null;
                int last = -1;
                try
                {
                    Install(dir, d, a, p => { if (p != last) { last = p; BeginInvoke((Action)(() => bar.Value = p)); } });
                }
                catch (Exception x) { error = x.Message; }
                BeginInvoke((Action)(() => Finish(error)));
            }) { IsBackground = true };
            work.SetApartmentState(ApartmentState.STA);
            work.Start();
        }

        void Finish(string error)
        {
            busy = false;
            go.Enabled = true;
            bar.Visible = false;
            if (error != null)
            {
                note.Text = "Не получилось: " + error;
                go.Text = "Повторить";
                return;
            }
            done = true;
            note.Text = HasWebView() ? "Готово. Значок появится в трее, рядом с часами."
                : "Готово, но нужен Microsoft Edge WebView2. Установите его с сайта Microsoft и запустите Itogo.";
            go.Text = "Запустить";
        }
    }
}
