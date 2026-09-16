import pytest

from app.intent import detect_artifact_intent


@pytest.mark.parametrize("prompt,kind", [
    ("Create an Excel BOQ from this information.", "xlsx"),
    ("Generate a spreadsheet with the cost comparison", "xlsx"),
    ("can you make an xlsx of the quantities", "xlsx"),
    ("Create a Word progress report for week 34", "docx"),
    ("Make this into a DOCX please", "docx"),
    ("Draft a word document summarising the meeting", "docx"),
    ("Create a PowerPoint presentation about this project", "pptx"),
    ("generate a powerpoint slides for this project , 5 slides", "pptx"),
    ("i need it as powerpoint", "pptx"),
    ("Make a presentation about the tender strategy", "pptx"),
    ("Export the estimate to Excel", "xlsx"),
    ("Turn these notes into a Word report", "docx"),
])
def test_explicit_requests_are_detected(prompt, kind):
    intent = detect_artifact_intent(prompt)
    assert intent.artifact is True
    assert intent.artifact_type == kind


@pytest.mark.parametrize("prompt", [
    "What is concrete?",
    "How do I write a SUM formula in Excel?",
    "Explain the difference between Word and Google Docs",
    "Analyze the attached spreadsheet and tell me the total",
    "Review this Word document for tone",
    "The presentation went well yesterday, thanks",
    "Summarize this presentation transcript",
    "Compare bids A and B on a normalized basis",
    "Give me feedback about this project",
    "you are talking so much",
    "",
])
def test_conversation_does_not_trigger_generation(prompt):
    assert detect_artifact_intent(prompt).artifact is False


def test_detection_is_deterministic_and_bounded():
    prompt = "Create an Excel file " + "with many details " * 2000
    first = detect_artifact_intent(prompt)
    assert first == detect_artifact_intent(prompt)
    assert first.artifact_type == "xlsx"
