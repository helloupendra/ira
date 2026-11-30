using System.Net.WebSockets;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace IraKit;

public enum ConnectionState { Connecting, Connected, Waiting, Revoked, Stopped }

/// <summary>What the server said in its welcome.</summary>
public sealed record Welcome(long DeviceId, string Label, IReadOnlyList<string> Skills, string Assistant, string? WakePhrase);

/// <summary>An event for this PC's person, shown as a notification ("the coding task is done").</summary>
public sealed record DeviceEvent(string Event, string Title, string Text);

/// <summary>
/// This PC's one live connection to its Ira (<c>docs/devices.md</c>): the hello with its tools,
/// then calls answered, pings, skill changes, mode changes and events, reconnecting with a
/// growing delay (1 s up to 60 s) whenever the line drops. A revoked key stops it for good.
/// <list type="bullet">
/// <item>Hearing nothing for 90 seconds (the server answers each ping), it drops the line and
/// reconnects: a connection that died quietly (a sleep, a Wi-Fi change, a proxy that forgot it)
/// does not look alive for long.</item>
/// <item><see cref="Nudge"/> (the PC woke, the network came back, the session was unlocked)
/// skips the wait and tries at once, or asks a live-looking line to answer within 10 seconds.</item>
/// <item>Locking the PC changes nothing here: the connection, and every tool that does not need
/// the screen, carry on.</item>
/// </list>
/// </summary>
public sealed class DeviceConnection(
    ServerAddress server,
    string token,
    string label,
    string version,
    Toolbox toolbox,
    Func<IReadOnlySet<string>> localSkills)
{
    public const string Kind = "windows";
    private const int MaxFrameBytes = 1024 * 1024;

    private IReadOnlySet<string> _serverSkills = new HashSet<string>();
    private readonly SemaphoreSlim _sendLock = new(1, 1);
    /// <summary>Routine observations waiting for the connection; at most 500 wait while offline.</summary>
    private readonly Queue<JsonObject> _observations = new();
    private readonly Lock _outbox = new();
    private readonly SemaphoreSlim _observed = new(0);

    private readonly Lock _gate = new();
    private CancellationTokenSource? _pause; // the wait between tries, while waiting
    private Action? _probe;                  // asks the live line to answer, while connected
    private bool _nudged;                    // a nudge that came between the two: the next wait is skipped
    private DateTime _welcomedAt = DateTime.MinValue;
    private int _calls;

    public event Action<ConnectionState, string?>? StateChanged;
    public event Action<Welcome>? Welcomed;
    public event Action<IReadOnlyList<string>>? ServerSkillsChanged;
    public event Action<DeviceEvent>? EventReceived;

    /// <summary>Something new in the person's Drop from another device, or an item deleted.</summary>
    public event Action<DropFrame>? DropChanged;

    /// <summary>The person's mode changed on another device, the web app or by voice.</summary>
    public event Action<ModeState>? ModeChanged;

    /// <summary>The context offers a mode ("Market khulne wala hai...").</summary>
    public event Action<ModeSuggestion>? ModeSuggested;

    /// <summary>A call started or finished: read <see cref="CallsInFlight"/> for how many run now.</summary>
    public event Action? CallsChanged;

    /// <summary>Skills the server has on and this PC allows: the only ones a call may use.</summary>
    public IReadOnlySet<string> EffectiveSkills => _serverSkills.Intersect(localSkills()).ToHashSet();

    /// <summary>The calls from Ira that are running on this PC now.</summary>
    public int CallsInFlight => Volatile.Read(ref _calls);

    public string WebsocketPath { get; init; } = "/v1/devices/ws";

    // The protocol's timings (docs/devices.md); shorter in tests.
    internal TimeSpan PingEvery { get; init; } = TimeSpan.FromSeconds(30);
    internal TimeSpan SilenceLimit { get; init; } = TimeSpan.FromSeconds(90);
    internal TimeSpan ProbeLimit { get; init; } = TimeSpan.FromSeconds(10);
    internal TimeSpan HelloLimit { get; init; } = TimeSpan.FromSeconds(15);
    internal TimeSpan ConnectLimit { get; init; } = TimeSpan.FromSeconds(30);
    internal TimeSpan FirstDelay { get; init; } = TimeSpan.FromSeconds(1);
    internal TimeSpan MaxDelay { get; init; } = TimeSpan.FromSeconds(60);
    internal TimeSpan StableAfter { get; init; } = TimeSpan.FromMinutes(1);
    internal TimeSpan Jitter { get; init; } = TimeSpan.FromSeconds(1);

    /// <summary>Queues an observation (the routine skill): it goes out as soon as the PC is connected.</summary>
    public void Observe(JsonObject frame)
    {
        lock (_outbox)
        {
            _observations.Enqueue(frame);
            while (_observations.Count > 500) _observations.Dequeue();
        }
        _observed.Release();
    }

    /// <summary>
    /// Something changed under the connection (the PC woke, the network came back, the session
    /// was unlocked). Waiting: try again now, and start the delays small again. Connected: send
    /// a ping and drop the line if nothing comes back within 10 seconds. Safe from any thread.
    /// </summary>
    public void Nudge()
    {
        CancellationTokenSource? pause;
        Action? probe;
        lock (_gate)
        {
            pause = _pause;
            probe = _probe;
            if (pause is null && probe is null) _nudged = true;
        }
        if (pause is not null)
        {
            try
            {
                // Async, so the next try never runs on the thread that nudged (Windows' events).
                _ = pause.CancelAsync();
            }
            catch (ObjectDisposedException)
            {
                // The wait ended meanwhile.
            }
        }
        probe?.Invoke();
    }

    /// <summary>Runs until <paramref name="ct"/> is cancelled or the key is revoked.</summary>
    public async Task RunAsync(CancellationToken ct)
    {
        var delay = FirstDelay;
        while (!ct.IsCancellationRequested)
        {
            StateChanged?.Invoke(ConnectionState.Connecting, null);
            var tried = DateTime.UtcNow;
            string reason;
            try
            {
                reason = await SessionAsync(ct);
            }
            catch (DeviceRevokedError e)
            {
                StateChanged?.Invoke(ConnectionState.Revoked, e.Message);
                return;
            }
            catch (OperationCanceledException) when (ct.IsCancellationRequested)
            {
                break;
            }
            catch (IraError e)
            {
                reason = e.Message;
            }
            catch (Exception e) when (e is WebSocketException or HttpRequestException or IOException or OperationCanceledException)
            {
                reason = $"can't reach {server.Host}";
            }
            catch (Exception e)
            {
                // A frame with a field of an odd type, say. Whatever it was, it must not end the
                // connection for good: Ira for Windows is meant to stay on, locked or not.
                reason = $"something went wrong on this PC ({e.GetType().Name})";
            }

            // A connection that held for a minute was healthy: start the next wait small again.
            if (_welcomedAt > tried && DateTime.UtcNow - _welcomedAt > StableAfter) delay = FirstDelay;
            var nudged = false;
            var stopping = false;
            using (var pause = CancellationTokenSource.CreateLinkedTokenSource(ct))
            {
                // One step under the lock: a nudge before it is the flag, one after it cancels
                // this wait, and none falls between the two.
                lock (_gate)
                {
                    nudged = _nudged;
                    _nudged = false;
                    _pause = pause;
                }
                var wait = nudged ? TimeSpan.Zero : delay + TimeSpan.FromMilliseconds(Random.Shared.NextDouble() * Jitter.TotalMilliseconds);
                StateChanged?.Invoke(ConnectionState.Waiting, $"{reason}; trying again in {wait.TotalSeconds:0} s");
                try
                {
                    if (wait > TimeSpan.Zero) await Task.Delay(wait, pause.Token);
                }
                catch (OperationCanceledException) when (!ct.IsCancellationRequested)
                {
                    nudged = true;
                }
                catch (OperationCanceledException)
                {
                    stopping = true;
                }
                finally
                {
                    lock (_gate) _pause = null;
                }
            }
            if (stopping) break;
            delay = nudged ? FirstDelay : TimeSpan.FromTicks(Math.Min(delay.Ticks * 2, MaxDelay.Ticks));
        }
        StateChanged?.Invoke(ConnectionState.Stopped, null);
    }

    /// <summary>One connection, from hello to close. Returns why it ended.</summary>
    private async Task<string> SessionAsync(CancellationToken ct)
    {
        using var socket = new ClientWebSocket();
        socket.Options.SetRequestHeader("Authorization", $"Bearer {token}");
        socket.Options.SetRequestHeader("User-Agent", $"ira-windows/{version}");
        socket.Options.KeepAliveInterval = TimeSpan.Zero; // Ira's own ping, below
        socket.Options.CollectHttpResponseDetails = true;
        using (var connectLimit = CancellationTokenSource.CreateLinkedTokenSource(ct))
        {
            // Windows gives up on a dead address by itself, but a handshake that never ends would not.
            connectLimit.CancelAfter(ConnectLimit);
            try
            {
                await socket.ConnectAsync(server.WebSocket(WebsocketPath), connectLimit.Token);
            }
            catch (WebSocketException) when (socket.HttpStatusCode is System.Net.HttpStatusCode.Unauthorized or System.Net.HttpStatusCode.Forbidden)
            {
                // Removed while it was offline: no use trying again and again.
                throw new DeviceRevokedError("This PC was removed from your Ira. Pair it again to use it.");
            }
            catch (OperationCanceledException) when (!ct.IsCancellationRequested)
            {
                return $"{server.Host} did not answer in time";
            }
        }

        await SendAsync(socket, new JsonObject
        {
            ["type"] = "hello",
            ["kind"] = Kind,
            ["label"] = label,
            ["version"] = version,
            ["tools"] = toolbox.HelloTools(),
        }, ct);

        JsonNode? first;
        using (var helloLimit = CancellationTokenSource.CreateLinkedTokenSource(ct))
        {
            helloLimit.CancelAfter(HelloLimit);
            try
            {
                first = await ReceiveAsync(socket, helloLimit.Token);
            }
            catch (Exception e) when (e is OperationCanceledException or WebSocketException && helloLimit.IsCancellationRequested && !ct.IsCancellationRequested)
            {
                return "your Ira did not answer the hello in time";
            }
        }
        if (first is null) return CloseReason(socket);
        if (Type(first) == "error") throw new IraError($"Your Ira refused this PC: {first["error"]}");
        if (Type(first) != "welcome") return "your Ira did not welcome this PC";

        var welcome = new Welcome(
            first["deviceId"]?.GetValue<long>() ?? 0,
            first["label"]?.GetValue<string>() ?? label,
            Strings(first["skills"]),
            first["assistant"]?.GetValue<string>() ?? "Ira",
            first["wakePhrase"]?.GetValue<string>());
        _serverSkills = welcome.Skills.ToHashSet();
        _welcomedAt = DateTime.UtcNow;

        using var session = CancellationTokenSource.CreateLinkedTokenSource(ct);
        // Cancelled when the line has been quiet too long; every frame heard starts it again.
        using var quiet = CancellationTokenSource.CreateLinkedTokenSource(session.Token);
        quiet.CancelAfter(SilenceLimit);
        lock (_gate)
        {
            // Ready for a nudge before anyone hears the PC is connected. One that came during
            // the handshake is spent: this line is newer than whatever changed.
            _probe = () => Probe(socket, quiet, session.Token);
            _nudged = false;
        }
        var pinger = Task.CompletedTask;
        var observer = Task.CompletedTask;
        var calls = new List<Task>();
        try
        {
            StateChanged?.Invoke(ConnectionState.Connected, null);
            Welcomed?.Invoke(welcome);
            pinger = PingAsync(socket, session.Token);
            observer = SendObservationsAsync(socket, session.Token);
            while (true)
            {
                JsonNode? frame;
                try
                {
                    frame = await ReceiveAsync(socket, quiet.Token);
                }
                catch (Exception e) when (e is OperationCanceledException or WebSocketException or IOException
                    && quiet.IsCancellationRequested && !ct.IsCancellationRequested)
                {
                    return "the connection went quiet";
                }
                if (frame is null) return CloseReason(socket);
                quiet.CancelAfter(SilenceLimit);
                switch (Type(frame))
                {
                    case "call":
                        calls.RemoveAll(t => t.IsCompleted);
                        calls.Add(AnswerAsync(socket, frame, session.Token));
                        break;
                    case "ping":
                        await SendAsync(socket, new JsonObject { ["type"] = "pong" }, session.Token);
                        break;
                    case "skills":
                        _serverSkills = Strings(frame["skills"]).ToHashSet();
                        ServerSkillsChanged?.Invoke(_serverSkills.ToList());
                        break;
                    case "event":
                        EventReceived?.Invoke(new DeviceEvent(
                            frame["event"]?.GetValue<string>() ?? "",
                            frame["title"]?.GetValue<string>() ?? "",
                            frame["text"]?.GetValue<string>() ?? ""));
                        break;
                    case "drop":
                        if (DropFrame.From(frame) is { } drop) DropChanged?.Invoke(drop);
                        break;
                    case "mode":
                        if (ModeState.From(frame) is { } mode) ModeChanged?.Invoke(mode);
                        break;
                    case "mode_suggestion":
                        if (ModeSuggestion.From(frame) is { } offer) ModeSuggested?.Invoke(offer);
                        break;
                    // "pong", "error" (a refused event, say) and frames from newer servers: nothing to do.
                }
            }
        }
        finally
        {
            lock (_gate) _probe = null;
            await session.CancelAsync();
            try
            {
                await Task.WhenAll(calls.Append(pinger).Append(observer));
            }
            catch (Exception)
            {
                // What the helpers threw as the line closed (a send on a dead socket, the
                // session's cancellation) is part of why it closed, not news.
            }
        }
    }

    /// <summary>A ping now, and the line must answer within <see cref="ProbeLimit"/>.</summary>
    private void Probe(ClientWebSocket socket, CancellationTokenSource quiet, CancellationToken ct)
    {
        try
        {
            quiet.CancelAfter(ProbeLimit);
        }
        catch (ObjectDisposedException)
        {
            return; // the session just ended
        }
        Forget(SendAsync(socket, new JsonObject { ["type"] = "ping" }, ct));
    }

    private async Task AnswerAsync(ClientWebSocket socket, JsonNode frame, CancellationToken ct)
    {
        Interlocked.Increment(ref _calls);
        CallsChanged?.Invoke();
        try
        {
            var id = frame["id"]?.GetValue<string>() ?? "";
            var tool = frame["tool"]?.GetValue<string>() ?? "";
            var args = frame["args"] as JsonObject ?? [];
            var (ok, content, error) = await toolbox.CallAsync(tool, args, EffectiveSkills, ct);
            var reply = new JsonObject { ["type"] = "result", ["id"] = id, ["ok"] = ok };
            if (ok) reply["content"] = content;
            else reply["error"] = error;
            await SendAsync(socket, reply, ct);
        }
        finally
        {
            Interlocked.Decrement(ref _calls);
            CallsChanged?.Invoke();
        }
    }

    /// <summary>Sends what the routine noticed, oldest first; one that fails to go waits for the next connection.</summary>
    private async Task SendObservationsAsync(ClientWebSocket socket, CancellationToken ct)
    {
        while (true)
        {
            JsonObject? next;
            lock (_outbox) _observations.TryPeek(out next);
            if (next is null)
            {
                await _observed.WaitAsync(ct);
                continue;
            }
            await SendAsync(socket, next, ct);
            lock (_outbox)
            {
                if (_observations.TryPeek(out var sent) && ReferenceEquals(sent, next)) _observations.Dequeue();
            }
        }
    }

    private async Task PingAsync(ClientWebSocket socket, CancellationToken ct)
    {
        using var timer = new PeriodicTimer(PingEvery);
        while (await timer.WaitForNextTickAsync(ct))
            await SendAsync(socket, new JsonObject { ["type"] = "ping" }, ct);
    }

    private async Task SendAsync(ClientWebSocket socket, JsonObject frame, CancellationToken ct)
    {
        var bytes = Encoding.UTF8.GetBytes(frame.ToJsonString());
        if (bytes.Length > MaxFrameBytes)
        {
            // Too big for the server: say so instead, so the model hears why.
            bytes = Encoding.UTF8.GetBytes(new JsonObject
            {
                ["type"] = "result",
                ["id"] = frame["id"]?.GetValue<string>(),
                ["ok"] = false,
                ["error"] = "the answer was larger than 1 MB",
            }.ToJsonString());
        }
        await _sendLock.WaitAsync(ct);
        try
        {
            await socket.SendAsync(bytes, WebSocketMessageType.Text, endOfMessage: true, ct);
        }
        finally
        {
            _sendLock.Release();
        }
    }

    /// <summary>The next frame, or null when the server closed the connection.</summary>
    private static async Task<JsonNode?> ReceiveAsync(ClientWebSocket socket, CancellationToken ct)
    {
        var buffer = new byte[16 * 1024];
        using var message = new MemoryStream();
        while (true)
        {
            var part = await socket.ReceiveAsync(buffer, ct);
            if (part.MessageType == WebSocketMessageType.Close) return null;
            if (message.Length + part.Count > MaxFrameBytes) throw new IraError("your Ira sent a frame larger than 1 MB");
            message.Write(buffer, 0, part.Count);
            if (part.EndOfMessage) break;
        }
        return JsonNode.Parse(message.ToArray());
    }

    private static string CloseReason(ClientWebSocket socket) => (int?)socket.CloseStatus switch
    {
        4401 or 4403 => throw new DeviceRevokedError("This PC was removed from your Ira. Pair it again to use it."),
        4400 => throw new IraError($"Your Ira refused this PC's hello: {socket.CloseStatusDescription}"),
        4000 => "another copy of Ira on this PC took over the connection",
        4408 => "the connection went quiet",
        1001 => "your Ira is restarting",
        _ => "the connection closed",
    };

    /// <summary>Lets a send go without waiting for it; what it throws is seen, so it never surfaces later.</summary>
    private static void Forget(Task task) =>
        task.ContinueWith(t => _ = t.Exception, CancellationToken.None, TaskContinuationOptions.OnlyOnFaulted, TaskScheduler.Default);

    private static string? Type(JsonNode frame) => frame["type"]?.GetValue<string>();

    private static List<string> Strings(JsonNode? node) =>
        node is JsonArray array ? array.Select(n => n?.GetValue<string>()).OfType<string>().ToList() : [];
}
