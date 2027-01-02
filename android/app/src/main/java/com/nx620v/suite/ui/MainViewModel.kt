package com.nx620v.suite.ui

import android.app.Application
import android.content.ClipData
import android.content.ClipboardManager
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.widget.Toast
import androidx.core.content.FileProvider
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.nx620v.suite.BuildConfig
import com.nx620v.suite.core.CertPinMismatchException
import com.nx620v.suite.core.EnrollDeepLink
import com.nx620v.suite.core.LocalNetworkPermission
import com.nx620v.suite.core.NxRouterClient
import com.nx620v.suite.core.NxRouterJsonMapper
import com.nx620v.suite.core.OfflineBootstrapHelper
import com.nx620v.suite.core.ParsedEnrollInvite
import com.nx620v.suite.core.RouterConfig
import com.nx620v.suite.core.SettingsStore
import com.nx620v.suite.core.SshBridge
import com.nx620v.suite.core.TPLinkGdprClient
import com.nx620v.suite.data.AnatelCluster
import com.nx620v.suite.data.AnatelSite
import com.nx620v.suite.data.AnatelStatus
import com.nx620v.suite.data.anatel.ActiveCarrierObs
import com.nx620v.suite.data.anatel.LocalAnatelStore
import com.nx620v.suite.data.anatel.ServingRfObservation
import com.nx620v.suite.data.BandScanEntry
import com.nx620v.suite.data.BeamformingSnapshot
import com.nx620v.suite.data.ConfigProfileItem
import com.nx620v.suite.data.DdnsStatus
import com.nx620v.suite.data.EsimInfo
import com.nx620v.suite.data.EstimatedTower
import com.nx620v.suite.data.HardwareOverview
import com.nx620v.suite.data.LanClientInfo
import com.nx620v.suite.data.ModDistribution
import com.nx620v.suite.data.NetloadState
import com.nx620v.suite.data.NxRouterRemoteGateway
import com.nx620v.suite.data.OoklaServer
import com.nx620v.suite.data.OoklaStatus
import com.nx620v.suite.data.PhoneAccount
import com.nx620v.suite.data.PhoneJournal
import com.nx620v.suite.data.PhoneStatus
import com.nx620v.suite.data.QuickDiagResultInfo
import com.nx620v.suite.data.RankDistribution
import com.nx620v.suite.data.RebootPromptState
import com.nx620v.suite.data.RfModRankSample
import com.nx620v.suite.data.RfPerfProfile
import com.nx620v.suite.data.RfSessionInfo
import com.nx620v.suite.data.RouterAcsStatus
import com.nx620v.suite.data.RouterUpdateStatus
import com.nx620v.suite.data.SignalSample
import com.nx620v.suite.data.SimInfo
import com.nx620v.suite.data.SmsSendResult
import com.nx620v.suite.data.SpeedtestHistoryItem
import com.nx620v.suite.data.SpeedtestLiveState
import com.nx620v.suite.data.StarlinkStatus
import com.nx620v.suite.data.TelegramStatus
import com.nx620v.suite.data.TelemetrySnapshot
import com.nx620v.suite.data.UiCatalogs
import com.nx620v.suite.data.UnifiedSmsInbox
import com.nx620v.suite.data.UpdateRelease
import com.nx620v.suite.data.UpdateStatus
import com.nx620v.suite.data.WifiFullState
import com.nx620v.suite.data.WgPeerExport
import com.nx620v.suite.data.WgStatus
import com.nx620v.suite.update.AppUpdater
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlin.math.roundToInt
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import okhttp3.WebSocket
import java.io.File
import java.util.Locale
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicLong

enum class Destination(val label: String) {
    OVERVIEW("Visão Geral"),
    RADIO("Rádio"),
    ANATEL("Mapa Anatel"),
    ANTENNA("Antena & MIMO"),
    HARDWARE("Hardware"),
    WIREGUARD("WireGuard"),
    DDNS("DDNS"),
    WIFI("Wi-Fi"),
    SPEEDTEST("Speedtest"),
    STARLINK("Starlink D2D"),
    ESIM("eSIM"),
    PHONE("Telefone"),
    COMMS("Comms"),
    TELEGRAM("Bot Telegram"),
    ENGINEERING("Engenharia"),
    APP("Aplicativo"),
}

data class TlsPinMismatchPrompt(
    val expectedSha256: String,
    val actualSha256: String,
)

data class AppUiState(
    val config: RouterConfig = RouterConfig(),
    val destination: Destination = Destination.OVERVIEW,
    val connected: Boolean = false,
    val wsConnected: Boolean = false,
    val nxRouterOffline: Boolean = false,
    val tlsFingerprint: String = "",
    val bootstrapStatus: String = "",
    val localNetworkGranted: Boolean = true,
    val pollingPaused: Boolean = false,
    val busy: Boolean = false,
    val connectionError: String? = null,
    val showSettingsDialog: Boolean = false,
    val detectedGateway: String? = null,
    val snackbarMessage: String? = null,
    val telemetry: TelemetrySnapshot = TelemetrySnapshot(),
    val signalHistory: List<SignalSample> = emptyList(),
    val modRankHistory: List<RfModRankSample> = emptyList(),
    val rankDistribution: RankDistribution = RankDistribution(),
    val dlModDistribution: ModDistribution = ModDistribution(),
    val ulModDistribution: ModDistribution = ModDistribution(),
    val hardware: HardwareOverview = HardwareOverview(),
    val lanClients: List<LanClientInfo> = emptyList(),
    val diagOutput: String = "",
    val quickDiagOpen: Boolean = false,
    val quickDiagLoading: Boolean = false,
    val quickDiagResult: QuickDiagResultInfo? = null,
    val quickDiagError: String? = null,
    val wifi: WifiFullState = WifiFullState(),
    val txpDrop5gDbm: Int? = null,
    val txpDrop2gDbm: Int? = null,
    val rfPerf: RfPerfProfile? = null,
    val rfPerfPendingRenegotiation: Boolean = false,
    val configProfiles: List<ConfigProfileItem> = emptyList(),
    val rebootPrompt: RebootPromptState = RebootPromptState(),
    val bootProfileDialogOpen: Boolean = false,
    val bootProfileBusy: Boolean = false,
    val siteSurveyOutput: String = "",
    val bandScanResults: List<BandScanEntry> = emptyList(),
    val bandScanProgress: String = "",
    val starlink: StarlinkStatus = StarlinkStatus(),
    val wireguard: WgStatus = WgStatus(),
    val wgExportModal: WgPeerExport? = null,
    val ddns: DdnsStatus = DdnsStatus(),
    val esim: EsimInfo? = null,
    val ooklaStatus: OoklaStatus = OoklaStatus(),
    val ooklaServers: List<OoklaServer> = emptyList(),
    val ooklaCatalogCount: Int = 0,
    val selectedOoklaServerId: Int? = null,
    val selectedOoklaServer: OoklaServer? = null,
    val speedtest: SpeedtestLiveState = SpeedtestLiveState(),
    val speedtestHistory: List<SpeedtestHistoryItem> = emptyList(),
    val netload: NetloadState = NetloadState(),
    val netloadBusy: Boolean = false,
    val autoDownloadUpdates: Boolean = false,
    val updateStatus: UpdateStatus = UpdateStatus.Idle,
    val routerUpdateStatus: RouterUpdateStatus? = null,
    val routerUpdateBusy: Boolean = false,
    val compulsoryRouterUpdateActive: Boolean = false,
    val compulsoryRouterUpdateStage: String = "",
    val compulsoryRouterUpdateError: String? = null,
    val routerAcsStatus: RouterAcsStatus? = null,
    val routerAcsBusy: Boolean = false,
    val pendingEnrollInvite: ParsedEnrollInvite? = null,
    val showAcsEnrollSuccessDialog: Boolean = false,
    val tlsPinMismatch: TlsPinMismatchPrompt? = null,
    val tlsPinMismatchDismissedSha: String = "",
    val acsPromptDismissedForever: Boolean = false,
    val acsPromptDismissedSession: Boolean = false,
    val themeMode: String = "system", // "light", "dark", "system"
    val sessions: List<RfSessionInfo> = emptyList(),
    val recordingSessionId: Int? = null,
    val anatelStatus: AnatelStatus = AnatelStatus(),
    val anatelSites: List<AnatelSite> = emptyList(),
    val anatelClusters: List<AnatelCluster> = emptyList(),
    val anatelInViewCount: Int = 0,
    val anatelBusy: Boolean = false,
    val anatelEstimatedTowers: List<EstimatedTower> = emptyList(),
    val anatelLiveTa: BeamformingSnapshot? = null,
    val anatelAutoDiagTa: Boolean = true,
    val anatelAutoEstimate: Boolean = true,
    val anatelDiagMode: String = "off", // "off", "starting", "auto", "manual", "error"
    val anatelForcingTa: Boolean = false,
    val antennaLat: String = "",
    val antennaLon: String = "",
    val rrcState: String = "",
    val beamforming: BeamformingSnapshot = BeamformingSnapshot(),
    val beamformingLive: Boolean = true,
    val beamformingPanel: String = "auto",
    val beamformingEnablingDiag: Boolean = false,
    val smsOutput: String = "",
    val smsInbox: UnifiedSmsInbox? = null,
    val smsSendResult: SmsSendResult? = null,
    val ussdOutput: String = "",
    val simInfo: SimInfo? = null,
    val phoneStatus: PhoneStatus = PhoneStatus(),
    val phoneAccount: PhoneAccount? = null,
    val phoneJournal: PhoneJournal? = null,
    val phoneLicense: String? = null,
    val phoneBusy: Boolean = false,
    val telegramStatus: TelegramStatus = TelegramStatus(),
    val telegramBusy: Boolean = false,
    val atOutput: String = "",
    val shellOutput: String = "",
    val logsOutput: String = "",
    val tr181Output: String = "",
)

/**
 * Pure thin-client ViewModel communicating exclusively with `nx-router:8620` over HTTPS + WebSocket/SSE
 * (with TOFU SHA-256 certificate pinning). `api` and `ssh` are retained solely for the offline 1-tap
 * LAN wake, `.nxacs.json` importer, and Engineering shell tab.
 */
class MainViewModel(app: Application) : AndroidViewModel(app) {

    private val settingsStore = SettingsStore(app)
    private val localAnatelStore = LocalAnatelStore(app)
    private val nxRouter = NxRouterClient { _, sha256 ->
        settingsStore.savePinnedCertSha256(sha256)
        _state.update { it.copy(config = it.config.copy(pinnedCertSha256 = sha256), tlsFingerprint = sha256) }
    }
    private val remoteGateway = NxRouterRemoteGateway(nxRouter)
    private val api = TPLinkGdprClient()
    private val ssh = SshBridge(api)
    private val appUpdater = AppUpdater(app)

    private val _state = MutableStateFlow(AppUiState())
    val state: StateFlow<AppUiState> = _state.asStateFlow()

    private var pollJob: Job? = null
    private var wsSocket: WebSocket? = null
    private var wifi160PollJob: Job? = null
    private var netloadPollJob: Job? = null
    private var otaDownloadJob: Job? = null
    private var otaCheckJob: Job? = null
    private val netloadOpSeq = AtomicLong(0L)
    private var lastRecordedAtMs: Long = 0L
    private val exclusiveOpCount = AtomicInteger(0)
    private val busyCount = AtomicInteger(0)
    private val pollMutex = Mutex()
    private val speedtestRunId = AtomicLong(0L)
    private val speedtestCancelledRunId = AtomicLong(-1L)
    private val speedtestCancelFlag = AtomicBoolean(false)

    private val isExclusiveOp: Boolean get() = exclusiveOpCount.get() > 0

    private fun beginBusy() {
        busyCount.incrementAndGet()
        _state.update { it.copy(busy = true) }
    }

    private fun endBusy() {
        val rem = busyCount.decrementAndGet().let { if (it <= 0) { busyCount.set(0); 0 } else it }
        _state.update { it.copy(busy = rem > 0) }
    }

    private suspend fun <T> runCatchingNonCancel(block: suspend () -> T): Result<T> = try {
        Result.success(block())
    } catch (ce: CancellationException) {
        throw ce
    } catch (t: Throwable) {
        Result.failure(t)
    }

    init {
        val cfg = settingsStore.load()
        val gw = settingsStore.detectWifiGateway()
        val hasLocalNetwork = LocalNetworkPermission.isGranted(app)
        val savedHist = settingsStore.loadSpeedtestHistory()
        val savedServer = settingsStore.loadSelectedOoklaServer()
        val autoDl = settingsStore.loadAutoDownloadUpdates()
        applyConfigInternal(cfg)
        _state.update {
            it.copy(
                config = cfg,
                tlsFingerprint = cfg.pinnedCertSha256,
                detectedGateway = gw,
                localNetworkGranted = hasLocalNetwork,
                showSettingsDialog = false,
                speedtestHistory = savedHist,
                selectedOoklaServer = savedServer,
                selectedOoklaServerId = savedServer?.id,
                autoDownloadUpdates = autoDl,
                acsPromptDismissedForever = settingsStore.loadAcsPromptDismissed(),
                themeMode = settingsStore.loadThemeMode(),
            )
        }
        if (hasLocalNetwork) {
            startPolling()
        }
        AppUpdater.installEventListener = { success, message ->
            if (success) {
                viewModelScope.launch(Dispatchers.IO) { appUpdater.cleanupDownloadedApks() }
                _state.update { it.copy(updateStatus = UpdateStatus.Idle, snackbarMessage = message) }
            } else {
                _state.update { prev ->
                    val nextStatus = when (val st = prev.updateStatus) {
                        is UpdateStatus.ReadyToInstall -> UpdateStatus.Error(message = message, release = st.release)
                        else -> st
                    }
                    prev.copy(updateStatus = nextStatus, snackbarMessage = message)
                }
            }
        }
        checkForAppUpdates(manual = false)
    }

    private fun hasLocalNetworkAccess(): Boolean {
        val granted = LocalNetworkPermission.isGranted(getApplication())
        if (!granted && _state.value.localNetworkGranted) {
            pollJob?.cancel()
            stopTelemetryWebSocket()
            _state.update { it.copy(localNetworkGranted = false, connected = false) }
        }
        return granted
    }

    fun onLocalNetworkPermissionChanged(granted: Boolean) {
        val wasGranted = _state.value.localNetworkGranted
        val gw = settingsStore.detectWifiGateway()
        _state.update {
            it.copy(
                localNetworkGranted = granted,
                detectedGateway = gw ?: it.detectedGateway,
                connected = if (granted) it.connected else false,
                connectionError = if (granted && !wasGranted) null else it.connectionError,
            )
        }
        if (granted) {
            val cur = _state.value
            if ((!wasGranted || pollJob?.isActive != true) && !cur.pollingPaused) {
                startPolling()
                when (cur.destination) {
                    Destination.HARDWARE -> refreshHardware()
                    Destination.WIFI -> refreshWifi()
                    Destination.SPEEDTEST -> {
                        checkOoklaStatus()
                        startNetloadPolling()
                    }
                    Destination.COMMS -> {
                        if (cur.simInfo == null) loadSimInfo()
                        refreshPhone(silent = true)
                    }
                    Destination.PHONE -> refreshPhone(includeLog = true)
                    Destination.TELEGRAM -> refreshTelegram()
                    else -> Unit
                }
            }
        } else {
            pollJob?.cancel()
            stopTelemetryWebSocket()
        }
    }

    private fun applyConfigInternal(cfg: RouterConfig) {
        nxRouter.configure(
            host = cfg.host,
            port = cfg.routerPort,
            uiPin = cfg.uiPin,
            useHttps = cfg.useHttps,
            pinnedSha256 = cfg.pinnedCertSha256,
        )
        api.configure(cfg.host, cfg.password, cfg.username)
        ssh.configure(cfg.host, cfg.password, cfg.username, cfg.sshPort)
    }

    fun resetPinnedCertificate() {
        val next = _state.value.config.copy(pinnedCertSha256 = "")
        settingsStore.save(next)
        applyConfigInternal(next)
        _state.update {
            it.copy(
                config = next,
                tlsFingerprint = "",
                tlsPinMismatch = null,
                tlsPinMismatchDismissedSha = "",
                connectionError = null,
                snackbarMessage = "Certificado TLS fixado removido. Reconectando ao roteador...",
            )
        }
        if (hasLocalNetworkAccess()) startPolling()
    }

    fun setThemeMode(mode: String) {
        val clean = if (mode in setOf("light", "dark", "system")) mode else "system"
        settingsStore.saveThemeMode(clean)
        _state.update { it.copy(themeMode = clean) }
    }

    fun toggleLightDarkTheme(currentlyDark: Boolean) {
        setThemeMode(if (currentlyDark) "light" else "dark")
    }

    fun dismissTlsPinMismatch() {
        _state.update {
            it.copy(
                tlsPinMismatchDismissedSha = it.tlsPinMismatch?.actualSha256 ?: it.tlsPinMismatchDismissedSha,
                tlsPinMismatch = null,
            )
        }
    }

    private fun reportCertPinMismatch(err: CertPinMismatchException) {
        _state.update { cur ->
            val show = err.actualSha256.isNotBlank() && err.actualSha256 != cur.tlsPinMismatchDismissedSha
            cur.copy(
                connected = false,
                wsConnected = false,
                nxRouterOffline = false,
                connectionError = err.message,
                tlsPinMismatch = if (show) TlsPinMismatchPrompt(err.expectedSha256, err.actualSha256) else cur.tlsPinMismatch,
            )
        }
    }

    private fun clearPinnedCertificateSilently() {
        val next = _state.value.config.copy(pinnedCertSha256 = "")
        settingsStore.save(next)
        nxRouter.configure(
            host = next.host,
            port = next.routerPort,
            uiPin = next.uiPin,
            useHttps = next.useHttps,
            pinnedSha256 = "",
        )
        _state.update {
            it.copy(
                config = next,
                tlsFingerprint = "",
                tlsPinMismatch = null,
                tlsPinMismatchDismissedSha = "",
            )
        }
    }

    fun wakeNxRouterViaLan() {
        if (!hasLocalNetworkAccess()) {
            _state.update { it.copy(snackbarMessage = "Permissão de rede local necessária") }
            return
        }
        viewModelScope.launch {
            beginBusy()
            _state.update { it.copy(bootstrapStatus = "Acordando nx-router via LAN...") }
            try {
                val ok = runCatchingNonCancel {
                    withContext(Dispatchers.IO) {
                        OfflineBootstrapHelper.wakeNxRouterViaLan(
                            api = api,
                            ssh = ssh,
                            nxRouter = nxRouter,
                            onStatus = { msg -> _state.update { it.copy(bootstrapStatus = msg) } },
                            onFreshInstall = { clearPinnedCertificateSilently() },
                        )
                    }
                }
                ok.onSuccess { alive ->
                    if (alive) {
                        _state.update {
                            it.copy(
                                nxRouterOffline = false,
                                bootstrapStatus = "",
                                snackbarMessage = "nx-router iniciado com sucesso na LAN!",
                            )
                        }
                        startPolling()
                    } else {
                        _state.update {
                            it.copy(
                                bootstrapStatus = "",
                                snackbarMessage = "nx-router não respondeu na porta ${_state.value.config.routerPort} após start.",
                            )
                        }
                    }
                }.onFailure { err ->
                    _state.update {
                        it.copy(
                            bootstrapStatus = "",
                            snackbarMessage = "Falha ao acordar via LAN: ${err.message}",
                        )
                    }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun refreshRouterUpdateStatus() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            runCatchingNonCancel {
                withContext(Dispatchers.IO) { remoteGateway.getRouterUpdateStatus() }
            }.onSuccess { st ->
                _state.update { it.copy(routerUpdateStatus = st) }
            }
        }
    }

    fun checkRouterUpdate() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(routerUpdateBusy = true) }
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.checkRouterUpdate() }
                }
                res.onSuccess { st ->
                    val msg = when {
                        st.error.isNotBlank() -> st.error
                        st.updateAvailable -> "Nova versão v${st.latestVersion} disponível para o roteador"
                        else -> "O painel no roteador está atualizado (v${st.currentVersion})"
                    }
                    _state.update { it.copy(routerUpdateStatus = st, snackbarMessage = msg) }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Falha ao verificar atualização do roteador: ${err.message}") }
                }
            } finally {
                _state.update { it.copy(routerUpdateBusy = false) }
            }
        }
    }

    fun setRouterAutoUpdate(enabled: Boolean) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(routerUpdateBusy = true) }
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.setRouterAutoUpdate(enabled) }
                }
                res.onSuccess { st ->
                    _state.update {
                        it.copy(
                            routerUpdateStatus = st,
                            snackbarMessage = if (st.autoUpdate) {
                                "Atualização automática do roteador ativada"
                            } else {
                                "Atualização automática do roteador desativada"
                            },
                        )
                    }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao alterar atualização automática: ${err.message}") }
                }
            } finally {
                _state.update { it.copy(routerUpdateBusy = false) }
            }
        }
    }

    fun applyRouterUpdate() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(routerUpdateBusy = true) }
            try {
                val targetVersion = _state.value.routerUpdateStatus?.latestVersion.orEmpty()
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.applyRouterUpdate() }
                }
                res.onSuccess { st ->
                    _state.update {
                        it.copy(
                            routerUpdateStatus = st,
                            snackbarMessage = "Atualização do painel iniciada no roteador; reconectando em instantes.",
                        )
                    }
                    viewModelScope.launch {
                        syncPhoneAfterManualRouterUpdate(targetVersion)
                    }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Falha ao atualizar o roteador: ${err.message}") }
                }
            } finally {
                _state.update { it.copy(routerUpdateBusy = false) }
            }
        }
    }

    private suspend fun syncPhoneAfterManualRouterUpdate(targetVersion: String) {
        val targetCode = AppUpdater.parseVersionCode(targetVersion)
        val deadlineMs = System.currentTimeMillis() + 120_000L
        var sawRestart = false
        while (System.currentTimeMillis() < deadlineMs) {
            delay(3_000L)
            val st = runCatchingNonCancel {
                withContext(Dispatchers.IO) { remoteGateway.getRouterUpdateStatus() }
            }.getOrNull()
            if (st == null) {
                sawRestart = true
                continue
            }
            _state.update { it.copy(routerUpdateStatus = st) }
            val liveCode = AppUpdater.parseVersionCode(st.currentVersion)
            val reached = (targetCode > 0 && liveCode >= targetCode) || (sawRestart && !st.applying)
            if (reached) {
                val phoneRes = ensurePhoneServerUpdatedIfInstalled { msg ->
                    _state.update { it.copy(snackbarMessage = msg) }
                }
                phoneRes.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = err.message ?: "Falha ao atualizar servidor de Telefone") }
                }
                return
            }
            if (st.error.isNotBlank() && !st.applying) return
        }
    }

    fun rollbackRouterUpdate() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(routerUpdateBusy = true) }
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.rollbackRouterUpdate() }
                }
                res.onSuccess { st ->
                    _state.update {
                        it.copy(
                            routerUpdateStatus = st,
                            snackbarMessage = "Reversão iniciada no roteador; reconectando em instantes.",
                        )
                    }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Falha ao reverter versão: ${err.message}") }
                }
            } finally {
                _state.update { it.copy(routerUpdateBusy = false) }
            }
        }
    }

    fun refreshRouterAcsStatus() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            runCatchingNonCancel {
                withContext(Dispatchers.IO) { remoteGateway.getRouterAcsStatus() }
            }.onSuccess { st ->
                _state.update { it.copy(routerAcsStatus = st) }
            }
        }
    }

    fun handleDeepLinkUri(rawUri: String?) {
        val parsed = EnrollDeepLink.parseUri(rawUri) ?: return
        val host = parsed.routerHost
        if (!host.isNullOrBlank() && host != _state.value.config.host) {
            val updated = _state.value.config.copy(host = host)
            settingsStore.save(updated)
            applyConfigInternal(updated)
            _state.update { it.copy(config = updated) }
            if (hasLocalNetworkAccess()) startPolling()
        }
        _state.update { it.copy(pendingEnrollInvite = parsed) }
    }

    fun dismissPendingEnrollInvite() {
        _state.update { it.copy(pendingEnrollInvite = null) }
    }

    fun dismissAcsPrompt(forever: Boolean) {
        if (forever) {
            settingsStore.saveAcsPromptDismissed(true)
        }
        _state.update {
            it.copy(
                acsPromptDismissedSession = true,
                acsPromptDismissedForever = it.acsPromptDismissedForever || forever,
            )
        }
    }

    fun dismissAcsEnrollSuccessDialog() {
        _state.update { it.copy(showAcsEnrollSuccessDialog = false) }
    }

    fun setRouterAcsAutoReapply(enabled: Boolean) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(routerAcsBusy = true) }
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.setRouterAcsAutoReapply(enabled) }
                }
                res.onSuccess { st ->
                    _state.update {
                        it.copy(
                            routerAcsStatus = st,
                            snackbarMessage = if (st.autoReapplyOnBoot) {
                                "Reaplicação automática no boot ativada."
                            } else {
                                "Reaplicação automática no boot desativada."
                            },
                        )
                    }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao atualizar opção: ${err.message}") }
                }
            } finally {
                _state.update { it.copy(routerAcsBusy = false) }
            }
        }
    }

    fun enrollRouterWithInvite(ticket: String, name: String, adminPass: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(routerAcsBusy = true) }
            try {
                val pass = adminPass.ifBlank { _state.value.config.password }
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.enrollRouterWithInvite(ticket.trim(), name.trim(), pass) }
                }
                res.onSuccess { st ->
                    _state.update {
                        it.copy(
                            routerAcsStatus = st,
                            pendingEnrollInvite = null,
                            showAcsEnrollSuccessDialog = true,
                            snackbarMessage = "Boot automático ativado no NX620v!",
                        )
                    }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Falha ao ativar convite: ${err.message}") }
                }
            } finally {
                _state.update { it.copy(routerAcsBusy = false) }
            }
        }
    }

    fun revokeRouterAcs() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(routerAcsBusy = true) }
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.revokeRouterAcs() }
                }
                res.onSuccess { st ->
                    _state.update {
                        it.copy(
                            routerAcsStatus = st,
                            snackbarMessage = "NX620v desvinculado e credenciais removidas.",
                        )
                    }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Falha ao desvincular: ${err.message}") }
                }
            } finally {
                _state.update { it.copy(routerAcsBusy = false) }
            }
        }
    }

    fun importNxAcsBundle(rawJson: String) {
        if (!hasLocalNetworkAccess()) {
            _state.update { it.copy(snackbarMessage = "Permissão de rede local necessária") }
            return
        }
        viewModelScope.launch {
            beginBusy()
            _state.update { it.copy(bootstrapStatus = "Validando .nxacs.json...") }
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) {
                        val bundle = OfflineBootstrapHelper.parseNxAcsBundle(rawJson)
                        OfflineBootstrapHelper.provisionNxAcsBundle(api, bundle) { msg ->
                            _state.update { it.copy(bootstrapStatus = msg) }
                        }
                    }
                }
                res.onSuccess { msg ->
                    _state.update { it.copy(bootstrapStatus = "", snackbarMessage = msg) }
                }.onFailure { err ->
                    _state.update { it.copy(bootstrapStatus = "", snackbarMessage = "Erro ao importar .nxacs.json: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun selectDestination(dest: Destination) {
        _state.update { it.copy(destination = dest) }
        sendWsClientState(dest)
        if (dest != Destination.SPEEDTEST) stopNetloadPolling()
        if (!hasLocalNetworkAccess()) return
        when (dest) {
            Destination.RADIO -> {
                loadRfPerfProfile()
                refreshConfigProfiles()
            }
            Destination.ANATEL -> refreshAnatelAll()
            Destination.ANTENNA -> refreshAntennaPage()
            Destination.HARDWARE -> refreshHardware()
            Destination.WIREGUARD -> refreshWireguard()
            Destination.DDNS -> refreshDdns()
            Destination.WIFI -> refreshWifi()
            Destination.ESIM -> if (_state.value.esim == null) loadEsim()
            Destination.SPEEDTEST -> {
                checkOoklaStatus()
                startNetloadPolling()
            }
            Destination.COMMS -> {
                if (_state.value.simInfo == null) loadSimInfo()
                refreshPhone(silent = true)
            }
            Destination.PHONE -> refreshPhone(includeLog = true)
            Destination.TELEGRAM -> refreshTelegram()
            Destination.APP -> {
                refreshRouterUpdateStatus()
                refreshRouterAcsStatus()
            }
            else -> Unit
        }
    }

    fun openSettings(open: Boolean) {
        _state.update {
            it.copy(
                showSettingsDialog = open,
                detectedGateway = if (open) settingsStore.detectWifiGateway() else it.detectedGateway,
            )
        }
    }

    fun clearSnackbar() {
        _state.update { it.copy(snackbarMessage = null) }
    }

    fun saveConfigAndConnect(cfg: RouterConfig) {
        val prev = _state.value.config
        val cleanCfg = cfg.copy(
            host = TPLinkGdprClient.sanitizeHost(cfg.host).ifEmpty { settingsStore.detectWifiGateway() ?: "192.168.1.1" },
            username = cfg.username.trim().ifEmpty { "admin" },
            sshPort = cfg.sshPort.coerceIn(1, 65535),
            useEmbeddedDaemon = true,
        )
        settingsStore.save(cleanCfg)
        pollJob?.cancel()
        wifi160PollJob?.cancel()
        netloadPollJob?.cancel()
        val endpointChanged = prev.host != cleanCfg.host ||
            prev.routerPort != cleanCfg.routerPort ||
            prev.useHttps != cleanCfg.useHttps
        stopTelemetryWebSocket()
        val hasLocalNetwork = LocalNetworkPermission.isGranted(getApplication())
        if (endpointChanged) {
            lastRecordedAtMs = 0L
            netloadOpSeq.incrementAndGet()
        }
        _state.update {
            val base = if (endpointChanged) {
                it.copy(
                    connected = false,
                    telemetry = TelemetrySnapshot(),
                    signalHistory = emptyList(),
                    modRankHistory = emptyList(),
                    rankDistribution = RankDistribution(),
                    dlModDistribution = ModDistribution(),
                    ulModDistribution = ModDistribution(),
                    hardware = HardwareOverview(),
                    lanClients = emptyList(),
                    diagOutput = "",
                    wifi = WifiFullState(),
                    txpDrop5gDbm = null,
                    txpDrop2gDbm = null,
                    rfPerf = null,
                    rfPerfPendingRenegotiation = false,
                    rebootPrompt = RebootPromptState(),
                    siteSurveyOutput = "",
                    esim = null,
                    ooklaStatus = OoklaStatus(),
                    ooklaServers = emptyList(),
                    selectedOoklaServerId = null,
                    speedtest = SpeedtestLiveState(),
                    netload = NetloadState(),
                    netloadBusy = false,
                    bandScanResults = emptyList(),
                    bandScanProgress = "",
                    starlink = StarlinkStatus(),
                    simInfo = null,
                    smsOutput = "",
                    ussdOutput = "",
                    atOutput = "",
                    shellOutput = "",
                    logsOutput = "",
                    tr181Output = "",
                )
            } else it
            base.copy(
                config = cleanCfg,
                localNetworkGranted = hasLocalNetwork,
                showSettingsDialog = false,
                connectionError = null,
                tlsPinMismatch = if (endpointChanged) null else base.tlsPinMismatch,
                tlsPinMismatchDismissedSha = if (endpointChanged) "" else base.tlsPinMismatchDismissedSha,
                pollingPaused = false,
            )
        }
        beginBusy()
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) { applyConfigInternal(cleanCfg) }
            } finally {
                endBusy()
            }
            if (hasLocalNetwork) {
                startPolling()
            } else {
                _state.update {
                    it.copy(
                        connected = false,
                        snackbarMessage = "Local network permission required to connect to the router",
                    )
                }
            }
        }
    }

    fun resetRfStats() {
        lastRecordedAtMs = 0L
        _state.update {
            it.copy(
                signalHistory = emptyList(),
                modRankHistory = emptyList(),
                rankDistribution = RankDistribution(),
                dlModDistribution = ModDistribution(),
                ulModDistribution = ModDistribution(),
            )
        }
    }

    fun togglePolling() {
        val nextPaused = !_state.value.pollingPaused
        _state.update { it.copy(pollingPaused = nextPaused) }
        if (nextPaused) {
            pollJob?.cancel()
            stopTelemetryWebSocket()
        } else if (hasLocalNetworkAccess()) {
            startPolling()
        }
    }

    private fun stopTelemetryWebSocket() {
        runCatching { wsSocket?.close(1000, "client stop") }
        wsSocket = null
        _state.update { it.copy(wsConnected = false) }
    }

    private fun destinationToWsTab(dest: Destination): String = when (dest) {
        Destination.OVERVIEW -> "live"
        Destination.RADIO -> "radio"
        Destination.ANATEL -> "anatel"
        Destination.ANTENNA -> "mimo"
        Destination.HARDWARE -> "hardware"
        Destination.WIREGUARD -> "wireguard"
        Destination.DDNS -> "ddns"
        Destination.WIFI -> "wifi"
        Destination.SPEEDTEST -> "speedtest"
        Destination.STARLINK -> "starlink"
        Destination.PHONE -> "vowifi"
        Destination.TELEGRAM -> "telegram"
        Destination.ENGINEERING -> "eng"
        Destination.ESIM, Destination.COMMS, Destination.APP -> "live"
    }

    private fun sendWsClientState(dest: Destination = _state.value.destination, visible: Boolean = true) {
        val tab = destinationToWsTab(dest)
        runCatching {
            wsSocket?.send("""{"type":"client_state","tab":"$tab","visible":$visible}""")
        }
    }

    private fun startTelemetryWebSocket() {
        stopTelemetryWebSocket()
        if (!hasLocalNetworkAccess() || _state.value.pollingPaused) return
        wsSocket = nxRouter.openTelemetryWebSocket(
            onOpen = {
                _state.update {
                    it.copy(
                        wsConnected = true,
                        connected = true,
                        nxRouterOffline = false,
                        connectionError = null,
                    )
                }
                sendWsClientState()
            },
            onTelemetry = { obj ->
                val snap = runCatching { NxRouterJsonMapper.parseTelemetry(obj) }.getOrNull() ?: return@openTelemetryWebSocket
                applyTelemetrySnapshot(snap)
            },
            onStateSync = { scope ->
                viewModelScope.launch { handleStateSync(scope) }
            },
            onFailure = { err ->
                if (err is CertPinMismatchException) {
                    reportCertPinMismatch(err)
                } else {
                    _state.update { it.copy(wsConnected = false) }
                }
            },
        )
    }

    private fun handleStateSync(scope: String) {
        if (!hasLocalNetworkAccess() || isExclusiveOp) return
        val dest = _state.value.destination
        when (scope) {
            "wifi", "wifi_160" -> if (dest == Destination.WIFI) refreshWifi()
            "fan", "hardware", "privacy", "settings" -> if (dest == Destination.HARDWARE) refreshHardware()
            "radio", "rf_perf" -> if (dest == Destination.RADIO) loadRfPerfProfile()
            "reboot" -> viewModelScope.launch(Dispatchers.IO) {
                runCatching { remoteGateway.getRebootPrompt() }.onSuccess { rp ->
                    _state.update { it.copy(rebootPrompt = rp) }
                }
            }
            "starlink" -> viewModelScope.launch(Dispatchers.IO) {
                runCatching { remoteGateway.getStarlinkStatus() }.onSuccess { sl ->
                    _state.update { it.copy(starlink = sl) }
                }
            }
            "esim" -> if (dest == Destination.ESIM) loadEsim()
            "vowifi" -> if (dest == Destination.PHONE || dest == Destination.COMMS) refreshPhone(includeLog = dest == Destination.PHONE, silent = true)
            "telegram" -> if (dest == Destination.TELEGRAM) refreshTelegram(silent = true)
            "updater" -> refreshRouterUpdateStatus()
            "acs" -> refreshRouterAcsStatus()
            else -> {
                if (scope.contains("wireguard") && dest == Destination.WIREGUARD) refreshWireguard()
                if (scope.contains("vowifi") && (dest == Destination.PHONE || dest == Destination.COMMS)) {
                    refreshPhone(includeLog = dest == Destination.PHONE, silent = true)
                }
                if (scope.contains("telegram") && dest == Destination.TELEGRAM) refreshTelegram(silent = true)
            }
        }
    }

    private fun applyTelemetrySnapshot(snap: TelemetrySnapshot) {
        val rsrpVal = if (snap.ca.isEndc && snap.ca.rfRsrp != null) snap.ca.rfRsrp else snap.serving?.rsrp
        val sinrVal = if (snap.ca.isEndc && snap.ca.rfSinr != null) snap.ca.rfSinr else snap.serving?.sinr
        val sample = SignalSample(
            timestampMs = snap.timestampMs,
            rsrp = rsrpVal,
            sinr = sinrVal,
            dlMbps = snap.system.dlMbps,
            ulMbps = snap.system.ulMbps,
            socTemp = snap.thermals["soc_max"] ?: snap.thermals.values.maxOrNull(),
            pa5Temp = snap.thermals["nrpa_ntc"],
            pa4Temp = snap.thermals["ltepa_ntc"],
            wifi5Temp = snap.wifi5.tempC,
            w2Util = snap.wifi24.utilPct,
            w5Util = snap.wifi5.utilPct,
        )
        val isFreshAt = snap.atUpdatedAtMs > 0L && snap.atUpdatedAtMs != lastRecordedAtMs
        val modRankSample = if (isFreshAt) {
            lastRecordedAtMs = snap.atUpdatedAtMs
            RfModRankSample(
                timestampMs = snap.atUpdatedAtMs,
                ri = snap.ca.ri,
                dlMod = snap.ca.dlMod,
                ulMod = snap.ca.ulMod,
                dlMcs = snap.ca.dlMcs,
                ulMcs = snap.ca.ulMcs,
            )
        } else null
        val cutoffMs = snap.timestampMs - 60_000L
        _state.update { prev ->
            val updatedHistory = (prev.signalHistory + sample).takeLast(45)
            val updatedModRank = (if (modRankSample != null) prev.modRankHistory + modRankSample else prev.modRankHistory)
                .filter { it.timestampMs >= cutoffMs }
                .takeLast(60)
            prev.copy(
                connected = true,
                nxRouterOffline = false,
                connectionError = null,
                telemetry = snap,
                recordingSessionId = snap.recordingSessionId,
                signalHistory = updatedHistory,
                modRankHistory = updatedModRank,
                rankDistribution = UiCatalogs.computeRankDistribution(updatedModRank),
                dlModDistribution = UiCatalogs.computeModDistribution(updatedModRank.map { it.dlMod }),
                ulModDistribution = UiCatalogs.computeModDistribution(updatedModRank.map { it.ulMod }),
            )
        }
        if (_state.value.tlsFingerprint.isBlank() && nxRouter.lastSeenCertSha256.isNotBlank()) {
            _state.update { it.copy(tlsFingerprint = nxRouter.lastSeenCertSha256) }
        }
    }

    private fun startPolling() {
        pollJob?.cancel()
        if (!hasLocalNetworkAccess()) return
        startTelemetryWebSocket()
        if (_state.value.routerAcsStatus == null) {
            refreshRouterAcsStatus()
        }
        refreshRouterUpdateStatus()
        refreshSessions()
        pollJob = viewModelScope.launch {
            while (isActive) {
                val cur = _state.value
                if (!cur.pollingPaused && !isExclusiveOp) {
                    if (!hasLocalNetworkAccess()) break
                    if (!cur.wsConnected) {
                        pollOnceThinClient()
                        if (_state.value.connected && !_state.value.wsConnected) {
                            startTelemetryWebSocket()
                        }
                    } else {
                        runCatchingNonCancel {
                            withContext(Dispatchers.IO) { remoteGateway.getRebootPrompt() }
                        }.onSuccess { rp -> _state.update { it.copy(rebootPrompt = rp) } }
                    }
                }
                val intervalMs = (_state.value.config.pollIntervalSec.coerceIn(2, 30)) * 1000L
                delay(intervalMs)
            }
        }
    }

    private suspend fun pollOnceThinClient(fresh: Boolean = false) {
        if (!hasLocalNetworkAccess() || isExclusiveOp) return
        pollMutex.withLock {
            if (!hasLocalNetworkAccess() || isExclusiveOp) return
            val res = runCatchingNonCancel {
                withContext(Dispatchers.IO) {
                    val snap = remoteGateway.getTelemetry(fresh = fresh)
                    val rp = runCatching { remoteGateway.getRebootPrompt() }.getOrDefault(RebootPromptState())
                    val sl = runCatching { remoteGateway.getStarlinkStatus() }.getOrNull()
                    Triple(snap, rp, sl)
                }
            }
            res.onSuccess { (snap, rp, sl) ->
                applyTelemetrySnapshot(snap)
                _state.update { prev ->
                    prev.copy(
                        rebootPrompt = rp,
                        starlink = sl ?: prev.starlink,
                    )
                }
            }.onFailure { err ->
                if (err is CertPinMismatchException) {
                    reportCertPinMismatch(err)
                } else {
                    _state.update {
                        it.copy(
                            connected = false,
                            wsConnected = false,
                            nxRouterOffline = true,
                            connectionError = err.message ?: "nx-router offline em ${it.config.host}:${it.config.routerPort}",
                        )
                    }
                }
            }
        }
    }

    fun refreshTelemetryNow(includeExtraRf: Boolean = false) {
        if (isExclusiveOp || !hasLocalNetworkAccess()) return
        viewModelScope.launch { pollOnceThinClient(fresh = includeExtraRf) }
    }

    fun refreshAntennaPage() {
        if (isExclusiveOp || !hasLocalNetworkAccess()) return
        sendWsClientState(Destination.ANTENNA)
        viewModelScope.launch {
            beginBusy()
            try {
                pollOnceThinClient(fresh = true)
                refreshHardwareSuspend()
                val rrc = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.getPdnRrcState() }
                }.getOrDefault("")
                if (rrc.isNotBlank()) {
                    _state.update { it.copy(rrcState = rrc) }
                }
            } finally {
                endBusy()
            }
        }
    }

    suspend fun pollBeamformingOnce() {
        if (isExclusiveOp || !hasLocalNetworkAccess()) return
        val live = _state.value.beamformingLive
        val panel = _state.value.beamformingPanel
        runCatchingNonCancel {
            withContext(Dispatchers.IO) { remoteGateway.getBeamforming(active = live, panel = panel) }
        }.onSuccess { snap ->
            _state.update { it.copy(beamforming = snap) }
        }
    }

    fun toggleBeamformingLive() {
        val next = !_state.value.beamformingLive
        _state.update { it.copy(beamformingLive = next) }
        viewModelScope.launch {
            if (!next) {
                runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.stopBeamforming() }
                }.onSuccess { snap -> _state.update { it.copy(beamforming = snap) } }
            } else {
                pollBeamformingOnce()
            }
        }
    }

    fun setBeamformingPanel(panel: String) {
        _state.update { it.copy(beamformingPanel = panel) }
        viewModelScope.launch { pollBeamformingOnce() }
    }

    fun stopBeamformingCapture() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            runCatchingNonCancel {
                withContext(Dispatchers.IO) { remoteGateway.stopBeamforming() }
            }
        }
    }

    fun enableBeamformingDiagStream() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(beamformingEnablingDiag = true) }
            try {
                runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.enableBeamformingDiagStream() }
                }
                _state.update { it.copy(beamformingLive = true) }
                pollBeamformingOnce()
            } finally {
                _state.update { it.copy(beamformingEnablingDiag = false) }
            }
        }
    }

    private fun runAction(
        label: String,
        refreshAfter: Boolean = true,
        afterAction: (suspend () -> Unit)? = null,
        block: () -> String,
    ) {
        if (!hasLocalNetworkAccess()) {
            _state.update { it.copy(snackbarMessage = "Local network permission required") }
            return
        }
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel { withContext(Dispatchers.IO) { block() } }
                res.onSuccess { msg ->
                    _state.update { it.copy(snackbarMessage = msg.ifBlank { "$label done" }) }
                    if (refreshAfter) pollOnceThinClient()
                    afterAction?.invoke()
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "$label failed: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun openBootProfileDialog() {
        _state.update { it.copy(bootProfileDialogOpen = true) }
        if (hasLocalNetworkAccess()) {
            viewModelScope.launch {
                runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.getRebootPrompt() } }
                    .onSuccess { rp -> _state.update { it.copy(rebootPrompt = rp) } }
            }
        }
    }

    fun closeBootProfileDialog() {
        _state.update { it.copy(bootProfileDialogOpen = false) }
    }

    fun setBootReapplyMode(mode: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(bootProfileBusy = true) }
            try {
                val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.setBootReapplyMode(mode) } }
                res.onSuccess { rp ->
                    val lbl = when (rp.mode) {
                        "auto" -> "Automático"
                        "prompt" -> "Perguntar"
                        else -> "Desligado"
                    }
                    _state.update { it.copy(rebootPrompt = rp, snackbarMessage = "Modo pós-boot: $lbl") }
                    refreshRouterAcsStatus()
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao alterar modo pós-boot: ${err.message}") }
                }
            } finally {
                _state.update { it.copy(bootProfileBusy = false) }
            }
        }
    }

    fun removeBootProfileItem(key: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(bootProfileBusy = true) }
            try {
                val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.removeBootProfileItem(key) } }
                res.onSuccess { rp ->
                    _state.update { it.copy(rebootPrompt = rp, snackbarMessage = "Item removido da lista pós-boot") }
                    pollOnceThinClient()
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao remover item: ${err.message}") }
                }
            } finally {
                _state.update { it.copy(bootProfileBusy = false) }
            }
        }
    }

    fun applyAllBootProfile() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(bootProfileBusy = true) }
            try {
                val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.applyRebootPrompt(null) } }
                res.onSuccess { msg ->
                    val rp = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.getRebootPrompt() } }.getOrNull()
                    _state.update {
                        it.copy(
                            rebootPrompt = rp ?: it.rebootPrompt,
                            snackbarMessage = msg,
                        )
                    }
                    pollOnceThinClient()
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao reaplicar: ${err.message}") }
                }
            } finally {
                _state.update { it.copy(bootProfileBusy = false) }
            }
        }
    }

    fun dismissRebootPrompt() {
        viewModelScope.launch {
            runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.dismissRebootPrompt() } }
            _state.update {
                it.copy(
                    rebootPrompt = it.rebootPrompt.copy(pending = false),
                    snackbarMessage = "Reaplicação pós-reboot ignorada",
                )
            }
        }
    }

    fun applyRebootPrompt(selectedKeys: Set<String>) {
        if (!hasLocalNetworkAccess()) return
        _state.update { it.copy(rebootPrompt = it.rebootPrompt.copy(pending = false)) }
        if (selectedKeys.isEmpty()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.applyRebootPrompt(selectedKeys) } }
                res.onSuccess { msg ->
                    _state.update { it.copy(snackbarMessage = msg) }
                    pollOnceThinClient()
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao reaplicar: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    // --- Radio actions ---

    fun loadRfPerfProfile() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.readRfPerfProfile() } }
                res.onSuccess { p -> _state.update { it.copy(rfPerf = p) } }
                    .onFailure { err -> _state.update { it.copy(snackbarMessage = "Falha ao ler perfil RF 5G: ${err.message}") } }
            } finally {
                endBusy()
            }
        }
    }

    fun applyRfPerfProfile(blocks: Map<String, Boolean>) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.applyRfPerfProfile(blocks, renegotiate = true) }
                }
                res.onSuccess { p ->
                    val lbl = when (p.state) {
                        "max" -> "Máximo (${p.activeBlocks}/${p.totalBlocks})"
                        "default" -> "Padrão de fábrica"
                        else -> "Parcial (${p.activeBlocks}/${p.totalBlocks})"
                    }
                    _state.update {
                        it.copy(
                            rfPerf = p,
                            rfPerfPendingRenegotiation = false,
                            snackbarMessage = "Capacidades 5G/4G → $lbl",
                        )
                    }
                    pollOnceThinClient()
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro RF 5G/4G: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun applyRfPerfMax() = applyRfPerfProfile(UiCatalogs.RF_PERF_BLOCK_KEYS.associateWith { true })
    fun restoreRfPerfDefault() = applyRfPerfProfile(UiCatalogs.RF_PERF_BLOCK_KEYS.associateWith { false })

    fun setRat(mode: String) = runAction("RAT $mode") { remoteGateway.setRat(mode) }
    fun set5gOpt(opt: String) = runAction("5G Option") { remoteGateway.set5gOpt(opt) }
    fun set5gSaEnabled(enabled: Boolean) = runAction("5G SA") { remoteGateway.set5gSaEnabled(enabled) }

    fun scanLteBands(bands: List<Int>) {
        if (!hasLocalNetworkAccess() || isExclusiveOp) {
            if (!hasLocalNetworkAccess()) _state.update { it.copy(snackbarMessage = "Local network permission required") }
            return
        }
        viewModelScope.launch {
            exclusiveOpCount.incrementAndGet()
            beginBusy()
            _state.update { it.copy(bandScanProgress = "Starting scan (${bands.size} bands)...", bandScanResults = emptyList()) }
            try {
                val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.scanLteBands(bands) } }
                res.onSuccess { list ->
                    _state.update {
                        it.copy(
                            bandScanResults = list,
                            bandScanProgress = "Scan complete (${list.size} bands)",
                            snackbarMessage = "Scanned ${list.size} LTE bands",
                        )
                    }
                }.onFailure { err ->
                    _state.update {
                        it.copy(
                            bandScanProgress = "Error: ${err.message}",
                            snackbarMessage = "Band scan failed: ${err.message}",
                        )
                    }
                }
            } finally {
                exclusiveOpCount.decrementAndGet()
                endBusy()
            }
            pollOnceThinClient()
        }
    }

    fun applyBandLock(lte: List<Int>, nr: List<Int>) = runAction("Band Lock") { remoteGateway.lockBands(lte, nr) }
    fun lockEarfcn(earfcn: Int, pci: Int?) = runAction("EARFCN Lock") { remoteGateway.lockEarfcn(earfcn, pci) }
    fun set4gCellLock(enable: Boolean, earfcn: Int?, pci: Int?) = runAction("4G Cell Lock") { remoteGateway.set4gCellLock(enable, earfcn, pci) }
    fun set5gCellLock(enable: Boolean, arfcn: Int?, pci: Int?, scs: Int, band: Int?) = runAction("5G Cell Lock") {
        remoteGateway.set5gCellLock(enable, arfcn, pci, scs, band)
    }
    fun setMimo(tech: String, mode: String) = runAction(
        "MIMO $tech $mode",
        refreshAfter = false,
        afterAction = { pollOnceThinClient(fresh = true) },
    ) { remoteGateway.setMimo(tech, mode) }

    fun setAntennaExternal(external: Boolean) = runAction(
        "Antenna",
        refreshAfter = false,
        afterAction = { refreshHardwareSuspend() },
    ) { remoteGateway.setAntennaExternal(external) }
    fun setApnIa(apn: String, pdpType: Int) = runAction("APN IA") { remoteGateway.setApnIa(apn, pdpType) }
    fun unlockAllRadio() = runAction("Unlock All") { remoteGateway.unlockAll() }

    // --- Hardware actions ---

    private suspend fun refreshHardwareSuspend() {
        val res = withContext(Dispatchers.IO) { runCatching { remoteGateway.getHardwareOverviewWithClients() } }
        res.onSuccess { (hw, clients) ->
            _state.update { prev ->
                val f = hw.fan
                val syncedCfg = prev.config.copy(
                    fanMode = f.mode.ifBlank { prev.config.fanMode },
                    fanManualGear = f.targetGear.coerceIn(0, 3),
                    fanT1 = f.tempLow ?: prev.config.fanT1,
                    fanT2 = f.tempMid ?: prev.config.fanT2,
                    fanT3 = f.tempTurbo ?: prev.config.fanT3,
                    fanHysteresis = f.hysteresis ?: prev.config.fanHysteresis,
                )
                prev.copy(
                    busy = false,
                    hardware = hw,
                    lanClients = clients.ifEmpty { prev.lanClients },
                    config = syncedCfg,
                    connected = true,
                )
            }
        }.onFailure { err -> _state.update { it.copy(busy = false, snackbarMessage = "Hardware load failed: ${err.message}") } }
    }

    fun refreshHardware() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            refreshHardwareSuspend()
        }
    }

    fun setFanMode(mode: String, manualGear: Int = _state.value.config.fanManualGear) {
        val nextCfg = _state.value.config.copy(fanMode = mode, fanManualGear = manualGear.coerceIn(0, 3))
        settingsStore.save(nextCfg)
        _state.update { it.copy(config = nextCfg) }
        runAction("Fan $mode", refreshAfter = false, afterAction = { refreshHardwareSuspend() }) {
            remoteGateway.setFanConfig(mode, nextCfg.fanManualGear, nextCfg.fanT1, nextCfg.fanT2, nextCfg.fanT3, nextCfg.fanHysteresis)
        }
    }

    fun updateFanCurve(t1: Double, t2: Double, t3: Double, hyst: Double) {
        val c1 = t1.coerceIn(30.0, 90.0)
        val c2 = maxOf(t2, c1 + 1.0).coerceAtMost(91.0)
        val c3 = maxOf(t3, c2 + 1.0).coerceAtMost(92.0)
        val ch = hyst.coerceIn(1.0, 15.0)
        val nextCfg = _state.value.config.copy(fanT1 = c1, fanT2 = c2, fanT3 = c3, fanHysteresis = ch)
        settingsStore.save(nextCfg)
        _state.update { it.copy(config = nextCfg, snackbarMessage = "Fan curve saved (${c1.toInt()}/${c2.toInt()}/${c3.toInt()}°C, hyst ${ch.toInt()}°C)") }
        if (nextCfg.fanMode == "curve") setFanMode("curve")
    }

    fun setCpuGovernor(gov: String) = runAction("CPU Governor", refreshAfter = false, afterAction = { refreshHardwareSuspend() }) {
        remoteGateway.setCpuGovernor(gov)
    }
    fun setHwnat(enabled: Boolean) = runAction("HWNAT", refreshAfter = false, afterAction = { refreshHardwareSuspend() }) {
        remoteGateway.setHwnat(enabled)
    }
    fun setSwitchOption(hwLed: Boolean? = null, portMirror: Boolean? = null) = runAction("Switch RTL8367S", refreshAfter = false, afterAction = { refreshHardwareSuspend() }) {
        remoteGateway.setSwitchOption(hwLed, portMirror)
    }
    fun setLed(name: String, brightness: Int) = runAction("LED $name", refreshAfter = false, afterAction = { refreshHardwareSuspend() }) {
        remoteGateway.setLed(name, brightness)
    }

    fun runNetworkDiag(tool: String, target: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true, diagOutput = "Running $tool $target...") }
            val res = withContext(Dispatchers.IO) { runCatching { remoteGateway.runNetworkDiag(tool, target) } }
            res.onSuccess { out -> _state.update { it.copy(busy = false, diagOutput = out.ifBlank { "(empty)" }) } }
                .onFailure { err -> _state.update { it.copy(busy = false, diagOutput = "Error: ${err.message}", snackbarMessage = "$tool failed: ${err.message}") } }
        }
    }

    fun refreshLanClients() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            val res = withContext(Dispatchers.IO) { runCatching { remoteGateway.getLanClients() } }
            res.onSuccess { list -> _state.update { it.copy(busy = false, lanClients = list) } }
                .onFailure { err -> _state.update { it.copy(busy = false, snackbarMessage = "LAN clients failed: ${err.message}") } }
        }
    }

    fun revertAllMods() = runAction("Revert All Mods", refreshAfter = true, afterAction = { refreshHardwareSuspend() }) {
        val nextCfg = _state.value.config.copy(fanMode = "factory")
        settingsStore.save(nextCfg)
        _state.update { it.copy(config = nextCfg, rfPerf = null, rfPerfPendingRenegotiation = false, txpDrop5gDbm = null, txpDrop2gDbm = null) }
        remoteGateway.revertAllMods()
    }

    fun setTelemetryPrivacy(block: Boolean) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            val res = withContext(Dispatchers.IO) { runCatching { remoteGateway.setTelemetryPrivacy(block) } }
            res.onSuccess { p ->
                _state.update {
                    it.copy(
                        busy = false,
                        hardware = it.hardware.copy(privacy = p),
                        snackbarMessage = if (block) "External telemetry paused" else "Telemetry restored",
                    )
                }
            }.onFailure { err ->
                _state.update { it.copy(busy = false, snackbarMessage = "Privacy failed: ${err.message}") }
            }
        }
    }

    fun setDiagStream(enabled: Boolean, port: Int) {
        if (!hasLocalNetworkAccess()) return
        val nextCfg = _state.value.config.copy(diagPort = port.coerceIn(1024, 65535))
        settingsStore.save(nextCfg)
        _state.update { it.copy(config = nextCfg, busy = true) }
        viewModelScope.launch {
            val res = withContext(Dispatchers.IO) { runCatching { remoteGateway.setDiagStream(enabled, nextCfg.diagPort) } }
            res.onSuccess { ds ->
                _state.update {
                    it.copy(
                        busy = false,
                        hardware = it.hardware.copy(diagStream = ds),
                        snackbarMessage = if (enabled) "Diag TCP streaming on ${ds.endpoint}" else "Diag TCP stopped",
                    )
                }
            }.onFailure { err ->
                _state.update { it.copy(busy = false, snackbarMessage = "Diag Stream error: ${err.message}") }
            }
        }
    }

    fun controlMobiledog(action: String) = runAction("mobiledog $action") { remoteGateway.controlMobiledog(action) }

    fun powerAction(action: String) = runAction("Power: $action", refreshAfter = action != "router_reboot") {
        if (action == "router_reboot") {
            _state.update { it.copy(rfPerf = null, txpDrop5gDbm = null, txpDrop2gDbm = null) }
        }
        remoteGateway.powerAction(action)
    }

    fun startSleep(level: String, timerSec: Int) = runAction(
        "Suspensão ($level)",
        refreshAfter = false,
        afterAction = {
            if (level == "eco") {
                delay(1_200L)
                refreshHardwareSuspend()
            }
        },
    ) {
        remoteGateway.startSleep(level, timerSec)
    }

    fun wakeFromSleep() = runAction(
        "Acordar",
        refreshAfter = false,
        afterAction = { refreshHardwareSuspend() },
    ) {
        remoteGateway.wakeFromSleep("manual")
    }

    fun refreshSleepDiag() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            val res = runCatchingNonCancel {
                withContext(Dispatchers.IO) { remoteGateway.getSleepDiagStatus() }
            }
            res.onSuccess { diag ->
                _state.update { it.copy(hardware = it.hardware.copy(sleepDiag = diag)) }
            }
        }
    }

    fun startSleepDiag(includeS3Max: Boolean) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            val res = withContext(Dispatchers.IO) {
                runCatching { remoteGateway.startSleepDiag(includeS3Max) }
            }
            res.onSuccess { diag ->
                _state.update {
                    it.copy(
                        busy = false,
                        hardware = it.hardware.copy(sleepDiag = diag),
                        snackbarMessage = "Diagnóstico de suspensão iniciado (~2 min). O roteador vai suspender e acordar sozinho.",
                    )
                }
            }.onFailure { err ->
                _state.update {
                    it.copy(
                        busy = false,
                        snackbarMessage = "Erro ao iniciar diagnóstico: ${err.message}",
                    )
                }
            }
        }
    }

    fun exportSleepDiagMarkdown(context: Context) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            val res = withContext(Dispatchers.IO) {
                runCatching {
                    val (filename, md) = remoteGateway.downloadSleepDiagMarkdown()
                    val safeName = filename.replace(Regex("[^A-Za-z0-9._-]"), "_")
                        .ifBlank { "nx620v-sleep-diag.md" }
                    val reportDir = File(context.cacheDir, "reports").apply { mkdirs() }
                    val cacheFile = File(reportDir, safeName)
                    cacheFile.writeText(md, Charsets.UTF_8)

                    var savedToDownloads = false
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                        runCatching {
                            val values = ContentValues().apply {
                                put(MediaStore.Downloads.DISPLAY_NAME, safeName)
                                put(MediaStore.Downloads.MIME_TYPE, "text/markdown")
                                put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
                            }
                            val resolver = context.contentResolver
                            val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                            if (uri != null) {
                                resolver.openOutputStream(uri)?.use { it.write(md.toByteArray(Charsets.UTF_8)) }
                                savedToDownloads = true
                            }
                        }
                    }
                    Triple(safeName, cacheFile, savedToDownloads)
                }
            }
            res.onSuccess { (safeName, cacheFile, savedToDownloads) ->
                _state.update {
                    it.copy(
                        busy = false,
                        snackbarMessage = if (savedToDownloads) {
                            "Relatório salvo em Downloads/$safeName"
                        } else {
                            "Relatório pronto para compartilhar ($safeName)"
                        },
                    )
                }
                runCatching {
                    val shareUri = FileProvider.getUriForFile(
                        context,
                        "${context.packageName}.fileprovider",
                        cacheFile,
                    )
                    val sendIntent = Intent(Intent.ACTION_SEND).apply {
                        type = "text/markdown"
                        putExtra(Intent.EXTRA_STREAM, shareUri)
                        putExtra(Intent.EXTRA_SUBJECT, safeName)
                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    }
                    val chooser = Intent.createChooser(sendIntent, "Exportar diagnóstico de suspensão (.md)")
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    context.startActivity(chooser)
                }
            }.onFailure { err ->
                _state.update {
                    it.copy(
                        busy = false,
                        snackbarMessage = "Erro ao exportar diagnóstico (.md): ${err.message}",
                    )
                }
            }
        }
    }

    fun copySleepDiagMarkdown(context: Context) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            val res = withContext(Dispatchers.IO) {
                runCatching { remoteGateway.downloadSleepDiagMarkdown().second }
            }
            res.onSuccess { md ->
                val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
                cm?.setPrimaryClip(ClipData.newPlainText("nx620v-sleep-diag.md", md))
                _state.update { it.copy(snackbarMessage = "Relatório sanitizado copiado para a área de transferência.") }
            }.onFailure { err ->
                _state.update { it.copy(snackbarMessage = "Erro ao copiar diagnóstico: ${err.message}") }
            }
        }
    }

    fun openQuickDiag() {
        _state.update { it.copy(quickDiagOpen = true) }
        runQuickDiag()
    }

    fun closeQuickDiag() {
        _state.update { it.copy(quickDiagOpen = false) }
    }

    fun runQuickDiag() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(quickDiagLoading = true, quickDiagError = null) }
            val res = withContext(Dispatchers.IO) { runCatching { remoteGateway.runQuickDiag() } }
            res.onSuccess { r ->
                _state.update { it.copy(quickDiagLoading = false, quickDiagResult = r, quickDiagError = null) }
            }.onFailure { err ->
                _state.update { it.copy(quickDiagLoading = false, quickDiagError = err.message ?: "Falha no diagnóstico") }
            }
        }
    }

    // --- Starlink D2D actions ---

    fun activateStarlink(
        earfcn: Int,
        plmn: String,
        apn: String,
        ipv4Only: Boolean,
        fastPdn: Boolean,
        pauseMobiledog: Boolean,
        forcePlmn: Boolean,
        keepalive: Boolean,
    ) = runAction("Starlink D2D", refreshAfter = true) {
        remoteGateway.activateStarlink(earfcn, plmn, apn, ipv4Only, fastPdn, pauseMobiledog, forcePlmn, keepalive)
    }

    fun deactivateStarlink() = runAction("Restaurar normal", refreshAfter = true) { remoteGateway.deactivateStarlink() }

    fun fastPdnStarlink() = runAction("Fast PDN Dial", refreshAfter = true) {
        remoteGateway.fastPdnStarlink(_state.value.starlink.apn)
    }

    // --- Wi-Fi actions ---

    private suspend fun refreshWifiSuspend() {
        val res = withContext(Dispatchers.IO) { runCatching { remoteGateway.getWifiState() } }
        res.onSuccess { w -> _state.update { it.copy(busy = false, wifi = w) } }
            .onFailure { err -> _state.update { it.copy(busy = false, snackbarMessage = "Wi-Fi load failed: ${err.message}") } }
    }

    fun refreshWifi() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            refreshWifiSuspend()
        }
    }

    private fun startWifi160AutoPoll() {
        wifi160PollJob?.cancel()
        wifi160PollJob = viewModelScope.launch {
            repeat(22) {
                delay(6_000L)
                if (!hasLocalNetworkAccess()) return@launch
                if (isExclusiveOp) return@repeat
                val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.getWifiState() } }
                res.onSuccess { w ->
                    _state.update { it.copy(wifi = w) }
                    if (!w.base2.applying) return@launch
                }
            }
        }
    }

    fun applyWifi160Mhz(channel: Int, forceReprime: Boolean = false) {
        if (!hasLocalNetworkAccess()) return
        val nextCfg = _state.value.config.copy(wifi160Channel = channel)
        settingsStore.save(nextCfg)
        _state.update { it.copy(config = nextCfg, busy = true) }
        viewModelScope.launch {
            val res = withContext(Dispatchers.IO) { runCatching { remoteGateway.applyWifi160Mhz(channel, forceReprime) } }
            res.onSuccess { b2 ->
                _state.update {
                    it.copy(
                        busy = false,
                        wifi = it.wifi.copy(base2 = b2),
                        snackbarMessage = "160 MHz E0 despachado no canal $channel (~65-90s DFS CAC)",
                    )
                }
                startWifi160AutoPoll()
            }.onFailure { err ->
                _state.update { it.copy(busy = false, snackbarMessage = "160 MHz failed: ${err.message}") }
            }
        }
    }

    fun revertWifi160Mhz() {
        runAction("Revert 160 MHz", refreshAfter = false, afterAction = { startWifi160AutoPoll() }) {
            remoteGateway.revertWifi160Mhz()
        }
    }

    // --- Perfis de Configuração (Snapshots operacionais sem segredos) ---

    fun refreshConfigProfiles() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            val res = runCatchingNonCancel {
                withContext(Dispatchers.IO) { remoteGateway.getConfigProfiles() }
            }
            res.onSuccess { list ->
                _state.update { it.copy(configProfiles = list) }
            }
        }
    }

    fun captureConfigProfile(
        name: String,
        description: String,
        includeRadio: Boolean,
        includeHardware: Boolean,
        includeWifi: Boolean,
        onDone: () -> Unit = {},
    ) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) {
                        remoteGateway.captureConfigProfile(name, description, includeRadio, includeHardware, includeWifi)
                    }
                }
                res.onSuccess { list ->
                    _state.update { it.copy(configProfiles = list, snackbarMessage = "Perfil \"$name\" salvo.") }
                    onDone()
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao capturar perfil: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun importConfigProfile(rawJson: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.importConfigProfile(rawJson) }
                }
                res.onSuccess { list ->
                    _state.update { it.copy(configProfiles = list, snackbarMessage = "Perfil importado com sucesso.") }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao importar perfil: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun applyConfigProfile(id: Int) {
        runAction("Aplicar perfil", refreshAfter = true) {
            remoteGateway.applyConfigProfile(id)
        }
    }

    fun deleteConfigProfile(id: Int) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.deleteConfigProfile(id) }
                }
                res.onSuccess { list ->
                    _state.update { it.copy(configProfiles = list, snackbarMessage = "Perfil removido.") }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao remover perfil: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun exportConfigProfile(context: Context, id: Int) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) {
                        val (filename, jsonText) = remoteGateway.exportConfigProfileJson(id)
                        val safeName = filename.replace(Regex("[^A-Za-z0-9._-]"), "_").ifBlank { "nx620v-profile-$id.json" }
                        val dir = File(context.cacheDir, "reports").apply { mkdirs() }
                        val cacheFile = File(dir, safeName)
                        cacheFile.writeText(jsonText, Charsets.UTF_8)
                        var savedToDownloads = false
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                            runCatching {
                                val values = ContentValues().apply {
                                    put(MediaStore.Downloads.DISPLAY_NAME, safeName)
                                    put(MediaStore.Downloads.MIME_TYPE, "application/json")
                                    put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
                                }
                                val uri = context.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                                if (uri != null) {
                                    context.contentResolver.openOutputStream(uri)?.use {
                                        it.write(jsonText.toByteArray(Charsets.UTF_8))
                                    }
                                    savedToDownloads = true
                                }
                            }
                        }
                        Triple(safeName, cacheFile, savedToDownloads)
                    }
                }
                res.onSuccess { (safeName, cacheFile, savedToDownloads) ->
                    _state.update {
                        it.copy(
                            snackbarMessage = if (savedToDownloads) {
                                "Perfil salvo em Downloads/$safeName"
                            } else {
                                "Perfil pronto para compartilhar ($safeName)"
                            },
                        )
                    }
                    runCatching {
                        val shareUri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", cacheFile)
                        val sendIntent = Intent(Intent.ACTION_SEND).apply {
                            type = "application/json"
                            putExtra(Intent.EXTRA_STREAM, shareUri)
                            putExtra(Intent.EXTRA_SUBJECT, safeName)
                            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                        }
                        context.startActivity(
                            Intent.createChooser(sendIntent, "Exportar perfil NX620v (.json)")
                                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                        )
                    }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao exportar perfil: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun exportWifiDebugMarkdown(context: Context) {
        if (!hasLocalNetworkAccess()) return
        _state.update { it.copy(busy = true) }
        viewModelScope.launch {
            val res = withContext(Dispatchers.IO) {
                runCatching {
                    val (filename, md) = remoteGateway.downloadWifiDebugMarkdown()
                    val safeName = filename.replace(Regex("[^A-Za-z0-9._-]"), "_")
                    val reportDir = File(context.cacheDir, "reports").apply { mkdirs() }
                    val cacheFile = File(reportDir, safeName)
                    cacheFile.writeText(md, Charsets.UTF_8)

                    var savedToDownloads = false
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                        runCatching {
                            val values = ContentValues().apply {
                                put(MediaStore.Downloads.DISPLAY_NAME, safeName)
                                put(MediaStore.Downloads.MIME_TYPE, "text/markdown")
                                put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
                            }
                            val resolver = context.contentResolver
                            val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                            if (uri != null) {
                                resolver.openOutputStream(uri)?.use { it.write(md.toByteArray(Charsets.UTF_8)) }
                                savedToDownloads = true
                            }
                        }
                    }
                    Triple(safeName, cacheFile, savedToDownloads)
                }
            }
            res.onSuccess { (safeName, cacheFile, savedToDownloads) ->
                _state.update {
                    it.copy(
                        busy = false,
                        snackbarMessage = if (savedToDownloads) {
                            "Relatório salvo em Downloads/$safeName"
                        } else {
                            "Relatório pronto para compartilhar ($safeName)"
                        },
                    )
                }
                runCatching {
                    val shareUri = FileProvider.getUriForFile(
                        context,
                        "${context.packageName}.fileprovider",
                        cacheFile,
                    )
                    val sendIntent = Intent(Intent.ACTION_SEND).apply {
                        type = "text/markdown"
                        putExtra(Intent.EXTRA_STREAM, shareUri)
                        putExtra(Intent.EXTRA_SUBJECT, safeName)
                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    }
                    val chooser = Intent.createChooser(sendIntent, "Exportar relatório técnico Wi-Fi (.md)")
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    context.startActivity(chooser)
                }
            }.onFailure { err ->
                _state.update { it.copy(busy = false, snackbarMessage = "Erro ao gerar relatório (.md): ${err.message}") }
            }
        }
    }

    fun setWifiTxPowerLive(iface: String, percent: Int) = runAction("TxP Live", refreshAfter = false, afterAction = { refreshWifiSuspend() }) {
        val res = remoteGateway.setWifiTxPowerLive(iface, percent)
        if (iface == "rai0") {
            _state.update { it.copy(txpDrop5gDbm = res.powerDropDbm) }
        } else {
            _state.update { it.copy(txpDrop2gDbm = res.powerDropDbm) }
        }
        res.message
    }

    fun toggleWifiRadio(stack: String, enabled: Boolean) = runAction("Wi-Fi Radio", refreshAfter = false, afterAction = { refreshWifiSuspend() }) {
        remoteGateway.setWifiRadioEnabled(stack, enabled)
    }

    fun updateWifiSsid(
        iface: String,
        ssid: String,
        password: String?,
        hidden: Boolean,
        channel: Int? = null,
        autoChannel: Boolean? = null,
        bandwidth: String? = null,
        securityMode: String? = null,
    ) {
        val snap = _state.value
        val is5g = iface == "rai0"
        val cur160 = is5g && (snap.wifi.driver5g.is160Mhz || snap.wifi.base2.active)
        val autoPoll160 = is5g && (cur160 || bandwidth == "160MHz")
        runAction(
            "Update Wi-Fi",
            refreshAfter = false,
            afterAction = {
                refreshWifiSuspend()
                if (autoPoll160) startWifi160AutoPoll()
            },
        ) {
            remoteGateway.updateWifiSsid(iface, ssid, password, hidden, channel, autoChannel, bandwidth, securityMode)
        }
    }

    fun runSiteSurvey(iface: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            val res = withContext(Dispatchers.IO) { runCatching { remoteGateway.siteSurvey(iface) } }
            res.onSuccess { out -> _state.update { it.copy(busy = false, siteSurveyOutput = out) } }
                .onFailure { err -> _state.update { it.copy(busy = false, snackbarMessage = "Site survey failed: ${err.message}") } }
        }
    }

    // --- eSIM (eUICC) actions ---

    fun loadEsim() {
        if (!hasLocalNetworkAccess() || isExclusiveOp) return
        viewModelScope.launch {
            exclusiveOpCount.incrementAndGet()
            beginBusy()
            try {
                val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.readEsimInfo() } }
                res.onSuccess { info -> _state.update { it.copy(esim = info) } }
                    .onFailure { err -> _state.update { it.copy(snackbarMessage = "eSIM: ${err.message}") } }
            } finally {
                exclusiveOpCount.decrementAndGet()
                endBusy()
            }
        }
    }

    fun enableEsimProfile(iccid: String, resetMode: String = "cfun0") {
        if (!hasLocalNetworkAccess() || isExclusiveOp) return
        viewModelScope.launch {
            exclusiveOpCount.incrementAndGet()
            beginBusy()
            var ok = false
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.enableEsimProfile(iccid, resetMode) }
                }
                res.onSuccess { msg ->
                    ok = true
                    _state.update { it.copy(snackbarMessage = msg) }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "eSIM activate failed: ${err.message}") }
                }
            } finally {
                exclusiveOpCount.decrementAndGet()
                endBusy()
            }
            if (ok) loadEsim()
        }
    }

    fun setEsimNickname(iccid: String, nickname: String) {
        if (!hasLocalNetworkAccess() || isExclusiveOp) return
        viewModelScope.launch {
            exclusiveOpCount.incrementAndGet()
            beginBusy()
            var ok = false
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.setEsimNickname(iccid, nickname) }
                }
                res.onSuccess { msg ->
                    ok = true
                    _state.update { it.copy(snackbarMessage = msg) }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "eSIM nickname failed: ${err.message}") }
                }
            } finally {
                exclusiveOpCount.decrementAndGet()
                endBusy()
            }
            if (ok) loadEsim()
        }
    }

    fun deleteEsimProfile(iccid: String, confirmLast4: String) {
        if (!hasLocalNetworkAccess() || isExclusiveOp) return
        viewModelScope.launch {
            exclusiveOpCount.incrementAndGet()
            beginBusy()
            var ok = false
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.deleteEsimProfile(iccid, confirmLast4) }
                }
                res.onSuccess { msg ->
                    ok = true
                    _state.update { it.copy(snackbarMessage = msg) }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "eSIM delete failed: ${err.message}") }
                }
            } finally {
                exclusiveOpCount.decrementAndGet()
                endBusy()
            }
            if (ok) loadEsim()
        }
    }

    // --- Speedtest actions (WAN Ookla CLI + LAN HTTP) ---

    fun checkOoklaStatus() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            val res = withContext(Dispatchers.IO) {
                runCatching {
                    val (st, cat) = remoteGateway.getSpeedtestStatus()
                    val hist = runCatching { remoteGateway.loadSpeedtestHistory() }.getOrNull()
                    Triple(st, cat, hist)
                }
            }
            res.onSuccess { (st, cat, hist) ->
                _state.update {
                    it.copy(
                        ooklaStatus = st,
                        ooklaCatalogCount = cat,
                        speedtestHistory = hist ?: it.speedtestHistory,
                    )
                }
            }
        }
    }

    fun installOokla() {
        if (!hasLocalNetworkAccess() || isExclusiveOp) return
        viewModelScope.launch {
            exclusiveOpCount.incrementAndGet()
            beginBusy()
            _state.update { it.copy(speedtest = it.speedtest.copy(detail = "Starting Ookla CLI install...")) }
            try {
                val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.installOokla() } }
                res.onSuccess { st ->
                    _state.update {
                        it.copy(
                            ooklaStatus = st,
                            speedtest = it.speedtest.copy(detail = "Ookla CLI installed on router"),
                            snackbarMessage = "Ookla CLI installed on /data/nx620v/",
                        )
                    }
                }.onFailure { err ->
                    _state.update {
                        it.copy(
                            speedtest = it.speedtest.copy(detail = "Install failed: ${err.message}"),
                            snackbarMessage = "Ookla install failed: ${err.message}",
                        )
                    }
                }
            } finally {
                exclusiveOpCount.decrementAndGet()
                endBusy()
            }
        }
    }

    fun loadOoklaServers() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            val res = withContext(Dispatchers.IO) { runCatching { remoteGateway.listOoklaServers(refresh = true) } }
            res.onSuccess { (list, catCount) ->
                _state.update { it.copy(busy = false, ooklaServers = list, ooklaCatalogCount = catCount) }
            }.onFailure { err ->
                _state.update { it.copy(busy = false, snackbarMessage = "Servers load failed: ${err.message}") }
            }
        }
    }

    fun syncOoklaCatalog(force: Boolean = true) {
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            val res = withContext(Dispatchers.IO) { runCatching { remoteGateway.syncOoklaCatalog(force = force) } }
            res.onSuccess { count ->
                _state.update {
                    it.copy(
                        busy = false,
                        ooklaCatalogCount = count,
                        snackbarMessage = "Catálogo sincronizado ($count servidores)",
                    )
                }
            }.onFailure { err ->
                _state.update { it.copy(busy = false, snackbarMessage = "Erro ao sincronizar catálogo: ${err.message}") }
            }
        }
    }

    fun searchOoklaServers(query: String): List<OoklaServer> {
        val q = query.trim().lowercase(Locale.US)
        val nearby = _state.value.ooklaServers
        if (q.isEmpty()) return nearby.take(60)
        return nearby.filter { s ->
            s.id.toString().contains(q) ||
                s.name.lowercase(Locale.US).contains(q) ||
                s.location.lowercase(Locale.US).contains(q) ||
                s.country.lowercase(Locale.US).contains(q)
        }.take(60)
    }

    fun selectOoklaServer(server: OoklaServer?) {
        settingsStore.saveSelectedOoklaServer(server)
        _state.update { it.copy(selectedOoklaServer = server, selectedOoklaServerId = server?.id) }
    }

    private fun recordSpeedtestHistory(finalState: SpeedtestLiveState) {
        if (finalState.phase != "done") return
        if (finalState.downloadMbps == null && finalState.uploadMbps == null) return
        val item = SpeedtestHistoryItem(
            timestampMs = System.currentTimeMillis(),
            mode = finalState.mode,
            downloadMbps = finalState.downloadMbps,
            uploadMbps = finalState.uploadMbps,
            pingMs = finalState.pingMs,
            jitterMs = finalState.jitterMs,
            serverLabel = finalState.serverLabel,
            resultUrl = finalState.resultUrl,
            rfSummary = finalState.rfSummary,
            peakTempC = finalState.peakTempC,
        )
        val next = (listOf(item) + _state.value.speedtestHistory).take(50)
        settingsStore.saveSpeedtestHistory(next)
        _state.update { it.copy(speedtestHistory = next) }
    }

    fun clearSpeedtestHistory() {
        viewModelScope.launch {
            runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.clearSpeedtestHistory() } }
            settingsStore.saveSpeedtestHistory(emptyList())
            _state.update { it.copy(speedtestHistory = emptyList(), snackbarMessage = "Speedtest history cleared") }
        }
    }

    fun runWanSpeedtest() {
        if (!hasLocalNetworkAccess() || isExclusiveOp) {
            if (!hasLocalNetworkAccess()) _state.update { it.copy(snackbarMessage = "Local network permission required") }
            return
        }
        val runId = speedtestRunId.incrementAndGet()
        speedtestCancelFlag.set(false)
        viewModelScope.launch {
            exclusiveOpCount.incrementAndGet()
            beginBusy()
            val tel = _state.value.telemetry
            val srvObj = _state.value.selectedOoklaServer
            val rfSnap = listOfNotNull(
                tel.techBadge.takeIf { it != "-" },
                tel.ca.combo.takeIf { it.isNotBlank() } ?: tel.serving?.band?.takeIf { it != "-" },
                tel.ca.totalDlBwMhz?.let { if (it % 1.0 == 0.0) "${it.toInt()} MHz" else String.format(Locale.US, "%.1f MHz", it) },
                (tel.ca.rfRsrp ?: tel.serving?.rsrp)?.let { "RSRP ${it.toInt()} dBm" },
                (tel.ca.rfSinr ?: tel.serving?.sinr)?.let { "SINR ${String.format(Locale.US, "%.1f", it)} dB" },
            ).joinToString(" · ")
            val peakT = tel.thermals.values.maxOrNull()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) {
                        remoteGateway.runWanSpeedtest(srvObj, rfSnap, peakT, speedtestCancelFlag) { live ->
                            if (speedtestRunId.get() == runId && speedtestCancelledRunId.get() != runId) {
                                _state.update { it.copy(speedtest = live) }
                            }
                        }
                    }
                }
                res.onSuccess { finalState ->
                    if (speedtestRunId.get() == runId && speedtestCancelledRunId.get() != runId) {
                        val hist = runCatching { withContext(Dispatchers.IO) { remoteGateway.loadSpeedtestHistory() } }.getOrNull()
                        if (hist != null) _state.update { it.copy(speedtestHistory = hist) }
                        else recordSpeedtestHistory(finalState)
                    }
                }.onFailure { err ->
                    if (speedtestRunId.get() == runId && speedtestCancelledRunId.get() != runId) {
                        _state.update {
                            it.copy(
                                speedtest = it.speedtest.copy(running = false, phase = "error", detail = "WAN test failed: ${err.message}"),
                                snackbarMessage = "WAN Speedtest failed: ${err.message}",
                            )
                        }
                    }
                }
            } finally {
                exclusiveOpCount.decrementAndGet()
                endBusy()
            }
        }
    }

    fun runLanSpeedtest(durationSec: Int = 5, streams: Int = 4) {
        if (!hasLocalNetworkAccess() || isExclusiveOp) {
            if (!hasLocalNetworkAccess()) _state.update { it.copy(snackbarMessage = "Local network permission required") }
            return
        }
        val runId = speedtestRunId.incrementAndGet()
        speedtestCancelFlag.set(false)
        viewModelScope.launch {
            exclusiveOpCount.incrementAndGet()
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) {
                        nxRouter.runHttpLanSpeedtest(durationSec, streams, speedtestCancelFlag) { live ->
                            if (speedtestRunId.get() == runId && speedtestCancelledRunId.get() != runId) {
                                _state.update { it.copy(speedtest = live) }
                            }
                        }
                    }
                }
                res.onSuccess { finalState ->
                    if (speedtestRunId.get() == runId && speedtestCancelledRunId.get() != runId) {
                        val hist = runCatching { withContext(Dispatchers.IO) { remoteGateway.loadSpeedtestHistory() } }.getOrNull()
                        if (hist != null) _state.update { it.copy(speedtestHistory = hist) }
                        else recordSpeedtestHistory(finalState)
                    }
                }.onFailure { err ->
                    if (speedtestRunId.get() == runId && speedtestCancelledRunId.get() != runId) {
                        _state.update {
                            it.copy(
                                speedtest = it.speedtest.copy(running = false, phase = "error", detail = "LAN test failed: ${err.message}"),
                                snackbarMessage = "LAN Speedtest failed: ${err.message}",
                            )
                        }
                    }
                }
            } finally {
                exclusiveOpCount.decrementAndGet()
                endBusy()
            }
        }
    }

    fun cancelSpeedtest() {
        speedtestCancelFlag.set(true)
        speedtestCancelledRunId.set(speedtestRunId.get())
        viewModelScope.launch(Dispatchers.IO) { remoteGateway.cancelSpeedtest() }
        _state.update { it.copy(speedtest = it.speedtest.copy(running = false, phase = "cancelled", detail = "Cancelled")) }
    }

    // --- NetLoad (in-RAM atomic engine on NX620v) ---

    fun startNetloadPolling() {
        if (!hasLocalNetworkAccess()) return
        if (netloadPollJob?.isActive == true) {
            refreshNetloadStatus()
            return
        }
        netloadPollJob = viewModelScope.launch {
            while (isActive && _state.value.destination == Destination.SPEEDTEST) {
                val cur = _state.value
                if (!cur.pollingPaused && !isExclusiveOp && hasLocalNetworkAccess()) {
                    val seq = netloadOpSeq.get()
                    val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.getNetloadStatus() } }
                    res.onSuccess { nl ->
                        if (netloadOpSeq.get() == seq) {
                            _state.update { it.copy(netload = nl) }
                        }
                    }
                }
                delay(if (_state.value.netload.running) 1_500L else 3_500L)
            }
        }
    }

    fun stopNetloadPolling() {
        netloadPollJob?.cancel()
        netloadPollJob = null
    }

    fun refreshNetloadStatus() {
        if (!hasLocalNetworkAccess() || isExclusiveOp) return
        val seq = netloadOpSeq.get()
        viewModelScope.launch {
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.getNetloadStatus() } }
            res.onSuccess { nl ->
                if (netloadOpSeq.get() == seq) {
                    _state.update { it.copy(netload = nl) }
                }
            }
        }
    }

    fun startNetload(
        serverCode: String = "sao",
        customUrl: String = "",
        threads: Int = 8,
        rateMbps: Double = 0.0,
        durationSec: Long = 300L,
        targetMb: Long = 0L,
    ) {
        if (!hasLocalNetworkAccess()) {
            _state.update { it.copy(snackbarMessage = "Permissão de rede local necessária") }
            return
        }
        netloadOpSeq.incrementAndGet()
        viewModelScope.launch {
            _state.update { it.copy(netloadBusy = true) }
            val res = runCatchingNonCancel {
                withContext(Dispatchers.IO) {
                    remoteGateway.startNetload(serverCode, customUrl, threads, rateMbps, durationSec, targetMb)
                }
            }
            res.onSuccess { nl ->
                netloadOpSeq.incrementAndGet()
                val msg = if (nl.alreadyRunning) "Conectado à instância NetLoad já ativa no NX620v"
                else "NetLoad iniciado em RAM no NX620v"
                _state.update { it.copy(netload = nl, netloadBusy = false, snackbarMessage = msg) }
                startNetloadPolling()
            }.onFailure { err ->
                _state.update { it.copy(netloadBusy = false, snackbarMessage = "Erro ao iniciar NetLoad: ${err.message}") }
            }
        }
    }

    fun controlNetload(
        pause: Boolean? = null,
        rateMbps: Double? = null,
        threads: Int? = null,
        extendSec: Long? = null,
        stop: Boolean = false,
        toast: String? = null,
    ) {
        if (!hasLocalNetworkAccess()) return
        netloadOpSeq.incrementAndGet()
        viewModelScope.launch {
            _state.update { it.copy(netloadBusy = true) }
            val res = runCatchingNonCancel {
                withContext(Dispatchers.IO) { remoteGateway.controlNetload(pause, rateMbps, threads, extendSec, stop) }
            }
            res.onSuccess { nl ->
                netloadOpSeq.incrementAndGet()
                _state.update { it.copy(netload = nl, netloadBusy = false, snackbarMessage = toast ?: it.snackbarMessage) }
            }.onFailure { err ->
                _state.update { it.copy(netloadBusy = false, snackbarMessage = "Erro ao controlar NetLoad: ${err.message}") }
            }
        }
    }

    fun resetNetload() {
        if (!hasLocalNetworkAccess()) return
        netloadOpSeq.incrementAndGet()
        viewModelScope.launch {
            _state.update { it.copy(netloadBusy = true) }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.resetNetload() } }
            res.onSuccess { nl ->
                netloadOpSeq.incrementAndGet()
                _state.update { it.copy(netload = nl, netloadBusy = false) }
            }.onFailure {
                _state.update { it.copy(netloadBusy = false) }
            }
        }
    }

    // --- Comms actions ---

    fun readSms(box: Int) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            val res = withContext(Dispatchers.IO) { runCatching { remoteGateway.readUnifiedSms(box) } }
            res.onSuccess { inbox ->
                _state.update { it.copy(busy = false, smsInbox = inbox) }
            }.onFailure { err ->
                // Fallback legado se o roteador rodar versao antiga sem /api/sms/inbox
                val legacy = withContext(Dispatchers.IO) { runCatching { remoteGateway.readSms(box) } }
                legacy.onSuccess { out ->
                    _state.update { it.copy(busy = false, smsOutput = out.ifBlank { "(vazio)" }) }
                }.onFailure {
                    _state.update { it.copy(busy = false, snackbarMessage = "Falha ao ler SMS: ${err.message}") }
                }
            }
        }
    }

    fun sendSms(number: String, text: String, via: String = "modem") {
        if (!hasLocalNetworkAccess()) return
        if (number.isBlank() || text.isBlank()) {
            _state.update { it.copy(snackbarMessage = "Informe o número e a mensagem do SMS.") }
            return
        }
        viewModelScope.launch {
            _state.update { it.copy(busy = true, smsSendResult = null) }
            val res = withContext(Dispatchers.IO) {
                runCatching { remoteGateway.sendUnifiedSms(number, text, via, "pt") }
            }
            res.onSuccess { sent ->
                _state.update { it.copy(busy = false, smsSendResult = sent) }
                if (_state.value.smsInbox?.box == 1) readSms(1)
            }.onFailure { err ->
                _state.update { it.copy(busy = false, snackbarMessage = err.message ?: "Falha ao enviar SMS") }
            }
        }
    }

    fun clearSmsSendResult() {
        _state.update { it.copy(smsSendResult = null) }
    }

    fun sendUssd(code: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            val res = withContext(Dispatchers.IO) { runCatching { remoteGateway.sendUssd(code) } }
            res.onSuccess { out -> _state.update { it.copy(busy = false, ussdOutput = out.ifBlank { "(no response)" }) } }
                .onFailure { err -> _state.update { it.copy(busy = false, snackbarMessage = "USSD failed: ${err.message}") } }
        }
    }

    fun loadSimInfo() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            val res = withContext(Dispatchers.IO) { runCatching { remoteGateway.getSimInfo() } }
            res.onSuccess { info -> _state.update { it.copy(busy = false, simInfo = info) } }
                .onFailure { err -> _state.update { it.copy(busy = false, snackbarMessage = "SIM read failed: ${err.message}") } }
        }
    }

    // --- Engineering actions ---

    fun sendAtCommand(cmd: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            val res = withContext(Dispatchers.IO) { runCatching { remoteGateway.sendAt(cmd) } }
            res.onSuccess { out ->
                _state.update { prev ->
                    val appended = (prev.atOutput + "\n> $cmd\n$out\n").takeLast(8000)
                    prev.copy(busy = false, atOutput = appended.trimStart())
                }
            }.onFailure { err ->
                _state.update { it.copy(busy = false, snackbarMessage = err.message ?: "AT failed") }
            }
        }
    }

    fun runShellCommand(cmd: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            val res = withContext(Dispatchers.IO) {
                runCatching { remoteGateway.runShell(cmd) }.recoverCatching { err ->
                    if (_state.value.nxRouterOffline) {
                        OfflineBootstrapHelper.runSafeShell(ssh, cmd)
                    } else {
                        throw err
                    }
                }
            }
            res.onSuccess { out ->
                _state.update { prev ->
                    val appended = (prev.shellOutput + "\n# $cmd\n$out\n").takeLast(12000)
                    prev.copy(busy = false, shellOutput = appended.trimStart())
                }
            }.onFailure { err ->
                _state.update { it.copy(busy = false, snackbarMessage = err.message ?: "Shell failed") }
            }
        }
    }

    fun fetchLogs(source: String, filter: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            val res = withContext(Dispatchers.IO) { runCatching { remoteGateway.fetchLogs(source, 120, filter) } }
            res.onSuccess { out -> _state.update { it.copy(busy = false, logsOutput = out.ifBlank { "(no log entries)" }) } }
                .onFailure { err -> _state.update { it.copy(busy = false, snackbarMessage = "Logs failed: ${err.message}") } }
        }
    }

    fun runTr181(oid: String, op: String, stack: String, kv: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            val res = withContext(Dispatchers.IO) { runCatching { remoteGateway.runTr181(oid, op, stack, kv) } }
            res.onSuccess { out -> _state.update { it.copy(busy = false, tr181Output = out) } }
                .onFailure { err -> _state.update { it.copy(busy = false, snackbarMessage = "TR-181 failed: ${err.message}") } }
        }
    }

    // --- In-App OTA Updates ---

    fun setAutoDownloadUpdates(enabled: Boolean) {
        settingsStore.saveAutoDownloadUpdates(enabled)
        _state.update { it.copy(autoDownloadUpdates = enabled) }
    }

    fun canInstallPackages(): Boolean = appUpdater.canInstallPackages()
    fun createInstallPermissionIntent() = appUpdater.createInstallPermissionIntent()

    fun dismissUpdateBanner() {
        val cur = _state.value.updateStatus
        if (cur is UpdateStatus.UpdatingRouter || cur is UpdateStatus.Downloading || cur is UpdateStatus.Staging) return
        if (cur is UpdateStatus.ReadyToInstall) {
            val sid = cur.sessionId
            viewModelScope.launch(Dispatchers.IO) { appUpdater.abandonSession(sid) }
        }
        _state.update { it.copy(updateStatus = UpdateStatus.Idle) }
    }

    /**
     * Garante que o `nx-router` embarcado no NX620v esteja atualizado para >= [targetVersionCode]
     * antes de prosseguir com a atualização do aplicativo Android.
     */
    private suspend fun ensureRouterUpdatedTo(
        targetVersionCode: Int,
        targetVersionName: String,
        requireConnected: Boolean,
        onProgress: (String) -> Unit,
    ): Result<Unit> {
        if (!hasLocalNetworkAccess()) {
            return if (requireConnected) {
                Result.failure(IllegalStateException("Permissão de rede local necessária para atualizar a suíte no NX620v."))
            } else {
                Result.success(Unit)
            }
        }
        val wasConnected = _state.value.connected && !_state.value.nxRouterOffline
        val initialRes = runCatchingNonCancel {
            withContext(Dispatchers.IO) { remoteGateway.getRouterUpdateStatus() }
        }
        val currentStatus = initialRes.getOrElse { err ->
            return if (requireConnected || wasConnected) {
                Result.failure(IllegalStateException("Não foi possível consultar a versão da suíte no NX620v: ${err.message}"))
            } else {
                // App fora da LAN do NX620v: permitirá atualizar o APK e exigirá sync ao reconectar
                Result.success(Unit)
            }
        }
        _state.update { it.copy(routerUpdateStatus = currentStatus) }
        val curCode = AppUpdater.parseVersionCode(currentStatus.currentVersion)
        if (curCode >= targetVersionCode) {
            return ensurePhoneServerUpdatedIfInstalled(onProgress)
        }

        onProgress("Verificando v$targetVersionName no NX620v (atual: v${currentStatus.currentVersion.ifBlank { "?" }})…")
        val checked = runCatchingNonCancel {
            withContext(Dispatchers.IO) { remoteGateway.checkRouterUpdate() }
        }.getOrElse { err ->
            return Result.failure(IllegalStateException("Falha ao verificar atualização da suíte no NX620v: ${err.message}"))
        }
        _state.update { it.copy(routerUpdateStatus = checked) }
        if (AppUpdater.parseVersionCode(checked.currentVersion) >= targetVersionCode) {
            return ensurePhoneServerUpdatedIfInstalled(onProgress)
        }
        val latestCode = AppUpdater.parseVersionCode(checked.latestVersion)
        if (checked.error.isNotBlank() && !checked.updateAvailable && latestCode < targetVersionCode) {
            return Result.failure(IllegalStateException("Atualize a suíte no NX620v antes do app: ${checked.error}"))
        }
        if (!checked.updateAvailable && latestCode < targetVersionCode) {
            return Result.failure(
                IllegalStateException(
                    "A suíte no NX620v (v${checked.currentVersion}) precisa ser atualizada para v$targetVersionName antes do app, mas a release ainda não apareceu para o roteador.",
                ),
            )
        }

        val dstLabel = checked.latestVersion.ifBlank { targetVersionName }
        onProgress("Atualizando suíte no NX620v (v${checked.currentVersion} → v$dstLabel)…")
        val applyRes = runCatchingNonCancel {
            withContext(Dispatchers.IO) { remoteGateway.applyRouterUpdate() }
        }
        applyRes.onSuccess { st -> _state.update { it.copy(routerUpdateStatus = st) } }
        applyRes.onFailure { err ->
            // Durante a troca atômica do binário, a conexão HTTP pode cair enquanto o serviço reinicia.
            val msg = err.message.orEmpty().lowercase(Locale.US)
            val likelyRestart = msg.contains("eof") || msg.contains("reset") || msg.contains("closed") || msg.contains("broken pipe")
            if (!likelyRestart) {
                return Result.failure(IllegalStateException("Erro ao iniciar atualização no NX620v: ${err.message}"))
            }
        }

        val deadlineMs = System.currentTimeMillis() + 120_000L
        var sawRestart = false
        while (System.currentTimeMillis() < deadlineMs) {
            delay(2_500L)
            val pollRes = runCatchingNonCancel {
                withContext(Dispatchers.IO) { remoteGateway.getRouterUpdateStatus() }
            }
            val st = pollRes.getOrNull()
            if (st == null) {
                sawRestart = true
                onProgress("Aguardando NX620v reiniciar na v$dstLabel…")
                continue
            }
            _state.update { it.copy(routerUpdateStatus = st) }
            val liveCode = AppUpdater.parseVersionCode(st.currentVersion)
            if (liveCode >= targetVersionCode) {
                return ensurePhoneServerUpdatedIfInstalled(onProgress)
            }
            if (st.error.isNotBlank() && !st.applying) {
                return Result.failure(IllegalStateException("Falha na atualização do NX620v: ${st.error}"))
            }
            val stageText = when (st.stage.lowercase(Locale.US)) {
                "downloading" -> "Baixando v$dstLabel no NX620v…"
                "verifying" -> "Verificando SHA-256 no NX620v…"
                "installing", "restarting" -> "Aplicando e reiniciando NX620v…"
                else -> if (sawRestart) "Reconectando ao NX620v…" else "Atualizando suíte no NX620v…"
            }
            onProgress(stageText)
        }
        return Result.failure(
            IllegalStateException("Tempo esgotado aguardando o NX620v subir na v$targetVersionName. Verifique a conexão do roteador e tente novamente."),
        )
    }

    /**
     * Etapa intermediária da cadeia Suíte → Telefone → App:
     * se o servidor de Telefone já estiver instalado no roteador e desatualizado,
     * dispara a atualização e aguarda a conclusão antes de prosseguir para o APK.
     */
    private suspend fun ensurePhoneServerUpdatedIfInstalled(
        onProgress: (String) -> Unit,
    ): Result<Unit> {
        val initial = runCatchingNonCancel {
            withContext(Dispatchers.IO) { remoteGateway.getPhoneStatus("pt") }
        }.getOrNull() ?: return Result.success(Unit)
        _state.update { it.copy(phoneStatus = initial) }
        if (initial.installed.isBlank() || !initial.outdated) {
            return Result.success(Unit)
        }

        val fromVer = initial.installed
        val toVer = initial.available.ifBlank { "nova versão" }
        onProgress("Atualizando servidor de Telefone ($fromVer → $toVer)…")
        if (!initial.installing) {
            val trigger = runCatchingNonCancel {
                withContext(Dispatchers.IO) {
                    remoteGateway.installPhone(part = "phone", accept = true, lang = "pt")
                }
            }
            trigger.onSuccess { st -> _state.update { it.copy(phoneStatus = st) } }
            trigger.onFailure { err ->
                return Result.failure(
                    IllegalStateException("Falha ao iniciar atualização do servidor de Telefone: ${err.message}"),
                )
            }
        }

        val deadlineMs = System.currentTimeMillis() + 120_000L
        while (System.currentTimeMillis() < deadlineMs) {
            delay(2_000L)
            val st = runCatchingNonCancel {
                withContext(Dispatchers.IO) { remoteGateway.getPhoneStatus("pt") }
            }.getOrNull() ?: continue
            _state.update { it.copy(phoneStatus = st) }
            if (!st.installing) {
                if (st.installError.isNotBlank()) {
                    return Result.failure(
                        IllegalStateException("Falha ao atualizar o servidor de Telefone: ${st.installError}"),
                    )
                }
                if (!st.outdated) {
                    onProgress("Servidor de Telefone atualizado (${st.installed.ifBlank { toVer }})!")
                    return Result.success(Unit)
                }
                return Result.failure(
                    IllegalStateException("O servidor de Telefone permaneceu em ${st.installed.ifBlank { fromVer }} após a atualização."),
                )
            }
            val pct = if (st.total > 0L) ((st.got * 100L) / st.total).coerceIn(0L, 100L) else null
            val msg = if (pct != null) {
                "Atualizando servidor de Telefone ($fromVer → $toVer)… $pct%"
            } else {
                "Atualizando servidor de Telefone ($fromVer → $toVer)…"
            }
            onProgress(msg)
        }
        return Result.failure(
            IllegalStateException("Tempo esgotado aguardando a atualização do servidor de Telefone no NX620v."),
        )
    }

    fun runCompulsoryRouterSync() {
        if (_state.value.compulsoryRouterUpdateActive) return
        viewModelScope.launch {
            _state.update {
                it.copy(
                    compulsoryRouterUpdateActive = true,
                    compulsoryRouterUpdateError = null,
                    compulsoryRouterUpdateStage = "Iniciando atualização obrigatória da suíte no NX620v…",
                )
            }
            val res = ensureRouterUpdatedTo(
                targetVersionCode = BuildConfig.VERSION_CODE,
                targetVersionName = BuildConfig.VERSION_NAME,
                requireConnected = true,
            ) { msg ->
                _state.update { it.copy(compulsoryRouterUpdateStage = msg) }
            }
            res.onSuccess {
                _state.update {
                    it.copy(
                        compulsoryRouterUpdateActive = false,
                        compulsoryRouterUpdateStage = "",
                        compulsoryRouterUpdateError = null,
                        snackbarMessage = "Suíte no NX620v atualizada para v${BuildConfig.VERSION_NAME}!",
                    )
                }
                startPolling()
            }.onFailure { err ->
                _state.update {
                    it.copy(
                        compulsoryRouterUpdateActive = false,
                        compulsoryRouterUpdateStage = "",
                        compulsoryRouterUpdateError = err.message ?: "Falha ao atualizar o NX620v",
                    )
                }
            }
        }
    }

    fun checkForAppUpdates(manual: Boolean = true) {
        if (otaCheckJob?.isActive == true) return
        otaCheckJob = viewModelScope.launch {
            if (manual) _state.update { it.copy(updateStatus = UpdateStatus.Checking) }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { appUpdater.checkForUpdate() } }
            res.onSuccess { rel ->
                if (rel != null) {
                    _state.update { it.copy(updateStatus = UpdateStatus.Available(rel)) }
                    if (_state.value.autoDownloadUpdates && !manual) downloadAndStageUpdate(rel)
                } else if (manual) {
                    _state.update {
                        it.copy(
                            updateStatus = UpdateStatus.UpToDate(System.currentTimeMillis()),
                            snackbarMessage = "Você já está na versão mais recente.",
                        )
                    }
                }
            }.onFailure { err ->
                if (manual) {
                    _state.update {
                        it.copy(updateStatus = UpdateStatus.Error("Erro ao verificar atualizações: ${err.message}"))
                    }
                }
            }
        }
    }

    fun downloadAndStageUpdate(release: UpdateRelease) {
        if (otaDownloadJob?.isActive == true) return
        otaDownloadJob = viewModelScope.launch {
            val routerSync = ensureRouterUpdatedTo(
                targetVersionCode = release.versionCode,
                targetVersionName = release.versionName,
                requireConnected = false,
            ) { msg ->
                _state.update { it.copy(updateStatus = UpdateStatus.UpdatingRouter(release, msg)) }
            }
            if (routerSync.isFailure) {
                val err = routerSync.exceptionOrNull()
                _state.update {
                    it.copy(updateStatus = UpdateStatus.Error(err?.message ?: "Atualize a suíte no NX620v antes do app.", release))
                }
                return@launch
            }
            _state.update { it.copy(updateStatus = UpdateStatus.Downloading(release, 0L, release.apkSize)) }
            val res = runCatchingNonCancel {
                withContext(Dispatchers.IO) {
                    appUpdater.downloadAndStage(release) { st -> _state.update { it.copy(updateStatus = st) } }
                }
            }
            res.onSuccess { sessionId ->
                _state.update { it.copy(updateStatus = UpdateStatus.ReadyToInstall(release, sessionId)) }
            }.onFailure { err ->
                _state.update {
                    it.copy(updateStatus = UpdateStatus.Error(err.message ?: "Falha ao preparar atualização", release))
                }
            }
        }
    }

    fun commitStagedUpdate(release: UpdateRelease, sessionId: Int) {
        viewModelScope.launch {
            val routerSync = ensureRouterUpdatedTo(
                targetVersionCode = release.versionCode,
                targetVersionName = release.versionName,
                requireConnected = false,
            ) { msg ->
                _state.update { it.copy(updateStatus = UpdateStatus.UpdatingRouter(release, msg)) }
            }
            if (routerSync.isFailure) {
                val err = routerSync.exceptionOrNull()
                _state.update {
                    it.copy(updateStatus = UpdateStatus.Error(err?.message ?: "Atualize a suíte no NX620v antes de instalar o app.", release))
                }
                return@launch
            }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { appUpdater.commitSession(sessionId) } }
            res.onFailure { err ->
                _state.update {
                    it.copy(updateStatus = UpdateStatus.Error("Erro ao iniciar instalador: ${err.message}", release))
                }
            }
        }
    }

    // --- Boot-All Reapply, Quick Fan, RF Sessions & Mapa Anatel ---

    private var anatelSyncPollJob: Job? = null
    private var anatelDiagJob: Job? = null
    @Volatile
    private var anatelDiagOwned: Boolean = false

    fun toggleAllBootReapply() {
        val next = !_state.value.telemetry.bootAll.allEnabled
        runAction("Reaplicação pós-boot") { remoteGateway.toggleAllBootReapply(next) }
    }

    fun setQuickFan(modeOrGear: String) {
        runAction("Cooler") { remoteGateway.setQuickFan(modeOrGear) }
    }

    fun refreshSessions() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.getSessions() } }
                .onSuccess { (recId, list) ->
                    _state.update { it.copy(recordingSessionId = recId, sessions = list) }
                }
        }
    }

    fun startRecordingSession(name: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.startSession(name) } }
                res.onSuccess { (recId, list) ->
                    _state.update {
                        it.copy(
                            recordingSessionId = recId,
                            sessions = list,
                            snackbarMessage = "Gravação de sessão RF iniciada (#${recId ?: ""})",
                        )
                    }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao iniciar gravação: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun stopRecordingSession() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.stopSession() } }
                res.onSuccess { (_, list) ->
                    _state.update {
                        it.copy(
                            recordingSessionId = null,
                            sessions = list,
                            snackbarMessage = "Sessão RF salva com sucesso.",
                        )
                    }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao parar gravação: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun deleteSession(id: Int) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.deleteSession(id) } }
                .onSuccess { (recId, list) ->
                    _state.update {
                        it.copy(
                            recordingSessionId = recId,
                            sessions = list,
                            snackbarMessage = "Sessão #$id removida.",
                        )
                    }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao remover sessão: ${err.message}") }
                }
        }
    }

    fun sessionExportUrl(id: Int, fmt: String): String = remoteGateway.sessionExportUrl(id, fmt)

    fun refreshAnatelAll() {
        viewModelScope.launch {
            _state.update { it.copy(anatelBusy = true) }
            try {
                // Load local phone SQLite cache into RAM (zero NX620v CPU / flash load)
                val localSt = localAnatelStore.loadIntoMemory()
                _state.update { it.copy(anatelStatus = localSt) }
                if (hasLocalNetworkAccess() && _state.value.connected) {
                    val coordsRes = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.getAntennaCoords() } }
                    coordsRes.onSuccess { (lat, lon) ->
                        _state.update { it.copy(antennaLat = lat, antennaLon = lon) }
                    }
                }
            } finally {
                _state.update { it.copy(anatelBusy = false) }
            }
        }
    }

    fun startAnatelSync(uf: String) {
        viewModelScope.launch {
            if (_state.value.anatelStatus.sync.running) return@launch
            _state.update { it.copy(anatelBusy = true) }
            try {
                val st = localAnatelStore.syncFromGitHub(uf) { sync ->
                    _state.update { it.copy(anatelStatus = it.anatelStatus.copy(sync = sync)) }
                }
                _state.update {
                    it.copy(
                        anatelStatus = st.copy(
                            sync = it.anatelStatus.sync.copy(running = false, progress = 100, error = ""),
                        ),
                        snackbarMessage = "Base Anatel salva localmente (${st.totalSites} ERBs, ${st.seiSites} SEI).",
                    )
                }
            } catch (err: Throwable) {
                val msg = err.message ?: "Erro ao sincronizar base Anatel"
                _state.update {
                    it.copy(
                        anatelStatus = it.anatelStatus.copy(
                            sync = it.anatelStatus.sync.copy(running = false, phase = "Erro", error = msg),
                        ),
                        snackbarMessage = "Erro Anatel: $msg",
                    )
                }
            } finally {
                _state.update { it.copy(anatelBusy = false) }
            }
        }
    }

    fun clearLocalAnatel() {
        viewModelScope.launch {
            localAnatelStore.clearAll()
            _state.update {
                it.copy(
                    anatelStatus = AnatelStatus(),
                    anatelSites = emptyList(),
                    anatelClusters = emptyList(),
                    anatelInViewCount = 0,
                    snackbarMessage = "Cache local Anatel limpo.",
                )
            }
        }
    }

    suspend fun getAnatelSitesByIds(ids: List<Long>): List<AnatelSite> =
        localAnatelStore.getSitesByIds(ids)

    fun setAnatelAutoDiagTa(enabled: Boolean) {
        _state.update {
            it.copy(
                anatelAutoDiagTa = enabled,
                anatelDiagMode = if (enabled) it.anatelDiagMode else "off",
                anatelLiveTa = if (enabled) it.anatelLiveTa else null,
            )
        }
        if (!enabled) stopAnatelAutoTa()
    }

    fun setAnatelAutoEstimate(enabled: Boolean) {
        _state.update {
            it.copy(
                anatelAutoEstimate = enabled,
                anatelEstimatedTowers = if (enabled) it.anatelEstimatedTowers else emptyList(),
            )
        }
    }

    suspend fun estimateAnatelServingTowers(
        lat: Double,
        lon: Double,
        taDistanceM: Double? = null,
    ): List<EstimatedTower> {
        val tel = _state.value.telemetry
        val srv = tel.serving
        val ca = tel.ca
        val op = srv?.operator.orEmpty()
        val tech = srv?.ratName?.takeIf { it.isNotBlank() && it != "-" }
            ?: tel.ratActiveName.takeIf { it.isNotBlank() && it != "-" }
            ?: tel.techBadge
        val band = srv?.band?.takeIf { it.isNotBlank() && it != "-" }
            ?: ca.rfBand.orEmpty()
        val badgeUp = tel.techBadge.uppercase(java.util.Locale.US)
        val isEndc = ca.isEndc || "NSA" in badgeUp
        val isNrTech = "5G" in tech.uppercase(java.util.Locale.US) || "NR" in tech.uppercase(java.util.Locale.US) || "5G" in badgeUp
        val nrMode = if (isNrTech) (if (isEndc) "NSA" else "SA") else ""

        val carriers = ArrayList<ActiveCarrierObs>(ca.carriers.size + 1)
        for (c in ca.carriers) {
            if (c.band.isBlank()) continue
            carriers.add(
                ActiveCarrierObs(
                    tech = c.tech.ifBlank { tech },
                    band = c.band,
                    freqMhz = c.freqMhz,
                    bwMhz = c.dlBwMhz,
                ),
            )
        }
        if (!ca.anchorBand.isNullOrBlank()) {
            carriers.add(ActiveCarrierObs(tech = "LTE", band = ca.anchorBand, bwMhz = ca.anchorBwMhz))
        }

        val bf = _state.value.anatelLiveTa
        val hasCsi = bf != null && bf.nrAvailable && (bf.csiCount10s > 0 || bf.precoder != null)
        val beamPorts = if (hasCsi) bf.panel?.ports?.takeIf { it > 0 } else null
        val beamMassive = (beamPorts ?: 0) >= 16
        val plDb = (bf?.pathLossDb ?: srv?.pathLossDb ?: ca.pathLossDb)?.toDouble()

        val rsrpDbm = srv?.rsrp
        val primaryFreqMhz = srv?.freqMhz
        var strongSameFreqNeighborDeltaDb: Double? = null
        if (rsrpDbm != null) {
            val srvArfcn = srv.arfcn
            for (cell in tel.cells) {
                if (cell.isServing) continue
                val nRsrp = cell.rsrp ?: continue
                val sameArfcn = srvArfcn != null && cell.arfcn != null && cell.arfcn == srvArfcn
                val sameFreq = primaryFreqMhz != null && cell.freqMhz != null && kotlin.math.abs(cell.freqMhz - primaryFreqMhz) <= 2.0
                if (!sameArfcn && !sameFreq) continue
                val delta = rsrpDbm - nRsrp
                if (delta in -15.0..12.0 && (strongSameFreqNeighborDeltaDb == null || delta < strongSameFreqNeighborDeltaDb)) {
                    strongSameFreqNeighborDeltaDb = delta
                }
            }
        }

        val obs = ServingRfObservation(
            operator = op,
            tech = tech,
            nrMode = nrMode,
            primaryBand = band,
            primaryFreqMhz = primaryFreqMhz,
            primaryBwMhz = srv?.dlBwMhz,
            carriers = carriers,
            taDistanceM = taDistanceM,
            taTech = bf?.taTech ?: srv?.taTech ?: tech,
            taScsKhz = bf?.taScsKhz ?: srv?.taScsKhz ?: srv?.scsKhz ?: ca.scsKhz,
            pathLossDb = plDb,
            rsrpDbm = rsrpDbm,
            beamPorts = beamPorts,
            beamMassiveMimo = beamMassive,
            servingRi = srv?.ri ?: ca.ri,
            strongSameFreqNeighborDeltaDb = strongSameFreqNeighborDeltaDb,
        )
        val towers = localAnatelStore.estimateServingTowers(
            userLat = lat,
            userLon = lon,
            operator = op,
            tech = tech,
            band = band,
            radiusKm = 15.0,
            taDistanceM = taDistanceM,
            beamMassiveMimo = beamMassive,
            obsOverride = obs,
        )
        _state.update { it.copy(anatelEstimatedTowers = towers) }
        return towers
    }

    fun startAnatelAutoTa() {
        if (!_state.value.anatelAutoDiagTa || !hasLocalNetworkAccess() || !_state.value.connected) return
        if (anatelDiagJob?.isActive == true) return
        anatelDiagJob = viewModelScope.launch {
            _state.update { it.copy(anatelDiagMode = "starting") }
            try {
                val alreadyRunning = withContext(Dispatchers.IO) { remoteGateway.getDiagStreamRunning() }
                if (alreadyRunning) {
                    anatelDiagOwned = false
                    _state.update { it.copy(anatelDiagMode = "manual") }
                } else {
                    withContext(Dispatchers.IO) { remoteGateway.setDiagStream(enabled = true, port = 10001) }
                    anatelDiagOwned = true
                    _state.update { it.copy(anatelDiagMode = "auto") }
                }
                while (true) {
                    runCatchingNonCancel {
                        withContext(Dispatchers.IO) { remoteGateway.getBeamforming(active = true) }
                    }.onSuccess { snap ->
                        val hasTa = snap.timingAdvance != null || snap.taDistanceM != null
                        val hasBeam = snap.nrAvailable && (snap.csiCount10s > 0 || snap.precoder != null) && (snap.panel?.ports ?: 0) > 0
                        if (hasTa || hasBeam || snap.pathLossDb != null || snap.taMacEvents > 0) {
                            _state.update { cur ->
                                val prev = cur.anatelLiveTa
                                val merged = if (prev == null) {
                                    snap
                                } else {
                                    snap.copy(
                                        timingAdvance = snap.timingAdvance ?: prev.timingAdvance,
                                        taDistanceM = snap.taDistanceM ?: prev.taDistanceM,
                                        taSource = snap.taSource ?: prev.taSource,
                                        taTech = snap.taTech ?: prev.taTech,
                                        taScsKhz = snap.taScsKhz ?: prev.taScsKhz,
                                        taUpdatedAt = snap.taUpdatedAt ?: prev.taUpdatedAt,
                                        pathLossDb = snap.pathLossDb ?: prev.pathLossDb,
                                        panel = if (hasBeam) snap.panel else prev.panel,
                                        csiCount10s = if (hasBeam) snap.csiCount10s else prev.csiCount10s,
                                        precoder = if (hasBeam) snap.precoder else prev.precoder,
                                    )
                                }
                                cur.copy(anatelLiveTa = merged)
                            }
                        }
                    }
                    delay(2500L)
                }
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (_: Throwable) {
                _state.update { it.copy(anatelDiagMode = "error") }
            }
        }
    }

    fun stopAnatelAutoTa() {
        anatelDiagJob?.cancel()
        anatelDiagJob = null
        val owned = anatelDiagOwned
        anatelDiagOwned = false
        _state.update { it.copy(anatelDiagMode = "off") }
        if (!hasLocalNetworkAccess() || !_state.value.connected) return
        viewModelScope.launch(Dispatchers.IO) {
            runCatching { remoteGateway.stopBeamforming() }
            if (owned) {
                runCatching { remoteGateway.setDiagStream(enabled = false, port = 10001, ifNoClients = true) }
            }
        }
    }

    fun forceCaptureTaNow() {
        if (_state.value.anatelForcingTa || !hasLocalNetworkAccess() || !_state.value.connected) return
        viewModelScope.launch {
            _state.update { it.copy(anatelForcingTa = true) }
            var startedTempDiag = false
            try {
                val running = withContext(Dispatchers.IO) { remoteGateway.getDiagStreamRunning() }
                if (!running) {
                    withContext(Dispatchers.IO) { remoteGateway.setDiagStream(enabled = true, port = 10001) }
                    if (_state.value.anatelAutoDiagTa) {
                        anatelDiagOwned = true
                        _state.update { it.copy(anatelDiagMode = "auto") }
                    } else {
                        startedTempDiag = true
                    }
                }
                val prev = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.getBeamforming(active = true) }
                }.getOrNull()
                val prevTs = prev?.taUpdatedAt ?: 0L

                _state.update { it.copy(snackbarMessage = "Reconectando rádio celular (CFUN 4→1) para capturar RACH TA…") }
                withContext(Dispatchers.IO) { remoteGateway.cycleRadio() }

                var captured: BeamformingSnapshot? = null
                for (attempt in 0 until 18) {
                    delay(1200L)
                    val snap = runCatchingNonCancel {
                        withContext(Dispatchers.IO) { remoteGateway.getBeamforming(active = true) }
                    }.getOrNull() ?: continue
                    val curTs = snap.taUpdatedAt ?: 0L
                    if ((snap.timingAdvance != null || snap.taDistanceM != null) && curTs > prevTs) {
                        captured = snap
                        break
                    }
                }
                if (captured != null) {
                    val distStr = captured.taDistanceM?.let { "${it.roundToInt()} m" } ?: "?"
                    val srcStr = captured.taSource?.takeIf { it.isNotBlank() }?.let { " · $it" }.orEmpty()
                    _state.update {
                        it.copy(
                            anatelLiveTa = captured,
                            snackbarMessage = "TA capturado: ${captured.timingAdvance ?: "?"} ($distStr)$srcStr",
                        )
                    }
                    refreshTelemetryNow(includeExtraRf = false)
                } else {
                    _state.update {
                        it.copy(snackbarMessage = "Reconexão concluída, mas o RACH TA ainda não foi recebido. Mantenha Auto TA ativo e tente novamente.")
                    }
                }
            } catch (err: Throwable) {
                _state.update { it.copy(snackbarMessage = "Falha ao obter TA: ${err.message ?: "erro desconhecido"}") }
            } finally {
                if (startedTempDiag) {
                    withContext(Dispatchers.IO) {
                        runCatching { remoteGateway.stopBeamforming() }
                        runCatching { remoteGateway.setDiagStream(enabled = false, port = 10001, ifNoClients = true) }
                    }
                }
                _state.update { it.copy(anatelForcingTa = false) }
            }
        }
    }

    fun saveAntennaCoordsAndSearch(lat: String, lon: String, radiusKm: Double = 10.0) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(anatelBusy = true) }
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.saveAntennaCoords(lat, lon) }
                }
                res.onSuccess {
                    _state.update {
                        it.copy(
                            antennaLat = lat.trim(),
                            antennaLon = lon.trim(),
                            snackbarMessage = "Coordenadas da antena salvas no roteador.",
                        )
                    }
                    refreshTelemetryNow(includeExtraRf = false)
                    searchAnatelSites(radiusKm = radiusKm)
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao salvar coordenadas: ${err.message}") }
                }
            } finally {
                _state.update { it.copy(anatelBusy = false) }
            }
        }
    }

    fun saveAntennaCoords(lat: String, lon: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            runCatchingNonCancel {
                withContext(Dispatchers.IO) { remoteGateway.saveAntennaCoords(lat, lon) }
            }.onSuccess {
                _state.update {
                    it.copy(
                        antennaLat = lat.trim(),
                        antennaLon = lon.trim(),
                        snackbarMessage = "Coordenadas da antena salvas no roteador.",
                    )
                }
                refreshTelemetryNow(includeExtraRf = false)
            }.onFailure { err ->
                _state.update { it.copy(snackbarMessage = "Erro ao salvar coordenadas: ${err.message}") }
            }
        }
    }

    fun loadAnatelViewport(
        south: Double,
        north: Double,
        west: Double,
        east: Double,
        zoom: Double,
        operator: String = "",
        tech: String = "",
        band: String = "",
        massiveMimo: Boolean = false,
        showSei: Boolean = true,
        seiOnly: Boolean = false,
    ) {
        viewModelScope.launch {
            val res = withContext(Dispatchers.Default) {
                localAnatelStore.queryViewport(
                    south = south, north = north, west = west, east = east, zoom = zoom,
                    operator = operator, tech = tech, band = band,
                    massiveMimo = massiveMimo, showSei = showSei, seiOnly = seiOnly,
                )
            }
            when (res) {
                is LocalAnatelStore.ViewportResult.Clusters -> _state.update {
                    it.copy(anatelClusters = res.items, anatelSites = emptyList(), anatelInViewCount = res.total)
                }
                is LocalAnatelStore.ViewportResult.Pins -> _state.update {
                    it.copy(anatelSites = res.items, anatelClusters = emptyList(), anatelInViewCount = res.total)
                }
            }
        }
    }

    suspend fun searchAnatelSitesSuspend(
        operator: String = "",
        tech: String = "",
        band: String = "",
        search: String = "",
        massiveMimo: Boolean = false,
        showSei: Boolean = true,
        seiOnly: Boolean = false,
        limit: Int = 50,
    ): List<AnatelSite> = localAnatelStore.searchSites(
        query = search,
        operator = operator,
        tech = tech,
        band = band,
        massiveMimo = massiveMimo,
        showSei = showSei,
        seiOnly = seiOnly,
        limit = limit,
    )

    fun searchAnatelSites(
        operator: String = "",
        tech: String = "",
        band: String = "",
        search: String = "",
        massiveMimo: Boolean = false,
        showSei: Boolean = true,
        seiOnly: Boolean = false,
        radiusKm: Double = 10.0,
    ) {
        viewModelScope.launch {
            val list = localAnatelStore.searchSites(
                query = search,
                operator = operator,
                tech = tech,
                band = band,
                massiveMimo = massiveMimo,
                showSei = showSei,
                seiOnly = seiOnly,
            )
            _state.update { it.copy(anatelSites = list, anatelInViewCount = list.size) }
        }
    }

    // --- WireGuard VPN ---

    fun notifyMessage(msg: String) {
        _state.update { it.copy(snackbarMessage = msg) }
    }

    fun dismissWireguardExport() {
        _state.update { it.copy(wgExportModal = null) }
    }

    fun refreshWireguard() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.getWireguardStatus() } }
                .onSuccess { st -> _state.update { it.copy(wireguard = st) } }
                .onFailure { err -> _state.update { it.copy(snackbarMessage = "WireGuard: ${err.message}") } }
        }
    }

    fun saveWireguardServer(
        enabled: Boolean,
        listenPort: Int,
        addressV4: String,
        addressV6: String,
        dns: String,
        mtu: Int,
        endpoint: String,
        allowPanelAccess: Boolean,
    ) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) {
                        remoteGateway.updateWireguardServer(
                            enabled = enabled,
                            listenPort = listenPort,
                            addressV4 = addressV4,
                            addressV6 = addressV6,
                            dns = dns,
                            mtu = mtu,
                            endpoint = endpoint,
                            allowPanelAccess = allowPanelAccess,
                        )
                    }
                }
                res.onSuccess { st ->
                    _state.update { it.copy(wireguard = st, snackbarMessage = "Servidor WireGuard atualizado.") }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro WireGuard: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun addWireguardPeer(name: String, accessMode: String, usePsk: Boolean, allowPanelAccess: Boolean? = null) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.addWireguardPeer(name, accessMode, usePsk, allowPanelAccess) }
                }
                res.onSuccess { (st, exp) ->
                    _state.update {
                        it.copy(
                            wireguard = st,
                            wgExportModal = exp,
                            snackbarMessage = "Peer '$name' criado com chaves X25519.",
                        )
                    }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao criar peer: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun toggleWireguardPeer(id: String, enabled: Boolean) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.updateWireguardPeer(id, enabled = enabled) }
                }
                res.onSuccess { st -> _state.update { it.copy(wireguard = st) } }
                    .onFailure { err -> _state.update { it.copy(snackbarMessage = "Erro peer: ${err.message}") } }
            } finally {
                endBusy()
            }
        }
    }

    fun toggleWireguardPeerPanelAccess(id: String, name: String, allow: Boolean) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.updateWireguardPeer(id, allowPanelAccess = allow) }
                }
                res.onSuccess { st ->
                    _state.update {
                        it.copy(
                            wireguard = st,
                            snackbarMessage = if (allow) {
                                "Acesso ao painel (:8620) liberado para $name."
                            } else {
                                "Acesso ao painel (:8620) bloqueado para $name."
                            },
                        )
                    }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro permissão do peer: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun deleteWireguardPeer(id: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.deleteWireguardPeer(id) }
                }
                res.onSuccess { st ->
                    _state.update { it.copy(wireguard = st, snackbarMessage = "Peer removido.") }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao remover peer: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun exportWireguardPeer(id: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.exportWireguardPeer(id) }
                }
                res.onSuccess { exp -> _state.update { it.copy(wgExportModal = exp) } }
                    .onFailure { err -> _state.update { it.copy(snackbarMessage = "Erro ao exportar peer: ${err.message}") } }
            } finally {
                endBusy()
            }
        }
    }

    fun wipeWireguardPeerKey(id: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.wipeWireguardPeerKey(id) }
                }
                res.onSuccess { st ->
                    _state.update {
                        it.copy(
                            wireguard = st,
                            wgExportModal = null,
                            snackbarMessage = "Chave privada apagada do NX620v; túnel segue ativo.",
                        )
                    }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao apagar chave: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun saveWireguardClient(conf: String?, name: String, enabled: Boolean, mtu: Int, keepalive: Int) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.updateWireguardClient(conf, name, enabled, mtu, keepalive) }
                }
                res.onSuccess { st ->
                    _state.update {
                        it.copy(
                            wireguard = st,
                            snackbarMessage = if (enabled) "Cliente WireGuard conectado." else "Cliente WireGuard desconectado.",
                        )
                    }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro cliente WireGuard: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun deleteWireguardClient() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.deleteWireguardClient() }
                }
                res.onSuccess { st ->
                    _state.update { it.copy(wireguard = st, snackbarMessage = "Perfil cliente removido.") }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao remover cliente: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun saveWireguardClientProfile(
        id: String?,
        conf: String?,
        name: String,
        mtu: Int,
        keepalive: Int,
        blockIpv6Leak: Boolean,
        forceTunnelDns: Boolean,
        killSwitch: Boolean,
        requireTunnelInternet: Boolean = false,
        connect: Boolean,
        onDone: () -> Unit = {},
    ) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) {
                        remoteGateway.saveWireguardClientProfile(
                            id = id,
                            conf = conf,
                            name = name,
                            mtu = mtu,
                            keepalive = keepalive,
                            blockIpv6Leak = blockIpv6Leak,
                            forceTunnelDns = forceTunnelDns,
                            killSwitch = killSwitch,
                            requireTunnelInternet = requireTunnelInternet,
                            connect = connect,
                        )
                    }
                }
                res.onSuccess { st ->
                    _state.update {
                        it.copy(
                            wireguard = st,
                            snackbarMessage = if (connect) "Cliente WireGuard conectado." else "Perfil cliente salvo.",
                        )
                    }
                    onDone()
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro perfil WireGuard: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun connectWireguardClientProfile(id: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.connectWireguardClientProfile(id) }
                }
                res.onSuccess { st ->
                    _state.update { it.copy(wireguard = st, snackbarMessage = "Cliente WireGuard conectado.") }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao conectar VPN: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun enrollWireguardWarp(
        name: String,
        licenseKey: String,
        mtu: Int,
        endpointMode: String,
        ipv4Only: Boolean,
        connect: Boolean,
        bootReapply: Boolean?,
        onDone: () -> Unit = {},
    ) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) {
                        remoteGateway.enrollWireguardWarp(
                            name = name,
                            licenseKey = licenseKey,
                            mtu = mtu,
                            endpointMode = endpointMode,
                            ipv4Only = ipv4Only,
                            connect = connect,
                            bootReapply = bootReapply,
                        )
                    }
                }
                res.onSuccess { (st, msg) ->
                    _state.update { it.copy(wireguard = st, snackbarMessage = msg) }
                    onDone()
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro Cloudflare WARP: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun disconnectWireguardClient() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.disconnectWireguardClient() }
                }
                res.onSuccess { st ->
                    _state.update { it.copy(wireguard = st, snackbarMessage = "Cliente WireGuard desconectado.") }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao desconectar VPN: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun deleteWireguardClientProfile(id: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.deleteWireguardClientProfile(id) }
                }
                res.onSuccess { st ->
                    _state.update { it.copy(wireguard = st, snackbarMessage = "Perfil cliente removido.") }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao remover perfil: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun setWireguardBootReapply(enabled: Boolean) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.setWireguardBootReapply(enabled) }
                }
                res.onSuccess { st ->
                    _state.update {
                        it.copy(
                            wireguard = st,
                            snackbarMessage = if (enabled) "WireGuard no boot ativado." else "WireGuard no boot desativado.",
                        )
                    }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro boot WireGuard: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    private fun sanitizeWireguardConfFilename(filename: String): String {
        val base = filename.removeSuffix(".conf").lowercase()
            .replace(Regex("\\s+"), "-")
            .replace(Regex("[^a-z0-9_.-]"), "")
            .trim('-', '_', '.')
        val stem = (if (base.isEmpty()) "nx-wg" else base).take(15).trimEnd('-', '_', '.')
        return "${stem.ifEmpty { "nx-wg" }}.conf"
    }

    fun exportWireguardToApp(context: Context, filename: String, conf: String) {
        viewModelScope.launch(Dispatchers.IO) {
            runCatching {
                val safeName = sanitizeWireguardConfFilename(filename)
                // 1) Cache file for FileProvider (direct ACTION_VIEW clients such as WG Tunnel)
                val cacheDir = File(context.cacheDir, "reports").apply { mkdirs() }
                val cacheFile = File(cacheDir, safeName)
                cacheFile.writeText(conf, Charsets.UTF_8)
                val contentUri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", cacheFile)

                // 2) Save directly to public Downloads/ (zero permission on Android 10+)
                var savedToDownloads = false
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    val resolver = context.contentResolver
                    // Remove stale duplicate with same display name in Downloads owned by this app
                    runCatching {
                        resolver.delete(
                            MediaStore.Downloads.EXTERNAL_CONTENT_URI,
                            "${MediaStore.MediaColumns.DISPLAY_NAME} = ?",
                            arrayOf(safeName),
                        )
                    }
                    val values = ContentValues().apply {
                        put(MediaStore.MediaColumns.DISPLAY_NAME, safeName)
                        put(MediaStore.MediaColumns.MIME_TYPE, "application/octet-stream")
                        put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
                    }
                    val dlUri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                    if (dlUri != null) {
                        resolver.openOutputStream(dlUri)?.use { it.write(conf.toByteArray(Charsets.UTF_8)) }
                        savedToDownloads = true
                    }
                } else {
                    @Suppress("DEPRECATION")
                    val dlDir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)
                    if (dlDir != null && (dlDir.exists() || dlDir.mkdirs())) {
                        File(dlDir, safeName).writeText(conf, Charsets.UTF_8)
                        savedToDownloads = true
                    }
                }

                val pm = context.packageManager

                // 3) If a WireGuard client supports direct ACTION_VIEW for .conf (e.g. WG Tunnel), open it directly
                val viewIntent = Intent(Intent.ACTION_VIEW).apply {
                    setDataAndType(contentUri, "application/x-wireguard-config")
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                val directHandler = pm.resolveActivity(viewIntent, 0)
                if (directHandler != null) {
                    withContext(Dispatchers.Main) {
                        context.startActivity(viewIntent)
                    }
                    _state.update { it.copy(snackbarMessage = "Abrindo $safeName no cliente WireGuard...") }
                    return@runCatching
                }

                // 4) Official WireGuard Android does not register ACTION_VIEW/SEND; launch it with file already in Downloads/
                val officialLaunch = pm.getLaunchIntentForPackage("com.wireguard.android")?.apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                if (officialLaunch != null) {
                    withContext(Dispatchers.Main) {
                        Toast.makeText(
                            context.applicationContext,
                            "Salvo em Downloads/$safeName — toque em + → Importar de arquivo",
                            Toast.LENGTH_LONG,
                        ).show()
                        context.startActivity(officialLaunch)
                    }
                    _state.update {
                        it.copy(snackbarMessage = "Salvo em Downloads/$safeName · WireGuard aberto para importar")
                    }
                    return@runCatching
                }

                // 5) Fallback: file saved in Downloads, notify user
                _state.update {
                    it.copy(
                        snackbarMessage = if (savedToDownloads) {
                            "Salvo em Downloads/$safeName. Instale o app WireGuard e importe o arquivo."
                        } else {
                            "Use Compartilhar .conf para enviar $safeName ao WireGuard."
                        },
                    )
                }
            }.onFailure { err ->
                _state.update { it.copy(snackbarMessage = "Falha ao exportar para WireGuard: ${err.message}") }
            }
        }
    }

    fun shareWireguardConf(context: Context, filename: String, conf: String) {
        viewModelScope.launch(Dispatchers.IO) {
            runCatching {
                val safeName = sanitizeWireguardConfFilename(filename)
                val dir = File(context.cacheDir, "reports").apply { mkdirs() }
                val f = File(dir, safeName)
                f.writeText(conf, Charsets.UTF_8)
                val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", f)
                val intent = Intent(Intent.ACTION_SEND).apply {
                    type = "application/octet-stream"
                    putExtra(Intent.EXTRA_STREAM, uri)
                    putExtra(Intent.EXTRA_SUBJECT, safeName)
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                }
                val chooser = Intent.createChooser(intent, "Compartilhar configuração WireGuard (.conf)")
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                context.startActivity(chooser)
            }.onFailure { err ->
                _state.update { it.copy(snackbarMessage = "Falha ao compartilhar .conf: ${err.message}") }
            }
        }
    }

    // --- DDNS Dinamico ---

    fun refreshDdns() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            runCatchingNonCancel {
                withContext(Dispatchers.IO) { remoteGateway.getDdnsStatus() }
            }.onSuccess { st ->
                _state.update { it.copy(ddns = st) }
            }.onFailure { err ->
                _state.update { it.copy(snackbarMessage = "Erro ao carregar DDNS: ${err.message}") }
            }
        }
    }

    fun saveDdnsProfile(
        id: String?,
        provider: String,
        domain: String,
        ipMode: String,
        token: String,
        username: String,
        password: String,
        zoneId: String,
        serverUrl: String,
        customUrl: String,
        useForWireGuard: Boolean,
        runTest: Boolean,
        onDone: () -> Unit = {},
    ) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) {
                        remoteGateway.saveDdnsProfile(
                            id = id,
                            provider = provider,
                            domain = domain,
                            ipMode = ipMode,
                            token = token,
                            username = username,
                            password = password,
                            zoneId = zoneId,
                            serverUrl = serverUrl,
                            customUrl = customUrl,
                            useForWireGuard = useForWireGuard,
                            runTest = runTest,
                        )
                    }
                }
                res.onSuccess { st ->
                    val msg = when {
                        st.testError.isNotBlank() -> "Perfil salvo, mas o teste falhou: ${st.testError}"
                        runTest -> "DDNS salvo, atualizado e DNS verificado."
                        else -> "Perfil DDNS salvo."
                    }
                    _state.update { it.copy(ddns = st, snackbarMessage = msg) }
                    onDone()
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao salvar DDNS: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun toggleDdnsEnabled(id: String, enabled: Boolean) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.toggleDdnsProfile(id, enabled) }
                }
                res.onSuccess { st -> _state.update { it.copy(ddns = st) } }
                    .onFailure { err -> _state.update { it.copy(snackbarMessage = "Erro DDNS: ${err.message}") } }
            } finally {
                endBusy()
            }
        }
    }

    fun forceUpdateDdns(id: String, label: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.forceUpdateDdns(id) }
                }
                res.onSuccess { st ->
                    val msg = if (st.lastActionOk == true) "DDNS $label atualizado."
                    else st.lastActionError.ifBlank { "Falha ao atualizar DDNS." }
                    _state.update { it.copy(ddns = st, snackbarMessage = msg) }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao atualizar DDNS: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun testDdns(id: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.testDdns(id) }
                }
                res.onSuccess { st ->
                    val msg = when {
                        st.lastDnsError.isNotBlank() -> "Falha na consulta DNS: ${st.lastDnsError}"
                        st.lastDnsMatches == true -> "Resolução DNS confere com o IP atual da WAN."
                        else -> "DNS resolveu IP diferente (propagação pode levar alguns segundos)."
                    }
                    _state.update { it.copy(ddns = st, snackbarMessage = msg) }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao testar DNS: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun setDefaultWireguardDdns(id: String, domain: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.setDefaultWireguardDdns(id) }
                }
                res.onSuccess { st ->
                    _state.update { it.copy(ddns = st, snackbarMessage = "$domain definido como padrão do WireGuard.") }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao definir padrão VPN: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    fun deleteDdnsProfile(id: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            beginBusy()
            try {
                val res = runCatchingNonCancel {
                    withContext(Dispatchers.IO) { remoteGateway.deleteDdnsProfile(id) }
                }
                res.onSuccess { st ->
                    _state.update { it.copy(ddns = st, snackbarMessage = "Perfil DDNS removido.") }
                }.onFailure { err ->
                    _state.update { it.copy(snackbarMessage = "Erro ao remover DDNS: ${err.message}") }
                }
            } finally {
                endBusy()
            }
        }
    }

    // --- Telefone (VoLTE / VoWiFi SIP) ---

    fun refreshPhone(includeLog: Boolean = false, silent: Boolean = false) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            if (!silent) _state.update { it.copy(phoneBusy = true) }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.getPhoneStatus("pt") } }
            res.onSuccess { st ->
                _state.update { it.copy(phoneStatus = st, phoneBusy = false) }
                if (includeLog && st.installed.isNotBlank()) {
                    loadPhoneLog(silent = true)
                }
            }.onFailure { err ->
                _state.update {
                    it.copy(
                        phoneBusy = false,
                        snackbarMessage = if (silent) it.snackbarMessage else (err.message ?: "Erro ao ler Telefone"),
                    )
                }
            }
        }
    }

    fun loadPhoneLog(silent: Boolean = false) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.getPhoneJournal("pt") } }
            res.onSuccess { j ->
                _state.update { it.copy(phoneJournal = j) }
            }.onFailure { err ->
                if (!silent) _state.update { it.copy(snackbarMessage = err.message ?: "Erro ao ler registro") }
            }
        }
    }

    fun clearPhoneLog() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(phoneBusy = true) }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.clearPhoneLog() } }
            res.onSuccess {
                _state.update { it.copy(phoneBusy = false, snackbarMessage = "Registro limpo.") }
                loadPhoneLog(silent = true)
            }.onFailure { err ->
                _state.update { it.copy(phoneBusy = false, snackbarMessage = err.message ?: "Erro ao limpar registro") }
            }
        }
    }

    fun loadPhoneAccount() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(phoneBusy = true) }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.getPhoneAccount() } }
            res.onSuccess { acc ->
                _state.update { it.copy(phoneBusy = false, phoneAccount = acc) }
            }.onFailure { err ->
                _state.update { it.copy(phoneBusy = false, snackbarMessage = err.message ?: "Erro ao obter conta SIP") }
            }
        }
    }

    fun hidePhoneAccount() {
        _state.update { it.copy(phoneAccount = null) }
    }

    fun loadPhoneLicense() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(phoneBusy = true) }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.getPhoneLicense() } }
            res.onSuccess { txt ->
                _state.update { it.copy(phoneBusy = false, phoneLicense = txt) }
            }.onFailure { err ->
                _state.update { it.copy(phoneBusy = false, snackbarMessage = err.message ?: "Erro ao ler licenças") }
            }
        }
    }

    fun dismissPhoneLicense() {
        _state.update { it.copy(phoneLicense = null) }
    }

    fun installPhone(part: String = "phone") {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(phoneBusy = true) }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.installPhone(part, true, "pt") } }
            res.onSuccess { st ->
                _state.update { it.copy(phoneStatus = st, phoneBusy = false) }
            }.onFailure { err ->
                _state.update { it.copy(phoneBusy = false, snackbarMessage = err.message ?: "Erro ao iniciar instalação") }
            }
        }
    }

    fun configurePhone(
        enabled: Boolean? = null,
        mode: String? = null,
        user: String? = null,
        password: String? = null,
        newPassword: Boolean? = null,
        port: Int? = null,
        areaCode: String? = null,
        maxCallMinutes: Int? = null,
        imsOff: Boolean? = null,
        doneMessage: String? = null,
        reloadAccountAfter: Boolean = false,
    ) {
        if (!hasLocalNetworkAccess()) return
        val body = buildJsonObject {
            if (enabled != null) put("enabled", JsonPrimitive(enabled))
            if (mode != null) put("mode", JsonPrimitive(mode))
            if (user != null) put("user", JsonPrimitive(user))
            if (password != null) put("password", JsonPrimitive(password))
            if (newPassword == true) put("new_password", JsonPrimitive(true))
            if (port != null) put("port", JsonPrimitive(port))
            if (areaCode != null) put("area_code", JsonPrimitive(areaCode))
            if (maxCallMinutes != null) put("max_call_minutes", JsonPrimitive(maxCallMinutes))
            if (imsOff != null) put("ims_off", JsonPrimitive(imsOff))
        }
        viewModelScope.launch {
            _state.update { it.copy(phoneBusy = true) }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.configurePhone(body, "pt") } }
            res.onSuccess { st ->
                _state.update {
                    it.copy(
                        phoneStatus = st,
                        phoneBusy = false,
                        snackbarMessage = doneMessage ?: it.snackbarMessage,
                    )
                }
                if (reloadAccountAfter || _state.value.phoneAccount != null) {
                    loadPhoneAccount()
                }
            }.onFailure { err ->
                _state.update { it.copy(phoneBusy = false, snackbarMessage = err.message ?: "Erro ao configurar Telefone") }
            }
        }
    }

    fun approvePhoneProfile(id: String, allow: Boolean?, doneMessage: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(phoneBusy = true) }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.approvePhoneProfile(id, allow, "pt") } }
            res.onSuccess { st ->
                _state.update { it.copy(phoneStatus = st, phoneBusy = false, snackbarMessage = doneMessage) }
            }.onFailure { err ->
                _state.update { it.copy(phoneBusy = false, snackbarMessage = err.message ?: "Erro ao atualizar perfil") }
            }
        }
    }

    fun restartPhoneLine() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(phoneBusy = true) }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.restartPhoneLine("pt") } }
            res.onSuccess { st ->
                _state.update { it.copy(phoneStatus = st, phoneBusy = false, snackbarMessage = "Reiniciando a linha.") }
            }.onFailure { err ->
                _state.update { it.copy(phoneBusy = false, snackbarMessage = err.message ?: "Erro ao reiniciar linha") }
            }
        }
    }

    fun removePhone(part: String = "phone", purge: Boolean = false) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(phoneBusy = true) }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.removePhone(part, purge, "pt") } }
            res.onSuccess { st ->
                _state.update {
                    it.copy(
                        phoneStatus = st,
                        phoneAccount = if (part == "phone") null else it.phoneAccount,
                        phoneJournal = if (part == "phone") null else it.phoneJournal,
                        phoneBusy = false,
                        snackbarMessage = "Componente removido.",
                    )
                }
            }.onFailure { err ->
                _state.update { it.copy(phoneBusy = false, snackbarMessage = err.message ?: "Erro ao remover componente") }
            }
        }
    }

    // --- Bot do Telegram ---

    fun refreshTelegram(silent: Boolean = false) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            if (!silent) _state.update { it.copy(telegramBusy = true) }
            val wasPairing = _state.value.telegramStatus.pairing != null
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.getTelegramStatus("pt") } }
            res.onSuccess { st ->
                val justLinked = wasPairing && st.pairing == null && st.configured && st.running
                _state.update {
                    it.copy(
                        telegramStatus = st,
                        telegramBusy = false,
                        snackbarMessage = if (justLinked) "Pronto: só você controla o bot." else it.snackbarMessage,
                    )
                }
            }.onFailure { err ->
                _state.update {
                    it.copy(
                        telegramBusy = false,
                        snackbarMessage = if (silent) it.snackbarMessage else (err.message ?: "Erro ao ler Bot Telegram"),
                    )
                }
            }
        }
    }

    fun setupTelegram(token: String) {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(telegramBusy = true) }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.setupTelegram(token, "pt") } }
            res.onSuccess { st ->
                _state.update { it.copy(telegramStatus = st, telegramBusy = false) }
            }.onFailure { err ->
                _state.update { it.copy(telegramBusy = false, snackbarMessage = err.message ?: "Erro ao vincular bot") }
            }
        }
    }

    fun cancelTelegramPairing() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(telegramBusy = true) }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.cancelTelegramPairing("pt") } }
            res.onSuccess { st ->
                _state.update { it.copy(telegramStatus = st, telegramBusy = false) }
            }.onFailure { err ->
                _state.update { it.copy(telegramBusy = false, snackbarMessage = err.message ?: "Erro ao cancelar pareamento") }
            }
        }
    }

    fun configureTelegram(
        enabled: Boolean? = null,
        lang: String? = null,
        alerts: Boolean? = null,
        tempMax: Double? = null,
        smsAlert: Boolean? = null,
        smsPush: Boolean? = null,
        smsText: Boolean? = null,
    ) {
        if (!hasLocalNetworkAccess()) return
        val body = buildJsonObject {
            if (enabled != null) put("enabled", JsonPrimitive(enabled))
            if (lang != null) put("lang", JsonPrimitive(lang))
            if (alerts != null) put("alerts", JsonPrimitive(alerts))
            if (tempMax != null) put("temp_max", JsonPrimitive(tempMax))
            if (smsAlert != null) put("sms_alert", JsonPrimitive(smsAlert))
            if (smsPush != null) put("sms_push", JsonPrimitive(smsPush))
            if (smsText != null) put("sms_text", JsonPrimitive(smsText))
        }
        viewModelScope.launch {
            _state.update { it.copy(telegramBusy = true) }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.configureTelegram(body, "pt") } }
            res.onSuccess { st ->
                _state.update { it.copy(telegramStatus = st, telegramBusy = false, snackbarMessage = "Salvo.") }
            }.onFailure { err ->
                _state.update { it.copy(telegramBusy = false, snackbarMessage = err.message ?: "Erro ao salvar Bot Telegram") }
            }
        }
    }

    fun testTelegram() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(telegramBusy = true) }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.testTelegram("pt") } }
            res.onSuccess {
                _state.update { it.copy(telegramBusy = false, snackbarMessage = "Mensagem enviada. Confira no Telegram.") }
            }.onFailure { err ->
                _state.update { it.copy(telegramBusy = false, snackbarMessage = err.message ?: "Erro ao enviar teste") }
            }
        }
    }

    fun importTelegram() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(telegramBusy = true) }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.importTelegram("pt") } }
            res.onSuccess { st ->
                _state.update {
                    it.copy(
                        telegramStatus = st,
                        telegramBusy = false,
                        snackbarMessage = "nx-bot importado. O bot agora roda dentro do painel.",
                    )
                }
            }.onFailure { err ->
                _state.update { it.copy(telegramBusy = false, snackbarMessage = err.message ?: "Erro ao importar nx-bot") }
            }
        }
    }

    fun unlinkTelegram() {
        if (!hasLocalNetworkAccess()) return
        viewModelScope.launch {
            _state.update { it.copy(telegramBusy = true) }
            val res = runCatchingNonCancel { withContext(Dispatchers.IO) { remoteGateway.unlinkTelegram("pt") } }
            res.onSuccess { st ->
                _state.update { it.copy(telegramStatus = st, telegramBusy = false, snackbarMessage = "Bot desvinculado.") }
            }.onFailure { err ->
                _state.update { it.copy(telegramBusy = false, snackbarMessage = err.message ?: "Erro ao desvincular bot") }
            }
        }
    }

    override fun onCleared() {
        AppUpdater.installEventListener = null
        stopTelemetryWebSocket()
        pollJob?.cancel()
        wifi160PollJob?.cancel()
        netloadPollJob?.cancel()
        anatelSyncPollJob?.cancel()
        anatelDiagJob?.cancel()
        otaDownloadJob?.cancel()
        otaCheckJob?.cancel()
        ssh.close()
        super.onCleared()
    }
}
