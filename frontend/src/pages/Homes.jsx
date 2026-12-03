// The homes on the property site, for the sales team to add, change and take off the site.
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router";
import { IconEdit, IconTrash } from "../components/icons";
import PasscodeGate, { SalesHeader } from "../dashboard/PasscodeGate";
import { addButton, CITIES, ConfirmDelete, DialogButtons, Field, fieldClass, Notice, Options, RecordDialog, useSave } from "../dashboard/Records";
import { addHome, deleteHome, getHomes, saveHome } from "../lib/api";
import { formatArea, formatPrice } from "../lib/format";

const TYPES = ["Apartment", "Villa", "Row house", "Penthouse"];
const FACINGS = ["", "North", "North-east", "East", "South-east", "South", "South-west", "West", "North-west"];
const READY = "Ready to move";

const lines = (text) => text.split("\n").map((line) => line.trim()).filter(Boolean);
const words = (text) => text.split(",").map((word) => word.trim()).filter(Boolean);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// What the form holds, as the API wants it.
function asHome(fields) {
  const ready = fields.status === READY;
  return {
    project: fields.project.trim(),
    city: fields.city,
    locality: fields.locality.trim(),
    bhk: Number(fields.bhk),
    property_type: fields.property_type,
    price_inr: Math.round(Number(fields.price_inr)),
    area_sqft: Math.round(Number(fields.area_sqft)),
    status: fields.status,
    possession: ready ? "Ready" : fields.possession.trim(),
    floor: fields.floor.trim() || null,
    facing: fields.facing || null,
    amenities: words(fields.amenities),
    highlights: lines(fields.highlights),
    tags: words(fields.tags),
    description: fields.description.trim(),
  };
}

function HomeForm({ home, areas, onDone, onClose }) {
  const [fields, setFields] = useState({
    project: home?.project ?? "",
    city: home?.city ?? "Pune",
    locality: home?.locality ?? "",
    bhk: String(home?.bhk ?? 2),
    property_type: home?.property_type ?? TYPES[0],
    price_inr: String(home?.price_inr ?? ""),
    area_sqft: String(home?.area_sqft ?? ""),
    status: home?.status ?? READY,
    possession: home && home.status !== READY ? home.possession : "",
    floor: home?.floor ?? "",
    facing: home?.facing ?? "",
    amenities: (home?.amenities ?? []).join(", "),
    highlights: (home?.highlights ?? []).join("\n"),
    tags: (home?.tags ?? []).join(", "),
    description: home?.description ?? "",
  });
  const set = (key) => (event) => setFields((current) => ({ ...current, [key]: event.target.value }));
  const ready = fields.status === READY;

  const { busy, problem, save } = useSave(
    () => {
      const wanted = asHome(fields);
      if (!home) return addHome(wanted);
      delete wanted.city; // a home keeps its city: its ID starts with the city's code
      return saveHome(home.id, Object.fromEntries(Object.entries(wanted).filter(([key, value]) => !same(value, home[key] ?? null))));
    },
    (saved) => onDone(home ? `${saved.project} saved` : `${saved.project} is on the site as ${saved.id}`),
  );

  return (
    <RecordDialog
      wide
      title={home ? `Edit ${home.project}` : "Add a home"}
      note={home ? `${home.id}, in ${home.city}` : "It is on the property site, and in the assistant's answers, as soon as you save it."}
      onClose={onClose}
    >
      <form onSubmit={save} className="mt-4">
        <div className="grid gap-3 sm:grid-cols-6">
          <Field label="Project name" className="sm:col-span-3">
            <input required autoFocus maxLength={60} value={fields.project} onChange={set("project")} className={fieldClass} />
          </Field>
          <Field label="Type" className="sm:col-span-3">
            <select value={fields.property_type} onChange={set("property_type")} className={fieldClass}>
              <Options options={TYPES.map((type) => [type, type])} />
            </select>
          </Field>
          <Field label="City" className="sm:col-span-3">
            <select disabled={Boolean(home)} value={fields.city} onChange={set("city")} className={fieldClass}>
              <Options options={CITIES.map((city) => [city, city])} />
            </select>
          </Field>
          <Field label="Area of the city" className="sm:col-span-3">
            <input required maxLength={60} list="home-areas" value={fields.locality} onChange={set("locality")} className={fieldClass} />
            <datalist id="home-areas">
              {areas[fields.city]?.map((area) => (
                <option key={area} value={area} />
              ))}
            </datalist>
          </Field>
          <Field label="Bedrooms" className="sm:col-span-2">
            <select value={fields.bhk} onChange={set("bhk")} className={fieldClass}>
              <Options options={[1, 2, 3, 4, 5, 6].map((bhk) => [String(bhk), `${bhk} BHK`])} />
            </select>
          </Field>
          <Field label="Price (₹)" className="sm:col-span-2" hint={Number(fields.price_inr) > 0 ? formatPrice(Number(fields.price_inr)) : "In rupees: 9800000 is ₹98 L"}>
            <input
              required
              type="number"
              min={500_000}
              max={1_000_000_000}
              step={1}
              inputMode="numeric"
              value={fields.price_inr}
              onChange={set("price_inr")}
              className={fieldClass}
            />
          </Field>
          <Field label="Carpet area (sq ft)" className="sm:col-span-2">
            <input
              required
              type="number"
              min={100}
              max={50_000}
              step={1}
              inputMode="numeric"
              value={fields.area_sqft}
              onChange={set("area_sqft")}
              className={fieldClass}
            />
          </Field>
          <Field label="Status" className="sm:col-span-3">
            <select value={fields.status} onChange={set("status")} className={fieldClass}>
              <Options options={[READY, "Under construction"].map((status) => [status, status])} />
            </select>
          </Field>
          <Field label="Possession" className="sm:col-span-3" hint={ready ? "Ready now" : "The month, such as Jun 2028"}>
            <input required={!ready} disabled={ready} maxLength={30} value={ready ? "Ready" : fields.possession} onChange={set("possession")} className={fieldClass} />
          </Field>
          <Field label="Floor (optional)" className="sm:col-span-3">
            <input maxLength={30} placeholder="4 of 12" value={fields.floor} onChange={set("floor")} className={fieldClass} />
          </Field>
          <Field label="Facing (optional)" className="sm:col-span-3">
            <select value={fields.facing} onChange={set("facing")} className={fieldClass}>
              {fields.facing && !FACINGS.includes(fields.facing) && <option value={fields.facing}>{fields.facing}</option>}
              <Options options={FACINGS.map((facing) => [facing, facing || "Not stated"])} />
            </select>
          </Field>
          <Field label="Amenities" className="sm:col-span-6" hint="Separate them with commas">
            <input value={fields.amenities} placeholder="Gym, Swimming pool, Power backup" onChange={set("amenities")} className={fieldClass} />
          </Field>
          <Field label="Why people pick it" className="sm:col-span-6" hint="One reason per line">
            <textarea rows={3} value={fields.highlights} onChange={set("highlights")} className={fieldClass} />
          </Field>
          <Field label="About this home" className="sm:col-span-6">
            <textarea required rows={3} maxLength={1500} value={fields.description} onChange={set("description")} className={fieldClass} />
          </Field>
          <Field label="Search words (optional)" className="sm:col-span-6" hint="Separate them with commas. The assistant finds the home by them.">
            <input value={fields.tags} placeholder="family friendly, near metro" onChange={set("tags")} className={fieldClass} />
          </Field>
        </div>
        <DialogButtons busy={busy} problem={problem} saveText={home ? "Save changes" : "Add the home"} onClose={onClose} />
      </form>
    </RecordDialog>
  );
}

const th = "px-3 py-2 font-medium first:pl-4 last:pr-4";
const td = "px-3 py-2.5 first:pl-4 last:pr-4";

function HomesTable({ homes, onEdit, onRemove }) {
  const button = "rounded-full border border-line p-1.5 text-ink-soft hover:bg-concrete";
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full min-w-[760px] text-left text-sm">
        <thead className="border-b border-line text-muted">
          <tr>
            <th scope="col" className={th}>Home</th>
            <th scope="col" className={th}>Where</th>
            <th scope="col" className={th}>Size</th>
            <th scope="col" className={th}>Price</th>
            <th scope="col" className={th}>Possession</th>
            <th scope="col" className={th}><span className="sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          {homes.map((home) => (
            <tr key={home.id} className="border-b border-line/70 align-top last:border-0">
              <td className={td}>
                <Link to={`/property/${home.id}`} className="font-semibold text-blueprint hover:underline">
                  {home.project}
                </Link>
                <div className="tabular text-xs text-muted">{home.id}</div>
              </td>
              <td className={td}>
                {home.locality}
                <div className="text-xs text-muted">{home.city}</div>
              </td>
              <td className={td}>
                {home.bhk} BHK {home.property_type.toLowerCase()}
                <div className="tabular text-xs text-muted">{formatArea(home.area_sqft)}</div>
              </td>
              <td className={`${td} tabular whitespace-nowrap font-medium`}>{formatPrice(home.price_inr)}</td>
              <td className={`${td} whitespace-nowrap`}>{home.status === READY ? READY : home.possession}</td>
              <td className={`${td} whitespace-nowrap text-right`}>
                <span className="inline-flex gap-1.5">
                  <button type="button" title="Edit" aria-label={`Edit ${home.project}`} onClick={() => onEdit(home)} className={button}>
                    <IconEdit className="size-4" />
                  </button>
                  <button type="button" title="Remove" aria-label={`Remove ${home.project}`} onClick={() => onRemove(home)} className={`${button} hover:text-alert`}>
                    <IconTrash className="size-4" />
                  </button>
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function HomesPage() {
  const [homes, setHomes] = useState(null);
  const [failed, setFailed] = useState(false);
  const [city, setCity] = useState("");
  const [dialog, setDialog] = useState(null); // { kind: "home" | "remove", home }
  const [notice, setNotice] = useState(null);
  const clearNotice = useCallback(() => setNotice(null), []);

  const load = useCallback(() => {
    setFailed(false);
    return getHomes().then(setHomes, () => setFailed(true));
  }, []);
  useEffect(() => {
    document.title = "Homes | LeadOps";
    load();
  }, [load]);

  const areas = useMemo(() => {
    const found = {};
    for (const home of homes ?? []) (found[home.city] ??= new Set()).add(home.locality);
    return Object.fromEntries(Object.entries(found).map(([name, set]) => [name, [...set].sort()]));
  }, [homes]);
  const shown = (homes ?? []).filter((home) => !city || home.city === city);

  function done(text) {
    setDialog(null);
    setNotice(text);
    load();
  }

  return (
    <div className="min-h-dvh">
      <SalesHeader title="Homes" />
      <main className="mx-auto max-w-[1376px] px-4 py-6 sm:px-6">
        <section aria-labelledby="homes-heading" className="min-w-0 rounded-[20px] border border-line bg-white">
          <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-line px-4 py-3">
            <h1 id="homes-heading" className="text-lg font-medium tracking-[-0.02em]">
              Homes on the property site
            </h1>
            <p className="text-sm text-muted">{homes ? (homes.length === 1 ? "1 home" : `${homes.length} homes`) : ""}</p>
            <button type="button" onClick={() => setDialog({ kind: "home" })} className={addButton}>
              Add a home
            </button>
          </div>
          <div role="group" aria-label="Show homes in this city" className="flex flex-wrap gap-1.5 border-b border-line px-4 py-2.5">
            {["", ...CITIES].map((name) => (
              <button
                key={name}
                type="button"
                aria-pressed={city === name}
                onClick={() => setCity(name)}
                className={`rounded-full border px-3 py-1 text-sm ${city === name ? "border-night bg-night text-white" : "border-line bg-white hover:bg-concrete"}`}
              >
                {name || "All cities"}
              </button>
            ))}
          </div>
          {failed && !homes && <p className="px-4 py-6 text-sm">The homes couldn&apos;t load. Check that the API is running, then open this page again.</p>}
          {!homes && !failed && <p className="px-4 py-6 text-sm text-muted">Loading the homes...</p>}
          {homes && shown.length === 0 && <p className="px-4 py-6 text-sm text-muted">No homes {city ? `in ${city}` : "on the site"} yet.</p>}
          {shown.length > 0 && <HomesTable homes={shown} onEdit={(home) => setDialog({ kind: "home", home })} onRemove={(home) => setDialog({ kind: "remove", home })} />}
        </section>
      </main>

      {dialog?.kind === "home" && <HomeForm home={dialog.home} areas={areas} onDone={done} onClose={() => setDialog(null)} />}
      {dialog?.kind === "remove" && (
        <ConfirmDelete
          title={`Take ${dialog.home.project} off the site?`}
          text="Buyers can't find or open it any more, and the assistant stops suggesting it. Old enquiries and visits keep its name. A home with visits still to come can't be removed."
          saveText="Remove the home"
          savingText="Removing..."
          work={() => deleteHome(dialog.home.id)}
          onDone={() => done(`${dialog.home.project} removed`)}
          onClose={() => setDialog(null)}
        />
      )}
      <Notice notice={notice} onClear={clearNotice} />
    </div>
  );
}

export default function Homes() {
  return (
    <PasscodeGate>
      <HomesPage />
    </PasscodeGate>
  );
}
