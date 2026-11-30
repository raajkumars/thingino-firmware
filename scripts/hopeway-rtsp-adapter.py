#!/usr/bin/env python3
"""Expose malformed Hopeway HEVC RTSP through a decoder-compatible local URL."""

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path


def read_secret(path, key):
    for line in Path(path).read_text().splitlines():
        if not line.startswith(key + "="):
            continue
        value = line.split("=", 1)[1].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if not value:
            break
        return value
    raise RuntimeError(f"{key} is missing or empty")


def split_parameter_sets(camera_sdp):
    for line in camera_sdp.splitlines():
        if "sprop-parameter-sets=" not in line:
            continue
        value = line.split("sprop-parameter-sets=", 1)[1].split(";", 1)[0]
        parts = [part.strip() for part in value.split(",")]
        if len(parts) == 2 and all(parts):
            return parts
    raise RuntimeError("camera SDP lacks Hopeway HEVC SPS/PPS parameters")


def normalize_sdp(relay_sdp, camera_sdp):
    sps, pps = split_parameter_sets(camera_sdp)
    lines = relay_sdp.splitlines()
    normalized = []
    changed = False
    for line in lines:
        if line.startswith("a=fmtp:") and "sprop-vps=" in line:
            fields = [field.strip() for field in line.split(" ", 1)[1].split(";")]
            fields = [field for field in fields if not field.startswith(("sprop-sps=", "sprop-pps=", "sprop-parameter-sets="))]
            fields.extend((f"sprop-sps={sps}", f"sprop-pps={pps}"))
            line = line.split(" ", 1)[0] + " " + "; ".join(fields)
            changed = True
        normalized.append(line)
    if not changed:
        raise RuntimeError("relay SDP lacks synthesized HEVC VPS")
    newline = "\r\n" if "\r\n" in relay_sdp else "\n"
    return newline.join(normalized) + newline


def rewrite_describe_response(response, camera_sdp, public_base):
    head, body = response.split(b"\r\n\r\n", 1)
    lines = head.decode("latin1").split("\r\n")
    if not any(line.lower() == "content-type: application/sdp" for line in lines):
        return response
    normalized = normalize_sdp(body.decode("latin1"), camera_sdp).encode("latin1")
    rewritten = []
    for line in lines:
        lower = line.lower()
        if lower.startswith("content-base:"):
            rewritten.append(f"Content-Base: {public_base}")
        elif lower.startswith("content-length:"):
            rewritten.append(f"Content-Length: {len(normalized)}")
        else:
            rewritten.append(line)
    return "\r\n".join(rewritten).encode("latin1") + b"\r\n\r\n" + normalized


def read_rtsp_response(sock):
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(65536)
        if not chunk:
            raise RuntimeError("RTSP peer closed before headers")
        data += chunk
    head, body = data.split(b"\r\n\r\n", 1)
    length = 0
    for line in head.split(b"\r\n"):
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":", 1)[1])
    while len(body) < length:
        chunk = sock.recv(65536)
        if not chunk:
            raise RuntimeError("RTSP peer closed before body")
        body += chunk
    return head + b"\r\n\r\n" + body[:length]


def describe(host, port, path):
    request = (
        f"DESCRIBE rtsp://{host}:{port}/{path} RTSP/1.0\r\n"
        "CSeq: 1\r\nAccept: application/sdp\r\nUser-Agent: qwickwatch-hopeway-adapter\r\n\r\n"
    ).encode()
    with socket.create_connection((host, port), timeout=5) as sock:
        sock.sendall(request)
        response = read_rtsp_response(sock)
    head, body = response.split(b"\r\n\r\n", 1)
    if not head.startswith(b"RTSP/1.0 200"):
        raise RuntimeError("RTSP DESCRIBE failed")
    return body.decode("latin1")


def relay_responses(source, destination, camera_sdp, public_base):
    buffer = b""
    while True:
        chunk = source.recv(65536)
        if not chunk:
            return
        buffer += chunk
        while buffer:
            if buffer[0] == 0x24:
                if len(buffer) < 4:
                    break
                size = int.from_bytes(buffer[2:4], "big") + 4
                if len(buffer) < size:
                    break
                destination.sendall(buffer[:size])
                buffer = buffer[size:]
                continue
            marker = buffer.find(b"\r\n\r\n")
            if marker < 0:
                break
            head_end = marker + 4
            length = 0
            for line in buffer[:marker].split(b"\r\n"):
                if line.lower().startswith(b"content-length:"):
                    length = int(line.split(b":", 1)[1])
            size = head_end + length
            if len(buffer) < size:
                break
            message = buffer[:size]
            if b"Content-Type: application/sdp" in message or b"content-type: application/sdp" in message:
                message = rewrite_describe_response(message, camera_sdp, public_base)
            destination.sendall(message)
            buffer = buffer[size:]


def copy_stream(source, destination):
    while True:
        chunk = source.recv(65536)
        if not chunk:
            return
        destination.sendall(chunk)


def handle_client(client, relay_address, camera_sdp, public_base):
    try:
        with client, socket.create_connection(relay_address, timeout=10) as relay:
            client.settimeout(None)
            relay.settimeout(None)
            request_thread = threading.Thread(target=copy_stream, args=(client, relay), daemon=True)
            request_thread.start()
            relay_responses(relay, client, camera_sdp, public_base)
    except (ConnectionError, OSError, RuntimeError):
        pass


def wait_for_relay(host, port, path, timeout=20):
    deadline = time.monotonic() + timeout
    error = None
    while time.monotonic() < deadline:
        try:
            return describe(host, port, path)
        except (ConnectionError, OSError, RuntimeError) as exc:
            error = exc
            time.sleep(0.25)
    raise RuntimeError(f"relay did not become ready: {error}")


def parse_address(value):
    host, port = value.rsplit(":", 1)
    return host, int(port)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen", default="127.0.0.1:8555")
    parser.add_argument("--relay", default="127.0.0.1:8554")
    parser.add_argument("--camera", default="192.168.86.41:554")
    parser.add_argument("--path", default="arebi")
    parser.add_argument("--secret-file", default=str(Path.home() / "Projects/.env.infra"))
    parser.add_argument("--secret-key", default="AREBI_RTSP_STREAM_ID")
    parser.add_argument("--mediamtx", default=shutil.which("mediamtx"))
    args = parser.parse_args()
    if not args.mediamtx:
        parser.error("mediamtx is required (brew install mediamtx)")

    listen_host, listen_port = parse_address(args.listen)
    relay_host, relay_port = parse_address(args.relay)
    camera_host, camera_port = parse_address(args.camera)
    secret = read_secret(args.secret_file, args.secret_key)
    camera_path = f"{secret}_0"
    camera_sdp = describe(camera_host, camera_port, camera_path)

    child_env = os.environ.copy()
    child_env.update({
        "MTX_LOGLEVEL": "error",
        "MTX_RTSPADDRESS": args.relay,
        f"MTX_PATHS_{args.path.upper()}_SOURCE": f"rtsp://{camera_host}:{camera_port}/{camera_path}",
        f"MTX_PATHS_{args.path.upper()}_RTSPTRANSPORT": "tcp",
    })
    relay_process = subprocess.Popen(
        [args.mediamtx],
        env=child_env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    secret = ""
    camera_path = ""

    def stop(_signum=None, _frame=None):
        relay_process.terminate()
        try:
            relay_process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            relay_process.kill()
        raise SystemExit(0)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    wait_for_relay(relay_host, relay_port, args.path)
    public_base = f"rtsp://{listen_host}:{listen_port}/{args.path}/"
    print(f"ready: {public_base[:-1]}", flush=True)

    try:
        with socket.create_server((listen_host, listen_port), reuse_port=False) as server:
            while True:
                client, _address = server.accept()
                threading.Thread(
                    target=handle_client,
                    args=(client, (relay_host, relay_port), camera_sdp, public_base),
                    daemon=True,
                ).start()
    finally:
        stop()


if __name__ == "__main__":
    main()
