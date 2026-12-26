import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CardHeader,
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
  InputAdornment,
  InputLabel,
  MenuItem,
  Select,
  Slider,
  Stack,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Typography,
  useTheme,
} from '@mui/material';
import VisibilityRoundedIcon from '@mui/icons-material/VisibilityRounded';
import VisibilityOffRoundedIcon from '@mui/icons-material/VisibilityOffRounded';
import RefreshRoundedIcon from '@mui/icons-material/RefreshRounded';
import FileDownloadRoundedIcon from '@mui/icons-material/FileDownloadRounded';
import SpeedRoundedIcon from '@mui/icons-material/SpeedRounded';
import {
  Chart as ChartJS,
  BarElement,
  CategoryScale,
  LinearScale,
  Legend,
  Tooltip as ChartTooltip,
} from 'chart.js';
import { Bar } from 'react-chartjs-2';
import { useTranslation } from 'react-i18next';
import { apiFetch, isApiSuccess, isModemError } from '../api/client';
import { CatalogAutocomplete } from '../components/CatalogAutocomplete';
import { ConsoleBox } from '../components/ConsoleBox';
import { useApp } from '../context/AppContext';
import { AC_IWPRIV, AC_REGDOMAIN } from '../data/catalogs';
import type { Wifi160Base2Status } from '../types/api';

ChartJS.register(BarElement, CategoryScale, LinearScale, Legend, ChartTooltip);

const CHANNELS_5G = [0, 36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128, 132, 136, 140, 144, 149, 153, 157, 161, 165];
const VALID_160_CHANNELS = new Set([36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128]);
const normEnable = (v: unknown): '1' | '0' => (String(v ?? '0').trim() === '1' ? '1' : '0');

interface SsidForm {
  ssid: string;
  password: string;
  has_password: boolean;
  mode_enabled: string;
  hidden: boolean;
  isolation: boolean;
}

interface Radio2Form {
  enable: string;
  autoChannelEnable: string;
  channel: string;
  operatingChannelBandwidth: string;
  transmitPower: string;
  operatingStandards: string;
  regulatoryDomain: string;
  beaconPeriod: string;
  DTIMPeriod: string;
  RTSThreshold: string;
  ATFEnable: string;
}

interface Radio5Form {
  enable: string;
  autoChannelEnable: string;
  channel: string;
  operatingChannelBandwidth: string;
  transmitPower: string;
  operatingStandards: string;
  regulatoryDomain: string;
  beaconPeriod: string;
  DTIMPeriod: string;
  RTSThreshold: string;
  IEEE80211hEnabled: string;
  ATFEnable: string;
}

export const WifiPage: React.FC = () => {
  const { t } = useTranslation();
  const theme = useTheme();
  const { telemetry, wsStatus, wifi160Guard, setWifi160Guard, setBootAll, notify } = useApp();
  const prevWsStatusRef = useRef(wsStatus);

  const [stacks, setStacks] = useState({ ra0: '1,0,0,0,0,0', rai0: '2,0,0,0,0,0' });
  const [showPass2, setShowPass2] = useState(false);
  const [showPass5, setShowPass5] = useState(false);

  const [ssid2, setSsid2] = useState<SsidForm>({
    ssid: '',
    password: '',
    has_password: false,
    mode_enabled: 'WPA2-WPA3-Personal',
    hidden: false,
    isolation: false,
  });
  const [ssid5, setSsid5] = useState<SsidForm>({
    ssid: '',
    password: '',
    has_password: false,
    mode_enabled: 'WPA2-WPA3-Personal',
    hidden: false,
    isolation: false,
  });

  const telRadios = telemetry?.wifi_radios || telemetry?.web?.wifi_radios || [];
  const telR2 = telRadios.find((x) => x.name === 'ra0');
  const telR5 = telRadios.find((x) => x.name === 'rai0');

  const [wifiLoaded, setWifiLoaded] = useState(false);
  const [tr181Warning, setTr181Warning] = useState<string | null>(null);

  const [r2, setR2] = useState<Radio2Form>(() => ({
    enable: telR2?.enable != null ? normEnable(telR2.enable) : '',
    autoChannelEnable: '0',
    channel: '1',
    operatingChannelBandwidth: '20MHz',
    transmitPower: '100',
    operatingStandards: 'b,g,n,ax',
    regulatoryDomain: 'BR',
    beaconPeriod: '100',
    DTIMPeriod: '1',
    RTSThreshold: '2347',
    ATFEnable: '1',
  }));
  const [r5, setR5] = useState<Radio5Form>(() => ({
    enable: telR5?.enable != null ? normEnable(telR5.enable) : '',
    autoChannelEnable: '0',
    channel: '36',
    operatingChannelBandwidth: '80MHz',
    transmitPower: '100',
    operatingStandards: 'a,n,ac,ax',
    regulatoryDomain: 'BR',
    beaconPeriod: '100',
    DTIMPeriod: '1',
    RTSThreshold: '2347',
    IEEE80211hEnabled: '0',
    ATFEnable: '1',
  }));

  const [txpLive2, setTxpLive2] = useState(100);
  const [txpLive5, setTxpLive5] = useState(100);
  const [driver5, setDriver5] = useState<{ is_160mhz?: boolean; channel?: number; cen_ch?: number }>({});
  const [base2, setBase2] = useState<Wifi160Base2Status>({});
  const [savingRadio, setSavingRadio] = useState(false);
  const [statsText, setStatsText] = useState('--');
  const [statHdr2, setStatHdr2] = useState('');
  const [statHdr5, setStatHdr5] = useState('');
  const [clients, setClients] = useState<Array<Record<string, string>>>([]);

  const [iwIface, setIwIface] = useState<'rai0' | 'ra0'>('rai0');
  const [iwParam, setIwParam] = useState('');
  const [iwVal, setIwVal] = useState('');

  const [surveyIface, setSurveyIface] = useState<'ra0' | 'rai0'>('ra0');
  const [surveyNets, setSurveyNets] = useState<Array<Record<string, any>>>([]);
  const [surveyCounts, setSurveyCounts] = useState<Record<string, number>>({});
  const [surveyLoading, setSurveyLoading] = useState(false);

  const [diagOpen, setDiagOpen] = useState(false);
  const [diagLoading, setDiagLoading] = useState(false);
  const [diagMode, setDiagMode] = useState<'lan_5' | 'lan_10' | 'instant' | 'manual_5' | 'manual_10'>('lan_10');
  const [diagIncludeSurvey, setDiagIncludeSurvey] = useState(true);
  const [diagRedactSsid, setDiagRedactSsid] = useState(false);
  const [diagRedactMac, setDiagRedactMac] = useState(false);
  const [diagLoadUrl, setDiagLoadUrl] = useState('');
  const [diagNote, setDiagNote] = useState('');
  const [diagResult, setDiagResult] = useState<Record<string, any> | null>(null);

  const [spdOpen, setSpdOpen] = useState(false);
  const [spdLoading, setSpdLoading] = useState(false);
  const [spdMode, setSpdMode] = useState<'both' | 'dl' | 'ul'>('both');
  const [spdSecs, setSpdSecs] = useState<number>(8);
  const [spdStreams, setSpdStreams] = useState<number>(8);
  const [spdResult, setSpdResult] = useState<Record<string, any> | null>(null);

  const runLanSpeedtest = async () => {
    setSpdLoading(true);
    try {
      const res = await apiFetch<Record<string, any>>('/api/wifi/speedtest', {
        method: 'POST',
        body: JSON.stringify({
          duration_secs: spdSecs,
          streams: spdStreams,
          mode: spdMode,
          iface: 'rai0',
        }),
      });
      setSpdResult(res);
    } catch (e) {
      notify((e as Error).message, 'error');
    } finally {
      setSpdLoading(false);
    }
  };

  const downloadDiagJson = (bundle: Record<string, any>) => {
    const filename = String(bundle.filename || 'nx620v_wifi_diag.json');
    const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: 'application/json;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const runWifiDiagnostic = async () => {
    setDiagLoading(true);
    try {
      const useLan = diagMode === 'lan_5' || diagMode === 'lan_10';
      const loadSecs =
        diagMode === 'lan_5' || diagMode === 'manual_5'
          ? 5
          : diagMode === 'lan_10' || diagMode === 'manual_10'
            ? 10
            : 0;
      const isManual = diagMode === 'manual_5' || diagMode === 'manual_10';
      const res = await apiFetch<Record<string, any>>('/api/wifi/diagnostic', {
        method: 'POST',
        body: JSON.stringify({
          load_secs: loadSecs,
          include_survey: diagIncludeSurvey,
          redact_ssid: diagRedactSsid,
          redact_mac: diagRedactMac,
          load_url: isManual ? diagLoadUrl.trim() : '',
          client_note: diagNote.trim(),
          use_lan_speedtest: useLan,
        }),
      });
      setDiagResult(res);
      downloadDiagJson(res);
      notify(t('wifi.diagSaved', { file: res.filename || 'nx620v_wifi_diag.json' }), 'success');
    } catch (e) {
      notify((e as Error).message, 'error');
    } finally {
      setDiagLoading(false);
    }
  };

  const loadWifiFull = useCallback(async () => {
    try {
      const d = await apiFetch<any>('/api/wifi/state');
      const errs = d.errors && typeof d.errors === 'object' ? Object.values(d.errors).filter(Boolean) : [];
      if (errs.length > 0) {
        setTr181Warning(String(errs[0]));
      } else {
        setTr181Warning(null);
      }
      const rad2 = (d.radios || []).find((x: any) => x.name === 'ra0');
      const rad5 = (d.radios || []).find((x: any) => x.name === 'rai0');
      if (rad2) {
        setStacks((p) => ({ ...p, ra0: rad2.stack || p.ra0 }));
        setR2({
          enable: normEnable(rad2.enable),
          autoChannelEnable: rad2.autoChannelEnable || '0',
          channel: rad2.channel || '1',
          operatingChannelBandwidth: rad2.operatingChannelBandwidth || '20MHz',
          transmitPower: ['100', '75', '50', '25'].includes(String(rad2.transmitPower)) ? String(rad2.transmitPower) : '100',
          operatingStandards: rad2.operatingStandards || 'b,g,n,ax',
          regulatoryDomain: (rad2.regulatoryDomain || 'BR').trim(),
          beaconPeriod: rad2.beaconPeriod || '100',
          DTIMPeriod: rad2.DTIMPeriod || '1',
          RTSThreshold: rad2.RTSThreshold || '2347',
          ATFEnable: rad2.ATFEnable || '1',
        });
        setTxpLive2(parseInt(rad2.transmitPower || '100', 10) || 100);
      }
      if (rad5) {
        const d5 = d.driver_5g || {};
        setDriver5(d5);
        setStacks((p) => ({ ...p, rai0: rad5.stack || p.rai0 }));
        const en5 = normEnable(rad5.enable);
        const rawCh5 = String(en5 === '1' && d5.is_160mhz && d5.channel ? d5.channel : rad5.channel || '36');
        const safeCh5 = CHANNELS_5G.includes(Number(rawCh5)) ? rawCh5 : '36';
        setR5({
          enable: en5,
          autoChannelEnable: rad5.autoChannelEnable || '0',
          channel: safeCh5,
          operatingChannelBandwidth: en5 === '1' && d5.is_160mhz ? '160MHz' : rad5.operatingChannelBandwidth || '80MHz',
          transmitPower: ['100', '75', '50', '25'].includes(String(rad5.transmitPower)) ? String(rad5.transmitPower) : '100',
          operatingStandards: rad5.operatingStandards || 'a,n,ac,ax',
          regulatoryDomain: (rad5.regulatoryDomain || 'BR').trim(),
          beaconPeriod: rad5.beaconPeriod || '100',
          DTIMPeriod: rad5.DTIMPeriod || '1',
          RTSThreshold: rad5.RTSThreshold || '2347',
          IEEE80211hEnabled: rad5.IEEE80211hEnabled || '0',
          ATFEnable: rad5.ATFEnable || '1',
        });
        setTxpLive5(parseInt(rad5.transmitPower || '100', 10) || 100);
      }
      if (rad2 || rad5) {
        setWifiLoaded(true);
      }
      if (d.base2) setBase2(d.base2);
      if (d.guard_160) setWifi160Guard(d.guard_160);
      if (d.primary_networks?.ra0) {
        const pn = d.primary_networks.ra0;
        setSsid2({
          ssid: pn.ssid || '',
          password: '',
          has_password: Boolean(pn.has_password || pn.password),
          mode_enabled: pn.mode_enabled || 'WPA2-WPA3-Personal',
          hidden: Boolean(pn.hidden),
          isolation: Boolean(pn.isolation),
        });
      }
      if (d.primary_networks?.rai0) {
        const pn = d.primary_networks.rai0;
        setSsid5({
          ssid: pn.ssid || '',
          password: '',
          has_password: Boolean(pn.has_password || pn.password),
          mode_enabled: pn.mode_enabled || 'WPA2-WPA3-Personal',
          hidden: Boolean(pn.hidden),
          isolation: Boolean(pn.isolation),
        });
      }
      const s2 = d.stats?.ra0 || {};
      const s5 = d.stats?.rai0 || {};
      setStatHdr2(`${s2.temp_c ?? '--'}°C · Util ${s2.channel_util_pct ?? '--'}% · TX PER ${s2.tx_per_pct ?? '--'}% · RX ${s2.rx_per_pct ?? '--'}%`);
      setStatHdr5(`${s5.temp_c ?? '--'}°C · Util ${s5.channel_util_pct ?? '--'}% · TX PER ${s5.tx_per_pct ?? '--'}% · RX ${s5.rx_per_pct ?? '--'}%`);
      setStatsText(`=== ra0 ===\n${s2.raw || ''}\n\n=== rai0 ===\n${s5.raw || ''}`);
      setClients(d.clients || []);
    } catch (e) {
      notify((e as Error).message, 'error');
    }
  }, [notify, setWifi160Guard]);

  useEffect(() => {
    loadWifiFull();
  }, [loadWifiFull]);

  // Ao recuperar conexão com o roteador (error/reconnecting -> live), recarrega estado Wi-Fi sem precisar de F5
  useEffect(() => {
    const prev = prevWsStatusRef.current;
    prevWsStatusRef.current = wsStatus;
    if (wsStatus === 'live' && (prev === 'error' || prev === 'reconnecting')) {
      void loadWifiFull();
    }
  }, [wsStatus, loadWifiFull]);

  const wl2 = telemetry?.wifi_live?.ra0;
  const wl5 = telemetry?.wifi_live?.rai0;
  const liveHdr2 =
    r2.enable === '0'
      ? t('common.off')
      : wl2?.temp_c != null
        ? `${wl2.temp_c}°C · Util ${wl2.util_pct ?? '--'}% · TX PER ${wl2.tx_per ?? '--'}% · RX ${wl2.rx_per ?? '--'}%`
        : statHdr2;
  const liveHdr5 =
    r5.enable === '0'
      ? t('common.off')
      : wl5?.temp_c != null
        ? `${wl5.temp_c}°C · Util ${wl5.util_pct ?? '--'}% · TX PER ${wl5.tx_per ?? '--'}% · RX ${wl5.rx_per ?? '--'}%`
        : statHdr5;

  const saveSsid = async (iface: 'ra0' | 'rai0') => {
    const f = iface === 'ra0' ? ssid2 : ssid5;
    if (!f.ssid.trim()) {
      notify('SSID required', 'warning');
      return;
    }
    const ssidBytes = new TextEncoder().encode(f.ssid.trim()).length;
    if (ssidBytes > 32) {
      notify('SSID excede 32 bytes UTF-8', 'warning');
      return;
    }
    if (f.mode_enabled !== 'None') {
      if (f.password) {
        const pwBytes = new TextEncoder().encode(f.password).length;
        if (pwBytes < 8 || pwBytes > 63) {
          notify('Password must be 8–63 bytes', 'warning');
          return;
        }
      } else if (!f.has_password) {
        notify('Password required for WPA security', 'warning');
        return;
      }
    }
    try {
      const r = await apiFetch('/api/wifi/ssid', {
        method: 'POST',
        body: JSON.stringify({
          iface,
          ssid: f.ssid.trim(),
          password: f.password || null,
          mode_enabled: f.mode_enabled,
          hidden: f.hidden,
          isolation: f.isolation,
        }),
      });
      const ok = isApiSuccess(r);
      notify(
        ok
          ? `Wi-Fi ${iface} saved${r.reapplied_160mhz ? ' (+ 160 MHz)' : ''}`
          : `Wi-Fi ${iface} failed (${r.error || r.errorcode || 'error'})`,
        ok ? 'success' : 'error'
      );
      setTimeout(loadWifiFull, 1500);
    } catch (e) {
      notify((e as Error).message, 'error');
    }
  };

  const saveRadio = async (iface: 'ra0' | 'rai0') => {
    setSavingRadio(true);
    try {
      const updates =
        iface === 'ra0'
          ? { ...r2, regulatoryDomain: r2.regulatoryDomain.trim().toUpperCase().padEnd(3, ' ') }
          : { ...r5, regulatoryDomain: r5.regulatoryDomain.trim().toUpperCase().padEnd(3, ' ') };
      const r = await apiFetch('/api/wifi/radio', {
        method: 'POST',
        body: JSON.stringify({ stack: stacks[iface], updates }),
      });
      if (r.guard_160) setWifi160Guard(r.guard_160);
      if (r.base2) setBase2(r.base2);
      if (iface === 'rai0') {
        apiFetch('/api/suites/boot-all')
          .then((ba) => ba.boot_all && setBootAll(ba.boot_all))
          .catch(() => {});
      }
      const ok = isApiSuccess(r) || Boolean(r.bypass_160mhz);
      notify(
        r.bypass_160mhz
          ? `160 MHz aplicado (CH ${r.channel_160}) — aguardando CAC DFS legal e destravamento E0 (~75 s).`
          : ok
            ? `Wi-Fi ${iface} salvo (OK)`
            : `Falha ao salvar ${iface} (${r.error || r.errorcode})`,
        ok ? 'success' : 'error'
      );
      setTimeout(loadWifiFull, r.bypass_160mhz ? 3000 : 1500);
    } catch (e) {
      notify((e as Error).message, 'error');
    } finally {
      setSavingRadio(false);
    }
  };

  const toggleGuard160 = async (nextEnabled: boolean) => {
    try {
      const chVal = parseInt(r5.channel, 10);
      const ch = nextEnabled ? (VALID_160_CHANNELS.has(chVal) ? chVal : 36) : wifi160Guard?.channel ?? 36;
      const g = await apiFetch('/api/wifi/guard-160', {
        method: 'POST',
        body: JSON.stringify({ enabled: nextEnabled, channel: ch }),
      });
      setWifi160Guard(g);
      const ba = await apiFetch('/api/suites/boot-all');
      if (ba.boot_all) setBootAll(ba.boot_all);
      notify(`${t('common.bootReapply')}: ${g.enabled ? `ON (CH ${g.channel})` : 'OFF'}`, 'success');
    } catch (e) {
      notify((e as Error).message, 'error');
    }
  };

  const runIwpriv = async (iface: string, param: string, value: string) => {
    if (!param.trim()) return;
    try {
      const r = await apiFetch('/api/wifi/iwpriv', {
        method: 'POST',
        body: JSON.stringify({ iface, param: param.trim(), value: String(value).trim() }),
      });
      const failed = r.ok === false || isModemError(r.output);
      notify(`${r.cmd} → ${r.output}`, failed ? 'error' : 'success');
    } catch (e) {
      notify((e as Error).message, 'error');
    }
  };

  const runSurvey = async (iface: 'ra0' | 'rai0') => {
    setSurveyIface(iface);
    setSurveyLoading(true);
    try {
      const r = await apiFetch(`/api/wifi/survey?iface=${iface}`, { method: 'POST' });
      setSurveyNets(r.networks || []);
      setSurveyCounts(r.channel_counts || {});
      notify(`Survey ${iface}: ${r.count} networks`, 'success');
    } catch (e) {
      notify((e as Error).message, 'error');
    } finally {
      setSurveyLoading(false);
    }
  };

  const iwValOptions = useMemo(() => {
    const found = AC_IWPRIV.find((x) => x.cmd.toLowerCase() === iwParam.trim().toLowerCase());
    if (found?.values) return found.values;
    if (found?.val !== undefined) return [{ cmd: found.val, cat: 'Default', desc: found.hint || '' }];
    return [
      { cmd: '1', cat: 'ON', desc: 'Enable' },
      { cmd: '0', cat: 'OFF', desc: 'Disable' },
    ];
  }, [iwParam]);

  const surveyChartData = useMemo(() => {
    const chs = Object.keys(surveyCounts)
      .map(Number)
      .sort((a, b) => a - b);
    return {
      labels: chs.map((c) => `CH ${c}`),
      datasets: [
        {
          label: `${surveyIface}`,
          data: chs.map((c) => surveyCounts[c]),
          backgroundColor: surveyIface === 'ra0' ? theme.palette.success.main : theme.palette.info.main,
          borderRadius: 6,
        },
      ],
    };
  }, [surveyCounts, surveyIface, theme]);

  const renderSsidCard = (
    iface: 'ra0' | 'rai0',
    title: string,
    form: SsidForm,
    setForm: React.Dispatch<React.SetStateAction<SsidForm>>,
    showPass: boolean,
    setShowPass: React.Dispatch<React.SetStateAction<boolean>>
  ) => (
    <Card>
      <CardHeader
        title={title}
        action={
          <Button size="small" variant="contained" onClick={() => saveSsid(iface)}>
            {t('wifi.saveSsid')}
          </Button>
        }
      />
      <CardContent>
        <Grid container spacing={1.5}>
          <Grid size={{ xs: 12, sm: 6 }}>
            <TextField
              size="small"
              fullWidth
              label={t('wifi.ssidName')}
              value={form.ssid}
              onChange={(e) => setForm({ ...form, ssid: e.target.value })}
              slotProps={{ htmlInput: { maxLength: 32 } }}
            />
          </Grid>
          <Grid size={{ xs: 12, sm: 6 }}>
            <TextField
              size="small"
              fullWidth
              label={t('wifi.password')}
              placeholder={form.has_password ? t('dialogs.keepCurrent') : ''}
              type={showPass ? 'text' : 'password'}
              value={form.password}
              onChange={(e) => setForm({ ...form, password: e.target.value })}
              slotProps={{
                htmlInput: { maxLength: 63 },
                input: {
                  endAdornment: (
                    <InputAdornment position="end">
                      <IconButton size="small" onClick={() => setShowPass(!showPass)}>
                        {showPass ? <VisibilityOffRoundedIcon fontSize="small" /> : <VisibilityRoundedIcon fontSize="small" />}
                      </IconButton>
                    </InputAdornment>
                  ),
                },
              }}
            />
          </Grid>
          <Grid size={{ xs: 12, sm: 6 }}>
            <FormControl size="small" fullWidth>
              <InputLabel>{t('wifi.security')}</InputLabel>
              <Select
                label={t('wifi.security')}
                value={form.mode_enabled}
                onChange={(e) => setForm({ ...form, mode_enabled: e.target.value })}
              >
                <MenuItem value="WPA2-WPA3-Personal">WPA2 / WPA3-Personal</MenuItem>
                <MenuItem value="WPA3-Personal">WPA3-Personal</MenuItem>
                <MenuItem value="WPA2-Personal">WPA2-Personal</MenuItem>
                <MenuItem value="WPA-WPA2-Personal">WPA / WPA2-Personal</MenuItem>
                <MenuItem value="None">{t('wifi.openNet')}</MenuItem>
              </Select>
            </FormControl>
          </Grid>
          <Grid size={{ xs: 12, sm: 6 }} sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
            <FormControlLabel
              control={<Switch size="small" checked={form.hidden} onChange={(e) => setForm({ ...form, hidden: e.target.checked })} />}
              label={<Typography variant="body2">{t('wifi.hidden')}</Typography>}
            />
            <FormControlLabel
              control={<Switch size="small" checked={form.isolation} onChange={(e) => setForm({ ...form, isolation: e.target.checked })} />}
              label={<Typography variant="body2">{t('wifi.isolate')}</Typography>}
            />
          </Grid>
        </Grid>
      </CardContent>
    </Card>
  );

  return (
    <Stack spacing={2}>
      <Stack direction="row" spacing={1} justifyContent="flex-end" flexWrap="wrap" useFlexGap>
        <Button
          size="small"
          variant="outlined"
          startIcon={<SpeedRoundedIcon />}
          onClick={() => setSpdOpen(true)}
        >
          {t('wifi.spdBtn')}
        </Button>
        <Button
          size="small"
          variant="outlined"
          startIcon={<FileDownloadRoundedIcon />}
          onClick={() => setDiagOpen(true)}
        >
          {t('wifi.diagBtn')}
        </Button>
        <Button size="small" variant="outlined" startIcon={<RefreshRoundedIcon />} onClick={loadWifiFull}>
          {t('wifi.readFull')}
        </Button>
      </Stack>

      {tr181Warning && (
        <Alert severity="warning" variant="outlined">
          <Typography variant="caption">
            {t('wifi.tr181FallbackWarn', { error: tr181Warning })}
          </Typography>
        </Alert>
      )}

      {/* SSID Cards */}
      <Grid container spacing={2}>
        <Grid size={{ xs: 12, lg: 6 }}>
          {renderSsidCard('ra0', t('wifi.ssid24'), ssid2, setSsid2, showPass2, setShowPass2)}
        </Grid>
        <Grid size={{ xs: 12, lg: 6 }}>
          {renderSsidCard('rai0', t('wifi.ssid5'), ssid5, setSsid5, showPass5, setShowPass5)}
        </Grid>
      </Grid>

      {/* Radio TR-181 Cards */}
      <Grid container spacing={2}>
        <Grid size={{ xs: 12, lg: 6 }}>
          <Card>
            <CardHeader title={t('wifi.radio24')} subheader={liveHdr2 || undefined} />
            <CardContent>
              <Grid container spacing={1.5} mb={2}>
                <Grid size={{ xs: 6, sm: 4 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('wifi.state')}</InputLabel>
                    <Select
                      label={t('wifi.state')}
                      value={r2.enable}
                      displayEmpty
                      onChange={(e) => setR2({ ...r2, enable: e.target.value })}
                    >
                      {!r2.enable && (
                        <MenuItem value="" disabled>
                          --
                        </MenuItem>
                      )}
                      <MenuItem value="1">{t('common.on')}</MenuItem>
                      <MenuItem value="0">{t('common.off')}</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
                <Grid size={{ xs: 6, sm: 4 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('wifi.channelMode')}</InputLabel>
                    <Select
                      label={t('wifi.channelMode')}
                      value={r2.autoChannelEnable}
                      onChange={(e) => setR2({ ...r2, autoChannelEnable: e.target.value })}
                    >
                      <MenuItem value="0">{t('common.manual')}</MenuItem>
                      <MenuItem value="1">{t('common.auto')}</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
                <Grid size={{ xs: 6, sm: 4 }}>
                  <TextField
                    size="small"
                    type="number"
                    fullWidth
                    label={`${t('wifi.channel')} (1-13)`}
                    value={r2.channel}
                    onChange={(e) => setR2({ ...r2, channel: e.target.value })}
                    slotProps={{ htmlInput: { min: 1, max: 13 } }}
                  />
                </Grid>
                <Grid size={{ xs: 6, sm: 4 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('wifi.bandwidth')}</InputLabel>
                    <Select
                      label={t('wifi.bandwidth')}
                      value={r2.operatingChannelBandwidth}
                      onChange={(e) => setR2({ ...r2, operatingChannelBandwidth: e.target.value })}
                    >
                      <MenuItem value="20MHz">20 MHz</MenuItem>
                      <MenuItem value="40MHz">40 MHz</MenuItem>
                      <MenuItem value="Auto">Auto</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
                <Grid size={{ xs: 6, sm: 4 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('wifi.txPower')}</InputLabel>
                    <Select
                      label={t('wifi.txPower')}
                      value={['100', '75', '50', '25'].includes(r2.transmitPower) ? r2.transmitPower : '100'}
                      onChange={(e) => setR2({ ...r2, transmitPower: e.target.value })}
                    >
                      <MenuItem value="100">100%</MenuItem>
                      <MenuItem value="75">75%</MenuItem>
                      <MenuItem value="50">50%</MenuItem>
                      <MenuItem value="25">25%</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
                <Grid size={{ xs: 6, sm: 4 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('wifi.standard')}</InputLabel>
                    <Select
                      label={t('wifi.standard')}
                      value={r2.operatingStandards}
                      onChange={(e) => setR2({ ...r2, operatingStandards: e.target.value })}
                    >
                      <MenuItem value="b,g,n,ax">b/g/n/ax</MenuItem>
                      <MenuItem value="b,g,n">b/g/n</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
                <Grid size={{ xs: 6, sm: 3 }}>
                  <CatalogAutocomplete
                    label={t('wifi.country')}
                    value={r2.regulatoryDomain}
                    onChange={(v) => setR2({ ...r2, regulatoryDomain: v })}
                    options={AC_REGDOMAIN}
                  />
                </Grid>
                <Grid size={{ xs: 6, sm: 3 }}>
                  <TextField
                    size="small"
                    type="number"
                    fullWidth
                    label={t('wifi.beacon')}
                    value={r2.beaconPeriod}
                    onChange={(e) => setR2({ ...r2, beaconPeriod: e.target.value })}
                    slotProps={{ htmlInput: { min: 20, max: 1000 } }}
                  />
                </Grid>
                <Grid size={{ xs: 4, sm: 2 }}>
                  <TextField
                    size="small"
                    type="number"
                    fullWidth
                    label={t('wifi.dtim')}
                    value={r2.DTIMPeriod}
                    onChange={(e) => setR2({ ...r2, DTIMPeriod: e.target.value })}
                    slotProps={{ htmlInput: { min: 1, max: 255 } }}
                  />
                </Grid>
                <Grid size={{ xs: 4, sm: 2 }}>
                  <TextField
                    size="small"
                    type="number"
                    fullWidth
                    label={t('wifi.rts')}
                    value={r2.RTSThreshold}
                    onChange={(e) => setR2({ ...r2, RTSThreshold: e.target.value })}
                    slotProps={{ htmlInput: { min: 1, max: 2347 } }}
                  />
                </Grid>
                <Grid size={{ xs: 4, sm: 2 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('wifi.atf')}</InputLabel>
                    <Select label={t('wifi.atf')} value={r2.ATFEnable} onChange={(e) => setR2({ ...r2, ATFEnable: e.target.value })}>
                      <MenuItem value="1">On</MenuItem>
                      <MenuItem value="0">Off</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
              </Grid>

              {r5.operatingChannelBandwidth === '160MHz' && (
                <Alert severity="info" sx={{ mb: 1.5, py: 0.5 }}>
                  <Typography variant="caption">{t('wifi.positioning160Notice')}</Typography>
                </Alert>
              )}

              <Box sx={{ display: 'flex', justifyContent: 'flex-end' }}>
                <Button size="small" variant="contained" disabled={!wifiLoaded || savingRadio} onClick={() => saveRadio('ra0')}>
                  {savingRadio ? t('wifi.savingRadio') : t('wifi.saveRadio')}
                </Button>
              </Box>
              <Divider sx={{ my: 1.5 }} />
              <Stack direction="row" spacing={1.5} alignItems="center">
                <Typography variant="caption" sx={{ whiteSpace: 'nowrap' }}>
                  {t('wifi.liveTxp')}: {txpLive2}%
                </Typography>
                <Slider size="small" min={1} max={100} value={txpLive2} onChange={(_e, v) => setTxpLive2(v as number)} />
                <Button
                  size="small"
                  variant="outlined"
                  sx={{ whiteSpace: 'nowrap', flexShrink: 0 }}
                  onClick={() => runIwpriv('ra0', 'TxPower', String(txpLive2))}
                >
                  {t('wifi.setLive')}
                </Button>
              </Stack>
            </CardContent>
          </Card>
        </Grid>

        <Grid size={{ xs: 12, lg: 6 }}>
          <Card>
            <CardHeader
              title={t('wifi.radio5')}
              subheader={liveHdr5 || undefined}
              action={
                <Stack direction="row" spacing={0.75} alignItems="center" flexWrap="wrap" useFlexGap>
                  {(base2.applying || wifi160Guard?.base2?.applying) ? (
                    <Chip
                      size="small"
                      label={t('wifi.calibrating160')}
                      sx={{ bgcolor: theme.m3.primaryContainer, color: theme.m3.onPrimaryContainer }}
                    />
                  ) : r5.enable === '1' && driver5.is_160mhz ? (
                    <Chip
                      size="small"
                      label={`160 MHz · CH ${driver5.channel || 36}`}
                      title={
                        (base2.active || wifi160Guard?.base2?.active)
                          ? `160 MHz calibrado em RAM (e2p 0x52=${base2.e2p_52 || wifi160Guard?.base2?.e2p_52 || '0x0096'} · 0x197=${base2.e2p_197 || wifi160Guard?.base2?.e2p_197 || '0x0D00'})`
                          : '160 MHz ativo no driver'
                      }
                      sx={{ bgcolor: theme.m3.tertiaryContainer, color: theme.m3.onTertiaryContainer }}
                    />
                  ) : null}
                  <FormControlLabel
                    sx={{ m: 0 }}
                    control={
                      <Switch
                        size="small"
                        checked={Boolean(wifi160Guard?.enabled)}
                        onChange={(e) => toggleGuard160(e.target.checked)}
                      />
                    }
                    label={<Typography variant="caption">{t('common.bootReapply')}</Typography>}
                  />
                </Stack>
              }
            />
            <CardContent>
              <Grid container spacing={1.5} mb={2}>
                <Grid size={{ xs: 6, sm: 4 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('wifi.state')}</InputLabel>
                    <Select
                      label={t('wifi.state')}
                      value={r5.enable}
                      displayEmpty
                      onChange={(e) => setR5({ ...r5, enable: e.target.value })}
                    >
                      {!r5.enable && (
                        <MenuItem value="" disabled>
                          --
                        </MenuItem>
                      )}
                      <MenuItem value="1">{t('common.on')}</MenuItem>
                      <MenuItem value="0">{t('common.off')}</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
                <Grid size={{ xs: 6, sm: 4 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('wifi.channelMode')}</InputLabel>
                    <Select
                      label={t('wifi.channelMode')}
                      value={r5.autoChannelEnable}
                      onChange={(e) => setR5({ ...r5, autoChannelEnable: e.target.value })}
                    >
                      <MenuItem value="0">{t('common.manual')}</MenuItem>
                      <MenuItem value="1">{t('common.auto')}</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
                <Grid size={{ xs: 6, sm: 4 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('wifi.channel')}</InputLabel>
                    <Select label={t('wifi.channel')} value={r5.channel} onChange={(e) => setR5({ ...r5, channel: e.target.value })}>
                      {CHANNELS_5G.map((ch) => (
                        <MenuItem key={ch} value={String(ch)}>
                          {ch === 0
                            ? '0 (Auto)'
                            : `${ch}${ch === 36 ? ' (160M recomendado: 36-64)' : ch === 100 ? ' (160M: 100-128)' : ch >= 52 && ch <= 144 ? ' (DFS)' : ''}`}
                        </MenuItem>
                      ))}
                    </Select>
                  </FormControl>
                </Grid>
                <Grid size={{ xs: 6, sm: 4 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('wifi.bandwidth')}</InputLabel>
                    <Select
                      label={t('wifi.bandwidth')}
                      value={r5.operatingChannelBandwidth}
                      onChange={(e) => {
                        const bw = e.target.value;
                        if (bw === '160MHz') {
                          setR5({
                            ...r5,
                            operatingChannelBandwidth: bw,
                            channel: '36',
                            autoChannelEnable: '0',
                            IEEE80211hEnabled: '1',
                          });
                        } else {
                          setR5({ ...r5, operatingChannelBandwidth: bw });
                        }
                      }}
                    >
                      <MenuItem value="160MHz">160 MHz (2x2 · 2402 Mbps)</MenuItem>
                      <MenuItem value="80MHz">80 MHz (4x4)</MenuItem>
                      <MenuItem value="40MHz">40 MHz</MenuItem>
                      <MenuItem value="20MHz">20 MHz</MenuItem>
                      <MenuItem value="Auto">Auto</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
                <Grid size={{ xs: 6, sm: 4 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('wifi.txPower')}</InputLabel>
                    <Select
                      label={t('wifi.txPower')}
                      value={['100', '75', '50', '25'].includes(r5.transmitPower) ? r5.transmitPower : '100'}
                      onChange={(e) => setR5({ ...r5, transmitPower: e.target.value })}
                    >
                      <MenuItem value="100">100%</MenuItem>
                      <MenuItem value="75">75%</MenuItem>
                      <MenuItem value="50">50%</MenuItem>
                      <MenuItem value="25">25%</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
                <Grid size={{ xs: 6, sm: 4 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('wifi.standard')}</InputLabel>
                    <Select
                      label={t('wifi.standard')}
                      value={r5.operatingStandards}
                      onChange={(e) => setR5({ ...r5, operatingStandards: e.target.value })}
                    >
                      <MenuItem value="a,n,ac,ax">a/n/ac/ax</MenuItem>
                      <MenuItem value="a,n,ac">a/n/ac</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
                <Grid size={{ xs: 6, sm: 3 }}>
                  <CatalogAutocomplete
                    label={t('wifi.country')}
                    value={r5.regulatoryDomain}
                    onChange={(v) => setR5({ ...r5, regulatoryDomain: v })}
                    options={AC_REGDOMAIN}
                  />
                </Grid>
                <Grid size={{ xs: 6, sm: 3 }}>
                  <TextField
                    size="small"
                    type="number"
                    fullWidth
                    label={t('wifi.beacon')}
                    value={r5.beaconPeriod}
                    onChange={(e) => setR5({ ...r5, beaconPeriod: e.target.value })}
                    slotProps={{ htmlInput: { min: 20, max: 1000 } }}
                  />
                </Grid>
                <Grid size={{ xs: 4, sm: 2 }}>
                  <TextField
                    size="small"
                    type="number"
                    fullWidth
                    label={t('wifi.dtim')}
                    value={r5.DTIMPeriod}
                    onChange={(e) => setR5({ ...r5, DTIMPeriod: e.target.value })}
                    slotProps={{ htmlInput: { min: 1, max: 255 } }}
                  />
                </Grid>
                <Grid size={{ xs: 4, sm: 2 }}>
                  <TextField
                    size="small"
                    type="number"
                    fullWidth
                    label={t('wifi.rts')}
                    value={r5.RTSThreshold}
                    onChange={(e) => setR5({ ...r5, RTSThreshold: e.target.value })}
                    slotProps={{ htmlInput: { min: 1, max: 2347 } }}
                  />
                </Grid>
                <Grid size={{ xs: 4, sm: 2 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('wifi.dfs')}</InputLabel>
                    <Select
                      label={t('wifi.dfs')}
                      value={r5.IEEE80211hEnabled}
                      onChange={(e) => setR5({ ...r5, IEEE80211hEnabled: e.target.value })}
                    >
                      <MenuItem value="1">On</MenuItem>
                      <MenuItem value="0">Off</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
                <Grid size={{ xs: 4, sm: 2 }}>
                  <FormControl size="small" fullWidth>
                    <InputLabel>{t('wifi.atf')}</InputLabel>
                    <Select label={t('wifi.atf')} value={r5.ATFEnable} onChange={(e) => setR5({ ...r5, ATFEnable: e.target.value })}>
                      <MenuItem value="1">On</MenuItem>
                      <MenuItem value="0">Off</MenuItem>
                    </Select>
                  </FormControl>
                </Grid>
              </Grid>

              {r5.operatingChannelBandwidth === '160MHz' && (
                <Alert severity="info" sx={{ mb: 1.5, py: 0.5 }}>
                  <Typography variant="caption">{t('wifi.positioning160Notice')}</Typography>
                </Alert>
              )}

              <Box sx={{ display: 'flex', justifyContent: 'flex-end' }}>
                <Button size="small" variant="contained" disabled={!wifiLoaded || savingRadio} onClick={() => saveRadio('rai0')}>
                  {savingRadio ? t('wifi.savingRadio') : t('wifi.saveRadio')}
                </Button>
              </Box>
              <Divider sx={{ my: 1.5 }} />
              <Stack direction="row" spacing={1.5} alignItems="center">
                <Typography variant="caption" sx={{ whiteSpace: 'nowrap' }}>
                  {t('wifi.liveTxp')}: {txpLive5}%
                </Typography>
                <Slider size="small" min={1} max={100} value={txpLive5} onChange={(_e, v) => setTxpLive5(v as number)} />
                <Button
                  size="small"
                  variant="outlined"
                  sx={{ whiteSpace: 'nowrap', flexShrink: 0 }}
                  onClick={() => runIwpriv('rai0', 'TxPower', String(txpLive5))}
                >
                  {t('wifi.setLive')}
                </Button>
              </Stack>
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      {/* Live iwpriv Tweaks */}
      <Card>
        <CardHeader
          title={t('wifi.iwprivTitle')}
          action={
            <FormControl size="small" sx={{ minWidth: 130 }}>
              <Select value={iwIface} onChange={(e) => setIwIface(e.target.value as 'rai0' | 'ra0')}>
                <MenuItem value="rai0">rai0 (5 GHz)</MenuItem>
                <MenuItem value="ra0">ra0 (2.4 GHz)</MenuItem>
              </Select>
            </FormControl>
          }
        />
        <CardContent>
          <Stack direction="row" spacing={0.75} flexWrap="wrap" useFlexGap mb={2}>
            <Chip size="small" clickable label="80 MHz" onClick={() => runIwpriv(iwIface, 'VhtBw', '1')} />
            <Chip size="small" clickable label="OFDMA ON" onClick={() => runIwpriv(iwIface, 'MuOfdma', '1')} />
            <Chip size="small" clickable label="OFDMA OFF" onClick={() => runIwpriv(iwIface, 'MuOfdma', '0')} />
            <Chip size="small" clickable label="ETxBF ON" onClick={() => runIwpriv(iwIface, 'ETxBfEnCond', '1')} />
            <Chip size="small" clickable label="ITxBF ON" onClick={() => runIwpriv(iwIface, 'ITxBfEn', '1')} />
            <Chip size="small" clickable label="TxBurst ON" onClick={() => runIwpriv(iwIface, 'TxBurst', '1')} />
            <Chip size="small" clickable label="TWT ON" onClick={() => runIwpriv(iwIface, 'twtsupport', '1')} />
            <Chip size="small" clickable label="Reg US" onClick={() => runIwpriv(iwIface, 'CountryCode', 'US')} />
            <Chip size="small" clickable label="Reg BR" onClick={() => runIwpriv(iwIface, 'CountryCode', 'BR')} />
          </Stack>
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5}>
            <CatalogAutocomplete
              label={t('wifi.param')}
              value={iwParam}
              onChange={(v, item) => {
                setIwParam(v);
                if (item?.val !== undefined) setIwVal(item.val);
              }}
              options={AC_IWPRIV}
              sx={{ flex: 2 }}
            />
            <CatalogAutocomplete
              label={t('wifi.value')}
              value={iwVal}
              onChange={(v) => setIwVal(v)}
              options={iwValOptions}
              onEnter={() => runIwpriv(iwIface, iwParam, iwVal)}
              sx={{ flex: 1 }}
            />
            <Button variant="contained" onClick={() => runIwpriv(iwIface, iwParam, iwVal)}>
              {t('common.run')}
            </Button>
          </Stack>
        </CardContent>
      </Card>

      {/* Spectrum Survey & Clients */}
      <Grid container spacing={2}>
        <Grid size={{ xs: 12, lg: 6 }}>
          <Card>
            <CardHeader
              title={t('wifi.surveyTitle')}
              action={
                <Stack direction="row" spacing={1}>
                  <Button size="small" variant="outlined" onClick={() => runSurvey('ra0')} disabled={surveyLoading}>
                    {t('wifi.scan24')}
                  </Button>
                  <Button size="small" variant="contained" onClick={() => runSurvey('rai0')} disabled={surveyLoading}>
                    {t('wifi.scan5')}
                  </Button>
                </Stack>
              }
            />
            <CardContent>
              {Object.keys(surveyCounts).length > 0 && (
                <Box sx={{ height: 170, mb: 2 }}>
                  <Bar
                    data={surveyChartData}
                    options={{
                      responsive: true,
                      maintainAspectRatio: false,
                      plugins: { legend: { display: false } },
                      scales: {
                        x: { ticks: { color: theme.m3.onSurfaceVariant } },
                        y: { ticks: { color: theme.m3.onSurfaceVariant, stepSize: 1 } },
                      },
                    }}
                  />
                </Box>
              )}
              <TableContainer sx={{ maxHeight: 240 }}>
                <Table size="small" stickyHeader>
                  <TableHead>
                    <TableRow>
                      <TableCell>CH</TableCell>
                      <TableCell>SSID</TableCell>
                      <TableCell>BSSID</TableCell>
                      <TableCell>{t('wifi.mode')}</TableCell>
                      <TableCell>{t('wifi.ext')}</TableCell>
                      <TableCell>{t('wifi.security')}</TableCell>
                      <TableCell>{t('wifi.signal')}</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {!surveyNets.length ? (
                      <TableRow>
                        <TableCell colSpan={7} align="center" sx={{ color: 'text.secondary' }}>
                          {surveyLoading ? t('common.loading') : t('wifi.noNetworks')}
                        </TableCell>
                      </TableRow>
                    ) : (
                      surveyNets.map((n, i) => (
                        <TableRow key={`${n.bssid}-${i}`}>
                          <TableCell sx={{ fontWeight: 600 }}>{n.channel}</TableCell>
                          <TableCell>{n.ssid || '(hidden)'}</TableCell>
                          <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{n.bssid}</TableCell>
                          <TableCell>{n.mode}</TableCell>
                          <TableCell>{n.ext_ch}</TableCell>
                          <TableCell>{n.security}</TableCell>
                          <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{n.signal}%</TableCell>
                        </TableRow>
                      ))
                    )}
                  </TableBody>
                </Table>
              </TableContainer>
            </CardContent>
          </Card>
        </Grid>

        <Grid size={{ xs: 12, lg: 6 }}>
          <Card>
            <CardHeader title={t('wifi.clientsTitle')} />
            <CardContent>
              <TableContainer sx={{ maxHeight: 200, mb: 1.5 }}>
                <Table size="small" stickyHeader>
                  <TableHead>
                    <TableRow>
                      <TableCell>MAC</TableCell>
                      <TableCell>IP</TableCell>
                      <TableCell>{t('overview.band')}</TableCell>
                      <TableCell>{t('wifi.signal')}</TableCell>
                      <TableCell>{t('wifi.rate')}</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {!clients.length ? (
                      <TableRow>
                        <TableCell colSpan={5} align="center" sx={{ color: 'text.secondary' }}>
                          {t('wifi.noClients')}
                        </TableCell>
                      </TableRow>
                    ) : (
                      clients.map((c, i) => (
                        <TableRow key={`${c.MACAddress}-${i}`}>
                          <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{c.MACAddress || '-'}</TableCell>
                          <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{c.IPAddress || '-'}</TableCell>
                          <TableCell>{c.X_TP_Band || '-'}</TableCell>
                          <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{c.signalStrength || '-'}</TableCell>
                          <TableCell sx={{ fontFamily: theme.m3.monoFont }}>{c.lastDataDownlinkRate || '-'}</TableCell>
                        </TableRow>
                      ))
                    )}
                  </TableBody>
                </Table>
              </TableContainer>
              <ConsoleBox maxHeight={200}>{statsText}</ConsoleBox>
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      <Dialog open={diagOpen} onClose={() => !diagLoading && setDiagOpen(false)} maxWidth="sm" fullWidth>
        <DialogTitle>{t('wifi.diagTitle')}</DialogTitle>
        <DialogContent dividers>
          <Stack spacing={2}>
            <Alert severity="info" variant="outlined">
              {t('wifi.diagPrivacyInfo')}
            </Alert>

            <FormControl size="small" fullWidth>
              <InputLabel>{t('wifi.diagModeLabel')}</InputLabel>
              <Select
                label={t('wifi.diagModeLabel')}
                value={diagMode}
                disabled={diagLoading}
                onChange={(e) => setDiagMode(e.target.value as 'lan_5' | 'lan_10' | 'instant' | 'manual_5' | 'manual_10')}
              >
                <MenuItem value="lan_5">{t('wifi.diagModeLan5')}</MenuItem>
                <MenuItem value="lan_10">{t('wifi.diagModeLan10')}</MenuItem>
                <MenuItem value="instant">{t('wifi.diagModeInstant')}</MenuItem>
                <MenuItem value="manual_5">{t('wifi.diagModeLoad5')}</MenuItem>
                <MenuItem value="manual_10">{t('wifi.diagModeLoad10')}</MenuItem>
              </Select>
            </FormControl>

            {(diagMode === 'manual_5' || diagMode === 'manual_10') && (
              <TextField
                size="small"
                fullWidth
                disabled={diagLoading}
                label={t('wifi.diagLoadUrlLabel')}
                placeholder={t('wifi.diagLoadUrlPlaceholder')}
                value={diagLoadUrl}
                onChange={(e) => setDiagLoadUrl(e.target.value)}
              />
            )}

            <TextField
              size="small"
              fullWidth
              disabled={diagLoading}
              label={t('wifi.diagNoteLabel')}
              placeholder={t('wifi.diagNotePlaceholder')}
              value={diagNote}
              onChange={(e) => setDiagNote(e.target.value)}
              slotProps={{ htmlInput: { maxLength: 500 } }}
            />

            <Stack spacing={0.25}>
              <FormControlLabel
                control={
                  <Switch
                    size="small"
                    disabled={diagLoading}
                    checked={diagIncludeSurvey}
                    onChange={(e) => setDiagIncludeSurvey(e.target.checked)}
                  />
                }
                label={<Typography variant="body2">{t('wifi.diagIncludeSurvey')}</Typography>}
              />
              <FormControlLabel
                control={
                  <Switch
                    size="small"
                    disabled={diagLoading}
                    checked={diagRedactSsid}
                    onChange={(e) => setDiagRedactSsid(e.target.checked)}
                  />
                }
                label={<Typography variant="body2">{t('wifi.diagRedactSsid')}</Typography>}
              />
              <FormControlLabel
                control={
                  <Switch
                    size="small"
                    disabled={diagLoading}
                    checked={diagRedactMac}
                    onChange={(e) => setDiagRedactMac(e.target.checked)}
                  />
                }
                label={<Typography variant="body2">{t('wifi.diagRedactMac')}</Typography>}
              />
            </Stack>

            {diagResult && (
              <Box
                sx={{
                  p: 1.5,
                  borderRadius: 2,
                  bgcolor: theme.m3.surfaceContainerLow,
                  border: `1px solid ${theme.m3.outlineVariant}`,
                }}
              >
                <Stack direction="row" spacing={0.75} flexWrap="wrap" useFlexGap mb={1}>
                  <Chip
                    size="small"
                    label={`${diagResult.driver_and_kernel?.driver_5g?.bw || '?'} · CH ${diagResult.driver_and_kernel?.driver_5g?.channel ?? '?'}`}
                  />
                  <Chip
                    size="small"
                    color={diagResult.system_and_eeprom?.t4_primed ? 'success' : 'warning'}
                    label={`${diagResult.system_and_eeprom?.calibration_mode || (diagResult.system_and_eeprom?.t4_primed ? 'T4' : 'OFF')}: ${diagResult.system_and_eeprom?.t4_primed ? 'OK' : 'OFF'}`}
                  />
                  {diagResult.clients_and_load?.load_window?.mcs_samples_count > 0 && (
                    <Chip size="small" label={`MCS ×${diagResult.clients_and_load.load_window.mcs_samples_count}`} />
                  )}
                  {diagResult.clients_and_load?.stat_post?.temp_c !== undefined && (
                    <Chip size="small" label={`${diagResult.clients_and_load.stat_post.temp_c}°C`} />
                  )}
                  {diagResult.clients_and_load?.stat_post?.tx_per_pct !== undefined && (
                    <Chip size="small" label={`TX PER ${diagResult.clients_and_load.stat_post.tx_per_pct}%`} />
                  )}
                  {diagResult.clients_and_load?.load_window?.lan_speedtest?.mbps !== undefined && (
                    <Chip
                      size="small"
                      color="primary"
                      label={`LAN ${diagResult.clients_and_load.load_window.lan_speedtest.mbps} Mbps`}
                    />
                  )}
                  {diagResult.clients_and_load?.load_window?.lan_speedtest?.ping?.median_ms !== undefined && (
                    <Chip
                      size="small"
                      label={`Ping ${diagResult.clients_and_load.load_window.lan_speedtest.ping.median_ms} ms`}
                    />
                  )}
                  {diagResult.clients_and_load?.load_window?.http_load?.mbps !== undefined && (
                    <Chip
                      size="small"
                      color="primary"
                      label={`${diagResult.clients_and_load.load_window.http_load.mbps} Mbps`}
                    />
                  )}
                </Stack>
                <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 600 }}>
                  {t('wifi.diagHintsTitle')}:
                </Typography>
                <Box component="ul" sx={{ m: 0, mt: 0.5, pl: 2.25 }}>
                  {(diagResult.auto_hints || []).map((h: string, i: number) => (
                    <Typography key={i} component="li" variant="caption" sx={{ mb: 0.25 }}>
                      {h}
                    </Typography>
                  ))}
                </Box>
              </Box>
            )}
          </Stack>
        </DialogContent>
        <DialogActions>
          {diagResult && (
            <Button
              size="small"
              variant="outlined"
              disabled={diagLoading}
              startIcon={<FileDownloadRoundedIcon />}
              onClick={() => downloadDiagJson(diagResult)}
            >
              {t('wifi.diagDownloadAgain')}
            </Button>
          )}
          <Button size="small" disabled={diagLoading} onClick={() => setDiagOpen(false)}>
            {t('wifi.diagClose')}
          </Button>
          <Button
            size="small"
            variant="contained"
            disabled={diagLoading}
            startIcon={diagLoading ? <CircularProgress size={14} color="inherit" /> : <FileDownloadRoundedIcon />}
            onClick={runWifiDiagnostic}
          >
            {diagLoading ? t('wifi.diagCollecting') : t('wifi.diagCollect')}
          </Button>
        </DialogActions>
      </Dialog>
      <Dialog open={spdOpen} onClose={() => !spdLoading && setSpdOpen(false)} maxWidth="sm" fullWidth>
        <DialogTitle>{t('wifi.spdTitle')}</DialogTitle>
        <DialogContent dividers>
          <Stack spacing={2}>
            <Alert severity="info" variant="outlined">
              {t('wifi.spdInfo')}
            </Alert>

            <Grid container spacing={1.5}>
              <Grid size={{ xs: 12, sm: 6 }}>
                <FormControl size="small" fullWidth>
                  <InputLabel>{t('wifi.spdDirection')}</InputLabel>
                  <Select
                    label={t('wifi.spdDirection')}
                    value={spdMode}
                    disabled={spdLoading}
                    onChange={(e) => setSpdMode(e.target.value as 'both' | 'dl' | 'ul')}
                  >
                    <MenuItem value="both">{t('wifi.spdBoth')}</MenuItem>
                    <MenuItem value="dl">{t('wifi.spdDlOnly')}</MenuItem>
                    <MenuItem value="ul">{t('wifi.spdUlOnly')}</MenuItem>
                  </Select>
                </FormControl>
              </Grid>
              <Grid size={{ xs: 6, sm: 3 }}>
                <FormControl size="small" fullWidth>
                  <InputLabel>{t('wifi.spdDuration')}</InputLabel>
                  <Select
                    label={t('wifi.spdDuration')}
                    value={spdSecs}
                    disabled={spdLoading}
                    onChange={(e) => setSpdSecs(Number(e.target.value))}
                  >
                    <MenuItem value={5}>5 s</MenuItem>
                    <MenuItem value={10}>10 s</MenuItem>
                  </Select>
                </FormControl>
              </Grid>
              <Grid size={{ xs: 6, sm: 3 }}>
                <FormControl size="small" fullWidth>
                  <InputLabel>{t('wifi.spdStreams')}</InputLabel>
                  <Select
                    label={t('wifi.spdStreams')}
                    value={spdStreams}
                    disabled={spdLoading}
                    onChange={(e) => setSpdStreams(Number(e.target.value))}
                  >
                    <MenuItem value={1}>1</MenuItem>
                    <MenuItem value={4}>4</MenuItem>
                    <MenuItem value={8}>8</MenuItem>
                  </Select>
                </FormControl>
              </Grid>
            </Grid>

            {spdResult && (
              <Stack spacing={1.25}>
                <Grid container spacing={1.25}>
                  {spdResult.ping && (
                    <Grid size={{ xs: 12, sm: 4 }}>
                      <Box
                        sx={{
                          p: 1.5,
                          borderRadius: 2,
                          bgcolor: theme.m3.surfaceContainerLow,
                          border: `1px solid ${theme.m3.outlineVariant}`,
                        }}
                      >
                        <Typography variant="caption" color="text.secondary">
                          {t('wifi.spdPing')}
                        </Typography>
                        <Typography variant="h6" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700 }}>
                          {spdResult.ping.median_ms} ms
                        </Typography>
                        <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }}>
                          min {spdResult.ping.min_ms} · max {spdResult.ping.max_ms}
                        </Typography>
                      </Box>
                    </Grid>
                  )}
                  {spdResult.download && (
                    <Grid size={{ xs: 12, sm: spdResult.upload ? 4 : 8 }}>
                      <Box
                        sx={{
                          p: 1.5,
                          borderRadius: 2,
                          bgcolor: theme.m3.primaryContainer,
                          color: theme.m3.onPrimaryContainer,
                        }}
                      >
                        <Typography variant="caption" sx={{ opacity: 0.85 }}>
                          {t('wifi.spdDownload')}
                        </Typography>
                        <Typography variant="h6" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700 }}>
                          {spdResult.download.mbps} Mbps
                        </Typography>
                        <Typography variant="caption" sx={{ fontFamily: theme.m3.monoFont, opacity: 0.9 }}>
                          PER {spdResult.download.delta_tx_per_pct ?? '-'}% · {spdResult.download.bytes_per_mpdu ?? '-'} B/MPDU · CPU{' '}
                          {spdResult.download.cpu_busy_pct ?? '-'}%
                        </Typography>
                      </Box>
                    </Grid>
                  )}
                  {spdResult.upload && (
                    <Grid size={{ xs: 12, sm: spdResult.download ? 4 : 8 }}>
                      <Box
                        sx={{
                          p: 1.5,
                          borderRadius: 2,
                          bgcolor: theme.m3.tertiaryContainer,
                          color: theme.m3.onTertiaryContainer,
                        }}
                      >
                        <Typography variant="caption" sx={{ opacity: 0.85 }}>
                          {t('wifi.spdUpload')}
                        </Typography>
                        <Typography variant="h6" sx={{ fontFamily: theme.m3.monoFont, fontWeight: 700 }}>
                          {spdResult.upload.mbps} Mbps
                        </Typography>
                        <Typography variant="caption" sx={{ fontFamily: theme.m3.monoFont, opacity: 0.9 }}>
                          RX PER {spdResult.upload.delta_rx_per_pct ?? '-'}% · CPU {spdResult.upload.cpu_busy_pct ?? '-'}% ·{' '}
                          {spdResult.upload.temp_c ?? '-'}°C
                        </Typography>
                      </Box>
                    </Grid>
                  )}
                </Grid>

                {Array.isArray(spdResult.sta_clients) && spdResult.sta_clients.length > 0 && (
                  <Box
                    sx={{
                      p: 1.25,
                      borderRadius: 2,
                      bgcolor: theme.m3.surfaceContainerLow,
                      border: `1px solid ${theme.m3.outlineVariant}`,
                    }}
                  >
                    <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 600 }}>
                      {t('wifi.spdClientMid')}:
                    </Typography>
                    {spdResult.sta_clients.map((c: any, idx: number) => (
                      <Typography key={idx} variant="caption" display="block" sx={{ fontFamily: theme.m3.monoFont, mt: 0.25 }}>
                        {c.mac} · {c.tx_bw}/{c.rx_bw} · MCS {c.tx_mcs}/{c.rx_mcs} · PHY {c.tx_phy_mbps}/{c.rx_phy_mbps} Mbps · RSSI{' '}
                        {c.rssi_chains}
                      </Typography>
                    ))}
                  </Box>
                )}
              </Stack>
            )}
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button size="small" disabled={spdLoading} onClick={() => setSpdOpen(false)}>
            {t('wifi.diagClose')}
          </Button>
          <Button
            size="small"
            variant="contained"
            disabled={spdLoading}
            startIcon={spdLoading ? <CircularProgress size={14} color="inherit" /> : <SpeedRoundedIcon />}
            onClick={runLanSpeedtest}
          >
            {spdLoading ? t('wifi.spdRunning') : t('wifi.spdStart')}
          </Button>
        </DialogActions>
      </Dialog>
    </Stack>
  );
};
