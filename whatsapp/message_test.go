package main

import (
	"testing"

	"go.mau.fi/whatsmeow/proto/waE2E"
	"google.golang.org/protobuf/proto"
)

func TestExtractText(t *testing.T) {
	c := extract(&waE2E.Message{Conversation: proto.String("hello")})
	if c == nil || c.Kind != "text" || c.Text != "hello" {
		t.Fatalf("got %+v", c)
	}
}

func TestExtractDocumentWithCaption(t *testing.T) {
	inner := &waE2E.Message{DocumentMessage: &waE2E.DocumentMessage{
		FileName: proto.String("Slides.PDF"), Mimetype: proto.String("application/pdf"),
		Caption: proto.String("for tomorrow"),
	}}
	c := extract(&waE2E.Message{
		DocumentWithCaptionMessage: &waE2E.FutureProofMessage{Message: inner},
	})
	if c == nil || c.Kind != "document" || c.Text != "for tomorrow" || c.media == nil {
		t.Fatalf("got %+v", c)
	}
	if extension(c) != ".pdf" {
		t.Fatalf("extension %q", extension(c))
	}
}

func TestExtractVoiceAndIgnored(t *testing.T) {
	c := extract(&waE2E.Message{AudioMessage: &waE2E.AudioMessage{
		Mimetype: proto.String("audio/ogg; codecs=opus"), PTT: proto.Bool(true), Seconds: proto.Uint32(12),
	}})
	if c == nil || c.Kind != "audio" || !c.PTT || c.Seconds != 12 || extension(c) != ".ogg" {
		t.Fatalf("got %+v", c)
	}
	if extract(&waE2E.Message{ReactionMessage: &waE2E.ReactionMessage{Text: proto.String("+")}}) != nil {
		t.Fatal("a reaction is not a message")
	}
}

func TestSetDirectPath(t *testing.T) {
	m := &waE2E.Message{ImageMessage: &waE2E.ImageMessage{DirectPath: proto.String("/old")}}
	setDirectPath(m, "/new")
	if m.GetImageMessage().GetDirectPath() != "/new" {
		t.Fatal("direct path not replaced")
	}
}

func TestSafe(t *testing.T) {
	if safe("../a b@c") != "___a_b_c" {
		t.Fatalf("got %q", safe("../a b@c"))
	}
}
