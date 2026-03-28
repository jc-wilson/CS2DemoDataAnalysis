from __future__ import annotations

import argparse
import csv
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

try:
    from playwright.sync_api import BrowserContext, Page, Playwright, sync_playwright
except ImportError as exc:  # pragma: no cover - user-facing dependency hint
    raise SystemExit(
        "Playwright is required. Install it with:\n"
        "  .\\.venv\\Scripts\\pip.exe install playwright\n"
        "  .\\.venv\\Scripts\\playwright.exe install chromium"
    ) from exc


TEAM_ID = 7020
TEAM_NAME = "Spirit"
RESULTS_PAGE_SIZE = 100
REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = REPO_ROOT / "demos"
PROFILE_DIR = REPO_ROOT / ".playwright-hltv-profile"
MANIFEST_NAME = "spirit_demo_manifest.csv"
RESULTS_SELECTOR = ".result-con"
MATCH_DEMO_SELECTOR = "[data-demo-link], [data-demo-link-button]"
ARCHIVE_SUFFIXES = {".zip", ".rar"}


@dataclass(frozen=True)
class MatchRecord:
    match_id: str
    match_url: str
    match_date_unix: int | None
    team1: str
    team2: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Download all Spirit demos from HLTV for the last 3 months into the demos folder. "
            "The script uses a persistent browser profile so you only need to clear Cloudflare once."
        )
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help=f"Directory for downloaded demo files. Default: {DEFAULT_OUTPUT_DIR}",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run Chromium headlessly. Headed mode is recommended because HLTV may require a browser challenge.",
    )
    parser.add_argument(
        "--limit-matches",
        type=int,
        default=None,
        help="Optional cap for testing the downloader on a smaller number of matches.",
    )
    return parser.parse_args()


def subtract_months(value: date, months: int) -> date:
    absolute_month = value.year * 12 + (value.month - 1) - months
    target_year, month_offset = divmod(absolute_month, 12)
    target_month = month_offset + 1
    target_day = min(value.day, monthrange(target_year, target_month)[1])
    return date(target_year, target_month, target_day)


def build_results_url(team_id: int, start_date: date, end_date: date, offset: int) -> str:
    query = urlencode(
        {
            "content": "demo",
            "team": str(team_id),
            "startDate": start_date.isoformat(),
            "endDate": end_date.isoformat(),
            "offset": str(offset),
        }
    )
    return f"https://www.hltv.org/results?{query}"


def launch_context(playwright: Playwright, headless: bool) -> BrowserContext:
    context = playwright.chromium.launch_persistent_context(
        user_data_dir=str(PROFILE_DIR),
        accept_downloads=True,
        headless=headless,
        viewport={"width": 1440, "height": 1000},
        args=["--disable-blink-features=AutomationControlled"],
    )
    context.set_default_timeout(20_000)
    return context


def wait_for_hltv(page: Page, selector: str, timeout_seconds: int = 180) -> None:
    deadline = time.time() + timeout_seconds
    warned = False

    while time.time() < deadline:
        try:
            if page.locator(selector).count() > 0:
                return
        except Exception:
            time.sleep(1)
            continue

        try:
            title = page.title()
        except Exception:
            time.sleep(1)
            continue

        if "Just a moment" not in title and "Attention Required" not in title:
            try:
                page.wait_for_selector(selector, timeout=5_000)
                return
            except Exception:
                time.sleep(2)
                continue

        if not warned:
            print(
                "HLTV is showing bot protection. If Chromium opened a browser window, complete the challenge there. "
                "The script will continue automatically once the page loads.",
                flush=True,
            )
            warned = True

        time.sleep(5)

    raise RuntimeError(
        f"Timed out waiting for HLTV to load {page.url}. "
        "Try running without --headless so you can solve the browser challenge."
    )


def extract_match_records(page: Page) -> list[MatchRecord]:
    payload: list[dict[str, Any]] = page.locator(RESULTS_SELECTOR).evaluate_all(
        """
        (els) => {
          const featured = new Set(
            Array.from(document.querySelectorAll('.big-results .result-con'))
              .map((el) => el.firstElementChild?.getAttribute('href')?.split('/')[2])
              .filter(Boolean)
          );

          return els
            .map((el) => {
              const anchor = el.firstElementChild;
              const href = anchor?.getAttribute('href');
              if (!href) {
                return null;
              }

              const matchId = href.split('/')[2];
              if (featured.has(matchId)) {
                featured.delete(matchId);
                return null;
              }

              const teams = Array.from(el.querySelectorAll('div.team'))
                .map((node) => (node.textContent || '').trim())
                .filter(Boolean);

              return {
                matchId,
                matchUrl: new URL(href, location.origin).href,
                matchDateUnix: Number(el.getAttribute('data-zonedgrouping-entry-unix')) || null,
                team1: teams[0] || '',
                team2: teams[1] || '',
              };
            })
            .filter(Boolean);
        }
        """
    )
    return [
        MatchRecord(
            match_id=item["matchId"],
            match_url=item["matchUrl"],
            match_date_unix=item["matchDateUnix"],
            team1=item["team1"],
            team2=item["team2"],
        )
        for item in payload
    ]


def collect_matches(
    page: Page,
    team_id: int,
    start_date: date,
    end_date: date,
    limit_matches: int | None,
) -> list[MatchRecord]:
    print(
        f"Collecting HLTV results for team {team_id} from {start_date.isoformat()} to {end_date.isoformat()}...",
        flush=True,
    )
    seen: dict[str, MatchRecord] = {}
    offset = 0

    while True:
        results_url = build_results_url(team_id, start_date, end_date, offset)
        print(f"Loading results page with offset {offset}...", flush=True)
        page.goto(results_url, wait_until="domcontentloaded", timeout=90_000)
        wait_for_hltv(page, RESULTS_SELECTOR)

        current_page_matches = extract_match_records(page)
        if not current_page_matches:
            break

        for match in current_page_matches:
            seen.setdefault(match.match_id, match)
            if limit_matches and len(seen) >= limit_matches:
                matches = list(seen.values())
                print(f"Found {len(matches)} matches with demos.", flush=True)
                return matches

        if len(current_page_matches) < RESULTS_PAGE_SIZE:
            break

        offset += RESULTS_PAGE_SIZE
        time.sleep(2)

    matches = list(seen.values())
    print(f"Found {len(matches)} matches with demos.", flush=True)
    return matches


def load_manifest(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}

    with path.open("r", newline="", encoding="utf-8") as handle:
        rows = csv.DictReader(handle)
        return {row["match_id"]: row for row in rows if row.get("match_id")}


def save_manifest(path: Path, rows: dict[str, dict[str, str]]) -> None:
    fieldnames = [
        "match_id",
        "status",
        "match_url",
        "demo_urls",
        "download_paths",
        "match_date",
        "team1",
        "team2",
        "error",
        "downloaded_at",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for match_id in sorted(rows.keys(), key=int):
            writer.writerow(rows[match_id])


def slugify(value: str) -> str:
    lowered = value.strip().lower()
    return re.sub(r"[^a-z0-9]+", "-", lowered).strip("-") or "unknown"


def extension_from_response_url(url: str) -> str:
    suffix = Path(urlparse(url).path).suffix
    return suffix if suffix else ".dem"


def unix_millis_to_datestr(value: int | None) -> str:
    if not value:
        return ""
    timestamp = value / 1000 if value > 10_000_000_000 else value
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime("%Y-%m-%d")


def extract_match_metadata(page: Page) -> dict[str, Any]:
    return page.evaluate(
        """
        () => {
          const demoMap = new Map();
          const elements = Array.from(document.querySelectorAll('[data-demo-link], [data-demo-link-button]'));
          elements.forEach((element, domIndex) => {
            const raw = element.getAttribute('data-demo-link') || element.dataset.demoLink;
            if (!raw) {
              return;
            }

            const absoluteUrl = new URL(raw, location.origin).href;
            if (!demoMap.has(absoluteUrl)) {
              demoMap.set(absoluteUrl, {
                url: absoluteUrl,
                label: (element.textContent || '').trim().replace(/\\s+/g, ' ') || 'demo',
                domIndex,
              });
            }
          });

          const teamNames = Array.from(document.querySelectorAll('.teamName'))
            .map((node) => (node.textContent || '').trim())
            .filter(Boolean);

          return {
            demos: Array.from(demoMap.values()),
            team1: teamNames[0] || '',
            team2: teamNames[1] || '',
            matchDateUnix: Number(document.querySelector('.timeAndEvent .date')?.getAttribute('data-unix')) || null,
          };
        }
        """
    )


def file_name_for_demo(
    match: MatchRecord,
    match_date: str,
    team1: str,
    team2: str,
    demo_label: str,
    extension: str,
) -> str:
    base_name = f"{match_date}_{slugify(team1)}-vs-{slugify(team2)}_{match.match_id}"
    label_slug = slugify(demo_label)
    if label_slug not in {"demo", "gotv-demo", "unknown"}:
        base_name = f"{base_name}_{label_slug}"
    return base_name + extension


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path

    counter = 2
    while True:
        candidate = path.with_name(f"{path.stem}_{counter}{path.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def extracted_file_name(stem_prefix: str, source_name: str, total_files: int) -> str:
    source_path = Path(source_name)
    suffix = source_path.suffix.lower() or ".dem"
    if total_files == 1:
        return f"{stem_prefix}{suffix}"
    return f"{stem_prefix}_{source_path.name}"


def finalize_browser_download(download: Any, destination: Path) -> Path:
    suggested_suffix = Path(download.suggested_filename).suffix
    target = destination
    if suggested_suffix and destination.suffix.lower() != suggested_suffix.lower():
        target = destination.with_suffix(suggested_suffix)
    target = unique_path(target)
    download.save_as(str(target))
    return target


def save_download_via_browser(page: Page, selector_index: int, destination: Path, download_url: str) -> Path:
    locator = page.locator(MATCH_DEMO_SELECTOR).nth(selector_index)
    locator.scroll_into_view_if_needed()

    try:
        with page.expect_download(timeout=60_000) as download_info:
            locator.click(force=True)
        return finalize_browser_download(download_info.value, destination)
    except Exception:
        fallback_page = page.context.new_page()
        try:
            with fallback_page.expect_download(timeout=120_000) as download_info:
                fallback_page.goto(download_url, wait_until="domcontentloaded", timeout=120_000)
            return finalize_browser_download(download_info.value, destination)
        finally:
            fallback_page.close()


def extract_archive(archive_path: Path, output_dir: Path, stem_prefix: str) -> list[Path]:
    extracted_paths: list[Path] = []
    with tempfile.TemporaryDirectory(prefix="hltv_extract_", dir=str(output_dir)) as temp_dir:
        temp_path = Path(temp_dir)

        if archive_path.suffix.lower() == ".zip":
            with zipfile.ZipFile(archive_path) as archive:
                archive.extractall(temp_path)
        elif archive_path.suffix.lower() == ".rar":
            subprocess.run(
                ["tar", "-xf", str(archive_path), "-C", str(temp_path)],
                check=True,
                capture_output=True,
                text=True,
            )
        else:
            raise RuntimeError(f"Unsupported archive type: {archive_path.suffix}")

        all_files = [path for path in temp_path.rglob("*") if path.is_file()]
        dem_files = [path for path in all_files if path.suffix.lower() == ".dem"]
        target_files = dem_files or all_files

        for source_path in sorted(target_files):
            extracted_name = extracted_file_name(stem_prefix, source_path.name, len(target_files))
            destination = unique_path(output_dir / extracted_name)
            shutil.move(str(source_path), str(destination))
            extracted_paths.append(destination)

    try:
        archive_path.unlink(missing_ok=True)
    except PermissionError:
        pass
    return extracted_paths


def materialize_recorded_paths(recorded_paths: list[Path], output_dir: Path) -> list[Path]:
    materialized: list[Path] = []
    for path in recorded_paths:
        if path.suffix.lower() in ARCHIVE_SUFFIXES:
            if path.exists():
                materialized.extend(extract_archive(path, output_dir, path.stem))
            else:
                matching_paths = sorted(output_dir.glob(f"{path.stem}*.dem"))
                if matching_paths:
                    materialized.extend(matching_paths)
        elif path.exists():
            materialized.append(path)
    return materialized


def collect_saved_paths(
    page: Page,
    output_dir: Path,
    match: MatchRecord,
    team1: str,
    team2: str,
    match_date: str,
    demo: dict[str, Any],
) -> list[Path]:
    download_url = demo["url"]
    extension = extension_from_response_url(download_url)
    demo_label = str(demo.get("label", "demo"))
    base_name = file_name_for_demo(
        match=match,
        match_date=match_date,
        team1=team1,
        team2=team2,
        demo_label=demo_label,
        extension=extension,
    )
    raw_download_path = save_download_via_browser(page, int(demo["domIndex"]), output_dir / base_name, download_url)

    if raw_download_path.suffix.lower() in ARCHIVE_SUFFIXES:
        extracted_paths = extract_archive(raw_download_path, output_dir, raw_download_path.stem)
        if not extracted_paths:
            raise RuntimeError(f"No files were extracted from {raw_download_path.name}")
        return extracted_paths

    return [raw_download_path]


def process_match(
    page: Page,
    output_dir: Path,
    match: MatchRecord,
) -> dict[str, str]:
    page.goto(match.match_url, wait_until="domcontentloaded", timeout=90_000)
    wait_for_hltv(page, MATCH_DEMO_SELECTOR)
    metadata = extract_match_metadata(page)

    demos: list[dict[str, str]] = metadata.get("demos", [])
    if not demos:
        raise RuntimeError("No demo links were found on the match page.")

    match_date = unix_millis_to_datestr(metadata.get("matchDateUnix") or match.match_date_unix)
    team1 = metadata.get("team1") or match.team1
    team2 = metadata.get("team2") or match.team2

    saved_paths: list[str] = []
    for demo in demos:
        current_paths = collect_saved_paths(
            page=page,
            output_dir=output_dir,
            match=match,
            team1=team1,
            team2=team2,
            match_date=match_date,
            demo=demo,
        )
        for path in current_paths:
            print(f"  Saved {path.name}", flush=True)
            saved_paths.append(str(path))
        time.sleep(1)

    return {
        "match_id": match.match_id,
        "status": "downloaded",
        "match_url": match.match_url,
        "demo_urls": "|".join(demo["url"] for demo in demos),
        "download_paths": "|".join(saved_paths),
        "match_date": match_date,
        "team1": team1,
        "team2": team2,
        "error": "",
        "downloaded_at": datetime.now().isoformat(timespec="seconds"),
    }


def main() -> int:
    args = parse_args()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / MANIFEST_NAME

    end_date = date.today()
    start_date = subtract_months(end_date, 3)
    print(
        f"Downloading {TEAM_NAME} demos from {start_date.isoformat()} to {end_date.isoformat()} into {output_dir}",
        flush=True,
    )
    print(f"Manifest will be written to {manifest_path}", flush=True)

    manifest_rows = load_manifest(manifest_path)

    with sync_playwright() as playwright:
        context = launch_context(playwright, headless=args.headless)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            matches = collect_matches(page, TEAM_ID, start_date, end_date, args.limit_matches)

            for index, match in enumerate(matches, start=1):
                existing_row = manifest_rows.get(match.match_id)
                if existing_row and existing_row.get("status") == "downloaded":
                    recorded_paths = [Path(path) for path in existing_row.get("download_paths", "").split("|") if path]
                    materialized_paths = materialize_recorded_paths(recorded_paths, output_dir)
                    if materialized_paths:
                        normalized_paths = "|".join(str(path) for path in materialized_paths)
                        if existing_row.get("download_paths") != normalized_paths:
                            existing_row["download_paths"] = normalized_paths
                            manifest_rows[match.match_id] = existing_row
                            save_manifest(manifest_path, manifest_rows)
                    if materialized_paths and all(path.exists() for path in materialized_paths):
                        print(f"[{index}/{len(matches)}] Skipping {match.match_id}; already downloaded.", flush=True)
                        continue

                print(
                    f"[{index}/{len(matches)}] Downloading demos for {match.team1} vs {match.team2} ({match.match_id})",
                    flush=True,
                )
                try:
                    manifest_rows[match.match_id] = process_match(page, output_dir, match)
                except Exception as exc:
                    manifest_rows[match.match_id] = {
                        "match_id": match.match_id,
                        "status": "error",
                        "match_url": match.match_url,
                        "demo_urls": "",
                        "download_paths": "",
                        "match_date": unix_millis_to_datestr(match.match_date_unix),
                        "team1": match.team1,
                        "team2": match.team2,
                        "error": str(exc),
                        "downloaded_at": "",
                    }
                    print(f"  Failed: {exc}", flush=True)
                finally:
                    save_manifest(manifest_path, manifest_rows)
                    time.sleep(2)
        finally:
            context.close()

    print("Finished.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
