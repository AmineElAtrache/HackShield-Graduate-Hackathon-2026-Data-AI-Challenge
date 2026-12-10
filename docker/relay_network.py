"""Install the provider allowlist in the Docker relay's network namespace."""

import json
import os
from pathlib import Path
import signal
import socket
import subprocess


READY = Path("/run/egress/provider.json")


def main() -> None:
    READY.unlink(missing_ok=True)
    provider = os.environ["VERICLAIM_RELAY_PROVIDER"]
    if provider == "meta":
        host, port = "api.meta.ai", 443
    elif provider == "ollama":
        host, port = "host.docker.internal", int(os.environ["OLLAMA_PORT"])
    else:
        raise ValueError("Unsupported relay provider")
    if not 1 <= port <= 65535:
        raise ValueError("Invalid relay port")
    addresses = sorted({
        address[0] for _, _, _, _, address in socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
    })
    if not addresses:
        raise RuntimeError("The provider has no IPv4 address")

    allow = "".join(f"-A OUTPUT -d {address}/32 -p tcp --dport {port} -j ACCEPT\n" for address in addresses)
    subprocess.run(["iptables-restore"], input=(
        "*filter\n:INPUT DROP [0:0]\n:FORWARD DROP [0:0]\n:OUTPUT DROP [0:0]\n"
        "-A INPUT -m conntrack --ctstate ESTABLISHED -j ACCEPT\n"
        + allow + "COMMIT\n"
    ), text=True, check=True)
    subprocess.run(["ip6tables-restore"], input=(
        "*filter\n:INPUT DROP [0:0]\n:FORWARD DROP [0:0]\n:OUTPUT DROP [0:0]\nCOMMIT\n"
    ), text=True, check=True)

    # Publish allowed destinations only after both policies are installed.
    temporary = READY.with_suffix(".tmp")
    temporary.write_text(json.dumps({"host": host, "port": port, "addresses": addresses}), encoding="ascii")
    temporary.chmod(0o444)
    temporary.replace(READY)
    signal.signal(signal.SIGTERM, lambda *_: raise_exit())
    try:
        while True:
            signal.pause()
    finally:
        READY.unlink(missing_ok=True)


def raise_exit() -> None:
    raise SystemExit(0)


if __name__ == "__main__":
    main()
