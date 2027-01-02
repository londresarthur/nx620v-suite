package com.nx620v.suite.ui.screens

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowForward
import androidx.compose.material.icons.automirrored.filled.ShowChart
import androidx.compose.material.icons.filled.CellTower
import androidx.compose.material.icons.filled.DeleteOutline
import androidx.compose.material.icons.filled.Download
import androidx.compose.material.icons.filled.GraphicEq
import androidx.compose.material.icons.filled.Memory
import androidx.compose.material.icons.filled.Place
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.RestartAlt
import androidx.compose.material.icons.filled.Router
import androidx.compose.material.icons.filled.SatelliteAlt
import androidx.compose.material.icons.filled.SignalCellularAlt
import androidx.compose.material.icons.filled.Speed
import androidx.compose.material.icons.filled.Wifi
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.nx620v.suite.data.WifiRadioSummary
import com.nx620v.suite.ui.AppUiState
import com.nx620v.suite.ui.Destination
import com.nx620v.suite.ui.MainViewModel
import com.nx620v.suite.ui.components.MetricTile
import com.nx620v.suite.ui.components.MiniSparkline
import com.nx620v.suite.ui.components.ModulationRankTimelineChart
import com.nx620v.suite.ui.components.SectionCard
import com.nx620v.suite.ui.components.SignalSparkline
import com.nx620v.suite.ui.components.StatusPill
import com.nx620v.suite.ui.components.TrafficPulseBars
import com.nx620v.suite.ui.theme.AccentCyan
import com.nx620v.suite.ui.theme.LocalNxSemanticColors
import com.nx620v.suite.ui.theme.SignalFair
import com.nx620v.suite.ui.theme.SignalGood
import com.nx620v.suite.ui.theme.SignalPoor
import com.nx620v.suite.ui.theme.rsrpColor
import com.nx620v.suite.ui.theme.sinrColor
import java.util.Locale
import kotlin.math.roundToInt

private fun fmtBytes(bytes: Long?): String {
    if (bytes == null || bytes < 0L) return "--"
    val kb = 1024.0
    val mb = kb * 1024.0
    val gb = mb * 1024.0
    val tb = gb * 1024.0
    return when {
        bytes >= tb -> String.format(Locale.US, "%.2f TB", bytes / tb)
        bytes >= gb -> String.format(Locale.US, "%.2f GB", bytes / gb)
        bytes >= mb -> String.format(Locale.US, "%.1f MB", bytes / mb)
        bytes >= kb -> String.format(Locale.US, "%.0f KB", bytes / kb)
        else -> "$bytes B"
    }
}

private fun fmtUptime(sec: Long?): String {
    if (sec == null || sec <= 0L) return "--"
    val d = sec / 86400
    val h = (sec % 86400) / 3600
    val m = (sec % 3600) / 60
    return when {
        d > 0 -> "${d}d ${h}h ${m}m"
        h > 0 -> "${h}h ${m}m"
        else -> "${m}m"
    }
}

private fun fmtBw(bw: Double?): String = bw?.let {
    if (it % 1.0 == 0.0) it.toInt().toString() else String.format(Locale.US, "%.1f", it)
}.orEmpty()

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun OverviewScreen(
    state: AppUiState,
    vm: MainViewModel,
    onNavigate: (Destination) -> Unit,
) {
    val context = LocalContext.current
    val sem = LocalNxSemanticColors.current
    val t = state.telemetry
    val serving = t.serving
    val ca = t.ca
    val peakTemp = t.thermals["soc_max"] ?: t.thermals.values.maxOrNull()
    var chartMode by remember { mutableStateOf("rf") }

    val isEndc = ca.isEndc || t.ratActive == 13 || serving?.rat == 13
    val is3g = !isEndc && serving?.rat in setOf(2, 4, 5, 6)
    val primaryRsrp = if (ca.rfRsrp != null && ca.rfRsrp < 0) ca.rfRsrp else serving?.rsrp?.takeIf { it < 0 }
    val primaryRsrq = ca.rfRsrq ?: serving?.rsrq
    val primarySinr = ca.rfSinr ?: serving?.sinr
    val nrPcc = ca.carriers.firstOrNull { it.tech == "NR" && it.isPcc }
    val primaryPci = if (isEndc && nrPcc?.pci != null) nrPcc.pci else serving?.pci
    val primaryArfcn = if (isEndc && nrPcc?.arfcn != null) nrPcc.arfcn else serving?.arfcn
    val bandHeadline = ca.combo.ifBlank { ca.rfBand?.takeIf { it.isNotBlank() } ?: serving?.band ?: t.ratPrefName }
    val techBadge = t.techBadge.takeIf { it != "-" } ?: t.ratActiveName
    val isRegistered = t.ipv4.isNotBlank() || t.reg4g in setOf(1, 5) || t.reg5g in setOf(1, 5)

    val cellScore: Int? = remember(is3g, primaryRsrp, primaryRsrq, primarySinr) {
        if (is3g) {
            val rScore = primaryRsrp?.let { (((it + 115.0) / 45.0) * 100.0).coerceIn(0.0, 100.0) }
            val eScore = primaryRsrq?.let { (((it + 20.0) / 16.0) * 100.0).coerceIn(0.0, 100.0) }
            when {
                rScore != null && eScore != null -> (rScore * 0.65 + eScore * 0.35).roundToInt()
                rScore != null -> rScore.roundToInt()
                eScore != null -> eScore.roundToInt()
                else -> null
            }
        } else {
            val rScore = primaryRsrp?.let { (((it + 125.0) / 50.0) * 100.0).coerceIn(0.0, 100.0) }
            val sScore = primarySinr?.let { (((it + 5.0) / 30.0) * 100.0).coerceIn(0.0, 100.0) }
            when {
                rScore != null && sScore != null -> (rScore * 0.60 + sScore * 0.40).roundToInt()
                rScore != null -> rScore.roundToInt()
                sScore != null -> sScore.roundToInt()
                else -> null
            }
        }
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        if (state.connectionError != null) {
            item {
                Surface(
                    color = MaterialTheme.colorScheme.errorContainer,
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text(
                        text = state.connectionError,
                        color = MaterialTheme.colorScheme.onErrorContainer,
                        style = MaterialTheme.typography.bodySmall,
                        modifier = Modifier.padding(12.dp),
                    )
                }
            }
        }

        // Active Starlink Alert Banner (shown only when active or satellite detected)
        if (t.starlinkActive || t.starlinkDetected) {
            item {
                val bg = if (t.starlinkDetected) sem.successContainer else sem.infoContainer
                val fg = if (t.starlinkDetected) sem.onSuccessContainer else sem.onInfoContainer
                Surface(
                    color = bg,
                    shape = RoundedCornerShape(16.dp),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(
                        modifier = Modifier.padding(14.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Text(
                            text = when {
                                t.starlinkHasIp -> "Starlink Conectado${t.starlinkEnbId?.let { " · eNB $it" }.orEmpty()} (${t.ipv4})"
                                t.starlinkDetected -> "Satélite Starlink${t.starlinkEnbId?.let { " eNB $it" }.orEmpty()} · EARFCN ${t.starlinkEarfcn}"
                                else -> "Caçando Starlink · EARFCN ${t.starlinkEarfcn}"
                            },
                            style = MaterialTheme.typography.titleSmall,
                            fontWeight = FontWeight.Bold,
                            color = fg,
                        )
                        Text(
                            text = if (t.starlinkDetected) {
                                val enbTxt = t.starlinkEnbIds.joinToString(", ").ifBlank { t.starlinkEnbId?.toString() ?: "-" }
                                "eNB: $enbTxt · PCIs: ${t.starlinkPcis.joinToString(", ").ifBlank { "-" }} · RSRP ${t.starlinkBestRsrp?.let { "%.0f".format(Locale.US, it) } ?: "--"} · SINR ${t.starlinkBestSinr?.let { "%.1f".format(Locale.US, it) } ?: "--"}"
                            } else {
                                "PLMN ${t.starlinkPlmn} · mobiledog ${t.mobiledogState}"
                            },
                            style = MaterialTheme.typography.labelSmall,
                            fontFamily = FontFamily.Monospace,
                            color = fg.copy(alpha = 0.88f),
                        )
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Button(
                                onClick = { vm.deactivateStarlink() },
                                enabled = !state.busy,
                            ) { Text("Restaurar") }
                            OutlinedButton(onClick = { onNavigate(Destination.STARLINK) }) {
                                Text("Detalhes")
                            }
                        }
                    }
                }
            }
        }

        // 1. Primary Cellular Card (1:1 with Web Overview Cellular card)
        item {
            val hasIp = t.ipv4.isNotBlank() || t.ipv6.isNotBlank()
            val onlineLabel = when {
                hasIp -> "Online"
                isRegistered -> "Registrado"
                else -> "Sem sinal"
            }
            val onlineColor = when {
                hasIp -> sem.success
                isRegistered -> sem.warning
                else -> SignalPoor
            }
            SectionCard(
                title = serving?.operator?.takeIf { it != "-" } ?: "Celular",
                icon = Icons.Filled.SignalCellularAlt,
                trailing = {
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                        if (t.atStale) StatusPill("AT STALE", sem.warning)
                        if (t.lock.enabled) StatusPill("TRAVA", MaterialTheme.colorScheme.tertiary)
                        StatusPill(onlineLabel, onlineColor)
                    }
                },
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        text = bandHeadline,
                        style = MaterialTheme.typography.titleLarge,
                        fontWeight = FontWeight.Bold,
                        fontFamily = FontFamily.Monospace,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false),
                    )
                    StatusPill(
                        text = techBadge,
                        color = if (isEndc) MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.primary,
                    )
                }

                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    ca.carriers.forEach { car ->
                        val bwTxt = fmtBw(car.dlBwMhz).takeIf { it.isNotEmpty() }?.let { "(${it}M)" }.orEmpty()
                        val ulMark = if (ca.isUlca && car.ulActive) "↑" else ""
                        StatusPill(
                            text = "${car.band}$bwTxt$ulMark",
                            color = if (car.tech == "NR") sem.success else MaterialTheme.colorScheme.primary,
                        )
                    }
                    ca.totalDlBwMhz?.let { tot ->
                        StatusPill(
                            text = "= ${fmtBw(tot)} MHz${if (ca.carrierCount > 1) " · ${ca.carrierCount}CC" else ""}",
                            color = MaterialTheme.colorScheme.secondary,
                        )
                    }
                    val ulBwTxt = fmtBw(ca.activeUlBwMhz).takeIf { it.isNotEmpty() }?.let { " · ${it}M" }.orEmpty()
                    val ulcaLabel = if (ca.isUlca) {
                        "UL CA ${ca.ulCombo.ifBlank { "${ca.ulCarrierCount.coerceAtLeast(2)}CC" }}$ulBwTxt"
                    } else {
                        "UL CA"
                    }
                    Surface(
                        shape = RoundedCornerShape(999.dp),
                        color = if (ca.isUlca) sem.successContainer else Color.Transparent,
                        border = BorderStroke(
                            1.dp,
                            if (ca.isUlca) sem.success else MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.55f),
                        ),
                    ) {
                        Text(
                            text = ulcaLabel,
                            style = MaterialTheme.typography.labelSmall,
                            fontWeight = FontWeight.Bold,
                            fontFamily = FontFamily.Monospace,
                            color = if (ca.isUlca) {
                                sem.onSuccessContainer
                            } else {
                                MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.45f)
                            },
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp),
                        )
                    }
                }

                val tacFmt = when {
                    serving?.tacDec != null && !serving.tac.isNullOrBlank() -> "${serving.tacDec} · ${serving.tac}"
                    serving?.tacDec != null -> serving.tacDec.toString()
                    !serving?.tac.isNullOrBlank() -> serving.tac
                    else -> "-"
                }
                Text(
                    text = "${if (is3g) "UARFCN" else "ARFCN"} ${primaryArfcn ?: "-"} · ${if (is3g) "PSC" else "PCI"} ${primaryPci ?: "-"} · ${if (is3g) "RNC/CID" else "eNB/gNB"} ${serving?.enbId ?: "-"}/${serving?.sectorId ?: "-"} · ${if (is3g) "LAC" else "TAC"} $tacFmt",
                    style = MaterialTheme.typography.labelSmall,
                    fontFamily = FontFamily.Monospace,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )

                if (isEndc && !ca.anchorBand.isNullOrBlank()) {
                    Surface(
                        shape = RoundedCornerShape(10.dp),
                        color = MaterialTheme.colorScheme.surfaceContainer,
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text(
                            text = buildString {
                                append("Âncora LTE: ${ca.anchorBand}")
                                fmtBw(ca.anchorBwMhz).takeIf { it.isNotEmpty() }?.let { append(" (${it}M)") }
                                ca.anchorPci?.let { append(" · PCI $it") }
                                ca.anchorRsrp?.let { append(" · %.0f dBm".format(Locale.US, it)) }
                                ca.anchorSinr?.let { append(" · SINR %.1f dB".format(Locale.US, it)) }
                            },
                            style = MaterialTheme.typography.labelSmall,
                            fontFamily = FontFamily.Monospace,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                        )
                    }
                }

                // Signal Quality Progress Bar (0–100%)
                val scoreColor = when {
                    cellScore == null -> MaterialTheme.colorScheme.outline
                    cellScore >= 70 -> sem.success
                    cellScore >= 40 -> sem.warning
                    else -> SignalPoor
                }
                LinearProgressIndicator(
                    progress = { ((cellScore ?: 0) / 100f).coerceIn(0f, 1f) },
                    color = scoreColor,
                    trackColor = MaterialTheme.colorScheme.surfaceContainerHighest,
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(6.dp)
                        .clip(RoundedCornerShape(3.dp)),
                )

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    MetricTile(
                        label = if (is3g) "RSCP" else "RSRP",
                        value = primaryRsrp?.let { String.format(Locale.US, "%.0f", it) } ?: "--",
                        unit = "dBm",
                        accent = rsrpColor(primaryRsrp),
                        modifier = Modifier.weight(1f),
                    )
                    MetricTile(
                        label = "SINR",
                        value = primarySinr?.let { String.format(Locale.US, "%.1f", it) } ?: "--",
                        unit = "dB",
                        accent = sinrColor(primarySinr),
                        modifier = Modifier.weight(1f),
                    )
                    MetricTile(
                        label = if (is3g) "Ec/No" else "RSRQ",
                        value = primaryRsrq?.let { String.format(Locale.US, "%.1f", it) } ?: "--",
                        unit = "dB",
                        modifier = Modifier.weight(1f),
                    )
                }

                if (state.signalHistory.size >= 2) {
                    MiniSparkline(
                        values = state.signalHistory.map { it.rsrp },
                        color = MaterialTheme.colorScheme.primary,
                        min = -125.0,
                        max = -65.0,
                    )
                }
            }
        }

        // 2. Wi-Fi 2.4 GHz & Wi-Fi 5 GHz Side-by-Side Cards (1:1 with Web Overview)
        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                WifiSummaryMiniCard(
                    title = "Wi-Fi 2.4 GHz",
                    radio = t.wifi24,
                    accent = sem.success,
                    utilHistory = state.signalHistory.map { it.w2Util },
                    onClick = { onNavigate(Destination.WIFI) },
                    modifier = Modifier.weight(1f),
                )
                WifiSummaryMiniCard(
                    title = "Wi-Fi 5 GHz",
                    radio = t.wifi5,
                    accent = sem.info,
                    utilHistory = state.signalHistory.map { it.w5Util },
                    onClick = { onNavigate(Destination.WIFI) },
                    modifier = Modifier.weight(1f),
                )
            }
        }

        // 3. Portas & WAN Card (3x2 grid + traffic pulse bars + RX/TX boot totals)
        item {
            SectionCard(
                title = "Portas & WAN",
                icon = Icons.Filled.Router,
                trailing = {
                    Text(
                        text = t.ipv4.ifBlank { "offline" },
                        style = MaterialTheme.typography.labelSmall,
                        fontFamily = FontFamily.Monospace,
                        color = if (t.ipv4.isNotBlank()) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                },
            ) {
                data class PortTileData(val label: String, val sub: String, val up: Boolean)
                val ethTiles = if (t.ethPorts.isNotEmpty()) {
                    t.ethPorts.map { ep ->
                        PortTileData(
                            label = ep.name,
                            sub = if (ep.linkUp) (ep.speed ?: "UP") else (ep.speed ?: "OFF"),
                            up = ep.linkUp,
                        )
                    }
                } else {
                    listOf(
                        PortTileData("LAN 1", "1G", false),
                        PortTileData("LAN 2", "1G", false),
                        PortTileData("2.5G", "2.5G", false),
                    )
                }
                val portItems = listOf(
                    PortTileData("WAN", t.wanIface.ifBlank { "--" }, t.ipv4.isNotBlank()),
                ) + ethTiles + listOf(
                    PortTileData("2.4G", "AX", t.wifi24.enabled || t.system.ra0Up),
                    PortTileData("5G", "AX", t.wifi5.enabled || t.system.rai0Up),
                )

                portItems.chunked(3).forEach { row ->
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        row.forEach { p ->
                            Surface(
                                shape = RoundedCornerShape(10.dp),
                                color = if (p.up) sem.successContainer else MaterialTheme.colorScheme.surfaceContainer,
                                modifier = Modifier.weight(1f),
                            ) {
                                Column(
                                    modifier = Modifier.padding(vertical = 8.dp, horizontal = 6.dp),
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                ) {
                                    Text(
                                        text = p.label,
                                        style = MaterialTheme.typography.labelMedium,
                                        fontWeight = FontWeight.Bold,
                                        color = if (p.up) sem.onSuccessContainer else MaterialTheme.colorScheme.onSurfaceVariant,
                                        maxLines = 1,
                                    )
                                    Text(
                                        text = p.sub,
                                        style = MaterialTheme.typography.labelSmall,
                                        fontFamily = FontFamily.Monospace,
                                        color = (if (p.up) sem.onSuccessContainer else MaterialTheme.colorScheme.onSurfaceVariant).copy(alpha = 0.85f),
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                }
                            }
                        }
                        repeat(3 - row.size) { Spacer(Modifier.weight(1f)) }
                    }
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.Bottom,
                ) {
                    Column {
                        Text(
                            "Tráfego agora",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        Text(
                            text = String.format(Locale.US, "%.2f Mbps", t.system.dlMbps),
                            style = MaterialTheme.typography.headlineSmall,
                            fontWeight = FontWeight.Bold,
                            fontFamily = FontFamily.Monospace,
                            color = MaterialTheme.colorScheme.primary,
                        )
                        Text(
                            text = String.format(Locale.US, "UL %.2f Mbps", t.system.ulMbps),
                            style = MaterialTheme.typography.labelSmall,
                            fontFamily = FontFamily.Monospace,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    Column(horizontalAlignment = Alignment.End) {
                        Text(
                            text = "RX boot: ${fmtBytes(t.system.rxBytes)}",
                            style = MaterialTheme.typography.labelSmall,
                            fontFamily = FontFamily.Monospace,
                        )
                        Text(
                            text = "TX boot: ${fmtBytes(t.system.txBytes)}",
                            style = MaterialTheme.typography.labelSmall,
                            fontFamily = FontFamily.Monospace,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }

                TrafficPulseBars(mbpsValues = state.signalHistory.map { it.dlMbps + it.ulMbps })

                if (t.ipv6.isNotBlank()) {
                    Text(
                        text = "IPv6: ${t.ipv6}",
                        style = MaterialTheme.typography.labelSmall,
                        fontFamily = FontFamily.Monospace,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
        }

        // 4. Sistema & Cooler Card with 1-Tap Quick Fan Controls (1:1 with Web Overview)
        item {
            SectionCard(
                title = "Sistema & Cooler",
                icon = Icons.Filled.Memory,
                trailing = {
                    Text(
                        text = "Uptime ${fmtUptime(t.uptimeSec)}",
                        style = MaterialTheme.typography.labelSmall,
                        fontFamily = FontFamily.Monospace,
                        color = sem.success,
                    )
                },
            ) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricTile(
                        label = "CPU",
                        value = t.system.cpuPct?.let { "${it.roundToInt()}%" } ?: "--%",
                        subtitle = "${t.system.cpuMhz?.let { "${it}MHz" } ?: "--"} · ${t.system.cpuGov.ifBlank { "--" }}",
                        modifier = Modifier.weight(1f),
                    )
                    MetricTile(
                        label = "Memória",
                        value = t.system.memPct?.let { "${it.roundToInt()}%" } ?: "--%",
                        subtitle = if (t.system.memTotalMb != null) {
                            "${(t.system.memUsedMb ?: 0.0).roundToInt()}/${t.system.memTotalMb.roundToInt()} MB"
                        } else "--",
                        modifier = Modifier.weight(1f),
                    )
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricTile(
                        label = "Pico Térmico",
                        value = peakTemp?.let { String.format(Locale.US, "%.1f", it) } ?: "--",
                        unit = "°C",
                        accent = when {
                            peakTemp == null -> MaterialTheme.colorScheme.onSurface
                            peakTemp >= 85.0 -> SignalPoor
                            peakTemp >= 70.0 -> sem.warning
                            else -> sem.success
                        },
                        subtitle = "PA5G ${t.thermals["nrpa_ntc"]?.roundToInt() ?: "--"}° · PA4G ${t.thermals["ltepa_ntc"]?.roundToInt() ?: "--"}°",
                        modifier = Modifier.weight(1f),
                    )
                    MetricTile(
                        label = "Cooler · ${t.fanMode.uppercase(Locale.US)}",
                        value = t.fanPct?.let { "$it%" } ?: t.fanGear?.let { "G$it" } ?: "--",
                        accent = MaterialTheme.colorScheme.primary,
                        subtitle = "${t.fanGearName.ifBlank { "--" }} · ${t.fanRpm?.let { "$it RPM" } ?: "${t.fanPeakTemp?.let { "%.1f°C".format(Locale.US, it) } ?: "--"}"}",
                        modifier = Modifier.weight(1f),
                    )
                }

                // 1-Tap Quick Fan Control Row (1:1 with Web Overview)
                val activeFanKey = when (t.fanMode) {
                    "curve" -> "curve"
                    "factory" -> "factory"
                    else -> (t.fanGear ?: 0).toString()
                }
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    listOf(
                        "0" to "OFF",
                        "1" to "LOW",
                        "2" to "MID",
                        "3" to "TURBO",
                        "curve" to "Curva",
                        "factory" to "Auto",
                    ).forEach { (key, label) ->
                        FilterChip(
                            selected = activeFanKey == key,
                            onClick = { vm.setQuickFan(key) },
                            enabled = state.connected && !state.busy,
                            label = { Text(label, style = MaterialTheme.typography.labelSmall) },
                        )
                    }
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    val mdogText = when {
                        t.mobiledogState == "paused" -> "mdog: PAUSED"
                        t.mobiledogRunning -> "mdog: ON"
                        else -> "mdog: ${t.mobiledogState.uppercase(Locale.US)}"
                    }
                    StatusPill(mdogText, MaterialTheme.colorScheme.onSurfaceVariant)
                    TextButton(onClick = { onNavigate(Destination.HARDWARE) }) {
                        Text("Hardware")
                        Spacer(Modifier.width(4.dp))
                        Icon(Icons.AutoMirrored.Filled.ArrowForward, contentDescription = null, modifier = Modifier.size(16.dp))
                    }
                }
            }
        }

        // 5. Telemetria ao Vivo (RF <-> Térmico toggle)
        item {
            SectionCard(
                title = "Telemetria ao Vivo",
                icon = Icons.AutoMirrored.Filled.ShowChart,
                trailing = {
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        FilterChip(
                            selected = chartMode == "rf",
                            onClick = { chartMode = "rf" },
                            label = { Text("RF", style = MaterialTheme.typography.labelSmall) },
                        )
                        FilterChip(
                            selected = chartMode == "temp",
                            onClick = { chartMode = "temp" },
                            label = { Text("Térmico", style = MaterialTheme.typography.labelSmall) },
                        )
                        IconButton(
                            onClick = { vm.refreshTelemetryNow(includeExtraRf = false) },
                            enabled = !state.busy,
                            modifier = Modifier.size(32.dp),
                        ) {
                            Icon(Icons.Filled.Refresh, contentDescription = "Atualizar", modifier = Modifier.size(18.dp))
                        }
                    }
                },
            ) {
                SignalSparkline(samples = state.signalHistory, mode = chartMode)
            }
        }

        // 6. Rank Index & Modulação (60s) + Timeline Chart
        if (state.rankDistribution.samples > 0 || state.dlModDistribution.samples > 0 || ca.ri != null || ca.dlModName != null) {
            item {
                val rd = state.rankDistribution
                SectionCard(
                    title = "Rank Index & Modulação (60s)",
                    icon = Icons.Filled.GraphicEq,
                    trailing = {
                        Row(horizontalArrangement = Arrangement.spacedBy(4.dp), verticalAlignment = Alignment.CenterVertically) {
                            ca.ri?.let { r ->
                                StatusPill("RI R$r (${r}×${r})", if (r >= 3) sem.success else MaterialTheme.colorScheme.primary)
                            }
                            IconButton(onClick = { vm.resetRfStats() }, modifier = Modifier.size(30.dp)) {
                                Icon(Icons.Filled.RestartAlt, contentDescription = "Zerar estatísticas", modifier = Modifier.size(18.dp))
                            }
                        }
                    },
                ) {
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        ca.rfBand?.let { b -> StatusPill(b, MaterialTheme.colorScheme.primary) }
                        ca.dlModName?.let { m ->
                            StatusPill("DL $m${ca.dlMcs?.let { " · MCS $it" }.orEmpty()}", MaterialTheme.colorScheme.primary)
                        }
                        ca.ulModName?.let { m ->
                            StatusPill("UL $m${ca.ulMcs?.let { " · MCS $it" }.orEmpty()}", MaterialTheme.colorScheme.tertiary)
                        }
                        ca.cqi?.let { StatusPill("CQI $it", MaterialTheme.colorScheme.onSurfaceVariant) }
                        ca.dlPrb?.let { StatusPill("PRB $it", MaterialTheme.colorScheme.onSurfaceVariant) }
                        val dataTxLbl = if (is3g) "UE TX" else "PUSCH"
                        val ctrlTxLbl = if (is3g) "DPCCH" else "PUCCH"
                        ca.puschTxPwr?.let { StatusPill("$dataTxLbl ${String.format(Locale.US, "%.1f", it)} dBm", MaterialTheme.colorScheme.secondary) }
                        if (ca.pucchTxPwr != null) {
                            StatusPill("$ctrlTxLbl ${String.format(Locale.US, "%.1f", ca.pucchTxPwr)} dBm", MaterialTheme.colorScheme.onSurfaceVariant)
                        } else {
                            ca.txPwr?.let {
                                StatusPill("${if (ca.puschTxPwr != null) ctrlTxLbl else "TX"} $it dBm", MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                        }
                    }

                    if (rd.samples > 0) {
                        val rankColors = mapOf(
                            1 to SignalFair,
                            2 to AccentCyan,
                            3 to MaterialTheme.colorScheme.primary,
                            4 to SignalGood,
                        )
                        (1..4).forEach { r ->
                            val pct = rd.pctByRank[r] ?: 0.0
                            val col = rankColors[r] ?: MaterialTheme.colorScheme.primary
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                Text(
                                    text = "R$r (${r}×${r})",
                                    style = MaterialTheme.typography.labelSmall,
                                    fontFamily = FontFamily.Monospace,
                                    modifier = Modifier.width(64.dp),
                                )
                                LinearProgressIndicator(
                                    progress = { (pct / 100.0).toFloat().coerceIn(0f, 1f) },
                                    color = col,
                                    trackColor = MaterialTheme.colorScheme.surfaceContainerHighest,
                                    modifier = Modifier
                                        .weight(1f)
                                        .height(8.dp)
                                        .clip(RoundedCornerShape(4.dp)),
                                )
                                Text(
                                    text = String.format(Locale.US, "%.0f%%", pct),
                                    style = MaterialTheme.typography.labelSmall,
                                    fontFamily = FontFamily.Monospace,
                                    textAlign = TextAlign.End,
                                    modifier = Modifier.width(36.dp),
                                )
                            }
                        }
                    }

                    if (state.dlModDistribution.pctByName.isNotEmpty()) {
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text("DL:", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
                            state.dlModDistribution.pctByName.forEach { (name, pct) ->
                                StatusPill("$name ${pct.toInt()}%", MaterialTheme.colorScheme.primary)
                            }
                        }
                    }
                    if (state.ulModDistribution.pctByName.isNotEmpty()) {
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text("UL:", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
                            state.ulModDistribution.pctByName.forEach { (name, pct) ->
                                StatusPill("$name ${pct.toInt()}%", MaterialTheme.colorScheme.tertiary)
                            }
                        }
                    }

                    ModulationRankTimelineChart(samples = state.modRankHistory)
                }
            }
        }

        // 7. Células Detectadas & Portadoras CA (1:1 with Web Cells table)
        if (t.cells.isNotEmpty()) {
            item {
                SectionCard(
                    title = "Células Detectadas (${t.cells.size})",
                    subtitle = ca.summary.takeIf { it.isNotBlank() },
                    icon = Icons.Filled.CellTower,
                ) {
                    t.cells.take(12).forEachIndexed { idx, cell ->
                        if (idx > 0) HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f))
                        val roleLabel = cell.caRole.ifBlank { if (cell.isServing) "SERV" else "VIZ" }
                        val roleColor = when {
                            cell.isScc -> MaterialTheme.colorScheme.tertiary
                            cell.isServing -> MaterialTheme.colorScheme.primary
                            else -> MaterialTheme.colorScheme.onSurfaceVariant
                        }
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                Row(
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                                ) {
                                    StatusPill(roleLabel, roleColor)
                                    Text(
                                        text = "${cell.band}${fmtBw(cell.dlBwMhz).takeIf { it.isNotEmpty() }?.let { " ${it}M" }.orEmpty()} · PCI ${cell.pci ?: "-"}",
                                        style = MaterialTheme.typography.bodySmall,
                                        fontWeight = if (cell.isServing) FontWeight.Bold else FontWeight.Medium,
                                        fontFamily = FontFamily.Monospace,
                                    )
                                }
                                val meta = buildList {
                                    add(cell.ratName)
                                    if (cell.operator.isNotBlank() && cell.operator != "-") add(cell.operator)
                                    cell.arfcn?.let { add("CH $it") }
                                    cell.freqMhz?.let { add(String.format(Locale.US, "%.1f MHz", it)) }
                                    if (cell.tacDec != null && cell.tac.isNotBlank()) {
                                        add("TAC ${cell.tacDec}/${cell.tac}")
                                    } else if (cell.tac.isNotBlank()) {
                                        add("TAC ${cell.tac}")
                                    }
                                    cell.ri?.let { add("R$it") }
                                    cell.dlModName?.let { add("$it${cell.dlMcs?.let { m -> "($m)" }.orEmpty()}") }
                                }
                                Text(
                                    text = meta.joinToString(" · "),
                                    style = MaterialTheme.typography.labelSmall,
                                    fontFamily = FontFamily.Monospace,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            }
                            Column(horizontalAlignment = Alignment.End) {
                                Text(
                                    text = "${cell.rsrp?.takeIf { it < 0 }?.let { "%.0f".format(Locale.US, it) } ?: "-"} dBm",
                                    fontFamily = FontFamily.Monospace,
                                    fontWeight = FontWeight.Bold,
                                    color = rsrpColor(cell.rsrp),
                                    style = MaterialTheme.typography.bodySmall,
                                )
                                Text(
                                    text = "SINR ${cell.sinr?.let { "%.1f".format(Locale.US, it) } ?: "-"} · Q ${cell.rsrq?.let { "%.0f".format(Locale.US, it) } ?: "-"}",
                                    fontFamily = FontFamily.Monospace,
                                    style = MaterialTheme.typography.labelSmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                            }
                        }
                    }
                }
            }
        }

        // 8. Starlink D2D Quick Card (1:1 with Web Overview Starlink card)
        item {
            val slLabel = when {
                t.starlinkHasIp -> "Com IP"
                t.starlinkDetected -> "Satélite"
                t.starlinkActive -> "Caçando"
                else -> "Em espera"
            }
            val slColor = when {
                t.starlinkDetected -> sem.success
                t.starlinkActive -> sem.info
                else -> MaterialTheme.colorScheme.onSurfaceVariant
            }
            SectionCard(
                title = "Starlink Direct-to-Cell",
                icon = Icons.Filled.SatelliteAlt,
                trailing = { StatusPill(slLabel, slColor) },
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column {
                        Text(
                            text = t.starlinkEnbId?.let { "Satélite eNB $it" } ?: "EARFCN ${t.starlinkEarfcn}",
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.Bold,
                            fontFamily = FontFamily.Monospace,
                        )
                        Text(
                            text = "PLMN ${t.starlinkPlmn} · eNB: ${t.starlinkEnbIds.joinToString(",").ifBlank { "--" }} · PCIs: ${t.starlinkPcis.joinToString(",").ifBlank { "--" }}",
                            style = MaterialTheme.typography.labelSmall,
                            fontFamily = FontFamily.Monospace,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(
                            onClick = {
                                vm.activateStarlink(
                                    earfcn = t.starlinkEarfcn,
                                    plmn = t.starlinkPlmn,
                                    apn = state.starlink.apn,
                                    ipv4Only = state.starlink.ipv4Only,
                                    fastPdn = state.starlink.fastPdn,
                                    pauseMobiledog = state.starlink.pauseMobiledog,
                                    forcePlmn = state.starlink.forcePlmn,
                                    keepalive = state.starlink.keepalive,
                                )
                            },
                            enabled = state.connected && !state.busy,
                        ) { Text("Travar") }
                        OutlinedButton(
                            onClick = { vm.deactivateStarlink() },
                            enabled = state.connected && !state.busy,
                        ) { Text("Restaurar") }
                    }
                }
            }
        }

        // 9. Torres Estimadas (Anatel) Card (1:1 with Web Overview)
        item {
            SectionCard(
                title = "Torre Estimada (Anatel)",
                icon = Icons.Filled.Place,
                trailing = {
                    TextButton(onClick = { onNavigate(Destination.ANATEL) }) {
                        Text("Abrir Mapa")
                        Spacer(Modifier.width(4.dp))
                        Icon(Icons.AutoMirrored.Filled.ArrowForward, contentDescription = null, modifier = Modifier.size(16.dp))
                    }
                },
            ) {
                if (t.estimatedTowers.isEmpty()) {
                    Text(
                        text = "Configure as coordenadas da antena e sincronize a base na aba Mapa Anatel para estimar a torre servidora.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                } else {
                    t.estimatedTowers.take(5).forEachIndexed { idx, tw ->
                        Surface(
                            shape = RoundedCornerShape(12.dp),
                            color = MaterialTheme.colorScheme.surfaceContainer,
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable {
                                    val uri = Uri.parse("geo:${tw.lat},${tw.lon}?q=${tw.lat},${tw.lon}(${Uri.encode("${tw.entity} #${tw.stationId}")})")
                                    runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, uri)) }
                                },
                        ) {
                            Row(
                                modifier = Modifier.padding(10.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(
                                        text = "#${idx + 1} ${tw.entity} (#${tw.stationId})",
                                        style = MaterialTheme.typography.bodySmall,
                                        fontWeight = FontWeight.SemiBold,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                    Text(
                                        text = "${tw.city}/${tw.uf} · ${tw.bandsText}",
                                        style = MaterialTheme.typography.labelSmall,
                                        fontFamily = FontFamily.Monospace,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                }
                                Row(horizontalArrangement = Arrangement.spacedBy(4.dp), verticalAlignment = Alignment.CenterVertically) {
                                    StatusPill("${String.format(Locale.US, "%.1f", tw.distanceKm)} km", MaterialTheme.colorScheme.primary)
                                    StatusPill("${tw.bearingFromUser.roundToInt()}°", MaterialTheme.colorScheme.onSurfaceVariant)
                                    if (tw.hasMassiveMimo) StatusPill("mMIMO", MaterialTheme.colorScheme.tertiary)
                                }
                            }
                        }
                    }
                }
            }
        }

        // 10. Sessões de Gravação RF (1:1 with Web Overview Sessions table)
        if (state.sessions.isNotEmpty() || state.recordingSessionId != null) {
            item {
                SectionCard(
                    title = "Sessões de Gravação RF",
                    icon = Icons.Filled.Speed,
                    trailing = {
                        state.recordingSessionId?.let { recId ->
                            StatusPill("REC #$recId", SignalPoor)
                        }
                    },
                ) {
                    state.sessions.take(8).forEachIndexed { idx, s ->
                        if (idx > 0) HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f))
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    text = "#${s.id} · ${s.name}",
                                    style = MaterialTheme.typography.bodySmall,
                                    fontWeight = FontWeight.Medium,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                                Text(
                                    text = "${s.sampleCount} amostras",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                            }
                            TextButton(
                                onClick = {
                                    val url = vm.sessionExportUrl(s.id, "csv")
                                    runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
                                },
                            ) {
                                Icon(Icons.Filled.Download, contentDescription = null, modifier = Modifier.size(14.dp))
                                Spacer(Modifier.width(3.dp))
                                Text("CSV", style = MaterialTheme.typography.labelSmall)
                            }
                            IconButton(
                                onClick = { vm.deleteSession(s.id) },
                                modifier = Modifier.size(30.dp),
                            ) {
                                Icon(
                                    Icons.Filled.DeleteOutline,
                                    contentDescription = "Apagar sessão",
                                    tint = MaterialTheme.colorScheme.error,
                                    modifier = Modifier.size(18.dp),
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun WifiSummaryMiniCard(
    title: String,
    radio: WifiRadioSummary,
    accent: androidx.compose.ui.graphics.Color,
    utilHistory: List<Double?>,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Surface(
        modifier = modifier.clickable(onClick = onClick),
        shape = RoundedCornerShape(16.dp),
        color = MaterialTheme.colorScheme.surfaceContainerLow,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
    ) {
        Column(
            modifier = Modifier.padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                    Icon(
                        Icons.Filled.Wifi,
                        contentDescription = null,
                        tint = if (radio.enabled) accent else MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.size(16.dp),
                    )
                    Text(
                        text = title,
                        style = MaterialTheme.typography.labelMedium,
                        fontWeight = FontWeight.SemiBold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                StatusPill(
                    text = if (radio.enabled) "UP" else "OFF",
                    color = if (radio.enabled) accent else MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            Text(
                text = "CH ${radio.channel.ifBlank { "--" }} · ${radio.bandwidth.ifBlank { "--" }}",
                style = MaterialTheme.typography.titleSmall,
                fontWeight = FontWeight.Bold,
                fontFamily = FontFamily.Monospace,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                text = "TxP ${radio.transmitPower.ifBlank { "--" }}% · ${radio.tempC?.roundToInt() ?: "--"} °C",
                style = MaterialTheme.typography.labelSmall,
                fontFamily = FontFamily.Monospace,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
            )
            Text(
                text = "Util ${radio.utilPct?.roundToInt() ?: "--"}% · PER ${radio.rxPer?.let { String.format(Locale.US, "%.0f", it) } ?: "--"}%",
                style = MaterialTheme.typography.labelSmall,
                fontFamily = FontFamily.Monospace,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
            )
            if (utilHistory.size >= 2) {
                MiniSparkline(values = utilHistory, color = accent, min = 0.0, max = 100.0)
            }
        }
    }
}
