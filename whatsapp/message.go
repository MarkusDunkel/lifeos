package main

import (
	"path/filepath"
	"regexp"
	"strings"

	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/proto/waE2E"
	"google.golang.org/protobuf/proto"
)

// content is what LifeOS keeps of one WhatsApp message.
type content struct {
	Kind     string // text | image | document | audio | video | poll
	Text     string
	QuotedID string
	Mime     string
	Filename string
	Seconds  uint32
	PTT      bool
	Size     uint64
	media    whatsmeow.DownloadableMessage
}

// unwrap removes the envelopes WhatsApp puts around a message (disappearing, view once,
// document with caption, edited).
func unwrap(msg *waE2E.Message) *waE2E.Message {
	for i := 0; i < 6 && msg != nil; i++ {
		switch {
		case msg.GetEphemeralMessage().GetMessage() != nil:
			msg = msg.GetEphemeralMessage().GetMessage()
		case msg.GetViewOnceMessage().GetMessage() != nil:
			msg = msg.GetViewOnceMessage().GetMessage()
		case msg.GetViewOnceMessageV2().GetMessage() != nil:
			msg = msg.GetViewOnceMessageV2().GetMessage()
		case msg.GetViewOnceMessageV2Extension().GetMessage() != nil:
			msg = msg.GetViewOnceMessageV2Extension().GetMessage()
		case msg.GetDocumentWithCaptionMessage().GetMessage() != nil:
			msg = msg.GetDocumentWithCaptionMessage().GetMessage()
		case msg.GetEditedMessage().GetMessage() != nil:
			msg = msg.GetEditedMessage().GetMessage()
		default:
			return msg
		}
	}
	return msg
}

// extract returns the text and media of a message, or nil for everything LifeOS ignores
// (reactions, stickers, calls, system messages).
func extract(msg *waE2E.Message) *content {
	msg = unwrap(msg)
	if msg == nil {
		return nil
	}
	switch {
	case msg.GetConversation() != "":
		return &content{Kind: "text", Text: msg.GetConversation()}
	case msg.GetExtendedTextMessage() != nil:
		m := msg.GetExtendedTextMessage()
		if m.GetText() == "" {
			return nil
		}
		return &content{Kind: "text", Text: m.GetText(), QuotedID: m.GetContextInfo().GetStanzaID()}
	case msg.GetImageMessage() != nil:
		m := msg.GetImageMessage()
		return &content{
			Kind: "image", Text: m.GetCaption(), Mime: m.GetMimetype(), Size: m.GetFileLength(),
			QuotedID: m.GetContextInfo().GetStanzaID(), media: m,
		}
	case msg.GetDocumentMessage() != nil:
		m := msg.GetDocumentMessage()
		name := m.GetFileName()
		if name == "" {
			name = m.GetTitle()
		}
		return &content{
			Kind: "document", Text: m.GetCaption(), Mime: m.GetMimetype(), Filename: name,
			Size: m.GetFileLength(), QuotedID: m.GetContextInfo().GetStanzaID(), media: m,
		}
	case msg.GetAudioMessage() != nil:
		m := msg.GetAudioMessage()
		return &content{
			Kind: "audio", Mime: m.GetMimetype(), Seconds: m.GetSeconds(), PTT: m.GetPTT(),
			Size: m.GetFileLength(), QuotedID: m.GetContextInfo().GetStanzaID(), media: m,
		}
	case msg.GetVideoMessage() != nil:
		m := msg.GetVideoMessage()
		return &content{
			Kind: "video", Text: m.GetCaption(), Mime: m.GetMimetype(), Seconds: m.GetSeconds(),
			Size: m.GetFileLength(), QuotedID: m.GetContextInfo().GetStanzaID(), media: m,
		}
	}
	for _, poll := range []*waE2E.PollCreationMessage{
		msg.GetPollCreationMessage(), msg.GetPollCreationMessageV2(), msg.GetPollCreationMessageV3(),
	} {
		if poll == nil {
			continue
		}
		lines := []string{poll.GetName()}
		for _, option := range poll.GetOptions() {
			lines = append(lines, "- "+option.GetOptionName())
		}
		return &content{Kind: "poll", Text: strings.Join(lines, "\n")}
	}
	return nil
}

// setDirectPath points a media message at the place the phone uploaded it to again.
func setDirectPath(msg *waE2E.Message, path string) {
	msg = unwrap(msg)
	switch {
	case msg.GetImageMessage() != nil:
		msg.GetImageMessage().DirectPath = proto.String(path)
	case msg.GetDocumentMessage() != nil:
		msg.GetDocumentMessage().DirectPath = proto.String(path)
	case msg.GetAudioMessage() != nil:
		msg.GetAudioMessage().DirectPath = proto.String(path)
	case msg.GetVideoMessage() != nil:
		msg.GetVideoMessage().DirectPath = proto.String(path)
	}
}

func mediaKey(msg *waE2E.Message) []byte {
	msg = unwrap(msg)
	switch {
	case msg.GetImageMessage() != nil:
		return msg.GetImageMessage().GetMediaKey()
	case msg.GetDocumentMessage() != nil:
		return msg.GetDocumentMessage().GetMediaKey()
	case msg.GetAudioMessage() != nil:
		return msg.GetAudioMessage().GetMediaKey()
	case msg.GetVideoMessage() != nil:
		return msg.GetVideoMessage().GetMediaKey()
	}
	return nil
}

var extensions = map[string]string{
	"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif",
	"image/heic": ".heic", "application/pdf": ".pdf", "audio/ogg": ".ogg", "audio/mpeg": ".mp3",
	"audio/mp4": ".m4a", "audio/aac": ".aac", "audio/amr": ".amr", "audio/wav": ".wav",
	"video/mp4": ".mp4", "video/3gpp": ".3gp", "video/quicktime": ".mov", "text/plain": ".txt",
	"application/vnd.openxmlformats-officedocument.wordprocessingml.document":   ".docx",
	"application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
	"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet":         ".xlsx",
	"application/zip": ".zip",
}

var plainExtension = regexp.MustCompile(`^\.[a-z0-9]{1,8}$`)

// extension is the file ending for a stored media file: the one of the sender's file name,
// otherwise by MIME type.
func extension(c *content) string {
	if ext := strings.ToLower(filepath.Ext(c.Filename)); plainExtension.MatchString(ext) {
		return ext
	}
	mime := strings.ToLower(strings.TrimSpace(strings.SplitN(c.Mime, ";", 2)[0]))
	if ext, ok := extensions[mime]; ok {
		return ext
	}
	return ".bin"
}

var unsafeName = regexp.MustCompile(`[^A-Za-z0-9_-]`)

// safe makes an id usable as a file or folder name.
func safe(id string) string {
	return unsafeName.ReplaceAllString(id, "_")
}
