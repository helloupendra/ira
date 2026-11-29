using System.Text.Json.Nodes;
using IraKit;

namespace IraKit.Windows.Tests;

/// <summary>
/// The device connection against a fake server: what keeps Ira for Windows on while the PC is
/// locked, sleeps, wakes or changes networks. Short timings stand in for the protocol's.
/// </summary>
public class DeviceConnectionTests
{
    private static readonly HashSet<string> Files = ["files"];

    private static Toolbox Box(Func<JsonObject, CancellationToken, Task<JsonNode>>? run = null) => new([
        new DeviceTool("files_find", "Find files.", "files", 0, new JsonObject { ["type"] = "object" },
            run ?? ((_, _) => Task.FromResult<JsonNode>(new JsonObject { ["summary"] = "Found 2 files." }))),
    ]);

    private static (DeviceConnection Connection, StateLog States) Connect(FakeIra ira, Toolbox? box = null,
        double silence = 3600, double probe = 10, double hello = 15, double firstDelay = 0.05, double ping = 3600)
    {
        var connection = new DeviceConnection(ira.Address, "irad_test", "Test PC", "0.0-test", box ?? Box(), () => Files)
        {
            SilenceLimit = TimeSpan.FromSeconds(silence),
            ProbeLimit = TimeSpan.FromSeconds(probe),
            HelloLimit = TimeSpan.FromSeconds(hello),
            FirstDelay = TimeSpan.FromSeconds(firstDelay),
            PingEvery = TimeSpan.FromSeconds(ping),
            Jitter = TimeSpan.Zero,
        };
        var states = new StateLog();
        connection.StateChanged += states.Add;
        return (connection, states);
    }

    private static async Task Stop(CancellationTokenSource stop, Task running)
    {
        await stop.CancelAsync();
        await running.WaitAsync(TimeSpan.FromSeconds(10));
    }

    private static async Task Eventually(Func<bool> condition, double seconds = 10)
    {
        var until = DateTime.UtcNow.AddSeconds(seconds);
        while (!condition())
        {
            if (DateTime.UtcNow > until) Assert.Fail("it did not happen in time");
            await Task.Delay(20);
        }
    }

    [Fact]
    public async Task The_hello_carries_the_key_and_the_tools()
    {
        await using var ira = new FakeIra();
        var (connection, states) = Connect(ira);
        using var stop = new CancellationTokenSource();
        var running = connection.RunAsync(stop.Token);

        var line = await ira.NextAsync();
        Assert.Equal("Bearer irad_test", line.Authorization);
        Assert.Equal("hello", line.Hello!["type"]!.GetValue<string>());
        Assert.Equal("windows", line.Hello["kind"]!.GetValue<string>());
        Assert.Equal("files_find", line.Hello["tools"]![0]!["name"]!.GetValue<string>());
        var connected = states.WaitAsync(ConnectionState.Connected);
        await line.WelcomeAsync("files");
        await connected;
        await Stop(stop, running);
        Assert.Equal(ConnectionState.Stopped, states.Seen[^1].State);
    }

    [Fact]
    public async Task A_line_that_goes_quiet_is_dropped_and_tried_again()
    {
        await using var ira = new FakeIra();
        var (connection, states) = Connect(ira, silence: 0.5);
        using var stop = new CancellationTokenSource();
        var running = connection.RunAsync(stop.Token);

        var first = await ira.NextAsync();
        await first.WelcomeAsync("files");
        // The server says nothing more, as after a sleep or a Wi-Fi change that left the line dead.
        var second = await ira.NextAsync();
        Assert.NotNull(second.Hello);
        Assert.Contains(states.Seen, s => s.State == ConnectionState.Waiting && s.Detail!.Contains("went quiet"));
        await Stop(stop, running);
    }

    [Fact]
    public async Task Heard_frames_keep_a_quiet_limit_from_dropping_the_line()
    {
        await using var ira = new FakeIra();
        var (connection, _) = Connect(ira, silence: 0.6);
        using var stop = new CancellationTokenSource();
        var running = connection.RunAsync(stop.Token);

        var line = await ira.NextAsync();
        await line.WelcomeAsync("files");
        for (var i = 0; i < 6; i++)
        {
            await Task.Delay(250);
            await line.SendAsync(new JsonObject { ["type"] = "ping" });
            Assert.Equal("pong", (await line.ReceiveAsync())!["type"]!.GetValue<string>());
        }
        Assert.Equal(1, ira.Connections);
        await Stop(stop, running);
    }

    [Fact]
    public async Task A_nudge_while_waiting_tries_again_at_once()
    {
        await using var ira = new FakeIra();
        // An hour between tries: only the nudge can bring the second connection in time.
        var (connection, states) = Connect(ira, firstDelay: 3600);
        using var stop = new CancellationTokenSource();
        var running = connection.RunAsync(stop.Token);

        var first = await ira.NextAsync();
        var waiting = states.WaitAsync(ConnectionState.Waiting);
        await first.CloseAsync(1001); // the server restarting
        await waiting;
        connection.Nudge(); // the PC woke up, or the network came back
        Assert.NotNull((await ira.NextAsync(5)).Hello);
        await Stop(stop, running);
    }

    [Fact]
    public async Task A_nudge_while_connecting_skips_the_next_wait()
    {
        await using var ira = new FakeIra();
        var (connection, _) = Connect(ira, firstDelay: 3600);
        using var stop = new CancellationTokenSource();
        var running = connection.RunAsync(stop.Token);

        var first = await ira.NextAsync();
        connection.Nudge(); // before the welcome: not waiting yet, not connected yet
        await first.CloseAsync();
        Assert.NotNull((await ira.NextAsync(5)).Hello);
        await Stop(stop, running);
    }

    [Fact]
    public async Task A_nudge_while_connected_asks_the_line_to_answer()
    {
        await using var ira = new FakeIra();
        var (connection, _) = Connect(ira, probe: 0.4);
        using var stop = new CancellationTokenSource();
        var running = connection.RunAsync(stop.Token);

        var line = await ira.NextAsync();
        var welcomed = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        connection.Welcomed += _ => welcomed.TrySetResult();
        await line.WelcomeAsync("files");
        await welcomed.Task.WaitAsync(TimeSpan.FromSeconds(10));

        // A line that answers stays.
        connection.Nudge();
        Assert.Equal("ping", (await line.ReceiveAsync())!["type"]!.GetValue<string>());
        await line.SendAsync(new JsonObject { ["type"] = "pong" });
        Assert.False(await ira.AnotherWithinAsync(1));

        // A line that does not is dropped within the probe's limit, and Ira connects again.
        connection.Nudge();
        Assert.Equal("ping", (await line.ReceiveAsync())!["type"]!.GetValue<string>());
        Assert.True(await ira.AnotherWithinAsync(5));
        await Stop(stop, running);
    }

    [Fact]
    public async Task A_slow_welcome_is_tried_again_and_never_ends_the_connection()
    {
        await using var ira = new FakeIra();
        var (connection, states) = Connect(ira, hello: 0.3);
        using var stop = new CancellationTokenSource();
        var running = connection.RunAsync(stop.Token);

        await ira.NextAsync(); // never welcomed
        var second = await ira.NextAsync();
        var connected = states.WaitAsync(ConnectionState.Connected);
        await second.WelcomeAsync("files");
        await connected;
        Assert.False(running.IsCompleted);
        Assert.Contains(states.Seen, s => s.State == ConnectionState.Waiting && s.Detail!.Contains("did not answer the hello"));
        await Stop(stop, running);
    }

    [Fact]
    public async Task An_odd_frame_drops_the_line_but_never_the_connection()
    {
        await using var ira = new FakeIra();
        var (connection, _) = Connect(ira);
        using var stop = new CancellationTokenSource();
        var running = connection.RunAsync(stop.Token);

        var first = await ira.NextAsync();
        await first.WelcomeAsync("files");
        await first.SendAsync(new JsonObject { ["type"] = 42 }); // a type that is not a word
        Assert.NotNull((await ira.NextAsync()).Hello);
        Assert.False(running.IsCompleted);
        await Stop(stop, running);
    }

    [Fact]
    public async Task A_revoked_key_stops_for_good()
    {
        await using var ira = new FakeIra { Status = 401 };
        var (connection, states) = Connect(ira);
        await connection.RunAsync(CancellationToken.None).WaitAsync(TimeSpan.FromSeconds(10));
        Assert.Equal(ConnectionState.Revoked, states.Seen[^1].State);
        Assert.Equal(1, ira.Connections);
    }

    [Fact]
    public async Task Calls_in_flight_are_counted_for_keeping_the_PC_awake()
    {
        await using var ira = new FakeIra();
        var release = new TaskCompletionSource();
        var started = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var (connection, _) = Connect(ira, Box(async (_, ct) =>
        {
            started.TrySetResult();
            await release.Task.WaitAsync(ct);
            return new JsonObject { ["summary"] = "Found 2 files." };
        }));
        var changes = 0;
        connection.CallsChanged += () => Interlocked.Increment(ref changes);
        using var stop = new CancellationTokenSource();
        var running = connection.RunAsync(stop.Token);

        var line = await ira.NextAsync();
        await line.WelcomeAsync("files");
        Assert.Equal(0, connection.CallsInFlight);
        await line.SendAsync(new JsonObject { ["type"] = "call", ["id"] = "c1", ["tool"] = "files_find", ["args"] = new JsonObject() });
        await started.Task.WaitAsync(TimeSpan.FromSeconds(10));
        Assert.Equal(1, connection.CallsInFlight);
        release.SetResult();
        var result = await line.ReceiveAsync();
        Assert.Equal("result", result!["type"]!.GetValue<string>());
        Assert.True(result["ok"]!.GetValue<bool>());
        // The count drops just after the answer leaves.
        await Eventually(() => connection.CallsInFlight == 0 && Volatile.Read(ref changes) == 2);
        await Stop(stop, running);
    }

    [Fact]
    public async Task Mode_changes_and_offers_reach_the_app()
    {
        await using var ira = new FakeIra();
        var (connection, _) = Connect(ira);
        var mode = new TaskCompletionSource<ModeState>(TaskCreationOptions.RunContinuationsAsynchronously);
        var offer = new TaskCompletionSource<ModeSuggestion>(TaskCreationOptions.RunContinuationsAsynchronously);
        connection.ModeChanged += m => mode.TrySetResult(m);
        connection.ModeSuggested += s => offer.TrySetResult(s);
        using var stop = new CancellationTokenSource();
        var running = connection.RunAsync(stop.Token);

        var line = await ira.NextAsync();
        await line.WelcomeAsync("files");
        await line.SendAsync(new JsonObject
        {
            ["type"] = "mode", ["mode"] = "market", ["source"] = "voice", ["since"] = 1_793_440_000.5, ["until"] = null,
        });
        await line.SendAsync(new JsonObject
        {
            ["type"] = "mode_suggestion", ["mode"] = "market", ["text"] = "Market khulne wala hai. Market mode on karun?", ["daily"] = true,
        });

        var changed = await mode.Task.WaitAsync(TimeSpan.FromSeconds(10));
        Assert.Equal(IraMode.Market, changed.Mode);
        Assert.Equal("voice", changed.Source);
        Assert.Equal(1_793_440_000.5, changed.Since);
        Assert.Null(changed.Until);
        var offered = await offer.Task.WaitAsync(TimeSpan.FromSeconds(10));
        Assert.Equal(new ModeSuggestion(IraMode.Market, "Market khulne wala hai. Market mode on karun?", true), offered);
        await Stop(stop, running);
    }
}
