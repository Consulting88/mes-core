// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import {
  DndContext,
  DragOverlay,
  KeyboardSensor,
  PointerSensor,
  TouchSensor,
  closestCorners,
  useDroppable,
  useSensor,
  useSensors,
  type DragEndEvent,
  type DragOverEvent,
  type DragStartEvent,
} from "@dnd-kit/core";
import {
  SortableContext,
  arrayMove,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type { Leitstand, LeitstandKarte, LeitstandLinie } from "../api/types";
import { STATUS_TONE, formatMenge, formatTermin } from "../auftraege/format";
import { Badge, Button, Card, ErrorBanner, inputClass } from "../components/ui";

const URL = "/api/v1/leitstand";
const POOL = "pool";
const SPALTE = "spalte:";
const AKTUALISIERUNG_MS = 30_000;

/** Container (Pool oder Linien-ID) → Auftrags-IDs in Anzeigereihenfolge. */
type Spalten = Record<string, string[]>;

function spaltenVon(stand: Leitstand): Spalten {
  const spalten: Spalten = { [POOL]: stand.nicht_eingeplant.map((k) => k.auftrag.id) };
  for (const linie of stand.linien) {
    spalten[linie.equipment_id] = linie.warteschlange.map((k) => k.auftrag.id);
  }
  return spalten;
}

function containerVon(id: string, spalten: Spalten): string | undefined {
  if (id.startsWith(SPALTE)) return id.slice(SPALTE.length);
  return Object.keys(spalten).find((k) => spalten[k]?.includes(id));
}

function gleich(a: string[] = [], b: string[] = []) {
  return a.length === b.length && a.every((x, i) => x === b[i]);
}

type Aenderung =
  { art: "reihenfolge"; linie: string; ids: string[] } | { art: "ausplanen"; id: string };

/** Leitstand: Aufträge je Linie per Drag & Drop einplanen und sortieren. */
export function LeitstandPage() {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const [ziehen, setZiehen] = useState<{ id: string; spalten: Spalten } | null>(null);
  const [vorschau, setVorschau] = useState<Spalten | null>(null);
  const query = useQuery({
    queryKey: ["leitstand"],
    queryFn: () => api.get<Leitstand>(URL),
    refetchInterval: AKTUALISIERUNG_MS,
  });
  const stand = query.data;
  const karten = new Map<string, LeitstandKarte>(
    stand
      ? [
          ...stand.nicht_eingeplant,
          ...stand.linien.flatMap((l) =>
            l.aktiv ? [l.aktiv, ...l.warteschlange] : l.warteschlange,
          ),
        ].map((k) => [k.auftrag.id, k])
      : [],
  );
  const aendern = useMutation({
    mutationFn: (a: Aenderung) => {
      if (a.art === "ausplanen") {
        const k = karten.get(a.id);
        return api.post<Leitstand>(
          `${URL}/auftraege/${a.id}/ausplanen`,
          undefined,
          k?.auftrag.version,
        );
      }
      return api.post<Leitstand>(`${URL}/linien/${a.linie}/reihenfolge`, {
        auftraege: a.ids.map((id) => ({ id, version: karten.get(id)?.auftrag.version ?? 0 })),
      });
    },
    onSuccess: (neu) => {
      queryClient.setQueryData(["leitstand"], neu);
      // Das Werkerterminal zeigt freigegebene Aufträge in der Reihenfolge des Leitstands.
      void queryClient.invalidateQueries({ queryKey: ["auftraege"] });
    },
    onSettled: () => setVorschau(null),
  });
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 200, tolerance: 6 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  if (!stand) return <ErrorBanner error={query.error} />;
  const ausgangslage = spaltenVon(stand);
  const anzeige = ziehen?.spalten ?? vorschau ?? ausgangslage;

  const speichern = (ziel: string, ids: string[], id: string) => {
    if (ziel === POOL) {
      if (containerVon(id, ausgangslage) !== POOL) aendern.mutate({ art: "ausplanen", id });
      return;
    }
    if (!gleich(ids, ausgangslage[ziel])) aendern.mutate({ art: "reihenfolge", linie: ziel, ids });
  };
  const verschieben = (linie: string, id: string, schritt: -1 | 1) => {
    const ids = ausgangslage[linie] ?? [];
    const i = ids.indexOf(id);
    const j = i + schritt;
    if (i < 0 || j < 0 || j >= ids.length) return;
    const neu = arrayMove(ids, i, j);
    setVorschau({ ...ausgangslage, [linie]: neu });
    speichern(linie, neu, id);
  };
  const einplanen = (linie: string, id: string) => {
    const neu = [...(ausgangslage[linie] ?? []), id];
    setVorschau({
      ...ausgangslage,
      [POOL]: (ausgangslage[POOL] ?? []).filter((x) => x !== id),
      [linie]: neu,
    });
    speichern(linie, neu, id);
  };

  const onDragStart = ({ active }: DragStartEvent) =>
    setZiehen({ id: String(active.id), spalten: ausgangslage });
  const onDragOver = ({ active, over }: DragOverEvent) => {
    if (!ziehen || !over) return;
    const id = String(active.id);
    const von = containerVon(id, ziehen.spalten);
    const nach = containerVon(String(over.id), ziehen.spalten);
    if (!von || !nach || von === nach) return;
    const ziel = ziehen.spalten[nach] ?? [];
    const index = ziel.indexOf(String(over.id));
    setZiehen({
      id,
      spalten: {
        ...ziehen.spalten,
        [von]: (ziehen.spalten[von] ?? []).filter((x) => x !== id),
        [nach]: [
          ...ziel.slice(0, index < 0 ? ziel.length : index),
          id,
          ...ziel.slice(index < 0 ? ziel.length : index),
        ],
      },
    });
  };
  const onDragEnd = ({ active, over }: DragEndEvent) => {
    const id = String(active.id);
    const spalten = ziehen?.spalten;
    setZiehen(null);
    if (!spalten || !over) return;
    const nach = containerVon(String(over.id), spalten);
    if (!nach) return;
    let ids = spalten[nach] ?? [];
    const von = ids.indexOf(id);
    const bis = ids.indexOf(String(over.id));
    if (von >= 0 && bis >= 0 && von !== bis) ids = arrayMove(ids, von, bis);
    setVorschau({ ...spalten, [nach]: ids });
    speichern(nach, ids, id);
  };

  const gezogen = ziehen ? karten.get(ziehen.id) : undefined;

  return (
    <section className="flex flex-col gap-4">
      <div>
        <h1 className="text-2xl font-semibold">{t("leitstand.title")}</h1>
        <p className="mt-1 text-sm text-slate-600">{t("leitstand.hinweis")}</p>
      </div>
      <ErrorBanner
        error={aendern.error ?? query.error}
        onReload={async () => {
          aendern.reset();
          await queryClient.invalidateQueries({ queryKey: ["leitstand"] });
        }}
      />
      <DndContext
        sensors={sensors}
        collisionDetection={closestCorners}
        onDragStart={onDragStart}
        onDragOver={onDragOver}
        onDragEnd={onDragEnd}
        onDragCancel={() => setZiehen(null)}
      >
        <div className="flex gap-4 overflow-x-auto pb-4">
          <Spalte
            id={POOL}
            titel={t("leitstand.nichtEingeplant")}
            ids={anzeige[POOL] ?? []}
            karten={karten}
            render={(k) => (
              <EinplanenAuswahl
                erpNr={k.auftrag.erp_nr}
                linien={stand.linien}
                disabled={aendern.isPending}
                onWahl={(linie) => einplanen(linie, k.auftrag.id)}
              />
            )}
          />
          {stand.linien.map((linie) => {
            const ids = anzeige[linie.equipment_id] ?? [];
            return (
              <Spalte
                key={linie.equipment_id}
                id={linie.equipment_id}
                titel={linie.bezeichnung}
                untertitel={linie.uns_pfad}
                aktiv={linie.aktiv}
                ids={ids}
                karten={karten}
                render={(k) => {
                  const i = (ausgangslage[linie.equipment_id] ?? []).indexOf(k.auftrag.id);
                  const n = ausgangslage[linie.equipment_id]?.length ?? 0;
                  return (
                    <div className="flex gap-1">
                      <KleinerKnopf
                        label={t("leitstand.nachVorn", { nr: k.auftrag.erp_nr })}
                        disabled={aendern.isPending || i <= 0}
                        onClick={() => verschieben(linie.equipment_id, k.auftrag.id, -1)}
                      >
                        ↑
                      </KleinerKnopf>
                      <KleinerKnopf
                        label={t("leitstand.nachHinten", { nr: k.auftrag.erp_nr })}
                        disabled={aendern.isPending || i < 0 || i >= n - 1}
                        onClick={() => verschieben(linie.equipment_id, k.auftrag.id, 1)}
                      >
                        ↓
                      </KleinerKnopf>
                      <KleinerKnopf
                        label={t("leitstand.ausplanen", { nr: k.auftrag.erp_nr })}
                        disabled={aendern.isPending}
                        onClick={() => aendern.mutate({ art: "ausplanen", id: k.auftrag.id })}
                      >
                        ✕
                      </KleinerKnopf>
                    </div>
                  );
                }}
              />
            );
          })}
        </div>
        <DragOverlay>{gezogen && <KarteInhalt karte={gezogen} angehoben />}</DragOverlay>
      </DndContext>
    </section>
  );
}

function Spalte({
  id,
  titel,
  untertitel,
  aktiv,
  ids,
  karten,
  render,
}: {
  id: string;
  titel: string;
  untertitel?: string;
  aktiv?: LeitstandLinie["aktiv"];
  ids: string[];
  karten: Map<string, LeitstandKarte>;
  render: (karte: LeitstandKarte) => ReactNode;
}) {
  const { t } = useTranslation();
  const { setNodeRef, isOver } = useDroppable({ id: `${SPALTE}${id}` });
  return (
    <Card className={`flex w-80 shrink-0 flex-col gap-2 p-3 ${id === POOL ? "bg-slate-100" : ""}`}>
      <h2 className="font-semibold">
        {titel}
        {untertitel && (
          <span className="block font-mono text-xs font-normal text-slate-500">{untertitel}</span>
        )}
      </h2>
      {aktiv && <KarteInhalt karte={aktiv} fest />}
      <SortableContext id={id} items={ids} strategy={verticalListSortingStrategy}>
        <ul
          ref={setNodeRef}
          aria-label={titel}
          className={`flex min-h-24 flex-col gap-2 rounded-lg p-1 ${isOver ? "bg-blue-50" : ""}`}
        >
          {ids.map((auftragId) => {
            const karte = karten.get(auftragId);
            return karte ? (
              <SortierbareKarte key={auftragId} karte={karte}>
                {render(karte)}
              </SortierbareKarte>
            ) : null;
          })}
          {ids.length === 0 && (
            <li className="rounded-lg border-2 border-dashed border-slate-300 p-4 text-center text-sm text-slate-500">
              {t("leitstand.hierherZiehen")}
            </li>
          )}
        </ul>
      </SortableContext>
    </Card>
  );
}

function SortierbareKarte({ karte, children }: { karte: LeitstandKarte; children: ReactNode }) {
  const { t } = useTranslation();
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: karte.auftrag.id,
  });
  return (
    <li
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={isDragging ? "opacity-40" : ""}
      aria-label={karte.auftrag.erp_nr}
    >
      <KarteInhalt
        karte={karte}
        griff={
          <button
            type="button"
            className="cursor-grab touch-none rounded px-1 text-lg leading-none text-slate-400 hover:text-slate-700"
            aria-label={t("leitstand.ziehen", { nr: karte.auftrag.erp_nr })}
            {...attributes}
            {...listeners}
          >
            ⠿
          </button>
        }
        aktionen={children}
      />
    </li>
  );
}

function zeit(iso: string, locale: string) {
  return new Intl.DateTimeFormat(locale, {
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(iso));
}

function KarteInhalt({
  karte,
  griff,
  aktionen,
  fest = false,
  angehoben = false,
}: {
  karte: LeitstandKarte;
  griff?: ReactNode;
  aktionen?: ReactNode;
  /** Laufender Auftrag: fest vorn, nicht verschiebbar. */
  fest?: boolean;
  angehoben?: boolean;
}) {
  const { t, i18n } = useTranslation();
  const { auftrag: a } = karte;
  const eingeplant = a.equipment_id !== null;
  const rahmen = karte.gefaehrdet
    ? "border-red-400"
    : fest
      ? "border-emerald-400"
      : "border-slate-200";
  return (
    <div
      className={`flex flex-col gap-1 rounded-lg border-2 bg-white p-3 text-sm ${rahmen} ${
        angehoben ? "shadow-xl" : "shadow-sm"
      }`}
    >
      <div className="flex items-center gap-2">
        {griff}
        <span className="font-mono font-semibold">{a.erp_nr}</span>
        <span className="ml-auto">
          <Badge tone={STATUS_TONE[a.status]}>{t(`auftraege.status.${a.status}`)}</Badge>
        </span>
      </div>
      <p className="font-medium">{a.material_bezeichnung}</p>
      <p className="text-slate-600">
        {fest
          ? `${formatMenge(karte.istmenge, i18n.language)} / ${formatMenge(a.sollmenge, i18n.language)} ${a.einheit}`
          : `${formatMenge(a.sollmenge, i18n.language)} ${a.einheit}`}
        {" · "}
        {a.termin
          ? t("leitstand.termin", { termin: formatTermin(a.termin, i18n.language) })
          : t("leitstand.ohneTermin")}
      </p>
      {eingeplant && (
        <p
          className={`text-xs font-medium ${
            karte.gefaehrdet
              ? "text-red-700"
              : karte.terminiert
                ? "text-emerald-800"
                : "text-slate-500"
          }`}
        >
          {karte.terminiert && karte.plan_start && karte.plan_ende
            ? `${karte.gefaehrdet ? "● " + t("leitstand.gefaehrdet") : "● " + t("leitstand.imPlan")} · ${t(
                "leitstand.planZeit",
                {
                  start: zeit(karte.plan_start, i18n.language),
                  ende: zeit(karte.plan_ende, i18n.language),
                },
              )}`
            : t("leitstand.nichtTerminiert")}
        </p>
      )}
      {aktionen && <div className="mt-1 flex justify-end">{aktionen}</div>}
    </div>
  );
}

function KleinerKnopf({
  label,
  children,
  ...props
}: {
  label: string;
  children: ReactNode;
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <Button className="px-2 py-1" aria-label={label} title={label} {...props}>
      {children}
    </Button>
  );
}

function EinplanenAuswahl({
  erpNr,
  linien,
  disabled,
  onWahl,
}: {
  erpNr: string;
  linien: LeitstandLinie[];
  disabled: boolean;
  onWahl: (linie: string) => void;
}) {
  const { t } = useTranslation();
  return (
    <select
      className={`${inputClass} py-1`}
      aria-label={t("leitstand.einplanenNr", { nr: erpNr })}
      value=""
      disabled={disabled}
      onChange={(e) => e.target.value && onWahl(e.target.value)}
    >
      <option value="">{t("leitstand.einplanenAuf")}</option>
      {linien.map((l) => (
        <option key={l.equipment_id} value={l.equipment_id}>
          {l.bezeichnung}
        </option>
      ))}
    </select>
  );
}
