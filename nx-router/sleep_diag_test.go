package main

import (
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestSanitizeSleepDiagTextRemovesAllSecretsAndKeepsDiagnostics(t *testing.T) {
	in := strings.Join([]string{
		`Sat Jan  2 11:57:21 2027 [ 1493.032] [SPM] suspend wake up by R12_CCIF0_EVENT`,
		`Resume caused by IRQ 134, WPS_KEY and IRQ 343, rcs_irq`,
		`inet addr:198.51.100.42 Mask:255.255.255.248 default via 203.0.113.54 dev ccmni1`,
		`ping 1.1.1.1 ok, LAN 192.168.1.1, clat 192.0.0.4, lo 127.0.0.1`,
		`inet6 2001:db8:1929:5707:18f6:fa97:3c0e:bc48/64 fe80::8e90:2dff:fee1:ab28/64 2606:4700:4700::1111`,
		`BSSID AA:BB:CC:DD:EE:FF HWaddr 02-11-22-33-44-55`,
		`+C5GREG: 2,1,"01AB23","0123456789",11,5`,
		`[RIL-NW] ps_state[1], plmn[72410], lac[150613], lac_tac[24c55], ci[1670273617], cell_id = 1638e5a50`,
		`IRQ 10 (+120): GICv3 438 Level 0000:01:00.0`,
		`IMEI 351234567890123 ICCID 8955100001234567890`,
		`https://www.duckdns.org/update?domains=myrouter&token=abc123secret`,
		`bot123456:AAH_super_secret_token password=mysecretpin`,
	}, "\n")

	out := sanitizeSleepDiagText(in)

	mustNotContain := []string{
		"198.51.100.42",
		"203.0.113.54",
		"2001:db8:1929",
		"AA:BB:CC:DD:EE:FF",
		"02-11-22-33-44-55",
		"01AB23",
		"0123456789",
		"150613",
		"24c55",
		"1670273617",
		"1638e5a50",
		"351234567890123",
		"8955100001234567890",
		"duckdns.org",
		"abc123secret",
		"AAH_super_secret_token",
		"mysecretpin",
	}
	for _, bad := range mustNotContain {
		if strings.Contains(out, bad) {
			t.Errorf("sanitização vazou %q no output:\n%s", bad, out)
		}
	}

	mustKeep := []string{
		"11:57:21",
		"R12_CCIF0_EVENT",
		"IRQ 134",
		"IRQ 343",
		"1.1.1.1",
		"192.168.1.1",
		"192.0.0.4",
		"127.0.0.1",
		"fe80::",
		"2606:4700:4700::1111",
		"0000:01:00.0",
		"ps_state[1]",
		"plmn[72410]",
		"+C5GREG: 2,1",
	}
	for _, keep := range mustKeep {
		if !strings.Contains(out, keep) {
			t.Errorf("sanitização removeu dado diagnóstico útil %q no output:\n%s", keep, out)
		}
	}
}

func TestSleepDiagRunsFullSuiteAndWritesSanitizedMarkdown(t *testing.T) {
	sys, proc, state := setupFakeSysfs(t, true, true, true)
	sh := &fakeSleepRunner{
		pingOK:  true,
		cfunVal: 1,
		dmesg:   "[ 100.0] PM: suspend entry (deep)\n[ 100.5] [SPM] Suspended for 19.200 seconds\n[ 100.7] Resume caused by IRQ 343, rcs_irq\n",
	}
	svc := NewSleepService(NewModem(sh), nil, nil, nil)
	svc.sysRoot, svc.procRoot, svc.stateFile = sys, proc, state
	svc.isLinux = func() bool { return true }
	svc.sleepFn = func(time.Duration) {}

	// Runner que também responde P6=1 P4=1 NAT4=1 para probeConnectivity
	diagSh := &diagFakeRunner{base: sh}
	svc.sh = diagSh
	svc.modem.sh = diagSh

	diag := NewSleepDiagService(svc, diagSh, func() M {
		return M{"clat_active": false, "wg_active": false, "fan_summary": "curve (gear 1)"}
	}, nil)
	diag.reportPath = filepath.Join(t.TempDir(), "nx_sleep_diag_last.md")
	diag.sleepFn = func(time.Duration) {}
	diag.ecoTimerSec = 1
	diag.s3FastTimerSec = 20
	diag.s3MaxTimerSec = 20
	diag.postWaitSec = 1

	// Executa sincronamente a suíte completa (Eco + S3 Rápido + S3 Máximo)
	st, err := diag.Start(true)
	if err != nil {
		t.Fatalf("Start falhou: %v", err)
	}
	if !boolean(st["running"]) {
		t.Fatalf("esperava running=true, obtido %v", st)
	}

	deadline := time.Now().Add(8 * time.Second)
	for time.Now().Before(deadline) {
		cur := diag.Status()
		if !boolean(cur["running"]) && str(cur["phase"]) == "done" {
			break
		}
		time.Sleep(25 * time.Millisecond)
	}

	cur := diag.Status()
	if str(cur["phase"]) != "done" || !boolean(cur["has_report"]) {
		t.Fatalf("esperava phase=done e has_report=true, obtido %v", cur)
	}
	fname, md, err := diag.Report()
	if err != nil {
		t.Fatalf("Report falhou: %v", err)
	}
	if !strings.HasPrefix(fname, "nx620v-sleep-diag-") || !strings.HasSuffix(fname, ".md") {
		t.Fatalf("nome de arquivo inesperado: %q", fname)
	}
	for _, want := range []string{
		"Relatório de Diagnóstico de Suspensão (Sanitizado)",
		"Nível 1 · Eco Conectado",
		"Nível 2 · S3 Rápido (CFUN=4)",
		"Nível 3 · S3 Máximo (CFUN=0)",
		"Fases (s):",
	} {
		if !strings.Contains(md, want) {
			t.Errorf("relatório .md não contém %q:\n%s", want, md)
		}
	}
}

type diagFakeRunner struct {
	base *fakeSleepRunner
}

func (r *diagFakeRunner) Run(script string, timeout time.Duration) (string, error) {
	if strings.Contains(script, "NAT4=") {
		return "P6=1 P4=1 NAT4=1\n", nil
	}
	return r.base.Run(script, timeout)
}
