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
	mu           sync.Mutex
	cmds         []string
	dmesg        string
	dmesgSeq     []string
	dmesgTail    string
	dmesgIdx     int
	pingOK       bool
	cfunVal      int
	dataSwitch   int
	connStat     string
	onAT         func(cmd string) (string, error)
}

func (f *fakeSleepRunner) Run(script string, _ time.Duration) (string, error) {
	f.mu.Lock()
	f.cmds = append(f.cmds, script)
	dmesg := f.dmesg
	dmesgTail := f.dmesgTail
	pingOK := f.pingOK
	onAT := f.onAT
	if f.connStat == "" {
		f.connStat = "disconnected"
	}
	connStat := f.connStat
	ds := f.dataSwitch
	if ds == 0 && !strings.Contains(strings.Join(f.cmds, "\n"), "set_data_switch 0") {
		ds = 1
	}

	if strings.Contains(script, "set_mode 1") {
		f.cfunVal = 0
		f.connStat = "disconnected"
		f.mu.Unlock()
		return "Set modem mode: 1, result is 0.\n", nil
	}
	if strings.Contains(script, "set_mode 0") {
		f.cfunVal = 1
		f.connStat = "connected"
		f.mu.Unlock()
		return "Set modem mode: 0, result is 0.\n", nil
	}
	if strings.Contains(script, "set_data_switch 0") {
		f.dataSwitch = 0
		f.connStat = "disconnected"
		f.mu.Unlock()
		return "Set data switch to 0, result is 0.\n", nil
	}
	if strings.Contains(script, "set_data_switch 1") {
		f.dataSwitch = 1
		f.connStat = "connected"
		f.mu.Unlock()
		return "Set data switch to 1, result is 0.\n", nil
	}
	if strings.Contains(script, "get_data_switch") {
		f.mu.Unlock()
		if ds == 0 {
			return "The data switch is 0.\n", nil
		}
		return "The data switch is 1.\n", nil
	}
	if strings.Contains(script, "get_conn_stat") {
		f.mu.Unlock()
		return "The connection status is " + connStat + ".\n", nil
	}
	if strings.Contains(script, "AT+CFUN=4") {
		f.cfunVal = 4
		f.mu.Unlock()
		return "OK\n", nil
	}
	if strings.Contains(script, "AT+CFUN=0") {
		f.cfunVal = 0
		f.mu.Unlock()
		return "OK\n", nil
	}
	if strings.Contains(script, "AT+CFUN=1") {
		f.cfunVal = 1
		f.mu.Unlock()
		return "OK\n", nil
	}
	if strings.Contains(script, "AT+CFUN?") {
		v := f.cfunVal
		f.mu.Unlock()
		return "+CFUN: " + string(rune('0'+v)) + "\nOK\n", nil
	}
	if strings.Contains(script, "dmesg | tail -n 5") {
		f.mu.Unlock()
		return dmesgTail, nil
	}
	if strings.Contains(script, "dmesg | grep") {
		if len(f.dmesgSeq) > 0 {
			idx := f.dmesgIdx
			if idx >= len(f.dmesgSeq) {
				idx = len(f.dmesgSeq) - 1
			}
			f.dmesgIdx++
			out := f.dmesgSeq[idx]
			f.mu.Unlock()
			return out, nil
		}
		f.mu.Unlock()
		return dmesg, nil
	}
	f.mu.Unlock()

	if strings.Contains(script, "send_at_cmd") && onAT != nil {
		return onAT(script)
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
	mustWrite("sys/kernel/irq/134/actions", "WPS_KEY\n")
	mustWrite("sys/devices/platform/11201000.usb/power/wakeup", "enabled\n")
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
	sh := &fakeSleepRunner{
		pingOK:  true,
		cfunVal: 1,
		dmesg:   "[ 100.1] PM: suspend entry (deep)\n[ 100.5] [SPM] Suspended for 600.000 seconds\n[ 100.7] Resume caused by IRQ 343, rcs_irq\n",
	}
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

func TestSleepS3MaxUsesSetMode1AndCleanOrder(t *testing.T) {
	sys, proc, state := setupFakeSysfs(t, true, true, true)
	sh := &fakeSleepRunner{
		pingOK:  true,
		cfunVal: 1,
		dmesg:   "[ 734.50] PM: suspend entry (deep)\n[ 735.13] [SPM] Suspended for 14.500 seconds\n[ 735.71] Resume caused by IRQ 134, WPS_KEY\n",
	}
	svc := NewSleepService(NewModem(sh), nil, nil, nil)
	svc.sysRoot, svc.procRoot, svc.stateFile = sys, proc, state
	svc.isLinux = func() bool { return true }
	svc.sleepFn = func(time.Duration) {}

	// Executa S3 Máximo sincronamente via runS3Cycle
	svc.runS3Cycle(sleepLevelS3Max, 3600, "ui")

	sh.mu.Lock()
	joined := strings.Join(sh.cmds, "\n")
	sh.mu.Unlock()

	// set_data_switch 0 (com Wi-Fi/cos quietos) -> Wi-Fi down (MBSS rai6 antes de rai0) -> set_mode 1
	idxSw0 := strings.Index(joined, "mobile_cli set_data_switch 0")
	idxRai6Down := strings.Index(joined, "ifconfig 'rai6' down")
	idxRai0Down := strings.Index(joined, "ifconfig 'rai0' down")
	idxSetMode1 := strings.Index(joined, "mobile_cli set_mode 1")
	idxSetMode0 := strings.Index(joined, "mobile_cli set_mode 0")
	idxSw1 := strings.Index(joined, "mobile_cli set_data_switch 1")
	idxRai0Up := strings.Index(joined, "ifconfig 'rai0' up")
	idxRai6Up := strings.Index(joined, "ifconfig 'rai6' up")

	if idxSw0 < 0 || idxRai6Down < 0 || idxRai0Down < 0 || !(idxSw0 < idxRai6Down && idxRai6Down < idxRai0Down) {
		t.Fatalf("esperava set_data_switch 0 -> ifconfig rai6 down -> rai0 down, comandos:\n%s", joined)
	}
	if idxSetMode1 < 0 || idxSetMode1 < idxRai0Down {
		t.Fatalf("esperava mobile_cli set_mode 1 depois do Wi-Fi down, comandos:\n%s", joined)
	}
	if strings.Contains(joined, "AT+CFUN=0") {
		t.Fatalf("não deveria enviar AT+CFUN=0 cru (dispara RG500L CFUN 01), comandos:\n%s", joined)
	}
	if idxSetMode0 < 0 || idxSetMode0 < idxSetMode1 || idxSw1 < 0 || idxSw1 < idxSetMode0 {
		t.Fatalf("esperava mobile_cli set_mode 0 seguido de set_data_switch 1 ao acordar, comandos:\n%s", joined)
	}
	if idxRai0Up < 0 || idxRai6Up < 0 || idxRai0Up > idxRai6Up {
		t.Fatalf("esperava ifconfig rai0 up antes de rai6 up ao acordar, comandos:\n%s", joined)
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
	if got := readTrimFile(filepath.Join(sys, "devices", "platform", "11201000.usb", "power", "wakeup")); got != "enabled" {
		t.Fatalf("USB wakeup deveria ser restaurado para enabled, obtido %q", got)
	}
	if got := readTrimFile(filepath.Join(proc, "tp_led_switch")); got != "1" {
		t.Fatalf("LED deveria voltar para 1, obtido %q", got)
	}
	if _, err := os.Stat(state); !os.IsNotExist(err) {
		t.Fatal("arquivo volátil de estado deveria ser removido ao acordar")
	}
}

func TestSleepS3FastUsesSetDataSwitchAndCFUN4(t *testing.T) {
	sys, proc, state := setupFakeSysfs(t, true, true, true)
	sh := &fakeSleepRunner{
		pingOK:  true,
		cfunVal: 1,
		dmesg:   "[ 300.10] PM: suspend entry (deep)\n[ 300.50] [SPM] Suspended for 45.000 seconds\n[ 300.70] pm_system_irq_wakeup: 134 triggered WPS_KEY\n",
	}
	svc := NewSleepService(NewModem(sh), nil, nil, nil)
	svc.sysRoot, svc.procRoot, svc.stateFile = sys, proc, state
	svc.isLinux = func() bool { return true }
	svc.sleepFn = func(time.Duration) {}

	// Sem timer (timerSec=0): também deve limpar wakealarm antigo!
	_ = os.WriteFile(filepath.Join(sys, "class", "rtc", "rtc0", "wakealarm"), []byte("1262309999\n"), 0o644)

	svc.runS3Cycle(sleepLevelS3Fast, 0, "ui")

	sh.mu.Lock()
	joined := strings.Join(sh.cmds, "\n")
	sh.mu.Unlock()

	idxWifiDown := strings.Index(joined, "ifconfig 'rai0' down")
	idxSw0 := strings.Index(joined, "mobile_cli set_data_switch 0")
	idxCFUN4 := strings.Index(joined, "AT+CFUN=4")
	idxCFUN1 := strings.Index(joined, "AT+CFUN=1")
	idxSw1 := strings.Index(joined, "mobile_cli set_data_switch 1")

	if idxSw0 < 0 || idxWifiDown < 0 || idxCFUN4 < 0 || !(idxSw0 < idxWifiDown && idxWifiDown < idxCFUN4) {
		t.Fatalf("ordem incorreta no S3 Rápido (esperava set_data_switch 0 -> Wi-Fi down -> AT+CFUN=4):\n%s", joined)
	}
	if idxCFUN1 < 0 || idxSw1 < 0 || idxCFUN1 > idxSw1 {
		t.Fatalf("esperava AT+CFUN=1 seguido de set_data_switch 1 ao acordar:\n%s", joined)
	}
	if got := readTrimFile(filepath.Join(sys, "class", "rtc", "rtc0", "wakealarm")); got != "0" {
		t.Fatalf("wakealarm deveria ter sido zerado quando timerSec=0, obtido %q", got)
	}

	st := svc.Status()
	rec, _ := st["last_sleep"].(*SleepRecord)
	if rec == nil || rec.WakeReason != "wps" || rec.DurationSec != 45.0 {
		t.Fatalf("esperava wps / 45.0s, obtido %#v", rec)
	}
}

func TestSleepS3GuardLoopRetriesSpuriousWakeupsUntilWPS(t *testing.T) {
	sys, proc, state := setupFakeSysfs(t, true, true, true)
	sh := &fakeSleepRunner{
		pingOK:  true,
		cfunVal: 1,
		dmesgSeq: []string{
			"[ 400.0] PM: suspend entry (deep)\n[ 400.3] [SPM] suspend wake up by  R12_CCIF0_EVENT\n[ 400.4] [SPM] Suspended for 1.200 seconds\n",
			"[ 402.0] PM: suspend entry (deep)\n[ 402.3] [SPM] suspend wake up by  R12_CCIF0_EVENT\n[ 402.4] [SPM] Suspended for 1.800 seconds\n",
			"[ 404.0] PM: suspend entry (deep)\n[ 404.3] [SPM] Suspended for 60.000 seconds\n[ 404.5] Resume caused by IRQ 134, WPS_KEY\n",
		},
	}
	svc := NewSleepService(NewModem(sh), nil, nil, nil)
	svc.sysRoot, svc.procRoot, svc.stateFile = sys, proc, state
	svc.isLinux = func() bool { return true }
	svc.sleepFn = func(time.Duration) {}

	svc.runS3Cycle(sleepLevelS3Fast, 0, "ui")

	st := svc.Status()
	rec, _ := st["last_sleep"].(*SleepRecord)
	if rec == nil {
		t.Fatal("esperava last_sleep")
	}
	if rec.WakeReason != "wps" {
		t.Fatalf("esperava WakeReason=wps após ignorar 2 despertares espúrios, obtido %q", rec.WakeReason)
	}
	if rec.SpuriousWakes != 2 {
		t.Fatalf("esperava SpuriousWakes=2, obtido %d", rec.SpuriousWakes)
	}
	if rec.DurationSec != 63.0 {
		t.Fatalf("esperava DurationSec somado 63.0s (1.2+1.8+60.0), obtido %v", rec.DurationSec)
	}
}

func TestSleepS3GuardLoopStopsAtSafetyCap(t *testing.T) {
	sys, proc, state := setupFakeSysfs(t, true, true, true)
	sh := &fakeSleepRunner{
		pingOK:  true,
		cfunVal: 1,
		dmesg:   "[ 500.0] PM: suspend entry (deep)\n[ 500.2] [SPM] suspend wake up by  R12_CCIF0_EVENT\n[ 500.3] [SPM] Suspended for 0.800 seconds\n",
	}
	svc := NewSleepService(NewModem(sh), nil, nil, nil)
	svc.sysRoot, svc.procRoot, svc.stateFile = sys, proc, state
	svc.isLinux = func() bool { return true }
	svc.sleepFn = func(time.Duration) {}

	svc.runS3Cycle(sleepLevelS3Fast, 0, "ui")

	st := svc.Status()
	rec, _ := st["last_sleep"].(*SleepRecord)
	if rec == nil {
		t.Fatal("esperava last_sleep")
	}
	if rec.WakeReason != "modem" {
		t.Fatalf("esperava WakeReason=modem ao atingir limite de segurança, obtido %q", rec.WakeReason)
	}
	if rec.SpuriousWakes != sleepMaxShortSpurious {
		t.Fatalf("esperava SpuriousWakes=%d, obtido %d", sleepMaxShortSpurious, rec.SpuriousWakes)
	}
	if rec.Error == "" || !strings.Contains(rec.WakeDetail, "R12_CCIF0_EVENT") {
		t.Fatalf("esperava detalhe do despertar espúrio em Error/WakeDetail, obtido err=%q detail=%q", rec.Error, rec.WakeDetail)
	}
}

func TestSleepDmesgParserIgnoresStalePreviousCycles(t *testing.T) {
	sys, proc, state := setupFakeSysfs(t, true, true, true)
	sh := &fakeSleepRunner{
		dmesg: "[ 100.0] PM: suspend entry (deep)\n[ 100.5] [SPM] Suspended for 42.000 seconds\n[ 100.7] Resume caused by IRQ 134, WPS_KEY\n",
	}
	svc := NewSleepService(NewModem(sh), nil, nil, nil)
	svc.sysRoot, svc.procRoot, svc.stateFile = sys, proc, state

	// preDmesgTS = 120.0 (mais recente que o ciclo antigo em 100.x): deve ignorar tudo!
	reason, _, spmSec := svc.parseWakeDmesgSince(120.0)
	if reason != "unknown" || spmSec != 0 {
		t.Fatalf("esperava ignorar dmesg antigo (unknown / 0), obtido reason=%q spm=%.1f", reason, spmSec)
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
	sh := &fakeSleepRunner{pingOK: true, cfunVal: 0}
	svc := NewSleepService(NewModem(sh), nil, nil, nil)
	svc.sysRoot, svc.procRoot, svc.stateFile = sys, proc, state
	svc.isLinux = func() bool { return true }
	svc.sleepFn = func(time.Duration) {}

	// Simula estado interrompido em disco (/tmp/nx_sleep_state.json) com LED apagado, USB wakeup disabled e autosleep off
	_ = os.WriteFile(filepath.Join(proc, "tp_led_switch"), []byte("0\n"), 0o644)
	_ = os.WriteFile(filepath.Join(sys, "power", "autosleep"), []byte("off\n"), 0o644)
	_ = os.WriteFile(filepath.Join(sys, "devices", "platform", "11201000.usb", "power", "wakeup"), []byte("disabled\n"), 0o644)
	_ = os.WriteFile(filepath.Join(sys, "devices", "system", "cpu", "cpu0", "cpufreq", "scaling_governor"), []byte("powersave\n"), 0o644)
	wantData := true
	b, _ := json.Marshal(sleepVolatileState{
		Level:           sleepLevelS3Fast,
		SavedWifi:       []string{"rai0", "rai6"},
		SavedGov:        "schedutil",
		SavedDataSwitch: &wantData,
		SavedUSBWake:    "enabled",
		StartedAt:       time.Now().Add(-5 * time.Minute).Unix(),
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
	if got := readTrimFile(filepath.Join(sys, "devices", "platform", "11201000.usb", "power", "wakeup")); got != "enabled" {
		t.Fatalf("USB wakeup deveria ter sido restaurado para enabled, obtido %q", got)
	}
	sh.mu.Lock()
	joined := strings.Join(sh.cmds, "\n")
	sh.mu.Unlock()
	if !strings.Contains(joined, "AT+CFUN=1") || !strings.Contains(joined, "set_data_switch 1") || !strings.Contains(joined, "ifconfig 'rai0' up") {
		t.Fatalf("RecoverOnStartup deveria restaurar AT+CFUN=1, set_data_switch 1 e Wi-Fi UP, comandos:\n%s", joined)
	}
}

func TestSleepS3SuspendsAndResumesFanDiagAndPhoneLED(t *testing.T) {
	sys, proc, state := setupFakeSysfs(t, true, true, true)
	sh := &fakeSleepRunner{
		pingOK:  true,
		cfunVal: 1,
		dmesg:   "[ 99.8] PM: suspend entry (deep)\n[ 100.1] [SPM] Suspended for 10.000 seconds\n[ 100.6] Resume caused by IRQ 134, WPS_KEY\n",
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
		pdnBackHit  int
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
	svc.onPDNBack = func() { pdnBackHit++ }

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
	if pdnBackHit < 1 {
		t.Fatal("esperava chamar onPDNBack (CLAT reconcile) ao acordar")
	}
	if len(ledCalls) != 2 || ledCalls[0] != false || ledCalls[1] != true {
		t.Fatalf("esperava phoneLED [false, true], obtido %v", ledCalls)
	}
	if svc.IsSleepingOrTransitioning() || svc.InS3() {
		t.Fatal("esperava flags de sleep limpas após acordar")
	}
}
