package io.github.helloupendra.ira.feed

import android.app.KeyguardManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import io.github.helloupendra.ira.IraApp
import io.github.helloupendra.ira.R
import io.github.helloupendra.ira.core.BatchGate
import io.github.helloupendra.ira.core.Feed
import io.github.helloupendra.ira.core.FeedNotice
import io.github.helloupendra.ira.tools.PhoneState
import io.github.helloupendra.ira.ui.MainActivity

/**
 * The feed's notifications, as the server's `deliver` says: `now` notifies (a high item on a
 * louder channel, with Dekho and Theek hai), `batch` notifies silently at most once in fifteen
 * minutes for a category, with a count, and `quiet` posts nothing. They are grouped by
 * category; reading a category on any device clears its notices, and answering a high item
 * clears its own.
 *
 * On a locked screen a notice names the category, the section and "high" only: the item's
 * words are never on it. A notice posted while the phone is locked carries only those words;
 * one posted while it was open is drawn again without its words when the screen goes off,
 * and with them after the unlock. The public version says the same for the system's own
 * lock screen.
 */
class FeedNotifier(private val app: IraApp) {
    private val gate = BatchGate()

    /** What is posted, to draw it again for a locked or an open screen. */
    private sealed interface Posted {
        data class One(val item: Feed.Item, val urgent: Boolean) : Posted

        data class Batch(val category: String, val count: Int) : Posted
    }

    private val posted = LinkedHashMap<Int, Posted>()
    private var channels = false

    /** Screen off: words come off every notice. Unlocked: they come back. */
    fun watchScreen() {
        val filter = IntentFilter(Intent.ACTION_SCREEN_OFF).apply { addAction(Intent.ACTION_USER_PRESENT) }
        ContextCompat.registerReceiver(
            app,
            object : BroadcastReceiver() {
                override fun onReceive(context: Context, intent: Intent) {
                    redraw(locked = intent.action == Intent.ACTION_SCREEN_OFF)
                }
            },
            filter,
            ContextCompat.RECEIVER_NOT_EXPORTED,
        )
    }

    fun arrived(item: Feed.Item, deliver: Feed.Deliver, unread: Int, inFront: Boolean) {
        when (val decision = FeedNotice.decide(deliver, item, unread, inFront, gate, System.currentTimeMillis())) {
            FeedNotice.Decision.None -> Unit
            is FeedNotice.Decision.Alert -> show(itemId(item.id), Posted.One(item, decision.urgent))
            is FeedNotice.Decision.Batch -> show(batchId(decision.category), Posted.Batch(decision.category, decision.count))
        }
    }

    /** A category was read everywhere: its notices go, except high items still waiting. */
    fun read(category: String) {
        gate.reset(category)
        val gone = posted.filter { (_, p) -> p is Posted.Batch && p.category == category || p is Posted.One && p.item.category == category && !p.urgent }.keys
        for (id in gone) cancel(id)
        tidyGroup(category)
    }

    /** A high item was answered, here or elsewhere. */
    fun answered(id: Long) {
        val category = (posted[itemId(id)] as? Posted.One)?.item?.category
        cancel(itemId(id))
        category?.let(::tidyGroup)
    }

    fun clearAll() {
        for (id in posted.keys.toList()) cancel(id)
        posted.clear()
    }

    private fun cancel(id: Int) {
        posted.remove(id)
        manager().cancel(id)
    }

    /** The group's summary goes with the group's last notice. */
    private fun tidyGroup(category: String) {
        val left = posted.values.any { it is Posted.One && it.item.category == category || it is Posted.Batch && it.category == category }
        if (!left) manager().cancel(groupId(category))
    }

    private fun redraw(locked: Boolean) {
        if (posted.isEmpty()) return
        // Only what the person has not swiped away.
        val showing = manager().activeNotifications.mapTo(HashSet()) { it.id }
        for ((id, what) in posted.toList()) {
            if (id in showing) post(id, what, locked) else posted.remove(id)
        }
    }

    private fun show(id: Int, what: Posted) {
        if (!PhoneState.has(app, android.Manifest.permission.POST_NOTIFICATIONS)) return
        posted[id] = what
        post(id, what, locked = app.getSystemService(KeyguardManager::class.java)?.isKeyguardLocked != false)
    }

    /** Drawn again with the same id (screen off, unlock): it never sounds twice. */
    private fun post(id: Int, what: Posted, locked: Boolean) {
        ensureChannels()
        val nm = manager()
        val category = when (what) {
            is Posted.One -> what.item.category
            is Posted.Batch -> what.category
        }
        val notification =
            when (what) {
                is Posted.One -> one(id, what.item, what.urgent, locked)
                is Posted.Batch -> batch(id, what.category, what.count)
            }
        nm.notify(id, notification)
        // The category's summary, which holds its notices together.
        val summary =
            NotificationCompat.Builder(app, if (what is Posted.Batch) QUIET else NOW)
                .setSmallIcon(R.drawable.ic_ira)
                .setContentTitle(category)
                .setGroup(group(category))
                .setGroupSummary(true)
                .setGroupAlertBehavior(NotificationCompat.GROUP_ALERT_CHILDREN)
                .setOnlyAlertOnce(true)
                .setAutoCancel(true)
                .setContentIntent(openIntent(groupId(category), Feed.Place(category), null))
                .build()
        nm.notify(groupId(category), summary)
    }

    private fun one(id: Int, item: Feed.Item, urgent: Boolean, locked: Boolean): Notification {
        val lockLine = FeedNotice.lockLine(item)
        val hidden =
            NotificationCompat.Builder(app, if (urgent) HIGH else NOW)
                .setSmallIcon(R.drawable.ic_ira)
                .setContentTitle(lockLine)
                .build()
        val builder =
            NotificationCompat.Builder(app, if (urgent) HIGH else NOW)
                .setSmallIcon(R.drawable.ic_ira)
                .setSubText(item.section)
                .setWhen((item.at * 1000).toLong())
                .setShowWhen(true)
                .setGroup(group(item.category))
                .setOnlyAlertOnce(true)
                .setAutoCancel(!urgent)
                .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
                .setPublicVersion(hidden)
                .setCategory(if (urgent) NotificationCompat.CATEGORY_ALARM else NotificationCompat.CATEGORY_MESSAGE)
                .setContentIntent(openIntent(id, Feed.Place(item.category), null))
        if (urgent) builder.setColor(0xFFD64545.toInt())
        if (locked) {
            builder.setContentTitle(lockLine)
        } else {
            builder.setContentTitle(item.title.ifBlank { lockLine })
            if (item.body.isNotBlank()) builder.setContentText(item.body).setStyle(NotificationCompat.BigTextStyle().bigText(item.body))
        }
        if (urgent) {
            // Both answer the item, as on the talk screen: Dekho opens it as well.
            builder.addAction(0, "Dekho", openIntent(id + 1, Feed.Place(item.category), item.id))
            builder.addAction(0, "Theek hai", PendingIntent.getBroadcast(app, id, FeedActions.ack(app, item.id), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
        }
        return builder.build()
    }

    private fun batch(id: Int, category: String, count: Int): Notification {
        val hidden = NotificationCompat.Builder(app, QUIET).setSmallIcon(R.drawable.ic_ira).setContentTitle(category).build()
        return NotificationCompat.Builder(app, QUIET)
            .setSmallIcon(R.drawable.ic_ira)
            .setContentTitle(FeedNotice.batchLine(category, count))
            .setGroup(group(category))
            .setOnlyAlertOnce(true)
            .setSilent(true)
            .setAutoCancel(true)
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
            .setPublicVersion(hidden)
            .setContentIntent(openIntent(id, Feed.Place(category), null))
            .build()
    }

    /** Ira, on [place]; [ack]: answer that high item too (Dekho). */
    private fun openIntent(code: Int, place: Feed.Place, ack: Long?): PendingIntent {
        val intent =
            Intent(app, MainActivity::class.java)
                .setAction(MainActivity.ACTION_FEED)
                .putExtra(MainActivity.EXTRA_CATEGORY, place.category)
                .apply { if (ack != null) putExtra(MainActivity.EXTRA_ACK, ack) }
        return PendingIntent.getActivity(app, code, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
    }

    private fun ensureChannels() {
        if (channels) return
        val nm = manager()
        nm.createNotificationChannel(
            NotificationChannel(NOW, "Market and GitHub", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "An item from your own systems, when your mode says it should come at once."
                lockscreenVisibility = Notification.VISIBILITY_PRIVATE
            },
        )
        nm.createNotificationChannel(
            NotificationChannel(QUIET, "Market and GitHub, batched", NotificationManager.IMPORTANCE_LOW).apply {
                description = "A count of new items, at most every fifteen minutes, without a sound."
                lockscreenVisibility = Notification.VISIBILITY_PRIVATE
            },
        )
        nm.createNotificationChannel(
            NotificationChannel(HIGH, "Market and GitHub, high", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "A stop hit, a failed build on main: it waits for Theek hai."
                lockscreenVisibility = Notification.VISIBILITY_PRIVATE
            },
        )
        channels = true
    }

    private fun manager(): NotificationManager = app.getSystemService(NotificationManager::class.java)

    private companion object {
        const val NOW = "ira_feed"
        const val QUIET = "ira_feed_batched"
        const val HIGH = "ira_feed_high"

        /** Ids apart from Ira's news (100 and up) and Drop (200,000 and up). */
        fun itemId(id: Long): Int = 300_000 + ((id % 200_000).toInt() * 2)

        fun batchId(category: String): Int = 800_000 + (category.lowercase().hashCode() and 0xFFFF)

        fun groupId(category: String): Int = 900_000 + (category.lowercase().hashCode() and 0xFFFF)

        fun group(category: String): String = "ira.feed." + category.lowercase()
    }
}

/** A notification's Theek hai: the high item is answered on the server, and its notice goes. */
class FeedActions : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val id = intent.getLongExtra(EXTRA_ID, -1)
        if (id < 0) return
        val app = context.applicationContext as? IraApp ?: return
        val pending = goAsync()
        app.feed.ack(id) { pending.finish() }
    }

    companion object {
        private const val EXTRA_ID = "id"

        fun ack(context: Context, id: Long): Intent = Intent(context, FeedActions::class.java).putExtra(EXTRA_ID, id)
    }
}
