"""Validated import of election results from CSV or Excel.

The importer never guesses: every row must name an existing electorate and
either an existing politician or a candidate name as reported. Rows that fail
validation are skipped and reported with their row number, column and reason.
Imported rows are created as *pending review*; an analyst verifies them before
they appear publicly.
"""
import csv
import datetime as dt
import io
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from apps.core.models import VerificationStatus
from apps.politics.models import Election, ElectionImportError, Electorate, PoliticalParty, Politician, ElectionResult

HEADER_ALIASES = {
    "electorate": "electorate",
    "electorate_name": "electorate",
    "seat": "electorate",
    "province": "province",
    "candidate": "candidate",
    "candidate_name": "candidate",
    "politician": "politician",
    "party": "party",
    "party_name": "party",
    "votes": "votes",
    "total_votes": "votes",
    "vote_share": "vote_share",
    "share": "vote_share",
    "percentage": "vote_share",
    "rank": "rank",
    "position": "rank",
    "winner": "winner",
    "declared_winner": "winner",
    "is_winner": "winner",
    "declared_at": "declared_at",
    "source_reference": "source_reference",
    "source": "source_reference",
}

REQUIRED_HEADERS = {"electorate", "candidate"}
TRUE_VALUES = {"1", "true", "yes", "y", "winner", "won"}
FALSE_VALUES = {"0", "false", "no", "n", "", "runner-up", "lost"}


@dataclass
class RowIssue:
    row_number: int
    column: str
    message: str
    raw_data: dict = field(default_factory=dict)


@dataclass
class ImportOutcome:
    rows_total: int = 0
    rows_imported: int = 0
    rows_failed: int = 0
    issues: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def status(self):
        if self.rows_total and self.rows_imported == 0:
            return "failed"
        if self.issues:
            return "partial"
        return "completed"


class ImportFormatError(Exception):
    """Raised when the file itself cannot be read or lacks required columns."""


def _normalise_header(value):
    key = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
    return HEADER_ALIASES.get(key, key)


def _rows_from_csv(data):
    text = data.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    headers = [_normalise_header(h) for h in (reader.fieldnames or [])]
    reader.fieldnames = headers
    for index, row in enumerate(reader, start=2):  # row 1 is the header
        yield index, {k: (v or "").strip() for k, v in row.items() if k}


def _rows_from_xlsx(data):
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        raise ImportFormatError("Excel support requires openpyxl.") from exc
    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    sheet = workbook.worksheets[0]
    rows = sheet.iter_rows(values_only=True)
    try:
        header_row = next(rows)
    except StopIteration:
        raise ImportFormatError("The spreadsheet is empty.")
    headers = [_normalise_header(h) for h in header_row]
    for index, values in enumerate(rows, start=2):
        if values is None or all(v is None or str(v).strip() == "" for v in values):
            continue
        row = {}
        for header, value in zip(headers, values):
            if not header:
                continue
            if isinstance(value, dt.datetime):
                value = value.date().isoformat()
            row[header] = "" if value is None else str(value).strip()
        yield index, row


def read_rows(data, filename):
    """Return (row_number, row) pairs from CSV or XLSX bytes."""
    name = (filename or "").lower()
    if not data:
        raise ImportFormatError("The uploaded file is empty.")
    if name.endswith(".xlsx") or data[:2] == b"PK":
        rows = list(_rows_from_xlsx(data))
    elif name.endswith(".csv") or name.endswith(".txt"):
        rows = list(_rows_from_csv(data))
    else:
        raise ImportFormatError("Upload a .csv or .xlsx file.")
    if not rows:
        raise ImportFormatError("No data rows found.")
    headers = set(rows[0][1].keys())
    missing = REQUIRED_HEADERS - headers
    if missing:
        raise ImportFormatError(f"Missing required column(s): {', '.join(sorted(missing))}.")
    return rows


def _parse_int(value, column, issues, row_number, raw):
    if value in (None, ""):
        return None
    try:
        number = int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        issues.append(RowIssue(row_number, column, f"'{value}' is not a whole number.", raw))
        return None
    if number < 0:
        issues.append(RowIssue(row_number, column, "Cannot be negative.", raw))
        return None
    return number


def _parse_decimal(value, column, issues, row_number, raw):
    if value in (None, ""):
        return None
    try:
        number = Decimal(str(value).replace("%", "").replace(",", "").strip())
    except (InvalidOperation, TypeError, ValueError):
        issues.append(RowIssue(row_number, column, f"'{value}' is not a number.", raw))
        return None
    if not (0 <= number <= 100):
        issues.append(RowIssue(row_number, column, "Vote share must be between 0 and 100.", raw))
        return None
    return number


def _parse_bool(value, column, issues, row_number, raw):
    text = str(value or "").strip().lower()
    if text in TRUE_VALUES:
        return True
    if text in FALSE_VALUES:
        return False
    issues.append(RowIssue(row_number, column, f"'{value}' is not a yes/no value.", raw))
    return False


def _parse_date(value, column, issues, row_number, raw):
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return dt.datetime.strptime(str(value).strip(), fmt).date()
        except ValueError:
            continue
    issues.append(RowIssue(row_number, column, f"'{value}' is not a recognised date.", raw))
    return None


def _resolve_electorate(row, issues, row_number, raw):
    name = row.get("electorate", "").strip()
    province = row.get("province", "").strip()
    if not name:
        issues.append(RowIssue(row_number, "electorate", "Electorate is required.", raw))
        return None
    query = Electorate.objects.filter(name__iexact=name)
    if province:
        query = query.filter(province__name__iexact=province)
    matches = list(query[:2])
    if not matches:
        issues.append(RowIssue(row_number, "electorate",
                               f"Unknown electorate '{name}'. Create it before importing results.", raw))
        return None
    if len(matches) > 1:
        issues.append(RowIssue(row_number, "electorate",
                               f"Electorate '{name}' is ambiguous; add the province column.", raw))
        return None
    return matches[0]


def _resolve_party(row, issues, row_number, raw):
    name = row.get("party", "").strip()
    if not name:
        return None
    match = (PoliticalParty.objects.filter(name__iexact=name).first()
             or PoliticalParty.objects.filter(abbreviation__iexact=name).first())
    if not match:
        issues.append(RowIssue(row_number, "party",
                               f"Unknown party '{name}'. Create it before importing results.", raw))
    return match


def _resolve_politician(row, issues, row_number, raw):
    name = row.get("politician", "").strip()
    if not name:
        return None
    matches = list(Politician.objects.filter(full_name__iexact=name)[:2])
    if len(matches) == 1:
        return matches[0]
    issues.append(RowIssue(row_number, "politician",
                           f"Politician '{name}' is {'ambiguous' if matches else 'not recorded'}; "
                           "leave the column blank to store the reported name only.", raw))
    return None


@transaction.atomic
def import_results(election, rows, *, dry_run=False, source_reference="", created_by=None):
    """Import parsed rows into `election`. Returns an ImportOutcome."""
    outcome = ImportOutcome(rows_total=len(rows))
    seen_winner_electorates = set()
    for row_number, row in rows:
        raw = dict(row)
        issues_before = len(outcome.issues)
        electorate = _resolve_electorate(row, outcome.issues, row_number, raw)
        candidate_name = row.get("candidate", "").strip()
        politician = _resolve_politician(row, outcome.issues, row_number, raw)
        if not candidate_name and not politician:
            outcome.issues.append(RowIssue(row_number, "candidate", "Candidate name is required.", raw))
        party = _resolve_party(row, outcome.issues, row_number, raw)
        votes = _parse_int(row.get("votes"), "votes", outcome.issues, row_number, raw)
        share = _parse_decimal(row.get("vote_share"), "vote_share", outcome.issues, row_number, raw)
        rank = _parse_int(row.get("rank"), "rank", outcome.issues, row_number, raw)
        winner = _parse_bool(row.get("winner"), "winner", outcome.issues, row_number, raw)
        declared_at = _parse_date(row.get("declared_at"), "declared_at", outcome.issues, row_number, raw)
        row_reference = row.get("source_reference", "").strip() or source_reference

        if len(outcome.issues) > issues_before:
            outcome.rows_failed += 1
            continue
        if electorate is None:
            outcome.rows_failed += 1
            continue
        if winner:
            if electorate.pk in seen_winner_electorates:
                outcome.issues.append(RowIssue(row_number, "winner",
                                               "A winner is already declared for this electorate in this file.", raw))
                outcome.rows_failed += 1
                continue
            existing = ElectionResult.objects.filter(
                election=election, electorate=electorate, is_declared_winner=True
            ).exclude(candidate_name__iexact=candidate_name).exists()
            if existing:
                outcome.issues.append(RowIssue(row_number, "winner",
                                               "Another candidate is already recorded as the declared winner for "
                                               "this electorate.", raw))
                outcome.rows_failed += 1
                continue
            seen_winner_electorates.add(electorate.pk)

        if dry_run:
            outcome.rows_imported += 1
            continue

        defaults = {
            "politician": politician,
            "party": party,
            "votes": votes,
            "vote_share": share,
            "rank": rank,
            "is_declared_winner": winner,
            "declared_at": declared_at,
            "source_reference": row_reference,
            "verification_status": VerificationStatus.PENDING,
        }
        if created_by:
            defaults["created_by"] = created_by
        result, created = ElectionResult.objects.update_or_create(
            election=election,
            electorate=electorate,
            candidate_name=candidate_name or (politician.full_name if politician else ""),
            defaults=defaults,
        )
        try:
            result.full_clean()
        except Exception as exc:  # model-level validation, reported not raised
            outcome.issues.append(RowIssue(row_number, "", f"Record rejected: {exc}", raw))
            outcome.rows_failed += 1
            continue
        if not created:
            outcome.warnings.append(f"Row {row_number}: updated an existing result for "
                                    f"{result.candidate_display_name} ({electorate}).")
        outcome.rows_imported += 1
    return outcome


def record_outcome(batch, outcome):
    batch.rows_total = outcome.rows_total
    batch.rows_imported = outcome.rows_imported
    batch.rows_failed = outcome.rows_failed
    batch.status = outcome.status
    batch.finished_at = timezone.now()
    batch.summary = (
        f"{outcome.rows_imported} of {outcome.rows_total} rows imported, {outcome.rows_failed} failed."
    )
    batch.save()
    ElectionImportError.objects.filter(batch=batch).delete()
    ElectionImportError.objects.bulk_create(
        [ElectionImportError(batch=batch, row_number=i.row_number, column=i.column, message=i.message,
                             raw_data=i.raw_data) for i in outcome.issues]
    )
    return batch
