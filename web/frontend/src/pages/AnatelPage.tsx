import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Autocomplete,
  Box,
  Button,
  Card,
  CardContent,
  CardHeader,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  FormControl,
  FormControlLabel,
  Grid2 as Grid,
  InputLabel,
  LinearProgress,
  MenuItem,
  Select,
  Stack,
  Switch,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Typography,
  useTheme,
} from '@mui/material';
import SyncRoundedIcon from '@mui/icons-material/SyncRounded';
import DeleteOutlineRoundedIcon from '@mui/icons-material/DeleteOutlineRounded';
import MyLocationRoundedIcon from '@mui/icons-material/MyLocationRounded';
import CellTowerRoundedIcon from '@mui/icons-material/CellTowerRounded';
import LayersRoundedIcon from '@mui/icons-material/LayersRounded';
import LocationCityRoundedIcon from '@mui/icons-material/LocationCityRounded';
import RadarRoundedIcon from '@mui/icons-material/RadarRounded';
import * as maplibregl from 'maplibre-gl';
import maplibreWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url';
import { useTranslation } from 'react-i18next';
import { apiFetch, getUiPin } from '../api/client';
import { CatalogAutocomplete } from '../components/CatalogAutocomplete';
import { HelpLabel, HelpTip } from '../components/HelpTip';
import {
  AnatelSuggestion,
  clearLocalAnatelDb,
  ClientPinCache,
  estimateLocalServingTowers,
  getLocalSitesByIds,
  loadLocalAnatelState,
  LocalAnatelMeta,
  ServingRfObservation,
  syncAnatelLocally,
  SyncProgress,
} from '../components/anatel/anatelClientStore';
import { AnatelSiteCard, defaultTechForSite } from '../components/anatel/AnatelSiteCard';
import {
  abbreviateCount,
  ALL_PIN_COLORS,
  AnatelSiteRecord,
  buildCircleGeoJson,
  buildFocusedSectorsGeoJson,
  clusterColor,
  clusterRadius,
  dotRadiusForZoom,
  entityColorHex,
  MapStyleMode,
  pinImageId,
  renderCompositePinImageData,
  resolveMapStyle,
  SEI_ACCENT_HEX,
  siteDisplayId,
} from '../components/anatel/anatelMapUtils';
import { useApp } from '../context/AppContext';
import { AC_BANDS_FLT } from '../data/catalogs';
import type { EstimatedTower } from '../types/api';

// Ensure MapLibre GL v6 loads its module worker from the Vite-emitted asset URL.
maplibregl.setWorkerUrl(maplibreWorkerUrl);

const EMPTY_FC: GeoJSON.FeatureCollection = { type: 'FeatureCollection', features: [] };
const SRC_SITES = 'anatel-sites';
const SRC_SECTORS = 'anatel-sectors';
const SRC_TA_RING = 'anatel-ta-ring';
const SRC_EST_LINK = 'anatel-est-link';
const SRC_USER_LOC = 'anatel-user-loc';
const SRC_USER_HALO = 'anatel-user-halo';
const SRC_SELECTED = 'anatel-selected';
const CLUSTER_BELOW_ZOOM = 12.0;
const ICON_MIN_RADIUS = 6.2;
const ANIM_DURATION_MS = 230;
const MAX_ANIM_NODES = 450;
const LS_AUTO_DIAG_TA = 'nx_anatel_auto_diag_ta';
const LS_AUTO_ESTIMATE = 'nx_anatel_auto_estimate';
const LS_HTTPS_PROMPT_SEEN = 'nx_anatel_https_prompt_seen';

interface LiveDiagTa {
  timing_advance?: number | null;
  ta_distance_m?: number | null;
  ta_source?: string | null;
  ta_tech?: string | null;
  ta_scs_khz?: number | null;
  path_loss_db?: number | null;
  beam_ports?: number | null;
  beam_massive_mimo?: boolean;
}

function buildServingRfObservation(
  telemetry: any,
  liveDiagTa: LiveDiagTa | null,
  taDistanceM: number | null,
): ServingRfObservation {
  const srv = telemetry?.serving;
  const ca = telemetry?.ca;
  const op = String(srv?.operator || '');
  const tech = String(srv?.rat_name || telemetry?.rat_active_name || telemetry?.tech_badge || '');
  const badgeUp = String(telemetry?.tech_badge || '').toUpperCase();
  const isEndc = Boolean(ca?.is_endc) || badgeUp.includes('NSA');
  const isNrTech = tech.toUpperCase().includes('5G') || tech.toUpperCase().includes('NR') || badgeUp.includes('5G');
  const nrMode: 'SA' | 'NSA' | '' = isNrTech ? (isEndc ? 'NSA' : 'SA') : '';

  const primaryBand = String(srv?.band || ca?.rf_band || '');
  const primaryFreqMhz =
    srv?.freq_mhz != null && Number.isFinite(Number(srv.freq_mhz)) ? Number(srv.freq_mhz) : null;
  const primaryBwMhz =
    srv?.dl_bw_mhz != null && Number.isFinite(Number(srv.dl_bw_mhz))
      ? Number(srv.dl_bw_mhz)
      : ca?.rf_bw_mhz != null && Number.isFinite(Number(ca.rf_bw_mhz))
      ? Number(ca.rf_bw_mhz)
      : null;

  const carriers: NonNullable<ServingRfObservation['carriers']> = [];
  if (Array.isArray(ca?.carriers)) {
    for (const c of ca.carriers) {
      if (!c?.band) continue;
      carriers.push({
        tech: String(c.tech || c.rat_name || tech),
        band: String(c.band),
        freqMhz: c.freq_mhz != null && Number.isFinite(Number(c.freq_mhz)) ? Number(c.freq_mhz) : null,
        bwMhz: c.dl_bw_mhz != null && Number.isFinite(Number(c.dl_bw_mhz)) ? Number(c.dl_bw_mhz) : null,
      });
    }
  }
  if (ca?.anchor_band) {
    carriers.push({
      tech: 'LTE',
      band: String(ca.anchor_band),
      bwMhz: ca.anchor_bw_mhz != null && Number.isFinite(Number(ca.anchor_bw_mhz)) ? Number(ca.anchor_bw_mhz) : null,
    });
  }

  const rawPl =
    liveDiagTa?.path_loss_db ??
    srv?.path_loss_db ??
    ca?.path_loss_db ??
    telemetry?.extra_rf?.path_loss_db ??
    null;
  const pathLossDb = rawPl != null && Number.isFinite(Number(rawPl)) ? Number(rawPl) : null;

  const rsrpDbm = srv?.rsrp != null && Number.isFinite(Number(srv.rsrp)) ? Number(srv.rsrp) : null;
  const servingRi = srv?.ri != null && Number.isFinite(Number(srv.ri)) ? Number(srv.ri) : null;

  let strongSameFreqNeighborDeltaDb: number | null = null;
  if (rsrpDbm != null && Array.isArray(telemetry?.cells)) {
    const srvArfcn = srv?.arfcn != null ? Number(srv.arfcn) : null;
    for (const cell of telemetry.cells) {
      if (cell?.is_serving) continue;
      if (cell?.rsrp == null || !Number.isFinite(Number(cell.rsrp))) continue;
      const sameArfcn = srvArfcn != null && cell.arfcn != null && Number(cell.arfcn) === srvArfcn;
      const sameFreq =
        primaryFreqMhz != null &&
        cell.freq_mhz != null &&
        Math.abs(Number(cell.freq_mhz) - primaryFreqMhz) <= 2.0;
      if (!sameArfcn && !sameFreq) continue;
      const delta = rsrpDbm - Number(cell.rsrp);
      if (delta >= -15 && delta <= 12) {
        if (strongSameFreqNeighborDeltaDb == null || delta < strongSameFreqNeighborDeltaDb) {
          strongSameFreqNeighborDeltaDb = delta;
        }
      }
    }
  }

  return {
    operator: op,
    tech,
    nrMode,
    primaryBand,
    primaryFreqMhz,
    primaryBwMhz,
    carriers,
    taDistanceM,
    taTech: String(liveDiagTa?.ta_tech || srv?.ta_tech || tech),
    taScsKhz:
      liveDiagTa?.ta_scs_khz != null
        ? Number(liveDiagTa.ta_scs_khz)
        : srv?.ta_scs_khz != null
        ? Number(srv.ta_scs_khz)
        : srv?.scs_khz != null
        ? Number(srv.scs_khz)
        : null,
    pathLossDb,
    rsrpDbm,
    beamPorts: liveDiagTa?.beam_ports ?? null,
    beamMassiveMimo: Boolean(liveDiagTa?.beam_massive_mimo),
    servingRi,
    strongSameFreqNeighborDeltaDb,
  };
}

function readBoolPref(key: string, fallback: boolean): boolean {
  try {
    const raw = window.localStorage.getItem(key);
    if (raw === null) return fallback;
    return raw === '1' || raw === 'true';
  } catch {
    return fallback;
  }
}

function writeBoolPref(key: string, value: boolean): void {
  try {
    window.localStorage.setItem(key, value ? '1' : '0');
  } catch {
    // ignore storage errors
  }
}

interface RenderNode {
  lat: number;
  lon: number;
  radius: number;
  color: string;
  stroke: string;
  opacity: number;
  id?: number;
  label?: string;
  img?: string;
  iconScale?: number;
}

function buildNodesFc(nodes: RenderNode[]): GeoJSON.FeatureCollection {
  return {
    type: 'FeatureCollection',
    features: nodes.map((n) => ({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [n.lon, n.lat] },
      properties: {
        c: n.color,
        sc: n.stroke,
        r: n.radius,
        o: n.opacity,
        ...(n.id != null ? { id: n.id } : {}),
        ...(n.label != null ? { t: n.label } : {}),
        ...(n.img != null ? { img: n.img, is: n.iconScale ?? 0.85 } : {}),
      },
    })),
  };
}

function nearestNode(target: RenderNode, prev: RenderNode[], maxD2: number): RenderNode {
  let best: RenderNode | null = null;
  let bestD2 = Infinity;
  for (let i = 0; i < prev.length; i++) {
    const p = prev[i];
    const dLat = p.lat - target.lat;
    const dLon = p.lon - target.lon;
    const d2 = dLat * dLat + dLon * dLon;
    if (d2 < bestD2) {
      bestD2 = d2;
      best = p;
    }
  }
  return best && bestD2 <= maxD2 ? best : target;
}

/** Extracts TA distance in meters if present in router telemetry (from MediaTek diag stream or AT). */
function extractTaDistanceM(telemetry: any): number | null {
  const srv = telemetry?.serving;
  const directDist = srv?.ta_distance_m ?? telemetry?.extra_rf?.ta_distance_m;
  if (directDist != null && Number.isFinite(Number(directDist)) && Number(directDist) >= 0) {
    return Number(directDist);
  }
  const rawTa = srv?.timing_advance ?? srv?.ta ?? telemetry?.extra_rf?.timing_advance;
  if (rawTa == null || !Number.isFinite(Number(rawTa))) return null;
  const ta = Number(rawTa);
  if (ta < 0) return null;
  const tech = String(srv?.ta_tech || srv?.rat_name || telemetry?.rat_active_name || '').toUpperCase();
  if (tech.includes('NR') || tech.includes('5G')) {
    if (ta > 4095) return null;
    const scs = Number(srv?.ta_scs_khz || srv?.scs_khz || 30);
    const step = scs <= 15 ? 78.12 : scs <= 30 ? 39.06 : 19.53;
    return ta * step;
  }
  if (tech.includes('LTE') || tech.includes('4G')) {
    return ta <= 2047 ? ta * 78.12 : null;
  }
  if (tech.includes('GSM') || tech.includes('2G')) {
    return ta <= 63 ? ta * 553.85 : null;
  }
  return null;
}

export const AnatelPage: React.FC = () => {
  const { t } = useTranslation();
  const theme = useTheme();
  const isDark = theme.palette.mode === 'dark';

  const {
    bootstrap,
    telemetry,
    antennaCoords,
    setAntennaCoords,
    anatelSearchOverride,
    setAnatelSearchOverride,
    notify,
  } = useApp();

  const [syncUf, setSyncUf] = useState('ALL');
  const [localMeta, setLocalMeta] = useState<LocalAnatelMeta | null>(null);
  const [syncState, setSyncState] = useState<SyncProgress>({ running: false, phase: '', progress: 0, error: '' });
  const [localTowers, setLocalTowers] = useState<EstimatedTower[]>([]);
  const [userLoc, setUserLoc] = useState<{ lat: number; lon: number; acc?: number } | null>(null);
  const [locating, setLocating] = useState(false);

  const [fltOp, setFltOp] = useState('');
  const [fltTech, setFltTech] = useState('');
  const [fltBand, setFltBand] = useState('');
  const [searchInput, setSearchInput] = useState('');
  const [fltMassive, setFltMassive] = useState(false);
  const [fltShowSei, setFltShowSei] = useState(true);
  const [fltSeiOnly, setFltSeiOnly] = useState(false);
  const [mapStyleMode, setMapStyleMode] = useState<MapStyleMode>('vector');

  const [inViewCount, setInViewCount] = useState(0);
  const [mapError, setMapError] = useState('');
  const [openedSites, setOpenedSites] = useState<AnatelSiteRecord[]>([]);
  const [siteCardOpen, setSiteCardOpen] = useState(false);
  const [selectedStationId, setSelectedStationId] = useState<number | null>(null);
  const [selectedTech, setSelectedTech] = useState<string | null>(null);
  const [cardCollapsed, setCardCollapsed] = useState(false);

  const [autoDiagTa, setAutoDiagTa] = useState<boolean>(() => readBoolPref(LS_AUTO_DIAG_TA, true));
  const [autoEstimate, setAutoEstimate] = useState<boolean>(() => readBoolPref(LS_AUTO_ESTIMATE, true));
  const [liveDiagTa, setLiveDiagTa] = useState<LiveDiagTa | null>(null);
  const [diagModeLabel, setDiagModeLabel] = useState<'off' | 'starting' | 'auto' | 'manual' | 'error'>('off');
  const [diagMacEvents, setDiagMacEvents] = useState(0);
  const [reattachDialogOpen, setReattachDialogOpen] = useState(false);
  const [forcingTa, setForcingTa] = useState(false);
  const [httpsDialogOpen, setHttpsDialogOpen] = useState(false);
  const justLongPressedRef = useRef(false);
  const setLocationFromCoordsRef = useRef<(lat: number, lon: number) => Promise<void>>(async () => {});
  const hasAutoZoomedRef = useRef(false);
  const userInteractedRef = useRef(false);

  const mapContainerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const styleReadyRef = useRef(false);
  const pinCacheRef = useRef<ClientPinCache | null>(null);
  const selectedSiteRef = useRef<AnatelSiteRecord | null>(null);
  const selectedTechRef = useRef<string | null>(null);
  const prevNodesRef = useRef<RenderNode[]>([]);
  const prevClusteredRef = useRef(false);
  const prevZoomBucketRef = useRef<number | null>(null);
  const animRafRef = useRef<number | null>(null);
  const activeRefCoordsRef = useRef<{ lat: number; lon: number; acc?: number } | null>(null);
  const taDistRef = useRef<number | null>(null);
  const towersRef = useRef<EstimatedTower[]>([]);
  const renderViewportRef = useRef<() => void>(() => {});
  const diagOwnedRef = useRef(false);
  const closeSiteCardRef = useRef<() => void>(() => {});
  const openStationsByIdsRef = useRef<(ids: number[]) => Promise<void>>(async () => {});

  const selectedSite = siteCardOpen
    ? openedSites.find((s) => s.station_id === selectedStationId) || openedSites[0] || null
    : null;
  const refCoords = useMemo(() => {
    if (userLoc) return userLoc;
    if (antennaCoords) return { lat: antennaCoords[0], lon: antennaCoords[1] };
    return null;
  }, [userLoc, antennaCoords]);
  const taInfo = useMemo(() => {
    if (liveDiagTa && (liveDiagTa.ta_distance_m != null || liveDiagTa.timing_advance != null)) {
      const dist = extractTaDistanceM({ serving: { ...telemetry?.serving, ...liveDiagTa } });
      return {
        dist,
        ta: liveDiagTa.timing_advance ?? null,
        source: liveDiagTa.ta_source ?? null,
      };
    }
    const dist = extractTaDistanceM(telemetry);
    return {
      dist,
      ta: telemetry?.serving?.timing_advance ?? telemetry?.extra_rf?.timing_advance ?? null,
      source: telemetry?.serving?.ta_source ?? telemetry?.extra_rf?.ta_source ?? null,
    };
  }, [liveDiagTa, telemetry]);
  const taDistanceM = taInfo.dist;

  selectedSiteRef.current = selectedSite;
  selectedTechRef.current = selectedTech;
  activeRefCoordsRef.current = refCoords;
  taDistRef.current = taDistanceM;
  towersRef.current = localTowers;

  // Instant autocomplete suggestions from local SoA PinCache
  const suggestions = useMemo<AnatelSuggestion[]>(() => {
    const cache = pinCacheRef.current;
    if (!cache || searchInput.trim().length < 2) return [];
    return cache.getSuggestions(
      searchInput,
      {
        operator: fltOp,
        tech: fltTech,
        band: fltBand.trim(),
        massiveMimo: fltMassive,
        showSei: fltShowSei,
        seiOnly: fltSeiOnly,
      },
      18,
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchInput, localMeta, fltOp, fltTech, fltBand, fltMassive, fltShowSei, fltSeiOnly]);

  const stopAnimation = useCallback(() => {
    if (animRafRef.current != null) {
      cancelAnimationFrame(animRafRef.current);
      animRafRef.current = null;
    }
  }, []);

  // Load locally saved IndexedDB pin cache on mount (zero router CPU!)
  useEffect(() => {
    let alive = true;
    loadLocalAnatelState().then(({ meta, pinCache }) => {
      if (!alive) return;
      if (meta && pinCache) {
        setLocalMeta(meta);
        pinCacheRef.current = pinCache;
        renderViewportRef.current();
      }
    });
    return () => {
      alive = false;
    };
  }, []);

  // Automatically estimate serving towers whenever local DB, location, or serving cell changes
  useEffect(() => {
    if (!autoEstimate) {
      setLocalTowers([]);
      return;
    }
    const cache = pinCacheRef.current;
    if (!cache || !refCoords) {
      setLocalTowers([]);
      return;
    }
    const obs = buildServingRfObservation(telemetry, liveDiagTa, taDistanceM);
    let alive = true;
    estimateLocalServingTowers(
      cache,
      refCoords.lat,
      refCoords.lon,
      obs.operator,
      obs.tech,
      obs.primaryBand,
      15,
      taDistanceM,
      Boolean(obs.beamMassiveMimo),
      obs,
    ).then((res) => {
      if (alive) setLocalTowers(res);
    });
    return () => {
      alive = false;
    };
  }, [
    autoEstimate,
    localMeta,
    refCoords,
    taDistanceM,
    liveDiagTa,
    telemetry?.serving?.operator,
    telemetry?.serving?.rat_name,
    telemetry?.rat_active_name,
    telemetry?.tech_badge,
    telemetry?.serving?.band,
    telemetry?.serving?.freq_mhz,
    telemetry?.serving?.dl_bw_mhz,
    telemetry?.serving?.rsrp,
    telemetry?.serving?.path_loss_db,
    telemetry?.ca?.combo,
    telemetry?.ca?.path_loss_db,
    telemetry?.ca?.is_endc,
  ]);

  // Automatically enable diag stream (if not already running remotely) and poll live TA while on Anatel page.
  // Leaving the page stops beamforming and kills diag stream ONLY if this page started it AND no remote clients are attached.
  useEffect(() => {
    if (!autoDiagTa) {
      setDiagModeLabel('off');
      setLiveDiagTa(null);
      return;
    }
    let alive = true;
    let pollTimer: number | null = null;
    const authHeaders = (): Record<string, string> => {
      const h: Record<string, string> = { 'Content-Type': 'application/json' };
      const pin = getUiPin();
      if (pin) h['X-UI-Pin'] = pin;
      return h;
    };

    const cleanupDiag = (keepalive = false) => {
      if (pollTimer != null) {
        window.clearInterval(pollTimer);
        pollTimer = null;
      }
      fetch('/api/radio/beamforming/stop', {
        method: 'POST',
        headers: authHeaders(),
        keepalive,
      }).catch(() => {});
      if (diagOwnedRef.current) {
        diagOwnedRef.current = false;
        fetch('/api/suites/diag-stream', {
          method: 'POST',
          headers: authHeaders(),
          body: JSON.stringify({ enabled: false, port: 10001, if_no_clients: true }),
          keepalive,
        }).catch(() => {});
      }
    };

    const pollBeamforming = async () => {
      if (!alive || document.visibilityState === 'hidden') return;
      try {
        const snap = await apiFetch<
          LiveDiagTa & {
            connected?: boolean;
            ta_records_seen?: Record<string, number>;
            panel?: { ports?: number | null } | null;
            csi_count_10s?: number;
            nr_available?: boolean;
            precoder?: unknown;
          }
        >('/api/radio/beamforming?active=true');
        if (!alive) return;
        const macCnt = Number(snap?.ta_records_seen?.['0x9584'] || 0);
        setDiagMacEvents(macCnt);
        const ports = Number(snap?.panel?.ports || 0);
        const hasCsi = Number(snap?.csi_count_10s || 0) > 0 || snap?.precoder != null;
        const beamMassive = Boolean(snap?.nr_available !== false && hasCsi && ports >= 16);
        if (snap && (snap.timing_advance != null || snap.ta_distance_m != null || snap.path_loss_db != null || beamMassive)) {
          setLiveDiagTa((prev) => ({
            timing_advance: snap.timing_advance ?? prev?.timing_advance ?? null,
            ta_distance_m: snap.ta_distance_m ?? prev?.ta_distance_m ?? null,
            ta_source: snap.ta_source ?? prev?.ta_source ?? null,
            ta_tech: snap.ta_tech ?? prev?.ta_tech ?? null,
            ta_scs_khz: snap.ta_scs_khz ?? prev?.ta_scs_khz ?? null,
            path_loss_db: snap.path_loss_db ?? prev?.path_loss_db ?? null,
            beam_ports: ports > 0 ? ports : (prev?.beam_ports ?? null),
            beam_massive_mimo: beamMassive || (snap.nr_available !== false && Boolean(prev?.beam_massive_mimo)),
          }));
        }
      } catch {
        // ignore transient polling errors
      }
    };

    const startDiag = async () => {
      setDiagModeLabel('starting');
      try {
        const st = await apiFetch<{ running?: boolean }>('/api/suites/diag-stream');
        if (!alive) return;
        if (st?.running) {
          diagOwnedRef.current = false;
          setDiagModeLabel('manual');
        } else {
          await apiFetch('/api/suites/diag-stream', {
            method: 'POST',
            body: JSON.stringify({ enabled: true, port: 10001 }),
          });
          if (!alive) {
            fetch('/api/suites/diag-stream', {
              method: 'POST',
              headers: authHeaders(),
              body: JSON.stringify({ enabled: false, port: 10001, if_no_clients: true }),
              keepalive: true,
            }).catch(() => {});
            return;
          }
          diagOwnedRef.current = true;
          setDiagModeLabel('auto');
        }
        await pollBeamforming();
        if (alive) {
          pollTimer = window.setInterval(pollBeamforming, 2500);
        }
      } catch {
        if (alive) setDiagModeLabel('error');
      }
    };

    const onPageHide = () => cleanupDiag(true);
    window.addEventListener('pagehide', onPageHide);
    startDiag();

    return () => {
      alive = false;
      window.removeEventListener('pagehide', onPageHide);
      cleanupDiag(false);
    };
  }, [autoDiagTa]);

  const registerLayers = useCallback((map: maplibregl.Map, dark: boolean) => {
    const strokeHex = dark ? '#0F172A' : '#FFFFFF';

    for (const hex of ALL_PIN_COLORS) {
      const id = pinImageId(hex, false);
      if (!map.hasImage(id)) {
        map.addImage(id, renderCompositePinImageData(hex, strokeHex, 64, false), { pixelRatio: 2 });
      }
      const seiId = pinImageId(hex, true);
      if (!map.hasImage(seiId)) {
        map.addImage(seiId, renderCompositePinImageData(hex, strokeHex, 64, true), { pixelRatio: 2 });
      }
    }

    // 1. Focused sector petals
    if (!map.getSource(SRC_SECTORS)) map.addSource(SRC_SECTORS, { type: 'geojson', data: EMPTY_FC });
    if (!map.getLayer('anatel-sectors-fill')) {
      map.addLayer({
        id: 'anatel-sectors-fill',
        type: 'fill',
        source: SRC_SECTORS,
        paint: { 'fill-color': ['get', 'c'], 'fill-opacity': 0.2 },
      });
    }
    if (!map.getLayer('anatel-sectors-line')) {
      map.addLayer({
        id: 'anatel-sectors-line',
        type: 'line',
        source: SRC_SECTORS,
        paint: { 'line-color': ['get', 'c'], 'line-width': 1.4, 'line-opacity': 0.7 },
      });
    }

    // 2. TA distance ring (Efira cyan dashed ring around user/antenna)
    if (!map.getSource(SRC_TA_RING)) map.addSource(SRC_TA_RING, { type: 'geojson', data: EMPTY_FC });
    if (!map.getLayer('anatel-ta-fill')) {
      map.addLayer({
        id: 'anatel-ta-fill',
        type: 'fill',
        source: SRC_TA_RING,
        paint: { 'fill-color': '#0EA5E9', 'fill-opacity': 0.06 },
      });
    }
    if (!map.getLayer('anatel-ta-line')) {
      map.addLayer({
        id: 'anatel-ta-line',
        type: 'line',
        source: SRC_TA_RING,
        paint: { 'line-color': '#0EA5E9', 'line-width': 1.6, 'line-opacity': 0.78, 'line-dasharray': [4, 3] },
      });
    }

    // 3. Estimated serving tower dashed link (primary #1 amber + soft secondary links on tie/medium confidence)
    if (!map.getSource(SRC_EST_LINK)) map.addSource(SRC_EST_LINK, { type: 'geojson', data: EMPTY_FC });
    if (!map.getLayer('anatel-est-link-casing')) {
      map.addLayer({
        id: 'anatel-est-link-casing',
        type: 'line',
        source: SRC_EST_LINK,
        paint: {
          'line-color': strokeHex,
          'line-width': ['case', ['==', ['get', 'rank'], 1], 4.2, 2.8],
          'line-opacity': ['case', ['==', ['get', 'rank'], 1], 0.75, 0.38],
        },
      });
    }
    if (!map.getLayer('anatel-est-link')) {
      map.addLayer({
        id: 'anatel-est-link',
        type: 'line',
        source: SRC_EST_LINK,
        paint: {
          'line-color': ['case', ['==', ['get', 'rank'], 1], SEI_ACCENT_HEX, '#0EA5E9'],
          'line-width': ['case', ['==', ['get', 'rank'], 1], 2.4, 1.6],
          'line-dasharray': [3, 2],
          'line-opacity': ['case', ['==', ['get', 'rank'], 1], 0.95, 0.55],
        },
      });
    }

    // 4. Unified sites & clusters source with opacity transitions
    if (!map.getSource(SRC_SITES)) map.addSource(SRC_SITES, { type: 'geojson', data: EMPTY_FC });
    if (!map.getLayer('anatel-points')) {
      map.addLayer({
        id: 'anatel-points',
        type: 'circle',
        source: SRC_SITES,
        filter: ['all', ['has', 'id'], ['!', ['has', 'img']]],
        paint: {
          'circle-color': ['get', 'c'],
          'circle-radius': ['get', 'r'],
          'circle-opacity': ['get', 'o'],
          'circle-stroke-width': 1.6,
          'circle-stroke-color': ['get', 'sc'],
          'circle-opacity-transition': { duration: 180 },
        },
      });
    }
    if (!map.getLayer('anatel-point-pins')) {
      map.addLayer({
        id: 'anatel-point-pins',
        type: 'symbol',
        source: SRC_SITES,
        filter: ['has', 'img'],
        layout: {
          'icon-image': ['get', 'img'],
          'icon-size': ['get', 'is'],
          'icon-allow-overlap': true,
          'icon-ignore-placement': true,
        },
        paint: {
          'icon-opacity': ['get', 'o'],
          'icon-opacity-transition': { duration: 180 },
        },
      });
    }
    if (!map.getLayer('anatel-clusters')) {
      map.addLayer({
        id: 'anatel-clusters',
        type: 'circle',
        source: SRC_SITES,
        filter: ['has', 't'],
        paint: {
          'circle-color': ['get', 'c'],
          'circle-radius': ['get', 'r'],
          'circle-opacity': ['get', 'o'],
          'circle-stroke-width': 2,
          'circle-stroke-color': strokeHex,
          'circle-opacity-transition': { duration: 180 },
        },
      });
    }
    if (!map.getLayer('anatel-cluster-count')) {
      map.addLayer({
        id: 'anatel-cluster-count',
        type: 'symbol',
        source: SRC_SITES,
        filter: ['has', 't'],
        layout: {
          'text-field': ['get', 't'],
          'text-size': 11,
          'text-allow-overlap': true,
          'text-ignore-placement': true,
        },
        paint: {
          'text-color': '#FFFFFF',
          'text-opacity': ['get', 'o'],
          'text-opacity-transition': { duration: 140 },
        },
      });
    }

    // 5. Selected site highlight
    if (!map.getSource(SRC_SELECTED)) map.addSource(SRC_SELECTED, { type: 'geojson', data: EMPTY_FC });
    if (!map.getLayer('anatel-selected-pin')) {
      map.addLayer({
        id: 'anatel-selected-pin',
        type: 'symbol',
        source: SRC_SELECTED,
        layout: {
          'icon-image': ['get', 'img'],
          'icon-size': 1.15,
          'icon-allow-overlap': true,
          'icon-ignore-placement': true,
        },
      });
    }

    // 6. User location accuracy halo & blue dot
    if (!map.getSource(SRC_USER_HALO)) map.addSource(SRC_USER_HALO, { type: 'geojson', data: EMPTY_FC });
    if (!map.getLayer('anatel-user-halo')) {
      map.addLayer({
        id: 'anatel-user-halo',
        type: 'fill',
        source: SRC_USER_HALO,
        paint: { 'fill-color': '#0EA5E9', 'fill-opacity': 0.14 },
      });
    }
    if (!map.getSource(SRC_USER_LOC)) map.addSource(SRC_USER_LOC, { type: 'geojson', data: EMPTY_FC });
    if (!map.getLayer('anatel-user-dot')) {
      map.addLayer({
        id: 'anatel-user-dot',
        type: 'circle',
        source: SRC_USER_LOC,
        paint: {
          'circle-color': '#0284C7',
          'circle-radius': 8.5,
          'circle-stroke-width': 3,
          'circle-stroke-color': '#FFFFFF',
        },
      });
    }
  }, []);

  const syncStaticOverlays = useCallback((map: maplibregl.Map) => {
    const coords = activeRefCoordsRef.current;
    (map.getSource(SRC_USER_LOC) as maplibregl.GeoJSONSource | undefined)?.setData(
      coords
        ? {
            type: 'FeatureCollection',
            features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [coords.lon, coords.lat] }, properties: {} }],
          }
        : EMPTY_FC,
    );
    (map.getSource(SRC_USER_HALO) as maplibregl.GeoJSONSource | undefined)?.setData(
      coords && coords.acc && coords.acc > 20 ? buildCircleGeoJson(coords.lat, coords.lon, Math.min(coords.acc, 2000)) : EMPTY_FC,
    );

    const taDist = taDistRef.current;
    (map.getSource(SRC_TA_RING) as maplibregl.GeoJSONSource | undefined)?.setData(
      coords && taDist != null && taDist > 20 ? buildCircleGeoJson(coords.lat, coords.lon, taDist) : EMPTY_FC,
    );

    const sel = selectedSiteRef.current;
    (map.getSource(SRC_SELECTED) as maplibregl.GeoJSONSource | undefined)?.setData(
      sel
        ? {
            type: 'FeatureCollection',
            features: [
              {
                type: 'Feature',
                geometry: { type: 'Point', coordinates: [sel.lon, sel.lat] },
                properties: { img: pinImageId(entityColorHex(sel.entity), Boolean(sel.is_sei)) },
              },
            ],
          }
        : EMPTY_FC,
    );

    (map.getSource(SRC_SECTORS) as maplibregl.GeoJSONSource | undefined)?.setData(
      buildFocusedSectorsGeoJson(sel, selectedTechRef.current, map.getZoom()),
    );

    const topTowers = towersRef.current;
    const topTw = topTowers[0];
    const linkFeatures: GeoJSON.Feature[] = [];
    if (coords && topTw && topTw.lat != null && topTw.lon != null) {
      const showSecondaries = topTw.confidence !== 'high';
      const maxLinks = topTw.confidence === 'tie' ? 3 : showSecondaries ? 2 : 1;
      for (let i = maxLinks - 1; i >= 0; i--) {
        const tw = topTowers[i];
        if (!tw || tw.lat == null || tw.lon == null) continue;
        if (i > 0 && (tw.probability_pct ?? 0) < 15) continue;
        linkFeatures.push({
          type: 'Feature',
          geometry: {
            type: 'LineString',
            coordinates: [
              [coords.lon, coords.lat],
              [tw.lon, tw.lat],
            ],
          },
          properties: { rank: i + 1 },
        });
      }
    }
    (map.getSource(SRC_EST_LINK) as maplibregl.GeoJSONSource | undefined)?.setData(
      linkFeatures.length ? { type: 'FeatureCollection', features: linkFeatures } : EMPTY_FC,
    );
  }, []);

  /** Purely local <2 ms viewport query with Efira-style 230ms cubic ease-out cluster/pin glide animations. */
  const renderViewport = useCallback(() => {
    const map = mapRef.current;
    const cache = pinCacheRef.current;
    if (!map || !styleReadyRef.current) return;
    const src = map.getSource(SRC_SITES) as maplibregl.GeoJSONSource | undefined;
    if (!src) return;
    if (!cache) {
      stopAnimation();
      prevNodesRef.current = [];
      src.setData(EMPTY_FC);
      setInViewCount(0);
      return;
    }

    const flt = {
      operator: fltOp,
      tech: fltTech,
      band: fltBand.trim(),
      massiveMimo: fltMassive,
      showSei: fltShowSei,
      seiOnly: fltSeiOnly,
    };
    const defaultStroke = isDark ? '#0F172A' : '#FFFFFF';
    const zoom = map.getZoom();
    const zoomBucket = Math.floor(zoom * 2);
    const dotR = dotRadiusForZoom(zoom);
    const useIcons = dotR >= ICON_MIN_RADIUS;
    const iconScale = Math.min(0.95, Math.max(0.65, dotR / 8.5));
    const b = map.getBounds();

    const res = cache.queryViewport(b.getSouth(), b.getNorth(), b.getWest(), b.getEast(), zoom, flt, CLUSTER_BELOW_ZOOM);
    setInViewCount(res.total);

    const nowClustered = res.mode === 'clusters';
    const nextNodes: RenderNode[] =
      res.mode === 'clusters'
        ? res.clusters.map((c) => {
            if (c.count === 1 && c.station_id && c.entity) {
              const col = entityColorHex(c.entity);
              const isSei = Boolean(c.is_sei);
              return {
                lat: c.lat,
                lon: c.lon,
                radius: dotR,
                color: col,
                stroke: isSei ? SEI_ACCENT_HEX : defaultStroke,
                opacity: 0.96,
                id: c.station_id,
                ...(useIcons ? { img: pinImageId(col, isSei), iconScale } : {}),
              };
            }
            return {
              lat: c.lat,
              lon: c.lon,
              radius: clusterRadius(c.count),
              color: clusterColor(c.count),
              stroke: defaultStroke,
              opacity: 0.9,
              label: abbreviateCount(c.count),
            };
          })
        : res.pins.map((s) => {
            const col = entityColorHex(s.entity);
            return {
              lat: s.lat,
              lon: s.lon,
              radius: dotR,
              color: col,
              stroke: s.is_sei ? SEI_ACCENT_HEX : defaultStroke,
              opacity: 0.96,
              id: s.station_id,
              ...(useIcons ? { img: pinImageId(col, s.is_sei), iconScale } : {}),
            };
          });

    const before = prevNodesRef.current;
    const wasClustered = prevClusteredRef.current;
    const zoomChanged = prevZoomBucketRef.current !== null && prevZoomBucketRef.current !== zoomBucket;

    prevNodesRef.current = nextNodes;
    prevClusteredRef.current = nowClustered;
    prevZoomBucketRef.current = zoomBucket;

    stopAnimation();
    const finalFc = buildNodesFc(nextNodes);

    // Match Efira: animate Clusters<->Clusters, Clusters->Pins, Pins->Clusters (never Pins->Pins)
    const shouldAnimate =
      (wasClustered || nowClustered) &&
      zoomChanged &&
      before.length > 0 &&
      nextNodes.length > 0 &&
      nextNodes.length <= MAX_ANIM_NODES;

    if (!shouldAnimate) {
      // Soft fade-in when pins first populate
      if (before.length === 0 && nextNodes.length > 0 && nextNodes.length <= MAX_ANIM_NODES) {
        src.setData(buildNodesFc(nextNodes.map((n) => ({ ...n, opacity: 0.15 }))));
        const t0 = performance.now();
        const fadeStep = (now: number) => {
          const raw = Math.min(1, (now - t0) / 180);
          const eased = 1 - Math.pow(1 - raw, 3);
          if (raw >= 1) {
            animRafRef.current = null;
            src.setData(finalFc);
          } else {
            src.setData(buildNodesFc(nextNodes.map((n) => ({ ...n, opacity: 0.15 + (n.opacity - 0.15) * eased }))));
            animRafRef.current = requestAnimationFrame(fadeStep);
          }
        };
        animRafRef.current = requestAnimationFrame(fadeStep);
        return;
      }
      src.setData(finalFc);
      return;
    }

    const maxGlideDeg = Math.max(0.03, Math.min(9.0, 360 / (Math.pow(2, Math.min(zoom, 12)) * 2.4)));
    const maxGlideD2 = maxGlideDeg * maxGlideDeg;
    const starts = nextNodes.map((n) => nearestNode(n, before, maxGlideD2));
    const t0 = performance.now();

    const step = (now: number) => {
      const raw = Math.min(1, (now - t0) / ANIM_DURATION_MS);
      const eased = 1 - Math.pow(1 - raw, 3);
      if (raw >= 1) {
        animRafRef.current = null;
        src.setData(finalFc);
      } else {
        const interp: RenderNode[] = nextNodes.map((n, i) => {
          const s = starts[i];
          return {
            ...n,
            lat: s.lat + (n.lat - s.lat) * eased,
            lon: s.lon + (n.lon - s.lon) * eased,
            radius: s.radius + (n.radius - s.radius) * eased,
            opacity: s.opacity + (n.opacity - s.opacity) * eased,
          };
        });
        src.setData(buildNodesFc(interp));
        animRafRef.current = requestAnimationFrame(step);
      }
    };
    animRafRef.current = requestAnimationFrame(step);
  }, [fltBand, fltMassive, fltOp, fltSeiOnly, fltShowSei, fltTech, isDark, stopAnimation]);

  renderViewportRef.current = renderViewport;

  const closeSiteCard = useCallback(() => {
    setSiteCardOpen(false);
    setSelectedStationId(null);
    setSelectedTech(null);
  }, []);

  /**
   * Smoothly pans the map so a selected site sits cleanly visible beside the info panel:
   * - On desktop (>= 760px wide): places the pin in the open space to the RIGHT of the 520px bottom-left panel.
   * - On mobile/narrow (< 760px wide): places the pin cleanly ABOVE the bottom sheet card.
   */
  const focusSiteOnMap = useCallback((site: AnatelSiteRecord, collapsed = false, minZoom?: number) => {
    const map = mapRef.current;
    if (!map) return;
    const h = mapContainerRef.current?.clientHeight || 580;
    const w = mapContainerRef.current?.clientWidth || window.innerWidth;
    if (w >= 760) {
      const panelW = Math.min(520, w - 24);
      const panelRightEdge = 12 + panelW;
      const freeRightCenter = panelRightEdge + (w - panelRightEdge) / 2;
      const offsetX = Math.round(freeRightCenter - w / 2);
      map.easeTo({
        center: [site.lon, site.lat],
        offset: [offsetX, 0],
        ...(minZoom != null ? { zoom: Math.max(map.getZoom(), minZoom) } : {}),
        duration: 450,
      });
      return;
    }
    const offsetY = collapsed
      ? Math.round(Math.min(64, h * 0.12))
      : Math.round(Math.min(210, h * 0.32));
    map.easeTo({
      center: [site.lon, site.lat],
      offset: [0, -offsetY],
      ...(minZoom != null ? { zoom: Math.max(map.getZoom(), minZoom) } : {}),
      duration: 450,
    });
  }, []);

  const openStationsByIds = useCallback(
    async (ids: number[], minZoom?: number) => {
      const resolved = await getLocalSitesByIds(ids);
      if (resolved.length) {
        const first = resolved[0];
        setOpenedSites(resolved);
        setSelectedStationId(first.station_id);
        setSelectedTech(defaultTechForSite(first));
        setCardCollapsed(false);
        setSiteCardOpen(true);
        focusSiteOnMap(first, false, minZoom);
      }
    },
    [focusSiteOnMap],
  );

  closeSiteCardRef.current = closeSiteCard;
  openStationsByIdsRef.current = openStationsByIds;

  /** One-shot jump to a selected autocomplete suggestion — never locks subsequent map panning! */
  const handleSelectSuggestion = useCallback(
    async (opt: AnatelSuggestion | null) => {
      if (!opt || !mapRef.current) return;
      if (opt.stationId) {
        await openStationsByIds([opt.stationId], 15.6);
        return;
      }
      mapRef.current.flyTo({
        center: [opt.lon, opt.lat],
        zoom: opt.kind === 'city' ? 12.2 : 15.6,
        duration: 650,
      });
    },
    [openStationsByIds],
  );

  const setLocationFromCoords = useCallback(
    async (latNum: number, lonNum: number) => {
      const lat = latNum.toFixed(6);
      const lon = lonNum.toFixed(6);
      setUserLoc({ lat: parseFloat(lat), lon: parseFloat(lon) });
      setAntennaCoords([parseFloat(lat), parseFloat(lon)]);
      try {
        await apiFetch('/api/settings', {
          method: 'POST',
          body: JSON.stringify({ antenna_lat: lat, antenna_lon: lon }),
        });
        notify(`Location set: ${lat}, ${lon}`, 'success');
      } catch (err) {
        notify((err as Error).message, 'error');
      }
    },
    [notify, setAntennaCoords],
  );
  setLocationFromCoordsRef.current = setLocationFromCoords;

  const requestGpsLocation = useCallback(
    (opts?: { silentIfDenied?: boolean; flyTo?: boolean }) => {
      if (!navigator.geolocation) {
        if (!opts?.silentIfDenied) notify('Geolocation not supported in this browser.', 'warning');
        return;
      }
      if (!window.isSecureContext) {
        if (!opts?.silentIfDenied) {
          notify(
            'Browser blocks GPS on plain HTTP. Long-press (mobile) or right-click (desktop) the map to set your location, or switch to HTTPS.',
            'warning',
          );
        }
        return;
      }
      setLocating(true);
      navigator.geolocation.getCurrentPosition(
        async (pos) => {
          setLocating(false);
          const lat = pos.coords.latitude;
          const lon = pos.coords.longitude;
          const acc = pos.coords.accuracy;
          setUserLoc({ lat, lon, acc });
          setAntennaCoords([lat, lon]);
          if (opts?.flyTo !== false && !(opts?.silentIfDenied && userInteractedRef.current)) {
            hasAutoZoomedRef.current = true;
            mapRef.current?.flyTo({ center: [lon, lat], zoom: 14.0, duration: 700 });
          }
          try {
            await apiFetch('/api/settings', {
              method: 'POST',
              body: JSON.stringify({ antenna_lat: lat.toFixed(6), antenna_lon: lon.toFixed(6) }),
            });
          } catch {
            // ignore setting save error when offline
          }
          if (!opts?.silentIfDenied) {
            notify(`Location updated (${lat.toFixed(5)}, ${lon.toFixed(5)})`, 'success');
          }
        },
        (err) => {
          setLocating(false);
          if (opts?.silentIfDenied) return;
          if (err.code === 1) {
            notify(
              'Geolocation permission denied by browser (the blue dot currently shown is your saved antenna location). Long-press or right-click the map to move it.',
              'warning',
            );
          } else {
            notify(`Location error: ${err.message}`, 'error');
          }
        },
        { enableHighAccuracy: true, timeout: 10000 },
      );
    },
    [notify, setAntennaCoords],
  );

  const handleLocateMe = useCallback(() => {
    requestGpsLocation({ silentIfDenied: false, flyTo: true });
  }, [requestGpsLocation]);

  // On mount: if on HTTPS, automatically ask for GPS location.
  // If on plain HTTP, show a one-time popup offering to switch to the HTTPS dashboard (when TLS is enabled).
  useEffect(() => {
    if (window.isSecureContext) {
      requestGpsLocation({ silentIfDenied: true, flyTo: true });
      return;
    }
    if (readBoolPref(LS_HTTPS_PROMPT_SEEN, false)) return;
    let alive = true;
    apiFetch<{ enabled?: boolean }>('/api/tls/info')
      .then((info) => {
        if (!alive || !info?.enabled) return;
        writeBoolPref(LS_HTTPS_PROMPT_SEEN, true);
        setHttpsDialogOpen(true);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleFlyToEstimated = useCallback(async () => {
    let towers = localTowers;
    if (!towers.length && pinCacheRef.current && refCoords) {
      const obs = buildServingRfObservation(telemetry, liveDiagTa, taDistanceM);
      towers = await estimateLocalServingTowers(
        pinCacheRef.current,
        refCoords.lat,
        refCoords.lon,
        obs.operator,
        obs.tech,
        obs.primaryBand,
        15,
        taDistanceM,
        Boolean(obs.beamMassiveMimo),
        obs,
      );
      setLocalTowers(towers);
    }
    const top = towers[0];
    if (!top || top.lat == null || top.lon == null) {
      if (!refCoords) handleLocateMe();
      else notify(t('anatel.noTowers'), 'warning');
      return;
    }
    await openStationsByIds([Number(top.station_id)], 15.0);
  }, [handleLocateMe, liveDiagTa, localTowers, notify, openStationsByIds, refCoords, t, taDistanceM, telemetry]);

  /**
   * Forces a brief cellular radio cycle (AT+CFUN=4 -> 1) so the modem performs a fresh RACH
   * while MediaTek diag stream is active, capturing an absolute TA (0x9006 / 0x9581).
   */
  const handleForceGetTaNow = useCallback(async () => {
    setReattachDialogOpen(false);
    if (forcingTa) return;
    setForcingTa(true);
    let startedTempDiag = false;
    try {
      const st = await apiFetch<{ running?: boolean }>('/api/suites/diag-stream');
      if (!st?.running) {
        await apiFetch('/api/suites/diag-stream', {
          method: 'POST',
          body: JSON.stringify({ enabled: true, port: 10001 }),
        });
        if (autoDiagTa) {
          diagOwnedRef.current = true;
          setDiagModeLabel('auto');
        } else {
          startedTempDiag = true;
        }
      }

      // Prime beamforming parser and remember previous TA timestamp so we wait for a fresh RACH capture
      const before = await apiFetch<LiveDiagTa & { ta_updated_at?: number | null }>(
        '/api/radio/beamforming?active=true',
      );
      const prevTs = Number(before?.ta_updated_at || 0);

      notify('Reattaching cellular radio to capture absolute TA…', 'info');
      await apiFetch('/api/radio/cycle', { method: 'POST' });

      // Rapidly poll for up to 22 seconds while modem completes reattach + RACH
      let captured: (LiveDiagTa & { ta_updated_at?: number | null }) | null = null;
      for (let i = 0; i < 22; i++) {
        await new Promise((r) => window.setTimeout(r, 1000));
        try {
          const snap = await apiFetch<
            LiveDiagTa & { ta_updated_at?: number | null; ta_records_seen?: Record<string, number> }
          >('/api/radio/beamforming?active=true');
          if (snap?.ta_records_seen?.['0x9584'] != null) {
            setDiagMacEvents(Number(snap.ta_records_seen['0x9584'] || 0));
          }
          const curTs = Number(snap?.ta_updated_at || 0);
          if (snap && (snap.timing_advance != null || snap.ta_distance_m != null) && curTs > prevTs) {
            captured = snap;
            break;
          }
        } catch {
          // ignore transient errors while modem/WAN reattaches
        }
      }

      if (captured) {
        setLiveDiagTa((prev) => ({
          timing_advance: captured.timing_advance,
          ta_distance_m: captured.ta_distance_m,
          ta_source: captured.ta_source,
          ta_tech: captured.ta_tech,
          ta_scs_khz: captured.ta_scs_khz,
          path_loss_db: captured.path_loss_db ?? prev?.path_loss_db ?? null,
          beam_ports: prev?.beam_ports ?? null,
          beam_massive_mimo: prev?.beam_massive_mimo ?? false,
        }));
        const dist = captured.ta_distance_m != null ? `${Math.round(captured.ta_distance_m)} m` : '?';
        notify(
          `TA captured: ${captured.timing_advance ?? '?'} (${dist})${captured.ta_source ? ` · ${captured.ta_source}` : ''}`,
          'success',
        );
      } else {
        notify('Reattach finished, but no RACH TA was captured yet. Keep diag active and retry.', 'warning');
      }
    } catch (e) {
      notify(`Get TA failed: ${(e as Error).message || 'unknown error'}`, 'error');
    } finally {
      if (startedTempDiag) {
        apiFetch('/api/radio/beamforming/stop', { method: 'POST' }).catch(() => {});
        apiFetch('/api/suites/diag-stream', {
          method: 'POST',
          body: JSON.stringify({ enabled: false, port: 10001, if_no_clients: true }),
        }).catch(() => {});
      }
      setForcingTa(false);
    }
  }, [autoDiagTa, forcingTa, notify]);

  // Initialize MapLibre GL JS once
  useEffect(() => {
    if (!mapContainerRef.current || mapRef.current) return;
    const initCenter: [number, number] = antennaCoords ? [antennaCoords[1], antennaCoords[0]] : [-51.925, -14.235];
    if (antennaCoords) hasAutoZoomedRef.current = true;
    const map = new maplibregl.Map({
      container: mapContainerRef.current,
      style: resolveMapStyle(mapStyleMode, isDark),
      center: initCenter,
      zoom: antennaCoords ? 13.8 : 4,
      minZoom: 2,
      maxZoom: 19,
      attributionControl: { compact: true },
    });
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'top-right');
    mapRef.current = map;

    map.on('dragstart', () => {
      userInteractedRef.current = true;
    });
    map.on('wheel', () => {
      userInteractedRef.current = true;
    });

    map.on('style.load', () => {
      styleReadyRef.current = true;
      setMapError('');
      registerLayers(map, isDark);
      syncStaticOverlays(map);
      renderViewportRef.current();
    });

    map.on('error', (ev) => {
      const msg = ev?.error?.message || String(ev?.error || '');
      if (msg && !styleReadyRef.current) setMapError(msg);
      console.warn('[AnatelMap]', ev?.error || ev);
    });

    window.setTimeout(() => map.resize(), 120);

    // Purely local <2 ms re-cluster on every moveend (never snaps back to search!)
    map.on('moveend', () => {
      renderViewportRef.current();
    });

    map.on('zoom', () => {
      const sel = selectedSiteRef.current;
      const tech = selectedTechRef.current;
      if (sel && tech) {
        (map.getSource(SRC_SECTORS) as maplibregl.GeoJSONSource | undefined)?.setData(
          buildFocusedSectorsGeoJson(sel, tech, map.getZoom()),
        );
      }
    });

    map.on('click', (e) => {
      if (justLongPressedRef.current) {
        justLongPressedRef.current = false;
        return;
      }
      const bbox: [maplibregl.PointLike, maplibregl.PointLike] = [
        [e.point.x - 14, e.point.y - 14],
        [e.point.x + 14, e.point.y + 14],
      ];
      const pinHits = map.queryRenderedFeatures(bbox, {
        layers: ['anatel-point-pins', 'anatel-points'].filter((id) => Boolean(map.getLayer(id))),
      });
      if (pinHits.length) {
        const ids: number[] = [];
        for (const f of pinHits) {
          const id = Number(f.properties?.id);
          if (Number.isFinite(id) && id > 0 && !ids.includes(id)) ids.push(id);
        }
        if (ids.length) {
          openStationsByIdsRef.current(ids);
          return;
        }
      }
      const clusterHits = map.queryRenderedFeatures(bbox, {
        layers: ['anatel-clusters'].filter((id) => Boolean(map.getLayer(id))),
      });
      if (clusterHits.length) {
        const geom = clusterHits[0].geometry as GeoJSON.Point;
        if (geom?.coordinates) {
          map.flyTo({
            center: [geom.coordinates[0], geom.coordinates[1]],
            zoom: Math.min(15, map.getZoom() + 2.4),
            duration: 500,
          });
        }
        return;
      }
      // Clicked empty map area outside pins/clusters -> close site details card
      closeSiteCardRef.current();
    });

    map.on('contextmenu', (e) => {
      setLocationFromCoordsRef.current(e.lngLat.lat, e.lngLat.lng);
    });

    // Long-press on mobile/touch screens to set user/antenna location
    const canvas = map.getCanvas();
    let lpTimer: number | null = null;
    let lpStartX = 0;
    let lpStartY = 0;
    const clearLp = () => {
      if (lpTimer != null) {
        window.clearTimeout(lpTimer);
        lpTimer = null;
      }
    };
    const onTouchStart = (ev: TouchEvent) => {
      clearLp();
      if (ev.touches.length !== 1) return;
      const touch = ev.touches[0];
      lpStartX = touch.clientX;
      lpStartY = touch.clientY;
      const rect = canvas.getBoundingClientRect();
      const px = touch.clientX - rect.left;
      const py = touch.clientY - rect.top;
      lpTimer = window.setTimeout(() => {
        lpTimer = null;
        justLongPressedRef.current = true;
        window.setTimeout(() => {
          justLongPressedRef.current = false;
        }, 600);
        try {
          navigator.vibrate?.(35);
        } catch {
          // ignore if vibrate unavailable
        }
        const lngLat = map.unproject([px, py]);
        setLocationFromCoordsRef.current(lngLat.lat, lngLat.lng);
      }, 550);
    };
    const onTouchMove = (ev: TouchEvent) => {
      if (lpTimer == null) return;
      if (ev.touches.length !== 1) {
        clearLp();
        return;
      }
      const touch = ev.touches[0];
      const dx = touch.clientX - lpStartX;
      const dy = touch.clientY - lpStartY;
      if (dx * dx + dy * dy > 100) clearLp();
    };
    canvas.addEventListener('touchstart', onTouchStart, { passive: true });
    canvas.addEventListener('touchmove', onTouchMove, { passive: true });
    canvas.addEventListener('touchend', clearLp, { passive: true });
    canvas.addEventListener('touchcancel', clearLp, { passive: true });

    const onCursor = (on: boolean) => () => {
      map.getCanvas().style.cursor = on ? 'pointer' : '';
    };
    ['anatel-point-pins', 'anatel-points', 'anatel-clusters'].forEach((layer) => {
      map.on('mouseenter', layer, onCursor(true));
      map.on('mouseleave', layer, onCursor(false));
    });

    return () => {
      clearLp();
      canvas.removeEventListener('touchstart', onTouchStart);
      canvas.removeEventListener('touchmove', onTouchMove);
      canvas.removeEventListener('touchend', clearLp);
      canvas.removeEventListener('touchcancel', clearLp);
      stopAnimation();
      styleReadyRef.current = false;
      map.remove();
      mapRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Re-apply map style when dark mode or style switcher changes
  const prevStyleKeyRef = useRef(`${mapStyleMode}-${isDark}`);
  useEffect(() => {
    const key = `${mapStyleMode}-${isDark}`;
    if (prevStyleKeyRef.current === key) return;
    prevStyleKeyRef.current = key;
    const map = mapRef.current;
    if (!map) return;
    styleReadyRef.current = false;
    map.setStyle(resolveMapStyle(mapStyleMode, isDark));
  }, [mapStyleMode, isDark]);

  // Keep overlays in sync
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReadyRef.current) return;
    syncStaticOverlays(map);
  }, [refCoords, selectedSite, selectedTech, localTowers, taDistanceM, syncStaticOverlays]);

  // One-shot auto-zoom once the user's saved/GPS location becomes available after mount
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !refCoords || hasAutoZoomedRef.current || userInteractedRef.current || anatelSearchOverride) return;
    hasAutoZoomedRef.current = true;
    map.flyTo({ center: [refCoords.lon, refCoords.lat], zoom: 13.8, duration: 650 });
  }, [anatelSearchOverride, refCoords]);

  // Handle external search override (from Overview)
  useEffect(() => {
    if (anatelSearchOverride) {
      setSearchInput(anatelSearchOverride);
      const cache = pinCacheRef.current;
      if (cache) {
        const hit = cache.getSuggestions(
          anatelSearchOverride,
          { operator: '', tech: '', band: '', massiveMimo: false, showSei: true, seiOnly: false },
          1,
        )[0];
        if (hit) handleSelectSuggestion(hit);
      }
      setAnatelSearchOverride('');
    }
  }, [anatelSearchOverride, handleSelectSuggestion, setAnatelSearchOverride]);

  // Instant re-filter
  useEffect(() => {
    if (!styleReadyRef.current) return;
    renderViewportRef.current();
  }, [fltMassive, fltShowSei, fltSeiOnly, fltOp, fltTech, fltBand]);

  const handleLocalSync = async () => {
    if (syncState.running) return;
    const headers: Record<string, string> = {};
    const pin = getUiPin();
    if (pin) headers['X-UI-Pin'] = pin;
    try {
      const ufArg = syncUf === 'ALL' ? '' : syncUf;
      const { meta, pinCache } = await syncAnatelLocally(ufArg, headers, (p) => setSyncState(p));
      pinCacheRef.current = pinCache;
      setLocalMeta(meta);
      renderViewportRef.current();
      notify(`${meta.totalSites.toLocaleString()} ERBs (${meta.seiSites.toLocaleString()} SEI) saved locally.`, 'success');
    } catch (e) {
      const msg = (e as Error).message || 'Sync failed';
      setSyncState({ running: false, phase: 'Sync error', progress: 0, error: msg });
      notify(msg, 'error');
    }
  };

  const handleClearLocal = async () => {
    await clearLocalAnatelDb();
    pinCacheRef.current = null;
    prevNodesRef.current = [];
    setLocalMeta(null);
    setOpenedSites([]);
    setSiteCardOpen(false);
    setSelectedStationId(null);
    setSelectedTech(null);
    setLocalTowers([]);
    renderViewportRef.current();
    notify('Local Anatel cache cleared', 'info');
  };

  const focusEstimatedTower = async (tw: { station_id: string | number; lat?: number; lon?: number }) => {
    await openStationsByIds([Number(tw.station_id)], 15.2);
  };

  return (
    <Stack spacing={2}>
      <Card>
        <CardHeader
          title={t('anatel.title')}
          subheader="Synced & decoded locally in browser (IndexedDB) — zero router CPU or flash load"
          action={
            <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
              {inViewCount > 0 && (
                <Chip
                  size="small"
                  variant="outlined"
                  label={t('anatel.clustersCount', { total: inViewCount.toLocaleString() })}
                />
              )}
              {(localMeta?.seiSites ?? 0) > 0 && (
                <Chip
                  size="small"
                  label={`${localMeta!.seiSites.toLocaleString()} SEI`}
                  sx={{
                    bgcolor: `${SEI_ACCENT_HEX}22`,
                    color: SEI_ACCENT_HEX,
                    border: `1px solid ${SEI_ACCENT_HEX}66`,
                    fontWeight: 600,
                  }}
                />
              )}
              <Chip
                size="small"
                label={`${(localMeta?.totalSites ?? 0).toLocaleString()} ERBs (${localMeta?.ufs.length ?? 0} UFs)`}
                sx={{ bgcolor: theme.m3.secondaryContainer, color: theme.m3.onSecondaryContainer }}
              />
            </Stack>
          }
        />
        <CardContent>
          <Stack direction={{ xs: 'column', md: 'row' }} spacing={1.5} alignItems={{ md: 'center' }} mb={2}>
            <FormControl size="small" sx={{ minWidth: 195 }}>
              <InputLabel>{t('anatel.syncUf')}</InputLabel>
              <Select label={t('anatel.syncUf')} value={syncUf} onChange={(e) => setSyncUf(e.target.value)}>
                <MenuItem value="ALL">{t('anatel.allBrazil')}</MenuItem>
                {(bootstrap?.ufs || []).map((u) => (
                  <MenuItem key={u} value={u}>
                    {u}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
            <HelpTip tip="Streams the compressed Anatel archive through the router and decompresses/stores it locally in your browser (IndexedDB).">
              <span>
                <Button variant="contained" startIcon={<SyncRoundedIcon />} onClick={handleLocalSync} disabled={syncState.running}>
                  {t('anatel.sync')}
                </Button>
              </span>
            </HelpTip>
            {localMeta && (
              <Button
                size="small"
                color="inherit"
                variant="outlined"
                startIcon={<DeleteOutlineRoundedIcon />}
                onClick={handleClearLocal}
                disabled={syncState.running}
              >
                Clear
              </Button>
            )}
            {syncState.phase && (
              <Box sx={{ flex: 1, minWidth: 160 }}>
                <Typography variant="caption" color={syncState.error ? 'error' : 'text.secondary'}>
                  {syncState.error || `${syncState.phase} (${Math.round((syncState.progress || 0) * 100)}%)`}
                </Typography>
                {syncState.running && (
                  <LinearProgress
                    variant="determinate"
                    value={Math.round((syncState.progress || 0) * 100)}
                    sx={{ mt: 0.5 }}
                  />
                )}
              </Box>
            )}
          </Stack>

          <Grid container spacing={1.5} alignItems="center">
            <Grid size={{ xs: 6, sm: 3, md: 1.8 }}>
              <FormControl size="small" fullWidth>
                <InputLabel>{t('anatel.operator')}</InputLabel>
                <Select label={t('anatel.operator')} value={fltOp} onChange={(e) => setFltOp(e.target.value)}>
                  <MenuItem value="">{t('common.all')}</MenuItem>
                  <MenuItem value="VIVO">Vivo</MenuItem>
                  <MenuItem value="CLARO">Claro</MenuItem>
                  <MenuItem value="TIM">TIM</MenuItem>
                  <MenuItem value="BRISANET">Brisanet</MenuItem>
                  <MenuItem value="ALGAR">Algar</MenuItem>
                  <MenuItem value="UNIFIQUE">Unifique</MenuItem>
                  <MenuItem value="LIGGA">Ligga</MenuItem>
                  <MenuItem value="IEZ">Iez!</MenuItem>
                  <MenuItem value="OI">Oi</MenuItem>
                  <MenuItem value="SERCOMTEL">Sercomtel</MenuItem>
                  <MenuItem value="SURF">Surf</MenuItem>
                </Select>
              </FormControl>
            </Grid>
            <Grid size={{ xs: 6, sm: 3, md: 1.5 }}>
              <FormControl size="small" fullWidth>
                <InputLabel>{t('anatel.tech')}</InputLabel>
                <Select label={t('anatel.tech')} value={fltTech} onChange={(e) => setFltTech(e.target.value)}>
                  <MenuItem value="">{t('common.all')}</MenuItem>
                  <MenuItem value="NR">5G NR</MenuItem>
                  <MenuItem value="LTE">4G LTE</MenuItem>
                  <MenuItem value="WCDMA">3G</MenuItem>
                  <MenuItem value="GSM">2G</MenuItem>
                </Select>
              </FormControl>
            </Grid>
            <Grid size={{ xs: 6, sm: 3, md: 1.4 }}>
              <CatalogAutocomplete
                label={t('anatel.band')}
                value={fltBand}
                onChange={(v) => setFltBand(v)}
                options={AC_BANDS_FLT}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3.3 }}>
              <Autocomplete<AnatelSuggestion, false, false, true>
                size="small"
                freeSolo
                options={suggestions}
                getOptionLabel={(opt) => (typeof opt === 'string' ? opt : opt.label)}
                filterOptions={(x) => x}
                inputValue={searchInput}
                onInputChange={(_, val) => setSearchInput(val)}
                onChange={(_, val) => {
                  if (val && typeof val !== 'string') {
                    handleSelectSuggestion(val);
                  }
                }}
                renderOption={(props, opt) => (
                  <Box component="li" {...props} key={opt.key} sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    {opt.kind === 'city' ? (
                      <LocationCityRoundedIcon sx={{ fontSize: 16, color: 'primary.main' }} />
                    ) : (
                      <CellTowerRoundedIcon sx={{ fontSize: 16, color: opt.kind === 'sei' ? SEI_ACCENT_HEX : 'text.secondary' }} />
                    )}
                    <Box sx={{ flex: 1, minWidth: 0 }}>
                      <Stack direction="row" spacing={0.5} alignItems="center">
                        <Typography variant="body2" fontWeight={600} noWrap>
                          {opt.label}
                        </Typography>
                        {opt.kind === 'sei' && (
                          <Chip
                            size="small"
                            label={opt.isSeiUpgrade ? 'SEI+' : 'SEI'}
                            sx={{ height: 16, fontSize: 10, bgcolor: `${SEI_ACCENT_HEX}26`, color: SEI_ACCENT_HEX }}
                          />
                        )}
                      </Stack>
                      <Typography variant="caption" color="text.secondary" noWrap display="block">
                        {opt.subtitle}
                      </Typography>
                    </Box>
                  </Box>
                )}
                renderInput={(params) => (
                  <TextField
                    {...params}
                    label={t('anatel.search')}
                    placeholder="City, #ID, SEI indicative..."
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && suggestions.length > 0) {
                        e.preventDefault();
                        handleSelectSuggestion(suggestions[0]);
                      }
                    }}
                  />
                )}
              />
            </Grid>
            <Grid size={{ xs: 12, md: 4 }}>
              <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
                <FormControlLabel
                  sx={{ m: 0 }}
                  control={<Switch size="small" checked={fltMassive} onChange={(e) => setFltMassive(e.target.checked)} />}
                  label={<HelpLabel variant="caption" label={t('anatel.massiveMimo')} tip={t('tips.anatelMassiveMimo')} />}
                />
                <FormControlLabel
                  sx={{ m: 0 }}
                  control={
                    <Switch
                      size="small"
                      checked={fltShowSei}
                      disabled={fltSeiOnly}
                      onChange={(e) => setFltShowSei(e.target.checked)}
                    />
                  }
                  label={<Typography variant="caption">{t('anatel.showSei')}</Typography>}
                />
                <FormControlLabel
                  sx={{ m: 0 }}
                  control={
                    <Switch
                      size="small"
                      color="warning"
                      checked={fltSeiOnly}
                      onChange={(e) => {
                        setFltSeiOnly(e.target.checked);
                        if (e.target.checked) setFltShowSei(true);
                      }}
                    />
                  }
                  label={<Typography variant="caption">{t('anatel.seiOnly')}</Typography>}
                />
                <FormControlLabel
                  sx={{ m: 0 }}
                  control={
                    <Switch
                      size="small"
                      checked={autoDiagTa}
                      onChange={(e) => {
                        setAutoDiagTa(e.target.checked);
                        writeBoolPref(LS_AUTO_DIAG_TA, e.target.checked);
                      }}
                    />
                  }
                  label={<Typography variant="caption">Auto TA (Diag)</Typography>}
                />
                <FormControlLabel
                  sx={{ m: 0 }}
                  control={
                    <Switch
                      size="small"
                      checked={autoEstimate}
                      onChange={(e) => {
                        setAutoEstimate(e.target.checked);
                        writeBoolPref(LS_AUTO_ESTIMATE, e.target.checked);
                      }}
                    />
                  }
                  label={<Typography variant="caption">Auto Estimate</Typography>}
                />
                {autoDiagTa && (
                  <HelpTip
                    tip={
                      taDistanceM != null
                        ? `Live TA from MediaTek diag (${taInfo.source || 'ICD'}).`
                        : diagMacEvents > 0
                        ? `Diag is live (${diagMacEvents} relative MAC TA updates 0x9584 received). Waiting for an absolute TA seed from the next RACH (0x9006/0x9581) or timing update (0x9506).`
                        : 'Diag is active. Waiting for MT6890 RACH (0x9006/0x9581) or timing update (0x9506).'
                    }
                  >
                    <Chip
                      size="small"
                      variant="outlined"
                      color={taDistanceM != null ? 'info' : diagModeLabel === 'error' ? 'error' : 'default'}
                      label={
                        taDistanceM != null
                          ? `TA ${Math.round(taDistanceM)} m`
                          : diagModeLabel === 'starting'
                          ? 'Diag starting…'
                          : diagModeLabel === 'manual'
                          ? 'Diag (remote)'
                          : diagModeLabel === 'error'
                          ? 'Diag error'
                          : diagMacEvents > 0
                          ? `Waiting RACH TA (${diagMacEvents} Δ)`
                          : 'Waiting TA…'
                      }
                      sx={{ height: 22, fontSize: 11 }}
                    />
                  </HelpTip>
                )}
                <Button
                  size="small"
                  variant="outlined"
                  startIcon={<MyLocationRoundedIcon />}
                  onClick={handleLocateMe}
                  disabled={locating}
                >
                  {locating ? 'Locating...' : 'My Location'}
                </Button>
                <Button
                  size="small"
                  variant="outlined"
                  color="warning"
                  startIcon={<RadarRoundedIcon />}
                  onClick={() => setReattachDialogOpen(true)}
                  disabled={forcingTa}
                >
                  {forcingTa ? 'Reattaching…' : 'Get TA Now'}
                </Button>
                <Button size="small" variant="contained" startIcon={<CellTowerRoundedIcon />} onClick={handleFlyToEstimated}>
                  Estimate
                </Button>
              </Stack>
            </Grid>
          </Grid>
        </CardContent>
      </Card>

      <Grid container spacing={2}>
        <Grid size={{ xs: 12, lg: 8.5 }}>
          <Card>
            <CardContent sx={{ p: '12px !important' }}>
              <Box sx={{ position: 'relative' }}>
                <Box
                  ref={mapContainerRef}
                  sx={{
                    height: 580,
                    borderRadius: 3,
                    overflow: 'hidden',
                    border: `1px solid ${theme.m3.outlineVariant}`,
                    bgcolor: isDark ? '#0f1216' : '#e5e7eb',
                  }}
                />
                {mapError && (
                  <Box
                    sx={{
                      position: 'absolute',
                      top: 56,
                      left: 10,
                      right: 10,
                      zIndex: 6,
                      px: 1.5,
                      py: 0.75,
                      borderRadius: 2,
                      bgcolor: 'error.dark',
                      color: '#fff',
                      fontSize: 12,
                    }}
                  >
                    Map error: {mapError}
                  </Box>
                )}
                {/* Floating Map Style Switcher */}
                <Box
                  sx={{
                    position: 'absolute',
                    top: 10,
                    left: 10,
                    zIndex: 5,
                    borderRadius: 2,
                    bgcolor: isDark ? 'rgba(18,22,28,0.88)' : 'rgba(255,255,255,0.9)',
                    backdropFilter: 'blur(10px)',
                    p: 0.4,
                    border: `1px solid ${theme.m3.outlineVariant}`,
                  }}
                >
                  <ToggleButtonGroup
                    size="small"
                    exclusive
                    value={mapStyleMode}
                    onChange={(_, v) => v && setMapStyleMode(v)}
                  >
                    <ToggleButton value="vector" sx={{ px: 1.2, py: 0.35, fontSize: 11 }}>
                      <LayersRoundedIcon sx={{ fontSize: 14, mr: 0.5 }} />
                      {t('anatel.styleVector')}
                    </ToggleButton>
                    <ToggleButton value="satellite" sx={{ px: 1.2, py: 0.35, fontSize: 11 }}>
                      {t('anatel.styleSatellite')}
                    </ToggleButton>
                    <ToggleButton value="osm" sx={{ px: 1.2, py: 0.35, fontSize: 11 }}>
                      {t('anatel.styleOsm')}
                    </ToggleButton>
                  </ToggleButtonGroup>
                </Box>

                {/* Collapsible Animated Floating Site Detail Card */}
                <AnatelSiteCard
                  open={siteCardOpen && openedSites.length > 0}
                  sites={openedSites}
                  selectedStationId={selectedStationId}
                  selectedTech={selectedTech}
                  collapsed={cardCollapsed}
                  onSelectSite={(s) => {
                    setSelectedStationId(s.station_id);
                    setSelectedTech(defaultTechForSite(s));
                    focusSiteOnMap(s, cardCollapsed);
                  }}
                  onSelectTech={(tc) => setSelectedTech(tc)}
                  onToggleCollapsed={() => setCardCollapsed((c) => !c)}
                  onClose={closeSiteCard}
                  onCopy={(msg) => notify(msg, 'success')}
                />
              </Box>
              <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
                {t('anatel.mapHint')}
              </Typography>
            </CardContent>
          </Card>
        </Grid>

        <Grid size={{ xs: 12, lg: 3.5 }}>
          <Card sx={{ height: '100%' }}>
            <CardHeader
              title={
                <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap">
                  <span>{t('anatel.estimated')}</span>
                  {localTowers[0]?.confidence && (
                    <Chip
                      size="small"
                      label={
                        localTowers[0].confidence === 'high'
                          ? 'Confiança alta'
                          : localTowers[0].confidence === 'medium'
                          ? 'Confiança média'
                          : 'Empate técnico'
                      }
                      color={
                        localTowers[0].confidence === 'high'
                          ? 'success'
                          : localTowers[0].confidence === 'medium'
                          ? 'warning'
                          : 'info'
                      }
                      variant="outlined"
                      sx={{ height: 20, fontSize: 10 }}
                    />
                  )}
                </Stack>
              }
              subheader={(() => {
                const pl =
                  liveDiagTa?.path_loss_db ??
                  telemetry?.serving?.path_loss_db ??
                  telemetry?.ca?.path_loss_db ??
                  telemetry?.extra_rf?.path_loss_db ??
                  null;
                const parts: string[] = [];
                if (taDistanceM != null) {
                  parts.push(`TA ${taInfo.ta ?? '?'} · ${Math.round(taDistanceM)} m`);
                }
                if (pl != null) parts.push(`PL ${Math.round(Number(pl))} dB`);
                if (liveDiagTa?.beam_massive_mimo && liveDiagTa.beam_ports) {
                  parts.push(`mMIMO ${liveDiagTa.beam_ports}P`);
                }
                if (parts.length) return parts.join(' · ');
                return refCoords
                  ? `${telemetry?.serving?.operator || 'All ops'} · ${telemetry?.serving?.band || 'any band'}${userLoc ? ' · GPS' : ' · saved antenna'}`
                  : 'Set location to estimate';
              })()}
            />
            <CardContent sx={{ maxHeight: 540, overflowY: 'auto' }}>
              {!refCoords ? (
                <Stack spacing={1.5}>
                  <Typography variant="body2" color="text.secondary">
                    Click &ldquo;My Location&rdquo; or right-click the map to automatically estimate your serving tower.
                  </Typography>
                  <Button
                    variant="contained"
                    size="small"
                    startIcon={<MyLocationRoundedIcon />}
                    onClick={handleLocateMe}
                    disabled={locating}
                  >
                    {locating ? 'Locating...' : 'Use My Location'}
                  </Button>
                </Stack>
              ) : !localTowers.length ? (
                <Typography variant="body2" color="text.secondary">
                  {localMeta ? t('anatel.noTowers') : 'Sync the Anatel database locally first.'}
                </Typography>
              ) : (
                <Stack spacing={1}>
                  {localTowers.map((tw, i) => (
                    <Box
                      key={`${tw.station_id}-${i}`}
                      onClick={() => focusEstimatedTower(tw)}
                      sx={{
                        p: 1.25,
                        borderRadius: 3,
                        bgcolor: theme.m3.surfaceContainer,
                        border: `1px solid ${
                          i === 0
                            ? `${SEI_ACCENT_HEX}88`
                            : i <= 2 && tw.confidence !== 'high' && (tw.probability_pct ?? 0) >= 15
                            ? 'rgba(14,165,233,0.45)'
                            : tw.is_sei
                            ? `${SEI_ACCENT_HEX}44`
                            : 'transparent'
                        }`,
                        cursor: 'pointer',
                        transition: 'border-color 0.15s',
                        '&:hover': { borderColor: theme.palette.primary.main },
                      }}
                    >
                      <Stack direction="row" justifyContent="space-between" alignItems="center" spacing={0.5}>
                        <Stack direction="row" spacing={0.75} alignItems="center" sx={{ minWidth: 0 }}>
                          <Box
                            sx={{
                              width: 8,
                              height: 8,
                              borderRadius: '50%',
                              bgcolor: entityColorHex(tw.entity),
                              flexShrink: 0,
                            }}
                          />
                          <Typography variant="body2" fontWeight={600} noWrap>
                            #{i + 1} {tw.entity}
                          </Typography>
                          {tw.is_sei && (
                            <Chip
                              size="small"
                              label={tw.sei_upgrade ? 'SEI+' : 'SEI'}
                              sx={{
                                height: 18,
                                fontSize: 10,
                                bgcolor: `${SEI_ACCENT_HEX}25`,
                                color: SEI_ACCENT_HEX,
                              }}
                            />
                          )}
                        </Stack>
                        <Stack direction="row" spacing={0.5} flexShrink={0} alignItems="center">
                          {tw.probability_pct != null && (
                            <Chip
                              size="small"
                              label={`${tw.probability_pct}%`}
                              color={i === 0 ? (tw.confidence === 'high' ? 'success' : 'warning') : 'default'}
                              sx={{ height: 20, fontSize: 11, fontWeight: 700, fontFamily: theme.m3.monoFont }}
                            />
                          )}
                          <Chip size="small" label={`${tw.distance_km} km`} sx={{ height: 20, fontSize: 10 }} />
                          <Chip size="small" variant="outlined" label={`${tw.bearing_from_user}°`} sx={{ height: 20, fontSize: 10 }} />
                        </Stack>
                      </Stack>
                      <Typography
                        variant="caption"
                        color="text.secondary"
                        sx={{ fontFamily: theme.m3.monoFont, display: 'block', mt: 0.5 }}
                      >
                        {siteDisplayId({
                          station_id: Number(tw.station_id),
                          is_sei: tw.is_sei,
                          sei_upgrade: tw.sei_upgrade,
                          indicative_name: tw.indicative_name,
                          sei_protocol: tw.sei_protocol,
                        })}{' '}
                        · {tw.city}/{tw.uf} · {tw.bands_text}
                      </Typography>
                      {tw.reasons && tw.reasons.length > 0 && (
                        <Stack direction="row" spacing={0.5} flexWrap="wrap" useFlexGap sx={{ mt: 0.6 }}>
                          {tw.reasons.map((rs, ri) => (
                            <Chip
                              key={ri}
                              size="small"
                              variant="outlined"
                              label={rs}
                              sx={{ height: 18, fontSize: 10, fontFamily: theme.m3.monoFont }}
                            />
                          ))}
                        </Stack>
                      )}
                    </Box>
                  ))}
                </Stack>
              )}
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      <Dialog open={reattachDialogOpen} onClose={() => setReattachDialogOpen(false)} maxWidth="xs" fullWidth>
        <DialogTitle>Get absolute Timing Advance?</DialogTitle>
        <DialogContent>
          <DialogContentText>
            This will cycle the cellular radio (<code>AT+CFUN=4 → 1</code>) to force a fresh network reattach and
            capture the absolute Timing Advance (<code>0x9006</code> / <code>0x9581</code>) from MediaTek diag.
          </DialogContentText>
          <DialogContentText sx={{ mt: 1.25, color: 'warning.main', fontWeight: 500 }}>
            Your mobile internet connection will briefly drop for a few seconds.
          </DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setReattachDialogOpen(false)}>Cancel</Button>
          <Button variant="contained" color="warning" onClick={handleForceGetTaNow} startIcon={<RadarRoundedIcon />}>
            Reattach &amp; Get TA
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog open={httpsDialogOpen} onClose={() => setHttpsDialogOpen(false)} maxWidth="xs" fullWidth>
        <DialogTitle>Switch to HTTPS for auto geolocation?</DialogTitle>
        <DialogContent>
          <DialogContentText>
            Browsers block automatic GPS location on plain HTTP (<code>{window.location.origin}</code>). Your NX620v
            already supports HTTPS — switching lets the map automatically detect your location.
          </DialogContentText>
          <DialogContentText sx={{ mt: 1.25, fontSize: 13 }}>
            You can also long-press (mobile) or right-click (desktop) the map anytime to set your position manually.
          </DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setHttpsDialogOpen(false)}>Not now</Button>
          <Button
            variant="contained"
            startIcon={<MyLocationRoundedIcon />}
            onClick={() => {
              const target = `https://${window.location.host}${window.location.pathname}${window.location.search}${window.location.hash}`;
              window.location.href = target;
            }}
          >
            Go to HTTPS
          </Button>
        </DialogActions>
      </Dialog>
    </Stack>
  );
};
