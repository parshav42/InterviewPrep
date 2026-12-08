from app.services.llm.interview_prompts import interview_format


OPENING_QUESTIONS = (
    "Could you tell me a little about yourself?",
    "Could you walk me through one experience from your work, studies, or projects that prepared you for {role}?",
)
OPENING_QUESTION_COUNT = len(OPENING_QUESTIONS)
INTERVIEW_CLOSING_TEXT = "That wraps up our interview. Thank you for your time. You'll see your feedback shortly."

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


def ready_question(interview_type: str, difficulty: str, number: int, role: str) -> tuple[str, str]:
    if 1 <= number <= OPENING_QUESTION_COUNT:
        return "HR", OPENING_QUESTIONS[number - 1].format(role=role)
    questions = QUESTION_BANKS[interview_format(interview_type)]
    category, text = questions[(number - 1) % len(questions)]
    if number == 4:
        text = QUESTION_FOUR[category.casefold()].get(difficulty.casefold(), text)
    return category, text.format(role=role)
