using System.Net;
using System.Text;
using System.Text.Json.Nodes;
using IraKit;

namespace IraKit.Windows.Tests;

/// <summary>Modes as the server and the Mac know them: one mode for the person, on every device.</summary>
public class ModeTests
{
    private sealed class FakeServer(HttpStatusCode status, string body) : HttpMessageHandler
    {
        public List<(HttpMethod Method, string Path, string? Body, string? Auth)> Seen { get; } = [];

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            Seen.Add((request.Method, request.RequestUri!.AbsolutePath,
                request.Content is null ? null : await request.Content.ReadAsStringAsync(ct),
                request.Headers.Authorization?.ToString()));
            return new HttpResponseMessage(status) { Content = new StringContent(body, Encoding.UTF8, "application/json") };
        }
    }

    private static (AskClient Ask, FakeServer Server) Client(HttpStatusCode status, string body)
    {
        var server = new FakeServer(status, body);
        return (new AskClient(new HttpClient(server), ServerAddress.Parse("https://ira.example.com"), "irad_test"), server);
    }

    [Fact]
    public void The_three_modes_and_their_words_are_the_Macs()
    {
        Assert.Equal(["sukoon", "kaam", "market"], IraModes.All.Select(m => m.Wire()).ToList());
        Assert.Equal("Market · trading", new ModeState(IraMode.Market).Words);
        Assert.Equal("Sukoon · normal", new ModeState(IraMode.Sukoon).Words);
        Assert.Equal("Kaam · work", new ModeState(IraMode.Kaam).Words);
        Assert.Null(IraModes.FromWire("turbo"));
    }

    [Fact]
    public void A_mode_and_an_offer_are_read_and_anything_else_is_not()
    {
        var state = ModeState.From(JsonNode.Parse("""{"mode":"kaam","source":"hand","since":1793440000,"until":null,"market_daily":true}"""));
        Assert.Equal(new ModeState(IraMode.Kaam, "hand", 1793440000, null, true), state);
        Assert.Null(ModeState.From(JsonNode.Parse("""{"mode":"turbo"}""")));
        Assert.Null(ModeState.From(JsonNode.Parse("""{"mode":3}""")));
        Assert.Null(ModeState.From(null));

        Assert.Equal(new ModeSuggestion(IraMode.Market, "Market mode on karun?", false),
            ModeSuggestion.From(JsonNode.Parse("""{"type":"mode_suggestion","mode":"market","text":"Market mode on karun?"}""")));
        Assert.Null(ModeSuggestion.From(JsonNode.Parse("""{"type":"mode_suggestion","mode":"market","text":" "}""")));
    }

    [Fact]
    public void An_answer_that_switched_the_mode_says_so()
    {
        Assert.Equal(new AskEvent.Done("Market mode on.", null, "c1", "market"),
            AskClient.Parse("""{"type":"done","text":"Market mode on.","model":null,"mode":"market","conversation_id":"c1"}"""));
        Assert.Null(Assert.IsType<AskEvent.Done>(AskClient.Parse("""{"type":"done","text":"Hi.","conversation_id":"c1"}""")).Mode);
    }

    [Fact]
    public async Task The_mode_is_read_and_set_with_the_PCs_key()
    {
        var (ask, server) = Client(HttpStatusCode.OK, """{"mode":"market","source":"hand","since":1793440000.25,"until":null,"market_daily":false}""");
        var set = await ask.SetModeAsync(IraMode.Market);
        Assert.Equal(IraMode.Market, set.Mode);
        Assert.Equal("hand", set.Source);
        var (method, path, body, auth) = server.Seen.Single();
        Assert.Equal((HttpMethod.Put, "/v1/me/mode", "Bearer irad_test"), (method, path, auth));
        Assert.Equal("market", JsonNode.Parse(body!)!["mode"]!.GetValue<string>());

        Assert.Equal(IraMode.Market, (await ask.GetModeAsync()).Mode);
        Assert.Equal((HttpMethod.Get, "/v1/me/mode"), (server.Seen[1].Method, server.Seen[1].Path));

        await ask.SetMarketDailyAsync(true);
        Assert.Equal("/v1/me/mode/daily", server.Seen[2].Path);
        Assert.True(JsonNode.Parse(server.Seen[2].Body!)!["market"]!.GetValue<bool>());
    }

    [Fact]
    public async Task A_server_without_modes_answers_404_and_the_PC_hears_it()
    {
        var (ask, _) = Client(HttpStatusCode.NotFound, """{"detail":"Not Found"}""");
        var error = await Assert.ThrowsAsync<IraError>(() => ask.GetModeAsync());
        Assert.Equal(404, error.Status);
    }
}
