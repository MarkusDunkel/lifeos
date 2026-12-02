// The LifeOS WhatsApp listener: a linked device that only reads.
//
// It keeps the messages and media of the groups named in LIFEOS_WHATSAPP_GROUPS and nothing
// else: every message becomes one JSON line under <state>/events/, every media file lands in
// the file store. It never sends a message to anyone, never marks one as read and never
// shows as online; it only asks the own phone for older messages and for files WhatsApp no
// longer has. The LifeOS worker turns the lines into notes (lifeos.connectors.whatsapp).
//
//	whatsapp pair <phone>   link this device: prints a code to type into WhatsApp on the phone
//	whatsapp groups         list the groups of the account (written by the running listener)
//	whatsapp run            listen (the container's default)
package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"syscall"
	"time"

	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/proto/waCompanionReg"
	"go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/proto/waMmsRetry"
	"go.mau.fi/whatsmeow/store"
	"go.mau.fi/whatsmeow/store/sqlstore"
	"go.mau.fi/whatsmeow/types"
	"go.mau.fi/whatsmeow/types/events"
	waLog "go.mau.fi/whatsmeow/util/log"
	"google.golang.org/protobuf/proto"
	_ "modernc.org/sqlite"
)

const (
	maxMediaBytes   = 300 << 20
	maxRetryAsks    = 3
	heartbeatEvery  = 10 * time.Minute
	retryEvery      = 30 * time.Minute
	processID       = "whatsapp-listener"
	fileStorePrefix = "whatsapp"
)

// event is one line of the event log. Op "message" is a new message; "media" repairs the
// file of an earlier one; "edit" and "revoke" change or remove one.
type event struct {
	V          int    `json:"v"`
	Op         string `json:"op"`
	ID         string `json:"id"`
	Chat       string `json:"chat"`
	ChatName   string `json:"chat_name,omitempty"`
	Sender     string `json:"sender,omitempty"`
	SenderName string `json:"sender_name,omitempty"`
	FromMe     bool   `json:"from_me,omitempty"`
	Time       string `json:"time,omitempty"`
	Kind       string `json:"kind,omitempty"`
	Text       string `json:"text,omitempty"`
	QuotedID   string `json:"quoted_id,omitempty"`
	Mime       string `json:"mime,omitempty"`
	Filename   string `json:"filename,omitempty"`
	File       string `json:"file,omitempty"`
	SHA256     string `json:"sha256,omitempty"`
	Size       uint64 `json:"size,omitempty"`
	Seconds    uint32 `json:"seconds,omitempty"`
	PTT        bool   `json:"ptt,omitempty"`
	MediaError string `json:"media_error,omitempty"`
	Source     string `json:"source,omitempty"`
}

// retryItem is a media message whose file could not be loaded yet.
type retryItem struct {
	ID      string `json:"id"`
	Chat    string `json:"chat"`
	Sender  string `json:"sender"`
	FromMe  bool   `json:"from_me"`
	Time    string `json:"time"`
	Asked   int    `json:"asked"`
	Message string `json:"message"` // the protobuf message, base64
}

type groupRow struct {
	JID          string `json:"jid"`
	Name         string `json:"name"`
	Participants int    `json:"participants"`
	Selected     bool   `json:"selected"`
}

type app struct {
	client      *whatsmeow.Client
	stateDir    string
	filesDir    string
	groups      map[string]bool
	reportURL   string
	reportToken string

	write    sync.Mutex // event log
	download sync.Mutex // one media download at a time
	mu       sync.Mutex // the fields below
	names    map[string]string
	anchors  map[string]*anchor // oldest known message per group
	state    string // connected | disconnected | logged out | not paired
	received int
	lastAt   time.Time
}

func env(name, fallback string) string {
	if value := strings.TrimSpace(os.Getenv(name)); value != "" {
		return value
	}
	return fallback
}

func main() {
	log.SetFlags(log.LstdFlags | log.LUTC)
	command := "run"
	if len(os.Args) > 1 {
		command = os.Args[1]
	}
	a := &app{
		stateDir:    env("WHATSAPP_STATE_DIR", "/state/whatsapp"),
		filesDir:    env("WHATSAPP_FILES_DIR", "/files/whatsapp"),
		groups:      map[string]bool{},
		names:       map[string]string{},
		reportURL:   strings.TrimRight(env("LIFEOS_CONTROL_SERVER_URL", ""), "/"),
		reportToken: env("LIFEOS_CONTROL_REPORT_TOKEN", ""),
		state:       "disconnected",
	}
	for _, jid := range strings.Split(os.Getenv("LIFEOS_WHATSAPP_GROUPS"), ",") {
		if jid = strings.TrimSpace(jid); jid != "" {
			a.groups[jid] = true
		}
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	var err error
	switch command {
	case "groups":
		err = a.printGroups()
	case "pair":
		if len(os.Args) < 3 {
			err = errors.New("usage: whatsapp pair <phone number with country code, digits only>")
		} else {
			err = a.pair(ctx, os.Args[2])
		}
	case "pair-qr":
		err = a.pairQR(ctx)
	case "logout":
		err = a.logout(ctx)
	case "run":
		err = a.run(ctx)
	default:
		err = fmt.Errorf("unknown command %q (pair, groups, run)", command)
	}
	if err != nil {
		log.Fatal(err)
	}
}

func (a *app) open(ctx context.Context) error {
	for _, dir := range []string{a.stateDir, filepath.Join(a.stateDir, "events"), filepath.Join(a.stateDir, "retry")} {
		if err := os.MkdirAll(dir, 0o700); err != nil {
			return err
		}
	}
	dsn := "file:" + filepath.Join(a.stateDir, "session.db") +
		"?_pragma=foreign_keys(1)&_pragma=busy_timeout(10000)&_pragma=journal_mode(WAL)"
	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		return err
	}
	db.SetMaxOpenConns(1)
	container := sqlstore.NewWithDB(db, "sqlite3", waLog.Stdout("db", "WARN", false))
	if err := container.Upgrade(ctx); err != nil {
		return fmt.Errorf("session store: %w", err)
	}
	device, err := container.GetFirstDevice(ctx)
	if err != nil {
		return fmt.Errorf("session store: %w", err)
	}
	// The device must look like what the pairing asks for (Chrome), or the phone refuses.
	store.DeviceProps.PlatformType = waCompanionReg.DeviceProps_CHROME.Enum()
	// WHATSAPP_FULL_HISTORY=1 asks the phone for its whole history when the device is
	// linked. Off by default: a phone may refuse to link a device that asks for it; a chat
	// export fills in the old messages instead.
	if env("WHATSAPP_FULL_HISTORY", "") == "1" {
		store.DeviceProps.RequireFullSync = proto.Bool(true)
		store.DeviceProps.HistorySyncConfig = &waCompanionReg.DeviceProps_HistorySyncConfig{
			FullSyncDaysLimit:   proto.Uint32(3650),
			FullSyncSizeMbLimit: proto.Uint32(102400),
			StorageQuotaMb:      proto.Uint32(102400),
		}
	}
	a.loadAnchors()
	a.client = whatsmeow.NewClient(device, waLog.Stdout("wa", env("WHATSAPP_LOG", "WARN"), false))
	a.client.AddEventHandler(a.handle)
	return nil
}

// -- commands -------------------------------------------------------------------------

func (a *app) pair(ctx context.Context, phone string) error {
	if err := a.open(ctx); err != nil {
		return err
	}
	if a.client.Store.ID != nil {
		return errors.New("already linked; remove the device in WhatsApp and delete session.db to link again")
	}
	paired := make(chan struct{}, 1)
	a.client.AddEventHandler(func(evt any) {
		if _, ok := evt.(*events.PairSuccess); ok {
			select {
			case paired <- struct{}{}:
			default:
			}
		}
	})
	if err := a.client.Connect(); err != nil {
		return err
	}
	defer a.client.Disconnect()
	time.Sleep(3 * time.Second) // the server must have greeted us before a code can be asked
	code, err := a.client.PairPhone(ctx, phone, true, whatsmeow.PairClientChrome, "Chrome (Linux)")
	if err != nil {
		return fmt.Errorf("pairing: %w", err)
	}
	fmt.Printf("\nPairing code: %s\n\nOn the phone: WhatsApp > Linked devices > Link a device > "+
		"Link with phone number instead, then type the code.\nWaiting ...\n", code)
	select {
	case <-paired:
	case <-ctx.Done():
		return ctx.Err()
	case <-time.After(5 * time.Minute):
		return errors.New("no pairing within 5 minutes")
	}
	fmt.Println("Linked. Receiving the first data for a minute, then start the listener service.")
	select {
	case <-ctx.Done():
	case <-time.After(60 * time.Second):
	}
	return nil
}

// pairQR links the device with QR codes: every code is printed as a line `QR <text>` and
// is valid for some seconds; shown as a QR picture, the phone scans it like WhatsApp Web.
func (a *app) pairQR(ctx context.Context) error {
	if err := a.open(ctx); err != nil {
		return err
	}
	if a.client.Store.ID != nil {
		return errors.New("already linked; remove the device in WhatsApp and delete session.db to link again")
	}
	codes, err := a.client.GetQRChannel(ctx)
	if err != nil {
		return err
	}
	if err := a.client.Connect(); err != nil {
		return err
	}
	defer a.client.Disconnect()
	for item := range codes {
		switch item.Event {
		case "code":
			fmt.Printf("QR %s\n", item.Code)
		case "success":
			fmt.Println("Linked. Receiving the first data for a minute, then start the listener service.")
			select {
			case <-ctx.Done():
			case <-time.After(60 * time.Second):
			}
			return nil
		default:
			return fmt.Errorf("pairing ended: %s %v", item.Event, item.Error)
		}
	}
	return errors.New("pairing ended without a result")
}

// logout removes this linked device from the account (it disappears on the phone).
func (a *app) logout(ctx context.Context) error {
	if err := a.open(ctx); err != nil {
		return err
	}
	if a.client.Store.ID == nil {
		return errors.New("not linked")
	}
	if err := a.client.Connect(); err != nil {
		return err
	}
	defer a.client.Disconnect()
	time.Sleep(5 * time.Second)
	if err := a.client.Logout(ctx); err != nil {
		return err
	}
	fmt.Println("Logged out.")
	return nil
}

func (a *app) printGroups() error {
	data, err := os.ReadFile(filepath.Join(a.stateDir, "groups.json"))
	if err != nil {
		return errors.New("no group list yet: the listener writes it once it is linked and connected")
	}
	var rows []groupRow
	if err := json.Unmarshal(data, &rows); err != nil {
		return err
	}
	for _, row := range rows {
		mark := " "
		if row.Selected {
			mark = "*"
		}
		fmt.Printf("%s %s\t%d members\t%s\n", mark, row.JID, row.Participants, row.Name)
	}
	return nil
}

func (a *app) run(ctx context.Context) error {
	if err := a.open(ctx); err != nil {
		return err
	}
	if a.client.Store.ID == nil {
		a.setState("not paired")
		log.Print("not linked yet: run `whatsapp pair <phone>` once")
	} else if err := a.client.Connect(); err != nil {
		return err
	}
	defer a.client.Disconnect()
	a.report()
	heartbeat := time.NewTicker(heartbeatEvery)
	retry := time.NewTicker(retryEvery)
	older := time.NewTicker(backfillEvery)
	defer older.Stop()
	defer heartbeat.Stop()
	defer retry.Stop()
	for {
		select {
		case <-ctx.Done():
			return nil
		case <-heartbeat.C:
			a.report()
		case <-retry.C:
			go a.retryMedia(ctx)
		case <-older.C:
			if env("WHATSAPP_BACKFILL", "1") == "1" {
				go a.backfill(ctx)
			}
		}
	}
}

// -- events ---------------------------------------------------------------------------

func (a *app) handle(evt any) {
	ctx := context.Background()
	switch e := evt.(type) {
	case *events.Message:
		go a.onMessage(ctx, e, "live")
	case *events.HistorySync:
		go a.onHistory(ctx, e)
	case *events.MediaRetry:
		go a.onMediaRetry(ctx, e)
	case *events.Connected:
		a.setState("connected")
		go func() {
			a.writeGroups(ctx)
			a.report()
			a.retryMedia(ctx)
		}()
	case *events.Disconnected:
		a.setState("disconnected")
	case *events.LoggedOut:
		a.setState("logged out")
		go a.report()
	case *events.StreamReplaced:
		a.setState("disconnected")
	case *events.JoinedGroup:
		go a.writeGroups(ctx)
	case *events.GroupInfo:
		if e.Name != nil {
			a.mu.Lock()
			a.names[e.JID.String()] = e.Name.Name
			a.mu.Unlock()
		}
	}
}

func (a *app) setState(state string) {
	a.mu.Lock()
	a.state = state
	a.mu.Unlock()
	log.Printf("state: %s", state)
}

func (a *app) onHistory(ctx context.Context, e *events.HistorySync) {
	count := 0
	for _, conversation := range e.Data.GetConversations() {
		jid, err := types.ParseJID(conversation.GetID())
		if err != nil || !a.groups[jid.String()] {
			continue
		}
		for _, item := range conversation.GetMessages() {
			message, err := a.client.ParseWebMessage(jid, item.GetMessage())
			if err != nil {
				continue
			}
			a.onMessage(ctx, message, "history")
			count++
		}
	}
	if count > 0 {
		log.Printf("history: %d messages", count)
	}
}

func (a *app) onMessage(ctx context.Context, e *events.Message, source string) {
	chat := e.Info.Chat.String()
	if !a.groups[chat] {
		return
	}
	a.noteOldest(&e.Info)
	base := event{V: 1, Chat: chat, ChatName: a.groupName(ctx, e.Info.Chat), Source: source}
	if protocol := e.Message.GetProtocolMessage(); protocol != nil {
		target := protocol.GetKey().GetID()
		switch protocol.GetType() {
		case waE2E.ProtocolMessage_REVOKE:
			base.Op, base.ID = "revoke", target
			a.append(base)
		case waE2E.ProtocolMessage_MESSAGE_EDIT:
			if edited := extract(protocol.GetEditedMessage()); edited != nil && target != "" {
				base.Op, base.ID, base.Text = "edit", target, edited.Text
				a.append(base)
			}
		}
		return
	}
	c := extract(e.Message)
	if c == nil {
		return
	}
	base.Op = "message"
	base.ID = e.Info.ID
	base.Sender = e.Info.Sender.ToNonAD().String()
	base.SenderName = a.senderName(ctx, e)
	base.FromMe = e.Info.IsFromMe
	base.Time = e.Info.Timestamp.UTC().Format(time.RFC3339)
	base.Kind, base.Text, base.QuotedID = c.Kind, c.Text, c.QuotedID
	base.Mime, base.Filename, base.Size = c.Mime, c.Filename, c.Size
	base.Seconds, base.PTT = c.Seconds, c.PTT
	if c.media != nil {
		rel, sum, err := a.fetch(ctx, e.Info.Chat, e.Info.ID, e.Info.Timestamp, c)
		if err != nil {
			base.MediaError = err.Error()
			a.remember(ctx, e)
		} else {
			base.File, base.SHA256 = rel, sum
		}
	}
	a.append(base)
	a.mu.Lock()
	a.received++
	if e.Info.Timestamp.After(a.lastAt) {
		a.lastAt = e.Info.Timestamp
	}
	a.mu.Unlock()
}

func (a *app) groupName(ctx context.Context, jid types.JID) string {
	key := jid.String()
	a.mu.Lock()
	name, ok := a.names[key]
	a.mu.Unlock()
	if ok {
		return name
	}
	if info, err := a.client.GetGroupInfo(ctx, jid); err == nil {
		name = info.Name
	}
	a.mu.Lock()
	a.names[key] = name
	a.mu.Unlock()
	return name
}

func (a *app) senderName(ctx context.Context, e *events.Message) string {
	if e.Info.IsFromMe && a.client.Store.PushName != "" {
		return a.client.Store.PushName
	}
	if e.Info.PushName != "" {
		return e.Info.PushName
	}
	contact, err := a.client.Store.Contacts.GetContact(ctx, e.Info.Sender.ToNonAD())
	if err != nil || !contact.Found {
		return ""
	}
	for _, name := range []string{contact.FullName, contact.PushName, contact.BusinessName, contact.FirstName} {
		if name != "" {
			return name
		}
	}
	return ""
}

// -- media ----------------------------------------------------------------------------

// fetch stores the media file of a message in the file store and returns its path there
// (relative to the store) and its SHA-256.
func (a *app) fetch(ctx context.Context, chat types.JID, id string, at time.Time, c *content) (string, string, error) {
	if c.Size > maxMediaBytes {
		return "", "", fmt.Errorf("too large (%d MB)", c.Size>>20)
	}
	dir := filepath.Join(safe(chat.User), at.UTC().Format("2006-01"))
	name := safe(id) + extension(c)
	target := filepath.Join(a.filesDir, dir, name)
	rel := strings.Join([]string{fileStorePrefix, safe(chat.User), at.UTC().Format("2006-01"), name}, "/")
	if data, err := os.ReadFile(target); err == nil && len(data) > 0 {
		sum := sha256.Sum256(data)
		return rel, hex.EncodeToString(sum[:]), nil
	}
	a.download.Lock()
	defer a.download.Unlock()
	data, err := a.client.Download(ctx, c.media)
	if err != nil {
		return "", "", err
	}
	if err := os.MkdirAll(filepath.Join(a.filesDir, dir), 0o755); err != nil {
		return "", "", err
	}
	temp := target + ".part"
	if err := os.WriteFile(temp, data, 0o644); err != nil {
		return "", "", err
	}
	if err := os.Rename(temp, target); err != nil {
		return "", "", err
	}
	sum := sha256.Sum256(data)
	return rel, hex.EncodeToString(sum[:]), nil
}

func (a *app) retryPath(id string) string {
	return filepath.Join(a.stateDir, "retry", safe(id)+".json")
}

// remember keeps a media message whose file failed to load, so it is tried again and, when
// WhatsApp no longer has the file, the phone is asked to upload it once more.
func (a *app) remember(ctx context.Context, e *events.Message) {
	raw, err := proto.Marshal(e.Message)
	if err != nil {
		return
	}
	item := retryItem{
		ID: e.Info.ID, Chat: e.Info.Chat.String(), Sender: e.Info.Sender.String(),
		FromMe: e.Info.IsFromMe, Time: e.Info.Timestamp.UTC().Format(time.RFC3339),
		Message: base64.StdEncoding.EncodeToString(raw),
	}
	if _, err := os.Stat(a.retryPath(item.ID)); err == nil {
		return
	}
	a.saveRetry(item)
	a.askPhone(ctx, &item)
}

func (a *app) saveRetry(item retryItem) {
	data, _ := json.Marshal(item)
	if err := os.WriteFile(a.retryPath(item.ID), data, 0o600); err != nil {
		log.Printf("retry item: %v", err)
	}
}

func (item *retryItem) parse() (*types.MessageInfo, *waE2E.Message, error) {
	raw, err := base64.StdEncoding.DecodeString(item.Message)
	if err != nil {
		return nil, nil, err
	}
	message := &waE2E.Message{}
	if err := proto.Unmarshal(raw, message); err != nil {
		return nil, nil, err
	}
	chat, err := types.ParseJID(item.Chat)
	if err != nil {
		return nil, nil, err
	}
	sender, err := types.ParseJID(item.Sender)
	if err != nil {
		return nil, nil, err
	}
	at, _ := time.Parse(time.RFC3339, item.Time)
	info := &types.MessageInfo{
		MessageSource: types.MessageSource{Chat: chat, Sender: sender, IsFromMe: item.FromMe, IsGroup: true},
		ID:            item.ID,
		Timestamp:     at,
	}
	return info, message, nil
}

// askPhone asks the phone to upload the file again (a protocol request to the own phone,
// nothing the group sees).
func (a *app) askPhone(ctx context.Context, item *retryItem) {
	if item.Asked >= maxRetryAsks || !a.client.IsConnected() {
		return
	}
	info, message, err := item.parse()
	if err != nil {
		return
	}
	key := mediaKey(message)
	if key == nil {
		return
	}
	if err := a.client.SendMediaRetryReceipt(ctx, info, key); err != nil {
		log.Printf("media retry request %s: %v", item.ID, err)
		return
	}
	item.Asked++
	a.saveRetry(*item)
}

func (a *app) retryItems() []retryItem {
	paths, _ := filepath.Glob(filepath.Join(a.stateDir, "retry", "*.json"))
	sort.Strings(paths)
	var items []retryItem
	for _, path := range paths {
		data, err := os.ReadFile(path)
		if err != nil {
			continue
		}
		var item retryItem
		if json.Unmarshal(data, &item) == nil && item.ID != "" {
			items = append(items, item)
		}
	}
	return items
}

// retryMedia tries every remembered file again.
func (a *app) retryMedia(ctx context.Context) {
	if !a.client.IsConnected() {
		return
	}
	for _, item := range a.retryItems() {
		if a.tryAgain(ctx, &item, "") {
			continue
		}
		a.askPhone(ctx, &item)
	}
}

// tryAgain loads the file of a remembered message; directPath is the new place after the
// phone uploaded it again.
func (a *app) tryAgain(ctx context.Context, item *retryItem, directPath string) bool {
	info, message, err := item.parse()
	if err != nil {
		os.Remove(a.retryPath(item.ID))
		return true
	}
	if directPath != "" {
		setDirectPath(message, directPath)
	}
	c := extract(message)
	if c == nil || c.media == nil {
		os.Remove(a.retryPath(item.ID))
		return true
	}
	rel, sum, err := a.fetch(ctx, info.Chat, info.ID, info.Timestamp, c)
	if err != nil {
		return false
	}
	a.append(event{V: 1, Op: "media", ID: item.ID, Chat: item.Chat, File: rel, SHA256: sum})
	os.Remove(a.retryPath(item.ID))
	log.Printf("media of %s loaded on a later try", item.ID)
	return true
}

func (a *app) onMediaRetry(ctx context.Context, e *events.MediaRetry) {
	data, err := os.ReadFile(a.retryPath(string(e.MessageID)))
	if err != nil {
		return
	}
	var item retryItem
	if json.Unmarshal(data, &item) != nil {
		return
	}
	_, message, err := item.parse()
	if err != nil {
		return
	}
	notice, err := whatsmeow.DecryptMediaRetryNotification(e, mediaKey(message))
	if err != nil || notice.GetResult() != waMmsRetry.MediaRetryNotification_SUCCESS {
		log.Printf("phone could not upload %s again (%v %v)", item.ID, notice.GetResult(), err)
		return
	}
	a.tryAgain(ctx, &item, notice.GetDirectPath())
}

// -- output ---------------------------------------------------------------------------

func (a *app) append(e event) {
	line, err := json.Marshal(e)
	if err != nil {
		return
	}
	a.write.Lock()
	defer a.write.Unlock()
	path := filepath.Join(a.stateDir, "events", time.Now().UTC().Format("2006-01")+".jsonl")
	file, err := os.OpenFile(path, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
	if err != nil {
		log.Printf("event log: %v", err)
		return
	}
	defer file.Close()
	if _, err := file.Write(append(line, '\n')); err != nil {
		log.Printf("event log: %v", err)
	}
}

func (a *app) writeGroups(ctx context.Context) {
	groups, err := a.client.GetJoinedGroups(ctx)
	if err != nil {
		log.Printf("group list: %v", err)
		return
	}
	rows := make([]groupRow, 0, len(groups))
	a.mu.Lock()
	for _, group := range groups {
		jid := group.JID.String()
		a.names[jid] = group.Name
		rows = append(rows, groupRow{jid, group.Name, len(group.Participants), a.groups[jid]})
	}
	a.mu.Unlock()
	sort.Slice(rows, func(i, j int) bool { return strings.ToLower(rows[i].Name) < strings.ToLower(rows[j].Name) })
	data, _ := json.MarshalIndent(rows, "", " ")
	if err := os.WriteFile(filepath.Join(a.stateDir, "groups.json"), data, 0o600); err != nil {
		log.Printf("group list: %v", err)
	}
}

// report sends the heartbeat to the LifeOS control room.
func (a *app) report() {
	a.mu.Lock()
	state, received, lastAt := a.state, a.received, a.lastAt
	a.mu.Unlock()
	status, message := "ok", fmt.Sprintf("connected; %d messages since the start", received)
	if !lastAt.IsZero() {
		message += ", newest " + lastAt.UTC().Format("2006-01-02 15:04") + " UTC"
	}
	if waiting := len(a.retryItems()); waiting > 0 {
		message += fmt.Sprintf("; %d files not loaded yet", waiting)
	}
	switch {
	case state == "not paired":
		status, message = "error", "not linked to WhatsApp yet: run `whatsapp pair <phone>` once"
	case state == "logged out":
		status, message = "error", "WhatsApp removed this linked device: link it again"
	case state != "connected":
		status, message = "error", "no connection to WhatsApp"
	case len(a.groups) == 0:
		status, message = "skipped", "connected, but no group is selected (LIFEOS_WHATSAPP_GROUPS)"
	}
	log.Printf("heartbeat: %s: %s", status, message)
	if a.reportURL == "" || a.reportToken == "" {
		return
	}
	body, _ := json.Marshal(map[string]string{"status": status, "message": message})
	request, err := http.NewRequest(http.MethodPost, a.reportURL+"/api/control/report/"+processID, bytes.NewReader(body))
	if err != nil {
		return
	}
	request.Header.Set("Authorization", "Bearer "+a.reportToken)
	request.Header.Set("Content-Type", "application/json")
	response, err := (&http.Client{Timeout: 20 * time.Second}).Do(request)
	if err != nil {
		log.Printf("heartbeat not sent: %v", err)
		return
	}
	response.Body.Close()
	if response.StatusCode >= 300 {
		log.Printf("heartbeat refused: %s", response.Status)
	}
}
