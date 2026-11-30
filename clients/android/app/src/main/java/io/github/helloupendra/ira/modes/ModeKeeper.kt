package io.github.helloupendra.ira.modes

import android.os.Handler
import android.os.Looper
import io.github.helloupendra.ira.core.DeviceFrame
import io.github.helloupendra.ira.core.IraMode
import io.github.helloupendra.ira.core.Market
import io.github.helloupendra.ira.core.ModeSync
import io.github.helloupendra.ira.core.Modes
import io.github.helloupendra.ira.net.IraLog
import io.github.helloupendra.ira.net.Net
import java.io.IOException
import kotlin.concurrent.thread
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/**
 * This phone's side of Ira's modes (`docs/design/modes.md`), on the main thread:
 *
 * - Ira opens in Sukoon and tells the server so; back from the background it keeps the mode
 *   on screen and follows the server if the mode changed meanwhile;
 * - the switcher changes the mode at once and tells the server (`PUT /v1/me/mode`);
 * - a switch made elsewhere arrives as a device frame, or in the answer that made it;
 * - urgent alerts and the server's mode suggestions wait here for the screen;
 * - Market mode's prices (`GET /v1/me/market`), asked for only while Market is on screen.
 *
 * A server without modes answers 404: the mode then stays on this phone, and nothing is
 * shown as an error.
 */
class ModeKeeper(private val server: () -> String?, private val token: () -> String?) {
    private val main = Handler(Looper.getMainLooper())
    private val sync = ModeSync()

    private val shown = MutableStateFlow(IraMode.SUKOON)
    val mode: StateFlow<IraMode> = shown

    /** Roz khud karo, as the server last said; null until it has said (or when it has no modes). */
    private val daily = MutableStateFlow<Boolean?>(null)
    val marketDaily: StateFlow<Boolean?> = daily

    private val urgentEvent = MutableStateFlow<DeviceFrame.Event?>(null)
    val urgent: StateFlow<DeviceFrame.Event?> = urgentEvent

    private val offer = MutableStateFlow<Modes.Suggestion?>(null)
    val suggestion: StateFlow<Modes.Suggestion?> = offer

    private val prices = MutableStateFlow<MarketRead>(MarketRead.Unknown)
    val market: StateFlow<MarketRead> = prices

    /** A choice the server did not hear (offline): sent again when Ira comes back. */
    private var unsent: IraMode? = null

    /** Ira opened (a cold start, or a new window): Sukoon, and the server is told. */
    fun opened() {
        sync.choose(IraMode.SUKOON)
        show(IraMode.SUKOON)
        send(IraMode.SUKOON)
    }

    /** Back in front, or the link is up again: follow the server if the mode changed meanwhile. */
    fun returned() {
        val pending = unsent
        if (pending != null && pending == sync.shown) send(pending) else read()
    }

    /** The person chose [mode] on this phone. */
    fun choose(mode: IraMode) {
        if (sync.choose(mode)) show(mode)
        send(mode)
    }

    /** The server switched the mode (a push, or the answer that switched it). */
    fun told(mode: IraMode) {
        sync.told(mode)?.let {
            IraLog.info("mode: ${it.wire} switched by the server")
            show(it)
        }
    }

    /** A live call's turn ended: its switch when the server says so, else the server is asked. */
    fun turnDone(mode: IraMode?) {
        if (mode != null) told(mode) else read()
    }

    // Device frames.

    fun onMode(frame: DeviceFrame.Mode) = told(frame.view.mode)

    fun onSuggestion(frame: DeviceFrame.ModeSuggestion) {
        if (frame.suggestion.mode == sync.shown) return
        offer.value = frame.suggestion
    }

    /** An event: an urgent one waits on the talk screen until the person has seen it. */
    fun onEvent(event: DeviceFrame.Event) {
        if (event.urgent) urgentEvent.value = event
    }

    fun dismissUrgent() {
        urgentEvent.value = null
    }

    /** A high feed item was answered, here or on another device: its card goes. */
    fun answered(feedId: Long) {
        if (urgentEvent.value?.feed?.id == feedId) urgentEvent.value = null
    }

    /** Haan ([yes]), Abhi nahi, or Roz khud karo ([daily]: Haan, and every open from now on). */
    fun answer(suggestion: Modes.Suggestion, yes: Boolean, daily: Boolean = false) {
        offer.value = null
        if (!yes) return
        choose(suggestion.mode)
        if (daily && suggestion.daily) setDaily(true)
    }

    /** Roz khud karo on or off (`PUT /v1/me/mode/daily`). */
    fun setDaily(on: Boolean, done: (Boolean) -> Unit = {}) {
        val base = server() ?: return done(false)
        val bearer = token() ?: return done(false)
        thread(name = "ira-mode") {
            val reply =
                try {
                    Net.putJson(base.trimEnd('/') + Modes.DAILY_PATH, bearer, Modes.dailyBody(on))
                } catch (_: IOException) {
                    null
                }
            main.post {
                val view = reply?.takeIf { it.status in 200..299 }?.let { Modes.parse(it.body) }
                if (view != null) daily.value = view.marketDaily
                done(view != null)
            }
        }
    }

    private fun show(mode: IraMode) {
        shown.value = mode
        if (offer.value?.mode == mode) offer.value = null
    }

    private fun send(mode: IraMode) {
        val base = server() ?: return
        val bearer = token() ?: return
        unsent = null
        sync.sending()
        thread(name = "ira-mode") {
            val reply =
                try {
                    Net.putJson(base.trimEnd('/') + Modes.PATH, bearer, Modes.body(mode))
                } catch (exc: IOException) {
                    IraLog.warn("mode: not sent", exc)
                    null
                }
            main.post {
                // The log says which mode and what the server answered: nothing anyone said.
                IraLog.info("mode: ${mode.wire} sent (${reply?.status ?: "offline"})")
                val again = sync.sent()
                when (reply?.status) {
                    in 200..299 -> Modes.parse(reply!!.body)?.let { daily.value = it.marketDaily }
                    404, 405 -> Unit // a server without modes: the mode stays on this phone
                    else -> if (mode == sync.shown) unsent = mode
                }
                if (again) read()
            }
        }
    }

    private fun read() {
        val base = server() ?: return
        val bearer = token() ?: return
        val ticket = sync.ticket()
        thread(name = "ira-mode") {
            val view =
                try {
                    Net.get(base.trimEnd('/') + Modes.PATH, bearer).takeIf { it.status == 200 }?.let { Modes.parse(it.body) }
                } catch (_: IOException) {
                    null
                }
            main.post {
                view ?: return@post
                daily.value = view.marketDaily
                sync.read(view.mode, ticket)?.let {
                    IraLog.info("mode: ${it.wire} on the server, followed")
                    show(it)
                }
            }
        }
    }

    // Market mode's prices.

    /** What `GET /v1/me/market` gave last. */
    sealed interface MarketRead {
        data object Unknown : MarketRead

        /** The server has no market feed (404). */
        data object NotSetUp : MarketRead

        /** The feed did not answer (502, or no network): the last prices are kept, marked old. */
        data class Down(val last: Market.Feed?) : MarketRead

        data class Feed(val feed: Market.Feed) : MarketRead
    }

    /** Ask for the prices once; how long to wait before the next ask. Blocking: off the main thread. */
    fun pollMarket(): Long {
        val base = server() ?: return Market.QUIET_MS
        val bearer = token() ?: return Market.QUIET_MS
        val read =
            try {
                val reply = Net.get(base.trimEnd('/') + Market.PATH, bearer)
                when (reply.status) {
                    200 -> Market.parse(reply.body)?.let { MarketRead.Feed(it) } ?: MarketRead.Down(lastFeed())
                    404 -> MarketRead.NotSetUp
                    else -> MarketRead.Down(lastFeed())
                }
            } catch (_: IOException) {
                MarketRead.Down(lastFeed())
            }
        main.post {
            if (shown.value == IraMode.MARKET) prices.value = read
            if (read !is MarketRead.Feed) IraLog.info("market: ${if (read is MarketRead.NotSetUp) "no feed on the server" else "the feed did not answer"}")
        }
        return Market.pollMillis((read as? MarketRead.Feed)?.feed)
    }

    private fun lastFeed(): Market.Feed? =
        when (val now = prices.value) {
            is MarketRead.Feed -> now.feed
            is MarketRead.Down -> now.last
            else -> null
        }
}
