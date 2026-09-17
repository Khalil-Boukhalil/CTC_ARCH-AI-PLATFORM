import re

from .models import Modality, ModalityClassification


# Analysis is checked first so requests about an existing image never become
# generation requests merely because they also contain a visual noun.
IMAGE_ANALYSIS_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\b(explain|analy[sz]e|inspect|review|describe|interpret)\b.{0,60}\b(image|photo|picture|drawing|render(?:ing)?|diagram|plan)\b",
        r"\b(what (?:do you see|is shown|is in)|identify)\b.{0,60}\b(image|photo|picture|drawing|render(?:ing)?|diagram|plan)\b",
        r"\b(image|photo|picture|drawing|render(?:ing)?|diagram|plan)\b.{0,60}\b(explain|analy[sz]e|inspect|review|describe|interpret)\b",
    )
)

IMAGE_GENERATION_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\b(generate|create|make|produce|design|draw|render|visuali[sz]e)\b.{0,80}\b(image|picture|photo|illustration|artwork|render(?:ing)?|visuali[sz]ation|concept image)\b",
        r"\b(generate|create|make|produce|design|draw|render|visuali[sz]e)\b.{0,80}\b(photorealistic|cinematic|watercolor|sketch|3d)\b",
        r"\b(photorealistic|cinematic|watercolor|sketch|3d)\b.{0,80}\b(image|picture|photo|illustration|render(?:ing)?|visuali[sz]ation)\b",
    )
)


# Editing is only considered when the caller has already established that an
# authenticated image is available. This keeps phrases such as "change the
# schedule" on the text path and prevents an upload from being edited merely
# because it exists in the conversation.
IMAGE_EDITING_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\b(edit|modify|alter|retouch|rework|transform)\b.{0,100}\b(image|photo|picture|render(?:ing)?|visual|facade|interior|exterior|scene|design)\b",
        r"\b(change|replace|remove|add|swap|turn|convert)\b.{0,120}\b(facade|material|stone|brick|wood|concrete|window|door|frame|roof|lighting|scene|background|sky|landscap(?:e|ing)|object|element|image|photo|render(?:ing)?)\b",
        r"\bkeep\b.{0,100}\b(?:same|unchanged|everything)\b.{0,100}\b(?:but|except|while)\b",
        r"\bmake\b.{0,100}\b(facade|wall|window|frame|roof|material|lighting|scene|background|sky|landscap(?:e|ing))\b.{0,100}\b(?:black|white|stone|brick|wood|concrete|sunset|night|day|warmer|cooler|brighter|darker)\b",
    )
)


def classify_modality(prompt: str, *, has_image: bool = False) -> ModalityClassification:
    normalized_prompt = " ".join(prompt.split())

    if re.search(
        r"\b(image generation|image processing|image API|image model)\b",
        normalized_prompt,
        re.IGNORECASE,
    ):
        return ModalityClassification(
            modality=Modality.TEXT,
            reason="request discusses image technology rather than a visual asset",
        )

    if has_image:
        for pattern in IMAGE_EDITING_PATTERNS:
            if pattern.search(normalized_prompt):
                return ModalityClassification(
                    modality=Modality.IMAGE_EDITING,
                    reason="explicit image modification request with authenticated image context",
                )

    for pattern in IMAGE_ANALYSIS_PATTERNS:
        if pattern.search(normalized_prompt):
            return ModalityClassification(
                modality=Modality.IMAGE_ANALYSIS,
                reason="request asks to inspect or explain an existing image",
            )

    for pattern in IMAGE_GENERATION_PATTERNS:
        if pattern.search(normalized_prompt):
            return ModalityClassification(
                modality=Modality.IMAGE_GENERATION,
                reason="explicit visual creation request detected",
            )

    return ModalityClassification(
        modality=Modality.TEXT,
        reason="no explicit image creation or analysis request detected",
    )
