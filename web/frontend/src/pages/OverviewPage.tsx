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

  const bandHeadline = ca?.combo || srv?.band || '-';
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
    if (ca?.scs_khz) parts.push(`SCS ${ca.scs_khz} kHz`);
    if (ca?.tx_pwr != null) parts.push(`TX ${ca.tx_pwr} dBm`);
    if (wc?.downlinkModType) parts.push(`${wc.downlinkModType}/${wc.uplinkModType ?? '-'}`);
    return parts.length ? parts.join(' · ') : undefined;
  }, [ca, wc]);

  const cellScore = useMemo<number | null>(() => {
    if (!srv) return null;
    const validRsrp = srv.rsrp != null && srv.rsrp < 0 ? srv.rsrp : null;
    const validSinr = srv.sinr != null ? srv.sinr : null;
    if (validRsrp === null && validSinr === null) return null;
    const rScore = validRsrp !== null ? Math.max(0, Math.min(100, ((validRsrp + 125) / 50) * 100)) : null;
    const sScore = validSinr !== null ? Math.max(0, Math.min(100, ((validSinr + 5) / 30) * 100)) : null;
    if (rScore !== null && sScore !== null) return Math.round(rScore * 0.6 + sScore * 0.4);
    return Math.round((rScore ?? sScore) as number);
  }, [srv]);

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
  const wanIface = telemetry?.wan_iface || 'ccmni2';
  const portItems = [
    { id: wanIface, label: 'WAN', sub: wanIface, up: Boolean(telemetry?.ipv4) },
    { id: 'eth0', label: 'ETH0', sub: 'LAN', up: Boolean(sys.ports?.eth0?.up) },
    { id: 'eth1', label: 'ETH1', sub: '2.5G', up: Boolean(sys.ports?.eth1?.up) },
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
                    ? `Starlink Connected (${telemetry?.ipv4})`
                    : sl.satellite_detected
                      ? `Starlink Signal · EARFCN ${sl.config?.earfcn ?? 3425}`
                      : `Hunting Starlink · EARFCN ${sl.config?.earfcn ?? 3425}`}
                </Typography>
                <Typography variant="caption" sx={{ opacity: 0.88, fontFamily: theme.m3.monoFont }}>
                  {sl.satellite_detected
                    ? `Pass #${sl.current_pass_id ?? '-'} · PCIs: ${(sl.current_pcis || []).join(', ') || '-'} · RSRP ${sl.best_rsrp ?? '--'} · SINR ${sl.best_sinr ?? '--'}`
                    : `mobiledog ${mdogLabel} · ${(telemetry?.cereg_raw || '').split('\n')[0]}`}
                </Typography>
              </Box>
              <Stack direction="row" spacing={1}>
                <Button size="small" variant="contained" onClick={() => restoreNormalQuick('5g')}>
                  {t('overview.restore5g')}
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
                    telemetry?.ipv4
                      ? t('overview.online')
                      : isRegistered
                        ? t('overview.registered')
                        : t('overview.noSignal')
                  }
                  sx={{
                    bgcolor: telemetry?.ipv4
                      ? theme.m3.successContainer
                      : isRegistered
                        ? theme.m3.warningContainer
                        : theme.m3.errorContainer,
                    color: telemetry?.ipv4
                      ? theme.m3.onSuccessContainer
                      : isRegistered
                        ? theme.m3.onWarningContainer
                        : theme.m3.onErrorContainer,
                  }}
                />
              </Stack>
              <Typography variant="h6" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 600 }}>
                {srv ? `${bandHeadline} · ${srv.rat_name || '-'}` : telemetry?.rat_pref_name || '--'}
              </Typography>
              <Stack direction="row" spacing={0.5} alignItems="center" flexWrap="wrap" sx={{ mt: 0.25, mb: 0.25 }}>
                {ca?.is_ca && (
                  <Chip
                    size="small"
                    label={`CA ${ca.carrier_count}CC`}
                    sx={{
                      height: 19,
                      fontSize: '0.68rem',
                      fontFamily: theme.m3.monoFont,
                      bgcolor: theme.m3.tertiaryContainer,
                      color: theme.m3.onTertiaryContainer,
                    }}
                  />
                )}
                {ca?.total_dl_bw_mhz != null && (
                  <Chip
                    size="small"
                    variant="outlined"
                    label={`${ca.total_dl_bw_mhz} MHz DL`}
                    sx={{ height: 19, fontSize: '0.68rem', fontFamily: theme.m3.monoFont }}
                  />
                )}
              </Stack>
              <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }}>
                {srv
                  ? `ARFCN ${srv.arfcn ?? '-'} · PCI ${srv.pci ?? '-'} · ${srv.operator || '-'}`
                  : (telemetry?.cereg_raw || '--').split('\n')[0]}
              </Typography>
              <LinearProgress
                variant="determinate"
                value={cellScore ?? 0}
                color={cellScore == null ? 'inherit' : cellScore >= 70 ? 'success' : cellScore >= 40 ? 'warning' : 'error'}
                sx={{ mt: 1.25, mb: 1, height: 6, borderRadius: 3 }}
              />
              <Stack direction="row" justifyContent="space-between" sx={{ fontFamily: theme.m3.monoFont, fontSize: '0.75rem' }}>
                <Box component="span" sx={{ color: rsrpColor(srv?.rsrp) }}>
                  RSRP {srv?.rsrp != null && srv.rsrp < 0 ? srv.rsrp : '--'}
                </Box>
                <Box component="span" sx={{ color: sinrColor(srv?.sinr) }}>
                  SINR {srv?.sinr ?? '--'}
                </Box>
                <Box component="span" color="text.secondary">
                  RSRQ {srv?.rsrq ?? '--'}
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
                EARFCN {sl.config?.earfcn ?? 3425}
              </Typography>
              <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }}>
                {sl.satellite_detected
                  ? `RSRP ${sl.best_rsrp ?? '--'} · SINR ${sl.best_sinr ?? '--'}`
                  : `PLMN ${sl.config?.plmn || '72435'} · B7`}
              </Typography>
              <Stack direction="row" justifyContent="space-between" sx={{ mt: 1, fontFamily: theme.m3.monoFont, fontSize: '0.75rem' }}>
                <span>PCIs: {(sl.current_pcis || []).join(',') || '--'}</span>
                <span>IP: {sl.satellite_has_ip ? telemetry?.ipv4 : '--'}</span>
              </Stack>
              <Box sx={{ flexGrow: 1 }} />
              <Stack direction="row" spacing={0.75} alignItems="center" mt={1.5}>
                <Button size="small" variant="contained" onClick={activateStarlinkQuick} sx={{ flex: 1 }}>
                  {t('overview.lock3425')}
                </Button>
                <Button size="small" variant="outlined" onClick={() => restoreNormalQuick('5g')}>
                  5G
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
              <Stack direction="row" spacing={0.75} mb={2}>
                {portItems.map((p) => (
                  <Box
                    key={p.id}
                    sx={{
                      flex: 1,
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
                    <Typography variant="caption" sx={{ fontSize: '0.65rem', opacity: 0.85 }}>
                      {p.sub}
                    </Typography>
                  </Box>
                ))}
              </Stack>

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
                      {sys.cpu_mhz ? `${sys.cpu_mhz} MHz` : 'MT6890'} · {sys.cpu_gov || '--'}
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
                      {fan?.pct ?? 0}%
                    </Typography>
                    <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }}>
                      {fan?.gear_name || 'OFF'} · {fan?.rpm != null ? `${fan.rpm} RPM` : `${fan?.peak_temp ?? '--'} °C`}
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
                <TableCell>{t('overview.arfcn')}</TableCell>
                <TableCell>{t('overview.freq')}</TableCell>
                <TableCell>{t('overview.pci')}</TableCell>
                <TableCell>{t('overview.enb')}</TableCell>
                <TableCell>{t('overview.sector')}</TableCell>
                <TableCell>{t('overview.tac')}</TableCell>
                <TableCell>{t('overview.rsrp')}</TableCell>
                <TableCell>{t('overview.rsrq')}</TableCell>
                <TableCell>{t('overview.sinr')}</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {!telemetry?.cells?.length ? (
                <TableRow>
                  <TableCell colSpan={14} align="center" sx={{ py: 2.5, color: 'text.secondary' }}>
                    {t('overview.noCells')}
                  </TableCell>
                </TableRow>
              ) : (
                telemetry.cells.map((c, idx) => {
                  const isSat = c.arfcn === (sl.config?.earfcn ?? 3425) || c.plmn === (sl.config?.plmn || '72435');
                  const isScc = Boolean(c.is_scc);
                  const roleLabel = isSat ? 'SAT' : c.ca_role || (c.is_serving ? 'SERV' : 'NEIGH');
                  const bwText =
                    c.dl_bw_mhz != null && c.ul_bw_mhz != null
                      ? `${c.dl_bw_mhz}/${c.ul_bw_mhz} M`
                      : c.dl_bw_mhz != null
                        ? `${c.dl_bw_mhz} M`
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
                      <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{c.rat_name || '-'}</TableCell>
                      <TableCell>
                        {c.operator || '-'} {c.plmn ? `(${c.plmn})` : ''}
                      </TableCell>
                      <TableCell sx={{ fontWeight: 600 }}>{c.band || '-'}</TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont, whiteSpace: 'nowrap' }}>{bwText}</TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{c.arfcn ?? '-'}</TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{c.freq_mhz ?? '-'}</TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont, fontWeight: 600 }}>{c.pci ?? '-'}</TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{c.enb_id ?? '-'}</TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{c.sector_id ?? '-'}</TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{c.tac || '-'}</TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont, fontWeight: 600, color: rsrpColor(c.rsrp) }}>
                        {c.rsrp != null && c.rsrp < 0 ? c.rsrp : '-'}
                      </TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{c.rsrq ?? '-'}</TableCell>
                      <TableCell sx={{ fontFamily: theme.m3.monoFont, fontWeight: 600, color: sinrColor(c.sinr) }}>
                        {c.sinr ?? '-'}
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
