import { useEffect, useState } from "react";
import { IconClose } from "../components/icons";
import { eraseVisitor, getVisitor } from "../lib/api";
import { formatClock, formatDateTime, formatPrice } from "../lib/format";
import { describeEvent } from "./describe";
import LeadBrief, { VerdictButtons } from "./LeadBrief";
import { LEAD_STATUSES, smallButton } from "./Records";
import ScoreBreakdown from "./ScoreBreakdown";
import { addedBySales, LabelBadge, LeadChecks, shortId, SignalChips } from "./Signals";

const TIMELINE_LIMIT = 60;
const LANGUAGES = { en: "English", hinglish: "Hinglish", hi: "Hindi", mr: "Marathi" };
const STATUS_NAMES = Object.fromEntries(LEAD_STATUSES);

function Section({ title, action, children }) {
  return (
    <section className="border-t border-line pt-4">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-mono text-[12px] text-muted">{title}</h3>
        {action}
      </div>
      {children}
    </section>
  );
}

// Edit and Delete for one record in the panel.
function RecordButtons({ name, onEdit, onDelete }) {
  return (
    <span className="inline-flex shrink-0 gap-1.5">
      <button type="button" onClick={onEdit} aria-label={`Edit ${name}`} className={smallButton}>
        Edit
      </button>
      <button type="button" onClick={onDelete} aria-label={`Delete ${name}`} className={`${smallButton} text-alert`}>
        Delete
      </button>
    </span>
  );
}

function Row({ label, children }) {
  return (
    <div className="grid grid-cols-[110px_minmax(0,1fr)] gap-3 py-0.5">
      <dt className="text-muted">{label}</dt>
      <dd className="break-words">{children}</dd>
    </div>
  );
}

function budget(profile) {
  const { budget_min: low, budget_max: high } = profile;
  if (low && high) return `${formatPrice(low)} to ${formatPrice(high)}`;
  if (high) return `Under ${formatPrice(high)}`;
  if (low) return `Above ${formatPrice(low)}`;
  return null;
}

function BuyerDetails({ profile }) {
  const unknown = <span className="text-muted">Not shared yet</span>;
  const loan = profile.loan_needed === true ? "Needs a loan" : profile.loan_needed === false ? "No loan needed" : null;
  const purpose = { own_use: "To live in", investment: "An investment" }[profile.purpose] ?? null;
  return (
    <dl className="text-sm">
      <Row label="Location">{[profile.locality, profile.city].filter(Boolean).join(", ") || unknown}</Row>
      <Row label="Bedrooms">{profile.bhk ? `${profile.bhk} BHK` : unknown}</Row>
      <Row label="Budget">{budget(profile) ?? unknown}</Row>
      <Row label="Move-in">{profile.timeline_months ? `Within ${profile.timeline_months} months` : unknown}</Row>
      <Row label="Home loan">{loan ?? unknown}</Row>
      <Row label="Purpose">{purpose ?? unknown}</Row>
      <Row label="Language">{LANGUAGES[profile.language] ?? unknown}</Row>
    </dl>
  );
}

// The right to erasure (DPDP Act 2023). Deleting can't be undone, so it asks once more.
function EraseVisitor({ visitorId, onErased }) {
  const [state, setState] = useState("idle"); // idle | confirming | erasing | failed

  function erase() {
    setState("erasing");
    eraseVisitor(visitorId).then(onErased, () => setState("failed"));
  }

  if (state === "idle") {
    return (
      <button type="button" onClick={() => setState("confirming")} className="text-sm font-medium text-alert underline underline-offset-2">
        Delete this visitor&apos;s data
      </button>
    );
  }
  return (
    <div className="rounded-[14px] border border-alert/40 p-3 text-sm">
      <p>This permanently removes their visits, conversation, enquiries and site visits.</p>
      {state === "failed" && (
        <p role="alert" className="mt-1 font-medium text-alert">
          That didn&apos;t work. Try again.
        </p>
      )}
      <div className="mt-2 flex gap-2">
        <button type="button" disabled={state === "erasing"} onClick={erase} className="rounded-full bg-alert px-4 py-1.5 font-medium text-white disabled:opacity-60">
          {state === "erasing" ? "Deleting..." : "Delete permanently"}
        </button>
        <button type="button" onClick={() => setState("idle")} className="rounded-full border border-line px-4 py-1.5 hover:bg-concrete">
          Keep
        </button>
      </div>
    </div>
  );
}

const panelClass = "self-start rounded-[20px] border border-line bg-white p-5 xl:sticky xl:top-6";

export default function VisitorDetail({ visitorId, version, onOpen, onClose }) {
  const [detail, setDetail] = useState(null);
  const [failed, setFailed] = useState(false);
  const [refresh, setRefresh] = useState(0); // bumped when an action here changes what the panel shows

  useEffect(() => {
    if (!visitorId) return undefined;
    let cancelled = false;
    setFailed(false);
    getVisitor(visitorId)
      .then((data) => !cancelled && setDetail(data))
      .catch(() => !cancelled && setFailed(true));
    return () => {
      cancelled = true;
    };
  }, [visitorId, version, refresh]);

  if (!visitorId) {
    return (
      <aside className={`${panelClass} border-dashed text-sm text-muted`}>
        Select a visitor to see their pages, chat and enquiries in the order they happened.
      </aside>
    );
  }
  if (failed) {
    return (
      <aside role="alert" className={`${panelClass} text-sm`}>
        This visitor couldn&apos;t load. Check that the API is running, then select the visitor again.
      </aside>
    );
  }
  if (!detail || detail.visitor.id !== visitorId) {
    return <aside className={`${panelClass} text-sm text-muted`}>Loading the visitor...</aside>;
  }

  const { visitor, events, leads, chat, site_visits: visits = [], context, user_agent: userAgent, score_detail: scoreDetail } = detail;
  const reload = () => setRefresh((count) => count + 1);
  const byHand = addedBySales(visitor.id);
  return (
    <aside
      aria-labelledby="visitor-heading"
      className={`${panelClass} flex flex-col gap-4 xl:max-h-[calc(100dvh-3rem)] xl:overflow-y-auto`}
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 id="visitor-heading" className="flex flex-wrap items-center gap-2 text-lg font-medium tracking-[-0.02em]">
            Visitor {shortId(visitor.id)} <LabelBadge label={visitor.label} />
          </h2>
          <p className="text-sm text-muted">
            {byHand ? (
              <>Added by the sales team {formatDateTime(visitor.first_seen)}.</>
            ) : (
              <>
                First seen {formatDateTime(visitor.first_seen)}. {visitor.session_count} {visitor.session_count === 1 ? "visit" : "visits"} on{" "}
                {visitor.device}.
              </>
            )}
          </p>
        </div>
        <button type="button" onClick={onClose} className="rounded-full p-1.5 hover:bg-concrete" aria-label="Close visitor details">
          <IconClose className="size-5" />
        </button>
      </div>

      <LeadBrief detail={detail} onChanged={reload} />

      <Section title="Why this label">
        <ScoreBreakdown score={visitor.score} detail={scoreDetail} hasEnquiry={leads.length > 0} />
      </Section>

      <Section title="Signals">
        <SignalChips visitor={visitor} />
      </Section>

      <Section
        title="Buyer details"
        action={
          <button type="button" onClick={() => onOpen({ kind: "buyer", visitor })} className={smallButton}>
            Edit buyer details
          </button>
        }
      >
        <BuyerDetails profile={visitor.profile} />
      </Section>

      {visits.length > 0 && (
        <Section title="Site visits">
          <ul className="flex flex-col gap-2 text-sm">
            {visits.map((visit) => (
              <li key={visit.id} className="flex items-start justify-between gap-3">
                <span>
                  <span className="font-semibold">{visit.project}</span>, {visit.day_text}, {visit.slot}{" "}
                  <span className="text-muted">({visit.status})</span>
                </span>
                <RecordButtons
                  name={`the visit to ${visit.project}`}
                  onEdit={() => onOpen({ kind: "visit", visit })}
                  onDelete={() => onOpen({ kind: "delete-visit", visit })}
                />
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section
        title="Enquiries"
        action={
          <button type="button" onClick={() => onOpen({ kind: "lead", visitorId: visitor.id })} className={smallButton}>
            Add an enquiry
          </button>
        }
      >
        {leads.length === 0 ? (
          <p className="text-sm text-muted">No enquiry yet.</p>
        ) : (
          <ul className="flex flex-col gap-3 text-sm">
            {leads.map((lead) => (
              <li key={lead.id} className="rounded-[14px] border border-line p-3">
                <div className="flex items-start justify-between gap-3">
                  <p className="font-semibold">
                    {lead.name}, {lead.phone}
                  </p>
                  <RecordButtons
                    name={`${lead.name}'s enquiry`}
                    onEdit={() => onOpen({ kind: "lead", lead })}
                    onDelete={() => onOpen({ kind: "delete-lead", lead })}
                  />
                </div>
                <p className="text-muted">
                  {lead.listing_id ? `About ${lead.listing_id}, ` : ""}
                  {formatDateTime(lead.created_at)}
                  {lead.email ? `, ${lead.email}` : ""}
                  {lead.status !== "new" ? `, ${(STATUS_NAMES[lead.status] ?? lead.status).toLowerCase()}` : ""}
                </p>
                {lead.message && <p className="mt-1 text-ink-soft">{lead.message}</p>}
                <div className="mt-2">
                  <LeadChecks lead={lead} />
                </div>
                {leads.length > 1 && (
                  <div className="mt-2">
                    <VerdictButtons visitorId={visitor.id} leadId={lead.id} current={lead.verdict} onSaved={reload} />
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </Section>

      {chat.length > 0 && (
        <Section title="Conversation">
          <ol className="flex flex-col gap-2 text-sm">
            {chat.map((message) => (
              <li key={message.id} className={message.role === "user" ? "text-ink" : "text-ink-soft"}>
                <span className="font-semibold">{message.role === "user" ? "Visitor" : "Assistant"}: </span>
                <span className="whitespace-pre-line">{message.text}</span>
              </li>
            ))}
          </ol>
        </Section>
      )}

      <Section title="Activity, newest first">
        {events.length === 0 ? (
          <p className="text-sm text-muted">No browsing recorded for this visitor.</p>
        ) : (
          <ol className="flex flex-col gap-1.5 text-sm">
            {events.slice(0, TIMELINE_LIMIT).map((event) => (
              <li key={event.id} className="grid grid-cols-[72px_minmax(0,1fr)] gap-2">
                <time className="tabular text-muted" dateTime={event.received_at}>
                  {formatClock(event.received_at)}
                </time>
                <span className="break-words">{describeEvent(event)}</span>
              </li>
            ))}
          </ol>
        )}
        {events.length > TIMELINE_LIMIT && (
          <p className="mt-2 text-xs text-muted">
            Showing the latest {TIMELINE_LIMIT} of {events.length} events.
          </p>
        )}
      </Section>

      {!byHand && (
        <Section title="Browser">
          <dl className="text-sm">
            <Row label="IP address">{visitor.last_ip ?? "Unknown"}</Row>
            <Row label="Site">{visitor.site ?? "Unknown"}</Row>
            <Row label="Screen">{context.screen ?? "Unknown"}</Row>
            <Row label="Time zone">{context.timezone ?? "Unknown"}</Row>
            <Row label="Automated">{context.webdriver ? "Yes (webdriver is on)" : "No sign of it"}</Row>
            <Row label="User agent">
              <span className="text-xs text-ink-soft">{userAgent ?? "None sent"}</span>
            </Row>
          </dl>
        </Section>
      )}

      <Section title="Privacy">
        <EraseVisitor visitorId={visitor.id} onErased={onClose} />
      </Section>
    </aside>
  );
}
