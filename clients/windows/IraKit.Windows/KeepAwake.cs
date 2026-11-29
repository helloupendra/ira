namespace IraKit;

/// <summary>
/// "Keep this PC awake for Ira", chosen in Settings. Whatever the choice, the PC stays awake
/// while Ira is doing something on it (a call in flight); the choice says whether it also stays
/// awake while Ira is only connected, waiting for the next ask.
/// </summary>
public enum KeepAwakeChoice
{
    /// <summary>Connected and on mains power (a desktop PC always is). The default.</summary>
    WhilePluggedIn,

    /// <summary>Connected, on battery too.</summary>
    Always,

    /// <summary>Only while Ira is doing something on the PC.</summary>
    WhileWorking,
}

public static class KeepAwakeChoices
{
    public const KeepAwakeChoice Default = KeepAwakeChoice.WhilePluggedIn;

    /// <summary>The choices as Settings lists them, in this order.</summary>
    public static readonly IReadOnlyList<KeepAwakeChoice> All =
        [KeepAwakeChoice.WhilePluggedIn, KeepAwakeChoice.Always, KeepAwakeChoice.WhileWorking];

    /// <summary>The word kept in preferences.json.</summary>
    public static string Wire(this KeepAwakeChoice choice) => choice switch
    {
        KeepAwakeChoice.Always => "always",
        KeepAwakeChoice.WhileWorking => "working",
        _ => "plugged_in",
    };

    /// <summary>The choice for a word; the default for one it does not know.</summary>
    public static KeepAwakeChoice FromWire(string? word) => word switch
    {
        "always" => KeepAwakeChoice.Always,
        "working" => KeepAwakeChoice.WhileWorking,
        _ => Default,
    };

    public static string Words(this KeepAwakeChoice choice) => choice switch
    {
        KeepAwakeChoice.Always => "Always while Ira is connected, on battery too",
        KeepAwakeChoice.WhileWorking => "Only while Ira is doing something on this PC",
        _ => "While Ira is connected and the PC is plugged in",
    };
}

/// <summary>
/// Whether the PC should be kept from sleeping by itself. Only the system's sleep is held off,
/// never the display: the screen still turns off and the PC stays locked. Pure, so it is
/// tested on its own.
/// </summary>
public static class WakePolicy
{
    /// <param name="onBattery">Null when Windows does not say; that counts as plugged in.</param>
    public static bool Hold(KeepAwakeChoice choice, bool connected, bool working, bool? onBattery)
    {
        if (working) return true;
        if (!connected) return false;
        return choice switch
        {
            KeepAwakeChoice.Always => true,
            KeepAwakeChoice.WhilePluggedIn => onBattery != true,
            _ => false,
        };
    }
}

/// <summary>What actually keeps the PC awake (Windows' execution state; a fake in tests).</summary>
public interface IAwakeRequest
{
    /// <summary>Hold the PC awake, or let it sleep by itself again. Never blocks.</summary>
    void Set(bool awake);
}

/// <summary>
/// The one place that decides whether the PC is held awake: what Ira is doing, whether it is
/// connected, the power source and the person's choice go in; a change of answer goes to
/// <see cref="IAwakeRequest"/>, in order. Thread-safe: each input may arrive from any thread.
/// </summary>
public sealed class KeepAwake(IAwakeRequest request)
{
    private readonly Lock _lock = new();
    private readonly HashSet<string> _work = new(StringComparer.Ordinal);
    private KeepAwakeChoice _choice = KeepAwakeChoices.Default;
    private bool _connected;
    private bool? _onBattery;
    private bool _holding;
    private bool _stopped;

    /// <summary>Whether the PC is held awake now.</summary>
    public bool Holding
    {
        get
        {
            lock (_lock) return _holding;
        }
    }

    /// <summary>Why the PC is held awake, for Settings; null while it is not.</summary>
    public string? Reason
    {
        get
        {
            lock (_lock)
            {
                if (!_holding) return null;
                if (_work.Count > 0) return "Ira is doing something on this PC";
                return _onBattery == true ? "Ira is connected (on battery)" : "Ira is connected";
            }
        }
    }

    public void SetChoice(KeepAwakeChoice choice) => Apply(() => _choice = choice);

    public void SetConnected(bool connected) => Apply(() => _connected = connected);

    public void SetOnBattery(bool? onBattery) => Apply(() => _onBattery = onBattery);

    /// <summary>
    /// One kind of work ("calls", say) started or ended. Called with the kind's state as it is
    /// now, not as a step up or down, so notes that arrive out of order still end right.
    /// </summary>
    public void SetWorking(string what, bool working) => Apply(() =>
    {
        if (working) _work.Add(what);
        else _work.Remove(what);
    });

    /// <summary>Lets the PC sleep by itself again for good: Ira is quitting.</summary>
    public void Stop()
    {
        lock (_lock)
        {
            _stopped = true;
            if (!_holding) return;
            _holding = false;
            request.Set(false);
        }
    }

    private void Apply(Action change)
    {
        lock (_lock)
        {
            if (_stopped) return;
            change();
            var hold = WakePolicy.Hold(_choice, _connected, _work.Count > 0, _onBattery);
            if (hold == _holding) return;
            _holding = hold;
            // Under the lock, so two changes from two threads reach Windows in the order decided.
            request.Set(hold);
        }
    }
}
