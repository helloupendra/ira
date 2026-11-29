using Microsoft.Win32;

namespace Ira;

/// <summary>
/// Ira starting when the person signs in to Windows: a value under their own Run key (no
/// administrator needed). On unless switched off in Settings (<see cref="IraKit.PcPreferences.StartAtLogin"/>),
/// so a PC that restarted overnight has its Ira back before its person is.
/// </summary>
internal static class StartAtLogin
{
    private const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
    private const string Name = "Ira";

    public static bool IsOn
    {
        get
        {
            using var key = Registry.CurrentUser.OpenSubKey(RunKey);
            return key?.GetValue(Name) is string;
        }
    }

    /// <summary>Writes or removes the value; the value always names this copy of Ira, wherever it was moved.</summary>
    public static void Set(bool on)
    {
        try
        {
            using var key = Registry.CurrentUser.CreateSubKey(RunKey);
            if (on) key.SetValue(Name, $"\"{Environment.ProcessPath}\"");
            else key.DeleteValue(Name, throwOnMissingValue: false);
        }
        catch (Exception e) when (e is UnauthorizedAccessException or System.Security.SecurityException or IOException)
        {
            // A PC whose policy locks the Run key: Ira runs, it just does not start by itself.
            System.Diagnostics.Trace.TraceWarning($"could not set Ira to start at sign-in: {e.GetType().Name}");
        }
    }
}
