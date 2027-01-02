package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
)

const (
	sleepLevelEco    = "eco"
	sleepLevelS3Fast = "s3_fast"
	sleepLevelS3Max  = "s3_max"

	sleepMinTimerSec = 10
	sleepMaxTimerSec = 90 * 86400 // 90 dias (validado no mt6330-rtc)
	sleepWPSIRQ      = 134
)

// SleepRecord guarda o resumo do ultimo ciclo de suspensao em memoria (sem variacao termica).
type SleepRecord struct {
	Level       string  `json:"level"`
	LevelLabel  string  `json:"level_label"`
	StartedAt   int64   `json:"started_at"`
	WokeAt      int64   `json:"woke_at"`
	DurationSec float64 `json:"duration_sec"`
	WakeReason  string  `json:"wake_reason"` // wps, rtc, timer, telegram, sms, manual, modem, unknown
	WifiSec     float64 `json:"wifi_sec"`
	PdnSec      float64 `json:"pdn_sec"`
	PdnOK       bool    `json:"pdn_ok"`
	Error       string  `json:"error,omitempty"`
}

// sleepVolatileState e gravado em /tmp/nx_sleep_state.json (RAM) para auto-recuperacao
// caso o processo nx-router reinicie no meio de uma suspensao sem reboot do roteador.
type sleepVolatileState struct {
	Level     string   `json:"level"`
	SavedWifi []string `json:"saved_wifi"`
	SavedGov  string   `json:"saved_gov,omitempty"`
	DiagPort  int      `json:"diag_port,omitempty"`
	StartedAt int64    `json:"started_at"`
	TimerSec  int      `json:"timer_sec"`
}

type sleepFanController interface {
	SuspendForSleep() error
	ResumeFromSleep() error
}

type SleepService struct {
	modem *Modem
	sh    Runner
	vw    interface{ HoldNetwork() func() }
	fan   sleepFanController

	sysRoot         string
	procRoot        string
	stateFile       string
	koPath          string
	isLinux         func() bool
	now             func() time.Time
	sleepFn         func(time.Duration)
	smsInbox        func() ([]smsItem, error)
	phoneLED        func(bool)
	phoneLEDEnabled func() bool
	diagPause       func() int
	diagResume      func(int)
	onPDNBack       func()
	onChange        func()
	onWake          func(SleepRecord)

	opMu    sync.Mutex // serializa transicoes sleep/wake (evita corrida ifconfig up/down no mt_wifi)
	stateMu sync.Mutex

	sleeping      bool
	transitioning bool
	activeLevel   string
	startedAt     time.Time
	timerSec      int
	savedWifi     []string
	savedGov      string
	ecoCancel     context.CancelFunc

	wpsWakeReady bool
	wpsError     string
	lastSleep    *SleepRecord
}

func NewSleepService(m *Modem, vw interface{ HoldNetwork() func() }, smsInbox func() ([]smsItem, error), onChange func()) *SleepService {
	return &SleepService{
		modem:     m,
		sh:        m.sh,
		vw:        vw,
		sysRoot:   "/sys",
		procRoot:  "/proc",
		stateFile: filepath.Join(os.TempDir(), "nx_sleep_state.json"),
		koPath:    "/tmp/wps_wake.ko",
		isLinux:   isLinuxHost,
		now:       time.Now,
		sleepFn:   time.Sleep,
		smsInbox:  smsInbox,
		onChange:  onChange,
	}
}

func sleepLevelLabel(level string) string {
	switch level {
	case sleepLevelEco:
		return "Eco Conectado"
	case sleepLevelS3Fast:
		return "S3 Rápido (CFUN=4)"
	case sleepLevelS3Max:
		return "S3 Máximo (CFUN=0)"
	default:
		return level
	}
}

func isS3Level(level string) bool {
	return level == sleepLevelS3Fast || level == sleepLevelS3Max
}

func validSleepLevel(level string) bool {
	return level == sleepLevelEco || level == sleepLevelS3Fast || level == sleepLevelS3Max
}

func (s *SleepService) s3Supported() bool {
	st := readTrimFile(filepath.Join(s.sysRoot, "power", "state"))
	ms := readTrimFile(filepath.Join(s.sysRoot, "power", "mem_sleep"))
	return strings.Contains(" "+st+" ", " mem ") && strings.Contains(ms, "deep")
}

func (s *SleepService) rtcSupported() bool {
	_, e1 := os.Stat(filepath.Join(s.sysRoot, "class", "rtc", "rtc0", "wakealarm"))
	_, e2 := os.Stat(filepath.Join(s.sysRoot, "class", "rtc", "rtc0", "since_epoch"))
	return e1 == nil && e2 == nil
}

func (s *SleepService) wpsWakeSysfsEnabled() bool {
	p := filepath.Join(s.sysRoot, "kernel", "irq", strconv.Itoa(sleepWPSIRQ), "wakeup")
	return readTrimFile(p) == "enabled"
}

func (s *SleepService) kernelMatchesWPSModule() bool {
	ver := readTrimFile(filepath.Join(s.procRoot, "version"))
	if !strings.Contains(ver, "4.19.205") {
		return false
	}
	return true
}

// EnsureWPSWake garante que /tmp/wps_wake.ko esteja carregado em RAM (nunca toca particoes de sistema)
// e confirma no sysfs que IRQ 134 (WPS_KEY) esta habilitada como fonte de despertar S3.
func (s *SleepService) EnsureWPSWake() (bool, string) {
	if s.wpsWakeSysfsEnabled() {
		s.stateMu.Lock()
		s.wpsWakeReady = true
		s.wpsError = ""
		s.stateMu.Unlock()
		return true, ""
	}
	if !s.isLinux() || !s.s3Supported() {
		s.stateMu.Lock()
		s.wpsWakeReady = false
		s.wpsError = "S3 não suportado neste host"
		s.stateMu.Unlock()
		return false, "S3 não suportado neste host"
	}
	if !s.kernelMatchesWPSModule() {
		msg := "Kernel diferente de 4.19.205 — módulo wps_wake.ko não aplicado por segurança"
		s.stateMu.Lock()
		s.wpsWakeReady = false
		s.wpsError = msg
		s.stateMu.Unlock()
		return false, msg
	}
	ko, err := readEmbeddedGzip("bin/wps_wake.ko.gz")
	if err != nil || len(ko) < 512 {
		msg := "Módulo wps_wake.ko não embutido neste binário"
		s.stateMu.Lock()
		s.wpsWakeReady = false
		s.wpsError = msg
		s.stateMu.Unlock()
		return false, msg
	}
	if err := os.WriteFile(s.koPath, ko, 0o600); err != nil {
		msg := fmt.Sprintf("Falha ao gravar %s em RAM: %v", s.koPath, err)
		s.stateMu.Lock()
		s.wpsWakeReady = false
		s.wpsError = msg
		s.stateMu.Unlock()
		return false, msg
	}
	mods := readTrimFile(filepath.Join(s.procRoot, "modules"))
	if !strings.Contains(mods, "wps_wake ") {
		out, err := s.sh.Run("insmod "+shQuote(s.koPath)+" 2>&1", 8*time.Second)
		if err != nil {
			msg := strings.TrimSpace(out)
			if msg == "" {
				msg = err.Error()
			}
			s.stateMu.Lock()
			s.wpsWakeReady = false
			s.wpsError = "insmod wps_wake falhou: " + msg
			s.stateMu.Unlock()
			return false, s.wpsError
		}
	}
	ready := s.wpsWakeSysfsEnabled()
	s.stateMu.Lock()
	s.wpsWakeReady = ready
	if !ready {
		s.wpsError = "IRQ 134 (WPS_KEY) não ficou habilitada após insmod"
	} else {
		s.wpsError = ""
	}
	errMsg := s.wpsError
	s.stateMu.Unlock()
	return ready, errMsg
}

// RecoverOnStartup garante que, se o nx-router reiniciar no meio de uma suspensao,
// o roteador volte 100% operacional (Wi-Fi, LEDs, CPU governor, autosleep e AT+CFUN=1).
// Em boot limpo, limpa qualquer wakealarm pendente e pre-carrega o wps_wake.ko em RAM.
func (s *SleepService) RecoverOnStartup() {
	if !s.isLinux() {
		return
	}
	s.opMu.Lock()
	defer s.opMu.Unlock()

	if raw, err := os.ReadFile(s.stateFile); err == nil {
		var st sleepVolatileState
		if json.Unmarshal(raw, &st) == nil {
			log.Printf("sleep: recuperando estado interrompido (%s) na inicialização", st.Level)
			s.restoreAfterInterrupted(&st)
		}
		_ = os.Remove(s.stateFile)
	} else if s.rtcSupported() {
		_ = os.WriteFile(filepath.Join(s.sysRoot, "class", "rtc", "rtc0", "wakealarm"), []byte("0\n"), 0o644)
	}

	if s.s3Supported() {
		if ok, errMsg := s.EnsureWPSWake(); ok {
			log.Print("sleep: wps_wake.ko pronto em RAM (IRQ 134 enabled)")
		} else if errMsg != "" {
			log.Print("sleep: aviso wps_wake: ", errMsg)
		}
	}
}

// Close garante que o roteador nunca fique preso em Eco Conectado se o nx-router encerrar.
func (s *SleepService) Close() {
	s.stateMu.Lock()
	inEco := s.sleeping && s.activeLevel == sleepLevelEco
	s.stateMu.Unlock()
	if inEco {
		_, _ = s.Wake("shutdown")
	}
}

func (s *SleepService) IsSleepingOrTransitioning() bool {
	s.stateMu.Lock()
	defer s.stateMu.Unlock()
	return s.sleeping || s.transitioning
}

func (s *SleepService) InS3() bool {
	s.stateMu.Lock()
	defer s.stateMu.Unlock()
	return (s.sleeping || s.transitioning) && isS3Level(s.activeLevel)
}

func (s *SleepService) restoreAfterInterrupted(st *sleepVolatileState) {
	if s.s3Supported() {
		_ = os.WriteFile(filepath.Join(s.sysRoot, "power", "autosleep"), []byte("mem\n"), 0o644)
	}
	if s.rtcSupported() {
		_ = os.WriteFile(filepath.Join(s.sysRoot, "class", "rtc", "rtc0", "wakealarm"), []byte("0\n"), 0o644)
	}
	_ = os.WriteFile(filepath.Join(s.procRoot, "tp_led_switch"), []byte("1\n"), 0o644)
	if s.phoneLED != nil && s.phoneLEDEnabled != nil && s.phoneLEDEnabled() {
		s.phoneLED(true)
	}
	if s.fan != nil && isS3Level(st.Level) {
		_ = s.fan.ResumeFromSleep()
	}
	if st.SavedGov != "" {
		s.setCPUGovernor(st.SavedGov)
	} else if st.Level == sleepLevelEco {
		s.setCPUGovernor("schedutil")
	}
	if len(st.SavedWifi) > 0 {
		s.setWifiIfacesUp(st.SavedWifi)
	}
	if isS3Level(st.Level) {
		s.restoreModemCFUN1()
		if st.DiagPort > 0 && s.diagResume != nil {
			s.diagResume(st.DiagPort)
		}
	}
}

func (s *SleepService) Status() M {
	s3OK := s.s3Supported()
	rtcOK := s.rtcSupported()
	wpsSys := s.wpsWakeSysfsEnabled()

	s.stateMu.Lock()
	if wpsSys {
		s.wpsWakeReady = true
		s.wpsError = ""
	}
	sleeping := s.sleeping
	trans := s.transitioning
	lvl := s.activeLevel
	started := s.startedAt
	timerSec := s.timerSec
	wpsReady := s.wpsWakeReady || wpsSys
	wpsErr := s.wpsError
	var last *SleepRecord
	if s.lastSleep != nil {
		cp := *s.lastSleep
		last = &cp
	}
	s.stateMu.Unlock()

	remSec := 0
	if sleeping && timerSec > 0 && !started.IsZero() {
		rem := time.Duration(timerSec)*time.Second - s.now().Sub(started)
		if rem > 0 {
			remSec = int(rem.Seconds())
		}
	}

	out := M{
		"s3_supported":   s3OK,
		"rtc_supported":  rtcOK,
		"wps_wake_ready": wpsReady,
		"wps_error":      wpsErr,
		"sleeping":       sleeping,
		"transitioning":  trans,
		"level":          lvl,
		"level_label":    sleepLevelLabel(lvl),
		"timer_sec":      timerSec,
		"remaining_sec":  remSec,
		"max_timer_days": sleepMaxTimerSec / 86400,
		"levels": []M{
			{
				"id":          sleepLevelEco,
				"label":       "Nível 1 · Eco Conectado",
				"pdn_est_sec": 0,
				"wifi_est_sec": 9,
				"is_s3":       false,
				"wake_modes":  []string{"wps", "telegram", "sms", "manual", "timer"},
			},
			{
				"id":          sleepLevelS3Fast,
				"label":       "Nível 2 · S3 Rápido (CFUN=4)",
				"pdn_est_sec": 16,
				"wifi_est_sec": 9,
				"is_s3":       true,
				"recommended": true,
				"wake_modes":  []string{"wps", "rtc"},
			},
			{
				"id":          sleepLevelS3Max,
				"label":       "Nível 3 · S3 Máximo (CFUN=0)",
				"pdn_est_sec": 19,
				"wifi_est_sec": 9,
				"is_s3":       true,
				"wake_modes":  []string{"wps", "rtc"},
			},
		},
	}
	if !started.IsZero() && sleeping {
		out["started_at"] = started.Unix()
	}
	if last != nil {
		out["last_sleep"] = last
	}
	return out
}

// StartSleep valida seguranca e agenda a entrada na suspensao (retorna rapido para a resposta HTTP chegar antes do link cair).
func (s *SleepService) StartSleep(level string, timerSec int, source string) (M, error) {
	level = strings.TrimSpace(strings.ToLower(level))
	if !validSleepLevel(level) {
		return nil, badRequest("Nível de suspensão inválido. Use: eco, s3_fast ou s3_max.")
	}
	if timerSec < 0 || (timerSec > 0 && timerSec < sleepMinTimerSec) || timerSec > sleepMaxTimerSec {
		return nil, bad("Timer inválido: use 0 (desligado) ou entre %d segundos e %d dias.", sleepMinTimerSec, sleepMaxTimerSec/86400)
	}

	s.stateMu.Lock()
	if s.sleeping || s.transitioning {
		s.stateMu.Unlock()
		return nil, badRequest("O roteador já está em suspensão ou em transição.")
	}
	s.stateMu.Unlock()

	wpsReady := s.wpsWakeSysfsEnabled()
	wpsErr := ""
	rtcOK := s.rtcSupported()

	if isS3Level(level) {
		if !s.s3Supported() {
			return nil, badRequest("Suspensão S3 (mem/deep) não suportada neste kernel.")
		}
		wpsReady, wpsErr = s.EnsureWPSWake()
		if !wpsReady && timerSec <= 0 {
			msg := "WPS Wake indisponível neste firmware — S3 sem timer bloqueado por segurança. Defina um timer RTC ou use o Nível 1 (Eco Conectado)."
			if wpsErr != "" {
				msg += " (" + wpsErr + ")"
			}
			return nil, badRequest(msg)
		}
		if !wpsReady && timerSec > 0 && !rtcOK {
			return nil, badRequest("Nem WPS Wake nem Timer RTC estão disponíveis neste hardware.")
		}
		if timerSec > 0 && !rtcOK {
			return nil, badRequest("Timer RTC (/sys/class/rtc/rtc0/wakealarm) indisponível neste hardware.")
		}
	}

	s.stateMu.Lock()
	if s.sleeping || s.transitioning {
		s.stateMu.Unlock()
		return nil, badRequest("O roteador já está em suspensão ou em transição.")
	}
	s.transitioning = true
	s.activeLevel = level
	s.timerSec = timerSec
	s.stateMu.Unlock()

	go s.runSleep(level, timerSec, source)

	return M{
		"ok":             true,
		"scheduled":      true,
		"level":          level,
		"level_label":    sleepLevelLabel(level),
		"timer_sec":      timerSec,
		"wps_wake_ready": wpsReady,
		"wps_warning":    isS3Level(level) && !wpsReady,
	}, nil
}

func (s *SleepService) runSleep(level string, timerSec int, source string) {
	// Pequena folga para a resposta HTTP/Telegram sair antes de derrubar Wi-Fi/Ethernet.
	s.sleepFn(350 * time.Millisecond)

	if level == sleepLevelEco {
		s.enterEco(timerSec, source)
		return
	}
	s.runS3Cycle(level, timerSec, source)
}

func (s *SleepService) detectActiveWifiIfaces() []string {
	entries, err := os.ReadDir(filepath.Join(s.sysRoot, "class", "net"))
	if err != nil {
		return nil
	}
	var up []string
	for _, e := range entries {
		name := e.Name()
		if !strings.HasPrefix(name, "ra") && !strings.HasPrefix(name, "apcli") {
			continue
		}
		raw := readTrimFile(filepath.Join(s.sysRoot, "class", "net", name, "flags"))
		flags, err := strconv.ParseUint(raw, 0, 64)
		if err == nil && (flags&1) == 1 {
			up = append(up, name)
		}
	}
	slices.Sort(up)
	return up
}

func (s *SleepService) setWifiIfacesDown(ifaces []string) {
	for _, iface := range ifaces {
		_, _ = s.sh.Run("ifconfig "+shQuote(iface)+" down >/dev/null 2>&1", 10*time.Second)
	}
}

func (s *SleepService) setWifiIfacesUp(ifaces []string) {
	for _, iface := range ifaces {
		_, _ = s.sh.Run("ifconfig "+shQuote(iface)+" up >/dev/null 2>&1", 20*time.Second)
	}
}

func (s *SleepService) readCPUGovernor() string {
	return readTrimFile(filepath.Join(s.sysRoot, "devices", "system", "cpu", "cpu0", "cpufreq", "scaling_governor"))
}

func (s *SleepService) setCPUGovernor(gov string) {
	if gov == "" {
		return
	}
	matches, _ := filepath.Glob(filepath.Join(s.sysRoot, "devices", "system", "cpu", "cpu*", "cpufreq", "scaling_governor"))
	for _, p := range matches {
		_ = os.WriteFile(p, []byte(gov+"\n"), 0o644)
	}
}

func (s *SleepService) readWPSIRQCount() (int64, bool) {
	raw := readTrimFile(filepath.Join(s.procRoot, "interrupts"))
	if raw == "" {
		return 0, false
	}
	prefix := strconv.Itoa(sleepWPSIRQ) + ":"
	for _, ln := range strings.Split(raw, "\n") {
		f := strings.Fields(ln)
		if len(f) < 2 || f[0] != prefix {
			continue
		}
		var sum int64
		for _, tok := range f[1:] {
			v, err := strconv.ParseInt(tok, 10, 64)
			if err != nil {
				break
			}
			sum += v
		}
		return sum, true
	}
	return 0, false
}

func (s *SleepService) writeVolatileState(st sleepVolatileState) {
	b, err := json.Marshal(st)
	if err == nil {
		_ = os.WriteFile(s.stateFile, b, 0o600)
	}
}

func (s *SleepService) enterEco(timerSec int, _ string) {
	s.opMu.Lock()
	wifiUp := s.detectActiveWifiIfaces()
	prevGov := s.readCPUGovernor()
	now := s.now()

	s.writeVolatileState(sleepVolatileState{
		Level:     sleepLevelEco,
		SavedWifi: wifiUp,
		SavedGov:  prevGov,
		StartedAt: now.Unix(),
		TimerSec:  timerSec,
	})

	_ = os.WriteFile(filepath.Join(s.procRoot, "tp_led_switch"), []byte("0\n"), 0o644)
	if s.phoneLED != nil {
		s.phoneLED(false)
	}
	s.setCPUGovernor("powersave")
	s.setWifiIfacesDown(wifiUp)

	// Captura baseline de SMS existentes para so acordar com SMS NOVOS recebidos durante Eco.
	smsBaseline := map[string]bool{}
	if s.smsInbox != nil {
		if list, err := s.smsInbox(); err == nil {
			for _, it := range list {
				for _, id := range it.IDs {
					smsBaseline[id] = true
				}
			}
		}
	}
	baseWPS, hasWPSCount := s.readWPSIRQCount()

	ctx, cancel := context.WithCancel(context.Background())

	s.stateMu.Lock()
	s.transitioning = false
	s.sleeping = true
	s.activeLevel = sleepLevelEco
	s.startedAt = now
	s.timerSec = timerSec
	s.savedWifi = wifiUp
	s.savedGov = prevGov
	s.ecoCancel = cancel
	s.stateMu.Unlock()
	s.opMu.Unlock()

	if s.onChange != nil {
		s.onChange()
	}

	// Watcher 1: Botao fisico WPS (contador IRQ 134 em /proc/interrupts, ultra-leve)
	if hasWPSCount {
		go func() {
			tk := time.NewTicker(500 * time.Millisecond)
			defer tk.Stop()
			for {
				select {
				case <-ctx.Done():
					return
				case <-tk.C:
					if cur, ok := s.readWPSIRQCount(); ok && cur > baseWPS {
						_, _ = s.Wake("wps")
						return
					}
				}
			}
		}()
	}

	// Watcher 2: SMS novo com palavra-chave ACORDAR / WAKE
	if s.smsInbox != nil {
		go func() {
			tk := time.NewTicker(15 * time.Second)
			defer tk.Stop()
			for {
				select {
				case <-ctx.Done():
					return
				case <-tk.C:
					list, err := s.smsInbox()
					if err != nil {
						continue
					}
					for _, it := range list {
						isOld := false
						for _, id := range it.IDs {
							if smsBaseline[id] {
								isOld = true
								break
							}
						}
						if isOld {
							continue
						}
						for _, id := range it.IDs {
							smsBaseline[id] = true
						}
						if isWakeSMSText(it.Text) {
							_, _ = s.Wake("sms")
							return
						}
					}
				}
			}
		}()
	}

	// Watcher 3: Timer de despertar automatico
	if timerSec > 0 {
		go func() {
			t := time.NewTimer(time.Duration(timerSec) * time.Second)
			defer t.Stop()
			select {
			case <-ctx.Done():
				return
			case <-t.C:
				_, _ = s.Wake("timer")
			}
		}()
	}
}

var reWakeSMS = regexp.MustCompile(`(?i)\b(acordar|wake|despertar)\b`)

func isWakeSMSText(text string) bool {
	return reWakeSMS.MatchString(strings.TrimSpace(text))
}

// Wake acorda imediatamente do modo Eco Conectado (por WPS, Telegram, SMS, Timer ou painel).
func (s *SleepService) Wake(reason string) (M, error) {
	if reason == "" {
		reason = "manual"
	}
	s.opMu.Lock()
	defer s.opMu.Unlock()

	s.stateMu.Lock()
	if !s.sleeping || s.activeLevel != sleepLevelEco {
		s.stateMu.Unlock()
		return M{"ok": true, "already_awake": true}, nil
	}
	cancel := s.ecoCancel
	s.ecoCancel = nil
	wifiUp := append([]string(nil), s.savedWifi...)
	prevGov := s.savedGov
	started := s.startedAt
	s.transitioning = true
	s.stateMu.Unlock()

	if cancel != nil {
		cancel()
	}

	tWake := s.now()
	_ = os.WriteFile(filepath.Join(s.procRoot, "tp_led_switch"), []byte("1\n"), 0o644)
	if s.phoneLED != nil && s.phoneLEDEnabled != nil && s.phoneLEDEnabled() {
		s.phoneLED(true)
	}
	if prevGov != "" {
		s.setCPUGovernor(prevGov)
	} else {
		s.setCPUGovernor("schedutil")
	}
	s.setWifiIfacesUp(wifiUp)
	wifiSec := roundN(s.now().Sub(tWake).Seconds(), 1)

	_ = os.Remove(s.stateFile)

	rec := SleepRecord{
		Level:       sleepLevelEco,
		LevelLabel:  sleepLevelLabel(sleepLevelEco),
		StartedAt:   started.Unix(),
		WokeAt:      tWake.Unix(),
		DurationSec: roundN(tWake.Sub(started).Seconds(), 1),
		WakeReason:  reason,
		WifiSec:     wifiSec,
		PdnSec:      0,
		PdnOK:       true,
	}

	s.stateMu.Lock()
	s.sleeping = false
	s.transitioning = false
	s.activeLevel = ""
	s.timerSec = 0
	s.savedWifi = nil
	s.savedGov = ""
	s.lastSleep = &rec
	s.stateMu.Unlock()

	if s.onChange != nil {
		s.onChange()
	}
	if s.onWake != nil && reason != "shutdown" {
		go s.onWake(rec)
	}
	return M{"ok": true, "last_sleep": rec}, nil
}

func (s *SleepService) restoreModemCFUN1() {
	for attempt := 0; attempt < 4; attempt++ {
		if _, err := s.modem.AT("AT+CFUN=1", 10*time.Second, false); err == nil {
			return
		}
		s.sleepFn(2 * time.Second)
	}
}

func (s *SleepService) waitPDNReady(since time.Time, maxWait time.Duration) (float64, bool) {
	deadline := s.now().Add(maxWait)
	for s.now().Before(deadline) {
		out, err := s.sh.Run("(ping -c 1 -W 1 1.1.1.1 >/dev/null 2>&1 || ping6 -c 1 -W 1 2606:4700:4700::1111 >/dev/null 2>&1) && echo OK", 5*time.Second)
		if err == nil && strings.Contains(out, "OK") {
			return roundN(s.now().Sub(since).Seconds(), 1), true
		}
		s.sleepFn(1 * time.Second)
	}
	return roundN(s.now().Sub(since).Seconds(), 1), false
}

var (
	reSPMSuspended = regexp.MustCompile(`Suspended for ([0-9]+(?:\.[0-9]+)?) seconds`)
	reResumeIRQ    = regexp.MustCompile(`Resume caused by IRQ (\d+)`)
)

func (s *SleepService) parseWakeDmesg() (reason string, spmSec float64) {
	out, err := s.sh.Run(`dmesg | grep -E "Suspended for|Resume caused by IRQ|suspend wake up by" | tail -n 10`, 5*time.Second)
	if err != nil {
		return "unknown", 0
	}
	lines := strings.Split(out, "\n")
	for i := len(lines) - 1; i >= 0; i-- {
		ln := lines[i]
		if spmSec == 0 {
			if m := reSPMSuspended.FindStringSubmatch(ln); len(m) == 2 {
				spmSec, _ = strconv.ParseFloat(m[1], 64)
			}
		}
		if reason == "" {
			if m := reResumeIRQ.FindStringSubmatch(ln); len(m) == 2 {
				switch m[1] {
				case strconv.Itoa(sleepWPSIRQ):
					reason = "wps"
				case "343":
					reason = "rtc"
				case "43", "45", "46":
					reason = "modem"
				default:
					reason = "irq_" + m[1]
				}
			} else if strings.Contains(ln, "R12_CCIF") {
				reason = "modem"
			}
		}
	}
	if reason == "" {
		reason = "unknown"
	}
	return reason, spmSec
}

func (s *SleepService) runS3Cycle(level string, timerSec int, _ string) {
	s.opMu.Lock()
	defer s.opMu.Unlock()

	cfunOff := "AT+CFUN=4"
	if level == sleepLevelS3Max {
		cfunOff = "AT+CFUN=0"
	}

	var releaseVW func()
	if s.vw != nil {
		releaseVW = s.vw.HoldNetwork()
	}

	// Pausa diag-stream (emdlogger1) se estiver rodando para evitar trafego CCIF acordando o S3
	diagPort := 0
	if s.diagPause != nil {
		diagPort = s.diagPause()
	}

	wifiUp := s.detectActiveWifiIfaces()
	now := s.now()
	s.writeVolatileState(sleepVolatileState{
		Level:     level,
		SavedWifi: wifiUp,
		DiagPort:  diagPort,
		StartedAt: now.Unix(),
		TimerSec:  timerSec,
	})

	s.stateMu.Lock()
	s.sleeping = true
	s.transitioning = false
	s.activeLevel = level
	s.startedAt = now
	s.timerSec = timerSec
	s.savedWifi = wifiUp
	s.stateMu.Unlock()

	// 1. Desliga ventoinha (gear 0 / 0 RPM), apaga LEDs, desliga RF celular (CFUN=4/0) e derruba Wi-Fi sequencialmente
	if s.fan != nil {
		if err := s.fan.SuspendForSleep(); err != nil {
			log.Printf("sleep: aviso ao desligar ventoinha: %v", err)
		}
	}
	_ = os.WriteFile(filepath.Join(s.procRoot, "tp_led_switch"), []byte("0\n"), 0o644)
	if s.phoneLED != nil {
		s.phoneLED(false)
	}
	_, _ = s.modem.AT(cfunOff, 10*time.Second, false)
	s.setWifiIfacesDown(wifiUp)

	// 2. Aguarda 2s de acomodacao do mt_wifi/mtk_warp antes de suspender PCIe (evita dumpRxRing)
	s.sleepFn(2 * time.Second)

	// 3. Programa RTC wakealarm (sempre usando since_epoch do proprio RTC, nunca date +%s!)
	rtcAlarmPath := filepath.Join(s.sysRoot, "class", "rtc", "rtc0", "wakealarm")
	if timerSec > 0 && s.rtcSupported() {
		epochStr := readTrimFile(filepath.Join(s.sysRoot, "class", "rtc", "rtc0", "since_epoch"))
		if epoch, err := strconv.ParseInt(epochStr, 10, 64); err == nil {
			_ = os.WriteFile(rtcAlarmPath, []byte("0\n"), 0o644)
			_ = os.WriteFile(rtcAlarmPath, []byte(strconv.FormatInt(epoch+int64(timerSec), 10)+"\n"), 0o644)
		}
	}

	// 4. Desativa autosleep da Quectel, faz sync e entra em S3 (mem)
	autosleepPath := filepath.Join(s.sysRoot, "power", "autosleep")
	_ = os.WriteFile(autosleepPath, []byte("off\n"), 0o644)
	_, _ = s.sh.Run("sync", 5*time.Second)

	tEnter := s.now()
	s3Err := os.WriteFile(filepath.Join(s.sysRoot, "power", "state"), []byte("mem\n"), 0o644)
	tWake := s.now()

	// 5. Acordou! Restaura imediatamente autosleep, wakealarm, LEDs e controle da ventoinha
	_ = os.WriteFile(autosleepPath, []byte("mem\n"), 0o644)
	if s.rtcSupported() {
		_ = os.WriteFile(rtcAlarmPath, []byte("0\n"), 0o644)
	}
	_ = os.WriteFile(filepath.Join(s.procRoot, "tp_led_switch"), []byte("1\n"), 0o644)
	if s.phoneLED != nil && s.phoneLEDEnabled != nil && s.phoneLEDEnabled() {
		s.phoneLED(true)
	}
	if s.fan != nil {
		if err := s.fan.ResumeFromSleep(); err != nil {
			log.Printf("sleep: aviso ao restaurar ventoinha: %v", err)
		}
	}

	reason, spmSec := s.parseWakeDmesg()
	if reason == "unknown" && s3Err != nil {
		reason = "error"
	}

	// 6. Recuperacao otimizada sem contencao no shell:
	// Primeiro envia AT+CFUN=1 (<1s) para o modem MD1 iniciar o attach 5G/4G imediatamente em hardware;
	// em seguida sobe as interfaces Wi-Fi (~9s) enquanto o modem reconecta em paralelo;
	// por fim aguarda o PDN responder ping 1.1.1.1 / IPv6 medindo o tempo total a partir de tWake.
	s.restoreModemCFUN1()
	tW := s.now()
	s.setWifiIfacesUp(wifiUp)
	wifiSec := roundN(s.now().Sub(tW).Seconds(), 1)
	pdnSec, pdnOK := s.waitPDNReady(tWake, 45*time.Second)

	if s.onPDNBack != nil {
		s.onPDNBack()
	}
	if diagPort > 0 && s.diagResume != nil {
		s.diagResume(diagPort)
	}
	if releaseVW != nil {
		releaseVW()
	}
	_ = os.Remove(s.stateFile)

	dur := spmSec
	if dur <= 0 {
		dur = roundN(tWake.Sub(tEnter).Seconds(), 1)
	}
	rec := SleepRecord{
		Level:       level,
		LevelLabel:  sleepLevelLabel(level),
		StartedAt:   now.Unix(),
		WokeAt:      tWake.Unix(),
		DurationSec: roundN(dur, 1),
		WakeReason:  reason,
		WifiSec:     wifiSec,
		PdnSec:      pdnSec,
		PdnOK:       pdnOK,
	}
	if s3Err != nil {
		rec.Error = s3Err.Error()
	}

	s.stateMu.Lock()
	s.sleeping = false
	s.transitioning = false
	s.activeLevel = ""
	s.timerSec = 0
	s.savedWifi = nil
	s.lastSleep = &rec
	s.stateMu.Unlock()

	if s.onChange != nil {
		s.onChange()
	}
	if s.onWake != nil {
		go s.onWake(rec)
	}
}

// WakeReasonLabel retorna rotulo curto legivel do motivo de despertar.
func WakeReasonLabel(reason string) string {
	switch reason {
	case "wps":
		return "WPS"
	case "rtc", "timer":
		return "Timer"
	case "telegram":
		return "Telegram"
	case "sms":
		return "SMS"
	case "manual":
		return "Manual"
	case "modem":
		return "Modem"
	case "error":
		return "Falha S3"
	default:
		return reason
	}
}

var _ = errors.New
