package telegram

import (
	"context"
	"crypto/rand"
	"errors"
	"fmt"
	"log"
	"net/http"
	"runtime/debug"
	"slices"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

type timing struct {
	revert, settle, probe, sms, telemetry, ticket, late time.Duration
}

var normal = timing{revert: 4 * time.Minute, settle: 10 * time.Second, probe: 10 * time.Second,
	sms: time.Minute, telemetry: 2 * time.Minute, ticket: 2 * time.Minute, late: time.Minute}

// ticket e uma acao a espera do toque em Confirmar. Vale uma vez e vive so na memoria:
// um toque reentregue pelo Telegram depois de um reinicio nao faz nada.
type ticket struct {
	run   func(context.Context)
	until time.Time
}

// notice e um aviso na fila, com o momento em que aconteceu.
type notice struct {
	text string
	at   time.Time
	sms  bool // traz o texto de um SMS
}

type Bot struct {
	st     *Store
	tg     *Telegram
	panel  *Panel
	t      timing
	out    chan notice
	zone   func() *time.Location // nil se o fuso for desconhecido
	busy   atomic.Bool
	menu   atomic.Bool // lista de comandos ja enviada no idioma atual
	mu     sync.Mutex
	ticks  map[string]ticket
	undo   *Change
	lastOK time.Time
	hang   context.CancelFunc // encerra a consulta em espera
	fault  error              // ultima falha ao consultar o Telegram
}

func newBot(st *Store, tgBase string, h http.Handler) *Bot {
	return &Bot{st: st, tg: newTelegram(tgBase, st.Get().Token), panel: &Panel{h}, t: normal,
		out: make(chan notice, 32), zone: RouterZone, ticks: map[string]ticket{}}
}

func (b *Bot) lang() Lang { return b.st.Get().Lang }

// say poe na fila; sender insiste ate a internet voltar.
func (b *Bot) say(f func(Lang) string) {
	select {
	case b.out <- notice{text: f(b.lang()), at: time.Now()}:
	default:
		log.Print("telegram: fila de mensagens cheia")
	}
}

// push poe na fila o SMS inteiro. O texto nunca vai para o registro.
func (b *Bot) push(m SMS) {
	l := b.lang()
	select {
	case b.out <- notice{text: l.T("Novo SMS\n", "New SMS\n") + l.sms(m), at: time.Now(), sms: true}:
	default:
		log.Print("telegram: fila de mensagens cheia")
	}
}

func (b *Bot) tell(pt, en string) { b.say(func(l Lang) string { return l.T(pt, en) }) }

// deliver envia um aviso; se ele atrasou, diz quando aconteceu.
func (b *Bot) deliver(ctx context.Context, n notice) error {
	text := n.text
	if n.sms && !b.st.Get().SMSPush { // desligado enquanto esperava a internet
		text = b.lang().arrived(1)
	}
	if time.Since(n.at) > b.t.late {
		// Qualquer resposta traz a hora certa: o relogio do roteador pode estar errado ou ter mudado.
		if _, err := b.tg.Me(ctx); err != nil {
			return err
		}
		text = b.lang().when(b.tg.now(), time.Since(n.at), b.zone()) + text
	}
	return b.tg.Send(ctx, b.st.Get().Owner, text, nil)
}

func (b *Bot) sender(ctx context.Context) {
	for {
		select {
		case <-ctx.Done():
			return
		case n := <-b.out:
			for {
				err := b.deliver(ctx, n)
				var te *tgError
				if err == nil || errors.As(err, &te) && te.Code != 429 && te.Code < 500 {
					if err != nil {
						log.Print("telegram: envio: ", err)
					}
					break
				}
				wait := b.t.probe
				if te != nil && te.Retry > 0 {
					wait = time.Duration(te.Retry) * time.Second
				}
				if !pause(ctx, wait) {
					return
				}
			}
		}
	}
}

// safe impede que um erro interno do bot derrube o painel.
func safe(name string, f func()) (ok bool) {
	defer func() {
		if r := recover(); r != nil {
			log.Printf("telegram: erro interno em %s: %v\n%s", name, r, debug.Stack())
			ok = false
		}
	}()
	f()
	return true
}

// keep religa uma tarefa que parou por erro interno.
func (b *Bot) keep(ctx context.Context, name string, tries int, f func(context.Context)) {
	for i := 0; i < tries; i++ {
		if safe(name, func() { f(ctx) }) || !pause(ctx, b.t.probe) {
			return
		}
	}
}

const always = 1 << 30

type command struct{ pt, ptHelp, en, enHelp string }

var commands = []command{
	{"status", "Resumo do roteador", "status", "Router summary"},
	{"sinal", "Sinal e antena", "signal", "Signal and cell"},
	{"temp", "Temperaturas e ventoinha", "temp", "Temperatures and fan"},
	{"ip", "IPs atuais da conexão", "ip", "Current connection IPs"},
	{"testar", "Diagnóstico rápido de conectividade", "diag", "Quick connectivity diagnostics"},
	{"consumo", "Dados usados desde que ligou", "usage", "Data used since startup"},
	{"esim", "Ver e trocar o perfil", "esim", "See and switch the profile"},
	{"modo", "4G, 5G ou automático", "mode", "4G, 5G or automatic"},
	{"5g", "SA, NSA ou os dois", "5g", "SA, NSA or both"},
	{"bandas", "Ver e escolher bandas", "bands", "See and choose bands"},
	{"desfazer", "Voltar a última mudança de rede", "undo", "Undo the last network change"},
	{"ventoinha", "Controlar a ventoinha", "fan", "Control the fan"},
	{"led", "Apagar ou acender o LED do painel", "led", "Turn the panel LED on or off"},
	{"dormir", "Colocar o roteador em suspensão", "sleep", "Put the router to sleep"},
	{"acordar", "Acordar do modo Eco Conectado", "wake", "Wake from Eco Connected mode"},
	{"sms", "Ler os SMS", "sms", "Read SMS"},
	{"reiniciar", "Reiniciar rede ou roteador", "reboot", "Restart the network or the router"},
	{"avisos", "Escolher os avisos", "alerts", "Choose the alerts"},
	{"ajuda", "Lista de comandos", "help", "List of commands"},
}

// canonical aceita os nomes dos dois idiomas, qualquer que seja o do bot.
func canonical(s string) string {
	switch s {
	case "start", "menu":
		return "ajuda"
	case "diagnostico", "ping":
		return "testar"
	}
	for _, c := range commands {
		if s == c.pt || s == c.en {
			return c.pt
		}
	}
	return ""
}

func (b *Bot) sendMenu(ctx context.Context) {
	l, cs := b.lang(), []M{}
	for _, c := range commands {
		cs = append(cs, M{"command": l.T(c.pt, c.en), "description": l.T(c.ptHelp, c.enHelp)})
	}
	if b.st.Get().Username == "" { // vinculo importado do nx-bot separado
		if me, err := b.tg.Me(ctx); err == nil {
			_ = b.st.Update(func(c *Config) { c.Username = me.Username })
		}
	}
	if b.tg.call(ctx, b.tg.http, "setMyCommands", M{"commands": cs}, nil) == nil && b.lang() == l {
		b.menu.Store(true)
	}
}

func (b *Bot) setFault(err error) {
	b.mu.Lock()
	b.fault = err
	b.mu.Unlock()
}

func (b *Bot) getFault() error {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.fault
}

// back registra que o Telegram respondeu depois de uma troca de rede e refaz a consulta em espera.
func (b *Bot) back() {
	b.setFault(nil)
	b.mu.Lock()
	defer b.mu.Unlock()
	if b.hang != nil {
		b.hang()
	}
}

// Run atende ate ctx acabar.
func (b *Bot) Run(ctx context.Context) {
	b.lastOK = time.Now()
	go b.keep(ctx, "envio", always, b.sender)
	go b.keep(ctx, "retorno", 3, b.resume)
	go b.keep(ctx, "avisos", always, b.watch)
	go b.keep(ctx, "sms", always, b.watchSMS)
	b.keep(ctx, "consulta", always, b.poll)
}

func (b *Bot) poll(ctx context.Context) {
	var offset int64
	fresh := false
	for ctx.Err() == nil {
		if !b.menu.Load() {
			b.sendMenu(ctx)
		}
		pctx, cancel := context.WithCancel(ctx)
		b.mu.Lock()
		b.hang = cancel
		b.mu.Unlock()
		wait := 50
		if b.getFault() != nil || fresh {
			wait = 0 // resposta imediata: confirma logo a volta da conexao
		}
		ups, err := b.tg.Updates(pctx, offset, wait)
		fresh = pctx.Err() != nil
		cancel()
		if ctx.Err() != nil {
			return
		}
		if fresh { // a rede mudou: a conexao em espera ficou presa na antiga
			b.tg.drop()
			b.lastOK = time.Now()
			continue
		}
		b.setFault(err)
		if err != nil {
			log.Print("telegram: consulta: ", err)
			b.tg.drop()
			wait := 5 * time.Second
			var te *tgError
			if errors.As(err, &te) {
				wait = max(30*time.Second, time.Duration(te.Retry)*time.Second)
			}
			pause(ctx, min(wait, 3*b.t.probe))
			continue
		}
		if off := time.Since(b.lastOK); off > 3*time.Minute && !b.busy.Load() && b.st.Get().Alerts {
			b.say(func(l Lang) string {
				return fmt.Sprintf(l.T("A internet voltou, depois de cerca de %s fora.", "The internet is back after about %s down."), l.human(off))
			})
		}
		b.lastOK = time.Now()
		stale := 0
		for _, u := range ups {
			offset = u.ID + 1
			safe("comando", func() {
				if b.handle(ctx, u) {
					stale++
				}
			})
		}
		if stale > 0 {
			b.tell("Ignorei o que você pediu enquanto eu estava fora do ar. Se ainda quiser, peça de novo.",
				"I ignored what you asked while I was offline. If you still want it, ask again.")
		}
	}
}

// handle devolve true se a ordem era do dono, mas velha demais para executar.
func (b *Bot) handle(ctx context.Context, u Update) (stale bool) {
	owner := b.st.Get().Owner
	mine := func(f *User, m *Message) bool {
		return owner != 0 && f != nil && f.ID == owner && m != nil && m.Chat.Type == "private" && m.Chat.ID == owner
	}
	if q := u.Callback; q != nil {
		if !mine(q.From, q.Message) {
			return
		}
		if strings.HasPrefix(q.Data, "v:") { // so mostra algo
			b.tg.Answer(ctx, q.ID, "")
			b.command(ctx, q.Data[2:], "")
			return
		}
		b.mu.Lock()
		t, ok := b.ticks[q.Data]
		delete(b.ticks, q.Data)
		b.mu.Unlock()
		b.tg.Unbutton(ctx, owner, q.Message.ID)
		if !ok || time.Now().After(t.until) {
			b.tg.Answer(ctx, q.ID, b.lang().T("Esse botão expirou. Peça de novo.", "That button has expired. Ask again."))
			return
		}
		b.tg.Answer(ctx, q.ID, "")
		t.run(ctx)
		return
	}
	m := u.Message
	if m == nil || !mine(m.From, m) {
		return
	}
	if n := or(m.From.Name, m.From.Username); n != "" && b.st.Get().OwnerName == "" { // vinculo importado
		_ = b.st.Update(func(c *Config) { c.OwnerName = n })
	}
	// Ordens antigas, enviadas enquanto o roteador estava fora, nao sao executadas.
	if b.tg.now().Sub(time.Unix(m.Date, 0)) > 3*time.Minute {
		return true
	}
	f := strings.Fields(m.Text)
	if len(f) == 0 {
		return
	}
	cmd, _, _ := strings.Cut(strings.TrimPrefix(strings.ToLower(f[0]), "/"), "@")
	b.command(ctx, canonical(cmd), strings.ToLower(strings.Join(f[1:], " ")))
	return
}

func (b *Bot) button(text string, run func(context.Context)) Button {
	id := "a:" + rand.Text()
	b.mu.Lock()
	defer b.mu.Unlock()
	for k, t := range b.ticks {
		if time.Now().After(t.until) {
			delete(b.ticks, k)
		}
	}
	b.ticks[id] = ticket{run, time.Now().Add(b.t.ticket)}
	return Button{text, id}
}

func (b *Bot) send(ctx context.Context, s string, rows ...[]Button) {
	if err := b.tg.Send(ctx, b.st.Get().Owner, s, rows); err != nil {
		log.Print("telegram: envio: ", err)
	}
}

func (b *Bot) confirm(ctx context.Context, q string, run func(context.Context)) {
	l := b.lang()
	b.send(ctx, q, []Button{b.button(l.T("Confirmar", "Confirm"), run), b.button(l.T("Cancelar", "Cancel"), func(ctx context.Context) {
		b.send(ctx, l.T("Cancelado. Nada foi alterado.", "Canceled. Nothing was changed."))
	})})
}

func (b *Bot) fail(ctx context.Context, err error) {
	if errors.Is(err, errInbox) {
		err = errors.New(b.lang().T("não consegui ler a caixa de SMS", "I could not read the SMS inbox"))
	}
	b.send(ctx, b.lang().T("Não deu certo: ", "It did not work: ")+err.Error()+".")
}

func (b *Bot) command(ctx context.Context, cmd, arg string) {
	l := b.lang()
	if b.busy.Load() && !slices.Contains([]string{"ajuda", "avisos"}, cmd) {
		b.send(ctx, l.T("Estou no meio de uma mudança de rede. Aviso quando terminar.", "I am in the middle of a network change. I will tell you when it is done."))
		return
	}
	switch cmd {
	case "ajuda":
		s := l.T("Comandos do NX620v:\n", "NX620v commands:\n")
		for _, c := range commands {
			s += "\n/" + l.T(c.pt+": "+c.ptHelp, c.en+": "+c.enHelp)
		}
		b.send(ctx, s, []Button{{"Status", "v:status"}, {l.T("Sinal", "Signal"), "v:sinal"}, {"eSIM", "v:esim"}},
			[]Button{{"IPs", "v:ip"}, {l.T("Diagnóstico", "Diagnostics"), "v:testar"}, {l.T("Modo de rede", "Network mode"), "v:modo"}},
			[]Button{{l.T("Ventoinha", "Fan"), "v:ventoinha"}, {l.T("Reiniciar", "Restart"), "v:reiniciar"}})
	case "testar":
		b.quickDiag(ctx)
	case "status", "sinal", "ip", "temp", "consumo":
		t, err := b.panel.Telemetry()
		if err != nil {
			b.fail(ctx, err)
			return
		}
		b.send(ctx, map[string]func(M) string{"status": l.status, "sinal": l.signal, "ip": l.ips, "temp": l.temps, "consumo": l.usage}[cmd](t))
	case "esim":
		b.esim(ctx)
	case "modo":
		b.menuRAT(ctx)
	case "5g":
		b.menu5G(ctx)
	case "bandas":
		b.bands(ctx, arg)
	case "desfazer":
		b.mu.Lock()
		u := b.undo
		b.mu.Unlock()
		if u == nil {
			b.send(ctx, l.T("Não há mudança de rede feita por mim para desfazer.", "There is no network change of mine to undo."))
			return
		}
		b.askChange(ctx, *u)
	case "ventoinha":
		b.fan(ctx)
	case "led":
		b.led(ctx)
	case "dormir":
		b.sleepMenu(ctx, arg)
	case "acordar":
		b.wakeNow(ctx)
	case "sms":
		b.sms(ctx)
	case "reiniciar":
		b.reboot(ctx)
	case "avisos":
		b.alerts(ctx)
	default:
		b.send(ctx, l.T("Não conheço esse comando. Veja /ajuda.", "I do not know that command. See /help."))
	}
}

// --- mudancas de rede ---

func (b *Bot) askChange(ctx context.Context, c Change) {
	l := b.lang()
	b.confirm(ctx, fmt.Sprintf(l.T("Mudar para: %s?\n\nA internet cai por alguns instantes. Se não voltar em %s, eu desfaço sozinho.",
		"Switch to: %s?\n\nThe internet drops for a moment. If it is not back in %s, I undo it by myself."), c.Label, l.human(b.t.revert)),
		func(ctx context.Context) {
			go func() {
				// Se a vigia quebrar, o ajuste pendente em disco ainda e desfeito.
				if !safe("mudanca", func() { b.change(ctx, c) }) {
					b.keep(ctx, "retorno", 3, b.resume)
				}
			}()
		})
}

func (b *Bot) choice(c Change) Button {
	return b.button(c.Label, func(ctx context.Context) { b.askChange(ctx, c) })
}

func (l Lang) profile(p any) string {
	n := or(str(at(p, "nickname")), or(str(at(p, "name")), or(str(at(p, "provider")), l.T("perfil", "profile"))))
	if id := str(at(p, "iccid")); len(id) > 4 {
		n += l.T(" (final ", " (ending ") + id[len(id)-4:] + ")"
	}
	return n
}

func (b *Bot) esim(ctx context.Context) {
	l := b.lang()
	o, err := b.panel.call("GET", "/api/esim/info", nil)
	if err != nil {
		b.fail(ctx, err)
		return
	}
	s, rows := l.T("Perfis de eSIM:\n", "eSIM profiles:\n"), [][]Button{}
	for _, p := range list(o["profiles"]) {
		on, _ := at(p, "active").(bool)
		if on {
			s += "\n● " + l.profile(p) + l.T(", ativo", ", active")
			continue
		}
		s += "\n○ " + l.profile(p)
		rows = append(rows, []Button{b.choice(Change{Kind: "esim", Value: str(at(p, "iccid")), Label: l.profile(p)})})
	}
	if len(rows) > 0 {
		s += l.T("\n\nToque em um perfil para ativar.", "\n\nTap a profile to activate it.")
	}
	b.send(ctx, s, rows...)
}

func (b *Bot) options(ctx context.Context, kind string, all []int, name func(int) string) {
	c, err := b.current(kind)
	if err != nil {
		b.fail(ctx, err)
		return
	}
	rows := [][]Button{}
	for _, n := range all {
		if v := strconv.Itoa(n); v != c.Value {
			rows = append(rows, []Button{b.choice(Change{Kind: kind, Value: v, Label: name(n)})})
		}
	}
	b.send(ctx, fmt.Sprintf(b.lang().T("Agora: %s.\nEscolha outro:", "Now: %s.\nChoose another:"), c.Label), rows...)
}

func (b *Bot) menuRAT(ctx context.Context) { b.options(ctx, "rat", []int{21, 19, 15, 3}, b.lang().rat) }
func (b *Bot) menu5G(ctx context.Context)  { b.options(ctx, "5g", []int{7, 3, 5}, b.lang().opt) }

func bandList(l []int) string {
	s := []string{}
	for _, n := range l {
		s = append(s, strconv.Itoa(n))
	}
	return strings.Join(s, ", ")
}

func (b *Bot) bands(ctx context.Context, arg string) {
	l := b.lang()
	help := l.T("Para escolher, envie por exemplo:\n/bandas 4g 3,7,28\n/bandas 5g 78\n/bandas 4g todas", "To choose, send for example:\n/bands 4g 3,7,28\n/bands 5g 78\n/bands 4g all")
	if arg == "" {
		c, err := b.current("bands")
		if err != nil {
			b.fail(ctx, err)
			return
		}
		b.send(ctx, l.T("Bandas liberadas:", "Allowed bands:")+"\n4G: "+bandList(c.LTE)+"\n5G: "+bandList(c.NR)+"\n\n"+help)
		return
	}
	tech, rest, _ := strings.Cut(arg, " ")
	rest = strings.TrimSpace(rest)
	if tech != "4g" && tech != "5g" || rest == "" {
		b.send(ctx, help)
		return
	}
	o, err := b.panel.call("GET", "/api/bootstrap", nil)
	if err != nil {
		b.fail(ctx, err)
		return
	}
	all := bandNums(at(o, "supported_bands", map[string]string{"4g": "lte", "5g": "nr"}[tech]))
	if len(all) == 0 {
		b.send(ctx, l.T("Não consegui ler as bandas aceitas pelo modem.", "I could not read the bands the modem accepts."))
		return
	}
	want := []int{}
	if rest == "todas" || rest == "all" {
		want = all
	} else {
		for _, f := range strings.FieldsFunc(rest, func(r rune) bool { return r == ',' || r == ' ' || r == ';' }) {
			n, err := strconv.Atoi(strings.TrimLeft(f, "bn"))
			if err != nil || !slices.Contains(all, n) {
				b.send(ctx, fmt.Sprintf(l.T("O modem não aceita a banda %s em %s.\nAceitas: %s", "The modem does not accept band %s on %s.\nAccepted: %s"), f, strings.ToUpper(tech), bandList(all)))
				return
			}
			if !slices.Contains(want, n) {
				want = append(want, n)
			}
		}
	}
	if len(want) == 0 {
		b.send(ctx, help)
		return
	}
	c := Change{Kind: "bands", Label: l.T("bandas ", "bands ") + strings.ToUpper(tech) + " " + bandList(want)}
	if tech == "4g" {
		c.LTE = want
	} else {
		c.NR = want
	}
	b.askChange(ctx, c)
}

// --- acoes simples ---

func (b *Bot) do(text, path string, body any) func(context.Context) {
	return func(ctx context.Context) {
		if _, err := b.panel.call("POST", path, body); err != nil {
			b.fail(ctx, err)
			return
		}
		b.send(ctx, text)
	}
}

func (b *Bot) fan(ctx context.Context) {
	l := b.lang()
	o, err := b.panel.call("GET", "/api/fan/status", nil)
	if err != nil {
		b.fail(ctx, err)
		return
	}
	gear := func(name string, n int) Button {
		return b.button(name, b.do(l.T("Ventoinha em ", "Fan set to ")+strings.ToLower(name)+".", "/api/fan/config", M{"mode": "manual", "manual_gear": n}))
	}
	mode := map[string]string{"factory": l.T("de fábrica", "factory"), "manual": "manual", "curve": l.T("curva automática", "automatic curve")}[str(o["mode"])]
	b.send(ctx, fmt.Sprintf(l.T("Ventoinha: modo %s, %s rpm.\nEm modo manual, o painel usa o máximo se o roteador passar de 92 °C.",
		"Fan: %s mode, %s rpm.\nIn manual mode, the panel goes to maximum if the router passes 92 °C."), or(mode, l.T("desconhecido", "unknown")), str(o["rpm"])),
		[]Button{gear(l.T("Baixa", "Low"), 1), gear(l.T("Média", "Medium"), 2), gear(l.T("Máxima", "Maximum"), 3)},
		[]Button{b.button(l.T("Curva automática", "Automatic curve"), b.do(l.T("Ventoinha na curva automática.", "Fan on the automatic curve."), "/api/fan/config", M{"mode": "curve"})),
			b.button(l.T("De fábrica", "Factory"), b.do(l.T("Ventoinha no controle de fábrica.", "Fan under factory control."), "/api/fan/config", M{"mode": "factory"}))})
}

func (b *Bot) led(ctx context.Context) {
	l := b.lang()
	o, err := b.panel.call("GET", "/api/bootstrap", nil)
	if err != nil {
		b.fail(ctx, err)
		return
	}
	on := str(at(o, "settings", "status_led_phone")) == "1"
	text, label, done := l.T("O LED de telefone está apagado.", "The phone LED is off."), l.T("Acender", "Turn on"), l.T("LED aceso.", "LED on.")
	if on {
		text, label, done = l.T("O LED de telefone está aceso: indica que o painel está no ar.", "The phone LED is on: it shows the panel is running."), l.T("Apagar", "Turn off"), l.T("LED apagado.", "LED off.")
	}
	b.send(ctx, text, []Button{b.button(label, b.do(done, "/api/settings", M{"status_led_phone": !on}))})
}

func (b *Bot) reboot(ctx context.Context) {
	l := b.lang()
	b.send(ctx, l.T("O que reiniciar?", "What should I restart?"),
		[]Button{b.button(l.T("Só a conexão celular", "Only the cellular connection"), func(ctx context.Context) {
			b.confirm(ctx, l.T("Reiniciar a conexão celular? A internet cai por alguns segundos.", "Restart the cellular connection? The internet drops for a few seconds."), func(ctx context.Context) {
				b.send(ctx, l.T("Reiniciando a conexão.", "Restarting the connection."))
				if _, err := b.panel.call("POST", "/api/radio/cycle", nil); err != nil {
					b.tell("O painel relatou um problema ao reiniciar a conexão: "+err.Error()+".", "The panel reported a problem while restarting the connection: "+err.Error()+".")
					return
				}
				go safe("reinicio", func() {
					if !b.online(ctx, b.t.revert) {
						return // o laco de consulta avisa quando ela voltar
					}
					ips := b.ipNote()
					b.tell("A conexão foi reiniciada e a internet voltou."+ips, "The connection was restarted and the internet is back."+ips)
				})
			})
		})},
		[]Button{b.button(l.T("O roteador inteiro", "The whole router"), func(ctx context.Context) {
			b.confirm(ctx, l.T("Reiniciar o roteador inteiro?\n\nATENÇÃO: o painel e este bot só voltam se algo os religar, como o Boot Automático ou um ESP32. Sem isso, você precisa ligá-los pela rede de casa.",
				"Restart the whole router?\n\nWARNING: the panel and this bot only come back if something starts them, such as Automatic Boot or an ESP32. Otherwise you must start them from your home network."), func(ctx context.Context) {
				b.send(ctx, l.T("Reiniciando o roteador. Volto a falar quando for religado.", "Restarting the router. I will be back once I am started again."))
				if _, err := b.panel.call("POST", "/api/suites/power", M{"action": "router_reboot"}); err != nil {
					b.fail(ctx, err)
				}
			})
		})})
}

func (b *Bot) sms(ctx context.Context) {
	l := b.lang()
	set := func(on bool) error {
		return b.st.Update(func(c *Config) { c.SMSText, c.SMSPush = on, on && c.SMSPush }) // parar de mostrar vale para os dois
	}
	if !b.st.Get().SMSText {
		b.confirm(ctx, l.T("Mostrar o texto dos SMS aqui?\n\nEles passam pelos servidores do Telegram e ficam nesta conversa. Isso inclui códigos de banco e de login.",
			"Show the SMS text here?\n\nIt goes through Telegram's servers and stays in this chat. That includes bank and login codes."), func(ctx context.Context) {
			if err := set(true); err != nil {
				b.fail(ctx, err)
				return
			}
			b.sms(ctx)
		})
		return
	}
	in, failed, err := b.panel.Inbox()
	if err != nil {
		b.fail(ctx, err)
		return
	}
	note := ""
	if len(failed) > 0 {
		note = l.T("Não consegui ler os SMS de: ", "I could not read the SMS from: ") + strings.Join(failed, ", ") + ".\n\n"
	}
	if len(in) == 0 {
		b.send(ctx, note+l.T("A caixa de entrada está vazia.", "The inbox is empty."))
		return
	}
	s := note
	for _, m := range in[:min(5, len(in))] {
		s += l.sms(m) + "\n\n"
	}
	b.send(ctx, strings.TrimSpace(s), []Button{b.button(l.T("Parar de mostrar SMS aqui", "Stop showing SMS here"), func(ctx context.Context) {
		if err := set(false); err != nil {
			b.fail(ctx, err)
			return
		}
		b.send(ctx, l.T("Certo. Não mostro mais o texto dos SMS.", "Done. I will not show the SMS text anymore."))
	})})
}

func (b *Bot) alerts(ctx context.Context) {
	c, l := b.st.Get(), b.lang()
	flip := func(on bool, name string, set func(*Config, bool)) Button {
		verb := l.T("Ligar: ", "Turn on: ")
		if on {
			verb = l.T("Desligar: ", "Turn off: ")
		}
		return b.button(verb+name, func(ctx context.Context) {
			if err := b.st.Update(func(c *Config) { set(c, !on) }); err != nil {
				b.fail(ctx, err)
				return
			}
			b.alerts(ctx)
		})
	}
	mode, now := func(name string, alert, push bool) Button {
		run := func(ctx context.Context) {
			if err := b.st.Update(func(c *Config) { c.SMSAlert, c.SMSPush = alert, push }); err != nil {
				b.fail(ctx, err)
				return
			}
			b.alerts(ctx)
		}
		if !push {
			return b.button(name, run)
		}
		return b.button(name, func(ctx context.Context) {
			b.confirm(ctx, l.T("Enviar para cá a mensagem inteira de cada SMS que chegar?\n\nEla passa pelos servidores do Telegram e fica nesta conversa. Isso inclui códigos de banco e de login.",
				"Send the full text of every new SMS here?\n\nIt goes through Telegram's servers and stays in this chat. That includes bank and login codes."), run)
		})
	}, l.T("desligado", "off")
	var modes []Button
	if c.SMSAlert {
		modes = append(modes, mode(l.T("SMS: desligar", "SMS: off"), false, false))
		now = l.T("só o aviso, sem o texto", "notice only, without the text")
	}
	if c.SMSAlert && c.SMSPush {
		now = l.T("mensagem completa", "full message")
	}
	if !c.SMSAlert || c.SMSPush {
		modes = append(modes, mode(l.T("SMS: só aviso", "SMS: notice only"), true, false))
	}
	if !c.SMSAlert || !c.SMSPush {
		modes = append(modes, mode(l.T("SMS: completo", "SMS: full message"), true, true))
	}
	yes := map[bool]string{true: l.T("ligado", "on"), false: l.T("desligado", "off")}
	b.send(ctx, fmt.Sprintf(l.T("Avisos:\n\nInternet, reinício e temperatura acima de %.0f °C: %s\nChegada de SMS: %s",
		"Alerts:\n\nInternet, restart and temperature above %.0f °C: %s\nNew SMS: %s"), c.TempMax, yes[c.Alerts], now),
		[]Button{flip(c.Alerts, l.T("avisos gerais", "general alerts"), func(c *Config, v bool) { c.Alerts = v })},
		modes)
}

func parseSleepDuration(arg string) int {
	s := strings.ToLower(strings.TrimSpace(arg))
	if s == "" {
		return 0
	}
	total, cur := 0, 0
	hasDigit := false
	for i := 0; i < len(s); i++ {
		ch := s[i]
		if ch >= '0' && ch <= '9' {
			cur = cur*10 + int(ch-'0')
			hasDigit = true
			continue
		}
		if !hasDigit {
			continue
		}
		switch ch {
		case 'd':
			total += cur * 86400
		case 'h':
			total += cur * 3600
		case 'm':
			total += cur * 60
		case 's':
			total += cur
		}
		cur, hasDigit = 0, false
	}
	if hasDigit && total == 0 {
		total = cur * 60 // numero puro = minutos
	}
	if total > 90*86400 {
		total = 90 * 86400
	}
	return total
}

func (b *Bot) sleepMenu(ctx context.Context, arg string) {
	l := b.lang()
	st, err := b.panel.call("GET", "/api/power/sleep", nil)
	if err != nil {
		b.fail(ctx, err)
		return
	}
	if sleeping, _ := st["sleeping"].(bool); sleeping {
		b.send(ctx, l.T("O roteador está em Eco Conectado (Wi-Fi e LEDs desligados).", "The router is in Eco Connected mode (Wi-Fi and LEDs off)."),
			[]Button{b.button(l.T("Acordar agora", "Wake up now"), func(ctx context.Context) { b.wakeNow(ctx) })})
		return
	}
	timerSec := parseSleepDuration(arg)
	wpsReady, _ := st["wps_wake_ready"].(bool)
	s3OK, _ := st["s3_supported"].(bool)

	timerTxt := l.T("sem timer (despertar manual)", "no timer (manual wake)")
	if timerSec > 0 {
		timerTxt = l.T("timer de ", "timer: ") + l.human(time.Duration(timerSec)*time.Second)
	}
	wpsTxt := l.T("Indisponível", "Unavailable")
	if wpsReady {
		wpsTxt = l.T("Pronto", "Ready")
	}

	ask := func(level, titlePT, titleEN, warnPT, warnEN string) Button {
		return b.button(l.T(titlePT, titleEN), func(ctx context.Context) {
			q := fmt.Sprintf(l.T("Confirmar %s (%s)?\n\n%s", "Confirm %s (%s)?\n\n%s"),
				l.T(titlePT, titleEN), timerTxt, l.T(warnPT, warnEN))
			b.confirm(ctx, q, func(ctx context.Context) {
				if _, err := b.panel.call("POST", "/api/power/sleep", M{
					"level":     level,
					"timer_sec": timerSec,
					"source":    "telegram",
				}); err != nil {
					b.fail(ctx, err)
					return
				}
				if level == "eco" {
					b.send(ctx, l.T("Entrando em Eco Conectado. Envie /acordar ou pressione WPS quando quiser religar o Wi-Fi.",
						"Entering Eco Connected mode. Send /wake or press WPS whenever you want Wi-Fi back."))
				} else {
					b.send(ctx, l.T("Entrando em suspensão S3. Aviso aqui assim que o roteador acordar e o 4G/5G voltar.",
						"Entering S3 deep sleep. I will message here as soon as the router wakes and cellular returns."))
				}
			})
		})
	}

	rows := [][]Button{
		{ask("eco",
			"1 · Eco Conectado (PDN 0 s)", "1 · Eco Connected (PDN 0 s)",
			"Desliga Wi-Fi, LEDs e reduz CPU. 4G/5G, Telegram (/acordar) e SMS (ACORDAR/WAKE) continuam ativos.",
			"Turns off Wi-Fi, LEDs and lowers CPU. Cellular, Telegram (/wake) and SMS (WAKE) stay active.")},
	}
	if s3OK && (wpsReady || timerSec > 0) {
		rows = append(rows,
			[]Button{ask("s3_fast",
				"2 · S3 Rápido CFUN=4 (PDN ~16 s)", "2 · S3 Fast CFUN=4 (PDN ~16 s)",
				"ATENÇÃO: desliga CPUs, ventoinha, Wi-Fi, Ethernet e rádio 4G/5G (SIM mantido). Este bot perde contato até acordar pelo botão físico WPS ou Timer RTC.",
				"WARNING: turns off CPUs, fan, Wi-Fi, Ethernet and cellular radio (SIM kept). This bot loses contact until woken by the physical WPS button or RTC Timer.")},
			[]Button{ask("s3_max",
				"3 · S3 Máximo CFUN=0 (PDN ~19 s)", "3 · S3 Max CFUN=0 (PDN ~19 s)",
				"ATENÇÃO: desliga CPUs, ventoinha, Wi-Fi, Ethernet, rádio 4G/5G e chip SIM (atenção se usar PIN). Este bot perde contato até acordar via WPS ou Timer RTC.",
				"WARNING: turns off CPUs, fan, Wi-Fi, Ethernet, cellular radio and SIM power (watch out if SIM PIN is set). This bot loses contact until woken via WPS or RTC Timer.")},
		)
	}

	header := fmt.Sprintf(l.T(
		"Suspensão & Economia\nWPS Wake: %s · %s\n\nDica: use /dormir 2h ou /dormir 1d para incluir um timer.",
		"Sleep & Power Saving\nWPS Wake: %s · %s\n\nTip: use /sleep 2h or /sleep 1d to set a timer."),
		wpsTxt, timerTxt)
	b.send(ctx, header, rows...)
}

func (b *Bot) wakeNow(ctx context.Context) {
	l := b.lang()
	res, err := b.panel.call("POST", "/api/power/wake", M{"reason": "telegram"})
	if err != nil {
		b.fail(ctx, err)
		return
	}
	if already, _ := res["already_awake"].(bool); already {
		b.send(ctx, l.T("O roteador já está acordado.", "The router is already awake."))
		return
	}
	b.send(ctx, l.T("Roteador acordado! Wi-Fi e LEDs restaurados.", "Router awake! Wi-Fi and LEDs restored."))
}

func formatQuickDiagMessage(l Lang, res M) string {
	var sb strings.Builder
	sb.WriteString(l.T("Diagnóstico rápido", "Quick diagnostics"))
	if ms, ok := num(res["total_ms"]); ok && ms > 0 {
		sb.WriteString(fmt.Sprintf(" (%.1f s)", ms/1000.0))
	}
	sb.WriteString("\n")
	for _, raw := range list(res["checks"]) {
		c, ok := raw.(M)
		if !ok {
			continue
		}
		st := str(c["status"])
		ico := "❌"
		if st == "ok" {
			ico = "✅"
		} else if st == "warn" {
			ico = "⚠️"
		}
		name := str(c["name"])
		detailPT := str(c["detail"])
		detail := l.T(detailPT, or(str(c["detail_en"]), detailPT))
		msTxt := ""
		if ms, ok := num(c["ms"]); ok {
			msTxt = fmt.Sprintf("%.0f ms", ms)
		}
		sb.WriteString("\n")
		sb.WriteString(ico + " " + name + ": ")
		switch {
		case msTxt != "" && detail != "":
			sb.WriteString(msTxt + " · " + detail)
		case msTxt != "":
			sb.WriteString(msTxt)
		default:
			sb.WriteString(detail)
		}
	}
	verdictPT := str(res["verdict"])
	verdict := l.T(verdictPT, or(str(res["verdict_en"]), verdictPT))
	if verdict != "" {
		sb.WriteString("\n\n")
		sb.WriteString(l.T("Resumo: ", "Summary: "))
		sb.WriteString(verdict)
	}
	return sb.String()
}

func (b *Bot) quickDiag(ctx context.Context) {
	l := b.lang()
	res, err := b.panel.call("GET", "/api/net/quick-check", nil)
	if err != nil {
		b.fail(ctx, err)
		return
	}
	b.send(ctx, formatQuickDiagMessage(l, res),
		[]Button{{l.T("Testar novamente", "Run again"), "v:testar"}})
}
