import { XzReadableStream } from 'xz-decompress';
import type {
  AnatelBandInfo,
  AnatelCarrier,
  AnatelClusterRecord,
  AnatelRruInfo,
  AnatelSector,
  AnatelSiteRecord,
  AnatelTechInfo,
} from './anatelMapUtils';

const DB_NAME = 'nx620v-anatel-local';
const DB_VERSION = 1;
const STORE_META = 'meta';
const STORE_SITES = 'sites';
const STORE_PINCACHE = 'pincache';

const TECH_BY_ORD = ['NR', 'LTE', 'WCDMA', 'GSM', 'CDMA'] as const;
const TECH_BIT: Record<string, number> = { NR: 1, '5G': 1, LTE: 2, '4G': 2, WCDMA: 4, '3G': 4, GSM: 8, '2G': 8, CDMA: 16 };
const SEI_MAGIC = [0x53, 0x45, 0x49, 0x58, 0x31, 0x00]; // "SEIX1\0"
const ANATEL_MAGIC = [0x41, 0x4e, 0x41, 0x54, 0x45, 0x4c, 0x31, 0x00]; // "ANATEL1\0"
const FLAG_MASSIVE = 1 << 0;
const FLAG_SEI = 1 << 1;
const FLAG_SEI_UPGRADE = 1 << 2;

export interface AnatelSuggestion {
  key: string;
  kind: 'city' | 'station' | 'sei';
  label: string;
  subtitle: string;
  lat: number;
  lon: number;
  stationId?: number;
  isSeiUpgrade?: boolean;
}

export interface LocalAnatelMeta {
  generatedAt: number;
  syncedAt: number;
  totalSites: number;
  seiSites: number;
  equipmentCount: number;
  ufs: string[];
  ufFilter: string;
  sha256: string;
}

export interface LocalAnatelFilter {
  operator: string;
  tech: string;
  band: string;
  massiveMimo: boolean;
  showSei: boolean;
  seiOnly: boolean;
}

export interface SyncProgress {
  running: boolean;
  phase: string;
  progress: number; // 0..1
  error: string;
}

export type ViewportResult =
  | { mode: 'clusters'; total: number; clusters: AnatelClusterRecord[] }
  | { mode: 'pins'; total: number; pins: CompactPin[] };

export interface CompactPin {
  station_id: number;
  entity: string;
  lat: number;
  lon: number;
  is_sei: boolean;
  sei_upgrade: boolean;
  has_massive_mimo: boolean;
}

interface SerializedPinCache {
  count: number;
  stationIds: Float64Array;
  lats: Float32Array;
  lons: Float32Array;
  entityIds: Uint16Array;
  techMasks: Uint8Array;
  flags: Uint8Array;
  bandMasksLo: Uint32Array;
  bandMasksHi: Uint32Array;
  entityNames: string[];
  bandNames: string[];
  // Lightweight search tuples: [stationId, cityLower, indicativeLower, entity]
  // Stored compactly for instant client-side search without scanning IndexedDB.
  cities: string[];
  cityIds: Uint16Array;
  seiLabels: Array<[number, string, string]>; // [stationId, indicativeLower, protocolLower]
}

function foldAccentsLower(s: string): string {
  return s
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase();
}

function normalizeOperatorKey(name: string): string {
  const u = (name || '').toUpperCase();
  if (u.includes('TELEFONICA') || u.includes('VIVO')) return 'VIVO';
  if (u.includes('CLARO') || u.includes('NEXTEL')) return 'CLARO';
  if (/\bTIM\b/.test(u)) return 'TIM';
  if (u.includes('BRISANET')) return 'BRISANET';
  if (u.includes('ALGAR') || u.includes('CTBC')) return 'ALGAR';
  if (u.includes('UNIFIQUE')) return 'UNIFIQUE';
  if (u.includes('LIGGA') || u.includes('COPEL')) return 'LIGGA';
  if (u.includes('IEZ')) return 'IEZ';
  if (u.includes('SERCOMTEL')) return 'SERCOMTEL';
  if (u.includes('SURF')) return 'SURF';
  if (/\b(?:OI|TNL)\b/.test(u)) return 'OI';
  return u;
}

function haversineKm(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const r = 6371.0;
  const p1 = (lat1 * Math.PI) / 180;
  const p2 = (lat2 * Math.PI) / 180;
  const dp = ((lat2 - lat1) * Math.PI) / 180;
  const dl = ((lon2 - lon1) * Math.PI) / 180;
  const a = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
  return r * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(Math.max(0, 1 - a)));
}

function bearingDeg(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const p1 = (lat1 * Math.PI) / 180;
  const p2 = (lat2 * Math.PI) / 180;
  const dl = ((lon2 - lon1) * Math.PI) / 180;
  const y = Math.sin(dl) * Math.cos(p2);
  const x = Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl);
  return ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360;
}

/** Fast synchronous reader over a Uint8Array matching ANATEL1 + SEIX1 binary format. */
class BinReader {
  private view: DataView;
  private dec = new TextDecoder('utf-8');
  pos = 0;

  constructor(private buf: Uint8Array) {
    this.view = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  }

  get remaining(): number {
    return this.buf.byteLength - this.pos;
  }

  u8(): number {
    if (this.pos >= this.buf.byteLength) throw new Error('Unexpected EOF');
    return this.buf[this.pos++];
  }

  u16(): number {
    const v = this.view.getUint16(this.pos, true);
    this.pos += 2;
    return v;
  }

  i32(): number {
    const v = this.view.getInt32(this.pos, true);
    this.pos += 4;
    return v;
  }

  i64Number(): number {
    const lo = this.view.getUint32(this.pos, true);
    const hi = this.view.getInt32(this.pos + 4, true);
    this.pos += 8;
    return hi * 4294967296 + lo;
  }

  bytes(n: number): Uint8Array {
    const out = this.buf.subarray(this.pos, this.pos + n);
    this.pos += n;
    return out;
  }

  uvarint(): number {
    let res = 0;
    let mul = 1;
    while (true) {
      const b = this.u8();
      res += (b & 0x7f) * mul;
      if ((b & 0x80) === 0) return res;
      mul *= 128;
    }
  }

  svarint(): number {
    const u = this.uvarint();
    // ZigZag decode safe for small signed values (tilts)
    return u % 2 === 0 ? u / 2 : -(u + 1) / 2;
  }

  str(): string {
    const len = this.uvarint();
    if (len === 0) return '';
    const slice = this.buf.subarray(this.pos, this.pos + len);
    this.pos += len;
    return this.dec.decode(slice);
  }

  strTable(): string[] {
    const cnt = this.uvarint();
    const out = new Array<string>(cnt);
    for (let i = 0; i < cnt; i++) out[i] = this.str();
    return out;
  }
}

function normalizeTechCode(raw: string): string {
  const u = (raw || '').toUpperCase();
  if (u.includes('5G') || u.includes('NR')) return 'NR';
  if (u.includes('4G') || u.includes('LTE')) return 'LTE';
  if (u.includes('3G') || u.includes('WCDMA') || u.includes('UMTS') || u.includes('HSPA')) return 'WCDMA';
  if (u.includes('2G') || u.includes('GSM') || u.includes('EDGE')) return 'GSM';
  if (u.includes('CDMA')) return 'CDMA';
  return '';
}

function angularDiffDeg(a: number, b: number): number {
  let d = Math.abs(a - b) % 360;
  if (d > 180) d = 360 - d;
  return d;
}

export class ClientPinCache {
  private entityIdx = new Map<string, number>();
  private bandIdx = new Map<string, number>();

  constructor(private data: SerializedPinCache) {
    data.entityNames.forEach((n, i) => this.entityIdx.set(normalizeOperatorKey(n), i));
    data.bandNames.forEach((b, i) => this.bandIdx.set(b, i));
  }

  get count(): number {
    return this.data.count;
  }

  private buildAllowedEntities(operator: string): Uint8Array | null {
    if (!operator) return null;
    const key = normalizeOperatorKey(operator);
    const mask = new Uint8Array(this.data.entityNames.length);
    this.data.entityNames.forEach((name, i) => {
      if (normalizeOperatorKey(name) === key || name.toUpperCase().includes(operator.toUpperCase())) {
        mask[i] = 1;
      }
    });
    return mask;
  }

  private buildBandMask(band: string): [number, number] | null {
    const trimmed = band.trim();
    if (!trimmed) return null;
    const nums = trimmed.match(/\d+/g);
    if (!nums || !nums.length) return null;
    let lo = 0;
    let hi = 0;
    for (const num of nums) {
      const idx = this.bandIdx.get(num);
      if (idx !== undefined) {
        if (idx < 32) lo |= 1 << idx;
        else if (idx < 64) hi |= 1 << (idx - 32);
      }
      if (num === '7') {
        const idx7p = this.bandIdx.get('7P');
        if (idx7p !== undefined) {
          if (idx7p < 32) lo |= 1 << idx7p;
          else if (idx7p < 64) hi |= 1 << (idx7p - 32);
        }
      }
    }
    return [lo >>> 0, hi >>> 0];
  }

  queryViewport(
    south: number,
    north: number,
    west: number,
    east: number,
    zoom: number,
    filter: LocalAnatelFilter,
    clusterBelowZoom = 12.0,
    maxUnclusteredPins = 2500,
  ): ViewportResult {
    const d = this.data;
    const count = d.count;
    if (count === 0) return { mode: 'pins', total: 0, pins: [] };

    const allowedEnt = this.buildAllowedEntities(filter.operator);
    const reqTechBit = filter.tech ? TECH_BIT[filter.tech.toUpperCase()] || 0 : 0;
    const bandMask = this.buildBandMask(filter.band);
    if (bandMask && bandMask[0] === 0 && bandMask[1] === 0) {
      return { mode: 'pins', total: 0, pins: [] };
    }
    const massiveOnly = filter.massiveMimo;
    const seiOnly = filter.seiOnly;
    const showSei = filter.showSei;

    const matches = (i: number): boolean => {
      const lat = d.lats[i];
      if (lat < south || lat > north) return false;
      const lon = d.lons[i];
      if (lon < west || lon > east) return false;
      const fl = d.flags[i];
      const isSei = (fl & FLAG_SEI) !== 0;
      const isUp = (fl & FLAG_SEI_UPGRADE) !== 0;
      if (seiOnly && !isSei) return false;
      if (!showSei && isSei && !isUp) return false;
      if (massiveOnly && (fl & FLAG_MASSIVE) === 0) return false;
      if (allowedEnt && !allowedEnt[d.entityIds[i]]) return false;
      if (reqTechBit && (d.techMasks[i] & reqTechBit) === 0) return false;
      if (bandMask) {
        if (((d.bandMasksLo[i] & bandMask[0]) | (d.bandMasksHi[i] & bandMask[1])) === 0) return false;
      }
      return true;
    };

    if (zoom >= clusterBelowZoom) {
      const pins: CompactPin[] = [];
      for (let i = 0; i < count; i++) {
        if (!matches(i)) continue;
        const fl = d.flags[i];
        pins.push({
          station_id: d.stationIds[i],
          entity: d.entityNames[d.entityIds[i]] || '',
          lat: d.lats[i],
          lon: d.lons[i],
          is_sei: (fl & FLAG_SEI) !== 0,
          sei_upgrade: (fl & FLAG_SEI_UPGRADE) !== 0,
          has_massive_mimo: (fl & FLAG_MASSIVE) !== 0,
        });
        if (pins.length > maxUnclusteredPins) {
          return this.clusterMatching(zoom, matches);
        }
      }
      return { mode: 'pins', total: pins.length, pins };
    }

    return this.clusterMatching(zoom, matches);
  }

  private clusterMatching(zoom: number, matches: (i: number) => boolean): ViewportResult {
    const d = this.data;
    const cellDeg = Math.max(0.008, Math.min(7.5, 360 / (Math.pow(2, zoom) * 5.2)));
    const inv = 1 / cellDeg;
    const buckets = new Map<
      string,
      {
        sumLat: number;
        sumLon: number;
        cnt: number;
        sId: number;
        eId: number;
        fl: number;
      }
    >();
    let total = 0;
    for (let i = 0; i < d.count; i++) {
      if (!matches(i)) continue;
      total++;
      const lat = d.lats[i];
      const lon = d.lons[i];
      const key = `${Math.floor(lat * inv)}:${Math.floor(lon * inv)}`;
      let b = buckets.get(key);
      if (!b) {
        b = { sumLat: lat, sumLon: lon, cnt: 1, sId: d.stationIds[i], eId: d.entityIds[i], fl: d.flags[i] };
        buckets.set(key, b);
      } else {
        b.sumLat += lat;
        b.sumLon += lon;
        b.cnt++;
      }
    }
    const clusters: AnatelClusterRecord[] = [];
    for (const b of buckets.values()) {
      if (b.cnt === 1) {
        clusters.push({
          lat: b.sumLat,
          lon: b.sumLon,
          count: 1,
          station_id: b.sId,
          entity: d.entityNames[b.eId] || '',
          is_sei: (b.fl & FLAG_SEI) !== 0,
          sei_upgrade: (b.fl & FLAG_SEI_UPGRADE) !== 0,
        });
      } else {
        clusters.push({
          lat: b.sumLat / b.cnt,
          lon: b.sumLon / b.cnt,
          count: b.cnt,
        });
      }
    }
    return { mode: 'clusters', total, clusters };
  }

  /** Fast in-memory search matching station ID, city (accent-insensitive), SEI indicative name, or SEI protocol. */
  searchIds(rawQuery: string, filter: LocalAnatelFilter, limit = 80): number[] {
    const q = foldAccentsLower(rawQuery.trim());
    if (!q) return [];
    const d = this.data;
    const isNum = /^\d{1,18}$/.test(q);
    const numId = isNum ? Number(q) : -1;
    const allowedEnt = this.buildAllowedEntities(filter.operator);
    const reqTechBit = filter.tech ? TECH_BIT[filter.tech.toUpperCase()] || 0 : 0;

    // Pre-match SEI indicative/protocol labels
    const seiMatched = new Set<number>();
    for (const [sid, ind, proto] of d.seiLabels) {
      if (ind.includes(q) || proto.includes(q)) seiMatched.add(sid);
    }
    // Pre-match city indices
    const cityMatch = new Uint8Array(d.cities.length);
    d.cities.forEach((c, idx) => {
      if (c.includes(q)) cityMatch[idx] = 1;
    });

    const out: number[] = [];
    for (let i = 0; i < d.count; i++) {
      const sid = d.stationIds[i];
      const match = (isNum && sid === numId) || cityMatch[d.cityIds[i]] === 1 || seiMatched.has(sid);
      if (!match) continue;
      const fl = d.flags[i];
      const isSei = (fl & FLAG_SEI) !== 0;
      const isUp = (fl & FLAG_SEI_UPGRADE) !== 0;
      if (filter.seiOnly && !isSei) continue;
      if (!filter.showSei && isSei && !isUp) continue;
      if (filter.massiveMimo && (fl & FLAG_MASSIVE) === 0) continue;
      if (allowedEnt && !allowedEnt[d.entityIds[i]]) continue;
      if (reqTechBit && (d.techMasks[i] & reqTechBit) === 0) continue;
      out.push(sid);
      if (out.length >= limit) break;
    }
    return out;
  }

  /** Instant autocomplete suggestions across cities (with count & centroid), stations, and SEI filings. */
  getSuggestions(rawQuery: string, filter: LocalAnatelFilter, limit = 18): AnatelSuggestion[] {
    const q = foldAccentsLower(rawQuery.trim());
    if (q.length < 2) return [];
    const d = this.data;
    const isNum = /^\d{2,18}$/.test(q);
    const numStr = q;
    const allowedEnt = this.buildAllowedEntities(filter.operator);
    const reqTechBit = filter.tech ? TECH_BIT[normalizeTechCode(filter.tech)] || 0 : 0;

    const passes = (i: number): boolean => {
      const fl = d.flags[i];
      const isSei = (fl & FLAG_SEI) !== 0;
      const isUp = (fl & FLAG_SEI_UPGRADE) !== 0;
      if (filter.seiOnly && !isSei) return false;
      if (!filter.showSei && isSei && !isUp) return false;
      if (filter.massiveMimo && (fl & FLAG_MASSIVE) === 0) return false;
      if (allowedEnt && !allowedEnt[d.entityIds[i]]) return false;
      if (reqTechBit && (d.techMasks[i] & reqTechBit) === 0) return false;
      return true;
    };

    const out: AnatelSuggestion[] = [];

    // 1. City suggestions (aggregated centroid + count)
    const cityBuckets = new Map<number, { cnt: number; sLat: number; sLon: number }>();
    for (let i = 0; i < d.count; i++) {
      const cid = d.cityIds[i];
      const cname = d.cities[cid];
      if (!cname || !cname.includes(q)) continue;
      if (!passes(i)) continue;
      let b = cityBuckets.get(cid);
      if (!b) {
        b = { cnt: 1, sLat: d.lats[i], sLon: d.lons[i] };
        cityBuckets.set(cid, b);
      } else {
        b.cnt++;
        b.sLat += d.lats[i];
        b.sLon += d.lons[i];
      }
    }
    const cityEntries = Array.from(cityBuckets.entries())
      .sort((a, b) => {
        const aStarts = d.cities[a[0]].startsWith(q) ? 0 : 1;
        const bStarts = d.cities[b[0]].startsWith(q) ? 0 : 1;
        if (aStarts !== bStarts) return aStarts - bStarts;
        return b[1].cnt - a[1].cnt;
      })
      .slice(0, 6);
    for (const [cid, b] of cityEntries) {
      const label = d.cities[cid].replace(/\b\w/g, (c) => c.toUpperCase());
      out.push({
        key: `city-${cid}`,
        kind: 'city',
        label,
        subtitle: `${b.cnt.toLocaleString()} ERBs`,
        lat: b.sLat / b.cnt,
        lon: b.sLon / b.cnt,
      });
    }

    // 2. SEI indicative / protocol matches
    const seiHitMap = new Map<number, [string, string]>();
    for (const [sid, ind, proto] of d.seiLabels) {
      if ((ind && ind.includes(q)) || (proto && proto.includes(q))) {
        seiHitMap.set(sid, [ind, proto]);
      }
    }

    // 3. Station ID & SEI hits
    let stationCount = 0;
    for (let i = 0; i < d.count && out.length < limit; i++) {
      const sid = d.stationIds[i];
      const seiMatch = seiHitMap.get(sid);
      const idMatch = isNum && String(sid).startsWith(numStr);
      if (!seiMatch && !idMatch) continue;
      if (!passes(i)) continue;
      const fl = d.flags[i];
      const isUp = (fl & FLAG_SEI_UPGRADE) !== 0;
      const ent = d.entityNames[d.entityIds[i]] || '';
      const city = (d.cities[d.cityIds[i]] || '').replace(/\b\w/g, (c) => c.toUpperCase());
      if (seiMatch) {
        const indLabel = seiMatch[0] ? seiMatch[0].toUpperCase() : `#${sid}`;
        out.push({
          key: `sei-${sid}`,
          kind: 'sei',
          label: indLabel,
          subtitle: `${ent} · ${city}${seiMatch[1] ? ` · ${seiMatch[1]}` : ''}`,
          lat: d.lats[i],
          lon: d.lons[i],
          stationId: sid,
          isSeiUpgrade: isUp,
        });
      } else if (stationCount < 6) {
        stationCount++;
        out.push({
          key: `st-${sid}`,
          kind: 'station',
          label: `#${sid}`,
          subtitle: `${ent} · ${city}`,
          lat: d.lats[i],
          lon: d.lons[i],
          stationId: sid,
        });
      }
    }
    return out.slice(0, limit);
  }

  /** Fast client-side nearest-tower candidates for serving-tower estimation. */
  findCandidateIds(lat: number, lon: number, radiusKm: number, operator: string, tech: string, limit = 150): number[] {
    const d = this.data;
    const dLat = radiusKm / 111.0;
    const dLon = radiusKm / (111.0 * Math.max(0.2, Math.abs(Math.cos((lat * Math.PI) / 180))));
    const allowedEnt = this.buildAllowedEntities(operator);
    const reqTechBit = tech ? TECH_BIT[normalizeTechCode(tech)] || 0 : 0;
    const scored: Array<[number, number]> = [];
    for (let i = 0; i < d.count; i++) {
      const sLat = d.lats[i];
      if (sLat < lat - dLat || sLat > lat + dLat) continue;
      const sLon = d.lons[i];
      if (sLon < lon - dLon || sLon > lon + dLon) continue;
      if (allowedEnt && !allowedEnt[d.entityIds[i]]) continue;
      if (reqTechBit && (d.techMasks[i] & reqTechBit) === 0) continue;
      const dist = haversineKm(lat, lon, sLat, sLon);
      if (dist <= radiusKm) scored.push([dist, d.stationIds[i]]);
    }
    scored.sort((a, b) => a[0] - b[0]);
    return scored.slice(0, limit).map((x) => x[1]);
  }
}

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, DB_VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(STORE_META)) db.createObjectStore(STORE_META, { keyPath: 'key' });
      if (!db.objectStoreNames.contains(STORE_SITES)) db.createObjectStore(STORE_SITES, { keyPath: 'station_id' });
      if (!db.objectStoreNames.contains(STORE_PINCACHE)) db.createObjectStore(STORE_PINCACHE, { keyPath: 'key' });
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

function idbGet<T>(db: IDBDatabase, store: string, key: IDBValidKey): Promise<T | undefined> {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(store, 'readonly');
    const req = tx.objectStore(store).get(key);
    req.onsuccess = () => resolve(req.result as T | undefined);
    req.onerror = () => reject(req.error);
  });
}

function idbPutBatch(db: IDBDatabase, store: string, items: unknown[]): Promise<void> {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(store, 'readwrite');
    const os = tx.objectStore(store);
    for (const item of items) os.put(item);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
}

function idbClear(db: IDBDatabase, store: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(store, 'readwrite');
    tx.objectStore(store).clear();
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
}

export async function loadLocalAnatelState(): Promise<{
  meta: LocalAnatelMeta | null;
  pinCache: ClientPinCache | null;
}> {
  try {
    const db = await openDb();
    const metaRow = await idbGet<{ key: string; value: LocalAnatelMeta }>(db, STORE_META, 'info');
    const cacheRow = await idbGet<{ key: string; value: SerializedPinCache }>(db, STORE_PINCACHE, 'main');
    db.close();
    if (!metaRow?.value || !cacheRow?.value) return { meta: null, pinCache: null };
    return { meta: metaRow.value, pinCache: new ClientPinCache(cacheRow.value) };
  } catch {
    return { meta: null, pinCache: null };
  }
}

export async function getLocalSitesByIds(ids: number[]): Promise<AnatelSiteRecord[]> {
  if (!ids.length) return [];
  const db = await openDb();
  const tx = db.transaction(STORE_SITES, 'readonly');
  const os = tx.objectStore(STORE_SITES);
  const results = await Promise.all(
    ids.map(
      (id) =>
        new Promise<AnatelSiteRecord | undefined>((resolve) => {
          const req = os.get(id);
          req.onsuccess = () => resolve(req.result as AnatelSiteRecord | undefined);
          req.onerror = () => resolve(undefined);
        }),
    ),
  );
  db.close();
  return results.filter((x): x is AnatelSiteRecord => Boolean(x));
}

export async function clearLocalAnatelDb(): Promise<void> {
  const db = await openDb();
  await idbClear(db, STORE_SITES);
  await idbClear(db, STORE_PINCACHE);
  await idbClear(db, STORE_META);
  db.close();
}

export interface ActiveCarrierObs {
  tech: string;
  band: string;
  freqMhz?: number | null;
  bwMhz?: number | null;
}

export interface ServingRfObservation {
  operator: string;
  tech: string;
  nrMode?: 'SA' | 'NSA' | '';
  primaryBand: string;
  primaryFreqMhz?: number | null;
  primaryBwMhz?: number | null;
  carriers?: ActiveCarrierObs[];
  taDistanceM?: number | null;
  taTech?: string;
  taScsKhz?: number | null;
  pathLossDb?: number | null;
  rsrpDbm?: number | null;
  beamPorts?: number | null;
  beamMassiveMimo?: boolean;
  servingRi?: number | null;
  strongSameFreqNeighborDeltaDb?: number | null;
}

export type TowerConfidence = 'high' | 'medium' | 'tie';

function extractBandNums(raw: string): string[] {
  return (raw || '').match(/\d+/g) || [];
}

function approxBandFreqMhz(bandNum: string): number | null {
  switch (bandNum) {
    case '28': return 760;
    case '5': return 875;
    case '8': return 945;
    case '3': return 1840;
    case '1': return 2140;
    case '40': return 2350;
    case '7': case '38': return 2650;
    case '78': case '77': return 3500;
    case '258': return 26000;
    default: return null;
  }
}

function siteHasBandInSeiUpgrade(site: AnatelSiteRecord, techCode: string, bandNums: string[]): boolean {
  if (!site.sei_upgrade || !site.sei_upgraded_bands?.length || !bandNums.length) return false;
  const tcUp = (techCode || '').toUpperCase();
  for (const raw of site.sei_upgraded_bands) {
    const u = raw.toUpperCase();
    const parts = u.split(':');
    if (parts.length === 2 && tcUp && parts[0] !== tcUp) continue;
    const nums = extractBandNums(parts.length === 2 ? parts[1] : u);
    if (nums.some((n) => bandNums.includes(n))) return true;
  }
  return false;
}

function taStepMeters(taTech: string, scsKhz: number | null | undefined, fallbackTech: string): number {
  const t = normalizeTechCode(taTech || fallbackTech);
  if (t === 'NR') {
    const scs = scsKhz && scsKhz > 0 ? scsKhz : 30;
    if (scs <= 15) return 78.12;
    if (scs <= 30) return 39.06;
    return 19.53;
  }
  if (t === 'GSM') return 553.85;
  return 78.12;
}

function horizontalAtten3gppDb(azDiffDeg: number, beamwidthDeg: number): number {
  const hpbw = Math.max(30, Math.min(120, beamwidthDeg || 65));
  return Math.min(12.0 * Math.pow(azDiffDeg / hpbw, 2), 25.0);
}

/**
 * Bayesian log-likelihood serving-tower estimator (Phase 1).
 * Uses continuous asymmetric TA, band-filtered 3GPP TR 38.901 horizontal antenna pattern,
 * physical L1 path-loss bounds (FSPL vs 3GPP UMa NLOS), defensive multi-carrier RF fingerprinting
 * (no penalty for outdated 4G Anatel bandwidths), granular mMIMO ports, and Softmax probabilities.
 */
export function scoreServingTowerCandidates(
  sites: AnatelSiteRecord[],
  userLat: number,
  userLon: number,
  obs: ServingRfObservation,
) {
  if (!sites.length) return [];

  const techNorm = normalizeTechCode(obs.tech);
  const opKey = obs.operator ? normalizeOperatorKey(obs.operator) : '';
  const primaryNums = extractBandNums(obs.primaryBand);
  const primarySet = new Set(primaryNums);
  const taM = obs.taDistanceM != null && Number.isFinite(obs.taDistanceM) && obs.taDistanceM >= 0 ? obs.taDistanceM : null;
  const plDb = obs.pathLossDb != null && Number.isFinite(obs.pathLossDb) && obs.pathLossDb >= 45 && obs.pathLossDb <= 175
    ? obs.pathLossDb
    : null;
  const freqMhz =
    (obs.primaryFreqMhz != null && obs.primaryFreqMhz > 200 ? obs.primaryFreqMhz : null) ??
    (primaryNums.length ? approxBandFreqMhz(primaryNums[0]) : null);
  const primaryBwMhz = obs.primaryBwMhz != null && obs.primaryBwMhz > 0 ? obs.primaryBwMhz : null;
  const stepM = taStepMeters(obs.taTech || '', obs.taScsKhz, techNorm);
  const beamPorts = obs.beamPorts != null && obs.beamPorts > 0 ? obs.beamPorts : null;
  const beamMassive = Boolean(obs.beamMassiveMimo || (beamPorts != null && beamPorts >= 16));
  const nearLosFromTa =
    taM != null && taM >= 30 && plDb != null && freqMhz != null
      ? plDb - (32.44 + 20 * Math.log10(taM / 1000) + 20 * Math.log10(freqMhz)) < 12.0
      : false;

  // Deduplicate secondary CA / EN-DC bands (distinct from primary tech+band)
  const secondaryBands: Array<{ tech: string; bandNum: string; label: string }> = [];
  const seenSec = new Set<string>();
  for (const c of obs.carriers || []) {
    const cTech = normalizeTechCode(c.tech || techNorm);
    for (const num of extractBandNums(c.band)) {
      if (cTech === techNorm && primarySet.has(num)) continue;
      const key = `${cTech}:${num}`;
      if (seenSec.has(key)) continue;
      seenSec.add(key);
      secondaryBands.push({ tech: cTech, bandNum: num, label: c.band });
    }
  }

  const evaluated = sites.map((s) => {
    const distKm = haversineKm(userLat, userLon, s.lat, s.lon);
    const distM = distKm * 1000;
    const brg = bearingDeg(userLat, userLon, s.lat, s.lon);
    const towerToUser = bearingDeg(s.lat, s.lon, userLat, userLon);

    let ll = 0;
    const reasons: string[] = [];

    // 1. Distance prior (gentle when TA is available so TA governs range)
    ll += taM != null ? -0.18 * distKm : Math.max(-8.0, -0.55 * distKm);

    // 2. Operator match (soft bonus so RAN-sharing fallbacks still rank cleanly)
    if (opKey) {
      if (normalizeOperatorKey(s.entity) === opKey) ll += 1.8;
    }

    // Inspect technologies, bands, carriers, RRU MIMO, and band-filtered sectors
    let matchedTech = false;
    let matchedPrimaryBand = false;
    let matchedPrimaryViaSei = false;
    let matchedPrimaryMassive = false;
    let matchedPrimary32Plus = false;
    let matchedFreq = false;
    let matchedBw = false;
    let nrBwDiverged = false;
    let sawSaSupport = false;
    let sawOnlyNsa = false;

    // Band-specific sectors take priority over generic tech sectors (fixes B28 vs B7 sector mix-up)
    let bestBandAzDiff = 180;
    let bestBandBw = 65;
    let bestBandAz: number | null = null;
    let secondBandAzDiff = 180;

    let bestAnyAzDiff = 180;
    let bestAnyBw = 65;
    let bestAnyAz: number | null = null;
    let secondAnyAzDiff = 180;

    let maxTechHeightM = 0;
    let sawHeight = false;

    for (const tc of s.techs || []) {
      const okTech = !techNorm || tc.tech === techNorm;
      if (techNorm && tc.tech === techNorm) matchedTech = true;

      if (okTech) {
        for (const b of tc.bands || []) {
          const bNums = extractBandNums(b.band);
          const isPrimaryHit = primarySet.size > 0 && bNums.some((n) => primarySet.has(n));
          if (isPrimaryHit) {
            matchedPrimaryBand = true;
            if (b.rru_info?.massive) matchedPrimaryMassive = true;
            const mimoStr = (b.rru_info?.mimo || '').toLowerCase();
            if (mimoStr.includes('32x32') || mimoStr.includes('64x64')) matchedPrimary32Plus = true;

            // NR SA / NSA mode hint
            const modes = [b.nr_mode, ...(b.carriers || []).map((c) => c.nr_mode)]
              .filter((m): m is string => Boolean(m))
              .map((m) => m.toUpperCase());
            if (modes.some((m) => m.includes('SA') && m !== 'NSA')) sawSaSupport = true;
            else if (modes.length > 0 && modes.every((m) => m === 'NSA')) sawOnlyNsa = true;

            // Carrier frequency & bandwidth confirmation (defensive for outdated 4G Anatel BWs)
            for (const c of b.carriers || []) {
              if (freqMhz != null) {
                const inRange = c.low_mhz > 0 && c.high_mhz > 0 && freqMhz >= c.low_mhz - 5 && freqMhz <= c.high_mhz + 5;
                const nearCenter = c.center_mhz > 0 && Math.abs(c.center_mhz - freqMhz) <= 12;
                if (inRange || nearCenter) matchedFreq = true;
              }
              if (primaryBwMhz != null && c.bw_mhz > 0) {
                if (Math.abs(c.bw_mhz - primaryBwMhz) <= 2.5) matchedBw = true;
              }
            }
            if (
              techNorm === 'NR' &&
              primaryBwMhz != null &&
              (b.carriers || []).some((c) => c.bw_mhz > 0) &&
              !matchedBw
            ) {
              nrBwDiverged = true;
            }
          }
        }

        for (const sec of tc.sectors || []) {
          if (sec.height_m != null && sec.height_m > 0) {
            sawHeight = true;
            if (sec.height_m > maxTechHeightM) maxTechHeightM = sec.height_m;
          }
          const diff = angularDiffDeg(sec.azimuth, towerToUser);
          const bw = sec.beamwidth && sec.beamwidth > 0 ? sec.beamwidth : 65;

          if (diff < bestAnyAzDiff) {
            secondAnyAzDiff = bestAnyAzDiff;
            bestAnyAzDiff = diff;
            bestAnyBw = bw;
            bestAnyAz = sec.azimuth;
          } else if (diff < secondAnyAzDiff) {
            secondAnyAzDiff = diff;
          }

          const secBandNums = (sec.bands || []).flatMap((sb) => extractBandNums(sb));
          const secMatchesPrimary =
            primarySet.size > 0 && secBandNums.length > 0 && secBandNums.some((n) => primarySet.has(n));
          if (secMatchesPrimary) {
            if (diff < bestBandAzDiff) {
              secondBandAzDiff = bestBandAzDiff;
              bestBandAzDiff = diff;
              bestBandBw = bw;
              bestBandAz = sec.azimuth;
            } else if (diff < secondBandAzDiff) {
              secondBandAzDiff = diff;
            }
          }
        }
      }
    }

    if (!matchedPrimaryBand && primaryNums.length && siteHasBandInSeiUpgrade(s, techNorm, primaryNums)) {
      matchedPrimaryViaSei = true;
    }

    // Select band-filtered sector when available, falling back to generic tech sector
    const useBandSec = bestBandAz != null;
    const bestAzDiff = useBandSec ? bestBandAzDiff : bestAnyAzDiff;
    const bestBeamwidth = useBandSec ? bestBandBw : bestAnyBw;
    const bestSectorAz = useBandSec ? bestBandAz : bestAnyAz;
    const secondAzDiff = useBandSec ? secondBandAzDiff : secondAnyAzDiff;

    // 3. Technology & primary band RF fingerprint
    if (techNorm) {
      ll += matchedTech ? 1.6 : -1.2;
    }
    if (primarySet.size > 0) {
      if (matchedPrimaryBand) {
        ll += 2.6;
        reasons.push(obs.primaryBand);
      } else if (matchedPrimaryViaSei) {
        ll += 1.8;
        reasons.push(`${obs.primaryBand} SEI+`);
      } else {
        ll -= 1.4;
      }
    }
    if (matchedFreq) ll += 0.35;
    if (matchedBw) {
      // Confirmation bonus only; 4G LTE NEVER penalized on mismatch (Anatel 10MHz vs live 20MHz)
      ll += techNorm === 'NR' ? 0.4 : 0.25;
    } else if (nrBwDiverged) {
      ll -= 0.15;
    }
    if (obs.nrMode === 'SA' && techNorm === 'NR' && matchedPrimaryBand) {
      if (sawSaSupport) ll += 0.35;
      else if (sawOnlyNsa) ll -= 0.65;
    }

    // Secondary CA / EN-DC bands (bonus when present, very gentle penalty when missing due to Anatel lag / inter-site CA)
    if (secondaryBands.length > 0) {
      let caHits = 0;
      let caDelta = 0;
      for (const sb of secondaryBands) {
        let hit = false;
        for (const tc of s.techs || []) {
          if (sb.tech && tc.tech !== sb.tech) continue;
          if ((tc.bands || []).some((b) => extractBandNums(b.band).includes(sb.bandNum))) {
            hit = true;
            break;
          }
        }
        if (!hit && siteHasBandInSeiUpgrade(s, sb.tech, [sb.bandNum])) hit = true;
        if (hit) {
          caHits++;
          caDelta += 0.85;
        } else {
          caDelta -= 0.3;
        }
      }
      ll += Math.max(-1.2, Math.min(2.2, caDelta));
      if (caHits > 0) reasons.push(`CA ${caHits}/${secondaryBands.length}`);
    }

    // 4. Band-filtered 3GPP TR 38.901 horizontal antenna pattern
    let ahDb = 0;
    if (bestAzDiff < 180) {
      ahDb = horizontalAtten3gppDb(bestAzDiff, bestBeamwidth);
      ll += 2.4 - 0.14 * ahDb;
      // Strong same-frequency neighbor relief when user sits on the seam between two sectors of this site
      if (
        obs.strongSameFreqNeighborDeltaDb != null &&
        obs.strongSameFreqNeighborDeltaDb <= 6.0 &&
        secondAzDiff <= 75
      ) {
        ll += 0.35;
      }
      reasons.push(`Az ${Math.round(bestAzDiff)}°`);
    }

    // 5. Continuous asymmetric Timing Advance likelihood
    let taErrM: number | null = null;
    if (taM != null) {
      const deltaM = distM - taM;
      taErrM = Math.round(deltaM);
      // Multipath delays TA (taM >= distM -> deltaM <= 0); tower farther than TA is physically tighter
      const sigPos = Math.max(95.0, 1.8 * stepM);
      const sigNeg = nearLosFromTa ? Math.max(130.0, 2.2 * stepM) : Math.max(170.0, 2.8 * stepM);
      const z = Math.abs(deltaM) / (deltaM >= 0 ? sigPos : sigNeg);
      const huber = z <= 1.5 ? z * z : 3.0 * z - 2.25;
      const lTa = Math.max(-6.5, Math.min(4.2, 4.2 - 1.6 * huber));
      ll += lTa;
      const sign = deltaM >= 0 ? '+' : '';
      reasons.push(`TA ${sign}${Math.round(deltaM)}m`);
    }

    // 6. Physical Path Loss consistency (L1 path_loss_db vs FSPL & 3GPP UMa NLOS)
    if (plDb != null && freqMhz != null) {
      const dEff = Math.max(30.0, distM);
      const fspl = 32.44 + 20 * Math.log10(dEff / 1000) + 20 * Math.log10(freqMhz);
      const umaNlos = 13.54 + 39.08 * Math.log10(dEff) + 20 * Math.log10(freqMhz / 1000);
      const plMin = fspl + 0.5 * ahDb - 6.0;
      const plMax = umaNlos + ahDb + 14.0;
      if (plDb < plMin) {
        // Signal stronger than free-space physics allows at this distance
        ll -= Math.min(4.5, 0.25 * (plMin - plDb));
        reasons.push('PL fora');
      } else if (plDb > plMax) {
        // Much higher loss than expected even for NLOS
        ll -= Math.min(2.0, 0.08 * (plDb - plMax));
      } else if (taM == null) {
        // Without TA, use Path Loss midpoint as a soft distance estimator
        const plMid = 0.35 * fspl + 0.65 * umaNlos + 0.7 * ahDb;
        const plErr = Math.abs(plDb - plMid);
        ll += Math.max(0.2, 2.2 - 0.08 * plErr);
        reasons.push('PL OK');
      } else {
        ll += 0.6;
        reasons.push('PL OK');
      }
    }

    // 7. Granular Beamforming CSI-RS Massive MIMO signature
    if (beamMassive) {
      if (s.has_massive_mimo) {
        ll += 1.5;
        if (matchedPrimaryMassive) ll += 0.5;
        if (beamPorts != null && beamPorts >= 32 && matchedPrimary32Plus) ll += 0.3;
        reasons.push(beamPorts != null && beamPorts >= 32 ? 'mMIMO 32P' : 'mMIMO');
      } else {
        ll -= 0.9;
      }
    }

    // 8. Small-cell / indoor height sanity check (e.g. 4 m indoor site unlikely to serve > 400 m)
    if (sawHeight && maxTechHeightM <= 8.0 && distM > 400) {
      ll -= 0.9;
    }

    return {
      ll,
      site: s,
      distKm,
      brg,
      bestSectorAz,
      azDiffDeg: bestAzDiff < 180 ? Number(bestAzDiff.toFixed(1)) : null,
      taErrM,
      matchedBand: matchedPrimaryBand || matchedPrimaryViaSei,
      reasons,
    };
  });

  evaluated.sort((a, b) => b.ll - a.ll);

  // Softmax posterior probabilities over all scored candidates
  const maxLl = evaluated[0].ll;
  const weights = evaluated.map((e) => Math.exp(Math.max(-40, e.ll - maxLl)));
  const totalW = weights.reduce((acc, w) => acc + w, 0) || 1;
  const probs = weights.map((w) => (100 * w) / totalW);

  const p1 = probs[0] ?? 0;
  const p2 = probs[1] ?? 0;
  const gap = p1 - p2;
  const topConfidence: TowerConfidence =
    p1 >= 72 && gap >= 35 ? 'high' : p1 >= 52 && gap >= 20 ? 'medium' : 'tie';

  return evaluated.slice(0, 15).map((e, idx) => {
    const probPct = Math.round(probs[idx]);
    return {
      station_id: e.site.station_id,
      entity: e.site.entity,
      city: e.site.city,
      uf: e.site.uf,
      lat: e.site.lat,
      lon: e.site.lon,
      distance_km: Number(e.distKm.toFixed(2)),
      bearing_from_user: Number(e.brg.toFixed(1)),
      best_sector_az: e.bestSectorAz,
      az_diff_deg: e.azDiffDeg,
      ta_err_m: e.taErrM,
      matched_band: e.matchedBand,
      has_massive_mimo: Boolean(e.site.has_massive_mimo),
      bands_text: e.site.bands_text || '',
      score: Number(probs[idx].toFixed(1)),
      probability_pct: probPct,
      confidence: topConfidence,
      reasons: e.reasons.slice(0, 5),
      is_sei: Boolean(e.site.is_sei),
      sei_upgrade: Boolean(e.site.sei_upgrade),
      sei_upgraded_bands: e.site.sei_upgraded_bands || [],
      indicative_name: e.site.indicative_name || '',
      sei_protocol: e.site.sei_protocol || '',
      sei_date: e.site.sei_date || '',
    };
  });
}

export async function estimateLocalServingTowers(
  pinCache: ClientPinCache,
  userLat: number,
  userLon: number,
  operator: string,
  tech: string,
  band: string,
  radiusKm = 15,
  taDistanceM: number | null = null,
  beamMassiveMimo = false,
  obsOverride?: Partial<ServingRfObservation>,
) {
  const techNorm = normalizeTechCode(obsOverride?.tech || tech);
  const op = obsOverride?.operator ?? operator;
  // Progressive fallback so users always get useful candidates near their location.
  let ids = pinCache.findCandidateIds(userLat, userLon, radiusKm, op, techNorm, 150);
  if (!ids.length) ids = pinCache.findCandidateIds(userLat, userLon, 40, op, '', 150);
  if (!ids.length) ids = pinCache.findCandidateIds(userLat, userLon, 40, '', '', 120);
  if (!ids.length) return [];

  const sites = await getLocalSitesByIds(ids);
  const obs: ServingRfObservation = {
    operator: op,
    tech: obsOverride?.tech || tech,
    nrMode: obsOverride?.nrMode ?? '',
    primaryBand: obsOverride?.primaryBand ?? band,
    primaryFreqMhz: obsOverride?.primaryFreqMhz ?? null,
    primaryBwMhz: obsOverride?.primaryBwMhz ?? null,
    carriers: obsOverride?.carriers ?? [],
    taDistanceM: obsOverride?.taDistanceM !== undefined ? obsOverride.taDistanceM : taDistanceM,
    taTech: obsOverride?.taTech ?? '',
    taScsKhz: obsOverride?.taScsKhz ?? null,
    pathLossDb: obsOverride?.pathLossDb ?? null,
    rsrpDbm: obsOverride?.rsrpDbm ?? null,
    beamPorts: obsOverride?.beamPorts ?? null,
    beamMassiveMimo: obsOverride?.beamMassiveMimo ?? beamMassiveMimo,
    servingRi: obsOverride?.servingRi ?? null,
    strongSameFreqNeighborDeltaDb: obsOverride?.strongSameFreqNeighborDeltaDb ?? null,
  };
  return scoreServingTowerCandidates(sites, userLat, userLon, obs);
}

/**
 * Downloads the compressed Anatel archive via the router's zero-CPU streaming proxy,
 * verifies SHA-256, decompresses XZ (LZMA2) + decodes ANATEL1 (v1/v2) + SEIX1 (v1/v2)
 * entirely on the client CPU, and persists everything locally in IndexedDB.
 */
export async function syncAnatelLocally(
  ufFilter: string,
  authHeaders: Record<string, string>,
  onProgress: (p: SyncProgress) => void,
): Promise<{ meta: LocalAnatelMeta; pinCache: ClientPinCache }> {
  const cleanUf = ufFilter.trim().toUpperCase();
  onProgress({ running: true, phase: 'Fetching Anatel manifest...', progress: 0.04, error: '' });

  const manResp = await fetch('/api/anatel/cache/manifest', { headers: authHeaders });
  if (!manResp.ok) throw new Error(`Manifest HTTP ${manResp.status}`);
  const man = (await manResp.json()) as {
    file?: string;
    size?: number;
    sha256?: string;
    generatedAt?: number;
  };
  const filename = (man.file || 'anatel-sites.bin.xz').trim();
  const totalBytes = man.size || 0;

  onProgress({
    running: true,
    phase: `Downloading ${filename}${totalBytes ? ` (${(totalBytes / 1024 / 1024).toFixed(1)} MB)` : ''}...`,
    progress: 0.08,
    error: '',
  });

  const dlResp = await fetch(`/api/anatel/cache/archive?file=${encodeURIComponent(filename)}`, {
    headers: authHeaders,
  });
  if (!dlResp.ok || !dlResp.body) throw new Error(`Archive HTTP ${dlResp.status}`);

  // Read compressed bytes while reporting download progress
  const reader = dlResp.body.getReader();
  const chunks: Uint8Array[] = [];
  let got = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    if (value) {
      chunks.push(value);
      got += value.byteLength;
      if (totalBytes > 0) {
        onProgress({
          running: true,
          phase: `Downloading (${(got / 1024 / 1024).toFixed(1)}/${(totalBytes / 1024 / 1024).toFixed(1)} MB)...`,
          progress: 0.08 + 0.36 * Math.min(1, got / totalBytes),
          error: '',
        });
      }
    }
  }
  const compressed = new Uint8Array(got);
  let off = 0;
  for (const ch of chunks) {
    compressed.set(ch, off);
    off += ch.byteLength;
  }

  // SHA-256 verification (when Web Crypto subtle is available on HTTPS/localhost; skip gracefully on plain LAN HTTP)
  let gotSha = '';
  if (man.sha256 && globalThis.crypto?.subtle) {
    onProgress({ running: true, phase: 'Verifying SHA-256...', progress: 0.46, error: '' });
    const digest = await crypto.subtle.digest('SHA-256', compressed);
    gotSha = Array.from(new Uint8Array(digest))
      .map((b) => b.toString(16).padStart(2, '0'))
      .join('');
    if (gotSha !== man.sha256.toLowerCase()) {
      throw new Error('SHA-256 checksum mismatch');
    }
  }

  // Decompress XZ (LZMA2) entirely on client
  onProgress({ running: true, phase: 'Decompressing XZ on client...', progress: 0.5, error: '' });
  const xzStream = new XzReadableStream(
    new ReadableStream<Uint8Array>({
      start(ctrl) {
        ctrl.enqueue(compressed);
        ctrl.close();
      },
    }),
  );
  const rawChunks: Uint8Array[] = [];
  let rawLen = 0;
  const xzReader = xzStream.getReader();
  while (true) {
    const { done, value } = await xzReader.read();
    if (done) break;
    if (value) {
      rawChunks.push(value);
      rawLen += value.byteLength;
    }
  }
  const raw = new Uint8Array(rawLen);
  let rOff = 0;
  for (const ch of rawChunks) {
    raw.set(ch, rOff);
    rOff += ch.byteLength;
  }

  // Decode ANATEL1 (v1/v2) + SEIX1 (v1/v2)
  onProgress({ running: true, phase: 'Decoding sites & SEI metadata...', progress: 0.65, error: '' });
  const r = new BinReader(raw);
  const magic = r.bytes(8);
  for (let i = 0; i < 8; i++) {
    if (magic[i] !== ANATEL_MAGIC[i]) throw new Error('Invalid ANATEL1 magic header');
  }
  const ver = r.u16();
  if (ver !== 1 && ver !== 2) throw new Error(`Unsupported ANATEL1 version: ${ver}`);
  const genAt = r.i64Number();
  const siteCount = r.i32();

  const ufsTbl = r.strTable();
  const entitiesTbl = r.strTable();
  const citiesTbl = r.strTable();
  const bandsTbl = r.strTable();
  const rrusTbl = r.strTable();
  const antsTbl = r.strTable();
  const datesTbl = r.strTable();
  const nrModesTbl = r.strTable();

  const eqMap = new Map<string, AnatelRruInfo>();
  if (ver >= 2) {
    const eqCnt = r.uvarint();
    for (let i = 0; i < eqCnt; i++) {
      const aid = r.str();
      const vendor = r.str();
      const mimoStr = r.str();
      const massive = r.u8() !== 0;
      const ncnt = r.uvarint();
      const names: string[] = [];
      for (let j = 0; j < ncnt; j++) names.push(r.str());
      eqMap.set(aid, { vendor, mimo: mimoStr || null, massive, names });
    }
  }

  const sites: AnatelSiteRecord[] = [];
  const sidToIdx = new Map<number, number>();
  const ufsSet = new Set<string>();
  let prevSid = 0;

  for (let i = 0; i < siteCount; i++) {
    prevSid += r.uvarint();
    const uf = ufsTbl[r.uvarint()];
    const entity = entitiesTbl[r.uvarint()];
    const city = citiesTbl[r.uvarint()];
    const address = r.str();
    const lat = r.i32() / 1_000_000;
    const lon = r.i32() / 1_000_000;
    const techMask = r.u8();
    const techCnt = r.u8();
    const keep = !cleanUf || uf === cleanUf;

    const techs: AnatelTechInfo[] = [];
    const allBands = new Set<string>();
    const allVendors = new Set<string>();
    let hasMassive = false;

    for (let ti = 0; ti < techCnt; ti++) {
      const tOrd = r.u8();
      const tCode = TECH_BY_ORD[tOrd] || 'LTE';
      const bCnt = r.u8();
      const bInfos: AnatelBandInfo[] = [];

      for (let bi = 0; bi < bCnt; bi++) {
        const bName = bandsTbl[r.uvarint()];
        const bf = r.u8();
        const powerW = bf & 1 ? r.uvarint() / 10 : null;
        const rru = bf & 2 ? rrusTbl[r.uvarint()] : null;
        const antenna = bf & 4 ? antsTbl[r.uvarint()] : null;
        const date = bf & 8 ? datesTbl[r.uvarint()] : null;
        const nrMode = bf & 16 ? nrModesTbl[r.uvarint()] || null : null;
        const cCnt = r.u8();
        const carriers: AnatelCarrier[] = [];
        for (let ci = 0; ci < cCnt; ci++) {
          const ctxV = r.uvarint();
          const bwV = r.uvarint();
          const loV = r.uvarint();
          const hiV = r.uvarint();
          const cf = r.u8();
          const rx = cf & 1 ? r.uvarint() / 1000 : null;
          const nmIdx = (cf >> 1) & 0x7f;
          const cNr = nrModesTbl[nmIdx] || null;
          if (keep) {
            carriers.push({
              center_mhz: ctxV / 1000,
              bw_mhz: bwV / 1000,
              low_mhz: loV / 1000,
              high_mhz: hiV / 1000,
              rx_mhz: rx,
              nr_mode: cNr,
            });
          }
        }
        if (keep) {
          allBands.add(bName.toUpperCase());
          const rruInfo = rru ? eqMap.get(rru) || null : null;
          for (const code of [rru, antenna]) {
            if (!code) continue;
            const eq = eqMap.get(code);
            if (eq) {
              if (eq.vendor) allVendors.add(eq.vendor);
              if (eq.massive) hasMassive = true;
            }
          }
          bInfos.push({
            band: bName,
            power_w: powerW,
            rru,
            rru_info: rruInfo,
            antenna,
            date,
            nr_mode: nrMode,
            carriers,
          });
        }
      }

      const sCnt = r.u8();
      const sectors: AnatelSector[] = [];
      for (let si = 0; si < sCnt; si++) {
        const az = r.u16();
        const sf = r.u8();
        const bw = sf & 1 ? r.uvarint() / 10 : null;
        const h = sf & 2 ? r.uvarint() / 10 : null;
        const tilt = sf & 4 ? r.svarint() / 10 : null;
        const gain = sf & 8 ? r.uvarint() / 10 : null;
        const spw = sf & 16 ? r.uvarint() / 10 : null;
        const srru = sf & 32 ? rrusTbl[r.uvarint()] : null;
        const sant = sf & 64 ? antsTbl[r.uvarint()] : null;
        const sbCnt = r.u8();
        const sbands: string[] = [];
        for (let k = 0; k < sbCnt; k++) sbands.push(bandsTbl[r.uvarint()]);
        if (keep) {
          sectors.push({
            azimuth: az,
            beamwidth: bw,
            height_m: h,
            tilt,
            gain_dbi: gain,
            power_w: spw,
            rru: srru,
            antenna: sant,
            bands: sbands,
          });
        }
      }
      if (keep) techs.push({ tech: tCode, bands: bInfos, sectors });
    }

    if (keep) {
      ufsSet.add(uf);
      sidToIdx.set(prevSid, sites.length);
      sites.push({
        station_id: prevSid,
        uf,
        entity,
        city,
        address,
        lat: Number(lat.toFixed(6)),
        lon: Number(lon.toFixed(6)),
        tech_mask: techMask,
        has_massive_mimo: hasMassive,
        bands_text: Array.from(allBands).sort().join(' '),
        vendors_text: Array.from(allVendors).sort().join(','),
        techs,
        is_sei: false,
        sei_upgrade: false,
        sei_upgraded_bands: [],
        indicative_name: '',
        sei_protocol: '',
        sei_date: '',
      });
    }
  }

  // Optional SEIX1\0 trailer (v1/v2)
  let seiCountKept = 0;
  if (r.remaining >= 7) {
    const start = r.pos;
    let match = true;
    for (let i = 0; i < SEI_MAGIC.length; i++) {
      if (r.u8() !== SEI_MAGIC[i]) {
        match = false;
        break;
      }
    }
    if (!match) {
      r.pos = start;
    } else {
      const tVer = r.u8();
      if (tVer === 1 || tVer === 2) {
        const sc = r.uvarint();
        let prevSei = 0;
        for (let i = 0; i < sc; i++) {
          prevSei += r.uvarint();
          const kind = tVer >= 2 ? r.u8() : 1;
          const ind = r.str();
          const proto = r.str();
          const dt = r.str();
          const upBands = tVer >= 2 ? r.str() : '';
          const idx = sidToIdx.get(prevSei);
          if (idx !== undefined) {
            const s = sites[idx];
            s.is_sei = true;
            s.sei_upgrade = kind === 2;
            s.indicative_name = ind;
            s.sei_protocol = proto;
            s.sei_date = dt;
            s.sei_upgraded_bands = upBands
              ? upBands
                  .split(',')
                  .map((x) => x.trim())
                  .filter(Boolean)
              : [];
            seiCountKept++;
          }
        }
      }
    }
  }

  // Build compact SoA pin cache for <2ms viewport clustering & filtering
  onProgress({
    running: true,
    phase: `Saving ${sites.length.toLocaleString()} ERBs locally (IndexedDB)...`,
    progress: 0.78,
    error: '',
  });
  const n = sites.length;
  const stationIds = new Float64Array(n);
  const lats = new Float32Array(n);
  const lons = new Float32Array(n);
  const entityIds = new Uint16Array(n);
  const techMasks = new Uint8Array(n);
  const flags = new Uint8Array(n);
  const bandMasksLo = new Uint32Array(n);
  const bandMasksHi = new Uint32Array(n);
  const cityIds = new Uint16Array(n);

  const entityNames: string[] = [];
  const entityMap = new Map<string, number>();
  const bandNames: string[] = [];
  const bandMap = new Map<string, number>();
  const cities: string[] = [];
  const cityMap = new Map<string, number>();
  const seiLabels: Array<[number, string, string]> = [];

  for (let i = 0; i < n; i++) {
    const s = sites[i];
    stationIds[i] = s.station_id;
    lats[i] = s.lat;
    lons[i] = s.lon;

    let eIdx = entityMap.get(s.entity);
    if (eIdx === undefined) {
      eIdx = entityNames.length;
      entityNames.push(s.entity);
      entityMap.set(s.entity, eIdx);
    }
    entityIds[i] = eIdx;

    const cNorm = foldAccentsLower(s.city || '');
    let cIdx = cityMap.get(cNorm);
    if (cIdx === undefined) {
      cIdx = cities.length;
      cities.push(cNorm);
      cityMap.set(cNorm, cIdx);
    }
    cityIds[i] = cIdx;

    techMasks[i] = s.tech_mask || 0;
    let fl = 0;
    if (s.has_massive_mimo) fl |= FLAG_MASSIVE;
    if (s.is_sei) fl |= FLAG_SEI;
    if (s.sei_upgrade) fl |= FLAG_SEI_UPGRADE;
    flags[i] = fl;

    if (s.bands_text) {
      for (const rawB of s.bands_text.split(' ')) {
        if (!rawB) continue;
        const clean = rawB.replace(/^[NBW]/i, '').toUpperCase();
        let bIdx = bandMap.get(clean);
        if (bIdx === undefined) {
          if (bandNames.length >= 64) continue;
          bIdx = bandNames.length;
          bandNames.push(clean);
          bandMap.set(clean, bIdx);
        }
        if (bIdx < 32) bandMasksLo[i] |= 1 << bIdx;
        else bandMasksHi[i] |= 1 << (bIdx - 32);
      }
    }

    if (s.is_sei && (s.indicative_name || s.sei_protocol)) {
      seiLabels.push([
        s.station_id,
        foldAccentsLower(s.indicative_name || ''),
        (s.sei_protocol || '').toLowerCase(),
      ]);
    }
  }

  const serializedCache: SerializedPinCache = {
    count: n,
    stationIds,
    lats,
    lons,
    entityIds,
    techMasks,
    flags,
    bandMasksLo,
    bandMasksHi,
    entityNames,
    bandNames,
    cities,
    cityIds,
    seiLabels,
  };

  // Persist into IndexedDB in smooth batches
  const db = await openDb();
  await idbClear(db, STORE_SITES);
  const BATCH = 4000;
  for (let i = 0; i < sites.length; i += BATCH) {
    await idbPutBatch(db, STORE_SITES, sites.slice(i, i + BATCH));
    onProgress({
      running: true,
      phase: `Saving locally (${Math.min(sites.length, i + BATCH).toLocaleString()}/${sites.length.toLocaleString()})...`,
      progress: 0.78 + 0.19 * Math.min(1, (i + BATCH) / Math.max(1, sites.length)),
      error: '',
    });
  }
  const meta: LocalAnatelMeta = {
    generatedAt: genAt,
    syncedAt: Math.floor(Date.now() / 1000),
    totalSites: n,
    seiSites: seiCountKept,
    equipmentCount: eqMap.size,
    ufs: Array.from(ufsSet).sort(),
    ufFilter: cleanUf || 'ALL',
    sha256: gotSha || man.sha256 || '',
  };
  await idbPutBatch(db, STORE_PINCACHE, [{ key: 'main', value: serializedCache }]);
  await idbPutBatch(db, STORE_META, [{ key: 'info', value: meta }]);
  db.close();

  const pinCache = new ClientPinCache(serializedCache);
  onProgress({
    running: false,
    phase: `Ready! ${n.toLocaleString()} ERBs (${seiCountKept.toLocaleString()} SEI) saved locally.`,
    progress: 1,
    error: '',
  });
  return { meta, pinCache };
}
