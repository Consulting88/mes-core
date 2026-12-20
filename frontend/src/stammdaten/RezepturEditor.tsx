// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useFieldArray, useForm, type Control, type UseFormRegister } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { useApi } from "../api/client";
import { DECIMAL, eingabeZahl, normalizeDecimal } from "../api/forms";
import type { Rezeptur, RezepturInhalt } from "../api/types";
import { useCan } from "../auth/me";
import { Badge, Button, Card, ErrorBanner, inputClass } from "../components/ui";
import { IdealLeistung } from "./IdealLeistung";
import { STATUS_TONE, useMaterialOptions } from "./shared";

const URL = "/api/v1/rezepturen";

const decimal = z.string().trim().regex(DECIMAL, "Zahl, z. B. 12,5");
const optionalDecimal = z.union([decimal, z.literal("")]);

const schema = z.object({
  schritte: z.array(
    z.object({
      bezeichnung: z.string().trim().min(1, "Pflichtfeld"),
      anweisung: z.string(),
      quittierpflicht: z.boolean(),
      sollparameter: z.array(
        z.object({
          name: z.string().trim().min(1, "Pflichtfeld"),
          sollwert: decimal,
          einheit: z.string().trim().min(1, "Pflichtfeld"),
          toleranz_min: optionalDecimal,
          toleranz_max: optionalDecimal,
          quelle: z
            .string()
            .trim()
            .regex(
              /^([a-z0-9][a-z0-9_-]*(\/[a-z0-9][a-z0-9_-]*)+)?$/,
              "Tag-Pfad, z. B. werk1/linie1/waage1/gewicht",
            ),
        }),
      ),
    }),
  ),
  stueckliste: z.array(
    z.object({
      material_id: z.string().min(1, "Material wählen"),
      rolle: z.enum(["verbrauch", "erzeugnis"]),
      menge: decimal,
      schritt: z.string(),
    }),
  ),
});
type FormValues = z.infer<typeof schema>;

function toForm(inhalt: RezepturInhalt): FormValues {
  return {
    schritte: (inhalt.schritte ?? []).map((s) => ({
      bezeichnung: s.bezeichnung,
      anweisung: s.anweisung,
      quittierpflicht: s.quittierpflicht,
      sollparameter: (s.sollparameter ?? []).map((p) => ({
        name: p.name,
        sollwert: eingabeZahl(p.sollwert),
        einheit: p.einheit,
        toleranz_min: eingabeZahl(p.toleranz_min ?? ""),
        toleranz_max: eingabeZahl(p.toleranz_max ?? ""),
        quelle: p.quelle ?? "",
      })),
    })),
    stueckliste: (inhalt.stueckliste ?? []).map((p) => ({
      material_id: p.material_id,
      rolle: p.rolle,
      menge: eingabeZahl(p.menge),
      schritt: p.schritt == null ? "" : String(p.schritt),
    })),
  };
}

function fromForm(values: FormValues) {
  const dec = (v: string) => (v === "" ? null : normalizeDecimal(v));
  return {
    schritte: values.schritte.map((s) => ({
      ...s,
      sollparameter: s.sollparameter.map((p) => ({
        name: p.name,
        einheit: p.einheit,
        sollwert: normalizeDecimal(p.sollwert),
        toleranz_min: dec(p.toleranz_min),
        toleranz_max: dec(p.toleranz_max),
        quelle: p.quelle === "" ? null : p.quelle,
      })),
    })),
    stueckliste: values.stueckliste.map((p) => ({
      material_id: p.material_id,
      rolle: p.rolle,
      menge: normalizeDecimal(p.menge),
      schritt: p.schritt === "" ? null : Number(p.schritt),
    })),
  };
}

export function RezepturEditor({ id, onSelect }: { id: string; onSelect: (id: string) => void }) {
  const api = useApi();
  const query = useQuery({
    queryKey: ["rezepturen", id],
    queryFn: () => api.get<Rezeptur>(`${URL}/${id}`),
  });
  if (query.error) return <ErrorBanner error={query.error} />;
  if (!query.data) return null;
  // key: Formular neu aufbauen, sobald eine neue Version vom Server kommt.
  return <Editor key={query.data.version} rezeptur={query.data} onSelect={onSelect} />;
}

function Editor({ rezeptur, onSelect }: { rezeptur: Rezeptur; onSelect: (id: string) => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const canEdit = useCan("stammdaten.pflegen");
  const canRelease = useCan("rezeptur.freigeben");
  const editable = canEdit && rezeptur.status === "entwurf";
  const materials = useMaterialOptions();

  const form = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: toForm(rezeptur.inhalt),
    disabled: !editable,
  });
  const schritte = useFieldArray({ control: form.control, name: "schritte" });
  const stueckliste = useFieldArray({ control: form.control, name: "stueckliste" });

  const refresh = async (next?: Rezeptur) => {
    await queryClient.invalidateQueries({ queryKey: ["rezepturen"] });
    if (next && next.id !== rezeptur.id) onSelect(next.id);
  };

  const save = useMutation({
    mutationFn: (values: FormValues) =>
      api.put<Rezeptur>(`${URL}/${rezeptur.id}/inhalt`, fromForm(values), rezeptur.version),
    onSuccess: (next) => refresh(next),
  });
  const action = useMutation({
    mutationFn: (kind: "freigeben" | "archivieren" | "neue-version") =>
      kind === "neue-version"
        ? api.post<Rezeptur>(`${URL}/${rezeptur.id}/neue-version`)
        : api.post<Rezeptur>(`${URL}/${rezeptur.id}/${kind}`, undefined, rezeptur.version),
    onSuccess: (next) => refresh(next),
  });

  const dirty = form.formState.isDirty;
  const { errors } = form.formState;

  return (
    <Card className="flex flex-col">
      <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 p-5">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            {rezeptur.material_nummer} · {rezeptur.material_bezeichnung}
          </p>
          <h2 className="text-xl font-bold">
            {rezeptur.bezeichnung} ·{" "}
            {t("stammdaten.rezepturen.version", { nr: rezeptur.version_nr })}
          </h2>
        </div>
        <Badge tone={STATUS_TONE[rezeptur.status]}>
          {t(`stammdaten.rezepturen.status.${rezeptur.status}`)}
        </Badge>
        <span className="ml-auto flex gap-2">
          {editable && (
            <Button
              variant="primary"
              disabled={!dirty || save.isPending}
              onClick={(event) =>
                void form.handleSubmit((v) => {
                  save.mutate(v);
                })(event)
              }
            >
              {t("common.speichern")}
            </Button>
          )}
          {canRelease && rezeptur.status === "entwurf" && (
            <Button
              variant="ok"
              disabled={dirty || action.isPending}
              title={dirty ? t("stammdaten.rezepturen.erstSpeichern") : undefined}
              onClick={() => action.mutate("freigeben")}
            >
              {t("stammdaten.rezepturen.freigeben")}
            </Button>
          )}
          {canRelease && rezeptur.status === "freigegeben" && (
            <Button variant="warn" onClick={() => action.mutate("archivieren")}>
              {t("stammdaten.rezepturen.archivieren")}
            </Button>
          )}
          {canEdit && rezeptur.status !== "entwurf" && (
            <Button onClick={() => action.mutate("neue-version")}>
              {t("stammdaten.rezepturen.neueVersion")}
            </Button>
          )}
        </span>
      </div>

      <div className="flex flex-col gap-2 p-5">
        <ErrorBanner error={save.error ?? action.error} onReload={() => refresh()} />
        {!editable && rezeptur.status !== "entwurf" && (
          <p className="rounded-lg bg-slate-50 p-3 text-sm text-slate-600">
            {t("stammdaten.rezepturen.schreibgeschuetzt")}
          </p>
        )}

        <IdealLeistung
          key={rezeptur.version}
          rezeptur={rezeptur}
          editable={editable}
          onSaved={(next) => refresh(next)}
        />

        <h3 className="mt-2 font-semibold">{t("stammdaten.rezepturen.schritte")}</h3>
        <ol className="flex flex-col gap-3">
          {schritte.fields.map((field, index) => (
            <li key={field.id} className="rounded-lg border border-slate-200 p-3">
              <div className="flex items-center gap-2">
                <span className="grid h-7 w-7 place-items-center rounded-full bg-slate-200 text-xs font-bold">
                  {index + 1}
                </span>
                <input
                  aria-label={t("stammdaten.rezepturen.schrittBezeichnung", { nr: index + 1 })}
                  className={`${inputClass} flex-1 font-semibold`}
                  {...form.register(`schritte.${index}.bezeichnung`)}
                />
                <label className="flex items-center gap-1 text-xs">
                  <input type="checkbox" {...form.register(`schritte.${index}.quittierpflicht`)} />
                  {t("stammdaten.rezepturen.quittierpflicht")}
                </label>
                {editable && (
                  <>
                    <Button disabled={index === 0} onClick={() => schritte.move(index, index - 1)}>
                      ↑
                    </Button>
                    <Button
                      disabled={index === schritte.fields.length - 1}
                      onClick={() => schritte.move(index, index + 1)}
                    >
                      ↓
                    </Button>
                    <Button variant="danger" onClick={() => schritte.remove(index)}>
                      ✕
                    </Button>
                  </>
                )}
              </div>
              <FieldMessage message={errors.schritte?.[index]?.bezeichnung?.message} />

              <textarea
                rows={2}
                placeholder={t("stammdaten.rezepturen.anweisung")}
                className={`${inputClass} mt-2 w-full`}
                {...form.register(`schritte.${index}.anweisung`)}
              />
              <Sollparameter
                control={form.control}
                register={form.register}
                index={index}
                editable={editable}
              />
            </li>
          ))}
        </ol>
        {editable && (
          <Button
            className="self-start"
            onClick={() =>
              schritte.append({
                bezeichnung: "",
                anweisung: "",
                quittierpflicht: false,
                sollparameter: [],
              })
            }
          >
            + {t("stammdaten.rezepturen.schrittHinzufuegen")}
          </Button>
        )}

        <h3 className="mt-4 font-semibold">{t("stammdaten.rezepturen.stueckliste")}</h3>
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="py-2">{t("stammdaten.rezepturen.material")}</th>
              <th className="py-2">{t("stammdaten.rezepturen.rolle")}</th>
              <th className="py-2">{t("stammdaten.rezepturen.schritt")}</th>
              <th className="py-2">{t("stammdaten.rezepturen.menge")}</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {stueckliste.fields.map((field, index) => (
              <tr key={field.id}>
                <td className="py-1 pr-2">
                  <select
                    aria-label={t("stammdaten.rezepturen.material")}
                    className={`${inputClass} w-full`}
                    {...form.register(`stueckliste.${index}.material_id`)}
                  >
                    <option value="">{t("common.bitteWaehlen")}</option>
                    {materials.data?.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.nummer} · {m.bezeichnung}
                      </option>
                    ))}
                  </select>
                </td>
                <td className="py-1 pr-2">
                  <select className={inputClass} {...form.register(`stueckliste.${index}.rolle`)}>
                    <option value="verbrauch">{t("stammdaten.rezepturen.verbrauch")}</option>
                    <option value="erzeugnis">{t("stammdaten.rezepturen.erzeugnis")}</option>
                  </select>
                </td>
                <td className="py-1 pr-2">
                  <select className={inputClass} {...form.register(`stueckliste.${index}.schritt`)}>
                    <option value="">–</option>
                    {schritte.fields.map((s, i) => (
                      <option key={s.id} value={String(i + 1)}>
                        {i + 1}
                      </option>
                    ))}
                  </select>
                </td>
                <td className="py-1 pr-2">
                  <input
                    aria-label={t("stammdaten.rezepturen.menge")}
                    className={`${inputClass} w-28 text-right`}
                    {...form.register(`stueckliste.${index}.menge`)}
                  />
                  <FieldMessage message={errors.stueckliste?.[index]?.menge?.message} />
                </td>
                <td className="py-1 text-right">
                  {editable && (
                    <Button variant="danger" onClick={() => stueckliste.remove(index)}>
                      ✕
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {editable && (
          <Button
            className="self-start"
            onClick={() =>
              stueckliste.append({ material_id: "", rolle: "verbrauch", menge: "", schritt: "" })
            }
          >
            + {t("stammdaten.rezepturen.positionHinzufuegen")}
          </Button>
        )}
      </div>
    </Card>
  );
}

function FieldMessage({ message }: { message: string | undefined }) {
  if (!message) return null;
  return (
    <p role="alert" className="mt-1 text-xs text-red-700">
      {message}
    </p>
  );
}

function Sollparameter({
  control,
  register,
  index,
  editable,
}: {
  control: Control<FormValues>;
  register: UseFormRegister<FormValues>;
  index: number;
  editable: boolean;
}) {
  const { t } = useTranslation();
  const params = useFieldArray({ control, name: `schritte.${index}.sollparameter` });
  return (
    <div className="mt-2 flex flex-col gap-1">
      {params.fields.map((field, p) => (
        <div key={field.id} className="flex flex-wrap items-center gap-2 text-xs">
          <input
            aria-label={t("stammdaten.rezepturen.parameterName")}
            placeholder={t("stammdaten.rezepturen.parameterName")}
            className={`${inputClass} w-32`}
            {...register(`schritte.${index}.sollparameter.${p}.name`)}
          />
          <input
            aria-label={t("stammdaten.rezepturen.sollwert")}
            placeholder={t("stammdaten.rezepturen.sollwert")}
            className={`${inputClass} w-24 text-right`}
            {...register(`schritte.${index}.sollparameter.${p}.sollwert`)}
          />
          <input
            aria-label={t("stammdaten.rezepturen.einheit")}
            placeholder={t("stammdaten.rezepturen.einheit")}
            className={`${inputClass} w-20`}
            {...register(`schritte.${index}.sollparameter.${p}.einheit`)}
          />
          <span className="text-slate-500">{t("stammdaten.rezepturen.toleranz")}</span>
          <input
            aria-label={t("stammdaten.rezepturen.min")}
            placeholder={t("stammdaten.rezepturen.min")}
            className={`${inputClass} w-20 text-right`}
            {...register(`schritte.${index}.sollparameter.${p}.toleranz_min`)}
          />
          <input
            aria-label={t("stammdaten.rezepturen.max")}
            placeholder={t("stammdaten.rezepturen.max")}
            className={`${inputClass} w-20 text-right`}
            {...register(`schritte.${index}.sollparameter.${p}.toleranz_max`)}
          />
          <input
            aria-label={t("stammdaten.rezepturen.quelle")}
            placeholder={t("stammdaten.rezepturen.quelle")}
            title={t("stammdaten.rezepturen.quelleHinweis")}
            className={`${inputClass} w-72 font-mono`}
            {...register(`schritte.${index}.sollparameter.${p}.quelle`)}
          />
          {editable && (
            <Button variant="danger" onClick={() => params.remove(p)}>
              ✕
            </Button>
          )}
        </div>
      ))}
      {editable && (
        <Button
          className="self-start text-xs"
          onClick={() =>
            params.append({
              name: "",
              sollwert: "",
              einheit: "",
              toleranz_min: "",
              toleranz_max: "",
              quelle: "",
            })
          }
        >
          + {t("stammdaten.rezepturen.parameterHinzufuegen")}
        </Button>
      )}
    </div>
  );
}
