// Установщик и удаление Itogo. Собирается build.ps1 встроенным в Windows csc.exe.
// Всё ставится в профиль пользователя, права администратора не нужны.
//   ItogoSetup.exe                         окно
//   ItogoSetup.exe /S [/D=папка] [/NOLINKS] без вопросов
//   ItogoSetup.exe /UPDATE [/D=папка]       запускает сама Itogo: дождаться её выхода, обновить, открыть снова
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
[assembly: AssemblyVersion("1.18.0.0")]

static class Setup
{
    const string App = "Itogo", Version = "1.18.0";
    const string Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\Itogo";
    // то, что принадлежит программе; config.json, voices.json, dictionary.json и logs — пользователю
    static readonly string[] Parts = { "python", "transcriber", "tools", "ffmpeg" };
    static readonly string[] UserFiles = { "config.json", "voices.json", "dictionary.json", "series.json",
        @"tools\groq_proxy.py", @"python\Lib\site-packages\sitecustomize.py" };

    // --- язык ---
    static bool english = !Russian();

    static bool Russian()
    {
        try
        {
            string saved = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Itogo", "profile", "config.json");
            if (File.Exists(saved))              // программа уже стоит: до выбора языка она была русской
                return !System.Text.RegularExpressions.Regex.IsMatch(File.ReadAllText(saved), "\"ui_language\"\\s*:\\s*\"en\"");
            using (RegistryKey k = Registry.CurrentUser.OpenSubKey(Key))
                if (k != null) return true;      // старая установка, профиль ещё не перенесён
        }
        catch (Exception) { }
        return new[] { "ru", "uk", "be", "kk", "ky" }.Contains(
            System.Globalization.CultureInfo.InstalledUICulture.TwoLetterISOLanguageName)
            || new[] { "ru", "uk", "be", "kk", "ky" }.Contains(
            System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName);
    }

    static string T(string ru, string en) { return english ? en : ru; }

    static string DefaultDir
    {
        get
        {
            using (RegistryKey k = Registry.CurrentUser.OpenSubKey(Key))
            {
                string existing = k == null ? null : k.GetValue("InstallLocation") as string;
                if (!string.IsNullOrWhiteSpace(existing) && Path.IsPathRooted(existing) && IsOurs(existing))
                    return Path.GetFullPath(existing);
            }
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
        bool setup = Assembly.GetExecutingAssembly().GetManifestResourceNames().Contains("payload.zip");
        try
        {
            if (!setup) return Uninstall(args, silent);
            string dir = d == null ? DefaultDir : Path.GetFullPath(d.Substring(3));
            if (silent) { Install(dir, links, links, p => { }); return 0; }
            Application.Run(new Window(dir, args.Contains("/UPDATE", StringComparer.OrdinalIgnoreCase)));
            return 0;
        }
        catch (Exception e)
        {
            if (!silent) MessageBox.Show(e.Message, App, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    // Программа закрывается не мгновенно: сохраняет запись и гасит окна.
    static void WaitForExit(string dir)
    {
        for (int i = 0; i < 180; i++)
        {
            Mutex tray;
            bool open = Mutex.TryOpenExisting(@"Local\AgentTranscribator.Tray", out tray);
            if (open) tray.Dispose();
            if (!open && !AppRunning(dir, false)) return;
            Thread.Sleep(500);
        }
    }

    // --- установка ---
    public static void Install(string dir, bool desktop, bool autostart, Action<int> progress)
    {
        if (Directory.Exists(dir) && !IsOurs(dir) && !OnlyUserFiles(dir))
            throw new Exception(T("Папка занята другими файлами:\n", "This folder contains other files:\n") + dir);
        // Держим блокировку программы до конца: случайно открытая Itogo не запустится посреди замены файлов.
        bool free;
        using (new Mutex(false, @"Local\AgentTranscribator.Tray", out free))
        {
            if (!free) throw new Exception(T("Завершите запись и выйдите из Itogo через значок в трее. Затем повторите установку.",
                "Finish recording and quit Itogo from its tray icon. Then run the setup again."));
            if (AppRunning(dir, false)) throw new Exception(T("Завершите запись и закройте Itogo и посредник. Затем повторите.",
                "Finish recording and close Itogo. Then try again."));
            Copy(dir, desktop, autostart, progress);
        }
    }

    static void Copy(string dir, bool desktop, bool autostart, Action<int> progress)
    {
        Directory.CreateDirectory(dir);
        string root = Path.GetFullPath(dir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)
            + Path.DirectorySeparatorChar;
        using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
        using (var zip = new ZipArchive(s, ZipArchiveMode.Read))
        {
            int i = 0;
            foreach (ZipArchiveEntry e in zip.Entries)
            {
                string path = Path.GetFullPath(Path.Combine(dir, e.FullName));
                if (!path.StartsWith(root, StringComparison.OrdinalIgnoreCase)) continue;
                if (e.FullName.EndsWith("/") || e.FullName.EndsWith("\\")) Directory.CreateDirectory(path);
                else if (!File.Exists(path) || !UserFiles.Contains(path.Substring(root.Length), StringComparer.OrdinalIgnoreCase))
                    InstallFile(e, path);
                progress(++i * 100 / zip.Entries.Count);
            }
        }
        if (desktop || autostart)
        {
            // После Link и записи InstallLocation путь к старой копии может исчезнуть.
            var migrate = new ProcessStartInfo(Path.Combine(dir, "python", "python.exe"),
                "-E -s -m transcriber.config") {
                WorkingDirectory = dir, UseShellExecute = false, CreateNoWindow = true
            };
            using (Process p = Process.Start(migrate))
            {
                p.WaitForExit();
                if (p.ExitCode != 0)
                    throw new Exception(T("Не удалось перенести настройки Itogo. Проверьте файлы JSON в старой папке и доступ к профилю Windows. Ярлыки не изменены.",
                        "Could not move the Itogo settings. Check the JSON files in the old folder and access to your Windows profile. Shortcuts were not changed."));
            }
            Link(Environment.SpecialFolder.Programs, dir);
            if (desktop) Link(Environment.SpecialFolder.DesktopDirectory, dir);
            if (autostart) Link(Environment.SpecialFolder.Startup, dir);
        }
        if (desktop || autostart || IsRegistered(dir))
        {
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

    [System.Runtime.InteropServices.DllImport("kernel32.dll", CharSet = System.Runtime.InteropServices.CharSet.Unicode, SetLastError = true)]
    static extern bool MoveFileEx(string source, string destination, int flags);

    static void InstallFile(ZipArchiveEntry entry, string path)
    {
        string folder = Path.GetDirectoryName(path);
        Directory.CreateDirectory(folder);
        string temporary = Path.Combine(folder, Path.GetRandomFileName());
        try
        {
            entry.ExtractToFile(temporary, false);
            // Обе копии на одном томе. MOVEFILE_REPLACE_EXISTING заменяет файл одним переименованием.
            if (!MoveFileEx(temporary, path, 1))
                throw new IOException(T("Не удалось обновить ", "Could not update ") + path,
                    new System.ComponentModel.Win32Exception(System.Runtime.InteropServices.Marshal.GetLastWin32Error()));
        }
        finally { File.Delete(temporary); }
    }

    static bool IsRegistered(string dir)
    {
        using (RegistryKey k = Registry.CurrentUser.OpenSubKey(Key))
            return k != null && string.Equals((k.GetValue("InstallLocation") as string ?? "").TrimEnd('\\', '/'),
                dir.TrimEnd('\\', '/'), StringComparison.OrdinalIgnoreCase);
    }

    static bool IsOurs(string dir)
    {
        return File.Exists(Path.Combine(dir, "Itogo.exe"))
            && File.Exists(Path.Combine(dir, "Uninstall.exe"));
    }

    // После удаления в папке остаются прежние настройки. Иначе программу туда не вернуть.
    static bool OnlyUserFiles(string dir)
    {
        return Directory.EnumerateFileSystemEntries(dir)
            .All(p => File.Exists(p) && UserFiles.Contains(Path.GetFileName(p), StringComparer.OrdinalIgnoreCase));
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
        lnk.Description = T("Запись и итоги созвонов", "Call recording and summaries");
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
    static bool AppRunning(string dir, bool stop)
    {
        string root = Path.GetFullPath(dir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)
            + Path.DirectorySeparatorChar;
        foreach (string name in new[] { "pythonw", "python", "ffmpeg" })
            foreach (Process p in Process.GetProcessesByName(name))
                try
                {
                    if (p.MainModule.FileName.StartsWith(root, StringComparison.OrdinalIgnoreCase))
                    {
                        if (!stop) return true;
                        p.Kill();
                        p.WaitForExit(5000);
                    }
                }
                catch (Exception) { }          // чужой процесс, доступа нет
        return false;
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
            if (!silent && MessageBox.Show(T("Удалить Itogo?\n\nВстречи, настройки, ключи и знакомые голоса останутся на компьютере. Профиль хранится в ",
                    "Uninstall Itogo?\n\nYour meetings, settings, keys and known voices will stay on this computer. The profile is kept in ")
                    + @"%LOCALAPPDATA%\Itogo\profile.", App,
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
        AppRunning(dir, true);
        foreach (string p in Parts) Remove(Path.Combine(dir, p));
        Remove(Path.Combine(dir, "logs"));
        foreach (string f in new[] { "THIRD_PARTY.txt", "access.txt", "language.txt", "Itogo.exe", "Uninstall.exe" })
            File.Delete(Path.Combine(dir, f));
        if (!Directory.EnumerateFileSystemEntries(dir).Any()) Directory.Delete(dir);
        using (RegistryKey k = Registry.CurrentUser.OpenSubKey(Key))
            if (k == null || !string.Equals(k.GetValue("InstallLocation") as string, dir,
                                            StringComparison.OrdinalIgnoreCase)) return 0;
        foreach (var f in new[] { Environment.SpecialFolder.Programs, Environment.SpecialFolder.Startup,
                                  Environment.SpecialFolder.DesktopDirectory }) File.Delete(LinkPath(f));
        Registry.CurrentUser.DeleteSubKey(Key, false);
        if (!silent) MessageBox.Show(T("Itogo удалён.", "Itogo has been uninstalled."), App);
        return 0;
    }

    class Window : Form
    {
        readonly string dir;
        readonly Button go = new Button();
        readonly CheckBox desktop = new CheckBox(), autostart = new CheckBox();
        readonly ProgressBar bar = new ProgressBar();
        readonly Label note = new Label();
        readonly RadioButton russian = new RadioButton(), eng = new RadioButton();
        readonly LinkLabel privacy = new LinkLabel();
        bool done, busy;

        readonly bool update;

        public Window(string dir) : this(dir, false) { }

        public Window(string dir, bool update)
        {
            this.dir = dir;
            this.update = update;
            Text = App;
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            AutoScaleDimensions = new SizeF(96, 96);
            AutoScaleMode = AutoScaleMode.Dpi;
            ClientSize = new Size(460, 336);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.FromArgb(28, 28, 28);
            ForeColor = Color.White;
            Font = new Font("Segoe UI", 10);

            // Геометрия из transcriber/brand.py. Icon.ToBitmap в .NET Framework
            // может упасть на PNG-кадре ICO ещё до открытия окна.
            var logo = new PictureBox { Location = new Point(32, 28), Size = new Size(56, 56) };
            logo.Paint += (sender, e) =>
            {
                var g = e.Graphics;
                g.ScaleTransform(logo.ClientSize.Width / 148f, logo.ClientSize.Height / 148f);
                using (var brush = new SolidBrush(Color.FromArgb(255, 191, 36)))
                {
                    g.FillRectangle(brush, 7, 58, 28, 57);
                    brush.Color = Color.FromArgb(250, 138, 130);
                    g.FillRectangle(brush, 42.5f, 0, 28, 97);
                    brush.Color = Color.FromArgb(56, 193, 255);
                    g.FillRectangle(brush, 78, 42, 28, 106);
                    brush.Color = Color.FromArgb(70, 190, 112);
                    g.FillRectangle(brush, 113, 22, 28, 61);
                }
            };
            var title = new Label { Text = App, Font = new Font("Segoe UI Semibold", 24),
                Location = new Point(98, 30), AutoSize = true };
            note.Location = new Point(32, 100);
            note.Size = new Size(396, 46);
            russian.Text = "Русский";
            eng.Text = "English";
            russian.Location = new Point(34, 146);
            eng.Location = new Point(150, 146);
            foreach (var c in new[] { russian, eng }) c.AutoSize = true;
            eng.Checked = english;
            russian.Checked = !english;
            eng.CheckedChanged += (s, e) => { english = eng.Checked; Words(); };
            privacy.Location = new Point(32, 300);
            privacy.AutoSize = true;
            privacy.LinkColor = Color.FromArgb(190, 190, 190);
            privacy.ActiveLinkColor = Color.White;
            privacy.LinkClicked += (s, e) => Process.Start("https://github.com/vakaritsa/itogo/blob/main/PRIVACY.md");
            desktop.Location = new Point(34, 176);
            autostart.Location = new Point(34, 204);
            foreach (var c in new[] { desktop, autostart }) { c.Checked = true; c.AutoSize = true; }
            bar.Location = new Point(32, 166);
            bar.Size = new Size(396, 10);
            bar.Visible = false;
            go.Location = new Point(32, 244);
            go.Size = new Size(396, 42);
            go.FlatStyle = FlatStyle.Flat;
            go.FlatAppearance.BorderSize = 0;
            go.BackColor = Color.White;
            go.ForeColor = Color.FromArgb(28, 28, 28);
            go.Font = new Font("Segoe UI Semibold", 11);
            go.Click += Click;
            AcceptButton = go;
            Controls.AddRange(new Control[] { logo, title, note, russian, eng, desktop, autostart, bar, go, privacy });
            Words();
            FormClosing += (s, e) => e.Cancel = busy;
            if (!update) return;
            // ярлыки и автозапуск человек уже настроил: при обновлении их не трогаем
            desktop.Checked = autostart.Checked = desktop.Visible = autostart.Visible = false;
            russian.Visible = eng.Visible = privacy.Visible = false;
            Shown += (s, e) => go.PerformClick();
        }

        void Words()
        {
            note.Text = T("Записывает созвоны, расшифровывает и пишет итог.", "Records your calls, transcribes them and writes the summary.");
            desktop.Text = T("Ярлык на рабочем столе", "Desktop shortcut");
            autostart.Text = T("Запускать вместе с Windows", "Start with Windows");
            go.Text = T("Установить", "Install");
            privacy.Text = T("Куда уходят данные", "Where your data goes");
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
            go.Enabled = desktop.Visible = autostart.Visible = russian.Visible = eng.Visible = false;
            bar.Visible = true;
            note.Text = update ? T("Обновляю Itogo до версии ", "Updating Itogo to version ") + Version + "…" : T("Устанавливаю…", "Installing…");
            bool d = desktop.Checked, a = autostart.Checked;
            var work = new Thread(() =>
            {
                string error = null;
                int last = -1;
                try
                {
                    if (update) WaitForExit(dir);
                    Install(dir, d, a, p => { if (p != last) { last = p; BeginInvoke((Action)(() => bar.Value = p)); } });
                }
                catch (Exception x) { error = x.Message; }
                // программа заберёт выбор при запуске; при обновлении язык уже в настройках
                if (error == null && !update)
                    try { File.WriteAllText(Path.Combine(dir, "language.txt"), english ? "en" : "ru"); }
                    catch (Exception) { }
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
                note.Text = T("Не получилось: ", "Something went wrong: ") + error;
                go.Text = T("Повторить", "Try again");
                return;
            }
            done = true;
            if (update) { go.PerformClick(); return; }
            note.Text = HasWebView() ? T("Готово. Значок появится в трее, рядом с часами.", "Done. The icon will appear in the tray, next to the clock.")
                : T("Готово, но нужен Microsoft Edge WebView2. Установите его с сайта Microsoft и запустите Itogo.",
                    "Done, but Microsoft Edge WebView2 is required. Install it from the Microsoft website, then start Itogo.");
            go.Text = T("Запустить", "Start");
        }
    }
}
