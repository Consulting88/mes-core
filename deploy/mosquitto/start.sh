#!/bin/sh
# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Passwortdatei aus der Umgebung erzeugen (gehasht, nur im Container) und Mosquitto starten.
set -eu
: "${MQTT_EDGE_PASSWORD:?MQTT_EDGE_PASSWORD fehlt in .env}"
: "${MQTT_BACKEND_PASSWORD:?MQTT_BACKEND_PASSWORD fehlt in .env}"
umask 077
rm -f /mosquitto/passwd
touch /mosquitto/passwd
mosquitto_passwd -b /mosquitto/passwd edge "$MQTT_EDGE_PASSWORD"
mosquitto_passwd -b /mosquitto/passwd backend "$MQTT_BACKEND_PASSWORD"
chown mosquitto:mosquitto /mosquitto/passwd
konfig=/mosquitto/config/mosquitto.conf
if [ "${MQTT_TLS:-false}" = true ]; then
  # Kopie, weil Mosquitto seine Dateien als eigener Benutzer liest (auch beim Neuladen).
  for datei in mes.crt mes.key; do
    [ -r "/zertifikate/$datei" ] || { echo "$datei fehlt in MES_TLS_ORDNER" >&2; exit 1; }
  done
  mkdir -p /mosquitto/tls
  cp /zertifikate/mes.crt /zertifikate/mes.key /mosquitto/tls/
  { cat "$konfig"
    printf '\nlistener 8883\ncertfile /mosquitto/tls/mes.crt\nkeyfile /mosquitto/tls/mes.key\n'
  } > /mosquitto/tls/mosquitto.conf
  chown -R mosquitto:mosquitto /mosquitto/tls
  konfig=/mosquitto/tls/mosquitto.conf
fi
exec /docker-entrypoint.sh mosquitto -c "$konfig"
