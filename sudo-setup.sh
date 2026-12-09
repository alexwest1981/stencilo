#!/usr/bin/env bash
# Root-biten: USB-åtkomst (uaccess, ingen grupp behövs) + CUPS-kö.
# Kör: sudo ./sudo-setup.sh
set -euo pipefail
P="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
M08F="$P/.venv/bin/m08f"

cat > /etc/udev/rules.d/99-m08f.rules <<'EOF'
# M08F-WS / M08F (STM32 VCP). uaccess ger ingen ACL på den här maskinen
# (logind-sessionen är Type=unspecified), så wheel-gruppen används i stället.
SUBSYSTEM=="tty", ATTRS{idVendor}=="0483", ATTRS{idProduct}=="5740", SYMLINK+="m08f", GROUP="wheel", MODE="0660"
EOF
udevadm control --reload
udevadm trigger --subsystem-match=tty

sed "s|__M08F_BIN__|$M08F|" "$P/m08f-printer/cups/m08f-backend" > /usr/lib/cups/backend/m08f
chmod 700 /usr/lib/cups/backend/m08f
systemctl enable --now cups
lpadmin -p M08F -E -v m08f:/dev/m08f -P "$P/m08f-printer/cups/m08f.ppd" 2>/dev/null || lpadmin -p M08F -E -v m08f:/dev/m08f
cupsenable M08F; cupsaccept M08F
echo "klart: udev + CUPS-kö M08F"
