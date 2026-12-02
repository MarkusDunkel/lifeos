package main

import (
	"bytes"
	"context"
	"encoding/json"
	"log"
	"os"
	"path/filepath"
	"time"

	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/types"
)

const (
	backfillEvery = time.Minute
	backfillCount = 50
	backfillTries = 3
)

// anchor is the oldest message known of a group. The phone is asked for the messages
// before it, batch by batch, until it has no older ones (a request to the own phone,
// nothing the group sees).
type anchor struct {
	ID     string `json:"id"`
	FromMe bool   `json:"from_me"`
	Sender string `json:"sender"`
	Time   string `json:"time"`
	Asked  string `json:"asked,omitempty"` // the anchor of the last request
	Tries  int    `json:"tries,omitempty"` // requests for the same anchor without anything older
	Done   bool   `json:"done,omitempty"`
}

func (a *app) anchorsPath() string {
	return filepath.Join(a.stateDir, "history.json")
}

func (a *app) loadAnchors() {
	a.anchors = map[string]*anchor{}
	if data, err := os.ReadFile(a.anchorsPath()); err == nil {
		_ = json.Unmarshal(data, &a.anchors)
		return
	}
	// first run with this state: the oldest messages are in the event log
	paths, _ := filepath.Glob(filepath.Join(a.stateDir, "events", "*.jsonl"))
	for _, path := range paths {
		data, err := os.ReadFile(path)
		if err != nil {
			continue
		}
		for _, line := range bytes.Split(data, []byte("\n")) {
			var e event
			if json.Unmarshal(line, &e) != nil || e.Op != "message" || e.Time == "" {
				continue
			}
			if known := a.anchors[e.Chat]; known == nil || e.Time < known.Time {
				a.anchors[e.Chat] = &anchor{ID: e.ID, FromMe: e.FromMe, Sender: e.Sender, Time: e.Time}
			}
		}
	}
}

// saveAnchors must be called with a.mu held.
func (a *app) saveAnchors() {
	data, _ := json.MarshalIndent(a.anchors, "", " ")
	if err := os.WriteFile(a.anchorsPath(), data, 0o600); err != nil {
		log.Printf("history state: %v", err)
	}
}

// noteOldest remembers a message when it is older than everything known of its group.
func (a *app) noteOldest(info *types.MessageInfo) {
	if info.ID == "" || info.Timestamp.IsZero() {
		return
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	chat := info.Chat.String()
	if known := a.anchors[chat]; known != nil {
		at, err := time.Parse(time.RFC3339, known.Time)
		if err == nil && !info.Timestamp.Before(at) {
			return
		}
	}
	a.anchors[chat] = &anchor{
		ID: info.ID, FromMe: info.IsFromMe, Sender: info.Sender.String(),
		Time: info.Timestamp.UTC().Format(time.RFC3339),
	}
	a.saveAnchors()
}

// backfill asks the phone for the messages before the oldest known one of every group.
func (a *app) backfill(ctx context.Context) {
	if !a.client.IsConnected() || a.client.Store.ID == nil {
		return
	}
	own := a.client.Store.ID.ToNonAD()
	for jid := range a.groups {
		a.mu.Lock()
		known := a.anchors[jid]
		if known == nil || known.Done {
			a.mu.Unlock()
			continue
		}
		if known.Asked == known.ID {
			known.Tries++
			if known.Tries >= backfillTries {
				known.Done = true
				a.saveAnchors()
				a.mu.Unlock()
				log.Printf("history of %s: nothing older than %s", jid, known.Time)
				continue
			}
		} else {
			known.Tries = 0
		}
		known.Asked = known.ID
		a.saveAnchors()
		chat, _ := types.ParseJID(jid)
		sender, _ := types.ParseJID(known.Sender)
		at, _ := time.Parse(time.RFC3339, known.Time)
		info := &types.MessageInfo{
			MessageSource: types.MessageSource{Chat: chat, Sender: sender, IsFromMe: known.FromMe, IsGroup: true},
			ID:            known.ID,
			Timestamp:     at,
		}
		a.mu.Unlock()
		request := a.client.BuildHistorySyncRequest(info, backfillCount)
		if _, err := a.client.SendMessage(ctx, own, request, whatsmeow.SendRequestExtra{Peer: true}); err != nil {
			log.Printf("history request for %s: %v", jid, err)
		}
	}
}
