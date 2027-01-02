package com.nx620v.suite.core

import com.nx620v.suite.data.AnatelBandInfo
import com.nx620v.suite.data.AnatelCarrier
import com.nx620v.suite.data.AnatelCluster
import com.nx620v.suite.data.AnatelRruInfo
import com.nx620v.suite.data.AnatelSector
import com.nx620v.suite.data.AnatelSite
import com.nx620v.suite.data.AnatelStatus
import com.nx620v.suite.data.AnatelSyncState
import com.nx620v.suite.data.AnatelTechInfo
import com.nx620v.suite.data.AntennaChains
import com.nx620v.suite.data.BandScanEntry
import com.nx620v.suite.data.BootAllSummary
import com.nx620v.suite.data.BootLastRun
import com.nx620v.suite.data.CaCarrierInfo
import com.nx620v.suite.data.CaInfo
import com.nx620v.suite.data.CellInfo
import com.nx620v.suite.data.ConfigProfileItem
import com.nx620v.suite.data.CoolingDeviceInfo
import com.nx620v.suite.data.CpuFreqInfo
import com.nx620v.suite.data.CpuResidencyInfo
import com.nx620v.suite.data.CpuResidencyState
import com.nx620v.suite.data.HwSensorsTelemetry
import com.nx620v.suite.data.PcieLinkInfo
import com.nx620v.suite.data.ThermalZoneDetail
import com.nx620v.suite.data.DaemonStatus
import com.nx620v.suite.data.DdnsProfile
import com.nx620v.suite.data.DdnsProviderMeta
import com.nx620v.suite.data.DdnsRuntime
import com.nx620v.suite.data.DdnsStatus
import com.nx620v.suite.data.DiagStreamStatus
import com.nx620v.suite.data.WgClientProfile
import com.nx620v.suite.data.WgDdnsSummary
import com.nx620v.suite.data.Driver5gInfo
import com.nx620v.suite.data.EsimInfo
import com.nx620v.suite.data.EsimMemory
import com.nx620v.suite.data.EsimProfile
import com.nx620v.suite.data.EstimatedTower
import com.nx620v.suite.data.EthPortInfo
import com.nx620v.suite.data.FanStatus
import com.nx620v.suite.data.HardwareOverview
import com.nx620v.suite.data.SleepDiagStatusInfo
import com.nx620v.suite.data.SleepDiagStepInfo
import com.nx620v.suite.data.LanClientInfo
import com.nx620v.suite.data.LedInfo
import com.nx620v.suite.data.LockState
import com.nx620v.suite.data.QuickDiagCheckInfo
import com.nx620v.suite.data.QuickDiagResultInfo
import com.nx620v.suite.data.SleepRecordInfo
import com.nx620v.suite.data.SleepStatusInfo
import com.nx620v.suite.data.NetloadState
import com.nx620v.suite.data.OoklaServer
import com.nx620v.suite.data.OoklaStatus
import com.nx620v.suite.data.PhoneAccount
import com.nx620v.suite.data.PhoneCallRecord
import com.nx620v.suite.data.PhoneConnectedDevice
import com.nx620v.suite.data.PhoneJournal
import com.nx620v.suite.data.PhoneLineInfo
import com.nx620v.suite.data.PhoneLogEvent
import com.nx620v.suite.data.PhoneProfile
import com.nx620v.suite.data.PhoneRuntimeInfo
import com.nx620v.suite.data.PhoneStatus
import com.nx620v.suite.data.PowerRailInfo
import com.nx620v.suite.data.PowerTelemetry
import com.nx620v.suite.data.PrivacyStatus
import com.nx620v.suite.data.RebootPromptItem
import com.nx620v.suite.data.RebootPromptState
import com.nx620v.suite.data.RfPerfBlockState
import com.nx620v.suite.data.RfPerfProfile
import com.nx620v.suite.data.RfSessionInfo
import com.nx620v.suite.data.RouterAcsStatus
import com.nx620v.suite.data.RouterUpdateStatus
import com.nx620v.suite.data.SimInfo
import com.nx620v.suite.data.SmsSendResult
import com.nx620v.suite.data.SpeedtestHistoryItem
import com.nx620v.suite.data.StarlinkPassRecord
import com.nx620v.suite.data.StarlinkStatus
import com.nx620v.suite.data.StorageMount
import com.nx620v.suite.data.SystemMetrics
import com.nx620v.suite.data.TelegramPairing
import com.nx620v.suite.data.TelegramStatus
import com.nx620v.suite.data.TelemetrySnapshot
import com.nx620v.suite.data.ThrottlingInfo
import com.nx620v.suite.data.UnifiedSmsInbox
import com.nx620v.suite.data.UnifiedSmsMessage
import com.nx620v.suite.data.WifiBase2Status
import com.nx620v.suite.data.WifiClientInfo
import com.nx620v.suite.data.WifiFullState
import com.nx620v.suite.data.WifiRadioInfo
import com.nx620v.suite.data.WifiRadioStat
import com.nx620v.suite.data.WifiRadioSummary
import com.nx620v.suite.data.WgClientState
import com.nx620v.suite.data.WgPeerExport
import com.nx620v.suite.data.WgPeerInfo
import com.nx620v.suite.data.WgServerState
import com.nx620v.suite.data.WgStatus
import com.nx620v.suite.data.WgWanInfo
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.longOrNull
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.roundToLong

/**
 * Pure JSON-to-model mappers translating `nx-router` REST/WebSocket payloads into the existing
 * Android domain models (`Models.kt`) so all Jetpack Compose screens work directly against
 * the embedded Go daemon.
 */
object NxRouterJsonMapper {

    private fun JsonObject?.obj(k: String): JsonObject? = this?.get(k) as? JsonObject
    private fun JsonObject?.arr(k: String): List<JsonObject> =
        (this?.get(k) as? JsonArray)?.mapNotNull { it as? JsonObject }.orEmpty()
    private fun JsonObject?.strList(k: String): List<String> =
        (this?.get(k) as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull }.orEmpty()
    private fun JsonObject?.intList(k: String): List<Int> =
        (this?.get(k) as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.intOrNull }.orEmpty()
    private fun JsonObject?.bandIntList(k: String): List<Int> =
        (this?.get(k) as? JsonArray)?.mapNotNull { el ->
            val p = el as? JsonPrimitive ?: return@mapNotNull null
            p.intOrNull ?: p.contentOrNull?.filter(Char::isDigit)?.toIntOrNull()
        }.orEmpty()
    private fun JsonObject?.dblList(k: String): List<Double> =
        (this?.get(k) as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.doubleOrNull }.orEmpty()
    private fun JsonObject?.strOr(k: String, def: String = ""): String {
        val el = this?.get(k)
        if (el == null || el is JsonNull) return def
        return (el as? JsonPrimitive)?.contentOrNull ?: def
    }
    private fun JsonObject?.strNull(k: String): String? {
        val el = this?.get(k)
        if (el == null || el is JsonNull) return null
        return (el as? JsonPrimitive)?.contentOrNull
    }
    private fun JsonObject?.intNull(k: String): Int? = (this?.get(k) as? JsonPrimitive)?.intOrNull
    private fun JsonObject?.longNull(k: String): Long? {
        val p = this?.get(k) as? JsonPrimitive ?: return null
        return p.longOrNull ?: p.doubleOrNull?.roundToLong()
    }
    private fun JsonObject?.dblNull(k: String): Double? = (this?.get(k) as? JsonPrimitive)?.doubleOrNull
    private fun JsonObject?.boolNull(k: String): Boolean? {
        val p = this?.get(k) as? JsonPrimitive ?: return null
        p.booleanOrNull?.let { return it }
        return when (p.contentOrNull?.lowercase()) {
            "1", "true", "yes" -> true
            "0", "false", "no" -> false
            else -> null
        }
    }

    private fun parseCell(o: JsonObject): CellInfo = CellInfo(
        isServing = o.boolNull("is_serving") ?: false,
        isScc = o.boolNull("is_scc") ?: false,
        caRole = o.strOr("ca_role"),
        rat = o.intNull("rat") ?: 0,
        ratName = o.strOr("rat_name", "-"),
        cellId = o.strOr("cell_id"),
        enbId = o.longNull("enb_id"),
        sectorId = o.intNull("sector_id"),
        tac = o.strOr("tac"),
        tacDec = o.intNull("tac_dec") ?: o.strOr("tac").trim().takeIf { it.isNotEmpty() }?.toIntOrNull(16),
        plmn = o.strOr("plmn"),
        operator = o.strOr("operator", "-"),
        pci = o.intNull("pci"),
        arfcn = o.intNull("arfcn"),
        band = o.strOr("band", "-"),
        freqMhz = o.dblNull("freq_mhz"),
        dlBwMhz = o.dblNull("dl_bw_mhz"),
        ulBwMhz = o.dblNull("ul_bw_mhz"),
        scsKhz = o.intNull("scs_khz"),
        rsrp = o.dblNull("rsrp"),
        rsrq = o.dblNull("rsrq"),
        sinr = o.dblNull("sinr"),
        ri = o.intNull("ri"),
        dlModName = o.strNull("dl_mod_name"),
        dlMcs = o.intNull("dl_mcs"),
        cqi = o.intNull("cqi"),
        timingAdvance = o.intNull("timing_advance"),
        taDistanceM = o.dblNull("ta_distance_m"),
        taSource = o.strNull("ta_source"),
        taTech = o.strNull("ta_tech"),
        taScsKhz = o.intNull("ta_scs_khz"),
        taUpdatedAt = o.longNull("ta_updated_at"),
        pathLossDb = o.intNull("path_loss_db"),
    )

    private fun parseCarrier(o: JsonObject): CaCarrierInfo = CaCarrierInfo(
        label = o.strOr("label"),
        role = o.strOr("role"),
        tech = o.strOr("tech"),
        isPcc = o.boolNull("is_pcc") ?: false,
        band = o.strOr("band"),
        pci = o.intNull("pci"),
        arfcn = o.intNull("arfcn"),
        freqMhz = o.dblNull("freq_mhz"),
        dlBwMhz = o.dblNull("dl_bw_mhz"),
        ulBwMhz = o.dblNull("ul_bw_mhz"),
        dlState = o.intNull("dl_state"),
        ulState = o.intNull("ul_state"),
        ulActive = o.boolNull("ul_active") ?: (o.intNull("ul_state") == 2),
        scsKhz = o.intNull("scs_khz"),
        rsrp = o.dblNull("rsrp"),
        rsrq = o.dblNull("rsrq"),
        sinr = o.dblNull("sinr"),
        cqi = o.intNull("cqi"),
        ri = o.intNull("ri"),
        ulRi = o.intNull("ul_ri"),
        dlMod = o.intNull("dl_mod"),
        dlModName = o.strNull("dl_mod_name"),
        ulMod = o.intNull("ul_mod"),
        ulModName = o.strNull("ul_mod_name"),
        dlMcs = o.intNull("dl_mcs"),
        ulMcs = o.intNull("ul_mcs"),
        dlPrb = o.intNull("dl_prb"),
        txPwr = o.intNull("tx_pwr"),
        puschTxPwr = o.dblNull("pusch_tx_pwr"),
        pucchTxPwr = o.dblNull("pucch_tx_pwr"),
        pathLossDb = o.intNull("path_loss_db"),
    )

    private fun parseEthPorts(arr: List<JsonObject>): List<EthPortInfo> = arr.map { o ->
        val speedStr = o.strNull("speed_short") ?: o.strNull("speed")
        val speedMbps = o.intNull("speed_mbps")
            ?: speedStr?.filter(Char::isDigit)?.toIntOrNull()
            ?: 0
        val label = o.strOr("label").ifBlank { o.strOr("name", o.strOr("id")) }
        EthPortInfo(
            id = o.strOr("id", label),
            name = label,
            linkUp = o.boolNull("link_up") ?: o.boolNull("up") ?: false,
            speed = speedStr ?: o.strNull("max_speed"),
            duplex = o.strNull("duplex"),
            speedMbps = speedMbps,
        )
    }

    fun parseTelemetry(o: JsonObject): TelemetrySnapshot {
        val tsSec = o.dblNull("ts") ?: (System.currentTimeMillis() / 1000.0)
        val tsMs = (tsSec * 1000.0).roundToLong()
        val atSec = o.dblNull("at_updated_at")
        val atMs = atSec?.let { (it * 1000.0).roundToLong() } ?: tsMs

        val caObj = o.obj("ca")
        val ca = CaInfo(
            active = caObj.boolNull("active") ?: false,
            isCa = caObj.boolNull("is_ca") ?: false,
            isEndc = caObj.boolNull("is_endc") ?: false,
            carrierCount = caObj.intNull("carrier_count") ?: 0,
            activeCarrierCount = caObj.intNull("active_carrier_count") ?: 0,
            combo = caObj.strOr("combo"),
            summary = caObj.strOr("summary"),
            totalDlBwMhz = caObj.dblNull("total_dl_bw_mhz"),
            activeDlBwMhz = caObj.dblNull("active_dl_bw_mhz"),
            totalUlBwMhz = caObj.dblNull("total_ul_bw_mhz"),
            isUlca = caObj.boolNull("is_ulca") ?: false,
            ulCarrierCount = caObj.intNull("ul_carrier_count") ?: 0,
            ulCombo = caObj.strOr("ul_combo"),
            activeUlBwMhz = caObj.dblNull("active_ul_bw_mhz"),
            cqi = caObj.intNull("cqi"),
            ri = caObj.intNull("ri"),
            ulRi = caObj.intNull("ul_ri"),
            dlMod = caObj.intNull("dl_mod"),
            dlModName = caObj.strNull("dl_mod_name"),
            ulMod = caObj.intNull("ul_mod"),
            ulModName = caObj.strNull("ul_mod_name"),
            dlMcs = caObj.intNull("dl_mcs"),
            ulMcs = caObj.intNull("ul_mcs"),
            dlPrb = caObj.intNull("dl_prb"),
            txPwr = caObj.intNull("tx_pwr"),
            puschTxPwr = caObj.dblNull("pusch_tx_pwr"),
            pucchTxPwr = caObj.dblNull("pucch_tx_pwr"),
            pathLossDb = caObj.intNull("path_loss_db"),
            scsKhz = caObj.intNull("scs_khz"),
            rfBand = caObj.strNull("rf_band"),
            rfTech = caObj.strNull("rf_tech"),
            rfRsrp = caObj.dblNull("rf_rsrp"),
            rfRsrq = caObj.dblNull("rf_rsrq"),
            rfSinr = caObj.dblNull("rf_sinr"),
            anchorBand = caObj.strNull("anchor_band"),
            anchorBwMhz = caObj.dblNull("anchor_bw_mhz"),
            anchorPci = caObj.intNull("anchor_pci"),
            anchorRsrp = caObj.dblNull("anchor_rsrp"),
            anchorSinr = caObj.dblNull("anchor_sinr"),
            carriers = caObj.arr("carriers").map(::parseCarrier),
        )

        val lockObj = o.obj("lock")
        val lock = LockState(
            enabled = lockObj.boolNull("enabled") ?: false,
            rat = lockObj.intNull("rat"),
            earfcn = lockObj.intNull("earfcn"),
            pci = lockObj.intNull("pci"),
            raw = lockObj.strOr("raw"),
        )

        val bandsObj = o.obj("bands")
        val bands = bandsObj?.let { bo ->
            val rawHex = bo.strList("raw_hex")
            EpbsehBands(
                gsmHex = bo.strOr("gsm_hex", rawHex.getOrNull(0).orEmpty()),
                umtsHex = bo.strOr("umts_hex", rawHex.getOrNull(1).orEmpty()),
                lteHex = bo.strOr("lte_hex", rawHex.getOrNull(2).orEmpty()),
                nrHex = bo.strOr("nr_hex", rawHex.getOrNull(3).orEmpty()),
                umts = bo.bandIntList("umts"),
                lte = bo.bandIntList("lte"),
                nr = bo.bandIntList("nr"),
            )
        }

        val thermMap = buildMap<String, Double> {
            o.obj("thermals")?.forEach { (k, v) ->
                (v as? JsonPrimitive)?.doubleOrNull?.let { put(k, it) }
            }
        }

        val thObj = o.obj("throttling")
        val throttling = ThrottlingInfo(
            state = thObj.strOr("state", "unknown"),
            activeLabels = thObj.strList("active_labels"),
            warnings = thObj.strList("trm_warnings").ifEmpty { thObj.strList("warnings") },
            devices = thObj.arr("devices").map { d ->
                CoolingDeviceInfo(
                    id = d.strOr("id"),
                    type = d.strOr("type"),
                    label = d.strOr("label"),
                    curState = d.intNull("cur_state") ?: 0,
                    maxState = d.intNull("max_state") ?: 0,
                    active = d.boolNull("active") ?: false,
                )
            },
        )

        val sysObj = o.obj("system")
        val portsObj = sysObj.obj("ports")
        val ra0Up = portsObj.obj("ra0").boolNull("up") ?: false
        val rai0Up = portsObj.obj("rai0").boolNull("up") ?: false
        val system = SystemMetrics(
            cpuPct = sysObj.dblNull("cpu_pct"),
            cpuMhz = sysObj.intNull("cpu_mhz"),
            cpuGov = sysObj.strOr("cpu_gov"),
            memPct = sysObj.dblNull("mem_pct"),
            memUsedMb = sysObj.dblNull("mem_used_mb"),
            memTotalMb = sysObj.dblNull("mem_total_mb"),
            dlMbps = sysObj.dblNull("dl_mbps") ?: 0.0,
            ulMbps = sysObj.dblNull("ul_mbps") ?: 0.0,
            rxBytes = sysObj.longNull("rx_bytes"),
            txBytes = sysObj.longNull("tx_bytes"),
            ra0Up = ra0Up,
            rai0Up = rai0Up,
            conntrackCount = sysObj.intNull("conntrack_count"),
            conntrackMax = sysObj.intNull("conntrack_max"),
        )

        val wifiRadiosArr = o.arr("wifi_radios").ifEmpty { o.obj("web").arr("wifi_radios") }
        val wifiLiveObj = o.obj("wifi_live")
        val drv5Obj = o.obj("wifi_160_guard").obj("driver_5g")
        fun parseWifiSummary(iface: String, portUp: Boolean, check160: Boolean): WifiRadioSummary {
            val r = wifiRadiosArr.firstOrNull { it.strOr("name") == iface }
            val wl = wifiLiveObj.obj(iface)
            val enStr = r.strOr("enable")
            val stStr = r.strOr("status")
            val isOff = enStr == "0" || stStr.equals("down", ignoreCase = true) || (!portUp && enStr.isEmpty() && stStr.isEmpty())
            val isUp = !isOff && (enStr == "1" || stStr.equals("up", ignoreCase = true) || portUp)
            val is160 = check160 && isUp && (drv5Obj.boolNull("is_160mhz") == true)
            val ch = if (is160 && drv5Obj.intNull("channel") != null) {
                drv5Obj.intNull("channel").toString()
            } else {
                r.strOr("channel")
            }
            val bw = when {
                !isUp -> "OFF"
                is160 -> "160MHz"
                else -> r.strOr("currentOperatingChannelBandwidth").ifBlank { r.strOr("operatingChannelBandwidth") }
            }
            return WifiRadioSummary(
                name = iface,
                enabled = isUp,
                status = if (!isUp) "OFF" else stStr.ifBlank { "UP" },
                channel = ch,
                bandwidth = bw,
                transmitPower = r.strOr("transmitPower"),
                tempC = wl.dblNull("temp_c"),
                utilPct = wl.dblNull("util_pct"),
                rxPer = wl.dblNull("rx_per"),
                is160Mhz = is160,
            )
        }

        fun parseQnwcfgNums(raw: String): List<Double> {
            if (raw.isBlank()) return emptyList()
            val line = raw.lineSequence().firstOrNull { it.contains("+QNWCFG:") } ?: raw
            val commaIdx = line.indexOf(',')
            if (commaIdx < 0) return emptyList()
            return line.substring(commaIdx + 1)
                .split(',')
                .mapNotNull { it.trim().toDoubleOrNull() }
        }

        val acObj = o.obj("antenna_chains")
        val extraRf = o.obj("extra_rf")
        val lteRsrpRaw = extraRf.strOr("lte_rsrp_chains")
        val nrRsrpRaw = extraRf.strOr("nr_ssb_rsrp_chains")
        val chains = AntennaChains(
            lteRsrp = acObj.dblList("lte_rsrp").ifEmpty { parseQnwcfgNums(lteRsrpRaw) },
            lteSinr = acObj.dblList("lte_sinr"),
            nrRsrp = acObj.dblList("nr_rsrp").ifEmpty { parseQnwcfgNums(nrRsrpRaw) },
            nrSinr = acObj.dblList("nr_sinr"),
            lteRsrpRaw = lteRsrpRaw,
            nrRsrpRaw = nrRsrpRaw,
            errcNrMeas = extraRf.strOr("errc_nr_meas"),
            lteMimoRaw = extraRf.strOr("lte_mimo").ifBlank { acObj.strOr("lte_mimo_raw") },
            nrMimoRaw = extraRf.strOr("nr_mimo_downgrade").ifBlank { acObj.strOr("nr_mimo_raw") },
            fastDormancy = extraRf.strOr("fast_dormancy"),
            caBandInfo = extraRf.strOr("ca_band_info").ifBlank { acObj.strOr("ca_band_info") },
            rrcState = extraRf.strOr("rrc_state").ifBlank { acObj.strOr("rrc_state") },
            lteThroughput = extraRf.strOr("lte_throughput").ifBlank { acObj.strOr("lte_throughput") },
            nrThroughput = extraRf.strOr("nr_throughput").ifBlank { acObj.strOr("nr_throughput") },
        )

        val fanObj = o.obj("fan")
        val devObj = o.obj("device") ?: o.obj("web").obj("device")
        val bootAllObj = o.obj("boot_all")
        val slObj = o.obj("starlink")
        val slCfg = slObj.obj("config")
        val ethList = parseEthPorts(sysObj.arr("eth_ports").ifEmpty { o.arr("eth_ports") })
        val estTowers = o.arr("estimated_towers").map { tw ->
            EstimatedTower(
                stationId = tw.longNull("station_id") ?: 0L,
                entity = tw.strOr("entity"),
                city = tw.strOr("city"),
                uf = tw.strOr("uf"),
                address = tw.strOr("address"),
                lat = tw.dblNull("lat") ?: 0.0,
                lon = tw.dblNull("lon") ?: 0.0,
                distanceKm = tw.dblNull("distance_km") ?: 0.0,
                bearingFromUser = tw.dblNull("bearing_from_user") ?: 0.0,
                bestSectorAz = tw.dblNull("best_sector_az"),
                bandsText = tw.strOr("bands_text"),
                hasMassiveMimo = tw.boolNull("has_massive_mimo") ?: false,
                matchedBand = tw.boolNull("matched_band") ?: false,
                score = tw.dblNull("score") ?: 0.0,
            )
        }

        return TelemetrySnapshot(
            timestampMs = tsMs,
            atUpdatedAtMs = atMs,
            atStale = o.boolNull("at_stale") ?: false,
            connectedSsh = true,
            ratActive = o.intNull("rat_active"),
            ratActiveName = o.strOr("rat_active_name", "-"),
            techBadge = o.strOr("tech_badge", "-"),
            ratPref = o.intNull("rat_pref"),
            ratPrefName = o.strOr("rat_pref_name", "-"),
            e5gOpt = o.intNull("e5g_opt"),
            e5gOptName = o.strOr("e5g_opt_name", "-"),
            e5gSaEnabled = o.boolNull("e5g_sa_enabled"),
            reg4g = o.intNull("reg_4g"),
            reg5g = o.intNull("reg_5g"),
            lock = lock,
            bands = bands,
            ca = ca,
            serving = o.obj("serving")?.let(::parseCell),
            cells = o.arr("cells").map(::parseCell),
            wanIface = o.strOr("wan_iface"),
            ipv4 = o.strOr("ipv4"),
            ipv6 = o.strOr("ipv6"),
            mobiledogState = o.strOr("mobiledog_state", "unknown"),
            mobiledogRunning = o.boolNull("mobiledog_running") ?: false,
            thermals = thermMap,
            throttling = throttling,
            power = parsePower(o.obj("power")),
            hwSensors = parseHwSensors(o.obj("hw_sensors")),
            system = system,
            ethPorts = ethList,
            wifi24 = parseWifiSummary("ra0", ra0Up, check160 = false),
            wifi5 = parseWifiSummary("rai0", rai0Up, check160 = true),
            fanMode = fanObj.strOr("mode", "factory"),
            fanGear = fanObj.intNull("gear") ?: fanObj.intNull("actual_gear") ?: o.intNull("fan_gear"),
            fanGearName = fanObj.strOr("gear_name"),
            fanPct = fanObj.intNull("pct"),
            fanRpm = fanObj.intNull("rpm") ?: o.intNull("fan_rpm"),
            fanPeakTemp = fanObj.dblNull("peak_temp") ?: fanObj.dblNull("peak_temp_c"),
            bootAll = BootAllSummary(
                activeCount = bootAllObj.intNull("active_count") ?: 0,
                total = bootAllObj.intNull("total") ?: 3,
                allEnabled = bootAllObj.boolNull("all_enabled") ?: false,
                anyEnabled = bootAllObj.boolNull("any_enabled") ?: false,
            ),
            recordingSessionId = o.intNull("recording_session_id"),
            estimatedTowers = estTowers,
            starlinkActive = slObj.boolNull("active") ?: false,
            starlinkDetected = slObj.boolNull("satellite_detected") ?: false,
            starlinkHasIp = slObj.boolNull("satellite_has_ip") ?: false,
            starlinkEarfcn = slCfg.intNull("earfcn") ?: 3425,
            starlinkPlmn = slCfg.strOr("plmn", "72435"),
            starlinkEnbId = slObj.intNull("current_enb_id"),
            starlinkEnbIds = slObj.intList("current_enb_ids"),
            starlinkPcis = slObj.intList("current_pcis"),
            starlinkBestRsrp = slObj.dblNull("best_rsrp"),
            starlinkBestSinr = slObj.dblNull("best_sinr"),
            antennaType = o.strNull("antenna_type"),
            antennaChains = chains,
            deviceModel = devObj.strOr("X_TP_DeviceModel").ifBlank {
                devObj.strOr("model", o.strOr("device_model", "TP-Link NX620v"))
            },
            firmwareVersion = devObj.strOr("softwareVersion").ifBlank {
                devObj.strOr("firmware", o.strOr("firmware_version"))
            },
            uptimeSec = sysObj.longNull("uptime_sec") ?: devObj.longNull("upTime") ?: o.longNull("uptime_s") ?: o.longNull("uptime_sec"),
            webError = o.strNull("web_error"),
        )
    }

    fun parseHardware(o: JsonObject): HardwareOverview {
        val cpuObj = o.obj("cpufreq") ?: o.obj("cpu_freq") ?: o.obj("cpu")
        val fanObj = o.obj("fan")
        val fanCfgObj = fanObj.obj("config")
        val privObj = o.obj("privacy")
        val privTr181 = privObj.obj("tr181")
        val diagObj = o.obj("diag_stream")
        val swObj = o.obj("switch_rtl8367s") ?: o.obj("switch")
        val antObj = o.obj("antenna")
        val wanObj = o.obj("wan_cfg") ?: o.obj("wan")

        val daemons = o.arr("daemons").map { d ->
            DaemonStatus(
                name = d.strOr("name"),
                running = d.boolNull("running") ?: false,
                paused = d.boolNull("paused") ?: false,
                pid = d.strOr("pid"),
            )
        }
        val privDaemons = privObj.arr("daemons").map { d ->
            DaemonStatus(
                name = d.strOr("name"),
                running = d.boolNull("running") ?: false,
                paused = d.boolNull("paused") ?: false,
                pid = d.strOr("pid"),
            )
        }
        val fanMode = fanObj.strOr("mode", fanCfgObj.strOr("mode", "factory"))
        val actualGear = fanObj.intNull("gear") ?: fanObj.intNull("actual_gear")

        return HardwareOverview(
            cpuFreq = CpuFreqInfo(
                curMhz = cpuObj.intNull("cur_mhz") ?: cpuObj.intNull("mhz"),
                governor = cpuObj.strOr("governor"),
                availableGovernors = cpuObj.strList("available_governors").ifEmpty { cpuObj.strList("available") },
            ),
            hwnatEnabled = o.boolNull("hwnat_enabled") ?: o.obj("hwnat").boolNull("enabled"),
            switchHwLed = swObj.intNull("hw_led") ?: o.intNull("switch_hw_led"),
            switchPortMirror = swObj.intNull("port_mirror") ?: o.intNull("switch_port_mirror"),
            masterLed = o.intNull("master_led"),
            antennaMainGpio = antObj.intNull("main_gpio") ?: o.intNull("antenna_main_gpio"),
            antennaDivGpio = antObj.intNull("div_gpio") ?: o.intNull("antenna_div_gpio"),
            antennaType = antObj.strNull("tr181_type")
                ?: antObj.strNull("type")
                ?: wanObj.strNull("antennaType")
                ?: o.strNull("antenna_type"),
            roamingEnabled = wanObj.boolNull("roamingEnabled")
                ?: wanObj.boolNull("roaming")
                ?: o.boolNull("roaming_enabled"),
            imsSwitch = wanObj.boolNull("imsSwitch")
                ?: wanObj.boolNull("ims_switch")
                ?: o.boolNull("ims_switch"),
            ethPorts = parseEthPorts(o.arr("ethernet_ports").ifEmpty { o.arr("eth_ports") }),
            storage = o.arr("storage").map { m ->
                StorageMount(
                    mount = m.strOr("mount"),
                    usedMb = m.dblNull("used_mb") ?: 0.0,
                    totalMb = m.dblNull("total_mb") ?: 0.0,
                    usePct = m.strOr("use_pct"),
                )
            },
            daemons = daemons,
            leds = o.arr("leds").map { l ->
                LedInfo(
                    name = l.strOr("name"),
                    brightness = l.intNull("brightness") ?: 0,
                    maxBrightness = l.intNull("max_brightness") ?: 1,
                    trigger = l.strOr("trigger"),
                    triggers = l.strList("triggers"),
                )
            },
            fan = FanStatus(
                mode = fanMode,
                targetGear = fanCfgObj.intNull("manual_gear") ?: fanObj.intNull("target_gear") ?: actualGear ?: 0,
                actualGear = actualGear,
                gearName = fanObj.strOr("gear_name"),
                pct = fanObj.intNull("pct"),
                rpm = fanObj.intNull("rpm"),
                peakTempC = fanObj.dblNull("peak_temp") ?: fanObj.dblNull("peak_temp_c"),
                tempLow = fanCfgObj.dblNull("temp_low"),
                tempMid = fanCfgObj.dblNull("temp_mid"),
                tempTurbo = fanCfgObj.dblNull("temp_turbo"),
                hysteresis = fanCfgObj.dblNull("hysteresis"),
                thermalEnginePaused = fanObj.boolNull("thermal_engine_paused") ?: (fanMode != "factory"),
                failsafeActive = fanObj.boolNull("emergency_override") ?: fanObj.boolNull("failsafe_active") ?: false,
                boostActive = fanObj.boolNull("boost_active") ?: false,
            ),
            privacy = PrivacyStatus(
                cwmpEnabled = privTr181.boolNull("enableCWMP") ?: privObj.boolNull("cwmp_enabled"),
                fwCheckEnabled = privTr181.boolNull("fwCheckEnable") ?: privObj.boolNull("fw_check_enabled"),
                fwAutoUpgradeEnabled = privTr181.boolNull("fwAutoUpgradeEnable") ?: privObj.boolNull("fw_auto_upgrade_enabled"),
                bulkDataEnabled = privTr181.boolNull("bulkDataEnable") ?: privObj.boolNull("bulk_data_enabled"),
                daemons = privDaemons,
            ),
            diagStream = DiagStreamStatus(
                running = diagObj.boolNull("running") ?: false,
                listening = diagObj.boolNull("listening") ?: false,
                ip = diagObj.strOr("ip"),
                port = diagObj.intNull("port") ?: 10001,
                pid = diagObj.intNull("pid"),
                logControld = diagObj.boolNull("log_controld") ?: false,
                multiplexed = diagObj.boolNull("multiplexed") ?: false,
                clients = diagObj.intNull("clients") ?: 0,
            ),
            power = parsePower(o.obj("power")),
            hwSensors = parseHwSensors(o.obj("hw_sensors")),
            raLifetimeSec = o.obj("ipv6_ra").intNull("lifetime_sec"),
            lanWiredCount = o.obj("lan_client_counts").intNull("wired") ?: 0,
            lanWifiCount = o.obj("lan_client_counts").intNull("wifi") ?: 0,
            sleep = parseSleepStatus(o.obj("sleep")),
            sleepDiag = parseSleepDiagStatus(o.obj("sleep_diag")),
        )
    }

    fun parseSleepDiagStatus(o: JsonObject?): SleepDiagStatusInfo {
        if (o == null) return SleepDiagStatusInfo()
        val steps = o.arr("steps").map { s ->
            SleepDiagStepInfo(
                level = s.strOr("level"),
                label = s.strOr("label"),
                status = s.strOr("status", "pending"),
                durationSec = s.dblNull("duration_sec") ?: 0.0,
                wakeReason = s.strOr("wake_reason"),
                wakeDetail = s.strOr("wake_detail"),
                spuriousWakes = s.intNull("spurious_wakes") ?: 0,
                wifiSec = s.dblNull("wifi_sec") ?: 0.0,
                pdnSec = s.dblNull("pdn_sec") ?: 0.0,
                pdnOk = s.boolNull("pdn_ok") ?: false,
                ipv6Ok = s.boolNull("ipv6_ok") ?: false,
                ipv4Ok = s.boolNull("ipv4_ok") ?: false,
                nativeIpv4Ok = s.boolNull("native_ipv4_ok") ?: false,
                nativeIpv4Sec = s.dblNull("native_ipv4_sec") ?: 0.0,
                spmDelta = s.intNull("spm_delta") ?: 0,
                note = s.strOr("note"),
            )
        }
        return SleepDiagStatusInfo(
            running = o.boolNull("running") ?: false,
            phase = o.strOr("phase", "idle"),
            currentStep = o.strOr("current_step"),
            stepIndex = o.intNull("step_index") ?: 0,
            totalSteps = o.intNull("total_steps") ?: 0,
            includeS3Max = o.boolNull("include_s3_max") ?: true,
            startedAt = o.longNull("started_at") ?: 0L,
            finishedAt = o.longNull("finished_at") ?: 0L,
            hasReport = o.boolNull("has_report") ?: false,
            reportBytes = o.intNull("report_bytes") ?: 0,
            rtcSupported = o.boolNull("rtc_supported") ?: false,
            s3Supported = o.boolNull("s3_supported") ?: false,
            steps = steps,
            error = o.strOr("error"),
        )
    }

    fun parseSleepStatus(o: JsonObject?): SleepStatusInfo {
        if (o == null) return SleepStatusInfo()
        val lastObj = o.obj("last_sleep")
        val last = if (lastObj != null) {
            SleepRecordInfo(
                level = lastObj.strOr("level"),
                levelLabel = lastObj.strOr("level_label"),
                durationSec = lastObj.dblNull("duration_sec") ?: 0.0,
                wakeReason = lastObj.strOr("wake_reason"),
                wakeDetail = lastObj.strOr("wake_detail"),
                spuriousWakes = lastObj.intNull("spurious_wakes") ?: 0,
                wifiSec = lastObj.dblNull("wifi_sec") ?: 0.0,
                pdnSec = lastObj.dblNull("pdn_sec") ?: 0.0,
                pdnOk = lastObj.boolNull("pdn_ok") ?: true,
                error = lastObj.strOr("error"),
            )
        } else null
        return SleepStatusInfo(
            s3Supported = o.boolNull("s3_supported") ?: false,
            rtcSupported = o.boolNull("rtc_supported") ?: false,
            wpsWakeReady = o.boolNull("wps_wake_ready") ?: false,
            wpsError = o.strOr("wps_error"),
            sleeping = o.boolNull("sleeping") ?: false,
            transitioning = o.boolNull("transitioning") ?: false,
            level = o.strOr("level"),
            levelLabel = o.strOr("level_label"),
            timerSec = o.intNull("timer_sec") ?: 0,
            remainingSec = o.intNull("remaining_sec") ?: 0,
            maxTimerDays = o.intNull("max_timer_days") ?: 90,
            lastSleep = last,
        )
    }

    fun parseQuickDiag(o: JsonObject): QuickDiagResultInfo {
        val checks = o.arr("checks").map { c ->
            QuickDiagCheckInfo(
                id = c.strOr("id"),
                name = c.strOr("name"),
                status = c.strOr("status"),
                ms = c.dblNull("ms"),
                detail = c.strOr("detail"),
            )
        }
        return QuickDiagResultInfo(
            ok = o.boolNull("ok") ?: false,
            tone = o.strOr("tone", "error"),
            verdict = o.strOr("verdict"),
            totalMs = o.longNull("total_ms") ?: 0L,
            checkedAt = o.longNull("checked_at") ?: 0L,
            checks = checks,
        )
    }

    private fun parsePower(o: JsonObject?): PowerTelemetry {
        if (o == null) return PowerTelemetry()
        val arr = o.arr("channels").ifEmpty { o.arr("rails") }
        val rails = arr.map { r ->
            PowerRailInfo(
                id = r.strOr("id"),
                channel = r.strOr("channel"),
                name = r.strOr("name"),
                label = r.strOr("label").ifBlank { r.strOr("name") },
                group = r.strOr("group"),
                unit = r.strOr("unit", "mV"),
                mv = r.dblNull("mv") ?: 0.0,
                v = r.dblNull("v") ?: ((r.dblNull("mv") ?: 0.0) / 1000.0),
                raw = r.intNull("raw"),
                state = r.strOr("state", "measured"),
            )
        }
        return PowerTelemetry(
            available = (o.boolNull("available") ?: false) && rails.isNotEmpty(),
            source = o.strOr("source"),
            measuredOnly = o.boolNull("measured_only") ?: true,
            vsysMv = o.dblNull("vsys_mv"),
            vsysRaw = o.intNull("vsys_raw"),
            vsysMinMv = o.dblNull("vsys_min_mv"),
            vsysMaxMv = o.dblNull("vsys_max_mv"),
            vsysDroopMv = o.dblNull("vsys_droop_mv"),
            vsysSamples = o.intNull("vsys_samples"),
            rails = rails,
        )
    }

    private fun parseHwSensors(o: JsonObject?): HwSensorsTelemetry {
        if (o == null) return HwSensorsTelemetry()
        val zones = o.arr("thermal_zones").map { z ->
            ThermalZoneDetail(
                id = z.strOr("id"),
                zone = z.strOr("zone"),
                label = z.strOr("label").ifBlank { z.strOr("id") },
                group = z.strOr("group", "soc"),
                tempC = z.dblNull("temp_c") ?: 0.0,
                passiveTripC = z.dblNull("passive_trip_c"),
                criticalTripC = z.dblNull("critical_trip_c"),
                headroomC = z.dblNull("headroom_c"),
            )
        }
        val cpuObj = o.obj("cpu_residency")
        val cpuRes = CpuResidencyInfo(
            available = cpuObj.boolNull("available") ?: false,
            curMhz = cpuObj.intNull("cur_mhz"),
            totalTicks = cpuObj.longNull("total_ticks") ?: 0L,
            totalTrans = cpuObj.longNull("total_trans"),
            states = cpuObj.arr("states").map { st ->
                CpuResidencyState(
                    mhz = st.intNull("mhz") ?: 0,
                    ticks = st.longNull("ticks") ?: 0L,
                    pct = st.dblNull("pct") ?: 0.0,
                )
            },
        )
        val pcie = o.arr("pcie_links").map { p ->
            PcieLinkInfo(
                slot = p.strOr("slot"),
                vendor = p.strOr("vendor"),
                device = p.strOr("device"),
                label = p.strOr("label").ifBlank { p.strOr("slot") },
                isBridge = p.boolNull("is_bridge") ?: false,
                curSpeed = p.strOr("cur_speed"),
                curWidth = p.intNull("cur_width") ?: 0,
                maxSpeed = p.strOr("max_speed"),
                maxWidth = p.intNull("max_width") ?: 0,
                degraded = p.boolNull("degraded") ?: false,
            )
        }
        return HwSensorsTelemetry(
            thermalZones = zones,
            cpuResidency = cpuRes,
            pcieLinks = pcie,
        )
    }

    fun parseConfigProfiles(o: JsonObject): List<ConfigProfileItem> =
        o.arr("presets").map { p ->
            val cfg = p.obj("config")
            val type = cfg.strOr("type")
            val sections = buildList {
                if (type == "profile") {
                    if (cfg.obj("radio") != null) add("Rádio")
                    if (cfg.obj("hardware") != null) add("Hardware")
                    if (cfg.obj("wifi") != null) add("Wi-Fi")
                } else if (type == "earfcn") {
                    add("EARFCN ${cfg.intNull("earfcn") ?: ""}".trim())
                }
            }
            ConfigProfileItem(
                id = p.intNull("id") ?: 0,
                name = p.strOr("name"),
                description = p.strOr("description"),
                type = type,
                sections = sections,
            )
        }

    fun parseWifi(o: JsonObject): WifiFullState {
        fun parseStat(st: JsonObject?): WifiRadioStat = WifiRadioStat(
            tempC = st.intNull("temp_c") ?: st.intNull("temp"),
            utilPct = st.intNull("channel_util_pct") ?: st.intNull("util_pct"),
            utilRaw = st.intNull("channel_util_raw") ?: st.intNull("util_raw"),
            txPer = st.dblNull("tx_per_pct") ?: st.dblNull("tx_per"),
            rxPer = st.dblNull("rx_per_pct") ?: st.dblNull("rx_per"),
            txSuccess = st.longNull("tx_success"),
            rxSuccess = st.longNull("rx_success"),
        )
        fun formatRate(raw: String): String {
            val s = raw.trim()
            if (s.isBlank()) return "-"
            val n = s.toLongOrNull() ?: return s
            return when {
                n <= 0L -> "-"
                n >= 1000L -> "${(n + 500L) / 1000L} Mbps"
                else -> "$n Kbps"
            }
        }
        val drv = o.obj("driver_5g") ?: o.obj("driver5g")
        val b2 = o.obj("base2") ?: o.obj("bw160")
        val primNets = o.obj("primary_networks")
        val kernelPorts = o.obj("kernel_ports")
        val ssidBandByIdx = buildMap<String, String> {
            o.arr("ssids").forEach { s ->
                val idx = s.strOr("__index").ifBlank { s.strOr("stack").substringBefore(",") }.trim()
                if (idx.isNotEmpty()) {
                    val nm = s.strOr("name").lowercase()
                    val ll = s.strOr("lowerLayers")
                    when {
                        nm.startsWith("rai") || ll.contains("Radio.2") -> put(idx, "5 GHz")
                        nm.startsWith("ra") || ll.contains("Radio.1") -> put(idx, "2.4 GHz")
                    }
                }
            }
        }
        val drvIs160 = drv.boolNull("is_160mhz") ?: false
        val drvCh = drv.intNull("channel")
        return WifiFullState(
            radios = o.arr("radios").map { r ->
                val iface = r.strOr("iface").ifBlank { r.strOr("name") }
                val pn = primNets.obj(iface)
                val kp = kernelPorts.obj(iface)
                val enStr = r.strOr("enable").ifBlank { pn.strOr("enable") }
                val stStr = r.strOr("status")
                val enabled = r.boolNull("enabled")
                    ?: r.boolNull("kernel_up")
                    ?: kp.boolNull("up")
                    ?: when {
                        enStr == "1" -> true
                        enStr == "0" -> false
                        stStr.equals("up", ignoreCase = true) -> true
                        else -> false
                    }
                val is5g = iface == "rai0" || r.strOr("operatingFrequencyBand").contains("5")
                val rawBw = r.strOr("bandwidth")
                    .ifBlank { r.strOr("currentOperatingChannelBandwidth") }
                    .ifBlank { r.strOr("operatingChannelBandwidth") }
                val bw = if (is5g && enabled && drvIs160) "160MHz" else rawBw
                val ch = if (is5g && enabled && drvIs160 && drvCh != null) drvCh else r.intNull("channel")
                WifiRadioInfo(
                    stack = r.strOr("stack").ifBlank { pn.strOr("stack") },
                    iface = iface,
                    band = r.strOr("band").ifBlank { r.strOr("operatingFrequencyBand") }.ifBlank { if (is5g) "5GHz" else "2.4GHz" },
                    enabled = enabled,
                    channel = ch,
                    autoChannel = r.boolNull("auto_channel") ?: (r.strOr("autoChannelEnable") == "1"),
                    bandwidth = bw,
                    transmitPower = r.strOr("transmit_power").ifBlank { r.strOr("transmitPower") },
                    standard = r.strOr("standard").ifBlank { r.strOr("operatingStandards") },
                    ssid = r.strOr("ssid").ifBlank { pn.strOr("ssid") },
                    securityMode = r.strOr("security_mode").ifBlank { pn.strOr("mode_enabled") },
                    hidden = r.boolNull("hidden") ?: (pn.boolNull("hidden") ?: false),
                )
            },
            clients = o.arr("clients").map { c ->
                val stackIdx = c.strOr("stack").substringBefore(",").trim()
                val band = c.strOr("band")
                    .ifBlank { c.strOr("X_TP_Band") }
                    .ifBlank { ssidBandByIdx[stackIdx].orEmpty() }
                val txRaw = c.strOr("tx_rate_mbps").ifBlank { c.strOr("tx_rate") }.ifBlank { c.strOr("lastDataDownlinkRate") }
                val rxRaw = c.strOr("rx_rate_mbps").ifBlank { c.strOr("rx_rate") }.ifBlank { c.strOr("lastDataUplinkRate") }
                WifiClientInfo(
                    mac = c.strOr("mac").ifBlank { c.strOr("MACAddress") },
                    band = band,
                    signalDbm = c.intNull("signal_dbm") ?: c.intNull("rssi") ?: c.intNull("signalStrength"),
                    txRateMbps = formatRate(txRaw),
                    rxRateMbps = formatRate(rxRaw),
                    standard = c.strOr("standard").ifBlank { c.strOr("operatingStandard") },
                    hostName = c.strOr("hostName").ifBlank { c.strOr("hostname") },
                    ip = c.strOr("IPAddress").ifBlank { c.strOr("ip") },
                )
            },
            stat2g = parseStat(o.obj("stat_2g") ?: o.obj("stats")?.obj("ra0")),
            stat5g = parseStat(o.obj("stat_5g") ?: o.obj("stats")?.obj("rai0")),
            driver5g = Driver5gInfo(
                channel = drvCh,
                centerChannel = drv.intNull("cen_ch") ?: drv.intNull("center_channel"),
                bwRaw = drv.strOr("bw_raw"),
                is160Mhz = drvIs160,
            ),
            base2 = WifiBase2Status(
                active = b2.boolNull("active") ?: false,
                applying = b2.boolNull("applying") ?: false,
                state = b2.strOr("state"),
                detail = b2.strOr("detail"),
                calibrationMode = b2.strOr("calibration_mode", "NONE"),
                e0FallbackReason = b2.strOr("e0_fallback_reason"),
                tmpfsMounted = b2.boolNull("tmpfs_mounted") ?: false,
                e0Primed = b2.boolNull("e0_primed") ?: false,
                primedBlocks = (b2.intList("e0_primed_blocks") + b2.intList("primed_blocks")).distinct(),
                e2p52 = b2.strOr("e2p_52").ifBlank { b2.strOr("e2p52") },
                e2p190 = b2.strOr("e2p_190").ifBlank { b2.strOr("e2p190") },
                e2p197 = b2.strOr("e2p_197").ifBlank { b2.strOr("e2p197") },
            ),
            error = o.strNull("error"),
        )
    }

    fun parseRfPerf(o: JsonObject): RfPerfProfile {
        val rawBlocks = o["blocks"]
        val blocks: List<RfPerfBlockState> = when (rawBlocks) {
            is JsonObject -> rawBlocks.entries.mapNotNull { (key, el) ->
                val b = el as? JsonObject ?: return@mapNotNull null
                val act = b.boolNull("active") ?: false
                RfPerfBlockState(
                    key = key,
                    label = b.strOr("label", key),
                    description = b.strOr("description"),
                    active = act,
                    nvramActive = b.boolNull("nvram_active") ?: act,
                )
            }
            else -> o.arr("blocks").map { b ->
                val act = b.boolNull("active") ?: false
                RfPerfBlockState(
                    key = b.strOr("key"),
                    label = b.strOr("label"),
                    description = b.strOr("description"),
                    active = act,
                    nvramActive = b.boolNull("nvram_active") ?: act,
                )
            }
        }
        return RfPerfProfile(
            state = o.strOr("state", "default"),
            activeBlocks = o.intNull("active_blocks") ?: blocks.count { it.active },
            totalBlocks = o.intNull("total_blocks") ?: blocks.size,
            puschLbrmDisabled = o.intNull("pusch_lbrm_disabled"),
            blocks = blocks,
        )
    }

    fun parseStarlink(o: JsonObject): StarlinkStatus {
        val st = o.obj("status") ?: o
        val cfg = st.obj("config") ?: st
        val passesArr = o.arr("passes").ifEmpty { st.arr("passes") }
        val fmt = SimpleDateFormat("HH:mm:ss", Locale.getDefault())
        val actionsList = (st["actions_log"] as? JsonArray)?.mapNotNull { el ->
            when (el) {
                is JsonPrimitive -> el.contentOrNull
                is JsonObject -> {
                    val msg = el.strOr("msg")
                    val ts = el.dblNull("ts")
                    if (msg.isBlank()) null
                    else if (ts != null) "[${fmt.format(Date((ts * 1000.0).roundToLong()))}] $msg"
                    else msg
                }
                else -> null
            }
        }.orEmpty()
        return StarlinkStatus(
            active = st.boolNull("active") ?: false,
            satelliteDetected = st.boolNull("satellite_detected") ?: false,
            satelliteHasIp = st.boolNull("satellite_has_ip") ?: false,
            earfcn = cfg.intNull("earfcn") ?: st.intNull("earfcn") ?: 3425,
            plmn = cfg.strOr("plmn", st.strOr("plmn", "72435")),
            apn = cfg.strOr("apn", st.strOr("apn", "zap.vivo.com.br")),
            ipv4Only = cfg.boolNull("ipv4_only") ?: st.boolNull("ipv4_only") ?: true,
            fastPdn = cfg.boolNull("fast_pdn") ?: st.boolNull("fast_pdn") ?: true,
            pauseMobiledog = cfg.boolNull("pause_mobiledog") ?: st.boolNull("pause_mobiledog") ?: true,
            forcePlmn = cfg.boolNull("force_plmn") ?: st.boolNull("force_plmn") ?: false,
            keepalive = cfg.boolNull("keepalive") ?: st.boolNull("keepalive") ?: true,
            currentEnbId = st.intNull("current_enb_id"),
            currentEnbIds = st.intList("current_enb_ids"),
            detail = st.strOr("detail"),
            actionsLog = actionsList,
            passes = passesArr.map { p ->
                StarlinkPassRecord(
                    id = p.intNull("id") ?: 0,
                    startedAtMs = ((p.dblNull("started_at") ?: 0.0) * 1000.0).roundToLong(),
                    endedAtMs = p.dblNull("ended_at")?.let { (it * 1000.0).roundToLong() },
                    earfcn = p.intNull("earfcn") ?: 3425,
                    plmn = p.strOr("plmn"),
                    enbIds = p.intList("enb_ids"),
                    pcis = p.intList("pcis"),
                    bestRsrp = p.dblNull("best_rsrp"),
                    bestSinr = p.dblNull("best_sinr"),
                    ipv4 = p.strOr("ipv4"),
                    attachMs = p.longNull("attach_ms"),
                )
            },
        )
    }

    fun parseEsim(o: JsonObject): EsimInfo {
        val mem = o.obj("memory")
        return EsimInfo(
            eid = o.strOr("eid"),
            aid = o.strOr("aid"),
            profiles = o.arr("profiles").map { p ->
                EsimProfile(
                    iccid = p.strOr("iccid"),
                    iccidRaw = p.strOr("iccid_raw", p.strOr("iccid")),
                    active = p.boolNull("active") ?: false,
                    state = p.strOr("state"),
                    profileClass = p.strOr("class"),
                    provider = p.strOr("provider"),
                    name = p.strOr("name"),
                    nickname = p.strOr("nickname"),
                )
            },
            memory = mem?.let {
                EsimMemory(
                    freeNvmBytes = it.longNull("free_nvm") ?: 0L,
                    freeRamBytes = it.longNull("free_ram") ?: 0L,
                )
            },
        )
    }

    fun parseOoklaStatus(o: JsonObject): OoklaStatus = OoklaStatus(
        installed = o.boolNull("installed") ?: false,
        hasCaBundle = o.boolNull("ca_ok") ?: false,
        version = o.strOr("version"),
    )

    fun parseOoklaServers(o: JsonObject): List<OoklaServer> = o.arr("servers").mapNotNull { s ->
        val id = s.intNull("id") ?: return@mapNotNull null
        OoklaServer(
            id = id,
            name = s.strOr("name"),
            location = s.strOr("location"),
            country = s.strOr("country"),
            host = s.strOr("host"),
            countryCode = s.strOr("cc"),
            isNearby = s.strOr("source") == "nearby",
        )
    }

    fun parseSpeedtestHistory(o: JsonObject): List<SpeedtestHistoryItem> = o.arr("runs").map { r ->
        val tsSec = r.dblNull("ts") ?: 0.0
        val resObj = r.obj("result")
        val thermObj = resObj.obj("thermal_profile")
        val srvName = r.strOr("server_name")
        val srvLoc = r.strOr("server_location")
        val label = listOf(srvName, srvLoc).filter { it.isNotBlank() }.joinToString(" · ")
        SpeedtestHistoryItem(
            timestampMs = (tsSec * 1000.0).roundToLong(),
            mode = r.strOr("kind", "wan"),
            downloadMbps = r.dblNull("dl_mbps"),
            uploadMbps = r.dblNull("ul_mbps"),
            pingMs = r.dblNull("ping_ms"),
            jitterMs = r.dblNull("jitter_ms"),
            serverLabel = label,
            resultUrl = r.strOr("result_url"),
            rfSummary = r.strOr("rf_summary"),
            peakTempC = thermObj.dblNull("peak_overall") ?: thermObj.dblNull("peak_soc"),
        )
    }

    fun parseNetloadState(o: JsonObject): NetloadState {
        val st = o.obj("state") ?: o
        return NetloadState(
            running = st.boolNull("running") ?: false,
            paused = st.boolNull("paused") ?: false,
            status = st.strOr("status", "idle"),
            runId = st.strOr("run_id"),
            pid = st.intNull("pid") ?: 0,
            serverCode = st.strOr("server_code", "sao"),
            serverLabel = st.strOr("server_label", "São Paulo (BR)"),
            serverIp = st.strOr("server_ip"),
            url = st.strOr("url"),
            iface = st.strOr("iface"),
            threads = st.intNull("threads") ?: 8,
            activeThreads = st.intNull("active_threads") ?: 0,
            rateLimitMbps = st.dblNull("rate_limit_mbps") ?: 0.0,
            durationSec = st.longNull("duration_sec") ?: 300L,
            elapsedSec = st.dblNull("elapsed_sec") ?: 0.0,
            remainingSec = st.dblNull("remaining_sec") ?: 0.0,
            targetBytes = st.longNull("target_bytes") ?: 0L,
            totalBytes = st.longNull("total_bytes") ?: 0L,
            currentMbps = st.dblNull("current_mbps") ?: 0.0,
            avgMbps = st.dblNull("avg_mbps") ?: 0.0,
            peakMbps = st.dblNull("peak_mbps") ?: 0.0,
            pingMs = st.dblNull("ping_ms"),
            jitterMs = st.dblNull("jitter_ms"),
            pingSent = st.longNull("ping_sent") ?: 0L,
            pingOk = st.longNull("ping_ok") ?: 0L,
            packetLossPct = st.dblNull("packet_loss_pct") ?: 0.0,
            errors = st.longNull("errors") ?: 0L,
            reconnects = st.longNull("reconnects") ?: 0L,
            startedAt = st.longNull("started_at") ?: 0L,
            updatedAt = st.longNull("updated_at") ?: 0L,
            errorMsg = st.strOr("error_msg"),
            history = st.dblList("history"),
            alreadyRunning = o.boolNull("already_running") ?: st.boolNull("already_running") ?: false,
        )
    }

    fun parseSimInfo(o: JsonObject): SimInfo = SimInfo(
        cpin = o.strOr("cpin"),
        iccid = o.strOr("iccid"),
        imsi = o.strOr("imsi"),
        imei = o.strOr("imei"),
        mobileCli = o.strOr("mobile_cli"),
    )

    fun parseLanClients(o: JsonObject): List<LanClientInfo> {
        val direct = o.arr("clients")
        if (direct.isNotEmpty()) {
            return direct.map { c ->
                LanClientInfo(
                    ip = c.strOr("ip"),
                    mac = c.strOr("mac"),
                    hostname = c.strOr("hostname"),
                    iface = c.strOr("iface"),
                )
            }
        }
        val dhcpByMac = mutableMapOf<String, JsonObject>()
        val unified = o.arr("lan_clients")
        if (unified.isNotEmpty()) {
            return unified.map { c ->
                LanClientInfo(
                    ip = c.strOr("ip", "-"),
                    mac = c.strOr("mac", "-").uppercase(Locale.US),
                    hostname = c.strOr("hostname"),
                    iface = c.strOr("interface").ifBlank { "br0" },
                    medium = c.strOr("medium", "lan"),
                    mediumLabel = c.strOr("medium_label"),
                    active = c.boolNull("active") ?: true,
                )
            }
        }
        val dhcpByIp = mutableMapOf<String, JsonObject>()
        o.arr("dhcp_clients").forEach { d ->
            val mac = d.strOr("chaddr").ifBlank { d.strOr("MACAddress") }.lowercase(Locale.US)
            val ip = d.strOr("IPAddress").ifBlank { d.strOr("ip") }
            if (mac.isNotBlank()) dhcpByMac[mac] = d
            if (ip.isNotBlank()) dhcpByIp[ip] = d
        }
        val out = mutableListOf<LanClientInfo>()
        val seenKeys = mutableSetOf<String>()
        o.arr("arp").forEach { a ->
            val mac = a.strOr("mac").lowercase(Locale.US)
            val ip = a.strOr("ip")
            val flags = a.strOr("flags")
            if (ip.isBlank() || mac == "00:00:00:00:00:00" || flags == "0x0") return@forEach
            val d = dhcpByMac[mac] ?: dhcpByIp[ip]
            val host = d.strOr("hostName").ifBlank { d.strOr("hostname") }
            val key = mac.ifBlank { ip }
            if (seenKeys.add(key)) {
                out.add(
                    LanClientInfo(
                        ip = ip,
                        mac = mac.uppercase(Locale.US),
                        hostname = host,
                        iface = a.strOr("dev"),
                    ),
                )
            }
        }
        o.arr("dhcp_clients").forEach { d ->
            val mac = d.strOr("chaddr").ifBlank { d.strOr("MACAddress") }.lowercase(Locale.US)
            val ip = d.strOr("IPAddress").ifBlank { d.strOr("ip") }
            val key = mac.ifBlank { ip }
            if (ip.isNotBlank() && seenKeys.add(key)) {
                out.add(
                    LanClientInfo(
                        ip = ip,
                        mac = mac.uppercase(Locale.US),
                        hostname = d.strOr("hostName").ifBlank { d.strOr("hostname") },
                        iface = "br0",
                    ),
                )
            }
        }
        return out
    }

    fun parseBandScan(o: JsonObject): List<BandScanEntry> {
        val raw = o["results"]
        if (raw is JsonObject) {
            return raw.entries.mapNotNull { (bandKey, el) ->
                val bandNum = bandKey.toIntOrNull() ?: return@mapNotNull null
                val cells = (el as? JsonArray)?.mapNotNull { it as? JsonObject }.orEmpty()
                val best = cells.firstOrNull { it.boolNull("is_serving") == true }
                    ?: cells.maxByOrNull { it.dblNull("rsrp") ?: Double.NEGATIVE_INFINITY }
                BandScanEntry(
                    band = bandNum,
                    rsrp = best.dblNull("rsrp"),
                    sinr = best.dblNull("sinr"),
                    pci = best.intNull("pci"),
                    earfcn = best.intNull("arfcn") ?: best.intNull("earfcn"),
                    cellCount = cells.size,
                )
            }.sortedBy { it.band }
        }
        return o.arr("results").map { b ->
            BandScanEntry(
                band = b.intNull("band") ?: 0,
                rsrp = b.dblNull("rsrp"),
                sinr = b.dblNull("sinr"),
                pci = b.intNull("pci"),
                earfcn = b.intNull("earfcn"),
                cellCount = b.intNull("cell_count") ?: 0,
            )
        }
    }

    fun parseRebootPrompt(o: JsonObject): RebootPromptState {
        val obj = o.obj("reboot_prompt") ?: o
        val pending = obj.boolNull("pending") ?: false
        val items = obj.arr("items").map { it ->
            RebootPromptItem(
                key = it.strOr("key"),
                label = it.strOr("label"),
                detail = it.strOr("detail"),
            )
        }
        val mode = obj.strOr("mode").ifBlank { "auto" }
        val lastRunObj = obj.obj("last_run")
        val lastRun = lastRunObj?.let { lr ->
            val applied = (lr["applied"] as? JsonArray)?.mapNotNull {
                (it as? JsonPrimitive)?.contentOrNull
            } ?: emptyList()
            val errs = lr.obj("errors")?.entries?.associate { (k, v) ->
                k to ((v as? JsonPrimitive)?.contentOrNull ?: v.toString())
            } ?: emptyMap()
            BootLastRun(
                ts = lr.dblNull("ts") ?: 0.0,
                trigger = lr.strOr("trigger").ifBlank { "auto" },
                ok = lr.boolNull("ok") ?: errs.isEmpty(),
                applied = applied,
                errors = errs,
            )
        }
        return RebootPromptState(
            pending = pending && items.isNotEmpty(),
            bootEpochSec = obj.longNull("boot_epoch") ?: obj.longNull("boot_epoch_sec"),
            mode = mode,
            applying = obj.boolNull("applying") ?: false,
            items = items,
            lastRun = lastRun,
        )
    }

    fun parseRouterUpdateStatus(o: JsonObject): RouterUpdateStatus = RouterUpdateStatus(
        currentVersion = o.strOr("current_version"),
        latestVersion = o.strOr("latest_version"),
        tagName = o.strOr("tag_name"),
        updateAvailable = o.boolNull("update_available") ?: false,
        autoUpdate = o.boolNull("auto_update") ?: false,
        checking = o.boolNull("checking") ?: false,
        applying = o.boolNull("applying") ?: false,
        stage = o.strOr("stage"),
        releaseUrl = o.strOr("release_url"),
        releaseNotes = o.strOr("release_notes"),
        publishedAt = o.strOr("published_at"),
        hasRollback = o.boolNull("has_rollback") ?: false,
        lastCheckedAt = o.dblNull("last_checked_at") ?: 0.0,
        error = o.strOr("error"),
    )

    fun parseRouterAcsStatus(o: JsonObject): RouterAcsStatus {
        val obj = o.obj("acs") ?: o
        val enrolled = obj.boolNull("enrolled") ?: false
        return RouterAcsStatus(
            enrolled = enrolled,
            deviceUid = obj.strOr("device_uid"),
            name = obj.strOr("name"),
            mgmtIp = obj.strOr("mgmt_ip"),
            gw = obj.strOr("gw"),
            hasRevokeToken = obj.boolNull("has_revoke_token") ?: false,
            autoReapplyOnBoot = obj.boolNull("auto_reapply_on_boot") ?: enrolled,
        )
    }

    fun parseSessions(o: JsonObject): Pair<Int?, List<RfSessionInfo>> {
        val recId = o.intNull("recording_session_id")
        val list = o.arr("sessions").map { s ->
            RfSessionInfo(
                id = s.intNull("id") ?: 0,
                name = s.strOr("name"),
                sampleCount = s.intNull("sample_count") ?: 0,
                startedAt = s.dblNull("started_at") ?: 0.0,
            )
        }
        return recId to list
    }

    fun parseAnatelSync(sync: JsonObject?): AnatelSyncState {
        // Go backend sends progress as float 0.0..1.0; normalize to 0..100 integer percent.
        val rawProg = sync.dblNull("progress") ?: sync.intNull("progress")?.toDouble() ?: 0.0
        val pct = if (rawProg in 0.0..1.0 && rawProg != 0.0) {
            (rawProg * 100.0).roundToLong().toInt()
        } else {
            rawProg.roundToLong().toInt()
        }.coerceIn(0, 100)
        return AnatelSyncState(
            running = sync.boolNull("running") ?: false,
            phase = sync.strOr("phase", "idle"),
            progress = pct,
            imported = sync.intNull("imported") ?: 0,
            error = sync.strOr("error"),
        )
    }

    fun parseAnatelStatus(o: JsonObject): AnatelStatus {
        val db = o.obj("db") ?: o
        val sync = o.obj("sync") ?: if (o["running"] != null || o["phase"] != null) o else null
        val ufList = mutableListOf<String>()
        val ufCounts = mutableMapOf<String, Int>()
        val rawUfs = db["ufs"] as? JsonArray
        rawUfs?.forEach { elem ->
            when (elem) {
                is JsonObject -> {
                    val code = elem.strOr("uf")
                    if (code.isNotBlank()) {
                        ufList.add(code)
                        ufCounts[code] = elem.intNull("count") ?: 0
                    }
                }
                is JsonPrimitive -> {
                    val code = elem.content.trim()
                    if (code.isNotBlank()) ufList.add(code)
                }
                else -> {}
            }
        }
        return AnatelStatus(
            totalSites = db.intNull("total_sites") ?: 0,
            seiSites = db.intNull("sei_sites") ?: 0,
            ufs = ufList,
            ufCounts = ufCounts,
            sync = parseAnatelSync(sync),
        )
    }

    fun parseAnatelClusters(o: JsonObject): Pair<Int, List<AnatelCluster>> {
        val total = o.intNull("total") ?: 0
        val list = o.arr("clusters").map { c ->
            val cnt = c.intNull("count") ?: 0
            AnatelCluster(
                lat = c.dblNull("lat") ?: 0.0,
                lon = c.dblNull("lon") ?: 0.0,
                count = cnt,
                singleStationId = if (cnt == 1) c.longNull("station_id")?.takeIf { it > 0L } else null,
                singleEntity = if (cnt == 1) c.strOr("entity").takeIf { it.isNotBlank() } else null,
                singleIsSei = c.boolNull("is_sei") ?: false,
                singleSeiUpgrade = c.boolNull("sei_upgrade") ?: false,
            )
        }
        return total to list
    }

    fun parseAnatelSites(o: JsonObject, refLat: Double? = null, refLon: Double? = null): List<AnatelSite> {
        fun haversineKm(lat1: Double, lon1: Double, lat2: Double, lon2: Double): Double {
            val r = 6371.0
            val dLat = Math.toRadians(lat2 - lat1)
            val dLon = Math.toRadians(lon2 - lon1)
            val a = kotlin.math.sin(dLat / 2) * kotlin.math.sin(dLat / 2) +
                kotlin.math.cos(Math.toRadians(lat1)) * kotlin.math.cos(Math.toRadians(lat2)) *
                kotlin.math.sin(dLon / 2) * kotlin.math.sin(dLon / 2)
            return r * 2.0 * kotlin.math.atan2(kotlin.math.sqrt(a), kotlin.math.sqrt((1.0 - a).coerceAtLeast(0.0)))
        }
        fun bearingDeg(lat1: Double, lon1: Double, lat2: Double, lon2: Double): Double {
            val p1 = Math.toRadians(lat1)
            val p2 = Math.toRadians(lat2)
            val dl = Math.toRadians(lon2 - lon1)
            val y = kotlin.math.sin(dl) * kotlin.math.cos(p2)
            val x = kotlin.math.cos(p1) * kotlin.math.sin(p2) - kotlin.math.sin(p1) * kotlin.math.cos(p2) * kotlin.math.cos(dl)
            return (Math.toDegrees(kotlin.math.atan2(y, x)) + 360.0) % 360.0
        }
        return o.arr("sites").map { s ->
            val lat = s.dblNull("lat") ?: 0.0
            val lon = s.dblNull("lon") ?: 0.0
            val azs = mutableListOf<Double>()
            val techs = s.arr("techs").map { tc ->
                val bands = tc.arr("bands").map { b ->
                    val rruObj = b.obj("rru_info")
                    val rruInfo = rruObj?.let { ri ->
                        AnatelRruInfo(
                            vendor = ri.strOr("vendor"),
                            mimo = ri.strOr("mimo").takeIf { it.isNotBlank() },
                            massive = ri.boolNull("massive") ?: false,
                            names = ri.strList("names"),
                        )
                    }
                    val carriers = b.arr("carriers").map { cr ->
                        AnatelCarrier(
                            centerMhz = cr.dblNull("center_mhz") ?: 0.0,
                            bwMhz = cr.dblNull("bw_mhz") ?: 0.0,
                            lowMhz = cr.dblNull("low_mhz") ?: 0.0,
                            highMhz = cr.dblNull("high_mhz") ?: 0.0,
                            rxMhz = cr.dblNull("rx_mhz"),
                            nrMode = cr.strOr("nr_mode").takeIf { it.isNotBlank() },
                        )
                    }
                    AnatelBandInfo(
                        band = b.strOr("band"),
                        powerW = b.dblNull("power_w"),
                        rru = b.strOr("rru").takeIf { it.isNotBlank() },
                        rruInfo = rruInfo,
                        antenna = b.strOr("antenna").takeIf { it.isNotBlank() },
                        date = b.strOr("date").takeIf { it.isNotBlank() },
                        nrMode = b.strOr("nr_mode").takeIf { it.isNotBlank() },
                        carriers = carriers,
                    )
                }
                val sectors = tc.arr("sectors").mapNotNull { sec ->
                    val az = sec.dblNull("azimuth") ?: return@mapNotNull null
                    azs.add(az)
                    AnatelSector(
                        azimuthDeg = az.roundToLong().toInt(),
                        beamwidthDeg = sec.dblNull("beamwidth"),
                        heightM = sec.dblNull("height_m"),
                        tiltDeg = sec.dblNull("tilt"),
                        gainDbi = sec.dblNull("gain_dbi"),
                        powerW = sec.dblNull("power_w"),
                        bands = sec.strList("bands"),
                    )
                }
                AnatelTechInfo(
                    tech = tc.strOr("tech"),
                    bands = bands,
                    sectors = sectors,
                )
            }
            val dist = if (refLat != null && refLon != null) haversineKm(refLat, refLon, lat, lon) else null
            val brg = if (refLat != null && refLon != null) bearingDeg(refLat, refLon, lat, lon) else null
            val hasMassive = (s.boolNull("has_massive_mimo") == true) || ((s.intNull("has_massive_mimo") ?: 0) != 0)
            AnatelSite(
                stationId = s.longNull("station_id") ?: 0L,
                entity = s.strOr("entity"),
                city = s.strOr("city"),
                uf = s.strOr("uf"),
                address = s.strOr("address"),
                lat = lat,
                lon = lon,
                bandsText = s.strOr("bands_text"),
                vendors = s.strOr("vendors_text").ifBlank { s.strOr("vendors") },
                hasMassiveMimo = hasMassive,
                distanceKm = dist,
                bearingDeg = brg,
                sectorAzimuths = azs,
                isSei = (s.boolNull("is_sei") == true) || ((s.intNull("is_sei") ?: 0) != 0),
                seiUpgrade = (s.boolNull("sei_upgrade") == true) || ((s.intNull("sei_upgrade") ?: 0) != 0),
                seiUpgradedBands = s.strList("sei_upgraded_bands").map { it.uppercase(java.util.Locale.US) }.toSet(),
                indicativeName = s.strOr("indicative_name"),
                seiProtocol = s.strOr("sei_protocol"),
                seiDate = s.strOr("sei_date"),
                techs = techs,
            )
        }
    }

    fun parseWireguardStatus(o: JsonObject): WgStatus {
        val wanObj = o.obj("wan")
        val srvObj = o.obj("server")
        val cliObj = o.obj("client")
        val ddnsObj = o.obj("ddns")
        return WgStatus(
            active = o.boolNull("active") ?: false,
            mode = o.strOr("mode", "off"),
            activeMode = o.strOr("active_mode"),
            engine = o.strOr("engine", "wireguard-go"),
            engineAvailable = o.boolNull("engine_available") ?: true,
            iface = o.strOr("iface", "wg0"),
            mtu = o.intNull("mtu") ?: 0,
            bootReapply = o.boolNull("boot_reapply") ?: false,
            error = o.strOr("error"),
            wan = WgWanInfo(
                type = wanObj.strOr("type", "offline"),
                ipv4 = wanObj.strOr("ipv4"),
                ipv6 = wanObj.strOr("ipv6"),
                ipv6Direct = wanObj.boolNull("ipv6_direct") ?: false,
                iface = wanObj.strOr("iface"),
                mtu = wanObj.intNull("mtu") ?: 1500,
                suggestedMtu = wanObj.intNull("suggested_mtu") ?: 1360,
                lanCidr = wanObj.strOr("lan_cidr", "192.168.1.0/24"),
            ),
            ddns = WgDdnsSummary(
                configured = ddnsObj.boolNull("configured") ?: false,
                activeProfiles = ddnsObj.intNull("active_profiles") ?: 0,
                domain = ddnsObj.strOr("domain"),
                provider = ddnsObj.strOr("provider"),
                status = ddnsObj.strOr("status", "off"),
                message = ddnsObj.strOr("message"),
                lastOkAt = ddnsObj.dblNull("last_ok_at") ?: 0.0,
                lastIpv4 = ddnsObj.strOr("last_ipv4"),
                lastIpv6 = ddnsObj.strOr("last_ipv6"),
                dnsMatches = ddnsObj.boolNull("dns_matches") ?: false,
            ),
            effectiveEndpoint = o.strOr("effective_endpoint"),
            endpointSource = o.strOr("endpoint_source"),
            peersOutdatedEndpoint = o.intNull("peers_outdated_endpoint") ?: 0,
            totalRxBytes = o.longNull("total_rx_bytes") ?: 0L,
            totalTxBytes = o.longNull("total_tx_bytes") ?: 0L,
            activePeers = o.intNull("active_peers") ?: 0,
            activeClientId = o.strOr("active_client_id"),
            clientProfiles = o.arr("client_profiles").map { cp ->
                WgClientProfile(
                    id = cp.strOr("id"),
                    name = cp.strOr("name"),
                    active = cp.boolNull("active") ?: false,
                    selected = cp.boolNull("selected") ?: false,
                    online = cp.boolNull("online") ?: false,
                    publicKey = cp.strOr("public_key"),
                    addressV4 = cp.strOr("address_v4"),
                    addressV6 = cp.strOr("address_v6"),
                    dns = cp.strOr("dns"),
                    mtu = cp.intNull("mtu") ?: 0,
                    peerPublicKey = cp.strOr("peer_public_key"),
                    hasPresharedKey = cp.boolNull("has_preshared_key") ?: false,
                    endpoint = cp.strOr("endpoint"),
                    allowedIps = cp.strOr("allowed_ips"),
                    persistentKeepalive = cp.intNull("persistent_keepalive") ?: 25,
                    routeLan = cp.boolNull("route_lan") ?: true,
                    ipv4Only = cp.boolNull("ipv4_only") ?: false,
                    blockIpv6Leak = cp.boolNull("block_ipv6_leak") ?: false,
                    forceTunnelDns = cp.boolNull("force_tunnel_dns") ?: false,
                    killSwitch = cp.boolNull("kill_switch") ?: false,
                    requireTunnelInternet = cp.boolNull("require_tunnel_internet") ?: false,
                    rxBytes = cp.longNull("rx_bytes") ?: 0L,
                    txBytes = cp.longNull("tx_bytes") ?: 0L,
                    lastHandshakeSec = cp.longNull("last_handshake_sec") ?: 0L,
                )
            },
            server = WgServerState(
                enabled = srvObj.boolNull("enabled") ?: false,
                listenPort = srvObj.intNull("listen_port") ?: 51820,
                addressV4 = srvObj.strOr("address_v4", "10.66.66.1/24"),
                addressV6 = srvObj.strOr("address_v6"),
                dns = srvObj.strOr("dns", "1.1.1.1, 8.8.8.8"),
                mtu = srvObj.intNull("mtu") ?: 0,
                endpoint = srvObj.strOr("endpoint"),
                allowPanelAccess = srvObj.boolNull("allow_panel_access") ?: false,
                publicKey = srvObj.strOr("public_key"),
                peers = srvObj.arr("peers").map { p ->
                    WgPeerInfo(
                        id = p.strOr("id"),
                        name = p.strOr("name"),
                        enabled = p.boolNull("enabled") ?: true,
                        accessMode = p.strOr("access_mode", "split"),
                        allowPanelAccess = p.boolNull("allow_panel_access") ?: (srvObj.boolNull("allow_panel_access") ?: false),
                        addressV4 = p.strOr("address_v4"),
                        addressV6 = p.strOr("address_v6"),
                        publicKey = p.strOr("public_key"),
                        hasPresharedKey = p.boolNull("has_preshared_key") ?: false,
                        privKeyWiped = p.boolNull("privkey_wiped") ?: false,
                        exportedEndpoint = p.strOr("exported_endpoint"),
                        endpointOutdated = p.boolNull("endpoint_outdated") ?: false,
                        rxBytes = p.longNull("rx_bytes") ?: 0L,
                        txBytes = p.longNull("tx_bytes") ?: 0L,
                        lastHandshakeSec = p.longNull("last_handshake_sec") ?: 0L,
                        endpoint = p.strOr("endpoint"),
                        online = p.boolNull("online") ?: false,
                    )
                },
            ),
            client = WgClientState(
                configured = cliObj.boolNull("configured") ?: false,
                enabled = cliObj.boolNull("enabled") ?: false,
                name = cliObj.strOr("name"),
                publicKey = cliObj.strOr("public_key"),
                addressV4 = cliObj.strOr("address_v4"),
                addressV6 = cliObj.strOr("address_v6"),
                dns = cliObj.strOr("dns"),
                mtu = cliObj.intNull("mtu") ?: 0,
                peerPublicKey = cliObj.strOr("peer_public_key"),
                endpoint = cliObj.strOr("endpoint"),
                allowedIps = cliObj.strOr("allowed_ips"),
                persistentKeepalive = cliObj.intNull("persistent_keepalive") ?: 25,
                rxBytes = cliObj.longNull("rx_bytes") ?: 0L,
                txBytes = cliObj.longNull("tx_bytes") ?: 0L,
                lastHandshakeSec = cliObj.longNull("last_handshake_sec") ?: 0L,
                online = cliObj.boolNull("online") ?: false,
                requireTunnelInternet = cliObj.boolNull("require_tunnel_internet") ?: false,
                tunnelHealth = cliObj.strOr("tunnel_health", "disabled"),
                tunnelRoutingActive = cliObj.boolNull("tunnel_routing_active") ?: false,
                tunnelHealthFailures = cliObj.intNull("tunnel_health_failures") ?: 0,
            ),
        )
    }

    fun parseWireguardPeerExport(o: JsonObject): WgPeerExport = WgPeerExport(
        peerId = o.strOr("peer_id"),
        name = o.strOr("name"),
        filename = o.strOr("filename", "wg-peer.conf"),
        conf = o.strOr("conf"),
    )

    fun parseDdnsStatus(o: JsonObject): DdnsStatus {
        val wanObj = o.obj("wan")
        fun JsonObject?.strList(key: String): List<String> =
            (this?.get(key) as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull } ?: emptyList()

        return DdnsStatus(
            wan = WgWanInfo(
                type = wanObj.strOr("type", "offline"),
                ipv4 = wanObj.strOr("ipv4"),
                ipv6 = wanObj.strOr("ipv6"),
                ipv6Direct = wanObj.boolNull("ipv6_direct") ?: false,
                iface = wanObj.strOr("iface"),
                mtu = wanObj.intNull("mtu") ?: 1500,
                suggestedMtu = wanObj.intNull("suggested_mtu") ?: 1360,
                lanCidr = wanObj.strOr("lan_cidr", "192.168.1.0/24"),
            ),
            activeCount = o.intNull("active_count") ?: 0,
            defaultWireguardHost = o.strOr("default_wireguard_host"),
            testError = o.strOr("test_error"),
            lastActionOk = o.boolNull("ok"),
            lastActionError = o.strOr("error"),
            lastDnsMatches = o.boolNull("dns_matches"),
            lastDnsError = o.strOr("dns_error"),
            providers = o.arr("providers").map { pv ->
                DdnsProviderMeta(
                    id = pv.strOr("id"),
                    name = pv.strOr("name"),
                    category = pv.strOr("category", "free"),
                    recommended = pv.boolNull("recommended") ?: false,
                    signupUrl = pv.strOr("signup_url"),
                    domainSuffix = pv.strOr("domain_suffix"),
                    needsToken = pv.boolNull("needs_token") ?: false,
                    needsUserPass = pv.boolNull("needs_user_pass") ?: false,
                    needsServerUrl = pv.boolNull("needs_server_url") ?: false,
                    needsCustomUrl = pv.boolNull("needs_custom_url") ?: false,
                    optionalZoneId = pv.boolNull("optional_zone_id") ?: false,
                    hint = pv.strOr("hint"),
                )
            },
            profiles = o.arr("profiles").map { p ->
                val rt = p.obj("runtime")
                DdnsProfile(
                    id = p.strOr("id"),
                    name = p.strOr("name"),
                    provider = p.strOr("provider"),
                    enabled = p.boolNull("enabled") ?: true,
                    useForWireGuard = p.boolNull("use_for_wireguard") ?: false,
                    domain = p.strOr("domain"),
                    ipMode = p.strOr("ip_mode", "auto"),
                    hasToken = p.boolNull("has_token") ?: false,
                    username = p.strOr("username"),
                    hasPassword = p.boolNull("has_password") ?: false,
                    zoneId = p.strOr("zone_id"),
                    serverUrl = p.strOr("server_url"),
                    customUrl = p.strOr("custom_url"),
                    runtime = DdnsRuntime(
                        status = rt.strOr("status", "idle"),
                        message = rt.strOr("message"),
                        lastUpdateAt = rt.dblNull("last_update_at") ?: 0.0,
                        lastOkAt = rt.dblNull("last_ok_at") ?: 0.0,
                        lastIpv4 = rt.strOr("last_ipv4"),
                        lastIpv6 = rt.strOr("last_ipv6"),
                        dnsIpv4 = rt.strList("dns_ipv4"),
                        dnsIpv6 = rt.strList("dns_ipv6"),
                        dnsCheckedAt = rt.dblNull("dns_checked_at") ?: 0.0,
                        dnsMatches = rt.boolNull("dns_matches") ?: false,
                        latencyMs = rt.longNull("latency_ms") ?: 0L,
                    ),
                )
            },
        )
    }

    // --- Telefone (VoLTE / VoWiFi) ---

    private fun parsePhoneProfile(p: JsonObject): PhoneProfile = PhoneProfile(
        id = p.strOr("id"),
        tail = p.strOr("tail"),
        name = p.strOr("name"),
        network = p.strOr("network"),
        state = p.strOr("state", "new"),
        active = p.boolNull("active") ?: false,
        server = p.strOr("server", "unknown"),
    )

    fun parsePhoneStatus(o: JsonObject): PhoneStatus {
        val lineObj = o.obj("line")
        val infoObj = o.obj("info")
        val profObj = o.obj("profile")
        return PhoneStatus(
            loaded = true,
            profile = profObj?.takeIf { it.strOr("id").isNotBlank() }?.let { parsePhoneProfile(it) },
            profiles = o.arr("profiles").map { parsePhoneProfile(it) },
            mode = o.strOr("mode", "volte").ifBlank { "volte" },
            volteReady = o.boolNull("volte_ready") ?: false,
            wifiReady = o.boolNull("wifi_ready") ?: false,
            outdated = o.boolNull("outdated") ?: false,
            imsOff = o.boolNull("ims_off") ?: false,
            imsChanged = o.boolNull("ims_changed") ?: false,
            installed = o.strOr("installed"),
            available = o.strOr("available"),
            installing = o.boolNull("installing") ?: false,
            got = o.longNull("got") ?: 0L,
            total = o.longNull("total") ?: 0L,
            installError = o.strOr("install_error"),
            enabled = o.boolNull("enabled") ?: false,
            areaCode = o.strOr("area_code"),
            user = o.strOr("user"),
            port = o.intNull("port") ?: 5062,
            maxCallMinutes = o.intNull("max_call_minutes") ?: 120,
            restarts = o.intNull("restarts") ?: 0,
            nextAttempt = o.longNull("next_attempt"),
            info = infoObj?.let { inf ->
                PhoneRuntimeInfo(
                    since = inf.longNull("since") ?: 0L,
                    network = inf.strOr("network"),
                    tunnel = inf.strOr("tunnel"),
                    memoryKb = inf.longNull("memory_kb") ?: 0L,
                    aliveAt = inf.longNull("alive_at"),
                )
            },
            sourceUrl = o.strOr("source_url"),
            line = PhoneLineInfo(
                state = lineObj.strOr("state", "off").ifBlank { "off" },
                code = lineObj.strOr("code"),
                message = lineObj.strOr("message"),
                voice = lineObj.boolNull("voice") ?: false,
                sms = lineObj.boolNull("sms") ?: false,
                inCall = lineObj.boolNull("in_call") ?: false,
                expiresAt = lineObj.longNull("expires_at"),
            ),
        )
    }

    fun parsePhoneAccount(o: JsonObject): PhoneAccount {
        val codecs = (o["codecs"] as? JsonArray)
            ?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull }
            .orEmpty()
        return PhoneAccount(
            server = o.strOr("server"),
            port = o.intNull("port") ?: 5062,
            transport = o.strOr("transport", "UDP"),
            user = o.strOr("user"),
            password = o.strOr("password"),
            codecs = codecs,
        )
    }

    fun parsePhoneJournal(o: JsonObject): PhoneJournal = PhoneJournal(
        events = o.arr("events").map { e ->
            PhoneLogEvent(
                at = e.longNull("at") ?: 0L,
                kind = e.strOr("kind", "line"),
                level = e.strOr("level", "info"),
                text = e.strOr("text"),
                raw = e.strOr("raw"),
                count = e.intNull("count") ?: 1,
            )
        },
        calls = o.arr("calls").map { c ->
            PhoneCallRecord(
                at = c.longNull("at") ?: 0L,
                incoming = c.boolNull("incoming") ?: false,
                codec = c.strOr("codec"),
                carrierCodec = c.strOr("carrier_codec"),
                seconds = c.intNull("seconds") ?: 0,
                endedBy = c.strOr("ended_by"),
                received = c.longNull("received") ?: 0L,
                sent = c.longNull("sent") ?: 0L,
                lost = c.longNull("lost"),
            )
        },
        phones = o.arr("phones").map { p ->
            PhoneConnectedDevice(
                ip = p.strOr("ip"),
                at = p.longNull("at") ?: 0L,
            )
        },
    )

    // --- SMS Unificado ---

    fun parseUnifiedSmsInbox(o: JsonObject): UnifiedSmsInbox {
        val src = o.obj("sources")
        fun JsonObject.strArr(key: String): List<String> =
            (this[key] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull }.orEmpty()
        return UnifiedSmsInbox(
            box = o.intNull("box") ?: 0,
            messages = o.arr("messages").map { m ->
                UnifiedSmsMessage(
                    ids = m.strArr("ids"),
                    via = m.strArr("via"),
                    peer = m.strOr("peer"),
                    text = m.strOr("text"),
                    time = m.strOr("time"),
                    unconfirmed = m.boolNull("unconfirmed") ?: false,
                    delivery = m.strOr("delivery"),
                )
            },
            modemSource = src.strOr("modem", "ok"),
            vowifiSource = src.strOr("vowifi", "off"),
        )
    }

    fun parseSmsSendResult(o: JsonObject): SmsSendResult = SmsSendResult(
        via = o.strOr("via", "modem"),
        state = o.strOr("state", "sent"),
        note = o.strOr("note"),
    )

    // --- Bot do Telegram ---

    fun parseTelegramStatus(o: JsonObject): TelegramStatus {
        val pairObj = o.obj("pairing")
        return TelegramStatus(
            loaded = true,
            configured = o.boolNull("configured") ?: false,
            enabled = o.boolNull("enabled") ?: false,
            running = o.boolNull("running") ?: false,
            online = o.boolNull("online") ?: false,
            busy = o.boolNull("busy") ?: false,
            error = o.strOr("error"),
            pairing = pairObj?.takeIf { it.strOr("code").isNotBlank() || it.strOr("link").isNotBlank() }?.let { p ->
                TelegramPairing(
                    link = p.strOr("link"),
                    code = p.strOr("code"),
                    expiresAt = p.longNull("expires_at") ?: 0L,
                )
            },
            lang = o.strOr("lang", "pt").ifBlank { "pt" },
            botUsername = o.strOr("bot_username"),
            ownerName = o.strOr("owner_name"),
            alerts = o.boolNull("alerts") ?: false,
            tempMax = o.dblNull("temp_max") ?: 80.0,
            smsAlert = o.boolNull("sms_alert") ?: false,
            smsText = o.boolNull("sms_text") ?: false,
            smsPush = o.boolNull("sms_push") ?: false,
            importable = o.boolNull("importable") ?: false,
        )
    }
}
