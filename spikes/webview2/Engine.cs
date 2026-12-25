using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading.Tasks;

internal sealed class Engine : IDisposable
{
    readonly Process process = new Process();
    readonly string data;
    Stream log;
    Task logging;
    bool started;
    internal readonly WindowProtocol Window = new WindowProtocol();
    internal int? ExitCode { get; private set; }
    internal bool Stopped { get { return started && process.HasExited; } }

    internal Engine(string root, string data)
    {
        this.data = data;
        process.StartInfo = new ProcessStartInfo {
            FileName = Path.Combine(root, "runtime", "python.exe"),
            Arguments = "-I -B -X utf8 -u \"" + Path.Combine(root, "backend", "window_server.py") + "\"",
            WorkingDirectory = data, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true
        };
        process.StartInfo.EnvironmentVariables["FATELOOM_DATA_DIR"] = data;
    }

    internal async Task StartAsync()
    {
        string logs = Directory.CreateDirectory(Path.Combine(data, "logs")).FullName;
        string file = Path.Combine(logs, "desktop.log");
        if (File.Exists(file) && new FileInfo(file).Length > 2097152)
        {
            File.Delete(file + ".old");
            File.Move(file, file + ".old");
        }
        log = File.Open(file, FileMode.Append, FileAccess.Write, FileShare.Read);
        started = process.Start();
        if (!started) throw new IOException("无法启动随附的 Python。");
        logging = process.StandardError.BaseStream.CopyToAsync(log);
        byte[] hello = Encoding.ASCII.GetBytes(Window.Nonce + "\n");
        process.StandardInput.BaseStream.Write(hello, 0, hello.Length);
        process.StandardInput.BaseStream.Flush();
        var deadline = Task.Delay(120000);
        while (true)
        {
            var read = process.StandardOutput.ReadLineAsync();
            if (await Task.WhenAny(read, deadline).ConfigureAwait(false) == deadline)
                throw new TimeoutException("本地引擎启动超时。");
            var line = await read.ConfigureAwait(false);
            if (line == null) throw new IOException("本地引擎启动失败。");
            if (Window.Accept(line)) return;
        }
    }

    public void Dispose()
    {
        try
        {
            if (!started) return;
            // Close the pipe first so the server can finish cleanup on its EOF thread.
            try { process.StandardInput.Close(); } catch (IOException) { }
            if (!process.WaitForExit(16000))
            {
                try { process.Kill(); } catch (InvalidOperationException) { }
                process.WaitForExit(2000);
            }
            if (process.HasExited) ExitCode = process.ExitCode;
            if (logging != null) logging.Wait(1000);
        }
        finally
        {
            process.Dispose();
            if (log != null) log.Dispose();
        }
    }
}
