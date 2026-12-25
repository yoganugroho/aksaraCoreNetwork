"""The error format every module answers with (app/core/errors.py)."""

from app.core.errors import problem


def test_a_problem_names_its_type_and_fields():
    plain = problem(404, "not-found", "Not Found", "No such manuscript")
    body = {
        "type": "https://aksara.science/errors/not-found",
        "title": "Not Found",
        "status": 404,
        "detail": "No such manuscript",
    }
    assert (plain.status_code, plain.detail) == (404, body)

    fields = problem(422, "validation", "Invalid", "Check it", {"b": "B?", "a": "A?"})
    assert fields.detail["errors"] == [
        {"field": "b", "message": "B?"},
        {"field": "a", "message": "A?"},
    ]
