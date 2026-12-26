import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Autocomplete,
  Box,
  Button,
  Card,
  CardContent,
  CardHeader,
  Checkbox,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  FormControl,
  FormControlLabel,
  Grid2 as Grid,
  IconButton,
  InputLabel,
  LinearProgress,
  Link,
  MenuItem,
  Select,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Tooltip,
  Typography,
  useTheme,
} from '@mui/material';
import SpeedRoundedIcon from '@mui/icons-material/SpeedRounded';
import CellTowerRoundedIcon from '@mui/icons-material/CellTowerRounded';
import WifiRoundedIcon from '@mui/icons-material/WifiRounded';
import PlayArrowRoundedIcon from '@mui/icons-material/PlayArrowRounded';
import StopRoundedIcon from '@mui/icons-material/StopRounded';
import RefreshRoundedIcon from '@mui/icons-material/RefreshRounded';
import CloudDownloadRoundedIcon from '@mui/icons-material/CloudDownloadRounded';
import DeleteOutlineRoundedIcon from '@mui/icons-material/DeleteOutlineRounded';
import OpenInNewRoundedIcon from '@mui/icons-material/OpenInNewRounded';
import FileDownloadRoundedIcon from '@mui/icons-material/FileDownloadRounded';
import EditRoundedIcon from '@mui/icons-material/EditRounded';
import SyncRoundedIcon from '@mui/icons-material/SyncRounded';
import BoltRoundedIcon from '@mui/icons-material/BoltRounded';
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  Filler,
  Legend,
  Tooltip as ChartTooltip,
} from 'chart.js';
import { Line } from 'react-chartjs-2';
import { useTranslation } from 'react-i18next';
import { apiFetch, getUiPin } from '../api/client';
import { useApp } from '../context/AppContext';
import type {
  OoklaServerItem,
  SpeedtestActiveState,
  SpeedtestCurvePoint,
  SpeedtestRunRecord,
  SpeedtestStatusData,
} from '../types/api';
import { fmtBytes } from '../utils/format';

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, Filler, Legend, ChartTooltip);

interface LiveView {
  phase: string;
  pingMs: number | null;
  jitterMs: number | null;
  dlMbps: number | null;
  ulMbps: number | null;
  dlLatencyIqm: number | null;
  ulLatencyIqm: number | null;
  dlBytes: number;
  ulBytes: number;
  progress: number;
  dlCurve: SpeedtestCurvePoint[];
  ulCurve: SpeedtestCurvePoint[];
  serverLabel: string;
  isp: string;
  iface: string;
  error: string;
  savedRun: SpeedtestRunRecord | null;
}

const EMPTY_LIVE: LiveView = {
  phase: '',
  pingMs: null,
  jitterMs: null,
  dlMbps: null,
  ulMbps: null,
  dlLatencyIqm: null,
  ulLatencyIqm: null,
  dlBytes: 0,
  ulBytes: 0,
  progress: 0,
  dlCurve: [],
  ulCurve: [],
  serverLabel: '',
  isp: '',
  iface: '',
  error: '',
  savedRun: null,
};

function fmtNum(v: number | null | undefined, digits = 1): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '—';
  return Number(v).toFixed(digits);
}

function fmtDateTime(ts: number): string {
  try {
    return new Date(ts * 1000).toLocaleString(undefined, {
      day: '2-digit',
      month: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    });
  } catch {
    return String(ts);
  }
}

const CurveChart: React.FC<{
  dlCurve: SpeedtestCurvePoint[];
  ulCurve: SpeedtestCurvePoint[];
  dlLabel: string;
  ulLabel: string;
  useInstant?: boolean;
}> = ({ dlCurve, ulCurve, dlLabel, ulLabel, useInstant = false }) => {
  const theme = useTheme();
  const maxLen = Math.max(dlCurve.length, ulCurve.length, 2);

  const data = useMemo(() => {
    const labels = Array.from({ length: maxLen }, (_, idx) => {
      const pt = dlCurve[idx] || ulCurve[idx];
      if (pt && typeof pt.elapsed_ms === 'number') {
        return `${(pt.elapsed_ms / 1000).toFixed(1)}s`;
      }
      return `${idx + 1}`;
    });
    const dlVals = dlCurve.map((p) => (useInstant && p.instant_mbps != null ? p.instant_mbps : p.mbps));
    const ulVals = ulCurve.map((p) => (useInstant && p.instant_mbps != null ? p.instant_mbps : p.mbps));
    return {
      labels,
      datasets: [
        {
          label: dlLabel,
          data: dlVals,
          borderColor: theme.palette.primary.main,
          backgroundColor: `${theme.palette.primary.main}22`,
          fill: true,
          tension: 0.28,
          pointRadius: 0,
          borderWidth: 2,
        },
        {
          label: ulLabel,
          data: ulVals,
          borderColor: theme.palette.secondary.main,
          backgroundColor: `${theme.palette.secondary.main}1f`,
          fill: true,
          tension: 0.28,
          pointRadius: 0,
          borderWidth: 2,
        },
      ],
    };
  }, [dlCurve, ulCurve, maxLen, dlLabel, ulLabel, useInstant, theme.palette.primary.main, theme.palette.secondary.main]);

  const options = useMemo(
    () => ({
      responsive: true,
      maintainAspectRatio: false,
      animation: { duration: 0 },
      interaction: { mode: 'index' as const, intersect: false },
      plugins: {
        legend: {
          display: true,
          position: 'top' as const,
          labels: { color: theme.palette.text.secondary, boxWidth: 12, font: { size: 11 } },
        },
      },
      scales: {
        x: {
          ticks: { color: theme.palette.text.secondary, maxTicksLimit: 8, font: { size: 10 } },
          grid: { color: `${theme.palette.divider}44` },
        },
        y: {
          beginAtZero: true,
          ticks: { color: theme.palette.text.secondary, font: { size: 10 } },
          grid: { color: `${theme.palette.divider}55` },
          title: { display: true, text: 'Mbps', color: theme.palette.text.secondary, font: { size: 10 } },
        },
      },
    }),
    [theme.palette.text.secondary, theme.palette.divider]
  );

  return (
    <Box sx={{ height: 185, width: '100%' }}>
      <Line data={data} options={options} />
    </Box>
  );
};

export const SpeedtestPage: React.FC = () => {
  const { t } = useTranslation();
  const theme = useTheme();
  const { telemetry, notify, confirmDanger } = useApp();

  const [status, setStatus] = useState<SpeedtestStatusData | null>(null);
  const [installing, setInstalling] = useState(false);
  const [syncingCsv, setSyncingCsv] = useState(false);

  // Active run kind tracking
  const [runningKind, setRunningKind] = useState<'wan' | 'lan' | null>(null);

  // WAN controls & live state
  const [servers, setServers] = useState<OoklaServerItem[]>([]);
  const [serversLoading, setServersLoading] = useState(false);
  const [serverQuery, setServerQuery] = useState('');
  const [selectedServer, setSelectedServer] = useState<OoklaServerItem | null>(null);
  const [wanNote, setWanNote] = useState('');
  const [wanLive, setWanLive] = useState<LiveView>(EMPTY_LIVE);

  // LAN controls & live state
  const [lanIface, setLanIface] = useState<'rai0' | 'ra0'>('rai0');
  const [lanMode, setLanMode] = useState<'both' | 'dl' | 'ul'>('both');
  const [lanSecs, setLanSecs] = useState<number>(8);
  const [lanStreams, setLanStreams] = useState<number>(8);
  const [lanNote, setLanNote] = useState('');
  const [lanLive, setLanLive] = useState<LiveView>(EMPTY_LIVE);

  // History state
  const [historyFilter, setHistoryFilter] = useState<'all' | 'wan' | 'lan'>('all');
  const [historyRuns, setHistoryRuns] = useState<SpeedtestRunRecord[]>([]);
  const [noteDialog, setNoteDialog] = useState<{ id: number; note: string } | null>(null);

  const searchTimerRef = useRef<number | null>(null);

  const loadHistory = useCallback(
    async (filterVal: 'all' | 'wan' | 'lan' = historyFilter) => {
      try {
        const qs = filterVal === 'all' ? '' : `?kind=${filterVal}`;
        const res = await apiFetch<{ runs: SpeedtestRunRecord[] }>(`/api/speedtest/history${qs}`);
        setHistoryRuns(res.runs || []);
      } catch (e) {
        notify((e as Error).message, 'error');
      }
    },
    [historyFilter, notify]
  );

  const loadStatus = useCallback(async () => {
    try {
      const st = await apiFetch<SpeedtestStatusData>('/api/speedtest/status');
      setStatus(st);
      if (st.running && st.active) {
        setRunningKind(st.active.kind);
      } else {
        setRunningKind(null);
      }
      return st;
    } catch (e) {
      notify((e as Error).message, 'error');
      return null;
    }
  }, [notify]);

  const fetchServers = useCallback(
    async (q = '', refresh = false) => {
      setServersLoading(true);
      try {
        const params = new URLSearchParams();
        if (q.trim()) params.set('q', q.trim());
        if (refresh) params.set('refresh', 'true');
        params.set('limit', '40');
        const res = await apiFetch<{ servers: OoklaServerItem[]; catalog_count?: number }>(
          `/api/speedtest/servers?${params.toString()}`
        );
        setServers(res.servers || []);
        if (typeof res.catalog_count === 'number') {
          setStatus((prev) => (prev ? { ...prev, csv_catalog_count: res.catalog_count! } : prev));
        }
      } catch (e) {
        notify((e as Error).message, 'error');
      } finally {
        setServersLoading(false);
      }
    },
    [notify]
  );

  // Initial load
  useEffect(() => {
    let alive = true;
    (async () => {
      const st = await loadStatus();
      if (!alive) return;
      await loadHistory('all');
      if (st?.installed && st?.eula_accepted) {
        fetchServers('', false);
      }
    })();
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Reload history when filter changes
  useEffect(() => {
    loadHistory(historyFilter);
  }, [historyFilter, loadHistory]);

  // Debounced server autocomplete search
  useEffect(() => {
    if (!status?.installed || !status?.eula_accepted) return;
    if (searchTimerRef.current) window.clearTimeout(searchTimerRef.current);
    searchTimerRef.current = window.setTimeout(() => {
      fetchServers(serverQuery, false);
    }, 280);
    return () => {
      if (searchTimerRef.current) window.clearTimeout(searchTimerRef.current);
    };
  }, [serverQuery, status?.installed, status?.eula_accepted, fetchServers]);

  // Hydrate live view from active snapshot
  const applySnapshot = useCallback((snap: SpeedtestActiveState) => {
    const setter = snap.kind === 'wan' ? setWanLive : setLanLive;
    const dlLast = snap.dl_curve[snap.dl_curve.length - 1];
    const ulLast = snap.ul_curve[snap.ul_curve.length - 1];
    const srv = snap.meta?.server || {};
    const srvLabel = srv.name ? `${srv.name}${srv.location ? ` (${srv.location})` : ''}` : '';
    setter({
      phase: snap.phase || '',
      pingMs: snap.ping?.latency_ms ?? null,
      jitterMs: snap.ping?.jitter_ms ?? null,
      dlMbps: dlLast?.mbps ?? snap.saved_run?.dl_mbps ?? null,
      ulMbps: ulLast?.mbps ?? snap.saved_run?.ul_mbps ?? null,
      dlLatencyIqm: dlLast?.latency_iqm ?? snap.saved_run?.dl_latency_ms ?? null,
      ulLatencyIqm: ulLast?.latency_iqm ?? snap.saved_run?.ul_latency_ms ?? null,
      dlBytes: 0,
      ulBytes: 0,
      progress: snap.status === 'done' ? 1 : dlLast?.progress ?? ulLast?.progress ?? 0,
      dlCurve: snap.dl_curve || [],
      ulCurve: snap.ul_curve || [],
      serverLabel: srvLabel,
      isp: snap.meta?.isp || '',
      iface: snap.meta?.iface || '',
      error: snap.error || '',
      savedRun: snap.saved_run || null,
    });
    setRunningKind(snap.status === 'running' ? snap.kind : null);
  }, []);

  // SSE stream subscription
  useEffect(() => {
    const pin = getUiPin();
    const url = pin ? `/api/speedtest/stream?pin=${encodeURIComponent(pin)}` : '/api/speedtest/stream';
    const es = new EventSource(url);

    es.onmessage = (msg) => {
      if (!msg.data) return;
      let ev: any;
      try {
        ev = JSON.parse(msg.data);
      } catch {
        return;
      }

      if (ev.type === 'snapshot' && ev.state) {
        applySnapshot(ev.state);
        return;
      }

      const kind: 'wan' | 'lan' | undefined = ev.kind;
      if (!kind) return;
      const setter = kind === 'wan' ? setWanLive : setLanLive;

      if (ev.type === 'run_started') {
        setRunningKind(kind);
        setter({ ...EMPTY_LIVE, phase: 'preparing' });
      } else if (ev.type === 'phase') {
        setter((prev) => ({
          ...prev,
          phase: ev.phase || prev.phase,
          iface: ev.iface || prev.iface,
        }));
      } else if (ev.type === 'start') {
        const srv = ev.server || {};
        const srvLabel = srv.name
          ? `${srv.name}${srv.location ? ` · ${srv.location}` : ''}${srv.id ? ` (#${srv.id})` : ''}`
          : '';
        setter((prev) => ({
          ...prev,
          phase: 'ping',
          isp: ev.isp || prev.isp,
          iface: ev.interface || prev.iface,
          serverLabel: srvLabel || prev.serverLabel,
        }));
      } else if (ev.type === 'ping') {
        setter((prev) => ({
          ...prev,
          phase: 'ping',
          pingMs: ev.latency_ms ?? prev.pingMs,
          jitterMs: ev.jitter_ms ?? prev.jitterMs,
          progress: ev.progress ?? prev.progress,
        }));
      } else if (ev.type === 'download') {
        setter((prev) => ({
          ...prev,
          phase: 'download',
          dlMbps: ev.mbps ?? prev.dlMbps,
          dlBytes: ev.bytes ?? prev.dlBytes,
          dlLatencyIqm: ev.latency_iqm ?? prev.dlLatencyIqm,
          progress: ev.progress ?? prev.progress,
          dlCurve: [
            ...prev.dlCurve,
            {
              mbps: ev.mbps ?? 0,
              instant_mbps: ev.instant_mbps,
              elapsed_ms: ev.elapsed_ms ?? prev.dlCurve.length * 250,
              progress: ev.progress,
              latency_iqm: ev.latency_iqm,
            },
          ],
        }));
      } else if (ev.type === 'upload') {
        setter((prev) => ({
          ...prev,
          phase: 'upload',
          ulMbps: ev.mbps ?? prev.ulMbps,
          ulBytes: ev.bytes ?? prev.ulBytes,
          ulLatencyIqm: ev.latency_iqm ?? prev.ulLatencyIqm,
          progress: ev.progress ?? prev.progress,
          ulCurve: [
            ...prev.ulCurve,
            {
              mbps: ev.mbps ?? 0,
              instant_mbps: ev.instant_mbps,
              elapsed_ms: ev.elapsed_ms ?? prev.ulCurve.length * 250,
              progress: ev.progress,
              latency_iqm: ev.latency_iqm,
            },
          ],
        }));
      } else if (ev.type === 'done') {
        const saved: SpeedtestRunRecord | null = ev.saved_run || null;
        setRunningKind(null);
        setter((prev) => ({
          ...prev,
          phase: 'done',
          progress: 1,
          pingMs: saved?.ping_ms ?? prev.pingMs,
          jitterMs: saved?.jitter_ms ?? prev.jitterMs,
          dlMbps: saved?.dl_mbps ?? prev.dlMbps,
          ulMbps: saved?.ul_mbps ?? prev.ulMbps,
          dlLatencyIqm: saved?.dl_latency_ms ?? prev.dlLatencyIqm,
          ulLatencyIqm: saved?.ul_latency_ms ?? prev.ulLatencyIqm,
          savedRun: saved,
          error: '',
        }));
        notify(t('speedtest.runCompleted'), 'success');
        loadHistory();
      } else if (ev.type === 'cancelled') {
        setRunningKind(null);
        setter((prev) => ({ ...prev, phase: 'cancelled', error: '' }));
        notify(t('speedtest.runCancelled'), 'info');
      } else if (ev.type === 'error') {
        setRunningKind(null);
        setter((prev) => ({ ...prev, phase: 'error', error: ev.error || 'Error' }));
        notify(ev.error || 'Speedtest error', 'error');
      }
    };

    return () => {
      es.close();
    };
  }, [applySnapshot, loadHistory, notify, t]);

  const handleToggleEula = async (checked: boolean) => {
    try {
      await apiFetch('/api/speedtest/eula', {
        method: 'POST',
        body: JSON.stringify({ accepted: checked }),
      });
      setStatus((prev) => (prev ? { ...prev, eula_accepted: checked } : prev));
      if (checked && status?.installed) {
        fetchServers('', false);
      }
    } catch (e) {
      notify((e as Error).message, 'error');
    }
  };

  const handleInstall = async (force = false) => {
    setInstalling(true);
    try {
      const st = await apiFetch<SpeedtestStatusData>('/api/speedtest/install', {
        method: 'POST',
        body: JSON.stringify({ force }),
      });
      setStatus((prev) => ({ ...(prev || st), ...st }));
      notify(t('speedtest.installSuccess'), 'success');
      if (st.eula_accepted || status?.eula_accepted) {
        fetchServers('', true);
      }
    } catch (e) {
      notify((e as Error).message, 'error');
    } finally {
      setInstalling(false);
    }
  };

  const handleUninstall = () => {
    confirmDanger('Remover /data/nx620v/speedtest e cacert.pem do roteador?', async () => {
      try {
        const st = await apiFetch<SpeedtestStatusData>('/api/speedtest/install', { method: 'DELETE' });
        setStatus((prev) => ({ ...(prev || st), ...st }));
        setServers([]);
        notify(t('speedtest.uninstallSuccess'), 'info');
      } catch (e) {
        notify((e as Error).message, 'error');
      }
    });
  };

  const handleSyncCsv = async () => {
    setSyncingCsv(true);
    try {
      const r = await apiFetch<{ count: number }>('/api/speedtest/servers/sync', {
        method: 'POST',
        body: JSON.stringify({ force: true }),
      });
      setStatus((prev) => (prev ? { ...prev, csv_catalog_count: r.count } : prev));
      notify(t('speedtest.catalogSynced', { count: r.count }), 'success');
      fetchServers(serverQuery, false);
    } catch (e) {
      notify((e as Error).message, 'error');
    } finally {
      setSyncingCsv(false);
    }
  };

  const handleStartWan = async () => {
    try {
      setWanLive({ ...EMPTY_LIVE, phase: 'preparing' });
      setRunningKind('wan');
      await apiFetch('/api/speedtest/wan/start', {
        method: 'POST',
        body: JSON.stringify({
          server_id: selectedServer?.id ?? null,
          iface: '',
          note: wanNote.trim(),
        }),
      });
    } catch (e) {
      setRunningKind(null);
      setWanLive((prev) => ({ ...prev, phase: 'error', error: (e as Error).message }));
      notify((e as Error).message, 'error');
    }
  };

  const handleStartLan = async () => {
    try {
      setLanLive({ ...EMPTY_LIVE, phase: 'preparing' });
      setRunningKind('lan');
      await apiFetch('/api/speedtest/lan/start', {
        method: 'POST',
        body: JSON.stringify({
          duration_secs: lanSecs,
          streams: lanStreams,
          mode: lanMode,
          iface: lanIface,
          note: lanNote.trim(),
        }),
      });
    } catch (e) {
      setRunningKind(null);
      setLanLive((prev) => ({ ...prev, phase: 'error', error: (e as Error).message }));
      notify((e as Error).message, 'error');
    }
  };

  const handleCancel = async () => {
    try {
      await apiFetch('/api/speedtest/cancel', { method: 'POST' });
    } catch (e) {
      notify((e as Error).message, 'error');
    }
  };

  const handleExport = (fmt: 'csv' | 'json') => {
    const params = new URLSearchParams({ format: fmt });
    if (historyFilter !== 'all') params.set('kind', historyFilter);
    const pin = getUiPin();
    if (pin) params.set('pin', pin);
    window.open(`/api/speedtest/history/export?${params.toString()}`, '_blank');
  };

  const handleClearHistory = () => {
    confirmDanger(t('speedtest.clearHistoryConfirm'), async () => {
      try {
        const qs = historyFilter === 'all' ? '' : `?kind=${historyFilter}`;
        await apiFetch(`/api/speedtest/history${qs}`, { method: 'DELETE' });
        await loadHistory(historyFilter);
      } catch (e) {
        notify((e as Error).message, 'error');
      }
    });
  };

  const handleDeleteRun = async (id: number) => {
    try {
      await apiFetch(`/api/speedtest/history/${id}`, { method: 'DELETE' });
      setHistoryRuns((prev) => prev.filter((r) => r.id !== id));
    } catch (e) {
      notify((e as Error).message, 'error');
    }
  };

  const handleSaveNote = async () => {
    if (!noteDialog) return;
    try {
      await apiFetch(`/api/speedtest/history/${noteDialog.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ note: noteDialog.note }),
      });
      setHistoryRuns((prev) => prev.map((r) => (r.id === noteDialog.id ? { ...r, note: noteDialog.note } : r)));
      setNoteDialog(null);
    } catch (e) {
      notify((e as Error).message, 'error');
    }
  };

  const phaseLabel = (p: string) => {
    switch (p) {
      case 'preparing':
        return t('speedtest.phasePreparing');
      case 'ping':
        return t('speedtest.phasePing');
      case 'download':
        return t('speedtest.phaseDownload');
      case 'upload':
        return t('speedtest.phaseUpload');
      case 'done':
        return t('speedtest.phaseDone');
      case 'cancelled':
        return t('speedtest.phaseCancelled');
      case 'error':
        return t('speedtest.phaseError');
      default:
        return '';
    }
  };

  // Live telemetry summary chips
  const serving = telemetry?.serving;
  const ca = telemetry?.ca;
  const sysM = telemetry?.system;
  const fan = telemetry?.fan;
  const wanResult = wanLive.savedRun?.result;
  const lanResult = lanLive.savedRun?.result;

  const canRunWan = Boolean(status?.installed && status?.eula_accepted && !runningKind && !installing);
  const canRunLan = Boolean(!runningKind);

  return (
    <Stack spacing={2}>
      {/* Header & Live Hardware/RF Context */}
      <Card variant="outlined">
        <CardContent sx={{ py: 1.5, '&:last-child': { pb: 1.5 } }}>
          <Stack direction={{ xs: 'column', md: 'row' }} justifyContent="space-between" alignItems={{ md: 'center' }} spacing={1.25}>
            <Box>
              <Stack direction="row" spacing={1} alignItems="center">
                <SpeedRoundedIcon color="primary" />
                <Typography variant="h6" sx={{ fontWeight: 700 }}>
                  {t('speedtest.title')}
                </Typography>
                {runningKind && (
                  <Chip
                    size="small"
                    color="warning"
                    icon={<BoltRoundedIcon />}
                    label={`CPU 2 GHz + Fan TURBO (${runningKind.toUpperCase()})`}
                  />
                )}
              </Stack>
              <Typography variant="body2" color="text.secondary">
                {t('speedtest.boostBanner')}
              </Typography>
            </Box>
            <Stack direction="row" spacing={0.75} flexWrap="wrap" useFlexGap>
              {serving?.rat_name && <Chip size="small" color="primary" variant="outlined" label={serving.rat_name} />}
              {(ca?.combo || serving?.band) && (
                <Chip
                  size="small"
                  variant="outlined"
                  label={`${ca?.combo || serving?.band}${ca?.total_dl_bw_mhz ? ` (${ca.total_dl_bw_mhz} MHz)` : ''}`}
                />
              )}
              {serving?.rsrp != null && (
                <Chip size="small" variant="outlined" label={`RSRP ${serving.rsrp} · SINR ${serving.sinr ?? '—'}`} />
              )}
              {(status?.wan_iface || telemetry?.wan_iface) && (
                <Chip size="small" variant="outlined" label={`WAN ${status?.wan_iface || telemetry?.wan_iface}`} />
              )}
              {sysM?.cpu_gov && (
                <Chip
                  size="small"
                  variant="outlined"
                  label={`CPU ${sysM.cpu_gov}${sysM.cpu_mhz ? ` ${Math.round(sysM.cpu_mhz)} MHz` : ''}`}
                />
              )}
              {fan && (
                <Chip
                  size="small"
                  variant="outlined"
                  label={`Fan ${fan.gear_name}${fan.rpm ? ` · ${fan.rpm} RPM` : ''}${fan.peak_temp != null ? ` · ${fan.peak_temp.toFixed(0)}°C` : ''}`}
                />
              )}
            </Stack>
          </Stack>
        </CardContent>
      </Card>

      {/* Main 2-Block Grid: WAN (Quectel Ookla) + LAN (Wi-Fi nx_speedd) */}
      <Grid container spacing={2} alignItems="stretch">
        {/* ==================== BLOCO 1: WAN QUECTEL (OOKLA CLI) ==================== */}
        <Grid size={{ xs: 12, lg: 6 }}>
          <Card variant="outlined" sx={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
            <CardHeader
              avatar={<CellTowerRoundedIcon color="primary" />}
              title={t('speedtest.wanTitle')}
              subheader={t('speedtest.wanSubtitle')}
              action={
                <Stack direction="row" spacing={0.75} alignItems="center">
                  {status && (
                    <Chip
                      size="small"
                      color={status.installed ? 'success' : 'default'}
                      label={
                        status.installed
                          ? t('speedtest.installed', { ver: status.version })
                          : t('speedtest.notInstalled')
                      }
                    />
                  )}
                  {status?.data_free_mb != null && (
                    <Chip size="small" variant="outlined" label={t('speedtest.dataFree', { mb: status.data_free_mb })} />
                  )}
                  {status?.installed && (
                    <Tooltip title={t('speedtest.uninstallBtn')}>
                      <span>
                        <IconButton size="small" disabled={!!runningKind || installing} onClick={handleUninstall}>
                          <DeleteOutlineRoundedIcon fontSize="small" />
                        </IconButton>
                      </span>
                    </Tooltip>
                  )}
                </Stack>
              }
            />
            <CardContent sx={{ pt: 0, flexGrow: 1, display: 'flex', flexDirection: 'column', gap: 1.75 }}>
              {/* Setup & EULA banner */}
              {(!status?.installed || !status?.eula_accepted) && (
                <Alert severity="info" variant="outlined">
                  <Typography variant="subtitle2" sx={{ fontWeight: 700, mb: 0.5 }}>
                    {t('speedtest.eulaTitle')}
                  </Typography>
                  <Typography variant="caption" display="block" sx={{ mb: 1 }}>
                    {t('speedtest.eulaText')}{' '}
                    <Link href="https://www.speedtest.net/about/eula" target="_blank" rel="noreferrer">
                      EULA
                    </Link>
                    {' · '}
                    <Link href="https://www.speedtest.net/about/terms" target="_blank" rel="noreferrer">
                      Terms
                    </Link>
                    {' · '}
                    <Link href="https://www.speedtest.net/about/privacy" target="_blank" rel="noreferrer">
                      Privacy
                    </Link>
                  </Typography>
                  <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} alignItems={{ sm: 'center' }} justifyContent="space-between">
                    <FormControlLabel
                      control={
                        <Checkbox
                          size="small"
                          checked={Boolean(status?.eula_accepted)}
                          onChange={(e) => handleToggleEula(e.target.checked)}
                        />
                      }
                      label={<Typography variant="caption">{t('speedtest.eulaCheck')}</Typography>}
                    />
                    <Button
                      size="small"
                      variant="contained"
                      disabled={installing || !status?.eula_accepted}
                      startIcon={installing ? <CircularProgress size={14} color="inherit" /> : <CloudDownloadRoundedIcon />}
                      onClick={() => handleInstall(false)}
                    >
                      {installing
                        ? t('speedtest.installing')
                        : status?.installed
                          ? t('speedtest.reinstallBtn')
                          : t('speedtest.installBtn')}
                    </Button>
                  </Stack>
                </Alert>
              )}

              {/* Server Autocomplete + Note + Actions */}
              <Stack spacing={1.25}>
                <Stack direction="row" spacing={1} alignItems="center">
                  <Autocomplete
                    fullWidth
                    size="small"
                    disabled={!status?.installed || !status?.eula_accepted || runningKind === 'wan'}
                    options={servers}
                    loading={serversLoading}
                    value={selectedServer}
                    onChange={(_, val) => setSelectedServer(val)}
                    inputValue={serverQuery}
                    onInputChange={(_, val, reason) => {
                      if (reason === 'input' || reason === 'clear') setServerQuery(val);
                    }}
                    filterOptions={(x) => x}
                    isOptionEqualToValue={(a, b) => a.id === b.id}
                    getOptionLabel={(opt) =>
                      `${opt.name} — ${opt.location}${opt.country ? `, ${opt.country}` : ''} (#${opt.id})`
                    }
                    renderOption={(props, opt) => (
                      <Box component="li" {...props} key={opt.id}>
                        <Stack direction="row" spacing={1} alignItems="center" justifyContent="space-between" sx={{ width: '100%' }}>
                          <Box sx={{ minWidth: 0 }}>
                            <Typography variant="body2" noWrap sx={{ fontWeight: 600 }}>
                              {opt.name}
                            </Typography>
                            <Typography variant="caption" color="text.secondary" noWrap display="block">
                              {opt.location}
                              {opt.country ? `, ${opt.country}` : ''} · #{opt.id}
                            </Typography>
                          </Box>
                          <Chip
                            size="small"
                            color={opt.source === 'nearby' ? 'primary' : 'default'}
                            variant="outlined"
                            label={opt.source === 'nearby' ? t('speedtest.serverNearby') : t('speedtest.serverCatalog')}
                          />
                        </Stack>
                      </Box>
                    )}
                    renderInput={(params) => (
                      <TextField
                        {...params}
                        label={t('speedtest.serverLabel')}
                        placeholder={t('speedtest.serverPlaceholder')}
                        slotProps={{
                          input: {
                            ...params.InputProps,
                            endAdornment: (
                              <>
                                {serversLoading ? <CircularProgress color="inherit" size={16} /> : null}
                                {params.InputProps.endAdornment}
                              </>
                            ),
                          },
                        }}
                      />
                    )}
                  />
                  <Tooltip title={t('speedtest.refreshServers')}>
                    <span>
                      <IconButton
                        size="small"
                        disabled={!status?.installed || !status?.eula_accepted || serversLoading || runningKind === 'wan'}
                        onClick={() => fetchServers(serverQuery, true)}
                      >
                        <RefreshRoundedIcon fontSize="small" />
                      </IconButton>
                    </span>
                  </Tooltip>
                  <Tooltip
                    title={
                      status?.csv_catalog_count
                        ? `${t('speedtest.syncCatalog')} (${t('speedtest.catalogCount', { count: status.csv_catalog_count })})`
                        : t('speedtest.syncCatalog')
                    }
                  >
                    <span>
                      <IconButton size="small" disabled={syncingCsv} onClick={handleSyncCsv}>
                        {syncingCsv ? <CircularProgress size={16} /> : <SyncRoundedIcon fontSize="small" />}
                      </IconButton>
                    </span>
                  </Tooltip>
                </Stack>

                <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} alignItems={{ sm: 'center' }}>
                  <TextField
                    size="small"
                    fullWidth
                    label={t('speedtest.noteLabel')}
                    placeholder={t('speedtest.notePlaceholderWan')}
                    value={wanNote}
                    disabled={runningKind === 'wan'}
                    onChange={(e) => setWanNote(e.target.value)}
                  />
                  {runningKind === 'wan' ? (
                    <Button
                      variant="contained"
                      color="error"
                      startIcon={<StopRoundedIcon />}
                      onClick={handleCancel}
                      sx={{ minWidth: 148, whiteSpace: 'nowrap' }}
                    >
                      {t('speedtest.cancelBtn')}
                    </Button>
                  ) : (
                    <Button
                      variant="contained"
                      disabled={!canRunWan}
                      startIcon={<PlayArrowRoundedIcon />}
                      onClick={handleStartWan}
                      sx={{ minWidth: 168, whiteSpace: 'nowrap' }}
                    >
                      {t('speedtest.startWan')}
                    </Button>
                  )}
                </Stack>
              </Stack>

              {/* Progress bar */}
              {runningKind === 'wan' && (
                <Box>
                  <Stack direction="row" justifyContent="space-between" sx={{ mb: 0.5 }}>
                    <Typography variant="caption" color="primary" sx={{ fontWeight: 600 }}>
                      {phaseLabel(wanLive.phase)}
                    </Typography>
                    <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }}>
                      {wanLive.serverLabel || (wanLive.iface ? `WAN ${wanLive.iface}` : '')}
                    </Typography>
                  </Stack>
                  <LinearProgress
                    variant={wanLive.phase === 'preparing' ? 'indeterminate' : 'determinate'}
                    value={Math.min(100, Math.round((wanLive.progress || 0) * 100))}
                    sx={{ borderRadius: 1, height: 6 }}
                  />
                </Box>
              )}

              {wanLive.error && (
                <Alert severity="error" variant="outlined">
                  {wanLive.error}
                </Alert>
              )}

              {/* Live / Final Metric Tiles */}
              <Grid container spacing={1.25}>
                <Grid size={{ xs: 12, sm: 4 }}>
                  <Box
                    sx={{
                      p: 1.5,
                      borderRadius: 2,
                      bgcolor: theme.m3.surfaceContainerLow,
                      border: `1px solid ${theme.m3.outlineVariant}`,
                      height: '100%',
                    }}
                  >
                    <Typography variant="caption" color="text.secondary">
                      {t('speedtest.ping')}
                    </Typography>
                    <Typography variant="h5" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700 }}>
                      {fmtNum(wanLive.pingMs, 1)} <Typography component="span" variant="caption">ms</Typography>
                    </Typography>
                    <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }} display="block">
                      {t('speedtest.jitter')} {fmtNum(wanLive.jitterMs, 1)} ms
                      {wanLive.savedRun?.packet_loss != null ? ` · ${t('speedtest.packetLoss')} ${wanLive.savedRun.packet_loss}%` : ''}
                    </Typography>
                  </Box>
                </Grid>

                <Grid size={{ xs: 12, sm: 4 }}>
                  <Box
                    sx={{
                      p: 1.5,
                      borderRadius: 2,
                      bgcolor: theme.m3.primaryContainer,
                      color: theme.m3.onPrimaryContainer,
                      height: '100%',
                    }}
                  >
                    <Typography variant="caption" sx={{ opacity: 0.85 }}>
                      {t('speedtest.download')}
                    </Typography>
                    <Typography variant="h5" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700 }}>
                      {fmtNum(wanLive.dlMbps, 1)} <Typography component="span" variant="caption">Mbps</Typography>
                    </Typography>
                    <Typography variant="caption" sx={{ fontFamily: theme.m3.monoFont, opacity: 0.9 }} display="block">
                      {t('speedtest.loadedLatency')} {fmtNum(wanLive.dlLatencyIqm, 0)} ms
                      {wanResult?.download?.bytes ? ` · ${fmtBytes(wanResult.download.bytes)}` : wanLive.dlBytes ? ` · ${fmtBytes(wanLive.dlBytes)}` : ''}
                    </Typography>
                  </Box>
                </Grid>

                <Grid size={{ xs: 12, sm: 4 }}>
                  <Box
                    sx={{
                      p: 1.5,
                      borderRadius: 2,
                      bgcolor: theme.m3.tertiaryContainer,
                      color: theme.m3.onTertiaryContainer,
                      height: '100%',
                    }}
                  >
                    <Typography variant="caption" sx={{ opacity: 0.85 }}>
                      {t('speedtest.upload')}
                    </Typography>
                    <Typography variant="h5" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700 }}>
                      {fmtNum(wanLive.ulMbps, 1)} <Typography component="span" variant="caption">Mbps</Typography>
                    </Typography>
                    <Typography variant="caption" sx={{ fontFamily: theme.m3.monoFont, opacity: 0.9 }} display="block">
                      {t('speedtest.loadedLatency')} {fmtNum(wanLive.ulLatencyIqm, 0)} ms
                      {wanResult?.upload?.bytes ? ` · ${fmtBytes(wanResult.upload.bytes)}` : wanLive.ulBytes ? ` · ${fmtBytes(wanLive.ulBytes)}` : ''}
                    </Typography>
                  </Box>
                </Grid>
              </Grid>

              {/* Real-time Curve Chart */}
              <CurveChart
                dlCurve={wanLive.dlCurve}
                ulCurve={wanLive.ulCurve}
                dlLabel={t('speedtest.download')}
                ulLabel={t('speedtest.upload')}
              />

              {/* Correlated RF Snapshot + Official Ookla Result URL */}
              {wanLive.savedRun && (
                <Box
                  sx={{
                    p: 1.25,
                    borderRadius: 2,
                    bgcolor: theme.m3.surfaceContainerLow,
                    border: `1px solid ${theme.m3.outlineVariant}`,
                  }}
                >
                  <Stack direction="row" justifyContent="space-between" alignItems="center" flexWrap="wrap" gap={1} sx={{ mb: 0.75 }}>
                    <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 700 }}>
                      {t('speedtest.rfSnapshot')} · {wanLive.savedRun.isp || 'WAN'} ({wanLive.savedRun.iface})
                    </Typography>
                    {wanLive.savedRun.result_url && (
                      <Button
                        size="small"
                        variant="text"
                        endIcon={<OpenInNewRoundedIcon fontSize="small" />}
                        href={wanLive.savedRun.result_url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        {t('speedtest.openOoklaResult')}
                      </Button>
                    )}
                  </Stack>
                  <Stack direction="row" spacing={0.75} flexWrap="wrap" useFlexGap>
                    {wanLive.savedRun.server_name && (
                      <Chip
                        size="small"
                        label={`${wanLive.savedRun.server_name}${wanLive.savedRun.server_location ? ` (${wanLive.savedRun.server_location})` : ''}`}
                      />
                    )}
                    {wanLive.savedRun.rf_summary && <Chip size="small" variant="outlined" label={wanLive.savedRun.rf_summary} />}
                    {wanResult?.rf_snapshot?.cpu_busy_pct != null && (
                      <Chip size="small" variant="outlined" label={`CPU ${wanResult.rf_snapshot.cpu_busy_pct}%`} />
                    )}
                    {wanResult?.rf_snapshot?.peak_temp != null && (
                      <Chip size="small" variant="outlined" label={`Peak ${wanResult.rf_snapshot.peak_temp.toFixed(1)}°C`} />
                    )}
                  </Stack>
                </Box>
              )}
            </CardContent>
          </Card>
        </Grid>

        {/* ==================== BLOCO 2: LAN WI-FI (nx_speedd) ==================== */}
        <Grid size={{ xs: 12, lg: 6 }}>
          <Card variant="outlined" sx={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
            <CardHeader
              avatar={<WifiRoundedIcon color="secondary" />}
              title={t('speedtest.lanTitle')}
              subheader={t('speedtest.lanSubtitle')}
              action={<Chip size="small" variant="outlined" label="nx_speedd v3.2 · RAM" />}
            />
            <CardContent sx={{ pt: 0, flexGrow: 1, display: 'flex', flexDirection: 'column', gap: 1.75 }}>
              {/* Controls */}
              <Grid container spacing={1.25}>
                <Grid size={{ xs: 6, sm: 3 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('speedtest.ifaceLabel')}</InputLabel>
                    <Select
                      label={t('speedtest.ifaceLabel')}
                      value={lanIface}
                      disabled={runningKind === 'lan'}
                      onChange={(e) => setLanIface(e.target.value as 'rai0' | 'ra0')}
                    >
                      <MenuItem value="rai0">{t('speedtest.iface5g')}</MenuItem>
                      <MenuItem value="ra0">{t('speedtest.iface2g')}</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
                <Grid size={{ xs: 6, sm: 4 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('speedtest.direction')}</InputLabel>
                    <Select
                      label={t('speedtest.direction')}
                      value={lanMode}
                      disabled={runningKind === 'lan'}
                      onChange={(e) => setLanMode(e.target.value as 'both' | 'dl' | 'ul')}
                    >
                      <MenuItem value="both">{t('speedtest.dirBoth')}</MenuItem>
                      <MenuItem value="dl">{t('speedtest.dirDl')}</MenuItem>
                      <MenuItem value="ul">{t('speedtest.dirUl')}</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
                <Grid size={{ xs: 6, sm: 2.5 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('speedtest.duration')}</InputLabel>
                    <Select
                      label={t('speedtest.duration')}
                      value={lanSecs}
                      disabled={runningKind === 'lan'}
                      onChange={(e) => setLanSecs(Number(e.target.value))}
                    >
                      <MenuItem value={5}>5 s</MenuItem>
                      <MenuItem value={8}>8 s</MenuItem>
                      <MenuItem value={10}>10 s</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
                <Grid size={{ xs: 6, sm: 2.5 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('speedtest.streams')}</InputLabel>
                    <Select
                      label={t('speedtest.streams')}
                      value={lanStreams}
                      disabled={runningKind === 'lan'}
                      onChange={(e) => setLanStreams(Number(e.target.value))}
                    >
                      <MenuItem value={1}>1</MenuItem>
                      <MenuItem value={4}>4</MenuItem>
                      <MenuItem value={8}>8</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
              </Grid>

              <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} alignItems={{ sm: 'center' }}>
                <TextField
                  size="small"
                  fullWidth
                  label={t('speedtest.noteLabel')}
                  placeholder={t('speedtest.notePlaceholderLan')}
                  value={lanNote}
                  disabled={runningKind === 'lan'}
                  onChange={(e) => setLanNote(e.target.value)}
                />
                {runningKind === 'lan' ? (
                  <Button
                    variant="contained"
                    color="error"
                    startIcon={<StopRoundedIcon />}
                    onClick={handleCancel}
                    sx={{ minWidth: 148, whiteSpace: 'nowrap' }}
                  >
                    {t('speedtest.cancelBtn')}
                  </Button>
                ) : (
                  <Button
                    variant="contained"
                    color="secondary"
                    disabled={!canRunLan}
                    startIcon={<PlayArrowRoundedIcon />}
                    onClick={handleStartLan}
                    sx={{ minWidth: 168, whiteSpace: 'nowrap' }}
                  >
                    {t('speedtest.startLan')}
                  </Button>
                )}
              </Stack>

              {/* Progress bar */}
              {runningKind === 'lan' && (
                <Box>
                  <Stack direction="row" justifyContent="space-between" sx={{ mb: 0.5 }}>
                    <Typography variant="caption" color="secondary" sx={{ fontWeight: 600 }}>
                      {phaseLabel(lanLive.phase)}
                    </Typography>
                    <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }}>
                      {lanIface} · {lanStreams}× TCP · {lanSecs}s
                    </Typography>
                  </Stack>
                  <LinearProgress
                    color="secondary"
                    variant={lanLive.phase === 'preparing' ? 'indeterminate' : 'determinate'}
                    value={Math.min(100, Math.round((lanLive.progress || 0) * 100))}
                    sx={{ borderRadius: 1, height: 6 }}
                  />
                </Box>
              )}

              {lanLive.error && (
                <Alert severity="error" variant="outlined">
                  {lanLive.error}
                </Alert>
              )}

              {/* Live / Final Metric Tiles */}
              <Grid container spacing={1.25}>
                <Grid size={{ xs: 12, sm: 4 }}>
                  <Box
                    sx={{
                      p: 1.5,
                      borderRadius: 2,
                      bgcolor: theme.m3.surfaceContainerLow,
                      border: `1px solid ${theme.m3.outlineVariant}`,
                      height: '100%',
                    }}
                  >
                    <Typography variant="caption" color="text.secondary">
                      {t('speedtest.ping')} LAN
                    </Typography>
                    <Typography variant="h5" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700 }}>
                      {fmtNum(lanLive.pingMs, 2)} <Typography component="span" variant="caption">ms</Typography>
                    </Typography>
                    <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }} display="block">
                      {lanResult?.ping
                        ? `min ${lanResult.ping.min_ms} · max ${lanResult.ping.max_ms}`
                        : `${t('speedtest.jitter')} ${fmtNum(lanLive.jitterMs, 2)} ms`}
                    </Typography>
                  </Box>
                </Grid>

                <Grid size={{ xs: 12, sm: 4 }}>
                  <Box
                    sx={{
                      p: 1.5,
                      borderRadius: 2,
                      bgcolor: theme.m3.primaryContainer,
                      color: theme.m3.onPrimaryContainer,
                      height: '100%',
                    }}
                  >
                    <Typography variant="caption" sx={{ opacity: 0.85 }}>
                      {t('speedtest.download')} (NX→PC)
                    </Typography>
                    <Typography variant="h5" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700 }}>
                      {fmtNum(lanLive.dlMbps, 1)} <Typography component="span" variant="caption">Mbps</Typography>
                    </Typography>
                    <Typography variant="caption" sx={{ fontFamily: theme.m3.monoFont, opacity: 0.9 }} display="block">
                      {lanResult?.download
                        ? `PER ${lanResult.download.delta_tx_per_pct ?? '-'}% · ${lanResult.download.bytes_per_mpdu ?? '-'} B/MPDU · CPU ${lanResult.download.cpu_busy_pct ?? '-'}%`
                        : lanLive.dlBytes
                          ? fmtBytes(lanLive.dlBytes)
                          : '—'}
                    </Typography>
                  </Box>
                </Grid>

                <Grid size={{ xs: 12, sm: 4 }}>
                  <Box
                    sx={{
                      p: 1.5,
                      borderRadius: 2,
                      bgcolor: theme.m3.tertiaryContainer,
                      color: theme.m3.onTertiaryContainer,
                      height: '100%',
                    }}
                  >
                    <Typography variant="caption" sx={{ opacity: 0.85 }}>
                      {t('speedtest.upload')} (PC→NX)
                    </Typography>
                    <Typography variant="h5" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700 }}>
                      {fmtNum(lanLive.ulMbps, 1)} <Typography component="span" variant="caption">Mbps</Typography>
                    </Typography>
                    <Typography variant="caption" sx={{ fontFamily: theme.m3.monoFont, opacity: 0.9 }} display="block">
                      {lanResult?.upload
                        ? `RX PER ${lanResult.upload.delta_rx_per_pct ?? '-'}% · CPU ${lanResult.upload.cpu_busy_pct ?? '-'}% · ${lanResult.upload.temp_c ?? '-'}°C`
                        : lanLive.ulBytes
                          ? fmtBytes(lanLive.ulBytes)
                          : '—'}
                    </Typography>
                  </Box>
                </Grid>
              </Grid>

              {/* Real-time Curve Chart */}
              <CurveChart
                dlCurve={lanLive.dlCurve}
                ulCurve={lanLive.ulCurve}
                dlLabel={`${t('speedtest.download')} (NX→PC)`}
                ulLabel={`${t('speedtest.upload')} (PC→NX)`}
                useInstant
              />

              {/* Midpoint Wi-Fi client stainfo */}
              {Array.isArray(lanResult?.sta_clients) && lanResult.sta_clients.length > 0 && (
                <Box
                  sx={{
                    p: 1.25,
                    borderRadius: 2,
                    bgcolor: theme.m3.surfaceContainerLow,
                    border: `1px solid ${theme.m3.outlineVariant}`,
                  }}
                >
                  <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 700 }}>
                    {t('speedtest.staMidpoint')}:
                  </Typography>
                  {lanResult.sta_clients.map((c: any, idx: number) => (
                    <Typography key={idx} variant="caption" display="block" sx={{ fontFamily: theme.m3.monoFont, mt: 0.25 }}>
                      {c.mac} · {c.tx_bw}/{c.rx_bw} · MCS {c.tx_mcs}/{c.rx_mcs} · PHY {c.tx_phy_mbps}/{c.rx_phy_mbps} Mbps · RSSI{' '}
                      {c.rssi_chains}
                    </Typography>
                  ))}
                </Box>
              )}
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      {/* ==================== BLOCO 3: HISTÓRICO UNIFICADO (SQLite) ==================== */}
      <Card variant="outlined">
        <CardHeader
          title={t('speedtest.historyTitle')}
          action={
            <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
              <ToggleButtonGroup
                size="small"
                exclusive
                value={historyFilter}
                onChange={(_, val) => val && setHistoryFilter(val)}
              >
                <ToggleButton value="all">{t('speedtest.filterAll')}</ToggleButton>
                <ToggleButton value="wan">{t('speedtest.filterWan')}</ToggleButton>
                <ToggleButton value="lan">{t('speedtest.filterLan')}</ToggleButton>
              </ToggleButtonGroup>
              <Button size="small" variant="outlined" startIcon={<FileDownloadRoundedIcon />} onClick={() => handleExport('csv')}>
                {t('speedtest.exportCsv')}
              </Button>
              <Button size="small" variant="outlined" startIcon={<FileDownloadRoundedIcon />} onClick={() => handleExport('json')}>
                {t('speedtest.exportJson')}
              </Button>
              <Button
                size="small"
                color="error"
                variant="text"
                disabled={historyRuns.length === 0}
                onClick={handleClearHistory}
              >
                {t('speedtest.clearHistory')}
              </Button>
            </Stack>
          }
        />
        <Divider />
        <TableContainer sx={{ maxHeight: 420 }}>
          <Table size="small" stickyHeader>
            <TableHead>
              <TableRow>
                <TableCell>{t('speedtest.colTime')}</TableCell>
                <TableCell>{t('speedtest.colKind')}</TableCell>
                <TableCell align="right">{t('speedtest.colDl')}</TableCell>
                <TableCell align="right">{t('speedtest.colUl')}</TableCell>
                <TableCell align="right">{t('speedtest.colPing')}</TableCell>
                <TableCell>{t('speedtest.colTarget')}</TableCell>
                <TableCell>{t('speedtest.colRf')}</TableCell>
                <TableCell>{t('speedtest.colNote')}</TableCell>
                <TableCell align="right">{t('speedtest.colActions')}</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {historyRuns.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={9} align="center" sx={{ py: 3, color: 'text.secondary' }}>
                    {t('speedtest.noHistory')}
                  </TableCell>
                </TableRow>
              ) : (
                historyRuns.map((run) => (
                  <TableRow key={run.id} hover>
                    <TableCell sx={{ fontFamily: theme.m3.monoFont, fontSize: 12, whiteSpace: 'nowrap' }}>
                      {fmtDateTime(run.ts)}
                    </TableCell>
                    <TableCell>
                      <Chip
                        size="small"
                        color={run.kind === 'wan' ? 'primary' : 'secondary'}
                        label={run.kind.toUpperCase()}
                      />
                    </TableCell>
                    <TableCell align="right" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700, whiteSpace: 'nowrap' }}>
                      {run.dl_mbps != null ? `${run.dl_mbps.toFixed(1)} Mbps` : '—'}
                    </TableCell>
                    <TableCell align="right" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700, whiteSpace: 'nowrap' }}>
                      {run.ul_mbps != null ? `${run.ul_mbps.toFixed(1)} Mbps` : '—'}
                    </TableCell>
                    <TableCell align="right" sx={{ fontFamily: theme.m3.monoFont, fontSize: 12, whiteSpace: 'nowrap' }}>
                      {run.ping_ms != null ? `${run.ping_ms.toFixed(1)} ms` : '—'}
                      {run.jitter_ms != null ? ` / ${run.jitter_ms.toFixed(1)}` : ''}
                    </TableCell>
                    <TableCell sx={{ maxWidth: 220 }}>
                      <Typography variant="caption" display="block" noWrap sx={{ fontWeight: 600 }}>
                        {run.server_name || run.iface}
                      </Typography>
                      <Typography variant="caption" color="text.secondary" display="block" noWrap>
                        {run.server_location || run.isp}
                      </Typography>
                    </TableCell>
                    <TableCell sx={{ maxWidth: 230 }}>
                      <Typography variant="caption" sx={{ fontFamily: theme.m3.monoFont }} noWrap display="block">
                        {run.rf_summary || '—'}
                      </Typography>
                    </TableCell>
                    <TableCell sx={{ maxWidth: 180 }}>
                      <Typography variant="caption" noWrap display="block" title={run.note}>
                        {run.note || '—'}
                      </Typography>
                    </TableCell>
                    <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                      {run.result_url && (
                        <Tooltip title={t('speedtest.openOoklaResult')}>
                          <IconButton size="small" component="a" href={run.result_url} target="_blank" rel="noreferrer">
                            <OpenInNewRoundedIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                      )}
                      <Tooltip title={t('speedtest.editNoteTitle')}>
                        <IconButton size="small" onClick={() => setNoteDialog({ id: run.id, note: run.note || '' })}>
                          <EditRoundedIcon fontSize="small" />
                        </IconButton>
                      </Tooltip>
                      <IconButton size="small" color="error" onClick={() => handleDeleteRun(run.id)}>
                        <DeleteOutlineRoundedIcon fontSize="small" />
                      </IconButton>
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
        </TableContainer>
      </Card>

      {/* Edit Note Dialog */}
      <Dialog open={Boolean(noteDialog)} onClose={() => setNoteDialog(null)} maxWidth="xs" fullWidth>
        <DialogTitle>{t('speedtest.editNoteTitle')}</DialogTitle>
        <DialogContent dividers>
          <TextField
            autoFocus
            fullWidth
            size="small"
            label={t('speedtest.noteLabel')}
            value={noteDialog?.note ?? ''}
            onChange={(e) => setNoteDialog((prev) => (prev ? { ...prev, note: e.target.value } : null))}
          />
        </DialogContent>
        <DialogActions>
          <Button size="small" onClick={() => setNoteDialog(null)}>
            {t('common.cancel')}
          </Button>
          <Button size="small" variant="contained" onClick={handleSaveNote}>
            {t('common.save')}
          </Button>
        </DialogActions>
      </Dialog>
    </Stack>
  );
};
