"""Diagnostic: check proxy connectivity from all angles."""
import asyncio
import os
import socket
import sys

sys.path.insert(0, os.path.dirname(__file__))


def test_raw_tcp(host, port):
    """Test raw TCP connection."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(5)
    try:
        s.connect((host, port))
        s.close()
        return True, "OK"
    except ConnectionRefusedError:
        return False, "CONNECTION REFUSED - nothing listening"
    except socket.timeout:
        return False, "TIMEOUT - firewall blocking?"
    except Exception as e:
        return False, str(e)


def test_raw_tcp_ipv6(port):
    """Test IPv6 localhost connection."""
    try:
        s = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        s.settimeout(3)
        s.connect(("::1", port))
        s.close()
        return True, "IPv6 OK"
    except ConnectionRefusedError:
        return False, "IPv6 REFUSED - proxy only listens on IPv4"
    except Exception as e:
        return False, str(e)


async def test_async(host, port):
    """Test asyncio connection."""
    try:
        r, w = await asyncio.wait_for(
            asyncio.open_connection(host, port), timeout=5
        )
        data = await asyncio.wait_for(r.read(100), timeout=5)
        w.close()
        return True, f"OK, received {len(data)} bytes"
    except Exception as e:
        return False, str(e)


async def main():
    print("=" * 60)
    print("  BatMUD Proxy Diagnostic")
    print("=" * 60)

    # 1. Check if proxy is running
    import subprocess
    result = subprocess.run(
        ["netstat", "-ano"], capture_output=True, text=True
    )
    if "1234" in result.stdout and "LISTENING" in result.stdout:
        print("\n[PASS] Port 1234 is LISTENING (proxy running)")
        for line in result.stdout.split("\n"):
            if ":1234" in line and "LISTENING" in line:
                print(f"       {line.strip()}")
    else:
        print("\n[FAIL] Port 1234 is NOT listening!")
        print("       Start the proxy first:")
        print(r'       C:\Users\zmy\Desktop\code\batproxy\.venv\Scripts\python.exe C:\Users\zmy\Desktop\code\batproxy\batproxy.py')
        return

    # 2. Test with raw socket (127.0.0.1)
    ok, msg = test_raw_tcp("127.0.0.1", 1234)
    status = "[PASS]" if ok else "[FAIL]"
    print(f"\n{status} Raw TCP 127.0.0.1:1234  -> {msg}")

    # 3. Test with localhost
    ok, msg = test_raw_tcp("localhost", 1234)
    status = "[PASS]" if ok else "[FAIL]"
    print(f"{status} Raw TCP localhost:1234  -> {msg}")

    # 4. Test with IPv6
    ok, msg = test_raw_tcp_ipv6(1234)
    status = "[PASS]" if ok else "[INFO]"
    print(f"{status} Raw TCP [::1]:1234       -> {msg}")

    # 5. Test with asyncio (same as proxy uses)
    ok, msg = await test_async("127.0.0.1", 1234)
    status = "[PASS]" if ok else "[FAIL]"
    print(f"{status} asyncio 127.0.0.1:1234 -> {msg}")

    # 6. Check Mudlet config
    mudlet_url = r"C:\Users\zmy\.config\mudlet\profiles\BatMUD\url"
    mudlet_port = r"C:\Users\zmy\.config\mudlet\profiles\BatMUD\port"
    if os.path.exists(mudlet_url):
        with open(mudlet_url, "rb") as f:
            data = f.read()
        # UTF-16LE encoded
        url = data.decode("utf-16-le").strip("\x00")
        print(f"\n[INFO] Mudlet profile URL: '{url}'")
    if os.path.exists(mudlet_port):
        with open(mudlet_port, "rb") as f:
            data = f.read()
        port = data.decode("utf-16-le").strip("\x00")
        print(f"[INFO] Mudlet profile Port: '{port}'")

    print("\n" + "=" * 60)
    if all([
        test_raw_tcp("127.0.0.1", 1234)[0],
    ]):
        print("  Proxy is working. If Mudlet fails, check:")
        print("  1. Mudlet 'Secure' (TLS/SSL) is OFF")
        print("  2. Re-create Mudlet profile from scratch")
        print("  3. Try mudclient.py instead")
    else:
        print("  Proxy has issues. Check error messages above.")

    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
