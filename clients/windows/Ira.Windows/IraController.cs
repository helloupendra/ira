using IraKit;
using Microsoft.UI.Dispatching;

namespace Ira;

/// <summary>
/// The app's one view of its pairing and connection: the device key, the PC's settings, the
/// live device connection, the person's mode, keeping the PC awake, and asking. Everything it
/// raises arrives on the UI thread.
/// <para>
/// Locking the PC pauses nothing: the connection stays up and every tool that does not need the
/// screen keeps working. Waking from sleep, the network coming back and unlocking each nudge the
/// connection, so it is back at once instead of after its next wait.
/// </para>
/// </summary>
public sealed class IraController
{
    public const string Version = "0.1.0";

    // Long: a confirmed action waits for the whole turn that follows it, and a Drop file for its upload.
    private readonly HttpClient _http = new() { Timeout = TimeSpan.FromMinutes(10) };
    private readonly DeviceKeyStore _keys = new();
    private readonly PcEvents _pc = new();
    private readonly ExecutionState _executionState = new();
    private DispatcherQueue? _ui;
    private DeviceSettings? _settings;
    private string? _token;
    private CancellationTokenSource? _running;
    private DeviceConnection? _connection;
    private bool _pcEvents; // Windows' session and power events are coming

    public IraController() => Awake = new KeepAwake(_executionState);

    /// <summary>Paired or not, connected or not: redraw.</summary>
    public event Action? Changed;

    /// <summary>The server has skills on for this PC that the person has not allowed here yet.</summary>
    public event Action<IReadOnlyList<string>>? SkillsToAllow;

    public event Action<DeviceEvent>? EventReceived;

    /// <summary>Something new in the Drop from another device, or an item deleted.</summary>
    public event Action<DropFrame>? DropChanged;

    /// <summary>The connection is (back) up: catch up on what arrived meanwhile.</summary>
    public event Action? Connected;

    /// <summary>The context offers a mode that is not the one on now.</summary>
    public event Action<ModeSuggestion>? ModeSuggested;

    /// <summary>What Ira used on this PC since it started, for "What I read".</summary>
    public ReadLog Log { get; } = new();

    /// <summary>The shortcut, the folders Ira may use, starting at sign-in and keeping awake, chosen in Settings.</summary>
    public PcPreferences Preferences { get; private set; } = PcPreferences.Load();

    /// <summary>Whether, and why, the PC is held awake now.</summary>
    public KeepAwake Awake { get; }

    /// <summary>The skills Ira has on for this PC, as the server last said.</summary>
    public IReadOnlyList<string> ServerSkills { get; private set; } = [];

    public ConnectionState State { get; private set; } = ConnectionState.Stopped;
    public string? StateDetail { get; private set; }

    /// <summary>The person's mode as the server last said; null until it has.</summary>
    public ModeState? Mode { get; private set; }

    /// <summary>False once the server answered 404 for modes: an older Ira, asked nothing more.</summary>
    public bool ModesKnown { get; private set; } = true;

    /// <summary>Why the pairing ended, shown on the pairing page ("Ira removed this PC").</summary>
    public string? Notice { get; private set; }
    public DeviceSettings? Settings => _settings;
    public bool IsPaired => _settings is not null && _token is not null;
    public ServerAddress? Server => _settings is null ? null : ServerAddress.Parse(_settings.Server);

    public AskClient? Ask => IsPaired ? new AskClient(_http, Server!, _token!) : null;

    public DropClient? Drop => IsPaired ? new DropClient(_http, Server!, _token!) : null;

    public void Start(DispatcherQueue ui)
    {
        _ui = ui;
        WatchThePc();
        _settings = DeviceSettings.Load();
        _token = _settings is null ? null : _keys.Load();
        if (_settings is not null && _token is null) _settings = null; // a key that went missing: pair again
        Connect();
    }

    /// <summary>Lets go of everything as Ira quits: the connection, the keep-awake and Windows' events.</summary>
    public void Shutdown()
    {
        Stop();
        Awake.Stop();
        _executionState.Dispose();
        _pc.Dispose();
    }

    /// <summary>Pairs this PC. The skills chosen in Ira (with the PIN) are allowed here by pressing Pair.</summary>
    public async Task<PairResult> PairAsync(ServerAddress server, string code, CancellationToken ct = default)
    {
        var result = await Pairing.PairAsync(_http, server, code, ct);
        Stop();
        _keys.Save(result.Token);
        _settings = new DeviceSettings
        {
            Server = server.ToString(),
            DeviceId = result.DeviceId,
            Label = result.Label,
            Assistant = result.Name,
            Websocket = result.Websocket,
            AllowedSkills = result.Skills,
        };
        _settings.Save();
        _token = result.Token;
        Notice = null;
        Mode = null;
        ModesKnown = true;
        Connect();
        Raise();
        return result;
    }

    /// <summary>Forgets the pairing on this PC: the key, the settings and the connection.</summary>
    public void Unpair(string? notice = null)
    {
        Stop();
        _keys.Delete();
        if (_settings?.HelloApprovals == true) _ = HelloKey.DeleteAsync();
        DeviceSettings.Delete();
        _settings = null;
        _token = null;
        State = ConnectionState.Stopped;
        Mode = null;
        ModesKnown = true;
        Notice = notice;
        Raise();
    }

    /// <summary>Allows skills on this PC, after the person said yes here.</summary>
    public void Allow(IEnumerable<string> skills)
    {
        if (_settings is null) return;
        _settings = _settings with { AllowedSkills = _settings.AllowedSkills.Union(skills).Order().ToList() };
        _settings.Save();
        Raise();
    }

    /// <summary>Allows or stops one skill on this PC, from Settings.</summary>
    public void SetAllowed(string skill, bool allowed)
    {
        if (_settings is null) return;
        var skills = allowed ? _settings.AllowedSkills.Append(skill) : _settings.AllowedSkills.Where(s => s != skill);
        _settings = _settings with { AllowedSkills = skills.Distinct().Order().ToList() };
        _settings.Save();
        Raise();
    }

    /// <summary>Notes that this PC's Windows Hello key is enrolled (or no longer used).</summary>
    public void SetHello(bool on)
    {
        if (_settings is null) return;
        _settings = _settings with { HelloApprovals = on };
        _settings.Save();
        Raise();
    }

    public void SavePreferences(PcPreferences preferences)
    {
        Preferences = preferences;
        preferences.Save();
        Awake.SetChoice(preferences.KeepAwakeChoice);
        Raise();
    }

    // --- modes -------------------------------------------------------------------------

    /// <summary>
    /// The person chose a mode on this PC: the server is told, and every other device follows.
    /// Returns why it did not change, or null.
    /// </summary>
    public async Task<string?> ChooseModeAsync(IraMode mode, bool daily = false)
    {
        if (Ask is not { } ask) return "Pair this PC with your Ira first.";
        try
        {
            // Shown at once: the server tells every other device, never the one that changed it.
            SetMode(await ask.SetModeAsync(mode));
            if (daily) await ask.SetMarketDailyAsync(true);
            return null;
        }
        catch (DeviceRevokedError error)
        {
            Unpair(error.Message);
            return error.Message;
        }
        catch (IraError error) when (error.Status == 404)
        {
            ModesKnown = false;
            Raise();
            return "Your Ira has no modes yet. Update it to switch modes.";
        }
        catch (IraError error)
        {
            return error.Message;
        }
    }

    /// <summary>An answer switched the mode ("market mode" typed in the panel): show it at once.</summary>
    public void FollowMode(string? wire)
    {
        if (IraModes.FromWire(wire) is not { } mode || Mode?.Mode == mode) return;
        SetMode(Mode is null ? new ModeState(mode, "voice") : Mode with { Mode = mode, Source = "voice" });
    }

    private void SetMode(ModeState state)
    {
        Mode = state;
        Raise();
    }

    /// <summary>Reads the mode after each connection: it may have changed while this PC was away.</summary>
    private async Task ReadModeAsync()
    {
        if (!ModesKnown || Ask is not { } ask) return;
        try
        {
            var state = await ask.GetModeAsync();
            OnUi(() => SetMode(state));
        }
        catch (IraError error) when (error.Status == 404)
        {
            OnUi(() =>
            {
                ModesKnown = false;
                Raise();
            });
        }
        catch (IraError)
        {
            // Not reachable right now: the next connection reads it again.
        }
    }

    // --- the connection ------------------------------------------------------------------

    public void Stop()
    {
        _running?.Cancel();
        _running = null;
        // The stopped connection's own last words are ignored (see Connect), so say it here.
        Volatile.Write(ref _connection, null);
        State = ConnectionState.Stopped;
        StateDetail = null;
        Awake.SetConnected(false);
        Awake.SetWorking("calls", false);
    }

    /// <summary>
    /// Windows' own events: none of them pauses Ira. Waking, the network coming back and unlocking
    /// nudge the connection; the power source feeds keeping the PC awake.
    /// </summary>
    private void WatchThePc()
    {
        _pc.Resumed += () => Volatile.Read(ref _connection)?.Nudge();
        _pc.NetworkChanged += () => Volatile.Read(ref _connection)?.Nudge();
        _pc.LockChanged += locked =>
        {
            if (!locked) Volatile.Read(ref _connection)?.Nudge();
            OnUi(Raise);
        };
        _pc.PowerChanged += Awake.SetOnBattery;
        try
        {
            _pc.Start();
            _pcEvents = true;
        }
        catch (Exception e) when (e is InvalidOperationException or System.Runtime.InteropServices.ExternalException)
        {
            // Without Windows' events Ira still runs: it reconnects on its own delays, and the
            // lock is asked of Windows each time a tool that needs the screen is called.
            System.Diagnostics.Trace.TraceWarning($"Windows' system events are not available: {e.GetType().Name}");
        }
        Awake.SetOnBattery(_pc.OnBattery);
        Awake.SetChoice(Preferences.KeepAwakeChoice);
    }

    /// <summary>Whether the session is locked: from Windows' events, or asked at once when they are not running.</summary>
    private bool IsLocked() => _pcEvents ? _pc.Locked : new WindowsProbe().Locked() == true;

    private void Connect()
    {
        Stop();
        if (!IsPaired) return;
        var tools = Tools.Create(() => Preferences.Policy(), Log, IsLocked);
        var connection = new DeviceConnection(Server!, _token!, _settings!.Label, Version, tools,
            () => _settings?.AllowedSkills.ToHashSet() ?? [])
        {
            WebsocketPath = _settings.Websocket,
        };
        // Each handler first checks the connection is still this PC's: a stopped one's last
        // words (its "stopped") must not undo the next one's "connected".
        bool Current() => ReferenceEquals(Volatile.Read(ref _connection), connection);
        connection.StateChanged += (state, detail) =>
        {
            if (!Current()) return;
            Awake.SetConnected(state == ConnectionState.Connected);
            OnUi(() =>
            {
                if (!Current()) return;
                State = state;
                StateDetail = detail;
                if (state == ConnectionState.Revoked) Unpair("Ira removed this PC. Pair it again to use it.");
                else Raise();
            });
        };
        connection.CallsChanged += () =>
        {
            if (Current()) Awake.SetWorking("calls", connection.CallsInFlight > 0);
        };
        connection.Welcomed += welcome => OnUi(() =>
        {
            if (!Current()) return;
            AskToAllow(welcome.Skills);
            Connected?.Invoke();
            _ = ReadModeAsync();
        });
        connection.ServerSkillsChanged += skills => OnUi(() => AskToAllow(skills));
        connection.EventReceived += e => OnUi(() => EventReceived?.Invoke(e));
        connection.DropChanged += frame => OnUi(() => DropChanged?.Invoke(frame));
        connection.ModeChanged += state => OnUi(() => SetMode(state));
        connection.ModeSuggested += offer => OnUi(() =>
        {
            // An offer for the mode already on is not shown, as on the Mac.
            if (Mode?.Mode != offer.Mode) ModeSuggested?.Invoke(offer);
        });
        _running = new CancellationTokenSource();
        var running = _running.Token;
        Volatile.Write(ref _connection, connection);
        _ = connection.RunAsync(running);
        // Off the UI thread: finding the network's gateway can take a moment.
        _ = Task.Run(() => WatchRoutineAsync(connection, running));
    }

    /// <summary>
    /// The routine skill: every 30 seconds while it is on for this PC on your Ira and allowed
    /// here, what changed (lock, sleep, wake, network, first activity) goes to your Ira.
    /// </summary>
    private async Task WatchRoutineAsync(DeviceConnection connection, CancellationToken ct)
    {
        if (Preferences.NetworkSalt.Length == 0) OnUi(() => SavePreferences(Preferences.WithSalt()));
        Routine? routine = null;
        using var timer = new PeriodicTimer(Routine.Interval);
        try
        {
            do
            {
                var salt = Preferences.NetworkSalt;
                if (salt.Length == 0) continue;
                routine ??= new Routine(salt, connection.Observe);
                if (connection.EffectiveSkills.Contains("routine")) routine.Tick();
                else routine.Reset();
            }
            while (await timer.WaitForNextTickAsync(ct));
        }
        catch (OperationCanceledException)
        {
        }
    }

    private void AskToAllow(IReadOnlyList<string> serverSkills)
    {
        ServerSkills = serverSkills;
        Raise();
        var missing = serverSkills.Except(_settings?.AllowedSkills ?? []).ToList();
        if (missing.Count > 0) SkillsToAllow?.Invoke(missing);
    }

    private void Raise() => Changed?.Invoke();

    private void OnUi(Action action)
    {
        if (_ui is null || _ui.HasThreadAccess) action();
        else _ui.TryEnqueue(() => action());
    }
}
