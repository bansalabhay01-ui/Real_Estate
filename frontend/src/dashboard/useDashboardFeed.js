import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { dashboardAccess, dashboardToken, getDemoStatus, getLeads, getStats, getVisitors, getVisits, lockDashboard } from "../lib/api";
import { WS_URL } from "../lib/config";

const MAX_VISITORS = 500;
const FILTERED_LIMIT = 200;
const LEADS_PAGE = 50;
const VISITORS_PAGE = 100;
const SIGN_IN_AGAIN = 4401; // the live feed's session is over
const LIVE_STATS_MS = 1200; // how often the headline numbers refresh while simulated traffic pours in

// Live dashboard data: a snapshot when the WebSocket connects, then visitor, enquiry and score updates.
// Reconnects on its own (1 s, 2 s, 4 s ... up to 10 s) and gets a fresh snapshot each time.
export function useDashboardFeed() {
  const [visitors, setVisitors] = useState([]); // most recent activity first
  const [leads, setLeads] = useState([]); // newest first
  const [updatedAt, setUpdatedAt] = useState({}); // visitor id -> when it last changed
  const [status, setStatus] = useState("connecting"); // connecting | live | offline
  const [stats, setStats] = useState(null);
  const [hotAlerts, setHotAlerts] = useState([]); // visitors who just turned Hot, newest first
  const [demo, setDemo] = useState(null); // the live demo tools: simulated run, scoreboard, real bot
  const [visits, setVisits] = useState([]); // site visits: the ones to come, soonest first, then past ones
  const [leadsVersion, setLeadsVersion] = useState(0); // goes up whenever an enquiry is added, changed or deleted
  const [olderLeads, setOlderLeads] = useState(true); // whether the API may have older enquiries than the ones here
  const [snapshots, setSnapshots] = useState(0); // goes up when the lists start afresh: on connecting, or when visitors were removed
  const statsLoadedAt = useRef(0);

  const loadStats = useCallback(() => {
    statsLoadedAt.current = Date.now();
    return getStats()
      .then(setStats)
      .catch(() => {});
  }, []);
  const loadVisits = useCallback(
    () =>
      getVisits()
        .then(setVisits)
        .catch(() => {}),
    [],
  );
  const refreshDemo = useCallback(
    () =>
      getDemoStatus()
        .then((data) => setDemo((current) => ({ ...current, ...data })))
        .catch(() => {}),
    [],
  );

  useEffect(() => {
    let socket;
    let retryTimer;
    let attempts = 0;
    let stopped = false;

    function connect() {
      const token = dashboardToken();
      if (!token) return lockDashboard();
      let opened = false;
      // A browser can't add a header to a WebSocket, so the session travels as a subprotocol: never in the address.
      socket = new WebSocket(`${WS_URL}/ws/dashboard`, ["leadops", token]);
      socket.onopen = () => {
        opened = true;
        attempts = 0;
        setStatus("live");
        refreshDemo();
        loadVisits();
      };
      socket.onmessage = (event) => {
        const message = JSON.parse(event.data);
        if (message.type === "snapshot") {
          setVisitors(message.visitors);
          setSnapshots((count) => count + 1);
          setLeads(message.leads);
          setOlderLeads(true);
          setLeadsVersion((count) => count + 1);
          loadStats();
          refreshDemo();
        } else if (message.type === "visitor_update") {
          const visitor = message.visitor;
          setVisitors((current) => [visitor, ...current.filter((item) => item.id !== visitor.id)].slice(0, MAX_VISITORS));
          setLeads((current) =>
            current.map((lead) => (lead.visitor_id === visitor.id ? { ...lead, label: visitor.label, verdict: visitor.feedback?.label ?? null } : lead)),
          );
          setUpdatedAt((current) => ({ ...current, [visitor.id]: Date.now() }));
        } else if (message.type === "lead_created") {
          setLeads((current) => [message.lead, ...current.filter((item) => item.id !== message.lead.id)]);
          setLeadsVersion((count) => count + 1);
          if (message.lead.source === "assistant_offer") {
            const alert = { visitorId: message.lead.visitor_id, reason: message.lead.message ?? "", at: Date.now(), found: true };
            setHotAlerts((current) => [alert, ...current.filter((item) => item.visitorId !== alert.visitorId)].slice(0, 20));
          }
        } else if (message.type === "lead_updated") {
          setLeads((current) => current.map((item) => (item.id === message.lead.id ? message.lead : item)));
          setLeadsVersion((count) => count + 1);
          loadVisits(); // a visit shows its enquiry's name and number
        } else if (message.type === "lead_deleted") {
          setLeads((current) => current.filter((item) => item.id !== message.lead_id));
          setLeadsVersion((count) => count + 1);
          loadStats();
          loadVisits();
        } else if (message.type === "score_update") {
          setLeads((current) =>
            current.map((lead) => (lead.visitor_id === message.visitor_id ? { ...lead, label: message.label } : lead)),
          );
          if (message.label === "Hot" && message.previous_label !== "Hot") {
            const alert = { visitorId: message.visitor_id, reason: message.reasons?.[0] ?? "", at: Date.now() };
            setHotAlerts((current) => [alert, ...current.filter((item) => item.visitorId !== alert.visitorId)].slice(0, 20));
          }
        } else if (["visit_booked", "visit_updated", "visit_deleted"].includes(message.type)) {
          loadVisits();
        } else if (message.type === "simulation_started") {
          setDemo((current) => ({ ...current, running: true, sent: 0, total: message.total, labels: {}, scoreboard: null }));
        } else if (message.type === "simulation_progress") {
          setDemo((current) => ({ ...current, running: true, sent: message.sent, total: message.total, labels: message.labels }));
          if (Date.now() - statsLoadedAt.current > LIVE_STATS_MS) loadStats();
        } else if (message.type === "simulation_done") {
          setDemo((current) => ({ ...current, running: false, scoreboard: message.scoreboard }));
          loadStats();
          refreshDemo();
        } else if (message.type === "bot_started") {
          setDemo((current) => ({ ...current, bot_running: true, bot_result: null }));
        } else if (message.type === "bot_finished") {
          setDemo((current) => ({ ...current, bot_running: false, bot_result: message }));
        }
      };
      socket.onclose = async (event) => {
        if (stopped) return;
        setStatus("offline");
        if (event.code === SIGN_IN_AGAIN) return lockDashboard();
        // Refused before it opened: the session may be over (a new passcode, for example). If so, the page locks.
        if (!opened && (await dashboardAccess()) === "locked") return lockDashboard();
        if (stopped) return;
        attempts += 1;
        retryTimer = setTimeout(connect, Math.min(1000 * 2 ** (attempts - 1), 10_000));
      };
      socket.onerror = () => socket.close();
      return undefined;
    }

    connect();
    return () => {
      stopped = true;
      clearTimeout(retryTimer);
      socket?.close();
    };
  }, [loadStats, loadVisits, refreshDemo]);

  // Headline numbers come from the API (the list only holds recent visitors).
  useEffect(() => {
    loadStats();
    const timer = setInterval(loadStats, 5000);
    return () => clearInterval(timer);
  }, [loadStats]);

  const dismissHotAlert = useCallback(
    (visitorId) => setHotAlerts((current) => current.filter((item) => item.visitorId !== visitorId)),
    [],
  );

  // "Show older enquiries": the page after the ones already here.
  const loadOlderLeads = useCallback(async () => {
    const page = await getLeads({ limit: LEADS_PAGE, offset: leads.length });
    setOlderLeads(page.length === LEADS_PAGE);
    setLeads((current) => [...current, ...page.filter((lead) => !current.some((item) => item.id === lead.id))]);
  }, [leads.length]);

  // The same for visitors, under "All" with the latest activity first.
  const loadOlderVisitors = useCallback(async () => {
    const page = await getVisitors({ limit: VISITORS_PAGE, offset: visitors.length });
    setVisitors((current) => [...current, ...page.filter((visitor) => !current.some((item) => item.id === visitor.id))]);
  }, [visitors.length]);

  return {
    visitors, loadOlderVisitors, snapshots, leads, leadsVersion, olderLeads, loadOlderLeads, updatedAt, status, stats, hotAlerts, dismissHotAlert, demo, visits,
  };
}

const byRecent = (a, b) => Date.parse(b.last_seen) - Date.parse(a.last_seen);
const byIntent = (a, b) => (b.score?.intent_score ?? -1) - (a.score?.intent_score ?? -1) || byRecent(a, b);

// The visitors table for a label filter and a sort order. "All, latest first" is the live list itself; anything
// else is fetched from the API (so it covers every visitor, not just recent ones) and then kept current with the
// live updates: a visitor that changed after the fetch is added, moved or dropped as its label now says.
export function useFilteredVisitors(filter, sort, live, updatedAt, snapshots) {
  const usesLive = filter === "All" && sort === "recent";
  const key = `${filter}|${sort}`;
  const [fetched, setFetched] = useState({ key: null, at: 0, items: [], failed: false, more: false });
  const label = filter === "All" ? undefined : filter;

  useEffect(() => {
    if (usesLive) return undefined;
    let cancelled = false;
    const at = Date.now();
    getVisitors({ label, sort, limit: FILTERED_LIMIT })
      .then((items) => !cancelled && setFetched({ key, at, items, failed: false, more: items.length === FILTERED_LIMIT }))
      .catch(() => !cancelled && setFetched({ key, at, items: [], failed: true, more: false }));
    return () => {
      cancelled = true;
    };
  }, [key, usesLive, label, sort, snapshots]); // a new snapshot may mean that some of these visitors are gone

  // The next page of a filtered or sorted list.
  const count = fetched.items.length;
  const loadMore = useCallback(async () => {
    const page = await getVisitors({ label, sort, limit: FILTERED_LIMIT, offset: count });
    setFetched((current) => {
      if (current.key !== key) return current; // another filter was chosen meanwhile
      const known = new Set(current.items.map((visitor) => visitor.id));
      return { ...current, items: [...current.items, ...page.filter((visitor) => !known.has(visitor.id))], more: page.length === FILTERED_LIMIT };
    });
  }, [key, label, sort, count]);

  const list = useMemo(() => {
    if (usesLive) return { visitors: live, loading: false, failed: false, capped: false };
    if (fetched.key !== key) return { visitors: [], loading: true, failed: false, capped: false };
    const byId = new Map(fetched.items.map((visitor) => [visitor.id, visitor]));
    for (const visitor of live) {
      if ((updatedAt[visitor.id] ?? 0) <= fetched.at) continue; // unchanged since the fetch
      if (filter === "All" || visitor.label === filter) byId.set(visitor.id, visitor);
      else byId.delete(visitor.id);
    }
    const visitors = [...byId.values()].sort(sort === "intent" ? byIntent : byRecent);
    return { visitors, loading: false, failed: fetched.failed, capped: fetched.more };
  }, [usesLive, live, fetched, key, filter, sort, updatedAt]);
  return { ...list, usesLive, loadMore };
}
