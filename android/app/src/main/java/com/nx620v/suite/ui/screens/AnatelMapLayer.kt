package com.nx620v.suite.ui.screens

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.DashPathEffect
import android.graphics.Paint
import android.graphics.RectF
import androidx.core.content.ContextCompat
import com.nx620v.suite.R
import com.nx620v.suite.data.AnatelCluster
import com.nx620v.suite.data.AnatelSite
import com.nx620v.suite.data.EstimatedTower
import org.maplibre.android.geometry.LatLng
import org.maplibre.android.maps.MapLibreMap
import org.maplibre.android.maps.Style
import org.maplibre.android.style.expressions.Expression
import org.maplibre.android.style.layers.CircleLayer
import org.maplibre.android.style.layers.FillLayer
import org.maplibre.android.style.layers.LineLayer
import org.maplibre.android.style.layers.PropertyFactory
import org.maplibre.android.style.layers.SymbolLayer
import org.maplibre.android.style.sources.GeoJsonOptions
import org.maplibre.android.style.sources.GeoJsonSource
import org.maplibre.android.style.sources.RasterSource
import org.maplibre.android.style.sources.TileSet
import org.maplibre.geojson.Point
import java.util.Locale
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.pow
import kotlin.math.roundToInt
import kotlin.math.sin

enum class AnatelMapStyle(val label: String) {
    VECTOR("Vetorial"),
    SATELLITE("Satélite"),
    OSM("OSM"),
}

sealed interface AnatelTapHit {
    data class Cluster(val lat: Double, val lon: Double, val zoom: Double) : AnatelTapHit
    data class Site(val stationId: Long, val lat: Double, val lon: Double, val nearbyIds: List<Long>) : AnatelTapHit
}

/**
 * MapLibre Native overlay adapted directly from Efira's `AnatelMapLayer`.
 * Renders OpenFreeMap vector maps, atomic composite operator pins (dot + border + white cell-tower glyph),
 * dashed amber rings + corner indicator badges for pending SEI sites, spatial clusters, antenna dot,
 * estimated tower link line, and zoom-clamped sector petals for the focused site.
 */
class AnatelMapLayer {
    private var darkMode = false
    private var currentZoom = 13.0
    private var sitesJson = EMPTY
    private var sectorsJson = EMPTY
    private var taRingJson = EMPTY
    private var antennaJson = EMPTY
    private var estLinkJson = EMPTY
    private var selectedJson = EMPTY

    fun install(context: Context, style: Style, dark: Boolean) {
        darkMode = dark
        val strokeHex = if (dark) "#0F172A" else "#FFFFFF"
        val strokeInt = Color.parseColor(strokeHex)

        // Pre-render atomic composite tower pins (licensed + SEI variants)
        for (hex in ALL_PIN_COLORS) {
            renderCompositePinBitmap(context, hex, strokeInt, PIN_BMP_PX, isSei = false)?.let {
                style.addImage(pinImageId(hex, isSei = false), it)
            }
            renderCompositePinBitmap(context, hex, strokeInt, PIN_BMP_PX, isSei = true)?.let {
                style.addImage(pinImageId(hex, isSei = true), it)
            }
        }

        // 1. Focused sector petals
        style.addSource(GeoJsonSource(SRC_SECTORS, sectorsJson, GeoJsonOptions().withSynchronousUpdate(true)))
        style.addLayer(
            FillLayer(LYR_SECTORS_FILL, SRC_SECTORS).withProperties(
                PropertyFactory.fillColor(Expression.get("c")),
                PropertyFactory.fillOpacity(0.20f),
                PropertyFactory.fillAntialias(false),
            ),
        )
        style.addLayer(
            LineLayer(LYR_SECTORS_LINE, SRC_SECTORS).withProperties(
                PropertyFactory.lineColor(Expression.get("c")),
                PropertyFactory.lineWidth(1.4f),
                PropertyFactory.lineOpacity(0.70f),
            ),
        )

        // 1b. Live Timing Advance (TA) distance ring around antenna
        style.addSource(GeoJsonSource(SRC_TA_RING, taRingJson))
        style.addLayer(
            FillLayer(LYR_TA_FILL, SRC_TA_RING).withProperties(
                PropertyFactory.fillColor(TA_RING_HEX),
                PropertyFactory.fillOpacity(0.06f),
            ),
        )
        style.addLayer(
            LineLayer(LYR_TA_LINE, SRC_TA_RING).withProperties(
                PropertyFactory.lineColor(TA_RING_HEX),
                PropertyFactory.lineWidth(1.6f),
                PropertyFactory.lineOpacity(0.78f),
                PropertyFactory.lineDasharray(arrayOf(4f, 3f)),
            ),
        )

        // 2. Estimated serving tower link(s): #1 amber primary + soft cyan secondaries on tie/medium
        style.addSource(GeoJsonSource(SRC_EST_LINK, estLinkJson))
        style.addLayer(
            LineLayer(LYR_EST_LINK_CASING, SRC_EST_LINK).withProperties(
                PropertyFactory.lineColor(strokeHex),
                PropertyFactory.lineWidth(
                    Expression.switchCase(
                        Expression.eq(Expression.get("rank"), Expression.literal(1)),
                        Expression.literal(4.2f),
                        Expression.literal(2.8f),
                    ),
                ),
                PropertyFactory.lineOpacity(
                    Expression.switchCase(
                        Expression.eq(Expression.get("rank"), Expression.literal(1)),
                        Expression.literal(0.75f),
                        Expression.literal(0.38f),
                    ),
                ),
            ),
        )
        style.addLayer(
            LineLayer(LYR_EST_LINK, SRC_EST_LINK).withProperties(
                PropertyFactory.lineColor(
                    Expression.switchCase(
                        Expression.eq(Expression.get("rank"), Expression.literal(1)),
                        Expression.literal(SEI_ACCENT_HEX),
                        Expression.literal(TA_RING_HEX),
                    ),
                ),
                PropertyFactory.lineWidth(
                    Expression.switchCase(
                        Expression.eq(Expression.get("rank"), Expression.literal(1)),
                        Expression.literal(2.4f),
                        Expression.literal(1.6f),
                    ),
                ),
                PropertyFactory.lineDasharray(arrayOf(3f, 2f)),
                PropertyFactory.lineOpacity(
                    Expression.switchCase(
                        Expression.eq(Expression.get("rank"), Expression.literal(1)),
                        Expression.literal(0.95f),
                        Expression.literal(0.55f),
                    ),
                ),
            ),
        )

        // 3. Unified sites & clusters source
        style.addSource(GeoJsonSource(SRC_SITES, sitesJson, GeoJsonOptions().withSynchronousUpdate(true)))
        style.addLayer(
            CircleLayer(LYR_POINTS, SRC_SITES)
                .withFilter(Expression.all(Expression.has("id"), Expression.not(Expression.has("img"))))
                .withProperties(
                    PropertyFactory.circleColor(Expression.get("c")),
                    PropertyFactory.circleRadius(Expression.get("r")),
                    PropertyFactory.circleOpacity(0.95f),
                    PropertyFactory.circleStrokeWidth(1.6f),
                    PropertyFactory.circleStrokeColor(Expression.get("sc")),
                ),
        )
        style.addLayer(
            SymbolLayer(LYR_POINT_PINS, SRC_SITES)
                .withFilter(Expression.has("img"))
                .withProperties(
                    PropertyFactory.iconImage(Expression.get("img")),
                    PropertyFactory.iconSize(Expression.get("is")),
                    PropertyFactory.iconAllowOverlap(true),
                    PropertyFactory.iconIgnorePlacement(true),
                ),
        )
        style.addLayer(
            CircleLayer(LYR_CLUSTERS, SRC_SITES)
                .withFilter(Expression.has("t"))
                .withProperties(
                    PropertyFactory.circleColor(Expression.get("c")),
                    PropertyFactory.circleRadius(Expression.get("r")),
                    PropertyFactory.circleOpacity(0.90f),
                    PropertyFactory.circleStrokeWidth(1.8f),
                    PropertyFactory.circleStrokeColor(strokeHex),
                ),
        )
        style.addLayer(
            SymbolLayer(LYR_CLUSTER_COUNT, SRC_SITES)
                .withFilter(Expression.has("t"))
                .withProperties(
                    PropertyFactory.textField(Expression.get("t")),
                    PropertyFactory.textSize(11f),
                    PropertyFactory.textColor("#FFFFFF"),
                    PropertyFactory.textIgnorePlacement(true),
                    PropertyFactory.textAllowOverlap(true),
                ),
        )

        // 4. Selected site highlight
        style.addSource(GeoJsonSource(SRC_SELECTED, selectedJson))
        style.addLayer(
            SymbolLayer(LYR_SELECTED, SRC_SELECTED).withProperties(
                PropertyFactory.iconImage(Expression.get("img")),
                PropertyFactory.iconSize(0.76f),
                PropertyFactory.iconAllowOverlap(true),
                PropertyFactory.iconIgnorePlacement(true),
            ),
        )

        // 5. Router antenna marker
        style.addSource(GeoJsonSource(SRC_ANTENNA, antennaJson))
        style.addLayer(
            CircleLayer(LYR_ANTENNA, SRC_ANTENNA).withProperties(
                PropertyFactory.circleColor("#16A34A"),
                PropertyFactory.circleRadius(8.0f),
                PropertyFactory.circleStrokeWidth(2.5f),
                PropertyFactory.circleStrokeColor("#FFFFFF"),
            ),
        )
    }

    fun setClusters(style: Style?, clusters: List<AnatelCluster>, zoom: Double) {
        currentZoom = zoom
        val defaultStroke = if (darkMode) "#0F172A" else "#FFFFFF"
        val dotR = dotRadiusForZoom(zoom)
        val useIcon = dotR >= ICON_MIN_RADIUS
        val iconScale = pinScaleForRadius(dotR)
        val sb = StringBuilder(clusters.size * 140 + 64)
        sb.append("""{"type":"FeatureCollection","features":[""")
        clusters.forEachIndexed { idx, c ->
            if (idx > 0) sb.append(',')
            if (c.count == 1 && c.singleStationId != null && c.singleEntity != null) {
                val col = entityColorHex(c.singleEntity)
                val sc = if (c.singleIsSei) SEI_ACCENT_HEX else defaultStroke
                sb.append("""{"type":"Feature","geometry":{"type":"Point","coordinates":[${c.lon},${c.lat}]},"properties":{"id":${c.singleStationId},"c":"$col","sc":"$sc","r":$dotR""")
                if (useIcon) {
                    sb.append(""","img":"${pinImageId(col, c.singleIsSei)}","is":$iconScale""")
                }
                sb.append("}}")
            } else {
                sb.append("""{"type":"Feature","geometry":{"type":"Point","coordinates":[${c.lon},${c.lat}]},"properties":{"c":"${clusterColor(c.count)}","r":${clusterRadius(c.count)},"t":"${abbreviateCount(c.count)}"}}""")
            }
        }
        sb.append("]}")
        sitesJson = sb.toString()
        (style?.getSource(SRC_SITES) as? GeoJsonSource)?.setGeoJson(sitesJson)
    }

    fun setSites(style: Style?, sites: List<AnatelSite>, zoom: Double) {
        currentZoom = zoom
        val defaultStroke = if (darkMode) "#0F172A" else "#FFFFFF"
        val dotR = dotRadiusForZoom(zoom)
        val useIcon = dotR >= ICON_MIN_RADIUS
        val iconScale = pinScaleForRadius(dotR)
        val sb = StringBuilder(sites.size * 140 + 64)
        sb.append("""{"type":"FeatureCollection","features":[""")
        sites.forEachIndexed { idx, s ->
            if (idx > 0) sb.append(',')
            val col = entityColorHex(s.entity)
            val sc = if (s.isSei) SEI_ACCENT_HEX else defaultStroke
            sb.append("""{"type":"Feature","geometry":{"type":"Point","coordinates":[${s.lon},${s.lat}]},"properties":{"id":${s.stationId},"c":"$col","sc":"$sc","r":$dotR""")
            if (useIcon) {
                sb.append(""","img":"${pinImageId(col, s.isSei)}","is":$iconScale""")
            }
            sb.append("}}")
        }
        sb.append("]}")
        sitesJson = sb.toString()
        (style?.getSource(SRC_SITES) as? GeoJsonSource)?.setGeoJson(sitesJson)
    }

    fun setAntenna(style: Style?, lat: Double?, lon: Double?) {
        antennaJson = if (lat != null && lon != null) {
            """{"type":"FeatureCollection","features":[{"type":"Feature","geometry":{"type":"Point","coordinates":[$lon,$lat]},"properties":{}}]}"""
        } else {
            EMPTY
        }
        (style?.getSource(SRC_ANTENNA) as? GeoJsonSource)?.setGeoJson(antennaJson)
    }

    fun setTaRing(style: Style?, lat: Double?, lon: Double?, radiusM: Double?) {
        taRingJson = if (lat != null && lon != null && radiusM != null && radiusM > 0.0 && radiusM <= 120_000.0) {
            buildCirclePolygonGeoJson(lat, lon, radiusM)
        } else {
            EMPTY
        }
        (style?.getSource(SRC_TA_RING) as? GeoJsonSource)?.setGeoJson(taRingJson)
    }

    private fun buildCirclePolygonGeoJson(lat: Double, lon: Double, radiusM: Double, steps: Int = 64): String {
        val cosLat = cos(Math.toRadians(lat)).coerceAtLeast(0.1)
        val dLat = radiusM / 111_195.0
        val dLon = radiusM / (111_195.0 * cosLat)
        val sb = StringBuilder(steps * 28 + 96)
        sb.append("""{"type":"FeatureCollection","features":[{"type":"Feature","geometry":{"type":"Polygon","coordinates":[[""")
        for (i in 0..steps) {
            if (i > 0) sb.append(',')
            val ang = (2.0 * Math.PI * i) / steps
            val pLon = lon + cos(ang) * dLon
            val pLat = lat + sin(ang) * dLat
            sb.append('[').append(pLon).append(',').append(pLat).append(']')
        }
        sb.append("""]]},"properties":{}}]}""")
        return sb.toString()
    }

    fun setEstimatedLinks(style: Style?, fromLat: Double?, fromLon: Double?, towers: List<EstimatedTower>) {
        if (fromLat == null || fromLon == null || towers.isEmpty()) {
            estLinkJson = EMPTY
            (style?.getSource(SRC_EST_LINK) as? GeoJsonSource)?.setGeoJson(estLinkJson)
            return
        }
        val top = towers.first()
        val maxLinks = when (top.confidence) {
            "high" -> 1
            "medium" -> 2
            else -> 3
        }
        val features = ArrayList<String>(maxLinks)
        for (i in minOf(maxLinks, towers.size) - 1 downTo 0) {
            val tw = towers[i]
            if (i > 0 && tw.probabilityPct < 15) continue
            features.add(
                """{"type":"Feature","geometry":{"type":"LineString","coordinates":[[$fromLon,$fromLat],[${tw.lon},${tw.lat}]]},"properties":{"rank":${i + 1}}}""",
            )
        }
        estLinkJson = if (features.isNotEmpty()) {
            """{"type":"FeatureCollection","features":[${features.joinToString(",")}]}"""
        } else {
            EMPTY
        }
        (style?.getSource(SRC_EST_LINK) as? GeoJsonSource)?.setGeoJson(estLinkJson)
    }

    fun setFocus(style: Style?, site: AnatelSite?, techCode: String?, zoom: Double = currentZoom) {
        currentZoom = zoom
        selectedJson = if (site == null) {
            EMPTY
        } else {
            val img = pinImageId(entityColorHex(site.entity), site.isSei)
            """{"type":"FeatureCollection","features":[{"type":"Feature","geometry":{"type":"Point","coordinates":[${site.lon},${site.lat}]},"properties":{"img":"$img"}}]}"""
        }
        sectorsJson = buildFocusedSectorsGeoJson(site, techCode, zoom)
        (style?.getSource(SRC_SELECTED) as? GeoJsonSource)?.setGeoJson(selectedJson)
        (style?.getSource(SRC_SECTORS) as? GeoJsonSource)?.setGeoJson(sectorsJson)
    }

    fun handleTap(map: MapLibreMap, box: RectF): AnatelTapHit? {
        val style = map.style ?: return null
        val pinLayers = listOf(LYR_POINT_PINS, LYR_POINTS).filter { style.getLayer(it) != null }.toTypedArray()
        if (pinLayers.isNotEmpty()) {
            val hits = map.queryRenderedFeatures(box, *pinLayers)
            if (hits.isNotEmpty()) {
                val cx = box.centerX()
                val cy = box.centerY()
                data class Hit(val id: Long, val lat: Double, val lon: Double, val d2: Float)
                val seen = HashSet<Long>()
                val parsed = ArrayList<Hit>()
                for (f in hits) {
                    val id = f.getNumberProperty("id")?.toLong() ?: continue
                    if (!seen.add(id)) continue
                    val geom = f.geometry() as? Point ?: continue
                    val pt = map.projection.toScreenLocation(LatLng(geom.latitude(), geom.longitude()))
                    val dx = pt.x - cx
                    val dy = pt.y - cy
                    parsed.add(Hit(id, geom.latitude(), geom.longitude(), dx * dx + dy * dy))
                }
                if (parsed.isNotEmpty()) {
                    parsed.sortBy { it.d2 }
                    val best = parsed.first()
                    return AnatelTapHit.Site(best.id, best.lat, best.lon, parsed.map { it.id })
                }
            }
        }
        if (style.getLayer(LYR_CLUSTERS) != null) {
            val cluster = map.queryRenderedFeatures(box, LYR_CLUSTERS).firstOrNull()
            val geom = cluster?.geometry() as? Point
            if (geom != null) {
                return AnatelTapHit.Cluster(
                    geom.latitude(),
                    geom.longitude(),
                    (map.cameraPosition.zoom + 2.4).coerceAtMost(14.5),
                )
            }
        }
        return null
    }

    private fun renderCompositePinBitmap(
        context: Context,
        fillHex: String,
        strokeColor: Int,
        sizePx: Int,
        isSei: Boolean,
    ): Bitmap? {
        val drawable = ContextCompat.getDrawable(context, R.drawable.ic_anatel_tower_glyph) ?: return null
        val bmp = Bitmap.createBitmap(sizePx, sizePx, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bmp)
        val cx = sizePx / 2f
        val cy = sizePx / 2f
        val strokeW = sizePx * (if (isSei) 0.10f else 0.08f)
        val r = (sizePx / 2f) - strokeW / 2f - 1f

        val fillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.FILL
            color = Color.parseColor(fillHex)
        }
        canvas.drawCircle(cx, cy, r, fillPaint)

        if (isSei) {
            canvas.drawCircle(cx, cy, r, Paint(Paint.ANTI_ALIAS_FLAG).apply {
                style = Paint.Style.STROKE
                strokeWidth = strokeW
                color = strokeColor
            })
            val dashLen = (2.0 * Math.PI * r / 16.0).toFloat()
            canvas.drawCircle(cx, cy, r, Paint(Paint.ANTI_ALIAS_FLAG).apply {
                style = Paint.Style.STROKE
                strokeWidth = strokeW * 0.92f
                color = Color.parseColor(SEI_ACCENT_HEX)
                pathEffect = DashPathEffect(floatArrayOf(dashLen, dashLen * 0.65f), 0f)
            })
        } else {
            canvas.drawCircle(cx, cy, r, Paint(Paint.ANTI_ALIAS_FLAG).apply {
                style = Paint.Style.STROKE
                strokeWidth = strokeW
                color = strokeColor
            })
        }

        val pad = (sizePx * 0.19f).toInt()
        drawable.setBounds(pad, pad, sizePx - pad, sizePx - pad)
        drawable.draw(canvas)

        if (isSei) {
            val badgeR = sizePx * 0.15f
            val bx = sizePx - badgeR - sizePx * 0.03f
            val by = badgeR + sizePx * 0.03f
            canvas.drawCircle(bx, by, badgeR, Paint(Paint.ANTI_ALIAS_FLAG).apply { color = strokeColor })
            canvas.drawCircle(bx, by, badgeR * 0.72f, Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor(SEI_ACCENT_HEX) })
        }
        return bmp
    }

    private fun buildFocusedSectorsGeoJson(site: AnatelSite?, techCode: String?, zoom: Double): String {
        if (site == null || techCode == null) return EMPTY
        val sectors = site.techs.firstOrNull { it.tech == techCode }?.sectors.orEmpty()
        if (sectors.isEmpty()) return EMPTY
        val color = entityColorHex(site.entity)
        val cosLat = cos(Math.toRadians(site.lat)).coerceAtLeast(0.2)
        val metersPerDp = 78_271.52 * cosLat / 2.0.pow(zoom.coerceIn(2.0, 20.0))
        val minScreenM = 38.0 * metersPerDp
        val maxScreenM = 95.0 * metersPerDp

        val sb = StringBuilder(sectors.size * 300 + 64)
        sb.append("""{"type":"FeatureCollection","features":[""")
        sectors.forEachIndexed { idx, sec ->
            if (idx > 0) sb.append(',')
            val half = ((sec.beamwidthDeg ?: 60.0) / 2.0).coerceIn(10.0, 65.0)
            val baseM = sectorRadiusM(sec.bands)
            val rM = baseM.coerceIn(minScreenM, maxScreenM).coerceAtMost(1_500.0)
            sb.append("""{"type":"Feature","geometry":{"type":"Polygon","coordinates":[[""")
            sb.append('[').append(site.lon).append(',').append(site.lat).append("],")
            val steps = maxOf(4, (half * 2.0 / 5.0).toInt())
            for (s in 0..steps) {
                val ang = Math.toRadians(sec.azimuthDeg.toDouble() - half + half * 2.0 * s / steps)
                val east = sin(ang) * rM
                val north = cos(ang) * rM
                sb.append('[').append(site.lon + east / (111_195.0 * cosLat)).append(',')
                sb.append(site.lat + north / 111_195.0).append("],")
            }
            sb.append('[').append(site.lon).append(',').append(site.lat).append(']')
            sb.append("""]]},"properties":{"c":"$color"}}""")
        }
        sb.append("]}")
        return sb.toString()
    }

    private fun sectorRadiusM(bands: List<String>): Double {
        val lowest = bands.mapNotNull { bandApproxMhz(it) }.minOrNull() ?: 1800
        return when {
            lowest < 800 -> 145.0
            lowest < 1000 -> 125.0
            lowest < 2000 -> 110.0
            lowest < 2300 -> 95.0
            lowest < 3000 -> 80.0
            lowest < 7000 -> 60.0
            else -> 42.0
        }
    }

    private fun bandApproxMhz(raw: String): Int? = when (raw.trim().removePrefix("n").removePrefix("N").removePrefix("B").removePrefix("b").uppercase(Locale.US)) {
        "31" -> 450
        "28" -> 700
        "5", "BC0" -> 850
        "8" -> 900
        "3" -> 1800
        "1", "BC1" -> 2100
        "40" -> 2300
        "7", "7P", "38" -> 2600
        "78" -> 3500
        "258" -> 26000
        else -> null
    }

    private fun dotRadiusForZoom(zoom: Double): Float = when {
        zoom < 10.5 -> 4.5f
        zoom < 12.0 -> 5.5f
        zoom < 13.5 -> 6.5f
        zoom < 15.0 -> 8.0f
        else -> 8.5f
    }

    private fun pinScaleForRadius(radiusDp: Float): Float = (radiusDp / 14.5f).coerceIn(0.45f, 0.62f)

    private fun pinImageId(hex: String, isSei: Boolean): String {
        val clean = hex.removePrefix("#").lowercase(Locale.ROOT)
        return if (isSei) "anatel-pin-sei-$clean" else "anatel-pin-$clean"
    }

    private fun clusterColor(count: Int): String = when {
        count >= 500 -> "#DB2777"
        count >= 100 -> "#7C3AED"
        count >= 25 -> "#2563EB"
        else -> "#0284C7"
    }

    private fun clusterRadius(count: Int): Float = when {
        count >= 2000 -> 26f
        count >= 500 -> 22f
        count >= 100 -> 18f
        count >= 25 -> 15f
        else -> 12f
    }

    private fun abbreviateCount(n: Int): String = when {
        n >= 10_000 -> "${n / 1000}K"
        n >= 1000 -> String.format(Locale.ROOT, "%.1fK", n / 1000.0)
        else -> n.toString()
    }

    companion object {
        const val SEI_ACCENT_HEX = "#F59E0B"
        const val TA_RING_HEX = "#0EA5E9"
        private const val EMPTY = """{"type":"FeatureCollection","features":[]}"""
        private const val PIN_BMP_PX = 96
        private const val ICON_MIN_RADIUS = 6.2f

        private const val SRC_SITES = "anatel-sites"
        private const val SRC_SECTORS = "anatel-sectors"
        private const val SRC_TA_RING = "anatel-ta-ring"
        private const val SRC_EST_LINK = "anatel-est-link"
        private const val SRC_SELECTED = "anatel-selected"
        private const val SRC_ANTENNA = "anatel-antenna"

        private const val LYR_SECTORS_FILL = "anatel-sectors-fill"
        private const val LYR_SECTORS_LINE = "anatel-sectors-line"
        private const val LYR_TA_FILL = "anatel-ta-fill"
        private const val LYR_TA_LINE = "anatel-ta-line"
        private const val LYR_EST_LINK_CASING = "anatel-est-link-casing"
        private const val LYR_EST_LINK = "anatel-est-link"
        private const val LYR_POINTS = "anatel-points"
        private const val LYR_POINT_PINS = "anatel-point-pins"
        private const val LYR_CLUSTERS = "anatel-clusters"
        private const val LYR_CLUSTER_COUNT = "anatel-cluster-count"
        private const val LYR_SELECTED = "anatel-selected-pin"
        private const val LYR_ANTENNA = "anatel-antenna-dot"

        private val ALL_PIN_COLORS = listOf(
            "#7B2CBF", "#E11D48", "#0066CC", "#16A34A", "#EA580C",
            "#0891B2", "#D97706", "#C026D3", "#4F46E5", "#CA8A04",
            "#0F766E", "#0D9488",
        )

        fun buildStyle(mode: AnatelMapStyle, dark: Boolean): Style.Builder = when (mode) {
            AnatelMapStyle.VECTOR -> Style.Builder().fromUri(
                if (dark) "https://tiles.openfreemap.org/styles/dark"
                else "https://tiles.openfreemap.org/styles/bright",
            )
            AnatelMapStyle.SATELLITE -> {
                val imagery = TileSet("2.2.0", "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}").apply {
                    setMinZoom(0f)
                    setMaxZoom(18f)
                }
                val labels = TileSet("2.2.0", "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}").apply {
                    setMinZoom(0f)
                    setMaxZoom(19f)
                }
                Style.Builder()
                    .withSource(RasterSource("esri-img", imagery, 256))
                    .withSource(RasterSource("esri-lbl", labels, 256))
                    .withLayer(org.maplibre.android.style.layers.RasterLayer("esri-img-lyr", "esri-img"))
                    .withLayer(org.maplibre.android.style.layers.RasterLayer("esri-lbl-lyr", "esri-lbl"))
            }
            AnatelMapStyle.OSM -> {
                val osm = TileSet("2.2.0", "https://tile.openstreetmap.org/{z}/{x}/{y}.png").apply {
                    setMinZoom(0f)
                    setMaxZoom(19f)
                }
                val lyr = org.maplibre.android.style.layers.RasterLayer("osm-lyr", "osm-src")
                if (dark) {
                    lyr.withProperties(
                        PropertyFactory.rasterBrightnessMin(0.8f),
                        PropertyFactory.rasterBrightnessMax(0.05f),
                        PropertyFactory.rasterHueRotate(180f),
                        PropertyFactory.rasterSaturation(-0.6f),
                        PropertyFactory.rasterContrast(0.15f),
                    )
                }
                Style.Builder()
                    .withSource(RasterSource("osm-src", osm, 256))
                    .withLayer(lyr)
            }
        }

        fun formatBw(bwMhz: Double): String = when {
            bwMhz < 1.0 -> "${(bwMhz * 1000.0).roundToInt()} kHz"
            abs(bwMhz - bwMhz.roundToInt()) < 0.02 -> "${bwMhz.roundToInt()} MHz"
            else -> String.format(Locale.US, "%.1f MHz", bwMhz)
        }

        fun formatBandTag(band: String, techCode: String): String {
            val clean = if (band == "7P") "7" else band
            return when {
                clean.startsWith("BC", ignoreCase = true) || clean.startsWith("CDMA", ignoreCase = true) -> clean
                clean.firstOrNull()?.let { it == 'n' || it == 'N' || it == 'B' || it == 'b' || it == 'W' } == true && clean.drop(1).all { it.isDigit() } -> clean
                techCode == "NR" -> "n$clean"
                else -> "B$clean"
            }
        }

        fun entityColorHex(entity: String): String {
            val u = entity.uppercase(Locale.US)
            return when {
                "VIVO" in u || "TELEFONICA" in u -> "#7B2CBF"
                "CLARO" in u || "NEXTEL" in u -> "#E11D48"
                Regex("\\bTIM\\b").containsMatchIn(u) -> "#0066CC"
                "ALGAR" in u || "CTBC" in u -> "#16A34A"
                "BRISANET" in u -> "#EA580C"
                "UNIFIQUE" in u -> "#0891B2"
                "SERCOMTEL" in u -> "#D97706"
                "IEZ" in u -> "#C026D3"
                "LIGGA" in u || "COPEL" in u -> "#4F46E5"
                Regex("\\b(?:OI|TNL)\\b").containsMatchIn(u) -> "#CA8A04"
                "GLOBO" in u -> "#0F766E"
                else -> "#0D9488"
            }
        }
    }
}
