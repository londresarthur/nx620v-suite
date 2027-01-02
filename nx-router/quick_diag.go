package main

import (
	"context"
	"fmt"
	"io"
	"net"
	"net/http"
	"os/exec"
	"regexp"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"time"
)

type QuickDiagCheck struct {
	ID       string   `json:"id"`
	Name     string   `json:"name"`
	Status   string   `json:"status"` // ok, warn, fail
	Ms       *float64 `json:"ms"`
	Detail   string   `json:"detail"`
	DetailEN string   `json:"detail_en,omitempty"`
}

type QuickDiagResult struct {
	OK        bool             `json:"ok"`
	Tone      string           `json:"tone"` // success, warning, error
	Verdict   string           `json:"verdict"`
	VerdictEN string           `json:"verdict_en"`
	TotalMs   int64            `json:"total_ms"`
	CheckedAt int64            `json:"checked_at"`
	Checks    []QuickDiagCheck `json:"checks"`
}

type quickDiagContext struct {
	wgActive     bool
	wgClient     bool
	wgKillSwitch bool
	wgIPv4Only   bool
	clatActive   bool
}

var (
	rePingLoss = regexp.MustCompile(`(\d+(?:\.\d+)?)%\s*packet loss`)
	rePingAvg  = regexp.MustCompile(`(?:min/avg/max(?:/[a-z]+)?\s*=\s*|round-trip\s+min/avg/max\s*=\s*)[0-9.]+/([0-9.]+)/`)
	rePingTime = regexp.MustCompile(`time[=<]\s*([0-9.]+)\s*ms`)
)

func parsePingOutput(out string) (lossPct float64, avgMs *float64, ok bool) {
	lossPct = 100
	if m := rePingLoss.FindStringSubmatch(out); len(m) == 2 {
		if v, err := strconv.ParseFloat(m[1], 64); err == nil {
			lossPct = v
		}
	}
	if m := rePingAvg.FindStringSubmatch(out); len(m) == 2 {
		if v, err := strconv.ParseFloat(m[1], 64); err == nil {
			r := roundN(v, 1)
			avgMs = &r
		}
	}
	if avgMs == nil {
		if ms := rePingTime.FindAllStringSubmatch(out, -1); len(ms) > 0 {
			var sum float64
			var cnt int
			for _, m := range ms {
				if v, err := strconv.ParseFloat(m[1], 64); err == nil {
					sum += v
					cnt++
				}
			}
			if cnt > 0 {
				r := roundN(sum/float64(cnt), 1)
				avgMs = &r
			}
		}
	}
	ok = lossPct < 100 && avgMs != nil
	return lossPct, avgMs, ok
}

func runExecPing(ctx context.Context, bin string, args ...string) (string, error) {
	cctx, cancel := context.WithTimeout(ctx, 3500*time.Millisecond)
	defer cancel()
	cmd := exec.CommandContext(cctx, bin, args...)
	out, err := cmd.CombinedOutput()
	return string(out), err
}

func tcpProbe(ctx context.Context, network, addr string) (*float64, error) {
	t0 := time.Now()
	d := net.Dialer{Timeout: 2500 * time.Millisecond}
	conn, err := d.DialContext(ctx, network, addr)
	if err != nil {
		return nil, err
	}
	_ = conn.Close()
	ms := roundN(float64(time.Since(t0).Microseconds())/1000.0, 1)
	return &ms, nil
}

func probeIPv4(ctx context.Context) QuickDiagCheck {
	chk := QuickDiagCheck{ID: "ipv4", Name: "IPv4 (1.1.1.1)"}
	if runtime.GOOS == "linux" {
		if out, _ := runExecPing(ctx, "ping", "-c", "2", "-W", "2", "1.1.1.1"); out != "" {
			loss, ms, ok := parsePingOutput(out)
			if ok {
				chk.Ms = ms
				if loss > 0 {
					chk.Status = "warn"
					chk.Detail = fmt.Sprintf("%.0f%% perda", loss)
					chk.DetailEN = fmt.Sprintf("%.0f%% loss", loss)
				} else {
					chk.Status = "ok"
					chk.Detail = "0% perda"
					chk.DetailEN = "0% loss"
				}
				return chk
			}
		}
	}
	// Fallback TCP 443 (quando ping indisponivel ou ambiente nao-Linux)
	if ms, err := tcpProbe(ctx, "tcp4", "1.1.1.1:443"); err == nil {
		chk.Status = "ok"
		chk.Ms = ms
		chk.Detail = "TCP 443 OK"
		chk.DetailEN = "TCP 443 OK"
		return chk
	}
	chk.Status = "fail"
	chk.Detail = "Sem resposta IPv4"
	chk.DetailEN = "No IPv4 response"
	return chk
}

func probeIPv6(ctx context.Context, qctx quickDiagContext) QuickDiagCheck {
	chk := QuickDiagCheck{ID: "ipv6", Name: "IPv6 (2606:4700::1111)"}
	if qctx.wgActive && qctx.wgClient && qctx.wgIPv4Only {
		chk.Status = "warn"
		chk.Detail = "Bloqueado (perfil IPv4-only)"
		chk.DetailEN = "Blocked (IPv4-only profile)"
		return chk
	}
	if runtime.GOOS == "linux" {
		if out, _ := runExecPing(ctx, "ping6", "-c", "2", "-W", "2", "2606:4700:4700::1111"); out != "" {
			loss, ms, ok := parsePingOutput(out)
			if ok {
				chk.Ms = ms
				if loss > 0 {
					chk.Status = "warn"
					chk.Detail = fmt.Sprintf("%.0f%% perda", loss)
					chk.DetailEN = fmt.Sprintf("%.0f%% loss", loss)
				} else {
					chk.Status = "ok"
					chk.Detail = "0% perda"
					chk.DetailEN = "0% loss"
				}
				return chk
			}
		}
	}
	if ms, err := tcpProbe(ctx, "tcp6", "[2606:4700:4700::1111]:443"); err == nil {
		chk.Status = "ok"
		chk.Ms = ms
		chk.Detail = "TCP 443 OK"
		chk.DetailEN = "TCP 443 OK"
		return chk
	}
	chk.Status = "fail"
	chk.Detail = "Sem resposta IPv6"
	chk.DetailEN = "No IPv6 response"
	return chk
}

func probeDNS(ctx context.Context) QuickDiagCheck {
	chk := QuickDiagCheck{ID: "dns", Name: "DNS (cloudflare.com)"}
	cctx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	t0 := time.Now()
	ips, err := net.DefaultResolver.LookupIPAddr(cctx, "cloudflare.com")
	if err != nil || len(ips) == 0 {
		chk.Status = "fail"
		chk.Detail = "Falha na resolução"
		chk.DetailEN = "Resolution failed"
		return chk
	}
	ms := roundN(float64(time.Since(t0).Microseconds())/1000.0, 1)
	chk.Ms = &ms
	hasV4, hasV6 := false, false
	for _, ip := range ips {
		if ip.IP.To4() != nil {
			hasV4 = true
		} else {
			hasV6 = true
		}
	}
	chk.Status = "ok"
	switch {
	case hasV4 && hasV6:
		chk.Detail = "A + AAAA resolvidos"
		chk.DetailEN = "A + AAAA resolved"
	case hasV4:
		chk.Detail = "IPv4 (A) resolvido"
		chk.DetailEN = "IPv4 (A) resolved"
	default:
		chk.Detail = "IPv6 (AAAA) resolvido"
		chk.DetailEN = "IPv6 (AAAA) resolved"
	}
	return chk
}

func probeHTTPS(ctx context.Context) QuickDiagCheck {
	chk := QuickDiagCheck{ID: "https", Name: "HTTPS (204)"}
	cli := &http.Client{
		Timeout: 3500 * time.Millisecond,
		CheckRedirect: func(*http.Request, []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, "https://connectivitycheck.gstatic.com/generate_204", nil)
	if err != nil {
		chk.Status = "fail"
		chk.Detail = "Erro na requisição"
		chk.DetailEN = "Request error"
		return chk
	}
	t0 := time.Now()
	resp, err := cli.Do(req)
	if err != nil {
		chk.Status = "fail"
		chk.Detail = "Sem conexão TLS/HTTPS"
		chk.DetailEN = "TLS/HTTPS failed"
		return chk
	}
	defer resp.Body.Close()
	_, _ = io.CopyN(io.Discard, resp.Body, 512)
	ms := roundN(float64(time.Since(t0).Microseconds())/1000.0, 1)
	chk.Ms = &ms
	if resp.StatusCode == http.StatusNoContent {
		chk.Status = "ok"
		chk.Detail = "HTTP 204 · TLS OK"
		chk.DetailEN = "HTTP 204 · TLS OK"
		return chk
	}
	if resp.StatusCode >= 200 && resp.StatusCode < 400 {
		chk.Status = "warn"
		chk.Detail = fmt.Sprintf("HTTP %d (possível portal cativo)", resp.StatusCode)
		chk.DetailEN = fmt.Sprintf("HTTP %d (possible captive portal)", resp.StatusCode)
		return chk
	}
	chk.Status = "fail"
	chk.Detail = fmt.Sprintf("HTTP %d", resp.StatusCode)
	chk.DetailEN = fmt.Sprintf("HTTP %d", resp.StatusCode)
	return chk
}

func probeMTU(ctx context.Context) QuickDiagCheck {
	chk := QuickDiagCheck{ID: "mtu", Name: "MTU (1400 B)"}
	if runtime.GOOS != "linux" {
		// Em ambiente nao-Linux (desenvolvimento), testa TCP padrao para nao falhar sem ping BusyBox.
		if ms, err := tcpProbe(ctx, "tcp", "1.1.1.1:443"); err == nil {
			chk.Status = "ok"
			chk.Ms = ms
			chk.Detail = "Pacote padrão OK"
			chk.DetailEN = "Standard packet OK"
			return chk
		}
		chk.Status = "fail"
		chk.Detail = "Indisponível"
		chk.DetailEN = "Unavailable"
		return chk
	}
	// 1372 payload + 8 ICMP + 20 IPv4 = 1400 bytes
	if out, _ := runExecPing(ctx, "ping", "-c", "1", "-W", "2", "-s", "1372", "1.1.1.1"); out != "" {
		if _, ms, ok := parsePingOutput(out); ok {
			chk.Status = "ok"
			chk.Ms = ms
			chk.Detail = "1400 B OK"
			chk.DetailEN = "1400 B OK"
			return chk
		}
	}
	// Tenta 1400 B em IPv6 (1352 + 8 + 40 = 1400 B; RFC 8200 nunca fragmenta em roteadores)
	if out, _ := runExecPing(ctx, "ping6", "-c", "1", "-W", "2", "-s", "1352", "2606:4700:4700::1111"); out != "" {
		if _, ms, ok := parsePingOutput(out); ok {
			chk.Status = "ok"
			chk.Ms = ms
			chk.Detail = "1400 B OK (IPv6)"
			chk.DetailEN = "1400 B OK (IPv6)"
			return chk
		}
	}
	// Testa 1280 B (1252 + 28 = 1280 B) para confirmar gargalo de PMTU
	if out, _ := runExecPing(ctx, "ping", "-c", "1", "-W", "2", "-s", "1252", "1.1.1.1"); out != "" {
		if _, ms, ok := parsePingOutput(out); ok {
			chk.Status = "warn"
			chk.Ms = ms
			chk.Detail = "Falhou em 1400 B (1280 B OK)"
			chk.DetailEN = "Failed at 1400 B (1280 B OK)"
			return chk
		}
	}
	chk.Status = "fail"
	chk.Detail = "Pacotes grandes descartados"
	chk.DetailEN = "Large packets dropped"
	return chk
}

func buildQuickDiagVerdict(checks []QuickDiagCheck, qctx quickDiagContext) (ok bool, tone, pt, en string) {
	byID := map[string]QuickDiagCheck{}
	for _, c := range checks {
		byID[c.ID] = c
	}
	v4 := byID["ipv4"].Status
	v6 := byID["ipv6"].Status
	dns := byID["dns"].Status
	https := byID["https"].Status
	mtu := byID["mtu"].Status

	v4OK := v4 == "ok" || v4 == "warn"
	v6OK := v6 == "ok"
	ipAnyOK := v4OK || v6OK

	switch {
	case !ipAnyOK && qctx.wgActive && qctx.wgClient && qctx.wgKillSwitch:
		return false, "error",
			"Sem saída à internet — túnel WireGuard/Kill-Switch ativo.",
			"No internet access — WireGuard tunnel/Kill-Switch is active."
	case !ipAnyOK:
		return false, "error",
			"Sem conectividade externa — verifique o sinal celular ou o PDN.",
			"No external connectivity — check cellular signal or PDN."
	case !v4OK && v6OK:
		return false, "warning",
			"IPv4 indisponível, mas IPv6 OK — verifique CLAT ou perfil APN IPv4v6.",
			"IPv4 unavailable, but IPv6 works — check CLAT or IPv4v6 APN profile."
	case dns == "fail":
		return false, "error",
			"IP direto responde, mas DNS falhou — verifique o servidor DNS ou WireGuard.",
			"Direct IP responds, but DNS failed — check DNS server or WireGuard."
	case https == "warn":
		return false, "warning",
			"Possível portal cativo ou redirecionamento detectado na operadora.",
			"Possible captive portal or carrier redirect detected."
	case https == "fail":
		return false, "error",
			"Ping e DNS respondem, mas HTTPS falhou — possível bloqueio TCP/TLS.",
			"Ping and DNS work, but HTTPS failed — possible TCP/TLS block."
	case mtu == "fail" || mtu == "warn":
		return true, "warning",
			"Conectado, mas pacotes grandes falharam — reduza o MTU (ex.: 1280).",
			"Connected, but large packets failed — lower the MTU (e.g., 1280)."
	case v4OK && !v6OK && qctx.wgActive && qctx.wgClient && qctx.wgIPv4Only:
		return true, "success",
			"Conectividade IPv4 operacional via WireGuard (IPv6 bloqueado pelo perfil).",
			"IPv4 connectivity healthy via WireGuard (IPv6 blocked by profile)."
	case v4OK && !v6OK:
		return true, "warning",
			"IPv4, DNS e HTTPS operacionais, mas IPv6 sem saída.",
			"IPv4, DNS and HTTPS healthy, but IPv6 has no connectivity."
	case v4 == "warn" || v6 == "warn":
		return true, "warning",
			"Conectado com perda parcial de pacotes.",
			"Connected with partial packet loss."
	default:
		return true, "success",
			"Conectividade saudável — IPv4, IPv6, DNS, HTTPS e MTU operacionais.",
			"Healthy connectivity — IPv4, IPv6, DNS, HTTPS and MTU operational."
	}
}

func (s *Server) quickDiagContext() quickDiagContext {
	var q quickDiagContext
	if s.wg != nil {
		st := s.wg.Status()
		q.wgActive = boolean(st["active"])
		q.wgClient = strings.EqualFold(str(st["mode"]), "client")
		q.wgKillSwitch = boolean(st["kill_switch"])
		q.wgIPv4Only = boolean(st["block_ipv6_leak"]) || boolean(st["ipv4_only"])
	}
	if s.clat != nil {
		q.clatActive = boolean(s.clat.Status()["active"])
	}
	return q
}

func (s *Server) runQuickDiag(ctx context.Context) QuickDiagResult {
	t0 := time.Now()
	qctx := s.quickDiagContext()
	checks := make([]QuickDiagCheck, 5)
	var wg sync.WaitGroup
	wg.Add(5)
	go func() { defer wg.Done(); checks[0] = probeIPv4(ctx) }()
	go func() { defer wg.Done(); checks[1] = probeIPv6(ctx, qctx) }()
	go func() { defer wg.Done(); checks[2] = probeDNS(ctx) }()
	go func() { defer wg.Done(); checks[3] = probeHTTPS(ctx) }()
	go func() { defer wg.Done(); checks[4] = probeMTU(ctx) }()
	wg.Wait()

	ok, tone, pt, en := buildQuickDiagVerdict(checks, qctx)
	return QuickDiagResult{
		OK:        ok,
		Tone:      tone,
		Verdict:   pt,
		VerdictEN: en,
		TotalMs:   time.Since(t0).Milliseconds(),
		CheckedAt: time.Now().Unix(),
		Checks:    checks,
	}
}
