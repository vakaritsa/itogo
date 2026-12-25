// Лаунчер Транскрибатора: запускает трей-приложение из .venv рядом с собой.
// Сам ничего не делает, поэтому после правок Python-кода его не пересобирают.
// Вторую копию приложение отсекает само (мьютекс) и показывает панельку первой.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("Itogo")]
[assembly: AssemblyProduct("Itogo")]
[assembly: AssemblyVersion("1.18.0.0")]

static class Launcher
{
    [STAThread]
    static int Main()
    {
        string dir = AppDomain.CurrentDomain.BaseDirectory;
        string pythonw = Path.Combine(dir, ".venv", "Scripts", "pythonw.exe");
        // у установленной программы Python лежит рядом, без .venv
        if (!File.Exists(pythonw)) pythonw = Path.Combine(dir, "python", "pythonw.exe");
        if (!File.Exists(pythonw))
        {
            MessageBox.Show(
                "Не найдено окружение Python:\n" + pythonw +
                "\n\nВ папке проекта выполните:\nuv sync --extra local --extra dev\n\nЕсли программа ставилась установщиком, переустановите её.",
                "Itogo", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        var psi = new ProcessStartInfo(pythonw, "-E -s -m transcriber.tray")
        {
            WorkingDirectory = dir,
            UseShellExecute = false,
            CreateNoWindow = true,
        };
        try
        {
            Process.Start(psi);
        }
        catch (Exception e)
        {
            MessageBox.Show("Не удалось запустить:\n" + e.Message, "Itogo",
                            MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        return 0;
    }
}
