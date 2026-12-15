"""Conservative local parsing. Only completed, dated transactions enter the ledger."""
import re
from datetime import datetime

from ledger import paise

CATEGORY_MAP = {
    "ZOMATO": "food_delivery",
    "SWIGGY": "food_delivery",
    "AMAZON": "shopping",
    "FLIPKART": "shopping",
    "MYNTRA": "shopping",
    "MEESHO": "shopping",
    "SPOTIFY": "entertainment",
    "NETFLIX": "entertainment",
    "HOTSTAR": "entertainment",
    "PRIME": "entertainment",
    "BIG BAZAAR": "groceries",
    "DMART": "groceries",
    "BLINKIT": "groceries",
    "ZEPTO": "groceries",
    "DECATHLON": "fitness",
    "CULT": "fitness",
    "MAKEMYTRIP": "travel",
    "GOIBIBO": "travel",
    "IRCTC": "travel",
    "OLA": "travel",
    "UBER": "travel",
    "RAPIDO": "travel",
    "EMI": "emi",
    "LOAN": "emi",
    "SALARY": "income",
    "CREDITED": "income",
    "ELECTRICITY": "utilities",
    "BESCOM": "utilities",
    "BBMP": "utilities",
    "AIRTEL": "utilities",
    "JIO": "utilities",
    "BSNL": "utilities",
    "HOSPITAL": "healthcare",
    "PHARMACY": "healthcare",
    "APOLLO": "healthcare",
    "MEDPLUS": "healthcare",
}

DATE = re.compile(r"\b(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|\d{1,2}[- ](?:[A-Za-z]{3,9})[- ]\d{2,4})\b")
FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d-%m-%y", "%d-%b-%Y", "%d-%b-%y", "%d-%B-%Y")
CURRENCY = r"(?:₹|\bINR|\bRs\.?)\s*"
NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3}|\d+)(?:\.\d{1,2})?"
MONEY = CURRENCY + rf"({NUMBER})(?![\w]|[.,]\d)"
VERB = r"\b(debited|credited|paid|spent|deducted|received|withdrawn|transferred)\b"
BEFORE = re.compile(MONEY + r"\s*(?:has been |was |is )?" + VERB, re.I)
AFTER = re.compile(VERB + r"\s+(?:(?:by|of|with|for)\s+)?" + MONEY, re.I)
MERCHANT = re.compile(
    r"\b(?:at|to|from|for|towards)\s+(?!(?:a/c|acct|account|your|rs\.?|inr|upi)\b)"
    r"([a-z][a-z0-9 &'-]{0,79}?)(?=\s+(?:on|via|ref|avl|available|bal|upi|txn|at)\b|[.,;]|$)", re.I
)


class SMSIssue(ValueError):
    def __init__(self, reason, action="review"):
        self.action = action
        super().__init__(reason)


def _date(value):
    normalized = value.replace("/", "-").replace(" ", "-")
    for fmt in FORMATS:
        try:
            return datetime.strptime(normalized, fmt).date().isoformat()
        except ValueError:
            continue
    raise SMSIssue("invalid_date")


def _booking_date(text, supplied):
    dates = {_date(token) for token in DATE.findall(text)}
    if supplied is not None:
        dates.add(_date(supplied.strip()))
    if not dates:
        raise SMSIssue("missing_date")
    if len(dates) != 1:
        raise SMSIssue("conflicting_dates")
    return dates.pop()


def parse_sms(text: str, date: str = None) -> dict:
    text = " ".join(text.split())
    if re.search(r"\b(?:otp|failed|failure|declined|unsuccessful|cancelled|canceled|not (?:been )?(?:debited|credited))\b", text, re.I):
        raise SMSIssue("not_completed", "rejected")
    if re.search(r"\b(?:reversed|reversal|reversing|chargeback)\b", text, re.I):
        raise SMSIssue("reversal")
    if re.search(r"\b(?:pending|scheduled|processing|will be|to be|requested|due|initiated|autopay reminder|not paid|not received|not processed|could not|may be|would be|will not be|on hold)\b", text, re.I):
        raise SMSIssue("unconfirmed")
    if len(BEFORE.findall(text)) + len(AFTER.findall(text)) > 1:
        raise SMSIssue("multiple_transactions")
    match = BEFORE.search(text)
    if match:
        value, verb = match.groups()
    else:
        match = AFTER.search(text)
        if not match:
            raise SMSIssue("unrecognized_transaction", "rejected")
        verb, value = match.groups()
    try:
        amount = paise(value.replace(",", ""))
    except ValueError:
        raise SMSIssue("invalid_amount", "rejected") from None

    booked = _booking_date(text, date)
    merchant_match = MERCHANT.search(text[match.end():])
    if not merchant_match:
        raise SMSIssue("missing_merchant")
    merchant = merchant_match[1].strip().upper()
    credit = verb.lower() in {"credited", "received"}
    if verb.lower() == "transferred":
        destination = merchant_match[0].lower()
        if not destination.startswith(("to ", "from ")):
            raise SMSIssue("unclear_direction")
        credit = destination.startswith("from ")
    category = next((cat for key, cat in CATEGORY_MAP.items() if key in merchant), "other")
    return {
        "raw": text, "amount": amount / 100, "amount_paise": amount,
        "type": "credit" if credit else "debit",
        "merchant": merchant, "category": category, "date": booked, "parsed_by": "local",
    }
