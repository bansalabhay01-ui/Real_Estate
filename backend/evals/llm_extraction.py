"""How well does the real LLM read a buyer's message? 20 messages in four languages, marked by code.

The pytest suite uses a stand-in LLM, so it checks our code, not the model. This script calls the real one. Run it by hand
after changing the model, the prompt or the patterns, and compare the numbers. From backend/, with the virtual environment:

    python evals/llm_extraction.py --patterns-only                     # the keyword patterns alone: no key, no cost
    python evals/llm_extraction.py                                     # the LLM, with the key in backend/.env
    python evals/llm_extraction.py --api https://leadops-api-pudl.onrender.com    # the deployed assistant: no key needed here

A message passes only when city, BHK, lowest and highest budget are all exactly right, with nothing extra. The 10 easy
messages must keep passing. The 10 hard ones were picked because the patterns get them wrong, so the patterns score 0 there
by design: that half shows what the LLM adds, not how often buyers write like this.

Groq's free plan allows 10 requests a minute and 100 a day for each model, so the script waits between messages. One try costs
20 requests with a key, or 40 through --api, where the assistant also writes a reply. No visitor ID is sent, so nothing is saved.
"""

import argparse
import logging
import os
import statistics
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

LAKH, CRORE = 100_000, 10_000_000
KEYS = ("city", "bhk", "budget_min", "budget_max")

# (level, language, message, the right answer)
CASES = [
    ("easy", "en", "Any 3 BHK flats in Hyderabad under 1.2 crore?", {"city": "Hyderabad", "bhk": 3, "budget_max": 120 * LAKH}),
    ("easy", "en", "Looking for a 2 bedroom apartment in Pune between 65 and 80 lakh",
     {"city": "Pune", "bhk": 2, "budget_min": 65 * LAKH, "budget_max": 80 * LAKH}),
    ("easy", "en", "4 BHK villa in Bangalore, up to 3 crore", {"city": "Bengaluru", "bhk": 4, "budget_max": 3 * CRORE}),
    ("easy", "hinglish", "Noida mein 2BHK dikhao, 70 lakh tak", {"city": "Noida", "bhk": 2, "budget_max": 70 * LAKH}),
    ("easy", "hinglish", "Mumbai mein teen BHK chahiye, 2 crore tak", {"city": "Mumbai", "bhk": 3, "budget_max": 2 * CRORE}),
    ("easy", "hi", "मुझे मुंबई में 1.5 करोड़ तक 2BHK चाहिए", {"city": "Mumbai", "bhk": 2, "budget_max": 150 * LAKH}),
    ("easy", "hi", "नोएडा में 3BHK दिखाओ, 95 लाख तक", {"city": "Noida", "bhk": 3, "budget_max": 95 * LAKH}),
    ("easy", "mr", "पुण्यात 85 लाखांपर्यंत 2BHK हवा आहे", {"city": "Pune", "bhk": 2, "budget_max": 85 * LAKH}),
    ("easy", "mr", "मला मुंबईत 3BHK पाहिजे, 2.5 कोटीपर्यंत", {"city": "Mumbai", "bhk": 3, "budget_max": 250 * LAKH}),
    ("easy", "mr", "हैदराबादमध्ये 2BHK दाखवा, 75 लाखांपर्यंत", {"city": "Hyderabad", "bhk": 2, "budget_max": 75 * LAKH}),
    # A change of mind, "a crore", sawa (1.25), "not more than", saadhe teen (3.5)
    ("hard", "en", "Not Pune any more, show me Noida instead. 2BHK, 70 lakh max", {"city": "Noida", "bhk": 2, "budget_max": 70 * LAKH}),
    ("hard", "en", "We need three bedrooms in Bangalore and can't go over a crore", {"city": "Bengaluru", "bhk": 3, "budget_max": CRORE}),
    ("hard", "hinglish", "Budget sawa crore tak hai, Pune mein 3BHK", {"city": "Pune", "bhk": 3, "budget_max": 125 * LAKH}),
    ("hard", "hinglish", "2BHK nahi, 3BHK chahiye Noida mein, 1 crore se zyada nahi", {"city": "Noida", "bhk": 3, "budget_max": CRORE}),
    ("hard", "hinglish", "Hyderabad mein 4BHK, saadhe teen crore tak", {"city": "Hyderabad", "bhk": 4, "budget_max": 350 * LAKH}),
    # "At least", dhai (2.5), paune do (1.75), deed (1.5), savva (1.25)
    ("hard", "hi", "पुणे में 3BHK चाहिए, बजट कम से कम 80 लाख", {"city": "Pune", "bhk": 3, "budget_min": 80 * LAKH}),
    ("hard", "hi", "हैदराबाद में ढाई करोड़ तक का 4BHK दिखाइए", {"city": "Hyderabad", "bhk": 4, "budget_max": 250 * LAKH}),
    ("hard", "hi", "मुंबई में 2BHK, पौने दो करोड़ तक", {"city": "Mumbai", "bhk": 2, "budget_max": 175 * LAKH}),
    ("hard", "mr", "दीड कोटीपर्यंत पुण्यात 3BHK हवा आहे", {"city": "Pune", "bhk": 3, "budget_max": 150 * LAKH}),
    ("hard", "mr", "मुंबईत दोन बेडरूमचं घर हवंय, सव्वा कोटीपर्यंत", {"city": "Mumbai", "bhk": 2, "budget_max": 125 * LAKH}),
]


def compared(details: dict) -> dict:
    return {key: details[key] for key in KEYS if details.get(key) is not None}


def ask_patterns(message: str) -> tuple[dict, bool]:
    from app.ai.extract import extract_details

    return extract_details(message), True


def ask_llm(message: str) -> tuple[dict, bool]:
    """(what LeadOps understood, whether the LLM answered). When the call fails LeadOps uses the patterns, and so does this."""
    from app.ai.extract import read_message

    found, raw = read_message(message)
    return found, bool(raw)


def ask_api(address: str):
    import httpx

    def ask(message: str) -> tuple[dict, bool]:
        response = httpx.post(f"{address.rstrip('/')}/chat", json={"message": message}, timeout=90)
        response.raise_for_status()
        answer = response.json()
        return answer["extracted"], answer["mode"] == "llm"

    return ask


def run(ask, tries: int, wait: float) -> dict:
    passed, always, answered, seconds = {"easy": 0, "hard": 0}, 0, 0, []
    for number, (level, language, message, right) in enumerate(CASES):
        marks = []
        for attempt in range(tries):
            if wait and (number or attempt):
                time.sleep(wait)
            start = time.perf_counter()
            details, from_llm = ask(message)
            seconds.append(time.perf_counter() - start)
            got = compared(details)
            marks.append(got == right)
            answered += from_llm
            if got != right or not from_llm:
                print(f"  {'right' if got == right else 'WRONG'}{'' if from_llm else ', the LLM did not answer'} | {message} | {got}")
        passed[level] += sum(marks)
        always += all(marks)
    return {"passed": passed, "always": always, "answered": answered, "total": len(CASES) * tries, "seconds": seconds}


def show(name: str, result: dict, tries: int) -> None:
    half = result["total"] // 2
    easy, hard = result["passed"]["easy"], result["passed"]["hard"]
    print(f"{name}: easy {easy}/{half}, hard {hard}/{half}, all {easy + hard}/{result['total']}")
    if tries > 1:
        print(f"  right every time: {result['always']}/{len(CASES)} messages")


def main() -> None:
    parser = argparse.ArgumentParser(description="Check how well the real LLM reads buyers' messages.")
    parser.add_argument("--patterns-only", action="store_true", help="only the keyword patterns: no key, no cost")
    parser.add_argument("--api", metavar="URL", help="ask a running backend instead of calling the LLM from here")
    parser.add_argument("--tries", type=int, default=1, help="how often each message is sent (default 1)")
    parser.add_argument("--wait", type=float, help="seconds between messages (default 15, or 30 with --api)")
    options = parser.parse_args()

    os.environ.setdefault("DATABASE_URL", "sqlite:///./leadops.db")
    from app.ai.llm_client import llm
    from app.db import init_db

    init_db()
    logging.basicConfig(level=logging.WARNING, format="  %(message)s")  # why a call failed, if one does
    show("Patterns alone", run(ask_patterns, 1, 0), 1)
    if options.patterns_only:
        return
    if not options.api and not llm.available():
        sys.exit("No LLM key is set. Put one in backend/.env, or use --api or --patterns-only.")

    tries = max(1, options.tries)
    wait = options.wait if options.wait is not None else 30 if options.api else 15
    print(f"\nAsking {options.api or llm.describe()}: {len(CASES) * tries} messages, about {len(CASES) * tries * wait / 60:.0f} minutes")
    result = run(ask_api(options.api) if options.api else ask_llm, tries, wait)
    show("With the LLM", result, tries)
    print(f"  the LLM answered {result['answered']} of {result['total']}")
    print(f"  seconds per message: usually {statistics.median(result['seconds']):.1f}, slowest {max(result['seconds']):.1f}")


if __name__ == "__main__":
    main()
