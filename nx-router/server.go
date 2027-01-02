package main

import (
	"compress/gzip"
	"context"
	"crypto/sha256"
	"embed"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"math"
	"mime"
	"net"
	"net/http"
	"net/url"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"nx-router/telegram"
	"nx-router/vowifi"
)

//go:embed all:web
var webFS embed.FS

const version = "2.3.2"

const masked = "••••"

var brUFs = strings.Fields("AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO")

type client struct {
	ws      *wsConn
	tab     string
	visible bool
	out     chan []byte
}

type Server struct {
	store *Store
	modem *Modem
	api   DataModel
	esim  *Esim
	fan   *Fan
	sys   *Suites
	wifi  *Wifi
	sl     *Starlink
	nl     *Netload
	data   *DataDB
	sp     *Speedtest
	anatel  *Anatel
	updater *Updater
	wg      *WireGuard
	ddns    *DDNS
	clat    *ClatService
	diagHub *DiagHub
	beam    *BeamformingService
	tg      *telegram.Service
	vw      *vowifi.Service
	rec     *Sessions
	ubus    *Ubus
	hwHist    *HwHistory
	sleep     *SleepService
	sleepDiag *SleepDiagService

	bootID           func() string
	bootEp           any
	bootAutoApplying atomic.Bool
	bootLastRun      M
	shellBin        string
	tmp             string
	pcap            Runner // fora da fila: uma captura longa nao para o resto
	terms           atomic.Int32
	tlsInfo         TLSInfo
	enforceLanGuard bool
	fwPort          int

	mu      sync.Mutex
	clients map[*client]bool
	last    json.RawMessage
	fails   map[string]*attempts
	wake    chan struct{}
}

type attempts struct {
	n     int
	last  [32]byte
	until time.Time
}

func NewServer(st *Store, m *Modem, api DataModel) (*Server, error) {
	s := &Server{
		store: st, modem: m, api: api, esim: NewEsim(m), fan: NewFan(m, st), sys: NewSuites(m, api, st), wifi: NewWifi(m, api, st),
		sl: NewStarlink(m, api, st), nl: NewNetload(m.sh), bootID: kernelBootID, shellBin: "/bin/sh", tmp: os.TempDir(), pcap: &localShell{bin: "/bin/sh"},
		clients: map[*client]bool{}, fails: map[string]*attempts{}, wake: make(chan struct{}, 1),
	}
	baseDir := filepath.Dir(st.path)
	s.data = NewDataDB(filepath.Join(baseDir, "nx-data.db"))
	s.anatel = NewAnatel()
	s.wg = NewWireGuard(m.sh, st, baseDir)
	s.ddns = NewDDNS(m.sh, baseDir, s.wg.detectWAN)
	s.clat = NewClatService(m.sh, st, func() { s.broadcastState("/api/clat/status") })
	s.diagHub = NewDiagHub(lanIP, beamRecordIDs)
	s.sys.diagHub = s.diagHub
	s.beam = NewBeamforming(s.diagHub, s.beamRatContext)
	s.wg.SetDDNSHooks(s.ddns.DefaultWireGuardDomain, s.ddns.WireGuardSummary)
	s.ddns.onChange = func() { s.broadcastState("/api/ddns") }
	s.sp = NewSpeedtest(s.data, st, m, s.fan, s.lastTelemetryMap)
	s.sp.wg = s.wg
	s.tg = telegram.New(baseDir, s.internal(), func() { s.broadcastState("telegram") })
	s.vw = vowifi.New(baseDir, vowifi.Deps{
		AT: func(cmd string) (string, error) {
			if s.esim.Busy() { // o chip esta em uso: tente mais tarde
				return "", errors.New("chip ocupado")
			}
			return m.atWait(cmd, 20*time.Second)
		},
		LAN:     lanIP,
		IMS:     m.imsOn,
		SetIMS:  m.setIMS,
		Changed: func() { s.broadcastState("vowifi") },
	})
	s.updater = NewUpdater(st, baseDir, m.sh, s.updateBusyReason, s.broadcastState)
	s.ubus = &Ubus{on: s.onUbus}
	s.hwHist = NewHwHistory("/sys", 360)
	s.sleep = NewSleepService(m, s.vw, func() ([]smsItem, error) {
		raw, err := m.smsList(0)
		if err != nil {
			return nil, err
		}
		return parseModemSMS(raw)
	}, func() {
		s.modem.refresh(false, false, true)
		s.poke()
		s.broadcastState("/api/power/sleep")
	})
	s.sleep.fan = s.fan
	s.sleep.modemSh = &localShell{bin: "/bin/sh"}
	s.sleep.phoneLED = setPhoneLED
	s.sleep.phoneLEDEnabled = func() bool { return s.store.S("status_led_phone") == "1" }
	s.clat.paused = s.sleep.InS3
	s.sleep.diagPause = func() int {
		st, err := s.sys.diagStatus()
		if err != nil || !boolean(st["running"]) {
			return 0
		}
		port := 10001
		if p, ok := toFloat(st["port"]); ok && p >= 1024 && p <= 65535 {
			port = int(p)
		}
		_, _ = s.sys.setDiag(false, port)
		return port
	}
	s.sleep.diagResume = func(port int) {
		if port >= 1024 && port <= 65535 {
			_, _ = s.sys.setDiag(true, port)
		}
	}
	s.sleep.onPreS3 = func() {
		if s.clat != nil {
			s.clat.PrepareForSleep()
		}
	}
	s.sleep.onPDNBack = func() {
		if s.clat != nil {
			go s.clat.Reconcile(context.Background())
		}
	}
	s.sleep.onWake = func(rec SleepRecord) {
		if s.tg == nil || rec.WakeReason == "telegram" {
			return
		}
		dur := fmt.Sprintf("%.0f s", rec.DurationSec)
		if rec.DurationSec >= 60 {
			dur = fmt.Sprintf("%dm %02ds", int(rec.DurationSec)/60, int(rec.DurationSec)%60)
		}
		reason := WakeReasonLabel(rec.WakeReason)
		pt := fmt.Sprintf("NX620v acordou (%s · %s · motivo: %s · PDN em %.1f s).", rec.LevelLabel, dur, reason, rec.PdnSec)
		en := fmt.Sprintf("NX620v woke up (%s · %s · trigger: %s · PDN in %.1f s).", rec.LevelLabel, dur, reason, rec.PdnSec)
		s.tg.Notify(pt, en)
	}
	s.sleepDiag = NewSleepDiagService(s.sleep, m.sh, func() M {
		clatOn := false
		if s.clat != nil {
			clatOn = boolean(s.clat.Status()["active"])
		}
		wgOn := false
		if s.wg != nil {
			wgOn = boolean(s.wg.Status()["active"])
		}
		fanSum := ""
		if s.fan != nil {
			fs := s.fan.Status()
			fanSum = fmt.Sprintf("%s (gear %v)", str(fs["mode"]), fs["gear"])
		}
		return M{"clat_active": clatOn, "wg_active": wgOn, "fan_summary": fanSum}
	}, func() {
		s.broadcastState("/api/power/sleep/diag")
	})
	s.sys.restartUbus = s.ubus.Restart
	s.wifi.pending = func() bool {
		return boolean(s.rebootPrompt()["pending"]) || s.bootAutoApplying.Load() || s.bootWifi160Skipped() ||
			(s.sleep != nil && s.sleep.IsSleepingOrTransitioning())
	}
	var err error
	s.rec, err = NewSessions(filepath.Join(s.tmp, "nx-router-sessions"))
	return s, err
}

// Close devolve ao firmware o que o painel controlava.
func (s *Server) Close() {
	s.vw.Close()
	s.ubus.Stop()
	s.rec.Stop()
	if s.clat != nil {
		s.clat.Stop()
	}
	if s.sleep != nil {
		s.sleep.Close()
	}
	if s.beam != nil {
		s.beam.Close()
	}
	if s.diagHub != nil {
		s.diagHub.Close()
	}
	if s.wg != nil {
		s.wg.Stop()
	}
	s.fan.release()
	if s.data != nil {
		s.data.Close()
	}
	if s.store.S("status_led_phone") == "1" {
		setPhoneLED(false)
	}
	if s.fwPort > 0 && s.modem != nil && s.modem.sh != nil {
		removeLANFirewall(s.modem.sh, s.fwPort)
	}
}

func (s *Server) beamRatContext() BeamRatContext {
	tel := s.lastTelemetryMap()
	if len(tel) == 0 {
		return BeamRatContext{}
	}
	badge := strings.ToUpper(str(tel["tech_badge"]))
	ca, _ := tel["ca"].(M)
	isEndc := boolean(ca["is_endc"])
	nrCnt := 0
	if n, ok := toFloat(ca["nr_count"]); ok {
		nrCnt = int(n)
	}
	rat := -1
	if r, ok := toFloat(tel["rat_active"]); ok {
		rat = int(r)
	}
	var scsKhz, pci, arfcn int
	if srv, ok := tel["serving"].(M); ok {
		if v, ok := toFloat(srv["scs_khz"]); ok && v > 0 {
			scsKhz = int(v)
		}
		if v, ok := toFloat(srv["pci"]); ok && v >= 0 {
			pci = int(v)
		}
		if v, ok := toFloat(srv["arfcn"]); ok && v > 0 {
			arfcn = int(v)
		}
	}
	switch {
	case isEndc || strings.Contains(badge, "NSA") || strings.Contains(badge, "EN-DC"):
		return BeamRatContext{Mode: "5g_nsa", HasNR: nrCnt > 0, IsNSA: true, SCSKhz: scsKhz, PCI: pci, ARFCN: arfcn}
	case rat == 11 || strings.Contains(badge, "5G") || nrCnt > 0:
		return BeamRatContext{Mode: "5g_sa", HasNR: true, SCSKhz: scsKhz, PCI: pci, ARFCN: arfcn}
	case rat == 7 || strings.Contains(badge, "4G") || strings.Contains(badge, "LTE"):
		return BeamRatContext{Mode: "4g", HasNR: false, Is4G: true, SCSKhz: scsKhz, PCI: pci, ARFCN: arfcn}
	case in(rat, 2, 4, 5, 6) || strings.Contains(badge, "3G") || strings.Contains(badge, "UMTS") || strings.Contains(badge, "HSPA"):
		return BeamRatContext{Mode: "3g", HasNR: false, SCSKhz: scsKhz, PCI: pci, ARFCN: arfcn}
	default:
		return BeamRatContext{Mode: "other", HasNR: nrCnt > 0, SCSKhz: scsKhz, PCI: pci, ARFCN: arfcn}
	}
}

func (s *Server) lastTelemetryMap() M {
	s.mu.Lock()
	raw := s.last
	s.mu.Unlock()
	out := M{}
	if len(raw) > 0 {
		_ = json.Unmarshal(raw, &out)
	}
	return out
}

func toJSON(v any) []byte {
	b, err := json.Marshal(v)
	if err != nil {
		log.Print("json: ", err)
		return []byte("null")
	}
	return b
}

func reply(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(code)
	w.Write(toJSON(v))
}

func fail(w http.ResponseWriter, code int, msg string) { reply(w, code, M{"detail": msg}) }

func failErr(w http.ResponseWriter, err error) {
	var b badRequest
	if errors.As(err, &b) {
		fail(w, http.StatusBadRequest, err.Error())
		return
	}
	fail(w, http.StatusBadGateway, err.Error())
}

// --- PIN ---

type pinResult int

const (
	pinOK pinResult = iota
	pinWrong
	pinBlocked
)

const (
	maxFails  = 8
	blockTime = time.Minute
)

type internalKey struct{}

// internal atende o proprio painel (o bot do Telegram) sem PIN. A marca vive no contexto, que nenhum pedido da rede alcanca.
func (s *Server) internal() http.Handler {
	h := sync.OnceValue(s.mux)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		h().ServeHTTP(w, r.WithContext(context.WithValue(r.Context(), internalKey{}, true)))
	})
}

func (s *Server) checkPin(r *http.Request) pinResult {
	c := s.store.Get()
	if !c.HasPIN() || r.Context().Value(internalKey{}) != nil {
		return pinOK
	}
	host, _, _ := net.SplitHostPort(r.RemoteAddr)
	got := r.Header.Get("X-UI-Pin")
	if got == "" {
		got = r.URL.Query().Get("pin")
	}
	got = strings.TrimSpace(got)
	s.mu.Lock()
	defer s.mu.Unlock()
	a := s.fails[host]
	now := time.Now()
	if a != nil && now.Before(a.until) {
		return pinBlocked
	}
	if got != "" && verifyConfigPIN(c, got) {
		delete(s.fails, host)
		return pinOK
	}
	g := sha256.Sum256([]byte(got))
	if got != "" { // abrir a pagina sem PIN nao conta como tentativa
		if a == nil {
			if len(s.fails) > 256 {
				clear(s.fails)
			}
			a = &attempts{}
			s.fails[host] = a
		}
		if g == a.last { // a pagina repete o mesmo PIN antigo em varios pedidos
			return pinWrong
		}
		a.last = g
		if a.n++; a.n >= maxFails {
			a.n, a.until = 0, now.Add(blockTime)
			log.Print("PIN incorreto repetido; bloqueado por 1 min: ", host)
		}
	}
	return pinWrong
}

func (s *Server) guard(h http.HandlerFunc) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		switch s.checkPin(r) {
		case pinOK:
			h(w, r)
		case pinBlocked:
			w.Header().Set("Retry-After", "60")
			fail(w, http.StatusTooManyRequests, "Muitas tentativas de PIN. Aguarde 1 minuto.")
		default:
			fail(w, http.StatusUnauthorized, "PIN incorreto ou ausente.")
		}
	}
}

func sameOrigin(r *http.Request) bool {
	o := r.Header.Get("Origin")
	if o == "" {
		return true
	}
	u, err := url.Parse(o)
	return err == nil && strings.EqualFold(u.Host, r.Host)
}

// --- Rotas ---

func body(r *http.Request, v any) error {
	if err := json.NewDecoder(r.Body).Decode(v); err != nil {
		return badRequest("Pedido inválido.")
	}
	return nil
}

func (s *Server) mux() *http.ServeMux {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, r *http.Request) {
		if isLoopbackAddr(r.RemoteAddr) && s.esim.Busy() {
			w.Header().Set("X-NX-Esim-Busy", "1")
		}
		io.WriteString(w, "nx-router ok\n")
	})
	mux.HandleFunc("GET /api/auth/check", func(w http.ResponseWriter, r *http.Request) {
		c := s.store.Get()
		hasPin := c.HasPIN()
		reply(w, 200, M{
			"pin_required":      hasPin,
			"authorized":        s.checkPin(r) == pinOK,
			"pin_setup_pending": !hasPin && !c.PINSetupDone,
		})
	})
	mux.HandleFunc("GET /api/tls/info", func(w http.ResponseWriter, r *http.Request) {
		reply(w, 200, s.tlsPayload())
	})
	mux.HandleFunc("GET /api/tls/cert.pem", func(w http.ResponseWriter, r *http.Request) {
		if !s.tlsInfo.Enabled || len(s.tlsInfo.CertPEM) == 0 {
			fail(w, http.StatusNotFound, "Certificado TLS indisponível.")
			return
		}
		attach(w, "application/x-pem-file", "nx-router-cert.pem")
		w.Write(s.tlsInfo.CertPEM)
	})
	api := func(p string, h http.HandlerFunc) { mux.HandleFunc(p, s.guard(h)) }
	api("GET /api/bootstrap", s.bootstrap)
	api("POST /api/settings", s.settings)
	api("GET /api/telemetry", s.telemetry)
	api("GET /api/rf/calc", rfCalc)
	api("POST /api/eng/at", s.engAT)
	api("POST /api/eng/esbp", s.engESBP)
	s.routes(mux)
	api("GET /api/updater/status", func(w http.ResponseWriter, r *http.Request) {
		reply(w, 200, s.updater.Status())
	})
	api("POST /api/updater/check", func(w http.ResponseWriter, r *http.Request) {
		st, err := s.updater.Check(r.Context())
		if err != nil {
			reply(w, 200, st)
			return
		}
		reply(w, 200, st)
	})
	api("POST /api/updater/settings", func(w http.ResponseWriter, r *http.Request) {
		var q struct {
			AutoUpdate *bool `json:"auto_update"`
		}
		if err := body(r, &q); err != nil {
			failErr(w, err)
			return
		}
		if q.AutoUpdate == nil {
			fail(w, http.StatusBadRequest, "Campo auto_update obrigatório.")
			return
		}
		st, err := s.updater.SetAutoUpdate(*q.AutoUpdate)
		if err != nil {
			failErr(w, err)
			return
		}
		reply(w, 200, st)
	})
	api("POST /api/updater/apply", func(w http.ResponseWriter, r *http.Request) {
		st, err := s.updater.Apply(r.Context())
		if err != nil {
			failErr(w, err)
			return
		}
		reply(w, 200, st)
	})
	api("POST /api/updater/rollback", func(w http.ResponseWriter, r *http.Request) {
		st, err := s.updater.Rollback()
		if err != nil {
			failErr(w, err)
			return
		}
		reply(w, 200, st)
	})
	api("GET /api/acs/status", func(w http.ResponseWriter, r *http.Request) {
		reply(w, 200, s.acsStatus())
	})
	api("POST /api/acs/parse-ticket", s.acsParseTicket)
	api("POST /api/acs/enroll", s.acsEnroll)
	api("POST /api/acs/revoke", s.acsRevoke)
	api("POST /api/acs/settings", s.acsSettings)
	api("POST /api/acs/sync-lan-ip", s.acsSyncLanIP)
	api("GET /api/app/update-check", func(w http.ResponseWriter, r *http.Request) {
		st := s.updater.Status()
		if r.URL.Query().Get("force") == "true" {
			st, _ = s.updater.Check(r.Context())
		}
		reply(w, 200, M{
			"current_version": st.CurrentVersion, "latest_version": st.LatestVersion, "tag_name": st.TagName,
			"has_update": st.UpdateAvailable, "release_url": st.ReleaseURL, "release_notes": st.ReleaseNotes,
			"published_at": st.PublishedAt, "apk_asset": nil, "checked_at": st.LastCheckedAt, "error": st.Error,
			"auto_update": st.AutoUpdate, "has_rollback": st.HasRollback,
		})
	})
	api("/api/", func(w http.ResponseWriter, r *http.Request) {
		fail(w, http.StatusNotImplemented, "Esta função não existe na versão que roda no roteador. Use o painel do PC.")
	})
	mux.HandleFunc("GET /ws/telemetry", s.wsTelemetry)
	mux.HandleFunc("GET /ws/terminal", s.wsTerminal)
	mux.HandleFunc("GET /static/", func(w http.ResponseWriter, r *http.Request) {
		serveAsset(w, r, strings.TrimPrefix(r.URL.Path, "/static/"))
	})
	mux.HandleFunc("GET /{$}", func(w http.ResponseWriter, r *http.Request) { serveAsset(w, r, "index.html") })
	mux.HandleFunc("GET /enroll", func(w http.ResponseWriter, r *http.Request) { serveAsset(w, r, "index.html") })
	mux.HandleFunc("GET /favicon.ico", func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(http.StatusNoContent) })
	return mux
}

func (s *Server) Handler() http.Handler {
	mux := s.mux()
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if s.enforceLanGuard {
			blockedMgmt := ""
			if s.store != nil {
				blockedMgmt = s.store.S("acs_mgmt_ip")
			}
			if !isAllowedLanClient(r.RemoteAddr, blockedMgmt) {
				fail(w, http.StatusForbidden, "Acesso permitido apenas na rede local (LAN).")
				return
			}
			if !allowedHostHeader(r.Host) {
				fail(w, http.StatusForbidden, "Cabeçalho Host não permitido.")
				return
			}
		}
		h := w.Header()
		h.Set("X-Content-Type-Options", "nosniff")
		h.Set("X-Frame-Options", "DENY")
		h.Set("Referrer-Policy", "strict-origin-when-cross-origin")
		if r.TLS == nil && s.tlsInfo.Enabled && s.store.S("tls_force_https") == "1" && !isLoopbackAddr(r.RemoteAddr) &&
			r.URL.Path != "/healthz" && r.URL.Path != "/api/tls/cert.pem" && r.URL.Path != "/api/tls/info" {
			target := "https://" + r.Host + r.URL.RequestURI()
			http.Redirect(w, r, target, http.StatusTemporaryRedirect)
			return
		}
		if !sameOrigin(r) {
			fail(w, http.StatusForbidden, "Origem não permitida.")
			return
		}
		if r.URL.Path == "/api/speedtest/lan/ul" {
			r.Body = http.MaxBytesReader(w, r.Body, 32<<20)
		} else {
			r.Body = http.MaxBytesReader(w, r.Body, 64<<10)
		}
		mux.ServeHTTP(w, r)
	})
}

func serveAsset(w http.ResponseWriter, r *http.Request, name string) {
	name = path.Join("web", path.Clean("/"+name))
	h := w.Header()
	h.Set("Content-Type", mimeType(name))
	h.Set("Cache-Control", "no-cache")
	if strings.HasPrefix(name, "web/assets/") { // nome traz o hash do conteudo
		h.Set("Cache-Control", "public, max-age=31536000, immutable")
	}
	if b, err := webFS.ReadFile(name); err == nil {
		w.Write(b)
		return
	}
	f, err := webFS.Open(name + ".gz")
	if err != nil {
		h.Set("Cache-Control", "no-store")
		fail(w, http.StatusNotFound, "Não encontrado.")
		return
	}
	defer f.Close()
	h.Set("Vary", "Accept-Encoding")
	if strings.Contains(r.Header.Get("Accept-Encoding"), "gzip") {
		h.Set("Content-Encoding", "gzip")
		io.Copy(w, f)
		return
	}
	if z, err := gzip.NewReader(f); err == nil {
		io.Copy(w, z)
	}
}

func mimeType(name string) string {
	switch path.Ext(name) { // o roteador nao tem /etc/mime.types
	case ".js", ".mjs":
		return "text/javascript; charset=utf-8"
	case ".html":
		return "text/html; charset=utf-8"
	case ".css":
		return "text/css; charset=utf-8"
	case ".woff2":
		return "font/woff2"
	case ".woff":
		return "font/woff"
	}
	if t := mime.TypeByExtension(path.Ext(name)); t != "" {
		return t
	}
	return "application/octet-stream"
}

func (s *Server) tlsPayload() M {
	return M{
		"enabled":            s.tlsInfo.Enabled,
		"force_https":        s.store.S("tls_force_https") == "1",
		"sha256_fingerprint": s.tlsInfo.Fingerprint,
		"spki_sha256_b64":    s.tlsInfo.SPKIPinB64,
		"sans":               s.tlsInfo.SANs,
		"not_after":          s.tlsInfo.NotAfter,
	}
}

func (s *Server) settingsSnapshot() M {
	c := s.store.Get()
	pass, pin := "", ""
	if c.Pass != "" {
		pass = masked
	}
	if c.HasPIN() {
		pin = masked
	}
	return M{
		"router_host": "127.0.0.1", "admin_pass": pass, "user_pass": "", "ui_pin": pin,
		"poll_interval_sec": strconv.FormatFloat(c.Poll, 'f', -1, 64), "antenna_lat": c.Lat, "antenna_lon": c.Lon,
		"status_led_phone": s.store.S("status_led_phone"),
		"tls_force_https":  s.store.S("tls_force_https"),
	}
}

func (s *Server) updateBusyReason() string {
	if s.esim != nil && s.esim.Busy() {
		return "operação de eSIM em andamento"
	}
	if s.tg != nil && s.tg.Busy() {
		return "mudança de rede pelo Telegram em andamento"
	}
	if s.sp != nil && s.sp.IsRunning() {
		return "Speedtest em andamento"
	}
	if s.vw != nil && s.vw.Busy() {
		return "chamada por VoWiFi em andamento"
	}
	if s.nl != nil {
		if st, err := s.nl.Status(); err == nil && boolean(st["running"]) {
			return "NetLoad em andamento"
		}
	}
	return ""
}

func (s *Server) broadcastState(reason string) {
	c := s.store.Get()
	var upd any
	if s.updater != nil {
		upd = s.updater.Status()
	}
	var states M
	if s.fan != nil && s.sl != nil {
		states = s.states()
	}
	var sessions any
	if s.rec != nil {
		sessions = s.rec.List(100, 0)
	}
	msg := toJSON(M{
		"type":              "state_sync",
		"reason":            reason,
		"ts":                unixNow(time.Now()),
		"states":            states,
		"presets":           c.Presets,
		"sessions":          sessions,
		"settings":          s.settingsSnapshot(),
		"pin_required":      c.HasPIN(),
		"pin_setup_pending": !c.HasPIN() && !c.PINSetupDone,
		"tls":               s.tlsPayload(),
		"updater":           upd,
		"acs":               s.acsStatus(),
	})
	s.mu.Lock()
	defer s.mu.Unlock()
	for cl := range s.clients {
		select {
		case cl.out <- msg:
		default:
		}
	}
}

func (s *Server) bootstrap(w http.ResponseWriter, r *http.Request) {
	c := s.store.Get()
	o := s.states()
	s.mu.Lock()
	last := s.last
	s.mu.Unlock()
	if last == nil {
		last = json.RawMessage("{}")
	}
	page := M{
		"version":           version,
		"pin_required":      c.HasPIN(),
		"pin_setup_pending": !c.HasPIN() && !c.PINSetupDone,
		"tls":               s.tlsPayload(),
		"updater":           s.updater.Status(),
		"acs":               s.acsStatus(),
		"settings":          s.settingsSnapshot(),
		"supported_bands":   M{"umts": supportedUMTS, "lte": supportedLTE, "nr": supportedNR},
		"ufs":               brUFs, "presets": c.Presets, "fan": s.fan.Status(), "starlink_passes": s.sl.Passes(),
		"anatel":      M{"total_sites": 0, "ufs": []M{}},
		"anatel_sync": M{"running": false, "phase": "idle", "progress": 0},
		"sessions":    s.rec.List(100, 0), "telemetry": last,
	}
	for k, v := range page {
		o[k] = v
	}
	reply(w, 200, o)
}

func (s *Server) settings(w http.ResponseWriter, r *http.Request) {
	var q struct {
		PIN            *string  `json:"ui_pin"`
		PINSetupDone   *bool    `json:"pin_setup_done"`
		Pass           *string  `json:"admin_pass"`
		Lat            *string  `json:"antenna_lat"`
		Lon            *string  `json:"antenna_lon"`
		Poll           *float64 `json:"poll_interval_sec"`
		StatusLedPhone *bool    `json:"status_led_phone"`
		TLSForceHTTPS  *bool    `json:"tls_force_https"`
	}
	err := body(r, &q)
	coord := func(v *string, name string, lim float64) {
		if v == nil || err != nil {
			return
		}
		if *v = strings.TrimSpace(*v); *v == "" {
			return
		}
		f, e := strconv.ParseFloat(*v, 64)
		if e != nil || math.IsNaN(f) || math.Abs(f) > lim {
			err = badRequest(name + " inválida.")
		}
	}
	coord(q.Lat, "Latitude", 90)
	coord(q.Lon, "Longitude", 180)
	var newPinHash *string
	if err == nil && q.PIN != nil && *q.PIN != masked {
		rawPin := strings.TrimSpace(*q.PIN)
		if rawPin == "" {
			empty := ""
			newPinHash = &empty
		} else {
			var checked, hashed string
			if checked, err = checkPIN(rawPin); err == nil {
				hashed, err = hashPIN(checked)
			}
			if err == nil {
				newPinHash = &hashed
			}
		}
	}
	if err == nil {
		err = s.store.Update(func(c *Config) {
			if newPinHash != nil {
				c.PIN = ""
				c.PINHash = *newPinHash
				c.PINSetupDone = true
			}
			if q.PINSetupDone != nil && *q.PINSetupDone {
				c.PINSetupDone = true
			}
			if q.Pass != nil && *q.Pass != "" && *q.Pass != masked {
				c.Pass = *q.Pass
			}
			if q.Lat != nil {
				c.Lat = *q.Lat
			}
			if q.Lon != nil {
				c.Lon = *q.Lon
			}
			if q.Poll != nil {
				c.Poll = max(2, min(15, *q.Poll))
			}
			if q.StatusLedPhone != nil {
				v := bit(*q.StatusLedPhone)
				if v == defaults["status_led_phone"] {
					delete(c.State, "status_led_phone")
				} else {
					c.State["status_led_phone"] = v
				}
			}
			if q.TLSForceHTTPS != nil {
				v := bit(*q.TLSForceHTTPS)
				if v == defaults["tls_force_https"] {
					delete(c.State, "tls_force_https")
				} else {
					c.State["tls_force_https"] = v
				}
			}
		})
	}
	if err != nil {
		failErr(w, err)
		return
	}
	if q.StatusLedPhone != nil {
		setPhoneLED(*q.StatusLedPhone)
	}
	s.broadcastState("settings")
	reply(w, 200, M{"ok": true, "settings": s.settingsSnapshot(), "tls": s.tlsPayload()})
}

func (s *Server) engAT(w http.ResponseWriter, r *http.Request) {
	var q struct {
		Cmd string `json:"cmd"`
		Raw bool   `json:"via_mobile_cli"`
	}
	err := body(r, &q)
	var out string
	if err == nil {
		out, err = s.modem.AT(q.Cmd, 20*time.Second, q.Raw)
	}
	if err != nil {
		failErr(w, err)
		return
	}
	reply(w, 200, M{"cmd": q.Cmd, "output": out})
}

var reNotName = regexp.MustCompile(`[^A-Za-z0-9_]`)

func (s *Server) engESBP(w http.ResponseWriter, r *http.Request) {
	q := struct {
		Action string  `json:"action"`
		Name   string  `json:"name"`
		Value  *string `json:"value"`
	}{Action: "get"}
	err := body(r, &q)
	name := reNotName.ReplaceAllString(q.Name, "")
	cmd := `AT+ESBP=8,"` + name + `"`
	switch act := strings.ToLower(strings.TrimSpace(q.Action)); {
	case err != nil:
	case act != "get" && act != "set":
		err = badRequest("Ação ESBP inválida (use 'get' ou 'set').")
	case name == "":
		err = badRequest("Nome de flag SBP inválido.")
	case act == "set":
		v := ""
		if q.Value != nil {
			v = strings.TrimSpace(*q.Value)
		}
		if !reInt.MatchString(v) {
			err = badRequest("Valor ESBP inválido (esperado inteiro).")
		}
		cmd = `AT+ESBP=6,"` + name + `",` + v
	}
	var out string
	if err == nil {
		out, err = s.modem.AT(cmd, 12*time.Second, false)
	}
	if err != nil {
		failErr(w, err)
		return
	}
	reply(w, 200, M{"output": out})
}

func rfCalc(w http.ResponseWriter, r *http.Request) {
	ch, err := strconv.Atoi(r.URL.Query().Get("channel"))
	if err != nil {
		fail(w, http.StatusBadRequest, "Canal inválido.")
		return
	}
	o := M{"channel": ch, "umts": nil, "lte": nil, "nr": nil}
	if b, n, f, ok := uarfcnInfo(ch); ok {
		o["umts"] = M{"band": b, "name": n, "freq_mhz": f}
	}
	if b, f := earfcnInfo(ch); b != nil {
		o["lte"] = M{"band": b.band, "name": b.name, "duplex": b.duplex, "freq_mhz": f}
	}
	if f, n, ok := nrarfcnBands(ch); ok {
		o["nr"] = M{"freq_mhz": f, "bands": n}
	}
	reply(w, 200, o)
}

// --- Telemetria ---

func (s *Server) collect(sc Scope) (json.RawMessage, error) {
	return s.collectWithOpts(sc, true)
}

func (s *Server) collectWithOpts(sc Scope, needPayload bool) (json.RawMessage, error) {
	tel, err := s.modem.Collect(sc)
	if err != nil {
		return nil, err
	}
	tel["fan"] = s.fan.evaluate(tel["fan"].(M))
	s.sl.Process(tel)
	if !needPayload {
		// Sem clientes WS nem gravacao: evita serializacao JSON desnecessaria.
		return nil, nil
	}
	for k, v := range s.states() {
		tel[k] = v
	}
	run, _ := s.ubus.State()
	est := []M{}
	if pwr, ok := tel["power"].(M); ok && s.hwHist != nil {
		tel["power"] = s.hwHist.EnrichPower(pwr)
	}
	if s.hwHist != nil {
		var w5c *float64
		if wl, ok := tel["wifi_live"].(M); ok {
			if r5, ok := wl["rai0"].(M); ok {
				if v, ok := toFloat(r5["temp_c"]); ok {
					w5c = fPtr(v)
				}
			}
		}
		var rpm *int
		if fn, ok := tel["fan"].(M); ok {
			if v, ok := fn["rpm"].(int); ok && v >= 0 {
				rpm = iPtr(v)
			} else if f, ok := toFloat(fn["rpm"]); ok && f >= 0 {
				rpm = iPtr(int(f))
			}
		}
		s.hwHist.SampleSysfs(w5c, rpm)
	}
	if s.beam != nil {
		nrPusch, nrPucch, nrPl := s.beam.TxPowersByTech("NR")
		ltePusch, ltePucch, ltePl := s.beam.TxPowersByTech("LTE")
		umtsTx, umtsDpcch, _ := s.beam.TxPowersByTech("UMTS")
		if nrPl == nil {
			nrPl = s.beam.PathLossByTech("NR")
		}
		if ltePl == nil {
			ltePl = s.beam.PathLossByTech("LTE")
		}

		if ca, ok := tel["ca"].(M); ok {
			refTech := str(ca["rf_tech"])
			var refData, refCtrl *float64
			var refPl *int
			switch refTech {
			case "NR":
				refData, refCtrl, refPl = nrPusch, nrPucch, nrPl
			case "LTE":
				refData, refCtrl, refPl = ltePusch, ltePucch, ltePl
			case "UMTS":
				refData, refCtrl = umtsTx, umtsDpcch
			}
			if refData != nil {
				ca["pusch_tx_pwr"] = math.Round(*refData*10) / 10
			}
			if refCtrl != nil {
				ca["pucch_tx_pwr"] = math.Round(*refCtrl*10) / 10
			}
			if refPl != nil {
				ca["path_loss_db"] = *refPl
			}
			if cs, ok := ca["carriers"].([]M); ok {
				for _, c := range cs {
					if !boolean(c["is_pcc"]) {
						continue
					}
					var dP, cP *float64
					switch str(c["tech"]) {
					case "NR":
						dP, cP = nrPusch, nrPucch
					case "LTE":
						dP, cP = ltePusch, ltePucch
					case "UMTS":
						dP, cP = umtsTx, umtsDpcch
					}
					if dP != nil {
						c["pusch_tx_pwr"] = math.Round(*dP*10) / 10
					}
					if cP != nil {
						c["pucch_tx_pwr"] = math.Round(*cP*10) / 10
					}
				}
			}
		}
		if cells, ok := tel["cells"].([]M); ok {
			for _, c := range cells {
				if !boolean(c["is_serving"]) || boolean(c["is_scc"]) {
					continue
				}
				rn := strings.ToUpper(str(c["rat_name"]))
				var dP, cP *float64
				switch {
				case strings.Contains(rn, "5G") || strings.Contains(rn, "NR"):
					dP, cP = nrPusch, nrPucch
				case strings.Contains(rn, "4G") || strings.Contains(rn, "LTE"):
					dP, cP = ltePusch, ltePucch
				case strings.Contains(rn, "3G") || strings.Contains(rn, "WCDMA") || strings.Contains(rn, "UMTS") || strings.Contains(rn, "HSPA"):
					dP, cP = umtsTx, umtsDpcch
				}
				if dP != nil {
					c["pusch_tx_pwr"] = math.Round(*dP*10) / 10
				}
				if cP != nil {
					c["pucch_tx_pwr"] = math.Round(*cP*10) / 10
				}
				var cPl *int
				switch {
				case strings.Contains(rn, "5G") || strings.Contains(rn, "NR"):
					cPl = nrPl
				case strings.Contains(rn, "4G") || strings.Contains(rn, "LTE"):
					cPl = ltePl
				}
				if cPl != nil {
					c["path_loss_db"] = *cPl
				}
			}
		}
		if srv, ok := tel["serving"].(M); ok {
			rn := strings.ToUpper(str(srv["rat_name"]))
			var sPl *int
			switch {
			case strings.Contains(rn, "5G") || strings.Contains(rn, "NR"):
				sPl = nrPl
			case strings.Contains(rn, "4G") || strings.Contains(rn, "LTE"):
				sPl = ltePl
			}
			if sPl != nil {
				srv["path_loss_db"] = *sPl
				if ex, ok := tel["extra_rf"].(M); ok {
					ex["path_loss_db"] = *sPl
				}
			}
		}
		if ta := s.beam.TimingAdvance(); ta != nil {
			if srv, ok := tel["serving"].(M); ok {
				srv["timing_advance"] = ta.Value
				srv["ta_distance_m"] = ta.DistanceM
				srv["ta_source"] = ta.Source
				srv["ta_tech"] = ta.Tech
				if ta.SCSKhz > 0 {
					srv["ta_scs_khz"] = ta.SCSKhz
				}
				srv["ta_updated_at"] = ta.UpdatedAt
			}
			if ex, ok := tel["extra_rf"].(M); ok {
				ex["timing_advance"] = ta.Value
				ex["ta_distance_m"] = ta.DistanceM
				ex["ta_source"] = ta.Source
			}
		}
	}
	tel["ubus_running"], tel["estimated_towers"] = run, est
	if err := s.rec.Add(tel); err != nil {
		log.Print("gravação: ", err)
	}
	b := json.RawMessage(toJSON(tel))
	s.mu.Lock()
	s.last = b
	s.mu.Unlock()
	return b, nil
}

func (s *Server) telemetry(w http.ResponseWriter, r *http.Request) {
	fresh := r.URL.Query().Get("fresh") == "true"
	s.mu.Lock()
	last := s.last
	s.mu.Unlock()
	if s.sleep != nil && s.sleep.InS3() && last != nil {
		reply(w, 200, last)
		return
	}
	if fresh || last == nil {
		var err error
		last, err = s.collect(Scope{AT: true, CA: true, Bands: fresh, Overview: fresh, Mimo: fresh, Wifi: true, Thermals: true, Throttling: true, SysNet: true})
		if err != nil {
			fail(w, http.StatusServiceUnavailable, err.Error())
			return
		}
	}
	reply(w, 200, last)
}

func (s *Server) visibleTabs() map[string]bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	t := map[string]bool{}
	for c := range s.clients {
		if c.visible {
			t[c.tab] = true
		}
	}
	return t
}

func (s *Server) broadcast(msg []byte, tabs ...string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	for c := range s.clients {
		if c.visible && (len(tabs) == 0 || slices.Contains(tabs, c.tab)) {
			select {
			case c.out <- msg:
			default: // cliente lento: perde este quadro, recebe o proximo
			}
		}
	}
}

func (s *Server) poke() {
	select {
	case s.wake <- struct{}{}:
	default:
	}
}

// need resume o que esta em uso, com ou sem pagina aberta.
type need struct {
	tabs               map[string]bool
	rec, starlink, fan bool
	busy               bool // eSIM em operacao: nao intercala comandos AT
}

func (n need) any(names ...string) bool {
	return slices.ContainsFunc(names, func(x string) bool { return n.tabs[x] })
}

func (m *Modem) plan(n need, now float64) Scope {
	m.mu.Lock()
	defer m.mu.Unlock()
	due := func(last, every float64) bool { return last == 0 || now-last >= every }
	open, live := len(n.tabs) > 0, n.any("live")
	cadence := 15.0
	if live {
		cadence = 5
	}
	at := !n.busy && (n.starlink || ((n.rec || n.any("live", "starlink", "radio", "anatel", "speedtest")) && due(m.lastAT, cadence)))
	return Scope{
		AT: at, CA: at && !n.starlink && (n.rec || n.any("live", "speedtest")),
		Bands:      !n.busy && n.any("radio") && (len(m.bands) == 0 || due(m.lastBands, 60)),
		Overview:   !n.busy && !n.starlink && live && due(m.lastOverview, 60),
		Mimo:       !n.busy && !n.starlink && n.any("mimo") && due(m.lastMimo, 30),
		Wifi:       (n.fan || n.any("live", "wifi", "speedtest")) && due(m.lastWifi, 10),
		Thermals:   n.fan || n.rec || n.any("live", "hardware", "wifi", "speedtest"),
		Throttling: open && due(m.lastTh, 10), SysNet: open || n.rec || n.starlink,
	}
}

// Loop so consulta o roteador com pagina visivel, gravacao, Starlink ou ventoinha sob controle do painel.
func (s *Server) Loop(stop <-chan struct{}) {
	if s.hwHist != nil {
		s.hwHist.SampleSysfs(nil, nil)
		go func() {
			t := time.NewTicker(5 * time.Second)
			defer t.Stop()
			for {
				select {
				case <-stop:
					return
				case <-t.C:
					if s.sleep != nil && s.sleep.InS3() {
						continue
					}
					var w5c *float64
					var rpm *int
					if last := s.lastTelemetryMap(); len(last) > 0 {
						if wl, ok := last["wifi_live"].(map[string]any); ok {
							if r5, ok := wl["rai0"].(map[string]any); ok {
								if v, ok := toFloat(r5["temp_c"]); ok {
									w5c = fPtr(v)
								}
							}
						}
						if fn, ok := last["fan"].(map[string]any); ok {
							if v, ok := toFloat(fn["rpm"]); ok && v >= 0 {
								rpm = iPtr(int(v))
							}
						}
					}
					s.hwHist.SampleSysfs(w5c, rpm)
				}
			}
		}()
	}
	for {
		if s.sleep != nil && s.sleep.InS3() {
			select {
			case <-stop:
				return
			case <-s.wake:
			case <-time.After(time.Second):
			}
			continue
		}
		n := need{tabs: s.visibleTabs(), rec: s.rec.Recording() != nil, starlink: s.sl.Active(), fan: s.fan.On(), busy: s.esim.Busy()}
		s.ubus.Need(n.starlink || n.any("eng"))
		var next <-chan time.Time
		switch {
		case len(n.tabs) > 0 || n.rec || n.starlink || n.fan:
			wait := time.Duration(s.store.Get().Poll * float64(time.Second))
			if n.starlink {
				wait = 2 * time.Second
			} else if len(n.tabs) == 0 && !n.rec {
				wait = 5 * time.Second
			}
			needPayload := len(n.tabs) > 0 || n.rec
			b, err := s.collectWithOpts(s.modem.plan(n, float64(time.Now().UnixNano())/1e9), needPayload)
			if err != nil {
				log.Print("telemetria: ", err)
				if needPayload {
					s.broadcast(toJSON(M{"type": "error", "ts": float64(time.Now().Unix()), "message": err.Error()}))
				}
				wait = 3 * time.Second
			} else if len(b) > 0 {
				s.broadcast(telemetryMsg(b))
			}
			next = time.After(wait)
		case s.wifi.guardOn():
			next = time.After(15 * time.Second)
		}
		if !n.busy {
			s.wifi.Check()
		}
		select {
		case <-stop:
			return
		case <-s.wake:
		case <-next:
		}
	}
}

func telemetryMsg(b json.RawMessage) []byte {
	return append(append([]byte(`{"type":"telemetry","data":`), b...), '}')
}

func (s *Server) wsTelemetry(w http.ResponseWriter, r *http.Request) {
	auth := s.checkPin(r)
	ws, err := wsUpgrade(w, r)
	if err != nil {
		return
	}
	if auth != pinOK {
		ws.Close(4401, "PIN") // a pagina pede o PIN ao receber este codigo
		return
	}
	c := &client{ws: ws, tab: "live", visible: true, out: make(chan []byte, 4)}
	s.mu.Lock()
	if len(s.clients) >= 16 {
		s.mu.Unlock()
		ws.Close(1013, "muitas conexoes")
		return
	}
	s.clients[c] = true
	if s.last != nil {
		c.out <- telemetryMsg(s.last)
	}
	s.mu.Unlock()
	s.poke()
	done := make(chan struct{})
	go func() {
		t := time.NewTicker(30 * time.Second) // mantem viva a conexao de abas paradas
		defer t.Stop()
		defer ws.c.Close()
		for {
			var err error
			select {
			case b := <-c.out:
				err = ws.Text(b)
			case <-t.C:
				err = ws.write(9, nil)
			case <-done:
				return
			}
			if err != nil {
				return
			}
		}
	}()
	for {
		msg, err := ws.Read()
		if err != nil {
			break
		}
		if msg == "ping" {
			_ = ws.Text([]byte(`{"type":"pong"}`))
			continue
		}
		q := struct {
			Type    string `json:"type"`
			Tab     string `json:"tab"`
			Visible *bool  `json:"visible"`
		}{}
		if json.Unmarshal([]byte(msg), &q) != nil || q.Type != "client_state" {
			continue
		}
		s.mu.Lock()
		changed := false
		wasEng := c.visible && c.tab == "eng"
		if vis := q.Visible == nil || *q.Visible; vis != c.visible {
			c.visible, changed = vis, true
		}
		if q.Tab != "" && len(q.Tab) <= 24 && q.Tab != c.tab {
			c.tab, changed = q.Tab, true
		}
		changed = changed && c.visible
		eng := !wasEng && c.visible && c.tab == "eng"
		s.mu.Unlock()
		if eng {
			_, ev := s.ubus.State()
			for _, e := range ev[max(0, len(ev)-20):] {
				_ = ws.Text(toJSON(M{"type": "ubus", "event": e}))
			}
		}
		if changed {
			s.poke()
		}
	}
	close(done)
	s.mu.Lock()
	delete(s.clients, c)
	s.mu.Unlock()
}
