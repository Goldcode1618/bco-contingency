import socket
import time
import json

def listen_udp(port=50505, timeout=6):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", port))
    sock.settimeout(1.0)
    
    print(f"Listening for BCO Sentry UDP packets on 0.0.0.0:{port} for {timeout}s...")
    start = time.time()
    packet_count = 0
    
    while time.time() - start < timeout:
        try:
            data, addr = sock.recvfrom(2048)
            packet_count += 1
            text = data.decode("utf-8", errors="replace")
            print(f"[RECV #{packet_count} from {addr}]: {text}")
            try:
                parsed = json.loads(text)
                if packet_count == 1:
                    print(f" -> Valid JSON! Node: {parsed.get('node')}, State: {parsed.get('grid_state')}, V: {parsed.get('v_sense')}, Seq: {parsed.get('seq')}")
            except Exception as je:
                print(f" -> JSON Parse Error: {je}")
        except socket.timeout:
            pass
            
    sock.close()
    print(f"--- Finished. Total packets received: {packet_count} ---")
    return packet_count

if __name__ == "__main__":
    listen_udp()
