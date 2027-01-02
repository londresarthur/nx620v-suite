package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"

	"nx-router/telegram"
	"nx-router/vowifi"
)

type handler func(r *http.Request) (any, error)

type notFound string

func (n notFound) Error() string { return string(n) }

type toggle struct {
	On *bool `json:"enabled"`
}

// decode le o corpo e exige os campos indicados: um campo ausente nunca vira zero em silencio.
func decode(r *http.Request, v any, required ...string) error {
	b, err := io.ReadAll(r.Body)
	if err != nil {
		return badRequest("Pedido inválido.")
	}
	var m map[string]json.RawMessage
	if json.Unmarshal(b, &m) != nil || json.Unmarshal(b, v) != nil {
		return badRequest("Pedido inválido.")
	}
	for _, k := range required {
		if x, ok := m[k]; !ok || string(x) == "null" {
			return bad("Falta o campo '%s'.", k)
		}
	}
	return nil
}

func query(r *http.Request, k, def string) string {
	if q := r.URL.Query(); q.Has(k) {
		return q.Get(k)
	}
	return def
}

func queryInt(r *http.Request, k string, def int) (int, error) {
	v := query(r, k, "")
	if v == "" {
		return def, nil
	}
	n, err := strconv.Atoi(v)
	if err != nil {
		return 0, bad("Valor inválido em '%s'.", k)
	}
	return n, nil
}

func queryBool(r *http.Request, k string, def bool) (bool, error) {
	v := query(r, k, "")
	if v == "" {
		return def, nil
	}
	b, err := strconv.ParseBool(v)
	if err != nil {
		return false, bad("Valor inválido em '%s'.", k)
	}
	return b, nil
}

func raw(s string, err error) (any, error)  { return M{"raw": s}, err }
func resp(s string, err error) (any, error) { return M{"resp": s}, err }

var reNotFile = regexp.MustCompile(`[^A-Za-z0-9_.-]`)

func (s *Server) onUbus(topic, line string) {
	s.broadcast(toJSON(M{"type": "ubus", "event": M{"ts": unixNow(time.Now()), "topic": topic, "raw": line}}), "eng")
	s.sl.OnUbus(topic, line)
}

func (s *Server) routes(mux *http.ServeMux) {
	at := func(p string, h handler) {
		mux.HandleFunc(p, s.guard(func(w http.ResponseWriter, r *http.Request) {
			v, err := h(r)
			if nf, ok := err.(notFound); ok {
				fail(w, http.StatusNotFound, string(nf))
				return
			}
			if err != nil {
				failErr(w, err)
				return
			}
			reply(w, 200, v)
		}))
	}
	// act: depois de uma alteracao, a proxima leitura sai na hora e todos os clientes recebem state_sync.
	act := func(p string, h handler) {
		at(p, func(r *http.Request) (any, error) {
			v, err := h(r)
			s.modem.refresh(false, false, strings.Contains(p, "/wifi/") || strings.Contains(p, "boot-profile"))
			s.poke()
			if err == nil {
				s.broadcastState(p)
			}
			return v, err
		})
	}
	// net: a mudanca derruba a internet. O VoWiFi da baixa antes, enquanto ainda alcanca a operadora.
	net := func(p string, h handler) {
		act(p, func(r *http.Request) (any, error) {
			defer s.vw.HoldNetwork()()
			return h(r)
		})
	}
	m, sys, wifi, esim := s.modem, s.sys, s.wifi, s.esim

	// Reinicio / Persistencia pos-boot
	at("GET /api/boot-profile/status", func(r *http.Request) (any, error) { return s.rebootPrompt(), nil })
	act("POST /api/boot-profile/mode", func(r *http.Request) (any, error) {
		var q struct{ Mode string }
		if err := decode(r, &q, "mode"); err != nil {
			return nil, err
		}
		return s.setBootReapplyMode(q.Mode)
	})
	act("POST /api/boot-profile/remove", func(r *http.Request) (any, error) {
		var q struct{ Key string }
		if err := decode(r, &q, "key"); err != nil {
			return nil, err
		}
		return s.removeSavedItem(q.Key)
	})
	act("POST /api/boot-profile/apply", func(r *http.Request) (any, error) {
		var q struct{ Keys *[]string }
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		return s.applySaved(q.Keys)
	})
	act("POST /api/boot-profile/dismiss", func(r *http.Request) (any, error) {
		err := s.dismissBoot()
		return M{"ok": err == nil, "reboot_prompt": s.rebootPrompt()}, err
	})

	// eSIM
	at("GET /api/esim/info", func(r *http.Request) (any, error) {
		v, err := esim.Info()
		if ps, ok := v["profiles"].([]M); ok {
			names := map[string]string{}
			for _, p := range ps {
				names[str(p["iccid"])] = or(str(p["nickname"]), or(str(p["name"]), str(p["provider"])))
			}
			s.vw.Learn(names)
		}
		return v, err
	})
	act("POST /api/esim/enable", func(r *http.Request) (any, error) {
		q := struct{ Iccid, Reset string }{Reset: "cfun0"}
		if err := decode(r, &q, "iccid"); err != nil {
			return nil, err
		}
		back := s.vw.Hold(q.Iccid) // a linha registrada e a do perfil atual
		v, err := esim.Enable(q.Iccid, q.Reset)
		back()
		m.refresh(true, true, false)
		return v, err
	})
	act("POST /api/esim/delete", func(r *http.Request) (any, error) {
		var q struct{ Iccid, Confirm string }
		if err := decode(r, &q, "iccid", "confirm"); err != nil {
			return nil, err
		}
		return esim.Delete(q.Iccid, q.Confirm)
	})
	at("POST /api/esim/nickname", func(r *http.Request) (any, error) {
		var q struct{ Iccid, Nickname string }
		if err := decode(r, &q, "iccid"); err != nil {
			return nil, err
		}
		return esim.Nickname(q.Iccid, q.Nickname)
	})
	at("GET /api/esim/lpac", func(r *http.Request) (any, error) {
		return M{"version": "", "supported": true, "installed": true}, nil
	})
	at("GET /api/esim/notifications", func(r *http.Request) (any, error) { return esim.Notifications() })
	at("GET /api/esim/job", func(r *http.Request) (any, error) { return M{"job": esim.Job()}, nil })
	at("POST /api/esim/notifications/send", func(r *http.Request) (any, error) {
		var q struct{ Seqs []int }
		if err := decode(r, &q, "seqs"); err != nil {
			return nil, err
		}
		j, err := esim.Send(q.Seqs)
		return M{"job": j}, err
	})
	at("POST /api/esim/download", func(r *http.Request) (any, error) {
		q := struct {
			Code, Confirm string
			SendIMEI      bool `json:"send_imei"`
		}{}
		if err := decode(r, &q, "code"); err != nil {
			return nil, err
		}
		j, err := esim.Download(q.Code, q.Confirm, q.SendIMEI)
		return M{"job": j}, err
	})
	at("POST /api/esim/download/decision", func(r *http.Request) (any, error) {
		var q struct{ Accept bool }
		if err := decode(r, &q, "accept"); err != nil {
			return nil, err
		}
		j, err := esim.Decide(q.Accept)
		return M{"job": j}, err
	})

	// Radio
	net("POST /api/radio/lock-earfcn", func(r *http.Request) (any, error) {
		rat := "4g"
		q := earfcnReq{Rat: 7, Mode: 3, RatMode: &rat, Cycle: true}
		if err := decode(r, &q, "earfcn"); err != nil {
			return nil, err
		}
		return m.lockEarfcn(q)
	})
	net("POST /api/radio/lock-5g", func(r *http.Request) (any, error) {
		q := struct {
			Enable             bool
			Nrarfcn, Pci, Band *int
			Scs                int
		}{Enable: true, Scs: 30}
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		dry := func(oid, op string, f Fields) (M, error) { return nil, nil }
		if _, err := set5gLock(dry, q.Enable, q.Nrarfcn, q.Pci, q.Band, q.Scs); err != nil {
			return nil, err // valida antes de remover a trava 4G
		}
		var clear any
		if q.Enable {
			o, err := m.at("AT+EMMCHLCK=0")
			if err == nil && isErr(o) {
				err = fmt.Errorf("Falha ao limpar lock LTE antes do lock 5G: %s", o)
			}
			if err != nil {
				return nil, err
			}
			clear = o
		}
		v, err := set5gLock(s.api.DM, q.Enable, q.Nrarfcn, q.Pci, q.Band, q.Scs)
		if err == nil && clear != nil {
			v["lte_lock_clear"] = clear
		}
		return v, err
	})
	net("POST /api/radio/lock-bands", func(r *http.Request) (any, error) {
		q := bandsReq{Cycle: true}
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		return m.lockBands(q)
	})
	net("POST /api/radio/unlock", func(r *http.Request) (any, error) {
		q := struct {
			Rat   string `json:"target_rat"`
			Bands bool   `json:"restore_bands"`
		}{Bands: true}
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		return m.unlockAll(s.api, q.Rat, q.Bands, true)
	})
	net("POST /api/radio/rat", func(r *http.Request) (any, error) {
		q := struct {
			Mode    string
			Persist bool `json:"persist_web"`
			Cycle   bool
		}{Cycle: true}
		if err := decode(r, &q, "mode"); err != nil {
			return nil, err
		}
		return m.setRat(s.api, q.Mode, q.Persist, q.Cycle)
	})
	net("POST /api/radio/5g-opt", func(r *http.Request) (any, error) {
		c, err := queryBool(r, "cycle", false)
		if err != nil {
			return nil, err
		}
		return m.set5gOpt(query(r, "opt", ""), c)
	})
	net("POST /api/radio/5g-sa", func(r *http.Request) (any, error) {
		q := struct{ Enabled, Cycle bool }{Cycle: true}
		if err := decode(r, &q, "enabled"); err != nil {
			return nil, err
		}
		return m.set5gSA(q.Enabled, q.Cycle)
	})
	act("POST /api/radio/epratl", func(r *http.Request) (any, error) {
		on, err := queryBool(r, "enable", false)
		if err != nil {
			return nil, err
		}
		var rat *int
		if query(r, "rat", "") != "" {
			n, err := queryInt(r, "rat", 0)
			if err != nil {
				return nil, err
			}
			rat = &n
		}
		return resp(m.setEpratl(on, rat))
	})
	act("POST /api/radio/mimo", func(r *http.Request) (any, error) {
		var q struct{ Tech, Mode string }
		if err := decode(r, &q, "tech", "mode"); err != nil {
			return nil, err
		}
		v, err := m.setMimo(q.Tech, q.Mode)
		if err == nil && strings.EqualFold(strings.TrimSpace(q.Tech), "4g") {
			keep := ""
			if strings.EqualFold(strings.TrimSpace(q.Mode), "2x2") {
				keep = "2x2"
			}
			err = s.store.Set(map[string]string{"boot_mimo_4g": keep})
		}
		return v, err
	})
	at("GET /api/radio/beamforming", func(r *http.Request) (any, error) {
		active, err := queryBool(r, "active", false)
		if err != nil {
			return nil, err
		}
		return s.beam.Snapshot(active, query(r, "panel", "")), nil
	})
	at("POST /api/radio/beamforming/stop", func(r *http.Request) (any, error) {
		s.beam.Stop()
		return s.beam.Snapshot(false, ""), nil
	})
	at("GET /api/radio/rf-perf", func(r *http.Request) (any, error) { return m.rfPerf() })
	act("POST /api/radio/rf-perf", func(r *http.Request) (any, error) {
		q := struct {
			Preset      string
			Blocks      map[string]bool
			Renegotiate bool
		}{Renegotiate: true}
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		if q.Preset == "max" || q.Preset == "default" {
			q.Blocks = map[string]bool{}
			for _, b := range rfBlocks {
				q.Blocks[b.id] = q.Preset == "max"
			}
		} else if q.Blocks == nil {
			return nil, bad("Informe 'preset' ('max' ou 'default') ou 'blocks'.")
		}
		v, err := m.applyRfPerf(q.Blocks, q.Renegotiate)
		if err == nil && boolean(v["ok"]) {
			on := []string{}
			for id, b := range v["blocks"].(M) {
				if boolean(b.(M)["active"]) {
					on = append(on, id)
				}
			}
			slices.Sort(on)
			err = s.store.Set(map[string]string{"boot_rf_perf_blocks": strings.Join(on, ",")})
		}
		return v, err
	})
	act("POST /api/radio/fast-dormancy", func(r *http.Request) (any, error) { return m.setDormancy(query(r, "param", "")) })
	net("POST /api/radio/plmn", func(r *http.Request) (any, error) {
		q := struct {
			Mode, Plmn string
			Rat        int
		}{"auto", "", 7}
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		return resp(m.setPLMN(q.Mode, q.Plmn, q.Rat))
	})
	net("POST /api/radio/cycle", func(r *http.Request) (any, error) {
		o, err := m.atBatch([]string{"AT+CFUN=4", "AT+CFUN=1"}, map[int]float64{0: 1.5}, batchTime)
		return M{"resp": o}, err
	})
	net("POST /api/radio/scan-bands", func(r *http.Request) (any, error) {
		var l []int
		for _, x := range regexp.MustCompile(`\d+`).FindAllString(query(r, "bands", "1,3,7,28"), -1) {
			if !inRange(atoi(x), 1, 64) {
				return nil, bad("Informe ao menos uma banda LTE válida (1-64).")
			}
			l = append(l, atoi(x))
		}
		d, err := strconv.ParseFloat(query(r, "dwell", "4.5"), 64)
		if err != nil || math.IsNaN(d) || math.IsInf(d, 0) {
			return nil, bad("Parâmetro dwell inválido.")
		}
		v, err := m.scanBands(l, max(2, min(12, d)))
		return M{"results": v}, err
	})
	at("GET /api/radio/scan-operators", func(r *http.Request) (any, error) { return raw(m.atWait("AT+COPS=?", time.Minute)) })
	at("GET /api/radio/apn-ia", func(r *http.Request) (any, error) { return raw(m.apnIA()) })
	act("POST /api/radio/apn-ia", func(r *http.Request) (any, error) {
		q := struct {
			Apn  string
			Pdp  int `json:"pdp_type"`
			Roam int `json:"roaming_type"`
		}{"", 1, 1}
		if err := decode(r, &q, "apn"); err != nil {
			return nil, err
		}
		return raw(m.setApnIA(q.Apn, q.Pdp, q.Roam))
	})

	// Predefinicoes
	list := func() M { return M{"presets": s.store.Get().Presets} }
	byID := func(r *http.Request) int { return atoi(r.PathValue("id")) }
	at("GET /api/presets", func(r *http.Request) (any, error) { return list(), nil })
	at("POST /api/presets", func(r *http.Request) (any, error) {
		var q struct {
			Name, Description string
			Config            M
		}
		if err := decode(r, &q, "name", "config"); err != nil {
			return nil, err
		}
		if q.Name = strings.TrimSpace(q.Name); q.Name == "" {
			return nil, bad("Nome do preset não pode ser vazio.")
		}
		p := Preset{1, q.Name, q.Description, q.Config, unixNow(time.Now())}
		full := false
		err := s.store.Update(func(c *Config) {
			for i, x := range c.Presets {
				if strings.EqualFold(x.Name, p.Name) {
					p.ID, c.Presets[i] = x.ID, Preset{x.ID, p.Name, p.Desc, p.Config, p.Created}
					return
				}
				p.ID = max(p.ID, x.ID+1)
			}
			if full = len(c.Presets) >= 100; !full {
				c.Presets = append(c.Presets, p)
			}
		})
		if full {
			err = bad("Limite de 100 predefinições atingido.")
		}
		if err == nil {
			s.broadcastState("presets")
		}
		o := list()
		o["id"] = p.ID
		return o, err
	})
	at("DELETE /api/presets/{id}", func(r *http.Request) (any, error) {
		found := false
		err := s.store.Update(func(c *Config) {
			c.Presets = slices.DeleteFunc(c.Presets, func(p Preset) bool { found = found || p.ID == byID(r); return p.ID == byID(r) })
		})
		if err == nil && !found {
			err = notFound("Preset não encontrado.")
		}
		if err == nil {
			s.broadcastState("presets")
		}
		return list(), err
	})
	act("POST /api/presets/{id}/apply", func(r *http.Request) (any, error) {
		for _, p := range s.store.Get().Presets {
			if p.ID == byID(r) {
				// O perfil com radio e os presets antigos religam o radio: a linha da baixa antes.
				if presetCyclesRadio(p.Config) {
					defer s.vw.HoldNetwork()()
				}
				return s.applyConfigProfile(p.Config)
			}
		}
		return nil, notFound("Preset não encontrado.")
	})
	savePreset := func(p Preset) (M, error) {
		full := false
		err := s.store.Update(func(c *Config) {
			for i, x := range c.Presets {
				if strings.EqualFold(x.Name, p.Name) {
					p.ID, c.Presets[i] = x.ID, Preset{x.ID, p.Name, p.Desc, p.Config, p.Created}
					return
				}
				p.ID = max(p.ID, x.ID+1)
			}
			if full = len(c.Presets) >= 100; !full {
				c.Presets = append(c.Presets, p)
			}
		})
		if full {
			err = bad("Limite de 100 perfis atingido.")
		}
		if err == nil {
			s.broadcastState("presets")
		}
		o := list()
		o["ok"] = err == nil
		o["id"] = p.ID
		o["preset"] = p
		return o, err
	}
	at("POST /api/presets/capture", func(r *http.Request) (any, error) {
		var q captureProfileReq
		if err := decode(r, &q, "name"); err != nil {
			return nil, err
		}
		p, err := s.captureCurrentProfile(q)
		if err != nil {
			return nil, err
		}
		return savePreset(p)
	})
	at("POST /api/presets/import", func(r *http.Request) (any, error) {
		var q importProfileReq
		if err := decode(r, &q, "name", "config"); err != nil {
			return nil, err
		}
		p, err := sanitizeImportedProfile(q)
		if err != nil {
			return nil, err
		}
		return savePreset(p)
	})
	mux.HandleFunc("GET /api/presets/{id}/export", s.guard(func(w http.ResponseWriter, r *http.Request) {
		for _, p := range s.store.Get().Presets {
			if p.ID == byID(r) {
				env := exportProfileEnvelope(p)
				w.Header().Set("Content-Type", "application/json; charset=utf-8")
				w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="%s"`, profileSafeFilename(p.Name, p.ID)))
				w.WriteHeader(http.StatusOK)
				_, _ = w.Write(toJSON(env))
				return
			}
		}
		fail(w, http.StatusNotFound, "Perfil não encontrado.")
	}))

	// SIM, SMS, voz
	at("GET /api/sim/info", func(r *http.Request) (any, error) { return m.simInfo() })
	at("GET /api/sim/ef", func(r *http.Request) (any, error) {
		id := query(r, "file_id", "6F7B")
		o, err := m.simEF(id)
		return M{"file_id": id, "raw": o}, err
	})
	at("GET /api/sms/list", func(r *http.Request) (any, error) {
		box, err := queryInt(r, "box", 0)
		if err != nil {
			return nil, err
		}
		o, err := m.smsList(box)
		return M{"box": box, "raw": o}, err
	})
	at("GET /api/sms/inbox", func(r *http.Request) (any, error) { // modem e VoWiFi em uma lista so
		box, err := queryInt(r, "box", 0)
		if err != nil {
			return nil, err
		}
		if !inRange(box, 0, 1) {
			return nil, badRequest("caixa invalida")
		}
		return s.smsBox(box, s.store.Get().HasPIN())
	})
	at("POST /api/sms/send", func(r *http.Request) (any, error) {
		var q struct{ Number, Text, Via string }
		if err := decode(r, &q, "number", "text"); err != nil {
			return nil, err
		}
		if q.Via != "" { // sem via, continua como sempre foi: so o modem
			if !slices.Contains([]string{"auto", "modem", "vowifi"}, q.Via) {
				return nil, badRequest("via invalida")
			}
			ctx := context.WithoutCancel(r.Context()) // fechar a pagina no meio nao pode deixar o envio em duvida
			return s.sendSMS(ctx, q.Via, q.Number, q.Text, query(r, "lang", "pt"), s.store.Get().HasPIN())
		}
		return raw(m.smsSend(q.Number, q.Text))
	})
	at("POST /api/ussd/send", func(r *http.Request) (any, error) { return raw(m.ussd(query(r, "code", ""))) })
	at("POST /api/voice", func(r *http.Request) (any, error) {
		var q struct{ Action, Param string }
		if err := decode(r, &q, "action"); err != nil {
			return nil, err
		}
		return raw(m.voice(q.Action, q.Param))
	})
	at("GET /api/gnss/test", func(r *http.Request) (any, error) { return raw(m.gnss()) })

	// Engenharia
	at("GET /api/eng/ubus", func(r *http.Request) (any, error) {
		run, ev := s.ubus.State()
		return M{"running": run, "events": ev}, nil
	})
	at("POST /api/eng/tr181", func(r *http.Request) (any, error) {
		q := struct {
			OID, Operation string
			Data           M
		}{Operation: "go"}
		if err := decode(r, &q, "oid"); err != nil {
			return nil, err
		}
		f := Fields{}
		for k, v := range q.Data {
			f = append(f, Field{k, v})
		}
		slices.SortFunc(f, func(a, b Field) int { return strings.Compare(a.K, b.K) })
		return s.api.DM(q.OID, q.Operation, f)
	})

	// Ventoinha
	at("GET /api/fan/status", func(r *http.Request) (any, error) { return s.fan.Status(), nil })
	act("POST /api/fan/config", func(r *http.Request) (any, error) {
		var q fanReq
		if err := decode(r, &q, "mode"); err != nil {
			return nil, err
		}
		return s.fan.setMode(q)
	})
	act("POST /api/fan/boot-reapply", func(r *http.Request) (any, error) {
		var q toggle
		if err := decode(r, &q, "enabled"); err != nil {
			return nil, err
		}
		f, err := s.fan.setBoot(*q.On)
		return M{"fan": f, "boot_all": s.bootAll()}, err
	})

	// Wi-Fi
	at("GET /api/wifi/state", func(r *http.Request) (any, error) { return wifi.State() })
	act("POST /api/wifi/radio", func(r *http.Request) (any, error) {
		var q struct {
			Stack   string
			Updates M
		}
		if err := decode(r, &q, "stack", "updates"); err != nil {
			return nil, err
		}
		return wifi.SetRadio(q.Stack, q.Updates)
	})
	act("POST /api/wifi/ssid", func(r *http.Request) (any, error) {
		var q ssidReq
		if err := decode(r, &q, "iface"); err != nil {
			return nil, err
		}
		return wifi.SetSSID(q)
	})
	at("POST /api/wifi/iwpriv", func(r *http.Request) (any, error) {
		var q struct{ Iface, Param, Value string }
		if err := decode(r, &q, "iface", "param", "value"); err != nil {
			return nil, err
		}
		return wifi.Iwpriv(q.Iface, q.Param, q.Value)
	})
	act("POST /api/wifi/txpower-live", func(r *http.Request) (any, error) {
		var q struct {
			Iface   string
			Percent int
		}
		if err := decode(r, &q, "iface", "percent"); err != nil {
			return nil, err
		}
		return wifi.TxPower(q.Iface, q.Percent)
	})
	at("POST /api/wifi/survey", func(r *http.Request) (any, error) { return wifi.Survey(query(r, "iface", "ra0")) })
	act("POST /api/wifi/force-160", func(r *http.Request) (any, error) {
		q := struct {
			Channel   int
			Guard     bool `json:"enable_guard"`
			Calibrate bool `json:"calibrate_base2"`
			Force     bool `json:"force_reprime"`
		}{36, true, true, false}
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		return wifi.Apply160(q.Channel, q.Guard, "manual", q.Calibrate, q.Force)
	})
	act("POST /api/wifi/revert-160-ram", func(r *http.Request) (any, error) {
		if _, err := wifi.SetGuard(false, nil); err != nil {
			return nil, err
		}
		v, err := wifi.Restore()
		if err == nil {
			v["guard"] = wifi.Guard()
		}
		return v, err
	})
	act("POST /api/wifi/guard-160", func(r *http.Request) (any, error) {
		var q struct {
			toggle
			Channel *int
		}
		if err := decode(r, &q, "enabled"); err != nil {
			return nil, err
		}
		return wifi.SetGuard(*q.On, q.Channel)
	})
	at("POST /api/wifi/diagnostic", func(r *http.Request) (any, error) {
		var q diagReq
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		return wifi.Diagnostic(q)
	})
	mux.HandleFunc("GET /api/wifi/debug-report.md", s.guard(func(w http.ResponseWriter, r *http.Request) {
		fname, md, err := wifi.BuildDebugMarkdown()
		if err != nil {
			failErr(w, err)
			return
		}
		w.Header().Set("Content-Type", "text/markdown; charset=utf-8")
		w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="%s"`, fname))
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(200)
		_, _ = io.WriteString(w, md)
	}))

	// Hardware
	at("GET /api/hw/leds", func(r *http.Request) (any, error) { l, err := m.leds(); return M{"leds": l}, err })
	at("GET /api/power/sleep", func(r *http.Request) (any, error) {
		if s.sleep == nil {
			return M{"s3_supported": false, "wps_wake_ready": false, "sleeping": false}, nil
		}
		return s.sleep.Status(), nil
	})
	at("POST /api/power/sleep", func(r *http.Request) (any, error) {
		if s.sleep == nil {
			return nil, badRequest("Serviço de suspensão indisponível.")
		}
		var q struct {
			Level    string `json:"level"`
			TimerSec int    `json:"timer_sec"`
			Source   string `json:"source"`
		}
		if err := decode(r, &q, "level"); err != nil {
			return nil, err
		}
		return s.sleep.StartSleep(q.Level, q.TimerSec, or(q.Source, "ui"))
	})
	at("POST /api/power/wake", func(r *http.Request) (any, error) {
		if s.sleep == nil {
			return M{"ok": true, "already_awake": true}, nil
		}
		var q struct {
			Reason string `json:"reason"`
		}
		_ = decode(r, &q)
		return s.sleep.Wake(or(q.Reason, "manual"))
	})
	at("GET /api/power/sleep/diag", func(r *http.Request) (any, error) {
		if s.sleepDiag == nil {
			return M{"running": false, "phase": "idle", "has_report": false, "rtc_supported": false, "s3_supported": false}, nil
		}
		return s.sleepDiag.Status(), nil
	})
	at("POST /api/power/sleep/diag/start", func(r *http.Request) (any, error) {
		if s.sleepDiag == nil {
			return nil, badRequest("Diagnóstico de suspensão indisponível.")
		}
		q := struct {
			IncludeS3Max *bool `json:"include_s3_max"`
		}{}
		_ = decode(r, &q)
		inc := true
		if q.IncludeS3Max != nil {
			inc = *q.IncludeS3Max
		}
		return s.sleepDiag.Start(inc)
	})
	mux.HandleFunc("GET /api/power/sleep/diag/report.md", s.guard(func(w http.ResponseWriter, r *http.Request) {
		if s.sleepDiag == nil {
			fail(w, http.StatusNotFound, "Diagnóstico de suspensão indisponível.")
			return
		}
		fname, md, err := s.sleepDiag.Report()
		if err != nil {
			failErr(w, err)
			return
		}
		w.Header().Set("Content-Type", "text/markdown; charset=utf-8")
		if r.URL.Query().Get("inline") != "1" {
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="%s"`, fname))
		}
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(200)
		_, _ = io.WriteString(w, md)
	}))
	at("GET /api/hw/history", func(r *http.Request) (any, error) {
		if s.hwHist == nil {
			return M{"interval_s": 5, "capacity": 0, "count": 0, "vsys_stats": M{}, "samples": []hwSample{}}, nil
		}
		return s.hwHist.Snapshot(), nil
	})
	at("POST /api/hw/history/reset", func(r *http.Request) (any, error) {
		if s.hwHist == nil {
			return M{"count": 0, "samples": []hwSample{}}, nil
		}
		return s.hwHist.Reset(), nil
	})
	at("POST /api/hw/leds", func(r *http.Request) (any, error) {
		var q struct {
			Name       string
			Brightness *int
			Trigger    *string
		}
		if err := decode(r, &q, "name"); err != nil {
			return nil, err
		}
		return m.setLED(q.Name, q.Brightness, q.Trigger)
	})
	act("POST /api/hw/mobiledog", func(r *http.Request) (any, error) { return m.mobiledog(query(r, "action", "")) })
	at("GET /api/hw/hwnat", func(r *http.Request) (any, error) { return raw(m.hwnat(query(r, "view", "binded"))) })
	at("GET /api/hw/interfaces", func(r *http.Request) (any, error) { return raw(m.run("/sbin/ifconfig -a 2>&1", 20)) })
	at("GET /api/net/quick-check", func(r *http.Request) (any, error) { return s.runQuickDiag(r.Context()), nil })
	at("POST /api/net/quick-check", func(r *http.Request) (any, error) { return s.runQuickDiag(r.Context()), nil })
	at("GET /api/hw/wifi", func(r *http.Request) (any, error) {
		o, err := M{}, error(nil)
		s.api.Session(func(dm dmFunc) {
			get := func(oid string) []M {
				var v M
				if err == nil {
					v, err = dm(oid, "gl", Fields{{"stack", stack0}})
				}
				return dataList(v)
			}
			rad, adt := get("DEV2_WIFI_RADIO"), get(oid5Adt)
			syncRadios(rad, adt)
			o["radios"], o["ssids"], o["clients"] = rad, get("DEV2_WIFI_SSID"), get("DEV2_WIFI_ASSOC_DEV")
		})
		return o, err
	})
	at("POST /api/hw/ssh-renew", func(r *http.Request) (any, error) {
		b, err := queryBool(r, "restart", false)
		if err != nil {
			return nil, err
		}
		return ensureSSH(s.api, b, m.sleep)
	})
	mux.HandleFunc("GET /api/hw/pcap", s.guard(s.capture))

	// Sistema
	at("GET /api/suites/overview", func(r *http.Request) (any, error) {
		ov, err := sys.overview()
		if err == nil && s.hwHist != nil {
			if pwr, ok := ov["power"].(M); ok {
				ov["power"] = s.hwHist.EnrichPower(pwr)
			}
		}
		return ov, err
	})
	act("POST /api/suites/cpu-governor", func(r *http.Request) (any, error) {
		var q struct{ Governor string }
		if err := decode(r, &q, "governor"); err != nil {
			return nil, err
		}
		return sys.setGovernor(q.Governor)
	})
	act("POST /api/suites/hwnat", func(r *http.Request) (any, error) {
		var q toggle
		if err := decode(r, &q, "enabled"); err != nil {
			return nil, err
		}
		return sys.setHwnat(*q.On)
	})
	act("POST /api/suites/switch", func(r *http.Request) (any, error) {
		var q switchReq
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		return sys.setSwitch(q)
	})
	at("POST /api/suites/wan-cfg", func(r *http.Request) (any, error) {
		var q struct{ Updates M }
		if err := decode(r, &q, "updates"); err != nil {
			return nil, err
		}
		return sys.updateWan(q.Updates)
	})
	at("GET /api/suites/pdn", func(r *http.Request) (any, error) { return sys.pdnStatus() })
	at("POST /api/suites/pdn", func(r *http.Request) (any, error) {
		q := struct {
			Action, Apn string
			Type        int `json:"ip_type"`
		}{"", "zap.vivo.com.br", 1}
		if err := decode(r, &q, "action"); err != nil {
			return nil, err
		}
		return sys.pdnAction(q.Action, q.Apn, q.Type)
	})
	at("POST /api/suites/cemode", func(r *http.Request) (any, error) {
		n, err := queryInt(r, "mode", -1)
		if err != nil {
			return nil, err
		}
		return sys.setCemode(n)
	})
	at("POST /api/suites/cli", func(r *http.Request) (any, error) {
		var q struct{ Suite, Args string }
		if err := decode(r, &q, "suite"); err != nil {
			return nil, err
		}
		return sys.cli(q.Suite, q.Args)
	})
	at("POST /api/suites/diag", func(r *http.Request) (any, error) {
		q := struct {
			Tool, Target, Iface string
			Count               int
		}{Count: 4}
		if err := decode(r, &q, "tool", "target"); err != nil {
			return nil, err
		}
		return sys.diag(q.Tool, q.Target, q.Iface, q.Count)
	})
	at("GET /api/suites/logs", func(r *http.Request) (any, error) {
		n, err := queryInt(r, "lines", 80)
		if err != nil {
			return nil, err
		}
		return sys.logs(query(r, "source", "dmesg"), n, query(r, "filt", ""))
	})
	act("POST /api/suites/power", func(r *http.Request) (any, error) {
		var q struct{ Action string }
		if err := decode(r, &q, "action"); err != nil {
			return nil, err
		}
		return sys.power(q.Action)
	})
	at("GET /api/suites/diag-stream", func(r *http.Request) (any, error) { return sys.diagStatus() })
	at("POST /api/suites/diag-stream", func(r *http.Request) (any, error) {
		q := struct {
			Enabled     bool `json:"enabled"`
			Port        int  `json:"port"`
			IfNoClients bool `json:"if_no_clients"`
		}{Port: 10001}
		if err := decode(r, &q, "enabled"); err != nil {
			return nil, err
		}
		if !q.Enabled && q.IfNoClients && sys.diagHub != nil && sys.diagHub.HasExternalClients() {
			return sys.diagStatus()
		}
		return sys.setDiag(q.Enabled, q.Port)
	})
	at("GET /api/suites/privacy", func(r *http.Request) (any, error) { return sys.privacy() })
	act("POST /api/suites/privacy/disable", func(r *http.Request) (any, error) { return sys.privacyOff() })
	act("POST /api/suites/privacy/revert", func(r *http.Request) (any, error) { return sys.privacyRevert() })
	at("GET /api/suites/boot-reapply", func(r *http.Request) (any, error) { return sys.bootStatus(), nil })
	act("POST /api/suites/boot-reapply", func(r *http.Request) (any, error) {
		var q toggle
		if err := decode(r, &q, "enabled"); err != nil {
			return nil, err
		}
		o, err := sys.setBoot(*q.On)
		o["boot_all"] = s.bootAll()
		return o, err
	})
	act("POST /api/suites/boot-reapply/run", func(r *http.Request) (any, error) { return sys.applyBoot() })
	at("GET /api/suites/boot-all", func(r *http.Request) (any, error) { return s.guards(nil), nil })
	act("POST /api/suites/boot-all", func(r *http.Request) (any, error) {
		var q toggle
		err := decode(r, &q, "enabled")
		if err == nil {
			_, err = sys.setBoot(*q.On)
		}
		if err == nil {
			_, err = wifi.SetGuard(*q.On, nil)
		}
		if err == nil {
			_, err = s.fan.setBoot(*q.On)
		}
		if err != nil {
			return nil, err
		}
		return s.guards(M{"enabled": *q.On}), nil
	})
	act("POST /api/suites/revert-all", func(r *http.Request) (any, error) { return s.revertAll(), nil })

	// Speedtest Unificado (WAN Ookla CLI + LAN HTTP/nx_speedd + SSE + Historico SQLite)
	at("GET /api/speedtest/status", func(r *http.Request) (any, error) {
		return s.sp.Status(r.RemoteAddr), nil
	})
	at("POST /api/speedtest/server-pref", func(r *http.Request) (any, error) {
		var q struct {
			Server M `json:"server"`
		}
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		if q.Server != nil && integer(q.Server["id"]) > 0 {
			clean := M{
				"id": integer(q.Server["id"]), "name": str(q.Server["name"]),
				"location": str(q.Server["location"]), "country": str(q.Server["country"]), "host": str(q.Server["host"]),
			}
			if err := s.store.Set(map[string]string{"speedtest_last_server_json": string(toJSON(clean))}); err != nil {
				return nil, err
			}
			return M{"ok": true, "last_server": clean}, nil
		}
		if err := s.store.Set(map[string]string{"speedtest_last_server_json": ""}); err != nil {
			return nil, err
		}
		return M{"ok": true, "last_server": nil}, nil
	})
	at("POST /api/speedtest/eula", func(r *http.Request) (any, error) {
		var q struct {
			Accepted bool `json:"accepted"`
		}
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		if err := s.store.Set(map[string]string{"ookla_eula_accepted": bit(q.Accepted)}); err != nil {
			return nil, err
		}
		return M{"ok": true, "eula_accepted": q.Accepted}, nil
	})
	at("POST /api/speedtest/install", func(r *http.Request) (any, error) {
		var q struct {
			Force bool `json:"force"`
		}
		_ = decode(r, &q)
		return s.sp.InstallOokla(q.Force)
	})
	at("DELETE /api/speedtest/install", func(r *http.Request) (any, error) {
		if s.sp.IsRunning() {
			return nil, bad("Cancele o teste em andamento antes de remover o binário.")
		}
		return s.sp.RemoveOokla(), nil
	})
	at("GET /api/speedtest/servers", func(r *http.Request) (any, error) {
		refresh, _ := queryBool(r, "refresh", false)
		limit, _ := queryInt(r, "limit", 40)
		return s.sp.SearchServers(query(r, "q", ""), refresh, limit), nil
	})
	at("POST /api/speedtest/servers/sync", func(r *http.Request) (any, error) {
		var q struct {
			Force bool `json:"force"`
		}
		_ = decode(r, &q)
		return s.sp.SyncServersCSV(q.Force)
	})
	at("POST /api/speedtest/wan/start", func(r *http.Request) (any, error) {
		var q struct {
			ServerID *int   `json:"server_id"`
			Iface    string `json:"iface"`
			Note     string `json:"note"`
			Server   M      `json:"server"`
		}
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		res, err := s.sp.StartWAN(q.ServerID, q.Iface, q.Note)
		if err != nil {
			return nil, err
		}
		if q.ServerID == nil || *q.ServerID <= 0 {
			_ = s.store.Set(map[string]string{"speedtest_last_server_json": ""})
		} else if q.Server != nil && integer(q.Server["id"]) > 0 {
			clean := M{
				"id": *q.ServerID, "name": str(q.Server["name"]),
				"location": str(q.Server["location"]), "country": str(q.Server["country"]), "host": str(q.Server["host"]),
			}
			_ = s.store.Set(map[string]string{"speedtest_last_server_json": string(toJSON(clean))})
		}
		return res, nil
	})
	at("POST /api/speedtest/lan/daemon", func(r *http.Request) (any, error) {
		port, _ := queryInt(r, "port", remoteSpeeddPort)
		return s.sp.EnsureSpeeddDaemon(port)
	})
	at("GET /api/speedtest/lan/ping", func(r *http.Request) (any, error) {
		return M{"ok": true, "ts": unixNow(time.Now())}, nil
	})
	mux.HandleFunc("GET /api/speedtest/lan/dl", s.guard(func(w http.ResponseWriter, r *http.Request) {
		mb, _ := queryInt(r, "mb", 8)
		mb = max(1, min(64, mb))
		_ = http.NewResponseController(w).SetWriteDeadline(time.Time{})
		w.Header().Set("Content-Type", "application/octet-stream")
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(200)
		rem := mb * 1024 * 1024
		for rem > 0 {
			n := min(len(lanDLChunk), rem)
			if _, err := w.Write(lanDLChunk[:n]); err != nil {
				return
			}
			rem -= n
		}
	}))
	at("POST /api/speedtest/lan/ul", func(r *http.Request) (any, error) {
		t0 := time.Now()
		n, err := io.Copy(io.Discard, r.Body)
		if err != nil {
			return nil, err
		}
		return M{"ok": true, "bytes": n, "elapsed_ms": time.Since(t0).Milliseconds()}, nil
	})
	at("POST /api/speedtest/lan/record", func(r *http.Request) (any, error) {
		var rec M
		if err := decode(r, &rec); err != nil {
			return nil, err
		}
		saved, err := s.sp.RecordLANRun(rec, r.RemoteAddr)
		if err != nil {
			return nil, err
		}
		return M{"ok": true, "saved_run": saved}, nil
	})
	at("POST /api/speedtest/lan/start", func(r *http.Request) (any, error) {
		port, _ := queryInt(r, "port", remoteSpeeddPort)
		res, err := s.sp.EnsureSpeeddDaemon(port)
		if err != nil {
			return nil, err
		}
		res["lan_mode"] = "browser"
		res["detected_lan"] = s.sp.DetectLANClient(r.RemoteAddr)
		return res, nil
	})
	at("POST /api/speedtest/cancel", func(r *http.Request) (any, error) {
		return s.sp.Cancel(), nil
	})
	mux.HandleFunc("GET /api/speedtest/stream", s.guard(func(w http.ResponseWriter, r *http.Request) {
		fl, ok := w.(http.Flusher)
		if !ok {
			fail(w, http.StatusInternalServerError, "Streaming SSE não suportado.")
			return
		}
		_ = http.NewResponseController(w).SetWriteDeadline(time.Time{})
		w.Header().Set("Content-Type", "text/event-stream; charset=utf-8")
		w.Header().Set("Cache-Control", "no-cache")
		w.Header().Set("X-Accel-Buffering", "no")
		w.WriteHeader(200)
		_, _ = io.WriteString(w, ": connected\n\n")
		fl.Flush()

		sub := s.sp.Subscribe()
		defer s.sp.Unsubscribe(sub)
		ka := time.NewTicker(10 * time.Second)
		defer ka.Stop()
		for {
			select {
			case <-r.Context().Done():
				return
			case ev := <-sub:
				_, _ = io.WriteString(w, "data: "+string(toJSON(ev))+"\n\n")
				fl.Flush()
			case <-ka.C:
				_, _ = io.WriteString(w, ": keepalive\n\n")
				fl.Flush()
			}
		}
	}))
	at("GET /api/speedtest/history", func(r *http.Request) (any, error) {
		lim, _ := queryInt(r, "limit", 100)
		runs, err := s.data.ListSpeedtestRuns(query(r, "kind", ""), lim)
		return M{"runs": runs}, err
	})
	at("PATCH /api/speedtest/history/{id}", func(r *http.Request) (any, error) {
		var q struct {
			Note string `json:"note"`
		}
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		ok, err := s.data.UpdateSpeedtestNote(int64(byID(r)), q.Note)
		if err == nil && !ok {
			return nil, notFound("Registro não encontrado.")
		}
		return M{"ok": true}, err
	})
	at("DELETE /api/speedtest/history/{id}", func(r *http.Request) (any, error) {
		ok, err := s.data.DeleteSpeedtestRun(int64(byID(r)))
		if err == nil && !ok {
			return nil, notFound("Registro não encontrado.")
		}
		return M{"ok": true}, err
	})
	at("DELETE /api/speedtest/history", func(r *http.Request) (any, error) {
		n, err := s.data.ClearSpeedtestRuns(query(r, "kind", ""))
		return M{"ok": true, "deleted": n}, err
	})
	mux.HandleFunc("GET /api/speedtest/history/export", s.guard(func(w http.ResponseWriter, r *http.Request) {
		runs, err := s.data.ListSpeedtestRuns(query(r, "kind", ""), 500)
		if err != nil {
			failErr(w, err)
			return
		}
		if strings.EqualFold(query(r, "format", "csv"), "json") {
			attach(w, "application/json; charset=utf-8", "nx620v_speedtest_history.json")
			_, _ = w.Write(toJSON(M{"exported_at": unixNow(time.Now()), "runs": runs}))
			return
		}
		attach(w, "text/csv; charset=utf-8", "nx620v_speedtest_history.csv")
		_ = writeSpeedtestHistoryCSV(w, runs)
	}))

	// Anatel Licenciamento & Mapa: apenas proxy streaming sem CPU/flash; sync, decode e armazenamento são 100% no cliente.
	mux.HandleFunc("GET /api/anatel/cache/manifest", s.guard(func(w http.ResponseWriter, r *http.Request) {
		if err := s.anatel.ProxyManifest(w); err != nil {
			fail(w, http.StatusBadGateway, err.Error())
		}
	}))
	mux.HandleFunc("GET /api/anatel/cache/archive", s.guard(func(w http.ResponseWriter, r *http.Request) {
		if err := s.anatel.ProxyArchive(w, query(r, "file", "anatel-sites.bin.xz")); err != nil {
			fail(w, http.StatusBadGateway, err.Error())
		}
	}))

	// NetLoad (carga sintetica em RAM no NX620v)
	at("GET /api/speedtest/netload/servers", func(r *http.Request) (any, error) {
		return M{"default_code": "sao", "regions": netloadRegions}, nil
	})
	at("GET /api/speedtest/netload/status", func(r *http.Request) (any, error) {
		st, err := s.nl.Status()
		if err != nil {
			return M{"ok": false, "error": err.Error(), "state": emptyNetloadState()}, nil
		}
		return M{"ok": true, "state": st}, nil
	})
	at("POST /api/speedtest/netload/start", func(r *http.Request) (any, error) {
		q := netloadStartReq{ServerCode: "sao", Threads: 8, DurationSec: 300}
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		st, err := s.nl.Start(q)
		if err != nil {
			return nil, err
		}
		return M{"ok": true, "state": st, "already_running": boolean(st["already_running"])}, nil
	})
	at("POST /api/speedtest/netload/control", func(r *http.Request) (any, error) {
		var q netloadControlReq
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		st, err := s.nl.Control(q)
		if err != nil {
			return nil, err
		}
		return M{"ok": true, "state": st}, nil
	})
	at("POST /api/speedtest/netload/stop", func(r *http.Request) (any, error) {
		st, err := s.nl.Control(netloadControlReq{Stop: true})
		if err != nil {
			return nil, err
		}
		return M{"ok": true, "state": st}, nil
	})
	at("POST /api/speedtest/netload/reset", func(r *http.Request) (any, error) {
		st, err := s.nl.ResetIdle()
		if err != nil {
			return nil, err
		}
		return M{"ok": true, "state": st}, nil
	})

	// Starlink
	act("POST /api/starlink/activate", func(r *http.Request) (any, error) {
		q := slCfg{3425, "72435", "zap.vivo.com.br", true, false, true, true, true}
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		return s.sl.Activate(q)
	})
	act("POST /api/starlink/restore", func(r *http.Request) (any, error) { return s.sl.Restore(query(r, "target_rat", "")) })
	at("GET /api/starlink/status", func(r *http.Request) (any, error) {
		return M{"status": s.sl.Status(), "passes": s.sl.Passes()}, nil
	})
	at("POST /api/starlink/trigger-pdn", func(r *http.Request) (any, error) {
		o, err := s.sl.TriggerPDN(query(r, "apn", ""))
		return M{"output": o}, err
	})

	// WireGuard (Servidor & Cliente nativo via wireguard-go)
	at("GET /api/wireguard/status", func(r *http.Request) (any, error) { return s.wg.Status(), nil })
	act("POST /api/wireguard/server/config", func(r *http.Request) (any, error) {
		var q wgServerConfigReq
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		return s.wg.UpdateServerConfig(q)
	})
	act("POST /api/wireguard/server/peers", func(r *http.Request) (any, error) {
		var q wgAddPeerReq
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		return s.wg.AddPeer(q)
	})
	act("PUT /api/wireguard/server/peers/{id}", func(r *http.Request) (any, error) {
		var q wgUpdatePeerReq
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		return s.wg.UpdatePeer(r.PathValue("id"), q)
	})
	act("DELETE /api/wireguard/server/peers/{id}", func(r *http.Request) (any, error) {
		return s.wg.DeletePeer(r.PathValue("id"))
	})
	at("GET /api/wireguard/server/peers/{id}/export", func(r *http.Request) (any, error) {
		return s.wg.ExportPeer(r.PathValue("id"))
	})
	act("POST /api/wireguard/server/peers/{id}/wipe-key", func(r *http.Request) (any, error) {
		return s.wg.WipePeerPrivateKey(r.PathValue("id"))
	})
	act("POST /api/wireguard/client/config", func(r *http.Request) (any, error) {
		var q wgClientConfigReq
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		return s.wg.UpdateClientConfig(q)
	})
	act("DELETE /api/wireguard/client/config", func(r *http.Request) (any, error) {
		return s.wg.DeleteClientConfig()
	})
	act("POST /api/wireguard/client/profiles", func(r *http.Request) (any, error) {
		var q wgClientConfigReq
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		return s.wg.AddClientProfile(q)
	})
	act("POST /api/wireguard/client/warp", func(r *http.Request) (any, error) {
		var q wgWarpEnrollReq
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		return s.wg.EnrollWarp(r.Context(), q)
	})
	act("PUT /api/wireguard/client/profiles/{id}", func(r *http.Request) (any, error) {
		var q wgClientConfigReq
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		return s.wg.UpdateClientProfile(r.PathValue("id"), q)
	})
	act("POST /api/wireguard/client/profiles/{id}/connect", func(r *http.Request) (any, error) {
		return s.wg.ConnectClientProfile(r.PathValue("id"))
	})
	act("POST /api/wireguard/client/disconnect", func(r *http.Request) (any, error) {
		return s.wg.DisconnectClient()
	})
	act("DELETE /api/wireguard/client/profiles/{id}", func(r *http.Request) (any, error) {
		return s.wg.DeleteClientProfile(r.PathValue("id"))
	})
	act("POST /api/wireguard/boot-reapply", func(r *http.Request) (any, error) {
		var q toggle
		if err := decode(r, &q, "enabled"); err != nil {
			return nil, err
		}
		return s.wg.SetBootReapply(*q.On)
	})

	// 464XLAT / CLAT (RFC 7915 + RFC 7050 para WAN IPv6-only)
	at("GET /api/clat/status", func(r *http.Request) (any, error) {
		return s.clat.Status(), nil
	})
	act("POST /api/clat/config", func(r *http.Request) (any, error) {
		var q struct {
			Mode string `json:"mode"`
		}
		if err := decode(r, &q, "mode"); err != nil {
			return nil, err
		}
		return s.clat.SetMode(r.Context(), q.Mode)
	})

	// DDNS (nativo, dual-stack IPv4/IPv6 ciente de CGNAT)
	at("GET /api/ddns/status", func(r *http.Request) (any, error) {
		return s.ddns.Status(), nil
	})
	act("POST /api/ddns/profiles", func(r *http.Request) (any, error) {
		var q ddnsProfileReq
		if err := decode(r, &q, "provider"); err != nil {
			return nil, err
		}
		return s.ddns.CreateProfile(r.Context(), q)
	})
	act("PUT /api/ddns/profiles/{id}", func(r *http.Request) (any, error) {
		var q ddnsProfileReq
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		return s.ddns.UpdateProfile(r.Context(), r.PathValue("id"), q)
	})
	act("DELETE /api/ddns/profiles/{id}", func(r *http.Request) (any, error) {
		return s.ddns.DeleteProfile(r.PathValue("id"))
	})
	act("POST /api/ddns/profiles/{id}/update", func(r *http.Request) (any, error) {
		return s.ddns.ForceUpdate(r.Context(), r.PathValue("id"))
	})
	at("POST /api/ddns/profiles/{id}/test", func(r *http.Request) (any, error) {
		return s.ddns.TestDNS(r.Context(), r.PathValue("id"))
	})
	act("POST /api/ddns/profiles/{id}/default", func(r *http.Request) (any, error) {
		return s.ddns.SetDefaultWireGuard(r.PathValue("id"))
	})

	// Telegram
	tgErr := func(v any, err error) (any, error) {
		var u telegram.UserError
		if errors.As(err, &u) {
			return nil, badRequest(u)
		}
		return v, err
	}
	tgLang := func(r *http.Request) telegram.Lang { return telegram.ParseLang(query(r, "lang", "pt")) }
	at("GET /api/telegram/status", func(r *http.Request) (any, error) { return s.tg.Status(tgLang(r)), nil })
	at("POST /api/telegram/setup", func(r *http.Request) (any, error) {
		var q struct{ Token string }
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		l := tgLang(r)
		if !s.store.Get().HasPIN() { // sem PIN, qualquer aparelho da rede vincularia o proprio Telegram
			return nil, badRequest(l.T("Defina um PIN em Config. antes de vincular o Telegram.", "Set a PIN in Settings before linking Telegram."))
		}
		return tgErr(s.tg.Setup(l, q.Token))
	})
	at("POST /api/telegram/cancel", func(r *http.Request) (any, error) { return s.tg.Cancel(tgLang(r)), nil })
	at("POST /api/telegram/config", func(r *http.Request) (any, error) {
		var q telegram.Options
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		return tgErr(s.tg.Configure(tgLang(r), q))
	})
	at("POST /api/telegram/test", func(r *http.Request) (any, error) {
		return tgErr(M{"ok": true}, s.tg.Test(r.Context(), tgLang(r)))
	})
	at("POST /api/telegram/import", func(r *http.Request) (any, error) { return tgErr(s.tg.Import(tgLang(r))) })
	at("DELETE /api/telegram", func(r *http.Request) (any, error) { return tgErr(s.tg.Unlink(tgLang(r))) })

	// VoWiFi: componente opcional, instalado a parte
	vwErr := func(v M, err error) (any, error) {
		var u vowifi.UserError
		if errors.As(err, &u) {
			return nil, badRequest(u)
		}
		return v, err
	}
	vwLang := func(r *http.Request) string { return query(r, "lang", "pt") }
	vwPIN := func(r *http.Request) error { // sem PIN, qualquer aparelho da rede faria ligacoes pagas
		if s.store.Get().HasPIN() {
			return nil
		}
		return badRequest(telegram.ParseLang(vwLang(r)).T("Defina um PIN em Config. antes de usar o VoWiFi.", "Set a PIN in Settings before using VoWiFi."))
	}
	at("GET /api/vowifi/status", func(r *http.Request) (any, error) { return s.vw.Status(r.Context(), vwLang(r)), nil })
	at("GET /api/vowifi/account", func(r *http.Request) (any, error) {
		if err := vwPIN(r); err != nil {
			return nil, err
		}
		return s.vw.Account(), nil
	})
	at("GET /api/vowifi/log", func(r *http.Request) (any, error) {
		if err := vwPIN(r); err != nil {
			return nil, err
		}
		return s.vw.Log(vwLang(r)), nil
	})
	at("POST /api/vowifi/profile", func(r *http.Request) (any, error) {
		var q struct {
			ID    string `json:"id"`
			Allow *bool  `json:"allow"` // nulo: esquecer
		}
		if err := decode(r, &q, "id"); err != nil {
			return nil, err
		}
		if err := vwPIN(r); err != nil {
			return nil, err
		}
		return vwErr(s.vw.Approve(r.Context(), vwLang(r), q.ID, q.Allow))
	})
	at("DELETE /api/vowifi/log", func(r *http.Request) (any, error) {
		s.vw.ClearLog()
		return M{"ok": true}, nil
	})
	at("POST /api/vowifi/restart", func(r *http.Request) (any, error) {
		if err := vwPIN(r); err != nil {
			return nil, err
		}
		return vwErr(s.vw.RestartLine(r.Context(), vwLang(r)))
	})
	mux.HandleFunc("GET /api/vowifi/license", s.guard(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		io.WriteString(w, s.vw.License())
	}))
	at("POST /api/vowifi/install", func(r *http.Request) (any, error) {
		var q struct {
			Accept bool
			Part   string
		}
		if err := decode(r, &q, "accept"); err != nil {
			return nil, err
		}
		if err := vwPIN(r); err != nil {
			return nil, err
		}
		return vwErr(s.vw.Install(r.Context(), vwLang(r), or(q.Part, vowifi.PartPhone), q.Accept))
	})
	at("POST /api/vowifi/config", func(r *http.Request) (any, error) {
		var q vowifi.Options
		if err := decode(r, &q); err != nil {
			return nil, err
		}
		if off := q.Enabled != nil && !*q.Enabled && q == (vowifi.Options{Enabled: q.Enabled}); !off {
			if err := vwPIN(r); err != nil {
				return nil, err
			}
		}
		return vwErr(s.vw.Configure(r.Context(), vwLang(r), q))
	})
	at("DELETE /api/vowifi", func(r *http.Request) (any, error) {
		purge, err := queryBool(r, "purge", false)
		if err != nil {
			return nil, err
		}
		return vwErr(s.vw.Remove(r.Context(), vwLang(r), or(r.URL.Query().Get("part"), vowifi.PartPhone), purge))
	})

	// Gravacoes
	recs := func(extra M) M {
		o := M{"recording_session_id": s.rec.Recording(), "sessions": s.rec.List(100, 0)}
		for k, v := range extra {
			o[k] = v
		}
		return o
	}
	at("GET /api/sessions", func(r *http.Request) (any, error) { return recs(nil), nil })
	act("POST /api/sessions/start", func(r *http.Request) (any, error) {
		id, err := s.rec.Start(query(r, "name", "Sessão RF"))
		return recs(M{"session_id": id}), err
	})
	at("POST /api/sessions/stop", func(r *http.Request) (any, error) { s.rec.Stop(); s.broadcastState("sessions"); return recs(nil), nil })
	at("DELETE /api/sessions/{id}", func(r *http.Request) (any, error) {
		if !s.rec.Delete(byID(r)) {
			return nil, notFound("Sessão não encontrada.")
		}
		s.broadcastState("sessions")
		return recs(M{"deleted": true}), nil
	})
	mux.HandleFunc("GET /api/sessions/{id}/export", s.guard(s.export))
}

func attach(w http.ResponseWriter, kind, name string) {
	w.Header().Set("Content-Type", kind)
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Content-Disposition", `attachment; filename="`+name+`"`)
}

func (s *Server) export(w http.ResponseWriter, r *http.Request) {
	id, kind := atoi(r.PathValue("id")), strings.ToLower(query(r, "fmt", "csv"))
	if kind != "csv" && kind != "jsonl" {
		fail(w, http.StatusBadRequest, "Formato de exportação inválido (use 'csv' ou 'jsonl').")
		return
	}
	f, err := s.rec.Open(id)
	if err != nil {
		fail(w, http.StatusNotFound, "Sessão não encontrada.")
		return
	}
	defer f.Close()
	name := fmt.Sprintf("session_%d.%s", id, kind)
	if kind == "csv" {
		attach(w, "text/csv; charset=utf-8", name)
		_ = writeCSV(w, f)
		return
	}
	attach(w, "application/x-ndjson", name)
	_, _ = io.Copy(w, f)
}

func (s *Server) capture(w http.ResponseWriter, r *http.Request) {
	secs, err := queryInt(r, "duration", 10)
	if err != nil || !inRange(secs, 1, 60) {
		fail(w, http.StatusBadRequest, "Duração inválida (1 a 60 s).")
		return
	}
	ifc := strings.TrimSpace(query(r, "interface", ""))
	if ifc == "" {
		s.mu.Lock()
		var t struct {
			WAN string `json:"wan_iface"`
		}
		_ = json.Unmarshal(s.last, &t)
		s.mu.Unlock()
		ifc = or(t.WAN, "ccmni2")
	}
	name := "nx_cap_" + randHex() + ".pcap"
	file := filepath.ToSlash(filepath.Join(s.tmp, name))
	script, err := pcapScript(ifc, secs, query(r, "bpf", ""), file)
	if err != nil {
		failErr(w, err)
		return
	}
	defer os.Remove(file)
	if _, err = s.pcap.Run(script, time.Duration(secs+25)*time.Second); err != nil {
		failErr(w, err)
		return
	}
	f, err := os.Open(file)
	if err != nil {
		fail(w, http.StatusBadGateway, "Nenhum pacote capturado ou o tcpdump falhou.")
		return
	}
	defer f.Close()
	attach(w, "application/vnd.tcpdump.pcap", fmt.Sprintf("nx620v_%s_%d.pcap", reNotFile.ReplaceAllString(ifc, "_"), time.Now().Unix()))
	_, _ = io.Copy(w, f)
}
