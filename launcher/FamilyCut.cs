// FamilyCut.exe - opens FamilyCut's start screen. It is a launcher, not the program itself: it starts
// familycut_home.py with the Python environment in this folder (.venv), without a console window.
// When that environment does not exist yet (first run on a new PC), it sets it up first.
//
// "FamilyCut.exe --setup" only does that first-time download, without asking and without opening
// the window. The installer uses it, so FamilyCut is ready the first time it is opened.
//
// Rebuild (from the project folder, only needed after changing this file or the icon):
//   uv run python build_dist.py
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("FamilyCut")]
[assembly: AssemblyProduct("FamilyCut")]
[assembly: AssemblyDescription("Finds scenes you may not want your children to see, and cuts them out")]
[assembly: AssemblyVersion("1.0.1.0")]

static class Launcher
{
    const string Title = "FamilyCut";

    [STAThread]
    static int Main(string[] args)
    {
        string dir = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(dir, ".venv", "Scripts", "pythonw.exe");
        string gui = Path.Combine(dir, "familycut_home.py");
        bool setupOnly = args.Length > 0 && args[0] == "--setup";
        if (setupOnly)
            return Ready(dir, python) || Setup(dir, python, false) ? 0 : 1;
        if (!File.Exists(gui))
        {
            MessageBox.Show("familycut_home.py is missing.\n\nFamilyCut.exe has to stay in the FamilyCut folder, next to it.",
                            Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        if (!Ready(dir, python) && !Setup(dir, python, true))
            return 1;
        var start = new ProcessStartInfo(python, "\"" + gui + "\"");
        start.WorkingDirectory = dir;
        start.UseShellExecute = false;
        Process.Start(start);
        return 0;
    }

    static bool Ready(string dir, string python)
    {
        if (!File.Exists(python))
            return false;
        return File.Exists(Marker(dir)) || !File.Exists(Path.Combine(dir, "tools", "uv.exe"));
    }

    static string Marker(string dir)
    {
        return Path.Combine(dir, ".venv", "familycut-ready");
    }

    // First run: let uv download Python and the two libraries (NumPy, Pillow) into this folder.
    static bool Setup(string dir, string python, bool ask)
    {
        string uv = Path.Combine(dir, "tools", "uv.exe");
        if (!File.Exists(uv))
            uv = FindOnPath("uv.exe");
        if (uv == null)
        {
            if (ask)
                MessageBox.Show("FamilyCut has not been set up yet, and the installer it uses (tools\\uv.exe) is missing.\n\n" +
                                "Install FamilyCut again.", Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return false;
        }
        if (ask && MessageBox.Show("Before its first run, FamilyCut has to download Python and two small libraries into " +
                            "its own folder:\n\n" + dir + "\n\nThat is about 100 MB and needs an internet connection.\n\n" +
                            "Download now?", Title + " - first-time setup", MessageBoxButtons.OKCancel,
                            MessageBoxIcon.Information) != DialogResult.OK)
            return false;
        var setup = new ProcessStartInfo("cmd.exe", ask
            ? "/s /c \"title FamilyCut setup & echo Downloading Python and the libraries, about 100 MB. " +
              "This window closes by itself when it is done. & echo. & \"" + uv + "\" sync --frozen || " +
              "(echo. & echo Setup did not finish. Check your internet connection, then start FamilyCut again. & pause & exit /b 1)\""
            : "/s /c \"\"" + uv + "\" sync --frozen > setup-log.txt 2>&1\"");
        setup.WorkingDirectory = dir;
        setup.UseShellExecute = false;
        setup.CreateNoWindow = !ask;
        setup.EnvironmentVariables["UV_PYTHON_INSTALL_DIR"] = Path.Combine(dir, "python");
        setup.EnvironmentVariables["UV_PYTHON_PREFERENCE"] = "only-managed";
        setup.EnvironmentVariables["UV_NO_CACHE"] = "1";
        setup.EnvironmentVariables["UV_LINK_MODE"] = "copy";
        int code;
        try
        {
            using (Process p = Process.Start(setup))
            {
                p.WaitForExit();
                code = p.ExitCode;
            }
        }
        catch (Exception e)
        {
            if (ask)
                MessageBox.Show("Setup could not be started:\n\n" + e.Message, Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return false;
        }
        if (code == 0 && File.Exists(python))
        {
            File.WriteAllText(Marker(dir), "The first-time download finished. Delete the .venv folder to do it again.\r\n");
            EncryptLogins(dir, python);
            return true;
        }
        if (ask)
            MessageBox.Show("Setup did not finish, so FamilyCut cannot start yet.\n\n" +
                            "Check your internet connection and that this folder can be written to, then start FamilyCut again.",
                            Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
        return false;
    }

    // Settings from before logins were encrypted: done now, not only the next time the program is opened.
    static void EncryptLogins(string dir, string python)
    {
        try
        {
            var start = new ProcessStartInfo(python, "\"" + Path.Combine(dir, "logins.py") + "\"");
            start.WorkingDirectory = dir;
            start.UseShellExecute = false;
            using (Process p = Process.Start(start))
                p.WaitForExit(30000);
        }
        catch (Exception) { }               // the program does it itself when it starts
    }

    static string FindOnPath(string name)
    {
        foreach (string folder in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator))
        {
            try
            {
                string candidate = Path.Combine(folder.Trim(), name);
                if (File.Exists(candidate))
                    return candidate;
            }
            catch (ArgumentException) { }
        }
        return null;
    }
}
