"""NLP: a bilingual intent classifier (naive Bayes over character n-grams) and rule-based entity extraction."""

import re
from collections import Counter
from datetime import datetime, timedelta
from functools import cache
from math import exp, log

EXAMPLES = {
    "free_spots": """
        how many spots are free | are there any free spaces | is there a free spot now | is the car park full
        how many places are available | any parking left | show me empty bays | how many vip spots are free
        is there room to park | free parking right now
        რამდენი ადგილია თავისუფალი | არის თავისუფალი ადგილი | თავისუფალი ადგილები მაჩვენე | სავსეა პარკინგი
        არის ადგილი ახლა | რამდენი თავისუფალი ადგილი დარჩა | ვიპ ადგილი არის თავისუფალი | დარჩა სადმე ადგილი
        პარკინგზე ადგილები თუ არის | ცარიელი ადგილი თუ გაქვთ""",
    "price": """
        how much does parking cost | what is the price | how much for 3 hours | what are the rates | show tariffs
        price per hour | how much will i pay | what is the fee for two hours | is parking expensive | cost of vip parking
        რა ღირს პარკირება | რა ღირს საათი | რამდენი უნდა გადავიხადო | რა ტარიფია | ტარიფები მაჩვენე
        3 საათი რა დაჯდება | პარკირების საფასური | რა ფასი აქვს | რა დამიჯდება ორი საათი | ვიპ ადგილის ფასი""",
    "book": """
        book a spot tomorrow at 10 | reserve a space for me | i want to book parking | i need a parking place for tomorrow
        make a reservation | book a vip spot for 2 hours | can you reserve a bay near the library | save me a spot at 9
        i would like to reserve parking | book parking today at 15:00
        დამიჯავშნე ადგილი ხვალ 10 საათზე | მინდა დაჯავშნა | დაჯავშნე ადგილი | ადგილის დაჯავშნა მინდა
        დამიჯავშნე ვიპ ადგილი 2 საათით | შემინახე ადგილი ხვალისთვის | დაჯავშნე ბიბლიოთეკასთან
        მინდა დავჯავშნო პარკინგი | ჯავშანი მინდა დღეს 15:00 | ადგილი დამიჯავშნე""",
    "find_car": """
        where is my car | find my car | where did i park | i cannot find my vehicle | which spot is my car in
        locate car AA123BB | show the way to my car | where is AB-123-CD parked | i forgot where i parked | find vehicle
        სად არის ჩემი მანქანა | მიპოვე მანქანა | სად გავაჩერე მანქანა | ვერ ვპოულობ მანქანას
        რომელ ადგილზე დგას ჩემი მანქანა | სად დგას AA123BB | მანქანა ვერ ვიპოვე | დამავიწყდა სად დავაყენე
        მაჩვენე გზა მანქანამდე | ავტომობილის პოვნა""",
    "forecast": """
        will it be busy tomorrow at 10 | when is it less crowded | will there be space at 12 | how busy will it be later
        predict occupancy | when should i come | what time is it quiet | will it be full this evening
        expected load tomorrow | busiest hour
        ხვალ 10 საათზე იქნება ადგილი | როდის არის ნაკლები ხალხი | როდის ჯობს მოსვლა | იქნება გადატვირთული
        რამდენად დატვირთული იქნება საღამოს | პროგნოზი მაჩვენე | რომელ საათზეა თავისუფალი
        იქნება სავსე ხვალ | როდის მოვიდე | დატვირთვის პროგნოზი""",
    "cancel": """
        cancel my reservation | i want to cancel the booking | delete my booking | i am not coming cancel it
        remove reservation AA123BB | please cancel | call off my reservation | undo my booking
        გააუქმე ჯავშანი | ჯავშნის გაუქმება მინდა | გააუქმე ჩემი დაჯავშნა | აღარ მოვდივარ გააუქმე
        წაშალე ჯავშანი | მინდა გავაუქმო | ვეღარ მოვალ ჯავშანი გააუქმე | გაუქმება""",
    "help": """
        hello | hi | hey there | help | what can you do | how does this work | good morning | thanks | who are you
        გამარჯობა | დახმარება | რა შეგიძლია | როგორ მუშაობს | დამეხმარე | მადლობა | სალამი | ვინ ხარ""",
}
# Below either limit the assistant admits it did not understand. Off-topic messages consist mostly of
# n-grams the examples never use: on trial phrases real questions scored 0.79 and up, others mostly under 0.7.
CONFIDENT, FAMILIAR = 0.35, 0.7


PLATE = re.compile(r"\b([a-z]{2})[- ]?(\d{3})[- ]?([a-z]{2})\b", re.I)
WEEKDAYS = (
    ("monday", "ორშაბათ"), ("tuesday", "სამშაბათ"), ("wednesday", "ოთხშაბათ"), ("thursday", "ხუთშაბათ"),
    ("friday", "პარასკევ"), ("saturday", "შაბათ"), ("sunday", "კვირას"),
)
CATEGORY_WORDS = {
    "vip": r"\bvip\b|ვიპ", "ev": r"electric|\bev\b|charg|ელექტრო|დამტენ",
    "disabled": r"disab|accessib|wheelchair|შშმ|ეტლ",
}
BUILDING_WORDS = {"A": r"\bmain\b|მთავარ", "B": r"librar|ბიბლიოთეკ", "C": r"\bsport|\bgym\b|სპორტ"}
NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ერთი?": 1, "ორი?": 2, "სამი?": 3, "ოთხი?": 4, "ხუთი?": 5,
}


def _ngrams(text):
    """Pieces of 2 to 5 characters inside each word. ადგილი, ადგილის and ადგილზე share most of
    theirs, which is how one model copes with Georgian inflection without a dictionary."""
    return {
        word[i:i + n]
        for word in (f" {w} " for w in re.findall(r"\w+", text))
        for n in range(2, 6)
        for i in range(len(word) - n + 1)
    }


@cache
def _model():
    """Count in how many example phrases of each intent every n-gram occurs."""
    counts = {
        intent: Counter(
            gram
            for phrase in re.split(r"\||\n", block)
            for gram in _ngrams(PLATE.sub(" ", phrase.lower()))
        )
        for intent, block in EXAMPLES.items()
    }
    return counts, set().union(*counts.values())


def classify(text, smoothing=0.1):
    """Naive Bayes: P(intent | text) is proportional to the product of P(n-gram | intent)."""
    counts, vocabulary = _model()
    grams = _ngrams(text) & vocabulary
    if not grams:
        return dict.fromkeys(counts, 1 / len(counts))
    scores = {}
    for intent, seen in counts.items():
        total = seen.total() + smoothing * len(vocabulary)
        scores[intent] = sum(log((seen[g] + smoothing) / total) for g in grams)
    # Overlapping n-grams repeat the same evidence, so plain naive Bayes would always claim ~100%.
    # Averaging the evidence first keeps the ranking and gives usable probabilities.
    top = max(scores.values())
    odds = {intent: exp(3 * (score - top) / len(grams)) for intent, score in scores.items()}
    return {intent: o / sum(odds.values()) for intent, o in odds.items()}


def _day(text, now):
    for pattern, days in (
        (r"day after tomorrow|ზეგ", 2), (r"tomorrow|ხვალ", 1), (r"today|tonight|this evening|დღეს|ამაღამ", 0),
    ):
        if re.search(pattern, text):
            return now.date() + timedelta(days=days)
    for number, names in enumerate(WEEKDAYS):
        # \b keeps შაბათ (Saturday) from matching inside ორშაბათ (Monday)
        if any(re.search(rf"\b{name}", text) for name in names):
            return now.date() + timedelta(days=(number - now.weekday()) % 7 or 7)
    return None


def _clock(text):
    if m := re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", text):
        return int(m[1]), int(m[2])
    if m := re.search(r"\b(1[0-2]|[1-9])\s*(am|pm)\b", text):
        return int(m[1]) % 12 + 12 * (m[2] == "pm"), 0
    if m := re.search(r"\bat ([01]?\d|2[0-3])\b|\b([01]?\d|2[0-3])\s*(?:საათზე|-?ზე\b|საათისთვის)", text):
        hour = int(m[1] or m[2])
        return hour + 12 * (1 <= hour <= 7), 0  # "at 3" on a campus means 15:00
    return None


def _minutes(text):
    if re.search(r"half an hour|ნახევარი? საათით", text):
        return 30
    if m := re.search(r"\b(\d{1,2}(?:\.\d)?)\s*(?:hours?|hrs?|h|საათით|საათი|საათს)\b", text):
        return round(float(m[1]) * 60)
    if m := re.search(r"\b(\d{1,3})\s*(?:minutes?|mins?|წუთით|წუთი)\b", text):
        return int(m[1])
    return 60 if re.search(r"\ban hour\b", text) else None


def parse(message, now: datetime):
    """Return the intent, its probability and everything the message specifies."""
    text = message.lower()
    entities = {}
    if m := PLATE.search(text):
        entities["plate"] = "".join(m.groups()).upper()
    # Remove what identifies one car: the plate must not influence the intent.
    text = PLATE.sub(" ", text)
    for word, number in NUMBER_WORDS.items():
        text = re.sub(rf"\b{word}(?= (?:hour|საათ))", str(number), text)

    probabilities = classify(text)
    intent = max(probabilities, key=probabilities.get)
    grams = _ngrams(text)
    familiar = len(grams & _model()[1]) / len(grams) if grams else 0

    day, clock, minutes = _day(text, now), _clock(text), _minutes(text)
    if day or clock:
        hour, minute = clock or (10, 0)
        moment = datetime.combine(day or now.date(), datetime.min.time()).replace(hour=hour, minute=minute)
        if day is None and moment < now:  # "at 9" said in the evening means tomorrow
            moment += timedelta(days=1)
        entities["at"] = moment.isoformat(timespec="minutes")
    if minutes:
        entities["minutes"] = minutes
    for name, words in (("category", CATEGORY_WORDS), ("building", BUILDING_WORDS)):
        if found := next((value for value, pattern in words.items() if re.search(pattern, text)), None):
            entities[name] = found
    return {
        "intent": intent if probabilities[intent] >= CONFIDENT and familiar >= FAMILIAR else "unknown",
        "confidence": round(probabilities[intent], 2),
        "entities": entities,
    }
