#!/bin/sh
# Consolidated development/benchmarking dependencies for the "gateway" test machine
# (Linux Mint 22.x / Ubuntu 24.04 "noble" base). Run manually by the owner:
#
#     sudo sh gateway_install_deps.sh
#
# Everything comes from the distribution archive. Nothing here changes firewall, SSH,
# Tailscale, partitions or services. iperf3 is installed WITHOUT its optional
# boot-time daemon (debconf answer below), so no listener starts automatically.
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "run with sudo" >&2
    exit 1
fi

export DEBIAN_FRONTEND=noninteractive
echo "iperf3 iperf3/start_daemon boolean false" | debconf-set-selections

apt-get update
apt-get install -y --no-install-recommends \
    `# build and source tooling` \
    build-essential git rsync curl ca-certificates unzip zip jq tmux \
    `# Python development` \
    python3-venv python3-pip python3-dev python3-matplotlib python3-numpy \
    `# JVM development (gateway already has a JRE 21; add the full JDK)` \
    openjdk-21-jdk-headless \
    `# network benchmarking and diagnostics` \
    iperf3 ethtool iproute2 net-tools tcpdump traceroute mtr-tiny netcat-openbsd \
    `# CPU, memory, I/O observation` \
    sysstat htop iotop-c strace ltrace linux-tools-common \
    `# storage benchmarking and health` \
    fio hdparm smartmontools nvme-cli \
    `# hardware inventory and sensors` \
    lm-sensors dmidecode lshw pciutils usbutils \
    `# repeatable command timing` \
    hyperfine

# perf for the running kernel (best effort: may be unavailable for a non-archive kernel)
apt-get install -y --no-install-recommends "linux-tools-$(uname -r)" || echo "linux-tools-$(uname -r) unavailable; perf skipped"

# sysstat installs disabled by default on Ubuntu; leave collection disabled (on-demand use only).
echo "Installed. Verify with: iperf3 --version; fio --version; perf --version; javac -version"
