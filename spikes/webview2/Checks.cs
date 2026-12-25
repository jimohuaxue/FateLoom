using System;
using System.Text.RegularExpressions;

internal static class Checks
{
    static void Require(bool ok, string label)
    {
        if (!ok) throw new Exception(label);
    }

    static void Main(string[] args)
    {
        var window = new WindowProtocol();
        string home = "http://127.0.0.1:49157/";
        Require(!window.Allows(home) && window.HeaderFor(home) == null, "not ready");
        Environment.SetEnvironmentVariable("WEBVIEW2_USER_DATA_FOLDER", "other-app");
        Environment.SetEnvironmentVariable("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--test");
        WindowProtocol.ConfigureProfile("experimental");
        Require(Environment.GetEnvironmentVariable("WEBVIEW2_USER_DATA_FOLDER") == "experimental" &&
                Environment.GetEnvironmentVariable("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS") == null,
                "private profile overrides inherited browser configuration");
        foreach (string bad in new[] {null, "", "ready 123", "READY 0", "READY 65536",
                                      "READY 123456", " READY 80", "READY 80\n", "READY +1", "READY ２"})
            Require(!window.Accept(bad), "invalid readiness " + bad);
        Require(window.Accept("READY 49157") && window.Home == home, "READY");
        Require(!window.Accept("READY 1234") && window.Home == home, "origin frozen");
        Require(window.Allows(home) && window.Allows(home + "assets/main.js?query=a#b"), "local");
        foreach (string bad in new[] {null, "", "http://127.0.0.1:491570/", "http://127.0.0.1:49158/",
                "http://127.0.0.1:49157@example.org/", "http://user@127.0.0.1:49157/", "https://127.0.0.1:49157/",
                "http://127.0.0.1.example.org:49157/", "http://localhost:49157/", "http://127.1:49157/",
                "file:///tmp/x", "data:text/html,x", "javascript:void(0)", "ws://127.0.0.1:49157/"})
            Require(!window.Allows(bad) && window.HeaderFor(bad) == null, "forbidden origin " + bad);
        Require(window.HeaderFor(home) == window.Nonce, "signed only for the matching origin");
        Require(Regex.IsMatch(window.Nonce, @"\A[0-9a-f]{64}\z") && window.Nonce != new WindowProtocol().Nonce,
                "random per window");
        Console.WriteLine("PASS readiness, frozen origin, request policy, random nonce");
        if (args.Length == 0) return;
        string data = System.IO.Path.Combine(System.IO.Path.GetTempPath(), "织命录 " + Guid.NewGuid());
        var engine = new Engine(System.IO.Path.GetFullPath(args[0]), data);
        using (engine)
        {
            try { engine.StartAsync().GetAwaiter().GetResult(); }
            catch (Exception)
            {
                // Diagnostics for this test's fresh, credential-free temporary profile only.
                string log = System.IO.Path.Combine(data, "logs", "desktop.log");
                if (System.IO.File.Exists(log))
                {
                    using (var stream = System.IO.File.Open(log, System.IO.FileMode.Open,
                              System.IO.FileAccess.Read, System.IO.FileShare.ReadWrite))
                    using (var reader = new System.IO.StreamReader(stream))
                    {
                        string line;
                        while ((line = reader.ReadLine()) != null)
                            if (Regex.IsMatch(line, @"^[a-zA-Z.]+(?:Error|Exception):"))
                                Console.Error.WriteLine("Engine: " + line.Replace(engine.Window.Nonce, "[redacted]"));
                    }
                }
                throw;
            }
            using (var client = new System.Net.WebClient { Proxy = null })
            {
                try { client.DownloadString(engine.Window.Home + "health"); throw new Exception("accepted unsigned"); }
                catch (System.Net.WebException ex)
                {
                    using (var res = (System.Net.HttpWebResponse)ex.Response)
                        Require(res != null && (int)res.StatusCode == 403, "unsigned 403");
                }
                client.Headers[WindowProtocol.Header] = engine.Window.HeaderFor(engine.Window.Home);
                Require(client.DownloadString(engine.Window.Home).Contains("FateLoom"), "signed homepage");
            }
            Require(System.IO.File.Exists(System.IO.Path.Combine(data, ".env")), "private settings");
        }
        Require(engine.ExitCode == 0, "EOF shutdown");
        System.IO.Directory.Delete(data, true);
        Console.WriteLine("PASS packaged Python, unsigned 403, signed homepage, separate data, EOF exit 0");
    }
}
