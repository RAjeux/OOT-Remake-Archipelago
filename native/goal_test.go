package main

import (
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

// Read the actual socket packets, rather than checking the client's send flag.
func goalStatuses(peer *websocket.Conn) <-chan int {
	statuses := make(chan int, 8)
	go func() {
		defer close(statuses)
		for {
			var packets []packet
			if err := peer.ReadJSON(&packets); err != nil {
				return
			}
			for _, p := range packets {
				if p["cmd"] == "StatusUpdate" {
					status, ok := p["status"].(float64)
					if !ok {
						statuses <- -1
					} else {
						statuses <- int(status)
					}
				}
			}
		}
	}()
	return statuses
}

func requireGoalPacket(t *testing.T, statuses <-chan int) {
	t.Helper()
	select {
	case status, ok := <-statuses:
		if !ok || status != 30 {
			t.Fatalf("expected AP goal status 30, received %d (socket open: %v)", status, ok)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("an observed, durable goal was not sent after authenticated synchronization")
	}
}

func TestGoalWithoutLocationChecksIsDurableAcrossRestart(t *testing.T) {
	s := deathClient(t, false)
	s.opened(nil, true)
	j := readJournal(t, s.root)
	if !j.Won || len(j.Locations) != 0 {
		t.Fatalf("victory without a simultaneous location check was lost: %+v", j)
	}
	s.opened(nil, false) // An older loaded save must not undo an observed victory.
	restarted, err := newClient(s.cfg, s.root, s.logger)
	if err != nil || !restarted.won {
		t.Fatalf("restarting from the durable journal lost victory: %v", err)
	}
	peer, _ := nativePeer(t, restarted, nil)
	requireGoalPacket(t, goalStatuses(peer))
}

func TestGoalPacketRequiresWinAndIsResentAfterReconnect(t *testing.T) {
	s := deathClient(t, false)
	peer, _ := nativePeer(t, s, nil)
	statuses := goalStatuses(peer)
	s.opened([]uint32{30}, false) // Ordinary checked locations are not victory.
	select {
	case status, ok := <-statuses:
		t.Fatalf("goal sent before victory: %d (socket open: %v)", status, ok)
	case <-time.After(450 * time.Millisecond):
	}
	s.opened(nil, true)
	requireGoalPacket(t, statuses)
	if !readJournal(t, s.root).Won {
		t.Fatal("goal packet was sent before victory was durable")
	}
	peer.Close()
	deadline := time.Now().Add(time.Second)
	for {
		s.mu.Lock()
		ready := s.ready
		s.mu.Unlock()
		if !ready {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("previous goal session did not disconnect")
		}
		time.Sleep(time.Millisecond)
	}
	// The old session's successful write does not suppress recovery in a new
	// session, where the previous packet might never have reached the server.
	peer, _ = nativePeer(t, s, nil)
	requireGoalPacket(t, goalStatuses(peer))
}
