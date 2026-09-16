import pytest

from router.modality import classify_modality
from router.models import Modality


@pytest.mark.parametrize(
    "prompt",
    [
        "Generate an image of Beirut",
        "Create a photorealistic house",
        "Make me an architectural concept image",
        "Generate a construction site visualization",
        "Create an image of a modern villa",
    ],
)
def test_image_generation_intent_is_detected(prompt):
    assert classify_modality(prompt).modality == Modality.IMAGE_GENERATION


@pytest.mark.parametrize(
    "prompt",
    [
        "Explain reinforced concrete design.",
        "Write an image processing function in Python.",
        "Explain the image generation API.",
        "The report contains an image appendix.",
    ],
)
def test_text_request_remains_text(prompt):
    assert classify_modality(prompt).modality == Modality.TEXT


@pytest.mark.parametrize(
    "prompt",
    [
        "Explain this image",
        "Analyze this drawing",
        "What do you see in this photo?",
        "Describe the image and identify construction defects.",
    ],
)
def test_image_analysis_is_not_generation(prompt):
    assert classify_modality(prompt).modality == Modality.IMAGE_ANALYSIS
