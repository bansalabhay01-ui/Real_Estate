import { useEffect, useId, useRef, useState } from "react";
import { sendLead, verifyPhone } from "../lib/api";
import { isPossiblePhone } from "../lib/format";
import { track } from "../lib/leadops";
import { IconCheck } from "./icons";

const inputClass =
  "w-full rounded-[12px] border border-line bg-white px-3.5 py-2.5 text-base text-ink placeholder:text-muted focus:border-blueprint";

function Field({ label, children }) {
  return (
    <label className="flex flex-col gap-1 text-sm font-medium text-ink-soft">
      {label}
      {children}
    </label>
  );
}

const BAD_PHONE = "Check the number: an Indian mobile has 10 digits and starts with 6 to 9. For a number abroad, start with +.";

// What to tell the buyer when an enquiry doesn't go through.
function failure(error) {
  if (!error.status) return "The enquiry didn't go through. Check your connection and send it again.";
  if (error.status === 422 || error.status === 429) return error.message; // the server says what to change
  return "Something went wrong on our side, so the enquiry wasn't saved. Try again in a minute.";
}

// The phone check after an enquiry. It is mocked for the demo: no SMS goes out, so the code is shown on screen.
function PhoneCheck({ leadId, otp }) {
  const [code, setCode] = useState("");
  const [state, setState] = useState("idle"); // idle | checking | verified | wrong | stopped
  const [triesLeft, setTriesLeft] = useState(null);

  async function check(event) {
    event.preventDefault();
    setState("checking");
    try {
      const result = await verifyPhone(leadId, otp.token, code.trim());
      setTriesLeft(result.tries_left);
      setState(result.verified ? "verified" : result.tries_left > 0 ? "wrong" : "stopped");
    } catch {
      setState("stopped");
    }
  }

  if (state === "verified") {
    return (
      <p role="status" className="mt-3 flex items-center gap-2 text-sm font-semibold">
        <IconCheck className="size-4 text-ok" />
        Phone number verified
      </p>
    );
  }
  if (state === "stopped") {
    return <p className="mt-3 text-sm text-ink-soft">We couldn&apos;t verify your number here. The sales team will confirm it on the call.</p>;
  }
  return (
    <form onSubmit={check} className="mt-4 border-t border-line pt-4">
      <label htmlFor="otp-code" className="text-sm font-medium text-ink-soft">
        Enter the 6-digit code sent to {otp.phone}
      </label>
      <div className="mt-1.5 flex gap-2">
        <input
          id="otp-code"
          required
          inputMode="numeric"
          autoComplete="one-time-code"
          pattern="[0-9]{6}"
          maxLength={6}
          title="The 6-digit code"
          value={code}
          onChange={(event) => setCode(event.target.value)}
          className={`${inputClass} tabular min-w-0`}
        />
        <button
          type="submit"
          disabled={state === "checking"}
          className="shrink-0 rounded-full bg-night px-4 py-2 text-sm font-medium text-white hover:bg-night-2 disabled:opacity-60"
        >
          {state === "checking" ? "Checking..." : "Verify"}
        </button>
      </div>
      {state === "wrong" && (
        <p role="alert" className="mt-1.5 text-sm font-medium text-alert">
          That code isn&apos;t right. {triesLeft} {triesLeft === 1 ? "try" : "tries"} left.
        </p>
      )}
      <p className="mt-2 rounded-[10px] bg-concrete px-3 py-2 text-xs text-ink-soft">
        Demo only: no SMS is sent. Your code is <span className="tabular font-semibold text-ink">{otp.demo_code}</span>.
      </p>
    </form>
  );
}

export default function EnquiryForm({ listing }) {
  const [fields, setFields] = useState({
    name: "",
    phone: "",
    email: "",
    message: `I'm interested in ${listing.project}. Please call me.`,
    consent: false,
    website: "", // the honeypot
  });
  const [status, setStatus] = useState("idle"); // idle | sending | sent | error
  const [accepted, setAccepted] = useState(null); // the API's answer: the enquiry's ID and its phone check
  const startedAt = useRef(null); // first touch of the form, for the fill-time signal
  const [problem, setProblem] = useState("");
  const [badPhone, setBadPhone] = useState(false);
  const phoneRef = useRef(null);
  const cardRef = useRef(null);
  const headingId = useId();

  // The assistant's floating button makes room while this card is at the bottom of the screen, where the button sits.
  useEffect(() => {
    const tell = (inTheWay) => window.dispatchEvent(new CustomEvent("leadops:form-in-view", { detail: inTheWay }));
    const watcher = new IntersectionObserver(([entry]) => tell(entry.isIntersecting), { rootMargin: "-85% 0px 0px 0px" });
    watcher.observe(cardRef.current);
    return () => {
      watcher.disconnect();
      tell(false);
    };
  }, [status === "sent"]); // eslint-disable-line react-hooks/exhaustive-deps

  const update = (key) => (event) => {
    startedAt.current ??= Date.now();
    const value = event.target.type === "checkbox" ? event.target.checked : event.target.value;
    setFields((current) => ({ ...current, [key]: value }));
  };

  async function submit(event) {
    event.preventDefault();
    if (!isPossiblePhone(fields.phone)) {
      setBadPhone(true);
      phoneRef.current?.focus();
      return;
    }
    setBadPhone(false);
    setStatus("sending");
    try {
      const answer = await sendLead({
        listing_id: listing.id,
        name: fields.name.trim(),
        phone: fields.phone.trim(),
        email: fields.email.trim() || null,
        message: fields.message.trim() || null,
        consent: fields.consent,
        honeypot: fields.website,
        form_fill_ms: startedAt.current ? Date.now() - startedAt.current : 0,
        client_ts: Date.now(),
        page_url: window.location.origin + window.location.pathname, // no query string: it can hold personal details
      });
      track("enquiry_submitted", { listing_id: listing.id });
      setAccepted(answer);
      setStatus("sent");
    } catch (error) {
      setProblem(failure(error));
      setStatus("error");
    }
  }

  if (status === "sent") {
    return (
      <section ref={cardRef} aria-live="polite" className="rounded-[22px] border border-line bg-white p-6">
        <p className="flex items-center gap-2 text-xl font-medium tracking-[-0.02em]">
          <IconCheck className="size-5 text-ok" />
          Enquiry sent
        </p>
        <p className="mt-2 text-ink-soft">
          Thanks, {fields.name.trim()}. Our sales team will call you on {fields.phone.trim()} about {listing.project}.
        </p>
        {accepted?.otp && <PhoneCheck leadId={accepted.lead_id} otp={accepted.otp} />}
      </section>
    );
  }

  return (
    <section ref={cardRef} id="enquiry" aria-labelledby={headingId} className="scroll-mt-24 rounded-[22px] border border-line bg-white p-6">
      <h2 id={headingId} className="text-xl font-medium tracking-[-0.02em]">
        Talk to the sales team
      </h2>
      <p className="mt-1 text-sm text-muted">We&apos;ll call you back, usually within a day.</p>

      <form onSubmit={submit} className="relative mt-4 flex flex-col gap-3">
        <Field label="Your name">
          <input required autoComplete="name" value={fields.name} onChange={update("name")} className={inputClass} />
        </Field>
        <Field label="Mobile number">
          <input
            ref={phoneRef}
            required
            type="tel"
            inputMode="tel"
            autoComplete="tel"
            maxLength={24}
            aria-invalid={badPhone}
            aria-describedby={badPhone ? `${headingId}-phone` : undefined}
            value={fields.phone}
            onChange={update("phone")}
            className={inputClass}
          />
        </Field>
        {badPhone && (
          <p id={`${headingId}-phone`} role="alert" className="-mt-1 text-sm font-medium text-alert">
            {BAD_PHONE}
          </p>
        )}
        <Field label="Email (optional)">
          <input type="email" autoComplete="email" value={fields.email} onChange={update("email")} className={inputClass} />
        </Field>
        <Field label="Message">
          <textarea rows={3} value={fields.message} onChange={update("message")} className={inputClass} />
        </Field>

        {/* Honeypot: hidden from people and screen readers. Form bots fill in every field they find. */}
        <div aria-hidden="true" className="absolute -left-[9999px] top-0 h-px w-px overflow-hidden">
          <label>
            Website
            <input type="text" name="website" tabIndex={-1} autoComplete="off" value={fields.website} onChange={update("website")} />
          </label>
        </div>

        <label className="flex items-start gap-2 text-sm text-ink-soft">
          <input required type="checkbox" checked={fields.consent} onChange={update("consent")} className="mt-1 accent-blueprint" />
          You can call or WhatsApp me about this home.
        </label>

        {status === "error" && (
          <p role="alert" className="text-sm font-medium text-alert">
            {problem}
          </p>
        )}
        <button
          type="submit"
          disabled={status === "sending"}
          className="mt-1 rounded-full bg-marigold px-5 py-3 font-medium text-night transition-colors hover:bg-marigold-deep disabled:opacity-60"
        >
          {status === "sending" ? "Sending..." : "Send enquiry"}
        </button>
      </form>
    </section>
  );
}
