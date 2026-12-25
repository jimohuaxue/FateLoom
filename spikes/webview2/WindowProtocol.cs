using System;
using System.Globalization;
using System.Security.Cryptography;
using System.Text.RegularExpressions;

internal sealed class WindowProtocol
{
    internal const string Header = "X-FateLoom-Window";
    internal readonly string Nonce;
    internal string Home { get; private set; }

    internal WindowProtocol()
    {
        byte[] bytes = new byte[32];
        using (var rng = RandomNumberGenerator.Create()) rng.GetBytes(bytes);
        Nonce = BitConverter.ToString(bytes).Replace("-", "").ToLowerInvariant();
    }

    internal static void ConfigureProfile(string path)
    {
        // WebView2 otherwise lets inherited environment settings override CreateAsync.
        Environment.SetEnvironmentVariable("WEBVIEW2_USER_DATA_FOLDER", path);
        Environment.SetEnvironmentVariable("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", null);
        Environment.SetEnvironmentVariable("WEBVIEW2_BROWSER_EXECUTABLE_FOLDER", null);
    }

    internal string HeaderFor(string uri)
    {
        return Allows(uri) ? Nonce : null;
    }

    internal bool Accept(string line)
    {
        if (Home != null || line == null || !Regex.IsMatch(line, @"\AREADY [0-9]{1,5}\z")) return false;
        int port = int.Parse(line.Substring(6), CultureInfo.InvariantCulture);
        if (port < 1 || port > 65535) return false;
        Home = "http://127.0.0.1:" + port.ToString(CultureInfo.InvariantCulture) + "/";
        return true;
    }

    // WebView2 supplies absolute, normalized URIs. Include the slash to pin the entire authority.
    internal bool Allows(string uri)
    {
        return Home != null && uri != null && uri.StartsWith(Home, StringComparison.Ordinal);
    }
}
