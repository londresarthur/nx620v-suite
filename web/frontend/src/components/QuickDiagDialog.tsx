import React, { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Box,
  Button,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  LinearProgress,
  Stack,
  Typography,
  useTheme,
} from '@mui/material';
import RefreshRoundedIcon from '@mui/icons-material/RefreshRounded';
import { useTranslation } from 'react-i18next';
import { apiFetch } from '../api/client';
import type { QuickDiagCheck, QuickDiagResult } from '../types/api';

interface Props {
  open: boolean;
  onClose: () => void;
}

export const QuickDiagDialog: React.FC<Props> = ({ open, onClose }) => {
  const { t, i18n } = useTranslation();
  const theme = useTheme();
  const isEn = i18n.language.startsWith('en');

  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<QuickDiagResult | null>(null);
  const [errMsg, setErrMsg] = useState('');

  const runCheck = useCallback(async () => {
    setLoading(true);
    setErrMsg('');
    try {
      const r: QuickDiagResult = await apiFetch('/api/net/quick-check');
      setResult(r);
    } catch (e) {
      setErrMsg((e as Error).message || 'Error');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (open) {
      void runCheck();
    }
  }, [open, runCheck]);

  const severityFor = (tone?: string): 'success' | 'warning' | 'error' => {
    if (tone === 'success') return 'success';
    if (tone === 'warning') return 'warning';
    return 'error';
  };

  const badgeProps = (st: string) => {
    if (st === 'ok') {
      return {
        label: t('topbar.diagOk'),
        bg: theme.m3.successContainer,
        fg: theme.m3.onSuccessContainer,
      };
    }
    if (st === 'warn') {
      return {
        label: t('topbar.diagWarn'),
        bg: theme.m3.warningContainer,
        fg: theme.m3.onWarningContainer,
      };
    }
    return {
      label: t('topbar.diagFail'),
      bg: theme.m3.errorContainer,
      fg: theme.m3.onErrorContainer,
    };
  };

  const verdictText = result
    ? (isEn && result.verdict_en ? result.verdict_en : result.verdict)
    : '';

  return (
    <Dialog open={open} onClose={onClose} maxWidth="sm" fullWidth>
      <DialogTitle sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1 }}>
        <Typography variant="h6" component="span" fontWeight={600}>
          {t('topbar.diagTitle')}
        </Typography>
        <Button
          size="small"
          variant="outlined"
          startIcon={<RefreshRoundedIcon />}
          disabled={loading}
          onClick={() => void runCheck()}
        >
          {loading ? t('topbar.diagTesting') : t('topbar.diagRetest')}
        </Button>
      </DialogTitle>

      <DialogContent sx={{ pt: 1 }}>
        <Stack spacing={1.5}>
          {loading && (
            <Box>
              <LinearProgress sx={{ borderRadius: 1, mb: 1 }} />
              <Typography variant="body2" color="text.secondary">
                {t('topbar.diagRunning')}
              </Typography>
            </Box>
          )}

          {!loading && errMsg && <Alert severity="error">{errMsg}</Alert>}

          {!loading && result && (
            <>
              <Alert
                severity={severityFor(result.tone)}
                action={
                  result.total_ms > 0 ? (
                    <Typography
                      variant="caption"
                      sx={{ fontFamily: theme.m3.monoFont, alignSelf: 'center', pr: 0.5 }}
                    >
                      {(result.total_ms / 1000).toFixed(1)} s
                    </Typography>
                  ) : undefined
                }
              >
                {verdictText}
              </Alert>

              <Box
                sx={{
                  border: `1px solid ${theme.m3.outlineVariant}`,
                  borderRadius: 2.5,
                  overflow: 'hidden',
                }}
              >
                {(result.checks || []).map((c: QuickDiagCheck, idx: number) => {
                  const bp = badgeProps(c.status);
                  const detail = isEn && c.detail_en ? c.detail_en : c.detail;
                  return (
                    <React.Fragment key={c.id || idx}>
                      {idx > 0 && <Divider />}
                      <Stack
                        direction="row"
                        alignItems="center"
                        justifyContent="space-between"
                        spacing={1.5}
                        sx={{ px: 1.5, py: 1 }}
                      >
                        <Box sx={{ minWidth: 0 }}>
                          <Typography variant="body2" fontWeight={600} component="span">
                            {c.name}
                          </Typography>
                          {detail && (
                            <Typography
                              variant="caption"
                              color="text.secondary"
                              sx={{ ml: 1 }}
                              component="span"
                            >
                              {detail}
                            </Typography>
                          )}
                        </Box>
                        <Stack direction="row" spacing={1} alignItems="center" sx={{ flexShrink: 0 }}>
                          <Typography
                            variant="caption"
                            color="text.secondary"
                            sx={{ fontFamily: theme.m3.monoFont }}
                          >
                            {c.ms != null ? `${Math.round(c.ms)} ms` : '--'}
                          </Typography>
                          <Chip
                            size="small"
                            label={bp.label}
                            sx={{
                              height: 22,
                              fontWeight: 700,
                              fontSize: '0.68rem',
                              bgcolor: bp.bg,
                              color: bp.fg,
                            }}
                          />
                        </Stack>
                      </Stack>
                    </React.Fragment>
                  );
                })}
              </Box>
            </>
          )}
        </Stack>
      </DialogContent>

      <DialogActions sx={{ px: 3, pb: 2 }}>
        <Button onClick={onClose}>{t('common.close')}</Button>
      </DialogActions>
    </Dialog>
  );
};
