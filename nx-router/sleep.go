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

	sleepMaxShortSpurious = 8
	sleepMaxTotalSpurious = 60
	sleepShortSpuriousSec = 10.0
)

// SleepPhases guarda duracoes internas em RAM (zero overhead durante o S3) para diagnostico fino.
type SleepPhases struct {
	WifiDownSec     float64  `json:"wifi_down_sec"`
	ModemOffSec     float64  `json:"modem_off_sec"`
	UsedSetMode     bool     `json:"used_set_mode"`
	S3Attempts      int      `json:"s3_attempts"`
	ModemOnSec      float64  `json:"modem_on_sec"`
	WifiUpSec       float64  `json:"wifi_up_sec"`
	SpuriousDetails []string `json:"spurious_details,omitempty"`
}

// SleepRecord guarda o resumo do ultimo ciclo de suspensao em memoria (sem variacao termica).
type SleepRecord struct {
	Level         string       `json:"level"`
	LevelLabel    string       `json:"level_label"`
	StartedAt     int64        `json:"started_at"`
	WokeAt        int64        `json:"woke_at"`
	DurationSec   float64      `json:"duration_sec"`
	WakeReason    string       `json:"wake_reason"` // wps, rtc, timer, telegram, sms, manual, modem, button, busy, error, unknown
	WakeDetail    string       `json:"wake_detail,omitempty"`
	SpuriousWakes int          `json:"spurious_wakes,omitempty"`
	WifiSec       float64      `json:"wifi_sec"`
	PdnSec        float64      `json:"pdn_sec"`
	PdnOK         bool         `json:"pdn_ok"`
	Error         string       `json:"error,omitempty"`
	Phases        *SleepPhases `json:"phases,omitempty"`
}

// sleepVolatileState e gravado em /tmp/nx_sleep_state.json (RAM) para auto-recuperacao
// caso o processo nx-router reinicie no meio de uma suspensao sem reboot do roteador.
type sleepVolatileState struct {
	Level           string   `json:"level"`
	SavedWifi       []string `json:"saved_wifi"`
	SavedGov        string   `json:"saved_gov,omitempty"`
	SavedDataSwitch *bool    `json:"saved_data_switch,omitempty"`
	SavedUSBWake    string   `json:"saved_usb_wake,omitempty"`
	UsedSetMode     bool     `json:"used_set_mode,omitempty"`
	DiagPort        int      `json:"diag_port,omitempty"`
	StartedAt       int64    `json:"started_at"`
	TimerSec        int      `json:"timer_sec"`
}

type sleepFanController interface {
	SuspendForSleep() error
	ResumeFromSleep() error
}

type SleepService struct {
	modem   *Modem
	sh      Runner
	modemSh Runner // runner independente opcional para restaurar modem em paralelo com ifconfig up
	vw      interface{ HoldNetwork() func() }
	fan     sleepFanController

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
	onPreS3         func()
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

func (s *SleepService) modemRunner() Runner {
	if s.modemSh != nil {
		return s.modemSh
	}
	return s.sh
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

// detectWPSIRQ descobre o numero da IRQ do botao fisico WPS em /proc/interrupts (padrao 134).
func (s *SleepService) detectWPSIRQ() int {
	raw := readTrimFile(filepath.Join(s.procRoot, "interrupts"))
	for _, ln := range strings.Split(raw, "\n") {
		if !strings.Contains(ln, "WPS_KEY") {
			continue
		}
		f := strings.Fields(ln)
		if len(f) == 0 || !strings.HasSuffix(f[0], ":") {
			continue
		}
		if n, err := strconv.Atoi(strings.TrimSuffix(f[0], ":")); err == nil && n > 0 {
			return n
		}
	}
	return sleepWPSIRQ
}

func (s *SleepService) wpsWakeSysfsEnabled() bool {
	irq := s.detectWPSIRQ()
	p := filepath.Join(s.sysRoot, "kernel", "irq", strconv.Itoa(irq), "wakeup")
	return readTrimFile(p) == "enabled"
}

func (s *SleepService) kernelMatchesWPSModule() bool {
	ver := readTrimFile(filepath.Join(s.procRoot, "version"))
	if !strings.Contains(ver, "4.19.205") {
		return false
	}
	// Confirma que a IRQ 134 realmente pertence ao WPS_KEY quando /sys/kernel/irq/134/actions existe.
	if act := readTrimFile(filepath.Join(s.sysRoot, "kernel", "irq", strconv.Itoa(sleepWPSIRQ), "actions")); act != "" && !strings.Contains(act, "WPS_KEY") {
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
		msg := "Kernel ou mapeamento da IRQ WPS diferente do esperado — módulo wps_wake.ko não aplicado por segurança"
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
// o roteador volte 100% operacional (Wi-Fi, LEDs, ventoinha, USB wakeup, CPU governor, autosleep e modem online).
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

func (s *SleepService) usbWakeupPath() string {
	return filepath.Join(s.sysRoot, "devices", "platform", "11201000.usb", "power", "wakeup")
}

func (s *SleepService) disableUSBWakeup() string {
	p := s.usbWakeupPath()
	prev := readTrimFile(p)
	if prev == "enabled" {
		_ = os.WriteFile(p, []byte("disabled\n"), 0o644)
	}
	return prev
}

func (s *SleepService) restoreUSBWakeup(prev string) {
	if prev != "enabled" {
		return
	}
	_ = os.WriteFile(s.usbWakeupPath(), []byte("enabled\n"), 0o644)
}

func (s *SleepService) restoreAfterInterrupted(st *sleepVolatileState) {
	if s.s3Supported() {
		_ = os.WriteFile(filepath.Join(s.sysRoot, "power", "autosleep"), []byte("mem\n"), 0o644)
	}
	if s.rtcSupported() {
		_ = os.WriteFile(filepath.Join(s.sysRoot, "class", "rtc", "rtc0", "wakealarm"), []byte("0\n"), 0o644)
	}
	s.restoreUSBWakeup(st.SavedUSBWake)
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
		wantData := true
		if st.SavedDataSwitch != nil {
			wantData = *st.SavedDataSwitch
		}
		s.restoreModemAfterS3(st.Level, st.UsedSetMode, wantData)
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
				"id":           sleepLevelEco,
				"label":        "Nível 1 · Eco Conectado",
				"pdn_est_sec":  0,
				"wifi_est_sec": 9,
				"is_s3":        false,
				"wake_modes":   []string{"wps", "telegram", "sms", "manual", "timer"},
			},
			{
				"id":           sleepLevelS3Fast,
				"label":        "Nível 2 · S3 Rápido (CFUN=4)",
				"pdn_est_sec":  16,
				"wifi_est_sec": 9,
				"is_s3":        true,
				"recommended":  true,
				"wake_modes":   []string{"wps", "rtc"},
			},
			{
				"id":           sleepLevelS3Max,
				"label":        "Nível 3 · S3 Máximo (CFUN=0)",
				"pdn_est_sec":  19,
				"wifi_est_sec": 9,
				"is_s3":        true,
				"wake_modes":   []string{"wps", "rtc"},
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

func isMainWifiIface(name string) bool {
	return name == "ra0" || name == "rai0"
}

// wifiDownOrder desce MBSS/clientes secundarios primeiro e radios principais (ra0/rai0) por ultimo.
func wifiDownOrder(ifaces []string) []string {
	var sec, main []string
	for _, n := range ifaces {
		if isMainWifiIface(n) {
			main = append(main, n)
		} else {
			sec = append(sec, n)
		}
	}
	slices.Sort(sec)
	slices.Sort(main)
	return append(sec, main...)
}

// wifiUpOrder sobe radios principais (ra0/rai0) primeiro e MBSS/clientes secundarios depois.
func wifiUpOrder(ifaces []string) []string {
	var main, sec []string
	for _, n := range ifaces {
		if isMainWifiIface(n) {
			main = append(main, n)
		} else {
			sec = append(sec, n)
		}
	}
	slices.Sort(main)
	slices.Sort(sec)
	return append(main, sec...)
}

func (s *SleepService) setWifiIfacesDown(ifaces []string) {
	for _, iface := range wifiDownOrder(ifaces) {
		_, _ = s.sh.Run("ifconfig "+shQuote(iface)+" down >/dev/null 2>&1", 10*time.Second)
	}
}

func (s *SleepService) setWifiIfacesUp(ifaces []string) {
	for _, iface := range wifiUpOrder(ifaces) {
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
	prefix := strconv.Itoa(s.detectWPSIRQ()) + ":"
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

func (s *SleepService) readLastDmesgTS() float64 {
	out, err := s.sh.Run(`dmesg | tail -n 5`, 5*time.Second)
	if err != nil {
		return 0
	}
	var last float64
	for _, ln := range strings.Split(out, "\n") {
		if m := reDmesgTS.FindStringSubmatch(strings.TrimSpace(ln)); len(m) == 2 {
			if ts, err := strconv.ParseFloat(m[1], 64); err == nil && ts > last {
				last = ts
			}
		}
	}
	return last
}

func (s *SleepService) readRTCEpoch() (int64, bool) {
	raw := readTrimFile(filepath.Join(s.sysRoot, "class", "rtc", "rtc0", "since_epoch"))
	if raw == "" {
		return 0, false
	}
	v, err := strconv.ParseInt(raw, 10, 64)
	return v, err == nil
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

// --- Controle limpo do modem via mobile_cli (sem brigar com a FSM do daemon mobile) ---

var reCFUNVal = regexp.MustCompile(`\+CFUN:\s*(\d+)`)

func (s *SleepService) readDataSwitch(r Runner) bool {
	out, err := r.Run("/usr/sbin/mobile_cli get_data_switch 2>&1", 6*time.Second)
	if err != nil {
		return true
	}
	if strings.Contains(out, "is 0") {
		return false
	}
	return true
}

func (s *SleepService) readCFUN(r Runner) int {
	out, err := r.Run("/usr/sbin/mobile_cli send_at_cmd 'AT+CFUN?' 2>&1", 8*time.Second)
	if err != nil {
		return -1
	}
	if m := reCFUNVal.FindStringSubmatch(out); len(m) == 2 {
		if v, err := strconv.Atoi(m[1]); err == nil {
			return v
		}
	}
	return -1
}

func (s *SleepService) waitMobileDisconnected(r Runner, maxWait time.Duration) bool {
	deadline := s.now().Add(maxWait)
	for s.now().Before(deadline) {
		out, err := r.Run("/usr/sbin/mobile_cli get_conn_stat 2>&1", 5*time.Second)
		if err == nil && strings.Contains(strings.ToLower(out), "disconnected") {
			return true
		}
		s.sleepFn(500 * time.Millisecond)
	}
	return false
}

// disconnectDataForS3 desliga o data_switch e aguarda ap=disconnected ANTES de mexer no Wi-Fi,
// evitando corrida com radvd/npd6/cos ao derrubar rai0/ra0 (que podia travar o mobile em "disconnecting").
// Se o mobile ainda estiver no meio de um handshake "connecting" (ex.: ciclo consecutivo rapido),
// aguarda concluir antes de enviar set_data_switch 0 para nao gerar IPs duplicados em ccmni1/ccmni2.
func (s *SleepService) disconnectDataForS3(savedDataSwitch bool) {
	if !savedDataSwitch {
		return
	}
	r := s.sh
	settleDeadline := s.now().Add(8 * time.Second)
	for s.now().Before(settleDeadline) {
		cs, err := r.Run("/usr/sbin/mobile_cli get_conn_stat 2>&1", 5*time.Second)
		if err != nil || !strings.Contains(strings.ToLower(cs), "connecting") || strings.Contains(strings.ToLower(cs), "disconnecting") {
			break
		}
		s.sleepFn(500 * time.Millisecond)
	}
	_, _ = r.Run("/usr/sbin/mobile_cli set_data_switch 0 2>&1", 8*time.Second)
	if !s.waitMobileDisconnected(r, 12*time.Second) {
		log.Print("sleep: aviso — mobile ainda nao reportou disconnected apos set_data_switch 0")
	}
}

// powerOffRadioForS3 desliga o radio celular (ja com PDN desconectado e Wi-Fi derrubado):
//   - s3_fast: AT+CFUN=4
//   - s3_max:  mobile_cli set_mode 1 (API oficial -> CFUN=0 sem disparar "RG500L CFUN 01 !")
// Retorna usedSetMode=true se mobile_cli set_mode 1 foi usado com sucesso.
func (s *SleepService) powerOffRadioForS3(level string) bool {
	r := s.sh
	if level == sleepLevelS3Max {
		out, err := r.Run("/usr/sbin/mobile_cli set_mode 1 2>&1", 12*time.Second)
		if err == nil && !strings.Contains(strings.ToLower(out), "not valid") {
			cf := s.readCFUN(r)
			if cf == 0 || cf == -1 {
				return true
			}
			log.Printf("sleep: set_mode 1 retornou mas CFUN=%d — aplicando fallback seguro CFUN=4", cf)
		} else {
			log.Printf("sleep: set_mode 1 indisponivel (%v / %s) — aplicando fallback seguro CFUN=4", err, strings.TrimSpace(out))
		}
		// Fallback seguro: nunca envia AT+CFUN=0 cru enquanto o mobile acha que esta online (dispararia RG500L CFUN 01 em 5s).
	}

	_, _ = s.modem.AT("AT+CFUN=4", 10*time.Second, false)
	return false
}

// suspendModemForS3 combina desconexao de dados e desligamento do radio (usado no retry de despertar espurio).
func (s *SleepService) suspendModemForS3(level string, savedDataSwitch bool) bool {
	s.disconnectDataForS3(savedDataSwitch)
	return s.powerOffRadioForS3(level)
}

func (s *SleepService) restoreModemCFUN1(r Runner) {
	for attempt := 0; attempt < 4; attempt++ {
		if _, err := r.Run("/usr/sbin/mobile_cli send_at_cmd 'AT+CFUN=1' 2>&1", 10*time.Second); err == nil {
			return
		}
		s.sleepFn(2 * time.Second)
	}
}

// restoreModemAfterS3 restaura o radio e reativa os dados em sincronia com o daemon mobile.
// Nunca chama set_mode 0 quando o modem ja esta em +CFUN: 1 (no firmware NX620v isso derruba o PDN sem avisar a FSM).
func (s *SleepService) restoreModemAfterS3(level string, usedSetMode bool, savedDataSwitch bool) {
	r := s.modemRunner()
	if level == sleepLevelS3Max && usedSetMode {
		cf := s.readCFUN(r)
		if cf != 1 {
			_, _ = r.Run("/usr/sbin/mobile_cli set_mode 0 2>&1", 20*time.Second)
		}
		// Confirma que CFUN voltou para 1; se ainda nao estiver, forca AT+CFUN=1.
		if cf2 := s.readCFUN(r); cf2 != 1 && cf2 != -1 {
			s.restoreModemCFUN1(r)
		}
		if savedDataSwitch {
			_, _ = r.Run("/usr/sbin/mobile_cli set_data_switch 1 2>&1", 8*time.Second)
		}
		return
	}

	s.restoreModemCFUN1(r)
	if savedDataSwitch {
		// Breve folga apos AT+CFUN=1 para o baseband (especialmente 3G/WCDMA) religar RF antes do dial.
		s.sleepFn(1500 * time.Millisecond)
		_, _ = r.Run("/usr/sbin/mobile_cli set_data_switch 1 2>&1", 8*time.Second)
	}
}

func (s *SleepService) waitPDNReady(r Runner, since time.Time, maxWait time.Duration, savedDataSwitch bool) (float64, bool) {
	deadline := s.now().Add(maxWait)
	nudged := false
	for s.now().Before(deadline) {
		out, err := r.Run("(ping -c 1 -W 1 1.1.1.1 >/dev/null 2>&1 || ping6 -c 1 -W 1 2606:4700:4700::1111 >/dev/null 2>&1) && echo OK", 5*time.Second)
		if err == nil && strings.Contains(out, "OK") {
			return roundN(s.now().Sub(since).Seconds(), 1), true
		}
		// Auto-cura: se passou 15s e o mobile ainda reporta disconnected com data_switch desejado, re-cutuca set_data_switch 1 uma vez.
		if savedDataSwitch && !nudged && s.now().Sub(since) >= 15*time.Second {
			nudged = true
			if cs, err := r.Run("/usr/sbin/mobile_cli get_conn_stat 2>&1", 5*time.Second); err == nil && strings.Contains(strings.ToLower(cs), "disconnected") {
				log.Print("sleep: PDN ainda disconnected aos +15s — reenviando mobile_cli set_data_switch 1")
				_, _ = r.Run("/usr/sbin/mobile_cli set_data_switch 1 2>&1", 8*time.Second)
			}
		}
		s.sleepFn(1 * time.Second)
	}
	return roundN(s.now().Sub(since).Seconds(), 1), false
}

var (
	reDmesgTS      = regexp.MustCompile(`^\[\s*([0-9]+(?:\.[0-9]+)?)\]`)
	reSPMSuspended = regexp.MustCompile(`Suspended for ([0-9]+(?:\.[0-9]+)?) seconds`)
	reResumeIRQ    = regexp.MustCompile(`Resume caused by IRQ (\d+)`)
	reSystemIRQ    = regexp.MustCompile(`pm_system_irq_wakeup:\s*(\d+)\s+triggered\s+(\S+)`)
	reSPMWakeBy    = regexp.MustCompile(`suspend wake up by\s+([A-Za-z0-9_]+)`)
)

func (s *SleepService) classifyWakeIRQ(irqStr string) string {
	wpsStr := strconv.Itoa(s.detectWPSIRQ())
	switch irqStr {
	case wpsStr, strconv.Itoa(sleepWPSIRQ):
		return "wps"
	case "343":
		return "rtc"
	case "133", "384", "385":
		return "button"
	case "43", "45", "46":
		return "modem"
	default:
		return "irq_" + irqStr
	}
}

// parseWakeDmesgSince le apenas linhas novas do dmesg com timestamp > preDmesgTS
// (e interrompe ao cruzar "suspend entry"), evitando contaminar o diagnostico com
// registros antigos de suspensoes anteriores (mesmo quando /proc/uptime diverge do relogio do dmesg).
func (s *SleepService) parseWakeDmesgSince(preDmesgTS float64) (reason string, detail string, spmSec float64) {
	out, err := s.sh.Run(`dmesg | grep -E "suspend entry|Suspended for|Resume caused by IRQ|pm_system_irq_wakeup|suspend wake up by|Abort|abort|Wakeup pending|Failed to suspend" | tail -n 25`, 5*time.Second)
	if err != nil {
		return "unknown", "", 0
	}
	lines := strings.Split(out, "\n")
	for i := len(lines) - 1; i >= 0; i-- {
		ln := strings.TrimSpace(lines[i])
		if ln == "" {
			continue
		}
		if preDmesgTS > 0 {
			if tm := reDmesgTS.FindStringSubmatch(ln); len(tm) == 2 {
				if ts, err := strconv.ParseFloat(tm[1], 64); err == nil && ts <= preDmesgTS {
					break
				}
			}
		}
		if strings.Contains(ln, "suspend entry") {
			break
		}
		if spmSec == 0 {
			if m := reSPMSuspended.FindStringSubmatch(ln); len(m) == 2 {
				spmSec, _ = strconv.ParseFloat(m[1], 64)
			}
		}
		if reason == "" {
			if m := reResumeIRQ.FindStringSubmatch(ln); len(m) == 2 {
				reason = s.classifyWakeIRQ(m[1])
				detail = "IRQ " + m[1]
			} else if m := reSystemIRQ.FindStringSubmatch(ln); len(m) == 3 {
				reason = s.classifyWakeIRQ(m[1])
				detail = "IRQ " + m[1] + " (" + m[2] + ")"
			} else if m := reSPMWakeBy.FindStringSubmatch(ln); len(m) == 2 {
				src := m[1]
				detail = src
				switch {
				case strings.Contains(src, "CCIF") || strings.Contains(src, "MD1") || strings.Contains(src, "MD2AP"):
					reason = "modem"
				case strings.Contains(src, "EINT"):
					// R12_EINT_EVENT pode ser WPS, RTC (rcs_irq) ou outro EINT; continua procurando linha de IRQ mais especifica
					reason = ""
				default:
					reason = "spm_" + strings.ToLower(src)
				}
			} else if strings.Contains(ln, "Wakeup pending") || strings.Contains(ln, "abort") || strings.Contains(ln, "Abort") {
				reason = "busy"
				detail = ln
			}
		}
	}
	if reason == "" {
		if detail != "" {
			reason = "spm_" + strings.ToLower(detail)
		} else {
			reason = "unknown"
		}
	}
	return reason, detail, spmSec
}

func (s *SleepService) armRTCWakealarm(targetEpoch int64) {
	if !s.rtcSupported() {
		return
	}
	rtcAlarmPath := filepath.Join(s.sysRoot, "class", "rtc", "rtc0", "wakealarm")
	_ = os.WriteFile(rtcAlarmPath, []byte("0\n"), 0o644)
	if targetEpoch > 0 {
		_ = os.WriteFile(rtcAlarmPath, []byte(strconv.FormatInt(targetEpoch, 10)+"\n"), 0o644)
	}
}

func (s *SleepService) runS3Cycle(level string, timerSec int, source string) {
	s.opMu.Lock()
	defer s.opMu.Unlock()

	var releaseVW func()
	if s.vw != nil {
		releaseVW = s.vw.HoldNetwork()
	}

	// Pausa diag-stream (emdlogger1) se estiver rodando para evitar trafego CCIF acordando o S3
	diagPort := 0
	if s.diagPause != nil {
		diagPort = s.diagPause()
	}

	// Desativa autosleep do kernel cedo para evitar disputa durante o desligamento do Wi-Fi/modem
	autosleepPath := filepath.Join(s.sysRoot, "power", "autosleep")
	_ = os.WriteFile(autosleepPath, []byte("off\n"), 0o644)

	// Desativa wakeup da controladora USB durante S3 (evita cabos/perifericos USB acordando o roteador)
	savedUSBWake := s.disableUSBWakeup()

	wifiUp := s.detectActiveWifiIfaces()
	savedDataSwitch := s.readDataSwitch(s.sh)
	now := s.now()

	s.stateMu.Lock()
	s.sleeping = true
	s.transitioning = false
	s.activeLevel = level
	s.startedAt = now
	s.timerSec = timerSec
	s.savedWifi = wifiUp
	s.stateMu.Unlock()

	dataSwitchCopy := savedDataSwitch
	volState := sleepVolatileState{
		Level:           level,
		SavedWifi:       wifiUp,
		SavedDataSwitch: &dataSwitchCopy,
		SavedUSBWake:    savedUSBWake,
		DiagPort:        diagPort,
		StartedAt:       now.Unix(),
		TimerSec:        timerSec,
	}
	s.writeVolatileState(volState)

	// 1. Desliga ventoinha (gear 0 / 0 RPM) e apaga LEDs
	if s.fan != nil {
		if err := s.fan.SuspendForSleep(); err != nil {
			log.Printf("sleep: aviso ao desligar ventoinha: %v", err)
		}
	}
	_ = os.WriteFile(filepath.Join(s.procRoot, "tp_led_switch"), []byte("0\n"), 0o644)
	if s.phoneLED != nil {
		s.phoneLED(false)
	}

	// 2. Desmonta CLAT/rotas backup IPv6 e desconecta o PDN (set_data_switch 0 -> disconnected)
	// ANTES de derrubar o Wi-Fi, evitando corrida com radvd/npd6/cos no br0 (causa de travamento em "disconnecting").
	if s.onPreS3 != nil {
		s.onPreS3()
	}
	tDataOff := s.now()
	s.disconnectDataForS3(savedDataSwitch)
	dataOffSec := s.now().Sub(tDataOff).Seconds()

	// 3. Derruba Wi-Fi (MBSS -> principais) e aguarda 2s de acomodacao do mt_wifi/mtk_warp
	// ANTES de desligar o radio celular (evita dumpRxRing no PCIe e evita janela de 5s no radio).
	tWifiDown := s.now()
	s.setWifiIfacesDown(wifiUp)
	wifiDownSec := roundN(s.now().Sub(tWifiDown).Seconds(), 1)
	s.sleepFn(2 * time.Second)

	// 4. Desliga o radio celular (set_mode 1 para s3_max ou AT+CFUN=4 para s3_fast)
	tRadioOff := s.now()
	usedSetMode := s.powerOffRadioForS3(level)
	modemOffSec := roundN(dataOffSec+s.now().Sub(tRadioOff).Seconds(), 1)
	volState.UsedSetMode = usedSetMode
	s.writeVolatileState(volState)

	// Aguarda acomodacao do ccci_fsd (gravacao de NVRAM) e desconexao do ccmni antes de entrar em S3
	if level == sleepLevelS3Max {
		s.sleepFn(2500 * time.Millisecond)
	} else {
		s.sleepFn(2 * time.Second)
	}

	// 4. Sempre limpa wakealarm antigo (inclusive quando timerSec == 0!) e programa RTC se houver timer
	var targetEpoch int64
	if s.rtcSupported() {
		if timerSec > 0 {
			if epoch, ok := s.readRTCEpoch(); ok {
				targetEpoch = epoch + int64(timerSec)
			}
		}
		s.armRTCWakealarm(targetEpoch)
	}
	_, _ = s.sh.Run("sync", 5*time.Second)

	// 5. Loop de guarda S3: ignora despertares espurios (CCIF0, ccci_fsd, DPMAIF, EBUSY, etc.)
	// e volta imediatamente para S3, acordando de verdade apenas por WPS, Timer RTC, botao fisico
	// ou se atingir o limite de seguranca de falhas consecutivas.
	tEnter := s.now()
	var (
		reason              string
		wakeDetail          string
		totalSpmSec         float64
		s3Attempts          int
		spuriousCount       int
		consecShortSpurious int
		spuriousDetails     []string
		lastS3Err           error
	)

	for {
		s3Attempts++
		preDmesgTS := s.readLastDmesgTS()
		preWPS, hasWPSCount := s.readWPSIRQCount()

		s3Err := os.WriteFile(filepath.Join(s.sysRoot, "power", "state"), []byte("mem\n"), 0o644)
		postWPS, _ := s.readWPSIRQCount()
		nowEpoch, hasEpoch := s.readRTCEpoch()
		rawReason, rawDetail, spmSec := s.parseWakeDmesgSince(preDmesgTS)
		if spmSec > 0 {
			totalSpmSec += spmSec
		}

		// Verifica se foi um despertar genuino
		if (hasWPSCount && postWPS > preWPS) || rawReason == "wps" {
			reason = "wps"
			wakeDetail = rawDetail
			lastS3Err = nil
			break
		}
		if timerSec > 0 && ((hasEpoch && targetEpoch > 0 && nowEpoch >= targetEpoch-2) ||
			(rawReason == "rtc" && (!hasEpoch || targetEpoch == 0 || nowEpoch >= targetEpoch-5 || totalSpmSec >= float64(timerSec)-3.0))) {
			reason = "rtc"
			wakeDetail = rawDetail
			lastS3Err = nil
			break
		}
		if rawReason == "button" {
			reason = "button"
			wakeDetail = rawDetail
			lastS3Err = nil
			break
		}

		// Em ambientes nao-Linux (testes sem kernel real), se dmesg retornou um motivo terminal conhecido ou erro sem IRQ, respeita
		if !s.isLinux() && rawReason == "rtc" {
			reason = "rtc"
			wakeDetail = rawDetail
			break
		}

		// Despertar espurio! Registra e tenta voltar para S3 com limite de seguranca.
		spuriousCount++
		if spmSec < sleepShortSpuriousSec {
			consecShortSpurious++
		} else {
			consecShortSpurious = 0
		}
		if s3Err != nil {
			lastS3Err = s3Err
			if rawReason == "unknown" {
				rawReason = "busy"
				rawDetail = s3Err.Error()
			}
		}
		log.Printf("sleep: despertar espúrio #%d (%s / %s, spm=%.1fs, err=%v) — voltando ao S3",
			spuriousCount, rawReason, rawDetail, spmSec, s3Err)
		if len(spuriousDetails) < 12 {
			spuriousDetails = append(spuriousDetails, fmt.Sprintf("#%d %s (%s, spm=%.1fs)", spuriousCount, rawReason, rawDetail, spmSec))
		}

		if consecShortSpurious >= sleepMaxShortSpurious || spuriousCount >= sleepMaxTotalSpurious {
			reason = rawReason
			if reason == "unknown" && lastS3Err != nil {
				reason = "error"
			}
			wakeDetail = rawDetail
			log.Printf("sleep: limite de despertares espúrios atingido (curtos=%d total=%d, %s / %s) — encerrando suspensão",
				consecShortSpurious, spuriousCount, reason, wakeDetail)
			break
		}

		// Pequena acomodacao para o evento espurio (ex.: ccci_fsd / pm_wakeup_pending) drenar
		s.sleepFn(1500 * time.Millisecond)

		// Re-checa se o usuario apertou WPS ou o timer expirou durante a acomodacao
		if postWPS2, ok := s.readWPSIRQCount(); ok && hasWPSCount && postWPS2 > preWPS {
			reason = "wps"
			lastS3Err = nil
			break
		}
		if timerSec > 0 && targetEpoch > 0 {
			if ep2, ok := s.readRTCEpoch(); ok {
				if ep2 >= targetEpoch-1 {
					reason = "rtc"
					lastS3Err = nil
					break
				}
				s.armRTCWakealarm(targetEpoch)
			}
		}

		// Se o modem causou o despertar espurio, confirma que continua desligado antes de re-suspender
		if rawReason == "modem" {
			if cf := s.readCFUN(s.sh); cf == 1 {
				log.Printf("sleep: modem voltou para CFUN=1 durante despertar espúrio — reaplicando suspensão do modem")
				usedSetMode = s.suspendModemForS3(level, savedDataSwitch)
				s.sleepFn(1500 * time.Millisecond)
			}
		}
	}

	tWake := s.now()

	// 6. Acordou! Restaura imediatamente autosleep, wakealarm, USB wakeup, LEDs e controle da ventoinha
	_ = os.WriteFile(autosleepPath, []byte("mem\n"), 0o644)
	s.armRTCWakealarm(0)
	s.restoreUSBWakeup(savedUSBWake)
	_ = os.WriteFile(filepath.Join(s.procRoot, "tp_led_switch"), []byte("1\n"), 0o644)
	if s.phoneLED != nil && s.phoneLEDEnabled != nil && s.phoneLEDEnabled() {
		s.phoneLED(true)
	}
	if s.fan != nil {
		if err := s.fan.ResumeFromSleep(); err != nil {
			log.Printf("sleep: aviso ao restaurar ventoinha: %v", err)
		}
	}

	// 7. Recuperacao PARALELA: modem + PDN + CLAT em runner proprio enquanto Wi-Fi sobe no runner principal!
	// Assim Ethernet/CLAT/PDN voltam imediatamente (~10-12s) sem esperar 2.4GHz+5GHz terminarem ifconfig up (~21s).
	var (
		wg         sync.WaitGroup
		pdnSec     float64
		pdnOK      bool
		modemOnSec float64
	)
	wg.Add(1)
	go func() {
		defer wg.Done()
		tM := s.now()
		s.restoreModemAfterS3(level, usedSetMode, savedDataSwitch)
		modemOnSec = roundN(s.now().Sub(tM).Seconds(), 1)
		if s.onPDNBack != nil {
			s.onPDNBack()
		}
		pdnSec, pdnOK = s.waitPDNReady(s.modemRunner(), tWake, 45*time.Second, savedDataSwitch)
		if s.onPDNBack != nil {
			s.onPDNBack()
		}
	}()

	tW := s.now()
	s.setWifiIfacesUp(wifiUp)
	wifiSec := roundN(s.now().Sub(tW).Seconds(), 1)
	wg.Wait()
	if diagPort > 0 && s.diagResume != nil {
		s.diagResume(diagPort)
	}
	if releaseVW != nil {
		releaseVW()
	}
	_ = os.Remove(s.stateFile)

	dur := totalSpmSec
	if dur <= 0 {
		dur = roundN(tWake.Sub(tEnter).Seconds(), 1)
	}
	rec := SleepRecord{
		Level:         level,
		LevelLabel:    sleepLevelLabel(level),
		StartedAt:     now.Unix(),
		WokeAt:        tWake.Unix(),
		DurationSec:   roundN(dur, 1),
		WakeReason:    reason,
		WakeDetail:    wakeDetail,
		SpuriousWakes: spuriousCount,
		WifiSec:       wifiSec,
		PdnSec:        pdnSec,
		PdnOK:         pdnOK,
		Phases: &SleepPhases{
			WifiDownSec:     wifiDownSec,
			ModemOffSec:     modemOffSec,
			UsedSetMode:     usedSetMode,
			S3Attempts:      s3Attempts,
			ModemOnSec:      modemOnSec,
			WifiUpSec:       wifiSec,
			SpuriousDetails: spuriousDetails,
		},
	}
	if lastS3Err != nil {
		rec.Error = lastS3Err.Error()
	} else if consecShortSpurious >= sleepMaxShortSpurious && wakeDetail != "" {
		rec.Error = fmt.Sprintf("Suspensão interrompida após %d despertares espúrios (%s)", consecShortSpurious, wakeDetail)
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
	if s.onWake != nil && source != "diag" {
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
	case "button":
		return "Botão"
	case "busy":
		return "Ocupado"
	case "error":
		return "Falha S3"
	default:
		return reason
	}
}

var _ = errors.New
