package com.nx620v.suite.data

import com.nx620v.suite.core.EpbsehBands

data class CellInfo(
    val isServing: Boolean,
    val isScc: Boolean = false,
    val caRole: String = "",
    val rat: Int,
    val ratName: String,
    val cellId: String = "",
    val enbId: Long? = null,
    val sectorId: Int? = null,
    val tac: String = "",
    val tacDec: Int? = null,
    val plmn: String = "",
    val operator: String = "-",
    val pci: Int? = null,
    val arfcn: Int? = null,
    val band: String = "-",
    val freqMhz: Double? = null,
    val dlBwMhz: Double? = null,
    val ulBwMhz: Double? = null,
    val scsKhz: Int? = null,
    val rsrp: Double? = null,
    val rsrq: Double? = null,
    val sinr: Double? = null,
    val ri: Int? = null,
    val dlModName: String? = null,
    val dlMcs: Int? = null,
    val cqi: Int? = null,
    val timingAdvance: Int? = null,
    val taDistanceM: Double? = null,
    val taSource: String? = null,
    val taTech: String? = null,
    val taScsKhz: Int? = null,
    val taUpdatedAt: Long? = null,
    val pathLossDb: Int? = null,
)

data class CaCarrierInfo(
    val label: String,
    val role: String,
    val tech: String, // "LTE", "NR", or "3G"
    val isPcc: Boolean,
    val band: String,
    val pci: Int? = null,
    val arfcn: Int? = null,
    val freqMhz: Double? = null,
    val dlBwMhz: Double? = null,
    val ulBwMhz: Double? = null,
    val dlState: Int? = null,
    val ulState: Int? = null,
    val ulActive: Boolean = false,
    val scsKhz: Int? = null,
    val rsrp: Double? = null,
    val rsrq: Double? = null,
    val sinr: Double? = null,
    val cqi: Int? = null,
    val ri: Int? = null,
    val ulRi: Int? = null,
    val dlMod: Int? = null,
    val dlModName: String? = null,
    val ulMod: Int? = null,
    val ulModName: String? = null,
    val dlMcs: Int? = null,
    val ulMcs: Int? = null,
    val dlPrb: Int? = null,
    val txPwr: Int? = null,
    val puschTxPwr: Double? = null,
    val pucchTxPwr: Double? = null,
    val pathLossDb: Int? = null,
)

data class CaInfo(
    val active: Boolean = false,
    val isCa: Boolean = false,
    val isEndc: Boolean = false,
    val carrierCount: Int = 0,
    val activeCarrierCount: Int = 0,
    val combo: String = "",
    val summary: String = "",
    val totalDlBwMhz: Double? = null,
    val activeDlBwMhz: Double? = null,
    val totalUlBwMhz: Double? = null,
    val isUlca: Boolean = false,
    val ulCarrierCount: Int = 0,
    val ulCombo: String = "",
    val activeUlBwMhz: Double? = null,
    val cqi: Int? = null,
    val ri: Int? = null,
    val ulRi: Int? = null,
    val dlMod: Int? = null,
    val dlModName: String? = null,
    val ulMod: Int? = null,
    val ulModName: String? = null,
    val dlMcs: Int? = null,
    val ulMcs: Int? = null,
    val dlPrb: Int? = null,
    val txPwr: Int? = null,
    val puschTxPwr: Double? = null,
    val pucchTxPwr: Double? = null,
    val pathLossDb: Int? = null,
    val scsKhz: Int? = null,
    val rfBand: String? = null,
    val rfTech: String? = null,
    val rfRsrp: Double? = null,
    val rfRsrq: Double? = null,
    val rfSinr: Double? = null,
    val anchorBand: String? = null,
    val anchorBwMhz: Double? = null,
    val anchorPci: Int? = null,
    val anchorRsrp: Double? = null,
    val anchorSinr: Double? = null,
    val carriers: List<CaCarrierInfo> = emptyList(),
)

data class RfModRankSample(
    val timestampMs: Long,
    val ri: Int?,
    val dlMod: Int?,
    val ulMod: Int?,
    val dlMcs: Int?,
    val ulMcs: Int?,
)

data class RankDistribution(
    val samples: Int = 0,
    val avgRank: Double? = null,
    val maxRank: Int? = null,
    val pctByRank: Map<Int, Double> = emptyMap(),
)

data class ModDistribution(
    val samples: Int = 0,
    val pctByName: Map<String, Double> = emptyMap(),
)

data class LockState(
    val enabled: Boolean = false,
    val rat: Int? = null,
    val earfcn: Int? = null,
    val pci: Int? = null,
    val raw: String = "",
)

data class CoolingDeviceInfo(
    val id: String,
    val type: String,
    val label: String,
    val curState: Int,
    val maxState: Int,
    val active: Boolean,
)

data class ThrottlingInfo(
    val state: String = "unknown", // normal, warning, throttling, unknown
    val activeLabels: List<String> = emptyList(),
    val warnings: List<String> = emptyList(),
    val devices: List<CoolingDeviceInfo> = emptyList(),
)

data class PowerRailInfo(
    val id: String = "",
    val channel: String = "",
    val name: String = "",
    val label: String = "",
    val group: String = "",
    val unit: String = "mV",
    val mv: Double = 0.0,
    val v: Double = 0.0,
    val raw: Int? = null,
    val state: String = "measured",
)

data class PowerTelemetry(
    val available: Boolean = false,
    val source: String = "",
    val measuredOnly: Boolean = true,
    val vsysMv: Double? = null,
    val vsysRaw: Int? = null,
    val vsysMinMv: Double? = null,
    val vsysMaxMv: Double? = null,
    val vsysDroopMv: Double? = null,
    val vsysSamples: Int? = null,
    val rails: List<PowerRailInfo> = emptyList(),
)

data class ThermalZoneDetail(
    val id: String = "",
    val zone: String = "",
    val label: String = "",
    val group: String = "soc",
    val tempC: Double = 0.0,
    val passiveTripC: Double? = null,
    val criticalTripC: Double? = null,
    val headroomC: Double? = null,
)

data class CpuResidencyState(
    val mhz: Int = 0,
    val ticks: Long = 0L,
    val pct: Double = 0.0,
)

data class CpuResidencyInfo(
    val available: Boolean = false,
    val curMhz: Int? = null,
    val totalTicks: Long = 0L,
    val totalTrans: Long? = null,
    val states: List<CpuResidencyState> = emptyList(),
)

data class PcieLinkInfo(
    val slot: String = "",
    val vendor: String = "",
    val device: String = "",
    val label: String = "",
    val isBridge: Boolean = false,
    val curSpeed: String = "",
    val curWidth: Int = 0,
    val maxSpeed: String = "",
    val maxWidth: Int = 0,
    val degraded: Boolean = false,
)

data class HwSensorsTelemetry(
    val thermalZones: List<ThermalZoneDetail> = emptyList(),
    val cpuResidency: CpuResidencyInfo = CpuResidencyInfo(),
    val pcieLinks: List<PcieLinkInfo> = emptyList(),
)

data class ConfigProfileItem(
    val id: Int,
    val name: String,
    val description: String = "",
    val type: String = "",
    val sections: List<String> = emptyList(),
)

data class SystemMetrics(
    val cpuPct: Double? = null,
    val cpuMhz: Int? = null,
    val cpuGov: String = "",
    val memPct: Double? = null,
    val memUsedMb: Double? = null,
    val memTotalMb: Double? = null,
    val dlMbps: Double = 0.0,
    val ulMbps: Double = 0.0,
    val rxBytes: Long? = null,
    val txBytes: Long? = null,
    val ra0Up: Boolean = false,
    val rai0Up: Boolean = false,
    val conntrackCount: Int? = null,
    val conntrackMax: Int? = null,
)

data class WifiRadioSummary(
    val name: String = "",
    val enabled: Boolean = false,
    val status: String = "",
    val channel: String = "",
    val bandwidth: String = "",
    val transmitPower: String = "",
    val tempC: Double? = null,
    val utilPct: Double? = null,
    val rxPer: Double? = null,
    val is160Mhz: Boolean = false,
)

data class BootAllSummary(
    val activeCount: Int = 0,
    val total: Int = 3,
    val allEnabled: Boolean = false,
    val anyEnabled: Boolean = false,
)

data class EstimatedTower(
    val stationId: Long = 0L,
    val entity: String = "",
    val city: String = "",
    val uf: String = "",
    val address: String = "",
    val lat: Double = 0.0,
    val lon: Double = 0.0,
    val distanceKm: Double = 0.0,
    val bearingFromUser: Double = 0.0,
    val bestSectorAz: Double? = null,
    val azDiffDeg: Double? = null,
    val taErrM: Int? = null,
    val bandsText: String = "",
    val hasMassiveMimo: Boolean = false,
    val matchedBand: Boolean = false,
    val score: Double = 0.0,
    val probabilityPct: Int = 0,
    val confidence: String = "",
    val reasons: List<String> = emptyList(),
    val isSei: Boolean = false,
    val seiUpgrade: Boolean = false,
    val seiProtocol: String = "",
    val seiDate: String = "",
)

data class RfSessionInfo(
    val id: Int,
    val name: String,
    val sampleCount: Int = 0,
    val startedAt: Double = 0.0,
)

data class AnatelSyncState(
    val running: Boolean = false,
    val phase: String = "idle",
    val progress: Int = 0,
    val imported: Int = 0,
    val error: String = "",
)

data class AnatelStatus(
    val totalSites: Int = 0,
    val seiSites: Int = 0,
    val ufs: List<String> = emptyList(),
    val ufCounts: Map<String, Int> = emptyMap(),
    val sync: AnatelSyncState = AnatelSyncState(),
)

data class AnatelCarrier(
    val centerMhz: Double = 0.0,
    val bwMhz: Double = 0.0,
    val lowMhz: Double = 0.0,
    val highMhz: Double = 0.0,
    val rxMhz: Double? = null,
    val nrMode: String? = null,
)

data class AnatelRruInfo(
    val vendor: String = "",
    val mimo: String? = null,
    val massive: Boolean = false,
    val names: List<String> = emptyList(),
)

data class AnatelBandInfo(
    val band: String,
    val powerW: Double? = null,
    val rru: String? = null,
    val rruInfo: AnatelRruInfo? = null,
    val antenna: String? = null,
    val date: String? = null,
    val nrMode: String? = null,
    val carriers: List<AnatelCarrier> = emptyList(),
) {
    val totalBwMhz: Double get() = carriers.sumOf { it.bwMhz }
}

data class AnatelSector(
    val azimuthDeg: Int,
    val beamwidthDeg: Double? = null,
    val heightM: Double? = null,
    val tiltDeg: Double? = null,
    val gainDbi: Double? = null,
    val powerW: Double? = null,
    val bands: List<String> = emptyList(),
)

data class AnatelTechInfo(
    val tech: String,
    val bands: List<AnatelBandInfo> = emptyList(),
    val sectors: List<AnatelSector> = emptyList(),
)

data class AnatelCluster(
    val lat: Double,
    val lon: Double,
    val count: Int,
    val singleStationId: Long? = null,
    val singleEntity: String? = null,
    val singleIsSei: Boolean = false,
    val singleSeiUpgrade: Boolean = false,
)

data class AnatelSite(
    val stationId: Long,
    val entity: String,
    val city: String,
    val uf: String,
    val address: String,
    val lat: Double,
    val lon: Double,
    val bandsText: String,
    val vendors: String,
    val hasMassiveMimo: Boolean,
    val distanceKm: Double? = null,
    val bearingDeg: Double? = null,
    val sectorAzimuths: List<Double> = emptyList(),
    val isSei: Boolean = false,
    val seiUpgrade: Boolean = false,
    val seiUpgradedBands: Set<String> = emptySet(),
    val indicativeName: String = "",
    val seiProtocol: String = "",
    val seiDate: String = "",
    val techs: List<AnatelTechInfo> = emptyList(),
) {
    val displayId: String
        get() = if (isSei && !seiUpgrade) {
            indicativeName.takeIf { it.isNotBlank() }
                ?: seiProtocol.takeIf { it.isNotBlank() }
                ?: if (stationId >= 9_000_000_000L) "SEI" else "#$stationId"
        } else {
            "#$stationId"
        }
}

data class AntennaChains(
    val lteRsrp: List<Double> = emptyList(),
    val lteSinr: List<Double> = emptyList(),
    val nrRsrp: List<Double> = emptyList(),
    val nrSinr: List<Double> = emptyList(),
    val lteRsrpRaw: String = "",
    val nrRsrpRaw: String = "",
    val errcNrMeas: String = "",
    val lteMimoRaw: String = "",
    val nrMimoRaw: String = "",
    val fastDormancy: String = "",
    val caBandInfo: String = "",
    val rrcState: String = "",
    val lteThroughput: String = "",
    val nrThroughput: String = "",
)

data class BeamPanelInfo(
    val key: String = "",
    val n1: Int = 0,
    val n2: Int = 0,
    val ports: Int = 0,
    val cols: Int = 0,
    val rows: Int = 0,
    val source: String = "",
)

data class BeamPrecoderInfo(
    val rank: Int = 0,
    val cqi: Int? = null,
    val cri: Int? = null,
    val i11: Int = 0,
    val i12: Int = 0,
    val i13: Int = 0,
    val i2: Int = 0,
    val col: Int = 0,
    val row: Int = 0,
    val width: Int = 1,
    val secondCol: Int? = null,
    val secondRow: Int? = null,
    val halved: Boolean = false,
)

data class BeamSsbInfo(
    val ssb: Int,
    val serving: Boolean,
    val rsrp: Double,
    val sinr: Int? = null,
)

data class BeamformingSnapshot(
    val running: Boolean = false,
    val connected: Boolean = false,
    val error: String = "",
    val pci: Int? = null,
    val narfcn: Int? = null,
    val band: Int? = null,
    val panel: BeamPanelInfo? = null,
    val panelSelected: String = "auto",
    val precoder: BeamPrecoderInfo? = null,
    val trail: List<Float> = emptyList(),
    val ssbBeams: List<BeamSsbInfo> = emptyList(),
    val csiCount10s: Int = 0,
    val ranks10s: Map<Int, Int> = emptyMap(),
    val puschTxPwr: Double? = null,
    val pucchTxPwr: Double? = null,
    val pathLossDb: Int? = null,
    val ratMode: String = "",
    val nrAvailable: Boolean = true,
    val held: Boolean = false,
    val heldAgeSec: Long? = null,
    val timingAdvance: Int? = null,
    val taDistanceM: Double? = null,
    val taSource: String? = null,
    val taTech: String? = null,
    val taScsKhz: Int? = null,
    val taUpdatedAt: Long? = null,
    val taMacEvents: Int = 0,
)

data class SignalSample(
    val timestampMs: Long,
    val rsrp: Double?,
    val sinr: Double?,
    val dlMbps: Double,
    val ulMbps: Double,
    val socTemp: Double? = null,
    val pa5Temp: Double? = null,
    val pa4Temp: Double? = null,
    val wifi5Temp: Double? = null,
    val w2Util: Double? = null,
    val w5Util: Double? = null,
)

data class TelemetrySnapshot(
    val timestampMs: Long = 0L,
    val atUpdatedAtMs: Long = 0L,
    val atStale: Boolean = false,
    val connectedSsh: Boolean = false,
    val ratActive: Int? = null,
    val ratActiveName: String = "-",
    val techBadge: String = "-",
    val ratPref: Int? = null,
    val ratPrefName: String = "-",
    val e5gOpt: Int? = null,
    val e5gOptName: String = "-",
    val e5gSaEnabled: Boolean? = null,
    val reg4g: Int? = null,
    val reg5g: Int? = null,
    val lock: LockState = LockState(),
    val bands: EpbsehBands? = null,
    val ca: CaInfo = CaInfo(),
    val serving: CellInfo? = null,
    val cells: List<CellInfo> = emptyList(),
    val wanIface: String = "",
    val ipv4: String = "",
    val ipv6: String = "",
    val mobiledogState: String = "unknown",
    val mobiledogRunning: Boolean = false,
    val thermals: Map<String, Double> = emptyMap(),
    val throttling: ThrottlingInfo = ThrottlingInfo(),
    val power: PowerTelemetry = PowerTelemetry(),
    val hwSensors: HwSensorsTelemetry = HwSensorsTelemetry(),
    val system: SystemMetrics = SystemMetrics(),
    val ethPorts: List<EthPortInfo> = emptyList(),
    val wifi24: WifiRadioSummary = WifiRadioSummary(name = "ra0"),
    val wifi5: WifiRadioSummary = WifiRadioSummary(name = "rai0"),
    val fanMode: String = "factory",
    val fanGear: Int? = null,
    val fanGearName: String = "",
    val fanPct: Int? = null,
    val fanRpm: Int? = null,
    val fanPeakTemp: Double? = null,
    val bootAll: BootAllSummary = BootAllSummary(),
    val recordingSessionId: Int? = null,
    val estimatedTowers: List<EstimatedTower> = emptyList(),
    val starlinkActive: Boolean = false,
    val starlinkDetected: Boolean = false,
    val starlinkHasIp: Boolean = false,
    val starlinkEarfcn: Int = 3425,
    val starlinkPlmn: String = "72435",
    val starlinkEnbId: Int? = null,
    val starlinkEnbIds: List<Int> = emptyList(),
    val starlinkPcis: List<Int> = emptyList(),
    val starlinkBestRsrp: Double? = null,
    val starlinkBestSinr: Double? = null,
    val antennaType: String? = null, // "0"=internal, "1"=external
    val antennaChains: AntennaChains = AntennaChains(),
    val deviceModel: String = "TP-Link NX620v",
    val firmwareVersion: String = "",
    val uptimeSec: Long? = null,
    val webError: String? = null,
)

data class CpuFreqInfo(
    val curMhz: Int? = null,
    val governor: String = "",
    val availableGovernors: List<String> = emptyList(),
)

data class EthPortInfo(
    val id: String = "",
    val name: String,
    val linkUp: Boolean,
    val speed: String?,
    val duplex: String?,
    val speedMbps: Int = 0,
)

data class LanClientInfo(
    val ip: String,
    val mac: String,
    val hostname: String = "",
    val iface: String = "",
    val medium: String = "lan",
    val mediumLabel: String = "",
    val active: Boolean = true,
)

data class BandScanEntry(
    val band: Int,
    val rsrp: Double?,
    val sinr: Double?,
    val pci: Int?,
    val earfcn: Int?,
    val cellCount: Int,
)

data class StarlinkPassRecord(
    val id: Int,
    val startedAtMs: Long,
    val endedAtMs: Long? = null,
    val earfcn: Int,
    val plmn: String = "",
    val enbIds: List<Int> = emptyList(),
    val pcis: List<Int> = emptyList(),
    val bestRsrp: Double? = null,
    val bestSinr: Double? = null,
    val ipv4: String = "",
    val attachMs: Long? = null,
)

data class StarlinkStatus(
    val active: Boolean = false,
    val satelliteDetected: Boolean = false,
    val satelliteHasIp: Boolean = false,
    val earfcn: Int = 3425,
    val plmn: String = "72435",
    val apn: String = "zap.vivo.com.br",
    val ipv4Only: Boolean = true,
    val fastPdn: Boolean = true,
    val pauseMobiledog: Boolean = true,
    val forcePlmn: Boolean = false,
    val keepalive: Boolean = true,
    val currentEnbId: Int? = null,
    val currentEnbIds: List<Int> = emptyList(),
    val detail: String = "",
    val actionsLog: List<String> = emptyList(),
    val passes: List<StarlinkPassRecord> = emptyList(),
)

data class StorageMount(
    val mount: String,
    val usedMb: Double,
    val totalMb: Double,
    val usePct: String,
)

data class DaemonStatus(
    val name: String,
    val running: Boolean,
    val paused: Boolean,
    val pid: String,
)

data class LedInfo(
    val name: String,
    val brightness: Int,
    val maxBrightness: Int,
    val trigger: String,
    val triggers: List<String>,
)

data class FanStatus(
    val mode: String = "factory", // factory, manual, curve
    val targetGear: Int = 0,
    val actualGear: Int? = null,
    val gearName: String = "",
    val pct: Int? = null,
    val rpm: Int? = null,
    val peakTempC: Double? = null,
    val tempLow: Double? = null,
    val tempMid: Double? = null,
    val tempTurbo: Double? = null,
    val hysteresis: Double? = null,
    val thermalEnginePaused: Boolean = false,
    val failsafeActive: Boolean = false,
    val boostActive: Boolean = false,
)

data class PrivacyStatus(
    val cwmpEnabled: Boolean? = null,
    val fwCheckEnabled: Boolean? = null,
    val fwAutoUpgradeEnabled: Boolean? = null,
    val bulkDataEnabled: Boolean? = null,
    val daemons: List<DaemonStatus> = emptyList(),
)

data class DiagStreamStatus(
    val running: Boolean = false,
    val listening: Boolean = false,
    val ip: String = "",
    val port: Int = 10001,
    val pid: Int? = null,
    val logControld: Boolean = false,
    val multiplexed: Boolean = false,
    val clients: Int = 0,
) {
    val endpoint: String get() = if (ip.isNotEmpty()) "$ip:$port" else ""
}

data class SleepRecordInfo(
    val level: String = "",
    val levelLabel: String = "",
    val durationSec: Double = 0.0,
    val wakeReason: String = "",
    val wakeDetail: String = "",
    val spuriousWakes: Int = 0,
    val wifiSec: Double = 0.0,
    val pdnSec: Double = 0.0,
    val pdnOk: Boolean = true,
    val error: String = "",
)

data class SleepStatusInfo(
    val s3Supported: Boolean = false,
    val rtcSupported: Boolean = false,
    val wpsWakeReady: Boolean = false,
    val wpsError: String = "",
    val sleeping: Boolean = false,
    val transitioning: Boolean = false,
    val level: String = "",
    val levelLabel: String = "",
    val timerSec: Int = 0,
    val remainingSec: Int = 0,
    val maxTimerDays: Int = 90,
    val lastSleep: SleepRecordInfo? = null,
)

data class SleepDiagStepInfo(
    val level: String = "",
    val label: String = "",
    val status: String = "pending", // pending, running, ok, warn, fail, skipped
    val durationSec: Double = 0.0,
    val wakeReason: String = "",
    val wakeDetail: String = "",
    val spuriousWakes: Int = 0,
    val wifiSec: Double = 0.0,
    val pdnSec: Double = 0.0,
    val pdnOk: Boolean = false,
    val ipv6Ok: Boolean = false,
    val ipv4Ok: Boolean = false,
    val nativeIpv4Ok: Boolean = false,
    val nativeIpv4Sec: Double = 0.0,
    val spmDelta: Int = 0,
    val note: String = "",
)

data class SleepDiagStatusInfo(
    val running: Boolean = false,
    val phase: String = "idle", // idle, running, done, error
    val currentStep: String = "",
    val stepIndex: Int = 0,
    val totalSteps: Int = 0,
    val includeS3Max: Boolean = true,
    val startedAt: Long = 0L,
    val finishedAt: Long = 0L,
    val hasReport: Boolean = false,
    val reportBytes: Int = 0,
    val rtcSupported: Boolean = false,
    val s3Supported: Boolean = false,
    val steps: List<SleepDiagStepInfo> = emptyList(),
    val error: String = "",
)

data class QuickDiagCheckInfo(
    val id: String = "",
    val name: String = "",
    val status: String = "", // ok, warn, fail
    val ms: Double? = null,
    val detail: String = "",
)

data class QuickDiagResultInfo(
    val ok: Boolean = false,
    val tone: String = "error", // success, warning, error
    val verdict: String = "",
    val totalMs: Long = 0L,
    val checkedAt: Long = 0L,
    val checks: List<QuickDiagCheckInfo> = emptyList(),
)

data class HardwareOverview(
    val cpuFreq: CpuFreqInfo = CpuFreqInfo(),
    val hwnatEnabled: Boolean? = null,
    val switchHwLed: Int? = null,
    val switchPortMirror: Int? = null,
    val masterLed: Int? = null,
    val antennaMainGpio: Int? = null,
    val antennaDivGpio: Int? = null,
    val antennaType: String? = null,
    val roamingEnabled: Boolean? = null,
    val imsSwitch: Boolean? = null,
    val ethPorts: List<EthPortInfo> = emptyList(),
    val storage: List<StorageMount> = emptyList(),
    val daemons: List<DaemonStatus> = emptyList(),
    val leds: List<LedInfo> = emptyList(),
    val fan: FanStatus = FanStatus(),
    val privacy: PrivacyStatus = PrivacyStatus(),
    val diagStream: DiagStreamStatus = DiagStreamStatus(),
    val power: PowerTelemetry = PowerTelemetry(),
    val hwSensors: HwSensorsTelemetry = HwSensorsTelemetry(),
    val raLifetimeSec: Int? = null,
    val lanWiredCount: Int = 0,
    val lanWifiCount: Int = 0,
    val sleep: SleepStatusInfo = SleepStatusInfo(),
    val sleepDiag: SleepDiagStatusInfo = SleepDiagStatusInfo(),
)

data class WifiRadioInfo(
    val stack: String,
    val iface: String,
    val band: String,
    val enabled: Boolean,
    val channel: Int?,
    val autoChannel: Boolean,
    val bandwidth: String,
    val transmitPower: String,
    val standard: String,
    val ssid: String,
    val securityMode: String,
    val hidden: Boolean,
)

data class WifiRadioStat(
    val tempC: Int? = null,
    val utilPct: Int? = null,
    val utilRaw: Int? = null,
    val txPer: Double? = null,
    val rxPer: Double? = null,
    val txSuccess: Long? = null,
    val rxSuccess: Long? = null,
)

data class Driver5gInfo(
    val channel: Int? = null,
    val centerChannel: Int? = null,
    val bwRaw: String = "",
    val is160Mhz: Boolean = false,
)

data class WifiBase2Status(
    val active: Boolean = false,
    val applying: Boolean = false,
    val state: String = "",
    val detail: String = "",
    val calibrationMode: String = "NONE", // E0, NONE
    val e0FallbackReason: String = "",
    val tmpfsMounted: Boolean = false,
    val e0Primed: Boolean = false,
    val primedBlocks: List<Int> = emptyList(),
    val e2p52: String = "",
    val e2p190: String = "",
    val e2p197: String = "",
)

data class WifiClientInfo(
    val mac: String,
    val band: String,
    val signalDbm: Int?,
    val txRateMbps: String,
    val rxRateMbps: String,
    val standard: String,
    val hostName: String = "",
    val ip: String = "",
)

data class WifiFullState(
    val radios: List<WifiRadioInfo> = emptyList(),
    val clients: List<WifiClientInfo> = emptyList(),
    val stat2g: WifiRadioStat = WifiRadioStat(),
    val stat5g: WifiRadioStat = WifiRadioStat(),
    val driver5g: Driver5gInfo = Driver5gInfo(),
    val base2: WifiBase2Status = WifiBase2Status(),
    val error: String? = null,
)

data class SimInfo(
    val cpin: String = "",
    val iccid: String = "",
    val imsi: String = "",
    val imei: String = "",
    val mobileCli: String = "",
)

// --- eSIM (eUICC) ---

data class EsimProfile(
    val iccid: String,
    val iccidRaw: String,
    val active: Boolean,
    val state: String,
    val profileClass: String,
    val provider: String,
    val name: String,
    val nickname: String,
)

data class EsimMemory(
    val freeNvmBytes: Long,
    val freeRamBytes: Long,
)

data class EsimInfo(
    val eid: String = "",
    val aid: String = "",
    val profiles: List<EsimProfile> = emptyList(),
    val memory: EsimMemory? = null,
)

// --- Speedtest (WAN Ookla CLI + LAN nx_speedd) ---

data class OoklaStatus(
    val installed: Boolean = false,
    val hasCaBundle: Boolean = false,
    val version: String = "",
)

data class OoklaServer(
    val id: Int,
    val name: String,
    val location: String,
    val country: String,
    val host: String = "",
    val countryCode: String = "",
    val isNearby: Boolean = false,
)

data class SpeedtestLiveState(
    val running: Boolean = false,
    val mode: String = "", // "wan" or "lan"
    val phase: String = "", // "init", "ping", "download", "upload", "done", "cancelled", "error"
    val progress: Float = 0f,
    val liveMbps: Double? = null,
    val pingMs: Double? = null,
    val jitterMs: Double? = null,
    val downloadMbps: Double? = null,
    val uploadMbps: Double? = null,
    val packetLossPct: Double? = null,
    val serverLabel: String = "",
    val resultUrl: String = "",
    val detail: String = "",
    val dlCurve: List<Double> = emptyList(),
    val ulCurve: List<Double> = emptyList(),
    val rfSummary: String = "",
    val peakTempC: Double? = null,
    val cpuPct: Double? = null,
)

data class NetloadServer(
    val code: String,
    val city: String,
    val country: String,
    val iso: String,
    val ip: String,
    val region: String,
    val regionName: String,
) {
    val label: String get() = "$city ($iso)"
    val url: String get() = "https://${code.lowercase()}.download.datapacket.com/10000mb.bin"
}

data class NetloadState(
    val running: Boolean = false,
    val paused: Boolean = false,
    val status: String = "idle",
    val runId: String = "",
    val pid: Int = 0,
    val serverCode: String = "sao",
    val serverLabel: String = "São Paulo (BR)",
    val serverIp: String = "138.199.4.1",
    val url: String = "https://sao.download.datapacket.com/10000mb.bin",
    val iface: String = "",
    val threads: Int = 8,
    val activeThreads: Int = 0,
    val rateLimitMbps: Double = 0.0,
    val durationSec: Long = 300L,
    val elapsedSec: Double = 0.0,
    val remainingSec: Double = 0.0,
    val targetBytes: Long = 0L,
    val totalBytes: Long = 0L,
    val currentMbps: Double = 0.0,
    val avgMbps: Double = 0.0,
    val peakMbps: Double = 0.0,
    val pingMs: Double? = null,
    val jitterMs: Double? = null,
    val pingSent: Long = 0L,
    val pingOk: Long = 0L,
    val packetLossPct: Double = 0.0,
    val errors: Long = 0L,
    val reconnects: Long = 0L,
    val startedAt: Long = 0L,
    val updatedAt: Long = 0L,
    val errorMsg: String = "",
    val history: List<Double> = emptyList(),
    val alreadyRunning: Boolean = false,
)

data class SpeedtestHistoryItem(
    val timestampMs: Long,
    val mode: String,
    val downloadMbps: Double?,
    val uploadMbps: Double?,
    val pingMs: Double?,
    val jitterMs: Double?,
    val serverLabel: String = "",
    val resultUrl: String = "",
    val rfSummary: String = "",
    val peakTempC: Double? = null,
)

// --- Advanced 5G/4G RF Capabilities (AT+ESBP) ---

data class RfPerfBlockState(
    val key: String,
    val label: String,
    val description: String,
    val active: Boolean,
    val nvramActive: Boolean = active,
)

data class RfPerfProfile(
    val state: String = "default", // "max", "default", "partial"
    val activeBlocks: Int = 0,
    val totalBlocks: Int = 7,
    val puschLbrmDisabled: Int? = 0,
    val blocks: List<RfPerfBlockState> = emptyList(),
)

// --- Wi-Fi Live TxPower ---

data class WifiTxPowerLiveResult(
    val iface: String,
    val percent: Int,
    val powerDropDbm: Int? = null,
    val percentageEnabled: Boolean? = null,
    val message: String = "",
)

// --- Volatile Boot Profile & Post-Reboot Confirmation ---

data class SavedBootProfile(
    val wifi160Enabled: Boolean = false,
    val wifi160Channel: Int = 36,
    val wifiTxpRai0: Int? = null,
    val wifiTxpRa0: Int? = null,
    val fanMode: String = "factory",
    val fanManualGear: Int = 2,
    val cpuGovernor: String = "",
    val hwnatDisabled: Boolean = false,
    val ethLedOff: Boolean = false,
    val privacyLocked: Boolean = false,
    val mimo4g2x2: Boolean = false,
    val rfPerfBlocks: Set<String> = emptySet(),
) {
    fun toPromptItems(): List<RebootPromptItem> = buildList {
        if (rfPerfBlocks.isNotEmpty()) {
            add(
                RebootPromptItem(
                    "rf_perf",
                    "Capacidades Avançadas 5G/4G",
                    "${rfPerfBlocks.size} bloco(s) AT+ESBP · CFUN 4→1",
                ),
            )
        }
        if (wifi160Enabled) {
            add(RebootPromptItem("wifi_160", "Wi-Fi 5 GHz 160 MHz", "Canal $wifi160Channel"))
        }
        wifiTxpRai0?.takeIf { it in 1..99 }?.let {
            add(RebootPromptItem("wifi_txp_rai0", "Wi-Fi 5 GHz Live TxP", "$it%"))
        }
        wifiTxpRa0?.takeIf { it in 1..99 }?.let {
            add(RebootPromptItem("wifi_txp_ra0", "Wi-Fi 2.4 GHz Live TxP", "$it%"))
        }
        if (fanMode == "manual") {
            val gearName = when (fanManualGear) {
                0 -> "OFF"
                1 -> "LOW"
                2 -> "MID"
                else -> "TURBO"
            }
            add(RebootPromptItem("fan", "Cooler / Ventoinha", "Manual ($gearName)"))
        } else if (fanMode == "curve") {
            add(RebootPromptItem("fan", "Cooler / Ventoinha", "Curva térmica"))
        }
        if (cpuGovernor.isNotBlank() && cpuGovernor != "schedutil") {
            add(RebootPromptItem("cpu_governor", "CPU Governor", cpuGovernor))
        }
        if (hwnatDisabled) {
            add(RebootPromptItem("hwnat", "HWNAT", "Desativado"))
        }
        if (ethLedOff) {
            add(RebootPromptItem("eth_led", "LEDs Ethernet", "Desligados"))
        }
        if (privacyLocked) {
            add(RebootPromptItem("privacy", "Privacidade / Telemetria", "Daemons externos pausados"))
        }
        if (mimo4g2x2) {
            add(RebootPromptItem("mimo_4g", "4G LTE MIMO", "2x2"))
        }
    }
}

data class BootLastRun(
    val ts: Double = 0.0,
    val trigger: String = "auto",
    val ok: Boolean = true,
    val applied: List<String> = emptyList(),
    val errors: Map<String, String> = emptyMap(),
)

data class RebootPromptItem(
    val key: String,
    val label: String,
    val detail: String,
)

data class RebootPromptState(
    val pending: Boolean = false,
    val bootEpochSec: Long? = null,
    val mode: String = "auto",
    val applying: Boolean = false,
    val items: List<RebootPromptItem> = emptyList(),
    val lastRun: BootLastRun? = null,
)

// --- In-App OTA Update ---

data class UpdateRelease(
    val versionName: String,
    val versionCode: Int,
    val tagName: String,
    val releaseNotes: String,
    val releaseUrl: String,
    val apkUrl: String,
    val apkSize: Long,
    val sha256Url: String?,
    val publishedAt: String,
)

sealed class UpdateStatus {
    data object Idle : UpdateStatus()
    data object Checking : UpdateStatus()
    data class UpToDate(val checkedAtMs: Long) : UpdateStatus()
    data class Available(val release: UpdateRelease) : UpdateStatus()
    data class UpdatingRouter(val release: UpdateRelease, val detail: String) : UpdateStatus()
    data class Downloading(val release: UpdateRelease, val downloadedBytes: Long, val totalBytes: Long) : UpdateStatus()
    data class Staging(val release: UpdateRelease, val detail: String) : UpdateStatus()
    data class ReadyToInstall(val release: UpdateRelease, val sessionId: Int) : UpdateStatus()
    data class Error(val message: String, val release: UpdateRelease? = null) : UpdateStatus()
}

// --- Embedded Router Panel (`nx-router`) Self-Updater ---

data class RouterUpdateStatus(
    val currentVersion: String = "",
    val latestVersion: String = "",
    val tagName: String = "",
    val updateAvailable: Boolean = false,
    val autoUpdate: Boolean = false,
    val checking: Boolean = false,
    val applying: Boolean = false,
    val stage: String = "",
    val releaseUrl: String = "",
    val releaseNotes: String = "",
    val publishedAt: String = "",
    val hasRollback: Boolean = false,
    val lastCheckedAt: Double = 0.0,
    val error: String = "",
)

data class RouterAcsStatus(
    val enrolled: Boolean = false,
    val deviceUid: String = "",
    val name: String = "",
    val mgmtIp: String = "",
    val gw: String = "",
    val hasRevokeToken: Boolean = false,
    val autoReapplyOnBoot: Boolean = true,
)

// --- WireGuard VPN ---

data class WgWanInfo(
    val type: String = "offline", // public_ipv4, cgnat, offline
    val ipv4: String = "",
    val ipv6: String = "",
    val ipv6Direct: Boolean = false,
    val iface: String = "",
    val mtu: Int = 1500,
    val suggestedMtu: Int = 1360,
    val lanCidr: String = "192.168.1.0/24",
)

data class WgPeerInfo(
    val id: String,
    val name: String,
    val enabled: Boolean,
    val accessMode: String = "split", // split, full
    val allowPanelAccess: Boolean = false,
    val addressV4: String = "",
    val addressV6: String = "",
    val publicKey: String = "",
    val hasPresharedKey: Boolean = false,
    val privKeyWiped: Boolean = false,
    val exportedEndpoint: String = "",
    val endpointOutdated: Boolean = false,
    val rxBytes: Long = 0L,
    val txBytes: Long = 0L,
    val lastHandshakeSec: Long = 0L,
    val endpoint: String = "",
    val online: Boolean = false,
)

data class WgDdnsSummary(
    val configured: Boolean = false,
    val activeProfiles: Int = 0,
    val domain: String = "",
    val provider: String = "",
    val status: String = "off",
    val message: String = "",
    val lastOkAt: Double = 0.0,
    val lastIpv4: String = "",
    val lastIpv6: String = "",
    val dnsMatches: Boolean = false,
)

data class WgServerState(
    val enabled: Boolean = false,
    val listenPort: Int = 51820,
    val addressV4: String = "10.66.66.1/24",
    val addressV6: String = "fd42:62:62::1/64",
    val dns: String = "1.1.1.1, 8.8.8.8",
    val mtu: Int = 0,
    val endpoint: String = "",
    val allowPanelAccess: Boolean = false,
    val publicKey: String = "",
    val peers: List<WgPeerInfo> = emptyList(),
)

data class WgClientState(
    val configured: Boolean = false,
    val enabled: Boolean = false,
    val name: String = "",
    val publicKey: String = "",
    val addressV4: String = "",
    val addressV6: String = "",
    val dns: String = "",
    val mtu: Int = 0,
    val peerPublicKey: String = "",
    val endpoint: String = "",
    val allowedIps: String = "",
    val persistentKeepalive: Int = 25,
    val rxBytes: Long = 0L,
    val txBytes: Long = 0L,
    val lastHandshakeSec: Long = 0L,
    val online: Boolean = false,
    val requireTunnelInternet: Boolean = false,
    val tunnelHealth: String = "disabled",
    val tunnelRoutingActive: Boolean = false,
    val tunnelHealthFailures: Int = 0,
)

data class WgClientProfile(
    val id: String,
    val name: String = "",
    val active: Boolean = false,
    val selected: Boolean = false,
    val online: Boolean = false,
    val publicKey: String = "",
    val addressV4: String = "",
    val addressV6: String = "",
    val dns: String = "",
    val mtu: Int = 0,
    val peerPublicKey: String = "",
    val hasPresharedKey: Boolean = false,
    val endpoint: String = "",
    val allowedIps: String = "",
    val persistentKeepalive: Int = 25,
    val routeLan: Boolean = true,
    val ipv4Only: Boolean = false,
    val blockIpv6Leak: Boolean = false,
    val forceTunnelDns: Boolean = false,
    val killSwitch: Boolean = false,
    val requireTunnelInternet: Boolean = false,
    val rxBytes: Long = 0L,
    val txBytes: Long = 0L,
    val lastHandshakeSec: Long = 0L,
)

data class WgStatus(
    val active: Boolean = false,
    val mode: String = "off",
    val activeMode: String = "",
    val engine: String = "wireguard-go",
    val engineAvailable: Boolean = true,
    val iface: String = "wg0",
    val mtu: Int = 0,
    val bootReapply: Boolean = false,
    val error: String = "",
    val wan: WgWanInfo = WgWanInfo(),
    val ddns: WgDdnsSummary = WgDdnsSummary(),
    val effectiveEndpoint: String = "",
    val endpointSource: String = "",
    val peersOutdatedEndpoint: Int = 0,
    val totalRxBytes: Long = 0L,
    val totalTxBytes: Long = 0L,
    val activePeers: Int = 0,
    val activeClientId: String = "",
    val clientProfiles: List<WgClientProfile> = emptyList(),
    val server: WgServerState = WgServerState(),
    val client: WgClientState = WgClientState(),
)

data class WgPeerExport(
    val peerId: String,
    val name: String,
    val filename: String,
    val conf: String,
)

// --- DDNS Dinamico ---

data class DdnsProviderMeta(
    val id: String,
    val name: String,
    val category: String = "free",
    val recommended: Boolean = false,
    val signupUrl: String = "",
    val domainSuffix: String = "",
    val needsToken: Boolean = false,
    val needsUserPass: Boolean = false,
    val needsServerUrl: Boolean = false,
    val needsCustomUrl: Boolean = false,
    val optionalZoneId: Boolean = false,
    val hint: String = "",
)

data class DdnsRuntime(
    val status: String = "idle",
    val message: String = "",
    val lastUpdateAt: Double = 0.0,
    val lastOkAt: Double = 0.0,
    val lastIpv4: String = "",
    val lastIpv6: String = "",
    val dnsIpv4: List<String> = emptyList(),
    val dnsIpv6: List<String> = emptyList(),
    val dnsCheckedAt: Double = 0.0,
    val dnsMatches: Boolean = false,
    val latencyMs: Long = 0L,
)

data class DdnsProfile(
    val id: String,
    val name: String,
    val provider: String,
    val enabled: Boolean = true,
    val useForWireGuard: Boolean = false,
    val domain: String = "",
    val ipMode: String = "auto",
    val hasToken: Boolean = false,
    val username: String = "",
    val hasPassword: Boolean = false,
    val zoneId: String = "",
    val serverUrl: String = "",
    val customUrl: String = "",
    val runtime: DdnsRuntime = DdnsRuntime(),
)

data class DdnsStatus(
    val wan: WgWanInfo = WgWanInfo(),
    val profiles: List<DdnsProfile> = emptyList(),
    val activeCount: Int = 0,
    val defaultWireguardHost: String = "",
    val providers: List<DdnsProviderMeta> = emptyList(),
    val testError: String = "",
    val lastActionOk: Boolean? = null,
    val lastActionError: String = "",
    val lastDnsMatches: Boolean? = null,
    val lastDnsError: String = "",
)

// --- Telefone (VoLTE / VoWiFi SIP) ---

data class PhoneProfile(
    val id: String,
    val tail: String = "",
    val name: String = "",
    val network: String = "",
    val state: String = "new", // "new", "allowed", "denied"
    val active: Boolean = false,
    val server: String = "unknown", // "yes", "no", "unknown"
)

data class PhoneLineInfo(
    val state: String = "off", // off, starting, registering, registered, recovering, failed, blocked
    val code: String = "",
    val message: String = "",
    val voice: Boolean = false,
    val sms: Boolean = false,
    val inCall: Boolean = false,
    val expiresAt: Long? = null,
)

data class PhoneRuntimeInfo(
    val since: Long = 0L,
    val network: String = "",
    val tunnel: String = "",
    val memoryKb: Long = 0L,
    val aliveAt: Long? = null,
)

data class PhoneStatus(
    val loaded: Boolean = false,
    val profile: PhoneProfile? = null,
    val profiles: List<PhoneProfile> = emptyList(),
    val mode: String = "volte", // "volte" | "vowifi"
    val volteReady: Boolean = false,
    val wifiReady: Boolean = false,
    val outdated: Boolean = false,
    val imsOff: Boolean = false,
    val imsChanged: Boolean = false,
    val installed: String = "",
    val available: String = "",
    val installing: Boolean = false,
    val got: Long = 0L,
    val total: Long = 0L,
    val installError: String = "",
    val enabled: Boolean = false,
    val areaCode: String = "",
    val user: String = "",
    val port: Int = 5062,
    val maxCallMinutes: Int = 120,
    val restarts: Int = 0,
    val nextAttempt: Long? = null,
    val info: PhoneRuntimeInfo? = null,
    val sourceUrl: String = "",
    val line: PhoneLineInfo = PhoneLineInfo(),
)

data class PhoneAccount(
    val server: String = "",
    val port: Int = 5062,
    val transport: String = "UDP",
    val user: String = "",
    val password: String = "",
    val codecs: List<String> = emptyList(),
)

data class PhoneLogEvent(
    val at: Long = 0L,
    val kind: String = "line",
    val level: String = "info",
    val text: String = "",
    val raw: String = "",
    val count: Int = 1,
)

data class PhoneCallRecord(
    val at: Long = 0L,
    val incoming: Boolean = false,
    val codec: String = "",
    val carrierCodec: String = "",
    val seconds: Int = 0,
    val endedBy: String = "",
    val received: Long = 0L,
    val sent: Long = 0L,
    val lost: Long? = null,
)

data class PhoneConnectedDevice(
    val ip: String = "",
    val at: Long = 0L,
)

data class PhoneJournal(
    val events: List<PhoneLogEvent> = emptyList(),
    val calls: List<PhoneCallRecord> = emptyList(),
    val phones: List<PhoneConnectedDevice> = emptyList(),
)

// --- SMS Unificado (Modem + VoWiFi) ---

data class UnifiedSmsMessage(
    val ids: List<String> = emptyList(),
    val via: List<String> = emptyList(),
    val peer: String = "",
    val text: String = "",
    val time: String = "",
    val unconfirmed: Boolean = false,
    val delivery: String = "", // "", "delivered", "failed"
)

data class UnifiedSmsInbox(
    val box: Int = 0,
    val messages: List<UnifiedSmsMessage> = emptyList(),
    val modemSource: String = "ok", // "ok", "off", "error"
    val vowifiSource: String = "off",
)

data class SmsSendResult(
    val via: String = "modem",
    val state: String = "sent", // "sent", "delivered", "failed", "unknown"
    val note: String = "", // "", "unavailable", "doubt"
)

// --- Bot do Telegram ---

data class TelegramPairing(
    val link: String = "",
    val code: String = "",
    val expiresAt: Long = 0L,
)

data class TelegramStatus(
    val loaded: Boolean = false,
    val configured: Boolean = false,
    val enabled: Boolean = false,
    val running: Boolean = false,
    val online: Boolean = false,
    val busy: Boolean = false,
    val error: String = "",
    val pairing: TelegramPairing? = null,
    val lang: String = "pt",
    val botUsername: String = "",
    val ownerName: String = "",
    val alerts: Boolean = false,
    val tempMax: Double = 80.0,
    val smsAlert: Boolean = false,
    val smsText: Boolean = false,
    val smsPush: Boolean = false,
    val importable: Boolean = false,
)
