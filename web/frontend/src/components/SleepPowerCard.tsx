import React, { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CardHeader,
  Checkbox,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  FormControlLabel,
  LinearProgress,
  MenuItem,
  Select,
  Stack,
  Switch,
  TextField,
  Typography,
  useTheme,
} from '@mui/material';
import BedtimeRoundedIcon from '@mui/icons-material/BedtimeRounded';
import BugReportRoundedIcon from '@mui/icons-material/BugReportRounded';
import ContentCopyRoundedIcon from '@mui/icons-material/ContentCopyRounded';
import DownloadRoundedIcon from '@mui/icons-material/DownloadRounded';
import PowerSettingsNewRoundedIcon from '@mui/icons-material/PowerSettingsNewRounded';
import { useTranslation } from 'react-i18next';
import { apiFetch } from '../api/client';
import { HelpBadge } from './HelpTip';
import { useApp } from '../context/AppContext';
import type { SleepDiagStatus, SleepLevelId, SleepStatus } from '../types/api';

const pad2 = (n: number) => String(Math.max(0, Math.floor(n))).padStart(2, '0');

function formatDurationShort(totalMin: number): string {
  const d = Math.floor(totalMin / 1440);
  const h = Math.floor((totalMin % 1440) / 60);
  const m = totalMin % 60;
  if (totalMin <= 0) return '0 min';
  const parts: string[] = [];
  if (d > 0) parts.push(`${d}d`);
  if (h > 0) parts.push(`${h}h`);
  if (m > 0) parts.push(`${m}min`);
  return parts.join(' ');
}

function formatSecondsCompact(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  if (s < 60) return `${s}s`;
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  const remS = s % 60;
  if (d > 0) return `${d}d ${h}h`;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m ${pad2(remS)}s`;
}

function wakeReasonLabel(reason: string): string {
  switch (reason) {
    case 'wps': return 'WPS';
    case 'rtc':
    case 'timer': return 'Timer RTC';
    case 'telegram': return 'Telegram';
    case 'sms': return 'SMS';
    case 'manual': return 'Manual';
    case 'modem': return 'Modem';
    case 'button': return 'Botão';
    case 'busy': return 'Ocupado';
    case 'error': return 'Falha S3';
    default: return reason || '--';
  }
}

export const SleepPowerCard: React.FC = () => {
  const { t } = useTranslation();
  const theme = useTheme();
  const { notify, refreshNow } = useApp();

  const [status, setStatus] = useState<SleepStatus | null>(null);
  const [level, setLevel] = useState<SleepLevelId>('s3_fast');
  const [timerOn, setTimerOn] = useState(false);
  const [days, setDays] = useState(0);
  const [hours, setHours] = useState(1);
  const [mins, setMins] = useState(30);
  const [busy, setBusy] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [diagOpen, setDiagOpen] = useState(false);
  const [diag, setDiag] = useState<SleepDiagStatus | null>(null);
  const [diagIncludeMax, setDiagIncludeMax] = useState(true);
  const [diagBusy, setDiagBusy] = useState(false);

  const loadStatus = useCallback(async () => {
    try {
      const [r, d] = await Promise.all([
        apiFetch<SleepStatus>('/api/power/sleep'),
        apiFetch<SleepDiagStatus>('/api/power/sleep/diag').catch(() => null),
      ]);
      setStatus(r);
      if (d) setDiag(d);
      if (r && !r.s3_supported) {
        setLevel('eco');
      }
    } catch {
      /* silent */
    }
  }, []);

  useEffect(() => {
    loadStatus();
    const intervalMs = diag?.running || diagOpen ? 3000 : 10000;
    const id = window.setInterval(loadStatus, intervalMs);
    return () => window.clearInterval(id);
  }, [loadStatus, diag?.running, diagOpen]);

  const startSleepDiag = async () => {
    setDiagBusy(true);
    try {
      const res = await apiFetch<SleepDiagStatus>('/api/power/sleep/diag/start', {
        method: 'POST',
        body: JSON.stringify({ include_s3_max: diagIncludeMax }),
      });
      setDiag(res);
      notify(t('hardware.sleepDiagRunning'), 'info');
    } catch (e: unknown) {
      notify(e instanceof Error ? e.message : String(e), 'error');
    } finally {
      setDiagBusy(false);
    }
  };

  const downloadSleepDiagMd = async () => {
    try {
      const md = await apiFetch<string>('/api/power/sleep/diag/report.md');
      const now = new Date();
      const stamp = `${now.getFullYear()}${pad2(now.getMonth() + 1)}${pad2(now.getDate())}-${pad2(now.getHours())}${pad2(now.getMinutes())}${pad2(now.getSeconds())}`;
      const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `nx620v-sleep-diag-${stamp}.md`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (e: unknown) {
      notify(e instanceof Error ? e.message : String(e), 'error');
    }
  };

  const copySleepDiagMd = async () => {
    try {
      const md = await apiFetch<string>('/api/power/sleep/diag/report.md?inline=1');
      let ok = false;
      if (navigator.clipboard && window.isSecureContext) {
        try {
          await navigator.clipboard.writeText(md);
          ok = true;
        } catch {
          ok = false;
        }
      }
      if (!ok) {
        const ta = document.createElement('textarea');
        ta.value = md;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        ok = document.execCommand('copy');
        ta.remove();
      }
      notify(ok ? t('hardware.sleepDiagCopied') : 'Não foi possível copiar automaticamente — use Baixar .md.', ok ? 'success' : 'warning');
    } catch (e: unknown) {
      notify(e instanceof Error ? e.message : String(e), 'error');
    }
  };

  const loaded = status !== null;
  const maxDays = status?.max_timer_days ?? 90;
  const s3Supported = status?.s3_supported ?? true;
  const wpsReady = status?.wps_wake_ready ?? false;
  const isEcoActive = Boolean(status?.sleeping && status?.level === 'eco');
  const isS3 = level === 's3_fast' || level === 's3_max';

  const totalMin = timerOn ? days * 1440 + hours * 60 + mins : 0;
  const timerLabel = formatDurationShort(totalMin);

  const levelMeta = {
    eco: {
      name: 'Eco Conectado',
      pdnBadge: 'PDN: 0 s · Wi-Fi ~9 s',
      off: t('hardware.sleepEcoOff'),
      wake: t('hardware.sleepEcoWake'),
    },
    s3_fast: {
      name: 'S3 Rápido (CFUN=4)',
      pdnBadge: 'PDN: ~16 s · Wi-Fi ~9 s',
      off: t('hardware.sleepS3FastOff'),
      wake: t('hardware.sleepS3Wake'),
    },
    s3_max: {
      name: 'S3 Máximo (CFUN=0)',
      pdnBadge: 'PDN: ~19 s · Wi-Fi ~9 s',
      off: t('hardware.sleepS3MaxOff'),
      wake: t('hardware.sleepS3Wake'),
    },
  }[level];

  let wakeText = levelMeta.wake;
  if (loaded && isS3 && !wpsReady) {
    wakeText = timerOn && totalMin > 0
      ? `Timer RTC (${timerLabel})`
      : t('hardware.sleepWpsUnavailable');
  } else if (timerOn && totalMin > 0) {
    wakeText = `${levelMeta.wake} + Timer (${timerLabel})`;
  }

  let blockedReason = '';
  let warnBanner = '';
  if (loaded && isS3 && !s3Supported) {
    blockedReason = t('hardware.sleepS3Unsupported');
  } else if (loaded && isS3 && !wpsReady && totalMin <= 0) {
    blockedReason = t('hardware.sleepWpsBlocked');
  } else if (loaded && isS3 && !wpsReady && totalMin > 0) {
    warnBanner = t('hardware.sleepWpsTimerOnly', { time: timerLabel });
  } else if (timerOn && totalMin <= 0) {
    blockedReason = t('hardware.sleepTimerZeroHint');
  }

  const canSuspend = loaded && !busy && !isEcoActive && !status?.transitioning && !blockedReason;

  const stepUnit = (unit: 'd' | 'h' | 'm', delta: number) => {
    if (unit === 'd') {
      setDays((v) => {
        const n = v + delta;
        return n < 0 ? maxDays : n > maxDays ? 0 : n;
      });
    } else if (unit === 'h') {
      setHours((v) => {
        const n = v + delta;
        return n < 0 ? 23 : n > 23 ? 0 : n;
      });
    } else {
      setMins((v) => {
        const n = v + delta;
        return n < 0 ? 55 : n > 59 ? 0 : n;
      });
    }
  };

  const executeSuspend = async () => {
    setConfirmOpen(false);
    setBusy(true);
    try {
      await apiFetch('/api/power/sleep', {
        method: 'POST',
        body: JSON.stringify({
          level,
          timer_sec: timerOn ? totalMin * 60 : 0,
          source: 'web',
        }),
      });
      notify(
        level === 'eco'
          ? 'Entrando em Eco Conectado (Wi-Fi e LEDs serão desligados)...'
          : `Entrando em ${levelMeta.name}...`,
        'info'
      );
      window.setTimeout(() => {
        loadStatus();
        refreshNow();
      }, 1500);
    } catch (e) {
      notify((e as Error).message, 'error');
    } finally {
      setBusy(false);
    }
  };

  const executeWake = async () => {
    setBusy(true);
    try {
      await apiFetch('/api/power/wake', {
        method: 'POST',
        body: JSON.stringify({ reason: 'manual' }),
      });
      notify('Roteador acordado! Wi-Fi e LEDs restaurados.', 'success');
      await loadStatus();
      refreshNow();
    } catch (e) {
      notify((e as Error).message, 'error');
    } finally {
      setBusy(false);
    }
  };

  const last = status?.last_sleep;

  return (
    <Card>
      <CardHeader
        avatar={<BedtimeRoundedIcon color="primary" />}
        title={t('hardware.sleepTitle')}
        subheader={t('hardware.sleepSubtitle')}
        action={
          loaded ? (
            <Chip
              size="small"
              label={wpsReady ? t('hardware.sleepWpsReady') : t('hardware.sleepWpsUnavailable')}
              sx={{
                fontFamily: theme.m3.monoFont,
                bgcolor: wpsReady ? theme.m3.successContainer : theme.m3.warningContainer,
                color: wpsReady ? theme.m3.onSuccessContainer : theme.m3.onWarningContainer,
              }}
            />
          ) : undefined
        }
      />
      <CardContent>
        <Stack spacing={2}>
          {isEcoActive && (
            <Alert
              severity="info"
              action={
                <Button
                  size="small"
                  variant="contained"
                  startIcon={<PowerSettingsNewRoundedIcon />}
                  disabled={busy}
                  onClick={executeWake}
                >
                  {t('hardware.sleepWakeNow')}
                </Button>
              }
            >
              <Typography variant="body2" fontWeight={700}>
                {t('hardware.sleepEcoBannerTitle')}
              </Typography>
              <Typography variant="caption" display="block">
                {t('hardware.sleepEcoBannerSub')}
                {status?.remaining_sec ? ` · Timer: ${formatSecondsCompact(status.remaining_sec)}` : ''}
              </Typography>
            </Alert>
          )}

          {/* Dropdown de níveis + ícone de ajuda (?) */}
          <Stack spacing={1}>
            <Stack direction="row" justifyContent="space-between" alignItems="center" flexWrap="wrap" gap={1}>
              <Stack direction="row" alignItems="center" spacing={0.25}>
                <Typography variant="body2" fontWeight={600}>
                  {t('hardware.sleepLevelLabel')}
                </Typography>
                <HelpBadge tip={t('hardware.sleepLevelHelp')} />
              </Stack>
              <Chip
                size="small"
                variant="outlined"
                label={levelMeta.pdnBadge}
                sx={{ fontFamily: theme.m3.monoFont }}
              />
            </Stack>

            <FormControl size="small" fullWidth disabled={isEcoActive || busy}>
              <Select
                value={level}
                onChange={(e) => setLevel(e.target.value as SleepLevelId)}
              >
                <MenuItem value="eco">{t('hardware.sleepOptEco')}</MenuItem>
                <MenuItem value="s3_fast" disabled={!s3Supported}>
                  {t('hardware.sleepOptS3Fast')}
                </MenuItem>
                <MenuItem value="s3_max" disabled={!s3Supported}>
                  {t('hardware.sleepOptS3Max')}
                </MenuItem>
              </Select>
            </FormControl>

            <Box
              sx={{
                display: 'grid',
                gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' },
                gap: 1.25,
              }}
            >
              <Box sx={{ p: 1.25, borderRadius: 2.5, bgcolor: theme.m3.surfaceContainer }}>
                <Typography variant="caption" color="text.secondary" display="block">
                  {t('hardware.sleepWhatOff')}
                </Typography>
                <Typography variant="body2" fontWeight={500}>
                  {levelMeta.off}
                </Typography>
              </Box>
              <Box sx={{ p: 1.25, borderRadius: 2.5, bgcolor: theme.m3.surfaceContainer }}>
                <Typography variant="caption" color="text.secondary" display="block">
                  {t('hardware.sleepHowWake')}
                </Typography>
                <Typography variant="body2" fontWeight={500}>
                  {wakeText}
                </Typography>
              </Box>
            </Box>
          </Stack>

          {(blockedReason || warnBanner) && (
            <Alert severity={blockedReason ? 'warning' : 'info'}>
              {blockedReason || warnBanner}
            </Alert>
          )}

          {/* Switch + Contagem Regressiva DD : HH : MM */}
          <Box sx={{ p: 1.5, borderRadius: 2.5, bgcolor: theme.m3.surfaceContainer }}>
            <Stack direction="row" justifyContent="space-between" alignItems="center" gap={1}>
              <Box>
                <Typography variant="body2" fontWeight={600}>
                  {t('hardware.sleepTimerLabel')}
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  {!timerOn
                    ? t('hardware.sleepTimerOffHint')
                    : totalMin > 0
                      ? t('hardware.sleepTimerOnHint', { time: timerLabel })
                      : t('hardware.sleepTimerZeroHint')}
                </Typography>
              </Box>
              <Switch
                checked={timerOn}
                disabled={isEcoActive || busy}
                onChange={(_e, checked) => setTimerOn(checked)}
              />
            </Stack>

            {timerOn && (
              <Stack
                direction="row"
                justifyContent="center"
                alignItems="center"
                spacing={1.5}
                sx={{ mt: 1.5, pt: 1.5, borderTop: `1px solid ${theme.palette.divider}` }}
              >
                {(
                  [
                    { key: 'd' as const, val: days, set: setDays, max: maxDays, step: 1, lbl: t('hardware.sleepDays') },
                    { key: 'h' as const, val: hours, set: setHours, max: 23, step: 1, lbl: t('hardware.sleepHours') },
                    { key: 'm' as const, val: mins, set: setMins, max: 59, step: 5, lbl: t('hardware.sleepMins') },
                  ]
                ).map((item, idx) => (
                  <React.Fragment key={item.key}>
                    {idx > 0 && (
                      <Typography
                        variant="h5"
                        color="text.secondary"
                        sx={{ fontFamily: theme.m3.monoFont, pb: 2.5 }}
                      >
                        :
                      </Typography>
                    )}
                    <Stack alignItems="center" spacing={0.5}>
                      <Button
                        size="small"
                        variant="outlined"
                        sx={{ minWidth: 56, py: 0.25 }}
                        onClick={() => stepUnit(item.key, item.step)}
                      >
                        +
                      </Button>
                      <TextField
                        size="small"
                        type="number"
                        value={pad2(item.val)}
                        onChange={(e) => {
                          const raw = parseInt(e.target.value, 10);
                          item.set(Number.isFinite(raw) ? Math.max(0, Math.min(item.max, raw)) : 0);
                        }}
                        slotProps={{
                          htmlInput: {
                            min: 0,
                            max: item.max,
                            style: {
                              textAlign: 'center',
                              fontFamily: theme.m3.monoFont,
                              fontSize: '1.35rem',
                              fontWeight: 700,
                              padding: '6px 4px',
                            },
                          },
                        }}
                        sx={{ width: 64 }}
                      />
                      <Button
                        size="small"
                        variant="outlined"
                        sx={{ minWidth: 56, py: 0.25 }}
                        onClick={() => stepUnit(item.key, -item.step)}
                      >
                        −
                      </Button>
                      <Typography variant="caption" color="text.secondary">
                        {item.lbl}
                      </Typography>
                    </Stack>
                  </React.Fragment>
                ))}
              </Stack>
            )}
          </Box>

          {/* Rodapé: resumo último sono (sem variação térmica) + botão principal */}
          <Stack
            direction={{ xs: 'column', sm: 'row' }}
            justifyContent="space-between"
            alignItems={{ xs: 'stretch', sm: 'center' }}
            spacing={1.25}
          >
            <Typography
              variant="caption"
              color={last?.error ? 'warning.main' : 'text.secondary'}
              sx={{ fontFamily: theme.m3.monoFont }}
            >
              {last
                ? `${t('hardware.sleepLastSummary', {
                    level: last.level_label || last.level,
                    dur: formatSecondsCompact(last.duration_sec),
                    reason: wakeReasonLabel(last.wake_reason),
                    pdn: Number(last.pdn_sec ?? 0).toFixed(1),
                  })}${last.error ? ` · ${last.error}` : ''}`
                : ''}
            </Typography>
            <Stack direction="row" spacing={1} justifyContent="flex-end" flexWrap="wrap" useFlexGap>
              <Button
                variant="outlined"
                color={diag?.running ? 'warning' : diag?.has_report ? 'success' : 'inherit'}
                startIcon={<BugReportRoundedIcon />}
                onClick={() => setDiagOpen(true)}
              >
                {diag?.running
                  ? `${t('hardware.sleepDiagBtn')}…`
                  : diag?.has_report
                    ? `${t('hardware.sleepDiagBtn')} · .md`
                    : t('hardware.sleepDiagBtn')}
              </Button>
              <Button
                variant="contained"
                startIcon={<BedtimeRoundedIcon />}
                disabled={!canSuspend || Boolean(diag?.running)}
                onClick={() => setConfirmOpen(true)}
              >
                {t('hardware.sleepSuspendNow')}
              </Button>
            </Stack>
          </Stack>
        </Stack>
      </CardContent>

      {/* Modal de diagnóstico de suspensão */}
      <Dialog open={diagOpen} onClose={() => setDiagOpen(false)} maxWidth="sm" fullWidth>
        <DialogTitle>{t('hardware.sleepDiagTitle')}</DialogTitle>
        <DialogContent>
          <Stack spacing={1.5} sx={{ pt: 0.5 }}>
            <Typography variant="body2" color="text.secondary">
              {t('hardware.sleepDiagDesc')}
            </Typography>
            <Alert severity="info">{t('hardware.sleepDiagWarn')}</Alert>
            {diag && !diag.rtc_supported && (
              <Alert severity="warning">{t('hardware.sleepDiagNoRtc')}</Alert>
            )}
            {s3Supported && !diag?.running && (
              <Box>
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={diagIncludeMax}
                      onChange={(e) => setDiagIncludeMax(e.target.checked)}
                    />
                  }
                  label={t('hardware.sleepDiagIncludeMax')}
                />
                <Typography variant="caption" color="text.secondary" sx={{ display: 'block', pl: 4, mt: -0.5 }}>
                  {t('hardware.sleepDiagIncludeMaxHint')}
                </Typography>
              </Box>
            )}

            {diag?.running && (
              <Stack spacing={0.75}>
                <LinearProgress
                  variant={diag.total_steps ? 'determinate' : 'indeterminate'}
                  value={diag.total_steps ? Math.min(100, Math.round(((diag.step_index ?? 0) / diag.total_steps) * 100)) : 0}
                />
                <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont }}>
                  {diag.current_step || t('hardware.sleepDiagRunning')}
                </Typography>
              </Stack>
            )}

            {diag?.steps && diag.steps.length > 0 && (
              <Stack spacing={0.75}>
                {diag.steps.map((st) => {
                  const chipColor =
                    st.status === 'ok'
                      ? 'success'
                      : st.status === 'warn'
                        ? 'warning'
                        : st.status === 'fail'
                          ? 'error'
                          : st.status === 'running'
                            ? 'info'
                            : 'default';
                  return (
                    <Box
                      key={st.level}
                      sx={{
                        p: 1,
                        borderRadius: 1.5,
                        border: `1px solid ${theme.palette.divider}`,
                      }}
                    >
                      <Stack direction="row" justifyContent="space-between" alignItems="center" spacing={1}>
                        <Typography variant="body2" fontWeight={600}>
                          {st.label}
                        </Typography>
                        <Chip size="small" label={st.status.toUpperCase()} color={chipColor} />
                      </Stack>
                      {st.status !== 'pending' && st.status !== 'running' && st.status !== 'skipped' && (
                        <Typography variant="caption" color="text.secondary" sx={{ fontFamily: theme.m3.monoFont, display: 'block', mt: 0.25 }}>
                          {`${formatSecondsCompact(st.duration_sec)} · ${wakeReasonLabel(st.wake_reason || '')} · Wi-Fi ${st.wifi_sec.toFixed(1)}s · PDN ${st.pdn_sec.toFixed(1)}s${st.spurious_wakes ? ` · espúrios: ${st.spurious_wakes}` : ''}`}
                        </Typography>
                      )}
                      {st.note && (
                        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.25 }}>
                          {st.note}
                        </Typography>
                      )}
                    </Box>
                  );
                })}
              </Stack>
            )}

            {diag?.has_report && !diag.running && (
              <Alert severity="success">
                {t('hardware.sleepDiagReady')} ({Math.max(1, Math.round((diag.report_bytes ?? 0) / 1024))} KB sanitizado em RAM).
              </Alert>
            )}
          </Stack>
        </DialogContent>
        <DialogActions sx={{ flexWrap: 'wrap', gap: 1 }}>
          <Button onClick={() => setDiagOpen(false)}>{t('common.close')}</Button>
          {diag?.has_report && !diag.running && (
            <>
              <Button variant="outlined" startIcon={<ContentCopyRoundedIcon />} onClick={copySleepDiagMd}>
                {t('hardware.sleepDiagCopy')}
              </Button>
              <Button variant="contained" color="success" startIcon={<DownloadRoundedIcon />} onClick={downloadSleepDiagMd}>
                {t('hardware.sleepDiagDownload')}
              </Button>
            </>
          )}
          <Button
            variant={diag?.has_report ? 'outlined' : 'contained'}
            startIcon={<BugReportRoundedIcon />}
            disabled={diagBusy || Boolean(diag?.running) || !diag?.rtc_supported || Boolean(status?.sleeping)}
            onClick={startSleepDiag}
          >
            {t('hardware.sleepDiagStart')}
          </Button>
        </DialogActions>
      </Dialog>

      {/* Modal de confirmação */}
      <Dialog open={confirmOpen} onClose={() => setConfirmOpen(false)} maxWidth="xs" fullWidth>
        <DialogTitle>{t('hardware.sleepConfirmTitle', { level: levelMeta.name })}</DialogTitle>
        <DialogContent>
          <Stack spacing={1.25} sx={{ pt: 0.5 }}>
            <Typography variant="body2">
              <strong>{t('hardware.sleepWhatOff')}:</strong> {levelMeta.off}.
            </Typography>
            <Typography variant="body2">
              <strong>{t('hardware.sleepHowWake')}:</strong> {wakeText}.
            </Typography>
            <Typography variant="body2">
              <strong>Retorno esperado:</strong> {levelMeta.pdnBadge}.
            </Typography>
            {level === 's3_max' && (
              <Alert severity="warning">{t('hardware.sleepPinWarning')}</Alert>
            )}
            {isS3 && !wpsReady && totalMin > 0 && (
              <Alert severity="warning">{t('hardware.sleepWpsTimerOnly', { time: timerLabel })}</Alert>
            )}
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setConfirmOpen(false)}>{t('common.cancel')}</Button>
          <Button variant="contained" onClick={executeSuspend}>
            {t('hardware.sleepConfirmBtn')}
          </Button>
        </DialogActions>
      </Dialog>
    </Card>
  );
};
