package rtsp

import (
	"testing"
	"time"

	"tuya-ipc-terminal/pkg/storage"
)

// An offline camera never answers the offer, so Start sits in waiter.Wait while
// holding the bridge lock. The idle cleanup then stops that stream under the
// server lock; if Stop cannot interrupt the wait, every later viewer hangs.
func TestCleanupOfUnansweredCameraDoesNotFreezeServer(t *testing.T) {
	server := NewRTSPServer(0, nil)
	camera := &storage.CameraInfo{DeviceID: "offline", DeviceName: "Offline"}
	stream := NewCameraStream(camera, "sd", nil, nil, server)
	stream.connecting = true
	stream.lastActivity = time.Now().Add(-time.Hour)
	server.streams[stream.streamId] = stream

	// The same lock and wait that WebRTCBridge.Start holds.
	bridge := stream.webrtcBridge
	waiting := make(chan struct{})
	go func() {
		bridge.mutex.Lock()
		defer bridge.mutex.Unlock()
		close(waiting)
		_ = bridge.waiter.Wait()
	}()
	<-waiting

	done := make(chan struct{})
	go func() {
		server.cleanupInactiveStreams()
		server.addClient(&RTSPClient{session: "next viewer"})
		close(done)
	}()

	select {
	case <-done:
	case <-time.After(2 * time.Second):
		t.Fatal("server is frozen: cleanup is stuck stopping a camera that never answered")
	}
}
