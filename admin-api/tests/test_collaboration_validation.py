import pytest
from pydantic import ValidationError

from collaboration import MemberCreate, MessageCreate, ProjectCreate


def test_member_roles_are_limited_to_editor_and_viewer():
    assert MemberCreate(email="EDITOR@Example.com", role="editor").email == "editor@example.com"
    assert MemberCreate(email="viewer@example.com", role="viewer").role == "viewer"
    with pytest.raises(ValidationError):
        MemberCreate(email="owner@example.com", role="owner")


def test_names_and_messages_are_trimmed_and_nonempty():
    assert ProjectCreate(name="  Bridge  ").name == "Bridge"
    assert MessageCreate(content="  status  ").content == "status"
    with pytest.raises(ValidationError):
        MessageCreate(content="   ")
