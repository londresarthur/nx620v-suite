import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AppBar,
  Autocomplete,
  Box,
  Button,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Drawer,
  FormControlLabel,
  IconButton,
  List,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  Stack,
  Switch,
  TextField,
  Toolbar,
  Tooltip,
  Typography,
  useMediaQuery,
  useTheme,
} from '@mui/material';
import DashboardRoundedIcon from '@mui/icons-material/DashboardRounded';
import SpeedRoundedIcon from '@mui/icons-material/SpeedRounded';
import SatelliteAltRoundedIcon from '@mui/icons-material/SatelliteAltRounded';
import WifiRoundedIcon from '@mui/icons-material/WifiRounded';
import MapRoundedIcon from '@mui/icons-material/MapRounded';
import CellTowerRoundedIcon from '@mui/icons-material/CellTowerRounded';
import SettingsInputAntennaRoundedIcon from '@mui/icons-material/SettingsInputAntennaRounded';
import MemoryRoundedIcon from '@mui/icons-material/MemoryRounded';
import SmsRoundedIcon from '@mui/icons-material/SmsRounded';
import SimCardRoundedIcon from '@mui/icons-material/SimCardRounded';
import TerminalRoundedIcon from '@mui/icons-material/TerminalRounded';
import SettingsRoundedIcon from '@mui/icons-material/SettingsRounded';
import MenuRoundedIcon from '@mui/icons-material/MenuRounded';
import BrightnessAutoRoundedIcon from '@mui/icons-material/BrightnessAutoRounded';
import LightModeRoundedIcon from '@mui/icons-material/LightModeRounded';
import DarkModeRoundedIcon from '@mui/icons-material/DarkModeRounded';
import FiberManualRecordRoundedIcon from '@mui/icons-material/FiberManualRecordRounded';
import StopRoundedIcon from '@mui/icons-material/StopRounded';
import RestartAltRoundedIcon from '@mui/icons-material/RestartAltRounded';
import TranslateRoundedIcon from '@mui/icons-material/TranslateRounded';
import SearchRoundedIcon from '@mui/icons-material/SearchRounded';
import { useTranslation } from 'react-i18next';
import { setAppLanguage } from '../i18n';
import { apiFetch } from '../api/client';
import { useApp } from '../context/AppContext';
import type { NavTab } from '../types/api';

interface NavDef {
  id: NavTab;
  labelKey: string;
  icon: React.ReactNode;
  requiresEng?: boolean;
}

const NAV_ITEMS: NavDef[] = [
  { id: 'live', labelKey: 'nav.live', icon: <DashboardRoundedIcon /> },
  { id: 'speedtest', labelKey: 'nav.speedtest', icon: <SpeedRoundedIcon /> },
  { id: 'starlink', labelKey: 'nav.starlink', icon: <SatelliteAltRoundedIcon /> },
  { id: 'wifi', labelKey: 'nav.wifi', icon: <WifiRoundedIcon /> },
  { id: 'anatel', labelKey: 'nav.anatel', icon: <MapRoundedIcon /> },
  { id: 'radio', labelKey: 'nav.radio', icon: <CellTowerRoundedIcon /> },
  { id: 'mimo', labelKey: 'nav.mimo', icon: <SettingsInputAntennaRoundedIcon /> },
  { id: 'hardware', labelKey: 'nav.hardware', icon: <MemoryRoundedIcon /> },
  { id: 'comms', labelKey: 'nav.comms', icon: <SmsRoundedIcon /> },
  { id: 'esim', labelKey: 'nav.esim', icon: <SimCardRoundedIcon /> },
  { id: 'eng', labelKey: 'nav.eng', icon: <TerminalRoundedIcon />, requiresEng: true },
];

interface QuickAction {
  label: string;
  category: string;
  run: () => void;
}

const RAIL_WIDTH = 84;

export const AppShell: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { t, i18n } = useTranslation();
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [sessionDialogOpen, setSessionDialogOpen] = useState(false);
  const [sessionName, setSessionName] = useState('');
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  const {
    activeTab,
    setActiveTab,
    engMode,
    setEngMode,
    themePref,
    cycleThemePref,
    wsStatus,
    telemetry,
    recordingId,
    setRecordingId,
    setSessions,
    bootAll,
    toggleAllBootReapply,
    confirmRevertAllMods,
    setSettingsOpen,
    setAnatelSearchOverride,
    notify,
    refreshNow,
  } = useApp();

  // Keyboard shortcut '/' focuses quick search
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (document.activeElement?.tagName || '').toUpperCase();
      if (e.key === '/' && tag !== 'INPUT' && tag !== 'TEXTAREA') {
        e.preventDefault();
        searchInputRef.current?.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const quickActions = useMemo<QuickAction[]>(
    () => [
      { label: t('nav.live'), category: 'Tab', run: () => setActiveTab('live') },
      { label: t('nav.speedtest'), category: 'Tab', run: () => setActiveTab('speedtest') },
      { label: t('nav.starlink'), category: 'Tab', run: () => setActiveTab('starlink') },
      { label: t('nav.wifi'), category: 'Tab', run: () => setActiveTab('wifi') },
      { label: t('nav.anatel'), category: 'Tab', run: () => setActiveTab('anatel') },
      { label: t('nav.radio'), category: 'Tab', run: () => setActiveTab('radio') },
      { label: t('nav.mimo'), category: 'Tab', run: () => setActiveTab('mimo') },
      { label: t('nav.hardware'), category: 'Tab', run: () => setActiveTab('hardware') },
      { label: t('nav.comms'), category: 'Tab', run: () => setActiveTab('comms') },
      { label: t('nav.esim'), category: 'Tab', run: () => setActiveTab('esim') },
      {
        label: t('nav.eng'),
        category: 'Tab',
        run: () => {
          setEngMode(true);
          setActiveTab('eng', true);
        },
      },
      {
        label: 'Wi-Fi 5 GHz 160 MHz (CH 36)',
        category: 'Action',
        run: async () => {
          setActiveTab('wifi');
          try {
            await apiFetch('/api/wifi/force-160', {
              method: 'POST',
              body: JSON.stringify({ channel: 36, enable_guard: true }),
            });
            notify('160 MHz enabled on CH 36 (CAC DFS ~65s)', 'success');
          } catch (e) {
            notify((e as Error).message, 'error');
          }
        },
      },
      {
        label: 'Fan TURBO (100%)',
        category: 'Action',
        run: async () => {
          try {
            await apiFetch('/api/fan/config', {
              method: 'POST',
              body: JSON.stringify({ mode: 'manual', manual_gear: 3 }),
            });
            notify('Cooler → TURBO (100%)', 'success');
            refreshNow();
          } catch (e) {
            notify((e as Error).message, 'error');
          }
        },
      },
      {
        label: t('nav.settings'),
        category: 'Dialog',
        run: () => setSettingsOpen(true),
      },
    ],
    [notify, refreshNow, setActiveTab, setEngMode, setSettingsOpen, t]
  );

  const visibleNav = NAV_ITEMS.filter((item) => !item.requiresEng || engMode);

  const handleToggleRecord = async () => {
    if (recordingId) {
      try {
        const r = await apiFetch('/api/sessions/stop', { method: 'POST' });
        setRecordingId(null);
        setSessions(r.sessions || []);
        notify('Session saved', 'success');
      } catch (e) {
        notify((e as Error).message, 'error');
      }
    } else {
      setSessionName(`Session ${new Date().toLocaleTimeString(undefined, { hour12: false })}`);
      setSessionDialogOpen(true);
    }
  };

  const handleStartSession = async () => {
    try {
      const name = sessionName.trim() || 'RF Session';
      const r = await apiFetch(`/api/sessions/start?name=${encodeURIComponent(name)}`, { method: 'POST' });
      setRecordingId(r.session_id);
      setSessions(r.sessions || []);
      setSessionDialogOpen(false);
    } catch (e) {
      notify((e as Error).message, 'error');
    }
  };

  const dev = telemetry?.web?.device;
  const modelText = dev?.X_TP_DeviceModel
    ? `${dev.X_TP_DeviceModel} · FW ${dev.softwareVersion || ''}`
    : 'NX620v · RG500L-EU';

  const lock = telemetry?.lock;
  const lockText = lock?.enabled
    ? `${t('topbar.lockLabel')}: ${lock.earfcn}${lock.pci != null ? ` P${lock.pci}` : ''}`
    : t('topbar.lockFree');

  const throt = telemetry?.throttling;
  const throtState = !throt || throt.state === 'unknown' || !throt.total_devices ? 'unknown' : throt.state || 'normal';
  const throtLabel =
    throtState === 'throttling'
      ? `${t('topbar.throtActive')} ${throt?.active_count}/${throt?.total_devices}`
      : throtState === 'warning'
        ? t('topbar.throtWarn')
        : throtState === 'unknown'
          ? t('topbar.throtUnknown')
          : t('topbar.throtOk');

  const wsLabel =
    wsStatus === 'live'
      ? t('topbar.wsLive')
      : wsStatus === 'error'
        ? t('topbar.wsError')
        : wsStatus === 'reconnecting'
          ? t('topbar.wsReconnecting')
          : t('topbar.wsConnecting');

  const themeIcon =
    themePref === 'system' ? (
      <BrightnessAutoRoundedIcon fontSize="small" />
    ) : themePref === 'light' ? (
      <LightModeRoundedIcon fontSize="small" />
    ) : (
      <DarkModeRoundedIcon fontSize="small" />
    );

  const themeTooltip =
    themePref === 'system'
      ? t('topbar.themeSystem')
      : themePref === 'light'
        ? t('topbar.themeLight')
        : t('topbar.themeDark');

  const nextLang = i18n.language.startsWith('pt') ? 'en' : 'pt';

  return (
    <Box sx={{ display: 'flex', minHeight: '100vh', bgcolor: theme.m3.surface }}>
      {/* Desktop M3 Navigation Rail */}
      {!isMobile && (
        <Box
          component="nav"
          sx={{
            width: RAIL_WIDTH,
            flexShrink: 0,
            position: 'sticky',
            top: 0,
            height: '100vh',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            py: 1.5,
            gap: 0.5,
            bgcolor: theme.m3.surfaceContainerLow,
            borderRight: `1px solid ${theme.m3.outlineVariant}`,
            zIndex: 1200,
            overflowY: 'auto',
          }}
        >
          <Box
            sx={{
              width: 44,
              height: 44,
              borderRadius: 3.5,
              mb: 1,
              display: 'grid',
              placeItems: 'center',
              bgcolor: theme.m3.primaryContainer,
              color: theme.m3.onPrimaryContainer,
              fontWeight: 700,
              fontSize: '0.95rem',
              letterSpacing: '-0.02em',
              flexShrink: 0,
            }}
          >
            NX
          </Box>

          {visibleNav.map((item) => {
            const active = activeTab === item.id;
            return (
              <Box
                key={item.id}
                onClick={() => setActiveTab(item.id)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => e.key === 'Enter' && setActiveTab(item.id)}
                sx={{
                  width: 72,
                  py: 0.5,
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  cursor: 'pointer',
                  userSelect: 'none',
                  '&:hover .rail-pill': {
                    bgcolor: active ? theme.m3.secondaryContainer : theme.m3.surfaceContainerHigh,
                  },
                }}
              >
                <Box
                  className="rail-pill"
                  sx={{
                    width: 56,
                    height: 32,
                    borderRadius: 9999,
                    display: 'grid',
                    placeItems: 'center',
                    transition: 'background-color 150ms ease',
                    bgcolor: active ? theme.m3.secondaryContainer : 'transparent',
                    color: active ? theme.m3.onSecondaryContainer : theme.m3.onSurfaceVariant,
                    '& svg': { fontSize: 20 },
                  }}
                >
                  {item.icon}
                </Box>
                <Typography
                  variant="caption"
                  sx={{
                    mt: 0.35,
                    fontSize: '0.69rem',
                    fontWeight: active ? 600 : 500,
                    color: active ? theme.m3.onSurface : theme.m3.onSurfaceVariant,
                    lineHeight: 1.15,
                    textAlign: 'center',
                  }}
                >
                  {t(item.labelKey)}
                </Typography>
              </Box>
            );
          })}

          <Box sx={{ flexGrow: 1 }} />

          <Tooltip title={t('nav.settings')} placement="right">
            <IconButton onClick={() => setSettingsOpen(true)} sx={{ color: theme.m3.onSurfaceVariant }}>
              <SettingsRoundedIcon />
            </IconButton>
          </Tooltip>
        </Box>
      )}

      {/* Mobile M3 Navigation Drawer */}
      <Drawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        PaperProps={{
          sx: {
            width: 280,
            bgcolor: theme.m3.surfaceContainerLow,
            borderRadius: '0 24px 24px 0',
            p: 1.5,
          },
        }}
      >
        <Typography variant="h6" sx={{ px: 2, py: 1.5 }}>
          NX620v Suite
        </Typography>
        <List>
          {visibleNav.map((item) => {
            const active = activeTab === item.id;
            return (
              <ListItemButton
                key={item.id}
                selected={active}
                onClick={() => {
                  setActiveTab(item.id);
                  setDrawerOpen(false);
                }}
                sx={{
                  borderRadius: 9999,
                  mb: 0.5,
                  '&.Mui-selected': {
                    bgcolor: theme.m3.secondaryContainer,
                    color: theme.m3.onSecondaryContainer,
                  },
                }}
              >
                <ListItemIcon sx={{ minWidth: 40, color: 'inherit' }}>{item.icon}</ListItemIcon>
                <ListItemText primary={t(item.labelKey)} />
              </ListItemButton>
            );
          })}
        </List>
      </Drawer>

      {/* Main Content Area */}
      <Box sx={{ flexGrow: 1, minWidth: 0, display: 'flex', flexDirection: 'column' }}>
        {/* M3 Top App Bar */}
        <AppBar
          position="sticky"
          elevation={0}
          sx={{
            bgcolor: theme.m3.surfaceContainerLow,
            color: theme.m3.onSurface,
            borderBottom: `1px solid ${theme.m3.outlineVariant}`,
          }}
        >
          <Toolbar sx={{ gap: 1, minHeight: 60, flexWrap: 'wrap', py: 0.75 }}>
            {isMobile && (
              <IconButton edge="start" onClick={() => setDrawerOpen(true)} color="inherit">
                <MenuRoundedIcon />
              </IconButton>
            )}

            <Box sx={{ mr: 1 }}>
              <Typography variant="subtitle1" sx={{ fontWeight: 600, lineHeight: 1.15 }}>
                NX620v Suite
              </Typography>
              <Typography variant="caption" color="text.secondary" sx={{ display: 'block', lineHeight: 1.1 }}>
                {modelText}
              </Typography>
            </Box>

            {/* Quick Jump */}
            <Autocomplete<QuickAction, false, false, true>
              freeSolo
              size="small"
              options={quickActions}
              getOptionLabel={(o) => (typeof o === 'string' ? o : o.label)}
              onChange={(_e, val) => {
                if (!val) return;
                if (typeof val === 'string') {
                  const q = val.trim();
                  if (q) {
                    setAnatelSearchOverride(q);
                    setActiveTab('anatel');
                  }
                } else {
                  val.run();
                }
              }}
              sx={{ width: { xs: '100%', sm: 230, lg: 260 }, order: { xs: 10, sm: 0 } }}
              renderOption={(props, opt) => {
                const { key, ...rest } = props;
                return (
                  <Box component="li" key={key} {...rest} sx={{ display: 'flex', justifyContent: 'space-between', gap: 1 }}>
                    <Typography variant="body2">{opt.label}</Typography>
                    <Chip size="small" label={opt.category} sx={{ height: 20, fontSize: '0.68rem' }} />
                  </Box>
                );
              }}
              renderInput={(params) => (
                <TextField
                  {...params}
                  inputRef={searchInputRef}
                  placeholder={t('topbar.searchPlaceholder')}
                  slotProps={{
                    input: {
                      ...params.InputProps,
                      startAdornment: <SearchRoundedIcon sx={{ fontSize: 18, color: 'text.secondary', mr: 0.5 }} />,
                    },
                  }}
                />
              )}
            />

            <Box sx={{ flexGrow: 1 }} />

            {/* Status & Controls */}
            <Stack direction="row" spacing={0.75} alignItems="center" flexWrap="wrap" useFlexGap>
              <Chip
                size="small"
                icon={
                  <FiberManualRecordRoundedIcon
                    sx={{
                      fontSize: '10px !important',
                      color:
                        wsStatus === 'live'
                          ? 'success.main'
                          : wsStatus === 'error'
                            ? 'warning.main'
                            : 'error.main',
                    }}
                  />
                }
                label={wsLabel}
                variant="outlined"
                onClick={wsStatus !== 'live' ? () => void refreshNow() : undefined}
              />

              <Chip
                size="small"
                label={lockText}
                variant={lock?.enabled ? 'filled' : 'outlined'}
                sx={
                  lock?.enabled
                    ? { bgcolor: theme.m3.tertiaryContainer, color: theme.m3.onTertiaryContainer }
                    : undefined
                }
                onClick={() => setActiveTab('radio')}
              />

              <Chip
                size="small"
                label={throtLabel}
                onClick={() => setActiveTab('hardware')}
                sx={{
                  bgcolor:
                    throtState === 'throttling'
                      ? theme.m3.errorContainer
                      : throtState === 'warning'
                        ? theme.m3.warningContainer
                        : theme.m3.surfaceContainerHigh,
                  color:
                    throtState === 'throttling'
                      ? theme.m3.onErrorContainer
                      : throtState === 'warning'
                        ? theme.m3.onWarningContainer
                        : theme.m3.onSurfaceVariant,
                }}
              />

              <Tooltip title="System · Wi-Fi 160M · Cooler">
                <Chip
                  size="small"
                  clickable
                  onClick={toggleAllBootReapply}
                  label={`${t('topbar.bootLabel')} ${bootAll.active_count}/${bootAll.total}`}
                  sx={{
                    bgcolor: bootAll.all_enabled
                      ? theme.m3.successContainer
                      : bootAll.any_enabled
                        ? theme.m3.warningContainer
                        : theme.m3.surfaceContainerHigh,
                    color: bootAll.all_enabled
                      ? theme.m3.onSuccessContainer
                      : bootAll.any_enabled
                        ? theme.m3.onWarningContainer
                        : theme.m3.onSurfaceVariant,
                  }}
                />
              </Tooltip>

              <Button
                size="small"
                variant={recordingId ? 'contained' : 'outlined'}
                color={recordingId ? 'error' : 'inherit'}
                startIcon={recordingId ? <StopRoundedIcon /> : <FiberManualRecordRoundedIcon />}
                onClick={handleToggleRecord}
              >
                {recordingId ? `${t('topbar.stopRec')} #${recordingId}` : t('topbar.record')}
              </Button>

              <Tooltip title={t('topbar.revertMods')}>
                <IconButton size="small" color="error" onClick={confirmRevertAllMods}>
                  <RestartAltRoundedIcon fontSize="small" />
                </IconButton>
              </Tooltip>

              <FormControlLabel
                sx={{ m: 0, ml: 0.5 }}
                control={<Switch size="small" checked={engMode} onChange={(e) => setEngMode(e.target.checked)} />}
                label={<Typography variant="caption">{t('topbar.engMode')}</Typography>}
              />

              <Tooltip title={`${t('topbar.language')}: ${nextLang.toUpperCase()}`}>
                <Button
                  size="small"
                  color="inherit"
                  startIcon={<TranslateRoundedIcon fontSize="small" />}
                  onClick={() => setAppLanguage(nextLang)}
                  sx={{ minWidth: 0, px: 1 }}
                >
                  {i18n.language.startsWith('pt') ? 'PT' : 'EN'}
                </Button>
              </Tooltip>

              <Tooltip title={themeTooltip}>
                <IconButton size="small" color="inherit" onClick={cycleThemePref}>
                  {themeIcon}
                </IconButton>
              </Tooltip>

              {isMobile && (
                <IconButton size="small" color="inherit" onClick={() => setSettingsOpen(true)}>
                  <SettingsRoundedIcon fontSize="small" />
                </IconButton>
              )}
            </Stack>
          </Toolbar>
        </AppBar>

        {/* Page Container */}
        <Box component="main" sx={{ flexGrow: 1, p: { xs: 1.5, sm: 2.5 }, maxWidth: 1640, width: '100%', mx: 'auto' }}>
          {children}
        </Box>
      </Box>

      {/* Start Recording Session Dialog */}
      <Dialog open={sessionDialogOpen} onClose={() => setSessionDialogOpen(false)} maxWidth="xs" fullWidth>
        <DialogTitle>{t('dialogs.startSessionTitle')}</DialogTitle>
        <DialogContent>
          <TextField
            autoFocus
            size="small"
            fullWidth
            sx={{ mt: 1 }}
            label={t('dialogs.sessionName')}
            value={sessionName}
            onChange={(e) => setSessionName(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && handleStartSession()}
          />
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2 }}>
          <Button onClick={() => setSessionDialogOpen(false)}>{t('common.cancel')}</Button>
          <Button variant="contained" onClick={handleStartSession}>
            {t('topbar.record')}
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
};
