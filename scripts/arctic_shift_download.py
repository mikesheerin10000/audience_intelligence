import argparse
import re
import shlex
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "arctic_shift"
DROP_HEADERS = {"accept-encoding", "content-length", "host", "connection"}


def read_curl_text(args: argparse.Namespace) -> str:
    if args.curl:
        return args.curl
    if args.curl_file:
        return Path(args.curl_file).read_text(encoding="utf-8")
    return sys.stdin.read()


def parse_curl_command(curl_text: str):
    curl_text = curl_text.replace("\\\n", " ").strip()
    if not curl_text:
        raise ValueError("No curl command provided.")

    tokens = shlex.split(curl_text)
    if not tokens:
        raise ValueError("Curl command is empty.")
    if tokens[0] == "curl":
        tokens = tokens[1:]

    method = "GET"
    url = None
    headers = {}
    data = None

    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token in ("-X", "--request"):
            if i + 1 >= len(tokens):
                raise ValueError("Missing value for -X/--request.")
            method = tokens[i + 1].upper()
            i += 2
            continue
        if token in ("-H", "--header"):
            if i + 1 >= len(tokens):
                raise ValueError("Missing value for -H/--header.")
            header = tokens[i + 1]
            if ":" in header:
                name, value = header.split(":", 1)
                headers[name.strip()] = value.lstrip()
            i += 2
            continue
        if token in (
            "-d",
            "--data",
            "--data-raw",
            "--data-binary",
            "--data-urlencode",
            "--data-ascii",
        ):
            if i + 1 >= len(tokens):
                raise ValueError("Missing value for --data.")
            data = tokens[i + 1]
            if method == "GET":
                method = "POST"
            i += 2
            continue
        if token == "--url":
            if i + 1 >= len(tokens):
                raise ValueError("Missing value for --url.")
            url = tokens[i + 1]
            i += 2
            continue
        if token.startswith("http://") or token.startswith("https://"):
            url = token
            i += 1
            continue
        i += 1

    if not url:
        raise ValueError("No URL found in curl command.")

    return method, url, headers, data


def sanitize_headers(headers: dict) -> dict:
    return {k: v for k, v in headers.items() if k.lower() not in DROP_HEADERS}


def extract_filename_from_headers(resp: requests.Response) -> str | None:
    content_disp = resp.headers.get("content-disposition", "")
    match = re.search(r'filename\\*?=(?:UTF-8\'\')?"?([^";]+)"?', content_disp)
    if match:
        return match.group(1)
    return None


def guess_extension(resp: requests.Response) -> str:
    content_type = (resp.headers.get("content-type") or "").lower()
    if "zip" in content_type:
        return ".zip"
    if "zstd" in content_type or "zst" in content_type:
        return ".zst"
    if "json" in content_type:
        return ".jsonl"
    return ".bin"


def resolve_output_path(
    out: str | None, resp: requests.Response, name: str | None
) -> Path:
    if out:
        out_path = Path(out)
        if not out_path.is_absolute():
            out_path = DATA_DIR / out_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        return out_path

    filename = name or extract_filename_from_headers(resp)
    if not filename:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        filename = f"arctic_shift_{ts}{guess_extension(resp)}"

    out_path = DATA_DIR / filename
    out_path.parent.mkdir(parents=True, exist_ok=True)
    return out_path


def stream_to_file(resp: requests.Response, out_path: Path) -> int:
    total = 0
    with open(out_path, "wb") as fh:
        for chunk in resp.iter_content(chunk_size=1024 * 1024):
            if not chunk:
                continue
            fh.write(chunk)
            total += len(chunk)
    return total


def main():
    parser = argparse.ArgumentParser(
        description="Download Arctic Shift data using a copied cURL command."
    )
    parser.add_argument("--curl", help="Raw cURL command (paste directly).")
    parser.add_argument(
        "--curl-file", help="Path to a file containing the cURL command."
    )
    parser.add_argument(
        "--out", help="Output filename (relative to data/arctic_shift)."
    )
    parser.add_argument(
        "--name", help="Fallback filename if the response does not provide one."
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=600,
        help="Request timeout in seconds (0 disables).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print parsed request info without downloading.",
    )
    args = parser.parse_args()

    curl_text = read_curl_text(args)
    method, url, headers, data = parse_curl_command(curl_text)
    headers = sanitize_headers(headers)

    if args.dry_run:
        print(f"Method: {method}")
        print(f"URL: {url}")
        print(f"Headers: {sorted(headers.keys())}")
        print("Data: present" if data else "Data: none")
        return

    timeout = None if args.timeout == 0 else args.timeout
    resp = requests.request(
        method, url, headers=headers, data=data, stream=True, timeout=timeout
    )
    resp.raise_for_status()

    out_path = resolve_output_path(args.out, resp, args.name)
    total_bytes = stream_to_file(resp, out_path)

    print(f"Saved {total_bytes:,} bytes to {out_path}")


if __name__ == "__main__":
    main()
