"""Verify the kernel policy receipt without network-changing capabilities."""
import errno
import os
from pathlib import Path
import socket
import sys

MARKER = "127.254.254.253"


def probe(address):
    # UDP send is local and unconnected. An explicit OUTPUT DROP returns
    # EPERM on Linux; an unfiltered loopback send returns success.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(b"", (address, 9))
    except OSError as exc:
        return exc.errno
    return None


def unprivileged():
    try:
        status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
        # NET_ADMIN and NET_RAW must be absent even from the bounding set.
        return not any(int(status[key].strip(), 16) & ((1 << 12) | (1 << 13))
                       for key in ("CapBnd", "CapEff"))
    except (OSError, KeyError, ValueError):
        return False


def ready():
    # Positive control rejects a globally dropped/partially failed policy;
    # the marker is inserted only after successful IPv4+IPv6 verification.
    return probe("127.0.0.1") is None and probe(MARKER) == errno.EPERM


def main(args):
    if args and (args[0] != "--exec" or len(args) < 2):
        return 2
    if not unprivileged() or not ready():
        print("Firewall not ready or network-admin capability present. Recreate all services; check firewall logs.", file=sys.stderr)
        return 1
    if args:
        os.execvp(args[1], args[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
