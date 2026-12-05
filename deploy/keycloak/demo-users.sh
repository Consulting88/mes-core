#!/bin/bash
# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Legt je Rolle einen Demo-Benutzer an (nur Compose-Profil "demo", nie produktiv).
# Idempotent: vorhandene Benutzer bekommen Passwort und Rolle erneut gesetzt.
set -euo pipefail

: "${DEMO_PASSWORD:?DEMO_PASSWORD fehlt in .env}"

KCADM=/opt/keycloak/bin/kcadm.sh
REALM=mes

"$KCADM" config credentials \
  --server "${KEYCLOAK_URL}" --realm master \
  --user "${KEYCLOAK_ADMIN}" --password "${KEYCLOAK_ADMIN_PASSWORD}"

for role in admin planer werker qualitaet instandhaltung; do
  username="demo-${role}"
  # Realms aus älteren Versionen kennen neuere Rollen noch nicht (Import nur beim ersten Start).
  "$KCADM" get "roles/${role}" -r "$REALM" >/dev/null 2>&1 ||
    "$KCADM" create roles -r "$REALM" -s name="$role"
  if [ -z "$("$KCADM" get users -r "$REALM" -q exact=true -q username="$username" --fields id --format csv --noquotes)" ]; then
    "$KCADM" create users -r "$REALM" \
      -s username="$username" -s enabled=true \
      -s firstName="Demo" -s lastName="${role^}" \
      -s email="${username}@demo.invalid" -s emailVerified=true
  fi
  "$KCADM" set-password -r "$REALM" --username "$username" --new-password "${DEMO_PASSWORD}"
  "$KCADM" add-roles -r "$REALM" --uusername "$username" --rolename "$role"
  echo "Demo-Benutzer ${username} (Rolle ${role}) bereit"
done
