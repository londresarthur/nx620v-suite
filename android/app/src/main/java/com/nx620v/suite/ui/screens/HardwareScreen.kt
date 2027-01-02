package com.nx620v.suite.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Air
import androidx.compose.material.icons.filled.Bedtime
import androidx.compose.material.icons.filled.Bolt
import androidx.compose.material.icons.filled.BugReport
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.Devices
import androidx.compose.material.icons.filled.DeviceThermostat
import androidx.compose.material.icons.filled.Download
import androidx.compose.material.icons.filled.Lan
import androidx.compose.material.icons.filled.Lightbulb
import androidx.compose.material.icons.filled.Memory
import androidx.compose.material.icons.filled.PowerSettingsNew
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Restore
import androidx.compose.material.icons.filled.Router
import androidx.compose.material.icons.filled.Security
import androidx.compose.material.icons.filled.SettingsEthernet
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExposedDropdownMenuAnchorType
import androidx.compose.material3.ExposedDropdownMenuBox
import androidx.compose.material3.ExposedDropdownMenuDefaults
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.nx620v.suite.data.SleepDiagStatusInfo
import com.nx620v.suite.data.SleepStatusInfo
import kotlinx.coroutines.delay
import com.nx620v.suite.ui.AppUiState
import com.nx620v.suite.ui.MainViewModel
import com.nx620v.suite.ui.components.DangerConfirmDialog
import com.nx620v.suite.ui.components.MetricTile
import com.nx620v.suite.ui.components.NxHelpLabel
import com.nx620v.suite.ui.components.SectionCard
import com.nx620v.suite.ui.components.StatusPill
import com.nx620v.suite.ui.theme.LocalNxSemanticColors
import com.nx620v.suite.ui.theme.SignalFair
import com.nx620v.suite.ui.theme.SignalGood
import com.nx620v.suite.ui.theme.SignalPoor
import java.util.Locale

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun HardwareScreen(
    state: AppUiState,
    vm: MainViewModel,
) {
    val hw = state.hardware
    val cfg = state.config
    val t = state.telemetry

    var diagPortText by remember(cfg.diagPort) { mutableStateOf(cfg.diagPort.toString()) }
    var netDiagTarget by remember { mutableStateOf("1.1.1.1") }
    var t1Text by remember(cfg.fanT1) { mutableStateOf(if (cfg.fanT1 % 1.0 == 0.0) cfg.fanT1.toInt().toString() else cfg.fanT1.toString()) }
    var t2Text by remember(cfg.fanT2) { mutableStateOf(if (cfg.fanT2 % 1.0 == 0.0) cfg.fanT2.toInt().toString() else cfg.fanT2.toString()) }
    var t3Text by remember(cfg.fanT3) { mutableStateOf(if (cfg.fanT3 % 1.0 == 0.0) cfg.fanT3.toInt().toString() else cfg.fanT3.toString()) }
    var hystText by remember(cfg.fanHysteresis) { mutableStateOf(if (cfg.fanHysteresis % 1.0 == 0.0) cfg.fanHysteresis.toInt().toString() else cfg.fanHysteresis.toString()) }

    var pendingDanger by remember { mutableStateOf<Pair<String, String>?>(null) }
    var confirmRevertAll by remember { mutableStateOf(false) }

    if (confirmRevertAll) {
        DangerConfirmDialog(
            title = "Reverter todas as modificações?",
            message = "Restaura controle de fábrica da ventoinha, CPU schedutil, HWNAT, telemetria, Diag TCP desligado, bandas padrão de rádio e Wi-Fi 5 GHz em 80 MHz.",
            confirmLabel = "Reverter tudo",
            onDismiss = { confirmRevertAll = false },
            onConfirm = {
                confirmRevertAll = false
                vm.revertAllMods()
            },
        )
    }

    pendingDanger?.let { (action, title) ->
        DangerConfirmDialog(
            title = title,
            message = "Esta ação interromperá temporariamente a conectividade celular e de rede.",
            confirmLabel = "Executar",
            onDismiss = { pendingDanger = null },
            onConfirm = {
                pendingDanger = null
                vm.powerAction(action)
            },
        )
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        // Remote Diag Stream (TCP, RAM-only)
        item {
            val ds = hw.diagStream
            SectionCard(
                title = "Stream Diag Remoto (TCP)",
                icon = Icons.Filled.BugReport,
                trailing = {
                    StatusPill(
                        text = if (ds.listening) "ESCUTANDO" else if (ds.running) "INICIANDO" else "OFF",
                        color = if (ds.listening) SignalGood else MaterialTheme.colorScheme.outline,
                    )
                },
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    val parsedDiagPort = diagPortText.toIntOrNull()
                    val validDiagPort = parsedDiagPort != null && parsedDiagPort in 1024..65535
                    OutlinedTextField(
                        value = diagPortText,
                        onValueChange = { diagPortText = it.filter(Char::isDigit) },
                        label = { Text("Porta TCP") },
                        singleLine = true,
                        isError = diagPortText.isNotBlank() && !validDiagPort,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                        modifier = Modifier.width(120.dp),
                    )
                    Button(
                        onClick = {
                            val p = parsedDiagPort ?: return@Button
                            vm.setDiagStream(!ds.running, p)
                        },
                        enabled = !state.busy && validDiagPort,
                        modifier = Modifier.weight(1f),
                    ) {
                        Text(if (ds.running) "Parar Stream" else "Iniciar Stream")
                    }
                }
                if (ds.endpoint.isNotBlank()) {
                    Text(
                        text = "Endpoint: ${ds.endpoint} (RAM-only emdlogger1)",
                        style = MaterialTheme.typography.bodySmall,
                        fontFamily = FontFamily.Monospace,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }

        // Fan Control
        item {
            val fan = hw.fan
            val gearBadge = buildString {
                if (fan.gearName.isNotBlank()) {
                    append(fan.gearName)
                    fan.pct?.let { append(" ($it%)") }
                } else if (fan.actualGear != null) {
                    append("Gear ${fan.actualGear}")
                } else {
                    append(fan.mode.uppercase())
                }
                fan.rpm?.let { append(" · $it RPM") }
            }
            SectionCard(
                title = "Controle da Ventoinha (Cooler)",
                icon = Icons.Filled.Air,
                helpTip = "Curva ajusta a rotação pela temperatura; Manual fixa a marcha; Fábrica devolve ao thermal_engine.",
                trailing = {
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        if (fan.failsafeActive) StatusPill("92°C FAILSAFE", SignalPoor)
                        StatusPill(
                            text = gearBadge,
                            color = MaterialTheme.colorScheme.primary,
                        )
                    }
                },
            ) {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    listOf("factory" to "Fábrica", "manual" to "Manual", "curve" to "Curva").forEach { (m, lbl) ->
                        FilterChip(
                            selected = cfg.fanMode == m,
                            onClick = { vm.setFanMode(m) },
                            enabled = !state.busy,
                            label = { Text(lbl) },
                        )
                    }
                }
                if (cfg.fanMode == "manual") {
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        listOf(0 to "OFF", 1 to "LOW", 2 to "MID", 3 to "TURBO").forEach { (g, lbl) ->
                            FilterChip(
                                selected = cfg.fanManualGear == g,
                                onClick = { vm.setFanMode("manual", g) },
                                enabled = !state.busy,
                                label = { Text("G$g $lbl") },
                            )
                        }
                    }
                }
                if (cfg.fanMode == "curve") {
                    val sanitizeDec: (String) -> String = { raw ->
                        raw.filter { it.isDigit() || it == '.' }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedTextField(
                            value = t1Text, onValueChange = { t1Text = sanitizeDec(it) },
                            label = { Text("G1 °C") }, singleLine = true,
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                            modifier = Modifier.weight(1f),
                        )
                        OutlinedTextField(
                            value = t2Text, onValueChange = { t2Text = sanitizeDec(it) },
                            label = { Text("G2 °C") }, singleLine = true,
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                            modifier = Modifier.weight(1f),
                        )
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedTextField(
                            value = t3Text, onValueChange = { t3Text = sanitizeDec(it) },
                            label = { Text("G3 °C") }, singleLine = true,
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                            modifier = Modifier.weight(1f),
                        )
                        OutlinedTextField(
                            value = hystText, onValueChange = { hystText = sanitizeDec(it) },
                            label = { Text("Histerese °C") }, singleLine = true,
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                            modifier = Modifier.weight(1f),
                        )
                    }
                    FilledTonalButton(
                        onClick = {
                            vm.updateFanCurve(
                                t1Text.toDoubleOrNull() ?: 55.0,
                                t2Text.toDoubleOrNull() ?: 65.0,
                                t3Text.toDoubleOrNull() ?: 75.0,
                                hystText.toDoubleOrNull() ?: 3.0,
                            )
                        },
                        enabled = !state.busy,
                    ) { Text("Salvar Curva") }
                }
            }
        }

        // Thermals & Throttling (agrupado por subsistema com trip points reais do kernel)
        val hwSens = if (t.hwSensors.thermalZones.isNotEmpty() || t.hwSensors.cpuResidency.available || t.hwSensors.pcieLinks.isNotEmpty()) {
            t.hwSensors
        } else {
            hw.hwSensors
        }
        item {
            SectionCard(
                title = "Sensores Térmicos",
                icon = Icons.Filled.DeviceThermostat,
                helpTip = "Temperaturas reais dos diodos internos e termistores NTC com trip points lidos diretamente do kernel.",
                trailing = {
                    IconButton(onClick = { vm.refreshHardware() }, enabled = !state.busy) {
                        Icon(Icons.Filled.Refresh, contentDescription = "Refresh hardware")
                    }
                },
            ) {
                if (hwSens.thermalZones.isNotEmpty()) {
                    val groups = listOf(
                        "soc" to "SoC & Memória",
                        "modem" to "Modem & PAs RF",
                        "pmic" to "PMIC",
                        "wifi" to "Rádios Wi-Fi",
                    )
                    groups.forEach { (gKey, gTitle) ->
                        val list = hwSens.thermalZones.filter { it.group == gKey }
                        if (list.isNotEmpty()) {
                            Text(
                                text = "$gTitle (${list.size})",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                            list.chunked(3).forEach { row ->
                                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                    row.forEach { z ->
                                        val refTrip = z.passiveTripC ?: z.criticalTripC
                                        val unitTxt = if (refTrip != null && z.headroomC != null) {
                                            "°C (+${z.headroomC.toInt()}°)"
                                        } else {
                                            "°C"
                                        }
                                        val accent = when {
                                            z.headroomC != null && z.headroomC <= 10.0 -> SignalPoor
                                            z.headroomC != null && z.headroomC <= 22.0 -> SignalFair
                                            z.tempC >= 80.0 -> SignalPoor
                                            z.tempC >= 68.0 -> SignalFair
                                            else -> SignalGood
                                        }
                                        MetricTile(
                                            label = z.label.take(13),
                                            value = String.format(Locale.US, "%.1f", z.tempC),
                                            unit = unitTxt,
                                            accent = accent,
                                            modifier = Modifier.weight(1f),
                                        )
                                    }
                                }
                            }
                        }
                    }
                } else if (t.thermals.isEmpty()) {
                    Text("Nenhum sensor lido ainda.", style = MaterialTheme.typography.bodySmall)
                } else {
                    val entries = t.thermals.entries.toList().chunked(3)
                    entries.forEach { row ->
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            row.forEach { (k, v) ->
                                MetricTile(
                                    label = k.take(12),
                                    value = String.format(Locale.US, "%.1f", v),
                                    unit = "°C",
                                    accent = when {
                                        v >= 85.0 -> SignalPoor
                                        v >= 70.0 -> SignalFair
                                        else -> SignalGood
                                    },
                                    modifier = Modifier.weight(1f),
                                )
                            }
                        }
                    }
                }
                if (t.throttling.activeLabels.isNotEmpty()) {
                    Text(
                        text = "Throttling: ${t.throttling.activeLabels.joinToString(", ")}",
                        color = SignalPoor,
                        style = MaterialTheme.typography.labelMedium,
                    )
                }
            }
        }

        // Sensores ADC Reais: VSYS (com min/max/droop), Cristais TSX/DCXO e Diodos PMIC
        val pwr = if (t.power.available && t.power.rails.isNotEmpty()) t.power else hw.power
        if (pwr.available && pwr.rails.isNotEmpty()) {
            item {
                SectionCard(
                    title = "Sensores ADC, VSYS & Cristais",
                    icon = Icons.Filled.Bolt,
                    helpTip = "Leituras analógicas medidas pelo AUXADC de 15 bits do PMIC (entrada VSYS, termistores dos cristais TSX/DCXO e diodos internos).",
                    trailing = {
                        pwr.vsysMv?.let { mv ->
                            StatusPill(
                                text = String.format(Locale.US, "VSYS %.3f V", mv / 1000.0),
                                color = MaterialTheme.colorScheme.primary,
                            )
                        }
                    },
                ) {
                    if (pwr.vsysMinMv != null && pwr.vsysMaxMv != null && pwr.vsysDroopMv != null) {
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            MetricTile(
                                label = "VSYS Mín",
                                value = String.format(Locale.US, "%.1f", pwr.vsysMinMv),
                                unit = "mV",
                                accent = MaterialTheme.colorScheme.onSurface,
                                modifier = Modifier.weight(1f),
                            )
                            MetricTile(
                                label = "VSYS Máx",
                                value = String.format(Locale.US, "%.1f", pwr.vsysMaxMv),
                                unit = "mV",
                                accent = MaterialTheme.colorScheme.onSurface,
                                modifier = Modifier.weight(1f),
                            )
                            MetricTile(
                                label = "Queda (Δ)",
                                value = String.format(Locale.US, "%.1f", pwr.vsysDroopMv),
                                unit = "mV",
                                accent = if (pwr.vsysDroopMv >= 80.0) SignalPoor else if (pwr.vsysDroopMv >= 40.0) SignalFair else SignalGood,
                                modifier = Modifier.weight(1f),
                            )
                        }
                    }
                    pwr.rails.chunked(2).forEach { row ->
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            row.forEach { ch ->
                                val isVolts = ch.unit == "V" && ch.mv >= 1000.0
                                MetricTile(
                                    label = ch.label.take(18),
                                    value = if (isVolts) {
                                        String.format(Locale.US, "%.3f", ch.v)
                                    } else {
                                        String.format(Locale.US, "%.1f", ch.mv)
                                    },
                                    unit = if (isVolts) "V" else "mV",
                                    accent = if (ch.group == "input") MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface,
                                    modifier = Modifier.weight(1f),
                                )
                            }
                        }
                    }
                }
            }
        }

        // Frequencia Real da CPU (time_in_state) & Links PCIe Negociados
        val activeCpuStates = hwSens.cpuResidency.states.filter { it.pct > 0.0 }
        if (activeCpuStates.isNotEmpty() || hwSens.pcieLinks.isNotEmpty()) {
            item {
                SectionCard(
                    title = "Residency da CPU & Links PCIe",
                    icon = Icons.Filled.Memory,
                    helpTip = "Distribuição real de tempo por frequência da CPU (time_in_state) e velocidade negociada dos links PCIe dos rádios Wi-Fi.",
                ) {
                    if (activeCpuStates.isNotEmpty()) {
                        Text(
                            text = "Distribuição de Frequência (time_in_state)",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        activeCpuStates.forEach { st ->
                            val isCur = st.mhz == hwSens.cpuResidency.curMhz
                            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                    Text(
                                        text = if (isCur) "${st.mhz} MHz ●" else "${st.mhz} MHz",
                                        style = MaterialTheme.typography.labelSmall,
                                        fontFamily = FontFamily.Monospace,
                                    )
                                    Text(
                                        text = String.format(Locale.US, "%.1f%%", st.pct),
                                        style = MaterialTheme.typography.labelSmall,
                                        fontFamily = FontFamily.Monospace,
                                    )
                                }
                                LinearProgressIndicator(
                                    progress = { (st.pct.toFloat() / 100f).coerceIn(0f, 1f) },
                                    modifier = Modifier.fillMaxWidth().height(5.dp),
                                )
                            }
                        }
                    }
                    if (hwSens.pcieLinks.isNotEmpty()) {
                        if (activeCpuStates.isNotEmpty()) HorizontalDivider()
                        Text(
                            text = "Links PCIe Negociados",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        hwSens.pcieLinks.forEach { p ->
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Column(Modifier.weight(1f)) {
                                    Text(p.label, style = MaterialTheme.typography.bodySmall)
                                    Text(
                                        text = "${p.slot} · ${p.vendor}:${p.device}",
                                        style = MaterialTheme.typography.labelSmall,
                                        fontFamily = FontFamily.Monospace,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    )
                                }
                                StatusPill(
                                    text = "${p.curSpeed} ×${p.curWidth}",
                                    color = if (p.degraded) SignalFair else if (p.isBridge) MaterialTheme.colorScheme.outline else SignalGood,
                                )
                            }
                        }
                    }
                }
            }
        }

        // CPU Governor, HWNAT & RTL8367S Switch
        item {
            SectionCard(
                title = "CPU, HWNAT & Switch",
                icon = Icons.Filled.Memory,
                helpTip = "Define o governador de frequência da CPU (schedutil equilibra consumo/calor; performance fixa em 2,0 GHz).",
                trailing = {
                    hw.cpuFreq.curMhz?.let { StatusPill("$it MHz", MaterialTheme.colorScheme.primary) }
                },
            ) {
                if (hw.cpuFreq.availableGovernors.isNotEmpty()) {
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        hw.cpuFreq.availableGovernors.forEach { gov ->
                            FilterChip(
                                selected = hw.cpuFreq.governor == gov,
                                onClick = { vm.setCpuGovernor(gov) },
                                enabled = !state.busy,
                                label = { Text(gov) },
                            )
                        }
                    }
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    NxHelpLabel(
                        text = "Hardware NAT (HWNAT)",
                        tip = "Aceleração NAT por hardware MediaTek; mantenha ligado para máxima velocidade LAN↔WAN.",
                        modifier = Modifier.weight(1f),
                    )
                    Switch(
                        checked = hw.hwnatEnabled == true,
                        onCheckedChange = { vm.setHwnat(it) },
                        enabled = !state.busy,
                    )
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    NxHelpLabel(
                        text = "RTL8367S Ethernet LEDs",
                        tip = "Liga ou desliga os LEDs de atividade das portas Ethernet traseiras.",
                        modifier = Modifier.weight(1f),
                    )
                    Switch(
                        checked = hw.switchHwLed == 1,
                        onCheckedChange = { vm.setSwitchOption(hwLed = it) },
                        enabled = !state.busy,
                    )
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("RTL8367S Port Mirror", style = MaterialTheme.typography.bodyMedium)
                    Switch(
                        checked = hw.switchPortMirror == 1,
                        onCheckedChange = { vm.setSwitchOption(portMirror = it) },
                        enabled = !state.busy,
                    )
                }
                val portsToShow = hw.ethPorts.ifEmpty { t.ethPorts }
                if (portsToShow.isNotEmpty()) {
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        portsToShow.forEach { ep ->
                            StatusPill(
                                text = "${ep.name}: ${if (ep.linkUp) ep.speed ?: "UP" else "DOWN"}",
                                color = if (ep.linkUp) SignalGood else MaterialTheme.colorScheme.outline,
                            )
                        }
                    }
                }
            }
        }

        // LEDs
        if (hw.leds.isNotEmpty()) {
            item {
                SectionCard(
                    title = "LEDs do Roteador",
                    icon = Icons.Filled.Lightbulb,
                    helpTip = "Liga ou desliga o LED frontal principal e os indicadores físicos do roteador.",
                ) {
                    hw.leds.forEach { led ->
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(led.name, style = MaterialTheme.typography.bodyMedium)
                                Text(
                                    "trigger: ${led.trigger}",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                            }
                            Switch(
                                checked = led.brightness > 0,
                                onCheckedChange = { on -> vm.setLed(led.name, if (on) led.maxBrightness else 0) },
                                enabled = !state.busy,
                            )
                        }
                    }
                }
            }
        }

        // Privacy / Telemetry Kill-Switch
        item {
            SectionCard(
                title = "Telemetria & Privacidade",
                icon = Icons.Filled.Security,
                helpTip = "Pausa os daemons externos de nuvem/telemetria da TP-Link sem afetar o roteamento local.",
            ) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(
                        onClick = { vm.setTelemetryPrivacy(true) },
                        enabled = !state.busy,
                        modifier = Modifier.weight(1f),
                    ) { Text("Bloquear Telemetria") }
                    OutlinedButton(
                        onClick = { vm.setTelemetryPrivacy(false) },
                        enabled = !state.busy,
                        modifier = Modifier.weight(1f),
                    ) { Text("Restaurar") }
                }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf(
                        "CWMP" to hw.privacy.cwmpEnabled,
                        "FW Check" to hw.privacy.fwCheckEnabled,
                        "Auto Upgrade" to hw.privacy.fwAutoUpgradeEnabled,
                        "BulkData" to hw.privacy.bulkDataEnabled,
                    ).forEach { (lbl, enabled) ->
                        if (enabled != null) {
                            StatusPill(
                                text = "$lbl: ${if (enabled) "ON" else "OFF"}",
                                color = if (enabled) SignalFair else SignalGood,
                            )
                        }
                    }
                }
                if (hw.privacy.daemons.isNotEmpty()) {
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        hw.privacy.daemons.forEach { d ->
                            val lbl = when {
                                !d.running -> "${d.name}: OFF"
                                d.paused -> "${d.name}: PAUSED"
                                else -> "${d.name}: ON"
                            }
                            StatusPill(
                                text = lbl,
                                color = if (!d.running || d.paused) SignalGood else SignalFair,
                            )
                        }
                    }
                }
            }
        }

        // System Daemons
        if (hw.daemons.isNotEmpty()) {
            item {
                SectionCard(title = "Daemons do Sistema", icon = Icons.Filled.Memory) {
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        hw.daemons.forEach { d ->
                            val lbl = when {
                                !d.running -> "${d.name}: OFF"
                                d.paused -> "${d.name}: PAUSED"
                                else -> "${d.name}: OK"
                            }
                            val col = when {
                                !d.running -> MaterialTheme.colorScheme.outline
                                d.paused -> SignalFair
                                else -> SignalGood
                            }
                            StatusPill(lbl, col)
                        }
                    }
                }
            }
        }

        // Network Diagnostics (Ping / Traceroute / Nslookup)
        item {
            SectionCard(title = "Diagnóstico de Rede", icon = Icons.Filled.Lan) {
                OutlinedTextField(
                    value = netDiagTarget,
                    onValueChange = { netDiagTarget = it },
                    label = { Text("Host ou IP") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    FilledTonalButton(onClick = { vm.runNetworkDiag("ping", netDiagTarget) }, enabled = !state.busy && netDiagTarget.isNotBlank()) { Text("Ping") }
                    OutlinedButton(onClick = { vm.runNetworkDiag("traceroute", netDiagTarget) }, enabled = !state.busy && netDiagTarget.isNotBlank()) { Text("Traceroute") }
                    OutlinedButton(onClick = { vm.runNetworkDiag("nslookup", netDiagTarget) }, enabled = !state.busy && netDiagTarget.isNotBlank()) { Text("NSLookup") }
                }
                if (state.diagOutput.isNotBlank()) {
                    Text(
                        text = state.diagOutput.take(3000),
                        style = MaterialTheme.typography.labelSmall,
                        fontFamily = FontFamily.Monospace,
                    )
                }
            }
        }

        // LAN Clients
        item {
            SectionCard(
                title = "Clientes LAN (${state.lanClients.size})",
                icon = Icons.Filled.Devices,
                trailing = {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                        hw.raLifetimeSec?.let { ra ->
                            StatusPill("RA ${ra}s", if (ra >= 180) SignalGood else SignalFair)
                        }
                        IconButton(onClick = { vm.refreshLanClients() }, enabled = !state.busy) {
                            Icon(Icons.Filled.Refresh, contentDescription = "Atualizar clientes LAN")
                        }
                    }
                },
            ) {
                if (hw.lanWiredCount > 0 || hw.lanWifiCount > 0) {
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        StatusPill("Cabo: ${hw.lanWiredCount}", MaterialTheme.colorScheme.primary)
                        StatusPill("Wi-Fi: ${hw.lanWifiCount}", MaterialTheme.colorScheme.tertiary)
                    }
                }
                if (state.lanClients.isEmpty()) {
                    Text("Toque em atualizar para listar clientes cabeados e Wi-Fi ativos.", style = MaterialTheme.typography.bodySmall)
                } else {
                    state.lanClients.forEachIndexed { idx, c ->
                        if (idx > 0) HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.4f))
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(c.hostname.ifBlank { c.ip }, style = MaterialTheme.typography.bodySmall)
                                Text(
                                    "${c.ip} · ${c.mac}",
                                    style = MaterialTheme.typography.labelSmall,
                                    fontFamily = FontFamily.Monospace,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                            }
                            val medLabel = c.mediumLabel.ifBlank { c.iface.ifBlank { "LAN" } }
                            val medColor = when {
                                c.medium == "wired" -> MaterialTheme.colorScheme.primary
                                c.medium.startsWith("wifi") -> MaterialTheme.colorScheme.tertiary
                                else -> MaterialTheme.colorScheme.outline
                            }
                            StatusPill(medLabel, medColor)
                        }
                    }
                }
            }
        }

        // Mobiledog Watchdog
        item {
            SectionCard(
                title = "Mobiledog Watchdog",
                icon = Icons.Filled.Router,
                trailing = { StatusPill(t.mobiledogState.uppercase(), MaterialTheme.colorScheme.primary) },
            ) {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("pause" to "Pausar", "resume" to "Retomar", "stop" to "Parar", "start" to "Iniciar").forEach { (act, lbl) ->
                        FilledTonalButton(onClick = { vm.controlMobiledog(act) }, enabled = !state.busy) { Text(lbl) }
                    }
                }
            }
        }

        // Suspensão & Economia (Deep Sleep S3 + Eco Conectado)
        item {
            val ctx = LocalContext.current
            SleepPowerSectionCard(
                sleep = hw.sleep,
                sleepDiag = hw.sleepDiag,
                busy = state.busy,
                onSuspend = { lvl, timerSec -> vm.startSleep(lvl, timerSec) },
                onWake = { vm.wakeFromSleep() },
                onRefreshDiag = { vm.refreshSleepDiag() },
                onStartDiag = { includeS3Max -> vm.startSleepDiag(includeS3Max) },
                onExportDiag = { vm.exportSleepDiagMarkdown(ctx) },
                onCopyDiag = { vm.copySleepDiagMarkdown(ctx) },
            )
        }

        // Power Actions
        item {
            SectionCard(title = "Energia & Controle RF", icon = Icons.Filled.PowerSettingsNew) {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    FilledTonalButton(onClick = { vm.powerAction("rf_cycle") }, enabled = !state.busy) { Text("Ciclar RF") }
                    OutlinedButton(onClick = { vm.powerAction("airplane_on") }, enabled = !state.busy) { Text("Modo Avião ON") }
                    OutlinedButton(onClick = { vm.powerAction("airplane_off") }, enabled = !state.busy) { Text("Modo Avião OFF") }
                    Button(
                        onClick = { pendingDanger = "modem_reboot" to "Reiniciar Modem (CFUN=1,1)?" },
                        enabled = !state.busy,
                        colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error),
                    ) { Text("Reiniciar Modem") }
                    Button(
                        onClick = { pendingDanger = "router_reboot" to "Reiniciar Roteador NX620v?" },
                        enabled = !state.busy,
                        colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error),
                    ) { Text("Reiniciar Roteador") }
                    OutlinedButton(
                        onClick = { confirmRevertAll = true },
                        enabled = !state.busy,
                    ) {
                        Icon(Icons.Filled.Restore, contentDescription = null)
                        Text(" Reverter Tudo")
                    }
                }
            }
        }

        // Storage mounts
        if (hw.storage.isNotEmpty()) {
            item {
                SectionCard(title = "Armazenamento", icon = Icons.Filled.SettingsEthernet) {
                    hw.storage.forEach { m ->
                        Text(
                            text = "${m.mount}: ${m.usedMb} / ${m.totalMb} MB (${m.usePct})",
                            style = MaterialTheme.typography.bodySmall,
                            fontFamily = FontFamily.Monospace,
                        )
                    }
                }
            }
        }
    }
}

private fun formatSleepMinutesShort(totalMin: Int): String {
    if (totalMin <= 0) return "0 min"
    val d = totalMin / 1440
    val h = (totalMin % 1440) / 60
    val m = totalMin % 60
    return buildList {
        if (d > 0) add("${d}d")
        if (h > 0) add("${h}h")
        if (m > 0) add("${m}min")
    }.joinToString(" ")
}

private fun formatSleepSecondsCompact(sec: Double): String {
    val s = sec.toInt().coerceAtLeast(0)
    if (s < 60) return "${s}s"
    val d = s / 86400
    val h = (s % 86400) / 3600
    val m = (s % 3600) / 60
    val remS = s % 60
    return when {
        d > 0 -> "${d}d ${h}h"
        h > 0 -> "${h}h ${m}m"
        else -> String.format(Locale.US, "%dm %02ds", m, remS)
    }
}

private fun sleepWakeReasonLabel(reason: String): String = when (reason) {
    "wps" -> "WPS"
    "rtc", "timer" -> "Timer RTC"
    "telegram" -> "Telegram"
    "sms" -> "SMS"
    "manual" -> "Manual"
    "modem" -> "Modem"
    "button" -> "Botão"
    "busy" -> "Ocupado"
    "error" -> "Falha S3"
    else -> reason.ifBlank { "--" }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun SleepPowerSectionCard(
    sleep: SleepStatusInfo,
    sleepDiag: SleepDiagStatusInfo,
    busy: Boolean,
    onSuspend: (String, Int) -> Unit,
    onWake: () -> Unit,
    onRefreshDiag: () -> Unit,
    onStartDiag: (Boolean) -> Unit,
    onExportDiag: () -> Unit,
    onCopyDiag: () -> Unit,
) {
    val maxDays = sleep.maxTimerDays.coerceAtLeast(1)
    val sem = LocalNxSemanticColors.current
    var selectedLevel by remember(sleep.s3Supported) {
        mutableStateOf(if (sleep.s3Supported) "s3_fast" else "eco")
    }
    var dropdownExpanded by remember { mutableStateOf(false) }
    var timerEnabled by remember { mutableStateOf(false) }
    var days by remember { mutableIntStateOf(0) }
    var hours by remember { mutableIntStateOf(1) }
    var mins by remember { mutableIntStateOf(30) }
    var confirmOpen by remember { mutableStateOf(false) }
    var diagOpen by remember { mutableStateOf(false) }
    var diagIncludeS3Max by remember { mutableStateOf(true) }

    LaunchedEffect(diagOpen, sleepDiag.running) {
        if (diagOpen) {
            onRefreshDiag()
        }
        while (diagOpen && sleepDiag.running) {
            delay(3_000L)
            onRefreshDiag()
        }
    }

    val isEcoActive = sleep.sleeping && sleep.level == "eco"
    val isS3 = selectedLevel == "s3_fast" || selectedLevel == "s3_max"
    val totalMin = if (timerEnabled) days * 1440 + hours * 60 + mins else 0
    val timerLabel = formatSleepMinutesShort(totalMin)

    val levelLabel = when (selectedLevel) {
        "eco" -> "Nível 1 · Eco Conectado — PDN 0 s"
        "s3_max" -> "Nível 3 · S3 Máximo (CFUN=0) — PDN ~19 s"
        else -> "Nível 2 · S3 Rápido (CFUN=4) — PDN ~16 s"
    }
    val levelName = when (selectedLevel) {
        "eco" -> "Eco Conectado"
        "s3_max" -> "S3 Máximo (CFUN=0)"
        else -> "S3 Rápido (CFUN=4)"
    }
    val pdnBadge = when (selectedLevel) {
        "eco" -> "PDN: 0 s · Wi-Fi ~9 s"
        "s3_max" -> "PDN: ~19 s · Wi-Fi ~9 s"
        else -> "PDN: ~16 s · Wi-Fi ~9 s"
    }
    val whatOff = when (selectedLevel) {
        "eco" -> "Wi-Fi 2.4/5 GHz, LEDs frontais, CPU em economia"
        "s3_max" -> "Tudo do S3 Rápido + alimentação do chip SIM"
        else -> "CPUs (S3), ventoinha, Wi-Fi (PCIe), Ethernet 2.5G, LEDs, rádio 4G/5G"
    }
    val baseWake = if (selectedLevel == "eco") {
        "WPS, Telegram (/acordar), SMS (ACORDAR/WAKE), cabo/VPN"
    } else {
        "Botão físico WPS"
    }
    val howWake = when {
        isS3 && !sleep.wpsWakeReady && timerEnabled && totalMin > 0 ->
            "Apenas Timer RTC ($timerLabel) — WPS indisponível"
        isS3 && !sleep.wpsWakeReady ->
            "WPS indisponível (ative o Timer RTC)"
        timerEnabled && totalMin > 0 ->
            "$baseWake + Timer ($timerLabel)"
        else -> baseWake
    }

    val blockedReason = when {
        isS3 && !sleep.s3Supported ->
            "Suspensão S3 não suportada neste kernel — use o Nível 1 (Eco Conectado)."
        isS3 && !sleep.wpsWakeReady && totalMin <= 0 ->
            "WPS Wake indisponível neste kernel. Para entrar em S3 com segurança, ative o Timer RTC ou use o Nível 1 (Eco Conectado)."
        timerEnabled && totalMin <= 0 ->
            "Defina ao menos 1 minuto no timer."
        else -> ""
    }
    val warnText = if (blockedReason.isEmpty() && isS3 && !sleep.wpsWakeReady && totalMin > 0) {
        "Atenção: o botão WPS não acordará este firmware — o despertar dependerá apenas do Timer RTC ($timerLabel)."
    } else ""

    val canSuspend = !busy && !isEcoActive && !sleep.transitioning && !sleepDiag.running && blockedReason.isEmpty()

    if (diagOpen) {
        val diagScroll = rememberScrollState()
        val rtcOk = sleep.rtcSupported || sleepDiag.rtcSupported
        AlertDialog(
            onDismissRequest = { diagOpen = false },
            title = { Text("Diagnóstico de suspensão") },
            text = {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .verticalScroll(diagScroll),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Text(
                        "Executa automaticamente os níveis disponíveis (Eco 10 s, S3 Rápido 20 s e opcionalmente S3 Máximo 20 s) via Timer RTC. Durante o S3 não há nenhum polling extra — o relatório .md sanitizado é montado apenas após cada despertar (~2 min no total).",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    if (!rtcOk) {
                        Text(
                            "Timer RTC indisponível neste kernel — o diagnóstico automático exige wakealarm para garantir o retorno seguro.",
                            style = MaterialTheme.typography.bodySmall,
                            color = SignalFair,
                        )
                    }
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Checkbox(
                            checked = diagIncludeS3Max && sleep.s3Supported,
                            enabled = !sleepDiag.running && sleep.s3Supported,
                            onCheckedChange = { diagIncludeS3Max = it },
                        )
                        Column(modifier = Modifier.weight(1f)) {
                            Text("Incluir Nível 3 · S3 Máximo (CFUN=0)", style = MaterialTheme.typography.bodySmall)
                            Text(
                                "Desmarque se o chip SIM exigir PIN ao reiniciar.",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    }

                    if (sleepDiag.running) {
                        Surface(
                            color = MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.45f),
                            shape = RoundedCornerShape(10.dp),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Column(
                                modifier = Modifier.padding(10.dp),
                                verticalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                Text(
                                    sleepDiag.currentStep.ifBlank { "Executando bateria..." },
                                    style = MaterialTheme.typography.labelMedium,
                                    color = MaterialTheme.colorScheme.onPrimaryContainer,
                                )
                                LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                                Text(
                                    "Wi-Fi e internet caem temporariamente durante o S3. Este painel reconecta automaticamente ao acordar.",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = MaterialTheme.colorScheme.onPrimaryContainer.copy(alpha = 0.85f),
                                )
                            }
                        }
                    }

                    if (sleepDiag.error.isNotBlank()) {
                        Text(
                            sleepDiag.error,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.error,
                        )
                    }

                    if (sleepDiag.steps.isNotEmpty()) {
                        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            sleepDiag.steps.forEach { st ->
                                val (pillLabel, pillColor) = when (st.status) {
                                    "ok" -> "OK" to sem.success
                                    "warn" -> "Alerta" to sem.warning
                                    "fail" -> "Falha" to MaterialTheme.colorScheme.error
                                    "running" -> "Testando" to MaterialTheme.colorScheme.primary
                                    "skipped" -> "Ignorado" to MaterialTheme.colorScheme.outline
                                    else -> "Pendente" to MaterialTheme.colorScheme.outline
                                }
                                Surface(
                                    color = MaterialTheme.colorScheme.surfaceContainerHighest.copy(alpha = 0.5f),
                                    shape = RoundedCornerShape(10.dp),
                                    modifier = Modifier.fillMaxWidth(),
                                ) {
                                    Column(
                                        modifier = Modifier.padding(8.dp),
                                        verticalArrangement = Arrangement.spacedBy(3.dp),
                                    ) {
                                        Row(
                                            modifier = Modifier.fillMaxWidth(),
                                            horizontalArrangement = Arrangement.SpaceBetween,
                                            verticalAlignment = Alignment.CenterVertically,
                                        ) {
                                            Text(
                                                st.label.ifBlank { st.level },
                                                style = MaterialTheme.typography.labelMedium,
                                                modifier = Modifier.weight(1f),
                                            )
                                            StatusPill(text = pillLabel, color = pillColor)
                                        }
                                        if (st.status in listOf("ok", "warn", "fail")) {
                                            val v4Tag = if (st.nativeIpv4Ok) "IPv4 nativo" else if (st.ipv4Ok) "IPv4 OK" else "IPv4 falha"
                                            val v6Tag = if (st.ipv6Ok) "IPv6 OK" else "IPv6 falha"
                                            Text(
                                                String.format(
                                                    Locale.US,
                                                    "%.1fs · %s · espúrios=%d · Wi-Fi %.1fs · PDN %.1fs · %s · %s",
                                                    st.durationSec,
                                                    sleepWakeReasonLabel(st.wakeReason),
                                                    st.spuriousWakes,
                                                    st.wifiSec,
                                                    st.pdnSec,
                                                    v4Tag,
                                                    v6Tag,
                                                ),
                                                style = MaterialTheme.typography.labelSmall,
                                                fontFamily = FontFamily.Monospace,
                                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                            )
                                        }
                                        if (st.note.isNotBlank()) {
                                            Text(
                                                st.note,
                                                style = MaterialTheme.typography.labelSmall,
                                                color = if (st.status == "fail") MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
                                            )
                                        }
                                    }
                                }
                            }
                        }
                    }

                    if (sleepDiag.hasReport && !sleepDiag.running) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            FilledTonalButton(
                                onClick = onExportDiag,
                                enabled = !busy,
                                modifier = Modifier.weight(1f),
                            ) {
                                Icon(Icons.Filled.Download, contentDescription = null)
                                Text(" Baixar .md")
                            }
                            OutlinedButton(
                                onClick = onCopyDiag,
                                enabled = !busy,
                                modifier = Modifier.weight(1f),
                            ) {
                                Icon(Icons.Filled.ContentCopy, contentDescription = null)
                                Text(" Copiar .md")
                            }
                        }
                    }
                }
            },
            confirmButton = {
                Button(
                    onClick = { onStartDiag(diagIncludeS3Max && sleep.s3Supported) },
                    enabled = !busy && !sleepDiag.running && !isEcoActive && !sleep.transitioning && rtcOk,
                ) {
                    Text(if (sleepDiag.hasReport) "Testar novamente" else "Iniciar bateria")
                }
            },
            dismissButton = {
                TextButton(onClick = { diagOpen = false }) { Text("Fechar") }
            },
        )
    }

    if (confirmOpen) {
        AlertDialog(
            onDismissRequest = { confirmOpen = false },
            title = { Text("Entrar em $levelName?") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Será desligado: $whatOff.", style = MaterialTheme.typography.bodySmall)
                    Text("Como acordar: $howWake.", style = MaterialTheme.typography.bodySmall)
                    Text("Retorno esperado: $pdnBadge.", style = MaterialTheme.typography.bodySmall)
                    if (selectedLevel == "s3_max") {
                        Text(
                            "Atenção: CFUN=0 corta a alimentação do chip SIM. Se o SIM tiver PIN ativo, será necessário desbloqueá-lo após acordar.",
                            style = MaterialTheme.typography.bodySmall,
                            color = SignalFair,
                        )
                    }
                    if (isS3 && !sleep.wpsWakeReady && totalMin > 0) {
                        Text(
                            "Aviso: WPS Wake indisponível — o roteador só voltará após $timerLabel (Timer RTC).",
                            style = MaterialTheme.typography.bodySmall,
                            color = SignalFair,
                        )
                    }
                }
            },
            confirmButton = {
                Button(onClick = {
                    confirmOpen = false
                    onSuspend(selectedLevel, if (timerEnabled) totalMin * 60 else 0)
                }) { Text("Confirmar suspensão") }
            },
            dismissButton = {
                TextButton(onClick = { confirmOpen = false }) { Text("Cancelar") }
            },
        )
    }

    SectionCard(
        title = "Suspensão & Economia",
        icon = Icons.Filled.Bedtime,
        trailing = {
            StatusPill(
                text = if (sleep.wpsWakeReady) "WPS: Pronto" else "WPS: Indisponível",
                color = if (sleep.wpsWakeReady) SignalGood else SignalFair,
            )
        },
    ) {
        if (isEcoActive) {
            Surface(
                color = MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.55f),
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            "Em Eco Conectado · Wi-Fi e LEDs off",
                            style = MaterialTheme.typography.labelLarge,
                            color = MaterialTheme.colorScheme.onPrimaryContainer,
                        )
                        val remTxt = if (sleep.remainingSec > 0) " · Timer: ${formatSleepSecondsCompact(sleep.remainingSec.toDouble())}" else ""
                        Text(
                            "4G/5G, Telegram e SMS ativos$remTxt",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onPrimaryContainer.copy(alpha = 0.85f),
                        )
                    }
                    Button(onClick = onWake, enabled = !busy) {
                        Text("Acordar")
                    }
                }
            }
        }

        // Rótulo + ícone de ajuda (?) + badge PDN
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            NxHelpLabel(
                text = "Nível de suspensão",
                tip = "Nível 1 · Eco Conectado (PDN: 0 s · Wi-Fi: ~9 s): desliga Wi-Fi 2.4/5 GHz e LEDs e coloca a CPU em economia, mantendo 4G/5G e Ethernet ativos. Acorda via WPS, Telegram (/acordar), SMS (ACORDAR/WAKE), painel ou timer.\n\n" +
                    "Nível 2 · S3 Rápido — CFUN=4 (PDN: ~16 s · Wi-Fi: ~9 s): suspensão profunda em RAM (S3). Desliga CPUs, ventoinha, Wi-Fi (PCIe), Ethernet 2.5G, LEDs e rádio 4G/5G, mantendo o chip SIM pronto. Acorda via botão físico WPS ou Timer RTC.\n\n" +
                    "Nível 3 · S3 Máximo — CFUN=0 (PDN: ~19 s · Wi-Fi: ~9 s): igual ao S3 Rápido e também corta a alimentação do chip SIM (~3 s mais lento; evite se o SIM exigir PIN). Acorda via WPS ou Timer RTC.",
            )
            StatusPill(text = pdnBadge, color = MaterialTheme.colorScheme.primary)
        }

        // Menu dropdown de níveis
        ExposedDropdownMenuBox(
            expanded = dropdownExpanded,
            onExpandedChange = { if (!isEcoActive && !busy) dropdownExpanded = !dropdownExpanded },
        ) {
            OutlinedTextField(
                value = levelLabel,
                onValueChange = {},
                readOnly = true,
                enabled = !isEcoActive && !busy,
                trailingIcon = { ExposedDropdownMenuDefaults.TrailingIcon(expanded = dropdownExpanded) },
                modifier = Modifier.fillMaxWidth().menuAnchor(ExposedDropdownMenuAnchorType.PrimaryNotEditable, enabled = !isEcoActive && !busy),
                singleLine = true,
            )
            ExposedDropdownMenu(
                expanded = dropdownExpanded,
                onDismissRequest = { dropdownExpanded = false },
            ) {
                DropdownMenuItem(
                    text = { Text("Nível 1 · Eco Conectado — PDN 0 s (Telegram/SMS/WPS)") },
                    onClick = { selectedLevel = "eco"; dropdownExpanded = false },
                )
                DropdownMenuItem(
                    text = { Text("Nível 2 · S3 Rápido (CFUN=4) — PDN ~16 s (Recomendado)") },
                    enabled = sleep.s3Supported,
                    onClick = { selectedLevel = "s3_fast"; dropdownExpanded = false },
                )
                DropdownMenuItem(
                    text = { Text("Nível 3 · S3 Máximo (CFUN=0) — PDN ~19 s (Desliga SIM)") },
                    enabled = sleep.s3Supported,
                    onClick = { selectedLevel = "s3_max"; dropdownExpanded = false },
                )
            }
        }

        // Blocos "O que desliga" e "Como acordar"
        Surface(
            color = MaterialTheme.colorScheme.surfaceContainerHighest.copy(alpha = 0.55f),
            shape = RoundedCornerShape(10.dp),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(
                modifier = Modifier.padding(10.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Text("O que desliga: $whatOff", style = MaterialTheme.typography.bodySmall)
                Text("Como acordar: $howWake", style = MaterialTheme.typography.bodySmall)
            }
        }

        val notice = blockedReason.ifEmpty { warnText }
        if (notice.isNotEmpty()) {
            Text(
                text = notice,
                style = MaterialTheme.typography.bodySmall,
                color = SignalFair,
            )
        }

        // Switch + contagem regressiva DD : HH : MM
        Surface(
            color = MaterialTheme.colorScheme.surfaceContainerHighest.copy(alpha = 0.45f),
            shape = RoundedCornerShape(12.dp),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(
                modifier = Modifier.padding(12.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("Despertar por timer", style = MaterialTheme.typography.labelLarge)
                        Text(
                            text = when {
                                !timerEnabled -> "Desligado — acorda apenas manualmente"
                                totalMin > 0 -> "Acorda automaticamente em $timerLabel"
                                else -> "Defina ao menos 1 minuto"
                            },
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    Switch(
                        checked = timerEnabled,
                        enabled = !isEcoActive && !busy,
                        onCheckedChange = { timerEnabled = it },
                    )
                }

                if (timerEnabled) {
                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.4f))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceEvenly,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        SleepUnitPicker(
                            label = "dias",
                            value = days,
                            onInc = { days = if (days >= maxDays) 0 else days + 1 },
                            onDec = { days = if (days <= 0) maxDays else days - 1 },
                        )
                        Text(":", style = MaterialTheme.typography.headlineSmall, fontFamily = FontFamily.Monospace)
                        SleepUnitPicker(
                            label = "horas",
                            value = hours,
                            onInc = { hours = if (hours >= 23) 0 else hours + 1 },
                            onDec = { hours = if (hours <= 0) 23 else hours - 1 },
                        )
                        Text(":", style = MaterialTheme.typography.headlineSmall, fontFamily = FontFamily.Monospace)
                        SleepUnitPicker(
                            label = "min",
                            value = mins,
                            onInc = { mins = if (mins + 5 > 59) 0 else mins + 5 },
                            onDec = { mins = if (mins - 5 < 0) 55 else mins - 5 },
                        )
                    }
                }
            }
        }

        // Resumo discreto do último sono (sem variação térmica)
        sleep.lastSleep?.let { last ->
            val errSuffix = if (last.error.isNotBlank()) " · ${last.error}" else ""
            Text(
                text = String.format(
                    Locale.US,
                    "Último sono: %s · %s · %s · PDN em %.1f s%s",
                    last.levelLabel.ifBlank { last.level },
                    formatSleepSecondsCompact(last.durationSec),
                    sleepWakeReasonLabel(last.wakeReason),
                    last.pdnSec,
                    errSuffix,
                ),
                style = MaterialTheme.typography.labelSmall,
                fontFamily = FontFamily.Monospace,
                color = if (last.error.isNotBlank()) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Button(
                onClick = { confirmOpen = true },
                enabled = canSuspend,
                modifier = Modifier.weight(1f),
            ) {
                Icon(Icons.Filled.Bedtime, contentDescription = null)
                Text("  Suspender agora")
            }
            OutlinedButton(
                onClick = { diagOpen = true },
                enabled = !busy,
            ) {
                Icon(Icons.Filled.BugReport, contentDescription = null)
                Text(if (sleepDiag.running) " Rodando..." else " Diagnóstico")
            }
        }
    }
}

@Composable
private fun SleepUnitPicker(
    label: String,
    value: Int,
    onInc: () -> Unit,
    onDec: () -> Unit,
) {
    Column(
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        OutlinedButton(
            onClick = onInc,
            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 2.dp),
            modifier = Modifier.height(30.dp),
        ) { Text("+") }
        Box(
            contentAlignment = Alignment.Center,
            modifier = Modifier.width(56.dp),
        ) {
            Text(
                text = String.format(Locale.US, "%02d", value),
                style = MaterialTheme.typography.headlineSmall,
                fontWeight = FontWeight.Bold,
                fontFamily = FontFamily.Monospace,
                textAlign = TextAlign.Center,
            )
        }
        OutlinedButton(
            onClick = onDec,
            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 2.dp),
            modifier = Modifier.height(30.dp),
        ) { Text("−") }
        Text(
            text = label,
            style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}
