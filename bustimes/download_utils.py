import logging
import time
from datetime import datetime, timezone
from http import HTTPStatus

import requests
from django.utils.http import http_date, parse_http_date


def write_file(path, response):
    with open(path, "wb") as open_file:
        for chunk in response.iter_content(chunk_size=102400):
            open_file.write(chunk)


def download(path, url, session=None, attempts=3):
    # Slow servers (e.g. BODS with big Stagecoach files) used to time out after
    # 61 seconds and kill the whole import. Wait longer and retry a few times.
    for attempt in range(1, attempts + 1):
        try:
            response = (session or requests).get(url, stream=True, timeout=(30, 300))
            response.raise_for_status()
            write_file(path, response)
            return
        except (
            requests.ConnectionError,
            requests.Timeout,
            requests.exceptions.ChunkedEncodingError,
        ) as e:
            if attempt == attempts:
                raise
            logging.getLogger(__name__).warning(
                f"download failed ({e.__class__.__name__}), retry {attempt} of {attempts - 1}: {url}"
            )
            time.sleep(10 * attempt)


def download_if_modified(path, source, session=None):
    headers = {"User-Agent": "bustimes.org"}
    if source.last_modified:
        headers["if-modified-since"] = http_date(source.last_modified.timestamp())
    if source.etag:
        headers["if-none-match"] = source.etag

    response = (session or requests).get(
        source.url, headers=headers, stream=True, timeout=(30, 300)
    )

    modified = response.status_code != HTTPStatus.NOT_MODIFIED

    if last_modified := response.headers.get("last-modified"):
        last_modified = datetime.fromtimestamp(
            parse_http_date(last_modified), timezone.utc
        )

    if not response.ok:
        logger = logging.getLogger(__name__)
        logger.error(f"{response} {response.url}")
    elif modified:
        write_file(path, response)

        source.last_modified = last_modified
        source.etag = response.headers.get("etag", "")
        source.save(update_fields=["last_modified", "etag"])

    return modified, last_modified
