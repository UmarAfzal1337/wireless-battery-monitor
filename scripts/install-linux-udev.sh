#!/usr/bin/env bash
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Please run with sudo: sudo $0"
  exit 1
fi

RULE_FILE="/etc/udev/rules.d/70-wireless-battery-monitor.rules"

cat > "$RULE_FILE" << 'EOF'
# Glorious Wireless Mice (Model D Wireless, Model D-, Model O, Model D 2 Pro)
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="258a", MODE="0660", TAG+="uaccess"
SUBSYSTEM=="usb", ATTRS{idVendor}=="258a", MODE="0660", TAG+="uaccess"

# Attack Shark X85 Pro (Rongyuan 2.4GHz Dongle 3151:5006 & USB-C 3151:5002)
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="3151", MODE="0660", TAG+="uaccess"
SUBSYSTEM=="usb", ATTRS{idVendor}=="3151", MODE="0660", TAG+="uaccess"

# Attack Shark X85 SONiX 2.4GHz Dongle Revision (0C45:FEFE / FDFD / FEFC)
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="0c45", ATTRS{idProduct}=="fefe", MODE="0660", TAG+="uaccess"
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="0c45", ATTRS{idProduct}=="fdfd", MODE="0660", TAG+="uaccess"
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="0c45", ATTRS{idProduct}=="fefc", MODE="0660", TAG+="uaccess"
# RAWM Wireless Mice (Nordic 1915)
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="1915", MODE="0660", TAG+="uaccess"
EOF

udevadm control --reload-rules
udevadm trigger

echo "Installed $RULE_FILE. Please unplug and replug your USB dongles once."
