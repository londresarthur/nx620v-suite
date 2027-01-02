package main

import (
	"fmt"
	"log"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

const (
	sleepDiagEcoSec    = 10
	sleepDiagS3FastSec = 20
	sleepDiagS3MaxSec  = 20
)

// SleepDiagStep resume o resultado de um modo testado na bateria de diagnostico.
type SleepDiagStep struct {
	Level         string       `json:"level"`
	Label         string       `json:"label"`
	Status        string       `json:"status"` // pending, running, ok, warn, fail, skipped
	DurationSec   float64      `json:"duration_sec"`
	WakeReason    string       `json:"wake_reason,omitempty"`
	WakeDetail    string       `json:"wake_detail,omitempty"`
	SpuriousWakes int          `json:"spurious_wakes,omitempty"`
	WifiSec       float64      `json:"wifi_sec"`
	PdnSec        float64      `json:"pdn_sec"`
	PdnOK         bool         `json:"pdn_ok"`
	IPv6OK        bool         `json:"ipv6_ok"`
	IPv4OK        bool         `json:"ipv4_ok"`
	NativeIPv4OK  bool         `json:"native_ipv4_ok"`
	NativeIPv4Sec float64      `json:"native_ipv4_sec,omitempty"`
	SpmDelta      int          `json:"spm_delta,omitempty"`
	Phases        *SleepPhases `json:"phases,omitempty"`
	Note          string       `json:"note,omitempty"`

	// Detalhes pesados (usados apenas na montagem do .md, omitidos do JSON de polling)
	irqDeltas    []string
	dmesgLines   []string
	logreadLines []string
	preConn      string
	postConn     string
	postModem    string
	postCFUN     string
	postDataSw   string
	postUSBWake  string
	postAutoslp  string
}

type SleepDiagService struct {
	sleep      *SleepService
	sh         Runner
	reportPath string
	now        func() time.Time
	sleepFn    func(time.Duration)
	envExtra   func() M
	onChange   func()

	ecoTimerSec    int
	s3FastTimerSec int
	s3MaxTimerSec  int
	postWaitSec    int

	mu           sync.Mutex
	running      bool
	phase        string // idle, running, done, error
	currentStep  string
	stepIndex    int
	totalSteps   int
	includeS3Max bool
	startedAt    int64
	finishedAt   int64
	steps        []SleepDiagStep
	errMsg       string
	reportMD     string
}

func NewSleepDiagService(sleep *SleepService, sh Runner, envExtra func() M, onChange func()) *SleepDiagService {
	d := &SleepDiagService{
		sleep:          sleep,
		sh:             sh,
		reportPath:     filepath.Join(os.TempDir(), "nx_sleep_diag_last.md"),
		now:            time.Now,
		sleepFn:        time.Sleep,
		envExtra:       envExtra,
		onChange:       onChange,
		ecoTimerSec:    sleepDiagEcoSec,
		s3FastTimerSec: sleepDiagS3FastSec,
		s3MaxTimerSec:  sleepDiagS3MaxSec,
		postWaitSec:    15,
		phase:          "idle",
	}
	if raw, err := os.ReadFile(d.reportPath); err == nil && len(raw) > 0 {
		d.reportMD = string(raw)
		d.phase = "done"
	}
	return d
}

func (d *SleepDiagService) Status() M {
	d.mu.Lock()
	defer d.mu.Unlock()
	stepsCopy := make([]SleepDiagStep, len(d.steps))
	copy(stepsCopy, d.steps)
	return M{
		"running":        d.running,
		"phase":          d.phase,
		"current_step":   d.currentStep,
		"step_index":     d.stepIndex,
		"total_steps":    d.totalSteps,
		"include_s3_max": d.includeS3Max,
		"started_at":     d.startedAt,
		"finished_at":    d.finishedAt,
		"has_report":     len(d.reportMD) > 0,
		"report_bytes":   len(d.reportMD),
		"rtc_supported":  d.sleep != nil && d.sleep.rtcSupported(),
		"s3_supported":   d.sleep != nil && d.sleep.s3Supported(),
		"steps":          stepsCopy,
		"error":          d.errMsg,
	}
}

func (d *SleepDiagService) Report() (string, string, error) {
	d.mu.Lock()
	md := d.reportMD
	d.mu.Unlock()
	if md == "" {
		if raw, err := os.ReadFile(d.reportPath); err == nil && len(raw) > 0 {
			md = string(raw)
			d.mu.Lock()
			d.reportMD = md
			d.mu.Unlock()
		}
	}
	if md == "" {
		return "", "", badRequest("Nenhum relatório de diagnóstico de suspensão disponível. Execute o teste primeiro.")
	}
	fname := fmt.Sprintf("nx620v-sleep-diag-%s.md", d.now().Format("20060102-150405"))
	return fname, md, nil
}

func (d *SleepDiagService) Start(includeS3Max bool) (M, error) {
	if d.sleep == nil {
		return nil, badRequest("Serviço de suspensão indisponível.")
	}
	if !d.sleep.rtcSupported() {
		return nil, badRequest("Diagnóstico automático exige Timer RTC (/sys/class/rtc/rtc0/wakealarm) para garantir o retorno sem travar o roteador.")
	}
	if d.sleep.IsSleepingOrTransitioning() {
		return nil, badRequest("O roteador já está em suspensão ou em transição.")
	}

	d.mu.Lock()
	if d.running {
		d.mu.Unlock()
		return nil, badRequest("Um diagnóstico de suspensão já está em andamento.")
	}
	steps := []SleepDiagStep{
		{Level: sleepLevelEco, Label: "Nível 1 · Eco Conectado", Status: "pending"},
	}
	if d.sleep.s3Supported() {
		steps = append(steps, SleepDiagStep{Level: sleepLevelS3Fast, Label: "Nível 2 · S3 Rápido (CFUN=4)", Status: "pending"})
		if includeS3Max {
			steps = append(steps, SleepDiagStep{Level: sleepLevelS3Max, Label: "Nível 3 · S3 Máximo (CFUN=0)", Status: "pending"})
		} else {
			steps = append(steps, SleepDiagStep{Level: sleepLevelS3Max, Label: "Nível 3 · S3 Máximo (CFUN=0)", Status: "skipped", Note: "Omitido pelo usuário (ex.: PIN no SIM)."})
		}
	}
	d.running = true
	d.phase = "running"
	d.currentStep = "Coletando ambiente inicial"
	d.stepIndex = 0
	d.totalSteps = 1
	for _, st := range steps {
		if st.Status != "skipped" {
			d.totalSteps++
		}
	}
	d.includeS3Max = includeS3Max
	d.startedAt = d.now().Unix()
	d.finishedAt = 0
	d.steps = steps
	d.errMsg = ""
	d.mu.Unlock()

	if d.onChange != nil {
		d.onChange()
	}

	go d.runSuite(includeS3Max)
	return d.Status(), nil
}

func (d *SleepDiagService) setStepState(idx int, fn func(*SleepDiagStep), current string, stepNum int) {
	d.mu.Lock()
	if idx >= 0 && idx < len(d.steps) && fn != nil {
		fn(&d.steps[idx])
	}
	if current != "" {
		d.currentStep = current
	}
	if stepNum >= 0 {
		d.stepIndex = stepNum
	}
	d.mu.Unlock()
	if d.onChange != nil {
		d.onChange()
	}
}

func (d *SleepDiagService) runSuite(includeS3Max bool) {
	// Pequena folga para a resposta HTTP do /diag/start chegar ao navegador/app
	d.sleepFn(400 * time.Millisecond)

	envSnap := d.collectEnvironmentSnapshot()

	stepNum := 0
	for i := 0; i < len(d.steps); i++ {
		d.mu.Lock()
		lvl := d.steps[i].Level
		skipped := d.steps[i].Status == "skipped"
		d.mu.Unlock()
		if skipped {
			continue
		}
		stepNum++
		d.setStepState(i, func(st *SleepDiagStep) { st.Status = "running" }, d.steps[i].Label, stepNum)

		var res SleepDiagStep
		switch lvl {
		case sleepLevelEco:
			res = d.runEcoStep()
		case sleepLevelS3Fast:
			d.sleepFn(3 * time.Second)
			res = d.runS3Step(sleepLevelS3Fast, d.s3FastTimerSec)
		case sleepLevelS3Max:
			// Aguarda PDN do ciclo anterior estabilizar 100% antes de iniciar S3 Maximo
			d.sleepFn(5 * time.Second)
			res = d.runS3Step(sleepLevelS3Max, d.s3MaxTimerSec)
		}

		d.setStepState(i, func(st *SleepDiagStep) { *st = res }, "", -1)
	}

	d.mu.Lock()
	stepsSnap := make([]SleepDiagStep, len(d.steps))
	copy(stepsSnap, d.steps)
	startedAt := d.startedAt
	finishedAt := d.now().Unix()
	d.mu.Unlock()

	md := buildSleepDiagMarkdown(envSnap, stepsSnap, startedAt, finishedAt, includeS3Max)
	md = sanitizeSleepDiagText(md)
	_ = os.WriteFile(d.reportPath, []byte(md), 0o600)

	d.mu.Lock()
	d.reportMD = md
	d.running = false
	d.phase = "done"
	d.currentStep = "Concluído"
	d.stepIndex = d.totalSteps
	d.finishedAt = finishedAt
	d.mu.Unlock()

	log.Printf("sleep-diag: relatório sanitizado gerado (%d bytes em %s)", len(md), d.reportPath)
	if d.onChange != nil {
		d.onChange()
	}
}

type sleepEnvSnapshot struct {
	Version        string
	Uname          string
	Uptime         string
	MemFree        string
	S3Supported    bool
	RTCSupported   bool
	WPSReady       bool
	WPSError       string
	WPSIRQ         int
	WPSModule      bool
	Autosleep      string
	MemSleep       string
	USBWake        string
	WifiIfaces     []string
	CFUN           string
	ERAT           string
	C5GREG         string
	CEREG          string
	CGDCONT        string
	SimStat        string
	CardType       string
	ConnStat       string
	ModemConnStat  string
	DataSwitch     string
	PrefNet        string
	CLATActive     bool
	WGActive       bool
	FanSummary     string
	EnabledIRQs    []string
	EnabledDevs    []string
	ActiveWakeSrcs []string
}

func (d *SleepDiagService) collectEnvironmentSnapshot() sleepEnvSnapshot {
	snap := sleepEnvSnapshot{
		Version:      version,
		S3Supported:  d.sleep.s3Supported(),
		RTCSupported: d.sleep.rtcSupported(),
		WPSReady:     d.sleep.wpsWakeSysfsEnabled(),
		WPSIRQ:       d.sleep.detectWPSIRQ(),
		WifiIfaces:   d.sleep.detectActiveWifiIfaces(),
		Autosleep:    readTrimFile(filepath.Join(d.sleep.sysRoot, "power", "autosleep")),
		MemSleep:     readTrimFile(filepath.Join(d.sleep.sysRoot, "power", "mem_sleep")),
		USBWake:      readTrimFile(d.sleep.usbWakeupPath()),
	}
	d.sleep.stateMu.Lock()
	snap.WPSError = d.sleep.wpsError
	d.sleep.stateMu.Unlock()
	snap.WPSModule = strings.Contains(readTrimFile(filepath.Join(d.sleep.procRoot, "modules")), "wps_wake ")

	if d.envExtra != nil {
		ex := d.envExtra()
		snap.CLATActive = boolean(ex["clat_active"])
		snap.WGActive = boolean(ex["wg_active"])
		snap.FanSummary = str(ex["fan_summary"])
	}

	script := `
echo "__E_UNAME__"; uname -a 2>&1
echo "__E_UP__"; cat /proc/uptime 2>/dev/null
echo "__E_MEM__"; free 2>/dev/null | head -n 3
echo "__E_CFUN__"; /usr/sbin/mobile_cli send_at_cmd "AT+CFUN?" 2>&1
echo "__E_ERAT__"; /usr/sbin/mobile_cli send_at_cmd "AT+ERAT?" 2>&1
echo "__E_C5G__"; /usr/sbin/mobile_cli send_at_cmd "AT+C5GREG?" 2>&1
echo "__E_C4G__"; /usr/sbin/mobile_cli send_at_cmd "AT+CEREG?" 2>&1
echo "__E_CGD__"; /usr/sbin/mobile_cli send_at_cmd "AT+CGDCONT?" 2>&1
echo "__E_SIM__"; /usr/sbin/mobile_cli get_sim_stat 2>&1
echo "__E_CARD__"; /usr/sbin/mobile_cli get_card_type 2>&1
echo "__E_CONN__"; /usr/sbin/mobile_cli get_conn_stat 2>&1
echo "__E_MCONN__"; /usr/sbin/mobile_cli get_modem_conn_stat 2>&1
echo "__E_DSW__"; /usr/sbin/mobile_cli get_data_switch 2>&1
echo "__E_PNET__"; /usr/sbin/mobile_cli get_pref_net 2>&1
echo "__E_IRQS__"
for f in /sys/kernel/irq/*/wakeup; do
  [ "$(cat "$f" 2>/dev/null)" = "enabled" ] && echo "${f%/wakeup}: $(cat ${f%wakeup}actions 2>/dev/null) (chip=$(cat ${f%wakeup}chip_name 2>/dev/null) hwirq=$(cat ${f%wakeup}hwirq 2>/dev/null))"
done
echo "__E_DEVS__"
find /sys/devices -name wakeup 2>/dev/null | while read f; do [ "$(cat "$f" 2>/dev/null)" = "enabled" ] && echo "$f"; done
echo "__E_WS__"
cat /sys/kernel/debug/wakeup_sources 2>/dev/null | awk 'NR==1 || $6>0 {printf "%-24s act=%-6s ev=%-6s act_since=%-8s\n",$1,$2,$3,$6}' | head -n 25
echo "__E_END__"
`
	raw, err := d.sh.Run(script, 20*time.Second)
	if err != nil {
		return snap
	}
	sec := sections(raw, "E")
	snap.Uname = sleepDiagFirstLine(sec("UNAME"))
	snap.Uptime = sleepDiagFirstLine(sec("UP"))
	snap.MemFree = strings.TrimSpace(sec("MEM"))
	snap.CFUN = cleanAT(sec("CFUN"))
	snap.ERAT = cleanAT(sec("ERAT"))
	snap.C5GREG = cleanAT(sec("C5G"))
	snap.CEREG = cleanAT(sec("C4G"))
	snap.CGDCONT = summarizeCGDCONT(cleanAT(sec("CGD")))
	snap.SimStat = sleepDiagFirstLine(sec("SIM"))
	snap.CardType = sleepDiagFirstLine(sec("CARD"))
	snap.ConnStat = sleepDiagFirstLine(sec("CONN"))
	snap.ModemConnStat = sleepDiagFirstLine(sec("MCONN"))
	snap.DataSwitch = sleepDiagFirstLine(sec("DSW"))
	snap.PrefNet = sleepDiagFirstLine(sec("PNET"))
	snap.EnabledIRQs = nonEmptyLines(sec("IRQS"))
	snap.EnabledDevs = nonEmptyLines(sec("DEVS"))
	snap.ActiveWakeSrcs = nonEmptyLines(sec("WS"))
	return snap
}

func (d *SleepDiagService) readInterruptSnapshot() map[string]irqSnapEntry {
	raw := readTrimFile(filepath.Join(d.sleep.procRoot, "interrupts"))
	out := map[string]irqSnapEntry{}
	for _, ln := range strings.Split(raw, "\n") {
		f := strings.Fields(ln)
		if len(f) < 3 || !strings.HasSuffix(f[0], ":") {
			continue
		}
		id := strings.TrimSuffix(f[0], ":")
		var sum int64
		idx := 1
		for idx < len(f) {
			v, err := strconv.ParseInt(f[idx], 10, 64)
			if err != nil {
				break
			}
			sum += v
			idx++
		}
		desc := strings.Join(f[idx:], " ")
		out[id] = irqSnapEntry{Count: sum, Desc: desc}
	}
	return out
}

type irqSnapEntry struct {
	Count int64
	Desc  string
}

func diffInterruptSnapshots(before, after map[string]irqSnapEntry) []string {
	type row struct {
		id    string
		delta int64
		desc  string
	}
	var rows []row
	for id, a := range after {
		b := before[id]
		if delta := a.Count - b.Count; delta > 0 {
			rows = append(rows, row{id: id, delta: delta, desc: a.Desc})
		}
	}
	sort.Slice(rows, func(i, j int) bool {
		if rows[i].delta != rows[j].delta {
			return rows[i].delta > rows[j].delta
		}
		return rows[i].id < rows[j].id
	})
	if len(rows) > 16 {
		rows = rows[:16]
	}
	out := make([]string, 0, len(rows))
	for _, r := range rows {
		out = append(out, fmt.Sprintf("IRQ %s (+%d): %s", r.id, r.delta, r.desc))
	}
	return out
}

func (d *SleepDiagService) readSPMSleepCount() int {
	raw := readTrimFile(filepath.Join(d.sleep.sysRoot, "kernel", "debug", "suspend", "spm_sleep_count"))
	v, _ := strconv.Atoi(strings.TrimSpace(raw))
	return v
}

func (d *SleepDiagService) runEcoStep() SleepDiagStep {
	st := SleepDiagStep{
		Level: sleepLevelEco,
		Label: "Nível 1 · Eco Conectado",
	}
	preIRQs := d.readInterruptSnapshot()
	st.preConn = sleepDiagFirstLine(d.runQuick("/usr/sbin/mobile_cli get_conn_stat 2>&1"))

	// Executa o mesmissimo enterEco() de producao com timer real
	d.sleep.enterEco(d.ecoTimerSec, "diag")

	// Aguarda o timer interno de enterEco() acordar (sem nenhum polling agressivo)
	maxWait := time.Duration(d.ecoTimerSec+30) * time.Second
	deadline := d.now().Add(maxWait)
	for d.now().Before(deadline) {
		if !d.sleep.IsSleepingOrTransitioning() {
			break
		}
		d.sleepFn(500 * time.Millisecond)
	}
	if d.sleep.IsSleepingOrTransitioning() {
		_, _ = d.sleep.Wake("timer")
	}

	d.sleep.stateMu.Lock()
	var rec SleepRecord
	if d.sleep.lastSleep != nil {
		rec = *d.sleep.lastSleep
	}
	d.sleep.stateMu.Unlock()

	postIRQs := d.readInterruptSnapshot()
	st.irqDeltas = diffInterruptSnapshots(preIRQs, postIRQs)
	st.DurationSec = rec.DurationSec
	st.WakeReason = rec.WakeReason
	st.WifiSec = rec.WifiSec
	st.PdnSec = rec.PdnSec
	st.PdnOK = rec.PdnOK
	st.postConn = sleepDiagFirstLine(d.runQuick("/usr/sbin/mobile_cli get_conn_stat 2>&1"))
	st.postCFUN = cleanAT(d.runQuick("/usr/sbin/mobile_cli send_at_cmd 'AT+CFUN?' 2>&1"))
	st.IPv6OK, st.IPv4OK, st.NativeIPv4OK = d.probeConnectivity()
	st.PdnOK = st.IPv6OK || st.IPv4OK
	if st.PdnOK {
		st.Status = "ok"
	} else {
		st.Status = "fail"
		st.Note = "Sem resposta ping após Eco."
	}
	return st
}

func (d *SleepDiagService) runS3Step(level string, timerSec int) SleepDiagStep {
	st := SleepDiagStep{
		Level: level,
		Label: "Nível 2 · S3 Rápido (CFUN=4)",
	}
	if level == sleepLevelS3Max {
		st.Label = "Nível 3 · S3 Máximo (CFUN=0)"
	}

	// Snapshot estritamente ANTES de entrar no ciclo S3 (zero interferencia durante o sono!)
	preDmesgTS := d.sleep.readLastDmesgTS()
	preSPM := d.readSPMSleepCount()
	preIRQs := d.readInterruptSnapshot()
	st.preConn = sleepDiagFirstLine(d.runQuick("/usr/sbin/mobile_cli get_conn_stat 2>&1"))
	preLogMarker := fmt.Sprintf("SLEEP_DIAG_MARK_%s_%d", level, d.now().UnixNano())
	_, _ = d.sh.Run("logger -t sleep_diag "+shQuote(preLogMarker)+" 2>/dev/null || true", 4*time.Second)

	// Executa o MESMO runS3Cycle() de producao de forma sincrona — 0 goroutines extras durante S3!
	d.sleep.runS3Cycle(level, timerSec, "diag")

	// Snapshot estritamente DEPOIS de acordar
	d.sleep.stateMu.Lock()
	var rec SleepRecord
	if d.sleep.lastSleep != nil {
		rec = *d.sleep.lastSleep
	}
	d.sleep.stateMu.Unlock()

	postSPM := d.readSPMSleepCount()
	postIRQs := d.readInterruptSnapshot()

	st.DurationSec = rec.DurationSec
	st.WakeReason = rec.WakeReason
	st.WakeDetail = rec.WakeDetail
	st.SpuriousWakes = rec.SpuriousWakes
	st.WifiSec = rec.WifiSec
	st.PdnSec = rec.PdnSec
	st.PdnOK = rec.PdnOK
	st.Phases = rec.Phases
	st.SpmDelta = postSPM - preSPM
	st.irqDeltas = diffInterruptSnapshots(preIRQs, postIRQs)

	// Aguarda ate postWaitSec extras (somente se IPv4 nativo ainda esta assentando) para registrar
	// a diferenca real entre IPv6, CLAT IPv4 e IPv4 nativo em ccmni!
	tWoke := time.Unix(rec.WokeAt, 0)
	if rec.WokeAt == 0 {
		tWoke = d.now()
	}
	for i := 0; i <= d.postWaitSec; i++ {
		v6, v4, nat4 := d.probeConnectivity()
		if v6 {
			st.IPv6OK = true
		}
		if v4 {
			st.IPv4OK = true
		}
		if nat4 {
			st.NativeIPv4OK = true
			if st.NativeIPv4Sec == 0 {
				st.NativeIPv4Sec = roundN(d.now().Sub(tWoke).Seconds(), 1)
			}
		}
		if st.NativeIPv4OK || i == d.postWaitSec {
			break
		}
		d.sleepFn(1 * time.Second)
	}

	st.postConn = sleepDiagFirstLine(d.runQuick("/usr/sbin/mobile_cli get_conn_stat 2>&1"))
	st.postModem = sleepDiagFirstLine(d.runQuick("/usr/sbin/mobile_cli get_modem_conn_stat 2>&1"))
	st.postCFUN = cleanAT(d.runQuick("/usr/sbin/mobile_cli send_at_cmd 'AT+CFUN?' 2>&1"))
	st.postDataSw = sleepDiagFirstLine(d.runQuick("/usr/sbin/mobile_cli get_data_switch 2>&1"))
	st.postUSBWake = readTrimFile(d.sleep.usbWakeupPath())
	st.postAutoslp = readTrimFile(filepath.Join(d.sleep.sysRoot, "power", "autosleep"))

	st.dmesgLines = d.collectFreshDmesg(preDmesgTS)
	st.logreadLines = d.collectFreshLogread(preLogMarker)

	switch {
	case rec.Error != "":
		st.Status = "fail"
		st.Note = rec.Error
	case !st.PdnOK && !st.IPv6OK && !st.IPv4OK:
		st.Status = "fail"
		st.Note = "PDN não recuperou conectividade dentro da janela."
	case st.SpuriousWakes > 0 || !st.NativeIPv4OK:
		st.Status = "warn"
		if st.SpuriousWakes > 0 {
			st.Note = fmt.Sprintf("%d despertar(es) espúrio(s) contornado(s) pelo loop de guarda.", st.SpuriousWakes)
		} else {
			st.Note = "Conectividade ok, mas rota IPv4 nativa em ccmni ainda não estava presente."
		}
	default:
		st.Status = "ok"
	}
	return st
}

func (d *SleepDiagService) runQuick(cmd string) string {
	out, _ := d.sh.Run(cmd, 6*time.Second)
	return strings.TrimSpace(out)
}

func (d *SleepDiagService) probeConnectivity() (v6OK, v4OK, nativeV4OK bool) {
	out, err := d.sh.Run(`
p6=0; ping6 -c 1 -W 1 2606:4700:4700::1111 >/dev/null 2>&1 && p6=1
p4=0; ping -c 1 -W 1 1.1.1.1 >/dev/null 2>&1 && p4=1
nat4=0; ip -4 route show default 2>/dev/null | grep -q "ccmni" && [ "$p4" = "1" ] && nat4=1
echo "P6=$p6 P4=$p4 NAT4=$nat4"
`, 8*time.Second)
	if err != nil {
		return false, false, false
	}
	return strings.Contains(out, "P6=1"), strings.Contains(out, "P4=1"), strings.Contains(out, "NAT4=1")
}

func (d *SleepDiagService) collectFreshDmesg(preDmesgTS float64) []string {
	out, err := d.sh.Run(`dmesg | grep -E "PM:|SPM|suspend|resume|wake|abort|Abort|IRQ|ccci_sys|ccci_fsd|ccmni|dpmaif|wdt|Failed|Error" | grep -v "MCUSYSOFF" | grep -v "rtl822x_read_status" | grep -v "ccmni1(1,1)" | grep -v "ccmni2(1,1)" | tail -n 120`, 8*time.Second)
	if err != nil {
		return nil
	}
	var res []string
	for _, ln := range strings.Split(out, "\n") {
		ln = strings.TrimSpace(ln)
		if ln == "" {
			continue
		}
		if preDmesgTS > 0 {
			if m := reDmesgTS.FindStringSubmatch(ln); len(m) == 2 {
				if ts, err := strconv.ParseFloat(m[1], 64); err == nil && ts <= preDmesgTS {
					continue
				}
			}
		}
		res = append(res, ln)
	}
	if len(res) > 70 {
		res = res[len(res)-70:]
	}
	return res
}

func (d *SleepDiagService) collectFreshLogread(marker string) []string {
	out, err := d.sh.Run(`logread 2>/dev/null | grep -E "`+marker+`|netagent|RIL-NW|ps_state|EIF_IND|data_call|ql_net|ql-netd|UINF|confirmInterface|mobile|set_mode|data_switch" | grep -vE "RIL_NW_SIGNAL|signal_ind_cb|fill_signal_info_ind|message_id = 0x5a0|query_nr5g|stadbEntry|ccmni1\(|ccmni2\(" | tail -n 100`, 8*time.Second)
	if err != nil {
		return nil
	}
	lines := strings.Split(out, "\n")
	start := 0
	for i, ln := range lines {
		if strings.Contains(ln, marker) {
			start = i + 1
		}
	}
	var res []string
	for _, ln := range lines[start:] {
		ln = strings.TrimSpace(ln)
		if ln != "" {
			res = append(res, ln)
		}
	}
	if len(res) > 50 {
		res = res[len(res)-50:]
	}
	return res
}

// --- Formatacao e sanitizacao estrita do relatorio Markdown ---

func buildSleepDiagMarkdown(env sleepEnvSnapshot, steps []SleepDiagStep, startedAt, finishedAt int64, includeS3Max bool) string {
	var b strings.Builder
	b.WriteString("# NX620v — Relatório de Diagnóstico de Suspensão (Sanitizado)\n\n")
	b.WriteString(fmt.Sprintf("- **Gerado em (UTC):** %s\n", time.Unix(finishedAt, 0).UTC().Format(time.RFC3339)))
	b.WriteString(fmt.Sprintf("- **Duração total da bateria:** %d s\n", max(0, finishedAt-startedAt)))
	b.WriteString(fmt.Sprintf("- **Versão nx-router:** `%s`\n", env.Version))
	b.WriteString(fmt.Sprintf("- **Incluiu Nível 3 (S3 Máximo):** `%v`\n\n", includeS3Max))

	b.WriteString("## 1. Resumo Comparativo dos Modos\n\n")
	b.WriteString("| Modo | Status | Duração S3/Eco | Wake | Espúrios | Wi-Fi | PDN | IPv6 | IPv4 | IPv4 Nativo | SPM Δ |\n")
	b.WriteString("|------|--------|----------------|------|----------|-------|-----|------|------|-------------|-------|\n")
	for _, st := range steps {
		nat4 := boolMark(st.NativeIPv4OK)
		if st.NativeIPv4OK && st.NativeIPv4Sec > 0 {
			nat4 = fmt.Sprintf("OK (%.1fs)", st.NativeIPv4Sec)
		}
		wake := WakeReasonLabel(st.WakeReason)
		if st.WakeDetail != "" {
			wake += " (" + st.WakeDetail + ")"
		}
		b.WriteString(fmt.Sprintf("| %s | `%s` | %.1f s | %s | %d | %.1f s | %.1f s (%s) | %s | %s | %s | +%d |\n",
			st.Label, st.Status, st.DurationSec, wake, st.SpuriousWakes, st.WifiSec, st.PdnSec, boolMark(st.PdnOK),
			boolMark(st.IPv6OK), boolMark(st.IPv4OK), nat4, st.SpmDelta))
	}
	b.WriteString("\n")

	b.WriteString("## 2. Ambiente do Roteador (Pré-teste)\n\n")
	b.WriteString(fmt.Sprintf("- **Kernel:** `%s`\n", or(env.Uname, "--")))
	b.WriteString(fmt.Sprintf("- **Uptime:** `%s`\n", or(env.Uptime, "--")))
	b.WriteString(fmt.Sprintf("- **S3 / RTC / WPS Wake:** S3=`%v` · RTC=`%v` · WPS=`%v` (IRQ `%d`, módulo carregado=`%v`)\n",
		env.S3Supported, env.RTCSupported, env.WPSReady, env.WPSIRQ, env.WPSModule))
	if env.WPSError != "" {
		b.WriteString(fmt.Sprintf("- **Aviso WPS:** `%s`\n", env.WPSError))
	}
	b.WriteString(fmt.Sprintf("- **Power sysfs:** `autosleep=%s` · `mem_sleep=%s` · `usb_wakeup=%s`\n",
		or(env.Autosleep, "--"), or(env.MemSleep, "--"), or(env.USBWake, "--")))
	b.WriteString(fmt.Sprintf("- **Wi-Fi ativo (nomes):** `%s`\n", or(strings.Join(env.WifiIfaces, ", "), "nenhum")))
	b.WriteString(fmt.Sprintf("- **Serviços:** CLAT=`%v` · WireGuard=`%v` · Ventoinha=`%s`\n",
		env.CLATActive, env.WGActive, or(env.FanSummary, "--")))
	b.WriteString(fmt.Sprintf("- **SIM / Rádio:** SIM=`%s` · Tipo=`%s` · Pref=`%s` · DataSwitch=`%s`\n",
		or(env.SimStat, "--"), or(env.CardType, "--"), or(env.PrefNet, "--"), or(env.DataSwitch, "--")))
	b.WriteString(fmt.Sprintf("- **Conexão pré:** AP=`%s` · MP=`%s` · CFUN=`%s` · ERAT=`%s`\n",
		or(env.ConnStat, "--"), or(env.ModemConnStat, "--"), or(env.CFUN, "--"), or(env.ERAT, "--")))
	b.WriteString(fmt.Sprintf("- **Registro:** C5GREG=`%s` · CEREG=`%s`\n", or(env.C5GREG, "--"), or(env.CEREG, "--")))
	b.WriteString(fmt.Sprintf("- **PDP (CGDCONT resumido):** `%s`\n\n", or(env.CGDCONT, "--")))

	if len(env.EnabledIRQs) > 0 {
		b.WriteString("### IRQs com Wakeup Habilitado\n```text\n")
		b.WriteString(strings.Join(env.EnabledIRQs, "\n") + "\n```\n\n")
	}
	if len(env.EnabledDevs) > 0 {
		b.WriteString("### Dispositivos com `power/wakeup = enabled`\n```text\n")
		b.WriteString(strings.Join(env.EnabledDevs, "\n") + "\n```\n\n")
	}
	if len(env.ActiveWakeSrcs) > 0 {
		b.WriteString("### Wakeup Sources Ativos (Pré-teste)\n```text\n")
		b.WriteString(strings.Join(env.ActiveWakeSrcs, "\n") + "\n```\n\n")
	}

	b.WriteString("## 3. Detalhamento por Ciclo\n\n")
	for _, st := range steps {
		b.WriteString(fmt.Sprintf("### %s (`%s`)\n\n", st.Label, st.Status))
		if st.Note != "" {
			b.WriteString(fmt.Sprintf("> Nota: %s\n\n", st.Note))
		}
		if st.Status == "skipped" {
			continue
		}
		b.WriteString(fmt.Sprintf("- **Pré/Pós:** pré=`%s` → pós AP=`%s` · MP=`%s` · CFUN=`%s` · DataSw=`%s`\n",
			or(st.preConn, "--"), or(st.postConn, "--"), or(st.postModem, "--"), or(st.postCFUN, "--"), or(st.postDataSw, "--")))
		if st.postUSBWake != "" || st.postAutoslp != "" {
			b.WriteString(fmt.Sprintf("- **Sysfs pós:** `usb_wakeup=%s` · `autosleep=%s` · `spm_sleep_count Δ=+%d`\n",
				or(st.postUSBWake, "--"), or(st.postAutoslp, "--"), st.SpmDelta))
		}
		if st.Phases != nil {
			b.WriteString(fmt.Sprintf("- **Fases (s):** wifi_down=`%.1f` · modem_off=`%.1f` (set_mode=`%v`) · tentativas_s3=`%d` · modem_on=`%.1f` · wifi_up=`%.1f`\n",
				st.Phases.WifiDownSec, st.Phases.ModemOffSec, st.Phases.UsedSetMode, st.Phases.S3Attempts, st.Phases.ModemOnSec, st.Phases.WifiUpSec))
			if len(st.Phases.SpuriousDetails) > 0 {
				b.WriteString(fmt.Sprintf("- **Despertares espúrios registrados:** `%s`\n", strings.Join(st.Phases.SpuriousDetails, "; ")))
			}
		}
		if len(st.irqDeltas) > 0 {
			b.WriteString("\n**Delta de `/proc/interrupts` durante o ciclo:**\n```text\n")
			b.WriteString(strings.Join(st.irqDeltas, "\n") + "\n```\n")
		}
		if len(st.dmesgLines) > 0 {
			b.WriteString("\n**`dmesg` novo do ciclo (filtrado):**\n```text\n")
			b.WriteString(strings.Join(st.dmesgLines, "\n") + "\n```\n")
		}
		if len(st.logreadLines) > 0 {
			b.WriteString("\n**`logread` novo do ciclo (RIL/netagent/mobile):**\n```text\n")
			b.WriteString(strings.Join(st.logreadLines, "\n") + "\n```\n")
		}
		b.WriteString("\n")
	}
	return b.String()
}

func boolMark(v bool) string {
	if v {
		return "OK"
	}
	return "FAIL"
}

func sleepDiagFirstLine(s string) string {
	for _, ln := range strings.Split(s, "\n") {
		if t := strings.TrimSpace(ln); t != "" {
			return t
		}
	}
	return ""
}

func nonEmptyLines(s string) []string {
	var out []string
	for _, ln := range strings.Split(s, "\n") {
		if t := strings.TrimSpace(ln); t != "" {
			out = append(out, t)
		}
	}
	return out
}

// summarizeCGDCONT extrai apenas CID e tipo de PDP (IP/IPV6/IPV4V6) sem expor APNs privadas ou IPs.
var reCGDCONT = regexp.MustCompile(`\+CGDCONT:\s*(\d+),\s*"([^"]+)",\s*"([^"]*)"`)

func summarizeCGDCONT(raw string) string {
	matches := reCGDCONT.FindAllStringSubmatch(raw, -1)
	if len(matches) == 0 {
		return "vazio"
	}
	var parts []string
	for _, m := range matches {
		apnKind := "data"
		if strings.EqualFold(m[3], "ims") {
			apnKind = "ims"
		} else if m[3] == "" {
			apnKind = "empty"
		}
		parts = append(parts, fmt.Sprintf("cid%s=%s(%s)", m[1], m[2], apnKind))
	}
	return strings.Join(parts, ", ")
}

var (
	reSanIPv4      = regexp.MustCompile(`\b(?:\d{1,3}\.){3}\d{1,3}(?:/\d{1,2})?\b`)
	reSanIPv6      = regexp.MustCompile(`(?i)\b(?:[0-9a-f]{1,4}:){1,7}:[0-9a-f:]*(?:/\d{1,3})?|\b(?:[0-9a-f]{1,4}:){3,7}[0-9a-f]{1,4}(?:/\d{1,3})?\b`)
	reSanMAC       = regexp.MustCompile(`(?i)\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b`)
	reSanLongNum   = regexp.MustCompile(`\b\d{11,20}\b`)
	reSanCellHex   = regexp.MustCompile(`(?i)(\+(?:CEREG|C5GREG):\s*\d+,\s*\d+),\s*"[^"]*",\s*"[^"]*"`)
	reSanRILCell   = regexp.MustCompile(`(?i)\b(lac_tac|lac|cs_lac|ci|cs_ci|cell_id|tac)\s*(?:\[[^\]]*\]|=\s*-?[0-9a-fA-F]+)`)
	reSanSecretKV  = regexp.MustCompile(`(?i)(token|password|passwd|pass|secret|apikey|api_key|pin)\s*[:=]\s*[^\s&"',;]+`)
	reSanBotToken  = regexp.MustCompile(`bot\d+:[A-Za-z0-9_-]+`)
	reSanURL       = regexp.MustCompile(`https?://[^\s"'<>]+`)
	reSanBSSID     = regexp.MustCompile(`(?i)(BSSID\s+)[0-9a-f:]{17}`)
)

// sanitizeSleepDiagText remove IPs publicos/privados sensiveis, IPv6 globais, MACs, IMEI/IMSI/ICCID,
// CellID/TAC/LAC, tokens, senhas e URLs antes de disponibilizar o .md para compartilhamento.
func sanitizeSleepDiagText(s string) string {
	s = reSanBotToken.ReplaceAllString(s, "bot<REDACTED>")
	s = reSanURL.ReplaceAllString(s, "<URL_REDACTED>")
	s = reSanSecretKV.ReplaceAllString(s, "$1=<REDACTED>")
	s = reSanCellHex.ReplaceAllString(s, `$1,"<TAC>","<CELLID>"`)
	s = reSanRILCell.ReplaceAllString(s, "$1=[<REDACTED>]")
	s = reSanBSSID.ReplaceAllString(s, "${1}<MAC>")
	s = reSanMAC.ReplaceAllString(s, "<MAC>")
	s = reSanIPv6.ReplaceAllStringFunc(s, func(m string) string {
		lo := strings.ToLower(m)
		if strings.HasPrefix(lo, "fe80:") || strings.HasPrefix(lo, "::1") || strings.HasPrefix(lo, "2606:4700:4700::1111") {
			return m
		}
		// Evita confundir timestamps HH:MM:SS (3 grupos de 2 digitos sem letras hex e sem ::)
		if isClockTime(m) {
			return m
		}
		return "<IPV6>"
	})
	s = reSanIPv4.ReplaceAllStringFunc(s, func(m string) string {
		ip := strings.SplitN(m, "/", 2)[0]
		switch ip {
		case "1.1.1.1", "192.168.1.1", "127.0.0.1", "0.0.0.0", "192.0.0.4":
			return m
		}
		if strings.HasPrefix(ip, "255.255.") {
			return m
		}
		return "<IPV4>"
	})
	s = reSanLongNum.ReplaceAllString(s, "<NUM_REDACTED>")
	return s
}

func isClockTime(s string) bool {
	parts := strings.Split(s, ":")
	if len(parts) != 3 {
		return false
	}
	for _, p := range parts {
		if len(p) != 2 {
			return false
		}
		for _, ch := range p {
			if ch < '0' || ch > '9' {
				return false
			}
		}
	}
	return true
}
