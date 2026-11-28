package io.github.helloupendra.ira.voice

import android.content.Context
import android.os.Handler
import android.os.Looper
import io.github.helloupendra.ira.BuildConfig
import io.github.helloupendra.ira.core.ActionCard
import io.github.helloupendra.ira.core.Backoff
import io.github.helloupendra.ira.core.BargeIn
import io.github.helloupendra.ira.core.CallMachine
import io.github.helloupendra.ira.core.EnergyVad
import io.github.helloupendra.ira.core.Live
import io.github.helloupendra.ira.core.LiveProtocol
import io.github.helloupendra.ira.core.MicSilence
import io.github.helloupendra.ira.core.IraMode
import io.github.helloupendra.ira.core.Steps
import io.github.helloupendra.ira.core.Pairing
import io.github.helloupendra.ira.net.IraLog
import io.github.helloupendra.ira.net.Net
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import java.util.concurrent.atomic.AtomicInteger

/** What the talk screen shows besides the transcript. Kept in memory only. */
data class CallUi(
    val status: CallStatus = CallStatus.Off,
    val assistant: String = "Ira",
    val caption: String = "",
    val action: ActionCard? = null,
    val notice: String? = null,
    val level: Float = 0f,
    /** The microphone is on. */
    val listening: Boolean = false,
    val mode: TalkMode = TalkMode.TEXT,
    /** Listening has run 3 s and the microphone gave nothing: something has cut it off. */
    val micSilent: Boolean = false,
    /** The input Ira listens to, for that warning. */
    val micName: String = "",
    /** While Ira works on an answer: what it is doing, in words ("Searching the web…"). */
    val step: String? = null,
    /** When the question was taken (`nowMs`), for the seconds shown with the step. */
    val askedAt: Double? = null,
    /** The tools of the answer on its way done so far, as receipts ("web search · 1.2 s"). */
    val stepsDone: List<String> = emptyList(),
    /** The last answer's tools and seconds, once it is complete (Kaam's ANSWER pane). */
    val answered: Answered? = null,
)

/** How the last answer was made: [tools] used, in [seconds] from the question to its end. */
data class Answered(val tools: Int, val seconds: Double)

enum class CallStatus { Off, Connecting, Listening, Hearing, Thinking, Speaking, Reconnecting, Ended }

/**
 * One live call with Ira over `/v1/voice/live` (protocol 1), on the main thread.
 *
 * The microphone runs only during the call; the voice detector decides what is speech,
 * and only speech (with its short lead-in and the end-of-speech quiet) is sent. Ira's
 * sentences play as they arrive. When the person speaks over Ira, she stops at once.
 */
class LiveSession(
    private val context: Context,
    private val server: String,
    private val token: () -> String?,
    private var conversationId: String?,
    private val transcript: Transcript,
    private val onConversation: (String) -> Unit,
    /** The call ended: why (null when the person hung up), and whether live calls cannot work here. */
    private val onEnded: (reason: String?, unavailable: Boolean) -> Unit,
    /** A turn ended; with the mode it switched to when the server says so. */
    private val onTurnDone: (IraMode?) -> Unit = {},
) : SentencePlayer.Listener, Conversation {
    private val main = Handler(Looper.getMainLooper())
    private val state = MutableStateFlow(CallUi(status = CallStatus.Connecting, mode = TalkMode.LIVE))
    override val ui: StateFlow<CallUi> = state
    override val mode = TalkMode.LIVE

    private var machine = CallMachine()
    private val vad = EnergyVad()
    private val mic = MicCapture(context, ::onMicFrame)
    private val player = SentencePlayer(context, this)
    private val calls = PhoneCalls(context) { end(PHONE_CALL) }
    private val backoff = Backoff()
    private var socket: WebSocket? = null
    private var ready = false
    private var ended = false
    private var generation = 0
    /** This call among all calls since the app started: a new call's turns start at 1 again. */
    private val call = callCount.incrementAndGet()

    @Volatile
    private var replying = false

    /** Ira's voice may still be in the room until then, after she stopped. */
    @Volatile
    private var echoUntil = 0.0

    /** The person is talking over Ira: their speech goes to the server, which decides. */
    @Volatile
    private var talkingOver = false

    /** Her echo was held back: the mic thread forgets the speech it thought it heard. */
    @Volatile
    private var forgetSpeech = false

    private val bargeIn = BargeIn()
    private val undo = Runnable { player.duck(false) }

    @Volatile
    private var listening = false

    private val idle = Runnable { onQuiet() }
    /** When the tool in use began (`nowMs`), for its receipt. */
    private var toolStarted: Double? = null
    private val silence = MicSilence()
    private val silenceCheck = Runnable { checkSilence(nowMs()) }

    fun start() {
        if (calls.busy) return end(PHONE_CALL)
        calls.start()
        connect()
    }

    /** True while the call is connected: a typed turn can go over it. */
    val connected: Boolean
        get() = ready && socket != null && !ended

    /** Turn the microphone on again (it is on from the start of a call). */
    override fun startListening() {
        if (ready && !listening) {
            listening = mic.start()
            if (listening) watchSilence() else state.update { it.copy(notice = MIC_BUSY) }
        }
        state.update { it.copy(listening = listening) }
    }

    /** A typed turn over the call; the server shows it back as `heard`. */
    override fun send(text: String, done: (String?) -> Unit) {
        if (!connected) return done("The live call is not connected. Send it again in a moment.")
        done(if (apply(machine.typed(text))) null else "The live call dropped. Send it again in a moment.")
    }

    /** The stop button: Ira stops talking and stops this answer. */
    override fun stopIra() {
        apply(machine.stop())
        state.update { it.copy(status = statusOf(machine.phase)) }
    }

    override fun dismissAction() {
        state.update { it.copy(action = null) }
    }

    /** A line from the app itself in the transcript (an action confirmed with the PIN). */
    override fun note(text: String) {
        transcript.add(Transcript.Line("note:${nowMs()}", true, text))
    }

    /** Hang up on purpose. */
    override fun end(reason: String?) {
        if (ended) return
        ended = true
        main.removeCallbacksAndMessages(null)
        calls.stop()
        listening = false
        mic.stop()
        player.release()
        socket?.let {
            it.send(LiveProtocol.bye())
            it.close(1000, "bye")
        }
        socket = null
        val unavailable = reason != null && LIVE_UNAVAILABLE.any { reason.contains(it, ignoreCase = true) }
        val shown = if (unavailable) NO_LIVE else reason
        silence.reset()
        state.update { it.copy(status = CallStatus.Ended, notice = shown ?: it.notice, level = 0f, listening = false, micSilent = false) }
        onEnded(shown, unavailable)
    }

    // The connection.

    private fun connect() {
        val bearer = token()
        if (bearer == null) {
            end("This phone is not paired with an Ira. Pair it from Settings.")
            return
        }
        val mine = ++generation
        ready = false
        machine = CallMachine()
        state.update { it.copy(status = if (backoff.attempt == 0) CallStatus.Connecting else CallStatus.Reconnecting) }
        val url = Pairing.websocketUrl(server, LiveProtocol.PATH)
        socket =
            Net.openWebSocket(
                url,
                bearer,
                object : WebSocketListener() {
                    override fun onOpen(webSocket: WebSocket, response: Response) {
                        main.post { if (mine == generation) opened(webSocket) }
                    }

                    override fun onMessage(webSocket: WebSocket, text: String) {
                        main.post { if (mine == generation) onText(text) }
                    }

                    override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                        val data = bytes.toByteArray()
                        main.post { if (mine == generation) apply(machine.onBinary(data)) }
                    }

                    override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                        webSocket.close(1000, null)
                        main.post { if (mine == generation) dropped(code) }
                    }

                    override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                        IraLog.warn("live: connection failed", t)
                        main.post { if (mine == generation) dropped(response?.code ?: 0) }
                    }
                },
            )
    }

    private fun opened(webSocket: WebSocket) {
        IraLog.info("live: connected")
        backoff.connected(nowMs() / 1000)
        webSocket.send(LiveProtocol.start("ira-android/${BuildConfig.VERSION_NAME}", conversationId))
    }

    private fun dropped(code: Int) {
        if (ended) return
        listening = false
        mic.stop()
        main.removeCallbacks(silenceCheck)
        silence.reset()
        player.stop()
        socket = null
        state.update { it.copy(listening = false, micSilent = false) }
        if (Backoff.isRefusal(code)) {
            end("Your Ira no longer accepts this phone: it was removed on Your devices. Pair it again from Settings.")
            return
        }
        val wait = backoff.next(nowMs() / 1000)
        IraLog.info("live: reconnecting in ${wait.toInt()} s")
        val host = server.removePrefix("https://").removePrefix("http://")
        state.update {
            it.copy(
                status = CallStatus.Reconnecting,
                notice = "Can't reach your Ira at $host. Trying again in ${maxOf(1, wait.toInt())} s; check that the phone is online and your Ira is running.",
            )
        }
        main.postDelayed({ if (!ended) connect() }, (wait * 1000).toLong())
    }

    private fun onText(text: String) {
        val message = LiveProtocol.parse(text)
        apply(machine.onServer(message, nowMs()))
        when (message) {
            is Live.Ready -> {
                ready = true
                conversationId = message.conversationId
                onConversation(message.conversationId)
                state.update { it.copy(status = CallStatus.Listening, assistant = message.assistant, notice = null) }
                listening = mic.start()
                if (listening) watchSilence() else state.update { it.copy(notice = MIC_BUSY) }
                state.update { it.copy(listening = listening) }
                quietTimer()
            }
            is Live.Partial -> state.update { it.copy(caption = message.text) }
            is Live.Heard -> {
                message.replaces?.let {
                    transcript.drop(key(it))
                    transcript.dropYours(key(it) + ":you")
                }
                toolStarted = null
                state.update { it.copy(caption = "", step = Steps.THINKING, askedAt = nowMs(), stepsDone = emptyList(), answered = null) }
                transcript.add(Transcript.Line(key(message.turn) + ":you", false, message.text))
            }
            is Live.Tool -> {
                // What came before a tool was a lead-in ("let me look"), never the answer.
                transcript.drop(key(message.turn))
                toolStarted = nowMs()
                state.update { it.copy(step = Steps.phrase(message.name), askedAt = it.askedAt ?: nowMs()) }
            }
            is Live.ToolResult -> {
                val seconds = toolStarted?.let { (nowMs() - it) / 1000 } ?: 0.0
                toolStarted = null
                state.update { it.copy(stepsDone = it.stepsDone + Steps.receipt(message.name, seconds)) }
            }
            is Live.Delta -> transcript.ira(key(message.turn)) { it.copy(text = it.text + message.text) }
            is Live.Done -> {
                transcript.ira(key(message.turn)) { it.copy(text = message.text.ifBlank { it.text }, messageId = message.messageId) }
                state.update { it.copy(step = null, askedAt = null, stepsDone = emptyList(), answered = answered(it)) }
                quietTimer()
                onTurnDone(message.mode)
            }
            is Live.Interrupted -> {
                transcript.stopped(key(message.turn))
                state.update { it.copy(step = null, askedAt = null, stepsDone = emptyList()) }
            }
            is Live.Error -> if (!message.fatal) state.update { it.copy(notice = message.message) }
            else -> Unit
        }
        state.update { it.copy(status = statusOf(machine.phase)) }
    }

    /** Do what the machine says; false when a frame for the server could not be sent. */
    private fun apply(effects: List<CallMachine.Effect>): Boolean {
        var sent = true
        for (effect in effects) {
            when (effect) {
                is CallMachine.Effect.Send -> sent = (socket?.send(effect.json) == true) && sent
                is CallMachine.Effect.StopPlayback -> {
                    main.removeCallbacks(undo)
                    player.stop()
                }
                is CallMachine.Effect.Unduck -> {
                    main.removeCallbacks(undo)
                    player.duck(false)
                }
                is CallMachine.Effect.Play -> player.enqueue(effect.sentences)
                is CallMachine.Effect.ShowAction -> state.update { it.copy(action = effect.card) }
                is CallMachine.Effect.End -> end(effect.reason)
            }
        }
        noteReplying()
        return sent
    }

    private fun noteReplying() {
        val now = machine.replying
        if (replying && !now) echoUntil = nowMs() + ECHO_TAIL_MS
        replying = now
    }

    // The microphone (its own thread) and the voice detector.

    /** A microphone that gives nothing is said within 3 s, frames or not. */
    private fun watchSilence() {
        silence.start(nowMs())
        main.removeCallbacks(silenceCheck)
        main.postDelayed(silenceCheck, 3100)
        state.update { it.copy(micSilent = false) }
    }

    private fun checkSilence(at: Double) {
        if (ended || !listening) return
        if (silence.check(at)) {
            val name = mic.inputName()
            state.update { it.copy(micSilent = true, micName = name) }
            IraLog.warn("mic silent for 3 s: $name")
        } else if (state.value.micSilent && !silence.silent) {
            state.update { it.copy(micSilent = false) }
        }
    }

    private fun onMicFrame(samples: ShortArray, at: Double) {
        if (forgetSpeech) {
            forgetSpeech = false
            vad.reset()
        }
        val guarded = replying || at < echoUntil
        vad.replying = guarded && !talkingOver
        val outputs = vad.process(samples, at)
        val level = vad.level
        // With her down, her echo is far below the bar she needs with her at full volume.
        val loud = level > vad.baseThreshold
        val louderThanHer = level > maxOf(vad.baseThreshold, vad.echoLevel)
        main.post {
            if (ended || !ready) return@post
            silence.feed(samples)
            checkSilence(at + 20)
            if (talkingOver && bargeIn.stillTalking(louderThanHer)) {
                // They kept talking, and she is turned down: it is them. She stops without waiting
                // for the first words, which can take seconds.
                main.removeCallbacks(undo)
                apply(machine.stop())
            }
            if (!talkingOver && (guarded || bargeIn.checking)) {
                // Ira is talking: a sound may be the person, or her own voice from the speaker.
                // She is turned down while it is checked; only their words, on the server, stop her.
                for (step in bargeIn.feed(outputs, loud, at)) {
                    when (step) {
                        is BargeIn.Step.Duck -> {
                            player.duck(true)
                            main.removeCallbacks(undo)
                            main.postDelayed(undo, DUCK_AT_MOST_MS)
                        }
                        is BargeIn.Step.Release -> {
                            main.removeCallbacks(undo)
                            player.duck(false)
                            forgetSpeech = true
                        }
                        is BargeIn.Step.Confirm -> {
                            talkingOver = true
                            deliver(step.held)
                        }
                    }
                }
            } else {
                deliver(outputs)
            }
            state.update { it.copy(level = level, status = statusOf(machine.phase)) }
        }
    }

    /** The voice detector's outputs, on to the server. */
    private fun deliver(outputs: List<EnergyVad.Output>) {
        for (output in outputs) {
            when (output) {
                is EnergyVad.Output.SpeechStart -> {
                    main.removeCallbacks(idle)
                    apply(machine.onSpeechStart(output.at, talkingOver))
                }
                is EnergyVad.Output.Audio -> {
                    for (chunk in LiveProtocol.chunks(output.pcm)) socket?.send(chunk.toByteString())
                }
                is EnergyVad.Output.SpeechEnd -> {
                    talkingOver = false
                    // The sound is over: she comes back up now, if the server has not stopped her.
                    main.removeCallbacks(undo)
                    player.duck(false)
                    apply(machine.onSpeechEnd(output.at))
                    quietTimer()
                }
            }
        }
    }

    // The player.

    override fun onSentenceStarted(turn: Int, seq: Int) {
        main.removeCallbacks(idle)
        apply(machine.onSentenceStarted(turn, nowMs()))
        state.update { it.copy(status = statusOf(machine.phase)) }
    }

    /** The phone needed its sound (a call, an alarm): the call ends, the microphone with it. */
    override fun onInterrupted() {
        end(PHONE_CALL)
    }

    override fun onSentenceFinished(turn: Int, seq: Int) {
        machine.onSentenceFinished()
        noteReplying()
        state.update { it.copy(status = statusOf(machine.phase)) }
        quietTimer()
    }

    /** Two quiet minutes with nothing playing end the call: the microphone is not left on. */
    private fun onQuiet() {
        if (machine.phase == CallMachine.Phase.Listening && !machine.playing) {
            end("The call ended after two quiet minutes.")
        } else {
            quietTimer()
        }
    }

    private fun quietTimer() {
        main.removeCallbacks(idle)
        main.postDelayed(idle, QUIET_MS)
    }

    private fun statusOf(phase: CallMachine.Phase): CallStatus =
        if (ended) {
            CallStatus.Ended
        } else {
            when (phase) {
                CallMachine.Phase.Connecting -> CallStatus.Connecting
                CallMachine.Phase.Listening -> CallStatus.Listening
                CallMachine.Phase.UserSpeaking -> CallStatus.Hearing
                CallMachine.Phase.Thinking -> CallStatus.Thinking
                CallMachine.Phase.Speaking -> CallStatus.Speaking
            }
        }

    /** Turns restart at 1 on each connection and each call: both numbers keep lines apart. */
    private fun key(turn: Int) = lineKey(call, generation, turn)

    /** The answer just finished: its tools and seconds, when the question's time is known. */
    private fun answered(ui: CallUi): Answered? = ui.askedAt?.let { Answered(ui.stepsDone.size, (nowMs() - it) / 1000) }

    companion object {
        const val MIC_BUSY =
            "The microphone is busy or not allowed. Close other apps that use it, or allow the microphone for Ira in Android's settings."
        const val NO_LIVE = "Live calls need your Ira to have speech set up. Using the phone's own speech recognition instead."
        const val PHONE_CALL = "Ira stopped: your phone needed its sound, for a call or an alarm. Tap to talk again."

        /** The server's reasons that mean no live call can work here (`channels/live.py`). */
        private val LIVE_UNAVAILABLE = listOf("speech-to-text", "text-to-speech", "talk to Ira by voice")
        private val callCount = AtomicInteger()

        /**
         * One turn's lines in the shared transcript. Without the call's number, the second call's
         * first answer was written into the first call's, and the screen showed the old answer.
         */
        internal fun lineKey(call: Int, generation: Int, turn: Int) = "live$call.$generation:$turn"
        private const val QUIET_MS = 120_000L

        /** Ira's voice may still be in the room this long after she stopped. */
        private const val ECHO_TAIL_MS = 400.0

        /** She stays easy to hear: turned down for a moment at most, whatever the server says. */
        private const val DUCK_AT_MOST_MS = 3_000L
    }
}
