package com.nx620v.suite.data.anatel

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import com.nx620v.suite.data.AnatelBandInfo
import com.nx620v.suite.data.AnatelCarrier
import com.nx620v.suite.data.AnatelCluster
import com.nx620v.suite.data.AnatelRruInfo
import com.nx620v.suite.data.AnatelSector
import com.nx620v.suite.data.AnatelSite
import com.nx620v.suite.data.AnatelStatus
import com.nx620v.suite.data.AnatelSyncState
import com.nx620v.suite.data.AnatelTechInfo
import com.nx620v.suite.data.EstimatedTower
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import org.tukaani.xz.XZInputStream
import java.io.BufferedInputStream
import java.io.EOFException
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.security.MessageDigest
import java.text.Normalizer
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.floor
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.round
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt

data class ActiveCarrierObs(
    val tech: String,
    val band: String,
    val freqMhz: Double? = null,
    val bwMhz: Double? = null,
)

data class ServingRfObservation(
    val operator: String = "",
    val tech: String = "",
    val nrMode: String = "", // "SA", "NSA", or ""
    val primaryBand: String = "",
    val primaryFreqMhz: Double? = null,
    val primaryBwMhz: Double? = null,
    val carriers: List<ActiveCarrierObs> = emptyList(),
    val taDistanceM: Double? = null,
    val taTech: String = "",
    val taScsKhz: Int? = null,
    val pathLossDb: Double? = null,
    val rsrpDbm: Double? = null,
    val beamPorts: Int? = null,
    val beamMassiveMimo: Boolean = false,
    val servingRi: Int? = null,
    val strongSameFreqNeighborDeltaDb: Double? = null,
)

/**
 * 100% client-side Anatel Licenciamento + SEI cache for Android (zero NX620v CPU or flash usage).
 *
 * Downloads `anatel-sites.bin.xz` directly from GitHub Releases, verifies SHA-256, streams
 * LZMA2 decompression via `org.tukaani:xz`, decodes `ANATEL1\0` (v1/v2) + `SEIX1\0` (v1/v2)
 * directly into local SQLite, and keeps a compact SoA PinCache in RAM for <2 ms pan/zoom/filter.
 */
class LocalAnatelStore(private val context: Context) :
    SQLiteOpenHelper(context, DB_NAME, null, DB_VERSION) {

    private val http = OkHttpClient.Builder()
        .connectTimeout(20, TimeUnit.SECONDS)
        .readTimeout(2, TimeUnit.MINUTES)
        .followRedirects(true)
        .followSslRedirects(true)
        .build()

    @Volatile
    private var pinCache: PinCache = PinCache.EMPTY

    @Volatile
    private var cachedStatus: AnatelStatus = AnatelStatus()

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS sites (
                station_id INTEGER PRIMARY KEY,
                uf TEXT NOT NULL,
                entity TEXT NOT NULL,
                city TEXT NOT NULL,
                city_norm TEXT NOT NULL,
                address TEXT NOT NULL,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                tech_mask INTEGER NOT NULL,
                has_massive_mimo INTEGER NOT NULL,
                bands_text TEXT NOT NULL,
                vendors_text TEXT NOT NULL,
                techs_json TEXT NOT NULL,
                is_sei INTEGER NOT NULL DEFAULT 0,
                sei_upgrade INTEGER NOT NULL DEFAULT 0,
                sei_upgraded_bands TEXT NOT NULL DEFAULT '',
                indicative_name TEXT NOT NULL DEFAULT '',
                indicative_norm TEXT NOT NULL DEFAULT '',
                sei_protocol TEXT NOT NULL DEFAULT '',
                sei_date TEXT NOT NULL DEFAULT ''
            )
            """.trimIndent(),
        )
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_local_uf ON sites(uf)")
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_local_geo ON sites(lat, lon)")
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_local_city ON sites(city_norm)")
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_local_ind ON sites(indicative_norm)")
        db.execSQL("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = Unit

    suspend fun loadIntoMemory(): AnatelStatus = withContext(Dispatchers.IO) {
        val db = readableDatabase
        var total = 0
        var sei = 0
        val ufs = mutableListOf<String>()
        val ufCounts = mutableMapOf<String, Int>()
        db.rawQuery("SELECT COUNT(*), COALESCE(SUM(CASE WHEN is_sei = 1 THEN 1 ELSE 0 END), 0) FROM sites", null).use { c ->
            if (c.moveToFirst()) {
                total = c.getInt(0)
                sei = c.getInt(1)
            }
        }
        db.rawQuery("SELECT uf, COUNT(*) FROM sites GROUP BY uf ORDER BY uf", null).use { c ->
            while (c.moveToNext()) {
                val u = c.getString(0)
                val cnt = c.getInt(1)
                ufs.add(u)
                ufCounts[u] = cnt
            }
        }
        pinCache = if (total > 0) PinCache.loadFrom(db, total) else PinCache.EMPTY
        cachedStatus = AnatelStatus(totalSites = total, seiSites = sei, ufs = ufs, ufCounts = ufCounts)
        cachedStatus
    }

    fun currentStatus(): AnatelStatus = cachedStatus

    fun queryViewport(
        south: Double,
        north: Double,
        west: Double,
        east: Double,
        zoom: Double,
        operator: String,
        tech: String,
        band: String,
        massiveMimo: Boolean,
        showSei: Boolean,
        seiOnly: Boolean,
    ): ViewportResult {
        val cache = pinCache
        if (cache.count == 0) return ViewportResult.Pins(0, emptyList())
        return cache.queryViewport(south, north, west, east, zoom, operator, tech, band, massiveMimo, showSei, seiOnly)
    }

    suspend fun getSitesByIds(ids: List<Long>): List<AnatelSite> = withContext(Dispatchers.IO) {
        if (ids.isEmpty()) return@withContext emptyList()
        val placeholders = ids.joinToString(",") { "?" }
        val sql = """
            SELECT station_id, uf, entity, city, address, lat, lon, has_massive_mimo, bands_text, vendors_text, techs_json,
                   is_sei, sei_upgrade, sei_upgraded_bands, indicative_name, sei_protocol, sei_date
            FROM sites WHERE station_id IN ($placeholders)
        """.trimIndent()
        readSites(sql, ids.map { it.toString() }.toTypedArray())
    }

    suspend fun estimateServingTowers(
        userLat: Double,
        userLon: Double,
        operator: String,
        tech: String,
        band: String,
        radiusKm: Double = 15.0,
        taDistanceM: Double? = null,
        beamMassiveMimo: Boolean = false,
        obsOverride: ServingRfObservation? = null,
    ): List<EstimatedTower> = withContext(Dispatchers.IO) {
        val cache = pinCache
        if (cache.count == 0) return@withContext emptyList()

        val op = obsOverride?.operator ?: operator
        val techStr = obsOverride?.tech?.ifBlank { tech } ?: tech
        val techNorm = normalizeTechCode(techStr)
        var ids = cache.findCandidateIds(userLat, userLon, radiusKm, op, techNorm, 150)
        if (ids.isEmpty()) ids = cache.findCandidateIds(userLat, userLon, 40.0, op, "", 150)
        if (ids.isEmpty()) ids = cache.findCandidateIds(userLat, userLon, 40.0, "", "", 120)
        if (ids.isEmpty()) return@withContext emptyList()

        val sites = getSitesByIds(ids)
        val obs = obsOverride ?: ServingRfObservation(
            operator = op,
            tech = techStr,
            primaryBand = band,
            taDistanceM = taDistanceM,
            beamMassiveMimo = beamMassiveMimo,
        )
        scoreServingTowerCandidates(sites, userLat, userLon, obs)
    }

    suspend fun searchSites(
        query: String,
        operator: String,
        tech: String,
        band: String,
        massiveMimo: Boolean,
        showSei: Boolean,
        seiOnly: Boolean,
        limit: Int = 50,
    ): List<AnatelSite> = withContext(Dispatchers.IO) {
        val q = query.trim()
        val qNorm = foldAccentsLower(q)
        val where = StringBuilder("1=1")
        val args = mutableListOf<String>()
        if (q.isNotEmpty()) {
            val like = "%$qNorm%"
            val asId = q.toLongOrNull()
            if (asId != null) {
                where.append(" AND (station_id = ? OR city_norm LIKE ? OR indicative_norm LIKE ? OR LOWER(sei_protocol) LIKE ?)")
                args.add(asId.toString())
                args.add(like)
                args.add(like)
                args.add(like)
            } else {
                where.append(" AND (city_norm LIKE ? OR indicative_norm LIKE ? OR LOWER(sei_protocol) LIKE ? OR LOWER(address) LIKE ?)")
                args.add(like)
                args.add(like)
                args.add(like)
                args.add(like)
            }
        }
        if (operator.isNotBlank()) {
            where.append(" AND UPPER(entity) LIKE ?")
            args.add("%${operator.uppercase(Locale.US)}%")
        }
        if (tech.isNotBlank()) {
            val bit = TECH_BIT[tech.uppercase(Locale.US)] ?: 0
            if (bit != 0) {
                where.append(" AND (tech_mask & ?) != 0")
                args.add(bit.toString())
            }
        }
        if (band.isNotBlank()) {
            val num = band.filter { it.isDigit() }
            if (num.isNotEmpty()) {
                where.append(" AND ((' ' || UPPER(bands_text) || ' ') LIKE ? OR (' ' || UPPER(bands_text) || ' ') LIKE ? OR (' ' || UPPER(bands_text) || ' ') LIKE ?)")
                args.add("% $num %")
                args.add("% B$num %")
                args.add("% N$num %")
            }
        }
        if (massiveMimo) where.append(" AND has_massive_mimo = 1")
        if (seiOnly) where.append(" AND is_sei = 1") else if (!showSei) where.append(" AND (is_sei = 0 OR sei_upgrade = 1)")

        val sql = """
            SELECT station_id, uf, entity, city, address, lat, lon, has_massive_mimo, bands_text, vendors_text, techs_json,
                   is_sei, sei_upgrade, sei_upgraded_bands, indicative_name, sei_protocol, sei_date
            FROM sites WHERE $where LIMIT $limit
        """.trimIndent()
        readSites(sql, args.toTypedArray())
    }

    suspend fun clearAll() = withContext(Dispatchers.IO) {
        val db = writableDatabase
        db.delete("sites", null, null)
        db.delete("meta", null, null)
        pinCache = PinCache.EMPTY
        cachedStatus = AnatelStatus()
    }

    /** Downloads directly from GitHub Releases, verifies SHA-256, decodes XZ + ANATEL1 + SEIX1 on phone CPU into local SQLite. */
    suspend fun syncFromGitHub(
        ufFilter: String,
        onProgress: (AnatelSyncState) -> Unit,
    ): AnatelStatus = withContext(Dispatchers.IO) {
        val cleanUf = ufFilter.trim().uppercase(Locale.US)
        onProgress(AnatelSyncState(running = true, phase = "Consultando manifesto Anatel...", progress = 5))

        val manReq = Request.Builder().url(MANIFEST_URL).header("User-Agent", "NX620v-Suite-Android").get().build()
        val man = http.newCall(manReq).execute().use { resp ->
            if (!resp.isSuccessful) throw IOException("Manifesto HTTP ${resp.code}")
            JSONObject(resp.body.string())
        }
        val file = man.optString("file", "anatel-sites.bin.xz").trim()
        if (!SAFE_FILE.matches(file)) throw IOException("Nome de arquivo inválido: $file")
        val wantSha = man.optString("sha256", "").lowercase(Locale.ROOT)
        val totalBytes = man.optLong("size", -1L)

        val tmpFile = File(context.cacheDir, "anatel-local-${System.nanoTime()}.bin.xz")
        try {
            val dlReq = Request.Builder().url(RELEASE_BASE + file).header("User-Agent", "NX620v-Suite-Android").get().build()
            val md = MessageDigest.getInstance("SHA-256")
            http.newCall(dlReq).execute().use { resp ->
                if (!resp.isSuccessful) throw IOException("Download HTTP ${resp.code}")
                val size = if (totalBytes > 0) totalBytes else resp.body.contentLength()
                var got = 0L
                resp.body.byteStream().use { inp ->
                    tmpFile.outputStream().buffered(64 * 1024).use { out ->
                        val buf = ByteArray(32 * 1024)
                        var lastPct = -1
                        while (true) {
                            val n = inp.read(buf)
                            if (n <= 0) break
                            out.write(buf, 0, n)
                            md.update(buf, 0, n)
                            got += n
                            val pct = if (size > 0) (5 + 45 * got / size).toInt().coerceIn(5, 50) else 25
                            if (pct != lastPct) {
                                lastPct = pct
                                onProgress(AnatelSyncState(running = true, phase = "Baixando base Anatel...", progress = pct))
                            }
                        }
                    }
                }
            }
            if (wantSha.isNotEmpty()) {
                val gotSha = md.digest().joinToString("") { "%02x".format(it) }
                if (gotSha != wantSha) throw IOException("Falha na verificação SHA-256")
            }

            onProgress(AnatelSyncState(running = true, phase = "Decodificando no celular (XZ + SEI)...", progress = 55))
            val imported = decodeIntoSqlite(tmpFile, cleanUf) { count ->
                val p = (55 + (count / 3500)).coerceIn(55, 92)
                onProgress(AnatelSyncState(running = true, phase = "Gravando localmente ($count ERBs)...", progress = p, imported = count))
            }
            onProgress(AnatelSyncState(running = true, phase = "Indexando mapa em memória...", progress = 95, imported = imported))
            val st = loadIntoMemory()
            onProgress(AnatelSyncState(running = false, phase = "Concluído! ${st.totalSites} ERBs (${st.seiSites} SEI).", progress = 100, imported = st.totalSites))
            st
        } finally {
            tmpFile.delete()
        }
    }

    private fun decodeIntoSqlite(xzFile: File, cleanUf: String, onBatch: (Int) -> Unit): Int {
        val db = writableDatabase
        var inserted = 0
        val eqMap = HashMap<String, AnatelRruInfo>()

        db.beginTransaction()
        try {
            db.delete("sites", null, null)
            val stmt = db.compileStatement(
                """
                INSERT OR REPLACE INTO sites (
                    station_id, uf, entity, city, city_norm, address, lat, lon, tech_mask, has_massive_mimo,
                    bands_text, vendors_text, techs_json, is_sei, sei_upgrade, sei_upgraded_bands,
                    indicative_name, indicative_norm, sei_protocol, sei_date
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,0,0,'','','','','')
                """.trimIndent(),
            )
            val seiStmt = db.compileStatement(
                "UPDATE sites SET is_sei = 1, sei_upgrade = ?, sei_upgraded_bands = ?, indicative_name = ?, indicative_norm = ?, sei_protocol = ?, sei_date = ? WHERE station_id = ?",
            )

            XZInputStream(BufferedInputStream(xzFile.inputStream(), 64 * 1024)).use { xz ->
                val r = BinReader(BufferedInputStream(xz, 64 * 1024))
                val magic = r.readBytes(8)
                if (!magic.contentEquals(ANATEL_MAGIC)) throw IOException("Magic ANATEL1 inválido")
                val ver = r.readU16LE()
                if (ver !in 1..2) throw IOException("Versão ANATEL1 não suportada: $ver")
                val genAt = r.readI64LE()
                val siteCount = r.readI32LE()

                val ufs = r.readStringTable()
                val entities = r.readStringTable()
                val cities = r.readStringTable()
                val bands = r.readStringTable()
                val rrus = r.readStringTable()
                val ants = r.readStringTable()
                val dates = r.readStringTable()
                val nrModes = r.readStringTable()

                if (ver >= 2) {
                    val eqCnt = r.readUVarint().toInt()
                    for (i in 0 until eqCnt) {
                        val aid = r.readString()
                        val vendor = r.readString()
                        val mimo = r.readString().ifEmpty { null }
                        val massive = r.readU8() != 0
                        val nCnt = r.readUVarint().toInt()
                        val names = List(nCnt) { r.readString() }
                        eqMap[aid] = AnatelRruInfo(vendor = vendor, mimo = mimo, massive = massive, names = names)
                    }
                }

                var prevSid = 0L
                for (i in 0 until siteCount) {
                    prevSid += r.readUVarint()
                    val uf = ufs[r.readUVarint().toInt()]
                    val entity = entities[r.readUVarint().toInt()]
                    val city = cities[r.readUVarint().toInt()]
                    val address = r.readString()
                    val lat = r.readI32LE() / 1_000_000.0
                    val lon = r.readI32LE() / 1_000_000.0
                    val techMask = r.readU8()
                    val techCnt = r.readU8()
                    val keep = cleanUf.isEmpty() || uf == cleanUf

                    val allBands = LinkedHashSet<String>()
                    val allVendors = LinkedHashSet<String>()
                    var hasMassive = false
                    val techsArr = if (keep) JSONArray() else null

                    for (ti in 0 until techCnt) {
                        val tOrd = r.readU8()
                        val tCode = TECH_BY_ORD.getOrElse(tOrd) { "LTE" }
                        val bCnt = r.readU8()
                        val bArr = if (keep) JSONArray() else null
                        for (bi in 0 until bCnt) {
                            val bName = bands[r.readUVarint().toInt()]
                            val bf = r.readU8()
                            val powerW = if ((bf and 1) != 0) r.readUVarint() / 10.0 else null
                            val rru = if ((bf and 2) != 0) rrus[r.readUVarint().toInt()] else null
                            val ant = if ((bf and 4) != 0) ants[r.readUVarint().toInt()] else null
                            val dt = if ((bf and 8) != 0) dates[r.readUVarint().toInt()] else null
                            val nm = if ((bf and 16) != 0) nrModes[r.readUVarint().toInt()].ifEmpty { null } else null
                            val cCnt = r.readU8()
                            val cArr = if (keep) JSONArray() else null
                            for (ci in 0 until cCnt) {
                                val ctx = r.readUVarint() / 1000.0
                                val bw = r.readUVarint() / 1000.0
                                val lo = r.readUVarint() / 1000.0
                                val hi = r.readUVarint() / 1000.0
                                val cf = r.readU8()
                                val rx = if ((cf and 1) != 0) r.readUVarint() / 1000.0 else null
                                val nmIdx = (cf ushr 1) and 0x7F
                                val cNr = nrModes.getOrNull(nmIdx)?.ifEmpty { null }
                                cArr?.put(
                                    JSONObject().apply {
                                        put("tx", ctx); put("bw", bw); put("lo", lo); put("hi", hi)
                                        if (rx != null) put("rx", rx)
                                        if (cNr != null) put("nm", cNr)
                                    },
                                )
                            }
                            if (keep) {
                                allBands.add(bName.uppercase(Locale.US))
                                val rInfo = rru?.let { eqMap[it] }
                                for (code in listOfNotNull(rru, ant)) {
                                    eqMap[code]?.let { eq ->
                                        if (eq.vendor.isNotEmpty()) allVendors.add(eq.vendor)
                                        if (eq.massive) hasMassive = true
                                    }
                                }
                                bArr!!.put(
                                    JSONObject().apply {
                                        put("b", bName)
                                        if (powerW != null) put("p", powerW)
                                        if (rru != null) put("r", rru)
                                        if (ant != null) put("a", ant)
                                        if (dt != null) put("d", dt)
                                        if (nm != null) put("nm", nm)
                                        if (rInfo != null) {
                                            put("ri", JSONObject().apply {
                                                put("v", rInfo.vendor)
                                                if (rInfo.mimo != null) put("m", rInfo.mimo)
                                                put("mm", rInfo.massive)
                                            })
                                        }
                                        put("c", cArr)
                                    },
                                )
                            }
                        }
                        val sCnt = r.readU8()
                        val sArr = if (keep) JSONArray() else null
                        for (si in 0 until sCnt) {
                            val az = r.readU16LE()
                            val sf = r.readU8()
                            val bw = if ((sf and 1) != 0) r.readUVarint() / 10.0 else null
                            val h = if ((sf and 2) != 0) r.readUVarint() / 10.0 else null
                            val tilt = if ((sf and 4) != 0) r.readSVarint() / 10.0 else null
                            val gain = if ((sf and 8) != 0) r.readUVarint() / 10.0 else null
                            val spw = if ((sf and 16) != 0) r.readUVarint() / 10.0 else null
                            if ((sf and 32) != 0) r.readUVarint()
                            if ((sf and 64) != 0) r.readUVarint()
                            val sbCnt = r.readU8()
                            val sbArr = if (keep) JSONArray() else null
                            for (k in 0 until sbCnt) {
                                val sb = bands[r.readUVarint().toInt()]
                                sbArr?.put(sb)
                            }
                            sArr?.put(
                                JSONObject().apply {
                                    put("az", az)
                                    if (bw != null) put("bw", bw)
                                    if (h != null) put("h", h)
                                    if (tilt != null) put("t", tilt)
                                    if (gain != null) put("g", gain)
                                    if (spw != null) put("p", spw)
                                    put("b", sbArr)
                                },
                            )
                        }
                        techsArr?.put(JSONObject().apply { put("t", tCode); put("b", bArr); put("s", sArr) })
                    }

                    if (keep) {
                        stmt.clearBindings()
                        stmt.bindLong(1, prevSid)
                        stmt.bindString(2, uf)
                        stmt.bindString(3, entity)
                        stmt.bindString(4, city)
                        stmt.bindString(5, foldAccentsLower(city))
                        stmt.bindString(6, address)
                        stmt.bindDouble(7, lat)
                        stmt.bindDouble(8, lon)
                        stmt.bindLong(9, techMask.toLong())
                        stmt.bindLong(10, if (hasMassive) 1L else 0L)
                        stmt.bindString(11, allBands.sorted().joinToString(" "))
                        stmt.bindString(12, allVendors.sorted().joinToString(","))
                        stmt.bindString(13, techsArr.toString())
                        stmt.executeInsert()
                        inserted++
                        if ((inserted and 0x3FF) == 0) onBatch(inserted)
                    }
                }

                // Optional SEIX1\0 trailer (v1/v2)
                val firstB = r.tryReadU8()
                if (firstB == SEI_MAGIC[0].toInt()) {
                    val rest = r.readBytes(SEI_MAGIC.size - 1)
                    if (rest.indices.all { rest[it] == SEI_MAGIC[it + 1] }) {
                        val tVer = r.readU8()
                        if (tVer == 1 || tVer == 2) {
                            val sc = r.readUVarint().toInt()
                            var prevSei = 0L
                            for (si in 0 until sc) {
                                prevSei += r.readUVarint()
                                val kind = if (tVer >= 2) r.readU8() else 1
                                val ind = r.readString()
                                val proto = r.readString()
                                val dt = r.readString()
                                val upBands = if (tVer >= 2) r.readString() else ""
                                seiStmt.clearBindings()
                                seiStmt.bindLong(1, if (kind == 2) 1L else 0L)
                                seiStmt.bindString(2, upBands)
                                seiStmt.bindString(3, ind)
                                seiStmt.bindString(4, foldAccentsLower(ind))
                                seiStmt.bindString(5, proto)
                                seiStmt.bindString(6, dt)
                                seiStmt.bindLong(7, prevSei)
                                seiStmt.executeUpdateDelete()
                            }
                        }
                    }
                }

                db.insertWithOnConflict("meta", null, ContentValues().apply { put("key", "generated_at"); put("value", genAt.toString()) }, SQLiteDatabase.CONFLICT_REPLACE)
                db.insertWithOnConflict("meta", null, ContentValues().apply { put("key", "synced_at"); put("value", (System.currentTimeMillis() / 1000).toString()) }, SQLiteDatabase.CONFLICT_REPLACE)
            }
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
        return inserted
    }

    private fun readSites(sql: String, args: Array<String>): List<AnatelSite> {
        val out = mutableListOf<AnatelSite>()
        readableDatabase.rawQuery(sql, args).use { c ->
            while (c.moveToNext()) {
                val arr = runCatching { JSONArray(c.getString(10)) }.getOrNull()
                val azs = mutableListOf<Double>()
                val techs = if (arr == null) emptyList() else List(arr.length()) { ti ->
                    val to = arr.getJSONObject(ti)
                    val bArr = to.optJSONArray("b")
                    val bands = if (bArr == null) emptyList() else List(bArr.length()) { bi ->
                        val bo = bArr.getJSONObject(bi)
                        val cArr = bo.optJSONArray("c")
                        val carriers = if (cArr == null) emptyList() else List(cArr.length()) { ci ->
                            val co = cArr.getJSONObject(ci)
                            AnatelCarrier(
                                centerMhz = co.optDouble("tx", 0.0),
                                bwMhz = co.optDouble("bw", 0.0),
                                lowMhz = co.optDouble("lo", 0.0),
                                highMhz = co.optDouble("hi", 0.0),
                                rxMhz = if (co.has("rx")) co.optDouble("rx") else null,
                                nrMode = co.optString("nm", "").ifEmpty { null },
                            )
                        }
                        val ri = bo.optJSONObject("ri")?.let { rio ->
                            AnatelRruInfo(
                                vendor = rio.optString("v", ""),
                                mimo = rio.optString("m", "").ifEmpty { null },
                                massive = rio.optBoolean("mm", false),
                            )
                        }
                        AnatelBandInfo(
                            band = bo.optString("b", ""),
                            powerW = if (bo.has("p")) bo.optDouble("p") else null,
                            rru = bo.optString("r", "").ifEmpty { null },
                            rruInfo = ri,
                            antenna = bo.optString("a", "").ifEmpty { null },
                            date = bo.optString("d", "").ifEmpty { null },
                            nrMode = bo.optString("nm", "").ifEmpty { null },
                            carriers = carriers,
                        )
                    }
                    val sArr = to.optJSONArray("s")
                    val sectors = if (sArr == null) emptyList() else List(sArr.length()) { si ->
                        val so = sArr.getJSONObject(si)
                        val az = so.optInt("az", 0)
                        azs.add(az.toDouble())
                        val sbArr = so.optJSONArray("b")
                        val sbList = if (sbArr == null) emptyList() else List(sbArr.length()) { sbArr.optString(it) }
                        AnatelSector(
                            azimuthDeg = az,
                            beamwidthDeg = if (so.has("bw")) so.optDouble("bw") else null,
                            heightM = if (so.has("h")) so.optDouble("h") else null,
                            tiltDeg = if (so.has("t")) so.optDouble("t") else null,
                            gainDbi = if (so.has("g")) so.optDouble("g") else null,
                            powerW = if (so.has("p")) so.optDouble("p") else null,
                            bands = sbList,
                        )
                    }
                    AnatelTechInfo(tech = to.optString("t", ""), bands = bands, sectors = sectors)
                }
                val upCsv = c.getString(13).orEmpty()
                val upSet = if (upCsv.isBlank()) emptySet() else upCsv.split(',').map { it.trim().uppercase(Locale.US) }.filter { it.isNotEmpty() }.toSet()
                out.add(
                    AnatelSite(
                        stationId = c.getLong(0),
                        uf = c.getString(1),
                        entity = c.getString(2),
                        city = c.getString(3),
                        address = c.getString(4),
                        lat = c.getDouble(5),
                        lon = c.getDouble(6),
                        hasMassiveMimo = c.getInt(7) != 0,
                        bandsText = c.getString(8),
                        vendors = c.getString(9),
                        sectorAzimuths = azs,
                        techs = techs,
                        isSei = c.getInt(11) != 0,
                        seiUpgrade = c.getInt(12) != 0,
                        seiUpgradedBands = upSet,
                        indicativeName = c.getString(14).orEmpty(),
                        seiProtocol = c.getString(15).orEmpty(),
                        seiDate = c.getString(16).orEmpty(),
                    ),
                )
            }
        }
        return out
    }

    sealed interface ViewportResult {
        data class Clusters(val total: Int, val items: List<AnatelCluster>) : ViewportResult
        data class Pins(val total: Int, val items: List<AnatelSite>) : ViewportResult
    }

    private class PinCache(
        val count: Int,
        private val stationIds: LongArray,
        private val lats: FloatArray,
        private val lons: FloatArray,
        private val entityIds: ShortArray,
        private val techMasks: ByteArray,
        private val bandMasks: LongArray,
        private val flags: ByteArray,
        private val entityNames: Array<String>,
        private val bandIndex: Map<String, Int>,
    ) {
        fun queryViewport(
            south: Double,
            north: Double,
            west: Double,
            east: Double,
            zoom: Double,
            operator: String,
            tech: String,
            band: String,
            massiveMimo: Boolean,
            showSei: Boolean,
            seiOnly: Boolean,
        ): ViewportResult {
            val fS = south.toFloat()
            val fN = north.toFloat()
            val fW = west.toFloat()
            val fE = east.toFloat()
            val opUp = operator.uppercase(Locale.US)
            val allowedEnt = if (opUp.isEmpty()) null else BooleanArray(entityNames.size) { entityNames[it].uppercase(Locale.US).contains(opUp) }
            val reqTechBit = if (tech.isEmpty()) 0 else TECH_BIT[tech.uppercase(Locale.US)] ?: 0
            val bandNum = band.filter { it.isDigit() }
            var reqBandMask = 0L
            if (bandNum.isNotEmpty()) {
                bandIndex[bandNum]?.let { if (it < 64) reqBandMask = reqBandMask or (1L shl it) }
                if (bandNum == "7") bandIndex["7P"]?.let { if (it < 64) reqBandMask = reqBandMask or (1L shl it) }
                if (reqBandMask == 0L) return ViewportResult.Pins(0, emptyList())
            }

            fun matches(i: Int): Boolean {
                val la = lats[i]
                if (la < fS || la > fN) return false
                val lo = lons[i]
                if (lo < fW || lo > fE) return false
                val fl = flags[i].toInt()
                val isSei = (fl and FLAG_SEI) != 0
                val isUp = (fl and FLAG_SEI_UPGRADE) != 0
                if (seiOnly && !isSei) return false
                if (!showSei && isSei && !isUp) return false
                if (massiveMimo && (fl and FLAG_MASSIVE) == 0) return false
                if (allowedEnt != null && !allowedEnt[entityIds[i].toInt()]) return false
                if (reqTechBit != 0 && (techMasks[i].toInt() and reqTechBit) == 0) return false
                if (reqBandMask != 0L && (bandMasks[i] and reqBandMask) == 0L) return false
                return true
            }

            if (zoom >= 12.0) {
                val pins = ArrayList<AnatelSite>(256)
                for (i in 0 until count) {
                    if (!matches(i)) continue
                    val fl = flags[i].toInt()
                    pins.add(
                        AnatelSite(
                            stationId = stationIds[i],
                            entity = entityNames[entityIds[i].toInt()],
                            city = "",
                            uf = "",
                            address = "",
                            lat = lats[i].toDouble(),
                            lon = lons[i].toDouble(),
                            bandsText = "",
                            vendors = "",
                            hasMassiveMimo = (fl and FLAG_MASSIVE) != 0,
                            isSei = (fl and FLAG_SEI) != 0,
                            seiUpgrade = (fl and FLAG_SEI_UPGRADE) != 0,
                        ),
                    )
                    if (pins.size > 2500) return clusterMatching(zoom, ::matches)
                }
                return ViewportResult.Pins(pins.size, pins)
            }
            return clusterMatching(zoom, ::matches)
        }

        private class Bucket(var sLat: Double = 0.0, var sLon: Double = 0.0, var cnt: Int = 0, var sid: Long = 0L, var eid: Int = 0, var fl: Int = 0)

        private inline fun clusterMatching(zoom: Double, matches: (Int) -> Boolean): ViewportResult.Clusters {
            val cellDeg = (360.0 / (2.0.pow(zoom) * 5.2)).coerceIn(0.008, 7.5)
            val inv = 1.0 / cellDeg
            val map = HashMap<Long, Bucket>(256)
            var total = 0
            for (i in 0 until count) {
                if (!matches(i)) continue
                total++
                val la = lats[i].toDouble()
                val lo = lons[i].toDouble()
                val key = (floor(la * inv).toLong() shl 32) xor (floor(lo * inv).toLong() and 0xFFFFFFFFL)
                val b = map.getOrPut(key) { Bucket(sid = stationIds[i], eid = entityIds[i].toInt(), fl = flags[i].toInt()) }
                b.sLat += la
                b.sLon += lo
                b.cnt++
            }
            val out = ArrayList<AnatelCluster>(map.size)
            for (b in map.values) {
                if (b.cnt == 1) {
                    out.add(AnatelCluster(b.sLat, b.sLon, 1, b.sid, entityNames[b.eid], (b.fl and FLAG_SEI) != 0, (b.fl and FLAG_SEI_UPGRADE) != 0))
                } else {
                    out.add(AnatelCluster(b.sLat / b.cnt, b.sLon / b.cnt, b.cnt))
                }
            }
            return ViewportResult.Clusters(total, out)
        }

        fun findCandidateIds(
            lat: Double,
            lon: Double,
            radiusKm: Double,
            operator: String,
            tech: String,
            limit: Int = 150,
        ): List<Long> {
            val dLat = radiusKm / 111.0
            val dLon = radiusKm / (111.0 * max(0.2, abs(cos(lat * PI / 180.0))))
            val minLat = (lat - dLat).toFloat()
            val maxLat = (lat + dLat).toFloat()
            val minLon = (lon - dLon).toFloat()
            val maxLon = (lon + dLon).toFloat()
            val opKey = normalizeOperatorKey(operator)
            val opUp = operator.trim().uppercase(Locale.US)
            val allowedEnt = if (opUp.isEmpty()) {
                null
            } else {
                BooleanArray(entityNames.size) { i ->
                    val ent = entityNames[i]
                    normalizeOperatorKey(ent) == opKey || ent.uppercase(Locale.US).contains(opUp)
                }
            }
            val reqTechBit = if (tech.isBlank()) 0 else TECH_BIT[normalizeTechCode(tech)] ?: 0
            val scored = ArrayList<Pair<Double, Long>>(128)
            for (i in 0 until count) {
                val sLat = lats[i]
                if (sLat < minLat || sLat > maxLat) continue
                val sLon = lons[i]
                if (sLon < minLon || sLon > maxLon) continue
                if (allowedEnt != null && !allowedEnt[entityIds[i].toInt()]) continue
                if (reqTechBit != 0 && (techMasks[i].toInt() and reqTechBit) == 0) continue
                val dist = haversineKm(lat, lon, sLat.toDouble(), sLon.toDouble())
                if (dist <= radiusKm) scored.add(dist to stationIds[i])
            }
            scored.sortBy { it.first }
            return scored.take(limit).map { it.second }
        }

        companion object {
            val EMPTY = PinCache(0, LongArray(0), FloatArray(0), FloatArray(0), ShortArray(0), ByteArray(0), LongArray(0), ByteArray(0), emptyArray(), emptyMap())

            fun loadFrom(db: SQLiteDatabase, total: Int): PinCache {
                val ids = LongArray(total)
                val lats = FloatArray(total)
                val lons = FloatArray(total)
                val eids = ShortArray(total)
                val tMasks = ByteArray(total)
                val bMasks = LongArray(total)
                val flags = ByteArray(total)
                val entList = ArrayList<String>(32)
                val entMap = HashMap<String, Int>(32)
                val bandMap = HashMap<String, Int>(32)

                var i = 0
                db.rawQuery("SELECT station_id, lat, lon, entity, tech_mask, has_massive_mimo, is_sei, sei_upgrade, bands_text FROM sites", null).use { c ->
                    while (c.moveToNext() && i < total) {
                        ids[i] = c.getLong(0)
                        lats[i] = c.getDouble(1).toFloat()
                        lons[i] = c.getDouble(2).toFloat()
                        val ent = c.getString(3) ?: ""
                        eids[i] = entMap.getOrPut(ent) { entList.add(ent); entList.size - 1 }.toShort()
                        tMasks[i] = c.getInt(4).toByte()
                        var fl = 0
                        if (c.getInt(5) != 0) fl = fl or FLAG_MASSIVE
                        if (c.getInt(6) != 0) fl = fl or FLAG_SEI
                        if (c.getInt(7) != 0) fl = fl or FLAG_SEI_UPGRADE
                        flags[i] = fl.toByte()
                        val bt = c.getString(8).orEmpty()
                        if (bt.isNotEmpty()) {
                            var bm = 0L
                            for (rawB in bt.split(' ')) {
                                val clean = rawB.removePrefix("N").removePrefix("B").removePrefix("W").uppercase(Locale.US)
                                if (clean.isEmpty()) continue
                                val bIdx = bandMap.getOrPut(clean) { bandMap.size }
                                if (bIdx < 64) bm = bm or (1L shl bIdx)
                            }
                            bMasks[i] = bm
                        }
                        i++
                    }
                }
                return PinCache(i, ids, lats, lons, eids, tMasks, bMasks, flags, entList.toTypedArray(), bandMap)
            }
        }
    }

    private class BinReader(private val input: InputStream) {
        fun tryReadU8(): Int = input.read()
        fun readU8(): Int = input.read().also { if (it < 0) throw EOFException("EOF") }
        fun readBytes(n: Int): ByteArray {
            val buf = ByteArray(n)
            var off = 0
            while (off < n) {
                val r = input.read(buf, off, n - off)
                if (r < 0) throw EOFException("EOF")
                off += r
            }
            return buf
        }
        fun readU16LE(): Int = readU8() or (readU8() shl 8)
        fun readI32LE(): Int = readU8() or (readU8() shl 8) or (readU8() shl 16) or (readU8() shl 24)
        fun readI64LE(): Long {
            var v = 0L
            for (i in 0 until 8) v = v or (readU8().toLong() shl (i * 8))
            return v
        }
        fun readUVarint(): Long {
            var res = 0L
            var sh = 0
            while (true) {
                val b = readU8()
                res = res or ((b and 0x7F).toLong() shl sh)
                if ((b and 0x80) == 0) return res
                sh += 7
            }
        }
        fun readSVarint(): Long {
            val u = readUVarint()
            return (u ushr 1) xor -(u and 1L)
        }
        fun readString(): String {
            val len = readUVarint().toInt()
            return if (len == 0) "" else String(readBytes(len), Charsets.UTF_8)
        }
        fun readStringTable(): Array<String> = Array(readUVarint().toInt()) { readString() }
    }

    companion object {
        private const val DB_NAME = "nx_anatel_local.db"
        private const val DB_VERSION = 1
        private const val RELEASE_BASE = "https://github.com/amorim/efira/releases/download/anatel-data/"
        private const val MANIFEST_URL = RELEASE_BASE + "anatel-manifest.json"
        private val SAFE_FILE = Regex("^[A-Za-z0-9._-]+$")
        private val ANATEL_MAGIC = byteArrayOf('A'.code.toByte(), 'N'.code.toByte(), 'A'.code.toByte(), 'T'.code.toByte(), 'E'.code.toByte(), 'L'.code.toByte(), '1'.code.toByte(), 0)
        private val SEI_MAGIC = byteArrayOf('S'.code.toByte(), 'E'.code.toByte(), 'I'.code.toByte(), 'X'.code.toByte(), '1'.code.toByte(), 0)
        private val TECH_BY_ORD = arrayOf("NR", "LTE", "WCDMA", "GSM", "CDMA")
        private val TECH_BIT = mapOf("NR" to 1, "5G" to 1, "LTE" to 2, "4G" to 2, "WCDMA" to 4, "3G" to 4, "GSM" to 8, "2G" to 8, "CDMA" to 16)
        private const val FLAG_MASSIVE = 1 shl 0
        private const val FLAG_SEI = 1 shl 1
        private const val FLAG_SEI_UPGRADE = 1 shl 2
        private val BAND_NUM_RE = Regex("\\d+")
        private val TIM_WORD_RE = Regex("\\bTIM\\b")
        private val OI_WORD_RE = Regex("\\b(?:OI|TNL)\\b")

        fun foldAccentsLower(s: String): String =
            Normalizer.normalize(s, Normalizer.Form.NFD).replace(Regex("\\p{InCombiningDiacriticalMarks}+"), "").lowercase(Locale.ROOT)

        fun normalizeTechCode(raw: String): String {
            val u = raw.uppercase(Locale.US)
            return when {
                u.contains("5G") || u.contains("NR") -> "NR"
                u.contains("4G") || u.contains("LTE") -> "LTE"
                u.contains("3G") || u.contains("WCDMA") || u.contains("UMTS") || u.contains("HSPA") -> "WCDMA"
                u.contains("2G") || u.contains("GSM") || u.contains("EDGE") -> "GSM"
                u.contains("CDMA") -> "CDMA"
                else -> ""
            }
        }

        fun normalizeOperatorKey(name: String): String {
            val u = name.trim().uppercase(Locale.US)
            return when {
                u.contains("TELEFONICA") || u.contains("VIVO") -> "VIVO"
                u.contains("CLARO") || u.contains("NEXTEL") -> "CLARO"
                TIM_WORD_RE.containsMatchIn(u) -> "TIM"
                u.contains("BRISANET") -> "BRISANET"
                u.contains("ALGAR") || u.contains("CTBC") -> "ALGAR"
                u.contains("UNIFIQUE") -> "UNIFIQUE"
                u.contains("LIGGA") || u.contains("COPEL") -> "LIGGA"
                u.contains("IEZ") -> "IEZ"
                u.contains("SERCOMTEL") -> "SERCOMTEL"
                u.contains("SURF") -> "SURF"
                OI_WORD_RE.containsMatchIn(u) -> "OI"
                else -> u
            }
        }

        fun haversineKm(lat1: Double, lon1: Double, lat2: Double, lon2: Double): Double {
            val r = 6371.0
            val p1 = lat1 * PI / 180.0
            val p2 = lat2 * PI / 180.0
            val dp = (lat2 - lat1) * PI / 180.0
            val dl = (lon2 - lon1) * PI / 180.0
            val a = sin(dp / 2.0).pow(2) + cos(p1) * cos(p2) * sin(dl / 2.0).pow(2)
            return r * 2.0 * atan2(sqrt(a), sqrt(max(0.0, 1.0 - a)))
        }

        fun bearingDeg(lat1: Double, lon1: Double, lat2: Double, lon2: Double): Double {
            val p1 = lat1 * PI / 180.0
            val p2 = lat2 * PI / 180.0
            val dl = (lon2 - lon1) * PI / 180.0
            val y = sin(dl) * cos(p2)
            val x = cos(p1) * sin(p2) - sin(p1) * cos(p2) * cos(dl)
            return ((atan2(y, x) * 180.0 / PI) + 360.0) % 360.0
        }

        fun angularDiffDeg(a: Double, b: Double): Double {
            var d = abs(a - b) % 360.0
            if (d > 180.0) d = 360.0 - d
            return d
        }

        private fun extractBandNums(raw: String): List<String> =
            BAND_NUM_RE.findAll(raw).map { it.value }.toList()

        private fun approxBandFreqMhz(bandNum: String): Double? = when (bandNum) {
            "28" -> 760.0
            "5" -> 875.0
            "8" -> 945.0
            "3" -> 1840.0
            "1" -> 2140.0
            "40" -> 2350.0
            "7", "38" -> 2650.0
            "78", "77" -> 3500.0
            "258" -> 26000.0
            else -> null
        }

        private fun siteHasBandInSeiUpgrade(site: AnatelSite, techCode: String, bandNums: List<String>): Boolean {
            if (!site.seiUpgrade || site.seiUpgradedBands.isEmpty() || bandNums.isEmpty()) return false
            val tcUp = techCode.uppercase(Locale.US)
            for (raw in site.seiUpgradedBands) {
                val u = raw.uppercase(Locale.US)
                val parts = u.split(':')
                if (parts.size == 2 && tcUp.isNotEmpty() && parts[0] != tcUp) continue
                val nums = extractBandNums(if (parts.size == 2) parts[1] else u)
                if (nums.any { it in bandNums }) return true
            }
            return false
        }

        private fun taStepMeters(taTech: String, scsKhz: Int?, fallbackTech: String): Double {
            val t = normalizeTechCode(taTech.ifBlank { fallbackTech })
            if (t == "NR") {
                val scs = scsKhz?.takeIf { it > 0 } ?: 30
                return when {
                    scs <= 15 -> 78.12
                    scs <= 30 -> 39.06
                    else -> 19.53
                }
            }
            if (t == "GSM") return 553.85
            return 78.12
        }

        private fun horizontalAtten3gppDb(azDiffDeg: Double, beamwidthDeg: Double): Double {
            val hpbw = beamwidthDeg.coerceIn(30.0, 120.0)
            return min(12.0 * (azDiffDeg / hpbw).pow(2), 25.0)
        }

        /**
         * Bayesian log-likelihood serving-tower estimator (1:1 parity with Web scoreServingTowerCandidates).
         */
        fun scoreServingTowerCandidates(
            sites: List<AnatelSite>,
            userLat: Double,
            userLon: Double,
            obs: ServingRfObservation,
        ): List<EstimatedTower> {
            if (sites.isEmpty()) return emptyList()

            val techNorm = normalizeTechCode(obs.tech)
            val opKey = if (obs.operator.isNotBlank()) normalizeOperatorKey(obs.operator) else ""
            val primaryNums = extractBandNums(obs.primaryBand)
            val primarySet = primaryNums.toSet()
            val taM = obs.taDistanceM?.takeIf { it.isFinite() && it >= 0.0 }
            val plDb = obs.pathLossDb?.takeIf { it.isFinite() && it in 45.0..175.0 }
            val freqMhz = obs.primaryFreqMhz?.takeIf { it > 200.0 }
                ?: primaryNums.firstOrNull()?.let { approxBandFreqMhz(it) }
            val primaryBwMhz = obs.primaryBwMhz?.takeIf { it > 0.0 }
            val stepM = taStepMeters(obs.taTech, obs.taScsKhz, techNorm)
            val beamPorts = obs.beamPorts?.takeIf { it > 0 }
            val beamMassive = obs.beamMassiveMimo || (beamPorts != null && beamPorts >= 16)
            val nearLosFromTa = if (taM != null && taM >= 30.0 && plDb != null && freqMhz != null) {
                (plDb - (32.44 + 20.0 * log10(taM / 1000.0) + 20.0 * log10(freqMhz))) < 12.0
            } else {
                false
            }

            data class SecBand(val tech: String, val bandNum: String)
            val secondaryBands = ArrayList<SecBand>()
            val seenSec = HashSet<String>()
            for (c in obs.carriers) {
                val cTech = normalizeTechCode(c.tech.ifBlank { techNorm })
                for (num in extractBandNums(c.band)) {
                    if (cTech == techNorm && num in primarySet) continue
                    val key = "$cTech:$num"
                    if (seenSec.add(key)) secondaryBands.add(SecBand(cTech, num))
                }
            }

            data class EvalRow(
                val ll: Double,
                val site: AnatelSite,
                val distKm: Double,
                val brg: Double,
                val bestSectorAz: Double?,
                val azDiffDeg: Double?,
                val taErrM: Int?,
                val matchedBand: Boolean,
                val reasons: List<String>,
            )

            val evaluated = sites.map { s ->
                val distKm = haversineKm(userLat, userLon, s.lat, s.lon)
                val distM = distKm * 1000.0
                val brg = bearingDeg(userLat, userLon, s.lat, s.lon)
                val towerToUser = bearingDeg(s.lat, s.lon, userLat, userLon)

                var ll = 0.0
                val reasons = ArrayList<String>(6)

                // 1. Distance prior
                ll += if (taM != null) -0.18 * distKm else max(-8.0, -0.55 * distKm)

                // 2. Operator match (soft bonus for RAN sharing safety)
                if (opKey.isNotEmpty() && normalizeOperatorKey(s.entity) == opKey) {
                    ll += 1.8
                }

                var matchedTech = false
                var matchedPrimaryBand = false
                var matchedPrimaryViaSei = false
                var matchedPrimaryMassive = false
                var matchedPrimary32Plus = false
                var matchedFreq = false
                var matchedBw = false
                var nrBwDiverged = false
                var sawSaSupport = false
                var sawOnlyNsa = false

                var bestBandAzDiff = 180.0
                var bestBandBw = 65.0
                var bestBandAz: Double? = null
                var secondBandAzDiff = 180.0

                var bestAnyAzDiff = 180.0
                var bestAnyBw = 65.0
                var bestAnyAz: Double? = null
                var secondAnyAzDiff = 180.0

                var maxTechHeightM = 0.0
                var sawHeight = false

                for (tc in s.techs) {
                    val okTech = techNorm.isEmpty() || tc.tech == techNorm
                    if (techNorm.isNotEmpty() && tc.tech == techNorm) matchedTech = true

                    if (okTech) {
                        for (b in tc.bands) {
                            val bNums = extractBandNums(b.band)
                            val isPrimaryHit = primarySet.isNotEmpty() && bNums.any { it in primarySet }
                            if (isPrimaryHit) {
                                matchedPrimaryBand = true
                                if (b.rruInfo?.massive == true) matchedPrimaryMassive = true
                                val mimoStr = b.rruInfo?.mimo.orEmpty().lowercase(Locale.US)
                                if ("32x32" in mimoStr || "64x64" in mimoStr) matchedPrimary32Plus = true

                                val modes = (listOfNotNull(b.nrMode) + b.carriers.mapNotNull { it.nrMode })
                                    .map { it.uppercase(Locale.US) }
                                if (modes.any { "SA" in it && it != "NSA" }) {
                                    sawSaSupport = true
                                } else if (modes.isNotEmpty() && modes.all { it == "NSA" }) {
                                    sawOnlyNsa = true
                                }

                                for (c in b.carriers) {
                                    if (freqMhz != null) {
                                        val inRange = c.lowMhz > 0.0 && c.highMhz > 0.0 && freqMhz >= c.lowMhz - 5.0 && freqMhz <= c.highMhz + 5.0
                                        val nearCenter = c.centerMhz > 0.0 && abs(c.centerMhz - freqMhz) <= 12.0
                                        if (inRange || nearCenter) matchedFreq = true
                                    }
                                    if (primaryBwMhz != null && c.bwMhz > 0.0 && abs(c.bwMhz - primaryBwMhz) <= 2.5) {
                                        matchedBw = true
                                    }
                                }
                                if (techNorm == "NR" && primaryBwMhz != null && b.carriers.any { it.bwMhz > 0.0 } && !matchedBw) {
                                    nrBwDiverged = true
                                }
                            }
                        }

                        for (sec in tc.sectors) {
                            val h = sec.heightM
                            if (h != null && h > 0.0) {
                                sawHeight = true
                                if (h > maxTechHeightM) maxTechHeightM = h
                            }
                            val diff = angularDiffDeg(sec.azimuthDeg.toDouble(), towerToUser)
                            val bw = sec.beamwidthDeg?.takeIf { it > 0.0 } ?: 65.0

                            if (diff < bestAnyAzDiff) {
                                secondAnyAzDiff = bestAnyAzDiff
                                bestAnyAzDiff = diff
                                bestAnyBw = bw
                                bestAnyAz = sec.azimuthDeg.toDouble()
                            } else if (diff < secondAnyAzDiff) {
                                secondAnyAzDiff = diff
                            }

                            val secBandNums = sec.bands.flatMap { extractBandNums(it) }
                            val secMatchesPrimary = primarySet.isNotEmpty() && secBandNums.any { it in primarySet }
                            if (secMatchesPrimary) {
                                if (diff < bestBandAzDiff) {
                                    secondBandAzDiff = bestBandAzDiff
                                    bestBandAzDiff = diff
                                    bestBandBw = bw
                                    bestBandAz = sec.azimuthDeg.toDouble()
                                } else if (diff < secondBandAzDiff) {
                                    secondBandAzDiff = diff
                                }
                            }
                        }
                    }
                }

                if (!matchedPrimaryBand && primaryNums.isNotEmpty() && siteHasBandInSeiUpgrade(s, techNorm, primaryNums)) {
                    matchedPrimaryViaSei = true
                }

                val useBandSec = bestBandAz != null
                val bestAzDiff = if (useBandSec) bestBandAzDiff else bestAnyAzDiff
                val bestBeamwidth = if (useBandSec) bestBandBw else bestAnyBw
                val bestSectorAz = if (useBandSec) bestBandAz else bestAnyAz
                val secondAzDiff = if (useBandSec) secondBandAzDiff else secondAnyAzDiff

                // 3. Technology & primary band RF fingerprint
                if (techNorm.isNotEmpty()) ll += if (matchedTech) 1.6 else -1.2
                if (primarySet.isNotEmpty()) {
                    when {
                        matchedPrimaryBand -> {
                            ll += 2.6
                            reasons.add(obs.primaryBand)
                        }
                        matchedPrimaryViaSei -> {
                            ll += 1.8
                            reasons.add("${obs.primaryBand} SEI+")
                        }
                        else -> ll -= 1.4
                    }
                }
                if (matchedFreq) ll += 0.35
                if (matchedBw) {
                    // Confirmation bonus only; 4G LTE NEVER penalized on mismatch (Anatel 10MHz vs live 20MHz)
                    ll += if (techNorm == "NR") 0.40 else 0.25
                } else if (nrBwDiverged) {
                    ll -= 0.15
                }
                if (obs.nrMode.equals("SA", ignoreCase = true) && techNorm == "NR" && matchedPrimaryBand) {
                    if (sawSaSupport) ll += 0.35 else if (sawOnlyNsa) ll -= 0.65
                }

                // Secondary CA / EN-DC bands
                if (secondaryBands.isNotEmpty()) {
                    var caHits = 0
                    var caDelta = 0.0
                    for (sb in secondaryBands) {
                        var hit = s.techs.any { tc ->
                            (sb.tech.isEmpty() || tc.tech == sb.tech) &&
                                tc.bands.any { sb.bandNum in extractBandNums(it.band) }
                        }
                        if (!hit && siteHasBandInSeiUpgrade(s, sb.tech, listOf(sb.bandNum))) hit = true
                        if (hit) {
                            caHits++
                            caDelta += 0.85
                        } else {
                            caDelta -= 0.30
                        }
                    }
                    ll += caDelta.coerceIn(-1.2, 2.2)
                    if (caHits > 0) reasons.add("CA $caHits/${secondaryBands.size}")
                }

                // 4. Band-filtered 3GPP TR 38.901 horizontal antenna pattern
                var ahDb = 0.0
                if (bestAzDiff < 180.0) {
                    ahDb = horizontalAtten3gppDb(bestAzDiff, bestBeamwidth)
                    ll += 2.4 - 0.14 * ahDb
                    val nbrDelta = obs.strongSameFreqNeighborDeltaDb
                    if (nbrDelta != null && nbrDelta <= 6.0 && secondAzDiff <= 75.0) {
                        ll += 0.35
                    }
                    reasons.add("Az ${bestAzDiff.roundToInt()}°")
                }

                // 5. Continuous asymmetric Timing Advance likelihood
                var taErrM: Int? = null
                if (taM != null) {
                    val deltaM = distM - taM
                    taErrM = deltaM.roundToInt()
                    val sigPos = max(95.0, 1.8 * stepM)
                    val sigNeg = if (nearLosFromTa) max(130.0, 2.2 * stepM) else max(170.0, 2.8 * stepM)
                    val z = abs(deltaM) / if (deltaM >= 0.0) sigPos else sigNeg
                    val huber = if (z <= 1.5) z * z else (3.0 * z - 2.25)
                    ll += (4.2 - 1.6 * huber).coerceIn(-6.5, 4.2)
                    val sign = if (deltaM >= 0.0) "+" else ""
                    reasons.add("TA ${sign}${deltaM.roundToInt()}m")
                }

                // 6. Physical Path Loss consistency (L1 path_loss_db vs FSPL & 3GPP UMa NLOS)
                if (plDb != null && freqMhz != null) {
                    val dEff = max(30.0, distM)
                    val fspl = 32.44 + 20.0 * log10(dEff / 1000.0) + 20.0 * log10(freqMhz)
                    val umaNlos = 13.54 + 39.08 * log10(dEff) + 20.0 * log10(freqMhz / 1000.0)
                    val plMin = fspl + 0.5 * ahDb - 6.0
                    val plMax = umaNlos + ahDb + 14.0
                    when {
                        plDb < plMin -> {
                            ll -= min(4.5, 0.25 * (plMin - plDb))
                            reasons.add("PL fora")
                        }
                        plDb > plMax -> {
                            ll -= min(2.0, 0.08 * (plDb - plMax))
                        }
                        taM == null -> {
                            val plMid = 0.35 * fspl + 0.65 * umaNlos + 0.7 * ahDb
                            ll += max(0.2, 2.2 - 0.08 * abs(plDb - plMid))
                            reasons.add("PL OK")
                        }
                        else -> {
                            ll += 0.6
                            reasons.add("PL OK")
                        }
                    }
                }

                // 7. Granular Beamforming CSI-RS Massive MIMO signature
                if (beamMassive) {
                    if (s.hasMassiveMimo) {
                        ll += 1.5
                        if (matchedPrimaryMassive) ll += 0.5
                        if (beamPorts != null && beamPorts >= 32 && matchedPrimary32Plus) ll += 0.3
                        reasons.add(if (beamPorts != null && beamPorts >= 32) "mMIMO 32P" else "mMIMO")
                    } else {
                        ll -= 0.9
                    }
                }

                // 8. Small-cell / indoor height sanity check
                if (sawHeight && maxTechHeightM <= 8.0 && distM > 400.0) {
                    ll -= 0.9
                }

                EvalRow(
                    ll = ll,
                    site = s,
                    distKm = distKm,
                    brg = brg,
                    bestSectorAz = bestSectorAz,
                    azDiffDeg = if (bestAzDiff < 180.0) round(bestAzDiff * 10.0) / 10.0 else null,
                    taErrM = taErrM,
                    matchedBand = matchedPrimaryBand || matchedPrimaryViaSei,
                    reasons = reasons,
                )
            }.sortedByDescending { it.ll }

            val maxLl = evaluated.first().ll
            val weights = evaluated.map { exp(max(-40.0, it.ll - maxLl)) }
            val totalW = weights.sum().takeIf { it > 0.0 } ?: 1.0
            val probs = weights.map { 100.0 * it / totalW }

            val p1 = probs.getOrElse(0) { 0.0 }
            val p2 = probs.getOrElse(1) { 0.0 }
            val gap = p1 - p2
            val topConfidence = when {
                p1 >= 72.0 && gap >= 35.0 -> "high"
                p1 >= 52.0 && gap >= 20.0 -> "medium"
                else -> "tie"
            }

            return evaluated.take(15).mapIndexed { idx, e ->
                val p = probs[idx]
                EstimatedTower(
                    stationId = e.site.stationId,
                    entity = e.site.entity,
                    city = e.site.city,
                    uf = e.site.uf,
                    address = e.site.address,
                    lat = e.site.lat,
                    lon = e.site.lon,
                    distanceKm = round(e.distKm * 100.0) / 100.0,
                    bearingFromUser = round(e.brg * 10.0) / 10.0,
                    bestSectorAz = e.bestSectorAz,
                    azDiffDeg = e.azDiffDeg,
                    taErrM = e.taErrM,
                    bandsText = e.site.bandsText,
                    hasMassiveMimo = e.site.hasMassiveMimo,
                    matchedBand = e.matchedBand,
                    score = round(p * 10.0) / 10.0,
                    probabilityPct = p.roundToInt(),
                    confidence = topConfidence,
                    reasons = e.reasons.take(5),
                    isSei = e.site.isSei,
                    seiUpgrade = e.site.seiUpgrade,
                    seiProtocol = e.site.seiProtocol,
                    seiDate = e.site.seiDate,
                )
            }
        }
    }
}
