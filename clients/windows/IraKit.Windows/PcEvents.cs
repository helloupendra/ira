using System.Net.NetworkInformation;
using System.Runtime.InteropServices;
using Microsoft.Win32;

namespace IraKit;

/// <summary>
/// What happens to the PC under Ira: the session locked or unlocked (Win+L, the screen saver's
/// lock, a remote session that went away), sleep and waking, mains or battery, and the network
/// coming back or changing. Nothing here pauses Ira: locking only marks the screen as out of
/// reach, so the tools that need it say so, and the device connection carries on.
/// <para>
/// The events come on a thread of Windows' system events (or a timer's), never the UI's.
/// </para>
/// </summary>
public sealed class PcEvents : IDisposable
{
    /// <summary>Network changes come in bursts (an adapter, then its address, then DNS): one note after they settle.</summary>
    private static readonly TimeSpan NetworkSettles = TimeSpan.FromSeconds(2);

    private readonly Lock _lock = new();
    private readonly Timer _network;
    private bool _locked;
    private bool? _onBattery;
    private bool _started;

    public PcEvents() => _network = new Timer(_ => NetworkChanged?.Invoke());

    /// <summary>The session was locked (true) or unlocked (false).</summary>
    public event Action<bool>? LockChanged;

    /// <summary>The PC woke from sleep or hibernation.</summary>
    public event Action? Resumed;

    /// <summary>The PC is going to sleep.</summary>
    public event Action? Suspending;

    /// <summary>The network came back or changed, after the burst of changes settled.</summary>
    public event Action? NetworkChanged;

    /// <summary>The PC moved between mains and battery: true on battery, null when Windows does not say.</summary>
    public event Action<bool?>? PowerChanged;

    /// <summary>Whether the session is locked: then no window, clipboard or input can be reached.</summary>
    public bool Locked
    {
        get
        {
            lock (_lock) return _locked;
        }
    }

    /// <summary>True on battery, false on mains, null when Windows does not say (a desktop says mains).</summary>
    public bool? OnBattery
    {
        get
        {
            lock (_lock) return _onBattery;
        }
    }

    public void Start()
    {
        lock (_lock)
        {
            if (_started) return;
            _started = true;
            _locked = new WindowsProbe().Locked() ?? false;
            _onBattery = ReadOnBattery();
        }
        // From a pool thread on purpose: subscribed from there, SystemEvents makes its own
        // hidden window on a thread of its own with its own message loop, so the events never
        // wait on the UI and come even while it is busy.
        Task.Run(() =>
        {
            SystemEvents.SessionSwitch += OnSessionSwitch;
            SystemEvents.PowerModeChanged += OnPowerModeChanged;
        }).GetAwaiter().GetResult();
        NetworkChange.NetworkAvailabilityChanged += OnAvailabilityChanged;
        NetworkChange.NetworkAddressChanged += OnAddressChanged;
    }

    private void OnSessionSwitch(object? sender, SessionSwitchEventArgs e)
    {
        bool? locked = e.Reason switch
        {
            SessionSwitchReason.SessionLock => true,
            SessionSwitchReason.SessionUnlock => false,
            // A remote session closed, or the console handed to another: nobody sees this desktop.
            SessionSwitchReason.ConsoleDisconnect or SessionSwitchReason.RemoteDisconnect => true,
            // Back on the console or remotely: the lock screen may still be up, so ask Windows.
            SessionSwitchReason.ConsoleConnect or SessionSwitchReason.RemoteConnect => new WindowsProbe().Locked(),
            _ => null,
        };
        if (locked is not { } now) return;
        lock (_lock)
        {
            if (_locked == now) return;
            _locked = now;
        }
        LockChanged?.Invoke(now);
    }

    private void OnPowerModeChanged(object? sender, PowerModeChangedEventArgs e)
    {
        switch (e.Mode)
        {
            case PowerModes.Suspend:
                Suspending?.Invoke();
                break;
            case PowerModes.Resume:
                ReadPower();
                Resumed?.Invoke();
                break;
            case PowerModes.StatusChange:
                ReadPower();
                break;
        }
    }

    private void ReadPower()
    {
        var now = ReadOnBattery();
        lock (_lock)
        {
            if (_onBattery == now) return;
            _onBattery = now;
        }
        PowerChanged?.Invoke(now);
    }

    private void OnAvailabilityChanged(object? sender, NetworkAvailabilityEventArgs e)
    {
        if (e.IsAvailable) Settle();
    }

    private void OnAddressChanged(object? sender, EventArgs e) => Settle();

    private void Settle()
    {
        try
        {
            _network.Change(NetworkSettles, Timeout.InfiniteTimeSpan);
        }
        catch (ObjectDisposedException)
        {
        }
    }

    /// <summary>Mains or battery, from Windows' power status.</summary>
    public static bool? ReadOnBattery()
    {
        if (!GetSystemPowerStatus(out var status)) return null;
        return status.ACLineStatus switch
        {
            0 => true,
            1 => false,
            _ => null,
        };
    }

    public void Dispose()
    {
        bool started;
        lock (_lock)
        {
            started = _started;
            _started = false;
        }
        if (started)
        {
            SystemEvents.SessionSwitch -= OnSessionSwitch;
            SystemEvents.PowerModeChanged -= OnPowerModeChanged;
            NetworkChange.NetworkAvailabilityChanged -= OnAvailabilityChanged;
            NetworkChange.NetworkAddressChanged -= OnAddressChanged;
        }
        _network.Dispose();
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct SYSTEM_POWER_STATUS
    {
        public byte ACLineStatus;
        public byte BatteryFlag;
        public byte BatteryLifePercent;
        public byte SystemStatusFlag;
        public uint BatteryLifeTime;
        public uint BatteryFullLifeTime;
    }

    [DllImport("kernel32.dll")]
    private static extern bool GetSystemPowerStatus(out SYSTEM_POWER_STATUS status);
}
