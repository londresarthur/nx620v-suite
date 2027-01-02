import React, { useMemo, useState } from 'react';
import {
  Box,
  Button,
  Card,
  CardContent,
  CardHeader,
  Chip,
  Grid2 as Grid,
  IconButton,
  LinearProgress,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  ToggleButton,
  ToggleButtonGroup,
  Tooltip,
  Typography,
  useTheme,
} from '@mui/material';
import RefreshRoundedIcon from '@mui/icons-material/RefreshRounded';
import VolumeUpRoundedIcon from '@mui/icons-material/VolumeUpRounded';
import VolumeOffRoundedIcon from '@mui/icons-material/VolumeOffRounded';
import ArrowForwardRoundedIcon from '@mui/icons-material/ArrowForwardRounded';
import DownloadRoundedIcon from '@mui/icons-material/DownloadRounded';
import DeleteOutlineRoundedIcon from '@mui/icons-material/DeleteOutlineRounded';
import SignalCellularAltRoundedIcon from '@mui/icons-material/SignalCellularAltRounded';
import SatelliteAltRoundedIcon from '@mui/icons-material/SatelliteAltRounded';
import WifiRoundedIcon from '@mui/icons-material/WifiRounded';
import RouterRoundedIcon from '@mui/icons-material/RouterRounded';
import MemoryRoundedIcon from '@mui/icons-material/MemoryRounded';
import ShowChartRoundedIcon from '@mui/icons-material/ShowChartRounded';
import CellTowerRoundedIcon from '@mui/icons-material/CellTowerRounded';
import PlaceRoundedIcon from '@mui/icons-material/PlaceRounded';
import SpeedRoundedIcon from '@mui/icons-material/SpeedRounded';
import GraphicEqRoundedIcon from '@mui/icons-material/GraphicEqRounded';
import RestartAltRoundedIcon from '@mui/icons-material/RestartAltRounded';
import {
  ModulationDistributionChips,
  ModulationRankChart,
  RankDistributionBars,
} from '../components/RfModulationWidgets';
import type { ModDistribution, RankDistribution } from '../types/api';
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  Legend,
  Tooltip as ChartTooltip,
} from 'chart.js';
import { Line } from 'react-chartjs-2';
import { useTranslation } from 'react-i18next';
import { apiFetch, getUiPin } from '../api/client';
import { useApp } from '../context/AppContext';
import { fmtBytes, fmtUptime, rsrpColor, sinrColor } from '../utils/format';

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, Legend, ChartTooltip);

const Sparkline: React.FC<{ data: (number | null)[]; color: string; min: number; max: number }> = ({
  data,
  color,
  min,
  max,
}) => {
  const pts = data
    .map((v, i) => {
      if (v == null) return null;
      const x = data.length > 1 ? (i / (data.length - 1)) * 200 : 200;
      const norm = Math.max(0, Math.min(1, (v - min) / Math.max(1, max - min)));
      const y = 26 - norm * 22;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .filter(Boolean);

  return (
    <Box component="svg" viewBox="0 0 200 28" preserveAspectRatio="none" sx={{ width: '100%', height: 28, mt: 1 }}>
      {pts.length >= 2 && <polyline fill="none" stroke={color} strokeWidth="2" points={pts.join(' ')} />}
    </Box>
  );
};

export const OverviewPage: React.FC = () => {
  const { t } = useTranslation();
  const theme = useTheme();
  const {
    telemetry,
    history,
    rfStats,
    resetRfStats,
    sessions,
    setSessions,
    setRecordingId,
    satAudio,
    setSatAudio,
    setActiveTab,
    activateStarlinkQuick,
    restoreNormalQuick,
    refreshNow,
    notify,
  } = useApp();

  const [chartMode, setChartMode] = useState<'rf' | 'temp'>('rf');

  const srv = telemetry?.serving;
  const ca = telemetry?.ca;
  const sl = telemetry?.starlink || {};
  const wRadios = telemetry?.wifi_radios || telemetry?.web?.wifi_radios || [];
  const r2 = wRadios.find((x) => x.name === 'ra0') || {};
  const r5 = wRadios.find((x) => x.name === 'rai0') || {};
  const wl2 = telemetry?.wifi_live?.ra0 || {};
  const wl5 = telemetry?.wifi_live?.rai0 || {};
  const d5 = telemetry?.wifi_160_guard?.driver_5g || {};
  const sys = telemetry?.system || {};
  const th = telemetry?.thermals || {};
  const fan = telemetry?.fan;
  const wc = (telemetry?.web?.serving_cells || [])[0];
  const rf = telemetry?.extra_rf || {};

  const isEndc = Boolean(ca?.is_endc) || telemetry?.rat_active === 13 || srv?.rat === 13;
  const is3gServing = !isEndc && srv?.rat != null && [2, 4, 5, 6].includes(srv.rat);
  const hasMatchingCa = Boolean(
    ca?.active && (!is3gServing || (ca.carriers || []).some((c) => c.tech === 'UMTS' || c.tech === '3G'))
  );
  const effCa = hasMatchingCa ? ca : undefined;
  const techBadge = telemetry?.tech_badge || srv?.rat_name || telemetry?.rat_active_name || '--';
  const bandHeadline = effCa?.combo || srv?.band || '-';
  const primaryRsrp = effCa?.rf_rsrp != null && effCa.rf_rsrp < 0 ? effCa.rf_rsrp : (srv?.rsrp != null && srv.rsrp < 0 ? srv.rsrp : null);
  const primaryRsrq = effCa?.rf_rsrq != null ? effCa.rf_rsrq : (srv?.rsrq ?? null);
  const primarySinr = effCa?.rf_sinr != null ? effCa.rf_sinr : (srv?.sinr ?? null);
  const primaryArfcn = isEndc ? (effCa?.rf_arfcn ?? null) : (effCa?.rf_arfcn ?? srv?.arfcn ?? null);
  const primaryPci = isEndc ? (effCa?.rf_pci ?? null) : (effCa?.rf_pci ?? srv?.pci ?? null);
  const caSubheader = useMemo(() => {
    const parts: string[] = [];
    if (ca?.summary) {
      parts.push(ca.summary);
    } else if (wc) {
      parts.push(`BW ${wc.downBandWidth ?? '-'}/${wc.upBandWidth ?? '-'} kHz`);
    }
    const cqiVal = ca?.cqi ?? wc?.CQI;
    const riVal = ca?.ri ?? wc?.RI;
    if (cqiVal != null && cqiVal !== '' && cqiVal !== '0') parts.push(`CQI ${cqiVal}`);
    if (riVal != null && riVal !== '' && riVal !== '0') parts.push(`RI ${riVal}`);
    if (ca?.dl_mod_name || ca?.ul_mod_name) {
      parts.push(`Mod ${ca.dl_mod_name ?? '-'}/${ca.ul_mod_name ?? '-'}`);
    } else if (wc?.downlinkModType) {
      parts.push(`${wc.downlinkModType}/${wc.uplinkModType ?? '-'}`);
    }
    if (ca?.dl_mcs != null || ca?.ul_mcs != null) parts.push(`MCS ${ca.dl_mcs ?? '-'}/${ca.ul_mcs ?? '-'}`);
    if (ca?.dl_prb != null) parts.push(`PRB ${ca.dl_prb}`);
    if (ca?.scs_khz) parts.push(`SCS ${ca.scs_khz} kHz`);
    const is3gCa = ca?.rf_tech === 'UMTS' || is3gServing;
    const dataTxLbl = is3gCa ? 'UE TX' : 'PUSCH';
    const ctrlTxLbl = is3gCa ? 'DPCCH' : 'PUCCH';
    if (ca?.pusch_tx_pwr != null) parts.push(`${dataTxLbl} ${ca.pusch_tx_pwr} dBm`);
    if (ca?.pucch_tx_pwr != null) {
      parts.push(`${ctrlTxLbl} ${ca.pucch_tx_pwr} dBm`);
    } else if (ca?.tx_pwr != null) {
      parts.push(`${ca?.pusch_tx_pwr != null ? ctrlTxLbl : 'TX'} ${ca.tx_pwr} dBm`);
    }
    return parts.length ? parts.join(' · ') : undefined;
  }, [ca, wc, is3gServing]);

  const liveRankDist = useMemo<RankDistribution>(() => {
    const n = rfStats.rankSamples;
    const c = rfStats.rankCounts;
    const weighted = c[1] * 1 + c[2] * 2 + c[3] * 3 + c[4] * 4;
    const maxR = c[4] > 0 ? 4 : c[3] > 0 ? 3 : c[2] > 0 ? 2 : c[1] > 0 ? 1 : null;
    return {
      '1': n > 0 ? (100 * c[1]) / n : 0,
      '2': n > 0 ? (100 * c[2]) / n : 0,
      '3': n > 0 ? (100 * c[3]) / n : 0,
      '4': n > 0 ? (100 * c[4]) / n : 0,
      counts: { '1': c[1], '2': c[2], '3': c[3], '4': c[4] },
      samples: n,
      avg_rank: n > 0 ? weighted / n : null,
      max_rank: maxR,
    };
  }, [rfStats]);

  const liveDlModDist = useMemo<ModDistribution>(() => {
    const n = rfStats.dlModSamples;
    const c = rfStats.dlModCounts;
    return {
      BPSK: n > 0 ? (100 * c.BPSK) / n : 0,
      QPSK: n > 0 ? (100 * c.QPSK) / n : 0,
      '16QAM': n > 0 ? (100 * c['16QAM']) / n : 0,
      '64QAM': n > 0 ? (100 * c['64QAM']) / n : 0,
      '256QAM': n > 0 ? (100 * c['256QAM']) / n : 0,
      samples: n,
    };
  }, [rfStats]);

  const liveUlModDist = useMemo<ModDistribution>(() => {
    const n = rfStats.ulModSamples;
    const c = rfStats.ulModCounts;
    return {
      BPSK: n > 0 ? (100 * c.BPSK) / n : 0,
      QPSK: n > 0 ? (100 * c.QPSK) / n : 0,
      '16QAM': n > 0 ? (100 * c['16QAM']) / n : 0,
      '64QAM': n > 0 ? (100 * c['64QAM']) / n : 0,
      '256QAM': n > 0 ? (100 * c['256QAM']) / n : 0,
      samples: n,
    };
  }, [rfStats]);

  const cellScore = useMemo<number | null>(() => {
    if (!srv && primaryRsrp == null && primarySinr == null && primaryRsrq == null) return null;
    const validRsrp = primaryRsrp != null && primaryRsrp < 0 ? primaryRsrp : null;
    if (is3gServing) {
      const rScore = validRsrp !== null ? Math.max(0, Math.min(100, ((validRsrp + 115) / 45) * 100)) : null;
      const eScore = primaryRsrq != null ? Math.max(0, Math.min(100, ((primaryRsrq + 20) / 16) * 100)) : null;
      if (rScore !== null && eScore !== null) return Math.round(rScore * 0.65 + eScore * 0.35);
      return rScore !== null ? Math.round(rScore) : eScore !== null ? Math.round(eScore) : null;
    }
    const validSinr = primarySinr != null ? primarySinr : null;
    if (validRsrp === null && validSinr === null) return null;
    const rScore = validRsrp !== null ? Math.max(0, Math.min(100, ((validRsrp + 125) / 50) * 100)) : null;
    const sScore = validSinr !== null ? Math.max(0, Math.min(100, ((validSinr + 5) / 30) * 100)) : null;
    if (rScore !== null && sScore !== null) return Math.round(rScore * 0.6 + sScore * 0.4);
    return Math.round((rScore ?? sScore) as number);
  }, [is3gServing, primaryRsrp, primaryRsrq, primarySinr, srv]);

  const isRegistered =
    Boolean(telemetry?.ipv4) ||
    telemetry?.reg_4g === 1 ||
    telemetry?.reg_4g === 5 ||
    telemetry?.reg_5g === 1 ||
    telemetry?.reg_5g === 5;

  const mdogLabel =
    telemetry?.mobiledog_state === 'paused'
      ? 'PAUSED'
      : telemetry?.mobiledog_running
        ? 'ON'
        : 'OFF';

  const handleDeleteSession = async (id: number) => {
    try {
      const r = await apiFetch(`/api/sessions/${id}`, { method: 'DELETE' });
      setSessions(r.sessions || []);
      setRecordingId(r.recording_session_id ?? null);
      notify(`Session #${id} deleted`, 'info');
    } catch (e) {
      notify((e as Error).message, 'error');
    }
  };

  const fanToggleValue = fan?.mode === 'curve' ? 'curve' : fan?.mode === 'factory' ? 'factory' : String(fan?.gear ?? 0);

  const handleQuickFan = async (val: string | null) => {
    if (!val) return;
    try {
      const body =
        val === 'curve' || val === 'factory'
          ? { mode: val }
          : { mode: 'manual', manual_gear: parseInt(val, 10) };
      const r = await apiFetch('/api/fan/config', { method: 'POST', body: JSON.stringify(body) });
      notify(`Cooler → ${r.mode.toUpperCase()} (${r.gear_name} · ${r.pct}%)`, 'success');
      refreshNow();
    } catch (e) {
      notify((e as Error).message, 'error');
    }
  };

  const chartData = useMemo(() => {
    if (chartMode === 'rf') {
      return {
        labels: history.labels,
        datasets: [
          {
            label: 'RSRP (dBm)',
            data: history.rsrp,
            borderColor: theme.palette.primary.main,
            tension: 0.25,
            pointRadius: 1.5,
            yAxisID: 'y',
          },
          {
            label: 'SINR (dB)',
            data: history.sinr,
            borderColor: theme.palette.success.main,
            tension: 0.25,
            pointRadius: 1.5,
            yAxisID: 'y1',
          },
        ],
      };
    }
    return {
      labels: history.labels,
      datasets: [
        { label: 'SoC (°C)', data: history.soc, borderColor: theme.palette.warning.main, tension: 0.25, pointRadius: 1.5 },
        { label: 'PA 5G (°C)', data: history.pa5, borderColor: theme.m3.tertiary, tension: 0.25, pointRadius: 1.5 },
        { label: 'PA 4G (°C)', data: history.pa4, borderColor: theme.palette.info.main, tension: 0.25, pointRadius: 1.5 },
        { label: 'Wi-Fi 5G (°C)', data: history.w5, borderColor: theme.palette.primary.main, tension: 0.25, pointRadius: 1.5 },
      ],
    };
  }, [chartMode, history, theme]);

  const chartOptions = useMemo(
    () => ({
      responsive: true,
      maintainAspectRatio: false,
      animation: false as const,
      scales: {
        x: {
          ticks: { color: theme.m3.onSurfaceVariant, maxTicksLimit: 7, font: { size: 11 } },
          grid: { color: `${theme.m3.outlineVariant}44` },
        },
        y: {
          ticks: { color: theme.m3.onSurfaceVariant, font: { size: 11 } },
          grid: { color: `${theme.m3.outlineVariant}55` },
        },
        y1: {
          position: 'right' as const,
          display: chartMode === 'rf',
          ticks: { color: theme.palette.success.main, font: { size: 11 } },
          grid: { display: false },
        },
      },
      plugins: {
        legend: { labels: { color: theme.m3.onSurfaceVariant, boxWidth: 10, font: { size: 11 } } },
      },
    }),
    [chartMode, theme]
  );

  const r2Port = sys.ports?.ra0;
  const r5Port = sys.ports?.rai0;
  const r2Off =
    r2.enable === '0' ||
    r2.status?.toLowerCase() === 'down' ||
    r2Port?.up === false;
  const r2Up = !r2Off && (r2.enable === '1' || r2.status?.toLowerCase() === 'up' || r2Port?.up === true);
  const r5Off =
    r5.enable === '0' ||
    r5.status?.toLowerCase() === 'down' ||
    r5Port?.up === false;
  const r5Up = !r5Off && (r5.enable === '1' || r5.status?.toLowerCase() === 'up' || r5Port?.up === true);

  const pinQuery = getUiPin() ? `&pin=${encodeURIComponent(getUiPin())}` : '';
  const wanIface = telemetry?.wan_iface || '';
  const physEthPorts = sys.eth_ports && sys.eth_ports.length > 0
    ? sys.eth_ports.map((ep) => ({
        id: ep.id,
        label: ep.label,
        sub: ep.up ? (ep.speed_short || ep.max_speed || 'UP') : (ep.max_speed || 'OFF'),
        up: Boolean(ep.up),
      }))
    : [
        { id: 'lan1', label: 'LAN 1', sub: '1G', up: false },
        { id: 'lan2', label: 'LAN 2', sub: '1G', up: false },
        { id: 'eth1', label: '2.5G', sub: '2.5G', up: Boolean(sys.ports?.eth1?.up) },
      ];
  const portItems = [
    { id: wanIface || 'wan', label: 'WAN', sub: wanIface || '--', up: Boolean(telemetry?.ipv4) },
    ...physEthPorts,
    { id: 'ra0', label: '2.4G', sub: 'AX', up: Boolean(sys.ports?.ra0?.up) },
    { id: 'rai0', label: '5G', sub: 'AX', up: Boolean(sys.ports?.rai0?.up) },
  ];

  const pulseVals = Array(Math.max(0, 24 - history.mbps.length)).fill(0).concat(history.mbps.slice(-24));
  const pulsePeak = Math.max(1, ...pulseVals);

  return (
    <Stack spacing={2}>
      {/* Active Starlink Alert Banner (only highlighted when active or satellite detected) */}
      {(sl.active || sl.satellite_detected) && (
        <Card
          sx={{
            bgcolor: sl.satellite_detected ? theme.m3.successContainer : theme.m3.infoContainer,
            color: sl.satellite_detected ? theme.m3.onSuccessContainer : theme.m3.onInfoContainer,
            borderColor: 'transparent',
          }}
        >
          <CardContent sx={{ py: '12px !important' }}>
            <Stack direction={{ xs: 'column', sm: 'row' }} justifyContent="space-between" alignItems="center" spacing={1}>
              <Box>
                <Typography variant="subtitle1" fontWeight={600}>
                  {sl.satellite_has_ip
                    ? `Starlink Conectado${sl.current_enb_id ? ` · Satélite eNB ${sl.current_enb_id}` : ''} (${telemetry?.ipv4})`
                    : sl.satellite_detected
                      ? `Satélite Starlink${sl.current_enb_id ? ` eNB ${sl.current_enb_id}` : ''} · EARFCN ${sl.config?.earfcn ?? 3425}`
                      : `Caçando Starlink · EARFCN ${sl.config?.earfcn ?? 3425}`}
                </Typography>
                <Typography variant="caption" sx={{ opacity: 0.88, fontFamily: theme.m3.monoFont }}>
                  {sl.satellite_detected
                    ? `Pass #${sl.current_pass_id ?? '-'} · eNB: ${(sl.current_enb_ids || []).join(', ') || sl.current_enb_id || '-'} · PCIs: ${(sl.current_pcis || []).join(', ') || '-'} · RSRP ${sl.best_rsrp ?? '--'} · SINR ${sl.best_sinr ?? '--'}`
                    : `mobiledog ${mdogLabel} · ${(telemetry?.cereg_raw || '').split('\n')[0]}`}
                </Typography>
              </Box>
              <Stack direction="row" spacing={1}>
                <Button size="small" variant="contained" onClick={() => restoreNormalQuick()}>
                  {t('overview.restoreNormal')}
                </Button>
                <Button size="small" variant="outlined" color="inherit" onClick={() => setActiveTab('starlink')}>
                  {t('common.details')}
                </Button>
              </Stack>
            </Stack>
          </CardContent>
        </Card>
      )}

      {/* Row 1: 4 Summary Metric Cards */}
      <Grid container spacing={2}>
        {/* Cellular Card */}
        <Grid size={{ xs: 12, sm: 6, lg: 3 }}>
          <Card sx={{ height: '100%' }}>
            <CardContent>
              <Stack direction="row" justifyContent="space-between" alignItems="center" mb={1}>
                <Stack direction="row" spacing={0.75} alignItems="center">
                  <SignalCellularAltRoundedIcon sx={{ fontSize: 18, color: 'primary.main' }} />
                  <Typography variant="subtitle2" color="text.secondary">
                    {t('overview.cellular')}
                  </Typography>
                </Stack>
                <Chip
                  size="small"
                  label={
                    telemetry?.ipv4 || telemetry?.ipv6
                      ? t('overview.online')
                      : isRegistered
                        ? t('overview.registered')
                        : t('overview.noSignal')
                  }
                  sx={{
                    bgcolor: telemetry?.ipv4 || telemetry?.ipv6
                      ? theme.m3.successContainer
                      : isRegistered
                        ? theme.m3.warningContainer
                        : theme.m3.errorContainer,
                    color: telemetry?.ipv4 || telemetry?.ipv6
                      ? theme.m3.onSuccessContainer
                      : isRegistered
                        ? theme.m3.onWarningContainer
                        : theme.m3.onErrorContainer,
                  }}
                />
              </Stack>
              <Stack direction="row" spacing={0.5} alignItems="center" flexWrap="wrap" useFlexGap>
                <Typography variant="h6" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700, lineHeight: 1.2 }}>
                  {srv || ca?.active ? bandHeadline : telemetry?.rat_pref_name || '--'}
                </Typography>
                <Chip
                  size="small"
                  label={techBadge}
                  sx={{
                    height: 20,
                    fontSize: '0.68rem',
                    fontWeight: 700,
                    bgcolor: isEndc ? theme.m3.tertiaryContainer : theme.m3.primaryContainer,
                    color: isEndc ? theme.m3.onTertiaryContainer : theme.m3.onPrimaryContainer,
                  }}
                />
                {telemetry?.at_stale && (
                  <Chip size="small" color="warning" label="AT stale" sx={{ height: 19, fontSize: '0.66rem' }} />
                )}
              </Stack>
              <Stack direction="row" spacing={0.5} alignItems="center" flexWrap="wrap" useFlexGap sx={{ mt: 0.5, mb: 0.25 }}>
                {effCa?.carriers && effCa.carriers.length > 0 && effCa.carriers.map((car, ci) => (
                  <Chip
                    key={`${car.label}-${ci}`}
                    size="small"
                    variant="outlined"
                    label={`${car.band}${car.dl_bw_mhz != null ? `(${car.dl_bw_mhz}M)` : ''}${effCa.is_ulca && car.ul_active ? '↑' : ''}`}
                    sx={{
                      height: 19,
                      fontSize: '0.66rem',
                      fontFamily: theme.m3.monoFont,
                      borderColor: car.tech === 'NR' ? theme.palette.primary.main : undefined,
                    }}
                  />
                ))}
                {effCa?.total_dl_bw_mhz != null && (
                  <Chip
                    size="small"
                    label={`= ${effCa.total_dl_bw_mhz} MHz${effCa.carrier_count && effCa.carrier_count > 1 ? ` · ${effCa.carrier_count}CC` : ''}`}
                    sx={{
                      height: 19,
                      fontSize: '0.67rem',
                      fontWeight: 700,
                      fontFamily: theme.m3.monoFont,
                      bgcolor: theme.m3.secondaryContainer,
                      color: theme.m3.onSecondaryContainer,
                    }}
                  />
                )}
                <Chip
                  size="small"
                  variant={effCa?.is_ulca ? 'filled' : 'outlined'}
                  label={
                    effCa?.is_ulca
                      ? `UL CA ${effCa.ul_combo || `${effCa.ul_carrier_count || 2}CC`}${effCa.active_ul_bw_mhz ? ` · ${effCa.active_ul_bw_mhz}M` : ''}`
                      : 'UL CA'
                  }
                  sx={{
                    height: 19,
                    fontSize: '0.66rem',
                    fontWeight: 700,
                    fontFamily: theme.m3.monoFont,
                    transition: 'background-color 180ms ease, color 180ms ease, opacity 180ms ease',
                    ...(effCa?.is_ulca
                      ? {
                          bgcolor: theme.m3.successContainer,
                          color: theme.m3.onSuccessContainer,
                          border: `1px solid ${theme.palette.success.main}`,
                        }
                      : {
                          opacity: 0.45,
                          color: 'text.secondary',
                          borderColor: theme.m3.outlineVariant,
                        }),
                  }}
                />
              </Stack>
              <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont, display: 'block' }}>
                {srv || effCa?.active
                  ? `${isEndc && effCa?.rf_band ? `${effCa.rf_band} · ` : ''}${is3gServing ? 'UARFCN' : 'ARFCN'} ${primaryArfcn ?? '-'} · ${is3gServing ? 'PSC' : 'PCI'} ${primaryPci ?? '-'}${srv?.tac || srv?.tac_dec != null ? ` · ${is3gServing ? 'LAC' : 'TAC'} ${srv?.tac_dec != null ? `${srv.tac_dec}${srv?.tac ? ` (${srv.tac})` : ''}` : srv?.tac}` : ''} · ${srv?.operator || '-'}`
                  : (telemetry?.cereg_raw || '--').split('\n')[0]}
              </Typography>
              {isEndc && effCa?.anchor_band && (
                <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont, display: 'block', fontSize: '0.68rem' }}>
                  Anchor {effCa.anchor_band}
                  {effCa.anchor_bw_mhz != null ? ` (${effCa.anchor_bw_mhz}M)` : ''}
                  {effCa.anchor_pci != null ? ` · PCI ${effCa.anchor_pci}` : ''}
                  {effCa.anchor_rsrp != null ? ` · RSRP ${effCa.anchor_rsrp}` : ''}
                  {effCa.anchor_sinr != null ? ` · SINR ${effCa.anchor_sinr}` : ''}
                </Typography>
              )}
              <LinearProgress
                variant="determinate"
                value={cellScore ?? 0}
                color={cellScore == null ? 'inherit' : cellScore >= 70 ? 'success' : cellScore >= 40 ? 'warning' : 'error'}
                sx={{ mt: 1, mb: 0.75, height: 6, borderRadius: 3 }}
              />
              <Stack direction="row" justifyContent="space-between" sx={{ fontFamily: theme.m3.monoFont, fontSize: '0.75rem' }}>
                <Box component="span" sx={{ color: rsrpColor(primaryRsrp) }}>
                  {is3gServing ? 'RSCP' : 'RSRP'} {primaryRsrp != null ? primaryRsrp : '--'}
                </Box>
                <Box component="span" sx={{ color: sinrColor(primarySinr) }}>
                  SINR {primarySinr ?? '--'}
                </Box>
                <Box component="span" color="text.secondary">
                  {is3gServing ? 'Ec/No' : 'RSRQ'} {primaryRsrq ?? '--'}
                </Box>
              </Stack>
              <Sparkline data={history.rsrp} color={theme.palette.primary.main} min={-125} max={-65} />
            </CardContent>
          </Card>
        </Grid>

        {/* Starlink Card */}
        <Grid size={{ xs: 12, sm: 6, lg: 3 }}>
          <Card sx={{ height: '100%' }}>
            <CardContent sx={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
              <Stack direction="row" justifyContent="space-between" alignItems="center" mb={1}>
                <Stack direction="row" spacing={0.75} alignItems="center">
                  <SatelliteAltRoundedIcon sx={{ fontSize: 18, color: 'info.main' }} />
                  <Typography variant="subtitle2" color="text.secondary">
                    {t('overview.starlink')}
                  </Typography>
                </Stack>
                <Chip
                  size="small"
                  label={
                    sl.satellite_has_ip
                      ? t('overview.satWithIp')
                      : sl.satellite_detected
                        ? t('overview.satellite')
                        : sl.active
                          ? t('overview.hunting')
                          : t('overview.standby')
                  }
                  sx={{
                    bgcolor: sl.satellite_detected
                      ? theme.m3.successContainer
                      : sl.active
                        ? theme.m3.infoContainer
                        : theme.m3.surfaceContainerHigh,
                    color: sl.satellite_detected
                      ? theme.m3.onSuccessContainer
                      : sl.active
                        ? theme.m3.onInfoContainer
                        : theme.m3.onSurfaceVariant,
                  }}
                />
              </Stack>
              <Typography variant="h6" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 600 }}>
                {sl.current_enb_id ? `eNB ${sl.current_enb_id}` : `EARFCN ${sl.config?.earfcn ?? 3425}`}
              </Typography>
              <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }}>
                {sl.satellite_detected
                  ? `EARFCN ${sl.config?.earfcn ?? 3425} · RSRP ${sl.best_rsrp ?? '--'} · SINR ${sl.best_sinr ?? '--'}`
                  : `PLMN ${sl.config?.plmn || '72435'}`}
              </Typography>
              <Stack direction="row" justifyContent="space-between" sx={{ mt: 1, fontFamily: theme.m3.monoFont, fontSize: '0.75rem' }}>
                <span>
                  {sl.current_enb_ids?.length
                    ? `Sat: ${sl.current_enb_ids.join(',')}`
                    : `PCIs: ${(sl.current_pcis || []).join(',') || '--'}`}
                </span>
                <span>IP: {sl.satellite_has_ip ? telemetry?.ipv4 : '--'}</span>
              </Stack>
              <Box sx={{ flexGrow: 1 }} />
              <Stack direction="row" spacing={0.75} alignItems="center" mt={1.5}>
                <Button size="small" variant="contained" onClick={activateStarlinkQuick} sx={{ flex: 1 }}>
                  {`Lock ${sl.config?.earfcn ?? 3425}`}
                </Button>
                <Button size="small" variant="outlined" onClick={() => restoreNormalQuick()}>
                  {t('overview.restoreNormal')}
                </Button>
                <Tooltip title={t('overview.audioAlert')}>
                  <IconButton size="small" onClick={() => setSatAudio(!satAudio)}>
                    {satAudio ? <VolumeUpRoundedIcon fontSize="small" /> : <VolumeOffRoundedIcon fontSize="small" />}
                  </IconButton>
                </Tooltip>
              </Stack>
            </CardContent>
          </Card>
        </Grid>

        {/* Wi-Fi 2.4 GHz Card */}
        <Grid size={{ xs: 12, sm: 6, lg: 3 }}>
          <Card sx={{ height: '100%' }}>
            <CardContent>
              <Stack direction="row" justifyContent="space-between" alignItems="center" mb={1}>
                <Stack direction="row" spacing={0.75} alignItems="center">
                  <WifiRoundedIcon sx={{ fontSize: 18, color: r2Up ? 'success.main' : 'text.disabled' }} />
                  <Typography variant="subtitle2" color="text.secondary">
                    {t('overview.wifi24')} · ra0
                  </Typography>
                </Stack>
                <Chip
                  size="small"
                  label={r2Off ? 'OFF' : r2Up ? r2.status || 'UP' : '--'}
                  sx={{
                    bgcolor: r2Up ? theme.m3.successContainer : theme.m3.surfaceContainerHigh,
                    color: r2Up ? theme.m3.onSuccessContainer : theme.m3.onSurfaceVariant,
                  }}
                />
              </Stack>
              <Typography variant="h6" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 600 }}>
                CH {r2.channel || '--'} ·{' '}
                {r2Off ? 'OFF' : r2.currentOperatingChannelBandwidth || r2.operatingChannelBandwidth || '--'}
              </Typography>
              <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }}>
                TxP {r2.transmitPower || '--'}% · {wl2.temp_c ?? '--'} °C
              </Typography>
              <Stack direction="row" justifyContent="space-between" alignItems="center" mt={1}>
                <Typography variant="caption" sx={{ fontFamily: theme.m3.monoFont }}>
                  Util {wl2.util_pct ?? '--'}% · PER {wl2.rx_per ?? '--'}%
                </Typography>
                <Button size="small" endIcon={<ArrowForwardRoundedIcon />} onClick={() => setActiveTab('wifi')}>
                  {t('common.configure')}
                </Button>
              </Stack>
              <Sparkline data={history.w2Util} color={theme.palette.success.main} min={0} max={100} />
            </CardContent>
          </Card>
        </Grid>

        {/* Wi-Fi 5 GHz Card */}
        <Grid size={{ xs: 12, sm: 6, lg: 3 }}>
          <Card sx={{ height: '100%' }}>
            <CardContent>
              <Stack direction="row" justifyContent="space-between" alignItems="center" mb={1}>
                <Stack direction="row" spacing={0.75} alignItems="center">
                  <WifiRoundedIcon sx={{ fontSize: 18, color: r5Up ? 'info.main' : 'text.disabled' }} />
                  <Typography variant="subtitle2" color="text.secondary">
                    {t('overview.wifi5')} · rai0
                  </Typography>
                </Stack>
                <Chip
                  size="small"
                  label={r5Off ? 'OFF' : r5Up ? r5.status || 'UP' : '--'}
                  sx={{
                    bgcolor: r5Up ? theme.m3.infoContainer : theme.m3.surfaceContainerHigh,
                    color: r5Up ? theme.m3.onInfoContainer : theme.m3.onSurfaceVariant,
                  }}
                />
              </Stack>
              <Typography variant="h6" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 600 }}>
                CH {r5Up && d5.is_160mhz && d5.channel ? d5.channel : r5.channel || '--'} ·{' '}
                {r5Off
                  ? 'OFF'
                  : r5Up && d5.is_160mhz
                    ? '160MHz'
                    : r5.currentOperatingChannelBandwidth || r5.operatingChannelBandwidth || '--'}
              </Typography>
              <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }}>
                TxP {r5.transmitPower || '--'}% · {wl5.temp_c ?? '--'} °C
              </Typography>
              <Stack direction="row" justifyContent="space-between" alignItems="center" mt={1}>
                <Typography variant="caption" sx={{ fontFamily: theme.m3.monoFont }}>
                  Util {wl5.util_pct ?? '--'}% · PER {wl5.rx_per ?? '--'}%
                </Typography>
                <Button size="small" endIcon={<ArrowForwardRoundedIcon />} onClick={() => setActiveTab('wifi')}>
                  {t('common.configure')}
                </Button>
              </Stack>
              <Sparkline data={history.w5Util} color={theme.palette.info.main} min={0} max={100} />
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      {/* Row 2: Ports & WAN + System & Cooler + Live Chart */}
      <Grid container spacing={2}>
        {/* Ports & WAN */}
        <Grid size={{ xs: 12, md: 6, lg: 3.5 }}>
          <Card sx={{ height: '100%' }}>
            <CardHeader
              title={
                <Stack direction="row" spacing={0.75} alignItems="center">
                  <RouterRoundedIcon sx={{ fontSize: 18, color: 'primary.main' }} />
                  <span>{t('overview.portsWan')}</span>
                </Stack>
              }
              action={
                <Typography variant="caption" sx={{ fontFamily: theme.m3.monoFont, color: 'primary.main', pr: 1 }}>
                  {telemetry?.ipv4 || 'offline'}
                </Typography>
              }
            />
            <CardContent>
              <Box
                sx={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(3, minmax(0, 1fr))',
                  gap: 0.75,
                  mb: 2,
                }}
              >
                {portItems.map((p) => (
                  <Box
                    key={p.id}
                    sx={{
                      p: 0.75,
                      borderRadius: 2.5,
                      textAlign: 'center',
                      bgcolor: p.up ? theme.m3.successContainer : theme.m3.surfaceContainer,
                      color: p.up ? theme.m3.onSuccessContainer : theme.m3.onSurfaceVariant,
                    }}
                  >
                    <Typography variant="caption" fontWeight={700} display="block" sx={{ lineHeight: 1.2 }}>
                      {p.label}
                    </Typography>
                    <Typography variant="caption" sx={{ fontSize: '0.65rem', opacity: 0.85 }} noWrap display="block">
                      {p.sub}
                    </Typography>
                  </Box>
                ))}
              </Box>

              <Stack direction="row" justifyContent="space-between" alignItems="flex-end">
                <Box>
                  <Typography variant="caption" color="text.secondary">
                    {t('overview.trafficNow')}
                  </Typography>
                  <Typography variant="h5" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700, color: 'primary.main' }}>
                    {(sys.dl_mbps ?? 0).toFixed(2)} Mbps
                  </Typography>
                  <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }}>
                    UL {(sys.ul_mbps ?? 0).toFixed(2)} Mbps
                  </Typography>
                </Box>
                <Box sx={{ textAlign: 'right', fontFamily: theme.m3.monoFont, fontSize: '0.75rem' }}>
                  <div>
                    {t('overview.rxBoot')}: <b>{sys.rx_bytes != null ? fmtBytes(sys.rx_bytes) : '--'}</b>
                  </div>
                  <div>
                    {t('overview.txBoot')}: <b>{sys.tx_bytes != null ? fmtBytes(sys.tx_bytes) : '--'}</b>
                  </div>
                </Box>
              </Stack>

              <Stack direction="row" alignItems="flex-end" spacing={0.4} sx={{ height: 34, mt: 1.5 }}>
                {pulseVals.map((v, idx) => (
                  <Box
                    key={idx}
                    sx={{
                      flex: 1,
                      borderRadius: 1,
                      bgcolor: v > 0 ? theme.palette.primary.main : theme.m3.surfaceContainerHighest,
                      opacity: v > 0 ? 0.75 : 0.4,
                      height: `${Math.max(10, Math.round((v / pulsePeak) * 100))}%`,
                    }}
                  />
                ))}
              </Stack>
            </CardContent>
          </Card>
        </Grid>

        {/* System & Cooler */}
        <Grid size={{ xs: 12, md: 6, lg: 4 }}>
          <Card sx={{ height: '100%' }}>
            <CardHeader
              title={
                <Stack direction="row" spacing={0.75} alignItems="center">
                  <MemoryRoundedIcon sx={{ fontSize: 18, color: 'primary.main' }} />
                  <span>{t('overview.systemCooler')}</span>
                </Stack>
              }
              action={
                <Typography variant="caption" sx={{ fontFamily: theme.m3.monoFont, color: 'success.main', pr: 1 }}>
                  {t('overview.uptime')} {fmtUptime(sys.uptime_sec ?? telemetry?.web?.device?.upTime)}
                </Typography>
              }
            />
            <CardContent>
              <Grid container spacing={1} mb={1.5}>
                <Grid size={6}>
                  <Box sx={{ p: 1.25, borderRadius: 3, bgcolor: theme.m3.surfaceContainer }}>
                    <Typography variant="caption" color="text.secondary">
                      {t('overview.cpu')}
                    </Typography>
                    <Typography variant="h6" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700 }}>
                      {sys.cpu_pct != null ? `${sys.cpu_pct}%` : '--%'}
                    </Typography>
                    <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }}>
                      {sys.cpu_mhz ? `${sys.cpu_mhz} MHz` : '--'} · {sys.cpu_gov || '--'}
                    </Typography>
                  </Box>
                </Grid>
                <Grid size={6}>
                  <Box sx={{ p: 1.25, borderRadius: 3, bgcolor: theme.m3.surfaceContainer }}>
                    <Typography variant="caption" color="text.secondary">
                      {t('overview.memory')}
                    </Typography>
                    <Typography variant="h6" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700 }}>
                      {sys.mem_pct != null ? `${sys.mem_pct}%` : '--%'}
                    </Typography>
                    <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }}>
                      {sys.mem_total_mb ? `${Math.round(sys.mem_used_mb || 0)} / ${Math.round(sys.mem_total_mb)} MB` : '--'}
                    </Typography>
                  </Box>
                </Grid>
                <Grid size={6}>
                  <Box sx={{ p: 1.25, borderRadius: 3, bgcolor: theme.m3.surfaceContainer }}>
                    <Typography variant="caption" color="text.secondary">
                      {t('overview.tempPeak')}
                    </Typography>
                    <Typography variant="h6" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700, color: 'warning.main' }}>
                      {th.soc_max != null ? `${th.soc_max} °C` : '-- °C'}
                    </Typography>
                    <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }}>
                      PA5G {th.nrpa_ntc ?? '--'}° · PA4G {th.ltepa_ntc ?? '--'}°
                    </Typography>
                  </Box>
                </Grid>
                <Grid size={6}>
                  <Box sx={{ p: 1.25, borderRadius: 3, bgcolor: theme.m3.surfaceContainer }}>
                    <Typography variant="caption" color="text.secondary">
                      {t('overview.cooler')} · {(fan?.mode || '--').toUpperCase()}
                    </Typography>
                    <Typography variant="h6" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700, color: 'primary.main' }}>
                      {fan?.pct != null ? `${fan.pct}%` : '--'}
                    </Typography>
                    <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }}>
                      {fan?.gear_name || '--'} · {fan?.rpm != null ? `${fan.rpm} RPM` : `${fan?.peak_temp ?? '--'} °C`}
                    </Typography>
                  </Box>
                </Grid>
              </Grid>

              <Stack direction="row" justifyContent="space-between" alignItems="center" flexWrap="wrap" gap={1}>
                <Box sx={{ overflowX: 'auto', maxWidth: '100%' }}>
                  <ToggleButtonGroup
                    size="small"
                    exclusive
                    value={fanToggleValue}
                    onChange={(_e, v) => handleQuickFan(v)}
                    sx={{ '& .MuiToggleButton-root': { px: 1, fontSize: '0.73rem' } }}
                  >
                    <ToggleButton value="0">OFF</ToggleButton>
                    <ToggleButton value="1">LOW</ToggleButton>
                    <ToggleButton value="2">MID</ToggleButton>
                    <ToggleButton value="3">TURBO</ToggleButton>
                    <ToggleButton value="curve">{t('hardware.curve')}</ToggleButton>
                    <ToggleButton value="factory">{t('common.auto')}</ToggleButton>
                  </ToggleButtonGroup>
                </Box>
                <Chip
                  size="small"
                  variant="outlined"
                  label={`mdog: ${mdogLabel}`}
                />
              </Stack>
            </CardContent>
          </Card>
        </Grid>

        {/* Live Telemetry Chart */}
        <Grid size={{ xs: 12, lg: 4.5 }}>
          <Card sx={{ height: '100%' }}>
            <CardHeader
              title={
                <Stack direction="row" spacing={0.75} alignItems="center">
                  <ShowChartRoundedIcon sx={{ fontSize: 18, color: 'primary.main' }} />
                  <span>{t('overview.liveTelemetry')}</span>
                </Stack>
              }
              action={
                <Stack direction="row" spacing={0.5} alignItems="center">
                  <ToggleButtonGroup
                    size="small"
                    exclusive
                    value={chartMode}
                    onChange={(_e, v) => v && setChartMode(v)}
                  >
                    <ToggleButton value="rf">{t('overview.rfChart')}</ToggleButton>
                    <ToggleButton value="temp">{t('overview.thermalChart')}</ToggleButton>
                  </ToggleButtonGroup>
                  <IconButton size="small" onClick={refreshNow}>
                    <RefreshRoundedIcon fontSize="small" />
                  </IconButton>
                </Stack>
              }
            />
            <CardContent>
              <Box sx={{ height: 205 }}>
                <Line data={chartData} options={chartOptions} />
              </Box>
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      {/* Row 2.5: Rank Index & Modulation Shift Card */}
      <Card>
        <CardHeader
          title={
            <Stack direction="row" spacing={0.75} alignItems="center" flexWrap="wrap" useFlexGap>
              <GraphicEqRoundedIcon sx={{ fontSize: 18, color: 'primary.main' }} />
              <span>{t('overview.rankModTitle')}</span>
              {ca?.rf_band && (
                <Chip
                  size="small"
                  variant="outlined"
                  label={`${ca.rf_role ? `${ca.rf_role} · ` : ''}${ca.rf_band}`}
                  sx={{ height: 20, fontSize: '0.7rem', fontFamily: theme.m3.monoFont }}
                />
              )}
            </Stack>
          }
          action={
            <Stack direction="row" spacing={0.75} alignItems="center" flexWrap="wrap" useFlexGap>
              {(ca?.ri ?? srv?.ri) != null && (
                <Chip
                  size="small"
                  color={(ca?.ri ?? srv?.ri ?? 0) >= 3 ? 'success' : 'primary'}
                  label={`RI R${ca?.ri ?? srv?.ri} (${ca?.ri ?? srv?.ri}×${ca?.ri ?? srv?.ri})`}
                  sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700 }}
                />
              )}
              {(ca?.dl_mod_name ?? srv?.dl_mod_name) && (
                <Chip
                  size="small"
                  variant="outlined"
                  color="primary"
                  label={`DL ${ca?.dl_mod_name ?? srv?.dl_mod_name}${ca?.dl_mcs != null ? ` · MCS ${ca.dl_mcs}` : ''}`}
                  sx={{ fontFamily: theme.m3.monoFont }}
                />
              )}
              {(ca?.ul_mod_name ?? srv?.ul_mod_name) && (
                <Chip
                  size="small"
                  variant="outlined"
                  label={`UL ${ca?.ul_mod_name ?? srv?.ul_mod_name}${ca?.ul_mcs != null ? ` · MCS ${ca.ul_mcs}` : ''}`}
                  sx={{ fontFamily: theme.m3.monoFont }}
                />
              )}
              {(ca?.cqi ?? srv?.cqi) != null && (
                <Chip
                  size="small"
                  variant="outlined"
                  label={`CQI ${ca?.cqi ?? srv?.cqi}`}
                  sx={{ fontFamily: theme.m3.monoFont }}
                />
              )}
              {ca?.dl_prb != null && (
                <Chip
                  size="small"
                  variant="outlined"
                  label={`PRB ${ca.dl_prb}`}
                  sx={{ fontFamily: theme.m3.monoFont }}
                />
              )}
              <Tooltip title={t('overview.resetStats')}>
                <IconButton size="small" onClick={resetRfStats}>
                  <RestartAltRoundedIcon fontSize="small" />
                </IconButton>
              </Tooltip>
            </Stack>
          }
        />
        <CardContent sx={{ pt: 0 }}>
          <Grid container spacing={2} alignItems="center">
            <Grid size={{ xs: 12, md: 5 }}>
              <Stack spacing={1.25}>
                <RankDistributionBars
                  dist={liveRankDist}
                  title={t('overview.rankDistTitle')}
                  windowLabel={`${rfStats.windowSec}s`}
                />
                <Stack spacing={0.5}>
                  <ModulationDistributionChips label="DL Mod" dist={liveDlModDist} />
                  <ModulationDistributionChips label="UL Mod" dist={liveUlModDist} />
                </Stack>
              </Stack>
            </Grid>
            <Grid size={{ xs: 12, md: 7 }}>
              <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 700 }} display="block" mb={0.5}>
                {t('overview.modShiftTitle')}
              </Typography>
              <ModulationRankChart
                labels={history.labels}
                dlMod={history.dlMod}
                ulMod={history.ulMod}
                ri={history.ri}
                dlMcs={history.dlMcs}
                ulMcs={history.ulMcs}
                height={185}
              />
            </Grid>
          </Grid>
        </CardContent>
      </Card>

      {/* Row 3: Cells Table */}
      <Card>
        <CardHeader
          title={
            <Stack direction="row" spacing={0.75} alignItems="center">
              <CellTowerRoundedIcon sx={{ fontSize: 18, color: 'primary.main' }} />
              <span>{t('overview.cellsTitle')}</span>
            </Stack>
          }
          subheader={caSubheader}
        />
        <TableContainer>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>{t('overview.role')}</TableCell>
                <TableCell>{t('overview.rat')}</TableCell>
                <TableCell>{t('overview.operator')}</TableCell>
                <TableCell>{t('overview.band')}</TableCell>
                <TableCell>{t('overview.bw')}</TableCell>
                <TableCell>SCS</TableCell>
                <TableCell>{t('overview.arfcn')}</TableCell>
                <TableCell>{t('overview.freq')}</TableCell>
                <TableCell>{t('overview.pci')}</TableCell>
                <TableCell>{t('overview.enb')}</TableCell>
                <TableCell>{t('overview.sector')}</TableCell>
                <TableCell>{t('overview.tac')}</TableCell>
                <TableCell>{is3gServing ? 'RSCP' : t('overview.rsrp')}</TableCell>
                <TableCell>{is3gServing ? 'Ec/No' : t('overview.rsrq')}</TableCell>
                <TableCell>{t('overview.sinr')}</TableCell>
                <TableCell>RI</TableCell>
                <TableCell>Mod / MCS</TableCell>
                <TableCell>CQI / PRB</TableCell>
                <TableCell>TX</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {!telemetry?.cells?.length ? (
                <TableRow>
                  <TableCell colSpan={19} align="center" sx={{ py: 2.5, color: 'text.secondary' }}>
                    {t('overview.noCells')}
                  </TableCell>
                </TableRow>
              ) : (
                telemetry.cells.map((c, idx) => {
                  const isSat = Boolean(sl.active && (c.arfcn === (sl.config?.earfcn ?? 3425) || c.plmn === (sl.config?.plmn || '72435')));
                  const isScc = Boolean(c.is_scc);
                  const roleLabel = isSat ? 'SAT' : c.ca_role || (c.is_serving ? 'SERV' : 'NEIGH');
                  const bwText =
                    c.dl_bw_mhz != null && c.ul_bw_mhz != null
                      ? `${c.dl_bw_mhz}/${c.ul_bw_mhz} M`
                      : c.dl_bw_mhz != null
                        ? `${c.dl_bw_mhz} M`
                        : '-';
                  const modMcsText =
                    c.dl_mod_name || c.ul_mod_name
                      ? `${c.dl_mod_name ?? '-'}${c.dl_mcs != null ? `(${c.dl_mcs})` : ''} / ${c.ul_mod_name ?? '-'}${c.ul_mcs != null ? `(${c.ul_mcs})` : ''}`
                      : '-';
                  const cqiPrbText =
                    c.cqi != null || c.dl_prb != null
                      ? `${c.cqi != null ? `C${c.cqi}` : '-'}${c.dl_prb != null ? ` · ${c.dl_prb}p` : ''}`
                      : '-';
                  return (
                    <TableRow
                      key={`${c.ca_role || 'c'}-${c.arfcn}-${c.pci}-${idx}`}
                      sx={{
                        bgcolor: isSat
                          ? `${theme.m3.infoContainer}55`
                          : isScc
                            ? `${theme.m3.tertiaryContainer}33`
                            : c.is_serving
                              ? `${theme.m3.primaryContainer}33`
                              : undefined,
                      }}
                    >
                      <TableCell>
                        <Chip
                          size="small"
                          label={roleLabel}
                          sx={{
                            height: 22,
                            fontSize: '0.7rem',
                            bgcolor: isSat
                              ? theme.m3.infoContainer
                              : isScc
                                ? theme.m3.tertiaryContainer
                                : c.is_serving
                                  ? theme.m3.primaryContainer
                                  : theme.m3.surfaceContainerHigh,
                            color: isSat
                              ? theme.m3.onInfoContainer
                              : isScc
                                ? theme.m3.onTertiaryContainer
                                : c.is_serving
                                  ? theme.m3.onPrimaryContainer
                                  : theme.m3.onSurfaceVariant,
                          }}
                        />
                      </TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont, whiteSpace: 'nowrap' }}>{c.rat_name || '-'}</TableCell>
                      <TableCell sx={{ whiteSpace: 'nowrap' }}>
                        {c.operator || '-'} {c.plmn ? `(${c.plmn})` : ''}
                      </TableCell>
                      <TableCell sx={{ fontWeight: 600 }}>{c.band || '-'}</TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont, whiteSpace: 'nowrap' }}>{bwText}</TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont, whiteSpace: 'nowrap' }}>
                        {c.scs_khz != null ? `${c.scs_khz}k` : '-'}
                      </TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{c.arfcn ?? '-'}</TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{c.freq_mhz ?? '-'}</TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont, fontWeight: 600 }}>{c.pci ?? '-'}</TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{c.enb_id ?? '-'}</TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{c.sector_id ?? '-'}</TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont, whiteSpace: 'nowrap' }}>
                        {c.tac_dec != null && c.tac ? `${c.tac_dec} · ${c.tac}` : c.tac_dec != null ? String(c.tac_dec) : c.tac || '-'}
                      </TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont, fontWeight: 600, color: rsrpColor(c.rsrp) }}>
                        {c.rsrp != null && c.rsrp < 0 ? c.rsrp : '-'}
                      </TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{c.rsrq ?? '-'}</TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont, fontWeight: 600, color: sinrColor(c.sinr) }}>
                        {c.sinr ?? '-'}
                      </TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont, whiteSpace: 'nowrap' }}>
                        {c.ri != null ? `R${c.ri}` : '-'}
                      </TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont, whiteSpace: 'nowrap', fontSize: '0.73rem' }}>
                        {modMcsText}
                      </TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont, whiteSpace: 'nowrap', fontSize: '0.73rem' }}>
                        {cqiPrbText}
                      </TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont, whiteSpace: 'nowrap' }}>
                        {(() => {
                          const cellIs3g = /3G|UMTS|WCDMA|HSPA/i.test(c.rat_name || '') || [2, 4, 5, 6].includes(Number(c.rat));
                          const dLbl = cellIs3g ? 'UE TX' : 'PUSCH';
                          const cLbl = cellIs3g ? 'DPCCH' : 'PUCCH';
                          const ctrlVal = c.pucch_tx_pwr ?? c.tx_pwr;
                          if (c.pusch_tx_pwr != null || c.pucch_tx_pwr != null) {
                            return (
                              <Tooltip title={`${dLbl} (${cellIs3g ? 'total/dados' : 'dados'}): ${c.pusch_tx_pwr ?? '--'} dBm · ${cLbl} (controle): ${ctrlVal ?? '--'} dBm`}>
                                <span>
                                  {cellIs3g ? 'TX' : 'P'} {c.pusch_tx_pwr ?? '-'} / {cellIs3g ? 'D' : 'C'} {ctrlVal ?? '-'}
                                </span>
                              </Tooltip>
                            );
                          }
                          return c.tx_pwr != null ? `${c.tx_pwr}` : '-';
                        })()}
                      </TableCell>
                    </TableRow>
                  );
                })
              )}
            </TableBody>
          </Table>
        </TableContainer>
      </Card>

      {/* Row 4: Estimated Tower + CA/AMBR & Sessions */}
      <Grid container spacing={2}>
        <Grid size={{ xs: 12, md: 6 }}>
          <Card sx={{ height: '100%' }}>
            <CardHeader
              title={
                <Stack direction="row" spacing={0.75} alignItems="center">
                  <PlaceRoundedIcon sx={{ fontSize: 18, color: 'primary.main' }} />
                  <span>{t('overview.estimatedTower')}</span>
                </Stack>
              }
              action={
                <Button size="small" endIcon={<ArrowForwardRoundedIcon />} onClick={() => setActiveTab('anatel')}>
                  {t('common.openMap')}
                </Button>
              }
            />
            <CardContent>
              {!telemetry?.estimated_towers?.length ? (
                <Typography variant="body2" color="text.secondary">
                  {t('overview.estimatedTowerHint')}
                </Typography>
              ) : (
                <Stack spacing={1}>
                  {telemetry.estimated_towers.slice(0, 5).map((tw, i) => (
                    <Box
                      key={`${tw.station_id}-${i}`}
                      sx={{
                        p: 1,
                        borderRadius: 2.5,
                        bgcolor: theme.m3.surfaceContainer,
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        gap: 1,
                      }}
                    >
                      <Box>
                        <Typography variant="body2" fontWeight={600}>
                          #{i + 1} {tw.entity} (#{tw.station_id})
                        </Typography>
                        <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }}>
                          {tw.city}/{tw.uf} · {tw.bands_text}
                        </Typography>
                      </Box>
                      <Stack direction="row" spacing={0.5} alignItems="center">
                        <Chip size="small" label={`${tw.distance_km} km`} />
                        <Chip size="small" variant="outlined" label={`${tw.bearing_from_user}°`} />
                        {tw.has_massive_mimo && (
                          <Chip
                            size="small"
                            label="mMIMO"
                            sx={{ bgcolor: theme.m3.tertiaryContainer, color: theme.m3.onTertiaryContainer }}
                          />
                        )}
                      </Stack>
                    </Box>
                  ))}
                </Stack>
              )}
            </CardContent>
          </Card>
        </Grid>

        <Grid size={{ xs: 12, md: 6 }}>
          <Card sx={{ height: '100%' }}>
            <CardHeader
              title={
                <Stack direction="row" spacing={0.75} alignItems="center">
                  <SpeedRoundedIcon sx={{ fontSize: 18, color: 'primary.main' }} />
                  <span>{t('overview.caSessions')}</span>
                </Stack>
              }
            />
            <CardContent>
              {(ca?.summary || Object.keys(rf).length > 0) && (
                <Box
                  sx={{
                    p: 1,
                    mb: 1.5,
                    borderRadius: 2.5,
                    bgcolor: theme.m3.surfaceContainer,
                    fontFamily: theme.m3.monoFont,
                    fontSize: '0.74rem',
                    whiteSpace: 'pre-wrap',
                  }}
                >
                  {[
                    `CA: ${ca?.summary || rf.ca_band_info || '-'}`,
                    `LTE AMBR: ${(rf.lte_ambr || '-').split('\n')[0]}  |  NR AMBR: ${(rf.nr_ambr || '-').split('\n')[0]}`,
                    `LTE Tput: ${(rf.lte_throughput || '-').split('\n')[0]}  |  NR Tput: ${(rf.nr_throughput || '-').split('\n')[0]}`,
                  ].join('\n')}
                </Box>
              )}
              <TableContainer sx={{ maxHeight: 170 }}>
                <Table size="small" stickyHeader>
                  <TableHead>
                    <TableRow>
                      <TableCell>ID</TableCell>
                      <TableCell>{t('overview.session')}</TableCell>
                      <TableCell>{t('overview.samples')}</TableCell>
                      <TableCell align="right">{t('overview.export')}</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {!sessions.length ? (
                      <TableRow>
                        <TableCell colSpan={4} align="center" sx={{ color: 'text.secondary' }}>
                          {t('overview.noSessions')}
                        </TableCell>
                      </TableRow>
                    ) : (
                      sessions.map((s) => (
                        <TableRow key={s.id}>
                          <TableCell>{s.id}</TableCell>
                          <TableCell>{s.name}</TableCell>
                          <TableCell>{s.sample_count}</TableCell>
                          <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                            <Button
                              size="small"
                              component="a"
                              href={`/api/sessions/${s.id}/export?fmt=csv${pinQuery}`}
                              startIcon={<DownloadRoundedIcon sx={{ fontSize: 14 }} />}
                            >
                              CSV
                            </Button>
                            <Button
                              size="small"
                              component="a"
                              href={`/api/sessions/${s.id}/export?fmt=jsonl${pinQuery}`}
                            >
                              JSONL
                            </Button>
                            <IconButton size="small" color="error" onClick={() => handleDeleteSession(s.id)}>
                              <DeleteOutlineRoundedIcon sx={{ fontSize: 16 }} />
                            </IconButton>
                          </TableCell>
                        </TableRow>
                      ))
                    )}
                  </TableBody>
                </Table>
              </TableContainer>
            </CardContent>
          </Card>
        </Grid>
      </Grid>
    </Stack>
  );
};
