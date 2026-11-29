using System.Text.Json.Nodes;

namespace IraKit;

/// <summary>
/// Ira's three modes (docs/design/modes.md): one Ira in three moods, the same on every device.
/// A mode changes how Ira talks and how alerts reach the person, never what needs their yes.
/// </summary>
public enum IraMode
{
    Sukoon,
    Kaam,
    Market,
}

public static class IraModes
{
    /// <summary>The order the switcher lists them in, as on the Mac.</summary>
    public static readonly IReadOnlyList<IraMode> All = [IraMode.Sukoon, IraMode.Kaam, IraMode.Market];

    /// <summary>"sukoon", "kaam", "market": the word on the wire.</summary>
    public static string Wire(this IraMode mode) => mode switch
    {
        IraMode.Kaam => "kaam",
        IraMode.Market => "market",
        _ => "sukoon",
    };

    /// <summary>"Sukoon", "Kaam", "Market".</summary>
    public static string Label(this IraMode mode) => mode switch
    {
        IraMode.Kaam => "Kaam",
        IraMode.Market => "Market",
        _ => "Sukoon",
    };

    /// <summary>The word after the label: "Sukoon · normal".</summary>
    public static string Mood(this IraMode mode) => mode switch
    {
        IraMode.Kaam => "work",
        IraMode.Market => "trading",
        _ => "normal",
    };

    /// <summary>The mode for a wire word; null for one Ira does not know.</summary>
    public static IraMode? FromWire(string? word) => word switch
    {
        "sukoon" => IraMode.Sukoon,
        "kaam" => IraMode.Kaam,
        "market" => IraMode.Market,
        _ => null,
    };

    internal static string? Text(JsonNode? node) =>
        node is JsonValue value && value.TryGetValue(out string? text) ? text : null;

    internal static double? Number(JsonNode? node) =>
        node is JsonValue value && value.TryGetValue(out double number) ? number : null;

    internal static bool? Flag(JsonNode? node) =>
        node is JsonValue value && value.TryGetValue(out bool flag) ? flag : null;
}

/// <summary>
/// The person's mode now and who set it: <c>GET</c> and <c>PUT /v1/me/mode</c>, and the
/// device's <c>mode</c> frame. <see cref="Source"/> is voice, hand, context or default.
/// </summary>
public sealed record ModeState(IraMode Mode, string Source = "default", double? Since = null, double? Until = null, bool? MarketDaily = null)
{
    /// <summary>The object, when its <c>mode</c> is one of the three; null otherwise.</summary>
    public static ModeState? From(JsonNode? node)
    {
        if (node is not JsonObject o || IraModes.FromWire(IraModes.Text(o["mode"])) is not { } mode) return null;
        return new ModeState(
            mode,
            IraModes.Text(o["source"]) ?? "default",
            IraModes.Number(o["since"]),
            IraModes.Number(o["until"]),
            IraModes.Flag(o["market_daily"]));
    }

    /// <summary>"Sukoon · normal".</summary>
    public string Words => $"{Mode.Label()} · {Mode.Mood()}";
}

/// <summary>
/// The context's offer (a <c>mode_suggestion</c> frame): "Market khulne wala hai. Market mode on
/// karun?", with Haan, Abhi nahi and, when <see cref="Daily"/>, Roz khud karo.
/// </summary>
public sealed record ModeSuggestion(IraMode Mode, string Text, bool Daily)
{
    public static ModeSuggestion? From(JsonNode? node)
    {
        if (node is not JsonObject o || IraModes.FromWire(IraModes.Text(o["mode"])) is not { } mode) return null;
        var text = IraModes.Text(o["text"]) ?? "";
        return text.Trim().Length == 0 ? null : new ModeSuggestion(mode, text, IraModes.Flag(o["daily"]) ?? false);
    }
}
