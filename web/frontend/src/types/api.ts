export type NavTab =
  | 'live'
  | 'speedtest'
  | 'starlink'
  | 'wifi'
  | 'anatel'
  | 'radio'
  | 'mimo'
  | 'hardware'
  | 'comms'
  | 'esim'
  | 'eng';

export interface CellInfo {
  is_serving?: boolean;
  is_scc?: boolean;
  ca_role?: string;
  ca_state?: number | null;
  rat?: number;
  rat_name?: string;
  cell_id?: string;
  enb_id?: number | null;
  sector_id?: number | null;
  tac?: string;
  mcc?: string;
  mnc?: string;
  plmn?: string;
  operator?: string;
  pci?: number | null;
  arfcn?: number | null;
  band?: string;
  freq_mhz?: number | null;
  dl_bw_mhz?: number | null;
  ul_bw_mhz?: number | null;
  scs_khz?: number | null;
  rsrp?: number | null;
  rsrq?: number | null;
  sinr?: number | null;
  cqi?: number | null;
  ri?: number | null;
  tx_pwr?: number | null;
  ca_combo?: string;
  ca_count?: number;
  total_dl_bw_mhz?: number | null;
  total_ul_bw_mhz?: number | null;
}

export interface CaCarrier {
  label: string;
  role: string;
  tech: 'LTE' | 'NR' | string;
  rat: number;
  rat_name: string;
  is_pcc: boolean;
  is_scc: boolean;
  dl_state?: number | null;
  ul_state?: number | null;
  band_num?: number;
  band: string;
  pci?: number | null;
  arfcn?: number | null;
  freq_mhz?: number | null;
  dl_bw_khz?: number | null;
  ul_bw_khz?: number | null;
  dl_bw_mhz?: number | null;
  ul_bw_mhz?: number | null;
  scs_khz?: number | null;
  rsrp?: number | null;
  rsrq?: number | null;
  sinr?: number | null;
  rssi?: number | null;
  cqi?: number | null;
  ri?: number | null;
  tx_pwr?: number | null;
}

export interface CaInfo {
  active?: boolean;
  is_ca?: boolean;
  carrier_count?: number;
  lte_count?: number;
  nr_count?: number;
  is_endc?: boolean;
  combo?: string;
  lte_combo?: string;
  nr_combo?: string;
  total_dl_bw_mhz?: number | null;
  total_ul_bw_mhz?: number | null;
  summary?: string;
  cqi?: number | null;
  ri?: number | null;
  tx_pwr?: number | null;
  scs_khz?: number | null;
  carriers?: CaCarrier[];
  source?: string;
}

export interface FanConfig {
  mode: 'manual' | 'curve' | 'factory';
  manual_gear: number;
  temp_low: number;
  temp_mid: number;
  temp_turbo: number;
  hysteresis: number;
  boot_reapply?: boolean;
}

export interface FanStatus {
  mode: 'manual' | 'curve' | 'factory';
  gear: number;
  gear_name: string;
  pct: number;
  rpm?: number | null;
  peak_temp?: number | null;
  peak_sensor?: string;
  boot_reapply?: boolean;
  config?: FanConfig;
}

export interface Wifi160Base2Status {
  active?: boolean;
  applying?: boolean;
  state?: string;
  detail?: string;
  tmpfs_mounted?: boolean;
  t4_primed?: boolean;
  e2p_52?: string;
  e2p_190?: string;
  e2p_197?: string;
  disable_calfree?: boolean;
}

export interface Wifi160Guard {
  enabled: boolean;
  channel: number;
  driver_5g?: {
    is_160mhz?: boolean;
    channel?: number;
    cen_ch?: number;
  };
  base2?: Wifi160Base2Status;
  reapplied_count?: number;
  last_reapplied_at?: number | null;
  last_reapply_reason?: string;
  cooldown_remaining?: number;
}

export interface BootReapplyStatus {
  enabled: boolean;
  saved?: {
    cpu_governor?: string;
    hwnat_enabled?: string;
    eth_led?: string;
    privacy_locked?: boolean;
  };
  reapply_count?: number;
  last_reapply_at?: number | null;
  last_reapplied_at?: number | null;
  last_actions?: string[];
}

export interface BootAllStatus {
  all_enabled: boolean;
  any_enabled: boolean;
  active_count: number;
  total: number;
  items: {
    system?: boolean;
    wifi_160?: boolean;
    fan?: boolean;
  };
}

export interface StarlinkStatus {
  active?: boolean;
  satellite_detected?: boolean;
  satellite_has_ip?: boolean;
  started_at?: number | null;
  config?: {
    earfcn: number;
    plmn: string;
    apn: string;
    ipv4_only: boolean;
    force_plmn: boolean;
    fast_pdn: boolean;
    pause_mobiledog: boolean;
    keepalive: boolean;
  };
  current_pass_id?: number | null;
  current_pcis?: number[];
  best_rsrp?: number | null;
  best_sinr?: number | null;
  actions_log?: { ts: number; msg: string }[];
}

export interface ThrottlingDevice {
  id: string;
  type: string;
  label: string;
  cur_state: number | null;
  max_state: number | null;
  active: boolean;
  trip?: string;
}

export interface ThrottlingStatus {
  state?: 'normal' | 'warning' | 'throttling' | 'unknown';
  active_count?: number;
  total_devices?: number;
  active_labels?: string[];
  trm_warnings?: string[];
  cpu_scaling_max_mhz?: number | null;
  cpu_hw_max_mhz?: number | null;
  cpu_capped?: boolean;
  devices?: ThrottlingDevice[];
}

export interface EstimatedTower {
  station_id: string | number;
  entity: string;
  city: string;
  uf: string;
  distance_km: number;
  bearing_from_user: number;
  has_massive_mimo?: boolean;
  bands_text?: string;
  score?: number;
}

export interface TelemetryData {
  ts: number;
  connected_ssh?: boolean;
  at_stale?: boolean;
  ubus_running?: boolean;
  mobiledog_running?: boolean;
  mobiledog_state?: 'running' | 'paused' | 'stopped' | string;
  wan_iface?: string;
  ipv4?: string;
  reg_4g?: number | null;
  reg_5g?: number | null;
  rat_active?: number;
  rat_active_name?: string;
  rat_pref?: number;
  rat_pref_name?: string;
  e5g_opt?: number;
  e5g_opt_name?: string;
  cereg_raw?: string;
  c5greg_raw?: string;
  lock?: {
    enabled?: boolean;
    earfcn?: number;
    pci?: number | null;
    raw?: string;
  };
  bands?: {
    umts?: string[];
    lte?: string[];
    nr?: string[];
    lte_hex?: string;
    nr_hex?: string;
  };
  ca?: CaInfo;
  serving?: CellInfo | null;
  cells?: CellInfo[];
  extra_rf?: Record<string, string>;
  thermals?: Record<string, number | null>;
  throttling?: ThrottlingStatus;
  system?: {
    uptime_sec?: number | null;
    cpu_pct?: number | null;
    cpu_mhz?: number | null;
    cpu_gov?: string;
    conntrack_count?: number | null;
    mem_pct?: number | null;
    mem_used_mb?: number | null;
    mem_total_mb?: number | null;
    dl_mbps?: number;
    ul_mbps?: number;
    rx_bytes?: number;
    tx_bytes?: number;
    ports?: Record<string, { up?: boolean }>;
  };
  wifi_live?: {
    ra0?: { temp_c?: number | null; util_pct?: number | null; tx_per?: number | null; rx_per?: number | null };
    rai0?: { temp_c?: number | null; util_pct?: number | null; tx_per?: number | null; rx_per?: number | null };
  };
  wifi_radios?: Array<Record<string, string>>;
  web?: {
    device?: {
      X_TP_DeviceModel?: string;
      softwareVersion?: string;
      upTime?: string | number;
    };
    traffic?: {
      dailyFlow?: string | number;
      totalStatistics?: string | number;
    };
    serving_cells?: Array<{
      downBandWidth?: string;
      upBandWidth?: string;
      CQI?: string;
      RI?: string;
      downlinkModType?: string;
      uplinkModType?: string;
    }>;
    wifi_radios?: Array<Record<string, string>>;
  };
  fan?: FanStatus;
  wifi_160_guard?: Wifi160Guard;
  boot_reapply?: BootReapplyStatus;
  boot_all?: BootAllStatus;
  starlink?: StarlinkStatus;
  estimated_towers?: EstimatedTower[];
}

export interface PresetItem {
  id: number;
  name: string;
  description?: string;
  config: Record<string, unknown>;
}

export interface SessionItem {
  id: number;
  name: string;
  started_at: number;
  ended_at?: number | null;
  sample_count: number;
}

export interface UbusEvent {
  ts: number;
  topic: string;
  raw: string;
}

export interface BootstrapData {
  settings: Record<string, string>;
  supported_bands: { umts: number[]; lte: number[]; nr: number[] };
  ufs: string[];
  presets: PresetItem[];
  starlink?: StarlinkStatus;
  fan?: FanStatus;
  wifi_160_guard?: Wifi160Guard;
  boot_reapply?: BootReapplyStatus;
  boot_all?: BootAllStatus;
  starlink_passes?: StarlinkPass[];
  anatel: { total_sites: number; ufs: Array<{ uf: string; count: number } | string> };
  anatel_sync: { running: boolean; phase: string; progress: number; error?: string };
  sessions: SessionItem[];
  recording_session_id: number | null;
  telemetry?: TelemetryData;
}

export interface StarlinkPass {
  id: number;
  started_at: number;
  ended_at?: number | null;
  earfcn: number;
  plmn?: string;
  pcis?: number[];
  best_rsrp?: number | null;
  best_sinr?: number | null;
  got_ip?: boolean | number;
  ipv4?: string;
  attach_ms?: number | null;
}

export interface CatalogItem {
  cmd: string;
  hint?: string;
  cat?: string;
  desc?: string;
  val?: string;
  values?: CatalogItem[];
}

export interface EsimProfile {
  iccid: string;
  iccid_raw: string;
  state: string;
  active: boolean;
  class: string;
  provider: string;
  name: string;
  nickname: string;
}

export interface LpacStatus {
  version: string;
  supported: boolean;
  installed: boolean;
}

export interface EsimNotification {
  seq: number;
  operation: string;
  iccid: string;
  provider: string;
  address: string;
}

export interface EsimJob {
  kind: 'download' | 'notify';
  state: 'running' | 'preview' | 'done' | 'error';
  phase: string;
  pct: number;
  log: string[];
  error: string;
  preview: { iccid: string; provider: string; name: string; server: string; free_nvm: number | null } | null;
  result: {
    iccid?: string;
    provider?: string;
    unconfirmed?: boolean;
    notifications: { seq: number; operation: string; ok: boolean; error: string }[];
  } | null;
}

export interface EsimLpacReading {
  eid_match: boolean;
  profiles_match: boolean;
  notifications: EsimNotification[];
}

export interface EsimMemory {
  free_nvm: number;
  free_ram: number;
}

export interface EsimInfo {
  memory: EsimMemory | null;
  eid: string;
  aid: string;
  profiles: EsimProfile[];
  count: number;
}

export interface OoklaServerItem {
  id: number;
  name: string;
  location: string;
  country: string;
  cc?: string;
  host?: string;
  source?: 'nearby' | 'catalog';
}

export interface SpeedtestCurvePoint {
  mbps: number;
  instant_mbps?: number;
  elapsed_ms: number;
  progress?: number;
  latency_iqm?: number | null;
}

export interface SpeedtestRunRecord {
  id: number;
  ts: number;
  kind: 'wan' | 'lan';
  dl_mbps: number | null;
  ul_mbps: number | null;
  ping_ms: number | null;
  jitter_ms: number | null;
  packet_loss: number | null;
  dl_latency_ms: number | null;
  ul_latency_ms: number | null;
  iface: string;
  server_id: number | null;
  server_name: string;
  server_location: string;
  isp: string;
  result_url: string;
  note: string;
  rf_summary: string;
  result: Record<string, any>;
}

export interface SpeedtestActiveState {
  run_id: string;
  kind: 'wan' | 'lan';
  status: 'running' | 'done' | 'error' | 'cancelled';
  phase: string;
  started_at: number;
  note: string;
  meta: Record<string, any>;
  ping?: { latency_ms?: number; jitter_ms?: number; progress?: number } | null;
  dl_curve: SpeedtestCurvePoint[];
  ul_curve: SpeedtestCurvePoint[];
  saved_run?: SpeedtestRunRecord | null;
  error?: string;
}

export interface SpeedtestStatusData {
  version: string;
  installed: boolean;
  binary_ok: boolean;
  ca_ok: boolean;
  remote_path: string;
  ca_path: string;
  eula_accepted: boolean;
  local_cached: boolean;
  data_free_mb: number | null;
  wan_iface: string;
  router_reachable: boolean;
  csv_catalog_count: number;
  running: boolean;
  active: SpeedtestActiveState | null;
}
