package org.surakshasetu.app.map

import android.content.Context
import android.util.Log
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import org.json.JSONArray
import org.json.JSONObject
import org.maplibre.android.geometry.LatLngBounds
import org.maplibre.android.offline.OfflineManager
import org.maplibre.android.offline.OfflineRegion
import org.maplibre.android.offline.OfflineRegionError
import org.maplibre.android.offline.OfflineRegionStatus
import org.maplibre.android.offline.OfflineTilePyramidRegionDefinition
import org.surakshasetu.app.data.Repo
import org.surakshasetu.app.data.SyncState

/**
 * Offline map: when the state first shows an emergency, download the map tiles around the person,
 * their shelter and their route (zoom 10-15, a few hundred tiles, ~5-15 MB). Later, with no network,
 * MapLibre reads them from its database automatically. A route that leaves the area triggers one
 * more download. Call on the main thread (MapLibre's rule).
 */
object OfflineMaps {
    data class Status(val percent: Int = 0, val done: Boolean = false, val error: String? = null, val active: Boolean = false)

    private val _status = MutableStateFlow(Status())
    val status: StateFlow<Status> = _status.asStateFlow()

    private const val PAD_DEG = 0.03          // ~3 km around everything
    private const val MIN_ZOOM = 10.0
    private const val MAX_ZOOM = 15.0         // OpenFreeMap vector tiles stop at 14; 15 costs nothing extra

    /** [west, south, east, north] covering the last fix, the shelter and the route, padded. */
    fun neededBounds(repo: Repo, s: SyncState): DoubleArray? {
        val pts = ArrayList<DoubleArray>()       // [lon, lat]
        repo.lastFix()?.let { pts += doubleArrayOf(it.lon, it.lat) }
        s.shelter?.let { pts += doubleArrayOf(it.lon, it.lat) }
        s.route?.points?.let { pts += it }
        if (pts.isEmpty()) return null
        return doubleArrayOf(pts.minOf { it[0] } - PAD_DEG, pts.minOf { it[1] } - PAD_DEG,
            pts.maxOf { it[0] } + PAD_DEG, pts.maxOf { it[1] } + PAD_DEG)
    }

    fun ensure(ctx: Context, repo: Repo, s: SyncState) {
        val em = s.emergency ?: return
        val need = neededBounds(repo, s) ?: return
        val style = MapStyles.DARK          // the emergency screen uses the dark style
        val om = OfflineManager.getInstance(ctx)
        om.listOfflineRegions(object : OfflineManager.ListOfflineRegionsCallback {
            override fun onList(offlineRegions: Array<OfflineRegion>?) {
                val regions = offlineRegions ?: emptyArray()
                val covering = regions.firstOrNull { r ->
                    val m = runCatching { JSONObject(String(r.metadata)) }.getOrNull() ?: return@firstOrNull false
                    val b = m.optJSONArray("b") ?: return@firstOrNull false
                    m.optString("style") == style && b.getDouble(0) <= need[0] && b.getDouble(1) <= need[1] &&
                        b.getDouble(2) >= need[2] && b.getDouble(3) >= need[3]
                }
                if (covering != null) {
                    watch(covering)                     // resumes it if it stopped half way
                    repo.prefs.offlineRegionFor = em.id
                    return
                }
                create(om, style, need, em.id, repo)
            }

            override fun onError(error: String) { Log.w(TAG, "list regions: $error") }
        })
    }

    private fun create(om: OfflineManager, style: String, b: DoubleArray, emergencyId: Long, repo: Repo) {
        val bounds = LatLngBounds.from(b[3], b[2], b[1], b[0])          // north, east, south, west
        val def = OfflineTilePyramidRegionDefinition(style, bounds, MIN_ZOOM, MAX_ZOOM, 2f)
        val meta = JSONObject().put("em", emergencyId).put("style", style)
            .put("b", JSONArray().put(b[0]).put(b[1]).put(b[2]).put(b[3])).toString().toByteArray()
        om.createOfflineRegion(def, meta, object : OfflineManager.CreateOfflineRegionCallback {
            override fun onCreate(offlineRegion: OfflineRegion) {
                repo.prefs.offlineRegionFor = emergencyId
                watch(offlineRegion)
            }

            override fun onError(error: String) {
                _status.value = Status(error = error)
                Log.w(TAG, "create region: $error")
            }
        })
    }

    private fun watch(region: OfflineRegion) {
        region.setObserver(object : OfflineRegion.OfflineRegionObserver {
            override fun onStatusChanged(status: OfflineRegionStatus) {
                val pct = if (status.requiredResourceCount > 0)
                    (100 * status.completedResourceCount / status.requiredResourceCount).toInt() else 0
                _status.value = Status(pct, status.isComplete, active = !status.isComplete)
                if (status.isComplete) region.setDownloadState(OfflineRegion.STATE_INACTIVE)
            }

            override fun onError(error: OfflineRegionError) {
                // Usually "no network": MapLibre retries by itself when it returns.
                _status.value = _status.value.copy(error = error.message)
            }

            override fun mapboxTileCountLimitExceeded(limit: Long) {
                _status.value = _status.value.copy(error = "tile limit $limit reached")
            }
        })
        region.setDownloadState(OfflineRegion.STATE_ACTIVE)
    }

    private const val TAG = "SurakshaOffline"
}
