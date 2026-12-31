// The windows for adding, changing and deleting records on the dashboard, and the pieces the Homes page shares with them.
import { Children, cloneElement, useEffect, useId, useMemo, useRef, useState } from "react";
import { addLead, addVisit, deleteLead, deleteVisit, getHomes, getLeads, saveBuyerDetails, saveLead, updateVisit } from "../lib/api";
import { formatPrice } from "../lib/format";

export const LEAD_STATUSES = [
  ["new", "New"],
  ["contacted", "Contacted"],
  ["in_progress", "In progress"],
  ["closed", "Closed"],
];
export const CITIES = ["Pune", "Bengaluru", "Hyderabad", "Mumbai", "Noida"];
const VISIT_STATUSES = [
  ["requested", "Requested"],
  ["confirmed", "Confirmed"],
  ["done", "Done"],
  ["cancelled", "Cancelled"],
];
const SLOTS = [
  ["morning", "Morning"],
  ["afternoon", "Afternoon"],
  ["evening", "Evening"],
];
const MAX_VISIT_DAYS = 60;
const LAKH = 100_000;
const NOTICE_MS = 4000;

// ---------------------------------------------------------------- shared pieces

export const fieldClass =
  "w-full rounded-[10px] border border-line bg-white px-3 py-2 text-base font-normal text-ink focus:border-blueprint disabled:bg-concrete disabled:text-muted";
export const smallButton = "rounded-full border border-line bg-white px-3 py-1 text-xs font-medium hover:bg-concrete disabled:text-muted";
export const addButton = "rounded-full bg-blueprint px-4 py-1.5 text-sm font-medium text-white hover:bg-blueprint-deep";

// A labelled control. The first child is the control; its name is the label alone, and the hint is read after it.
export function Field({ label, hint, className = "", children }) {
  const id = useId();
  const [control, ...others] = Children.toArray(children);
  return (
    <div className={`flex flex-col gap-1 text-sm ${className}`}>
      <label htmlFor={id} className="font-medium text-ink-soft">
        {label}
      </label>
      {cloneElement(control, { id, "aria-describedby": hint ? `${id}-hint` : undefined })}
      {others}
      {hint && (
        <span id={`${id}-hint`} className="text-xs text-muted">
          {hint}
        </span>
      )}
    </div>
  );
}

export function Options({ options }) {
  return options.map(([value, name]) => (
    <option key={value} value={value}>
      {name}
    </option>
  ));
}

// A modal window. Esc and Cancel close it without saving.
export function RecordDialog({ title, note, wide = false, onClose, children }) {
  const ref = useRef(null);
  const headingId = useId();
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-labelledby={headingId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      className="m-auto max-h-[calc(100dvh-2rem)] overflow-y-auto rounded-[22px] border border-line bg-white p-6 text-ink backdrop:bg-night/60"
      style={{ width: `min(${wide ? 720 : 520}px, calc(100vw - 2rem))` }}
    >
      <h3 id={headingId} className="text-xl font-medium tracking-[-0.02em]">
        {title}
      </h3>
      {note && <p className="mt-1 text-sm text-muted">{note}</p>}
      {children}
    </dialog>
  );
}

// Runs a change, and keeps the window open with the reason when it can't be saved.
export function useSave(work, onDone) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState(null);

  async function save(event) {
    event?.preventDefault();
    setBusy(true);
    setProblem(null);
    try {
      onDone(await work());
    } catch (error) {
      setProblem(error.status ? error.message : "The LeadOps server can't be reached, so nothing was changed. Try again.");
      setBusy(false);
    }
  }
  return { busy, problem, save };
}

export function DialogButtons({ busy, problem, saveText, savingText = "Saving...", danger = false, disabled = false, onClose }) {
  return (
    <div className="mt-5">
      {problem && (
        <p role="alert" className="mb-3 text-sm font-medium text-alert">
          {problem}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onClose} className="rounded-full border border-line px-4 py-2 text-sm hover:bg-concrete">
          Cancel
        </button>
        <button
          type="submit"
          disabled={busy || disabled}
          className={`rounded-full px-5 py-2 text-sm font-medium disabled:opacity-60 ${
            danger ? "bg-alert text-white" : "bg-marigold text-night hover:bg-marigold-deep"
          }`}
        >
          {busy ? savingText : saveText}
        </button>
      </div>
    </div>
  );
}

// "Enquiry saved", for a few seconds, also read out by screen readers.
export function Notice({ notice, onClear }) {
  useEffect(() => {
    if (!notice) return undefined;
    const timer = setTimeout(onClear, NOTICE_MS);
    return () => clearTimeout(timer);
  }, [notice, onClear]);
  return (
    <div role="status" aria-live="polite" className="fixed bottom-4 left-4 z-20">
      {notice && <p className="rounded-full bg-night px-5 py-2.5 text-sm font-medium text-white shadow-2xl shadow-ink/30">{notice}</p>}
    </div>
  );
}

// Every row of a long table, a page at a time: a page as tall as its data would bury the panels below it.
export function usePages(items, first, step, resetKey) {
  const [shown, setShown] = useState({ key: resetKey, count: first });
  const count = shown.key === resetKey ? shown.count : first; // a new filter starts again from the top
  return {
    rows: items.slice(0, count),
    hidden: Math.max(0, items.length - count),
    more: () => setShown({ key: resetKey, count: count + step }),
    fewer: count > first ? () => setShown({ key: resetKey, count: first }) : null,
  };
}

export function PageButtons({ pages, step, noun, children }) {
  if (!pages.hidden && !pages.fewer && !children) return null;
  return (
    <div className="flex flex-wrap items-center gap-2 border-t border-line px-4 py-3 text-sm">
      {pages.hidden > 0 && (
        <button type="button" onClick={pages.more} className="rounded-full border border-line px-4 py-1.5 font-medium hover:bg-concrete">
          Show {Math.min(step, pages.hidden)} more
        </button>
      )}
      {pages.fewer && (
        <button type="button" onClick={pages.fewer} className="rounded-full border border-line px-4 py-1.5 font-medium hover:bg-concrete">
          Show fewer
        </button>
      )}
      {children}
      {pages.hidden > 0 && (
        <span className="text-muted">
          {pages.hidden} more {noun}
        </span>
      )}
    </div>
  );
}

// The homes on the site, for the lists to choose from. `keep` is a home that may have been taken off the site since.
function useHomes() {
  const [homes, setHomes] = useState([]);
  useEffect(() => {
    let cancelled = false;
    getHomes().then(
      (items) => !cancelled && setHomes(items),
      () => {},
    );
    return () => {
      cancelled = true;
    };
  }, []);
  return homes;
}

function HomeSelect({ homes, keep, none, ...rest }) {
  return (
    <select className={fieldClass} {...rest}>
      {none !== undefined && <option value="">{none}</option>}
      {keep && !homes.some((home) => home.id === keep) && <option value={keep}>{keep}</option>}
      {homes.map((home) => (
        <option key={home.id} value={home.id}>
          {home.project}, {home.locality} ({home.id})
        </option>
      ))}
    </select>
  );
}

// Only what differs from the record, so two people editing different fields don't undo each other's work.
function changesOnly(fields, before) {
  return Object.fromEntries(Object.entries(fields).filter(([key, value]) => (before[key] ?? null) !== (value ?? null)));
}

// ---------------------------------------------------------------- an enquiry

function LeadForm({ lead, visitorId, onDone, onClose }) {
  const homes = useHomes();
  const [fields, setFields] = useState({
    name: lead?.name ?? "",
    phone: lead?.phone ?? "",
    email: lead?.email ?? "",
    listing_id: lead?.listing_id ?? "",
    message: lead?.message ?? "",
    status: lead?.status ?? "new",
  });
  const [consent, setConsent] = useState(false);
  const set = (key) => (event) => setFields((current) => ({ ...current, [key]: event.target.value }));

  const { busy, problem, save } = useSave(
    () => {
      const clean = {
        name: fields.name.trim(),
        phone: fields.phone.trim(),
        email: fields.email.trim() || null,
        listing_id: fields.listing_id || null,
        message: fields.message.trim() || null,
        status: fields.status,
      };
      return lead ? saveLead(lead.id, changesOnly(clean, lead)) : addLead({ ...clean, consent, visitor_id: visitorId ?? null });
    },
    () => onDone(lead ? "Enquiry saved" : "Enquiry added"),
  );

  return (
    <RecordDialog
      title={lead ? `Edit ${lead.name}'s enquiry` : "Add an enquiry"}
      note={lead ? undefined : visitorId ? "It joins this visitor's record." : "For someone who walked in, phoned or was referred."}
      onClose={onClose}
    >
      <form onSubmit={save} className="mt-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name">
            <input required autoFocus maxLength={100} value={fields.name} onChange={set("name")} className={fieldClass} />
          </Field>
          <Field label="Mobile number">
            <input required type="tel" inputMode="tel" maxLength={32} value={fields.phone} onChange={set("phone")} className={fieldClass} />
          </Field>
          <Field label="Email (optional)">
            <input type="email" maxLength={200} value={fields.email} onChange={set("email")} className={fieldClass} />
          </Field>
          <Field label="Home">
            <HomeSelect homes={homes} keep={lead?.listing_id} none="No particular home" value={fields.listing_id} onChange={set("listing_id")} />
          </Field>
          <Field label="Status" className="sm:col-span-2">
            <select value={fields.status} onChange={set("status")} className={fieldClass}>
              <Options options={LEAD_STATUSES} />
            </select>
          </Field>
          <Field label="Message or note" className="sm:col-span-2">
            <textarea rows={3} maxLength={2000} value={fields.message} onChange={set("message")} className={fieldClass} />
          </Field>
        </div>
        {!lead && (
          <label className="mt-3 flex items-start gap-2 text-sm text-ink-soft">
            <input required type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} className="mt-1 accent-blueprint" />
            The buyer agreed to be contacted about this (DPDP Act 2023).
          </label>
        )}
        {lead?.phone_verified && (
          <p className="mt-3 text-xs text-muted">This number passed the demo phone check (no SMS was sent). A different number will have to pass it again.</p>
        )}
        <DialogButtons busy={busy} problem={problem} saveText={lead ? "Save changes" : "Add the enquiry"} onClose={onClose} />
      </form>
    </RecordDialog>
  );
}

// ---------------------------------------------------------------- a site visit

function isoDay(offset) {
  const day = new Date();
  day.setDate(day.getDate() + offset);
  return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}`;
}

// The buyers a visit can be booked for: the latest enquiry with a real number from each.
function useBuyers(wanted) {
  const [buyers, setBuyers] = useState(null);
  useEffect(() => {
    if (!wanted) return undefined;
    let cancelled = false;
    getLeads({ limit: 500 }).then(
      (leads) => {
        if (cancelled) return;
        const reachable = leads.filter((lead) => !["Bot", "Junk"].includes(lead.label) && lead.checks.some((check) => check.check === "phone" && check.ok));
        setBuyers([...new Map([...reachable].reverse().map((lead) => [lead.visitor_id, lead])).values()].reverse());
      },
      () => !cancelled && setBuyers([]),
    );
    return () => {
      cancelled = true;
    };
  }, [wanted]);
  return buyers;
}

function VisitForm({ visit, visitorId, listingId, onDone, onClose }) {
  const homes = useHomes();
  const choosesBuyer = !visit && !visitorId;
  const buyers = useBuyers(choosesBuyer);
  const [fields, setFields] = useState({
    buyer: visitorId ?? "",
    listing_id: visit?.listing_id ?? listingId ?? "",
    day: visit?.day ?? isoDay(1),
    slot: visit?.slot ?? "morning",
    status: visit?.status ?? "requested",
  });
  const set = (key) => (event) => setFields((current) => ({ ...current, [key]: event.target.value }));

  function chooseBuyer(event) {
    const buyer = buyers.find((lead) => lead.visitor_id === event.target.value);
    setFields((current) => ({ ...current, buyer: event.target.value, listing_id: current.listing_id || buyer?.listing_id || "" }));
  }

  const { busy, problem, save } = useSave(
    () => {
      const { buyer, status, ...rest } = fields;
      return visit ? updateVisit(visit.id, changesOnly({ ...rest, status }, visit)) : addVisit({ ...rest, visitor_id: buyer });
    },
    () => onDone(visit ? "Site visit saved" : "Site visit added"),
  );

  return (
    <RecordDialog title={visit ? `Edit ${visit.name ?? "the"}${visit.name ? "'s" : ""} site visit` : "Add a site visit"} onClose={onClose}>
      <form onSubmit={save} className="mt-4">
        <div className="grid gap-3 sm:grid-cols-2">
          {choosesBuyer && (
            <Field
              label="Buyer"
              className="sm:col-span-2"
              hint={buyers?.length === 0 ? "Nobody has left a real number yet. Add an enquiry first." : "Buyers with a real mobile number."}
            >
              <select required value={fields.buyer} onChange={chooseBuyer} className={fieldClass}>
                <option value="">{buyers ? "Choose a buyer" : "Loading buyers..."}</option>
                {(buyers ?? []).map((lead) => (
                  <option key={lead.visitor_id} value={lead.visitor_id}>
                    {lead.name}, {lead.phone}
                    {lead.label ? ` (${lead.label})` : ""}
                  </option>
                ))}
              </select>
            </Field>
          )}
          <Field label="Home" className="sm:col-span-2">
            <HomeSelect required homes={homes} keep={visit?.listing_id} none="Choose a home" value={fields.listing_id} onChange={set("listing_id")} />
          </Field>
          <Field label="Day">
            <input
              required
              type="date"
              min={visit ? isoDay(-MAX_VISIT_DAYS) : isoDay(0)}
              max={isoDay(MAX_VISIT_DAYS)}
              value={fields.day}
              onChange={set("day")}
              className={fieldClass}
            />
          </Field>
          <Field label="Time">
            <select value={fields.slot} onChange={set("slot")} className={fieldClass}>
              <Options options={SLOTS} />
            </select>
          </Field>
          {visit && (
            <Field label="Status" className="sm:col-span-2">
              <select value={fields.status} onChange={set("status")} className={fieldClass}>
                <Options options={VISIT_STATUSES} />
              </select>
            </Field>
          )}
        </div>
        <DialogButtons busy={busy} problem={problem} saveText={visit ? "Save changes" : "Add the visit"} onClose={onClose} />
      </form>
    </RecordDialog>
  );
}

// ---------------------------------------------------------------- what is known about a buyer

const inLakh = (rupees) => (rupees ? String(rupees / LAKH) : "");
const inRupees = (lakh) => (String(lakh).trim() === "" ? null : Math.round(Number(lakh) * LAKH));

function BuyerForm({ visitor, onDone, onClose }) {
  const homes = useHomes();
  const profile = visitor.profile;
  const [fields, setFields] = useState({
    city: profile.city ?? "",
    locality: profile.locality ?? "",
    bhk: profile.bhk ?? "",
    low: inLakh(profile.budget_min),
    high: inLakh(profile.budget_max),
    months: profile.timeline_months ?? "",
    loan: profile.loan_needed === true ? "yes" : profile.loan_needed === false ? "no" : "",
    purpose: profile.purpose ?? "",
    language: profile.language ?? "",
  });
  const set = (key) => (event) => setFields((current) => ({ ...current, [key]: event.target.value }));
  const areas = useMemo(
    () => [...new Set(homes.filter((home) => !fields.city || home.city === fields.city).map((home) => home.locality))].sort(),
    [homes, fields.city],
  );

  function chooseCity(event) {
    const city = event.target.value;
    const staysPut = homes.some((home) => home.city === city && home.locality === fields.locality);
    setFields((current) => ({ ...current, city, locality: staysPut ? current.locality : "" }));
  }

  function chooseArea(event) {
    const locality = event.target.value;
    const city = homes.find((home) => home.locality === locality)?.city;
    setFields((current) => ({ ...current, locality, city: city ?? current.city }));
  }

  const { busy, problem, save } = useSave(
    () =>
      saveBuyerDetails(
        visitor.id,
        changesOnly(
          {
            city: fields.city || null,
            locality: fields.locality || null,
            bhk: fields.bhk === "" ? null : Number(fields.bhk),
            budget_min: inRupees(fields.low),
            budget_max: inRupees(fields.high),
            timeline_months: fields.months === "" ? null : Number(fields.months),
            loan_needed: fields.loan === "" ? null : fields.loan === "yes",
            purpose: fields.purpose || null,
            language: fields.language || null,
          },
          profile,
        ),
      ),
    () => onDone("Buyer details saved"),
  );
  const amount = (lakh) => (inRupees(lakh) > 0 ? formatPrice(inRupees(lakh)) : "In lakh: 90 is ₹90 L, 120 is ₹1.2 Cr");

  return (
    <RecordDialog title="Edit buyer details" note="The assistant and the intent score use these at once." onClose={onClose}>
      <form onSubmit={save} className="mt-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="City">
            <select autoFocus value={fields.city} onChange={chooseCity} className={fieldClass}>
              <option value="">Not known</option>
              <Options options={CITIES.map((city) => [city, city])} />
            </select>
          </Field>
          <Field label="Area">
            <select value={fields.locality} onChange={chooseArea} className={fieldClass}>
              <option value="">Not known</option>
              {fields.locality && !areas.includes(fields.locality) && <option value={fields.locality}>{fields.locality}</option>}
              <Options options={areas.map((area) => [area, area])} />
            </select>
          </Field>
          <Field label="Lowest budget (₹ lakh)" hint={amount(fields.low)}>
            <input type="number" min={5} max={10000} step="any" inputMode="decimal" value={fields.low} onChange={set("low")} className={fieldClass} />
          </Field>
          <Field label="Highest budget (₹ lakh)" hint={amount(fields.high)}>
            <input type="number" min={5} max={10000} step="any" inputMode="decimal" value={fields.high} onChange={set("high")} className={fieldClass} />
          </Field>
          <Field label="Bedrooms">
            <select value={fields.bhk} onChange={set("bhk")} className={fieldClass}>
              <option value="">Not known</option>
              <Options options={[1, 2, 3, 4, 5, 6].map((bhk) => [bhk, `${bhk} BHK`])} />
            </select>
          </Field>
          <Field label="Moving in within (months)">
            <input type="number" min={0} max={60} step={1} inputMode="numeric" value={fields.months} onChange={set("months")} className={fieldClass} />
          </Field>
          <Field label="Home loan">
            <select value={fields.loan} onChange={set("loan")} className={fieldClass}>
              <Options options={[["", "Not known"], ["yes", "Needs a loan"], ["no", "No loan needed"]]} />
            </select>
          </Field>
          <Field label="Purpose">
            <select value={fields.purpose} onChange={set("purpose")} className={fieldClass}>
              <Options options={[["", "Not known"], ["own_use", "To live in"], ["investment", "An investment"]]} />
            </select>
          </Field>
          <Field label="Language" className="sm:col-span-2">
            <select value={fields.language} onChange={set("language")} className={fieldClass}>
              <Options options={[["", "Not known"], ["en", "English"], ["hinglish", "Hinglish"], ["hi", "Hindi"], ["mr", "Marathi"]]} />
            </select>
          </Field>
        </div>
        <DialogButtons busy={busy} problem={problem} saveText="Save changes" onClose={onClose} />
      </form>
    </RecordDialog>
  );
}

// ---------------------------------------------------------------- deleting

// Deleting can't be undone, so it always asks once more.
export function ConfirmDelete({ title, text, saveText = "Delete permanently", savingText = "Deleting...", work, onDone, onClose }) {
  const { busy, problem, save } = useSave(work, onDone);
  return (
    <RecordDialog title={title} onClose={onClose}>
      <form onSubmit={save}>
        <p className="mt-2 text-sm text-ink-soft">{text}</p>
        <DialogButtons busy={busy} problem={problem} saveText={saveText} savingText={savingText} danger onClose={onClose} />
      </form>
    </RecordDialog>
  );
}

// ---------------------------------------------------------------- the window the dashboard asked for

// dialog: { kind: "lead" | "visit" | "buyer" | "delete-lead" | "delete-visit", ...the record }. onDone gets a sentence to show
// and, after a deletion, the API's answer.
export default function Records({ dialog, onDone, onClose }) {
  switch (dialog?.kind) {
    case "lead":
      return <LeadForm lead={dialog.lead} visitorId={dialog.visitorId} onDone={onDone} onClose={onClose} />;
    case "visit":
      return <VisitForm visit={dialog.visit} visitorId={dialog.visitorId} listingId={dialog.listingId} onDone={onDone} onClose={onClose} />;
    case "buyer":
      return <BuyerForm visitor={dialog.visitor} onDone={onDone} onClose={onClose} />;
    case "delete-lead":
      return (
        <ConfirmDelete
          title={`Delete ${dialog.lead.name}'s enquiry?`}
          text="This can't be undone. If nothing else is known about this buyer (no browsing, chat or other enquiry), their whole record goes too, with its site visits."
          work={() => deleteLead(dialog.lead.id)}
          onDone={(answer) => onDone(answer.visitor_removed ? "Enquiry and buyer deleted" : "Enquiry deleted", answer)}
          onClose={onClose}
        />
      );
    case "delete-visit":
      return (
        <ConfirmDelete
          title="Delete this site visit?"
          text={`${dialog.visit.project}, ${dialog.visit.day_text}, ${dialog.visit.slot}. This can't be undone. To keep it on record, cancel the visit instead.`}
          work={() => deleteVisit(dialog.visit.id)}
          onDone={() => onDone("Site visit deleted")}
          onClose={onClose}
        />
      );
    default:
      return null;
  }
}
