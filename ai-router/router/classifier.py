from .models import Classification, TaskCategory
from .rules import COMPILED_CATEGORY_RULES


def classify(prompt: str) -> Classification:
    normalized_prompt = " ".join(prompt.split())
    word_count = len(normalized_prompt.split())

    for category, patterns in COMPILED_CATEGORY_RULES:
        for pattern in patterns:
            if pattern.search(normalized_prompt):
                return Classification(
                    category=category,
                    reason=f"{category.value}-related keyword or phrase detected",
                    word_count=word_count,
                )

    return Classification(
        category=TaskCategory.GENERAL,
        reason="no specialized task signal detected",
        word_count=word_count,
    )

