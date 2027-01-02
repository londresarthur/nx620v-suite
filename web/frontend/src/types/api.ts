export type NavTab =
  | 'live'
  | 'speedtest'
  | 'starlink'
  | 'wifi'
  | 'anatel'
  | 'radio'
  | 'mimo'
  | 'hardware'
  | 'wireguard'
  | 'ddns'
  | 'telegram'
  | 'vowifi'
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
  tac_dec?: number | null;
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
  ul_ri?: number | null;
  dl_mod?: number | null;
  dl_mod_name?: string | null;
  ul_mod?: number | null;
  ul_mod_name?: string | null;
  dl_mcs?: number | null;
  ul_mcs?: number | null;
  dl_prb?: number | null;
  tx_pwr?: number | null;
  pusch_tx_pwr?: number | null;
  pucch_tx_pwr?: number | null;
  path_loss_db?: number | null;
  timing_advance?: number | null;
  ta_distance_m?: number | null;
  ta_source?: string | null;
  ta_tech?: string | null;
  ta_scs_khz?: number | null;
  ta_updated_at?: number | null;
  ca_combo?: string;
  ca_count?: number;
  total_dl_bw_mhz?: number | null;
  active_dl_bw_mhz?: number | null;
  active_carrier_count?: number;
  total_ul_bw_mhz?: number | null;
  is_ulca?: boolean;
  ul_carrier_count?: number;
  ul_combo?: string;
  active_ul_bw_mhz?: number | null;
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
  ul_active?: boolean;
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
  ul_ri?: number | null;
  dl_mod?: number | null;
  dl_mod_name?: string | null;
  ul_mod?: number | null;
  ul_mod_name?: string | null;
  dl_mcs?: number | null;
  ul_mcs?: number | null;
  dl_prb?: number | null;
  tx_pwr?: number | null;
  pusch_tx_pwr?: number | null;
  pucch_tx_pwr?: number | null;
  path_loss_db?: number | null;
  timing_advance?: number | null;
  ta_distance_m?: number | null;
  ta_source?: string | null;
  ta_tech?: string | null;
  ta_scs_khz?: number | null;
  ta_updated_at?: number | null;
}

export interface PhysicalEthPort {
  id: string;
  label: string;
  dev: string;
  utp?: number | null;
  max_speed?: string;
  up: boolean;
  speed?: string | null;
  speed_short?: string | null;
  speed_mbps?: number | null;
  duplex?: string | null;
}

export interface CaInfo {
  active?: boolean;
  is_ca?: boolean;
  carrier_count?: number;
  lte_count?: number;
  nr_count?: number;
  umts_count?: number;
  is_endc?: boolean;
  combo?: string;
  lte_combo?: string;
  nr_combo?: string;
  umts_combo?: string;
  total_dl_bw_mhz?: number | null;
  active_dl_bw_mhz?: number | null;
  active_carrier_count?: number;
  total_ul_bw_mhz?: number | null;
  is_ulca?: boolean;
  ul_carrier_count?: number;
  ul_combo?: string;
  active_ul_bw_mhz?: number | null;
  summary?: string;
  rf_band?: string | null;
  rf_tech?: string | null;
  rf_role?: string | null;
  rf_pci?: number | null;
  rf_arfcn?: number | null;
  rf_freq_mhz?: number | null;
  rf_rsrp?: number | null;
  rf_rsrq?: number | null;
  rf_sinr?: number | null;
  anchor_band?: string | null;
  anchor_bw_mhz?: number | null;
  anchor_pci?: number | null;
  anchor_arfcn?: number | null;
  anchor_rsrp?: number | null;
  anchor_rsrq?: number | null;
  anchor_sinr?: number | null;
  cqi?: number | null;
  ri?: number | null;
  ul_ri?: number | null;
  dl_mod?: number | null;
  dl_mod_name?: string | null;
  ul_mod?: number | null;
  ul_mod_name?: string | null;
  dl_mcs?: number | null;
  ul_mcs?: number | null;
  dl_prb?: number | null;
  tx_pwr?: number | null;
  pusch_tx_pwr?: number | null;
  pucch_tx_pwr?: number | null;
  path_loss_db?: number | null;
  timing_advance?: number | null;
  ta_distance_m?: number | null;
  ta_source?: string | null;
  ta_tech?: string | null;
  ta_scs_khz?: number | null;
  ta_updated_at?: number | null;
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
  boost_active?: boolean;
  emergency_override?: boolean;
  boot_reapply?: boolean;
  config?: FanConfig;
}

export interface Wifi160Base2Status {
  active?: boolean;
  applying?: boolean;
  state?: string;
  detail?: string;
  calibration_mode?: string;
  e0_fallback_reason?: string;
  tmpfs_mounted?: boolean;
  e0_primed?: boolean;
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
  current_enb_id?: number | null;
  current_enb_ids?: number[];
  current_pcis?: number[];
  best_rsrp?: number | null;
  best_sinr?: number | null;
  has_saved_state?: boolean;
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
  active?: boolean;
  active_count?: number;
  total_devices?: number;
  active_labels?: string[];
  trm_warnings?: string[];
  cpu_scaling_max_mhz?: number | null;
  cpu_hw_max_mhz?: number | null;
  cpu_capped?: boolean;
  trips?: Record<string, Array<{ type: string; temp_c: number }>>;
  devices?: ThrottlingDevice[];
}

export interface PowerRailInfo {
  id: string;
  channel?: string;
  name: string;
  label: string;
  group: 'input' | 'crystal' | 'pmic_adc' | 'auxadc' | string;
  kind?: 'voltage_adc' | 'adc_sensor' | string;
  unit?: 'V' | 'mV' | string;
  mv: number;
  v: number;
  raw?: number;
  state: string;
  source?: string;
}

export interface PowerTelemetry {
  available?: boolean;
  source?: string;
  measured_only?: boolean;
  vsys_mv?: number | null;
  vsys_v?: number | null;
  vsys_raw?: number | null;
  vsys_min_mv?: number | null;
  vsys_max_mv?: number | null;
  vsys_droop_mv?: number | null;
  vsys_samples?: number | null;
  channels?: PowerRailInfo[];
  rails?: PowerRailInfo[];
}

export interface ThermalZoneDetail {
  id: string;
  zone: string;
  label: string;
  group: 'soc' | 'modem' | 'pmic' | 'wifi' | string;
  temp_c: number;
  passive_trip_c?: number | null;
  critical_trip_c?: number | null;
  headroom_c?: number | null;
}

export interface CpuResidencyState {
  mhz: number;
  ticks: number;
  pct: number;
}

export interface CpuResidencyInfo {
  available?: boolean;
  cur_mhz?: number | null;
  total_ticks?: number;
  total_trans?: number | null;
  states?: CpuResidencyState[];
}

export interface PcieLinkInfo {
  slot: string;
  vendor: string;
  device: string;
  label: string;
  is_bridge?: boolean;
  cur_speed: string;
  cur_width: number;
  max_speed: string;
  max_width: number;
  degraded?: boolean;
}

export interface HwSensorsTelemetry {
  thermal_zones?: ThermalZoneDetail[];
  cpu_residency?: CpuResidencyInfo;
  pcie_links?: PcieLinkInfo[];
}

export interface HwHistorySample {
  ts: number;
  vsys_mv?: number | null;
  tsx_mv?: number | null;
  dcxo_mv?: number | null;
  soc_c?: number | null;
  md5g_c?: number | null;
  nrpa_c?: number | null;
  pmic_c?: number | null;
  wifi5_c?: number | null;
  cpu_mhz?: number | null;
  fan_rpm?: number | null;
}

export interface HwHistoryResponse {
  interval_s: number;
  capacity: number;
  count: number;
  vsys_stats?: {
    min_mv?: number | null;
    max_mv?: number | null;
    droop_mv?: number | null;
    samples?: number;
  };
  samples: HwHistorySample[];
}

export interface EstimatedTower {
  station_id: string | number;
  entity: string;
  city: string;
  uf: string;
  lat?: number;
  lon?: number;
  distance_km: number;
  bearing_from_user: number;
  best_sector_az?: number | null;
  az_diff_deg?: number | null;
  ta_err_m?: number | null;
  matched_band?: boolean;
  has_massive_mimo?: boolean;
  bands_text?: string;
  score?: number;
  probability_pct?: number;
  confidence?: 'high' | 'medium' | 'tie';
  reasons?: string[];
  is_sei?: boolean;
  sei_upgrade?: boolean;
  sei_upgraded_bands?: string[];
  indicative_name?: string;
  sei_protocol?: string;
  sei_date?: string;
}

export interface TelemetryData {
  ts: number;
  connected_ssh?: boolean;
  at_updated_at?: number | null;
  at_stale?: boolean;
  tech_badge?: string;
  ubus_running?: boolean;
  mobiledog_running?: boolean;
  mobiledog_state?: 'running' | 'paused' | 'stopped' | string;
  mobiledog_pid?: string;
  wan_iface?: string;
  ipv4?: string;
  ipv6?: string;
  reg_4g?: number | null;
  reg_5g?: number | null;
  rat_active?: number;
  rat_active_name?: string;
  rat_pref?: number;
  rat_pref_name?: string;
  e5g_opt?: number | null;
  e5g_opt_name?: string;
  e5g_sa_enabled?: boolean | null;
  switched_rat_to?: number | null;
  switched_rat_name?: string | null;
  master_led?: number | null;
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
  power?: PowerTelemetry;
  hw_sensors?: HwSensorsTelemetry;
  system?: {
    uptime_sec?: number | null;
    cpu_pct?: number | null;
    cpu_mhz?: number | null;
    cpu_gov?: string;
    conntrack_count?: number | null;
    conntrack_max?: number | null;
    mem_pct?: number | null;
    mem_used_mb?: number | null;
    mem_total_mb?: number | null;
    dl_mbps?: number;
    ul_mbps?: number;
    rx_bytes?: number;
    tx_bytes?: number;
    ports?: Record<string, { up?: boolean; state?: string }>;
    eth_ports?: PhysicalEthPort[];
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
  reboot_prompt?: RebootPromptState;
  starlink?: StarlinkStatus;
  estimated_towers?: EstimatedTower[];
}

export interface RfPerfBlockInfo {
  label: string;
  description: string;
  active: boolean;
  flags: Record<string, { current: number | null; target: number; default: number }>;
}

export interface RfPerfProfile {
  ok: boolean;
  state: 'max' | 'default' | 'partial';
  active_blocks: number;
  total_blocks: number;
  pusch_lbrm_disabled: number | null;
  blocks: Record<string, RfPerfBlockInfo>;
  renegotiated?: boolean;
  errors?: string[];
}

export type BootReapplyMode = 'auto' | 'prompt' | 'off';

export interface BootLastRun {
  ts: number;
  trigger: 'auto' | 'manual' | string;
  ok: boolean;
  applied: string[];
  errors: Record<string, string>;
}

export interface RebootPromptItem {
  key: string;
  label: string;
  detail: string;
}

export interface RebootPromptState {
  pending: boolean;
  reboot_detected: boolean;
  boot_epoch?: number | null;
  uptime_sec?: number | null;
  mode?: BootReapplyMode;
  applying?: boolean;
  items: RebootPromptItem[];
  last_run?: BootLastRun | null;
}

export interface AppUpdateInfo {
  current_version: string;
  latest_version: string;
  tag_name: string;
  has_update: boolean;
  release_url: string;
  release_notes: string;
  published_at: string;
  apk_asset?: { name: string; size?: number | null; download_url?: string | null } | null;
  checked_at: number;
  error?: string;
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

export interface TlsCertInfo {
  enabled: boolean;
  force_https: boolean;
  sha256_fingerprint: string;
  spki_sha256_b64: string;
  sans: string[];
  not_after: string;
}

export interface UpdaterStatus {
  current_version: string;
  latest_version: string;
  tag_name: string;
  update_available: boolean;
  auto_update: boolean;
  checking: boolean;
  applying: boolean;
  stage: string;
  release_url: string;
  release_notes: string;
  published_at: string;
  expected_sha256?: string;
  has_rollback: boolean;
  last_checked_at: number;
  error: string;
}

export interface AcsStatus {
  enrolled: boolean;
  device_uid?: string;
  name?: string;
  mgmt_ip?: string;
  gw?: string;
  has_revoke_token: boolean;
  auto_reapply_on_boot?: boolean;
}

export interface BootstrapData {
  version?: string;
  pin_required?: boolean;
  pin_setup_pending?: boolean;
  tls?: TlsCertInfo;
  updater?: UpdaterStatus;
  acs?: AcsStatus;
  settings: Record<string, string>;
  supported_bands: { umts: number[]; lte: number[]; nr: number[] };
  ufs: string[];
  presets: PresetItem[];
  starlink?: StarlinkStatus;
  fan?: FanStatus;
  wifi_160_guard?: Wifi160Guard;
  boot_reapply?: BootReapplyStatus;
  boot_all?: BootAllStatus;
  reboot_prompt?: RebootPromptState;
  starlink_passes?: StarlinkPass[];
  anatel: { total_sites: number; sei_sites?: number; ufs: Array<{ uf: string; count: number } | string> };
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
  enb_ids?: number[];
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

export interface DetectedLanInfo {
  iface: string;
  kind: 'wifi_5g' | 'wifi_2g' | 'ethernet' | string;
  label: string;
  client_ip?: string;
  client_mac?: string;
  detected?: boolean;
}

export interface RfTimelineSample {
  t_s: number;
  phase?: string;
  ri?: number | null;
  ul_ri?: number | null;
  dl_mod?: number | null;
  dl_mod_name?: string | null;
  ul_mod?: number | null;
  ul_mod_name?: string | null;
  dl_mcs?: number | null;
  ul_mcs?: number | null;
  dl_prb?: number | null;
  cqi?: number | null;
  rsrp?: number | null;
  rsrq?: number | null;
  sinr?: number | null;
  tx_pwr?: number | null;
  soc_temp?: number | null;
  pa_temp?: number | null;
  wifi_temp?: number | null;
  peak_temp?: number | null;
}

export interface RankDistribution {
  '1': number;
  '2': number;
  '3': number;
  '4': number;
  counts?: Record<string, number>;
  samples: number;
  avg_rank?: number | null;
  max_rank?: number | null;
}

export interface ModDistribution {
  BPSK: number;
  QPSK: number;
  '16QAM': number;
  '64QAM': number;
  '256QAM': number;
  samples: number;
}

export interface ThermalProfile {
  start_soc?: number | null;
  peak_soc?: number | null;
  end_soc?: number | null;
  start_pa?: number | null;
  peak_pa?: number | null;
  end_pa?: number | null;
  peak_wifi?: number | null;
  peak_overall?: number | null;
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
  rf_timeline?: RfTimelineSample[];
  rank_distribution?: RankDistribution | null;
  dl_mod_distribution?: ModDistribution | null;
  ul_mod_distribution?: ModDistribution | null;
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
  lan_mode?: string;
  last_server?: OoklaServerItem | null;
  detected_lan?: DetectedLanInfo | null;
  running: boolean;
  active: SpeedtestActiveState | null;
}

export interface NetloadServerItem {
  code: string;
  city: string;
  country: string;
  iso: string;
  ip: string;
  region: string;
  label: string;
  url: string;
}

export interface NetloadRegionGroup {
  slug: string;
  name: string;
  servers: NetloadServerItem[];
}

export interface NetloadState {
  running: boolean;
  paused: boolean;
  status: 'idle' | 'running' | 'paused' | 'finished' | 'stopped' | 'error' | string;
  run_id: string;
  pid: number;
  server_code: string;
  server_label: string;
  server_ip: string;
  url: string;
  iface: string;
  threads: number;
  active_threads: number;
  rate_limit_mbps: number;
  duration_sec: number;
  elapsed_sec: number;
  remaining_sec: number;
  target_bytes: number;
  total_bytes: number;
  current_mbps: number;
  avg_mbps: number;
  peak_mbps: number;
  ping_ms: number | null;
  jitter_ms: number | null;
  ping_sent: number;
  ping_ok: number;
  packet_loss_pct: number;
  errors: number;
  reconnects: number;
  started_at: number;
  updated_at: number;
  error_msg: string;
  history: number[];
  already_running?: boolean;
}

export type SleepLevelId = 'eco' | 's3_fast' | 's3_max';

export interface SleepRecord {
  level: SleepLevelId | string;
  level_label: string;
  started_at: number;
  woke_at: number;
  duration_sec: number;
  wake_reason: string;
  wake_detail?: string;
  spurious_wakes?: number;
  wifi_sec: number;
  pdn_sec: number;
  pdn_ok: boolean;
  error?: string;
}

export interface SleepStatus {
  s3_supported: boolean;
  rtc_supported: boolean;
  wps_wake_ready: boolean;
  wps_error?: string;
  sleeping: boolean;
  transitioning: boolean;
  level?: SleepLevelId | string;
  level_label?: string;
  started_at?: number;
  timer_sec?: number;
  remaining_sec?: number;
  max_timer_days?: number;
  last_sleep?: SleepRecord | null;
}

export interface SleepDiagStep {
  level: SleepLevelId | string;
  label: string;
  status: 'pending' | 'running' | 'ok' | 'warn' | 'fail' | 'skipped' | string;
  duration_sec: number;
  wake_reason?: string;
  wake_detail?: string;
  spurious_wakes?: number;
  wifi_sec: number;
  pdn_sec: number;
  pdn_ok: boolean;
  ipv6_ok?: boolean;
  ipv4_ok?: boolean;
  native_ipv4_ok?: boolean;
  native_ipv4_sec?: number;
  spm_delta?: number;
  note?: string;
}

export interface SleepDiagStatus {
  running: boolean;
  phase: 'idle' | 'running' | 'done' | 'error' | string;
  current_step?: string;
  step_index?: number;
  total_steps?: number;
  include_s3_max?: boolean;
  started_at?: number;
  finished_at?: number;
  has_report: boolean;
  report_bytes?: number;
  rtc_supported: boolean;
  s3_supported: boolean;
  steps?: SleepDiagStep[];
  error?: string;
}

export interface QuickDiagCheck {
  id: string;
  name: string;
  status: 'ok' | 'warn' | 'fail' | string;
  ms: number | null;
  detail: string;
  detail_en?: string;
}

export interface QuickDiagResult {
  ok: boolean;
  tone: 'success' | 'warning' | 'error' | string;
  verdict: string;
  verdict_en?: string;
  total_ms: number;
  checked_at: number;
  checks: QuickDiagCheck[];
}
