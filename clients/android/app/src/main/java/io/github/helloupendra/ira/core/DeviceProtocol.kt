package io.github.helloupendra.ira.core

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject

/**
 * The device WebSocket (`docs/devices.md`): `GET /v1/devices/ws` with the device token.
 * The phone says hello with the tools it offers, answers each `call` with a `result`
 * carrying the same id, and pings every 30 seconds.
 */
object DeviceProtocol {
    const val PATH = "/v1/devices/ws"
    const val PING_SECONDS = 30.0
    const val SILENCE_SECONDS = 90.0
    const val CALL_SECONDS = 25.0
    const val MAX_IN_FLIGHT = 4
    const val MAX_TOOLS = 30
    const val MAX_FRAME_BYTES = 1024 * 1024

    private val TOOL_NAME = Regex("^[a-z][a-z0-9_]{2,40}$")
    private val SKILL_NAME = Regex("^[a-z][a-z0-9_]{1,30}$")

    fun hello(label: String, version: String, tools: List<ToolSpec>): String {
        require(tools.size <= MAX_TOOLS) { "a device offers $MAX_TOOLS tools at most" }
        return buildJsonObject {
            put("type", JsonPrimitive("hello"))
            put("kind", JsonPrimitive(Pairing.KIND))
            put("label", JsonPrimitive(label))
            put("version", JsonPrimitive(version))
            put("tools", JsonArray(tools.map { it.toJson() }))
        }.toString()
    }

    fun result(id: String, content: JsonElement): String =
        buildJsonObject {
            put("type", JsonPrimitive("result"))
            put("id", JsonPrimitive(id))
            put("ok", JsonPrimitive(true))
            put("content", content)
        }.toString()

    fun failure(id: String, error: String): String =
        buildJsonObject {
            put("type", JsonPrimitive("result"))
            put("id", JsonPrimitive(id))
            put("ok", JsonPrimitive(false))
            put("error", JsonPrimitive(error.take(500)))
        }.toString()

    fun ping(): String = """{"type":"ping"}"""

    fun pong(): String = """{"type":"pong"}"""

    fun parse(text: String): DeviceFrame {
        val m = parseObject(text) ?: return DeviceFrame.Unknown("not a JSON object")
        return when (val type = m.string("type")) {
            "welcome" ->
                DeviceFrame.Welcome(
                    deviceId = m.int("deviceId"),
                    label = m.string("label").orEmpty(),
                    skills = m.strings("skills"),
                    assistant = m.string("assistant") ?: "Ira",
                    wakePhrase = m.string("wakePhrase"),
                )
            "call" -> {
                val id = m.string("id")
                val tool = m.string("tool")
                if (id.isNullOrEmpty() || tool.isNullOrEmpty()) {
                    DeviceFrame.Unknown("a call without an id or a tool")
                } else {
                    DeviceFrame.Call(id, tool, m.obj("args") ?: JsonObject(emptyMap()), here = m.bool("here") == true)
                }
            }
            "skills" -> DeviceFrame.Skills(m.strings("skills"))
            "event" ->
                DeviceFrame.Event(
                    event = m.string("event").orEmpty(),
                    title = m.string("title").orEmpty(),
                    text = m.string("text").orEmpty(),
                    urgent = m.string("urgency") == "urgent",
                    at = m.double("at"),
                )
            "mode" -> Modes.view(m)?.let { DeviceFrame.Mode(it) } ?: DeviceFrame.Unknown("a mode frame without a mode")
            "mode_suggestion" -> {
                val mode = IraMode.from(m.string("mode"))
                val text = m.string("text")
                if (mode == null || text.isNullOrBlank()) {
                    DeviceFrame.Unknown("a mode suggestion without its mode or words")
                } else {
                    DeviceFrame.ModeSuggestion(Modes.Suggestion(mode, text, daily = m.bool("daily") == true))
                }
            }
            "drop" -> {
                val event = m.string("event").orEmpty()
                val item = m.obj("item")?.let { Drop.item(it) }
                val id = m.long("id") ?: item?.id
                if (event == "new" && item != null || event == "deleted" && id != null) {
                    DeviceFrame.Drop(event, item, id ?: 0)
                } else {
                    DeviceFrame.Unknown("a drop frame without its item")
                }
            }
            "feed", "feed_read", "feed_ack" -> FeedFrames.parse(type, m)
            "ping" -> DeviceFrame.Ping
            "pong" -> DeviceFrame.Pong
            "error" -> DeviceFrame.Error(m.string("error") ?: m.string("message") ?: "error")
            else -> DeviceFrame.Unknown("unknown type '${type ?: ""}'")
        }
    }

    /** The rules the server checks in a hello, checked here first (and in tests). */
    fun problems(tools: List<ToolSpec>): List<String> {
        val out = ArrayList<String>()
        if (tools.size > MAX_TOOLS) out += "more than $MAX_TOOLS tools"
        val seen = HashSet<String>()
        for (tool in tools) {
            if (!TOOL_NAME.matches(tool.name)) out += "bad tool name ${tool.name}"
            if (!seen.add(tool.name)) out += "${tool.name} listed twice"
            if (!SKILL_NAME.matches(tool.skill)) out += "${tool.name}: bad skill ${tool.skill}"
            if (tool.tier !in 0..3) out += "${tool.name}: bad tier ${tool.tier}"
            if (tool.description.isBlank() || tool.description.length > 1000) out += "${tool.name}: description"
            if (tool.parameters.toString().length > 8 * 1024) out += "${tool.name}: parameters over 8 KB"
            if (tool.parameters["type"] != JsonPrimitive("object")) out += "${tool.name}: parameters not an object"
        }
        return out
    }
}

sealed interface DeviceFrame {
    data class Welcome(
        val deviceId: Int?,
        val label: String,
        val skills: List<String>,
        val assistant: String,
        val wakePhrase: String?,
    ) : DeviceFrame

    /** [here]: the person asked for it on this phone (not from the Mac or the web). */
    data class Call(val id: String, val tool: String, val args: JsonObject, val here: Boolean = false) : DeviceFrame

    /** The skills switched on for this device changed. */
    data class Skills(val skills: List<String>) : DeviceFrame

    /**
     * An event for this phone's person: shown as a notification. [urgent] (`"urgency":"urgent"`):
     * it also breaks through on the talk screen, in every mode. [at]: when, Unix seconds.
     * [feed]: the high feed item it is about, made here from the `feed` frame, so "Theek hai"
     * answers that item.
     */
    data class Event(
        val event: String,
        val title: String,
        val text: String,
        val urgent: Boolean = false,
        val at: Double? = null,
        val feed: Feed.Item? = null,
    ) : DeviceFrame

    /** A new item in the person's feed; [deliver]: how loudly; [unread]: its category's counts now. */
    data class FeedItem(val item: Feed.Item, val deliver: Feed.Deliver, val unread: Feed.Counts?) : DeviceFrame

    /** A category was read, here or on another client: its counts now. */
    data class FeedRead(val counts: Feed.Counts) : DeviceFrame

    /** A high item was answered ("Theek hai"), here or on another client. */
    data class FeedAck(val id: Long, val counts: Feed.Counts?) : DeviceFrame

    /** The person's mode changed elsewhere (by voice, on another device, or by context): play the switch. */
    data class Mode(val view: Modes.View) : DeviceFrame

    /** Ira suggests a mode ("Market khulne wala hai. Market mode on karun?"), or stepping back after the close. */
    data class ModeSuggestion(val suggestion: Modes.Suggestion) : DeviceFrame

    /** Something new in the person's Drop ([item]), or one deleted ([id]), on another device. */
    data class Drop(val event: String, val item: io.github.helloupendra.ira.core.Drop.Item?, val id: Long) : DeviceFrame

    data object Ping : DeviceFrame

    data object Pong : DeviceFrame

    data class Error(val message: String) : DeviceFrame

    data class Unknown(val why: String) : DeviceFrame
}
