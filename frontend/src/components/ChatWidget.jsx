import { useEffect, useRef, useState } from "react";
import { Link, matchPath, useLocation } from "react-router";
import { getChatHistory, sendChat } from "../lib/api";
import { formatPrice, formatRupees } from "../lib/format";
import { onNudge, track, visitorIds } from "../lib/leadops";
import ContactCapture from "./ContactCapture";
import { IconChat, IconClose, IconSend } from "./icons";

const SUGGESTIONS = [
  "3BHK under 90L in Pune",
  "Pune mein 90 lakh tak 3BHK chahiye",
  "पुण्यात 90 लाखांपर्यंत 3BHK हवा आहे",
  "What's the payment plan at Aranya Courtyard?",
];

const NO_THANKS = { en: "No thanks", hinglish: "Nahi, shukriya", hi: "नहीं, धन्यवाद", mr: "नको, धन्यवाद" };

// Other parts of the page can open the assistant: window.dispatchEvent(new Event("leadops:open-chat"))
export const openChat = () => window.dispatchEvent(new Event("leadops:open-chat"));

function EmiCard({ emi }) {
  return (
    <dl className="w-full rounded-[14px] border border-line p-3 text-sm">
      <div className="flex items-baseline justify-between gap-3">
        <dt className="font-medium text-ink-soft">EMI a month</dt>
        <dd className="tabular text-lg font-semibold">{formatRupees(emi.emi_inr)}</dd>
      </div>
      <div className="mt-1 flex items-baseline justify-between gap-3 text-muted">
        <dt>Loan</dt>
        <dd className="tabular">{formatPrice(emi.loan_inr)}</dd>
      </div>
      <div className="flex items-baseline justify-between gap-3 text-muted">
        <dt>Rate and term</dt>
        <dd className="tabular">
          {emi.rate_pct}%, {emi.years} years
        </dd>
      </div>
    </dl>
  );
}

function Message({ message, language, onFormDone }) {
  const mine = message.role === "user";
  return (
    <li className={`flex flex-col gap-2 ${mine ? "items-end" : "items-start"}`}>
      <p
        className={`max-w-[85%] whitespace-pre-line rounded-[16px] px-3.5 py-2.5 text-sm ${
          mine ? "rounded-br-md bg-blueprint text-white" : "rounded-bl-md bg-concrete text-ink"
        }`}
      >
        {message.text}
      </p>
      {message.listings?.length > 0 && (
        <ul className="flex w-full flex-col gap-1.5">
          {message.listings.map((home) => (
            <li key={home.id}>
              <Link
                to={`/property/${home.id}`}
                className="flex items-baseline justify-between gap-3 rounded-[12px] border border-line px-3 py-2 text-sm hover:border-blueprint"
              >
                <span>
                  <span className="font-semibold">{home.project}</span>
                  <span className="text-muted">
                    {" "}
                    {home.locality}, {home.bhk} BHK
                  </span>
                </span>
                <span className="tabular shrink-0 font-semibold">{formatPrice(home.price_inr)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      {message.emi && <EmiCard emi={message.emi} />}
      {message.action?.type === "contact_form" && <ContactCapture action={message.action} language={language} onDone={onFormDone} />}
    </li>
  );
}

export default function ChatWidget() {
  const location = useLocation();
  const listingId = matchPath("/property/:id", location.pathname)?.params.id ?? null;
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState(null);
  const [language, setLanguage] = useState("en");
  const [offer, setOffer] = useState(null); // an offer from the assistant, waiting for an answer
  const [formInView, setFormInView] = useState(false); // the enquiry form is where the button floats
  const openRef = useRef(false);
  openRef.current = open;
  const historyLoaded = useRef(false);
  const listRef = useRef(null);
  const inputRef = useRef(null);

  useEffect(() => {
    const show = () => setOpen(true);
    window.addEventListener("leadops:open-chat", show);
    const makeRoom = (event) => setFormInView(event.detail);
    window.addEventListener("leadops:form-in-view", makeRoom);
    return () => {
      window.removeEventListener("leadops:open-chat", show);
      window.removeEventListener("leadops:form-in-view", makeRoom);
    };
  }, []);

  // The offer goes into the conversation, with the form that collects the visitor's number.
  function showOfferInChat(nudge) {
    const details =
      nudge.kind === "site_visit"
        ? { purpose: "site_visit", project: nudge.project, offer: true }
        : { purpose: "offer", message: nudge.ask, cta: nudge.cta };
    setLanguage(nudge.language);
    setMessages((current) => [
      ...current,
      { role: "assistant", text: nudge.text, action: { type: "contact_form", listing_id: nudge.listing_id, need_contact: true, ...details } },
    ]);
  }

  useEffect(() => {
    onNudge((nudge) => {
      track("nudge_shown", { nudge_id: nudge.id, kind: nudge.kind, listing_id: nudge.listing_id });
      if (openRef.current) showOfferInChat(nudge);
      else setOffer(nudge);
    });
  }, []);

  function answerOffer(accepted) {
    track(accepted ? "nudge_accepted" : "nudge_dismissed", { nudge_id: offer.id, kind: offer.kind, listing_id: offer.listing_id });
    if (accepted) {
      showOfferInChat(offer);
      setOpen(true);
    }
    setOffer(null);
  }

  useEffect(() => {
    if (!open) return;
    track("chat_opened", { listing_id: listingId });
    inputRef.current?.focus();
    if (historyLoaded.current) return;
    historyLoaded.current = true;
    const { visitor_id: visitorId } = visitorIds();
    if (!visitorId) return;
    getChatHistory(visitorId)
      .then((rows) => setMessages((current) => (current.length ? current : rows.map(({ role, text }) => ({ role, text })))))
      .catch(() => {}); // no history is fine
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight });
  }, [messages, sending]);

  async function send(text) {
    const message = text.trim();
    if (!message || sending) return;
    setDraft("");
    setError(null);
    setMessages((current) => [...current, { role: "user", text: message }]);
    setSending(true);
    track("chat_message", { length: message.length, listing_id: listingId });
    try {
      const data = await sendChat(message, listingId);
      setLanguage(data.profile?.language ?? "en");
      setMessages((current) => [
        ...current,
        { role: "assistant", text: data.reply, listings: data.listings, emi: data.emi, action: data.action },
      ]);
      if (data.emi) {
        const { listing_id, price_inr, down_payment_pct, rate_pct, years, emi_inr } = data.emi;
        track("emi_used", { listing_id, price_inr, down_payment_pct, rate_pct, years, emi: emi_inr, via: "assistant" });
      }
    } catch (problem) {
      setError(
        problem.status === 429
          ? "That's a lot of messages at once. Wait a minute, then try again."
          : "The assistant can't be reached right now. Try again in a moment.",
      );
    } finally {
      setSending(false);
    }
  }

  // A form in the conversation was sent: it goes away and the assistant confirms.
  function formDone(index, text) {
    setMessages((current) => [
      ...current.map((message, position) => (position === index ? { ...message, action: null } : message)),
      { role: "assistant", text },
    ]);
  }

  if (!open) {
    return (
      <>
        {offer && (
          <aside
            aria-label="An offer from the property assistant"
            className="fixed bottom-20 right-4 z-40 w-[min(340px,calc(100vw-2rem))] rounded-[20px] border border-line bg-white p-4 shadow-2xl shadow-ink/20"
          >
            <p className="flex items-center gap-1.5 text-xs font-semibold text-blueprint">
              <IconChat className="size-4" />
              Property assistant
            </p>
            <p className="mt-2 text-sm text-ink">{offer.text}</p>
            <div className="mt-3 flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => answerOffer(true)}
                className="rounded-full bg-marigold px-4 py-2 text-sm font-medium text-night hover:bg-marigold-deep"
              >
                {offer.cta}
              </button>
              <button type="button" onClick={() => answerOffer(false)} className="rounded-full border border-line px-4 py-2 text-sm hover:bg-concrete">
                {NO_THANKS[offer.language] ?? NO_THANKS.en}
              </button>
            </div>
          </aside>
        )}
        <button
          type="button"
          onClick={() => setOpen(true)}
          className={`fixed bottom-4 z-40 items-center gap-2 rounded-full bg-marigold font-medium text-night shadow-lg shadow-ink/15 hover:bg-marigold-deep ${
            formInView ? "right-2 hidden p-3 sm:flex" : "right-4 flex px-5 py-3"
          }`}
        >
          <IconChat className="size-5" />
          <span className={formInView ? "sr-only" : ""}>Ask about homes</span>
        </button>
      </>
    );
  }

  return (
    <section
      role="dialog"
      aria-label="Property assistant"
      onKeyDown={(event) => event.key === "Escape" && setOpen(false)}
      className="fixed bottom-4 right-4 z-40 flex h-[min(560px,calc(100dvh-2rem))] w-[min(400px,calc(100vw-2rem))] flex-col overflow-hidden rounded-[22px] border border-line bg-white shadow-2xl shadow-ink/20"
    >
      <header data-tone="dark" className="flex items-center justify-between bg-night px-4 py-3 text-white">
        <div>
          <h2 className="font-medium tracking-[-0.01em]">Property assistant</h2>
          <p className="text-xs text-white/70">Answers from the homes on this site</p>
        </div>
        <button type="button" onClick={() => setOpen(false)} className="rounded p-1 hover:bg-white/10" aria-label="Close the assistant">
          <IconClose className="size-5" />
        </button>
      </header>

      <div ref={listRef} className="flex-1 overflow-y-auto px-4 py-4">
        {messages.length === 0 ? (
          <div className="flex flex-col gap-3 text-sm text-ink-soft">
            <p>Tell me what you&apos;re looking for, in English, Hindi, Hinglish or Marathi. For example:</p>
            <div className="flex flex-col items-start gap-2">
              {SUGGESTIONS.map((suggestion) => (
                <button
                  key={suggestion}
                  type="button"
                  onClick={() => send(suggestion)}
                  className="rounded-full border border-line px-3 py-1.5 text-left hover:border-blueprint"
                >
                  {suggestion}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <ul className="flex flex-col gap-4">
            {messages.map((message, index) => (
              <Message key={index} message={message} language={language} onFormDone={(text) => formDone(index, text)} />
            ))}
          </ul>
        )}
        <p aria-live="polite" className="mt-3 text-sm text-muted">
          {sending ? "Finding homes..." : ""}
        </p>
        {error && (
          <p role="alert" className="mt-2 text-sm font-medium text-alert">
            {error}
          </p>
        )}
      </div>

      <form
        onSubmit={(event) => {
          event.preventDefault();
          send(draft);
        }}
        className="flex gap-2 border-t border-line p-3"
      >
        <label htmlFor="chat-input" className="sr-only">
          Your message
        </label>
        <input
          id="chat-input"
          ref={inputRef}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          maxLength={1000}
          placeholder="3BHK under 90L in Pune"
          className="min-w-0 flex-1 rounded-full border border-line px-4 py-2 text-base focus:border-blueprint"
        />
        <button
          type="submit"
          disabled={sending || !draft.trim()}
          className="flex items-center gap-1.5 rounded-full bg-night px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
        >
          <IconSend className="size-4" />
          Send
        </button>
      </form>
    </section>
  );
}
