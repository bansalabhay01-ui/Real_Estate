import { useEffect, useRef, useState } from "react";
import { eraseMyData, getHealth } from "../lib/api";
import { answerConsent, consentChoice, visitorIds } from "../lib/leadops";

function Part({ title, children }) {
  return (
    <section>
      <h2 className="text-title">{title}</h2>
      <div className="mt-2 flex flex-col gap-2 text-ink-soft">{children}</div>
    </section>
  );
}

export default function Privacy() {
  const [days, setDays] = useState(null);
  const [choice, setChoice] = useState(() => consentChoice());
  const [erased, setErased] = useState("idle"); // idle | erasing | done | nothing | failed
  const erasing = useRef(null); // the ID being deleted, kept for another try: the browser has forgotten it by then

  useEffect(() => {
    document.title = "Privacy notice | LeadOps Realty";
    getHealth()
      .then((health) => setDays(health.retention_days))
      .catch(() => {});
    return () => {
      document.title = "LeadOps Realty (demo)";
    };
  }, []);

  function change(granted) {
    answerConsent(granted);
    setChoice(granted ? "granted" : "denied");
  }

  async function erase() {
    erasing.current ??= visitorIds().visitor_id;
    const visitorId = erasing.current;
    setErased("erasing");
    change(false); // first: an event sent while the data is being deleted would start a new record
    try {
      if (visitorId) await eraseMyData(visitorId);
      erasing.current = null;
      setErased(visitorId ? "done" : "nothing");
    } catch (error) {
      if (error.status === 404) erasing.current = null;
      setErased(error.status === 404 ? "nothing" : "failed");
    }
  }

  const status = { granted: "You have agreed to tracking.", denied: "You have declined tracking." }[choice] ?? "You haven't chosen yet.";
  const button = "rounded-full border border-ink px-5 py-2 text-sm font-medium hover:bg-night hover:text-white disabled:border-line disabled:text-muted disabled:hover:bg-transparent";

  return (
    <article className="mx-auto flex max-w-3xl flex-col gap-10 px-5 pb-36 pt-14 sm:px-8">
      <header>
        <h1 className="text-section">Privacy notice</h1>
        <p className="mt-2 text-ink-soft">LeadOps Realty is a demo site. This notice shows how a real site using LeadOps treats your data under India&apos;s DPDP Act 2023.</p>
      </header>

      <Part title="What we record, if you agree">
        <ul className="list-disc space-y-1 pl-5">
          <li>The pages and homes you open, how long you stay, and whether you use the EMI calculator or floor plans.</li>
          <li>Counts of mouse moves, scrolls, touches and key presses. We never record what you type into a form.</li>
          <li>Your browser type, screen size, time zone and IP address.</li>
          <li>An anonymous ID in your browser, so a return visit is linked to the first one.</li>
          <li>What you tell the assistant, and the details you send in an enquiry.</li>
        </ul>
      </Part>

      <Part title="Why">
        <p>To suggest homes that fit, to let our sales team follow up with people who are really interested, and to keep out bots and fake enquiries.</p>
        <p>Phone numbers and email addresses are hidden before any text reaches an AI service, and your name is never sent to one.</p>
      </Part>

      <Part title="How long we keep it">
        <p>
          {days ? `Browsing and chat are deleted after ${days} days.` : "Browsing and chat are deleted automatically after a set period."} Enquiries older than that lose
          your name, number, email and message.
        </p>
      </Part>

      <Part title="Your choices">
        <p role="status">{status}</p>
        <div className="flex flex-wrap gap-2">
          <button type="button" disabled={choice === "granted"} onClick={() => change(true)} className={button}>
            Accept tracking
          </button>
          <button type="button" disabled={choice === "denied"} onClick={() => change(false)} className={button}>
            Decline tracking
          </button>
        </div>
      </Part>

      <Part title="Delete your data">
        <p>This removes everything linked to this browser: your visits, conversation and enquiries. It also turns tracking off.</p>
        <div>
          <button type="button" disabled={erased === "erasing"} onClick={erase} className={button}>
            {erased === "erasing" ? "Deleting..." : "Delete my data"}
          </button>
        </div>
        <p role="status" className="font-medium text-ink">
          {erased === "done" && "Your data has been deleted."}
          {erased === "nothing" && "We hold no data linked to this browser."}
        </p>
        {erased === "failed" && (
          <p role="alert" className="font-medium text-alert">
            That didn&apos;t work. Check your connection and try again.
          </p>
        )}
      </Part>
    </article>
  );
}
