<!--
SPDX-FileCopyrightText: 2026 Tedex
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# MQTT

Mosquitto verteilt die Messwerte der Edge-Konnektoren und die Ereignisse des MES. Anonymer Zugriff
ist gesperrt. `deploy/mosquitto/start.sh` legt beim Start zwei Benutzer an, die Rechte stehen in
`deploy/mosquitto/acl`:

| Benutzer | Passwort in `.env` | Darf |
|---|---|---|
| `edge` | `MQTT_EDGE_PASSWORD` | Messwerte und Status senden, aber keine MES-Ereignisse |
| `backend` | `MQTT_BACKEND_PASSWORD` | alles lesen, MES-Ereignisse senden |

Alle Edge-Konnektoren teilen sich den Benutzer `edge`.

| Topic | Inhalt |
|---|---|
| `<uns_pfad>/<tag>` | Messwert `{wert, einheit, qualitaet, ts}` |
| `<root>/edge/<edge_id>/status` | `online`/`offline` und Füllstand des Puffers (retained) |
| `<root>/mes/events/<typ>` | Ereignisse des MES, mindestens einmal zugestellt |

## Verschlüsselung

Der mitgelieferte Broker hört nur unverschlüsselt auf Port 1883: Benutzer und Passwort gehen im
Klartext über das Netz. Auf dem Server selbst ist das unkritisch, weil Edge und Backend im
internen Compose-Netz bleiben. Steht ein Edge-Konnektor auf einem anderen Rechner, gibt es zwei Wege:

- Port 1883 per Firewall nur für die Adresse dieses Rechners öffnen, in einem getrennten Netz.
- Einen Broker mit TLS verwenden. Backend und Edge-Konnektor können das als Client.

| Backend | Edge-Konnektor | Bedeutung |
|---|---|---|
| `MES_MQTT_TLS=true` | `MES_EDGE_MQTT_TLS=true` | Verbindung verschlüsseln (Standard: aus) |
| `MES_MQTT_CA_DATEI` | `MES_EDGE_MQTT_CA_FILE` | eigene CA als PEM-Datei im Container; ohne Angabe gelten die CAs des Systems |
| `MES_MQTT_PORT` | `MES_EDGE_MQTT_PORT` | bei TLS üblich: 8883 |

Zertifikat und Hostname werden immer geprüft, abschalten lässt sich das nicht. Der Name in
`…_MQTT_HOST` muss deshalb im Zertifikat des Brokers stehen (Subject Alternative Name).

Ein TLS-Listener für den mitgelieferten Broker ist noch nicht eingebaut. `docker-compose.yml`
setzt die Verbindungsdaten des Backends fest; ein anderer Broker braucht eine eigene
Compose-Ergänzung für `backend` und `edge`.

## Fehlersuche

| Meldung im Log von Edge oder Backend | Ursache |
|---|---|
| `certificate verify failed` | falsche oder fehlende CA-Datei, Zertifikat abgelaufen |
| `Hostname mismatch` | Name in `…_MQTT_HOST` steht nicht im Zertifikat |
| `Unbekannte Anlage …` (Backend) | Pfad aus dem Tag-Mapping fehlt in den Stammdaten |
| Edge meldet wachsenden Puffer | Broker nicht erreichbar; die Werte werden nachgeliefert |

Mitlesen auf dem Server:

```bash
docker compose exec mqtt sh -c 'mosquitto_sub -u backend -P "$MQTT_BACKEND_PASSWORD" -t "werk1/#" -v'
```
