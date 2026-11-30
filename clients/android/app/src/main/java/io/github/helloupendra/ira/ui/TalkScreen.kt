package io.github.helloupendra.ira.ui

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.isImeVisible
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBars
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFontFamilyResolver
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import io.github.helloupendra.ira.IraApp
import io.github.helloupendra.ira.R
import io.github.helloupendra.ira.approvals.DeviceKey
import io.github.helloupendra.ira.approvals.Fingerprint
import io.github.helloupendra.ira.core.Actions
import io.github.helloupendra.ira.core.Approvals
import io.github.helloupendra.ira.core.Checklist
import io.github.helloupendra.ira.core.Feed
import io.github.helloupendra.ira.core.IraMode
import io.github.helloupendra.ira.core.Now
import io.github.helloupendra.ira.core.Permissions
import io.github.helloupendra.ira.core.Reports
import io.github.helloupendra.ira.net.Net
import io.github.helloupendra.ira.tools.PhoneState
import io.github.helloupendra.ira.voice.CallStatus
import io.github.helloupendra.ira.voice.CallUi
import io.github.helloupendra.ira.voice.PhoneSession
import io.github.helloupendra.ira.voice.TalkMode
import io.github.helloupendra.ira.voice.Transcript
import io.github.helloupendra.ira.voice.Turn
import kotlin.math.min
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * The talk screen, in Ira's mode (docs/design/modes.md): Sukoon, Kaam or Market. One stage
 * holds Ira's object, the mode's paper and its content; the switcher at the foot changes the
 * mode, and a change plays as the object changing shape, never as a new screen. Everything
 * the talk screen did before stays: the microphone and typing, the conversation and Report,
 * approvals with their PIN, Drop, Skills, Settings and the setup checklist.
 */
@Composable
fun TalkScreen(app: IraApp, talkRequests: Int, onSkills: () -> Unit, onSettings: () -> Unit, onDrop: () -> Unit = {}) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val session by app.session.collectAsState()
    val idle = remember { MutableStateFlow(CallUi(status = CallStatus.Off, assistant = app.settings.assistant)) }
    val live by (session?.ui ?: idle).collectAsState()
    val endedWhy by app.lastEnded.collectAsState()
    val ui = if (session == null) live.copy(notice = endedWhy) else live
    val link by app.deviceStatus.collectAsState()
    var disclose by remember { mutableStateOf<Boolean?>(null) } // null: closed; true: then start a call
    var micRefused by remember { mutableStateOf(false) }
    var notificationsRefused by remember { mutableStateOf(false) }
    var typed by remember { mutableStateOf("") }
    var sending by remember { mutableStateOf(false) }
    var sendError by remember { mutableStateOf<String?>(null) }
    val lines by app.transcript.lines.collectAsState()
    val dropItems by app.drop.items.collectAsState()
    var devices by remember { mutableStateOf<List<Now.Device>?>(null) }
    var confirming by remember { mutableStateOf(false) }
    // What happened to the last action, shown once its card is gone: (title, short result).
    var result by remember { mutableStateOf<Pair<String, String?>?>(null) }
    var refresh by remember { mutableIntStateOf(0) }
    var reporting by remember { mutableStateOf<Transcript.Line?>(null) }
    val server = app.settings.server.orEmpty().removePrefix("https://").removePrefix("http://")
    LifecycleResumeEffect(Unit) {
        refresh++
        app.refreshApprovals()
        // The feed: read again on coming back; what is open is read while it shows.
        app.feed.screen(true)
        app.feed.refresh()
        onPauseOrDispose { app.feed.screen(false) }
    }
    val feedCategories by app.feed.categories.collectAsState()
    val feedTimeline by app.feed.timeline.collectAsState()
    val feed = feedCategories?.takeIf { it.isNotEmpty() }?.let { FeedView(it, feedTimeline) }
    val place = feed?.place
    // Back from a category goes to Chat.
    BackHandler(enabled = place != null) { app.feed.open(null) }
    // Which of the person's devices are on, for Now; none shown when it can't be read.
    LaunchedEffect(refresh) {
        devices =
            withContext(Dispatchers.IO) {
                val base = app.settings.server ?: return@withContext null
                val token = app.secrets.token() ?: return@withContext null
                runCatching { Net.get(base.trimEnd('/') + Now.DEVICES_PATH, token) }.getOrNull()
                    ?.takeIf { it.status == 200 }?.let { Now.devices(it.body) }
            }
    }

    var callAfterGrant by remember { mutableStateOf(false) }
    val micPermission =
        rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            refresh++
            micRefused = !granted
            if (granted && callAfterGrant) app.startVoice(context)
        }
    val notificationPermission =
        rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            refresh++
            notificationsRefused = !granted
        }

    fun hasMic() = context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    /** The microphone, asked for right after Ira's own explanation; [call] starts a call too. */
    fun microphone(call: Boolean) {
        callAfterGrant = call
        when {
            !app.settings.micDisclosureAccepted -> disclose = call
            hasMic() -> if (call) app.startVoice(context)
            micRefused -> openAppSettings(context)
            else -> micPermission.launch(Manifest.permission.RECORD_AUDIO)
        }
    }

    fun talk() = microphone(call = true)

    // The assistant gesture opened Ira: start listening at once.
    LaunchedEffect(talkRequests) { if (talkRequests > 0 && session?.ui?.value?.listening != true) talk() }

    val skillsOn by app.skillsOn.collectAsState()
    val facts =
        remember(refresh, skillsOn) {
            val state = app.tools.gateState()
            Checklist.Facts(
                microphone = hasMic(),
                notifications = if (Build.VERSION.SDK_INT >= 33) PhoneState.has(context, Permissions.POST_NOTIFICATIONS) else null,
                assistant = state.assistantRole,
                skillsOnServer = skillsOn,
                skillsWaitingOnPhone = skillsWaitingOnPhone(app, state, skillsOn),
            )
        }
    var checklistHidden by remember { mutableStateOf(app.settings.checklistHidden) }

    // The round button: talk, stop Ira speaking, stop listening, or end the call.
    val talkTap: () -> Unit = {
        val current = session
        when {
            current == null || !ui.listening -> talk()
            ui.status == CallStatus.Speaking -> current.stopIra()
            current is PhoneSession -> current.stopListening()
            else -> app.endCall()
        }
    }

    // This phone's approval window, counted down here and stoppable.
    val approvals by app.approvals.collectAsState()
    var now by remember { mutableLongStateOf(System.currentTimeMillis() / 1000) }
    val window = approvals?.forDevice(app.settings.deviceId, now.toDouble())
    LaunchedEffect(window?.id, window?.expiresAt) {
        while (window != null && window.expiresAt > now) {
            delay(15_000)
            now = System.currentTimeMillis() / 1000
        }
    }

    val card = ui.action
    // Only the newest pending action is shown: a new one replaces the card and any result.
    LaunchedEffect(card?.id) {
        if (card == null) return@LaunchedEffect
        result = null
        val seconds = card.expiresIn ?: return@LaunchedEffect
        delay(seconds * 1000L)
        if (session?.ui?.value?.action?.id == card.id) {
            session?.dismissAction()
            result = "That request expired" to "Ask Ira again."
        }
    }
    val approval =
        if (card == null) {
            null
        } else {
            key(card.id) {
                // The PIN's outcome belongs to this card only.
                var outcome by remember(card.id) { mutableStateOf<String?>(null) }
                // An answer that ended the action: never a stale card; what happened shows instead.
                val settle = { confirmed: Actions.Outcome ->
                    if (confirmed.done) {
                        if (session?.ui?.value?.action?.id == card.id) session?.dismissAction()
                        if (Approvals.covered(card.tool)) app.refreshApprovals()
                        val title = if (confirmed.status == "executed") "Done: ${confirmed.message}" else confirmed.message
                        result = title to confirmed.detail
                        session?.note(listOfNotNull(title, confirmed.detail).joinToString(" "))
                        // Ira carries on after the action: her answer as her next message, unless
                        // the open live call already spoke it as its own turn.
                        val reply = confirmed.reply
                        if (reply != null && !confirmed.continuedInCall) {
                            app.transcript.add(Transcript.Line("reply:${card.id}", true, reply, messageId = confirmed.replyMessageId))
                        }
                    } else {
                        outcome = confirmed.message
                    }
                }
                val answer = { yes: Boolean ->
                    confirming = true
                    outcome = null
                    scope.launch {
                        val answered =
                            withContext(Dispatchers.IO) {
                                Actions.answer(app.settings.server.orEmpty(), app.secrets.token().orEmpty(), card.id, yes, Net.post)
                            }
                        confirming = false
                        settle(answered)
                    }
                }
                val activity = context as? android.app.Activity
                val fingerprint =
                    if (Approvals.FINGERPRINT && card.needsPin && activity != null && app.settings.approvalsEnrolled && DeviceKey.exists()) {
                        fingerprint@{
                            // The server signs the same bytes: the action, the summary shown, its expiry.
                            val expiresAt = card.expiresAt ?: (System.currentTimeMillis() / 1000 + (card.expiresIn ?: 120))
                            val payload =
                                runCatching { Approvals.payload(card.id, card.summary, expiresAt) }.getOrNull()
                            if (payload == null) {
                                outcome = "Your Ira sent this card in a form the phone can't sign."
                                return@fingerprint
                            }
                            Fingerprint.approve(activity, card.summary, payload) { signature, problem ->
                                if (signature == null) {
                                    outcome = problem
                                } else {
                                    confirming = true
                                    scope.launch {
                                        val confirmed = withContext(Dispatchers.IO) { app.confirmWithKey(card.id, signature) }
                                        confirming = false
                                        if (confirmed.done) {
                                            if (session?.ui?.value?.action?.id == card.id) session?.dismissAction()
                                            result = "Done: ${confirmed.message}" to confirmed.detail
                                            app.refreshApprovals()
                                        } else {
                                            outcome = confirmed.message
                                        }
                                    }
                                }
                            }
                        }
                    } else {
                        null
                    }
                ApprovalView(
                    card = card,
                    busy = confirming,
                    outcome = outcome,
                    onYes = { answer(true) },
                    onNo = { answer(false) },
                    onPin = { pin ->
                        confirming = true
                        outcome = null
                        scope.launch {
                            val confirmed =
                                withContext(Dispatchers.IO) {
                                    Actions.confirm(app.settings.server.orEmpty(), app.secrets.token().orEmpty(), card.id, pin, Net.post)
                                }
                            confirming = false
                            settle(confirmed)
                        }
                    },
                    onDismiss = { session?.dismissAction() },
                    onFingerprint = fingerprint,
                )
            }
        }

    fun send() {
        val text = typed.trim()
        if (text.isEmpty() || sending) return
        sending = true
        sendError = null
        // Inside a category the question goes to that category's own conversation.
        val ask: (String, (String?) -> Unit) -> Unit = if (place != null) app.feed::ask else app::send
        ask(text) { error ->
            sending = false
            if (error == null) {
                // Ira has it: clear the field, unless the person typed on meanwhile.
                if (typed.trim() == text) typed = ""
            } else {
                sendError = error
            }
        }
    }

    // The mode on screen, and the stage that plays the change between modes.
    val mode by app.modes.mode.collectAsState()
    val urgent by app.modes.urgent.collectAsState()
    val suggestion by app.modes.suggestion.collectAsState()
    val market by app.modes.market.collectAsState()
    val stage = remember { ModeStage(mode) }
    LaunchedEffect(mode) { stage.go(mode, lessMotion(context)) }
    val warmth by animateFloatAsState(if (urgent != null) 1f else 0f, tween(400), label = "warm")
    stage.warm = urgent != null
    // The object moves with the voice: the person's while Ira listens, a steady level while she speaks.
    stage.targetLevel =
        when {
            !ui.listening || ui.status == CallStatus.Ended -> 0f
            ui.status == CallStatus.Speaking -> 0.4f
            else -> min(ui.level * 10f, 1f)
        }
    StageClock(stage)
    // Kaam's and Market's mono font, loaded before the first change needs it.
    val fonts = LocalFontFamilyResolver.current
    LaunchedEffect(Unit) { runCatching { fonts.preload(IraMono) } }
    // Market's prices: asked for only while Market is on screen and the screen is in front.
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val pricing = mode == IraMode.MARKET && lifecycle.isAtLeast(Lifecycle.State.RESUMED)
    LaunchedEffect(pricing) {
        if (!pricing) return@LaunchedEffect
        while (true) delay(withContext(Dispatchers.IO) { app.modes.pollMarket() })
    }

    var setupOpen by remember { mutableStateOf(false) }
    BackHandler(enabled = setupOpen) { setupOpen = false }
    val turns = remember(lines) { Turn.of(lines) }
    val setup = !checklistHidden && !Checklist.complete(facts) && !ui.listening
    val steps = Checklist.steps(facts)
    val view =
        TalkView(
            ui = ui,
            turns = turns,
            link = link,
            device = app.settings.label,
            now = Now.cards(dropItems.firstOrNull(), devices),
            setup = if (setup) steps.count { it.done } to steps.size else null,
            window = if (Approvals.WINDOW && window != null) Approvals.banner(window.secondsLeft(now.toDouble())) else null,
            approval = approval,
            result = if (card == null) result else null,
            urgent = urgent,
            suggestion = suggestion,
            market = market,
            canNew = (lines.isNotEmpty() || ui.step != null) && !(ui.mode == TalkMode.LIVE && ui.status != CallStatus.Ended),
            feed = feed,
        )
    val handlers =
        TalkHandlers(
            onNew = app::newConversation,
            onDrop = onDrop,
            onSkills = onSkills,
            onSettings = onSettings,
            onSetup = { setupOpen = true },
            onWindowStop = { window?.let { app.stopApproval(it.id) } },
            onReport = { reporting = it },
            onStop = { session?.stopIra() },
            onCancel = { app.endCall() },
            onOpenAppSettings = { openAppSettings(context) },
            onResultClose = { result = null },
            // A high feed item is answered by any of its buttons, on every device.
            onUrgentOk = {
                urgent?.feed?.let { app.feed.ack(it.id) }
                app.modes.dismissUrgent()
            },
            onUrgentMarket = {
                urgent?.feed?.let { app.feed.ack(it.id) }
                app.modes.dismissUrgent()
                app.modes.choose(IraMode.MARKET)
            },
            onSuggestion = { yes, daily -> suggestion?.let { app.modes.answer(it, yes, daily) } },
            onUrgentOpen = {
                urgent?.feed?.let {
                    app.feed.ack(it.id)
                    app.feed.open(Feed.Place(it.category))
                }
                app.modes.dismissUrgent()
            },
            onPlace = { app.feed.open(it) },
            onAck = { app.feed.ack(it) },
            onOlder = { app.feed.older() },
            onRetry = { app.feed.retry() },
        )

    Box(Modifier.fillMaxSize()) {
        TalkStage(stage, view, handlers, { warmth }) {
            val active = ui.listening && ui.status != CallStatus.Ended
            Foot(
                stage = stage,
                mode = mode,
                ui = ui,
                notice = ui.notice,
                sendError = sendError,
                onRetry = { send() },
                typed = typed,
                onTyped = {
                    typed = it
                    sendError = null
                },
                micIcon = if (active) R.drawable.ic_stop else R.drawable.ic_mic,
                micLabel =
                    when {
                        !active -> "Talk: talk to Ira"
                        ui.status == CallStatus.Speaking -> "Stop: talk to Ira"
                        else -> "End: talk to Ira"
                    },
                // Talking goes on in Chat, where the call's words show.
                onMic = {
                    if (place != null) app.feed.open(null)
                    talkTap()
                },
                onSend = { send() },
                sending = sending,
                onPick = { app.modes.choose(it) },
                place = place,
            )
        }
        if (setupOpen && setup) {
            CompositionLocalProvider(LocalPresence provides presenceFor(mode)) {
                Box(
                    Modifier
                        .fillMaxSize()
                        .background(Color.Black.copy(alpha = 0.45f))
                        .clickable(interactionSource = remember { MutableInteractionSource() }, indication = null) { setupOpen = false }
                        .windowInsetsPadding(WindowInsets.safeDrawing),
                ) {
                    Box(Modifier.padding(horizontal = 8.dp, vertical = 12.dp).clip(RoundedCornerShape(18.dp)).background(presenceFor(mode).bg)) {
                        ChecklistCard(
                            steps = steps,
                            refused = { action ->
                                (action == Checklist.Action.ALLOW_MICROPHONE && micRefused) ||
                                    (action == Checklist.Action.ALLOW_NOTIFICATIONS && notificationsRefused)
                            },
                            onAction = { action ->
                                when (action) {
                                    Checklist.Action.ALLOW_MICROPHONE -> microphone(call = false)
                                    Checklist.Action.ALLOW_NOTIFICATIONS ->
                                        if (notificationsRefused || Build.VERSION.SDK_INT < 33) {
                                            openNotificationSettings(context)
                                        } else {
                                            notificationPermission.launch(Permissions.POST_NOTIFICATIONS)
                                        }
                                    Checklist.Action.OPEN_ASSISTANT_SETTINGS -> openAssistantSettings(context)
                                    Checklist.Action.OPEN_YOUR_IRA -> open(context, app.settings.server.orEmpty())
                                    Checklist.Action.OPEN_SKILLS -> onSkills()
                                }
                            },
                            onHide = {
                                checklistHidden = true
                                app.settings.checklistHidden = true
                                setupOpen = false
                            },
                        )
                    }
                }
            }
        }
    }

    reporting?.let { line ->
        ReportDialog(
            line = line,
            onSend = { reason, note, done ->
                scope.launch {
                    val result =
                        withContext(Dispatchers.IO) {
                            Reports.send(app.settings.server.orEmpty(), app.secrets.token().orEmpty(), line.messageId ?: 0, reason, note, Net.post)
                        }
                    done(result)
                }
            },
            onClose = { reporting = null },
        )
    }

    disclose?.let { thenCall ->
        AlertDialog(
            onDismissRequest = { disclose = null },
            title = { Text(Disclosures.MIC_TITLE) },
            text = { Text(Disclosures.mic(server)) },
            confirmButton = {
                TextButton(onClick = {
                    disclose = null
                    app.settings.micDisclosureAccepted = true
                    microphone(call = thenCall)
                }) { Text("Agree") }
            },
            dismissButton = { TextButton(onClick = { disclose = null }) { Text("Not now") } },
        )
    }
}

/**
 * The stage: the papers, the content of the mode on screen (and, during a change, of the mode
 * it leaves), Market's brackets, the [foot] under them, and Ira's object over all of it.
 */
@Composable
fun TalkStage(stage: ModeStage, view: TalkView, handlers: TalkHandlers, warmth: () -> Float, foot: @Composable () -> Unit) {
    Box(Modifier.fillMaxSize()) {
        Papers(stage, warmth)
        Column(Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.safeDrawing)) {
            Box(Modifier.weight(1f).fillMaxWidth()) {
                val layers = if (stage.changing) listOf(stage.from, stage.to) else listOf(stage.to)
                for (layer in layers) {
                    key(layer) {
                        val role =
                            when {
                                !stage.changing -> LayerRole.REST
                                layer == stage.to -> LayerRole.IN
                                else -> LayerRole.OUT
                            }
                        CompositionLocalProvider(LocalPresence provides presenceFor(layer)) {
                            Box(Modifier.fillMaxSize().then(if (role == LayerRole.OUT) Modifier.takeNoTouches() else Modifier)) {
                                // A category open takes the place of the mode's conversation, in the mode's look.
                                if (view.feed?.place != null) {
                                    FeedLayer(stage, role, layer, view, handlers)
                                } else {
                                    when (layer) {
                                        IraMode.SUKOON -> SukoonLayer(stage, role, view, handlers)
                                        IraMode.KAAM -> KaamLayer(stage, role, view, handlers)
                                        IraMode.MARKET -> MarketLayer(stage, role, view, handlers)
                                    }
                                }
                            }
                        }
                    }
                }
            }
            foot()
        }
        // Market's corner brackets frame the whole screen, and come and go with its content.
        val brackets = if (stage.to == IraMode.MARKET) LayerRole.IN else if (stage.from == IraMode.MARKET && stage.changing) LayerRole.OUT else null
        if (brackets != null) {
            MarketBrackets(Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.systemBars).block(stage, if (stage.changing) brackets else LayerRole.REST, 0, move = false))
        }
        StageObject(stage)
    }
}

/** Touches go nowhere: the content of the mode a change is leaving. */
private fun Modifier.takeNoTouches(): Modifier =
    pointerInput(Unit) {
        awaitPointerEventScope {
            while (true) awaitPointerEvent(PointerEventPass.Initial).changes.forEach { it.consume() }
        }
    }

/**
 * The foot of every mode: a notice or a failed send, the ask bar, and the switcher. Its
 * colours follow the new paper as it spreads (the design's switcher ink).
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun Foot(
    stage: ModeStage,
    mode: IraMode,
    ui: CallUi,
    notice: String?,
    sendError: String?,
    onRetry: () -> Unit,
    typed: String,
    onTyped: (String) -> Unit,
    micIcon: Int,
    micLabel: String,
    onMic: () -> Unit,
    onSend: () -> Unit,
    sending: Boolean,
    onPick: (IraMode) -> Unit,
    /** The feed category on screen: the field asks about it, and Ira's object rests at its end. */
    place: Feed.Place? = null,
) {
    // The foot is the last part the new paper reaches: it takes the new look once the paper is nearly there.
    val b = stage.paper().toFloat()
    val from = if (stage.changing) stage.from else mode
    val look = if (b < 0.8f) from else stage.to
    val ink = mixColor(ModeLook.ink(from), ModeLook.ink(stage.to), ((b - 0.5f) / 0.4f).coerceIn(0f, 1f))
    val alert = presenceFor(look).down
    val font = if (look == IraMode.KAAM) IraMono else null
    Column(Modifier.fillMaxWidth()) {
        notice?.let { Text(it, color = alert, fontSize = 14.sp, fontFamily = font, modifier = Modifier.padding(horizontal = 22.dp, vertical = 4.dp)) }
        sendError?.let { error ->
            Row(Modifier.fillMaxWidth().padding(horizontal = 22.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(error, color = alert, fontSize = 14.sp, fontFamily = font, modifier = Modifier.weight(1f))
                Text(
                    "Retry",
                    color = ink,
                    fontSize = 14.sp,
                    fontWeight = FontWeight.SemiBold,
                    fontFamily = font,
                    modifier = Modifier.clip(RoundedCornerShape(8.dp)).clickable(enabled = !sending, onClick = onRetry).padding(10.dp),
                )
            }
        }
        ModeAsk(
            style = askStyle(look),
            value = typed,
            onValueChange = onTyped,
            placeholder =
                when {
                    place != null -> askAbout(look, place)
                    look == IraMode.KAAM -> "ask ${ui.assistant.lowercase()} anything"
                    else -> "Ask ${ui.assistant} anything, or just start talking…"
                },
            micIcon = painterResource(micIcon),
            micLabel = micLabel,
            onMic = onMic,
            onSend = onSend,
            sending = sending,
            modifier = Modifier.fillMaxWidth().padding(start = 16.dp, end = 16.dp, top = 8.dp, bottom = 10.dp),
            trailing = if (place != null) ({ FieldObject(stage, micLabel, onMic) }) else null,
        )
        // While the keyboard is up the switcher steps aside, for the words.
        if (!WindowInsets.isImeVisible) ModeSwitcher(stage.to, ink, onPick, Modifier.align(Alignment.CenterHorizontally).padding(bottom = 8.dp))
    }
}

@Composable
private fun ChecklistCard(
    steps: List<Checklist.Step>,
    refused: (Checklist.Action) -> Boolean,
    onAction: (Checklist.Action) -> Unit,
    onHide: () -> Unit,
) {
    val colors = Presence.colors
    // At most about half a phone's height: its steps scroll inside, so the ask pill stays in view.
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp).heightIn(max = 380.dp).presenceCard(colors, radius = 16.dp)) {
        Row(Modifier.padding(start = 16.dp, end = 8.dp, top = 8.dp, bottom = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Get Ira ready", fontSize = 16.sp, fontWeight = FontWeight.SemiBold, color = colors.ink)
                Text("${steps.count { it.done }} of ${steps.size} done", fontSize = 12.sp, color = colors.muted)
            }
            TextButton(onClick = onHide) { Text("Hide", color = colors.muted) }
        }
        Column(Modifier.verticalScroll(rememberScrollState())) {
        for (step in steps) {
            Hairline()
            Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp), verticalAlignment = Alignment.Top, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                StepMark(step.done)
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(step.title, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, color = if (step.done) colors.muted else colors.ink)
                    if (!step.done) {
                        Text(step.detail, fontSize = 13.sp, lineHeight = 18.sp, color = colors.muted)
                        Box(Modifier.padding(top = 6.dp)) {
                            PillButton(if (refused(step.action)) "Open settings" else step.button, { onAction(step.action) }, compact = true)
                        }
                        if (refused(step.action)) {
                            Text(
                                "Android remembers your earlier No. In the settings that open, choose Permissions (or Notifications) and allow it for Ira.",
                                fontSize = 12.sp,
                                lineHeight = 17.sp,
                                color = colors.muted,
                            )
                        }
                    }
                }
            }
        }
        }
    }
}

/** A step's mark: a hollow ring to do, a filled green dot with a tick when done. */
@Composable
private fun StepMark(done: Boolean) {
    val colors = Presence.colors
    Box(
        Modifier
            .padding(top = 1.dp)
            .size(20.dp)
            .clip(CircleShape)
            .background(if (done) colors.greenDeep else Color.Transparent)
            .border(BorderStroke(1.5.dp, if (done) colors.greenDeep else colors.faint), CircleShape),
        contentAlignment = Alignment.Center,
    ) {
        if (done) Text("✓", fontSize = 12.sp, fontWeight = FontWeight.Bold, color = Color.White)
    }
}

/** Report one of Ira's answers: a reason, an optional note, then send. */
@Composable
private fun ReportDialog(line: Transcript.Line, onSend: (reason: String, note: String, done: (Reports.Result) -> Unit) -> Unit, onClose: () -> Unit) {
    var reason by remember(line.messageId) { mutableStateOf<String?>(null) }
    var note by remember(line.messageId) { mutableStateOf("") }
    var busy by remember(line.messageId) { mutableStateOf(false) }
    var result by remember(line.messageId) { mutableStateOf<Reports.Result?>(null) }
    AlertDialog(
        onDismissRequest = { if (!busy) onClose() },
        title = { Text("Report this answer") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(
                    "\"${line.text.take(140)}${if (line.text.length > 140) "…" else ""}\"",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                val done = result
                if (done?.ok == true) {
                    Text(done.message, color = MaterialTheme.colorScheme.primary)
                } else {
                    Text("What is wrong with it?", fontWeight = FontWeight.SemiBold)
                    for ((value, label) in Reports.REASONS) {
                        Row(
                            Modifier.fillMaxWidth().selectable(selected = reason == value, onClick = { reason = value }, role = Role.RadioButton),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            RadioButton(selected = reason == value, onClick = null)
                            Text(label, modifier = Modifier.padding(start = 8.dp))
                        }
                    }
                    OutlinedTextField(
                        value = note,
                        onValueChange = { note = it.take(Reports.MAX_NOTE) },
                        label = { Text("A note (optional)") },
                        maxLines = 4,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Text(
                        "The report goes to your Ira's owner with this answer. Nothing else is sent.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    done?.let { Text(it.message, color = MaterialTheme.colorScheme.error) }
                }
            }
        },
        confirmButton = {
            if (result?.ok == true) {
                TextButton(onClick = onClose) { Text("Close") }
            } else {
                TextButton(
                    enabled = reason != null && !busy,
                    onClick = {
                        busy = true
                        onSend(reason!!, note) {
                            busy = false
                            result = it
                        }
                    },
                ) { Text(if (busy) "Sending..." else "Send") }
            }
        },
        dismissButton = { if (result?.ok != true) TextButton(onClick = onClose, enabled = !busy) { Text("Cancel") } },
    )
}
