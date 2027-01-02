package main

import (
	"context"
	"fmt"
	"log"
	"net"
	"net/netip"
	"os"
	"regexp"
	"strings"
	"sync"
	"time"
)

const (
	clatIfaceName = "clat0"
	clatDefaultV4 = "192.0.0.4" // RFC 7335 endereco reservado para CLAT
	clatMTU       = 1420        // 1420 IPv4 + 20 = 1440 IPv6 (padrao RFC 6877 / Android clatd: passa sem fragmentar no NAT64 celular)
	clatMSS       = 1380        // 1420 - 40 (IPv4+TCP) -> 1440 IPv6 no fio
)

var (
	clatV4Bytes      = [4]byte{192, 0, 0, 4}
	wellKnownNAT64   = [12]byte{0x00, 0x64, 0xff, 0x9b}
	reClatV6Global   = regexp.MustCompile(`(?m)^\d+:\s+(ccmni\d+)\s+inet6\s+([0-9a-fA-F:]+)/(\d+)\s+scope\s+global`)
	reClatV4Default  = regexp.MustCompile(`(?m)^default\s+.*dev\s+(\S+)`)
	reClatV6Default  = regexp.MustCompile(`(?m)^default\s+.*dev\s+(\S+)`)
	reClatNameserver = regexp.MustCompile(`(?m)^\s*nameserver\s+([0-9a-fA-F:]+)`)
)

type clatDataplaneStats struct {
	Queues    int
	VnetHdr   bool
	RxPackets uint64
	TxPackets uint64
	RxBytes   uint64
	TxBytes   uint64
	Dropped   uint64
}

type clatDataplane interface {
	UpdateKey(k *clatKey)
	Stats() clatDataplaneStats
	Close()
}

type clatWANInfo struct {
	HasNativeV4          bool
	MissingV6Default     bool
	StaleV6DefaultIfaces []string
	V6Iface              string
	V6Addr               netip.Addr
}

type ClatService struct {
	sh       Runner
	store    *Store
	onChange func()
	paused   func() bool

	startDP   func(name string, k *clatKey) (clatDataplane, error)
	lookup64  func(ctx context.Context) ([12]byte, string, bool)
	detectWAN func() clatWANInfo

	mu          sync.Mutex
	mode        string // "auto", "on", "off"
	active      bool
	dp          clatDataplane
	wanIface    string
	wanPrefix64 string
	clatV6      netip.Addr
	nat64       [12]byte
	nat64Source string
	startedAt   time.Time
	lastError   string

	cancel context.CancelFunc
	done   chan struct{}
}

func NewClatService(sh Runner, st *Store, onChange func()) *ClatService {
	mode := "auto"
	if st != nil {
		if m := strings.ToLower(strings.TrimSpace(st.S("clat_mode"))); m == "auto" || m == "on" || m == "off" {
			mode = m
		}
	}
	c := &ClatService{
		sh:       sh,
		store:    st,
		onChange: onChange,
		mode:     mode,
		startDP:  startClatDataplane,
	}
	c.detectWAN = c.detectWANReal
	c.lookup64 = c.discoverNAT64Prefix
	return c
}

// Start inicia o loop de reconciliacao automatica do 464XLAT (somente no roteador Linux).
func (c *ClatService) Start(ctx context.Context) {
	c.mu.Lock()
	if c.cancel != nil {
		c.mu.Unlock()
		return
	}
	lctx, cancel := context.WithCancel(ctx)
	done := make(chan struct{})
	c.cancel = cancel
	c.done = done
	c.mu.Unlock()

	go func() {
		defer close(done)
		// Primeira checagem logo ao iniciar, depois a cada 10s (para detectar troca de /64 ou IPv4 nativo).
		c.Reconcile(lctx)
		tk := time.NewTicker(10 * time.Second)
		defer tk.Stop()
		for {
			select {
			case <-lctx.Done():
				return
			case <-tk.C:
				if c.paused != nil && c.paused() {
					continue
				}
				c.Reconcile(lctx)
			}
		}
	}()
}

// Stop encerra o loop e desmonta clat0 + regras de firewall com limpeza completa.
func (c *ClatService) Stop() {
	c.mu.Lock()
	cancel := c.cancel
	done := c.done
	c.cancel = nil
	c.done = nil
	c.mu.Unlock()
	if cancel != nil {
		cancel()
		if done != nil {
			<-done
		}
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	c.teardownLocked()
}

// PrepareForSleep desmonta clat0 e limpa rotas backup IPv6 (metric 256) em ccmni*
// antes do mobile_cli set_data_switch 0, evitando interferencia com mtk_netagent/mobile no ifdown.
func (c *ClatService) PrepareForSleep() {
	c.mu.Lock()
	changed := c.active
	c.teardownLocked()
	sh := c.sh
	c.mu.Unlock()
	if sh != nil {
		_, _ = sh.Run(`for d in ccmni0 ccmni1 ccmni2 ccmni3 ccmni4 ccmni5; do ip -6 route del default dev "$d" metric 256 2>/dev/null || true; done`, 5*time.Second)
	}
	if changed && c.onChange != nil {
		go c.onChange()
	}
}

func (c *ClatService) SetMode(ctx context.Context, mode string) (M, error) {
	m := strings.ToLower(strings.TrimSpace(mode))
	if m != "auto" && m != "on" && m != "off" {
		return nil, bad("Modo 464XLAT inválido (use auto, on ou off).")
	}
	if c.store != nil {
		if err := c.store.Set(map[string]string{"clat_mode": m}); err != nil {
			return nil, err
		}
	}
	c.mu.Lock()
	c.mode = m
	c.lastError = ""
	c.mu.Unlock()

	c.Reconcile(ctx)
	if c.onChange != nil {
		c.onChange()
	}
	return c.Status(), nil
}

func (c *ClatService) Status() M {
	c.mu.Lock()
	defer c.mu.Unlock()
	var st clatDataplaneStats
	if c.dp != nil {
		st = c.dp.Stats()
	}
	uptime := int64(0)
	if c.active && !c.startedAt.IsZero() {
		uptime = int64(time.Since(c.startedAt).Seconds())
	}
	nat64Str := ""
	if c.active {
		var full [16]byte
		copy(full[:12], c.nat64[:])
		nat64Str = netip.AddrFrom16(full).String() + "/96"
	}
	clatV6Str := ""
	if c.clatV6.IsValid() {
		clatV6Str = c.clatV6.String()
	}
	return M{
		"mode":         c.mode,
		"active":       c.active,
		"iface":        clatIfaceName,
		"wan_iface":    c.wanIface,
		"wan_prefix64": c.wanPrefix64,
		"clat_ipv4":    clatDefaultV4,
		"clat_ipv6":    clatV6Str,
		"nat64_prefix": nat64Str,
		"nat64_source": c.nat64Source,
		"mtu":          clatMTU,
		"mss":          clatMSS,
		"queues":       st.Queues,
		"vnet_hdr":     st.VnetHdr,
		"rx_packets":   st.RxPackets,
		"tx_packets":   st.TxPackets,
		"rx_bytes":     st.RxBytes,
		"tx_bytes":     st.TxBytes,
		"dropped":      st.Dropped,
		"uptime_sec":   uptime,
		"last_error":   c.lastError,
	}
}

// Reconcile garante que o estado de clat0 reflita o modo atual e a conectividade WAN.
func (c *ClatService) Reconcile(ctx context.Context) {
	c.mu.Lock()
	mode := c.mode
	wasActive := c.active
	prevIface := c.wanIface
	prevV6 := c.clatV6
	prevNAT64 := c.nat64
	c.mu.Unlock()

	if mode == "off" {
		c.mu.Lock()
		changed := c.active
		c.teardownLocked()
		c.mu.Unlock()
		if changed && c.onChange != nil {
			c.onChange()
		}
		return
	}

	wan := c.detectWAN()
	// Em modo "auto", so ativa quando a WAN e IPv6-only (sem rota IPv4 nativa).
	if wan.V6Iface == "" || !wan.V6Addr.IsValid() || (mode == "auto" && wan.HasNativeV4) {
		c.mu.Lock()
		changed := c.active
		c.teardownLocked()
		c.mu.Unlock()
		if changed && c.onChange != nil {
			c.onChange()
		}
		return
	}

	clatV6Bytes, ok := makeClatV6(wan.V6Addr)
	if !ok {
		return
	}
	newClatV6 := netip.AddrFrom16(clatV6Bytes)
	var p64 [16]byte
	copy(p64[:8], clatV6Bytes[:8])
	prefix64Str := netip.AddrFrom16(p64).String() + "/64"

	// Remove rotas backup IPv6 (metric 256) obsoletas em interfaces ccmni que perderam o IPv6 global.
	if len(wan.StaleV6DefaultIfaces) > 0 && c.sh != nil {
		var delSb strings.Builder
		for _, stale := range wan.StaleV6DefaultIfaces {
			fmt.Fprintf(&delSb, "ip -6 route del default dev %s metric 256 2>/dev/null || true\n", stale)
		}
		_, _ = c.sh.Run(delSb.String(), 4*time.Second)
	}

	// Auto-recupera a rota default IPv6 se o firmware/RA da operadora a derrubar enquanto ccmni* segue com IPv6 global.
	if wan.MissingV6Default && wan.V6Iface != "" && c.sh != nil {
		if _, err := c.sh.Run(fmt.Sprintf("ip -6 route replace default dev %s metric 256 2>/dev/null || true", wan.V6Iface), 5*time.Second); err == nil {
			log.Printf("clat: rota default IPv6 ausente em %s — restaurada automaticamente (metric 256)", wan.V6Iface)
		}
	}

	// Se ja esta ativo e nada mudou (mesma interface WAN e mesmo /64), mantem sem custo.
	if wasActive && prevIface == wan.V6Iface && prevV6 == newClatV6 {
		c.syncClockIfStale(ctx)
		return
	}

	// Descobre prefixo NAT64 (RFC 7050 ipv4only.arpa -> fallback well-known 64:ff9b::/96).
	nat64, src, found := c.lookup64(ctx)
	if !found {
		c.mu.Lock()
		c.lastError = "Prefixo NAT64 não encontrado na operadora."
		changed := c.active
		c.teardownLocked()
		c.mu.Unlock()
		if changed && c.onChange != nil {
			c.onChange()
		}
		return
	}

	key := newClatKey(clatV4Bytes, clatV6Bytes, nat64, clatMTU)

	c.mu.Lock()
	defer c.mu.Unlock()

	// Re-verifica modo caso tenha mudado durante a descoberta DNS64.
	if c.mode == "off" {
		c.teardownLocked()
		return
	}

	// Atualizacao hot-swap (rotacao de prefixo /64 na mesma interface WAN): zero queda!
	if c.active && c.dp != nil && c.wanIface == wan.V6Iface && prevNAT64 == nat64 {
		if err := c.swapClatV6Route(prevV6, newClatV6); err == nil {
			c.dp.UpdateKey(key)
			c.clatV6 = newClatV6
			c.wanPrefix64 = prefix64Str
			c.lastError = ""
			log.Printf("clat: prefixo WAN atualizado para %s (clat_ipv6=%s)", prefix64Str, newClatV6)
			if c.onChange != nil {
				go c.onChange()
			}
			return
		}
	}

	// Subida limpa completa.
	c.teardownLocked()
	dp, err := c.startDP(clatIfaceName, key)
	if err != nil {
		c.lastError = err.Error()
		log.Printf("clat: erro ao abrir dataplane: %v", err)
		return
	}
	if err := c.configurePlumbing(wan.V6Iface, newClatV6); err != nil {
		dp.Close()
		c.cleanupPlumbing()
		c.lastError = err.Error()
		log.Printf("clat: erro ao configurar rotas/firewall: %v", err)
		return
	}

	c.dp = dp
	c.active = true
	c.wanIface = wan.V6Iface
	c.wanPrefix64 = prefix64Str
	c.clatV6 = newClatV6
	c.nat64 = nat64
	c.nat64Source = src
	c.startedAt = time.Now()
	c.lastError = ""
	st := dp.Stats()
	log.Printf("clat: 464XLAT ativo em %s -> %s (clat_ipv6=%s, nat64=%s, queues=%d, vnet_hdr=%v)",
		clatIfaceName, wan.V6Iface, newClatV6, src, st.Queues, st.VnetHdr)
	if c.onChange != nil {
		go c.onChange()
	}
	go c.syncClockIfStale(context.Background())
}

func (c *ClatService) teardownLocked() {
	if c.dp != nil {
		c.dp.Close()
		c.dp = nil
	}
	if c.active {
		c.cleanupPlumbing()
		log.Printf("clat: 464XLAT desativado")
	}
	c.active = false
	c.wanIface = ""
	c.wanPrefix64 = ""
	c.clatV6 = netip.Addr{}
	c.nat64Source = ""
	c.startedAt = time.Time{}
}

func (c *ClatService) detectWANReal() clatWANInfo {
	var info clatWANInfo
	if c.sh == nil {
		return info
	}
	out, err := c.sh.Run("ip -4 route show default 2>/dev/null; echo __SEP__; ip -6 route show default 2>/dev/null; echo __SEP__; ip -6 -o addr show scope global 2>/dev/null", 5*time.Second)
	if err != nil {
		return info
	}
	parts := strings.Split(out, "__SEP__")
	if len(parts) < 3 {
		return info
	}
	for _, m := range reClatV4Default.FindAllStringSubmatch(parts[0], -1) {
		dev := m[1]
		if dev != "" && dev != clatIfaceName && dev != wgIfaceName {
			info.HasNativeV4 = true
			break
		}
	}
	// 1. Mapeia primeiro todas as interfaces ccmni* que realmente possuem IPv6 global unicast ativo.
	v6ByIface := map[string]netip.Addr{}
	var v6Order []string
	for _, m := range reClatV6Global.FindAllStringSubmatch(parts[2], -1) {
		iface, ipStr := m[1], m[2]
		if _, exists := v6ByIface[iface]; exists {
			continue
		}
		if addr, err := netip.ParseAddr(ipStr); err == nil && addr.Is6() && addr.IsGlobalUnicast() {
			v6ByIface[iface] = addr
			v6Order = append(v6Order, iface)
		}
	}

	// 2. Identifica qual ccmni* tem rota default IPv6 valida (e detecta rotas backup obsoletas).
	v6DefIface := ""
	staleSeen := map[string]bool{}
	for _, m := range reClatV6Default.FindAllStringSubmatch(parts[1], -1) {
		dev := m[1]
		if !strings.HasPrefix(dev, "ccmni") {
			continue
		}
		if _, alive := v6ByIface[dev]; alive {
			if v6DefIface == "" {
				v6DefIface = dev
			}
		} else if !staleSeen[dev] {
			staleSeen[dev] = true
			info.StaleV6DefaultIfaces = append(info.StaleV6DefaultIfaces, dev)
		}
	}

	if v6DefIface != "" {
		info.V6Iface = v6DefIface
		info.V6Addr = v6ByIface[v6DefIface]
	} else if len(v6Order) > 0 {
		info.V6Iface = v6Order[0]
		info.V6Addr = v6ByIface[v6Order[0]]
		info.MissingV6Default = true
	}
	return info
}

func (c *ClatService) syncClockIfStale(ctx context.Context) {
	if c.sh == nil || time.Now().Year() >= 2025 {
		return
	}
	realNow, ok := fetchNetworkUTCTime(ctx)
	if !ok {
		return
	}
	stamp := realNow.UTC().Format("2006-01-02 15:04:05")
	if _, err := c.sh.Run(fmt.Sprintf("date -u -s %q >/dev/null 2>&1 || true", stamp), 4*time.Second); err == nil {
		log.Printf("clat: relogio do sistema sincronizado para %s UTC", stamp)
	}
}

func (c *ClatService) discoverNAT64Prefix(ctx context.Context) ([12]byte, string, bool) {
	// 1. RFC 7050: consulta AAAA de ipv4only.arpa nos servidores DNS IPv6 da WAN.
	servers := readIPv6Nameservers()
	for _, ns := range servers {
		r := &net.Resolver{
			PreferGo: true,
			Dial: func(dctx context.Context, _, _ string) (net.Conn, error) {
				return (&net.Dialer{Timeout: 2500 * time.Millisecond}).DialContext(dctx, "udp6", net.JoinHostPort(ns, "53"))
			},
		}
		qctx, cancel := context.WithTimeout(ctx, 3*time.Second)
		ips, err := r.LookupIP(qctx, "ip6", "ipv4only.arpa")
		cancel()
		if err != nil {
			continue
		}
		var addrs []netip.Addr
		for _, ip := range ips {
			if a, ok := netip.AddrFromSlice(ip); ok {
				addrs = append(addrs, a.Unmap())
			}
		}
		if pref, ok := extractNAT64PrefixRFC7050(addrs); ok {
			return pref, "rfc7050", true
		}
	}
	// 2. Fallback: testa conectividade TCP/ICMP ao prefixo padrao RFC 6052 (64:ff9b::1.1.1.1).
	if c.sh != nil {
		out, err := c.sh.Run("ping -6 -c 1 -W 2 64:ff9b::0101:0101 2>&1", 4*time.Second)
		if err == nil && strings.Contains(out, "bytes from") {
			return wellKnownNAT64, "well-known", true
		}
	}
	return [12]byte{}, "", false
}

func readIPv6Nameservers() []string {
	var out []string
	seen := map[string]bool{}
	for _, path := range []string{"/var/tmp/resolv.conf", "/tmp/resolv.conf", "/etc/resolv.conf"} {
		b, err := os.ReadFile(path)
		if err != nil {
			continue
		}
		for _, m := range reClatNameserver.FindAllStringSubmatch(string(b), -1) {
			if a, err := netip.ParseAddr(m[1]); err == nil && a.Is6() && !a.IsLoopback() {
				s := a.String()
				if !seen[s] {
					seen[s] = true
					out = append(out, s)
				}
			}
		}
	}
	return out
}

func (c *ClatService) swapClatV6Route(oldV6, newV6 netip.Addr) error {
	if c.sh == nil {
		return nil
	}
	cmd := fmt.Sprintf("ip -6 route replace %s/128 dev %s; ip -6 route del %s/128 dev %s 2>/dev/null || true",
		newV6.String(), clatIfaceName, oldV6.String(), clatIfaceName)
	_, err := c.sh.Run(cmd, 5*time.Second)
	return err
}

func (c *ClatService) configurePlumbing(wanIface string, clatV6 netip.Addr) error {
	if c.sh == nil {
		return nil
	}
	script := fmt.Sprintf(`set -e
sysctl -w net.ipv4.ip_forward=1 >/dev/null 2>&1 || true
[ "$(cat /proc/sys/net/ipv6/conf/all/forwarding 2>/dev/null)" = "1" ] || sysctl -w net.ipv6.conf.all.forwarding=1 >/dev/null 2>&1 || true
sysctl -w net.ipv4.conf.%[1]s.rp_filter=0 >/dev/null 2>&1 || true
sysctl -w net.ipv6.conf.%[1]s.disable_ipv6=0 >/dev/null 2>&1 || true
ip link set dev %[1]s mtu %[2]d txqueuelen 1000 up
ip -4 addr replace %[3]s/32 dev %[1]s
ip -4 route replace default dev %[1]s src %[3]s metric 200
ip -6 route replace %[4]s/128 dev %[1]s
for d in ccmni0 ccmni1 ccmni2 ccmni3 ccmni4 ccmni5; do
  [ "$d" = "%[6]s" ] || ip -6 route del default dev "$d" metric 256 2>/dev/null || true
done
ip -6 route replace default dev %[6]s metric 256 2>/dev/null || true

iptables -N NX_CLAT_FWD 2>/dev/null || iptables -F NX_CLAT_FWD
iptables -A NX_CLAT_FWD -o %[1]s -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --set-mss %[5]d
iptables -A NX_CLAT_FWD -i %[1]s -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --set-mss %[5]d
iptables -A NX_CLAT_FWD -i br+ -o %[1]s -j ACCEPT
iptables -A NX_CLAT_FWD -i %[1]s -o br+ -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
iptables -C FORWARD -j NX_CLAT_FWD 2>/dev/null || iptables -I FORWARD 1 -j NX_CLAT_FWD

iptables -t nat -N NX_CLAT_NAT 2>/dev/null || iptables -t nat -F NX_CLAT_NAT
iptables -t nat -A NX_CLAT_NAT -o %[1]s -j SNAT --to-source %[3]s
iptables -t nat -C POSTROUTING -j NX_CLAT_NAT 2>/dev/null || iptables -t nat -I POSTROUTING 1 -j NX_CLAT_NAT

ip6tables -N NX_CLAT6_FWD 2>/dev/null || ip6tables -F NX_CLAT6_FWD
ip6tables -A NX_CLAT6_FWD -i %[1]s -o %[6]s -j ACCEPT
ip6tables -A NX_CLAT6_FWD -i %[6]s -o %[1]s -j ACCEPT
ip6tables -C FORWARD -j NX_CLAT6_FWD 2>/dev/null || ip6tables -I FORWARD 1 -j NX_CLAT6_FWD
`, clatIfaceName, clatMTU, clatDefaultV4, clatV6.String(), clatMSS, wanIface)
	_, err := c.sh.Run(script, 10*time.Second)
	return err
}

func (c *ClatService) cleanupPlumbing() {
	if c.sh == nil {
		return
	}
	script := fmt.Sprintf(`
iptables -D FORWARD -j NX_CLAT_FWD 2>/dev/null || true
iptables -F NX_CLAT_FWD 2>/dev/null || true
iptables -X NX_CLAT_FWD 2>/dev/null || true
iptables -t nat -D POSTROUTING -j NX_CLAT_NAT 2>/dev/null || true
iptables -t nat -F NX_CLAT_NAT 2>/dev/null || true
iptables -t nat -X NX_CLAT_NAT 2>/dev/null || true
ip6tables -D FORWARD -j NX_CLAT6_FWD 2>/dev/null || true
ip6tables -F NX_CLAT6_FWD 2>/dev/null || true
ip6tables -X NX_CLAT6_FWD 2>/dev/null || true
ip -4 route del default dev %[1]s 2>/dev/null || true
`, clatIfaceName)
	_, _ = c.sh.Run(script, 8*time.Second)
}
