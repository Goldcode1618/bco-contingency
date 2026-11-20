import time
import serial

def monitor_serial(port="COM4", baud=115200, duration=6):
    print(f"Opening {port} at {baud} baud...")
    try:
        ser = serial.Serial(port, baud, timeout=1)
        start = time.time()
        lines = []
        while time.time() - start < duration:
            if ser.in_waiting > 0:
                line = ser.readline().decode('utf-8', errors='replace').strip()
                if line:
                    print(f"[SERIAL] {line}")
                    lines.append(line)
            time.sleep(0.05)
        ser.close()
        return lines
    except Exception as e:
        print(f"Serial Error: {e}")
        return []

if __name__ == "__main__":
    monitor_serial()
