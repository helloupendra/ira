using IraKit;
using IraKit.Tools;

namespace Ira;

/// <summary>
/// The tools this PC offers Ira: files, screen, browser, apps and clipboard. Each runs only
/// when its skill is on in Ira (with the PIN) and allowed on this PC; those that need the
/// screen, only while the PC is unlocked.
/// </summary>
internal static class Tools
{
    public static Toolbox Create(Func<PathPolicy> policy, ReadLog log, Func<bool> locked)
    {
        var tools = PcTools.Create(ForegroundTracker.TargetWindow, policy, locked);
        tools.Log = log;
        return tools;
    }
}
