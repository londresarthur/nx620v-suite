package com.nx620v.suite.data

import com.nx620v.suite.core.NxRouterClient
import com.nx620v.suite.core.NxRouterJsonMapper
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.net.URLEncoder
import java.util.Locale
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Thin-client remote gateway delegating all Android app operations to the embedded Go
 * `nx-router` REST/WebSocket/SSE server on `:8620`.
 */
class NxRouterRemoteGateway(
    private val client: NxRouterClient,
) {
    private fun enc(s: String): String = URLEncoder.encode(s, "UTF-8")

    private fun JsonObject.str(k: String): String =
        (get(k) as? JsonPrimitive)?.contentOrNull.orEmpty()

    // --- Telemetry & Reboot Prompt ---

    fun getTelemetry(fresh: Boolean = false): TelemetrySnapshot {
        val path = if (fresh) "/api/telemetry?fresh=true" else "/api/telemetry"
        return NxRouterJsonMapper.parseTelemetry(client.getJson(path, timeoutSec = if (fresh) 30L else null))
    }

    fun getRebootPrompt(): RebootPromptState =
        NxRouterJsonMapper.parseRebootPrompt(client.getJson("/api/boot-profile/status"))

    // --- Router Self-Updater ---

    fun getRouterUpdateStatus(): RouterUpdateStatus =
        NxRouterJsonMapper.parseRouterUpdateStatus(client.getJson("/api/updater/status"))

    fun checkRouterUpdate(): RouterUpdateStatus =
        NxRouterJsonMapper.parseRouterUpdateStatus(client.postJson("/api/updater/check", timeoutSec = 35L))

    fun setRouterAutoUpdate(enabled: Boolean): RouterUpdateStatus =
        NxRouterJsonMapper.parseRouterUpdateStatus(
            client.postJson(
                "/api/updater/settings",
                buildJsonObject { put("auto_update", JsonPrimitive(enabled)) },
            ),
        )

    fun applyRouterUpdate(): RouterUpdateStatus =
        NxRouterJsonMapper.parseRouterUpdateStatus(client.postJson("/api/updater/apply", timeoutSec = 180L))

    fun rollbackRouterUpdate(): RouterUpdateStatus =
        NxRouterJsonMapper.parseRouterUpdateStatus(client.postJson("/api/updater/rollback", timeoutSec = 30L))

    // --- Router Automatic Boot (nx-acs PQC Enroll & Kill Switch) ---

    fun getRouterAcsStatus(): RouterAcsStatus =
        NxRouterJsonMapper.parseRouterAcsStatus(client.getJson("/api/acs/status"))

    fun enrollRouterWithInvite(ticket: String, name: String, adminPass: String): RouterAcsStatus {
        val r = client.postJson(
            "/api/acs/enroll",
            buildJsonObject {
                put("ticket", JsonPrimitive(ticket))
                if (name.isNotBlank()) put("name", JsonPrimitive(name))
                if (adminPass.isNotBlank()) put("admin_pass", JsonPrimitive(adminPass))
            },
            timeoutSec = 45L,
        )
        return NxRouterJsonMapper.parseRouterAcsStatus(r)
    }

    fun revokeRouterAcs(): RouterAcsStatus {
        val r = client.postJson("/api/acs/revoke", timeoutSec = 30L)
        return NxRouterJsonMapper.parseRouterAcsStatus(r)
    }

    fun setRouterAcsAutoReapply(enabled: Boolean): RouterAcsStatus {
        val r = client.postJson(
            "/api/acs/settings",
            buildJsonObject { put("auto_reapply_on_boot", JsonPrimitive(enabled)) },
        )
        return NxRouterJsonMapper.parseRouterAcsStatus(r)
    }

    fun setBootReapplyMode(mode: String): RebootPromptState {
        val r = client.postJson(
            "/api/boot-profile/mode",
            buildJsonObject { put("mode", JsonPrimitive(mode)) },
        )
        return NxRouterJsonMapper.parseRebootPrompt(r)
    }

    fun removeBootProfileItem(key: String): RebootPromptState {
        val r = client.postJson(
            "/api/boot-profile/remove",
            buildJsonObject { put("key", JsonPrimitive(key)) },
        )
        return NxRouterJsonMapper.parseRebootPrompt(r)
    }

    fun dismissRebootPrompt() {
        client.postJson("/api/boot-profile/dismiss")
    }

    fun applyRebootPrompt(keys: Set<String>? = null): String {
        val r = client.postJson(
            "/api/boot-profile/apply",
            buildJsonObject {
                if (keys != null) {
                    put("keys", JsonArray(keys.map { JsonPrimitive(it) }))
                }
            },
            timeoutSec = 90L,
        )
        return r.str("message").ifBlank { "Configurações pós-reboot reaplicadas" }
    }

    // --- Radio ---

    fun readRfPerfProfile(): RfPerfProfile =
        NxRouterJsonMapper.parseRfPerf(client.getJson("/api/radio/rf-perf"))

    fun applyRfPerfProfile(blocks: Map<String, Boolean>, renegotiate: Boolean = true): RfPerfProfile {
        val r = client.postJson(
            "/api/radio/rf-perf",
            buildJsonObject {
                put("blocks", buildJsonObject { blocks.forEach { (k, v) -> put(k, JsonPrimitive(v)) } })
                put("renegotiate", JsonPrimitive(renegotiate))
            },
            timeoutSec = 45L,
        )
        val profObj = (r["profile"] as? JsonObject) ?: r
        return NxRouterJsonMapper.parseRfPerf(profObj)
    }

    fun setRat(mode: String): String {
        client.postJson("/api/radio/rat", buildJsonObject { put("mode", JsonPrimitive(mode)) })
        return "RAT definido para $mode"
    }

    fun set5gOpt(opt: String, cycle: Boolean = true): String {
        client.postJson("/api/radio/5g-opt?opt=${enc(opt)}&cycle=$cycle")
        return "Modo 5G definido para $opt"
    }

    fun set5gSaEnabled(enabled: Boolean): String {
        client.postJson("/api/radio/5g-sa", buildJsonObject { put("enabled", JsonPrimitive(enabled)) })
        return if (enabled) "5G SA ativado" else "5G SA desativado"
    }

    fun lockBands(lte: List<Int>, nr: List<Int>): String {
        client.postJson(
            "/api/radio/lock-bands",
            buildJsonObject {
                put("lte", JsonArray(lte.map { JsonPrimitive(it) }))
                put("nr", JsonArray(nr.map { JsonPrimitive(it) }))
            },
            timeoutSec = 30L,
        )
        return "Aplicadas ${lte.size} bandas LTE + ${nr.size} NR"
    }

    fun lockEarfcn(earfcn: Int, pci: Int?): String {
        client.postJson(
            "/api/radio/lock-earfcn",
            buildJsonObject {
                put("earfcn", JsonPrimitive(earfcn))
                pci?.let { put("pci", JsonPrimitive(it)) }
            },
            timeoutSec = 30L,
        )
        return "EARFCN $earfcn travado"
    }

    fun set4gCellLock(enable: Boolean, earfcn: Int?, pci: Int?): String {
        if (!enable) {
            client.postJson("/api/radio/unlock", timeoutSec = 30L)
            return "Trava 4G removida"
        }
        return lockEarfcn(earfcn ?: 0, pci)
    }

    fun set5gCellLock(enable: Boolean, arfcn: Int?, pci: Int?, scs: Int, band: Int?): String {
        if (!enable) {
            client.postJson("/api/radio/unlock", timeoutSec = 30L)
            return "Trava 5G removida"
        }
        client.postJson(
            "/api/radio/lock-5g",
            buildJsonObject {
                put("enable", JsonPrimitive(true))
                arfcn?.let { put("nrarfcn", JsonPrimitive(it)) }
                pci?.let { put("pci", JsonPrimitive(it)) }
                put("scs", JsonPrimitive(scs))
                band?.let { put("band", JsonPrimitive(it)) }
            },
            timeoutSec = 30L,
        )
        return "Trava 5G aplicada (ARFCN ${arfcn ?: "-"})"
    }

    fun setMimo(tech: String, mode: String): String {
        client.postJson(
            "/api/radio/mimo",
            buildJsonObject {
                put("tech", JsonPrimitive(tech))
                put("mode", JsonPrimitive(mode))
            },
        )
        return "MIMO $tech definido para $mode"
    }

    fun setAntennaExternal(external: Boolean): String {
        client.postJson(
            "/api/suites/wan-cfg",
            buildJsonObject {
                put("updates", buildJsonObject { put("antennaType", JsonPrimitive(if (external) "1" else "0")) })
            },
        )
        return if (external) "Antena externa ativada" else "Antena interna ativada"
    }

    fun setApnIa(apn: String, pdpType: Int): String {
        client.postJson(
            "/api/radio/apn-ia",
            buildJsonObject {
                put("apn", JsonPrimitive(apn))
                put("pdp_type", JsonPrimitive(pdpType))
            },
        )
        return "APN IA atualizada: $apn"
    }

    fun unlockAll(): String {
        client.postJson("/api/radio/unlock", timeoutSec = 30L)
        return "Todas as travas removidas e bandas padrão restauradas"
    }

    fun scanLteBands(bands: List<Int>): List<BandScanEntry> {
        val listParam = bands.joinToString(",")
        val r = client.postJson(
            "/api/radio/scan-bands?bands=${enc(listParam)}",
            timeoutSec = (bands.size * 12L).coerceIn(30L, 180L),
        )
        return NxRouterJsonMapper.parseBandScan(r)
    }

    // --- Perfis de Configuração (Snapshots operacionais sem segredos) ---

    fun getConfigProfiles(): List<ConfigProfileItem> =
        NxRouterJsonMapper.parseConfigProfiles(client.getJson("/api/presets", timeoutSec = 15L))

    fun captureConfigProfile(
        name: String,
        description: String,
        includeRadio: Boolean,
        includeHardware: Boolean,
        includeWifi: Boolean,
    ): List<ConfigProfileItem> {
        val r = client.postJson(
            "/api/presets/capture",
            buildJsonObject {
                put("name", JsonPrimitive(name.trim()))
                if (description.isNotBlank()) put("description", JsonPrimitive(description.trim()))
                put(
                    "include",
                    buildJsonObject {
                        put("radio", JsonPrimitive(includeRadio))
                        put("hardware", JsonPrimitive(includeHardware))
                        put("wifi", JsonPrimitive(includeWifi))
                    },
                )
            },
            timeoutSec = 25L,
        )
        return NxRouterJsonMapper.parseConfigProfiles(r)
    }

    fun importConfigProfile(rawJson: String): List<ConfigProfileItem> {
        val obj = Json.parseToJsonElement(rawJson).jsonObject
        val r = client.postJson("/api/presets/import", obj, timeoutSec = 20L)
        return NxRouterJsonMapper.parseConfigProfiles(r)
    }

    fun exportConfigProfileJson(id: Int): Pair<String, String> =
        client.getText("/api/presets/$id/export", timeoutSec = 15L)

    fun applyConfigProfile(id: Int): String {
        val r = client.postJson("/api/presets/$id/apply", timeoutSec = 60L)
        val warns = (r["warnings"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull }.orEmpty()
        return if (warns.isNotEmpty()) {
            "Perfil aplicado com avisos: ${warns.joinToString("; ")}"
        } else {
            "Perfil aplicado com sucesso"
        }
    }

    fun deleteConfigProfile(id: Int): List<ConfigProfileItem> =
        NxRouterJsonMapper.parseConfigProfiles(client.deleteJson("/api/presets/$id", timeoutSec = 15L))

    // --- Hardware ---

    fun getPdnRrcState(): String =
        runCatching { client.getJson("/api/suites/pdn", timeoutSec = 20L).str("rrc_state") }.getOrDefault("")

    fun getBeamforming(active: Boolean = true, panel: String = ""): BeamformingSnapshot {
        val qs = buildList {
            if (active) add("active=1")
            if (panel.isNotBlank()) add("panel=${enc(panel)}")
        }.joinToString("&")
        val path = if (qs.isEmpty()) "/api/radio/beamforming" else "/api/radio/beamforming?$qs"
        return parseBeamforming(client.getJson(path, timeoutSec = 10L))
    }

    fun stopBeamforming(): BeamformingSnapshot =
        parseBeamforming(client.postJson("/api/radio/beamforming/stop", timeoutSec = 10L))

    fun enableBeamformingDiagStream() {
        client.postJson(
            "/api/suites/diag-stream",
            buildJsonObject {
                put("enabled", JsonPrimitive(true))
                put("port", JsonPrimitive(10001))
            },
            timeoutSec = 20L,
        )
    }

    private fun parseBeamforming(o: JsonObject): BeamformingSnapshot {
        val cell = o["cell"] as? JsonObject
        val pObj = o["panel"] as? JsonObject
        val panel = pObj?.let {
            BeamPanelInfo(
                key = it.str("key"),
                n1 = (it["n1"] as? JsonPrimitive)?.intOrNull ?: 0,
                n2 = (it["n2"] as? JsonPrimitive)?.intOrNull ?: 0,
                ports = (it["ports"] as? JsonPrimitive)?.intOrNull ?: 0,
                cols = (it["cols"] as? JsonPrimitive)?.intOrNull ?: 0,
                rows = (it["rows"] as? JsonPrimitive)?.intOrNull ?: 0,
                source = it.str("source"),
            )
        }
        val prObj = o["precoder"] as? JsonObject
        val precoder = prObj?.let {
            BeamPrecoderInfo(
                rank = (it["rank"] as? JsonPrimitive)?.intOrNull ?: 0,
                cqi = (it["cqi"] as? JsonPrimitive)?.intOrNull,
                cri = (it["cri"] as? JsonPrimitive)?.intOrNull,
                i11 = (it["i1_1"] as? JsonPrimitive)?.intOrNull ?: 0,
                i12 = (it["i1_2"] as? JsonPrimitive)?.intOrNull ?: 0,
                i13 = (it["i1_3"] as? JsonPrimitive)?.intOrNull ?: 0,
                i2 = (it["i2"] as? JsonPrimitive)?.intOrNull ?: 0,
                col = (it["col"] as? JsonPrimitive)?.intOrNull ?: 0,
                row = (it["row"] as? JsonPrimitive)?.intOrNull ?: 0,
                width = (it["width"] as? JsonPrimitive)?.intOrNull ?: 1,
                secondCol = (it["second_col"] as? JsonPrimitive)?.intOrNull,
                secondRow = (it["second_row"] as? JsonPrimitive)?.intOrNull,
                halved = (it["halved"] as? JsonPrimitive)?.booleanOrNull ?: false,
            )
        }
        val trail = (o["trail"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.doubleOrNull?.toFloat() }.orEmpty()
        val ssbs = (o["ssb_beams"] as? JsonArray)?.mapNotNull { el ->
            val m = el as? JsonObject ?: return@mapNotNull null
            val idx = (m["ssb"] as? JsonPrimitive)?.intOrNull ?: return@mapNotNull null
            val rsrp = (m["rsrp"] as? JsonPrimitive)?.doubleOrNull ?: return@mapNotNull null
            BeamSsbInfo(
                ssb = idx,
                serving = (m["serving"] as? JsonPrimitive)?.booleanOrNull ?: false,
                rsrp = rsrp,
                sinr = (m["sinr"] as? JsonPrimitive)?.intOrNull,
            )
        }.orEmpty()
        val ranks = (o["ranks_10s"] as? JsonObject)?.mapNotNull { (k, v) ->
            val rk = k.toIntOrNull() ?: return@mapNotNull null
            val cnt = (v as? JsonPrimitive)?.intOrNull ?: return@mapNotNull null
            rk to cnt
        }?.toMap().orEmpty()
        val taSeen = o["ta_records_seen"] as? JsonObject
        val taMacEvents = (taSeen?.get("0x9584") as? JsonPrimitive)?.intOrNull ?: 0
        return BeamformingSnapshot(
            running = (o["running"] as? JsonPrimitive)?.booleanOrNull ?: false,
            connected = (o["connected"] as? JsonPrimitive)?.booleanOrNull ?: false,
            error = o.str("error"),
            pci = (cell?.get("pci") as? JsonPrimitive)?.intOrNull,
            narfcn = (cell?.get("narfcn") as? JsonPrimitive)?.intOrNull,
            band = (cell?.get("band") as? JsonPrimitive)?.intOrNull,
            panel = panel,
            panelSelected = o.str("panel_selected").ifBlank { "auto" },
            precoder = precoder,
            trail = trail,
            ssbBeams = ssbs,
            csiCount10s = (o["csi_count_10s"] as? JsonPrimitive)?.intOrNull ?: 0,
            ranks10s = ranks,
            puschTxPwr = (o["pusch_tx_pwr"] as? JsonPrimitive)?.doubleOrNull,
            pucchTxPwr = (o["pucch_tx_pwr"] as? JsonPrimitive)?.doubleOrNull,
            pathLossDb = (o["path_loss_db"] as? JsonPrimitive)?.intOrNull,
            ratMode = o.str("rat_mode"),
            nrAvailable = (o["nr_available"] as? JsonPrimitive)?.booleanOrNull ?: true,
            held = (o["held"] as? JsonPrimitive)?.booleanOrNull ?: false,
            heldAgeSec = (o["held_age_sec"] as? JsonPrimitive)?.longOrNull,
            timingAdvance = (o["timing_advance"] as? JsonPrimitive)?.intOrNull,
            taDistanceM = (o["ta_distance_m"] as? JsonPrimitive)?.doubleOrNull,
            taSource = (o["ta_source"] as? JsonPrimitive)?.contentOrNull,
            taTech = (o["ta_tech"] as? JsonPrimitive)?.contentOrNull,
            taScsKhz = (o["ta_scs_khz"] as? JsonPrimitive)?.intOrNull,
            taUpdatedAt = (o["ta_updated_at"] as? JsonPrimitive)?.longOrNull,
            taMacEvents = taMacEvents,
        )
    }

    fun getHardwareOverviewWithClients(): Pair<HardwareOverview, List<LanClientInfo>> {
        val ov = client.getJson("/api/suites/overview")
        val fan = runCatching { client.getJson("/api/fan/status") }.getOrNull()
        val priv = runCatching { client.getJson("/api/suites/privacy") }.getOrNull()
        val diag = runCatching { client.getJson("/api/suites/diag-stream") }.getOrNull()
        val ledsResp = runCatching { client.getJson("/api/hw/leds") }.getOrNull()
        val sleepResp = runCatching { client.getJson("/api/power/sleep") }.getOrNull()
        val sleepDiagResp = runCatching { client.getJson("/api/power/sleep/diag") }.getOrNull()
        val merged = buildJsonObject {
            ov.forEach { (k, v) -> put(k, v) }
            if (fan != null) put("fan", fan)
            if (priv != null) put("privacy", priv)
            if (diag != null) put("diag_stream", diag)
            val ledsArr = ledsResp?.get("leds")
            if (ledsArr != null) put("leds", ledsArr)
            if (sleepResp != null) put("sleep", sleepResp)
            if (sleepDiagResp != null) put("sleep_diag", sleepDiagResp)
        }
        return NxRouterJsonMapper.parseHardware(merged) to NxRouterJsonMapper.parseLanClients(ov)
    }

    fun getHardwareOverview(): HardwareOverview = getHardwareOverviewWithClients().first

    fun setFanConfig(mode: String, manualGear: Int, t1: Double, t2: Double, t3: Double, hyst: Double): String {
        client.postJson(
            "/api/fan/config",
            buildJsonObject {
                put("mode", JsonPrimitive(mode))
                put("manual_gear", JsonPrimitive(manualGear))
                put("temp_low", JsonPrimitive(t1))
                put("temp_mid", JsonPrimitive(t2))
                put("temp_turbo", JsonPrimitive(t3))
                put("hysteresis", JsonPrimitive(hyst))
            },
        )
        return when (mode) {
            "factory" -> "Cooler devolvido ao thermal_engine"
            "manual" -> "Cooler fixado em Gear $manualGear"
            "curve" -> "Curva térmica ativa no nx-router"
            else -> "Cooler atualizado"
        }
    }

    fun setCpuGovernor(gov: String): String {
        client.postJson("/api/suites/cpu-governor", buildJsonObject { put("governor", JsonPrimitive(gov)) })
        return "CPU governor: $gov"
    }

    fun setHwnat(enabled: Boolean): String {
        client.postJson("/api/suites/hwnat", buildJsonObject { put("enabled", JsonPrimitive(enabled)) })
        return if (enabled) "HWNAT ativado" else "HWNAT desativado"
    }

    fun setSwitchOption(hwLed: Boolean?, portMirror: Boolean?): String {
        client.postJson(
            "/api/suites/switch",
            buildJsonObject {
                hwLed?.let { put("hw_led", JsonPrimitive(if (it) 1 else 0)) }
                portMirror?.let { put("port_mirror", JsonPrimitive(if (it) 1 else 0)) }
            },
        )
        return "Switch RTL8367S atualizado"
    }

    fun setLed(name: String, brightness: Int): String {
        client.postJson(
            "/api/hw/leds",
            buildJsonObject {
                put("name", JsonPrimitive(name))
                put("brightness", JsonPrimitive(brightness))
            },
        )
        return "LED $name → $brightness"
    }

    fun runNetworkDiag(tool: String, target: String): String {
        val r = client.postJson(
            "/api/suites/diag",
            buildJsonObject {
                put("tool", JsonPrimitive(tool))
                put("target", JsonPrimitive(target))
                put("count", JsonPrimitive(4))
            },
            timeoutSec = 45L,
        )
        return r.str("output").ifBlank { r.str("raw") }
    }

    fun getLanClients(): List<LanClientInfo> {
        val ov = client.getJson("/api/suites/overview")
        return NxRouterJsonMapper.parseLanClients(ov)
    }

    fun revertAllMods(): String {
        client.postJson("/api/suites/revert-all", timeoutSec = 45L)
        return "Todas as modificações revertidas ao padrão"
    }

    fun setTelemetryPrivacy(block: Boolean): PrivacyStatus {
        val r = client.postJson(if (block) "/api/suites/privacy/disable" else "/api/suites/privacy/revert")
        val privObj = (r["status"] as? JsonObject) ?: (r["privacy"] as? JsonObject) ?: r
        return NxRouterJsonMapper.parseHardware(buildJsonObject { put("privacy", privObj) }).privacy
    }

    fun getDiagStreamRunning(): Boolean =
        runCatching { (client.getJson("/api/suites/diag-stream", timeoutSec = 8L)["running"] as? JsonPrimitive)?.booleanOrNull ?: false }
            .getOrDefault(false)

    fun setDiagStream(enabled: Boolean, port: Int, ifNoClients: Boolean = false): DiagStreamStatus {
        val r = client.postJson(
            "/api/suites/diag-stream",
            buildJsonObject {
                put("enabled", JsonPrimitive(enabled))
                put("port", JsonPrimitive(port))
                if (ifNoClients) put("if_no_clients", JsonPrimitive(true))
            },
        )
        return NxRouterJsonMapper.parseHardware(buildJsonObject { put("diag_stream", r) }).diagStream
    }

    fun cycleRadio() {
        client.postJson("/api/radio/cycle", timeoutSec = 25L)
    }

    fun controlMobiledog(action: String): String {
        client.postJson("/api/hw/mobiledog?action=${enc(action)}")
        return "mobiledog: $action"
    }

    fun powerAction(action: String): String {
        client.postJson("/api/suites/power", buildJsonObject { put("action", JsonPrimitive(action)) })
        return "Ação de energia '$action' enviada"
    }

    fun startSleep(level: String, timerSec: Int): String {
        client.postJson(
            "/api/power/sleep",
            buildJsonObject {
                put("level", JsonPrimitive(level))
                put("timer_sec", JsonPrimitive(timerSec))
                put("source", JsonPrimitive("android"))
            },
            timeoutSec = 15L,
        )
        return if (level == "eco") {
            "Entrando em Eco Conectado (Wi-Fi e LEDs serão desligados)"
        } else {
            "Suspensão S3 agendada ($level)"
        }
    }

    fun wakeFromSleep(reason: String = "manual"): String {
        client.postJson(
            "/api/power/wake",
            buildJsonObject { put("reason", JsonPrimitive(reason)) },
            timeoutSec = 25L,
        )
        return "Roteador acordado! Wi-Fi e LEDs restaurados."
    }

    fun getSleepDiagStatus(): SleepDiagStatusInfo =
        NxRouterJsonMapper.parseSleepDiagStatus(client.getJson("/api/power/sleep/diag", timeoutSec = 10L))

    fun startSleepDiag(includeS3Max: Boolean): SleepDiagStatusInfo {
        val r = client.postJson(
            "/api/power/sleep/diag/start",
            buildJsonObject { put("include_s3_max", JsonPrimitive(includeS3Max)) },
            timeoutSec = 15L,
        )
        val diagObj = (r["diag"] as? JsonObject) ?: r
        return NxRouterJsonMapper.parseSleepDiagStatus(diagObj)
    }

    fun downloadSleepDiagMarkdown(): Pair<String, String> =
        client.getText("/api/power/sleep/diag/report.md", timeoutSec = 20L)

    fun runQuickDiag(): QuickDiagResultInfo =
        NxRouterJsonMapper.parseQuickDiag(client.getJson("/api/net/quick-check", timeoutSec = 15L))

    // --- Starlink D2D ---

    fun getStarlinkStatus(): StarlinkStatus =
        NxRouterJsonMapper.parseStarlink(client.getJson("/api/starlink/status"))

    fun activateStarlink(
        earfcn: Int,
        plmn: String,
        apn: String,
        ipv4Only: Boolean,
        fastPdn: Boolean,
        pauseMobiledog: Boolean,
        forcePlmn: Boolean,
        keepalive: Boolean,
    ): String {
        client.postJson(
            "/api/starlink/activate",
            buildJsonObject {
                put("earfcn", JsonPrimitive(earfcn))
                put("plmn", JsonPrimitive(plmn))
                put("apn", JsonPrimitive(apn))
                put("ipv4_only", JsonPrimitive(ipv4Only))
                put("fast_pdn", JsonPrimitive(fastPdn))
                put("pause_mobiledog", JsonPrimitive(pauseMobiledog))
                put("force_plmn", JsonPrimitive(forcePlmn))
                put("keepalive", JsonPrimitive(keepalive))
            },
            timeoutSec = 45L,
        )
        return "Modo Starlink D2D ativado no nx-router"
    }

    fun deactivateStarlink(): String {
        val r = client.postJson("/api/starlink/restore", timeoutSec = 45L)
        val rat = r.str("restored_rat")
        return if (rat.isNotBlank()) "Configuração anterior restaurada ($rat)" else "Configuração anterior restaurada"
    }

    fun fastPdnStarlink(apn: String): String {
        client.postJson("/api/starlink/trigger-pdn?apn=${enc(apn)}", timeoutSec = 30L)
        return "PDN disparado ($apn)"
    }

    // --- Wi-Fi ---

    fun getWifiState(): WifiFullState =
        NxRouterJsonMapper.parseWifi(client.getJson("/api/wifi/state", timeoutSec = 25L))

    fun applyWifi160Mhz(channel: Int, forceReprime: Boolean): WifiBase2Status {
        val r = client.postJson(
            "/api/wifi/force-160",
            buildJsonObject {
                put("channel", JsonPrimitive(channel))
                put("force_reprime", JsonPrimitive(forceReprime))
            },
            timeoutSec = 30L,
        )
        val wrapper = if (r["base2"] is JsonObject) r else buildJsonObject { put("base2", r) }
        return NxRouterJsonMapper.parseWifi(wrapper).base2
    }

    fun revertWifi160Mhz(): String {
        client.postJson("/api/wifi/revert-160-ram", timeoutSec = 30L)
        return "Wi-Fi 160 MHz revertido para configuração padrão"
    }

    fun downloadWifiDebugMarkdown(): Pair<String, String> =
        client.getText("/api/wifi/debug-report.md", timeoutSec = 35L)

    fun setWifiTxPowerLive(iface: String, percent: Int): WifiTxPowerLiveResult {
        val r = client.postJson(
            "/api/wifi/txpower-live",
            buildJsonObject {
                put("iface", JsonPrimitive(iface))
                put("percent", JsonPrimitive(percent))
            },
        )
        return WifiTxPowerLiveResult(
            iface = iface,
            percent = (r["percent"] as? JsonPrimitive)?.intOrNull ?: percent,
            powerDropDbm = (r["power_drop_dbm"] as? JsonPrimitive)?.intOrNull,
            percentageEnabled = (r["percentage_enabled"] as? JsonPrimitive)?.booleanOrNull,
            message = r.str("message").ifBlank { "TxPower $iface → $percent%" },
        )
    }

    fun setWifiRadioEnabled(stack: String, enabled: Boolean): String {
        client.postJson(
            "/api/wifi/radio",
            buildJsonObject {
                put("stack", JsonPrimitive(stack))
                put(
                    "updates",
                    buildJsonObject {
                        put("enable", JsonPrimitive(if (enabled) "1" else "0"))
                    },
                )
            },
            timeoutSec = 25L,
        )
        return if (enabled) "Rádio Wi-Fi ativado" else "Rádio Wi-Fi desativado"
    }

    fun updateWifiSsid(
        iface: String,
        ssid: String,
        password: String?,
        hidden: Boolean,
        channel: Int?,
        autoChannel: Boolean?,
        bandwidth: String?,
        securityMode: String?,
    ): String {
        client.postJson(
            "/api/wifi/ssid",
            buildJsonObject {
                put("iface", JsonPrimitive(iface))
                put("ssid", JsonPrimitive(ssid))
                if (!password.isNullOrBlank()) put("password", JsonPrimitive(password))
                put("hidden", JsonPrimitive(hidden))
                if (!securityMode.isNullOrBlank()) put("mode_enabled", JsonPrimitive(securityMode))
            },
            timeoutSec = 30L,
        )
        if (channel != null || autoChannel != null || !bandwidth.isNullOrBlank()) {
            val stack = if (iface == "rai0") "2,0,0,0,0,0" else "1,0,0,0,0,0"
            client.postJson(
                "/api/wifi/radio",
                buildJsonObject {
                    put("stack", JsonPrimitive(stack))
                    put(
                        "updates",
                        buildJsonObject {
                            put("enable", JsonPrimitive("1"))
                            autoChannel?.let { put("autoChannelEnable", JsonPrimitive(if (it) "1" else "0")) }
                            channel?.let { put("channel", JsonPrimitive(it.toString())) }
                            if (!bandwidth.isNullOrBlank()) {
                                put("operatingChannelBandwidth", JsonPrimitive(bandwidth))
                                if (bandwidth.equals("160MHz", ignoreCase = true)) {
                                    put("IEEE80211hEnabled", JsonPrimitive("1"))
                                }
                            }
                        },
                    )
                },
                timeoutSec = 30L,
            )
        }
        return "Wi-Fi atualizado ($ssid)"
    }

    fun siteSurvey(iface: String): String {
        val r = client.postJson("/api/wifi/survey?iface=${enc(iface)}", timeoutSec = 35L)
        return r.str("raw").ifBlank { r.str("output") }
    }

    // --- eSIM ---

    fun readEsimInfo(): EsimInfo =
        NxRouterJsonMapper.parseEsim(client.getJson("/api/esim/info", timeoutSec = 45L))

    fun enableEsimProfile(iccid: String, resetMode: String): String {
        client.postJson(
            "/api/esim/enable",
            buildJsonObject {
                put("iccid", JsonPrimitive(iccid))
                put("reset", JsonPrimitive(resetMode))
            },
            timeoutSec = 60L,
        )
        return "Perfil eSIM ativado"
    }

    fun setEsimNickname(iccid: String, nickname: String): String {
        client.postJson(
            "/api/esim/nickname",
            buildJsonObject {
                put("iccid", JsonPrimitive(iccid))
                put("nickname", JsonPrimitive(nickname))
            },
            timeoutSec = 30L,
        )
        return "Apelido do perfil atualizado"
    }

    fun deleteEsimProfile(iccid: String, confirmLast4: String): String {
        client.postJson(
            "/api/esim/delete",
            buildJsonObject {
                put("iccid", JsonPrimitive(iccid))
                put("confirm", JsonPrimitive(confirmLast4))
            },
            timeoutSec = 45L,
        )
        return "Perfil eSIM removido"
    }

    // --- Speedtest ---

    fun getSpeedtestStatus(): Pair<OoklaStatus, Int> {
        val r = client.getJson("/api/speedtest/status")
        val st = NxRouterJsonMapper.parseOoklaStatus(r)
        val cat = (r["csv_catalog_count"] as? JsonPrimitive)?.intOrNull ?: 0
        return st to cat
    }

    fun installOokla(): OoklaStatus {
        val r = client.postJson("/api/speedtest/install", buildJsonObject { put("force", JsonPrimitive(false)) }, timeoutSec = 120L)
        return NxRouterJsonMapper.parseOoklaStatus(r)
    }

    fun listOoklaServers(query: String = "", refresh: Boolean = false): Pair<List<OoklaServer>, Int> {
        val r = client.getJson("/api/speedtest/servers?q=${enc(query)}&refresh=$refresh&limit=60", timeoutSec = 30L)
        val list = NxRouterJsonMapper.parseOoklaServers(r)
        val cat = (r["catalog_count"] as? JsonPrimitive)?.intOrNull ?: 0
        return list to cat
    }

    fun syncOoklaCatalog(force: Boolean = true): Int {
        val r = client.postJson("/api/speedtest/servers/sync", buildJsonObject { put("force", JsonPrimitive(force)) }, timeoutSec = 60L)
        return (r["count"] as? JsonPrimitive)?.intOrNull ?: 0
    }

    fun loadSpeedtestHistory(): List<SpeedtestHistoryItem> =
        NxRouterJsonMapper.parseSpeedtestHistory(client.getJson("/api/speedtest/history?limit=50"))

    fun clearSpeedtestHistory() {
        client.deleteJson("/api/speedtest/history")
    }

    fun runWanSpeedtest(
        server: OoklaServer?,
        rfSummary: String,
        peakTempC: Double?,
        cancelled: AtomicBoolean,
        onProgress: (SpeedtestLiveState) -> Unit,
    ): SpeedtestLiveState {
        // Ensure EULA is accepted on nx-router before starting WAN run
        runCatching { client.postJson("/api/speedtest/eula", buildJsonObject { put("accepted", JsonPrimitive(true)) }) }
        var live = SpeedtestLiveState(
            running = true,
            mode = "wan",
            phase = "init",
            progress = 0.05f,
            rfSummary = rfSummary,
            peakTempC = peakTempC,
            detail = "Iniciando Speedtest WAN no NX620v...",
        )
        onProgress(live)

        client.postJson(
            "/api/speedtest/wan/start",
            buildJsonObject {
                if (server != null && server.id > 0) {
                    put("server_id", JsonPrimitive(server.id))
                    put(
                        "server",
                        buildJsonObject {
                            put("id", JsonPrimitive(server.id))
                            put("name", JsonPrimitive(server.name))
                            put("location", JsonPrimitive(server.location))
                            put("country", JsonPrimitive(server.country))
                            put("host", JsonPrimitive(server.host))
                        },
                    )
                }
                put("note", JsonPrimitive("Android"))
            },
        )

        val dlCurve = mutableListOf<Double>()
        val ulCurve = mutableListOf<Double>()
        client.streamSpeedtestSse(
            onEvent = { ev ->
                val type = ev.str("type")
                when (type) {
                    "phase" -> {
                        live = live.copy(phase = ev.str("phase"), detail = ev.str("phase"))
                    }
                    "ping" -> {
                        val ms = (ev["latency_ms"] as? JsonPrimitive)?.doubleOrNull
                        val jit = (ev["jitter_ms"] as? JsonPrimitive)?.doubleOrNull
                        live = live.copy(phase = "ping", pingMs = ms, jitterMs = jit, progress = 0.12f)
                    }
                    "download" -> {
                        val mbps = (ev["mbps"] as? JsonPrimitive)?.doubleOrNull
                        val p = (ev["progress"] as? JsonPrimitive)?.doubleOrNull?.toFloat() ?: 0f
                        if (mbps != null) dlCurve.add(mbps)
                        live = live.copy(
                            phase = "download",
                            liveMbps = mbps,
                            downloadMbps = mbps,
                            progress = 0.15f + p * 0.40f,
                            dlCurve = dlCurve.toList(),
                        )
                    }
                    "upload" -> {
                        val mbps = (ev["mbps"] as? JsonPrimitive)?.doubleOrNull
                        val p = (ev["progress"] as? JsonPrimitive)?.doubleOrNull?.toFloat() ?: 0f
                        if (mbps != null) ulCurve.add(mbps)
                        live = live.copy(
                            phase = "upload",
                            liveMbps = mbps,
                            uploadMbps = mbps,
                            progress = 0.55f + p * 0.40f,
                            ulCurve = ulCurve.toList(),
                        )
                    }
                    "done" -> {
                        val saved = ev["saved_run"] as? JsonObject
                        val dl = (saved?.get("dl_mbps") as? JsonPrimitive)?.doubleOrNull ?: live.downloadMbps
                        val ul = (saved?.get("ul_mbps") as? JsonPrimitive)?.doubleOrNull ?: live.uploadMbps
                        val ping = (saved?.get("ping_ms") as? JsonPrimitive)?.doubleOrNull ?: live.pingMs
                        val jit = (saved?.get("jitter_ms") as? JsonPrimitive)?.doubleOrNull ?: live.jitterMs
                        val loss = (saved?.get("packet_loss") as? JsonPrimitive)?.doubleOrNull
                        val srv = listOf(saved?.str("server_name").orEmpty(), saved?.str("server_location").orEmpty())
                            .filter { it.isNotBlank() }.joinToString(" · ")
                        live = live.copy(
                            running = false,
                            phase = "done",
                            progress = 1f,
                            downloadMbps = dl,
                            uploadMbps = ul,
                            pingMs = ping,
                            jitterMs = jit,
                            packetLossPct = loss,
                            serverLabel = srv.ifBlank { live.serverLabel },
                            resultUrl = saved?.str("result_url").orEmpty(),
                            rfSummary = saved?.str("rf_summary").orEmpty().ifBlank { rfSummary },
                            detail = "Concluído · DL ${String.format(Locale.US, "%.1f", dl ?: 0.0)} / UL ${String.format(Locale.US, "%.1f", ul ?: 0.0)} Mbps",
                        )
                    }
                    "cancelled" -> {
                        live = live.copy(running = false, phase = "cancelled", detail = "Cancelado")
                    }
                    "error" -> {
                        live = live.copy(running = false, phase = "error", detail = ev.str("error").ifBlank { "Erro no Speedtest WAN" })
                    }
                }
                onProgress(live)
            },
            stopCondition = { ev ->
                cancelled.get() || ev.str("type") in setOf("done", "cancelled", "error")
            },
        )
        return live
    }

    fun cancelSpeedtest() {
        runCatching { client.postJson("/api/speedtest/cancel") }
    }

    // --- NetLoad ---

    fun getNetloadStatus(): NetloadState =
        NxRouterJsonMapper.parseNetloadState(client.getJson("/api/speedtest/netload/status"))

    fun startNetload(
        serverCode: String,
        customUrl: String,
        threads: Int,
        rateMbps: Double,
        durationSec: Long,
        targetMb: Long,
    ): NetloadState {
        val r = client.postJson(
            "/api/speedtest/netload/start",
            buildJsonObject {
                put("server_code", JsonPrimitive(serverCode))
                if (customUrl.isNotBlank()) put("custom_url", JsonPrimitive(customUrl))
                put("threads", JsonPrimitive(threads))
                put("rate_limit_mbps", JsonPrimitive(rateMbps))
                put("duration_sec", JsonPrimitive(durationSec))
                put("target_mb", JsonPrimitive(targetMb))
            },
            timeoutSec = 25L,
        )
        return NxRouterJsonMapper.parseNetloadState(r)
    }

    fun controlNetload(
        pause: Boolean?,
        rateMbps: Double?,
        threads: Int?,
        extendSec: Long?,
        stop: Boolean,
    ): NetloadState {
        if (stop) {
            return NxRouterJsonMapper.parseNetloadState(client.postJson("/api/speedtest/netload/stop"))
        }
        val r = client.postJson(
            "/api/speedtest/netload/control",
            buildJsonObject {
                pause?.let { put("pause", JsonPrimitive(it)) }
                rateMbps?.let { put("rate_limit_mbps", JsonPrimitive(it)) }
                threads?.let { put("threads", JsonPrimitive(it)) }
                extendSec?.let { put("extend_sec", JsonPrimitive(it)) }
            },
        )
        return NxRouterJsonMapper.parseNetloadState(r)
    }

    fun resetNetload(): NetloadState =
        NxRouterJsonMapper.parseNetloadState(client.postJson("/api/speedtest/netload/reset"))

    // --- Comms ---

    fun getSimInfo(): SimInfo =
        NxRouterJsonMapper.parseSimInfo(client.getJson("/api/sim/info"))

    fun readSms(box: Int): String =
        client.getJson("/api/sms/list?box=$box").str("raw")

    fun readUnifiedSms(box: Int): UnifiedSmsInbox =
        NxRouterJsonMapper.parseUnifiedSmsInbox(client.getJson("/api/sms/inbox?box=$box", timeoutSec = 25L))

    fun sendSms(number: String, text: String): String =
        client.postJson(
            "/api/sms/send",
            buildJsonObject {
                put("number", JsonPrimitive(number))
                put("text", JsonPrimitive(text))
            },
        ).str("raw")

    fun sendUnifiedSms(number: String, text: String, via: String, lang: String = "pt"): SmsSendResult =
        NxRouterJsonMapper.parseSmsSendResult(
            client.postJson(
                "/api/sms/send?lang=${enc(lang)}",
                buildJsonObject {
                    put("number", JsonPrimitive(number.trim()))
                    put("text", JsonPrimitive(text.trim()))
                    put("via", JsonPrimitive(via))
                },
                timeoutSec = 45L,
            ),
        )

    fun sendUssd(code: String): String =
        client.postJson("/api/ussd/send?code=${enc(code)}", timeoutSec = 30L).str("raw")

    // --- Engineering ---

    fun sendAt(cmd: String): String =
        client.postJson("/api/eng/at", buildJsonObject { put("cmd", JsonPrimitive(cmd)) }, timeoutSec = 25L)
            .let { it.str("output").ifBlank { it.str("raw") } }

    fun runShell(cmd: String): String =
        client.postJson(
            "/api/suites/cli",
            buildJsonObject {
                put("suite", JsonPrimitive("shell"))
                put("args", JsonPrimitive(cmd))
            },
            timeoutSec = 30L,
        ).let { it.str("output").ifBlank { it.str("raw") } }

    fun fetchLogs(source: String, lines: Int = 120, filter: String = ""): String {
        val normSrc = if (source == "ubus") "ubus_log" else source
        return client.getJson("/api/suites/logs?source=${enc(normSrc)}&lines=$lines&filt=${enc(filter)}")
            .let { it.str("output").ifBlank { it.str("raw") } }
    }

    fun runTr181(oid: String, op: String, stack: String, kv: String): String {
        val dataObj = buildJsonObject {
            if (stack.isNotBlank()) put("stack", JsonPrimitive(stack.trim()))
            kv.lines().forEach { rawLine ->
                val ln = rawLine.trim()
                if (ln.isEmpty()) return@forEach
                val idx = ln.indexOf('=')
                if (idx > 0) {
                    val k = ln.substring(0, idx).trim()
                    val v = ln.substring(idx + 1).trim()
                    if (k.isNotEmpty()) put(k, JsonPrimitive(v))
                }
            }
        }
        return client.postJson(
            "/api/eng/tr181",
            buildJsonObject {
                put("oid", JsonPrimitive(oid.trim()))
                put("operation", JsonPrimitive(op.trim().ifBlank { "go" }))
                put("data", dataObj)
            },
        ).toString()
    }

    // --- Boot-All Reapply, Quick Fan, RF Sessions & Anatel ---

    fun toggleAllBootReapply(enabled: Boolean): String {
        client.postJson("/api/suites/boot-all", buildJsonObject { put("enabled", JsonPrimitive(enabled)) })
        return if (enabled) "Reaplicação pós-boot ativada (Sistema, Wi-Fi 160M, Cooler)" else "Reaplicação pós-boot desativada"
    }

    fun setQuickFan(modeOrGear: String): String {
        val body = when (modeOrGear) {
            "factory", "curve" -> buildJsonObject { put("mode", JsonPrimitive(modeOrGear)) }
            else -> buildJsonObject {
                put("mode", JsonPrimitive("manual"))
                put("manual_gear", JsonPrimitive(modeOrGear.toIntOrNull()?.coerceIn(0, 3) ?: 2))
            }
        }
        val r = client.postJson("/api/fan/config", body)
        val m = r.str("mode").uppercase(Locale.US)
        val gName = r.str("gear_name")
        val pct = (r["pct"] as? JsonPrimitive)?.intOrNull
        return if (gName.isNotBlank() && pct != null) "Cooler → $m ($gName · $pct%)" else "Cooler atualizado"
    }

    fun getSessions(): Pair<Int?, List<RfSessionInfo>> =
        NxRouterJsonMapper.parseSessions(client.getJson("/api/sessions"))

    fun startSession(name: String): Pair<Int?, List<RfSessionInfo>> {
        val r = client.postJson("/api/sessions/start?name=${enc(name.ifBlank { "Sessão RF" })}")
        val sid = (r["session_id"] as? JsonPrimitive)?.intOrNull
        val (_, list) = NxRouterJsonMapper.parseSessions(r)
        return sid to list
    }

    fun stopSession(): Pair<Int?, List<RfSessionInfo>> {
        val r = client.postJson("/api/sessions/stop")
        val (_, list) = NxRouterJsonMapper.parseSessions(r)
        return null to list
    }

    fun deleteSession(id: Int): Pair<Int?, List<RfSessionInfo>> =
        NxRouterJsonMapper.parseSessions(client.deleteJson("/api/sessions/$id"))

    fun sessionExportUrl(id: Int, fmt: String): String {
        val pinParam = if (client.uiPin.isNotEmpty()) "&pin=${enc(client.uiPin)}" else ""
        return "${client.baseUrl}/api/sessions/$id/export?fmt=${enc(fmt)}$pinParam"
    }

    fun getAnatelStatus(): AnatelStatus =
        NxRouterJsonMapper.parseAnatelStatus(client.getJson("/api/anatel/status"))

    fun syncAnatel(uf: String): AnatelSyncState {
        val ufs = if (uf.isBlank()) JsonArray(emptyList()) else JsonArray(listOf(JsonPrimitive(uf.uppercase(Locale.US))))
        val r = client.postJson("/api/anatel/sync", buildJsonObject { put("ufs", ufs) }, timeoutSec = 30L)
        return NxRouterJsonMapper.parseAnatelSync((r["sync"] as? JsonObject) ?: r)
    }

    fun getAntennaCoords(): Pair<String, String> {
        val boot = client.getJson("/api/bootstrap", timeoutSec = 8L)
        val settings = boot["settings"] as? JsonObject
        val lat = (settings?.get("antenna_lat") as? JsonPrimitive)?.contentOrNull.orEmpty()
        val lon = (settings?.get("antenna_lon") as? JsonPrimitive)?.contentOrNull.orEmpty()
        return lat to lon
    }

    fun saveAntennaCoords(lat: String, lon: String) {
        client.postJson(
            "/api/settings",
            buildJsonObject {
                put("antenna_lat", JsonPrimitive(lat.trim()))
                put("antenna_lon", JsonPrimitive(lon.trim()))
            },
        )
    }

    fun queryAnatelSites(
        refLat: Double? = null,
        refLon: Double? = null,
        radiusKm: Double = 10.0,
        operator: String = "",
        tech: String = "",
        band: String = "",
        search: String = "",
        massiveMimo: Boolean = false,
        showSei: Boolean = true,
        seiOnly: Boolean = false,
        limit: Int = 250,
    ): List<AnatelSite> {
        val params = mutableListOf("limit=$limit")
        val q = search.trim()
        if (q.isNotEmpty()) {
            params.add("search=${enc(q)}")
        } else if (refLat != null && refLon != null) {
            val dLat = radiusKm / 111.0
            val dLon = radiusKm / (111.0 * kotlin.math.abs(kotlin.math.cos(Math.toRadians(refLat))).coerceAtLeast(0.2))
            params.add("south=${String.format(Locale.US, "%.5f", refLat - dLat)}")
            params.add("north=${String.format(Locale.US, "%.5f", refLat + dLat)}")
            params.add("west=${String.format(Locale.US, "%.5f", refLon - dLon)}")
            params.add("east=${String.format(Locale.US, "%.5f", refLon + dLon)}")
            params.add("lat=${String.format(Locale.US, "%.5f", refLat)}")
            params.add("lon=${String.format(Locale.US, "%.5f", refLon)}")
        }
        if (operator.isNotBlank()) params.add("operator=${enc(operator)}")
        if (tech.isNotBlank()) params.add("tech=${enc(tech)}")
        if (band.isNotBlank()) params.add("band=${enc(band.trim())}")
        if (massiveMimo) params.add("massive_mimo=true")
        if (seiOnly) params.add("sei_only=true") else if (!showSei) params.add("show_sei=false")
        val r = client.getJson("/api/anatel/sites?${params.joinToString("&")}", timeoutSec = 20L)
        return NxRouterJsonMapper.parseAnatelSites(r, refLat = refLat, refLon = refLon)
    }

    fun queryAnatelSitesInBounds(
        south: Double,
        north: Double,
        west: Double,
        east: Double,
        operator: String = "",
        tech: String = "",
        band: String = "",
        massiveMimo: Boolean = false,
        showSei: Boolean = true,
        seiOnly: Boolean = false,
        limit: Int = 1200,
        refLat: Double? = null,
        refLon: Double? = null,
    ): List<AnatelSite> {
        val params = mutableListOf(
            "south=${String.format(Locale.US, "%.5f", south)}",
            "north=${String.format(Locale.US, "%.5f", north)}",
            "west=${String.format(Locale.US, "%.5f", west)}",
            "east=${String.format(Locale.US, "%.5f", east)}",
            "limit=$limit",
        )
        if (operator.isNotBlank()) params.add("operator=${enc(operator)}")
        if (tech.isNotBlank()) params.add("tech=${enc(tech)}")
        if (band.isNotBlank()) params.add("band=${enc(band.trim())}")
        if (massiveMimo) params.add("massive_mimo=true")
        if (seiOnly) params.add("sei_only=true") else if (!showSei) params.add("show_sei=false")
        val r = client.getJson("/api/anatel/sites?${params.joinToString("&")}", timeoutSec = 20L)
        return NxRouterJsonMapper.parseAnatelSites(r, refLat = refLat, refLon = refLon)
    }

    fun queryAnatelClusters(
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
    ): Pair<Int, List<com.nx620v.suite.data.AnatelCluster>> {
        val params = mutableListOf(
            "south=${String.format(Locale.US, "%.5f", south)}",
            "north=${String.format(Locale.US, "%.5f", north)}",
            "west=${String.format(Locale.US, "%.5f", west)}",
            "east=${String.format(Locale.US, "%.5f", east)}",
            "zoom=${String.format(Locale.US, "%.2f", zoom)}",
        )
        if (operator.isNotBlank()) params.add("operator=${enc(operator)}")
        if (tech.isNotBlank()) params.add("tech=${enc(tech)}")
        if (band.isNotBlank()) params.add("band=${enc(band.trim())}")
        if (massiveMimo) params.add("massive_mimo=true")
        if (seiOnly) params.add("sei_only=true") else if (!showSei) params.add("show_sei=false")
        val r = client.getJson("/api/anatel/clusters?${params.joinToString("&")}", timeoutSec = 20L)
        return NxRouterJsonMapper.parseAnatelClusters(r)
    }

    // --- WireGuard VPN ---

    fun getWireguardStatus(): WgStatus =
        NxRouterJsonMapper.parseWireguardStatus(client.getJson("/api/wireguard/status", timeoutSec = 15L))

    fun updateWireguardServer(
        enabled: Boolean,
        listenPort: Int,
        addressV4: String,
        addressV6: String,
        dns: String,
        mtu: Int,
        endpoint: String,
        allowPanelAccess: Boolean,
    ): WgStatus {
        val r = client.postJson(
            "/api/wireguard/server/config",
            buildJsonObject {
                put("enabled", JsonPrimitive(enabled))
                put("listen_port", JsonPrimitive(listenPort))
                put("address_v4", JsonPrimitive(addressV4.trim()))
                put("address_v6", JsonPrimitive(addressV6.trim()))
                put("dns", JsonPrimitive(dns.trim()))
                put("mtu", JsonPrimitive(mtu))
                put("endpoint", JsonPrimitive(endpoint.trim()))
                put("allow_panel_access", JsonPrimitive(allowPanelAccess))
            },
            timeoutSec = 25L,
        )
        return NxRouterJsonMapper.parseWireguardStatus(r)
    }

    fun addWireguardPeer(
        name: String,
        accessMode: String,
        usePsk: Boolean,
        allowPanelAccess: Boolean? = null,
    ): Pair<WgStatus, WgPeerExport?> {
        val r = client.postJson(
            "/api/wireguard/server/peers",
            buildJsonObject {
                put("name", JsonPrimitive(name))
                put("access_mode", JsonPrimitive(accessMode))
                put("use_psk", JsonPrimitive(usePsk))
                if (allowPanelAccess != null) put("allow_panel_access", JsonPrimitive(allowPanelAccess))
            },
            timeoutSec = 20L,
        )
        val stObj = (r["status"] as? JsonObject) ?: r
        val st = NxRouterJsonMapper.parseWireguardStatus(stObj)
        val conf = r.str("conf")
        val pid = r.str("peer_id")
        val exp = if (conf.isNotBlank() && pid.isNotBlank()) {
            WgPeerExport(
                peerId = pid,
                name = name,
                filename = "wg-${name.lowercase(Locale.US).replace(Regex("[^a-z0-9_-]+"), "-")}.conf",
                conf = conf,
            )
        } else null
        return st to exp
    }

    fun updateWireguardPeer(
        id: String,
        enabled: Boolean? = null,
        allowPanelAccess: Boolean? = null,
    ): WgStatus {
        val r = client.putJson(
            "/api/wireguard/server/peers/$id",
            buildJsonObject {
                if (enabled != null) put("enabled", JsonPrimitive(enabled))
                if (allowPanelAccess != null) put("allow_panel_access", JsonPrimitive(allowPanelAccess))
            },
            timeoutSec = 20L,
        )
        return NxRouterJsonMapper.parseWireguardStatus(r)
    }

    fun deleteWireguardPeer(id: String): WgStatus =
        NxRouterJsonMapper.parseWireguardStatus(client.deleteJson("/api/wireguard/server/peers/$id", timeoutSec = 20L))

    fun exportWireguardPeer(id: String): WgPeerExport =
        NxRouterJsonMapper.parseWireguardPeerExport(client.getJson("/api/wireguard/server/peers/$id/export", timeoutSec = 15L))

    fun wipeWireguardPeerKey(id: String): WgStatus =
        NxRouterJsonMapper.parseWireguardStatus(client.postJson("/api/wireguard/server/peers/$id/wipe-key", timeoutSec = 15L))

    fun updateWireguardClient(
        conf: String?,
        name: String,
        enabled: Boolean,
        mtu: Int,
        keepalive: Int,
    ): WgStatus {
        val r = client.postJson(
            "/api/wireguard/client/config",
            buildJsonObject {
                if (!conf.isNullOrBlank()) put("conf", JsonPrimitive(conf))
                put("name", JsonPrimitive(name))
                put("enabled", JsonPrimitive(enabled))
                put("mtu", JsonPrimitive(mtu))
                put("persistent_keepalive", JsonPrimitive(keepalive))
            },
            timeoutSec = 25L,
        )
        return NxRouterJsonMapper.parseWireguardStatus(r)
    }

    fun deleteWireguardClient(): WgStatus =
        NxRouterJsonMapper.parseWireguardStatus(client.deleteJson("/api/wireguard/client/config", timeoutSec = 20L))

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
    ): WgStatus {
        val body = buildJsonObject {
            if (!conf.isNullOrBlank()) put("conf", JsonPrimitive(conf))
            put("name", JsonPrimitive(name.trim()))
            put("mtu", JsonPrimitive(mtu))
            put("persistent_keepalive", JsonPrimitive(keepalive))
            put("block_ipv6_leak", JsonPrimitive(blockIpv6Leak))
            put("force_tunnel_dns", JsonPrimitive(forceTunnelDns))
            put("kill_switch", JsonPrimitive(killSwitch))
            put("require_tunnel_internet", JsonPrimitive(requireTunnelInternet))
            if (id.isNullOrBlank()) put("connect", JsonPrimitive(connect))
        }
        val r = if (id.isNullOrBlank()) {
            client.postJson("/api/wireguard/client/profiles", body, timeoutSec = 25L)
        } else {
            client.putJson("/api/wireguard/client/profiles/$id", body, timeoutSec = 25L)
        }
        return NxRouterJsonMapper.parseWireguardStatus(r)
    }

    fun connectWireguardClientProfile(id: String): WgStatus =
        NxRouterJsonMapper.parseWireguardStatus(client.postJson("/api/wireguard/client/profiles/$id/connect", timeoutSec = 25L))

    fun disconnectWireguardClient(): WgStatus =
        NxRouterJsonMapper.parseWireguardStatus(client.postJson("/api/wireguard/client/disconnect", timeoutSec = 20L))

    fun deleteWireguardClientProfile(id: String): WgStatus =
        NxRouterJsonMapper.parseWireguardStatus(client.deleteJson("/api/wireguard/client/profiles/$id", timeoutSec = 20L))

    fun setWireguardBootReapply(enabled: Boolean): WgStatus =
        NxRouterJsonMapper.parseWireguardStatus(
            client.postJson("/api/wireguard/boot-reapply", buildJsonObject { put("enabled", JsonPrimitive(enabled)) }),
        )

    fun enrollWireguardWarp(
        name: String,
        licenseKey: String,
        mtu: Int,
        endpointMode: String,
        ipv4Only: Boolean,
        connect: Boolean,
        bootReapply: Boolean?,
    ): Pair<WgStatus, String> {
        val r = client.postJson(
            "/api/wireguard/client/warp",
            buildJsonObject {
                if (name.isNotBlank()) put("name", JsonPrimitive(name.trim()))
                if (licenseKey.isNotBlank()) put("license_key", JsonPrimitive(licenseKey.trim()))
                put("mtu", JsonPrimitive(mtu))
                put("endpoint_mode", JsonPrimitive(endpointMode))
                put("ipv4_only", JsonPrimitive(ipv4Only))
                put("connect", JsonPrimitive(connect))
                if (bootReapply != null) put("boot_reapply", JsonPrimitive(bootReapply))
            },
            timeoutSec = 30L,
        )
        val st = NxRouterJsonMapper.parseWireguardStatus(r)
        val warpObj = r["warp"] as? JsonObject
        val ep = (warpObj?.get("endpoint") as? JsonPrimitive)?.contentOrNull.orEmpty()
        val acct = (warpObj?.get("account_type") as? JsonPrimitive)?.contentOrNull.orEmpty()
        val warn = (warpObj?.get("license_warning") as? JsonPrimitive)?.contentOrNull.orEmpty()
        val msg = buildString {
            append("Cloudflare WARP criado")
            if (acct.isNotBlank()) append(" (${acct.uppercase(Locale.US)})")
            if (ep.isNotBlank()) append(" · $ep · MTU $mtu")
            if (warn.isNotBlank()) append(" · Aviso: $warn")
        }
        return st to msg
    }

    // --- DDNS Dinamico ---

    fun getDdnsStatus(): DdnsStatus =
        NxRouterJsonMapper.parseDdnsStatus(client.getJson("/api/ddns/status", timeoutSec = 15L))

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
    ): DdnsStatus {
        val body = buildJsonObject {
            put("provider", JsonPrimitive(provider))
            put("domain", JsonPrimitive(domain.trim()))
            put("ip_mode", JsonPrimitive(ipMode))
            put("use_for_wireguard", JsonPrimitive(useForWireGuard))
            put("test", JsonPrimitive(runTest))
            if (token.isNotBlank()) put("token", JsonPrimitive(token.trim()))
            if (username.isNotBlank()) put("username", JsonPrimitive(username.trim()))
            if (password.isNotBlank()) put("password", JsonPrimitive(password.trim()))
            if (zoneId.isNotBlank() || id != null) put("zone_id", JsonPrimitive(zoneId.trim()))
            if (serverUrl.isNotBlank() || id != null) put("server_url", JsonPrimitive(serverUrl.trim()))
            if (customUrl.isNotBlank() || id != null) put("custom_url", JsonPrimitive(customUrl.trim()))
        }
        val r = if (id.isNullOrBlank()) {
            client.postJson("/api/ddns/profiles", body, timeoutSec = 25L)
        } else {
            client.putJson("/api/ddns/profiles/$id", body, timeoutSec = 25L)
        }
        return NxRouterJsonMapper.parseDdnsStatus(r)
    }

    fun toggleDdnsProfile(id: String, enabled: Boolean): DdnsStatus =
        NxRouterJsonMapper.parseDdnsStatus(
            client.putJson(
                "/api/ddns/profiles/$id",
                buildJsonObject { put("enabled", JsonPrimitive(enabled)) },
                timeoutSec = 15L,
            ),
        )

    fun forceUpdateDdns(id: String): DdnsStatus =
        NxRouterJsonMapper.parseDdnsStatus(client.postJson("/api/ddns/profiles/$id/update", timeoutSec = 25L))

    fun testDdns(id: String): DdnsStatus =
        NxRouterJsonMapper.parseDdnsStatus(client.postJson("/api/ddns/profiles/$id/test", timeoutSec = 20L))

    fun setDefaultWireguardDdns(id: String): DdnsStatus =
        NxRouterJsonMapper.parseDdnsStatus(client.postJson("/api/ddns/profiles/$id/default", timeoutSec = 15L))

    fun deleteDdnsProfile(id: String): DdnsStatus =
        NxRouterJsonMapper.parseDdnsStatus(client.deleteJson("/api/ddns/profiles/$id", timeoutSec = 15L))

    // --- Telefone (VoLTE / VoWiFi SIP) ---

    fun getPhoneStatus(lang: String = "pt"): PhoneStatus =
        NxRouterJsonMapper.parsePhoneStatus(client.getJson("/api/vowifi/status?lang=${enc(lang)}", timeoutSec = 15L))

    fun getPhoneAccount(): PhoneAccount =
        NxRouterJsonMapper.parsePhoneAccount(client.getJson("/api/vowifi/account", timeoutSec = 15L))

    fun getPhoneJournal(lang: String = "pt"): PhoneJournal =
        NxRouterJsonMapper.parsePhoneJournal(client.getJson("/api/vowifi/log?lang=${enc(lang)}", timeoutSec = 15L))

    fun clearPhoneLog() {
        client.deleteJson("/api/vowifi/log", timeoutSec = 15L)
    }

    fun getPhoneLicense(): String =
        client.getText("/api/vowifi/license", timeoutSec = 15L).second

    fun installPhone(part: String = "phone", accept: Boolean = true, lang: String = "pt"): PhoneStatus =
        NxRouterJsonMapper.parsePhoneStatus(
            client.postJson(
                "/api/vowifi/install?lang=${enc(lang)}",
                buildJsonObject {
                    put("accept", JsonPrimitive(accept))
                    put("part", JsonPrimitive(part))
                },
                timeoutSec = 30L,
            ),
        )

    fun configurePhone(body: JsonObject, lang: String = "pt"): PhoneStatus =
        NxRouterJsonMapper.parsePhoneStatus(
            client.postJson("/api/vowifi/config?lang=${enc(lang)}", body, timeoutSec = 25L),
        )

    fun approvePhoneProfile(id: String, allow: Boolean?, lang: String = "pt"): PhoneStatus =
        NxRouterJsonMapper.parsePhoneStatus(
            client.postJson(
                "/api/vowifi/profile?lang=${enc(lang)}",
                buildJsonObject {
                    put("id", JsonPrimitive(id))
                    if (allow != null) put("allow", JsonPrimitive(allow))
                },
                timeoutSec = 20L,
            ),
        )

    fun restartPhoneLine(lang: String = "pt"): PhoneStatus =
        NxRouterJsonMapper.parsePhoneStatus(
            client.postJson("/api/vowifi/restart?lang=${enc(lang)}", timeoutSec = 25L),
        )

    fun removePhone(part: String = "phone", purge: Boolean = false, lang: String = "pt"): PhoneStatus =
        NxRouterJsonMapper.parsePhoneStatus(
            client.deleteJson("/api/vowifi?purge=$purge&part=${enc(part)}&lang=${enc(lang)}", timeoutSec = 25L),
        )

    // --- Bot do Telegram ---

    fun getTelegramStatus(lang: String = "pt"): TelegramStatus =
        NxRouterJsonMapper.parseTelegramStatus(client.getJson("/api/telegram/status?lang=${enc(lang)}", timeoutSec = 15L))

    fun setupTelegram(token: String, lang: String = "pt"): TelegramStatus =
        NxRouterJsonMapper.parseTelegramStatus(
            client.postJson(
                "/api/telegram/setup?lang=${enc(lang)}",
                buildJsonObject { put("token", JsonPrimitive(token.trim())) },
                timeoutSec = 25L,
            ),
        )

    fun cancelTelegramPairing(lang: String = "pt"): TelegramStatus =
        NxRouterJsonMapper.parseTelegramStatus(
            client.postJson("/api/telegram/cancel?lang=${enc(lang)}", timeoutSec = 15L),
        )

    fun configureTelegram(body: JsonObject, lang: String = "pt"): TelegramStatus =
        NxRouterJsonMapper.parseTelegramStatus(
            client.postJson("/api/telegram/config?lang=${enc(lang)}", body, timeoutSec = 20L),
        )

    fun testTelegram(lang: String = "pt") {
        client.postJson("/api/telegram/test?lang=${enc(lang)}", timeoutSec = 20L)
    }

    fun importTelegram(lang: String = "pt"): TelegramStatus =
        NxRouterJsonMapper.parseTelegramStatus(
            client.postJson("/api/telegram/import?lang=${enc(lang)}", timeoutSec = 25L),
        )

    fun unlinkTelegram(lang: String = "pt"): TelegramStatus =
        NxRouterJsonMapper.parseTelegramStatus(
            client.deleteJson("/api/telegram?lang=${enc(lang)}", timeoutSec = 20L),
        )
}
