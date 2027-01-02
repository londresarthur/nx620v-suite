package main

import (
	"fmt"
	"log"
	"math"
	"strconv"
	"strings"
	"sync"
	"time"
)

const emergencyTemp = 92.0

// Fan controla a ventoinha. Em modo factory, so observa: quem controla e o thermal_engine do roteador.
type Fan struct {
	m      *Modem
	st     *Store
	mu     sync.Mutex
	held   bool   // este processo ja assumiu a ventoinha
	guard  func() // vigia que devolve o controle ao firmware se o painel morrer
	cfg    fanCfg
	tach   bool
	urgent   bool
	sleeping bool // pausado durante S3 (ventoinha forcada em gear 0 / OFF)
	boost    int  // contador de boosts ativos (ex.: Speedtest TURBO)
	last     M    // ultima leitura (rpm, pico)
}

type fanCfg struct {
	mode              string
	gear              int
	low, mid, hi, hys float64
	boot              bool
}

func (c fanCfg) M() M {
	return M{"mode": c.mode, "manual_gear": c.gear, "temp_low": c.low, "temp_mid": c.mid, "temp_turbo": c.hi, "hysteresis": c.hys, "boot_reapply": c.boot}
}

func NewFan(m *Modem, st *Store) *Fan {
	f := &Fan{m: m, st: st, last: M{}}
	n := func(k string) float64 {
		v, err := strconv.ParseFloat(st.S(k), 64)
		if err != nil {
			v, _ = strconv.ParseFloat(defaults[k], 64)
		}
		return v
	}
	f.cfg = fanCfg{or(st.S("fan_mode"), "curve"), int(n("fan_manual_gear")), n("fan_temp_low"), n("fan_temp_mid"), n("fan_temp_turbo"), n("fan_hysteresis"), st.S("fan_boot_reapply") == "1"}
	return f
}

// afterReboot devolve o modo manual ao firmware ate a confirmacao do usuario;
// o modo padrao (curve) permanece ativo e e reengajado na primeira leitura.
func (f *Fan) afterReboot() {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.cfg.mode == "manual" {
		kv := map[string]string{"fan_mode": "factory"}
		if f.st.S("boot_fan_mode") != "none" {
			kv["boot_fan_mode"] = f.cfg.mode
		}
		_ = f.st.Set(kv)
		f.cfg.mode = "factory"
	}
}

func (f *Fan) gear() int {
	f.m.mu.Lock()
	defer f.m.mu.Unlock()
	return f.m.fanGear
}

func (f *Fan) apply(gear int) error {
	gear = max(0, min(3, gear))
	if _, err := f.m.run(fmt.Sprintf("killall -STOP thermal_engine 2>/dev/null || true; /lib/fan_speed set %d", gear), 8); err != nil {
		return err
	}
	f.m.mu.Lock()
	f.m.fanGear = gear
	f.m.mu.Unlock()
	return nil
}

func (f *Fan) tachometer() {
	if f.tach {
		return
	}
	out, err := f.m.run(`insmod /lib/modules/fan_speed.ko 2>/dev/null || true; echo pullsel 11 1 > /sys/devices/platform/10005000.pinctrl/mt_gpio 2>/dev/null || true; for f in /proc/fan-speed/*; do [ -e "$f/switch" ] && echo 1 > "$f/switch" 2>/dev/null; done; echo __TACH_OK__`, 8)
	f.tach = err == nil && strings.Contains(out, "__TACH_OK__")
}

func curveGear(c fanCfg, t float64, cur int) int {
	switch {
	case t >= c.hi:
		return 3
	case t >= c.mid:
		if cur == 3 && t >= c.hi-c.hys {
			return 3
		}
		return 2
	case t >= c.low:
		if cur >= 2 && t >= c.mid-c.hys {
			return 2
		}
		return 1
	case cur >= 1 && t >= c.low-c.hys:
		return 1
	}
	return 0
}

func (f *Fan) hold() {
	if !f.held && f.guard != nil {
		f.guard()
	}
	f.held = true
}

type fanReq struct {
	Mode string   `json:"mode"`
	Gear *int     `json:"manual_gear"`
	Low  *float64 `json:"temp_low"`
	Mid  *float64 `json:"temp_mid"`
	Hi   *float64 `json:"temp_turbo"`
	Hys  *float64 `json:"hysteresis"`
}

func (f *Fan) setMode(q fanReq) (M, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	c := f.cfg
	if q.Mode != "manual" && q.Mode != "curve" && q.Mode != "factory" {
		return nil, bad("Modo inválido (use manual, curve ou factory).")
	}
	c.mode = q.Mode
	if q.Gear != nil {
		if !inRange(*q.Gear, 0, 3) {
			return nil, bad("Marcha manual deve estar entre 0 (OFF) e 3 (TURBO).")
		}
		c.gear = *q.Gear
	}
	for _, x := range []struct {
		to   *float64
		from *float64
	}{{&c.low, q.Low}, {&c.mid, q.Mid}, {&c.hi, q.Hi}, {&c.hys, q.Hys}} {
		if x.from != nil {
			if math.IsNaN(*x.from) || math.IsInf(*x.from, 0) {
				return nil, bad("Valor térmico inválido.")
			}
			*x.to = *x.from
		}
	}
	if !(20 <= c.low && c.low < c.mid && c.mid < c.hi && c.hi <= 105) {
		return nil, bad("Curva térmica inválida: exija 20 <= temp_low < temp_mid < temp_turbo <= 105 °C.")
	}
	if !(0.5 <= c.hys && c.hys <= 15) {
		return nil, bad("Histerese deve estar entre 0.5 e 15.0 °C.")
	}
	// Aplica antes de salvar: a configuracao nunca diz algo que o hardware recusou.
	if c.mode != "factory" {
		f.tachometer()
		f.hold()
	}
	var err error
	switch c.mode {
	case "factory":
		_, err = f.m.run("killall -CONT thermal_engine 2>/dev/null || true; pidof thermal_engine || true", 8)
	case "manual":
		err = f.apply(c.gear)
	case "curve":
		_, err = f.m.run("killall -STOP thermal_engine 2>/dev/null || true", 8)
		if t, ok := toFloat(f.last["peak_temp"]); ok && err == nil {
			err = f.apply(curveGear(c, t, f.gear()))
		}
	}
	if err != nil {
		return nil, err
	}
	f.urgent, f.cfg = false, c
	boot := c.mode
	if boot == "factory" {
		boot = ""
	}
	err = f.st.Set(map[string]string{
		"fan_mode": c.mode, "fan_manual_gear": strconv.Itoa(c.gear), "fan_temp_low": short(c.low), "fan_temp_mid": short(c.mid),
		"fan_temp_turbo": short(c.hi), "fan_hysteresis": short(c.hys), "boot_fan_mode": boot,
	})
	return f.status(), err
}

func short(v float64) string { return strconv.FormatFloat(v, 'f', -1, 64) }

func (f *Fan) setBoot(on bool) (M, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.cfg.boot = on
	err := f.st.Set(map[string]string{"fan_boot_reapply": bit(on)})
	return f.status(), err
}

// evaluate recebe a leitura da telemetria e ajusta a marcha nos modos manual e curva.
func (f *Fan) evaluate(read M) M {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.last = read
	if f.sleeping {
		return f.status()
	}
	fresh := !f.held && f.cfg.mode != "factory"
	if f.cfg.mode != "factory" {
		f.tachometer()
		f.hold()
	}
	peak, ok := toFloat(read["peak_temp"])
	cur, want := f.gear(), -1
	if f.boost > 0 {
		want = 3
	} else {
		switch f.cfg.mode {
		case "curve":
			if ok {
				f.urgent, want = false, curveGear(f.cfg, peak, cur)
			}
		case "manual":
			want = f.cfg.gear
			if want < 3 && ok && peak >= emergencyTemp { // protecao: manual baixo e muito quente vira TURBO
				f.urgent, want = true, 3
			} else if f.urgent && ok && peak >= emergencyTemp-5 {
				want = 3
			} else {
				f.urgent = false
			}
		}
	}
	if want >= 0 && (want != cur || fresh) {
		if err := f.apply(want); err != nil {
			log.Print("ventoinha: ", err)
		}
	}
	return f.status()
}

func (f *Fan) status() M {
	g := f.gear()
	name := f.last["peak_sensor"]
	if name == nil {
		name = ""
	}
	return M{
		"mode": f.cfg.mode, "gear": g, "gear_name": gearNames[g], "pct": gearPct[g], "rpm": f.last["rpm"], "peak_temp": f.last["peak_temp"],
		"peak_sensor": name, "boot_reapply": f.cfg.boot, "emergency_override": f.urgent, "boost_active": f.boost > 0, "config": f.cfg.M(),
	}
}

func (f *Fan) acquireTurboBoost() (M, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	prevMode, prevGear := f.cfg.mode, f.gear()
	f.tachometer()
	f.hold()
	if err := f.apply(3); err != nil {
		return nil, err
	}
	f.boost++
	return M{"prev_mode": prevMode, "prev_gear": prevGear}, nil
}

func (f *Fan) releaseTurboBoost() error {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.boost > 0 {
		f.boost--
	}
	if f.boost > 0 {
		return nil
	}
	switch f.cfg.mode {
	case "factory":
		_, err := f.m.run("killall -CONT thermal_engine 2>/dev/null || true", 6)
		return err
	case "manual":
		return f.apply(f.cfg.gear)
	case "curve":
		if t, ok := toFloat(f.last["peak_temp"]); ok {
			return f.apply(curveGear(f.cfg, t, f.gear()))
		}
		return f.apply(1)
	}
	return nil
}

func (f *Fan) Status() M { f.mu.Lock(); defer f.mu.Unlock(); return f.status() }

// On diz se o painel controla a ventoinha (modo manual ou curva).
func (f *Fan) On() bool { f.mu.Lock(); defer f.mu.Unlock(); return f.cfg.mode != "factory" }

// SuspendForSleep pausa o controle (inclusive thermal_engine) e desliga a ventoinha (gear 0 / 0 RPM) antes do S3.
func (f *Fan) SuspendForSleep() error {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.sleeping = true
	f.hold()
	return f.apply(0)
}

// ResumeFromSleep retoma o modo configurado da ventoinha (factory, manual, curve ou boost) apos acordar do S3.
func (f *Fan) ResumeFromSleep() error {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.sleeping = false
	if f.boost > 0 {
		return f.apply(3)
	}
	switch f.cfg.mode {
	case "factory":
		_, err := f.m.run("killall -CONT thermal_engine 2>/dev/null || true", 6)
		return err
	case "manual":
		return f.apply(f.cfg.gear)
	case "curve":
		if t, ok := toFloat(f.last["peak_temp"]); ok {
			return f.apply(curveGear(f.cfg, t, 0))
		}
		return f.apply(0)
	}
	return nil
}

// release devolve a ventoinha ao firmware quando o painel encerra.
func (f *Fan) release() {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.cfg.mode != "factory" {
		if _, err := f.m.sh.Run("killall -CONT thermal_engine 2>/dev/null || true", 4*time.Second); err != nil {
			log.Print("nao consegui devolver a ventoinha ao firmware: ", err)
		}
	}
}
