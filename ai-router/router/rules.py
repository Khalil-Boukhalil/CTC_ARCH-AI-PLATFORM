import re

from .models import TaskCategory


# Rules are intentionally explicit and ordered from most specific to most general.
CATEGORY_RULES: tuple[tuple[TaskCategory, tuple[str, ...]], ...] = (
    (
        TaskCategory.CODING,
        (
            r"\b(code|coding|program|programming|debug|refactor)\b",
            r"\b(python|javascript|typescript|java|c\+\+|sql|api)\b",
            r"\b(function|class|algorithm|dockerfile|stack trace)\b",
        ),
    ),
    (
        TaskCategory.DOCUMENT,
        (
            r"\b(report|proposal|tender|business plan|project plan)\b",
            r"\b(document|specification|scope of work|method statement)\b",
        ),
    ),
    (
        TaskCategory.ANALYSIS,
        (
            r"\b(analy[sz]e|analysis|assess|assessment)\b",
            r"\b(compare|comparison|contrast|evaluate)\b",
            r"\b(risks?|mitigation|root cause|trade[- ]?offs?)\b",
        ),
    ),
    (
        TaskCategory.REASONING,
        (
            r"\b(reason|reasoning|deduce|infer)\b",
            r"\b(best solution|best approach|solve|step by step)\b",
            r"\b(why would|pros and cons|advantages and disadvantages)\b",
        ),
    ),
    (
        TaskCategory.WRITING,
        (
            r"\b(rewrite|rephrase|proofread|paraphrase)\b",
            r"\b(write|draft|compose|edit)\b.*\b(sentence|paragraph|email|message)\b",
            r"\b(improve|correct)\b.*\b(writing|grammar|sentence|text)\b",
        ),
    ),
)

COMPILED_CATEGORY_RULES = tuple(
    (category, tuple(re.compile(pattern, re.IGNORECASE) for pattern in patterns))
    for category, patterns in CATEGORY_RULES
)

DETAIL_SIGNALS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\b(detailed|comprehensive|in[- ]depth)\b",
        r"\b(sections?|recommendations?|executive summary)\b",
    )
)
