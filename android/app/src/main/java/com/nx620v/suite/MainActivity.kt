package com.nx620v.suite

import android.content.Intent
import android.graphics.Color as AndroidColor
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import androidx.lifecycle.ViewModelProvider
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.CellTower
import androidx.compose.material.icons.filled.DarkMode
import androidx.compose.material.icons.filled.Dashboard
import androidx.compose.material.icons.filled.DeleteOutline
import androidx.compose.material.icons.filled.FiberManualRecord
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.LightMode
import androidx.compose.material.icons.filled.Map
import androidx.compose.material.icons.filled.Memory
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material.icons.filled.MonitorHeart
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PhoneInTalk
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Public
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.RestartAlt
import androidx.compose.material.icons.filled.SatelliteAlt
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.SettingsInputAntenna
import androidx.compose.material.icons.filled.SimCard
import androidx.compose.material.icons.filled.Sms
import androidx.compose.material.icons.filled.Speed
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material.icons.filled.Terminal
import androidx.compose.material.icons.filled.VpnKey
import androidx.compose.material.icons.filled.Wifi
import androidx.compose.material.icons.filled.WifiOff
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationDrawerItem
import androidx.compose.material3.NavigationDrawerItemDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.material3.rememberDrawerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.nx620v.suite.core.LocalNetworkPermission
import com.nx620v.suite.data.QuickDiagResultInfo
import com.nx620v.suite.data.UpdateRelease
import com.nx620v.suite.data.UpdateStatus
import com.nx620v.suite.ui.theme.SignalFair
import com.nx620v.suite.ui.theme.SignalGood
import java.util.Locale
import com.nx620v.suite.ui.Destination
import com.nx620v.suite.ui.MainViewModel
import com.nx620v.suite.ui.components.DangerConfirmDialog
import com.nx620v.suite.ui.components.NxTooltip
import com.nx620v.suite.ui.components.ReleaseNotesDialog
import com.nx620v.suite.ui.components.RouterSettingsDialog
import com.nx620v.suite.ui.components.StatusPill
import com.nx620v.suite.ui.components.UpdateBanner
import com.nx620v.suite.ui.screens.AnatelScreen
import com.nx620v.suite.ui.screens.AntennaScreen
import com.nx620v.suite.ui.screens.AppInfoScreen
import com.nx620v.suite.ui.screens.CommsScreen
import com.nx620v.suite.ui.screens.DdnsScreen
import com.nx620v.suite.ui.screens.EngineeringScreen
import com.nx620v.suite.ui.screens.EsimScreen
import com.nx620v.suite.ui.screens.HardwareScreen
import com.nx620v.suite.ui.screens.OverviewScreen
import com.nx620v.suite.ui.screens.PhoneScreen
import com.nx620v.suite.ui.screens.RadioScreen
import com.nx620v.suite.ui.screens.SpeedtestScreen
import com.nx620v.suite.ui.screens.StarlinkScreen
import com.nx620v.suite.ui.screens.TelegramScreen
import com.nx620v.suite.ui.screens.WifiScreen
import com.nx620v.suite.ui.screens.WireguardScreen
import com.nx620v.suite.ui.theme.LocalNxSemanticColors
import com.nx620v.suite.ui.theme.NX620vTheme
import com.nx620v.suite.ui.theme.SignalFair
import com.nx620v.suite.ui.theme.SignalGood
import com.nx620v.suite.ui.theme.SignalPoor
import com.nx620v.suite.update.AppUpdater
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        installSplashScreen()
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        dispatchDeepLink(intent)
        setContent {
            val vm: MainViewModel = viewModel()
            val uiState by vm.state.collectAsStateWithLifecycle()
            val systemDark = isSystemInDarkTheme()
            val darkTheme = when (uiState.themeMode) {
                "light" -> false
                "dark" -> true
                else -> systemDark
            }
            LaunchedEffect(darkTheme) {
                enableEdgeToEdge(
                    statusBarStyle = if (darkTheme) {
                        SystemBarStyle.dark(AndroidColor.TRANSPARENT)
                    } else {
                        SystemBarStyle.light(AndroidColor.TRANSPARENT, AndroidColor.TRANSPARENT)
                    },
                    navigationBarStyle = if (darkTheme) {
                        SystemBarStyle.dark(AndroidColor.TRANSPARENT)
                    } else {
                        SystemBarStyle.light(AndroidColor.TRANSPARENT, AndroidColor.TRANSPARENT)
                    },
                )
            }
            NX620vTheme(darkTheme = darkTheme) {
                NX620vApp(vm = vm, isDarkTheme = darkTheme)
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        dispatchDeepLink(intent)
    }

    private fun dispatchDeepLink(intent: Intent?) {
        val raw = intent?.dataString ?: return
        ViewModelProvider(this)[MainViewModel::class.java].handleDeepLinkUri(raw)
    }
}

private fun Destination.icon(): ImageVector = when (this) {
    Destination.OVERVIEW -> Icons.Filled.Dashboard
    Destination.RADIO -> Icons.Filled.CellTower
    Destination.ANATEL -> Icons.Filled.Map
    Destination.ANTENNA -> Icons.Filled.SettingsInputAntenna
    Destination.HARDWARE -> Icons.Filled.Memory
    Destination.WIREGUARD -> Icons.Filled.VpnKey
    Destination.DDNS -> Icons.Filled.Public
    Destination.WIFI -> Icons.Filled.Wifi
    Destination.SPEEDTEST -> Icons.Filled.Speed
    Destination.STARLINK -> Icons.Filled.SatelliteAlt
    Destination.ESIM -> Icons.Filled.SimCard
    Destination.PHONE -> Icons.Filled.PhoneInTalk
    Destination.COMMS -> Icons.Filled.Sms
    Destination.TELEGRAM -> Icons.AutoMirrored.Filled.Send
    Destination.ENGINEERING -> Icons.Filled.Terminal
    Destination.APP -> Icons.Filled.Info
}

private val DRAWER_SECTIONS: List<Pair<String, List<Destination>>> = listOf(
    "Monitoramento" to listOf(Destination.OVERVIEW, Destination.SPEEDTEST),
    "Celular & Rádio" to listOf(Destination.RADIO, Destination.ANATEL, Destination.ANTENNA, Destination.STARLINK, Destination.ESIM, Destination.PHONE, Destination.COMMS),
    "Rede & Sistema" to listOf(Destination.WIFI, Destination.WIREGUARD, Destination.DDNS, Destination.TELEGRAM, Destination.HARDWARE, Destination.ENGINEERING),
)

private const val TELEGRAM_INVITE_URL =
    "https://t.me/rfsystems?text=Ol%C3%A1!%20Instalei%20o%20NX620v%20Suite%20no%20meu%20roteador%20e%20gostaria%20de%20solicitar%20um%20convite%20para%20ativar%20o%20Boot%20Autom%C3%A1tico."
private const val SELF_HOSTED_GUIDE_URL =
    "https://github.com/londresarthur/nx620v-suite/blob/main/docs/how-to/servidor-nx-acs-self-hosted.md"

private val BOTTOM_DESTINATIONS = listOf(
    Destination.OVERVIEW,
    Destination.RADIO,
    Destination.SPEEDTEST,
    Destination.WIFI,
    Destination.HARDWARE,
)

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun NX620vApp(
    vm: MainViewModel = viewModel(),
    isDarkTheme: Boolean = isSystemInDarkTheme(),
) {
    val state by vm.state.collectAsStateWithLifecycle()
    val sem = LocalNxSemanticColors.current
    val drawerState = rememberDrawerState(DrawerValue.Closed)
    val scope = rememberCoroutineScope()
    val snackbarHostState = remember { SnackbarHostState() }
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current
    var hasPromptedLocalNet by rememberSaveable { mutableStateOf(false) }
    var releaseNotesTarget by remember { mutableStateOf<UpdateRelease?>(null) }
    var showSessionDialog by remember { mutableStateOf(false) }
    var sessionNameInput by remember { mutableStateOf("") }
    var showRevertAllDialog by remember { mutableStateOf(false) }

    fun handleInstallStaged(release: UpdateRelease, sessionId: Int) {
        if (!vm.canInstallPackages()) {
            scope.launch {
                snackbarHostState.showSnackbar("Permita instalar apps desconhecidos e toque em Instalar novamente.")
            }
            runCatching { context.startActivity(vm.createInstallPermissionIntent()) }
        } else {
            vm.commitStagedUpdate(release, sessionId)
        }
    }

    val localNetworkLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestPermission(),
    ) { granted ->
        vm.onLocalNetworkPermissionChanged(granted || LocalNetworkPermission.isGranted(context))
    }

    val nxAcsPickerLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenDocument(),
    ) { uri ->
        if (uri != null) {
            val raw = runCatching {
                context.contentResolver.openInputStream(uri)?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }
            }.getOrNull()
            if (!raw.isNullOrBlank()) {
                vm.importNxAcsBundle(raw)
            }
        }
    }

    LaunchedEffect(Unit) {
        if (LocalNetworkPermission.isRequired()) {
            val granted = LocalNetworkPermission.isGranted(context)
            vm.onLocalNetworkPermissionChanged(granted)
            if (!granted && !hasPromptedLocalNet) {
                hasPromptedLocalNet = true
                localNetworkLauncher.launch(LocalNetworkPermission.PERMISSION)
            }
        }
    }

    DisposableEffect(lifecycleOwner, context) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME && LocalNetworkPermission.isRequired()) {
                vm.onLocalNetworkPermissionChanged(LocalNetworkPermission.isGranted(context))
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }

    LaunchedEffect(state.snackbarMessage) {
        val msg = state.snackbarMessage
        if (msg != null) {
            snackbarHostState.showSnackbar(msg)
            vm.clearSnackbar()
        }
    }

    if (state.quickDiagOpen) {
        QuickDiagDialog(
            loading = state.quickDiagLoading,
            result = state.quickDiagResult,
            error = state.quickDiagError,
            onRetest = { vm.runQuickDiag() },
            onDismiss = { vm.closeQuickDiag() },
        )
    }

    if (state.showSettingsDialog) {
        RouterSettingsDialog(
            initial = state.config,
            detectedGateway = state.detectedGateway,
            tlsFingerprint = state.tlsFingerprint,
            onDismiss = { vm.openSettings(false) },
            onSave = { vm.saveConfigAndConnect(it) },
            onWakeViaLan = { vm.wakeNxRouterViaLan() },
            onImportNxAcs = { nxAcsPickerLauncher.launch(arrayOf("application/json", "text/plain", "*/*")) },
            onResetCertPin = { vm.resetPinnedCertificate() },
        )
    }

    releaseNotesTarget?.let { rel ->
        ReleaseNotesDialog(
            release = rel,
            onDismiss = { releaseNotesTarget = null },
        )
    }

    state.pendingEnrollInvite?.let { invite ->
        var routerName by remember(invite.ticket) {
            mutableStateOf(invite.label.ifBlank { "NX620v" })
        }
        var adminPass by remember(invite.ticket) { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { if (!state.routerAcsBusy) vm.dismissPendingEnrollInvite() },
            title = { Text("Ativar Boot Automático") },
            text = {
                Column(
                    modifier = Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Text(
                        "Sua senha de administrador é cifrada localmente no NX620v com HPKE pós-quântico (ML-KEM-768 + X25519) antes do envio.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    if (invite.enrollUrl.isNotBlank()) {
                        Text(
                            text = "Servidor: ${invite.enrollUrl}",
                            style = MaterialTheme.typography.labelMedium,
                            fontWeight = FontWeight.SemiBold,
                        )
                    }
                    if (invite.expiresAt.isNotBlank()) {
                        val formattedExp = remember(invite.expiresAt) {
                            runCatching {
                                val dt = Instant.parse(invite.expiresAt).atZone(ZoneId.systemDefault())
                                DateTimeFormatter.ofPattern("dd/MM/yyyy HH:mm").format(dt)
                            }.getOrDefault(invite.expiresAt)
                        }
                        Text(
                            text = if (invite.expired) {
                                "Este convite já expirou."
                            } else {
                                "Convite válido até: $formattedExp"
                            },
                            style = MaterialTheme.typography.labelSmall,
                            color = if (invite.expired) SignalPoor else MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    if (state.nxRouterOffline) {
                        Text(
                            text = "O painel embarcado (nx-router) ainda não está ativo na LAN. Acorde-o primeiro e depois conclua a ativação.",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.error,
                        )
                        OutlinedButton(
                            enabled = !state.busy && !state.routerAcsBusy,
                            onClick = { vm.wakeNxRouterViaLan() },
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Text("Acordar NX620v na LAN")
                        }
                    }
                    OutlinedTextField(
                        value = routerName,
                        onValueChange = { routerName = it },
                        label = { Text("Nome deste roteador") },
                        singleLine = true,
                        enabled = !state.routerAcsBusy,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = adminPass,
                        onValueChange = { adminPass = it },
                        label = { Text("Senha Superadmin") },
                        singleLine = true,
                        enabled = !state.routerAcsBusy,
                        visualTransformation = PasswordVisualTransformation(),
                        modifier = Modifier.fillMaxWidth(),
                    )
                    if (state.routerAcsBusy) {
                        LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                    }
                }
            },
            dismissButton = {
                TextButton(
                    enabled = !state.routerAcsBusy,
                    onClick = { vm.dismissPendingEnrollInvite() },
                ) { Text("Cancelar") }
            },
            confirmButton = {
                Button(
                    enabled = !state.routerAcsBusy && !invite.expired && !state.nxRouterOffline,
                    onClick = {
                        vm.enrollRouterWithInvite(
                            ticket = invite.ticket,
                            name = routerName.ifBlank { "NX620v" },
                            adminPass = adminPass,
                        )
                    },
                ) { Text("Ativar") }
            },
        )
    }

    if (state.showAcsEnrollSuccessDialog && state.routerAcsStatus?.enrolled == true) {
        AlertDialog(
            onDismissRequest = { vm.dismissAcsEnrollSuccessDialog() },
            title = { Text("Boot Automático ativado") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(
                        "Este NX620v agora desperta o painel automaticamente após qualquer reinício.",
                        style = MaterialTheme.typography.bodySmall,
                    )
                    Text(
                        "Seus ajustes pessoais já serão reaplicados automaticamente após o reinício. Você pode ajustar isso em Persistência pós-boot.",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            },
            dismissButton = {
                TextButton(
                    onClick = {
                        vm.dismissAcsEnrollSuccessDialog()
                        vm.openBootProfileDialog()
                    },
                ) {
                    Text("Persistência pós-boot")
                }
            },
            confirmButton = {
                Button(onClick = { vm.dismissAcsEnrollSuccessDialog() }) {
                    Text("Concluir")
                }
            },
        )
    }

    if (state.bootProfileDialogOpen) {
        val rp = state.rebootPrompt
        val mode = rp.mode
        AlertDialog(
            onDismissRequest = { if (!state.bootProfileBusy) vm.closeBootProfileDialog() },
            title = { Text("Persistência pós-boot") },
            text = {
                Column(
                    modifier = Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Text(
                        "Define o que o painel faz com seus ajustes em RAM (cooler, CPU, HWNAT, LEDs, privacidade, Wi-Fi 160 MHz, TxP, RF e WireGuard) ao reiniciar o NX620v. Funciona com ou sem Boot Automático (nx-acs).",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    Text(
                        "Comportamento ao reiniciar",
                        style = MaterialTheme.typography.labelMedium,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        listOf("auto" to "Automático", "prompt" to "Perguntar", "off" to "Desligado").forEach { (id, lbl) ->
                            FilterChip(
                                selected = mode == id,
                                onClick = { if (!state.bootProfileBusy && mode != id) vm.setBootReapplyMode(id) },
                                enabled = !state.bootProfileBusy,
                                label = { Text(lbl, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                                modifier = Modifier.weight(1f),
                            )
                        }
                    }
                    Text(
                        text = when (mode) {
                            "auto" -> "Reaplica automaticamente os itens salvos logo após o reinício, sem abrir janela de confirmação."
                            "prompt" -> "Mostra uma janela de confirmação quando você abrir o painel após um reinício."
                            else -> "Não reaplica nenhum ajuste após reinício; o roteador inicia com os padrões originais."
                        },
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    rp.lastRun?.let { lr ->
                        val trig = if (lr.trigger == "auto") "Automático" else "Manual"
                        val timeStr = runCatching {
                            java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault())
                                .format(java.util.Date((lr.ts * 1000.0).toLong()))
                        }.getOrDefault("--:--")
                        Surface(
                            shape = RoundedCornerShape(10.dp),
                            color = if (lr.ok) {
                                MaterialTheme.colorScheme.secondaryContainer
                            } else {
                                MaterialTheme.colorScheme.errorContainer
                            },
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Text(
                                text = if (lr.ok) {
                                    "Última reaplicação ($trig · $timeStr): ${lr.applied.size} item(ns) aplicados."
                                } else {
                                    "Última reaplicação ($trig · $timeStr): ${lr.applied.size} aplicados, erro em ${lr.errors.keys.joinToString(", ")}."
                                },
                                style = MaterialTheme.typography.labelSmall,
                                color = if (lr.ok) {
                                    MaterialTheme.colorScheme.onSecondaryContainer
                                } else {
                                    MaterialTheme.colorScheme.onErrorContainer
                                },
                                modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp),
                            )
                        }
                    }
                    HorizontalDivider()
                    Text(
                        "Ajustes salvos para reaplicação (${rp.items.size})",
                        style = MaterialTheme.typography.labelMedium,
                        fontWeight = FontWeight.SemiBold,
                    )
                    if (rp.items.isEmpty()) {
                        Text(
                            "Nenhum ajuste personalizado salvo para reaplicação pós-boot.",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    } else {
                        rp.items.forEach { item ->
                            Surface(
                                shape = RoundedCornerShape(10.dp),
                                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .padding(start = 10.dp, end = 4.dp, top = 6.dp, bottom = 6.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Column(modifier = Modifier.weight(1f)) {
                                        Text(item.label, style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.Medium)
                                        Text(item.detail, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                    }
                                    IconButton(
                                        onClick = { vm.removeBootProfileItem(item.key) },
                                        enabled = !state.bootProfileBusy,
                                    ) {
                                        Icon(
                                            Icons.Filled.DeleteOutline,
                                            contentDescription = "Remover da lista pós-boot",
                                            modifier = Modifier.size(18.dp),
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            },
            dismissButton = {
                if (rp.items.isNotEmpty()) {
                    TextButton(
                        enabled = !state.bootProfileBusy,
                        onClick = { vm.applyAllBootProfile() },
                    ) {
                        Text("Reaplicar agora")
                    }
                }
            },
            confirmButton = {
                Button(
                    enabled = !state.bootProfileBusy,
                    onClick = { vm.closeBootProfileDialog() },
                ) {
                    Text("Fechar")
                }
            },
        )
    }

    state.tlsPinMismatch?.let { mismatch ->
        AlertDialog(
            onDismissRequest = { vm.dismissTlsPinMismatch() },
            title = { Text("Certificado TLS alterado") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        "O certificado HTTPS do NX620v mudou — isso é normal após reinstalar a suíte do zero ou resetar o roteador. Deseja limpar o certificado salvo e confiar no novo?",
                        style = MaterialTheme.typography.bodySmall,
                    )
                    Text(
                        text = "Anterior: ${mismatch.expectedSha256.take(29)}…\nNovo:     ${mismatch.actualSha256.take(29)}…",
                        style = MaterialTheme.typography.labelSmall,
                        fontFamily = FontFamily.Monospace,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            },
            dismissButton = {
                TextButton(onClick = { vm.dismissTlsPinMismatch() }) {
                    Text("Cancelar")
                }
            },
            confirmButton = {
                Button(onClick = { vm.resetPinnedCertificate() }) {
                    Text("Limpar TLS e reconectar")
                }
            },
        )
    }

    val routerVerStatus = state.routerUpdateStatus
    val routerVerCode = routerVerStatus?.currentVersion?.let { AppUpdater.parseVersionCode(it) } ?: 0
    val showCompulsoryRouterSync =
        state.connected &&
            !state.nxRouterOffline &&
            routerVerCode in 1 until BuildConfig.VERSION_CODE

    if (showCompulsoryRouterSync) {
        AlertDialog(
            onDismissRequest = { /* Atualização obrigatória da suíte embarcada antes de usar o app mais novo */ },
            title = { Text("Atualização obrigatória do NX620v") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(
                        "A suíte embarcada no NX620v está na v${routerVerStatus?.currentVersion.orEmpty()}, enquanto este aplicativo está na v${BuildConfig.VERSION_NAME}. Atualize a suíte no roteador para manter compatibilidade total.",
                        style = MaterialTheme.typography.bodySmall,
                    )
                    if (state.compulsoryRouterUpdateActive) {
                        Text(
                            text = state.compulsoryRouterUpdateStage.ifBlank { "Atualizando NX620v…" },
                            style = MaterialTheme.typography.labelMedium,
                            fontWeight = FontWeight.Medium,
                        )
                        LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                    }
                    state.compulsoryRouterUpdateError?.let { err ->
                        Text(
                            text = err,
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.error,
                        )
                    }
                }
            },
            confirmButton = {
                Button(
                    enabled = !state.compulsoryRouterUpdateActive,
                    onClick = { vm.runCompulsoryRouterSync() },
                ) {
                    Text(if (state.compulsoryRouterUpdateActive) "Atualizando…" else "Atualizar NX620v agora")
                }
            },
        )
    }

    val acsStatus = state.routerAcsStatus
    val showAcsWelcomePrompt =
        state.connected &&
            !showCompulsoryRouterSync &&
            acsStatus != null &&
            !acsStatus.enrolled &&
            !state.acsPromptDismissedForever &&
            !state.acsPromptDismissedSession &&
            state.pendingEnrollInvite == null &&
            !state.showSettingsDialog &&
            !state.rebootPrompt.pending

    if (showAcsWelcomePrompt) {
        AlertDialog(
            onDismissRequest = { vm.dismissAcsPrompt(forever = false) },
            title = { Text("Ativar Boot Automático no NX620v") },
            text = {
                Column(
                    modifier = Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Text(
                        "Com o Boot Automático ativo, o painel desperta sozinho após qualquer reboot ou queda de energia — mesmo sob CGNAT — dispensando reabrir aplicativos no PC ou celular.",
                        style = MaterialTheme.typography.bodySmall,
                    )
                    Text(
                        "Sua senha Superadmin é cifrada localmente no roteador com HPKE pós-quântico, o túnel abre por poucos segundos no boot e você pode desvincular em 1 clique (Kill Switch). Se não pretende hospedar um servidor próprio, solicite um convite gratuito (sujeito à disponibilidade) diretamente ao autor no Telegram.",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    Button(
                        onClick = {
                            runCatching {
                                context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(TELEGRAM_INVITE_URL)))
                            }
                        },
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Icon(Icons.AutoMirrored.Filled.Send, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(8.dp))
                        Text("Solicitar convite no Telegram (@rfsystems)")
                    }
                    OutlinedButton(
                        onClick = {
                            vm.dismissAcsPrompt(forever = false)
                            vm.selectDestination(Destination.APP)
                        },
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text("Já tenho um convite")
                    }
                    TextButton(
                        onClick = {
                            runCatching {
                                context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(SELF_HOSTED_GUIDE_URL)))
                            }
                        },
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text("Hospedar servidor próprio (self-hosted)")
                    }
                }
            },
            dismissButton = {
                TextButton(onClick = { vm.dismissAcsPrompt(forever = true) }) {
                    Text("Não mostrar novamente")
                }
            },
            confirmButton = {
                TextButton(onClick = { vm.dismissAcsPrompt(forever = false) }) {
                    Text("Lembrar depois")
                }
            },
        )
    }

    if (state.rebootPrompt.pending && state.rebootPrompt.items.isNotEmpty()) {
        val items = state.rebootPrompt.items
        val itemKeysSig = items.joinToString("|") { it.key }
        var selectedKeys by remember(state.rebootPrompt.bootEpochSec, itemKeysSig) {
            mutableStateOf(items.map { it.key }.toSet())
        }
        AlertDialog(
            onDismissRequest = { /* Require explicit button to dismiss permanently */ },
            title = { Text("Roteador reiniciado") },
            text = {
                Column(
                    modifier = Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Text(
                        "O NX620v reiniciou e perdeu configurações mantidas apenas em RAM. Selecione o que deseja reaplicar agora:",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    items.forEach { item ->
                        val checked = item.key in selectedKeys
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable {
                                    selectedKeys = if (checked) selectedKeys - item.key else selectedKeys + item.key
                                },
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Checkbox(
                                checked = checked,
                                onCheckedChange = { c ->
                                    selectedKeys = if (c) selectedKeys + item.key else selectedKeys - item.key
                                },
                            )
                            Column(modifier = Modifier.weight(1f)) {
                                Text(item.label, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium)
                                Text(item.detail, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                        }
                    }
                }
            },
            dismissButton = {
                TextButton(onClick = { vm.dismissRebootPrompt() }) {
                    Text("Ignorar")
                }
            },
            confirmButton = {
                Button(
                    enabled = selectedKeys.isNotEmpty() && !state.busy,
                    onClick = { vm.applyRebootPrompt(selectedKeys) },
                ) {
                    Text("Aplicar selecionadas")
                }
            },
        )
    }

    if (showSessionDialog) {
        AlertDialog(
            onDismissRequest = { showSessionDialog = false },
            title = { Text("Iniciar gravação de sessão RF") },
            text = {
                OutlinedTextField(
                    value = sessionNameInput,
                    onValueChange = { sessionNameInput = it },
                    label = { Text("Nome da sessão") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
            },
            dismissButton = {
                TextButton(onClick = { showSessionDialog = false }) { Text("Cancelar") }
            },
            confirmButton = {
                Button(
                    onClick = {
                        vm.startRecordingSession(sessionNameInput.trim().ifBlank { "Sessão RF" })
                        showSessionDialog = false
                    },
                ) { Text("Gravar") }
            },
        )
    }

    if (showRevertAllDialog) {
        DangerConfirmDialog(
            title = "Reverter todas as modificações?",
            message = "Restaura controle de fábrica da ventoinha, CPU schedutil, HWNAT, telemetria, Diag TCP desligado, bandas padrão de rádio e Wi-Fi 5 GHz em 80 MHz.",
            confirmLabel = "Reverter tudo",
            onDismiss = { showRevertAllDialog = false },
            onConfirm = {
                showRevertAllDialog = false
                vm.revertAllMods()
            },
        )
    }

    ModalNavigationDrawer(
        drawerState = drawerState,
        gesturesEnabled = state.destination != Destination.ANATEL || drawerState.isOpen,
        drawerContent = {
            ModalDrawerSheet(
                drawerContainerColor = MaterialTheme.colorScheme.surfaceContainerLow,
                modifier = Modifier.verticalScroll(rememberScrollState()),
            ) {
                Spacer(Modifier.height(12.dp))
                // Top Header with NX Badge + Light/Dark Theme Button right at the top
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 20.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Surface(
                        shape = RoundedCornerShape(12.dp),
                        color = MaterialTheme.colorScheme.primaryContainer,
                        modifier = Modifier.size(40.dp),
                    ) {
                        Box(contentAlignment = Alignment.Center) {
                            Text(
                                text = "NX",
                                style = MaterialTheme.typography.titleSmall,
                                fontWeight = FontWeight.Bold,
                                color = MaterialTheme.colorScheme.onPrimaryContainer,
                            )
                        }
                    }
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            "NX620v Suite",
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.Bold,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                        val fwSub = state.telemetry.firmwareVersion.takeIf { it.isNotBlank() }?.let { "FW $it" }
                        Text(
                            text = listOfNotNull(state.config.host, fwSub ?: "v${BuildConfig.VERSION_NAME}").joinToString(" · "),
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    Surface(
                        shape = RoundedCornerShape(999.dp),
                        color = MaterialTheme.colorScheme.secondaryContainer,
                        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                        onClick = { vm.toggleLightDarkTheme(isDarkTheme) },
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(5.dp),
                        ) {
                            Icon(
                                imageVector = if (isDarkTheme) Icons.Filled.LightMode else Icons.Filled.DarkMode,
                                contentDescription = if (isDarkTheme) "Ativar tema claro" else "Ativar tema escuro",
                                tint = MaterialTheme.colorScheme.onSecondaryContainer,
                                modifier = Modifier.size(16.dp),
                            )
                            Text(
                                text = if (isDarkTheme) "Claro" else "Escuro",
                                style = MaterialTheme.typography.labelSmall,
                                fontWeight = FontWeight.SemiBold,
                                color = MaterialTheme.colorScheme.onSecondaryContainer,
                            )
                        }
                    }
                }

                // Quick Status Chips (1:1 with Web mobile drawer)
                val t = state.telemetry
                val lockLabel = if (t.lock.enabled) {
                    "Trava: ${t.lock.earfcn ?: "-"}${t.lock.pci?.let { " P$it" }.orEmpty()}"
                } else "Livre"
                val throtState = t.throttling.state
                val throtLabel = when (throtState) {
                    "throttling" -> "Throttling"
                    "warning" -> "Alerta térmico"
                    "normal" -> "Térmico OK"
                    else -> "Térmico --"
                }
                val rp = state.rebootPrompt
                val bootMode = rp.mode
                val bootCount = rp.items.size
                val bootHasErr = rp.lastRun?.ok == false
                val bootLabel = when (bootMode) {
                    "auto" -> if (bootCount > 0) "Pós-boot: Auto ($bootCount)" else "Pós-boot: Auto"
                    "prompt" -> if (bootCount > 0) "Pós-boot: Perguntar ($bootCount)" else "Pós-boot: Perguntar"
                    else -> "Pós-boot: Off"
                }
                FlowRow(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 20.dp, vertical = 6.dp),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    NxTooltip(tip = "Mostra se o modem está travado em uma célula/PCI específica ou livre para trocar de torre.") {
                        StatusPill(
                            text = lockLabel,
                            color = if (t.lock.enabled) MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.clickable {
                                vm.selectDestination(Destination.RADIO)
                                scope.launch { drawerState.close() }
                            },
                        )
                    }
                    NxTooltip(tip = "Monitora limitação térmica do SoC/PA e redução automática de clock da CPU.") {
                        StatusPill(
                            text = throtLabel,
                            color = when (throtState) {
                                "throttling" -> SignalPoor
                                "warning" -> SignalFair
                                "normal" -> sem.success
                                else -> MaterialTheme.colorScheme.onSurfaceVariant
                            },
                            modifier = Modifier.clickable {
                                vm.selectDestination(Destination.HARDWARE)
                                scope.launch { drawerState.close() }
                            },
                        )
                    }
                    NxTooltip(tip = "Define se seus ajustes em RAM (cooler, Wi-Fi 160 MHz, RF, WireGuard) são reaplicados após reiniciar.") {
                        StatusPill(
                            text = bootLabel,
                            color = when {
                                bootHasErr -> SignalPoor
                                bootMode == "auto" -> sem.success
                                bootMode == "prompt" -> SignalFair
                                else -> MaterialTheme.colorScheme.onSurfaceVariant
                            },
                            modifier = Modifier.clickable {
                                scope.launch { drawerState.close() }
                                vm.openBootProfileDialog()
                            },
                        )
                    }
                }

                val hasUpdateBadge = state.updateStatus is UpdateStatus.Available ||
                    state.updateStatus is UpdateStatus.ReadyToInstall ||
                    state.routerUpdateStatus?.updateAvailable == true

                DRAWER_SECTIONS.forEach { (sectionTitle, destinations) ->
                    HorizontalDivider(
                        modifier = Modifier.padding(horizontal = 20.dp, vertical = 6.dp),
                        color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.6f),
                    )
                    Text(
                        text = sectionTitle.uppercase(),
                        style = MaterialTheme.typography.labelSmall,
                        fontWeight = FontWeight.SemiBold,
                        color = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.padding(horizontal = 24.dp, vertical = 3.dp),
                    )
                    destinations.forEach { dest ->
                        NavigationDrawerItem(
                            label = { Text(dest.label) },
                            icon = { Icon(dest.icon(), contentDescription = null) },
                            selected = state.destination == dest,
                            onClick = {
                                vm.selectDestination(dest)
                                scope.launch { drawerState.close() }
                            },
                            modifier = Modifier.padding(NavigationDrawerItemDefaults.ItemPadding),
                        )
                    }
                }

                HorizontalDivider(
                    modifier = Modifier.padding(horizontal = 20.dp, vertical = 6.dp),
                    color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.6f),
                )
                Text(
                    text = "APLICATIVO",
                    style = MaterialTheme.typography.labelSmall,
                    fontWeight = FontWeight.SemiBold,
                    color = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.padding(horizontal = 24.dp, vertical = 3.dp),
                )
                NavigationDrawerItem(
                    label = { Text("Aplicativo & Atualizações") },
                    icon = { Icon(Destination.APP.icon(), contentDescription = null) },
                    badge = if (hasUpdateBadge) {
                        { StatusPill("NOVA", SignalGood) }
                    } else null,
                    selected = state.destination == Destination.APP,
                    onClick = {
                        vm.selectDestination(Destination.APP)
                        scope.launch { drawerState.close() }
                    },
                    modifier = Modifier.padding(NavigationDrawerItemDefaults.ItemPadding),
                )
                NavigationDrawerItem(
                    label = { Text("Conexão do Roteador") },
                    icon = { Icon(Icons.Filled.Settings, contentDescription = null) },
                    selected = false,
                    onClick = {
                        scope.launch { drawerState.close() }
                        vm.openSettings(true)
                    },
                    modifier = Modifier.padding(NavigationDrawerItemDefaults.ItemPadding),
                )

                // Drawer Footer Actions (Record RF Session + Revert All, 1:1 with Web mobile drawer)
                HorizontalDivider(
                    modifier = Modifier.padding(horizontal = 20.dp, vertical = 8.dp),
                    color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.6f),
                )
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 20.dp, vertical = 4.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    val recId = state.recordingSessionId
                    if (recId != null) {
                        NxTooltip(
                            tip = "Encerra e salva a sessão de gravação RF atual.",
                            modifier = Modifier.weight(1f),
                        ) {
                            Button(
                                onClick = {
                                    scope.launch { drawerState.close() }
                                    vm.stopRecordingSession()
                                },
                                colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error),
                                enabled = state.connected && !state.busy,
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Icon(Icons.Filled.Stop, contentDescription = null, modifier = Modifier.size(16.dp))
                                Spacer(Modifier.width(6.dp))
                                Text("Parar #$recId", maxLines = 1)
                            }
                        }
                    } else {
                        NxTooltip(
                            tip = "Grava a telemetria RF e térmica em sessão para exportar depois em CSV ou JSONL.",
                            modifier = Modifier.weight(1f),
                        ) {
                            OutlinedButton(
                                onClick = {
                                    scope.launch { drawerState.close() }
                                    val now = DateTimeFormatter.ofPattern("HH:mm:ss").format(Instant.now().atZone(ZoneId.systemDefault()))
                                    sessionNameInput = "Sessão $now"
                                    showSessionDialog = true
                                },
                                enabled = state.connected && !state.busy,
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Icon(Icons.Filled.FiberManualRecord, contentDescription = null, tint = SignalPoor, modifier = Modifier.size(14.dp))
                                Spacer(Modifier.width(6.dp))
                                Text("Gravar RF", maxLines = 1)
                            }
                        }
                    }
                    NxTooltip(tip = "Devolve o roteador aos padrões de fábrica (preserva SSID, senha e TxP do Wi-Fi).") {
                        OutlinedButton(
                            onClick = {
                                scope.launch { drawerState.close() }
                                showRevertAllDialog = true
                            },
                            enabled = state.connected && !state.busy,
                            colors = ButtonDefaults.outlinedButtonColors(contentColor = MaterialTheme.colorScheme.error),
                        ) {
                            Icon(Icons.Filled.RestartAlt, contentDescription = "Reverter modificações", modifier = Modifier.size(18.dp))
                        }
                    }
                }
                Spacer(Modifier.height(16.dp))
            }
        },
    ) {
        Scaffold(
            snackbarHost = { SnackbarHost(snackbarHostState) },
            topBar = {
                Column {
                    TopAppBar(
                        colors = TopAppBarDefaults.topAppBarColors(
                            containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
                            titleContentColor = MaterialTheme.colorScheme.onSurface,
                        ),
                        navigationIcon = {
                            IconButton(onClick = { scope.launch { drawerState.open() } }) {
                                Icon(Icons.Filled.Menu, contentDescription = "Menu")
                            }
                        },
                        title = {
                            Text(
                                text = state.destination.label,
                                fontWeight = FontWeight.SemiBold,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        },
                        actions = {
                            StatusPill(
                                text = if (state.wsConnected) "Ao vivo" else if (state.connected) state.config.host else "Offline",
                                color = if (state.connected) sem.success else SignalPoor,
                                modifier = Modifier
                                    .padding(end = 4.dp)
                                    .clickable { vm.openSettings(true) },
                            )
                            IconButton(
                                onClick = { vm.openQuickDiag() },
                                enabled = state.connected,
                            ) {
                                Icon(
                                    Icons.Filled.MonitorHeart,
                                    contentDescription = "Diagnóstico rápido",
                                    tint = if (state.connected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                            }
                            IconButton(onClick = { vm.togglePolling() }) {
                                Icon(
                                    if (state.pollingPaused) Icons.Filled.PlayArrow else Icons.Filled.Pause,
                                    contentDescription = if (state.pollingPaused) "Retomar atualização" else "Pausar atualização",
                                )
                            }
                            IconButton(
                                onClick = {
                                    when (state.destination) {
                                        Destination.WIFI -> vm.refreshWifi()
                                        Destination.WIREGUARD -> vm.refreshWireguard()
                                        Destination.DDNS -> vm.refreshDdns()
                                        Destination.HARDWARE -> vm.refreshHardware()
                                        Destination.ESIM -> vm.loadEsim()
                                        Destination.PHONE -> vm.refreshPhone(includeLog = true)
                                        Destination.TELEGRAM -> vm.refreshTelegram()
                                        Destination.ANATEL -> vm.refreshAnatelAll()
                                        Destination.SPEEDTEST -> {
                                            vm.checkOoklaStatus()
                                            vm.refreshNetloadStatus()
                                        }
                                        Destination.ANTENNA -> vm.refreshAntennaPage()
                                        else -> vm.refreshTelemetryNow(includeExtraRf = false)
                                    }
                                },
                                enabled = !state.busy && !state.netloadBusy && !state.anatelBusy,
                            ) {
                                Icon(Icons.Filled.Refresh, contentDescription = "Atualizar")
                            }
                        },
                    )
                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                    if (state.busy) {
                        LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                    }
                    if (state.destination != Destination.APP) {
                        UpdateBanner(
                            status = state.updateStatus,
                            onDownload = { vm.downloadAndStageUpdate(it) },
                            onInstall = { rel, sid -> handleInstallStaged(rel, sid) },
                            onShowNotes = { releaseNotesTarget = it },
                            onDismiss = { vm.dismissUpdateBanner() },
                        )
                    }
                    if (state.bootstrapStatus.isNotBlank()) {
                        Surface(
                            color = MaterialTheme.colorScheme.secondaryContainer,
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Text(
                                text = state.bootstrapStatus,
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSecondaryContainer,
                                modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp),
                            )
                        }
                    } else if (state.nxRouterOffline && state.config.useEmbeddedDaemon && state.localNetworkGranted) {
                        Surface(
                            color = MaterialTheme.colorScheme.tertiaryContainer,
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(horizontal = 16.dp, vertical = 8.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(10.dp),
                            ) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(
                                        text = "nx-router offline em ${state.config.host}:${state.config.routerPort}",
                                        style = MaterialTheme.typography.labelLarge,
                                        fontWeight = FontWeight.SemiBold,
                                        color = MaterialTheme.colorScheme.onTertiaryContainer,
                                    )
                                    Text(
                                        text = "Se o roteador ligou sem internet, inicie o serviço pela LAN.",
                                        style = MaterialTheme.typography.bodySmall,
                                        color = MaterialTheme.colorScheme.onTertiaryContainer,
                                    )
                                }
                                TextButton(
                                    onClick = {
                                        if (state.config.password.isNotBlank()) {
                                            vm.wakeNxRouterViaLan()
                                        } else {
                                            vm.openSettings(true)
                                        }
                                    },
                                    enabled = !state.busy,
                                ) {
                                    Text(
                                        text = if (state.config.password.isNotBlank()) "Iniciar via LAN" else "Configurar",
                                        fontWeight = FontWeight.SemiBold,
                                        color = MaterialTheme.colorScheme.onTertiaryContainer,
                                    )
                                }
                            }
                        }
                    }
                    if (!state.localNetworkGranted && LocalNetworkPermission.isRequired()) {
                        val canPromptAgain = !hasPromptedLocalNet ||
                            LocalNetworkPermission.shouldShowRationale(context)
                        LocalNetworkPermissionBanner(
                            canPromptAgain = canPromptAgain,
                            onGrantClick = {
                                if (canPromptAgain) {
                                    hasPromptedLocalNet = true
                                    localNetworkLauncher.launch(LocalNetworkPermission.PERMISSION)
                                } else {
                                    runCatching { context.startActivity(LocalNetworkPermission.createAppSettingsIntent(context)) }
                                }
                            },
                            onOpenSettingsClick = {
                                runCatching { context.startActivity(LocalNetworkPermission.createAppSettingsIntent(context)) }
                            },
                        )
                    }
                }
            },
            bottomBar = {
                Column {
                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                    NavigationBar(containerColor = MaterialTheme.colorScheme.surfaceContainerLow) {
                        BOTTOM_DESTINATIONS.forEach { dest ->
                            NavigationBarItem(
                                selected = state.destination == dest,
                                onClick = { vm.selectDestination(dest) },
                                icon = { Icon(dest.icon(), contentDescription = dest.label) },
                                label = { Text(dest.label, maxLines = 1, softWrap = false, overflow = TextOverflow.Ellipsis) },
                            )
                        }
                    }
                }
            },
        ) { innerPadding ->
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(innerPadding),
            ) {
                when (state.destination) {
                    Destination.OVERVIEW -> OverviewScreen(state, vm = vm, onNavigate = { vm.selectDestination(it) })
                    Destination.RADIO -> RadioScreen(state, vm)
                    Destination.ANATEL -> AnatelScreen(state, vm)
                    Destination.ANTENNA -> AntennaScreen(state, vm)
                    Destination.HARDWARE -> HardwareScreen(state, vm)
                    Destination.WIREGUARD -> WireguardScreen(state, vm)
                    Destination.DDNS -> DdnsScreen(state, vm)
                    Destination.WIFI -> WifiScreen(state, vm)
                    Destination.SPEEDTEST -> SpeedtestScreen(state, vm)
                    Destination.STARLINK -> StarlinkScreen(state, vm)
                    Destination.ESIM -> EsimScreen(state, vm)
                    Destination.PHONE -> PhoneScreen(state, vm)
                    Destination.COMMS -> CommsScreen(state, vm)
                    Destination.TELEGRAM -> TelegramScreen(state, vm)
                    Destination.ENGINEERING -> EngineeringScreen(state, vm)
                    Destination.APP -> AppInfoScreen(
                        state = state,
                        vm = vm,
                        onInstallStaged = { rel, sid -> handleInstallStaged(rel, sid) },
                        onShowReleaseNotes = { releaseNotesTarget = it },
                    )
                }
            }
        }
    }
}

@Composable
private fun LocalNetworkPermissionBanner(
    canPromptAgain: Boolean,
    onGrantClick: () -> Unit,
    onOpenSettingsClick: () -> Unit,
) {
    Surface(
        color = MaterialTheme.colorScheme.errorContainer,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Icon(
                imageVector = Icons.Filled.WifiOff,
                contentDescription = null,
                tint = MaterialTheme.colorScheme.onErrorContainer,
            )
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "Permissão de rede local necessária",
                    style = MaterialTheme.typography.labelLarge,
                    fontWeight = FontWeight.SemiBold,
                    color = MaterialTheme.colorScheme.onErrorContainer,
                )
                Text(
                    text = "Autorize o acesso à rede local para que o app alcance seu NX620v na LAN.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onErrorContainer,
                )
            }
            if (canPromptAgain) {
                TextButton(onClick = onGrantClick) {
                    Text(
                        text = "Permitir",
                        color = MaterialTheme.colorScheme.onErrorContainer,
                        fontWeight = FontWeight.SemiBold,
                    )
                }
            } else {
                TextButton(onClick = onOpenSettingsClick) {
                    Text(
                        text = "Ajustes",
                        color = MaterialTheme.colorScheme.onErrorContainer,
                        fontWeight = FontWeight.SemiBold,
                    )
                }
            }
        }
    }
}

@Composable
private fun QuickDiagDialog(
    loading: Boolean,
    result: QuickDiagResultInfo?,
    error: String?,
    onRetest: () -> Unit,
    onDismiss: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = {
            Text(
                text = "Diagnóstico Rápido",
                fontWeight = FontWeight.SemiBold,
            )
        },
        text = {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                if (loading) {
                    LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                    Text(
                        text = "Testando IPv4, IPv6, DNS, HTTPS e MTU em paralelo…",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                } else if (!error.isNullOrBlank()) {
                    Text(
                        text = error,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.error,
                    )
                } else if (result != null) {
                    val toneColor = when (result.tone) {
                        "success" -> SignalGood
                        "warning" -> SignalFair
                        else -> SignalPoor
                    }
                    Surface(
                        color = toneColor.copy(alpha = 0.14f),
                        shape = RoundedCornerShape(10.dp),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 10.dp, vertical = 8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text(
                                text = result.verdict,
                                style = MaterialTheme.typography.bodySmall,
                                fontWeight = FontWeight.Medium,
                                color = MaterialTheme.colorScheme.onSurface,
                                modifier = Modifier.weight(1f),
                            )
                            if (result.totalMs > 0) {
                                Text(
                                    text = String.format(Locale.US, "%.1f s", result.totalMs / 1000.0),
                                    style = MaterialTheme.typography.labelSmall,
                                    fontFamily = FontFamily.Monospace,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    modifier = Modifier.padding(start = 8.dp),
                                )
                            }
                        }
                    }

                    Surface(
                        shape = RoundedCornerShape(10.dp),
                        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Column(modifier = Modifier.fillMaxWidth()) {
                            result.checks.forEachIndexed { idx, chk ->
                                if (idx > 0) {
                                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.6f))
                                }
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .padding(horizontal = 10.dp, vertical = 8.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                ) {
                                    Column(modifier = Modifier.weight(1f)) {
                                        Text(
                                            text = chk.name,
                                            style = MaterialTheme.typography.bodySmall,
                                            fontWeight = FontWeight.SemiBold,
                                        )
                                        if (chk.detail.isNotBlank()) {
                                            Text(
                                                text = chk.detail,
                                                style = MaterialTheme.typography.labelSmall,
                                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                            )
                                        }
                                    }
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                                    ) {
                                        Text(
                                            text = chk.ms?.let { "${it.toInt()} ms" } ?: "--",
                                            style = MaterialTheme.typography.labelSmall,
                                            fontFamily = FontFamily.Monospace,
                                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        )
                                        val (pillTxt, pillCol) = when (chk.status) {
                                            "ok" -> "OK" to SignalGood
                                            "warn" -> "AVISO" to SignalFair
                                            else -> "FALHA" to SignalPoor
                                        }
                                        StatusPill(text = pillTxt, color = pillCol)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = onRetest, enabled = !loading) {
                Text(if (loading) "Testando…" else "Testar novamente")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Fechar")
            }
        },
    )
}
