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
exec /docker-entrypoint.sh mosquitto -c /mosquitto/config/mosquitto.conf
