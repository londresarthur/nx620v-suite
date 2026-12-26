import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import type { AlertColor } from '@mui/material';
import { useTranslation } from 'react-i18next';
import { apiFetch, getUiPin, PinRequiredError, registerPinRequiredHandler, setUiPin } from '../api/client';
import type {
  BootAllStatus,
  BootReapplyStatus,
  BootstrapData,
  NavTab,
  PresetItem,
  SessionItem,
  TelemetryData,
  UbusEvent,
  Wifi160Guard,
} from '../types/api';
import { playSatelliteChime } from '../utils/format';

export type ThemePref = 'system' | 'light' | 'dark';
export type WsStatus = 'connecting' | 'live' | 'reconnecting' | 'error';

export interface TelemetryHistory {
  labels: string[];
  rsrp: (number | null)[];
  sinr: (number | null)[];
  soc: (number | null)[];
  pa5: (number | null)[];
  pa4: (number | null)[];
  w5: (number | null)[];
  w2Util: (number | null)[];
  w5Util: (number | null)[];
  mbps: number[];
}

export interface ConfirmRequest {
  message: string;
  onConfirm: () => Promise<void> | void;
}

interface AppContextValue {
  activeTab: NavTab;
  setActiveTab: (tab: NavTab, force?: boolean) => void;
  engMode: boolean;
  setEngMode: (v: boolean) => void;
  themePref: ThemePref;
  cycleThemePref: () => void;
  wsStatus: WsStatus;
  bootstrap: BootstrapData | null;
  telemetry: TelemetryData | null;
  history: TelemetryHistory;
  ubusEvents: UbusEvent[];
  clearUbusEvents: () => void;
  presets: PresetItem[];
  setPresets: React.Dispatch<React.SetStateAction<PresetItem[]>>;
  sessions: SessionItem[];
  setSessions: React.Dispatch<React.SetStateAction<SessionItem[]>>;
  recordingId: number | null;
  setRecordingId: React.Dispatch<React.SetStateAction<number | null>>;
  bootAll: BootAllStatus;
  setBootAll: React.Dispatch<React.SetStateAction<BootAllStatus>>;
  bootReapply: BootReapplyStatus | null;
  setBootReapply: React.Dispatch<React.SetStateAction<BootReapplyStatus | null>>;
  wifi160Guard: Wifi160Guard | null;
  setWifi160Guard: React.Dispatch<React.SetStateAction<Wifi160Guard | null>>;
  antennaCoords: [number, number] | null;
  setAntennaCoords: React.Dispatch<React.SetStateAction<[number, number] | null>>;
  satAudio: boolean;
  setSatAudio: React.Dispatch<React.SetStateAction<boolean>>;
  anatelSearchOverride: string;
  setAnatelSearchOverride: React.Dispatch<React.SetStateAction<string>>;
  settingsOpen: boolean;
  setSettingsOpen: React.Dispatch<React.SetStateAction<boolean>>;
  pinOpen: boolean;
  submitPin: (pin: string) => void;
  confirmReq: ConfirmRequest | null;
  confirmDanger: (message: string, onConfirm: () => Promise<void> | void) => void;
  closeConfirm: () => void;
  snackbar: { open: boolean; message: string; severity: AlertColor };
  notify: (message: string, severity?: AlertColor) => void;
  closeSnackbar: () => void;
  refreshNow: () => Promise<void>;
  reloadBootstrap: () => Promise<void>;
  toggleAllBootReapply: () => Promise<void>;
  confirmRevertAllMods: () => void;
  activateStarlinkQuick: () => Promise<void>;
  restoreNormalQuick: (rat?: string) => Promise<void>;
}

const HIST_MAX = 40;
const EMPTY_HIST: TelemetryHistory = {
  labels: [],
  rsrp: [],
  sinr: [],
  soc: [],
  pa5: [],
  pa4: [],
  w5: [],
  w2Util: [],
  w5Util: [],
  mbps: [],
};

const AppContext = createContext<AppContextValue | null>(null);

export const AppProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { t } = useTranslation();

  const [activeTab, setActiveTabState] = useState<NavTab>('live');
  const [engMode, setEngModeState] = useState(false);
  const [themePref, setThemePref] = useState<ThemePref>(() => {
    const saved = localStorage.getItem('nx_theme_pref');
    if (saved === 'light' || saved === 'dark' || saved === 'system') return saved;
    return 'system';
  });

  const [wsStatus, setWsStatus] = useState<WsStatus>('connecting');
  const [bootstrap, setBootstrap] = useState<BootstrapData | null>(null);
  const [telemetry, setTelemetry] = useState<TelemetryData | null>(null);
  const [history, setHistory] = useState<TelemetryHistory>(EMPTY_HIST);
  const [ubusEvents, setUbusEvents] = useState<UbusEvent[]>([]);
  const [presets, setPresets] = useState<PresetItem[]>([]);
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [recordingId, setRecordingId] = useState<number | null>(null);
  const [bootAll, setBootAll] = useState<BootAllStatus>({
    all_enabled: false,
    any_enabled: false,
    active_count: 0,
    total: 3,
    items: {},
  });
  const [bootReapply, setBootReapply] = useState<BootReapplyStatus | null>(null);
  const [wifi160Guard, setWifi160Guard] = useState<Wifi160Guard | null>(null);
  const [antennaCoords, setAntennaCoords] = useState<[number, number] | null>(null);
  const [satAudio, setSatAudio] = useState(true);
  const [anatelSearchOverride, setAnatelSearchOverride] = useState('');

  const [settingsOpen, setSettingsOpen] = useState(false);
  const [pinOpen, setPinOpen] = useState(false);
  const [confirmReq, setConfirmReq] = useState<ConfirmRequest | null>(null);
  const [snackbar, setSnackbar] = useState<{ open: boolean; message: string; severity: AlertColor }>({
    open: false,
    message: '',
    severity: 'info',
  });

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimerRef = useRef<number | null>(null);
  const mountedRef = useRef(true);
  const intentionalCloseRef = useRef(false);
  const backoffMsRef = useRef(1500);
  const wsStatusRef = useRef<WsStatus>('connecting');
  const bootstrapRef = useRef<BootstrapData | null>(null);
  const wasSatRef = useRef(false);
  const satAudioRef = useRef(satAudio);
  satAudioRef.current = satAudio;
  const engModeRef = useRef(engMode);
  engModeRef.current = engMode;
  const activeTabRef = useRef<NavTab>(activeTab);
  activeTabRef.current = activeTab;
  const tRef = useRef(t);
  tRef.current = t;

  const sendClientState = useCallback((tab?: NavTab, visible?: boolean) => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    try {
      ws.send(
        JSON.stringify({
          type: 'client_state',
          tab: tab ?? activeTabRef.current,
          visible: visible ?? document.visibilityState === 'visible',
        })
      );
    } catch {
      // ignore send errors while closing
    }
  }, []);

  const updateWsStatus = useCallback((next: WsStatus) => {
    wsStatusRef.current = next;
    setWsStatus(next);
  }, []);

  const notify = useCallback((message: string, severity: AlertColor = 'info') => {
    setSnackbar({ open: true, message, severity });
  }, []);

  const closeSnackbar = useCallback(() => {
    setSnackbar((prev) => ({ ...prev, open: false }));
  }, []);

  const confirmDanger = useCallback((message: string, onConfirm: () => Promise<void> | void) => {
    setConfirmReq({ message, onConfirm });
  }, []);

  const closeConfirm = useCallback(() => setConfirmReq(null), []);

  const setActiveTab = useCallback(
    (tab: NavTab, force = false) => {
      if (tab === 'eng' && !force && !engModeRef.current) {
        notify(tRef.current('toast.engHint'), 'warning');
        return;
      }
      activeTabRef.current = tab;
      setActiveTabState(tab);
      sendClientState(tab, document.visibilityState === 'visible');
    },
    [notify, sendClientState]
  );

  const setEngMode = useCallback(
    (v: boolean) => {
      engModeRef.current = v;
      setEngModeState(v);
      if (!v && activeTabRef.current === 'eng') {
        activeTabRef.current = 'live';
        setActiveTabState('live');
        sendClientState('live', document.visibilityState === 'visible');
      }
    },
    [sendClientState]
  );

  const cycleThemePref = useCallback(() => {
    setThemePref((prev) => {
      const next: ThemePref = prev === 'system' ? 'light' : prev === 'light' ? 'dark' : 'system';
      localStorage.setItem('nx_theme_pref', next);
      return next;
    });
  }, []);

  const ingestTelemetry = useCallback(
    (tel: TelemetryData) => {
      setTelemetry(tel);
      if (tel.wifi_160_guard) setWifi160Guard(tel.wifi_160_guard);
      if (tel.boot_reapply) setBootReapply(tel.boot_reapply);
      if (tel.boot_all) setBootAll(tel.boot_all);

      const sl = tel.starlink || {};
      if (sl.satellite_detected) {
        if (!wasSatRef.current) {
          wasSatRef.current = true;
          if (satAudioRef.current) playSatelliteChime();
          notify(tRef.current('toast.satDetected'), 'success');
        }
      } else {
        wasSatRef.current = false;
      }

      const srv = tel.serving;
      const th = tel.thermals || {};
      const sys = tel.system || {};
      const wl2 = tel.wifi_live?.ra0 || {};
      const wl5 = tel.wifi_live?.rai0 || {};
      const lbl = new Date((tel.ts || Date.now() / 1000) * 1000).toLocaleTimeString(undefined, { hour12: false });

      setHistory((prev) => {
        const push = <T,>(arr: T[], val: T) => {
          const next = [...arr, val];
          return next.length > HIST_MAX ? next.slice(-HIST_MAX) : next;
        };
        const rsrpVal = srv?.rsrp != null && srv.rsrp < 0 ? srv.rsrp : null;
        return {
          labels: push(prev.labels, lbl),
          rsrp: push(prev.rsrp, rsrpVal),
          sinr: push(prev.sinr, srv?.sinr ?? null),
          soc: push(prev.soc, th.soc_max ?? null),
          pa5: push(prev.pa5, th.nrpa_ntc ?? null),
          pa4: push(prev.pa4, th.ltepa_ntc ?? null),
          w5: push(prev.w5, th.wifi_5g ?? null),
          w2Util: push(prev.w2Util, wl2.util_pct ?? null),
          w5Util: push(prev.w5Util, wl5.util_pct ?? null),
          mbps: push(prev.mbps, Number(((sys.dl_mbps || 0) + (sys.ul_mbps || 0)).toFixed(2))),
        };
      });
    },
    [notify]
  );

  const connectWs = useCallback(() => {
    if (!mountedRef.current) return;
    if (reconnectTimerRef.current) {
      window.clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
    if (wsRef.current && wsRef.current.readyState <= WebSocket.OPEN) {
      intentionalCloseRef.current = true;
      wsRef.current.close();
    }
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const pin = getUiPin();
    const url = `${proto}//${window.location.host}/ws/telemetry${pin ? `?pin=${encodeURIComponent(pin)}` : ''}`;
    updateWsStatus('connecting');
    const ws = new WebSocket(url);
    wsRef.current = ws;
    intentionalCloseRef.current = false;

    ws.onopen = () => {
      backoffMsRef.current = 1500;
      updateWsStatus('live');
      sendClientState(activeTabRef.current, document.visibilityState === 'visible');
    };
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === 'telemetry' && msg.data) {
          const wasDown = wsStatusRef.current !== 'live';
          updateWsStatus('live');
          ingestTelemetry(msg.data);
          if (wasDown && !bootstrapRef.current) {
            void reloadBootstrapRef.current(false);
          }
        } else if (msg.type === 'ubus' && msg.event) {
          setUbusEvents((prev) => [...prev.slice(-149), msg.event]);
        } else if (msg.type === 'error') {
          updateWsStatus('error');
        }
      } catch {
        // ignore malformed packet
      }
    };
    ws.onclose = (ev) => {
      if (!mountedRef.current || intentionalCloseRef.current || wsRef.current !== ws) {
        return;
      }
      if (ev.code === 4401) {
        updateWsStatus('error');
        setPinOpen(true);
        notify(tRef.current('toast.pinRequired'), 'warning');
        return;
      }
      updateWsStatus('reconnecting');
      const delay = backoffMsRef.current;
      backoffMsRef.current = Math.min(15000, Math.round(delay * 1.8));
      reconnectTimerRef.current = window.setTimeout(connectWs, delay);
    };
  }, [ingestTelemetry, notify, sendClientState, updateWsStatus]);

  const reloadBootstrapRef = useRef<(reconnectSocket?: boolean) => Promise<void>>(async () => {});

  const reloadBootstrap = useCallback(
    async (reconnectSocket = true) => {
      try {
        const data = await apiFetch<BootstrapData>('/api/bootstrap');
        if (!mountedRef.current) return;
        bootstrapRef.current = data;
        setBootstrap(data);
        setPresets(data.presets || []);
        setSessions(data.sessions || []);
        setRecordingId(data.recording_session_id ?? null);
        if (data.boot_all) setBootAll(data.boot_all);
        if (data.boot_reapply) setBootReapply(data.boot_reapply);
        if (data.wifi_160_guard) setWifi160Guard(data.wifi_160_guard);
        const lat = data.settings?.antenna_lat;
        const lon = data.settings?.antenna_lon;
        if (lat && lon && !Number.isNaN(Number(lat)) && !Number.isNaN(Number(lon))) {
          setAntennaCoords([parseFloat(lat), parseFloat(lon)]);
        } else {
          setAntennaCoords(null);
        }
        if (data.telemetry?.ts) {
          ingestTelemetry(data.telemetry);
        }
        if (reconnectSocket) {
          connectWs();
        }
      } catch (e) {
        if (!(e instanceof PinRequiredError)) {
          notify(`Bootstrap: ${(e as Error).message}`, 'error');
        }
      }
    },
    [connectWs, ingestTelemetry, notify]
  );
  reloadBootstrapRef.current = reloadBootstrap;

  useEffect(() => {
    mountedRef.current = true;
    registerPinRequiredHandler(() => setPinOpen(true));
    reloadBootstrap(true);

    const handleNetworkRecover = () => {
      if (!mountedRef.current) return;
      const ws = wsRef.current;
      if (!ws || ws.readyState === WebSocket.CLOSED || ws.readyState === WebSocket.CLOSING) {
        backoffMsRef.current = 1500;
        connectWs();
      } else if (wsStatusRef.current !== 'live') {
        void apiFetch<TelemetryData>('/api/telemetry?fresh=true')
          .then((tel) => {
            if (!mountedRef.current) return;
            updateWsStatus('live');
            ingestTelemetry(tel);
          })
          .catch(() => {
            // mantém ciclo normal do backend até o roteador responder
          });
      }
    };
    const handleVisibility = () => {
      const vis = document.visibilityState === 'visible';
      sendClientState(activeTabRef.current, vis);
      if (vis) {
        handleNetworkRecover();
      }
    };
    window.addEventListener('online', handleNetworkRecover);
    document.addEventListener('visibilitychange', handleVisibility);

    return () => {
      mountedRef.current = false;
      intentionalCloseRef.current = true;
      window.removeEventListener('online', handleNetworkRecover);
      document.removeEventListener('visibilitychange', handleVisibility);
      if (reconnectTimerRef.current) {
        window.clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
      wsRef.current?.close();
    };
  }, [connectWs, ingestTelemetry, reloadBootstrap, sendClientState, updateWsStatus]);

  const submitPin = useCallback(
    (pin: string) => {
      setUiPin(pin);
      setPinOpen(false);
      reloadBootstrap();
    },
    [reloadBootstrap]
  );

  const refreshNow = useCallback(async () => {
    const ws = wsRef.current;
    if (!ws || ws.readyState === WebSocket.CLOSED || ws.readyState === WebSocket.CLOSING) {
      backoffMsRef.current = 1500;
      connectWs();
    }
    try {
      const tel = await apiFetch<TelemetryData>('/api/telemetry?fresh=true');
      updateWsStatus('live');
      ingestTelemetry(tel);
    } catch (e) {
      updateWsStatus('error');
      notify((e as Error).message, 'error');
    }
  }, [connectWs, ingestTelemetry, notify, updateWsStatus]);

  const toggleAllBootReapply = useCallback(async () => {
    try {
      const target = !bootAll.all_enabled;
      const r = await apiFetch('/api/suites/boot-all', {
        method: 'POST',
        body: JSON.stringify({ enabled: target }),
      });
      if (r.boot_reapply) setBootReapply(r.boot_reapply);
      if (r.wifi_160_guard) setWifi160Guard(r.wifi_160_guard);
      if (r.boot_all) setBootAll(r.boot_all);
      notify(`Boot reapply: ${target ? 'ON (3/3)' : 'OFF (0/3)'}`, 'success');
    } catch (e) {
      notify((e as Error).message, 'error');
    }
  }, [bootAll.all_enabled, notify]);

  const confirmRevertAllMods = useCallback(() => {
    confirmDanger(t('dialogs.revertAllConfirm'), async () => {
      notify('Reverting mods...', 'info');
      const r = await apiFetch('/api/suites/revert-all', { method: 'POST' });
      if (r.boot_reapply) setBootReapply(r.boot_reapply);
      if (r.wifi_160_guard) setWifi160Guard(r.wifi_160_guard);
      if (r.boot_all) setBootAll(r.boot_all);
      const fails = Object.entries(r.steps || {})
        .filter(([, v]: [string, any]) => !v.ok)
        .map(([k]) => k);
      if (fails.length) {
        notify(`Partial revert (failed: ${fails.join(', ')})`, 'warning');
      } else {
        notify('All mods reverted', 'success');
      }
      await refreshNow();
    });
  }, [confirmDanger, notify, refreshNow, t]);

  const activateStarlinkQuick = useCallback(async () => {
    try {
      const cfg = telemetry?.starlink?.config || bootstrap?.starlink?.config;
      const body = {
        earfcn: cfg?.earfcn ?? 3425,
        plmn: cfg?.plmn ?? '72435',
        apn: cfg?.apn ?? 'zap.vivo.com.br',
        ipv4_only: cfg?.ipv4_only ?? true,
        force_plmn: cfg?.force_plmn ?? false,
        fast_pdn: cfg?.fast_pdn ?? true,
        pause_mobiledog: cfg?.pause_mobiledog ?? true,
        keepalive: cfg?.keepalive ?? true,
      };
      await apiFetch('/api/starlink/activate', { method: 'POST', body: JSON.stringify(body) });
      notify(`Starlink armed (EARFCN ${body.earfcn})`, 'success');
      await refreshNow();
    } catch (e) {
      notify((e as Error).message, 'error');
    }
  }, [bootstrap?.starlink?.config, notify, refreshNow, telemetry?.starlink?.config]);

  const restoreNormalQuick = useCallback(
    async (rat = '5g') => {
      try {
        await apiFetch(`/api/starlink/restore?target_rat=${encodeURIComponent(rat)}`, { method: 'POST' });
        notify(`Restored (${rat})`, 'success');
        await refreshNow();
      } catch (e) {
        notify((e as Error).message, 'error');
      }
    },
    [notify, refreshNow]
  );

  const clearUbusEvents = useCallback(() => setUbusEvents([]), []);

  return (
    <AppContext.Provider
      value={{
        activeTab,
        setActiveTab,
        engMode,
        setEngMode,
        themePref,
        cycleThemePref,
        wsStatus,
        bootstrap,
        telemetry,
        history,
        ubusEvents,
        clearUbusEvents,
        presets,
        setPresets,
        sessions,
        setSessions,
        recordingId,
        setRecordingId,
        bootAll,
        setBootAll,
        bootReapply,
        setBootReapply,
        wifi160Guard,
        setWifi160Guard,
        antennaCoords,
        setAntennaCoords,
        satAudio,
        setSatAudio,
        anatelSearchOverride,
        setAnatelSearchOverride,
        settingsOpen,
        setSettingsOpen,
        pinOpen,
        submitPin,
        confirmReq,
        confirmDanger,
        closeConfirm,
        snackbar,
        notify,
        closeSnackbar,
        refreshNow,
        reloadBootstrap,
        toggleAllBootReapply,
        confirmRevertAllMods,
        activateStarlinkQuick,
        restoreNormalQuick,
      }}
    >
      {children}
    </AppContext.Provider>
  );
};

export function useApp() {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useApp must be used inside AppProvider');
  return ctx;
}
