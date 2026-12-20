#!/bin/bash
# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Trägt die Adresse des MES im Keycloak-Client mes-frontend ein. Nötig, wenn sie sich nach dem
# ersten Start ändert (z. B. Umstieg auf HTTPS), denn der Realm wird nur einmal importiert.
# Aufruf: docker compose exec keycloak bash /adressen-setzen.sh
set -euo pipefail

: "${MES_PUBLIC_URL:?}"
KCADM=/opt/keycloak/bin/kcadm.sh
KONFIG="$(mktemp)"
trap 'rm -f "$KONFIG"' EXIT

# Das Passwort geht über die Umgebung, nicht über die Befehlszeile.
KC_CLI_PASSWORD="$KC_BOOTSTRAP_ADMIN_PASSWORD" "$KCADM" config credentials --config "$KONFIG" \
  --server "${KEYCLOAK_URL:-http://localhost:8080}" --realm master \
  --user "$KC_BOOTSTRAP_ADMIN_USERNAME"

id="$("$KCADM" get clients --config "$KONFIG" -r mes -q clientId=mes-frontend \
  --fields id --format csv --noquotes)"
[ -n "$id" ] || { echo "Client mes-frontend nicht gefunden" >&2; exit 1; }

"$KCADM" update "clients/$id" --config "$KONFIG" -r mes -m -f - <<JSON
{
  "redirectUris": ["${MES_PUBLIC_URL}/*"],
  "webOrigins": ["${MES_PUBLIC_URL}"],
  "attributes": {"post.logout.redirect.uris": "${MES_PUBLIC_URL}/*"}
}
JSON
echo "Client mes-frontend erlaubt jetzt ${MES_PUBLIC_URL}"
