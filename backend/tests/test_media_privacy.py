from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from trymypost_ai.infrastructure import candidate_resume
from trymypost_ai.integrations.image.image_service import get_media_dir

API = "/api/v1"
PDF = b"%PDF-1.4\n" + b"private resume content " * 200


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(candidate_resume, "APP_DATA_DIR", tmp_path)
    return tmp_path


def _upload(client) -> dict:
    response = client.post(f"{API}/candidate-profile/resume", files={"file": ("resume.pdf", PDF, "application/pdf")})
    assert response.status_code == 200, response.text
    return response.json()["resume"]


def test_uploaded_resumes_are_not_reachable_through_the_public_media_mount(make_user_client, api_app, data_dir):
    owner = make_user_client("ana@example.com")
    resume_id = _upload(owner)["id"]

    anonymous = TestClient(api_app)
    for url in (f"/media/candidate-resumes/{resume_id}", f"/media/private/candidate-resumes/{resume_id}", f"/media/{resume_id}"):
        assert anonymous.get(url).status_code == 404, url
        assert owner.get(url).status_code == 404, url


def test_resumes_are_stored_outside_the_media_directory(make_user_client, data_dir):
    resume_id = _upload(make_user_client("ana@example.com"))["id"]

    assert (data_dir / "private" / "candidate-resumes" / resume_id).read_bytes() == PDF
    assert not (data_dir / "media" / "candidate-resumes").exists()


def test_the_owner_can_still_read_the_resume_but_other_accounts_cannot(make_user_client, data_dir):
    ana, bob = make_user_client("ana@example.com"), make_user_client("bob@example.com")
    resume_id = _upload(ana)["id"]

    assert ana.get(f"{API}/candidate-profile/resume", params={"resume_id": resume_id, "offset": 0}).status_code == 200
    # Bob has no resume on his profile, so the id means nothing to him.
    assert bob.get(f"{API}/candidate-profile/resume", params={"resume_id": resume_id, "offset": 0}).status_code == 409


def test_a_legacy_resume_left_in_the_media_directory_is_never_served(api_app):
    legacy = get_media_dir() / "candidate-resumes"
    legacy.mkdir(parents=True, exist_ok=True)
    name = str(uuid4())
    (legacy / name).write_bytes(PDF)
    (get_media_dir() / "public.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    try:
        anonymous = TestClient(api_app)

        assert anonymous.get(f"/media/candidate-resumes/{name}").status_code == 404
        assert anonymous.get("/media/public.png").status_code == 200  # generated images still render
    finally:
        (legacy / name).unlink(missing_ok=True)
        (get_media_dir() / "public.png").unlink(missing_ok=True)


def test_legacy_resumes_are_moved_to_the_private_directory(data_dir):
    legacy = data_dir / "media" / "candidate-resumes"
    legacy.mkdir(parents=True)
    keep, ignore = str(uuid4()), "not-a-uuid.txt"
    (legacy / keep).write_bytes(PDF)
    (legacy / ignore).write_bytes(b"stray file")

    moved = candidate_resume.move_legacy_resumes()

    assert moved == 1
    assert (data_dir / "private" / "candidate-resumes" / keep).read_bytes() == PDF
    assert not (legacy / keep).exists()
    assert (legacy / ignore).exists()  # only resume files (UUID names) are touched
    assert candidate_resume.move_legacy_resumes() == 0  # idempotent


def test_moving_never_overwrites_an_existing_private_file(data_dir):
    name = str(uuid4())
    private = data_dir / "private" / "candidate-resumes"
    legacy = data_dir / "media" / "candidate-resumes"
    private.mkdir(parents=True)
    legacy.mkdir(parents=True)
    (private / name).write_bytes(b"current")
    (legacy / name).write_bytes(b"old")

    candidate_resume.move_legacy_resumes()

    assert (private / name).read_bytes() == b"current"


@pytest.mark.parametrize(
    "variant",
    [
        "Candidate-Resumes/{id}",
        "CANDIDATE-RESUMES/{id}",
        "./candidate-resumes/{id}",
        "%63andidate-resumes/{id}",
        "candidate-resumes%2F{id}",
        "/candidate-resumes/{id}",
        "images/../candidate-resumes/{id}",
        "private/candidate-resumes/{id}",
    ],
)
def test_path_variants_cannot_bypass_the_private_prefix(api_app, variant):
    legacy = get_media_dir() / "candidate-resumes"
    legacy.mkdir(parents=True, exist_ok=True)
    name = str(uuid4())
    (legacy / name).write_bytes(PDF)
    try:
        response = TestClient(api_app).get("/media/" + variant.format(id=name))

        assert response.status_code in (400, 404), variant
        assert b"private resume content" not in response.content
    finally:
        (legacy / name).unlink(missing_ok=True)
