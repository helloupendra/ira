package io.github.helloupendra.ira.ui

import android.content.Intent
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.mutableIntStateOf
import io.github.helloupendra.ira.BuildConfig
import io.github.helloupendra.ira.IraApp
import io.github.helloupendra.ira.core.Feed
import io.github.helloupendra.ira.tools.PhoneState

class MainActivity : ComponentActivity() {
    /** Bumped when the assistant gesture opens Ira: the talk screen starts a call. */
    private val talkRequests = mutableIntStateOf(0)

    /** Bumped when a Drop notification opens Ira: the Drop screen shows. */
    private val dropRequests = mutableIntStateOf(0)

    /** Bumped when a feed notification opens Ira: the talk screen shows, on its category. */
    private val feedRequests = mutableIntStateOf(0)

    /** Between onCreate and the first onResume: the mode was settled in onCreate. */
    private var opening = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // What Ira reads out here (messages, calls, notifications) stays out of screenshots,
        // screen recordings and the app switcher. Debug builds allow them, for store images.
        if (!BuildConfig.DEBUG) window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
        enableEdgeToEdge()
        handle(intent)
        val app = application as IraApp
        // Ira always opens in Sukoon; a window rebuilt from its saved state is not an opening.
        if (savedInstanceState == null) app.modes.opened() else app.modes.returned()
        opening = true
        setContent { IraTheme(app) { IraScreens(app, talkRequests.intValue, dropRequests.intValue, feedRequests.intValue) } }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handle(intent)
    }

    override fun onResume() {
        super.onResume()
        PhoneState.visible = true
        current = java.lang.ref.WeakReference(this)
        // Back from the background: keep the mode on screen, but follow the server if it changed.
        if (!opening) (application as IraApp).modes.returned()
        opening = false
    }

    override fun onPause() {
        PhoneState.visible = false
        super.onPause()
    }

    private fun handle(intent: Intent?) {
        if (intent?.action == ACTION_TALK || intent?.action == Intent.ACTION_ASSIST) talkRequests.intValue++
        if (intent?.action == ACTION_DROP) dropRequests.intValue++
        if (intent?.action == ACTION_FEED) {
            val app = application as IraApp
            val category = intent.getStringExtra(EXTRA_CATEGORY)
            if (!category.isNullOrBlank()) app.feed.open(Feed.Place(category))
            // Dekho answers the high item it opens, as the talk screen's card does.
            val ack = intent.getLongExtra(EXTRA_ACK, -1)
            if (ack >= 0) app.feed.ack(ack)
            feedRequests.intValue++
        }
    }

    companion object {
        const val ACTION_TALK = "io.github.helloupendra.ira.TALK"
        const val ACTION_DROP = "io.github.helloupendra.ira.DROP"
        const val ACTION_FEED = "io.github.helloupendra.ira.FEED"
        const val EXTRA_CATEGORY = "category"
        const val EXTRA_ACK = "ack"

        private var current = java.lang.ref.WeakReference<MainActivity>(null)

        /**
         * Ira steps aside so the app under it is in front again (the screen tools never use
         * Ira's own window). The live call goes on in its service. Call on the main thread.
         */
        fun stepAside(): Boolean = current.get()?.moveTaskToBack(true) ?: false
    }
}
