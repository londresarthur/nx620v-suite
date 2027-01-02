package main

import (
	"strings"
	"testing"
)

func TestParsePingOutput(t *testing.T) {
	busybox := `PING 1.1.1.1 (1.1.1.1): 56 data bytes
64 bytes from 1.1.1.1: seq=0 ttl=58 time=22.410 ms
64 bytes from 1.1.1.1: seq=1 ttl=58 time=24.590 ms

--- 1.1.1.1 ping statistics ---
2 packets transmitted, 2 packets received, 0% packet loss
round-trip min/avg/max = 22.410/23.500/24.590 ms`

	loss, avg, ok := parsePingOutput(busybox)
	if !ok || loss != 0 || avg == nil || *avg != 23.5 {
		t.Fatalf("unexpected parse result: ok=%v loss=%v avg=%v", ok, loss, avg)
	}

	failOut := `2 packets transmitted, 0 packets received, 100% packet loss`
	loss2, avg2, ok2 := parsePingOutput(failOut)
	if ok2 || loss2 != 100 || avg2 != nil {
		t.Fatalf("expected failure on 100%% loss: ok=%v loss=%v avg=%v", ok2, loss2, avg2)
	}
}

func TestBuildQuickDiagVerdict(t *testing.T) {
	mk := func(v4, v6, dns, https, mtu string) []QuickDiagCheck {
		return []QuickDiagCheck{
			{ID: "ipv4", Status: v4},
			{ID: "ipv6", Status: v6},
			{ID: "dns", Status: dns},
			{ID: "https", Status: https},
			{ID: "mtu", Status: mtu},
		}
	}

	ok, tone, pt, _ := buildQuickDiagVerdict(mk("ok", "ok", "ok", "ok", "ok"), quickDiagContext{})
	if !ok || tone != "success" || !strings.Contains(pt, "saudável") {
		t.Fatalf("expected healthy verdict, got ok=%v tone=%s pt=%q", ok, tone, pt)
	}

	ok, tone, pt, _ = buildQuickDiagVerdict(mk("fail", "ok", "ok", "ok", "warn"), quickDiagContext{})
	if ok || tone != "warning" || !strings.Contains(pt, "IPv4 indisponível") {
		t.Fatalf("expected IPv4-missing verdict, got ok=%v tone=%s pt=%q", ok, tone, pt)
	}

	ok, tone, pt, _ = buildQuickDiagVerdict(mk("ok", "ok", "fail", "fail", "ok"), quickDiagContext{})
	if ok || tone != "error" || !strings.Contains(pt, "DNS falhou") {
		t.Fatalf("expected DNS-failed verdict, got ok=%v tone=%s pt=%q", ok, tone, pt)
	}

	ok, tone, pt, _ = buildQuickDiagVerdict(mk("ok", "warn", "ok", "ok", "fail"), quickDiagContext{wgActive: true, wgClient: true, wgIPv4Only: true})
	if !ok || tone != "warning" || !strings.Contains(pt, "MTU") {
		t.Fatalf("expected MTU warning verdict, got ok=%v tone=%s pt=%q", ok, tone, pt)
	}

	ok, tone, pt, _ = buildQuickDiagVerdict(mk("fail", "fail", "fail", "fail", "fail"), quickDiagContext{wgActive: true, wgClient: true, wgKillSwitch: true})
	if ok || tone != "error" || !strings.Contains(pt, "Kill-Switch") {
		t.Fatalf("expected WG kill-switch verdict, got ok=%v tone=%s pt=%q", ok, tone, pt)
	}
}
