import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AppBar,
  Autocomplete,
  BottomNavigation,
  BottomNavigationAction,
  Box,
  Button,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  Drawer,
  FormControlLabel,
  IconButton,
  List,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  Paper,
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
import VpnKeyRoundedIcon from '@mui/icons-material/VpnKeyRounded';
import PublicRoundedIcon from '@mui/icons-material/PublicRounded';
import TelegramIcon from '@mui/icons-material/Telegram';
import PhoneInTalkRoundedIcon from '@mui/icons-material/PhoneInTalkRounded';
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
import SystemUpdateAltRoundedIcon from '@mui/icons-material/SystemUpdateAltRounded';
import MonitorHeartRoundedIcon from '@mui/icons-material/MonitorHeartRounded';
import { useTranslation } from 'react-i18next';
import { setAppLanguage } from '../i18n';
import { apiFetch } from '../api/client';
import { useApp } from '../context/AppContext';
import { HelpLabel, HelpTip } from './HelpTip';
import { QuickDiagDialog } from './QuickDiagDialog';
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
  { id: 'wireguard', labelKey: 'nav.wireguard', icon: <VpnKeyRoundedIcon /> },
  { id: 'ddns', labelKey: 'nav.ddns', icon: <PublicRoundedIcon /> },
  { id: 'telegram', labelKey: 'nav.telegram', icon: <TelegramIcon /> },
  { id: 'vowifi', labelKey: 'nav.vowifi', icon: <PhoneInTalkRoundedIcon /> },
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
const MOBILE_BOTTOM_TABS: NavTab[] = ['live', 'radio', 'speedtest', 'wifi', 'hardware'];

export const AppShell: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { t, i18n } = useTranslation();
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [sessionDialogOpen, setSessionDialogOpen] = useState(false);
  const [sessionName, setSessionName] = useState('');
  const [diagOpen, setDiagOpen] = useState(false);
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
    rebootPrompt,
    setBootProfileOpen,
    confirmRevertAllMods,
    updateInfo,
    updaterStatus,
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
      { label: t('nav.wireguard'), category: 'Tab', run: () => setActiveTab('wireguard') },
      { label: t('nav.ddns'), category: 'Tab', run: () => setActiveTab('ddns') },
      { label: t('nav.telegram'), category: 'Tab', run: () => setActiveTab('telegram') },
      { label: `${t('nav.vowifi')} (VoWiFi / VoLTE)`, category: 'Tab', run: () => setActiveTab('vowifi') },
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
        label: t('topbar.diagTitle'),
        category: 'Action',
        run: () => setDiagOpen(true),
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
    ? dev.softwareVersion
      ? `${dev.X_TP_DeviceModel} · FW ${dev.softwareVersion}`
      : dev.X_TP_DeviceModel
    : 'NX620v';

  const lock = telemetry?.lock;
  const lockText = lock?.enabled
    ? `${t('topbar.lockLabel')}: ${lock.earfcn}${lock.pci != null ? ` P${lock.pci}` : ''}`
    : t('topbar.lockFree');

  const throt = telemetry?.throttling;
  const throtState =
    !throt || (throt.state === 'unknown' && !throt.active && !throt.cpu_capped)
      ? 'unknown'
      : throt.state || 'normal';
  const throtLabel =
    throtState === 'throttling'
      ? throt?.total_devices
        ? `${t('topbar.throtActive')} ${throt.active_count}/${throt.total_devices}`
        : t('topbar.throtActive')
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

  const bootMode = rebootPrompt?.mode ?? 'auto';
  const bootCount = rebootPrompt?.items?.length ?? 0;
  const bootHasErr = rebootPrompt?.last_run ? !rebootPrompt.last_run.ok : false;
  const bootModeShort =
    bootMode === 'auto'
      ? t('topbar.bootModeAuto')
      : bootMode === 'prompt'
        ? t('topbar.bootModePrompt')
        : t('topbar.bootModeOff');
  const bootChipLabel =
    bootMode === 'off'
      ? `${t('topbar.bootLabel')}: ${bootModeShort}`
      : `${t('topbar.bootLabel')}: ${bootModeShort}${bootCount > 0 ? ` (${bootCount})` : ''}`;
  const bootChipBg = bootHasErr
    ? theme.m3.errorContainer
    : bootMode === 'auto'
      ? theme.m3.successContainer
      : bootMode === 'prompt'
        ? theme.m3.warningContainer
        : theme.m3.surfaceContainerHigh;
  const bootChipFg = bootHasErr
    ? theme.m3.onErrorContainer
    : bootMode === 'auto'
      ? theme.m3.onSuccessContainer
      : bootMode === 'prompt'
        ? theme.m3.onWarningContainer
        : theme.m3.onSurfaceVariant;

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
            width: 296,
            maxWidth: '84vw',
            bgcolor: theme.m3.surfaceContainerLow,
            borderRadius: '0 24px 24px 0',
            p: 1.5,
            display: 'flex',
            flexDirection: 'column',
          },
        }}
      >
        <Box sx={{ px: 2, pt: 1, pb: 1.5 }}>
          <Typography variant="h6" sx={{ fontWeight: 700, lineHeight: 1.2 }}>
            NX620v Suite
          </Typography>
          <Typography variant="caption" color="text.secondary" noWrap sx={{ display: 'block' }}>
            {modelText}
          </Typography>
        </Box>

        <Stack direction="row" spacing={0.75} flexWrap="wrap" useFlexGap sx={{ px: 1.5, pb: 1.25 }}>
          <HelpTip tip={t('tips.lockStatus')}>
            <Chip
              size="small"
              label={lockText}
              variant={lock?.enabled ? 'filled' : 'outlined'}
              sx={lock?.enabled ? { bgcolor: theme.m3.tertiaryContainer, color: theme.m3.onTertiaryContainer } : undefined}
              onClick={() => {
                setActiveTab('radio');
                setDrawerOpen(false);
              }}
            />
          </HelpTip>
          <HelpTip tip={t('tips.throttleStatus')}>
            <Chip
              size="small"
              label={throtLabel}
              onClick={() => {
                setActiveTab('hardware');
                setDrawerOpen(false);
              }}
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
          </HelpTip>
          <HelpTip tip={t('tips.bootStatus')}>
            <Chip
              size="small"
              clickable
              onClick={() => {
                setDrawerOpen(false);
                setBootProfileOpen(true);
              }}
              label={bootChipLabel}
              sx={{
                bgcolor: bootChipBg,
                color: bootChipFg,
              }}
            />
          </HelpTip>
        </Stack>

        <Divider sx={{ mb: 0.75 }} />

        <List sx={{ flexGrow: 1, overflowY: 'auto', py: 0.25 }}>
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
                  mb: 0.35,
                  '&.Mui-selected': {
                    bgcolor: theme.m3.secondaryContainer,
                    color: theme.m3.onSecondaryContainer,
                  },
                }}
              >
                <ListItemIcon sx={{ minWidth: 38, color: 'inherit' }}>{item.icon}</ListItemIcon>
                <ListItemText primary={t(item.labelKey)} />
              </ListItemButton>
            );
          })}
        </List>

        <Divider sx={{ my: 1 }} />

        <Stack spacing={1} sx={{ px: 1, pb: 'env(safe-area-inset-bottom)' }}>
          <Stack direction="row" spacing={1} alignItems="center" justifyContent="space-between">
            <FormControlLabel
              sx={{ m: 0 }}
              control={<Switch size="small" checked={engMode} onChange={(e) => setEngMode(e.target.checked)} />}
              label={<HelpLabel label={t('topbar.engMode')} tip={t('tips.engMode')} />}
            />
            <Stack direction="row" spacing={0.5} alignItems="center">
              <Button
                size="small"
                color="inherit"
                startIcon={<TranslateRoundedIcon fontSize="small" />}
                onClick={() => setAppLanguage(nextLang)}
                sx={{ minWidth: 0, px: 1 }}
              >
                {i18n.language.startsWith('pt') ? 'PT' : 'EN'}
              </Button>
              <IconButton size="small" color="inherit" onClick={cycleThemePref} aria-label={themeTooltip}>
                {themeIcon}
              </IconButton>
            </Stack>
          </Stack>

          <Stack direction="row" spacing={1}>
            <HelpTip tip={t('tips.recordRf')}>
              <Button
                size="small"
                fullWidth
                variant={recordingId ? 'contained' : 'outlined'}
                color={recordingId ? 'error' : 'inherit'}
                startIcon={recordingId ? <StopRoundedIcon /> : <FiberManualRecordRoundedIcon />}
                onClick={() => {
                  setDrawerOpen(false);
                  void handleToggleRecord();
                }}
              >
                {recordingId ? `${t('topbar.stopRec')} #${recordingId}` : t('topbar.record')}
              </Button>
            </HelpTip>
            <HelpTip tip={t('tips.revertMods')}>
              <Button
                size="small"
                variant="outlined"
                color="error"
                onClick={() => {
                  setDrawerOpen(false);
                  confirmRevertAllMods();
                }}
                sx={{ minWidth: 40, px: 1 }}
                aria-label={t('topbar.revertMods')}
              >
                <RestartAltRoundedIcon fontSize="small" />
              </Button>
            </HelpTip>
          </Stack>
        </Stack>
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
          <Toolbar
            sx={{
              gap: isMobile ? 0.75 : 1,
              minHeight: isMobile ? 56 : 60,
              flexWrap: isMobile ? 'nowrap' : 'wrap',
              py: isMobile ? 0.5 : 0.75,
              px: isMobile ? 1.25 : 2,
            }}
          >
            {isMobile && (
              <IconButton edge="start" onClick={() => setDrawerOpen(true)} color="inherit" aria-label="Menu">
                <MenuRoundedIcon />
              </IconButton>
            )}

            <Box sx={{ mr: 1, minWidth: 0, flexShrink: isMobile ? 1 : 0 }}>
              <Typography variant="subtitle1" noWrap sx={{ fontWeight: 600, lineHeight: 1.15 }}>
                {isMobile ? t(NAV_ITEMS.find((n) => n.id === activeTab)?.labelKey || 'nav.live') : 'NX620v Suite'}
              </Typography>
              {!isMobile && (
                <Typography variant="caption" color="text.secondary" sx={{ display: 'block', lineHeight: 1.1 }}>
                  {modelText}
                </Typography>
              )}
            </Box>

            {/* Quick Jump (desktop/tablet) */}
            {!isMobile && (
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
                sx={{ width: { sm: 220, lg: 260 } }}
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
            )}

            <Box sx={{ flexGrow: 1 }} />

            {/* Status & Controls */}
            <Stack direction="row" spacing={0.75} alignItems="center" flexWrap={isMobile ? 'nowrap' : 'wrap'} useFlexGap>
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
                            ? 'error.main'
                            : 'warning.main',
                    }}
                  />
                }
                label={wsLabel}
                variant="outlined"
                onClick={wsStatus !== 'live' ? () => void refreshNow() : undefined}
              />

              {isMobile ? (
                <Tooltip title={t('topbar.diagTooltip')}>
                  <IconButton
                    size="small"
                    color="primary"
                    onClick={() => setDiagOpen(true)}
                    aria-label={t('topbar.diagTitle')}
                  >
                    <MonitorHeartRoundedIcon fontSize="small" />
                  </IconButton>
                </Tooltip>
              ) : (
                <Tooltip title={t('topbar.diagTooltip')}>
                  <Button
                    size="small"
                    variant="outlined"
                    color="primary"
                    startIcon={<MonitorHeartRoundedIcon fontSize="small" />}
                    onClick={() => setDiagOpen(true)}
                  >
                    {t('topbar.diagBtn')}
                  </Button>
                </Tooltip>
              )}

              {!isMobile && (
                <>
                  <HelpTip tip={t('tips.lockStatus')}>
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
                  </HelpTip>

                  <HelpTip tip={t('tips.throttleStatus')}>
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
                  </HelpTip>
                </>
              )}

              {updaterStatus?.update_available ? (
                <Tooltip title={t('topbar.updateTooltip')}>
                  <Chip
                    size="small"
                    clickable
                    onClick={() => setSettingsOpen(true)}
                    icon={<SystemUpdateAltRoundedIcon sx={{ fontSize: '15px !important' }} />}
                    label={isMobile ? `v${updaterStatus.latest_version}` : t('topbar.updateAvailable', { ver: updaterStatus.latest_version })}
                    sx={{
                      bgcolor: theme.m3.primaryContainer,
                      color: theme.m3.onPrimaryContainer,
                      fontWeight: 600,
                    }}
                  />
                </Tooltip>
              ) : (
                !updaterStatus &&
                updateInfo?.has_update &&
                /^https:\/\//i.test(updateInfo.release_url || '') && (
                  <Tooltip title={t('topbar.updateTooltip')}>
                    <Chip
                      size="small"
                      clickable
                      component="a"
                      href={updateInfo.release_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      icon={<SystemUpdateAltRoundedIcon sx={{ fontSize: '15px !important' }} />}
                      label={isMobile ? `v${updateInfo.latest_version}` : t('topbar.updateAvailable', { ver: updateInfo.latest_version })}
                      sx={{
                        bgcolor: theme.m3.primaryContainer,
                        color: theme.m3.onPrimaryContainer,
                        fontWeight: 600,
                        textDecoration: 'none',
                      }}
                    />
                  </Tooltip>
                )
              )}

              {!isMobile && (
                <>
                  <HelpTip tip={t('tips.bootStatus')}>
                    <Chip
                      size="small"
                      clickable
                      onClick={() => setBootProfileOpen(true)}
                      label={bootChipLabel}
                      sx={{
                        bgcolor: bootChipBg,
                        color: bootChipFg,
                      }}
                    />
                  </HelpTip>

                  <HelpTip tip={t('tips.recordRf')}>
                    <Button
                      size="small"
                      variant={recordingId ? 'contained' : 'outlined'}
                      color={recordingId ? 'error' : 'inherit'}
                      startIcon={recordingId ? <StopRoundedIcon /> : <FiberManualRecordRoundedIcon />}
                      onClick={handleToggleRecord}
                    >
                      {recordingId ? `${t('topbar.stopRec')} #${recordingId}` : t('topbar.record')}
                    </Button>
                  </HelpTip>

                  <HelpTip tip={t('tips.revertMods')}>
                    <IconButton size="small" color="error" onClick={confirmRevertAllMods}>
                      <RestartAltRoundedIcon fontSize="small" />
                    </IconButton>
                  </HelpTip>

                  <FormControlLabel
                    sx={{ m: 0, ml: 0.5 }}
                    control={<Switch size="small" checked={engMode} onChange={(e) => setEngMode(e.target.checked)} />}
                    label={<HelpLabel variant="caption" label={t('topbar.engMode')} tip={t('tips.engMode')} />}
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
                </>
              )}

              {isMobile && (
                <IconButton size="small" color="inherit" onClick={() => setSettingsOpen(true)} aria-label={t('nav.settings')}>
                  <SettingsRoundedIcon fontSize="small" />
                </IconButton>
              )}
            </Stack>
          </Toolbar>
        </AppBar>

        {/* Page Container */}
        <Box
          component="main"
          sx={{
            flexGrow: 1,
            p: { xs: 1.5, sm: 2.5 },
            pb: { xs: 'calc(80px + env(safe-area-inset-bottom))', md: 2.5 },
            maxWidth: 1640,
            width: '100%',
            mx: 'auto',
          }}
        >
          {children}
        </Box>

        {/* Mobile M3 Bottom Navigation Bar */}
        {isMobile && (
          <Paper
            elevation={3}
            sx={{
              position: 'fixed',
              bottom: 0,
              left: 0,
              right: 0,
              zIndex: 1200,
              bgcolor: theme.m3.surfaceContainerLow,
              borderTop: `1px solid ${theme.m3.outlineVariant}`,
              pb: 'env(safe-area-inset-bottom)',
            }}
          >
            <BottomNavigation
              showLabels
              value={MOBILE_BOTTOM_TABS.includes(activeTab) ? activeTab : false}
              onChange={(_e, next: NavTab) => setActiveTab(next)}
              sx={{
                bgcolor: 'transparent',
                height: 64,
                '& .MuiBottomNavigationAction-root': {
                  minWidth: 0,
                  px: 0.5,
                  color: theme.m3.onSurfaceVariant,
                  '&.Mui-selected': { color: theme.palette.primary.main },
                  '& .MuiBottomNavigationAction-label': {
                    fontSize: '0.68rem',
                    mt: 0.25,
                    '&.Mui-selected': { fontSize: '0.7rem', fontWeight: 600 },
                  },
                },
              }}
            >
              {MOBILE_BOTTOM_TABS.map((id) => {
                const nav = NAV_ITEMS.find((n) => n.id === id)!;
                return <BottomNavigationAction key={id} value={id} label={t(nav.labelKey)} icon={nav.icon} />;
              })}
            </BottomNavigation>
          </Paper>
        )}
      </Box>

      {/* Quick Connectivity Diagnostics Dialog */}
      <QuickDiagDialog open={diagOpen} onClose={() => setDiagOpen(false)} />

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
