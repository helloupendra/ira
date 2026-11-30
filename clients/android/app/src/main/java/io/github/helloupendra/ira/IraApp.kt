package io.github.helloupendra.ira

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Intent
import android.os.Handler
import android.os.Looper
import androidx.core.app.NotificationCompat
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.ProcessLifecycleOwner
import io.github.helloupendra.ira.core.Actions
import io.github.helloupendra.ira.core.Approvals
import io.github.helloupendra.ira.core.DeviceFrame
import io.github.helloupendra.ira.core.Paired
import io.github.helloupendra.ira.core.Repair
import io.github.helloupendra.ira.store.SecretStore
import io.github.helloupendra.ira.store.Settings
import io.github.helloupendra.ira.device.DeviceLink
import io.github.helloupendra.ira.device.LinkState
import io.github.helloupendra.ira.drop.DropBox
import io.github.helloupendra.ira.feed.FeedKeeper
import io.github.helloupendra.ira.modes.ModeKeeper
import io.github.helloupendra.ira.service.ConversationService
import io.github.helloupendra.ira.tools.PhoneState
import io.github.helloupendra.ira.tools.PhoneTools
import io.github.helloupendra.ira.ui.MainActivity
import io.github.helloupendra.ira.core.ServerInfo
import io.github.helloupendra.ira.core.ThemeChoice
import io.github.helloupendra.ira.net.Net
import io.github.helloupendra.ira.voice.Conversation
import io.github.helloupendra.ira.voice.LiveSession
import io.github.helloupendra.ira.voice.PhoneSession
import io.github.helloupendra.ira.voice.Transcript
import java.io.IOException
import kotlin.concurrent.thread
import kotlinx.coroutines.Job
import kotlinx.coroutines.MainScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch

/**
 * The app's few long-lived pieces: settings, the token store, the phone's tools, the
 * device link and the current call. The device link runs while an Ira screen is open or a
 * call is on, and stops a little after both end.
 */
class IraApp : Application() {
    lateinit var settings: Settings
        private set
    lateinit var secrets: SecretStore
        private set
    lateinit var tools: PhoneTools
        private set

    /** The person's Drop, as this phone knows it. */
    lateinit var drop: DropBox
        private set

    /** Sukoon, Kaam or Market: what the talk screen looks like, kept with the server. */
    lateinit var modes: ModeKeeper
        private set

    /** The person's feed (Market, GitHub), when their Ira keeps one for them. */
    lateinit var feed: FeedKeeper
        private set

    private val main = Handler(Looper.getMainLooper())
    private var link: DeviceLink? = null
    private val holds = HashSet<String>()
    private val linkState = MutableStateFlow<LinkState>(LinkState.Off)
    val deviceStatus: StateFlow<LinkState> = linkState

    private val skills = MutableStateFlow<Set<String>>(emptySet())
    val skillsOn: StateFlow<Set<String>> = skills

    /** Light, Dark or as the phone is: every screen redraws when it changes. */
    private val themeChoice = MutableStateFlow(ThemeChoice.SYSTEM)
    val theme: StateFlow<ThemeChoice> = themeChoice

    fun chooseTheme(choice: ThemeChoice) {
        settings.theme = choice.name
        themeChoice.value = choice
    }

    /** The person's approval windows, as the server last said (`GET /v1/me/approvals`). */
    private val approvalState = MutableStateFlow<Approvals.Status?>(null)
    val approvals: StateFlow<Approvals.Status?> = approvalState

    /** Ask the server which approval windows are open. */
    fun refreshApprovals() {
        if (!Approvals.WINDOW) return
        val server = settings.server ?: return
        val token = secrets.token() ?: return
        thread(name = "ira-approvals") {
            val status =
                try {
                    Net.get(server.trimEnd('/') + Approvals.PATH, token).takeIf { it.status == 200 }?.let { Approvals.Status.parse(it.body) }
                } catch (_: IOException) {
                    null
                }
            main.post { if (status != null) approvalState.value = status }
        }
    }

    /** Stop one window ([id]) or all of them; [done] gets null, or what went wrong. */
    fun stopApproval(id: String?, done: (String?) -> Unit = {}) {
        val server = settings.server ?: return done("This phone is not paired.")
        val token = secrets.token() ?: return done("This phone is not paired.")
        val path = if (id == null) Approvals.PATH else Approvals.windowPath(id) ?: return done("That window cannot be stopped from here.")
        thread(name = "ira-approvals") {
            val status =
                try {
                    Net.delete(server.trimEnd('/') + path, token)
                } catch (_: IOException) {
                    -1
                }
            main.post {
                done(
                    when (status) {
                        in 200..299, 404 -> null
                        -1 -> "Could not reach your Ira. Check that the phone is online, then try again."
                        else -> "Your Ira answered HTTP $status."
                    },
                )
                refreshApprovals()
            }
        }
    }

    /** Fingerprint approval (behind Approvals.FINGERPRINT): register this phone's key with the PIN. */
    fun enrollKey(publicKey: String, pin: String): String? {
        val server = settings.server ?: return "This phone is not paired."
        val token = secrets.token() ?: return "This phone is not paired."
        return try {
            val reply = Net.postJson(server.trimEnd('/') + Approvals.KEYS_PATH, token, Approvals.enrollBody(publicKey, pin))
            when (reply.status) {
                in 200..299 -> null
                403 -> "That PIN is not right."
                409 -> "Set an action PIN on your Ira first (Your account), then enroll."
                422 -> "Your Ira did not accept this phone's key. Enroll again."
                423 -> "Actions are locked after wrong PINs. Try again in 15 minutes."
                404, 405 -> "Your Ira does not offer fingerprint approval yet."
                else -> "Your Ira answered HTTP ${reply.status}."
            }
        } catch (_: IOException) {
            "Could not reach your Ira. Check that the phone is online, then try again."
        }
    }

    /** Fingerprint approval: confirm an action with a signature instead of the PIN. */
    fun confirmWithKey(actionId: String, signature: String): Actions.Outcome {
        val server = settings.server.orEmpty()
        val token = secrets.token().orEmpty()
        return try {
            val outcome = Actions.parse(Net.postJson("${server.trimEnd('/')}/v1/actions/$actionId/confirm", token, Approvals.confirmBody(settings.deviceId, signature)))
            // A refused signature counts as a wrong PIN on the server.
            if (outcome.status == "wrong_pin") outcome.copy(message = "Your Ira refused the fingerprint approval, and counted it as a wrong PIN. Type the PIN instead.") else outcome
        } catch (_: IOException) {
            Actions.Outcome("offline", "Could not reach your Ira. Check that the phone is online, then try again.", false)
        }
    }

    /** What was said, kept across a live call and the phone's own speech. */
    val transcript = Transcript()

    private val call = MutableStateFlow<Conversation?>(null)
    val session: StateFlow<Conversation?> = call

    private var info: ServerInfo? = null
    private var infoAt = 0L

    /** Why the last call ended, when it was not the person's own doing; shown on the talk screen. */
    private val ended = MutableStateFlow<String?>(null)
    val lastEnded: StateFlow<String?> = ended

    private val stopLink = Runnable { link?.stop() }
    private val scope = MainScope()
    private var mirror: Job? = null

    override fun onCreate() {
        super.onCreate()
        settings = Settings(this)
        secrets = SecretStore(this)
        tools = PhoneTools(this)
        drop = DropBox(this)
        modes = ModeKeeper({ settings.server }, { secrets.token() })
        feed = FeedKeeper(this)
        feed.notices.watchScreen()
        skills.value = settings.skillsOn
        themeChoice.value = ThemeChoice.from(settings.theme)
        ProcessLifecycleOwner.get().lifecycle.addObserver(
            object : DefaultLifecycleObserver {
                override fun onStart(owner: LifecycleOwner) = hold("screen")

                override fun onStop(owner: LifecycleOwner) = release("screen")
            },
        )
    }

    val paired: Boolean
        get() = settings.paired && secrets.token() != null

    fun savePairing(paired: Paired) {
        secrets.saveToken(paired.token)
        settings.savePairing(paired)
        skills.value = paired.skills.toSet()
        feed.clear()
        rebuildLink()
        feed.refresh()
    }

    /**
     * Pair with another Ira, keeping this pairing until the new one works: the token and the
     * address change only after the new server answered 200, and the old server is told to
     * forget the phone only when [removeOld] (Repair). [done] gets null, or what went wrong.
     */
    fun pairAnother(entry: String, typedServer: String?, removeOld: Boolean, done: (String?) -> Unit) {
        thread(name = "ira-repair") {
            val (paired, error) = Repair.pair(entry, typedServer, BuildConfig.VERSION_NAME, Net.post)
            main.post {
                if (paired == null) {
                    done(error ?: "That did not work.")
                } else {
                    Repair.commit(holder, paired, removeOld) { server, path, token -> DeviceLink.farewell(server, path, token) }
                    done(null)
                }
            }
        }
    }

    private val holder =
        object : Repair.Holder {
            override val server: String?
                get() = settings.server
            override val token: String?
                get() = secrets.token()
            override val websocketPath: String
                get() = settings.websocketPath

            override fun replace(paired: Paired) {
                endCall()
                transcript.clear()
                info = null
                savePairing(paired)
            }
        }

    /** Remove this phone: the server revokes the token, and the phone forgets it. */
    fun unpair(done: () -> Unit) {
        endCall()
        val current = link ?: buildLink()
        link = null
        val finish = {
            feed.clear()
            secrets.clear()
            settings.forgetPairing()
            skills.value = emptySet()
            linkState.value = LinkState.Off
            done()
        }
        if (current != null) current.unpair(finish) else finish()
    }

    // The conversation.

    /** The server's `/v1/info` (a minute old at most), then [done] on the main thread. */
    fun serverInfo(done: (ServerInfo?) -> Unit) {
        val fresh = info?.takeIf { System.currentTimeMillis() - infoAt < 60_000 }
        if (fresh != null) return done(fresh)
        val server = settings.server
        val token = secrets.token()
        if (server == null || token == null) return done(null)
        thread(name = "ira-info") {
            val got =
                try {
                    Net.get(server.trimEnd('/') + "/v1/info", token).takeIf { it.status == 200 }?.let { ServerInfo.parse(it.body) }
                } catch (_: IOException) {
                    null
                }
            main.post {
                if (got != null) {
                    info = got
                    infoAt = System.currentTimeMillis()
                }
                done(got ?: info)
            }
        }
    }

    /**
     * A typed turn. Over the live call only while one is connected; otherwise, and if that
     * fails, through `/v1/ask/stream`. [done] gets null once Ira has it, else what went wrong:
     * the screen keeps the text so nothing typed is lost.
     */
    fun send(text: String, done: (String?) -> Unit) {
        val current = call.value
        if (current is LiveSession && current.connected) {
            current.send(text) { error -> if (error == null) done(null) else phone(null)?.send(text, done) ?: done(error) }
            return
        }
        val session = phone(null) ?: return done("This phone is not paired with an Ira. Pair it from Settings.")
        session.send(text, done)
    }

    /** New: a fresh conversation, here and on the server. A live call keeps its own. */
    fun newConversation() {
        if (call.value is LiveSession) return
        (call.value as? PhoneSession)?.startOver()
        transcript.clear()
        settings.conversationId = null
    }

    /**
     * The microphone: a live call when the server has one (`/v1/info` live), else the phone's
     * own speech recognition. Called from a screen the person is using.
     */
    fun startVoice(context: android.content.Context) {
        serverInfo { known ->
            if (known?.live == true) {
                ConversationService.start(context)
            } else {
                val notice = if (known != null) LiveSession.NO_LIVE else "Your Ira did not answer just now. Using the phone's own speech recognition."
                phone(notice)?.startListening()
            }
        }
    }

    /** The phone-speech session (typing, and speech the phone recognises): the current one, or a new one. */
    private fun phone(notice: String?): PhoneSession? {
        (call.value as? PhoneSession)?.let {
            it.inform(notice)
            return it
        }
        val server = settings.server ?: return null
        (call.value as? LiveSession)?.end()
        val session =
            PhoneSession(
                context = this,
                server = server,
                token = { secrets.token() },
                conversationId = { settings.conversationId },
                transcript = transcript,
                info = info,
                onConversation = { settings.conversationId = it },
                onEnded = { reason ->
                    ended.value = reason
                    PhoneState.phoneSession = false
                    if (call.value is PhoneSession) call.value = null
                },
                notice = notice,
                onMode = { modes.told(it) },
            )
        ended.value = null
        call.value = session
        // Not a call: it counts as talking to Ira only while the app is on screen, and the
        // screen holds the device link (a typed message must not keep it for good).
        PhoneState.phoneSession = true
        return session
    }

    /** A live call (the foreground service starts it), ending phone-speech mode first. */
    fun startLive(): LiveSession? {
        (call.value as? LiveSession)?.let { return it }
        val server = settings.server ?: return null
        (call.value as? PhoneSession)?.end()
        val session =
            LiveSession(
                context = this,
                server = server,
                token = { secrets.token() },
                conversationId = settings.conversationId,
                transcript = transcript,
                onConversation = { settings.conversationId = it },
                onEnded = { reason, unavailable ->
                    ended.value = reason
                    PhoneState.callOn = false
                    if (call.value is LiveSession) call.value = null
                    release("call")
                    stopService(Intent(this, ConversationService::class.java))
                    if (unavailable) {
                        // No live call on this server: the phone's own speech instead, at once.
                        info = info?.copy(live = false)
                        phone(LiveSession.NO_LIVE)?.startListening()
                    }
                },
                onTurnDone = { modes.turnDone(it) },
            )
        ended.value = null
        call.value = session
        PhoneState.callOn = true
        hold("call")
        session.start()
        return session
    }

    fun endCall() {
        call.value?.end()
    }

    // The device link.

    fun hold(reason: String) {
        main.removeCallbacks(stopLink)
        holds += reason
        if (!paired) return
        (link ?: buildLink())?.start()
    }

    fun release(reason: String) {
        holds -= reason
        if (holds.isEmpty()) {
            main.removeCallbacks(stopLink)
            main.postDelayed(stopLink, LINGER_MS)
        }
    }

    private fun rebuildLink() {
        link?.release()
        link = null
        if (holds.isNotEmpty()) buildLink()?.start()
    }

    private fun buildLink(): DeviceLink? {
        val server = settings.server ?: return null
        val created =
            DeviceLink(
                server = server,
                path = settings.websocketPath,
                token = { secrets.token() },
                label = settings.label,
                runner = tools,
                onSkills = { on ->
                    settings.skillsOn = on.toSet()
                    skills.value = on.toSet()
                },
                onEvent = ::showEvent,
                onDrop = { drop.onFrame(it) },
                onConnected = {
                    drop.catchUp()
                    modes.returned()
                    feed.refresh() // what was read or answered meanwhile, elsewhere
                },
                onMode = { modes.onMode(it) },
                onSuggestion = { modes.onSuggestion(it) },
                onFeed = { feed.onFrame(it) },
            )
        link = created
        mirror?.cancel()
        mirror = scope.launch { created.status.collect { linkState.value = it } }
        return created
    }

    private fun showEvent(event: DeviceFrame.Event) {
        // A high feed item came as a feed frame just before: its card and notice are made from
        // that (they can be answered, and say nothing on a locked screen).
        if (event.event == FEED_ALERT && feed.active) return
        modes.onEvent(event)
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(EVENTS, "Ira's news", NotificationManager.IMPORTANCE_DEFAULT))
        val open = PendingIntent.getActivity(this, 1, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val notification =
            NotificationCompat.Builder(this, EVENTS)
                .setSmallIcon(R.drawable.ic_ira)
                .setContentTitle(event.title.ifBlank { settings.assistant })
                .setContentText(event.text)
                .setStyle(NotificationCompat.BigTextStyle().bigText(event.text))
                .setContentIntent(open)
                .setAutoCancel(true)
                .apply {
                    // A feed alert's title is its category and section: all a locked screen shows.
                    if (event.event == FEED_ALERT) {
                        setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
                        setPublicVersion(NotificationCompat.Builder(this@IraApp, EVENTS).setSmallIcon(R.drawable.ic_ira).setContentTitle(event.title).build())
                    }
                }
                .build()
        if (PhoneState.has(this, android.Manifest.permission.POST_NOTIFICATIONS)) {
            nm.notify((System.currentTimeMillis() % 100_000).toInt() + 100, notification)
        }
    }

    private companion object {
        const val LINGER_MS = 30_000L
        const val EVENTS = "ira_events"
        const val FEED_ALERT = "feed_alert"
    }
}
