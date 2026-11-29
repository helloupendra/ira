using System.Text.Json.Nodes;
using IraKit;

namespace IraKit.Windows.Tests;

/// <summary>While the PC is locked, what needs its screen says so; the rest goes on working.</summary>
public class LockedToolsTests
{
    private static readonly HashSet<string> All = ["files", "screen"];

    private static Toolbox Box(bool[] ran, Func<bool> locked) => new([
        new DeviceTool("files_find", "Find files.", "files", 0, new JsonObject { ["type"] = "object" }, (_, _) =>
        {
            ran[0] = true;
            return Task.FromResult<JsonNode>(new JsonObject { ["summary"] = "Found 2 files." });
        }),
        new DeviceTool("screen_read", "Read the front window.", "screen", 0, new JsonObject { ["type"] = "object" }, (_, _) =>
        {
            ran[1] = true;
            return Task.FromResult<JsonNode>(new JsonObject { ["summary"] = "read" });
        }) { NeedsDesktop = true },
    ])
    {
        Locked = locked,
    };

    [Fact]
    public async Task A_tool_that_needs_the_screen_says_the_PC_is_locked_and_never_runs()
    {
        var ran = new bool[2];
        var locked = true;
        var box = Box(ran, () => locked);

        var refused = await box.CallAsync("screen_read", [], All, CancellationToken.None);
        Assert.False(refused.Ok);
        Assert.Contains("this PC is locked", refused.Error);
        Assert.Contains("unlocks", refused.Error);
        Assert.False(ran[1]);

        var files = await box.CallAsync("files_find", [], All, CancellationToken.None);
        Assert.True(files.Ok);
        Assert.True(ran[0]);

        locked = false;
        Assert.True((await box.CallAsync("screen_read", [], All, CancellationToken.None)).Ok);
        Assert.True(ran[1]);
    }

    [Fact]
    public async Task A_skill_that_is_off_is_said_first_whether_or_not_the_PC_is_locked()
    {
        var box = Box(new bool[2], () => true);
        var off = await box.CallAsync("screen_read", [], new HashSet<string> { "files" }, CancellationToken.None);
        Assert.Contains("screen skill is off", off.Error);
    }

    [Fact]
    public async Task Without_word_from_Windows_nothing_is_refused()
    {
        var ran = new bool[2];
        var box = new Toolbox(Box(ran, () => true).Tools);
        Assert.True((await box.CallAsync("screen_read", [], All, CancellationToken.None)).Ok);
    }
}
