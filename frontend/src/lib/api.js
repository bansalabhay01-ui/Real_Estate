import { API_URL } from "./config";
import { visitorIds } from "./leadops";

// ---------------------------------------------------------------- the sales team's session

const SESSION_KEY = "leadops_dashboard_session";
const LOCKED_EVENT = "leadops:dashboard-locked";

// Signing in swaps the passcode for a session, which lasts as long as this browser tab and 12 hours at most. The passcode
// itself is never kept, and the session only goes to the LeadOps API, with the dashboard's own requests.
export function dashboardToken() {
  try {
    const { token, expires_at: end } = JSON.parse(window.sessionStorage.getItem(SESSION_KEY) ?? "{}");
    return token && Date.parse(end) > Date.now() ? token : "";
  } catch {
    return ""; // nothing stored, or storage blocked
  }
}

// Forget the session: the Lock button, or the API no longer accepts it. Every open dashboard page in this tab locks.
export function lockDashboard() {
  try {
    window.sessionStorage.removeItem(SESSION_KEY);
    window.sessionStorage.removeItem("leadops_dashboard_passcode"); // what earlier versions kept
  } catch {
    // storage blocked: there is nothing to forget
  }
  window.dispatchEvent(new Event(LOCKED_EVENT));
}

export function onDashboardLocked(handler) {
  window.addEventListener(LOCKED_EVENT, handler);
  return () => window.removeEventListener(LOCKED_EVENT, handler);
}

// ---------------------------------------------------------------- requests

// What went wrong, in words for a person: the API's sentence, or its first complaint about a field.
function explain(problem, fallback) {
  if (typeof problem?.detail === "string") return problem.detail;
  const first = Array.isArray(problem?.detail) ? problem.detail[0] : null;
  if (!first?.msg) return fallback;
  const field = [...(first.loc ?? [])].reverse().find((part) => typeof part === "string" && !["body", "query", "path"].includes(part));
  const message = first.msg.replace(/^Value error, /, "");
  return field ? `${field.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase())}: ${message}` : message;
}

async function request(path, { method = "GET", body, headers = {}, sales = false } = {}) {
  const token = sales ? dashboardToken() : "";
  const response = await fetch(`${API_URL}${path}`, {
    method,
    headers: {
      ...(body ? { "Content-Type": "application/json" } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...headers,
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    if (sales && response.status === 401) lockDashboard();
    throw Object.assign(new Error(explain(problem, `${method} ${path} failed with status ${response.status}`)), { status: response.status });
  }
  return response.json();
}

const salesRequest = (path, options = {}) => request(path, { ...options, sales: true });

// ---------------------------------------------------------------- what visitors use

// Without IDs the visitor declined tracking or blocks the script: saying so means the missing page views don't count against them.
function visitorFields() {
  const ids = visitorIds();
  return { ...ids, untracked: !ids.visitor_id };
}

let listingsRequest = null;
export function getListings() {
  listingsRequest ||= request("/listings").catch((error) => {
    listingsRequest = null; // let the next call try again
    throw error;
  });
  return listingsRequest;
}

export const getListing = (id) => request(`/listings/${encodeURIComponent(id)}`);

export const sendLead = (fields) => request("/leads", { method: "POST", body: { ...visitorFields(), ...fields } });

export const sendChat = (message, listingId) =>
  request("/chat", { method: "POST", body: { ...visitorIds(), message, listing_id: listingId ?? null } });

export const getChatHistory = (visitorId) => request(`/chat/${encodeURIComponent(visitorId)}`);

export const bookVisit = (fields) => request("/visits", { method: "POST", body: { ...visitorFields(), ...fields } });

export const getHealth = () => request("/health");
export const verifyPhone = (leadId, token, code) => request(`/leads/${leadId}/verify`, { method: "POST", body: { token, code } });
export const eraseMyData = (visitorId) =>
  request(`/visitors/${encodeURIComponent(visitorId)}`, { method: "DELETE", headers: { "X-LeadOps-Visitor": visitorId } });

// ---------------------------------------------------------------- the dashboard: signing in

export async function signIn(passcode) {
  const session = await request("/auth/login", { method: "POST", body: { passcode } });
  try {
    window.sessionStorage.setItem(SESSION_KEY, JSON.stringify(session));
  } catch {
    throw new Error("This browser blocks session storage, which the dashboard needs.");
  }
}

// "open", "locked" or "offline" (the API can't be reached, so nobody can say).
export async function dashboardAccess() {
  if (!dashboardToken()) return "locked";
  try {
    await salesRequest("/auth/check");
    return "open";
  } catch (error) {
    return error.status === 401 ? "locked" : "offline";
  }
}

// ---------------------------------------------------------------- the dashboard: visitors

const visitorPath = (id) => `/visitors/${encodeURIComponent(id)}`;

export const getVisitor = (id) => salesRequest(visitorPath(id));

// { label: "Hot" | undefined, sort: "recent" | "intent", limit, offset }
export function getVisitors({ label, sort = "recent", limit = 200, offset = 0 } = {}) {
  const params = new URLSearchParams({ sort, limit: String(limit), offset: String(offset) });
  if (label) params.set("label", label);
  return salesRequest(`/visitors?${params}`);
}

export const getStats = () => salesRequest("/stats");
export const getAnalytics = ({ days, simulated }) => salesRequest(`/analytics?days=${days}&simulated=${simulated}`);
export const getBrief = (visitorId) => salesRequest(`${visitorPath(visitorId)}/brief`);
export const draftFollowUp = (visitorId, fields) => salesRequest(`${visitorPath(visitorId)}/followup`, { method: "POST", body: fields });
export const sendOffer = (visitorId) => salesRequest(`${visitorPath(visitorId)}/nudge`, { method: "POST" });
export const saveBuyerDetails = (visitorId, fields) => salesRequest(visitorPath(visitorId), { method: "PATCH", body: fields });
export const eraseVisitor = (visitorId) => salesRequest(visitorPath(visitorId), { method: "DELETE" });

export const sendVerdict = (fields) => salesRequest("/feedback", { method: "POST", body: fields });
export const clearVerdict = (visitorId) => salesRequest(`${visitorPath(visitorId)}/verdict`, { method: "DELETE" });

// ---------------------------------------------------------------- the dashboard: enquiries and site visits

export function getLeads({ q = "", limit = 50, offset = 0 } = {}) {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  if (q) params.set("q", q);
  return salesRequest(`/leads?${params}`);
}

export const addLead = (fields) => salesRequest("/leads/manual", { method: "POST", body: fields });
export const saveLead = (id, change) => salesRequest(`/leads/${id}`, { method: "PATCH", body: change });
export const deleteLead = (id) => salesRequest(`/leads/${id}`, { method: "DELETE" });

export const getVisits = () => salesRequest("/visits?limit=200");
export const addVisit = (fields) => salesRequest("/visits", { method: "POST", body: { ...fields, source: "dashboard" } });
export const updateVisit = (id, change) => salesRequest(`/visits/${id}`, { method: "PATCH", body: change });
export const deleteVisit = (id) => salesRequest(`/visits/${id}`, { method: "DELETE" });

// ---------------------------------------------------------------- the dashboard: homes

// After a change the site asks for the homes again, instead of showing the ones it already had.
function homesChanged(answer) {
  listingsRequest = null;
  return answer;
}

export const getHomes = () => request("/listings");
export const addHome = (fields) => salesRequest("/listings", { method: "POST", body: fields }).then(homesChanged);
export const saveHome = (id, change) => salesRequest(`/listings/${encodeURIComponent(id)}`, { method: "PATCH", body: change }).then(homesChanged);
export const deleteHome = (id) => salesRequest(`/listings/${encodeURIComponent(id)}`, { method: "DELETE" }).then(homesChanged);

// ---------------------------------------------------------------- the dashboard: the live demo tools

export const rescoreEveryone = () => salesRequest("/scoring/rescore", { method: "POST" });
export const getDemoStatus = () => salesRequest("/demo/status");
export const startSimulation = (numbers) => salesRequest("/demo/simulate", { method: "POST", body: numbers });
export const clearSimulated = () => salesRequest("/demo/simulated", { method: "DELETE" });
export const runBot = (kind, site) => salesRequest("/demo/bot", { method: "POST", body: { kind, site } });
