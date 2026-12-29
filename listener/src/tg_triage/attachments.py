"""Image and document attachments for case issues (Assistant definition 12.8 and 12.14).

Documents (12.14) follow the same path as images but are accepted by extension and size only:
the file is never opened, unpacked or executed, and its content never decides anything.

Images and documents are staged as validated bytes for a single editor action.
Log lines carry counts, message IDs and exception class
names only: never file names, URLs, message text or tokens.
"""

import hashlib
import logging
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from . import ticket_templates

LOG = logging.getLogger(__name__)

ALLOWED_MIME = frozenset(("image/jpeg", "image/png", "image/webp"))
ALT_TEXT = "Ảnh"
VISION_MAX_IMAGES = 5
VISION_BUDGET = "vision_budget"

# 12.14: the only document types accepted. Fixed in code, not configurable. For each extension, the
# MIME types Telegram may report for it. The extension is read from the file name or, when the
# name has none, from the MIME; when both are present they must agree (the MIME alone is never trusted).
DOCUMENT_MIME = {
    "pdf": frozenset(("application/pdf", "application/x-pdf")),
    "docx": frozenset(("application/vnd.openxmlformats-officedocument.wordprocessingml.document",)),
    "xlsx": frozenset(("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",)),
    "pptx": frozenset(("application/vnd.openxmlformats-officedocument.presentationml.presentation",)),
    "txt": frozenset(("text/plain",)),
    "csv": frozenset(("text/csv", "application/csv", "text/x-csv", "application/vnd.ms-excel")),
    "md": frozenset(("text/markdown", "text/x-markdown", "text/x-web-markdown", "text/plain")),
    "json": frozenset(("application/json", "text/json")),
    "html": frozenset(("text/html", "application/xhtml+xml", "application/octet-stream")),
    "zip": frozenset(("application/zip", "application/x-zip-compressed", "application/x-zip")),
}
DOCUMENT_EXTENSIONS = frozenset(DOCUMENT_MIME)
# Executable / script extensions. Anything outside the allowlist is refused anyway; this set also
# refuses a name that carries one of them anywhere (`report.exe.pdf`).
DENIED_EXTENSIONS = frozenset((
    "exe", "bat", "cmd", "sh", "ps1", "msi", "apk", "js", "vbs", "jar", "dll", "scr", "com", "app",
    "dmg", "reg", "lnk", "php", "py"))
# MIME -> extension when the name has no extension (the first listed MIME of an extension wins).
_MIME_TO_EXTENSION = {mime: extension for extension, mimes in reversed(list(DOCUMENT_MIME.items()))
                      for mime in sorted(mimes)}
_MIME_TO_EXTENSION["text/plain"] = "txt"
_MIME_TO_EXTENSION.pop("application/octet-stream",None)  # Opaque MIME alone never identifies HTML.
_SAFE_URL = re.compile(r"https://[A-Za-z0-9._~/%+-]+")
_APPROVED_CREATION_EVIDENCE_REPO = "personalprojectjob/telegram-agent"


def creation_source_evidence_allowed(repo: str) -> bool:
    """The Owner approved original media and secret-filtered Evidence for this repo."""
    return isinstance(repo, str) and repo.casefold() == _APPROVED_CREATION_EVIDENCE_REPO


class AttachmentError(RuntimeError):
    """Attachment failure whose message never carries remote output or credentials."""


from .rules_pending_store import RulesHalt


class AttachmentAmbiguous(RulesHalt):
    """A release/upload write was attempted but its outcome is not verified."""


class UploadError(AttachmentError):
    pass


class ReleaseReadError(UploadError):
    """The release lookup failed before any release or upload write began."""


class DownloaderUnavailable(AttachmentError):
    pass


class UploaderUnavailable(AttachmentError):
    pass


class AttachmentUploader(Protocol):
    """Anything with these two methods can upload case images (a fake in tests)."""

    def begin_batch(self, tag: str) -> None:
        """Create the release for `tag` when it does not exist yet."""

    def upload(self, tag: str, path: Path, asset_name: str) -> str:
        """Upload `path` as `asset_name` and return its public asset URL."""


def _release_component(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", value)


def release_tag(case_key: str) -> str:
    """`attachments-<case_key>`; ':' is not valid in a git tag, so it becomes '_'."""
    return "attachments-" + _release_component(case_key)


def asset_name(message_id: int, ordinal: int, extension: str) -> str:
    return f"{int(message_id)}-{int(ordinal)}.{extension}"


def _creation_component(value) -> str:
    raw = str(value)
    readable = _release_component(raw).strip("._-")[:24] or "key"
    identity = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f"{readable}-{identity}"


def creation_release_tag(intent_id: str) -> str:
    return release_tag(f"repro-{_creation_component(intent_id)}")


def creation_asset_name(chat_key, message_id: int, kind: str, extension: str) -> str:
    """Use source identity and the fixed media slot, independent of download order."""
    suffixes = {"image": ("jpg", "png", "webp"), "document": DOCUMENT_MIME}
    if (kind not in suffixes or extension not in suffixes[kind]
            or type(message_id) is not int or message_id <= 0):
        raise ValueError("invalid creation attachment identity")
    return f"source-{_creation_component(chat_key)}-{message_id}-{kind}.{extension}"


def creation_asset_url(repo, intent_id, chat_key, message_id, asset_name, *, kind) -> str | None:
    """Reconstruct a ledger receipt only for the exact source and media slot."""
    if not isinstance(asset_name, str):
        return None
    extension = asset_name.rpartition(".")[2]
    try:
        expected = creation_asset_name(chat_key, message_id, kind, extension)
    except ValueError:
        return None
    if (asset_name != expected or not isinstance(repo, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo)):
        return None
    url = f"https://github.com/{repo}/releases/download/{creation_release_tag(intent_id)}/{asset_name}"
    return url if _SAFE_URL.fullmatch(url) else None


def document_extension(name, mime) -> str | None:
    """The allowlisted extension of a document, or None when it must be refused (12.14).

    Only the declared file name and MIME are used; the file itself is never looked at.
    """
    mime = mime.split(";")[0].strip().lower() if isinstance(mime, str) else None
    name = name.strip().rstrip(". ").lower() if isinstance(name, str) else None
    name = re.split(r"[\\/]", name)[-1] if name else None
    name_extension = None
    if name and "." in name:
        parts = name.split(".")[1:]
        if any(part.strip() in DENIED_EXTENSIONS for part in parts):
            return None
        name_extension = parts[-1].strip()
        if name_extension=='htm':name_extension='html'
    if name_extension is not None:
        if name_extension not in DOCUMENT_EXTENSIONS:
            return None
        if mime is not None and mime not in DOCUMENT_MIME[name_extension]:
            return None
        return name_extension
    return _MIME_TO_EXTENSION.get(mime) if mime else None


def sniff_extension(path) -> str | None:
    """Detect JPG/PNG/WEBP from magic bytes, never from names or Telegram metadata."""
    try:
        with open(path, "rb") as stream:
            head = stream.read(16)
    except OSError:
        return None
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


class GhCliUploader:
    """Upload through the `gh` CLI. argv is a list (no shell); the token goes via env only."""

    def __init__(self, repo, token, *, runner=subprocess.run, executable=None, timeout=120):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            raise ValueError("GH_REPO: expected owner/repo")
        if not token.strip() or any(ord(ch) < 32 or ord(ch) == 127 for ch in token):
            raise ValueError("GH_TOKEN: expected non-empty token without control characters")
        self.repo = repo
        self._token = token
        self._runner = runner
        self._executable = executable
        self._timeout = timeout

    def _run(self, *arguments):
        executable = self._executable or shutil.which("gh")
        if executable is None:
            raise UploadError("gh executable not found")
        env = {**os.environ, "GH_HOST": "github.com", "GH_TOKEN": self._token,
               "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"}
        try:
            completed = self._runner(
                [executable, *arguments], env=env, capture_output=True, timeout=self._timeout,
                check=False, shell=False, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            # Do not chain: the original exception text could echo argv or output.
            raise UploadError("gh could not be run") from None
        return completed.returncode

    def begin_batch(self, tag):
        try:
            viewed = self._run("release", "view", tag, "--repo", self.repo)
        except UploadError:
            raise ReleaseReadError('release lookup failed before write') from None
        if viewed == 0:
            return
        code = self._run("release", "create", tag, "--repo", self.repo,
                         "--title", tag, "--notes", "Ảnh đính kèm tự động từ tg-triage",
                         "--latest=false")
        if code != 0:
            raise UploadError("gh release create failed")

    def upload(self, tag, path, asset):
        if Path(path).name != asset:
            raise UploadError("asset name must equal the file name")
        if self._run("release", "upload", tag, str(path), "--repo", self.repo, "--clobber") != 0:
            raise UploadError("gh release upload failed")
        return f"https://github.com/{self.repo}/releases/download/{tag}/{asset}"


@dataclass
class AttachmentResult:
    staged: list = field(default_factory=list, repr=False, kw_only=True)
    images: list = field(default_factory=list)   # [(alt text, url)] for the issue body
    notes: list = field(default_factory=list)    # fixed, code-written Vietnamese notes
    dry_run_count: int = 0                       # images that passed validation in dry-run
    attempted: int = 0                           # images found on candidate messages
    documents: list = field(default_factory=list)  # [(sender's file name or None, url)] (12.14)
    documents_dry_run: int = 0                   # documents that passed validation in dry-run
    image_skips: list = field(default_factory=list)  # (chat_id, message_id, reason)
    image_failures: list = field(default_factory=list)  # (chat_id, message_id, exception class)


class AttachmentProcessor:
    def __init__(self, settings, store, *, repo="", downloader=None, uploader=None, strict_uploads=False, editor=None):
        self.settings = settings
        self.store = store
        self.repo = repo
        self.downloader = downloader
        self.editor = editor
        self.uploader = uploader
        self.strict_uploads = strict_uploads

    def prepare_images(self, case_key, messages):
        """Private, bounded batch shared by vision and upload; caller must close it."""
        return PreparedImages(self, case_key, messages)

    def capture_proof(self, case_key, messages, *, prepared=None, document_reads=()):
        """Immutable downloaded-byte receipts; this never claims model viewing."""
        import hashlib
        result=AttachmentResult(); proof={}
        with tempfile.TemporaryDirectory(prefix='tg-triage-proof-') as folder:
            directory=Path(folder); os.chmod(directory,0o700)
            for message in messages:
                for kind,enabled in (('image',message.has_image),('document',message.has_document)):
                    if not enabled: continue
                    if kind=='image' and self.settings.max_per_case<=0:
                        accepted=[]
                    elif kind=='image':
                        accepted=self._download(case_key,[message],directory,result,limit=1,reuse=prepared)
                    else:
                        accepted=self._download_documents([message],directory,result,document_reads)
                    key=f'{kind}:{message.message_id}'
                    proof[key]=({'sha256':hashlib.sha256(accepted[0][1].read_bytes()).hexdigest(),
                                 'byte_count':accepted[0][1].stat().st_size} if accepted and accepted[0][1].stat().st_size<=self.settings.max_bytes else None)
        return proof

    @staticmethod
    def _check_asset_proofs(images,documents,proof,required):
        from .rules_pending_store import RulesHalt
        import hashlib
        actual={f'{kind}:{message.message_id}' for kind,accepted in (('image',images),('document',documents)) for message,path in accepted}
        if not required<=actual:
            raise RulesHalt('attachment bytes unavailable for saved lifecycle proof; write refused')
        for kind,accepted in (('image',images),('document',documents)):
            for message,path in accepted:
                expected=proof.get(f'{kind}:{message.message_id}')
                if (not isinstance(expected,dict) or set(expected)!={'sha256','byte_count'}
                        or type(expected['byte_count']) is not int
                        or expected['byte_count']!=path.stat().st_size
                        or expected['sha256']!=hashlib.sha256(path.read_bytes()).hexdigest()):
                    raise RulesHalt('attachment bytes do not match saved lifecycle proof; write refused')

    def _restore_creation_assets(self, case_key, intent_id, messages, result):
        by_key = {(m.chat_id, m.message_id): m for m in messages}
        with self.store._lock:
            receipts = self.store.connection.execute("""SELECT chat_id,message_id,asset_name,status
                FROM attachments WHERE case_key=? ORDER BY id""", (case_key,)).fetchall()
        seen = {"image": set(), "document": set()}
        for chat_id, message_id, name, status in receipts:
            key = (chat_id, message_id)
            message = by_key.get(key)
            matches = [(kind, url) for kind in seen
                       if message is not None and getattr(message, f"has_{kind}")
                       and (url := creation_asset_url(self.repo, intent_id, *key, name, kind=kind))]
            if len(matches) != 1 or status not in ("uploaded", "prewrite_error"):
                raise AttachmentAmbiguous("creation attachment receipt is unproven")
            kind, url = matches[0]
            if key in seen[kind]:
                raise AttachmentAmbiguous("duplicate creation attachment receipt")
            seen[kind].add(key)
            if status == "prewrite_error":
                result.notes.append("Một tệp đính kèm chưa tải lên được ở lần xử lý trước.")
            elif kind == "image":
                result.images.append((f"{ALT_TEXT} {len(result.images) + 1}", url))
            else:
                result.documents.append((message.document_name, url))
        return seen

    @staticmethod
    def _name_creation_assets(accepted, kind):
        result = []
        for message, path in accepted:
            name = creation_asset_name(message.chat_id, message.message_id, kind, path.suffix[1:])
            destination = path.with_name(name)
            path.rename(destination)
            result.append((message, destination))
        return result

    def process(self, case_key, messages, *, live, prepared=None, document_reads=(), asset_proofs=None,
                intent_id=None, private_images=False) -> AttachmentResult:
        result = AttachmentResult()
        limits = self.settings
        candidates = [m for m in messages if m.has_image] if limits.max_per_case > 0 else []
        documents = ([m for m in messages if m.has_document]
                     if limits.max_documents_per_case > 0 else [])
        image_limit, document_limit = limits.max_per_case, limits.max_documents_per_case
        if intent_id is not None and live:
            if not creation_source_evidence_allowed(self.repo):
                raise RulesHalt("creation evidence is not approved for the destination repository")
            uploader_repo = getattr(self.uploader, "repo", self.repo)
            if not isinstance(uploader_repo, str) or uploader_repo.casefold() != self.repo.casefold():
                raise RulesHalt("creation attachment uploader destination changed")
            seen = self._restore_creation_assets(case_key, intent_id, messages, result)
            candidates = [m for m in candidates if (m.chat_id, m.message_id) not in seen["image"]]
            documents = [m for m in documents if (m.chat_id, m.message_id) not in seen["document"]]
            image_limit = max(0, image_limit - len(result.images))
            document_limit = max(0, document_limit - len(result.documents))
        if not candidates and not documents:
            if asset_proofs is not None and any(m.has_attachment for m in messages):
                raise RulesHalt('configured attachment gates no longer permit saved assets; write refused')
            return result
        result.attempted = len(candidates)
        directory = Path(tempfile.mkdtemp(prefix="tg-triage-"))
        try:
            os.chmod(directory, 0o700)
            if prepared is None:
                accepted = self._download(case_key, candidates, directory, result,
                                          limit=image_limit) if candidates else []
            else:
                accepted = self._download(case_key, candidates, directory, result, reuse=prepared) if candidates else []
                seen = {(m.chat_id, m.message_id) for m, _ in prepared.accepted}
                unseen = sum((m.chat_id, m.message_id) not in seen for m, _ in accepted)
                if unseen:
                    result.notes.append(ticket_templates.active().render(
                        "_common.md", "note.unseen_images", {"count": str(unseen)}))
            accepted_documents = (self._download_documents(documents, directory, result, document_reads,
                                                           limit=document_limit)
                                  if documents else [])
            if asset_proofs is not None:
                self._check_asset_proofs(accepted,accepted_documents,asset_proofs,
                    {f'image:{m.message_id}' for m in candidates[:limits.max_per_case]} |
                    {f'document:{m.message_id}' for m in documents[:limits.max_documents_per_case]})
            if not live:
                result.dry_run_count = len(accepted)
                result.documents_dry_run = len(accepted_documents)
                return result
            if private_images:  # Keep original Telegram media out of both publication paths.
                accepted = []
            if self.editor is not None and (accepted or accepted_documents):
                if not self.editor or getattr(self.editor, "repo", None) != self.repo:
                    raise RulesHalt("Attachment editor unavailable for this destination")
                from .editor_publish import stage
                try:
                    stage(result, accepted, accepted_documents)
                except Exception:
                    raise RulesHalt("Cannot verify staged media") from None
                return result
            if intent_id is not None:
                accepted = self._name_creation_assets(accepted, "image")
                accepted_documents = self._name_creation_assets(accepted_documents, "document")
            state = {"ensured": False}   # one `release view/create` per case, images and documents
            if accepted:
                self._upload(case_key, accepted, result, state, intent_id=intent_id)
            if accepted_documents:
                self._upload_documents(case_key, accepted_documents, result, state, intent_id=intent_id)
            if asset_proofs is not None and (len(result.images)!=len(accepted) or len(result.documents)!=len(accepted_documents)):
                raise RulesHalt('required saved assets did not complete upload; write refused')
        finally:
            # Temporary files never outlive the case, whether or not upload worked.
            shutil.rmtree(directory, ignore_errors=True)
        return result

    def _download(self, case_key, candidates, directory, result, *, limit=None,
                  limit_reason="vượt giới hạn số ảnh", reuse=None, label="Images"):
        """Validate each image; every skipped image is counted by reason, never named."""
        limits = self.settings
        skipped = {"vượt giới hạn số ảnh": 0, "quá dung lượng cho phép": 0,
                   "sai định dạng (chỉ nhận JPG, PNG, WEBP)": 0, "không tải được": 0}
        limit = limits.max_per_case if limit is None else limit
        accepted = []
        reused = {(m.chat_id, m.message_id): p for m, p in reuse.accepted} if reuse else {}
        previous = {item[:2]: item for item in reuse.result.image_skips if item[2] != VISION_BUDGET} if reuse else {}
        failures = {item[:2]: item for item in reuse.result.image_failures} if reuse else {}
        candidates = sorted(candidates, key=lambda m: (m.chat_id, m.message_id) not in reused)
        for message in candidates:
            key = (message.chat_id, message.message_id)
            if key in previous:
                item = previous[key]
                result.image_skips.append(item)
                skipped[item[2]] += 1
                if key in failures:
                    result.image_failures.append(failures[key])
                continue
            if len(accepted) >= limit:
                skipped["vượt giới hạn số ảnh"] += 1
                result.image_skips.append((*key, limit_reason))
                continue
            if key in reused:
                accepted.append((message, reused[key]))
                continue
            if message.image_size is not None and message.image_size > limits.max_bytes:
                skipped["quá dung lượng cho phép"] += 1
                result.image_skips.append((message.chat_id, message.message_id, "quá dung lượng cho phép"))
                continue
            if message.image_mime is not None and message.image_mime not in ALLOWED_MIME:
                skipped["sai định dạng (chỉ nhận JPG, PNG, WEBP)"] += 1
                result.image_skips.append((message.chat_id, message.message_id, "sai định dạng (chỉ nhận JPG, PNG, WEBP)"))
                continue
            try:
                if self.downloader is None:
                    raise DownloaderUnavailable("no downloader configured")
                workdir = directory / f'image-{message.chat_id}-{message.message_id}'
                workdir.mkdir(mode=0o700, exist_ok=True)
                downloaded = self.downloader(message.chat_id, message.message_id, workdir)
                if downloaded is None:
                    skipped["không tải được"] += 1
                    result.image_skips.append((message.chat_id, message.message_id, "không tải được"))
                    continue
                downloaded = Path(downloaded)
                resolved = downloaded.resolve()
                if (downloaded.is_symlink() or not resolved.is_file()
                        or workdir.resolve() not in resolved.parents):
                    raise AttachmentError("downloaded image outside work directory")
                if downloaded.stat().st_size > limits.max_bytes:
                    skipped["quá dung lượng cho phép"] += 1
                    result.image_skips.append((message.chat_id, message.message_id, "quá dung lượng cho phép"))
                    continue
                extension = sniff_extension(downloaded)
                if extension is None:
                    skipped["sai định dạng (chỉ nhận JPG, PNG, WEBP)"] += 1
                    result.image_skips.append((message.chat_id, message.message_id, "sai định dạng (chỉ nhận JPG, PNG, WEBP)"))
                    continue
                final = directory / asset_name(message.message_id, len(accepted) + 1, extension)
                os.replace(downloaded, final)
            except Exception as error:
                result.image_failures.append((message.chat_id, message.message_id, type(error).__name__))
                LOG.warning("Attachment download failed message_id=%s exception=%s",
                            message.message_id, type(error).__name__)
                skipped["không tải được"] += 1
                result.image_skips.append((message.chat_id, message.message_id, "không tải được"))
                continue
            accepted.append((message, final))
        def ids(items):
            return ",".join(f"{chat}:{message}" for chat, message in items[:20])

        LOG.info("%s found=%s accepted=%s skipped_limit=%s skipped_size=%s skipped_type=%s "
                 "failed=%s accepted_ids=%s skipped_ids=%s", label, len(candidates), len(accepted),
                 skipped["vượt giới hạn số ảnh"], skipped["quá dung lượng cho phép"],
                 skipped["sai định dạng (chỉ nhận JPG, PNG, WEBP)"], skipped["không tải được"],
                 ids([(m.chat_id, m.message_id) for m, _ in accepted]),
                 ids([(chat, message) for chat, message, _ in result.image_skips]))
        result.notes.extend(self._image_notes(result.image_skips, result.image_failures))
        return accepted

    @staticmethod
    def _image_notes(skips, failures):
        reasons = ("vượt giới hạn số ảnh", "quá dung lượng cho phép",
                   "sai định dạng (chỉ nhận JPG, PNG, WEBP)", "không tải được")
        notes = []
        if failures:
            notes.append(f"Ảnh đính kèm không tải được: {failures[0][2]}")
        for reason in reasons:
            count = sum(item[2] == reason for item in skips)
            if count and not (reason == "không tải được" and failures):
                notes.append(f"Ảnh bị bỏ qua ({count} ảnh): {reason}")
        return notes

    def _upload(self, case_key, accepted, result, state=None, *, intent_id=None):
        tag = release_tag(case_key) if intent_id is None else creation_release_tag(intent_id)
        state = state if state is not None else {"ensured": False}
        try:
            if self.uploader is None:
                raise UploaderUnavailable("no uploader configured")
            for index, (message, path) in enumerate(accepted):
                call_id = self.store.reserve_attachment_call(
                    case_key, message.message_id, path.name, self.settings.max_per_hour, chat_id=message.chat_id)
                if call_id is None:
                    result.notes.append(
                        f"Ảnh bị bỏ qua ({len(accepted) - index} ảnh): đạt giới hạn ảnh mỗi giờ")
                    break
                try:
                    if not state["ensured"]:
                        self.uploader.begin_batch(tag)
                        state["ensured"] = True
                    url = self.uploader.upload(tag, path, path.name)
                    if not isinstance(url, str) or not _SAFE_URL.fullmatch(url):
                        raise UploadError("invalid asset url")
                    if intent_id is not None and url != creation_asset_url(self.repo, intent_id,
                            message.chat_id, message.message_id, path.name, kind="image"):
                        raise UploadError("unexpected creation asset url")
                except ReleaseReadError:
                    # Only the release lookup, before begin_batch succeeds,
                    # proves that no write was attempted. The same exception
                    # from an uploader after that point is not such proof.
                    if state["ensured"]:
                        try:
                            self.store.finish_attachment(call_id, "ambiguous")
                        finally:
                            if self.strict_uploads:
                                raise AttachmentAmbiguous('attachment outcome is unresolved; Owner inspection required') from None
                    else:
                        try:
                            self.store.finish_attachment(call_id, "prewrite_error")
                        except Exception:
                            if self.strict_uploads:
                                raise AttachmentAmbiguous('attachment ledger outcome unresolved; Owner inspection required') from None
                            raise
                    raise
                except Exception:
                    try:
                        self.store.finish_attachment(call_id, "ambiguous")
                    finally:
                        if self.strict_uploads:
                            raise AttachmentAmbiguous('attachment outcome is unresolved; Owner inspection required') from None
                    raise
                try:
                    self.store.finish_attachment(call_id, "uploaded")
                except Exception:
                    if self.strict_uploads:
                        raise AttachmentAmbiguous('attachment outcome is unresolved; Owner inspection required') from None
                    raise
                result.images.append((f"{ALT_TEXT} {len(result.images) + 1}", url))
        except AttachmentAmbiguous:
            raise
        except Exception as error:
            # One attempt per image; the first failure stops the batch (no retry loop).
            LOG.warning("Attachment upload failed images=%s exception=%s",
                        len(accepted), type(error).__name__)
            result.notes.append(f"Ảnh đính kèm không tải được: {type(error).__name__}")

    def _download_documents(self, candidates, directory, result,document_reads=(), *, limit=None):
        """Validate each document by name, MIME and size only (12.14); count every refusal by reason.

        Nothing here opens, unpacks or executes a file, and nothing logs a file name.
        """
        limits = self.settings
        limit = limits.max_documents_per_case if limit is None else limit
        skipped = {"type": 0, "limit": 0, "size": 0, "failed": 0}
        accepted, failure = [], None
        for message in candidates:
            extension = document_extension(message.document_name, message.document_mime)
            if extension is None:
                skipped["type"] += 1
                continue
            if len(accepted) >= limit:
                skipped["limit"] += 1
                continue
            if message.document_size is not None and message.document_size > limits.max_bytes:
                skipped["size"] += 1
                continue
            try:
                if self.downloader is None:
                    raise DownloaderUnavailable("no downloader configured")
                workdir = directory / f'document-{message.chat_id}-{message.message_id}'
                workdir.mkdir(mode=0o700, exist_ok=True)
                downloaded = self.downloader(message.chat_id, message.message_id, workdir)
                if downloaded is None:
                    skipped["failed"] += 1
                    continue
                downloaded = Path(downloaded)
                # Telethon names the file after the sender's file name: it must have stayed inside
                # the private work directory and be a plain file (no link, no directory).
                resolved = downloaded.resolve()
                if (downloaded.is_symlink() or not resolved.is_file()
                        or workdir.resolve() not in resolved.parents):
                    raise AttachmentError("downloaded file outside work directory")
                if downloaded.stat().st_size > limits.max_bytes:
                    skipped["size"] += 1
                    continue
                read=next((r for r in document_reads if r['message_id']==message.message_id and
                           (r.get('chat_id') is None or r.get('chat_id')==message.chat_id) and r.get('read_status')=='read'),None)
                if read is not None:
                    import hashlib
                    if downloaded.stat().st_size!=read['byte_count'] or hashlib.sha256(downloaded.read_bytes()).hexdigest()!=read['sha256']:
                        result.notes.append('Tài liệu tải lại không khớp nội dung đã đọc; tệp này không được đính kèm.')
                        skipped['failed']+=1
                        continue
                final = directory / asset_name(message.message_id, len(accepted) + 1, extension)
                os.replace(downloaded, final)
            except Exception as error:
                failure = failure or type(error).__name__
                LOG.warning("Document download failed message_id=%s exception=%s",
                            message.message_id, type(error).__name__)
                skipped["failed"] += 1
                continue
            accepted.append((message, final))
        LOG.info("Documents found=%s accepted=%s rejected_type=%s rejected_limit=%s rejected_size=%s "
                 "failed=%s", len(candidates), len(accepted), skipped["type"], skipped["limit"],
                 skipped["size"], skipped["failed"])
        if failure:
            result.notes.append(f"Tài liệu không tải được: {failure}")
        reasons = (("type", "định dạng không được nhận"), ("limit", "vượt giới hạn số tài liệu"),
                   ("size", "quá dung lượng cho phép"))
        for key, reason in reasons:
            if skipped[key]:
                result.notes.append(f"Tài liệu bị bỏ qua ({skipped[key]} tài liệu): {reason}")
        if skipped["failed"] and not failure:
            result.notes.append(f"Tài liệu bị bỏ qua ({skipped['failed']} tài liệu): không tải được")
        return accepted

    def _upload_documents(self, case_key, accepted, result, state, *, intent_id=None):
        """Same mechanism as images: one `attachment write` per file, counted in max_per_hour;
        the first failure stops the batch and is never retried."""
        tag = release_tag(case_key) if intent_id is None else creation_release_tag(intent_id)
        try:
            if self.uploader is None:
                raise UploaderUnavailable("no uploader configured")
            for index, (message, path) in enumerate(accepted):
                call_id = self.store.reserve_attachment_call(
                    case_key, message.message_id, path.name, self.settings.max_per_hour, chat_id=message.chat_id)
                if call_id is None:
                    result.notes.append(
                        f"Tài liệu bị bỏ qua ({len(accepted) - index} tài liệu): "
                        "đạt giới hạn tệp đính kèm mỗi giờ")
                    break
                try:
                    if not state["ensured"]:
                        self.uploader.begin_batch(tag)
                        state["ensured"] = True
                    url = self.uploader.upload(tag, path, path.name)
                    if not isinstance(url, str) or not _SAFE_URL.fullmatch(url):
                        raise UploadError("invalid asset url")
                    if intent_id is not None and url != creation_asset_url(self.repo, intent_id,
                            message.chat_id, message.message_id, path.name, kind="document"):
                        raise UploadError("unexpected creation document url")
                except ReleaseReadError:
                    if state["ensured"]:
                        try:
                            self.store.finish_attachment(call_id, "ambiguous")
                        finally:
                            if self.strict_uploads:
                                raise AttachmentAmbiguous('attachment outcome is unresolved; Owner inspection required') from None
                    else:
                        try:
                            self.store.finish_attachment(call_id, "prewrite_error")
                        except Exception:
                            if self.strict_uploads:
                                raise AttachmentAmbiguous('attachment ledger outcome unresolved; Owner inspection required') from None
                            raise
                    raise
                except Exception:
                    try:
                        self.store.finish_attachment(call_id, "ambiguous")
                    finally:
                        if self.strict_uploads:
                            raise AttachmentAmbiguous('attachment outcome is unresolved; Owner inspection required') from None
                    raise
                try:
                    self.store.finish_attachment(call_id, "uploaded")
                except Exception:
                    if self.strict_uploads:
                        raise AttachmentAmbiguous('attachment outcome is unresolved; Owner inspection required') from None
                    raise
                result.documents.append((message.document_name, url))
        except AttachmentAmbiguous:
            raise
        except Exception as error:
            LOG.warning("Document upload failed documents=%s exception=%s",
                        len(accepted), type(error).__name__)
            result.notes.append(f"Tài liệu không tải được: {type(error).__name__}")


class PreparedImages:
    """Only validated image files; no documents, persisted bytes, or logged content."""

    def __init__(self, processor, case_key, messages):
        self.directory = Path(tempfile.mkdtemp(prefix="tg-triage-vision-"))
        self.result = AttachmentResult()
        self.accepted = []
        try:
            os.chmod(self.directory, 0o700)
            candidates = [m for m in messages if m.has_image]
            self.accepted = processor._download(case_key, candidates, self.directory, self.result,
                                               limit=min(VISION_MAX_IMAGES, processor.settings.max_per_case),
                                               limit_reason=VISION_BUDGET, label="Vision batch")
        except BaseException:
            self.close()
            raise

    def for_messages(self, messages):
        ids = {(m.chat_id, m.message_id) for m in messages}
        return {m.message_id: p for m, p in self.accepted if (m.chat_id, m.message_id) in ids}

    def gone(self, messages):
        """An image Telegram answered for but that cannot be used: another download will not bring it back."""
        failed = {item[:2] for item in self.result.image_failures}
        lost = {item[:2] for item in self.result.image_skips} - failed
        return any((m.chat_id, m.message_id) in lost for m in messages)

    def close(self):
        shutil.rmtree(self.directory, ignore_errors=True)
