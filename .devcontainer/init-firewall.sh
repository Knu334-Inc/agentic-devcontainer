#!/bin/bash
set -euo pipefail  # Exit on error, undefined vars, and pipeline failures
IFS=$'\n\t'       # Stricter word splitting

# Keep Docker-managed NAT and mangle tables intact (including internal DNS).
# Close the default policies before flushing our namespace's filter rules.
# A partial failure must never leave the readiness marker or local positive
# control available.
ipv6_supported=false
[[ ! -e /proc/net/if_inet6 ]] || ipv6_supported=true
fail_closed() {
    rc=$?
    if (( rc != 0 )); then
        echo "ERROR: Firewall initialization failed; closing traffic." >&2
        if "$ipv6_supported"; then
            ip6tables -P INPUT DROP || true
            ip6tables -P FORWARD DROP || true
            ip6tables -P OUTPUT DROP || true
            ip6tables -F || true
        fi
        iptables -P INPUT DROP || true
        iptables -P FORWARD DROP || true
        iptables -P OUTPUT DROP || true
        iptables -F || true
    fi
}
trap fail_closed EXIT
iptables -P INPUT DROP
iptables -P FORWARD DROP
iptables -P OUTPUT DROP
iptables -F
iptables -X
ipset destroy allowed-domains 2>/dev/null || true

# There is no IPv6 allowlist. Close that path rather than silently allowing
# it if a kernel provides IPv6, while preserving local ::1 communication.
if "$ipv6_supported"; then
    ip6tables -P INPUT DROP
    ip6tables -P FORWARD DROP
    ip6tables -P OUTPUT DROP
    ip6tables -F
    ip6tables -X
    ip6tables -A INPUT -i lo -j ACCEPT
    ip6tables -A OUTPUT -o lo -j ACCEPT
fi

# First allow DNS and localhost before any restrictions
# Allow outbound DNS
iptables -A OUTPUT -p udp --dport 53 -j ACCEPT
# Allow inbound DNS responses
iptables -A INPUT -p udp --sport 53 -j ACCEPT
# Allow outbound SSH
iptables -A OUTPUT -p tcp --dport 22 -j ACCEPT
# Allow inbound SSH responses
iptables -A INPUT -p tcp --sport 22 -m state --state ESTABLISHED -j ACCEPT
# Allow localhost
iptables -A INPUT -i lo -j ACCEPT
iptables -A OUTPUT -o lo -j ACCEPT

# Create ipset with CIDR support
ipset create allowed-domains hash:net

# Bootstrap only the two metadata HTTPS endpoints. Do not allow arbitrary
# outbound traffic during DNS/range preparation. Remove these temporary
# rules before installing the final allowlist.
bootstrap_ips=()
for host in api.github.com www.gstatic.com; do
    ips=$(dig +noall +answer A "$host" | awk '$4 == "A" {print $5}' | sort -u)
    [[ -n "$ips" ]] || { echo "ERROR: Failed to resolve $host" >&2; exit 1; }
    while read -r ip; do
        [[ "$ip" =~ ^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$ ]] || exit 1
        iptables -A OUTPUT -p tcp --dport 443 -d "$ip" -j ACCEPT
        iptables -A INPUT -p tcp --sport 443 -s "$ip" -m state --state ESTABLISHED -j ACCEPT
        bootstrap_ips+=("$ip")
    done <<< "$ips"
done

# Fetch GitHub meta information and aggregate + add their IP ranges
echo "Fetching GitHub IP ranges..."
gh_ranges=$(curl -4 --fail --silent --show-error --connect-timeout 10 --max-time 60 https://api.github.com/meta)
if [ -z "$gh_ranges" ]; then
    echo "ERROR: Failed to fetch GitHub IP ranges"
    exit 1
fi

if ! echo "$gh_ranges" | jq -e '.web and .api and .git' >/dev/null; then
    echo "ERROR: GitHub API response missing required fields"
    exit 1
fi

echo "Processing GitHub IPs..."
github_cidrs=$(echo "$gh_ranges" | jq -er '(.web + .api + .git)[]' | aggregate -q)
[[ -n "$github_cidrs" ]] || exit 1
while read -r cidr; do
    if [[ ! "$cidr" =~ ^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}/[0-9]{1,2}$ ]]; then
        echo "ERROR: Invalid CIDR range from GitHub meta: $cidr"
        exit 1
    fi
    echo "Adding GitHub range $cidr"
    ipset add allowed-domains "$cidr"
done <<< "$github_cidrs"

# Fetch Google IP ranges and add all IPv4 CIDRs
echo "Fetching Google IP ranges..."
google_ranges=$(curl -4 --fail --silent --show-error --connect-timeout 10 --max-time 60 https://www.gstatic.com/ipranges/goog.json)
if [ -z "$google_ranges" ]; then
    echo "ERROR: Failed to fetch Google IP ranges"
    exit 1
fi

if ! echo "$google_ranges" | jq -e '.prefixes' >/dev/null; then
    echo "ERROR: Google IP range response missing required fields"
    exit 1
fi

echo "Processing Google IPs..."
google_cidrs=$(echo "$google_ranges" | jq -er '.prefixes[] | select(.ipv4Prefix != null) | .ipv4Prefix')
[[ -n "$google_cidrs" ]] || exit 1
while read -r cidr; do
    if [[ ! "$cidr" =~ ^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}/[0-9]{1,2}$ ]]; then
        echo "ERROR: Invalid CIDR range from Google: $cidr"
        exit 1
    fi
    echo "Adding Google range $cidr"
    ipset add allowed-domains "$cidr"
done <<< "$google_cidrs"

# The metadata bootstrap is temporary; the final ranges remain unchanged.
for ip in "${bootstrap_ips[@]}"; do
    iptables -D OUTPUT -p tcp --dport 443 -d "$ip" -j ACCEPT
    iptables -D INPUT -p tcp --sport 443 -s "$ip" -m state --state ESTABLISHED -j ACCEPT
done

# Resolve and add other allowed domains
for domain in \
    "registry.npmjs.org" \
    "api.anthropic.com" \
    "raw.githubusercontent.com" \
    "codeload.github.com" \
    "marketplace.visualstudio.com" \
    "vscode.blob.core.windows.net" \
    "update.code.visualstudio.com" \
    "context7.com" \
    "api.openai.com" \
    "developers.openai.com" \
    "auth.openai.com" \
    "auth0.openai.com" \
    "chatgpt.com" \
    "sdmntprnorthcentralus.oaiusercontent.com" \
    "pypi.org" \
    "files.pythonhosted.org" \
    "proxy.bar504.net"; do
    echo "Resolving $domain..."
    ips=$(dig +noall +answer A "$domain" | awk '$4 == "A" {print $5}' | sort -u)
    if [ -z "$ips" ]; then
        echo "ERROR: Failed to resolve $domain"
        exit 1
    fi
    
    while read -r ip; do
        if [[ ! "$ip" =~ ^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$ ]]; then
            echo "ERROR: Invalid IP from DNS for $domain: $ip"
            exit 1
        fi
        echo "Adding $ip for $domain"
        ipset add -exist allowed-domains "$ip"
    done < <(echo "$ips")
done

# Allow all directly-connected networks (Docker internal networks)
# Use actual routing table instead of guessing /24 from gateway IP
echo "Detecting Docker internal networks..."
while IFS=' ' read -r subnet _; do
    if [[ "$subnet" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+/[0-9]+$ ]]; then
        echo "Allowing Docker network: $subnet"
        iptables -A INPUT -s "$subnet" -j ACCEPT
        iptables -A OUTPUT -d "$subnet" -j ACCEPT
    fi
done < <(ip route | grep -v '^default')

# Set default policies to DROP first
iptables -P INPUT DROP
iptables -P FORWARD DROP
iptables -P OUTPUT DROP

# First allow established connections for already approved traffic
iptables -A INPUT -m state --state ESTABLISHED,RELATED -j ACCEPT
iptables -A OUTPUT -m state --state ESTABLISHED,RELATED -j ACCEPT

# Then allow only specific outbound traffic to allowed domains
iptables -A OUTPUT -m set --match-set allowed-domains dst -j ACCEPT

# Explicitly REJECT all other outbound traffic for immediate feedback
iptables -A OUTPUT -j REJECT --reject-with icmp-admin-prohibited

echo "Firewall configuration complete"
echo "Verifying firewall rules..."
if curl -4 --connect-timeout 5 --max-time 10 https://example.com >/dev/null 2>&1; then
    echo "ERROR: Firewall verification failed - was able to reach https://example.com"
    exit 1
else
    echo "Firewall verification passed - unable to reach https://example.com as expected"
fi

# Verify GitHub API access
if ! curl -4 --connect-timeout 5 --max-time 10 https://api.github.com/zen >/dev/null 2>&1; then
    echo "ERROR: Firewall verification failed - unable to reach https://api.github.com"
    exit 1
else
    echo "Firewall verification passed - able to reach https://api.github.com as expected"
fi

# This receipt is installed last, after both policy families and the access
# controls are verified. The developer can check it with a local UDP send.
iptables -I OUTPUT 1 -d 127.254.254.253/32 -j DROP
iptables -C OUTPUT -d 127.254.254.253/32 -j DROP
echo "Firewall ready."
