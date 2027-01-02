package telegram

import "testing"

func TestParseSleepDuration(t *testing.T) {
	cases := []struct {
		in   string
		want int
	}{
		{"", 0},
		{"30", 30 * 60},
		{"15m", 15 * 60},
		{"2h", 2 * 3600},
		{"1h30m", 90 * 60},
		{"1d", 86400},
		{"2d4h10m", 2*86400 + 4*3600 + 10*60},
		{"200d", 90 * 86400},
	}
	for _, tc := range cases {
		if got := parseSleepDuration(tc.in); got != tc.want {
			t.Errorf("parseSleepDuration(%q) = %d, want %d", tc.in, got, tc.want)
		}
	}
}

func TestCanonicalSleepCommands(t *testing.T) {
	if canonical("dormir") != "dormir" || canonical("sleep") != "dormir" {
		t.Fatal("canonical dormir/sleep falhou")
	}
	if canonical("acordar") != "acordar" || canonical("wake") != "acordar" {
		t.Fatal("canonical acordar/wake falhou")
	}
}
