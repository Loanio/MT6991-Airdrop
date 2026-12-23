package com.airdrop.android

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.Send
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.ListItem
import androidx.compose.material3.ListItemDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.airdrop.android.daemon.Hub
import com.airdrop.android.ui.DeviceAvatar
import com.airdrop.android.ui.AirDropTheme

private data class SharedPayload(val uris: List<Uri>, val text: String) {
    val isEmpty: Boolean get() = uris.isEmpty() && text.isBlank()
}

class ShareTargetActivity : ComponentActivity() {
    private val discoveryOwner = "share-sheet"
    private val pending = mutableStateOf(SharedPayload(emptyList(), ""))
    private val selection = ShareSelection()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        refreshShare(intent)
        if (pending.value.isEmpty) { finish(); return }
        Hub.init(this)
        Hub.discover(true, wake = discoveryOwner)
        setContent {
            AirDropTheme {
                val share = pending.value
                val peers by Hub.peers.collectAsStateWithLifecycle()
                val connected by Hub.connected.collectAsStateWithLifecycle()
                // Keep the share UI visible until the user selects a peer or dismisses it.
                Dialog(
                    onDismissRequest = { finish() },
                    properties = DialogProperties(usePlatformDefaultWidth = false),
                ) {
                    Box(Modifier.fillMaxSize()) {
                        Box(Modifier.fillMaxSize().clickable { finish() })
                        Surface(
                            modifier = Modifier.align(Alignment.BottomCenter).fillMaxWidth(),
                            shape = RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp),
                            color = MaterialTheme.colorScheme.surfaceContainerLow,
                        ) {
                            Column(
                                Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).navigationBarsPadding().padding(bottom = 12.dp),
                            ) {
                                Row(
                                    Modifier.fillMaxWidth().padding(horizontal = 24.dp, vertical = 4.dp),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Text(
                                        stringResource(R.string.share_title),
                                        style = MaterialTheme.typography.titleLarge,
                                        modifier = Modifier,
                                    )
                                    TextButton(onClick = { finish() }) { Text(stringResource(R.string.cancel)) }
                                }
                                Spacer(Modifier.height(8.dp))
                                when {
                                    !connected -> {
                                        Surface(
                                            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp),
                                            shape = MaterialTheme.shapes.large,
                                            color = MaterialTheme.colorScheme.errorContainer,
                                        ) {
                                            Text(
                                                stringResource(R.string.share_noradio),
                                                modifier = Modifier.padding(16.dp),
                                                color = MaterialTheme.colorScheme.onErrorContainer,
                                                style = MaterialTheme.typography.bodyMedium,
                                            )
                                        }
                                    }
                                    peers.isEmpty() -> {
                                        Row(
                                            Modifier.fillMaxWidth().padding(horizontal = 24.dp, vertical = 20.dp),
                                            verticalAlignment = Alignment.CenterVertically,
                                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                                        ) {
                                            CircularProgressIndicator(strokeWidth = 3.dp, modifier = Modifier.size(22.dp))
                                            Text(stringResource(R.string.searching), color = MaterialTheme.colorScheme.onSurfaceVariant)
                                        }
                                    }
                                    else -> peers.forEachIndexed { index, p ->
                                        if (index > 0) {
                                            HorizontalDivider(
                                                Modifier.padding(start = 80.dp, end = 16.dp),
                                                color = MaterialTheme.colorScheme.outlineVariant,
                                            )
                                        }
                                        ListItem(
                                            modifier = Modifier.clickable {
                                                if (selection.select { Hub.send(p.mac, share.uris, share.text) }) finish()
                                            },
                                            leadingContent = { DeviceAvatar(p.model, p.mac) },
                                            headlineContent = {
                                                Text(p.name, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                            },
                                            supportingContent = {
                                                Text(
                                                    p.model.ifBlank { stringResource(R.string.apple_device) },
                                                    maxLines = 1,
                                                    overflow = TextOverflow.Ellipsis,
                                                )
                                            },
                                            trailingContent = {
                                                Icon(
                                                    Icons.AutoMirrored.Rounded.Send,
                                                    stringResource(R.string.send),
                                                    tint = MaterialTheme.colorScheme.primary,
                                                )
                                            },
                                            colors = ListItemDefaults.colors(containerColor = Color.Transparent),
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        selection.reset()
        refreshShare(intent)
        if (pending.value.isEmpty) { finish(); return }
        Hub.discover(true, wake = discoveryOwner)
    }

    override fun onDestroy() {
        Hub.discover(false, wake = discoveryOwner)
        super.onDestroy()
    }

    private fun refreshShare(intent: Intent) {
        pending.value = SharedPayload(
            uris = sharedUris(intent),
            text = intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString().orEmpty(),
        )
    }

    @Suppress("DEPRECATION")
    private fun sharedUris(intent: Intent): List<Uri> {
        val uris = LinkedHashSet<Uri>()
        when (intent.action) {
            Intent.ACTION_SEND_MULTIPLE ->
                intent.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM)?.let { uris.addAll(it) }
            Intent.ACTION_SEND ->
                intent.getParcelableExtra<Uri>(Intent.EXTRA_STREAM)?.let { uris.add(it) }
        }
        intent.data?.let { uris.add(it) }
        intent.clipData?.let { clip ->
            for (index in 0 until clip.itemCount) clip.getItemAt(index).uri?.let { uris.add(it) }
        }
        return uris.toList()
    }
}
