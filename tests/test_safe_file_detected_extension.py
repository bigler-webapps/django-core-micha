from types import SimpleNamespace

import pytest
from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile

from django_core_micha.fields import SafeFileField, SafeImageField
from django_core_micha.validators.upload import detect_mime, extension_for_detected_type

PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00"
    b"\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDAT"
    b"x\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _store(tmp_path, name, data, field_class=SafeFileField, **field_kwargs):
    field = field_class(
        allowed_mimes={"image/png"},
        max_size=10_000,
        storage=FileSystemStorage(location=str(tmp_path)),
        **field_kwargs,
    )
    field.set_attributes_from_name("upload")
    instance = SimpleNamespace(upload=None)
    file = field.attr_class(instance, field, name)
    file.file = SimpleUploadedFile(name, data)
    file._committed = False
    instance.upload = file
    field.pre_save(instance, add=True)
    return file


def test_polyglot_is_stored_with_detected_extension(tmp_path):
    file = _store(tmp_path, "evil.html", PNG_BYTES)

    assert file.name == "evil.png"
    assert (tmp_path / file.name).read_bytes() == PNG_BYTES
    assert not list(tmp_path.glob("*.html"))


def test_polyglot_extension_is_replaced_without_sanitizing(tmp_path):
    file = _store(tmp_path, "evil.html", PNG_BYTES, sanitize_filename=False)

    assert file.name == "evil.png"


def test_matching_extension_is_kept(tmp_path):
    file = _store(tmp_path, "photo.png", PNG_BYTES)

    assert file.name == "photo.png"


def test_committed_file_is_never_renamed(tmp_path):
    field = SafeFileField(allowed_mimes={"image/png"}, max_size=10_000)
    field.set_attributes_from_name("upload")
    instance = SimpleNamespace(upload=None)
    file = field.attr_class(instance, field, "legacy.html")
    file.file = SimpleUploadedFile("legacy.html", PNG_BYTES)
    file._committed = True
    instance.upload = file

    field.pre_save(instance, add=False)

    assert file.name == "legacy.html"


def test_image_field_polyglot_is_stored_with_detected_extension(tmp_path):
    file = _store(tmp_path, "evil.html", PNG_BYTES, field_class=SafeImageField)

    assert file.name == "evil.png"
    assert not list(tmp_path.glob("*.html"))


def test_undetectable_content_leaves_the_name_unchanged(tmp_path):
    data = b"plain bytes with no known signature"
    assert detect_mime(SimpleUploadedFile("note.html", data)) is None

    file = _store(tmp_path, "note.html", data)

    assert file.name == "note.html"
    assert (tmp_path / file.name).read_bytes() == data


@pytest.mark.parametrize(
    ("name", "mime", "expected"),
    [
        ("a.png", "image/png", "a.png"),
        ("a.PNG", "image/png", "a.PNG"),
        ("a.html", "image/png", "a.png"),
        ("a", "image/png", "a.png"),
        ("a.b.js", "application/pdf", "a.b.pdf"),
        ("a.html", None, "a.html"),
    ],
)
def test_extension_for_detected_type(name, mime, expected):
    assert extension_for_detected_type(name, mime) == expected
