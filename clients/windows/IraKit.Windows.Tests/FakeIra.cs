using System.Net;
using System.Net.Sockets;
using System.Net.WebSockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using System.Threading.Channels;
using IraKit;

namespace IraKit.Windows.Tests;

/// <summary>
/// A stand-in for the server's device WebSocket, on a loopback port: it answers the upgrade
/// by hand and hands each connection, with its hello read, to the test. No HTTP.sys, so no
/// URL reservation and no administrator; it runs wherever the tests run.
/// </summary>
internal sealed class FakeIra : IAsyncDisposable
{
    private readonly TcpListener _listener = new(IPAddress.Loopback, 0);
    private readonly Channel<FakeLine> _lines = Channel.CreateUnbounded<FakeLine>();
    private readonly CancellationTokenSource _stop = new();
    private readonly List<IDisposable> _open = [];
    private readonly Task _accepting;
    private int _connections;

    public FakeIra()
    {
        _listener.Start();
        Address = ServerAddress.Parse($"http://127.0.0.1:{((IPEndPoint)_listener.LocalEndpoint).Port}");
        _accepting = AcceptAsync();
    }

    public ServerAddress Address { get; }

    /// <summary>The handshake's answer: 101 to accept, 401 or 403 for a key Ira no longer knows.</summary>
    public int Status { get; set; } = 101;

    /// <summary>How many times the PC knocked, accepted or not.</summary>
    public int Connections => Volatile.Read(ref _connections);

    /// <summary>The next accepted connection, its hello already read.</summary>
    public async Task<FakeLine> NextAsync(double seconds = 10)
    {
        // A read given up on is cancelled, never left waiting: it would take the next connection.
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(_stop.Token);
        limit.CancelAfter(TimeSpan.FromSeconds(seconds));
        try
        {
            return await _lines.Reader.ReadAsync(limit.Token);
        }
        catch (OperationCanceledException) when (!_stop.IsCancellationRequested)
        {
            throw new TimeoutException($"no connection within {seconds} s");
        }
    }

    /// <summary>Whether a connection arrives within the time (for "it did not reconnect").</summary>
    public async Task<bool> AnotherWithinAsync(double seconds)
    {
        try
        {
            await NextAsync(seconds);
            return true;
        }
        catch (TimeoutException)
        {
            return false;
        }
    }

    private async Task AcceptAsync()
    {
        while (!_stop.IsCancellationRequested)
        {
            TcpClient client;
            try
            {
                client = await _listener.AcceptTcpClientAsync(_stop.Token);
            }
            catch (Exception)
            {
                return;
            }
            lock (_open) _open.Add(client);
            _ = Task.Run(() => HandleAsync(client));
        }
    }

    private async Task HandleAsync(TcpClient client)
    {
        try
        {
            var stream = client.GetStream();
            var request = await ReadHeadAsync(stream);
            Interlocked.Increment(ref _connections);
            if (Status != 101)
            {
                await Write(stream, $"HTTP/1.1 {Status} Refused\r\nContent-Length: 0\r\nConnection: close\r\n\r\n");
                client.Dispose();
                return;
            }
            var key = Header(request, "Sec-WebSocket-Key");
            var accept = Convert.ToBase64String(SHA1.HashData(Encoding.ASCII.GetBytes(key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11")));
            await Write(stream, "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                + $"Sec-WebSocket-Accept: {accept}\r\n\r\n");
            var socket = WebSocket.CreateFromStream(stream, new WebSocketCreationOptions { IsServer = true, KeepAliveInterval = TimeSpan.Zero });
            var line = new FakeLine(socket, Header(request, "Authorization"));
            line.Hello = await line.ReceiveAsync();
            await _lines.Writer.WriteAsync(line);
        }
        catch (Exception) when (_stop.IsCancellationRequested)
        {
        }
        catch (IOException)
        {
            // The PC gave up on this connection before it was handed over.
        }
    }

    private static async Task<string> ReadHeadAsync(NetworkStream stream)
    {
        var head = new StringBuilder();
        var one = new byte[1];
        while (!head.ToString().EndsWith("\r\n\r\n", StringComparison.Ordinal))
        {
            if (await stream.ReadAsync(one) == 0) throw new IOException("closed during the handshake");
            head.Append((char)one[0]);
        }
        return head.ToString();
    }

    private static string Header(string head, string name) =>
        head.Split("\r\n").Select(l => l.Split(':', 2)).Where(p => p.Length == 2 && p[0].Trim().Equals(name, StringComparison.OrdinalIgnoreCase))
            .Select(p => p[1].Trim()).FirstOrDefault() ?? "";

    private static Task Write(NetworkStream stream, string text) => stream.WriteAsync(Encoding.ASCII.GetBytes(text)).AsTask();

    public async ValueTask DisposeAsync()
    {
        await _stop.CancelAsync();
        _listener.Stop();
        lock (_open)
        {
            foreach (var open in _open) open.Dispose();
        }
        try
        {
            await _accepting;
        }
        catch (Exception)
        {
        }
        _stop.Dispose();
    }
}

/// <summary>One connection as the server sees it.</summary>
internal sealed class FakeLine(WebSocket socket, string authorization)
{
    public JsonObject? Hello { get; set; }

    /// <summary>The Authorization header the PC sent.</summary>
    public string Authorization => authorization;

    public Task WelcomeAsync(params string[] skills) => SendAsync(new JsonObject
    {
        ["type"] = "welcome",
        ["deviceId"] = 7,
        ["label"] = "Test PC",
        ["skills"] = new JsonArray(skills.Select(s => (JsonNode)s).ToArray()),
        ["assistant"] = "Ira",
    });

    public Task SendAsync(JsonObject frame) =>
        socket.SendAsync(Encoding.UTF8.GetBytes(frame.ToJsonString()), WebSocketMessageType.Text, true, CancellationToken.None);

    /// <summary>The next frame; null when the PC closed the line or it broke.</summary>
    public async Task<JsonObject?> ReceiveAsync(double seconds = 10)
    {
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(seconds));
        var buffer = new byte[64 * 1024];
        using var message = new MemoryStream();
        try
        {
            while (true)
            {
                var part = await socket.ReceiveAsync(buffer, limit.Token);
                if (part.MessageType == WebSocketMessageType.Close) return null;
                message.Write(buffer, 0, part.Count);
                if (part.EndOfMessage) break;
            }
        }
        catch (Exception e) when (e is WebSocketException or IOException)
        {
            return null;
        }
        return JsonNode.Parse(message.ToArray()) as JsonObject;
    }

    public Task CloseAsync(int code = 1000) =>
        socket.CloseOutputAsync((WebSocketCloseStatus)code, "bye", CancellationToken.None);
}

/// <summary>Each state the connection passed through, and a way to wait for one.</summary>
internal sealed class StateLog
{
    private readonly Lock _lock = new();
    private readonly List<(ConnectionState State, string? Detail)> _seen = [];
    private readonly List<(Func<ConnectionState, string?, bool> Match, TaskCompletionSource Done)> _waits = [];

    public void Add(ConnectionState state, string? detail)
    {
        lock (_lock)
        {
            _seen.Add((state, detail));
            foreach (var wait in _waits.Where(w => w.Match(state, detail)).ToList())
            {
                wait.Done.TrySetResult();
                _waits.Remove(wait);
            }
        }
    }

    public IReadOnlyList<(ConnectionState State, string? Detail)> Seen
    {
        get
        {
            lock (_lock) return _seen.ToList();
        }
    }

    /// <summary>Waits for the next state that matches, from now on.</summary>
    public Task WaitAsync(Func<ConnectionState, string?, bool> match, double seconds = 10)
    {
        var done = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        lock (_lock) _waits.Add((match, done));
        return done.Task.WaitAsync(TimeSpan.FromSeconds(seconds));
    }

    public Task WaitAsync(ConnectionState state, double seconds = 10) => WaitAsync((s, _) => s == state, seconds);
}
