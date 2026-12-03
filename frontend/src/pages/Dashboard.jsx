import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { IconEdit, IconSearch, IconTrash } from "../components/icons";
import { LABEL_INFO, LABELS } from "../dashboard/describe";
import Records, { addButton, LEAD_STATUSES, Notice, Options, PageButtons, smallButton, usePages } from "../dashboard/Records";
import { IntentMeter, LabelBadge, LeadChecks, shortId, SignalChips } from "../dashboard/Signals";
import SimulateTraffic from "../dashboard/SimulateTraffic";
import { useDashboardFeed, useFilteredVisitors } from "../dashboard/useDashboardFeed";
import VisitorDetail from "../dashboard/VisitorDetail";
import PasscodeGate, { SalesHeader } from "../dashboard/PasscodeGate";
import { clearVerdict, getLeads, saveLead, sendVerdict, updateVisit } from "../lib/api";
import { profilePhrases, timeAgo } from "../lib/format";

const STATUS = {
  connecting: { text: "Connecting...", dot: "bg-white/50" },
  live: { text: "Live", dot: "bg-[#4cc38a]" },
  offline: { text: "Offline, reconnecting...", dot: "bg-[#f07178]" },
};
const HOT_ALERT_MS = 12_000;
const VISITOR_ROWS = [15, 25]; // how many rows a table starts with, and how many more each press shows
const MAX_LIVE_VISITORS = 500; // the live list keeps no more than this; the filters reach the rest
const LEAD_ROWS = [8, 20];
const VISIT_ROWS = [6, 20];
const SEARCH_WAIT_MS = 300;

function StatTile({ label, value }) {
  return (
    <div className="rounded-[18px] border border-line bg-white px-5 py-4">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="tabular mt-1 text-3xl font-medium tracking-[-0.03em]">{value ?? "-"}</dd>
    </div>
  );
}

function Panel({ id, title, note, action, children }) {
  return (
    <section aria-labelledby={id} className="min-w-0 scroll-mt-4 rounded-[20px] border border-line bg-white">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-line px-4 py-3">
        <div className={`flex flex-wrap items-baseline gap-x-3 ${action ? "" : "flex-1 justify-between"}`}>
          <h2 id={id} className="text-lg font-medium tracking-[-0.02em]">
            {title}
          </h2>
          {note && <p className="text-sm text-muted">{note}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

// Edit and Delete at the end of a row: icons with names for screen readers and on hover.
function RowButtons({ name, onEdit, onDelete }) {
  const button = "rounded-full border border-line p-1.5 text-ink-soft hover:bg-concrete";
  return (
    <span className="inline-flex gap-1.5">
      <button type="button" onClick={onEdit} title="Edit" aria-label={`Edit ${name}`} className={button}>
        <IconEdit className="size-4" />
      </button>
      <button type="button" onClick={onDelete} title="Delete" aria-label={`Delete ${name}`} className={`${button} hover:text-alert`}>
        <IconTrash className="size-4" />
      </button>
    </span>
  );
}

const th = "px-3 py-2 font-medium first:pl-4 last:pr-4";
const td = "px-3 py-2.5 first:pl-4 last:pr-4";

// One row of filters above the table it scopes: a label (with how many visitors have it) and the sort order.
function VisitorFilters({ filter, onFilter, sort, onSort, stats }) {
  const counts = stats?.labels ?? {};
  const options = [["All", stats?.visitors], ...LABELS.map((label) => [label, counts[label] ?? 0])];
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-2.5">
      <div role="group" aria-label="Show visitors with this label" className="flex flex-wrap gap-1.5">
        {options.map(([name, count]) => {
          const selected = filter === name;
          return (
            <button
              key={name}
              type="button"
              aria-pressed={selected}
              onClick={() => onFilter(name)}
              title={name === "All" ? "Every visitor" : LABEL_INFO[name]}
              className={`rounded-full border px-3 py-1 text-sm ${
                selected ? "border-night bg-night text-white" : "border-line bg-white text-ink hover:bg-concrete"
              }`}
            >
              {name} <span className={`tabular ${selected ? "text-white/80" : "text-muted"}`}>{count ?? "-"}</span>
            </button>
          );
        })}
      </div>
      <label className="flex items-center gap-2 text-sm text-muted">
        Sort
        <select
          value={sort}
          onChange={(event) => onSort(event.target.value)}
          className="rounded-full border border-line bg-white px-3 py-1 text-ink"
        >
          <option value="recent">Latest activity</option>
          <option value="intent">Highest intent</option>
        </select>
      </label>
    </div>
  );
}

function VisitorsTable({ visitors, filter, sort, loading, failed, older, onOlder, updatedAt, selectedId, onSelect, now }) {
  const pages = usePages(visitors, ...VISITOR_ROWS, `${filter}|${sort}`);
  if (failed) {
    return <p className="px-4 py-6 text-sm">These visitors couldn&apos;t load. Check that the API is running.</p>;
  }
  if (loading) return <p className="px-4 py-6 text-sm text-muted">Loading visitors...</p>;
  if (visitors.length === 0 && filter !== "All") {
    return <p className="px-4 py-6 text-sm text-muted">No visitors labelled {filter} yet.</p>;
  }
  if (visitors.length === 0) {
    return (
      <div className="px-4 py-10 text-center text-sm">
        <p className="font-medium">No visitors yet.</p>
        <p className="mt-1 text-muted">
          Open the{" "}
          <Link to="/demo" className="font-medium text-blueprint underline underline-offset-2">
            demo site
          </Link>{" "}
          in another tab, or send simulated traffic with{" "}
          <code className="rounded bg-concrete px-1">python ml/simulator.py --send http://localhost:8000</code>
        </p>
      </div>
    );
  }
  return (
    <>
      <div className="relative overflow-x-auto">
        <table className="w-full min-w-[780px] text-left text-sm">
          <thead className="border-b border-line text-muted">
            <tr>
              <th scope="col" className={th}>Visitor</th>
              <th scope="col" className={th}>Label</th>
              <th scope="col" className={th}>Intent</th>
              <th scope="col" className={th}>Last seen</th>
              <th scope="col" className={th}>Details</th>
            </tr>
          </thead>
          <tbody>
            {pages.rows.map((visitor) => {
              const changed = updatedAt[visitor.id];
              const selected = visitor.id === selectedId;
              return (
                <tr
                  key={`${visitor.id}-${changed ?? 0}`} // a new key replays the highlight on every update
                  onClick={() => onSelect(visitor.id)}
                  className={`cursor-pointer border-b border-line/70 align-top last:border-0 ${
                    selected ? "bg-blueprint-line" : "hover:bg-concrete"
                  } ${changed && !selected ? "row-flash" : ""}`}
                >
                  <td className={td}>
                    <button
                      type="button"
                      onClick={(event) => {
                        event.stopPropagation();
                        onSelect(visitor.id);
                      }}
                      className="font-semibold text-blueprint hover:underline"
                    >
                      {shortId(visitor.id)}
                    </button>
                    <div className="max-w-[150px] truncate text-xs text-muted" title={visitor.site ?? undefined}>
                      {visitor.device === "unknown" ? "" : `${visitor.device}${visitor.site ? ", " : ""}`}
                      {visitor.site ?? ""}
                    </div>
                  </td>
                  <td className={td}>
                    <LabelBadge label={visitor.label} />
                    {visitor.score?.reasons?.[0] && (
                      <div className="mt-1 max-w-[220px] text-xs text-muted">{visitor.score.reasons[0]}</div>
                    )}
                  </td>
                  <td className={`${td} whitespace-nowrap`}>
                    <IntentMeter value={visitor.score?.intent_score} />
                  </td>
                  <td className={`${td} whitespace-nowrap`}>
                    {timeAgo(visitor.last_seen, now)}
                    <div className="max-w-[160px] truncate text-xs text-muted">{visitor.last_path ?? ""}</div>
                  </td>
                  <td className={`${td} min-w-[180px]`}>
                    {profilePhrases(visitor.profile).length > 0 && (
                      <p className="mb-1.5">{profilePhrases(visitor.profile).join(", ")}</p>
                    )}
                    <SignalChips visitor={visitor} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <PageButtons pages={pages} step={VISITOR_ROWS[1]} noun="visitors">
        {older && pages.hidden === 0 && (
          <button type="button" onClick={onOlder} className="rounded-full border border-line px-4 py-1.5 font-medium hover:bg-concrete">
            Load more visitors
          </button>
        )}
      </PageButtons>
    </>
  );
}

// Enquiries: search, then add, edit, move along, judge or delete each one.
function LeadsPanel({ leads, version, older, onOlder, onSelect, onOpen, now }) {
  const [query, setQuery] = useState("");
  const [found, setFound] = useState(null); // what the search found; null while nothing is typed
  const [problem, setProblem] = useState(null);
  const words = query.trim();
  const shown = words ? (found ?? []) : leads;
  const pages = usePages(shown, ...LEAD_ROWS, words);

  // Search again when the words change, and when an enquiry is added, changed or deleted.
  useEffect(() => {
    if (!words) {
      setFound(null);
      return undefined;
    }
    let cancelled = false;
    const timer = setTimeout(() => {
      getLeads({ q: words, limit: 200 }).then(
        (items) => !cancelled && setFound(items),
        () => !cancelled && setFound([]),
      );
    }, SEARCH_WAIT_MS);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [words, version]);

  function attempt(work) {
    setProblem(null);
    work.catch((error) => setProblem(error.status ? error.message : "The LeadOps server can't be reached, so nothing was changed."));
  }

  function judge(lead, verdict) {
    attempt(verdict ? sendVerdict({ lead_id: lead.id, label: verdict }) : clearVerdict(lead.visitor_id));
  }

  return (
    <>
      <div className="flex flex-wrap items-center gap-3 border-b border-line px-4 py-2.5">
        <label className="relative min-w-0 flex-1 sm:max-w-xs">
          <span className="sr-only">Search enquiries by name, number, email or home</span>
          <IconSearch className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted" />
          <input
            type="search"
            value={query}
            maxLength={100}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search name, number, email or home"
            className="w-full rounded-full border border-line py-1.5 pl-9 pr-3 text-sm focus:border-blueprint"
          />
        </label>
        {words && found && <span className="text-sm text-muted">{found.length === 1 ? "1 enquiry" : `${found.length} enquiries`}</span>}
      </div>
      {problem && (
        <p role="alert" className="px-4 pt-3 text-sm font-medium text-alert">
          {problem}
        </p>
      )}
      {shown.length === 0 ? (
        <p className="px-4 py-6 text-sm text-muted">
          {words ? (found ? "No enquiry matches." : "Searching...") : "No enquiries yet. They appear here the moment a form is sent."}
        </p>
      ) : (
        <div className="relative overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-sm">
            <thead className="border-b border-line text-muted">
              <tr>
                <th scope="col" className={th}>Received</th>
                <th scope="col" className={th}>Buyer</th>
                <th scope="col" className={th}>Label</th>
                <th scope="col" className={th}>Checks</th>
                <th scope="col" className={th}>Status</th>
                <th scope="col" className={th}>Verdict</th>
                <th scope="col" className={th}><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {pages.rows.map((lead) => (
                <tr key={lead.id} className="border-b border-line/70 align-top last:border-0">
                  <td className={`${td} whitespace-nowrap`}>{timeAgo(lead.created_at, now)}</td>
                  <td className={`${td} max-w-[150px] break-words`}>
                    <button type="button" onClick={() => onSelect(lead.visitor_id)} className="max-w-full break-words text-left font-semibold text-blueprint hover:underline">
                      {lead.name}
                    </button>
                    <div className="tabular text-xs text-muted">{lead.phone}</div>
                    {lead.listing_id && <div className="whitespace-nowrap text-xs text-muted">About {lead.listing_id}</div>}
                  </td>
                  <td className={td}>
                    <LabelBadge label={lead.label} />
                  </td>
                  <td className={`${td} min-w-[150px]`}>
                    <LeadChecks lead={lead} />
                    {lead.source === "sales" && <p className="text-xs text-muted">Added by sales</p>}
                  </td>
                  <td className={td}>
                    <label className="sr-only" htmlFor={`status-${lead.id}`}>
                      Status of {lead.name}&apos;s enquiry
                    </label>
                    <select
                      id={`status-${lead.id}`}
                      value={lead.status}
                      onChange={(event) => attempt(saveLead(lead.id, { status: event.target.value }))}
                      className="rounded-full border border-line bg-white px-2.5 py-1 text-xs"
                    >
                      <Options options={LEAD_STATUSES} />
                    </select>
                  </td>
                  <td className={td}>
                    <label className="sr-only" htmlFor={`verdict-${lead.id}`}>
                      Verdict on {lead.name}
                    </label>
                    <select
                      id={`verdict-${lead.id}`}
                      value={lead.verdict ?? ""}
                      onChange={(event) => judge(lead, event.target.value)}
                      className="rounded-full border border-line bg-white px-2.5 py-1 text-xs"
                    >
                      <Options options={[["", "No verdict"], ["genuine", "Genuine"], ["fake", "Fake"], ["converted", "Converted"]]} />
                    </select>
                  </td>
                  <td className={`${td} whitespace-nowrap text-right`}>
                    <RowButtons
                      name={`${lead.name}'s enquiry`}
                      onEdit={() => onOpen({ kind: "lead", lead })}
                      onDelete={() => onOpen({ kind: "delete-lead", lead })}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <PageButtons pages={pages} step={LEAD_ROWS[1]} noun="enquiries">
        {!words && older && pages.hidden === 0 && leads.length >= 20 && (
          <button type="button" onClick={() => attempt(onOlder())} className="rounded-full border border-line px-4 py-1.5 font-medium hover:bg-concrete">
            Load older enquiries
          </button>
        )}
      </PageButtons>
    </>
  );
}

const VISIT_NEXT = {
  requested: [["confirmed", "Confirm"], ["cancelled", "Cancel"]],
  confirmed: [["done", "Mark done"], ["cancelled", "Cancel"]],
  done: [],
  cancelled: [["requested", "Reopen"]],
};

function VisitsTable({ visits, onSelect, onOpen }) {
  const [withCancelled, setWithCancelled] = useState(false);
  const [problem, setProblem] = useState(null);
  const cancelled = visits.filter((visit) => visit.status === "cancelled").length;
  const shown = withCancelled ? visits : visits.filter((visit) => visit.status !== "cancelled");
  const pages = usePages(shown, ...VISIT_ROWS, String(withCancelled));

  function move(visit, status) {
    setProblem(null);
    updateVisit(visit.id, { status }).catch((error) =>
      setProblem(error.status ? error.message : "The LeadOps server can't be reached, so nothing was changed."),
    );
  }

  return (
    <>
      {problem && (
        <p role="alert" className="px-4 pt-3 text-sm font-medium text-alert">
          {problem}
        </p>
      )}
      {shown.length === 0 ? (
        <p className="px-4 py-6 text-sm text-muted">No site visits yet. Buyers can book one through the assistant.</p>
      ) : (
        <div className="relative overflow-x-auto">
          <table className="w-full min-w-[720px] text-left text-sm">
            <thead className="border-b border-line text-muted">
              <tr>
                <th scope="col" className={th}>When</th>
                <th scope="col" className={th}>Home</th>
                <th scope="col" className={th}>Buyer</th>
                <th scope="col" className={th}>Status</th>
                <th scope="col" className={th}><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {pages.rows.map((visit) => (
                <tr key={visit.id} className="border-b border-line/70 align-top last:border-0">
                  <td className={`${td} whitespace-nowrap font-medium`}>
                    {visit.day_text}, {visit.slot}
                  </td>
                  <td className={td}>
                    {visit.project}
                    <div className="text-xs text-muted">{visit.locality}, {visit.city}</div>
                  </td>
                  <td className={td}>
                    <button type="button" onClick={() => onSelect(visit.visitor_id)} className="text-left font-semibold text-blueprint hover:underline">
                      {visit.name ?? shortId(visit.visitor_id)}
                    </button>
                    <div className="tabular text-xs text-muted">{visit.phone}</div>
                  </td>
                  <td className={`${td} capitalize`}>{visit.status}</td>
                  <td className={`${td} whitespace-nowrap text-right`}>
                    <span className="inline-flex flex-wrap justify-end gap-1.5">
                      {VISIT_NEXT[visit.status]?.map(([status, text]) => (
                        <button key={status} type="button" onClick={() => move(visit, status)} className={smallButton}>
                          {text}
                        </button>
                      ))}
                      <RowButtons
                        name={`the visit to ${visit.project} on ${visit.day_text}`}
                        onEdit={() => onOpen({ kind: "visit", visit })}
                        onDelete={() => onOpen({ kind: "delete-visit", visit })}
                      />
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <PageButtons pages={pages} step={VISIT_ROWS[1]} noun="visits">
        {cancelled > 0 && (
          <button type="button" aria-pressed={withCancelled} onClick={() => setWithCancelled((current) => !current)} className="text-sm font-medium text-blueprint underline underline-offset-2">
            {withCancelled ? "Hide cancelled visits" : `Show ${cancelled} cancelled`}
          </button>
        )}
      </PageButtons>
    </>
  );
}

// A short alert when someone turns Hot: the newest one, with how many more arrived at the same time.
function HotAlert({ alerts, onView, onDismiss }) {
  const [latest, ...others] = alerts;
  const latestId = latest?.visitorId;
  useEffect(() => {
    if (!latestId) return undefined;
    const timer = setTimeout(() => onDismiss(latestId), HOT_ALERT_MS);
    return () => clearTimeout(timer);
  }, [latestId, onDismiss]);

  return (
    <div role="status" aria-live="polite" className="fixed bottom-4 right-4 z-20 w-[min(360px,calc(100vw-2rem))]">
      {latest && (
        <div className="rounded-[18px] border border-blueprint/30 bg-white p-4 shadow-2xl shadow-ink/20">
          <p className="flex flex-wrap items-center gap-2 font-semibold">
            {latest.found ? (
              <>Found by the assistant: visitor {shortId(latest.visitorId)}</>
            ) : (
              <>
                <LabelBadge label="Hot" /> New hot lead: visitor {shortId(latest.visitorId)}
              </>
            )}
          </p>
          {latest.reason && <p className="mt-1 text-sm text-ink-soft">{latest.reason}</p>}
          {others.length > 0 && (
            <p className="mt-1 text-xs text-muted">
              and {others.length} more just turned Hot (filter by Hot to see them all)
            </p>
          )}
          <div className="mt-3 flex gap-2">
            <button
              type="button"
              onClick={() => {
                onView(latest.visitorId);
                onDismiss(latest.visitorId);
              }}
              className="rounded-full bg-blueprint px-4 py-1.5 text-sm font-medium text-white hover:bg-blueprint-deep"
            >
              View
            </button>
            <button
              type="button"
              onClick={() => onDismiss(latest.visitorId)}
              className="rounded-full border border-line px-4 py-1.5 text-sm hover:bg-concrete"
            >
              Dismiss
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export default function Dashboard() {
  return (
    <PasscodeGate>
      <SalesDashboard />
    </PasscodeGate>
  );
}

function SalesDashboard() {
  const feed = useDashboardFeed();
  const { visitors, leads, updatedAt, status, stats, hotAlerts, dismissHotAlert, demo, visits } = feed;
  const [selectedId, setSelectedId] = useState(null);
  const [dialog, setDialog] = useState(null); // the record window that is open
  const [notice, setNotice] = useState(null); // "Enquiry saved", for a moment
  const clearNotice = useCallback(() => setNotice(null), []);
  const [now, setNow] = useState(() => Date.now());
  const [filter, setFilter] = useState("All");
  const [sort, setSort] = useState("recent");
  const shown = useFilteredVisitors(filter, sort, visitors, updatedAt, feed.snapshots);
  const older = shown.usesLive ? visitors.length < Math.min(stats?.visitors ?? 0, MAX_LIVE_VISITORS) : shown.capped;
  const loadOlder = shown.usesLive ? feed.loadOlderVisitors : shown.loadMore;

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 15_000); // keeps "2 min ago" current
    return () => clearInterval(timer);
  }, []);
  useEffect(() => {
    document.title = "Sales dashboard | LeadOps";
  }, []);

  function recordDone(text, answer) {
    setDialog(null);
    setNotice(text);
    if (answer?.visitor_removed && answer.visitor_id === selectedId) setSelectedId(null);
  }

  const order = sort === "intent" ? "Highest intent first." : "Most recent activity first.";
  const note = shown.capped ? `${order} Showing the first ${shown.visitors.length}.` : `${order} Rows update as people browse.`;

  return (
    <div className="min-h-dvh">
      <SalesHeader title="Sales dashboard">
        <span className="flex items-center gap-2 text-sm" role="status">
          <span className={`size-2.5 rounded-full ${STATUS[status].dot}`} aria-hidden="true" />
          {STATUS[status].text}
        </span>
      </SalesHeader>

      <main className="mx-auto max-w-[1376px] px-4 py-6 sm:px-6">
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
          <StatTile label="Visitors" value={stats?.visitors} />
          <StatTile label="Active in the last 2 minutes" value={stats?.active_now} />
          <StatTile label="Enquiries" value={stats?.leads} />
          <StatTile label="Hot right now" value={stats ? (stats.labels?.Hot ?? 0) : undefined} />
          <StatTile label="Found by the assistant" value={stats?.assistant_leads} />
          <StatTile
            label="Filtered out: bots and junk"
            value={stats ? (stats.labels?.Bot ?? 0) + (stats.labels?.Junk ?? 0) : undefined}
          />
        </dl>

        <div className="mt-6">
          <Panel id="demo-heading" title="Live demo" note="Send an attack and watch LeadOps sort it.">
            <SimulateTraffic demo={demo} stats={stats} />
          </Panel>
        </div>

        <div className="mt-6 grid gap-6 xl:grid-cols-[minmax(0,1fr)_420px]">
          <div className="flex min-w-0 flex-col gap-6">
            <Panel id="visitors-heading" title="Visitors" note={note}>
              <VisitorFilters filter={filter} onFilter={setFilter} sort={sort} onSort={setSort} stats={stats} />
              <VisitorsTable
                visitors={shown.visitors}
                filter={filter}
                sort={sort}
                loading={shown.loading}
                failed={shown.failed}
                older={older}
                onOlder={() => loadOlder().catch(() => setNotice("More visitors couldn't load. Try again."))}
                updatedAt={updatedAt}
                selectedId={selectedId}
                onSelect={setSelectedId}
                now={now}
              />
            </Panel>
            <Panel
              id="leads-heading"
              title="Enquiries"
              note="Newest first"
              action={
                <button type="button" onClick={() => setDialog({ kind: "lead" })} className={addButton}>
                  Add an enquiry
                </button>
              }
            >
              <LeadsPanel
                leads={leads}
                version={feed.leadsVersion}
                older={feed.olderLeads}
                onOlder={feed.loadOlderLeads}
                onSelect={setSelectedId}
                onOpen={setDialog}
                now={now}
              />
            </Panel>
            <Panel
              id="visits-heading"
              title="Site visits"
              note="Soonest first"
              action={
                <button type="button" onClick={() => setDialog({ kind: "visit" })} className={addButton}>
                  Add a site visit
                </button>
              }
            >
              <VisitsTable visits={visits} onSelect={setSelectedId} onOpen={setDialog} />
            </Panel>
          </div>
          <VisitorDetail
            visitorId={selectedId}
            version={selectedId ? updatedAt[selectedId] : 0}
            onOpen={setDialog}
            onClose={() => setSelectedId(null)}
          />
        </div>
      </main>
      <Records dialog={dialog} onDone={recordDone} onClose={() => setDialog(null)} />
      <Notice notice={notice} onClear={clearNotice} />
      <HotAlert alerts={hotAlerts} onView={setSelectedId} onDismiss={dismissHotAlert} />
    </div>
  );
}
