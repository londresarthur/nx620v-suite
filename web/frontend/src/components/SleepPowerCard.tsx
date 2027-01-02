import React, { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CardHeader,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  MenuItem,
  Select,
  Stack,
  Switch,
  TextField,
  Typography,
  useTheme,
} from '@mui/material';
import BedtimeRoundedIcon from '@mui/icons-material/BedtimeRounded';
import PowerSettingsNewRoundedIcon from '@mui/icons-material/PowerSettingsNewRounded';
import { useTranslation } from 'react-i18next';
import { apiFetch } from '../api/client';
import { HelpBadge } from './HelpTip';
import { useApp } from '../context/AppContext';
import type { SleepLevelId, SleepStatus } from '../types/api';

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

  const loadStatus = useCallback(async () => {
    try {
      const r: SleepStatus = await apiFetch('/api/power/sleep');
      setStatus(r);
      if (r && !r.s3_supported) {
        setLevel('eco');
      }
    } catch {
      /* silent */
    }
  }, []);

  useEffect(() => {
    loadStatus();
    const id = window.setInterval(loadStatus, 10000);
    return () => window.clearInterval(id);
  }, [loadStatus]);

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
              color="text.secondary"
              sx={{ fontFamily: theme.m3.monoFont }}
            >
              {last
                ? t('hardware.sleepLastSummary', {
                    level: last.level_label || last.level,
                    dur: formatSecondsCompact(last.duration_sec),
                    reason: wakeReasonLabel(last.wake_reason),
                    pdn: Number(last.pdn_sec ?? 0).toFixed(1),
                  })
                : ''}
            </Typography>
            <Button
              variant="contained"
              startIcon={<BedtimeRoundedIcon />}
              disabled={!canSuspend}
              onClick={() => setConfirmOpen(true)}
            >
              {t('hardware.sleepSuspendNow')}
            </Button>
          </Stack>
        </Stack>
      </CardContent>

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
