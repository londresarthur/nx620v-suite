// Copia web/static para ./web, ja compactado, para embutir no binario.
// Uso, em nx-router:  go run ./tools/pack
package main

import (
	"bytes"
	"compress/gzip"
	"fmt"
	"io/fs"
	"log"
	"os"
	"path/filepath"
	"strings"
)

// A pagina e a mesma do painel do PC; estes textos falam do lpac e do computador, que aqui nao existem.
var texts = [][2]string{
	{"Avisos à operadora (lpac)", "Avisos à operadora"},
	{"Lendo o chip pelo lpac…", "Lendo o chip…"},
	{"O lpac leu o mesmo EID e os mesmos perfis que o painel.", "Leitura do chip concluída."},
	{"antes de instalar. Este computador precisa de internet.", "antes de instalar. O roteador precisa de internet, por um perfil ativo."},
	{"Carrier notifications (lpac)", "Carrier notifications"},
	{"Reading the chip through lpac…", "Reading the chip…"},
	{"lpac read the same EID and profiles as the panel.", "Chip read complete."},
	{"before installing. This computer needs internet access.", "before installing. The router needs internet access through an active profile."},
}

func main() {
	seen := make([]bool, len(texts))
	src, dst := filepath.Join("..", "web", "static"), "web"
	if _, err := os.Stat("go.mod"); err != nil {
		log.Fatal("rode dentro de nx-router")
	}
	if err := os.RemoveAll(dst); err != nil {
		log.Fatal(err)
	}
	total := 0
	err := filepath.WalkDir(src, func(p string, d fs.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return err
		}
		b, err := os.ReadFile(p)
		if err != nil {
			return err
		}
		if strings.HasSuffix(p, ".js") {
			for i, x := range texts {
				if bytes.Contains(b, []byte(x[0])) {
					seen[i], b = true, bytes.ReplaceAll(b, []byte(x[0]), []byte(x[1]))
				}
			}
		}
		rel, _ := filepath.Rel(src, p)
		out := filepath.Join(dst, rel)
		if !strings.HasSuffix(p, ".woff2") && !strings.HasSuffix(p, ".woff") && !strings.HasSuffix(p, ".png") {
			var z bytes.Buffer
			w, _ := gzip.NewWriterLevel(&z, gzip.BestCompression)
			w.Write(b)
			w.Close()
			b, out = z.Bytes(), out+".gz"
		}
		total += len(b)
		if err := os.MkdirAll(filepath.Dir(out), 0o755); err != nil {
			return err
		}
		return os.WriteFile(out, b, 0o644)
	})
	if err != nil {
		log.Fatal(err)
	}
	for i, ok := range seen {
		if !ok {
			log.Printf("aviso: a pagina nao tem mais o texto %q", texts[i][0])
		}
	}
	binTotal := packBins()
	fmt.Printf("bytes embutidos: web=%d bin=%d total=%d\n", total, binTotal, total+binTotal)
}

func packBins() int {
	dst := "bin"
	if err := os.RemoveAll(dst); err != nil {
		log.Fatal(err)
	}
	if err := os.MkdirAll(dst, 0o755); err != nil {
		log.Fatal(err)
	}
	total := 0
	writeGzip := func(srcPath, dstName string, required bool) {
		raw, err := os.ReadFile(srcPath)
		if err != nil {
			if required {
				log.Fatalf("binario obrigatorio ausente (%s): %v", srcPath, err)
			}
			return
		}
		var z bytes.Buffer
		w, _ := gzip.NewWriterLevel(&z, gzip.BestCompression)
		_, _ = w.Write(raw)
		_ = w.Close()
		out := filepath.Join(dst, dstName)
		if err := os.WriteFile(out, z.Bytes(), 0o644); err != nil {
			log.Fatal(err)
		}
		total += z.Len()
	}

	writeGzip(filepath.Join("assets", "bin", "nx_netload"), "nx_netload.gz", true)
	writeGzip(filepath.Join("assets", "bin", "nx_speedd"), "nx_speedd.gz", true)
	writeGzip(filepath.Join("assets", "bin", "wps_wake.ko"), "wps_wake.ko.gz", true)

	// Required E0 kernel bridge (.ko) + ABI metadata from assets/bin/
	// (with optional local override from ../data/precal/ when testing a custom firmware build).
	koSrc := filepath.Join("assets", "bin", "nx_precal_bridge.ko")
	abiSrc := filepath.Join("assets", "bin", "nx_precal_abi.json")
	if _, err := os.Stat(koSrc); err != nil {
		if matches, _ := filepath.Glob(filepath.Join("..", "data", "precal", "*_nx_precal_bridge_*.ko")); len(matches) > 0 {
			koSrc = matches[0]
		}
	}
	if _, err := os.Stat(abiSrc); err != nil {
		if abiMatches, _ := filepath.Glob(filepath.Join("..", "data", "precal", "*_abi_*.json")); len(abiMatches) > 0 {
			abiSrc = abiMatches[0]
		}
	}
	writeGzip(koSrc, "nx_precal_bridge.ko.gz", true)
	rawABI, err := os.ReadFile(abiSrc)
	if err != nil {
		log.Fatalf("metadado ABI E0 obrigatorio ausente (%s): %v", abiSrc, err)
	}
	if err := os.WriteFile(filepath.Join(dst, "nx_precal_abi.json"), rawABI, 0o644); err != nil {
		log.Fatal(err)
	}
	total += len(rawABI)
	return total
}
