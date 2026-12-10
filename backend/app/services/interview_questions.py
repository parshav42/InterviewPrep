import re

from app.core.config import InterviewLanguage
from app.services.llm.interview_prompts import interview_format, normalized_text


OPENING_QUESTIONS = (
    "Could you tell me a little about yourself?",
    "Could you walk me through one experience from your work, studies, or projects that prepared you for {role}?",
)
OPENING_QUESTION_COUNT = len(OPENING_QUESTIONS)
INTERVIEW_CLOSING_TEXT = "That wraps up our interview. Thank you for your time. You'll see your feedback shortly."
INTERVIEW_CLOSINGS = {
    "en": INTERVIEW_CLOSING_TEXT,
    "hi": "आज का इंटरव्यू यहीं समाप्त होता है। आपके समय के लिए धन्यवाद। आपका फ़ीडबैक जल्द ही दिखेगा।",
}
HINDI_OPENINGS = (
    "क्या आप अपने बारे में थोड़ा बता सकते हैं?",
    "अपने काम, पढ़ाई या किसी प्रोजेक्ट का एक अनुभव बताइए जिसने आपको {role} के लिए तैयार किया।",
)
HINDI_TECHNICAL = (
    "किसी प्रोजेक्ट में लिया गया एक तकनीकी निर्णय समझाइए।",
    "इस काम में आपने कौन-सा टूल इस्तेमाल किया और वह कैसे काम आया?",
    "जब किसी समस्या का कारण स्पष्ट न हो, तो आप उसकी जाँच कैसे करते हैं?",
    "किसी समाधान को सौंपने से पहले आप उसकी जाँच कैसे करेंगे?",
    "अपने किसी तकनीकी प्रोजेक्ट में आप क्या सुधार करना चाहेंगे?",
    "किसी सिस्टम को ज़्यादा भरोसेमंद बनाने के लिए आप क्या करेंगे?",
    "किसी बदलाव से प्रदर्शन सुधरा या नहीं, यह आप कैसे मापेंगे?",
    "आप कैसे तय करेंगे कि नया समाधान बनाएँ या मौजूदा समाधान इस्तेमाल करें?",
)
HINDI_HR = (
    "आपको {role} में क्या दिलचस्प लगता है?",
    "आपके अनुभव का कौन-सा हिस्सा इस भूमिका में सबसे काम आएगा?",
    "किस तरह के माहौल में आप टीम के साथ सबसे अच्छा काम करते हैं?",
    "जब कई काम ज़रूरी हों, तो आप प्राथमिकता कैसे तय करते हैं?",
    "अपनी अगली भूमिका में आप कौन-सा कौशल विकसित करना चाहेंगे?",
    "किस तरह का फ़ीडबैक आपको बेहतर काम करने में मदद करता है?",
    "जब आपको मदद चाहिए होती है, तो आप अपनी टीम को कैसे बताते हैं?",
    "नई टीम में शामिल होने पर आप कैसे तालमेल बिठाते हैं?",
)
HINDI_BEHAVIORAL = (
    "किसी मुश्किल काम की ज़िम्मेदारी लेने का एक अनुभव बताइए।",
    "ऐसा अनुभव बताइए जब किसी साथी का काम करने का तरीका आपसे अलग था।",
    "कोई ऐसा काम बताइए जिसके लिए आपको कुछ नया जल्दी सीखना पड़ा।",
    "किसी असफलता का उदाहरण दीजिए जिससे आपके काम करने का तरीका बदला।",
    "ऐसा अनुभव बताइए जब आपने फ़ीडबैक के आधार पर अपने काम में बदलाव किया।",
    "काम पर किसी असहमति का उदाहरण दीजिए और बताइए कि आपने उसे कैसे संभाला।",
    "ऐसा समय बताइए जब आपने किसी समस्या को बढ़ने से पहले पहचान लिया।",
    "समय पर काम पूरा करने के लिए योजना बदलने का एक अनुभव बताइए।",
)

TECHNICAL_QUESTIONS = (
    "Could you explain a technical decision you made on a project relevant to {role}?",
    "Which tool have you used for work like this, and what makes it useful?",
    "How do you investigate a problem when the cause is unclear?",
    "How would you check that a solution works before handing it over?",
    "What improvement would you make to a technical project you have worked on?",
    "How would you improve the reliability of a tool or system you have worked on?",
    "What would you measure to tell whether a change improved performance?",
    "How would you decide between building a solution and using an existing one?",
    "How would you explain a technical trade-off to a teammate from another discipline?",
    "What steps would you take if a recent change caused a recurring error?",
)

HR_QUESTIONS = (
    "What draws you to work in {role}?",
    "Which part of your experience would you bring to this role?",
    "What kind of team environment helps you do your best work?",
    "How do you handle competing priorities?",
    "Which skill would you like to develop in your next role?",
    "What kind of feedback helps you improve?",
    "How do you communicate when you need support?",
    "What helps you adapt when you join a new team?",
    "What type of responsibility would you like to take on next?",
    "How do you keep your manager informed when priorities change?",
)

BEHAVIORAL_QUESTIONS = (
    "Tell me about a time you took ownership of a difficult task relevant to {role}.",
    "Tell me about a time you worked with someone who approached a problem differently.",
    "Describe a time you had to learn something quickly to finish an assignment.",
    "Tell me about a setback that changed how you approach your work.",
    "Describe a time you acted on feedback and what changed as a result.",
    "Tell me about a disagreement at work and how you handled it.",
    "Describe a time you spotted an issue before it became a larger problem.",
    "Tell me about a time you had to ask for help to reach a goal.",
    "Describe a situation where you had to change plans to meet a deadline.",
    "Tell me about a decision you made with incomplete information.",
)

QUESTION_BANKS = {
    "technical": tuple(("Technical", question) for question in TECHNICAL_QUESTIONS),
    "hr": tuple(("HR", question) for question in HR_QUESTIONS),
    "behavioral": tuple(("Behavioral", question) for question in BEHAVIORAL_QUESTIONS),
    "mixed": (
        ("Technical", "Could you describe a project from your resume that shows how you would approach work in {role}?"),
        ("HR", HR_QUESTIONS[2]),
        ("Behavioral", BEHAVIORAL_QUESTIONS[2]),
        ("Technical", TECHNICAL_QUESTIONS[3]),
        ("Behavioral", BEHAVIORAL_QUESTIONS[4]),
        ("HR", HR_QUESTIONS[6]),
        ("Technical", TECHNICAL_QUESTIONS[6]),
        ("Behavioral", BEHAVIORAL_QUESTIONS[6]),
        ("HR", HR_QUESTIONS[9]),
        ("Technical", TECHNICAL_QUESTIONS[9]),
    ),
}

QUESTION_FOUR = {
    "technical": {
        "beginner": "What simple test would you run to check that your work does what you expect?",
        "advanced": "How would you verify that a solution works under realistic load when your testing time is limited?",
    },
    "hr": {
        "beginner": "How do you decide which task to work on first?",
        "advanced": "How do you resolve competing priorities when several teams need your support?",
    },
    "behavioral": {
        "beginner": "Tell me about a time you made a mistake and what you learned.",
        "advanced": "Tell me about a setback where you had to balance different stakeholders' needs.",
    },
}

ANSWER_TOPICS = {
    "machine learning": r"machine learning|ml (?:pipeline|model)s?|training data",
    "event queues": r"(?:message |event )?queues?|kafka|rabbitmq",
    "database work": r"databases?|sql|postgres(?:ql)?|query plans?|database transactions?",
    "API work": r"apis?|fastapi|rest endpoints?",
    "testing": r"integration tests?|unit tests?|testing|test coverage",
    "production reliability": r"production services?|reliability|unreliable services?",
    "teamwork": r"teamwork|teammates?|collaboration",
}
HINDI_ANSWER_TOPICS = {
    "machine learning": ("मशीन लर्निंग", r"मशीन लर्निंग|मॉडल ट्रेनिंग"),
    "event queues": ("इवेंट क्यू", r"(?:इवेंट )?क्यू|काफ्का"),
    "database work": ("डेटाबेस", r"डेटाबेस|एस क्यू एल"),
    "API work": ("API", r"एपीआई|ए पी आई"),
    "testing": ("टेस्टिंग", r"टेस्टिंग|यूनिट टेस्ट|इंटीग्रेशन टेस्ट"),
    "production reliability": ("सिस्टम की विश्वसनीयता", r"विश्वसनीयता|प्रोडक्शन सर्विस"),
    "teamwork": ("टीमवर्क", r"टीमवर्क|टीम के साथ"),
}
SPECIFIC_EXPERIENCE = re.compile(r"\bi (?:built|created|designed|developed|implemented|led|tested|worked on|wrote)\b", re.IGNORECASE)

CODING_FOLLOWUPS = {
    "machine learning": (
        "Write a function that takes two equal-length lists of predicted and actual labels "
        "and returns the number of matching pairs."
    ),
    "event queues": "Write a function that counts how many times each event ID appears in a list.",
    "database work": (
        "Write an SQL query that uses a table named orders with a customer_id column "
        "to count the orders for each customer."
    ),
}

FOLLOWUP_PROBES = {
    "technical": (
        "what decision did you make about how to approach it?",
        "how did you check whether your approach worked?",
        "what would you change if you did it again?",
    ),
    "hr": (
        "which skill from that experience would you bring to this role?",
        "what did you learn about the kind of work you want to do?",
        "how did you communicate your progress to other people?",
    ),
    "behavioral": (
        "what did you personally do in that situation?",
        "what changed as a result of your actions?",
        "what would you do differently in a similar situation?",
    ),
}
HINDI_FOLLOWUP_PROBES = {
    "technical": (
        "उस काम में आपने कौन-सा तकनीकी फ़ैसला लिया?",
        "आपने कैसे जाँचा कि आपका तरीका काम कर रहा था?",
        "दोबारा वही काम करना पड़े तो आप क्या बदलेंगे?",
    ),
    "hr": (
        "उस अनुभव से सीखा कौन-सा कौशल इस भूमिका में काम आएगा?",
        "उस अनुभव से आपको किस तरह का काम पसंद है, इस बारे में क्या पता चला?",
        "आपने दूसरों को अपने काम की प्रगति कैसे बताई?",
    ),
    "behavioral": (
        "उस स्थिति में आपने खुद क्या किया?",
        "आपके काम का क्या असर हुआ?",
        "ऐसी स्थिति फिर आए तो आप क्या अलग करेंगे?",
    ),
}


def ready_question(
    interview_type: str, difficulty: str, number: int, role: str, language: InterviewLanguage = "en",
) -> tuple[str, str]:
    if language == "hi":
        if 1 <= number <= OPENING_QUESTION_COUNT:
            return "HR", HINDI_OPENINGS[number - 1].format(role=role)
        category = interview_format(interview_type)
        index = number - 3
        if category == "mixed":
            index, offset = divmod(index, 3)
            category = ("technical", "hr", "behavioral")[offset]
        questions = {"technical": HINDI_TECHNICAL, "hr": HINDI_HR, "behavioral": HINDI_BEHAVIORAL}[category]
        text = questions[index % len(questions)]
        return {"technical": "Technical", "hr": "HR", "behavioral": "Behavioral"}[category], text.format(role=role)
    if 1 <= number <= OPENING_QUESTION_COUNT:
        return "HR", OPENING_QUESTIONS[number - 1].format(role=role)
    questions = QUESTION_BANKS[interview_format(interview_type)]
    category, text = questions[(number - 1) % len(questions)]
    if number == 4:
        text = QUESTION_FOUR[category.casefold()].get(difficulty.casefold(), text)
    return category, text.format(role=role)


def related_question(
    answer: str, *, number: int, category: str, difficulty: str, role: str, asked: list[str],
    language: InterviewLanguage = "en",
) -> str | None:
    candidate_text = f" {normalized_text(answer)} "
    topic = next((
        label for label, pattern in ANSWER_TOPICS.items()
        if re.search(rf" (?:{pattern}) ", candidate_text)
        or (language == "hi" and re.search(rf" (?:{HINDI_ANSWER_TOPICS[label][1]}) ", candidate_text))
    ), None)
    category = category.casefold()
    if language == "hi":
        if number == 2 and not topic:
            return f"आपने अभी जो बताया, उससे जुड़ा एक अनुभव साझा कीजिए जिसने आपको {role} के लिए तैयार किया।"
        if not topic:
            return None
        reference = f"आपने {HINDI_ANSWER_TOPICS[topic][0]} का ज़िक्र किया। "
        probes = HINDI_FOLLOWUP_PROBES.get(category, ())
        if category == "technical" and difficulty.casefold() == "advanced":
            probes = ("उस काम में किन विकल्पों के बीच फ़ैसला करना सबसे मुश्किल था?", *probes)
        return next((reference + probe for probe in probes if not any(text.endswith(probe) for text in asked)), None)

    reference = f"You mentioned {topic}. " if topic else ""
    if category == "coding":
        task = CODING_FOLLOWUPS.get(topic)
        if task and not any(text.endswith(task) for text in asked):
            return reference + task
        return None
    if number == 2:
        if topic and SPECIFIC_EXPERIENCE.search(answer):
            return f"{reference}What was one decision you personally made in that work?"
        if topic:
            return f"{reference}Could you walk me through one experience in that area that prepared you for {role}?"
        return f"Building on what you just shared, could you walk me through one experience that prepared you for {role}?"

    if not topic:
        return None
    probes = FOLLOWUP_PROBES.get(category, ())
    if category == "technical" and difficulty.casefold() == "advanced":
        probes = ("what was the hardest trade-off you had to make?", *probes)
    for probe in probes:
        if not any(text.casefold().endswith(probe) for text in asked):
            return reference + probe[0].upper() + probe[1:]
    return None
