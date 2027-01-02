package telegram

import (
	"strings"
	"testing"
)

func TestCanonicalQuickDiagCommands(t *testing.T) {
	for _, cmd := range []string{"testar", "diag", "diagnostico", "ping"} {
		if got := canonical(cmd); got != "testar" {
			t.Errorf("canonical(%q) = %q, want testar", cmd, got)
		}
	}
}

func TestFormatQuickDiagMessage(t *testing.T) {
	res := M{
		"total_ms":   float64(1400),
		"verdict":    "Conectividade saudável.",
		"verdict_en": "Healthy connectivity.",
		"checks": []any{
			M{"name": "IPv4 (1.1.1.1)", "status": "ok", "ms": float64(23), "detail": "0% perda", "detail_en": "0% loss"},
			M{"name": "DNS (cloudflare.com)", "status": "fail", "detail": "Falha na resolução", "detail_en": "Resolution failed"},
		},
	}
	pt := formatQuickDiagMessage(Lang("pt"), res)
	if !strings.Contains(pt, "Diagnóstico rápido (1.4 s)") || !strings.Contains(pt, "✅ IPv4 (1.1.1.1): 23 ms · 0% perda") || !strings.Contains(pt, "❌ DNS (cloudflare.com): Falha na resolução") {
		t.Fatalf("unexpected PT output:\n%s", pt)
	}
	en := formatQuickDiagMessage(Lang("en"), res)
	if !strings.Contains(en, "Quick diagnostics (1.4 s)") || !strings.Contains(en, "0% loss") || !strings.Contains(en, "Summary: Healthy connectivity.") {
		t.Fatalf("unexpected EN output:\n%s", en)
	}
}
