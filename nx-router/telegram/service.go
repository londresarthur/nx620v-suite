package telegram

import (
	"context"
	"crypto/rand"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"log"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"time"

	_ "golang.org/x/crypto/x509roots/fallback" // o roteador nao tem a lista de autoridades
)

const telegramAPI = "https://api.telegram.org"

const pairTime = 10 * time.Minute

// UserError e um erro que o usuario pode resolver, ja no idioma dele.
type UserError string

func (e UserError) Error() string { return string(e) }

type pairing struct {
	link, code string
	until      time.Time
	cancel     context.CancelFunc
}

// Service liga, desliga e configura o bot. O painel fala so com ele.
type Service struct {
	mu      sync.Mutex
	st      *Store
	h       http.Handler
	api     string
	t       timing
	zone    func() *time.Location
	changed func()
	old     string // pasta do nx-bot separado, das versoes anteriores
	oldRun  func(arg string) error
	ctx     context.Context
	bot     *Bot
	stop    context.CancelFunc
	done    chan struct{}
	pair    *pairing
	err     func(Lang) string // falha do ultimo vinculo
}

// New prepara o bot. h atende as rotas do painel sem pedir PIN: nunca o exponha na rede.
func New(dir string, h http.Handler, changed func()) *Service {
	st, err := openStore(dir)
	if err != nil {
		log.Print("telegram: configuracao ilegivel: ", err)
	}
	old := filepath.Join(filepath.Dir(dir), "nx-bot")
	return &Service{st: st, h: h, api: telegramAPI, t: normal, zone: RouterZone, changed: changed, old: old, oldRun: func(arg string) error {
		ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
		defer cancel()
		return exec.CommandContext(ctx, filepath.Join(old, "nx-bot"), arg).Run()
	}}
}

// Start liga o bot, se houver um vinculado. Ele para quando ctx acabar.
func (s *Service) Start(ctx context.Context) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.ctx = ctx
	s.startLocked()
}

func (s *Service) startLocked() {
	if c := s.st.Get(); s.ctx == nil || s.ctx.Err() != nil || s.bot != nil || !c.Enabled || !c.configured() {
		return
	}
	ctx, cancel := context.WithCancel(s.ctx)
	b, done := newBot(s.st, s.api, s.h), make(chan struct{})
	b.t, b.zone = s.t, s.zone
	s.bot, s.stop, s.done = b, cancel, done
	go func() { defer close(done); b.Run(ctx) }()
}

func (s *Service) stopLocked() {
	if s.bot == nil {
		return
	}
	s.stop()
	select {
	case <-s.done:
	case <-time.After(3 * time.Second): // uma leitura do modem pode demorar; ela termina sozinha
	}
	s.bot = nil
}

func (s *Service) endPairLocked() {
	if s.pair != nil {
		s.pair.cancel()
		s.pair = nil
	}
}

// Busy informa se ha uma mudanca de rede em andamento: atualizar o painel agora adiaria o retorno.
func (s *Service) Busy() bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.bot != nil && s.bot.busy.Load()
}

// Notify envia um aviso assincrono ao dono no Telegram se o bot estiver ativo com avisos ligados.
func (s *Service) Notify(pt, en string) {
	s.mu.Lock()
	b := s.bot
	s.mu.Unlock()
	if b != nil && s.st.Get().Alerts {
		b.tell(pt, en)
	}
}

func (s *Service) idleLocked(l Lang) error {
	if s.bot != nil && s.bot.busy.Load() {
		return UserError(l.T("O bot está no meio de uma mudança de rede. Tente de novo em alguns minutos.", "The bot is in the middle of a network change. Try again in a few minutes."))
	}
	return nil
}

func (s *Service) Status(l Lang) M {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.statusLocked(l)
}

func (s *Service) statusLocked(l Lang) M {
	c := s.st.Get()
	o := M{"configured": c.configured(), "enabled": c.Enabled, "running": s.bot != nil, "online": false, "busy": false, "error": "", "pairing": nil,
		"lang": c.Lang, "bot_username": c.Username, "owner_name": c.OwnerName, "alerts": c.Alerts, "temp_max": c.TempMax,
		"sms_alert": c.SMSAlert, "sms_text": c.SMSText, "sms_push": c.SMSPush, "importable": !c.configured() && s.oldConfig() != nil}
	if s.bot != nil {
		err := s.bot.getFault()
		o["busy"], o["online"], o["error"] = s.bot.busy.Load(), err == nil, explain(l, err)
	}
	if s.pair != nil {
		o["pairing"] = M{"link": s.pair.link, "code": s.pair.code, "expires_at": s.pair.until.Unix()}
	} else if s.err != nil {
		o["error"] = s.err(l)
	}
	return o
}

func explain(l Lang, err error) string {
	var te *tgError
	switch {
	case err == nil:
		return ""
	case !errors.As(err, &te):
		return l.T("Sem conexão com o Telegram. O bot continua tentando.", "No connection to Telegram. The bot keeps trying.")
	case te.Code == 401 || te.Code == 404:
		return l.T("O Telegram recusou o token. Confira se foi copiado inteiro ou gere outro no @BotFather.", "Telegram rejected the token. Check that you copied all of it, or create a new one in @BotFather.")
	case te.Code == 409:
		return l.T("Outro programa está usando este mesmo bot. Desligue-o ou crie outro bot no @BotFather.", "Another program is using this same bot. Turn it off or create another bot in @BotFather.")
	}
	return te.Error()
}

var reToken = regexp.MustCompile(`^\d{5,20}:[A-Za-z0-9_-]{30,64}$`)

// Setup confere o token e espera o dono abrir o link com o codigo. Sem token, usa o que ja esta salvo.
func (s *Service) Setup(l Lang, token string) (M, error) {
	if token = strings.TrimSpace(token); token == "" {
		token = s.st.Get().Token
	}
	if !reToken.MatchString(token) {
		return nil, UserError(l.T("Isso não parece um token do @BotFather. Copie a linha inteira, com os números, os dois-pontos e as letras.", "That does not look like a @BotFather token. Copy the whole line, with the numbers, the colon and the letters."))
	}
	tg := newTelegram(s.api, token)
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	me, err := tg.Me(ctx)
	if err != nil {
		return nil, UserError(explain(l, err))
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.ctx == nil || s.ctx.Err() != nil {
		return nil, errors.New("telegram: parado")
	}
	if err := s.idleLocked(l); err != nil {
		return nil, err
	}
	s.endPairLocked()
	s.stopLocked()
	s.err = nil
	pctx, pcancel := context.WithTimeout(s.ctx, pairTime)
	code := rand.Text()[:12]
	p := &pairing{code: code, link: "https://t.me/" + me.Username + "?start=" + code, until: time.Now().Add(pairTime), cancel: pcancel}
	s.pair = p
	go s.waitOwner(pctx, p, tg, l, token, me.Username)
	return s.statusLocked(l), nil
}

func (s *Service) waitOwner(ctx context.Context, p *pairing, tg *Telegram, l Lang, token, username string) {
	defer p.cancel()
	u, err := pair(ctx, tg, p.code, s.t.probe)
	s.mu.Lock()
	if s.pair != p { // cancelado ou substituido
		s.mu.Unlock()
		return
	}
	s.pair = nil
	if err == nil {
		err = s.st.Update(func(c *Config) {
			c.Token, c.Username, c.Owner, c.OwnerName, c.Lang, c.Enabled = token, username, u.ID, or(u.Name, u.Username), l, true
			c.SMSText, c.SMSPush = false, false // a permissao era do dono anterior
		})
	}
	if err != nil {
		late := errors.Is(err, context.DeadlineExceeded)
		s.err = func(l Lang) string {
			if late {
				return l.T("Ninguém abriu o link a tempo. Comece de novo.", "Nobody opened the link in time. Start again.")
			}
			return explain(l, err)
		}
	}
	s.startLocked()
	if err == nil && s.bot != nil {
		s.bot.tell("Pronto, só você controla este bot. Veja /ajuda.", "Done, only you control this bot. See /help.")
	}
	s.mu.Unlock()
	s.changed()
}

// pair espera o codigo mostrado no painel; o bot e publico, entao so o codigo prova quem e o dono.
func pair(ctx context.Context, tg *Telegram, code string, retry time.Duration) (User, error) {
	var offset int64
	for {
		ups, err := tg.Updates(ctx, offset, 25)
		if ctx.Err() != nil {
			return User{}, ctx.Err()
		}
		if err != nil {
			var te *tgError
			if errors.As(err, &te) && te.Code < 429 && te.Code != 409 { // 409: a consulta anterior ainda esta fechando
				return User{}, err
			}
			pause(ctx, min(retry, 3*time.Second))
			continue
		}
		for _, u := range ups {
			offset = u.ID + 1
			m := u.Message
			if m == nil || m.From == nil || m.Chat.Type != "private" {
				continue
			}
			got := strings.TrimSpace(strings.TrimPrefix(m.Text, "/start"))
			if subtle.ConstantTimeCompare([]byte(got), []byte(code)) == 1 {
				_, _ = tg.Updates(ctx, offset, 0) // confirma, para o bot nao receber de novo
				return *m.From, nil
			}
		}
	}
}

// Cancel desiste do vinculo e volta ao bot de antes, se houver.
func (s *Service) Cancel(l Lang) M {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.endPairLocked()
	s.err = nil
	s.startLocked()
	return s.statusLocked(l)
}

// Options traz so o que muda.
type Options struct {
	Enabled  *bool    `json:"enabled"`
	Lang     *string  `json:"lang"`
	Alerts   *bool    `json:"alerts"`
	TempMax  *float64 `json:"temp_max"`
	SMSAlert *bool    `json:"sms_alert"`
	SMSText  *bool    `json:"sms_text"`
	SMSPush  *bool    `json:"sms_push"`
}

func (s *Service) Configure(l Lang, q Options) (M, error) {
	if q.TempMax != nil && !(*q.TempMax >= 60 && *q.TempMax <= 110) {
		return nil, UserError(l.T("A temperatura do aviso deve ficar entre 60 e 110 °C.", "The alert temperature must be between 60 and 110 °C."))
	}
	if q.Lang != nil && *q.Lang != "pt" && *q.Lang != "en" {
		return nil, UserError(l.T("Idioma inválido: use pt ou en.", "Invalid language: use pt or en."))
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if q.Enabled != nil && !*q.Enabled {
		if err := s.idleLocked(l); err != nil {
			return nil, err
		}
	}
	set := func(to *bool, v *bool) {
		if v != nil {
			*to = *v
		}
	}
	if err := s.st.Update(func(c *Config) {
		set(&c.Enabled, q.Enabled)
		set(&c.Alerts, q.Alerts)
		set(&c.SMSAlert, q.SMSAlert)
		set(&c.SMSText, q.SMSText)
		set(&c.SMSPush, q.SMSPush)
		if q.TempMax != nil {
			c.TempMax = *q.TempMax
		}
		if q.Lang != nil {
			c.Lang = Lang(*q.Lang)
		}
	}); err != nil {
		return nil, err
	}
	if q.Lang != nil && s.bot != nil {
		s.bot.menu.Store(false) // a lista de comandos e reenviada no idioma novo
	}
	if s.st.Get().Enabled {
		if s.pair == nil {
			s.startLocked()
		}
	} else {
		s.stopLocked()
	}
	return s.statusLocked(l), nil
}

// Test envia uma mensagem ao dono e devolve o erro na hora.
func (s *Service) Test(ctx context.Context, l Lang) error {
	c := s.st.Get()
	if !c.configured() {
		return UserError(l.T("Vincule o bot antes.", "Link the bot first."))
	}
	if err := newTelegram(s.api, c.Token).Send(ctx, c.Owner, c.Lang.T("Teste do painel: está tudo certo.", "Panel test: everything is fine."), nil); err != nil {
		return UserError(explain(l, err))
	}
	return nil
}

// Unlink apaga o token e o dono.
func (s *Service) Unlink(l Lang) (M, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := s.idleLocked(l); err != nil {
		return nil, err
	}
	s.endPairLocked()
	s.stopLocked()
	s.err = nil
	if err := s.st.Update(func(c *Config) { lang := c.Lang; *c = defaultConfig(); c.Lang = lang }); err != nil {
		return nil, err
	}
	return s.statusLocked(l), nil
}

// --- nx-bot separado ---

func (s *Service) oldConfig() *Config {
	b, err := os.ReadFile(filepath.Join(s.old, "config.json"))
	if err != nil {
		return nil
	}
	c := defaultConfig()
	if json.Unmarshal(b, &c) != nil || !c.configured() {
		return nil
	}
	return &c
}

// Import traz o vinculo do nx-bot separado e o desliga: dois programas nao podem usar o mesmo bot.
func (s *Service) Import(l Lang) (M, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	c := s.oldConfig()
	if c == nil || s.st.Get().configured() {
		return nil, UserError(l.T("Não há um nx-bot separado para importar.", "There is no separate nx-bot to import."))
	}
	if _, err := os.Stat(filepath.Join(s.old, "pending.json")); err == nil {
		return nil, UserError(l.T("O nx-bot está no meio de uma mudança de rede. Tente de novo em alguns minutos.", "nx-bot is in the middle of a network change. Try again in a few minutes."))
	}
	if s.oldRun("status") == nil {
		if err := s.oldRun("stop"); err != nil {
			return nil, UserError(l.T("Não consegui desligar o nx-bot separado: ", "I could not stop the separate nx-bot: ") + err.Error())
		}
	}
	s.endPairLocked()
	s.err = nil
	// Sem o arquivo no lugar, o programa antigo nao liga mais, mesmo que o ESP32 o chame.
	path := filepath.Join(s.old, "config.json")
	if err := os.Rename(path, path+".imported"); err != nil {
		return nil, err
	}
	if err := s.st.Update(func(n *Config) { *n = *c; n.Enabled, n.Lang = true, l }); err != nil {
		return nil, errors.Join(err, os.Rename(path+".imported", path))
	}
	s.startLocked()
	if s.bot != nil {
		s.bot.tell("Agora eu rodo dentro do painel. Nada muda para você.", "I now run inside the panel. Nothing changes for you.")
	}
	return s.statusLocked(l), nil
}
