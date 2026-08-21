from router.config import Settings
from router.models import TaskCategory
from router.service import RoutingService


service = RoutingService(Settings())


def assert_route(prompt: str, category: TaskCategory, model: str) -> None:
    decision = service.decide(prompt)
    assert decision.category == category
    assert decision.selected_model == model


def test_simple_question_uses_small_model():
    assert_route("What is concrete?", TaskCategory.GENERAL, "ctc-qwen-small")


def test_coding_uses_strong_model():
    assert_route(
        "Write a Python function that calculates the total cost of a construction project.",
        TaskCategory.CODING,
        "ctc-qwen-strong",
    )


def test_analysis_uses_strong_model():
    assert_route(
        "Analyze the main risks of this construction project and compare possible mitigation strategies.",
        TaskCategory.ANALYSIS,
        "ctc-qwen-strong",
    )


def test_simple_rewriting_uses_small_model():
    assert_route(
        "Rewrite this sentence professionally: the project is late.",
        TaskCategory.WRITING,
        "ctc-qwen-small",
    )


def test_document_generation_uses_strong_model():
    assert_route(
        "Generate a detailed professional tender evaluation report.",
        TaskCategory.DOCUMENT,
        "ctc-qwen-strong",
    )


def test_long_general_prompt_uses_strong_model():
    prompt = "Explain the subject " + "with relevant context " * 55
    assert service.decide(prompt).selected_model == "ctc-qwen-strong"

