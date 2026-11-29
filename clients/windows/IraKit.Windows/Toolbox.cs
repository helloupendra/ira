using System.Text.Json.Nodes;

namespace IraKit;

/// <summary>A tool failed in a way the model should hear, in plain words ("there is no file at that path").</summary>
public sealed class ToolFailure(string message) : Exception(message);

/// <summary>
/// One thing this PC can do for its person. The <see cref="Tier"/> is the PC's own word on how
/// careful Ira must be (0 reads, 1 small and undoable, 2 needs a yes, 3 needs the PIN); the
/// server takes it from the hello, never from the model.
/// </summary>
public sealed record DeviceTool(
    string Name,
    string Description,
    string Skill,
    int Tier,
    JsonObject Parameters,
    Func<JsonObject, CancellationToken, Task<JsonNode>> Run)
{
    /// <summary>
    /// It works only on the screen the person sees (a window, the clipboard, keys and clicks):
    /// while the PC is locked it is refused in words, never left to hang or fail oddly.
    /// </summary>
    public bool NeedsDesktop { get; init; }
}

/// <summary>The tools this PC offers, and the one place a call is checked before it runs.</summary>
public sealed class Toolbox
{
    /// <summary>Under the server's 25 seconds, so a slow tool fails here and says so.</summary>
    public static readonly TimeSpan CallLimit = TimeSpan.FromSeconds(20);

    private readonly Dictionary<string, DeviceTool> _tools;

    public Toolbox(IEnumerable<DeviceTool> tools) =>
        _tools = tools.ToDictionary(t => t.Name, StringComparer.Ordinal);

    public IReadOnlyCollection<DeviceTool> Tools => _tools.Values;

    /// <summary>Where each call that reached a tool is noted, for "What I read".</summary>
    public ReadLog? Log { get; set; }

    /// <summary>Whether the PC is locked now; null: never (tests, and before Windows says).</summary>
    public Func<bool>? Locked { get; set; }

    /// <summary>The tools as the hello lists them.</summary>
    public JsonArray HelloTools() => new(_tools.Values.Select(t => (JsonNode)new JsonObject
    {
        ["name"] = t.Name,
        ["description"] = t.Description,
        ["parameters"] = t.Parameters.DeepClone(),
        ["skill"] = t.Skill,
        ["tier"] = t.Tier,
    }).ToArray());

    /// <summary>
    /// Runs a call only if its skill is on both on the server and on this PC, and, for a tool
    /// that needs the screen, only while the PC is unlocked. The reply is the tool's content, or
    /// a sentence saying why it did not run.
    /// </summary>
    public async Task<(bool Ok, JsonNode? Content, string? Error)> CallAsync(
        string name, JsonObject args, IReadOnlySet<string> allowedSkills, CancellationToken ct)
    {
        if (!_tools.TryGetValue(name, out var tool)) return (false, null, $"this PC has no tool called {name}");
        if (!allowedSkills.Contains(tool.Skill))
            return (false, null, $"the {tool.Skill} skill is off on this PC; switch it on in Ira's settings on the PC");
        if (tool.NeedsDesktop && Locked?.Invoke() == true) return (false, null, LockedNote(tool));

        using var limit = CancellationTokenSource.CreateLinkedTokenSource(ct);
        limit.CancelAfter(CallLimit);
        var started = DateTimeOffset.Now;
        try
        {
            var content = await tool.Run(args, limit.Token);
            Note(started, name, args, content, ok: true);
            return (true, content, null);
        }
        catch (ToolFailure failure)
        {
            Note(started, name, args, null, ok: false);
            return (false, null, failure.Message);
        }
        catch (OperationCanceledException) when (!ct.IsCancellationRequested)
        {
            Note(started, name, args, null, ok: false);
            return (false, null, $"{name} took longer than {CallLimit.TotalSeconds:0} seconds and was stopped");
        }
        catch (Exception e) when (e is not OperationCanceledException)
        {
            Note(started, name, args, null, ok: false);
            // Never the exception's text: it can hold a path or data the model should not see.
            return (false, null, $"{name} failed on this PC ({e.GetType().Name})");
        }
    }

    /// <summary>What the model hears for a tool that needs the screen while the PC is locked.</summary>
    internal static string LockedNote(DeviceTool tool) =>
        $"this PC is locked, and {tool.Name} works only on its unlocked screen: it works again once the person unlocks "
        + "the PC (finding and reading files works while it is locked)";

    private void Note(DateTimeOffset at, string name, JsonObject args, JsonNode? content, bool ok) =>
        Log?.Add(new ReadEntry(at, name, ReadLog.Target(name, args, content), ok));
}
