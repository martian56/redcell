# Kali execution image. The engine runs every command inside a container of this,
# so it ships with the pentest tools an engagement actually reaches for.
# Published as ghcr.io/martian56/redcell-kali:latest so any host can pull it:
#     docker build -t ghcr.io/martian56/redcell-kali:latest docker/kali && docker push ghcr.io/martian56/redcell-kali:latest
# Pass FULL=1 for the kali-linux-headless metapackage (~6-8 GB, slow build):
#     docker build --build-arg FULL=1 -t ghcr.io/martian56/redcell-kali:latest docker/kali
FROM kalilinux/kali-rolling

ENV DEBIAN_FRONTEND=noninteractive

ARG FULL=0
RUN apt-get update && apt-get install -y --no-install-recommends \
      # basics
      ca-certificates curl wget git jq vim less \
      netcat-traditional socat openssh-client \
      dnsutils iputils-ping net-tools \
      python3 python3-pip python3-venv \
      # network / recon
      nmap masscan iproute2 \
      openvpn wireguard-tools wireguard-go iptables \
      subfinder amass dnsrecon whatweb \
      # service enumeration (SMB, RPC, LDAP, Redis)
      smbclient smbmap enum4linux ldap-utils redis-tools \
      # pivoting (route tools through a caught foothold)
      proxychains-ng \
      # web
      sqlmap nikto wpscan \
      gobuster ffuf feroxbuster dirb dirbuster \
      nuclei httpx-toolkit \
      # browser automation (agent-driven + live VNC view)
      chromium xvfb x11vnc \
      # exploitation / creds
      hydra john hashcat metasploit-framework \
      # wordlists
      seclists wordlists \
 && if [ "$FULL" = "1" ]; then apt-get install -y --no-install-recommends kali-linux-headless; fi \
 && apt-get clean && rm -rf /var/lib/apt/lists/*

# Tools whose package name drifts across Kali snapshots (netexec replaced
# crackmapexec; enum4linux-ng is a separate package): try them without failing
# the build if a name is unavailable in the current snapshot.
RUN apt-get update \
 && (apt-get install -y --no-install-recommends netexec \
      || apt-get install -y --no-install-recommends crackmapexec || true) \
 && (apt-get install -y --no-install-recommends enum4linux-ng || true) \
 && apt-get clean && rm -rf /var/lib/apt/lists/*

# rockyou ships gzipped; unpack it so tools can use it directly.
RUN [ -f /usr/share/wordlists/rockyou.txt.gz ] && gunzip -f /usr/share/wordlists/rockyou.txt.gz || true

# chisel: a single static binary that tunnels TCP over HTTP. Used to stand up a
# reverse SOCKS proxy through a caught foothold for network pivoting.
ARG CHISEL_VERSION=1.10.1
ARG TARGETARCH
RUN arch="${TARGETARCH:-$(dpkg --print-architecture)}" \
 && curl -fsSL "https://github.com/jpillora/chisel/releases/download/v${CHISEL_VERSION}/chisel_${CHISEL_VERSION}_linux_${arch}.gz" \
      | gunzip > /usr/local/bin/chisel \
 && chmod +x /usr/local/bin/chisel

# Playwright as a CDP client only (drives the apt chromium above), so no browser
# download is needed. Kali's Python is externally managed, hence --break-system-packages.
RUN pip3 install --no-cache-dir --break-system-packages playwright

# Agent-driven browser helper + supervisor.
COPY rc-browserd rc-browser rc-browser-netlog rc_browser_exclusions.py /usr/local/bin/
RUN chmod +x /usr/local/bin/rc-browserd /usr/local/bin/rc-browser /usr/local/bin/rc-browser-netlog
COPY chromium-policy.json /etc/chromium/policies/managed/redcell.json

ARG VERSION=dev
LABEL io.redcell.kali.version=$VERSION

WORKDIR /root
CMD ["sleep", "infinity"]
