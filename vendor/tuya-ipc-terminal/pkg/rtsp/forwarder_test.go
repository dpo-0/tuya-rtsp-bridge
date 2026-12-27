package rtsp

import (
	"io"
	"net"
	"testing"

	"github.com/pion/rtp"
)

// The SDP always announces video as payload type 96, while HEVC cameras send
// 95 over the data channel. Players drop packets with an unannounced type.
func TestForwardVideoPacketUsesAnnouncedPayloadType(t *testing.T) {
	server, client := net.Pipe()
	defer server.Close()
	defer client.Close()

	forwarder := NewRTPForwarder()
	if err := forwarder.AddTCPClient("viewer", server, 0, 2, 4); err != nil {
		t.Fatal(err)
	}

	source := &rtp.Packet{
		Header:  rtp.Header{Version: 2, PayloadType: 95, SequenceNumber: 7, Marker: true},
		Payload: []byte{0x62, 0x01, 0x93},
	}
	go forwarder.ForwardVideoPacket(source)

	header := make([]byte, 4)
	if _, err := io.ReadFull(client, header); err != nil {
		t.Fatal(err)
	}
	data := make([]byte, int(header[2])<<8|int(header[3]))
	if _, err := io.ReadFull(client, data); err != nil {
		t.Fatal(err)
	}

	var got rtp.Packet
	if err := got.Unmarshal(data); err != nil {
		t.Fatal(err)
	}
	if got.PayloadType != 96 {
		t.Errorf("payload type = %d, want 96", got.PayloadType)
	}
	if got.SequenceNumber != 7 || !got.Marker || string(got.Payload) != string(source.Payload) {
		t.Errorf("packet changed beyond payload type: %+v", got)
	}
}
