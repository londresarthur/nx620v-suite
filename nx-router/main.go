// nx-router: painel do NX620v que roda dentro do proprio roteador.
package main

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"runtime/debug"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	_ "golang.org/x/crypto/x509roots/fallback"
)

const usage = `uso: nx-router <comando>

  set-pin   define o PIN de acesso opcional (salvo com hash PBKDF2-SHA256)
  clear-pin remove o PIN de acesso
  set-pass  define a senha de administrador do roteador, usada pela API da TP-Link
  start     inicia em segundo plano e espera abrir; nao faz nada se ja estiver rodando
  stop      encerra
  status    informa se esta rodando
  run       roda em primeiro plano no roteador
  version   mostra a versao
  install   poe este arquivo no lugar do programa atual e abre (use pelo instalar.py)
  rollback  volta para a versao anterior

A configuracao fica em config.json, ao lado do programa.`

var (
	logPath  = filepath.Join(os.TempDir(), "nx-router.log")
	lockPath = filepath.Join(os.TempDir(), "nx-router.lock")
)

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, usage)
		os.Exit(2)
	}
	if os.Args[1] == "version" {
		fmt.Println(version)
		return
	}
	if len(os.Args) != 2 {
		fmt.Fprintln(os.Stderr, usage)
		os.Exit(2)
	}
	exe, err := os.Executable()
	if err == nil {
		var st *Store
		if st, err = openStore(filepath.Join(filepath.Dir(exe), "config.json")); err == nil {
			err = command(os.Args[1], exe, st)
		}
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "erro:", err)
		os.Exit(1)
	}
}

func command(name, exe string, st *Store) error {
	switch name {
	case "set-pin":
		return setPin(st)
	case "clear-pin":
		if err := st.Update(func(c *Config) { c.PIN = ""; c.PINHash = ""; c.PINSetupDone = true }); err != nil {
			return err
		}
		fmt.Fprintln(os.Stderr, "PIN removido.")
		return nil
	case "set-pass":
		return setPass(st)
	case "start":
		return start(exe, st)
	case "stop":
		return stop()
	case "status":
		if !healthy(st) {
			return errors.New("parado")
		}
		fmt.Println("rodando na porta", st.Get().Port)
		return nil
	case "install", "rollback":
		if err := stopForSwap(st); err != nil {
			return err
		}
		open := func(exe string) error { return start(exe, st) }
		if name == "install" {
			return install(exe, st, open)
		}
		return rollback(exe, open)
	case "run":
		return run(st, &localShell{bin: "/bin/sh"})
	}
	return errors.New("comando desconhecido\n\n" + usage)
}

func setPin(st *Store) error {
	fmt.Fprintf(os.Stderr, "Novo PIN (minimo %d caracteres): ", minPIN)
	ln, err := bufio.NewReader(io.LimitReader(os.Stdin, 256)).ReadString('\n')
	if err != nil && ln == "" {
		return errors.New("nenhum PIN informado")
	}
	pin, err := checkPIN(ln)
	if err == nil {
		var h string
		if h, err = hashPIN(pin); err == nil {
			err = st.Update(func(c *Config) { c.PIN = ""; c.PINHash = h; c.PINSetupDone = true })
		}
	}
	if err == nil {
		fmt.Fprintln(os.Stderr, "PIN salvo (hash PBKDF2-SHA256). Se o painel estiver rodando, reinicie com stop e start.")
	}
	return err
}

func setPass(st *Store) error {
	fmt.Fprint(os.Stderr, "Senha de administrador do roteador: ")
	ln, err := bufio.NewReader(io.LimitReader(os.Stdin, 256)).ReadString('\n')
	if ln = strings.TrimRight(ln, "\r\n"); ln == "" {
		return fmt.Errorf("nenhuma senha informada (%v)", err)
	}
	if err = st.Update(func(c *Config) { c.Pass = ln }); err == nil {
		fmt.Fprintln(os.Stderr, "Senha salva. Se o painel estiver rodando, reinicie com stop e start.")
	}
	return err
}

func healthy(st *Store) bool {
	c := http.Client{Timeout: 2 * time.Second}
	r, err := c.Get("http://127.0.0.1:" + strconv.Itoa(st.Get().Port) + "/healthz")
	if err != nil {
		return false
	}
	defer r.Body.Close()
	b, _ := io.ReadAll(io.LimitReader(r.Body, 64))
	return strings.HasPrefix(string(b), "nx-router ok")
}

func start(exe string, st *Store) error {
	if healthy(st) {
		fmt.Println("ja esta rodando na porta", st.Get().Port)
		return nil
	}
	lg, err := os.OpenFile(logPath, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o600)
	if err != nil {
		return err
	}
	defer lg.Close()
	cmd := exec.Command(exe, "run")
	cmd.Dir, cmd.Stdout, cmd.Stderr = "/", lg, lg // entrada: /dev/null
	detach(cmd)
	if err := cmd.Start(); err != nil {
		return err
	}
	exited := make(chan error, 1)
	go func() { exited <- cmd.Wait() }()
	for range 90 {
		if healthy(st) {
			fmt.Println("iniciado na porta", st.Get().Port)
			return nil
		}
		select {
		case <-exited:
			b, _ := os.ReadFile(logPath)
			return fmt.Errorf("o painel encerrou ao iniciar:\n%s", b)
		case <-time.After(500 * time.Millisecond):
		}
	}
	return errors.New("o painel nao abriu a tempo; veja " + logPath)
}

func stop() error {
	f, free := lockFile(lockPath)
	if free {
		f.Close()
		return errors.New("nao esta rodando")
	}
	b, err := os.ReadFile(lockPath)
	if err != nil {
		return err
	}
	pid, err := strconv.Atoi(strings.TrimSpace(string(b)))
	if err != nil || pid <= 1 {
		return errors.New("PID desconhecido em " + lockPath)
	}
	p, err := os.FindProcess(pid)
	if err == nil {
		err = terminate(p)
	}
	if err != nil {
		return err
	}
	for range 160 { // a linha da baixa na operadora, e a por VoLTE desliga o IMS, antes de sair
		if f, free := lockFile(lockPath); free {
			f.Close()
			fmt.Println("encerrado")
			return nil
		}
		time.Sleep(250 * time.Millisecond)
	}
	return errors.New("o painel nao encerrou")
}

// lanIP devolve o IPv4 da rede local. A porta nunca abre na interface do modem.
func lanIP() (string, error) {
	ifc, err := net.InterfaceByName("br0")
	if err != nil {
		return "", err
	}
	addrs, err := ifc.Addrs()
	if err != nil {
		return "", err
	}
	for _, a := range addrs {
		if n, ok := a.(*net.IPNet); ok && n.IP.To4() != nil {
			return n.IP.String(), nil
		}
	}
	return "", errors.New("br0 ainda sem IPv4")
}

func listen(ctx context.Context, c Config) (net.Listener, error) {
	var last error
	for range 120 { // logo apos ligar, a rede local pode demorar
		ip := c.Listen
		iface := ""
		if ip == "" {
			ip, last = lanIP()
			iface = "br0"
		}
		if ip != "" {
			var l net.Listener
			if l, last = listenBound(ctx, "tcp4", net.JoinHostPort(ip, strconv.Itoa(c.Port)), iface); last == nil {
				return l, nil
			}
		}
		select {
		case <-ctx.Done():
			return nil, ctx.Err()
		case <-time.After(time.Second):
		}
	}
	return nil, last
}

// cappedLog zera o arquivo ao passar de 256 KB: /tmp fica na RAM.
type cappedLog struct {
	mu sync.Mutex
	n  int
}

func (l *cappedLog) Write(p []byte) (int, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.n += len(p); l.n > 256<<10 {
		if fi, err := os.Stderr.Stat(); err == nil && fi.Mode().IsRegular() {
			_ = os.Stderr.Truncate(0)
			_, _ = os.Stderr.Seek(0, io.SeekStart)
		}
		l.n = len(p)
	}
	return os.Stderr.Write(p)
}

func run(st *Store, sh Runner) error {
	log.SetOutput(&cappedLog{})
	c := st.Get()
	lock, ok := lockFile(lockPath)
	if !ok {
		return errors.New("ja existe um painel rodando")
	}
	defer lock.Close()
	_ = lock.Truncate(0)
	_, _ = lock.WriteAt([]byte(strconv.Itoa(os.Getpid())), 0)

	unlockCPUAffinity()
	debug.SetGCPercent(100)
	debug.SetMemoryLimit(160 << 20)
	if len(hangup) > 0 {
		signal.Ignore(hangup...)
	}
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()

	api := NewTPLink(func() (string, string) {
		ip, err := lanIP()
		if err != nil {
			ip = "127.0.0.1"
		}
		return ip, st.Get().Pass
	})
	srv, err := NewServer(st, NewModem(sh), api)
	if err != nil {
		return err
	}
	srv.enforceLanGuard = true
	if isLinuxHost() && c.Listen == "" {
		srv.fwPort = c.Port
		installLANFirewall(sh, c.Port)
	}
	srv.fan.guard = func() {
		_, _ = sh.Run(fmt.Sprintf("(trap '' HUP; while kill -0 %d 2>/dev/null; do sleep 5; done; killall -CONT thermal_engine) </dev/null >/dev/null 2>&1 &", os.Getpid()), 5*time.Second)
	}
	hs := &http.Server{Handler: srv.Handler(), ReadHeaderTimeout: 10 * time.Second, ReadTimeout: 30 * time.Second, IdleTimeout: time.Minute}
	errc := make(chan error, 2)
	lan, err := listen(ctx, c)
	if err != nil {
		return err
	}
	lanAddr := lan.Addr().(*net.TCPAddr).IP.String()
	tlsCfg, tlsInfo, tlsErr := ensureTLS(filepath.Dir(st.path), []string{lanAddr})
	if tlsErr != nil {
		log.Print("aviso TLS (continuando em HTTP): ", tlsErr)
	} else {
		srv.tlsInfo = tlsInfo
		log.Print("certificado TLS pronto: ", formatCertSummary(tlsInfo))
	}
	serve := func(l net.Listener) {
		if tlsCfg != nil {
			l = newDualListener(l, tlsCfg)
			log.Print("painel em https://", l.Addr(), " (HTTP + HTTPS na mesma porta)")
		} else {
			log.Print("painel em http://", l.Addr())
		}
		go func() { errc <- hs.Serve(l) }()
	}
	serve(lan)
	if ip := lan.Addr().(*net.TCPAddr).IP; !ip.IsLoopback() && !ip.IsUnspecified() {
		lo, err := listenBound(ctx, "tcp4", "127.0.0.1:"+strconv.Itoa(c.Port), "lo")
		if err != nil {
			return err
		}
		serve(lo)
	}
	// Listener dinamico dedicado na interface wg0 somente quando allow_panel_access == true.
	var wgLnMu sync.Mutex
	var wgLn net.Listener
	var wgLnIP string
	srv.wg.SetPanelHook(c.Port, func(wgIP string, allow bool) {
		wgLnMu.Lock()
		defer wgLnMu.Unlock()
		if !allow || wgIP == "" {
			if wgLn != nil {
				_ = wgLn.Close()
				wgLn = nil
				wgLnIP = ""
			}
			return
		}
		if wgLn != nil && wgLnIP == wgIP {
			return
		}
		if wgLn != nil {
			_ = wgLn.Close()
			wgLn = nil
			wgLnIP = ""
		}
		addr := net.JoinHostPort(wgIP, strconv.Itoa(c.Port))
		l, lerr := listenBound(ctx, "tcp4", addr, wgIfaceName)
		if lerr != nil {
			log.Printf("aviso listener painel WireGuard (%s): %v", addr, lerr)
			return
		}
		wgLn = l
		wgLnIP = wgIP
		if tlsCfg != nil {
			l = newDualListener(l, tlsCfg)
		}
		log.Printf("painel autorizado via WireGuard em %s (%s)", addr, wgIfaceName)
		go func(ln net.Listener) {
			if err := hs.Serve(ln); err != nil && !errors.Is(err, http.ErrServerClosed) && !errors.Is(err, net.ErrClosed) {
				log.Printf("listener painel WireGuard encerrado: %v", err)
			}
		}(l)
	})
	if st.S("status_led_phone") == "1" {
		setPhoneLED(true)
	}
	if isLinuxHost() {
		srv.clat.Start(ctx)
	}
	rebooted := srv.checkBoot()
	if !rebooted {
		go func() {
			if err := srv.wg.RestoreActive(); err != nil {
				log.Printf("wireguard restart-restore: %v", err)
			}
		}()
	}
	go srv.wifi.MigrateFromT4()
	if srv.sleep != nil {
		go srv.sleep.RecoverOnStartup()
	}
	go func() {
		_, _, _ = srv.sys.ensureRALifetime()
		srv.sys.reattachDiagHub()
	}()
	go srv.runAutoReapplyOnBoot(ctx)
	go srv.ddns.Start(ctx)
	go srv.wg.StartDNSWatchdog(ctx)
	srv.tg.Start(ctx)
	srv.vw.Start(ctx)
	go srv.updater.StartLoop(ctx)
	go srv.watchACSLanIP(ctx)
	go srv.Loop(ctx.Done())
	select {
	case <-ctx.Done():
		log.Print("encerrando")
		end, stop := context.WithTimeout(context.Background(), 2*time.Second)
		defer stop()
		_ = hs.Shutdown(end)
		srv.Close()
		return nil
	case err := <-errc:
		return err
	}
}
