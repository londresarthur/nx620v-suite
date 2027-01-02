package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

type fakeSleepRunner struct {
	mu      sync.Mutex
	cmds    []string
	dmesg   string
	pingOK  bool
	onAT    func(cmd string) (string, error)
}

func (f *fakeSleepRunner) Run(script string, _ time.Duration) (string, error) {
	f.mu.Lock()
	f.cmds = append(f.cmds, script)
	dmesg := f.dmesg
	pingOK := f.pingOK
	onAT := f.onAT
	f.mu.Unlock()

	if strings.Contains(script, "send_at_cmd") && onAT != nil {
		return onAT(script)
	}
	if strings.Contains(script, "dmesg |") {
		return dmesg, nil
	}
	if strings.Contains(script, "ping -c 1") {
		if pingOK {
			return "OK\n", nil
		}
		return "", nil
	}
	return "OK\n", nil
}

func setupFakeSysfs(t *testing.T, s3, rtc, wpsEnabled bool) (string, string, string) {
	t.Helper()
	root := t.TempDir()
	sys := filepath.Join(root, "sys")
	proc := filepath.Join(root, "proc")
	state := filepath.Join(root, "nx_sleep_state.json")

	mustWrite := func(rel, content string) {
		p := filepath.Join(root, rel)
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(content), 0o644); err != nil {
			t.Fatal(err)
		}
	}

	if s3 {
		mustWrite("sys/power/state", "freeze mem disk\n")
		mustWrite("sys/power/mem_sleep", "s2idle [deep]\n")
		mustWrite("sys/power/autosleep", "mem\n")
	}
	if rtc {
		mustWrite("sys/class/rtc/rtc0/wakealarm", "0\n")
		mustWrite("sys/class/rtc/rtc0/since_epoch", "1262304000\n")
	}
	wpsVal := "disabled\n"
	if wpsEnabled {
		wpsVal = "enabled\n"
	}
	mustWrite("sys/kernel/irq/134/wakeup", wpsVal)
	mustWrite("sys/class/net/rai0/flags", "0x1303\n")
	mustWrite("sys/class/net/rai6/flags", "0x1103\n")
	mustWrite("sys/class/net/ra0/flags", "0x1002\n")
	mustWrite("sys/devices/system/cpu/cpu0/cpufreq/scaling_governor", "schedutil\n")
	mustWrite("proc/tp_led_switch", "1\n")
	mustWrite("proc/version", "Linux version 4.19.205 (gcc)\n")
	mustWrite("proc/modules", "fan_speed 16384 0 - Live 0x0\n")
	mustWrite("proc/interrupts", "134: 5 0 0 0 mt-eint 7 Edge WPS_KEY\n")

	return sys, proc, state
}

func TestSleepS3SafetyBlocksWithoutWPSOrTimer(t *testing.T) {
	sys, proc, state := setupFakeSysfs(t, true, true, false)
	sh := &fakeSleepRunner{pingOK: true}
	svc := NewSleepService(NewModem(sh), nil, nil, nil)
	svc.sysRoot, svc.procRoot, svc.stateFile = sys, proc, state
	svc.isLinux = func() bool { return false } // evita tentar insmod real no teste
	svc.sleepFn = func(time.Duration) {}

	if _, err := svc.StartSleep(sleepLevelS3Fast, 0, "ui"); err == nil {
		t.Fatal("esperava bloqueio de S3 sem WPS e sem timer")
	}

	// Com timer RTC definido, deve liberar mesmo sem WPS (com wps_warning=true)
	res, err := svc.StartSleep(sleepLevelS3Fast, 600, "ui")
	if err != nil {
		t.Fatalf("esperava permitir S3 com timer RTC quando WPS indisponível: %v", err)
	}
	if !boolean(res["wps_warning"]) {
		t.Fatalf("esperava wps_warning=true, obtido %v", res)
	}

	// Aguarda goroutine do ciclo S3 concluir
	deadline := time.Now().Add(2 * time.Second)
	for time.Now().Before(deadline) {
		st := svc.Status()
		if !boolean(st["sleeping"]) && !boolean(st["transitioning"]) && st["last_sleep"] != nil {
			break
		}
		time.Sleep(10 * time.Millisecond)
	}
	st := svc.Status()
	if st["last_sleep"] == nil {
		t.Fatal("esperava last_sleep preenchido após ciclo S3")
	}
}

func TestSleepS3FastAndMaxCycleAndDmesgParse(t *testing.T) {
	sys, proc, state := setupFakeSysfs(t, true, true, true)
	sh := &fakeSleepRunner{
		pingOK: true,
		dmesg:  "[ 735.13] [SPM] Suspended for 14.500 seconds\n[ 735.71] Resume caused by IRQ 134, WPS_KEY\n",
	}
	svc := NewSleepService(NewModem(sh), nil, nil, nil)
	svc.sysRoot, svc.procRoot, svc.stateFile = sys, proc, state
	svc.isLinux = func() bool { return true }
	svc.sleepFn = func(time.Duration) {}

	// Executa S3 Máximo (CFUN=0) sincronamente via runS3Cycle
	svc.runS3Cycle(sleepLevelS3Max, 3600, "ui")

	sh.mu.Lock()
	joined := strings.Join(sh.cmds, "\n")
	sh.mu.Unlock()

	if !strings.Contains(joined, "AT+CFUN=0") || !strings.Contains(joined, "AT+CFUN=1") {
		t.Fatalf("esperava AT+CFUN=0 e AT+CFUN=1, comandos:\n%s", joined)
	}
	if !strings.Contains(joined, "ifconfig 'rai0' down") || !strings.Contains(joined, "ifconfig 'rai0' up") {
		t.Fatalf("esperava ifconfig rai0 down e up, comandos:\n%s", joined)
	}
	if strings.Contains(joined, "'ra0'") {
		t.Fatalf("não deveria mexer na interface ra0 que estava down")
	}

	st := svc.Status()
	rec, ok := st["last_sleep"].(*SleepRecord)
	if !ok || rec == nil {
		t.Fatalf("esperava SleepRecord, obtido %#v", st["last_sleep"])
	}
	if rec.WakeReason != "wps" {
		t.Fatalf("esperava WakeReason=wps, obtido %q", rec.WakeReason)
	}
	if rec.DurationSec != 14.5 {
		t.Fatalf("esperava DurationSec=14.5, obtido %v", rec.DurationSec)
	}
	if !rec.PdnOK {
		t.Fatal("esperava PdnOK=true")
	}
	if got := readTrimFile(filepath.Join(sys, "power", "autosleep")); got != "mem" {
		t.Fatalf("autosleep deveria voltar para mem, obtido %q", got)
	}
	if got := readTrimFile(filepath.Join(proc, "tp_led_switch")); got != "1" {
		t.Fatalf("LED deveria voltar para 1, obtido %q", got)
	}
	if _, err := os.Stat(state); !os.IsNotExist(err) {
		t.Fatal("arquivo volátil de estado deveria ser removido ao acordar")
	}
}

func TestSleepEcoModeAndWakeAndSMSDetection(t *testing.T) {
	sys, proc, state := setupFakeSysfs(t, true, true, true)
	sh := &fakeSleepRunner{pingOK: true}
	svc := NewSleepService(NewModem(sh), nil, nil, nil)
	svc.sysRoot, svc.procRoot, svc.stateFile = sys, proc, state
	svc.isLinux = func() bool { return true }
	svc.sleepFn = func(time.Duration) {}

	svc.enterEco(0, "ui")

	st := svc.Status()
	if !boolean(st["sleeping"]) || str(st["level"]) != sleepLevelEco {
		t.Fatalf("esperava sleeping=true level=eco, obtido %v", st)
	}
	if got := readTrimFile(filepath.Join(sys, "devices", "system", "cpu", "cpu0", "cpufreq", "scaling_governor")); got != "powersave" {
		t.Fatalf("esperava governor=powersave, obtido %q", got)
	}
	if got := readTrimFile(filepath.Join(proc, "tp_led_switch")); got != "0" {
		t.Fatalf("esperava LED=0, obtido %q", got)
	}

	if _, err := svc.Wake("telegram"); err != nil {
		t.Fatalf("Wake falhou: %v", err)
	}
	st = svc.Status()
	if boolean(st["sleeping"]) {
		t.Fatal("esperava sleeping=false após Wake")
	}
	if got := readTrimFile(filepath.Join(sys, "devices", "system", "cpu", "cpu0", "cpufreq", "scaling_governor")); got != "schedutil" {
		t.Fatalf("esperava governor restaurado para schedutil, obtido %q", got)
	}
	rec, _ := st["last_sleep"].(*SleepRecord)
	if rec == nil || rec.WakeReason != "telegram" || rec.PdnSec != 0 {
		t.Fatalf("registro pós-eco inesperado: %#v", rec)
	}

	if !isWakeSMSText("acordar") || !isWakeSMSText("Por favor WAKE agora") || isWakeSMSText("Oi tudo bem") {
		t.Fatal("detecção de palavra-chave SMS falhou")
	}
}

func TestSleepRecoverOnStartupRestoresInterruptedState(t *testing.T) {
	sys, proc, state := setupFakeSysfs(t, true, true, true)
	sh := &fakeSleepRunner{pingOK: true}
	svc := NewSleepService(NewModem(sh), nil, nil, nil)
	svc.sysRoot, svc.procRoot, svc.stateFile = sys, proc, state
	svc.isLinux = func() bool { return true }
	svc.sleepFn = func(time.Duration) {}

	// Simula estado interrompido em disco (/tmp/nx_sleep_state.json) com LED apagado e autosleep off
	_ = os.WriteFile(filepath.Join(proc, "tp_led_switch"), []byte("0\n"), 0o644)
	_ = os.WriteFile(filepath.Join(sys, "power", "autosleep"), []byte("off\n"), 0o644)
	_ = os.WriteFile(filepath.Join(sys, "devices", "system", "cpu", "cpu0", "cpufreq", "scaling_governor"), []byte("powersave\n"), 0o644)
	b, _ := json.Marshal(sleepVolatileState{
		Level:     sleepLevelS3Fast,
		SavedWifi: []string{"rai0", "rai6"},
		SavedGov:  "schedutil",
		StartedAt: time.Now().Add(-5 * time.Minute).Unix(),
	})
	_ = os.WriteFile(state, b, 0o600)

	svc.RecoverOnStartup()

	if _, err := os.Stat(state); !os.IsNotExist(err) {
		t.Fatal("stateFile deveria ter sido removido após RecoverOnStartup")
	}
	if got := readTrimFile(filepath.Join(proc, "tp_led_switch")); got != "1" {
		t.Fatalf("LED deveria ter sido restaurado para 1, obtido %q", got)
	}
	if got := readTrimFile(filepath.Join(sys, "power", "autosleep")); got != "mem" {
		t.Fatalf("autosleep deveria ter sido restaurado para mem, obtido %q", got)
	}
	sh.mu.Lock()
	joined := strings.Join(sh.cmds, "\n")
	sh.mu.Unlock()
	if !strings.Contains(joined, "AT+CFUN=1") || !strings.Contains(joined, "ifconfig 'rai0' up") {
		t.Fatalf("RecoverOnStartup deveria restaurar AT+CFUN=1 e Wi-Fi UP, comandos:\n%s", joined)
	}
}

func TestSleepS3SuspendsAndResumesFanDiagAndPhoneLED(t *testing.T) {
	sys, proc, state := setupFakeSysfs(t, true, true, true)
	sh := &fakeSleepRunner{
		pingOK: true,
		dmesg:  "[ 100.1] [SPM] Suspended for 10.000 seconds\n[ 100.6] Resume caused by IRQ 134, WPS_KEY\n",
	}
	st, err := openStore(filepath.Join(t.TempDir(), "config.json"))
	if err != nil {
		t.Fatal(err)
	}
	m := NewModem(sh)
	fan := NewFan(m, st)
	// Simula cooler rodando em manual TURBO (gear 3) antes de suspender
	if _, err := fan.setMode(fanReq{Mode: "manual", Gear: iPtr(3)}); err != nil {
		t.Fatal(err)
	}

	var (
		ledCalls    []bool
		diagPaused  bool
		diagResumed int
		pdnBackHit  bool
	)
	svc := NewSleepService(m, nil, nil, nil)
	svc.sysRoot, svc.procRoot, svc.stateFile = sys, proc, state
	svc.isLinux = func() bool { return true }
	svc.sleepFn = func(time.Duration) {}
	svc.fan = fan
	svc.phoneLED = func(on bool) { ledCalls = append(ledCalls, on) }
	svc.phoneLEDEnabled = func() bool { return true }
	svc.diagPause = func() int { diagPaused = true; return 10001 }
	svc.diagResume = func(p int) { diagResumed = p }
	svc.onPDNBack = func() { pdnBackHit = true }

	svc.runS3Cycle(sleepLevelS3Fast, 0, "ui")

	sh.mu.Lock()
	cmds := append([]string(nil), sh.cmds...)
	sh.mu.Unlock()
	joined := strings.Join(cmds, "\n")

	idxFan0 := strings.Index(joined, "/lib/fan_speed set 0")
	idxCFUN4 := strings.Index(joined, "AT+CFUN=4")
	idxFan3Last := strings.LastIndex(joined, "/lib/fan_speed set 3")
	if idxFan0 < 0 || idxCFUN4 < 0 || idxFan0 > idxCFUN4 {
		t.Fatalf("esperava /lib/fan_speed set 0 antes de AT+CFUN=4, cmds:\n%s", joined)
	}
	if idxFan3Last < idxFan0 {
		t.Fatalf("esperava restaurar /lib/fan_speed set 3 ao acordar, cmds:\n%s", joined)
	}
	if !diagPaused || diagResumed != 10001 {
		t.Fatalf("esperava pausar e retomar diag-stream na porta 10001 (paused=%v resumed=%d)", diagPaused, diagResumed)
	}
	if !pdnBackHit {
		t.Fatal("esperava chamar onPDNBack (CLAT reconcile) ao acordar")
	}
	if len(ledCalls) != 2 || ledCalls[0] != false || ledCalls[1] != true {
		t.Fatalf("esperava phoneLED [false, true], obtido %v", ledCalls)
	}
	if svc.IsSleepingOrTransitioning() || svc.InS3() {
		t.Fatal("esperava flags de sleep limpas após acordar")
	}
}
