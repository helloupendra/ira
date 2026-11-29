using IraKit;

namespace IraKit.Windows.Tests;

public class KeepAwakeTests
{
    private sealed class FakeRequest : IAwakeRequest
    {
        public List<bool> Calls { get; } = [];
        public void Set(bool awake) => Calls.Add(awake);
    }

    [Theory]
    // choice, connected, working, on battery: held?
    [InlineData(KeepAwakeChoice.WhilePluggedIn, true, false, false, true)]
    [InlineData(KeepAwakeChoice.WhilePluggedIn, true, false, null, true)] // a desktop PC, or Windows did not say
    [InlineData(KeepAwakeChoice.WhilePluggedIn, true, false, true, false)]
    [InlineData(KeepAwakeChoice.WhilePluggedIn, false, false, false, false)]
    [InlineData(KeepAwakeChoice.Always, true, false, true, true)]
    [InlineData(KeepAwakeChoice.Always, false, false, false, false)]
    [InlineData(KeepAwakeChoice.WhileWorking, true, false, false, false)]
    // Work in flight holds the PC whatever the choice, on battery too, connected or not.
    [InlineData(KeepAwakeChoice.WhileWorking, true, true, true, true)]
    [InlineData(KeepAwakeChoice.WhilePluggedIn, false, true, true, true)]
    public void The_policy(KeepAwakeChoice choice, bool connected, bool working, bool? onBattery, bool held) =>
        Assert.Equal(held, WakePolicy.Hold(choice, connected, working, onBattery));

    [Fact]
    public void Windows_hears_only_a_change_and_hears_it_in_order()
    {
        var request = new FakeRequest();
        var awake = new KeepAwake(request);
        Assert.False(awake.Holding);

        awake.SetConnected(true); // plugged in by default
        awake.SetConnected(true);
        Assert.Equal([true], request.Calls);
        Assert.Equal("Ira is connected", awake.Reason);

        awake.SetOnBattery(true);
        Assert.Equal([true, false], request.Calls);
        Assert.Null(awake.Reason);

        awake.SetWorking("calls", true);
        Assert.Equal("Ira is doing something on this PC", awake.Reason);
        awake.SetWorking("calls", true); // the same note twice changes nothing
        awake.SetWorking("calls", false);
        Assert.Equal([true, false, true, false], request.Calls);

        awake.SetChoice(KeepAwakeChoice.Always);
        Assert.True(awake.Holding);
        Assert.Equal("Ira is connected (on battery)", awake.Reason);
        awake.SetConnected(false);
        Assert.False(awake.Holding);
    }

    [Fact]
    public void Quitting_lets_the_PC_sleep_and_nothing_holds_it_after()
    {
        var request = new FakeRequest();
        var awake = new KeepAwake(request);
        awake.SetConnected(true);
        awake.Stop();
        awake.SetWorking("calls", true);
        Assert.Equal([true, false], request.Calls);
        Assert.False(awake.Holding);
    }

    [Fact]
    public void Notes_from_many_threads_end_in_the_true_state()
    {
        var request = new FakeRequest();
        var awake = new KeepAwake(request);
        Parallel.For(0, 2000, i => awake.SetWorking($"call{i % 7}", i % 2 == 0));
        for (var i = 0; i < 7; i++) awake.SetWorking($"call{i}", false);
        Assert.False(awake.Holding);
        // Never two of the same in a row: Windows hears each change once.
        Assert.All(request.Calls.Zip(request.Calls.Skip(1)), pair => Assert.NotEqual(pair.First, pair.Second));
    }

    [Fact]
    public void The_choice_is_kept_as_a_word_and_an_unknown_word_is_the_default()
    {
        foreach (var choice in KeepAwakeChoices.All) Assert.Equal(choice, KeepAwakeChoices.FromWire(choice.Wire()));
        Assert.Equal("plugged_in", KeepAwakeChoice.WhilePluggedIn.Wire());
        Assert.Equal(KeepAwakeChoice.WhilePluggedIn, KeepAwakeChoices.FromWire("hibernate"));
        Assert.Equal(KeepAwakeChoice.WhilePluggedIn, KeepAwakeChoices.FromWire(null));
    }

    [Fact]
    public void Preferences_start_at_sign_in_and_keep_awake_while_plugged_in_unless_changed()
    {
        var folder = Directory.CreateTempSubdirectory("ira-prefs-").FullName;
        try
        {
            var path = Path.Combine(folder, "preferences.json");
            // A file from before these settings: both are on.
            File.WriteAllText(path, """{"shortcut":"Ctrl+Alt+I","folders":[],"network_salt":"abc"}""");
            var old = PcPreferences.Load(path);
            Assert.True(old.StartAtLogin);
            Assert.Equal(KeepAwakeChoice.WhilePluggedIn, old.KeepAwakeChoice);
            Assert.Equal("Ctrl+Alt+I", old.Shortcut);

            (old with { StartAtLogin = false, KeepAwake = KeepAwakeChoice.WhileWorking.Wire() }).Save(path);
            var text = File.ReadAllText(path);
            Assert.Contains("\"start_at_login\":false", text);
            Assert.Contains("\"keep_awake\":\"working\"", text);
            Assert.DoesNotContain("keep_awake_choice", text);
            var saved = PcPreferences.Load(path);
            Assert.False(saved.StartAtLogin);
            Assert.Equal(KeepAwakeChoice.WhileWorking, saved.KeepAwakeChoice);
        }
        finally
        {
            Directory.Delete(folder, recursive: true);
        }
    }
}
