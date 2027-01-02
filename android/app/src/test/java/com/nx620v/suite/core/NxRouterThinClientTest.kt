package com.nx620v.suite.core

import com.nx620v.suite.data.AnatelBandInfo
import com.nx620v.suite.data.AnatelCarrier
import com.nx620v.suite.data.AnatelRruInfo
import com.nx620v.suite.data.AnatelSector
import com.nx620v.suite.data.AnatelSite
import com.nx620v.suite.data.AnatelTechInfo
import com.nx620v.suite.data.anatel.ActiveCarrierObs
import com.nx620v.suite.data.anatel.LocalAnatelStore
import com.nx620v.suite.data.anatel.ServingRfObservation
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class NxRouterThinClientTest {
    private val json = Json { ignoreUnknownKeys = true; isLenient = true }

    @Test
    fun parseTelemetryMapsFullEndcSnapshot() {
        val raw = """
        {
          "ts": 1735000000.5,
          "at_updated_at": 1735000000.0,
          "rat_active": 11,
          "rat_active_name": "5G NSA",
          "tech_badge": "5G NSA",
          "wan_iface": "ccmni2",
          "ipv4": "100.64.0.42",
          "uptime_s": 4321,
          "thermals": {"soc_max": 58.5, "nrpa_ntc": 49.0},
          "fan": {"actual_gear": 2, "rpm": 2650},
          "system": {"cpu_pct": 14.2, "cpu_mhz": 1600, "cpu_gov": "schedutil", "dl_mbps": 420.5, "ul_mbps": 52.1},
          "serving": {"is_serving": true, "rat": 11, "rat_name": "NR", "plmn": "72403", "operator": "TIM", "band": "n78", "pci": 321, "rsrp": -82.0, "sinr": 21.5},
          "ca": {
            "active": true, "is_ca": true, "is_endc": true, "carrier_count": 2, "active_carrier_count": 2,
            "combo": "B3 + n78", "total_dl_bw_mhz": 120.0, "ri": 4, "dl_mod": 3, "dl_mod_name": "256QAM",
            "rf_band": "n78", "rf_rsrp": -82.0, "rf_sinr": 21.5,
            "carriers": [
              {"label": "NR PCC", "role": "PCC", "tech": "NR", "is_pcc": true, "band": "n78", "dl_bw_mhz": 100.0, "ri": 4}
            ]
          },
          "eth_ports": [{"name": "eth1", "link_up": true, "speed": "1000M", "duplex": "FD"}]
        }
        """.trimIndent()
        val snap = NxRouterJsonMapper.parseTelemetry(json.parseToJsonElement(raw).jsonObject)
        assertEquals("5G NSA", snap.techBadge)
        assertEquals("ccmni2", snap.wanIface)
        assertEquals(4321L, snap.uptimeSec)
        assertEquals(2650, snap.fanRpm)
        assertEquals(2, snap.fanGear)
        assertEquals(58.5, snap.thermals["soc_max"]!!, 0.01)
        assertTrue(snap.ca.isEndc)
        assertEquals("B3 + n78", snap.ca.combo)
        assertEquals(120.0, snap.ca.totalDlBwMhz!!, 0.01)
        assertEquals(1, snap.ca.carriers.size)
        assertEquals(1000, snap.ethPorts.first().speedMbps)
        assertNotNull(snap.serving)
        assertEquals("TIM", snap.serving!!.operator)
    }

    @Test
    fun parseWifiAndNetloadAndSpeedtestHistory() {
        val wifiRaw = """
        {
          "driver_5g": {"channel": 36, "center_channel": 50, "bw_raw": "3", "is_160mhz": true},
          "base2": {"active": true, "applying": false, "calibration_mode": "E0", "state": "active_e0"},
          "stat_5g": {"temp_c": 54, "util_pct": 11}
        }
        """.trimIndent()
        val wifi = NxRouterJsonMapper.parseWifi(json.parseToJsonElement(wifiRaw).jsonObject)
        assertTrue(wifi.driver5g.is160Mhz)
        assertEquals("E0", wifi.base2.calibrationMode)
        assertEquals(54, wifi.stat5g.tempC)

        val nlRaw = """
        {
          "ok": true,
          "already_running": true,
          "state": {"running": true, "status": "running", "server_code": "sao", "current_mbps": 185.4, "threads": 8, "history": [120.0, 185.4]}
        }
        """.trimIndent()
        val nl = NxRouterJsonMapper.parseNetloadState(json.parseToJsonElement(nlRaw).jsonObject)
        assertTrue(nl.running)
        assertTrue(nl.alreadyRunning)
        assertEquals(185.4, nl.currentMbps, 0.01)
        assertEquals(2, nl.history.size)

        val histRaw = """
        {
          "runs": [
            {"id": 1, "ts": 1735000100, "kind": "lan", "dl_mbps": 912.5, "ul_mbps": 845.0, "ping_ms": 1.2, "server_name": "NX620v LAN", "server_location": "4 fluxos · 5s"}
          ]
        }
        """.trimIndent()
        val hist = NxRouterJsonMapper.parseSpeedtestHistory(json.parseToJsonElement(histRaw).jsonObject)
        assertEquals(1, hist.size)
        assertEquals("lan", hist[0].mode)
        assertEquals(912.5, hist[0].downloadMbps!!, 0.01)
    }

    @Test
    fun parseValidAndInvalidNxAcsBundle() {
        val valid = """
        {
          "schema_version": 2,
          "device_uid": "nx-abc123",
          "name": "Casa Principal",
          "ipsec": {
            "remoteGWAddress": "203.0.113.10",
            "localIPAddress": "192.168.1.1",
            "remoteIPAddress": "10.210.0.1",
            "PSK": "super-random-256bit-psk-value",
            "ph1MyId": "nx-abc123.nxacs.local",
            "ph1PeerId": "acs.nxacs.local"
          },
          "cwmp": {
            "URL": "http://10.210.0.1:7547/tr069",
            "username": "nx-abc123",
            "password": "cwmp-pass-value",
            "periodicInformEnable": "0"
          },
          "ssh": {"remoteHost": "10.210.0.1", "remotePort": "22"},
          "http": {"remoteHost": "10.210.0.1", "remotePort": "80"}
        }
        """.trimIndent()
        val bundle = OfflineBootstrapHelper.parseNxAcsBundle(valid)
        assertEquals(2, bundle.schemaVersion)
        assertEquals("nx-abc123", bundle.deviceUid)
        assertEquals("203.0.113.10", bundle.remoteGwAddress)
        assertEquals("10.210.0.1", bundle.mgmtIp)
        assertEquals("0", bundle.cwmpFields["periodicInformEnable"])

        try {
            OfflineBootstrapHelper.parseNxAcsBundle("""{"schema_version":2,"ipsec":{},"cwmp":{}}""")
            fail("Expected IllegalArgumentException for missing required IPsec/CWMP fields")
        } catch (_: IllegalArgumentException) {
            // expected
        }
    }

    @Test
    fun normalizeCertFingerprint() {
        assertEquals("AA:BB:CC", NxRouterClient.normalizeFingerprint("  aa-bb-cc "))
        assertFalse(NxRouterClient.normalizeFingerprint("").isNotBlank())
    }

    @Test
    fun parseRouterUpdateStatusAndBinaryValidation() {
        val raw = """
        {
          "current_version": "2.0.0",
          "latest_version": "2.1.0",
          "tag_name": "v2.1.0",
          "update_available": true,
          "auto_update": false,
          "checking": false,
          "applying": false,
          "stage": "idle",
          "has_rollback": true,
          "last_checked_at": 1735000200.0,
          "error": ""
        }
        """.trimIndent()
        val st = NxRouterJsonMapper.parseRouterUpdateStatus(json.parseToJsonElement(raw).jsonObject)
        assertEquals("2.0.0", st.currentVersion)
        assertEquals("2.1.0", st.latestVersion)
        assertTrue(st.updateAvailable)
        assertFalse(st.autoUpdate)
        assertTrue(st.hasRollback)

        val validElf = ByteArray(72)
        validElf[0] = 0x7f
        validElf[1] = 'E'.code.toByte()
        validElf[2] = 'L'.code.toByte()
        validElf[3] = 'F'.code.toByte()
        validElf[4] = 2
        validElf[5] = 1
        validElf[18] = 0xb7.toByte()
        validElf[19] = 0x00
        assertTrue(OfflineBootstrapHelper.isValidArm64Elf(validElf))
        assertFalse(OfflineBootstrapHelper.isValidArm64Elf("not-elf".toByteArray()))

        val sha = "a".repeat(64)
        assertEquals(sha, OfflineBootstrapHelper.parseSha256SumsLine("$sha  nx-router-linux-arm64\n", "nx-router-linux-arm64"))
        assertEquals(sha, OfflineBootstrapHelper.parseSha256SumsLine("$sha  *dist/nx-router-linux-arm64\n", "nx-router-linux-arm64"))
        assertEquals(null, OfflineBootstrapHelper.parseSha256SumsLine("short  nx-router-linux-arm64\n", "nx-router-linux-arm64"))
    }

    @Test
    fun parseTelemetryExtraRfChainsAndThrottlingWarnings() {
        val raw = """
        {
          "ts": 1735000300.0,
          "throttling": {
            "state": "warning",
            "active_labels": ["CPU Freq Cap"],
            "trm_warnings": ["PA quente"],
            "devices": []
          },
          "extra_rf": {
            "lte_rsrp_chains": "+QNWCFG: \"lte_rsrp\",-89,-91,-93,-95\nOK",
            "nr_ssb_rsrp_chains": "+QNWCFG: \"nr5g_ssb_rsrp\",-81,-84,-86,-88\nOK",
            "errc_nr_meas": "+ERRC: 1,78,630000",
            "lte_mimo": "+EGMC: \"rx_mimo_set\",1,1,1,1,1,1",
            "nr_mimo_downgrade": "+ESBP: 0",
            "ca_band_info": "B3(20MHz) + n78(100MHz)",
            "fast_dormancy": "+EFD: 255,0"
          }
        }
        """.trimIndent()
        val snap = NxRouterJsonMapper.parseTelemetry(json.parseToJsonElement(raw).jsonObject)
        assertEquals(listOf(-89.0, -91.0, -93.0, -95.0), snap.antennaChains.lteRsrp)
        assertEquals(listOf(-81.0, -84.0, -86.0, -88.0), snap.antennaChains.nrRsrp)
        assertEquals("+ERRC: 1,78,630000", snap.antennaChains.errcNrMeas)
        assertEquals("+EGMC: \"rx_mimo_set\",1,1,1,1,1,1", snap.antennaChains.lteMimoRaw)
        assertEquals("+ESBP: 0", snap.antennaChains.nrMimoRaw)
        assertEquals("B3(20MHz) + n78(100MHz)", snap.antennaChains.caBandInfo)
        assertEquals(listOf("PA quente"), snap.throttling.warnings)
    }

    @Test
    fun parseRealGoHardwareOverviewFanPrivacyLanClientsRfPerfBandScanAnatel() {
        val hwRaw = """
        {
          "cpufreq": {"cur_mhz": 2000, "governor": "schedutil", "available_governors": ["schedutil", "performance"]},
          "hwnat": {"enabled": true},
          "switch_rtl8367s": {"hw_led": 1, "port_mirror": 0},
          "master_led": 1,
          "antenna": {"main_gpio": 0, "div_gpio": 0, "tr181_type": "0"},
          "wan_cfg": {"roamingEnabled": "1", "imsSwitch": "1", "antennaType": "0"},
          "ethernet_ports": [{"id": "eth1", "label": "LAN 2.5G", "up": true, "speed_short": "2.5G", "speed_mbps": 2500, "duplex": "Full"}],
          "arp": [
            {"ip": "192.168.1.10", "flags": "0x2", "mac": "aa:bb:cc:dd:ee:01", "dev": "br0"},
            {"ip": "192.168.1.99", "flags": "0x0", "mac": "00:00:00:00:00:00", "dev": "br0"}
          ],
          "dhcp_clients": [
            {"IPAddress": "192.168.1.10", "chaddr": "AA:BB:CC:DD:EE:01", "hostName": "Workstation"}
          ],
          "leds": [{"name": "status:blue", "brightness": 1, "max_brightness": 1, "trigger": "none", "triggers": ["none", "timer"]}],
          "fan": {
            "mode": "curve", "gear": 2, "gear_name": "MID", "pct": 65, "rpm": 2400, "peak_temp": 66.5,
            "emergency_override": false, "boost_active": false,
            "config": {"mode": "curve", "manual_gear": 2, "temp_low": 55, "temp_mid": 65, "temp_turbo": 72, "hysteresis": 3}
          },
          "privacy": {
            "locked": false,
            "tr181": {"enableCWMP": "1", "fwCheckEnable": "0", "fwAutoUpgradeEnable": "0", "bulkDataEnable": "0"},
            "daemons": [{"name": "cwmp", "running": true, "paused": false, "pid": "1234"}]
          }
        }
        """.trimIndent()
        val hwObj = json.parseToJsonElement(hwRaw).jsonObject
        val hw = NxRouterJsonMapper.parseHardware(hwObj)
        assertEquals(2000, hw.cpuFreq.curMhz)
        assertEquals("schedutil", hw.cpuFreq.governor)
        assertEquals(listOf("schedutil", "performance"), hw.cpuFreq.availableGovernors)
        assertEquals(true, hw.hwnatEnabled)
        assertEquals(1, hw.switchHwLed)
        assertEquals(0, hw.switchPortMirror)
        assertEquals("0", hw.antennaType)
        assertEquals(0, hw.antennaMainGpio)
        assertEquals(true, hw.roamingEnabled)
        assertEquals(true, hw.imsSwitch)
        assertEquals(1, hw.ethPorts.size)
        assertEquals(2500, hw.ethPorts[0].speedMbps)
        assertEquals(1, hw.leds.size)
        assertEquals("curve", hw.fan.mode)
        assertEquals(2, hw.fan.actualGear)
        assertEquals("MID", hw.fan.gearName)
        assertEquals(65, hw.fan.pct)
        assertEquals(55.0, hw.fan.tempLow!!, 0.01)
        assertEquals(72.0, hw.fan.tempTurbo!!, 0.01)
        assertEquals(true, hw.privacy.cwmpEnabled)
        assertEquals(false, hw.privacy.fwCheckEnabled)

        val lan = NxRouterJsonMapper.parseLanClients(hwObj)
        assertEquals(1, lan.size)
        assertEquals("Workstation", lan[0].hostname)
        assertEquals("192.168.1.10", lan[0].ip)

        val rfPerfRaw = """
        {
          "ok": true, "state": "partial", "active_blocks": 1, "total_blocks": 2, "pusch_lbrm_disabled": 0,
          "blocks": {
            "nr_srs_tx": {"label": "SRS Tx Switching", "description": "1T4R", "active": true, "nvram_active": true},
            "nr_ul_256qam": {"label": "NR UL 256QAM", "description": "256QAM UL", "active": false, "nvram_active": false}
          }
        }
        """.trimIndent()
        val rfPerf = NxRouterJsonMapper.parseRfPerf(json.parseToJsonElement(rfPerfRaw).jsonObject)
        assertEquals(2, rfPerf.blocks.size)
        assertEquals("nr_srs_tx", rfPerf.blocks[0].key)
        assertTrue(rfPerf.blocks[0].active)

        val scanRaw = """
        {
          "results": {
            "3": [{"is_serving": true, "rsrp": -88.0, "sinr": 14.5, "pci": 120, "arfcn": 1301}],
            "1": [{"is_serving": false, "rsrp": -95.0, "sinr": 9.0, "pci": 42, "arfcn": 250}]
          }
        }
        """.trimIndent()
        val scan = NxRouterJsonMapper.parseBandScan(json.parseToJsonElement(scanRaw).jsonObject)
        assertEquals(2, scan.size)
        assertEquals(1, scan[0].band)
        assertEquals(3, scan[1].band)
        assertEquals(-88.0, scan[1].rsrp!!, 0.01)
        assertEquals(1301, scan[1].earfcn)

        val anatelSyncRaw = """{"running": true, "phase": "importing", "progress": 42.5, "imported": 1200, "error": ""}"""
        val syncState = NxRouterJsonMapper.parseAnatelSync(json.parseToJsonElement(anatelSyncRaw).jsonObject)
        assertTrue(syncState.running)
        assertEquals(43, syncState.progress)
        assertEquals(1200, syncState.imported)

        val sitesRaw = """
        {
          "count": 1,
          "sites": [{"station_id": 99, "entity": "TIM", "city": "SP", "uf": "SP", "address": "Av", "lat": -23.5, "lon": -46.6, "bands_text": "n78", "vendors_text": "ERICSSON", "has_massive_mimo": true, "techs": []}]
        }
        """.trimIndent()
        val sites = NxRouterJsonMapper.parseAnatelSites(json.parseToJsonElement(sitesRaw).jsonObject)
        assertEquals("ERICSSON", sites[0].vendors)

        val wgRaw = """
        {
          "active": true, "mode": "server", "active_mode": "server", "engine": "wireguard-go",
          "engine_available": true, "iface": "wg0", "mtu": 1420, "boot_reapply": true, "error": "",
          "wan": {"type": "cgnat", "ipv4": "100.64.1.2", "ipv6": "2804:1::1", "ipv6_direct": true, "iface": "ccmni2", "mtu": 1500, "suggested_mtu": 1420, "lan_cidr": "192.168.1.0/24"},
          "total_rx_bytes": 1024, "total_tx_bytes": 2048, "active_peers": 1,
          "server": {
            "enabled": true, "listen_port": 51820, "address_v4": "10.66.66.1/24", "address_v6": "fd42:62:62::1/64",
            "dns": "1.1.1.1", "mtu": 0, "endpoint": "vpn.example.com", "allow_panel_access": true,
            "public_key": "PUBKEY123",
            "peers": [{"id": "p-1", "name": "Celular", "enabled": true, "access_mode": "split", "address_v4": "10.66.66.2/32", "public_key": "PPUB1", "has_preshared_key": true, "privkey_wiped": false, "rx_bytes": 1024, "tx_bytes": 2048, "last_handshake_sec": 1735000000, "online": true}]
          },
          "client": {"configured": false, "enabled": false, "persistent_keepalive": 25}
        }
        """.trimIndent()
        val wg = NxRouterJsonMapper.parseWireguardStatus(json.parseToJsonElement(wgRaw).jsonObject)
        assertTrue(wg.active)
        assertEquals("server", wg.activeMode)
        assertEquals("cgnat", wg.wan.type)
        assertTrue(wg.wan.ipv6Direct)
        assertTrue(wg.server.allowPanelAccess)
        assertEquals(1, wg.server.peers.size)
        assertEquals("Celular", wg.server.peers[0].name)
        assertTrue(wg.server.peers[0].online)
    }

    @Test
    fun parseServingTaFieldsAndAnatelGeoMath() {
        val raw = """
        {
          "ts": 1735000400.0,
          "serving": {
            "is_serving": true, "rat": 11, "rat_name": "NR", "operator": "TIM", "band": "n78",
            "timing_advance": 19, "ta_distance_m": 742.14, "ta_source": "mtk_0x9584",
            "ta_tech": "NR", "ta_scs_khz": 30, "ta_updated_at": 1735000399
          }
        }
        """.trimIndent()
        val snap = NxRouterJsonMapper.parseTelemetry(json.parseToJsonElement(raw).jsonObject)
        val srv = snap.serving
        assertNotNull(srv)
        assertEquals(19, srv!!.timingAdvance)
        assertEquals(742.14, srv.taDistanceM!!, 0.01)
        assertEquals("mtk_0x9584", srv.taSource)
        assertEquals("NR", srv.taTech)
        assertEquals(30, srv.taScsKhz)
        assertEquals(1735000399L, srv.taUpdatedAt)

        assertEquals("VIVO", LocalAnatelStore.normalizeOperatorKey("TELEFONICA BRASIL S.A."))
        assertEquals("CLARO", LocalAnatelStore.normalizeOperatorKey("Claro S.A."))
        assertEquals("TIM", LocalAnatelStore.normalizeOperatorKey("TIM S A"))
        assertEquals("NR", LocalAnatelStore.normalizeTechCode("5G NSA"))
        assertEquals("LTE", LocalAnatelStore.normalizeTechCode("4G+ CA"))
        assertEquals(20.0, LocalAnatelStore.angularDiffDeg(350.0, 10.0), 0.001)
        assertEquals(90.0, LocalAnatelStore.bearingDeg(0.0, 0.0, 0.0, 1.0), 0.1)
        assertEquals(111.19, LocalAnatelStore.haversineKm(0.0, 0.0, 1.0, 0.0), 0.2)
    }

    @Test
    fun bayesianEstimatorHandlesTieCaDisambiguationAndOutdated4gBw() {
        val userLat = -23.9545
        val userLon = -46.3812
        val nrCarrier100 = listOf(AnatelCarrier(centerMhz = 3450.0, bwMhz = 100.0, lowMhz = 3400.0, highMhz = 3500.0, nrMode = "SA-NSA"))
        val mMimoRru = AnatelRruInfo(vendor = "Ericsson", mimo = "64x64", massive = true)

        val siteSouth = AnatelSite(
            stationId = 568696166L, entity = "TELEFONICA BRASIL S.A.", city = "São Vicente", uf = "SP",
            address = "Sul", lat = -23.95941, lon = -46.38197, bandsText = "B7 B28 n78", vendors = "Ericsson", hasMassiveMimo = true,
            techs = listOf(
                AnatelTechInfo(
                    tech = "NR",
                    bands = listOf(AnatelBandInfo(band = "78", powerW = 200.0, rruInfo = mMimoRru, nrMode = "SA-NSA", carriers = nrCarrier100)),
                    sectors = listOf(
                        AnatelSector(azimuthDeg = 10, beamwidthDeg = 65.0, heightM = 31.0, bands = listOf("78")),
                        AnatelSector(azimuthDeg = 145, beamwidthDeg = 65.0, heightM = 31.0, bands = listOf("78")),
                        AnatelSector(azimuthDeg = 270, beamwidthDeg = 65.0, heightM = 31.0, bands = listOf("78")),
                    ),
                ),
                AnatelTechInfo(
                    tech = "LTE",
                    bands = listOf(
                        AnatelBandInfo(band = "7", carriers = listOf(AnatelCarrier(2680.0, 10.0, 2675.0, 2685.0))),
                        AnatelBandInfo(band = "28", carriers = listOf(AnatelCarrier(788.0, 10.0, 783.0, 793.0))),
                    ),
                    sectors = listOf(
                        // B28 points North (10°), B7 points East (90°) — tests band-filtered sector selection!
                        AnatelSector(azimuthDeg = 10, beamwidthDeg = 65.0, heightM = 29.0, bands = listOf("28")),
                        AnatelSector(azimuthDeg = 90, beamwidthDeg = 65.0, heightM = 24.0, bands = listOf("7")),
                    ),
                ),
            ),
        )
        val siteEast = AnatelSite(
            stationId = 396836674L, entity = "TELEFONICA BRASIL S.A.", city = "São Vicente", uf = "SP",
            address = "Leste", lat = -23.95466, lon = -46.37499, bandsText = "B3 B7 B28 n78", vendors = "Ericsson", hasMassiveMimo = true,
            techs = listOf(
                AnatelTechInfo(
                    tech = "NR",
                    bands = listOf(AnatelBandInfo(band = "78", powerW = 200.0, rruInfo = mMimoRru, nrMode = "SA-NSA", carriers = nrCarrier100)),
                    sectors = listOf(
                        AnatelSector(azimuthDeg = 150, beamwidthDeg = 65.0, heightM = 31.0, bands = listOf("78")),
                        AnatelSector(azimuthDeg = 250, beamwidthDeg = 65.0, heightM = 31.0, bands = listOf("78")),
                        AnatelSector(azimuthDeg = 340, beamwidthDeg = 65.0, heightM = 31.0, bands = listOf("78")),
                    ),
                ),
                AnatelTechInfo(
                    tech = "LTE",
                    bands = listOf(
                        AnatelBandInfo(band = "3", carriers = listOf(AnatelCarrier(1865.0, 10.0, 1860.0, 1870.0))),
                        AnatelBandInfo(band = "7", carriers = listOf(AnatelCarrier(2680.0, 20.0, 2670.0, 2690.0))),
                        AnatelBandInfo(band = "28", carriers = listOf(AnatelCarrier(788.0, 10.0, 783.0, 793.0))),
                    ),
                    sectors = listOf(
                        AnatelSector(azimuthDeg = 250, beamwidthDeg = 65.0, heightM = 29.0, bands = listOf("3", "7", "28")),
                    ),
                ),
            ),
        )
        val siteNorth = AnatelSite(
            stationId = 1012603293L, entity = "TELEFONICA BRASIL S.A.", city = "Santos", uf = "SP",
            address = "Norte", lat = -23.94929, lon = -46.38165, bandsText = "B7 B28 n78", vendors = "Ericsson", hasMassiveMimo = true,
            techs = listOf(
                AnatelTechInfo(
                    tech = "NR",
                    bands = listOf(AnatelBandInfo(band = "78", powerW = 200.0, rruInfo = mMimoRru, nrMode = "SA-NSA", carriers = nrCarrier100)),
                    sectors = listOf(
                        AnatelSector(azimuthDeg = 110, beamwidthDeg = 65.0, heightM = 29.0, bands = listOf("78")),
                        AnatelSector(azimuthDeg = 220, beamwidthDeg = 65.0, heightM = 29.0, bands = listOf("78")),
                        AnatelSector(azimuthDeg = 330, beamwidthDeg = 65.0, heightM = 29.0, bands = listOf("78")),
                    ),
                ),
                AnatelTechInfo(
                    tech = "LTE",
                    bands = listOf(
                        AnatelBandInfo(band = "7", carriers = listOf(AnatelCarrier(2680.0, 20.0, 2670.0, 2690.0))),
                        AnatelBandInfo(band = "28", carriers = listOf(AnatelCarrier(788.0, 10.0, 783.0, 793.0))),
                    ),
                    sectors = listOf(
                        AnatelSector(azimuthDeg = 220, beamwidthDeg = 65.0, heightM = 29.0, bands = listOf("7", "28")),
                    ),
                ),
            ),
        )
        val siteFar = AnatelSite(
            stationId = 2678969L, entity = "TELEFONICA BRASIL S.A.", city = "São Vicente", uf = "SP",
            address = "Longe", lat = -23.94878, lon = -46.39118, bandsText = "B3 B7 B28 n78", vendors = "Ericsson", hasMassiveMimo = true,
            techs = siteEast.techs,
        )

        // 1. Pure 5G SA n78 at TA=585.9m: South, East & North are all plausible (tie), Far (~1.2km) eliminated
        val saRes = LocalAnatelStore.scoreServingTowerCandidates(
            listOf(siteSouth, siteEast, siteNorth, siteFar),
            userLat,
            userLon,
            ServingRfObservation(
                operator = "Vivo",
                tech = "5G (NR)",
                nrMode = "SA",
                primaryBand = "n78",
                primaryFreqMhz = 3430.56,
                primaryBwMhz = 100.0,
                taDistanceM = 585.9,
                taTech = "NR",
                taScsKhz = 30,
                pathLossDb = 103.0,
                beamPorts = 32,
                beamMassiveMimo = true,
            ),
        )
        assertEquals(4, saRes.size)
        assertEquals(568696166L, saRes[0].stationId)
        assertEquals("tie", saRes[0].confidence)
        assertTrue(saRes[1].probabilityPct >= 20)
        assertTrue(saRes[2].probabilityPct >= 15)
        assertTrue(saRes[3].probabilityPct <= 1)

        // 2. EN-DC with B3+B7+n78 disambiguates in favor of East (only close site with B3)
        val endcRes = LocalAnatelStore.scoreServingTowerCandidates(
            listOf(siteSouth, siteEast, siteNorth, siteFar),
            userLat,
            userLon,
            ServingRfObservation(
                operator = "Vivo",
                tech = "5G (NR)",
                nrMode = "NSA",
                primaryBand = "n78",
                primaryFreqMhz = 3430.56,
                primaryBwMhz = 100.0,
                carriers = listOf(
                    ActiveCarrierObs(tech = "LTE", band = "B3", bwMhz = 20.0), // live 20MHz vs Anatel 10MHz!
                    ActiveCarrierObs(tech = "LTE", band = "B7", bwMhz = 20.0),
                ),
                taDistanceM = 585.9,
                taTech = "NR",
                taScsKhz = 30,
                pathLossDb = 103.0,
                beamPorts = 32,
                beamMassiveMimo = true,
            ),
        )
        assertEquals(396836674L, endcRes[0].stationId)
        assertTrue(endcRes[0].probabilityPct > endcRes[1].probabilityPct)

        // 3. Band-filtered sector bugfix: on LTE B7, siteSouth's B7 sector points 90° (away from user),
        // while siteEast's B7 sector points 250° (toward user) — siteEast wins clearly!
        val lteB7Res = LocalAnatelStore.scoreServingTowerCandidates(
            listOf(siteSouth, siteEast),
            userLat,
            userLon,
            ServingRfObservation(
                operator = "Vivo",
                tech = "4G (LTE)",
                primaryBand = "B7",
                primaryFreqMhz = 2680.0,
                primaryBwMhz = 20.0,
                taDistanceM = 585.9,
                taTech = "LTE",
            ),
        )
        assertEquals(396836674L, lteB7Res[0].stationId)
        assertEquals(250.0, lteB7Res[0].bestSectorAz!!, 0.1)
        // siteSouth must NOT have used its B28 10° sector for LTE B7
        assertEquals(90.0, lteB7Res[1].bestSectorAz!!, 0.1)
    }

    @Test
    fun parseHardwareMapsSleepStatusAndLastRecord() {
        val raw = json.parseToJsonElement(
            """
            {
              "sleep": {
                "s3_supported": true,
                "rtc_supported": true,
                "wps_wake_ready": true,
                "sleeping": false,
                "transitioning": false,
                "max_timer_days": 90,
                "last_sleep": {
                  "level": "s3_fast",
                  "level_label": "S3 Rápido (CFUN=4)",
                  "duration_sec": 860.0,
                  "wake_reason": "wps",
                  "wifi_sec": 9.1,
                  "pdn_sec": 16.1,
                  "pdn_ok": true
                }
              }
            }
            """.trimIndent(),
        ).jsonObject

        val hw = NxRouterJsonMapper.parseHardware(raw)
        assertTrue(hw.sleep.s3Supported)
        assertTrue(hw.sleep.rtcSupported)
        assertTrue(hw.sleep.wpsWakeReady)
        assertEquals(90, hw.sleep.maxTimerDays)
        assertEquals("s3_fast", hw.sleep.lastSleep?.level)
        assertEquals("wps", hw.sleep.lastSleep?.wakeReason)
        assertEquals(16.1, hw.sleep.lastSleep!!.pdnSec, 0.01)
    }

    @Test
    fun parseQuickDiagMapsChecksAndVerdict() {
        val raw = json.parseToJsonElement(
            """
            {
              "ok": true,
              "tone": "success",
              "verdict": "Conectividade saudável.",
              "total_ms": 1350,
              "checked_at": 1700000000,
              "checks": [
                {"id": "ipv4", "name": "IPv4 (1.1.1.1)", "status": "ok", "ms": 22.5, "detail": "0% perda"},
                {"id": "dns", "name": "DNS (cloudflare.com)", "status": "ok", "ms": 14.0, "detail": "A + AAAA resolvidos"}
              ]
            }
            """.trimIndent(),
        ).jsonObject

        val diag = NxRouterJsonMapper.parseQuickDiag(raw)
        assertTrue(diag.ok)
        assertEquals("success", diag.tone)
        assertEquals(1350L, diag.totalMs)
        assertEquals(2, diag.checks.size)
        assertEquals("ipv4", diag.checks[0].id)
        assertEquals(22.5, diag.checks[0].ms!!, 0.01)
    }

    @Test
    fun parseSleepDiagMapsStatusAndSteps() {
        val raw = json.parseToJsonElement(
            """
            {
              "running": false,
              "phase": "done",
              "current_step": "Concluído",
              "step_index": 3,
              "total_steps": 3,
              "include_s3_max": true,
              "has_report": true,
              "report_bytes": 4210,
              "rtc_supported": true,
              "s3_supported": true,
              "steps": [
                {
                  "level": "s3_fast",
                  "label": "Nível 2 · S3 Rápido (CFUN=4)",
                  "status": "ok",
                  "duration_sec": 18.4,
                  "wake_reason": "rtc",
                  "wake_detail": "IRQ 343",
                  "spurious_wakes": 0,
                  "wifi_sec": 9.2,
                  "pdn_sec": 11.4,
                  "pdn_ok": true,
                  "ipv6_ok": true,
                  "ipv4_ok": true,
                  "native_ipv4_ok": true,
                  "native_ipv4_sec": 11.4,
                  "spm_delta": 1
                }
              ]
            }
            """.trimIndent(),
        ).jsonObject

        val st = NxRouterJsonMapper.parseSleepDiagStatus(raw)
        assertFalse(st.running)
        assertEquals("done", st.phase)
        assertTrue(st.hasReport)
        assertEquals(4210, st.reportBytes)
        assertEquals(1, st.steps.size)
        assertEquals("s3_fast", st.steps[0].level)
        assertEquals("ok", st.steps[0].status)
        assertTrue(st.steps[0].nativeIpv4Ok)
        assertEquals(11.4, st.steps[0].pdnSec, 0.01)
    }
}
