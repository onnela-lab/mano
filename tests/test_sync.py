import logging
from copy import copy
from datetime import date, datetime, timedelta
from io import BytesIO, StringIO
from os import listdir, remove as delete_file
from pathlib import Path
from time import sleep
from zipfile import ZipFile

import pytest, requests, responses
from dateutil.parser import ParserError
from pytest_mock import MockerFixture
from responses import RequestsMock

from mano import sync
from mano.constants import APIError, DownloadError, UnParsableTimeError, UTC, zstd
from mano.messages import NOT_200_OK_ERROR
from tests.conftest import (DATA_STREAM_FILE, DATA_STREAM_FOLDER, FILE_CONTENT_COMPRESSED,
    FILE_CONTENT_ENCRYPTED_COMPRESSED, FILE_CONTENT_ENCRYPTED_UNCOMPRESSED,
    FILE_CONTENT_UNCOMPRESSED, FILE_SHA1_HASH_BYTES, FILE_SHA1_HASH_STRING, LOCAL_PATH_REFERENCE,
    NORMALIZED_FILE_PATH, PARTICIPANT_ID, PASSPHRASE_STRING, STUDY_ID)


#
# test download function
#


# The main user-facing call must hand back a ZipFile that callers can read directly.
def test_download_returns_zipfile(mock_download_v1_api: RequestsMock, keyring: dict[str, str]):
    """ Test that download function returns a ZipFile object. """
    # Call the download function
    zf = sync.download(
        keyring,
        study_id='STUDY_ID',
        participant_ids=['USER_ID'],
        data_streams=['identifiers', 'gps'],
        time_start='2018-06-15T00:00:00',
        time_end='2018-06-17T00:00:00'
    )
    
    # Check that we got a ZipFile object
    assert isinstance(zf, ZipFile)


# Old scripts still pass user_ids; the deprecated alias must keep working until it is removed.
def test_download_user_ids_alias(mock_download_v1_api: RequestsMock, keyring: dict[str, str]):
    """ Ensure the deprecated user_ids alias works as expected. """
    # Just test that it doesn't crash, if we later have further infrastructure duplicate a separate test
    sync.download(
        keyring,
        study_id='STUDY_ID',
        user_ids=['USER_ID'],
        data_streams=['identifiers', 'gps'],
        time_start='2018-06-15T00:00:00',
        time_end='2018-06-17T00:00:00'
    )


# Catches a download that silently drops or duplicates files, overall and per data stream.
# This is a parametrized test: pytest runs it once for each case listed in the decorator below,
# passing that case's values in as the test function's arguments.
# Checks how many files the mocked download (tests/data/download.v1.zip) contains.
# This test runs once per row. Each row is:
#   (data stream folder to count files in, or None to count every file; expected file count)
@pytest.mark.parametrize(
    ("folder", "expected_count"),
    [
        (None, 31),             # every file: 29 GPS + 1 identifier + 1 registry
        ("gps", 29),            # only files under <participant>/gps/
        ("identifiers", 1),     # only files under <participant>/identifiers/
    ],
    ids=["all_files", "gps", "identifiers"],
)
def test_download_file_count(
    mock_download_v1_api: RequestsMock,
    keyring: dict[str, str],
    folder: str | None,
    expected_count: int,
):
    """Test that download returns the expected number of files, in total and per data stream."""
    zf = sync.download(
        keyring,
        study_id='STUDY_ID',
        participant_ids=['USER_ID'],
        data_streams=['identifiers', 'gps'],
        time_start='2018-06-15T00:00:00',
        time_end='2018-06-17T00:00:00'
    )
    
    # Get the list of files in the zip (excluding directory entries)
    assert isinstance(zf, ZipFile)
    file_names = [zinfo.filename for zinfo in zf.infolist() if not zinfo.filename.endswith('/')]
    if folder is not None:
        file_names = [f for f in file_names if f"/{folder}/" in f]
    
    assert len(file_names) == expected_count


# Verifies the uncompressed (v1) download delivers the exact file contents, not just the right names.
def test_download_v1_contains_expected_files_with_correct_crcs(
    mock_download_v1_api: RequestsMock,
    keyring: dict[str, str],
    expected_uncompressed_filenames: set[tuple[str, int]],
):
    """Test download contains expected files with correct CRC values from original data."""
    # Call the download function
    zf = sync.download(
        keyring,
        study_id='STUDY_ID',
        participant_ids=['USER_ID'],
        data_streams=['identifiers', 'gps'],
        time_start='2018-06-15T00:00:00',
        time_end='2018-06-17T00:00:00'
    )
    
    # Get the actual files and their CRC values from the zip
    assert isinstance(zf, ZipFile)
    actual_files = {(zinfo.filename, zinfo.CRC) for zinfo in zf.infolist()}
    
    # Filter actual files to only include expected ones (excludes directories)
    filtered_actual_files = {
        (filename, crc) for filename, crc in actual_files
        if filename in {f for f, _ in expected_uncompressed_filenames}
    }
    
    # Verify that the CRC values match exactly
    assert filtered_actual_files == expected_uncompressed_filenames


# Verifies the compressed (v2) download delivers the exact file contents, not just the right names.
def test_download_v2_contains_expected_files_with_correct_crcs(
    mock_download_v2_api: RequestsMock,
    keyring: dict[str, str],
    expected_compressed_filenames: set[tuple[str, int]],
):
    """Test download contains expected files with correct CRC values from original data."""
    # Call the download function
    zf = sync.download(
        keyring,
        study_id='STUDY_ID',
        participant_ids=['USER_ID'],
        data_streams=['identifiers', 'gps'],
        time_start='2018-06-15T00:00:00',
        time_end='2018-06-17T00:00:00',
        compressed=True,
    )
    
    # Get the actual files and their CRC values from the zip
    assert isinstance(zf, ZipFile)
    actual_files = {(zinfo.filename, zinfo.CRC) for zinfo in zf.infolist()}
    
    # Filter actual files to only include expected ones (excludes directories)
    filtered_actual_files = {
        (filename, crc) for filename, crc in actual_files
        if filename in {f for f, _ in expected_compressed_filenames}
    }
    
    # Verify that the CRC values match exactly
    assert filtered_actual_files == expected_compressed_filenames


# Users can pick either endpoint, so both must deliver identical data once decompressed.
def test_download_v1_and_v2_have_same_underlying_data(
    mock_download_v1_and_v2_api: RequestsMock,
    keyring: dict[str, str],
    expected_compressed_filenames: set[tuple[str, int]],
    expected_uncompressed_filenames: set[tuple[str, int]],
):
    compressed_filenames = {n[:-4] for n, _ in expected_compressed_filenames}
    compressed_filenames.remove("regi")
    compressed_filenames.add("registry")
    uncompressed_filenames = {n for n, _ in expected_uncompressed_filenames}
    assert compressed_filenames == uncompressed_filenames
    names = compressed_filenames
    
    
    zf1 = sync.download(
        keyring,
        study_id='STUDY_ID',
        participant_ids=['USER_ID'],
        data_streams=['identifiers', 'gps'],
        time_start='2018-06-15T00:00:00',
        time_end='2018-06-17T00:00:00'
    )
    zf2 = sync.download(
        keyring,
        study_id='STUDY_ID',
        participant_ids=['USER_ID'],
        data_streams=['identifiers', 'gps'],
        time_start='2018-06-15T00:00:00',
        time_end='2018-06-17T00:00:00',
        compressed=True,
    )
    
    assert isinstance(zf1, ZipFile)
    assert isinstance(zf2, ZipFile)
    
    names.remove("registry")
    for name in names:
        
        data1 = zf1.read(name)
        data2 = zstd.decompress(zf2.read(name+".zst"))
        assert data1 == data2
    
    assert zf1.read("registry") == zf2.read("registry")


# The requested time window is the user's main filter; the zip must contain data for those days.
def test_download_gps_files_cover_requested_dates(mock_download_v1_api: RequestsMock, keyring: dict[str, str]):
    """Test that the downloaded GPS files cover the requested date range (June 15-16, 2018)."""
    zf = sync.download(
        keyring,
        study_id='STUDY_ID',
        participant_ids=['USER_ID'],
        data_streams=['identifiers', 'gps'],
        time_start='2018-06-15T00:00:00',
        time_end='2018-06-17T00:00:00'
    )
    
    assert isinstance(zf, ZipFile)
    gps_files = [zinfo.filename for zinfo in zf.infolist() if '/gps/' in zinfo.filename]
    assert any('2018-06-15' in f for f in gps_files)
    assert any('2018-06-16' in f for f in gps_files)


# A request with wrong credentials or parameters fails on the server, so the body is checked on both endpoints.
# This is a parametrized test: pytest runs it once for each case listed in the decorator below,
# passing that case's values in as the test function's arguments.
# Checks that download() sends the right request body to both download endpoints.
# compressed=False calls /get-data/v1, and compressed=True calls /get-data/v2. Each endpoint has
# its own mock fixture in conftest.py, so each row names the fixture to load, and the test loads it
# with request.getfixturevalue(). This test runs once per row. Each row is:
#   (name of the mock fixture to load, value of download()'s `compressed` argument)
@pytest.mark.parametrize(
    ("mock_api_fixture", "compressed"),
    [
        ("mock_download_v1_api", False),   # uncompressed download, v1 endpoint
        ("mock_download_v2_api", True),    # compressed download, v2 endpoint
    ],
    ids=["v1", "v2"],
)
def test_download_api_request(
    request: pytest.FixtureRequest, keyring: dict[str, str], mock_api_fixture: str, compressed: bool
):
    """Test that download makes the correct API request against both endpoint versions."""
    mock_api: RequestsMock = request.getfixturevalue(mock_api_fixture)
    sync.download(
        keyring,
        study_id='STUDY_ID',
        participant_ids=['USER_ID'],
        data_streams=['identifiers', 'gps'],
        time_start='2018-06-15T00:00:00',
        time_end='2018-06-17T00:00:00',
        compressed=compressed,
    )
    
    # Verify the API was called correctly
    assert len(mock_api.calls) == 1
    request_body = mock_api.calls[0].request.body
    
    # Check that the request contains expected parameters
    assert isinstance(request_body, str)
    assert 'access_key=ACCESS_KEY' in request_body
    assert 'secret_key=SECRET_KEY' in request_body
    assert 'study_id=STUDY_ID' in request_body
    # the api's user_ids parameter is misnamed, it has been changed to participant_ids in newer
    # backends, but user_ids will not be deprecated on the backend for compatibility.
    assert 'user_ids=USER_ID' in request_body


# A flaky network must not lose a download; transient request errors are retried.
# This is a parametrized test: pytest runs it once for each case listed in the decorator below,
# passing that case's values in as the test function's arguments.
@pytest.mark.parametrize(
    "exception_type",
    # Include Timeout subclasses explicitly so the test documents their retry behavior.
    [
        requests.exceptions.ConnectionError,
        requests.exceptions.Timeout,
        requests.exceptions.ConnectTimeout,
        requests.exceptions.ReadTimeout,
    ],
)
def test_download_request_exception_retries_and_succeeds(
    keyring: dict[str, str],
    mock_zip_data_uncompressed: bytes,
    exception_type: type[requests.exceptions.RequestException],
):
    """Test retryable exceptions raised while submitting the request."""
    with responses.RequestsMock() as rsps:
        rsps.add(
            responses.POST,
            'https://studies.beiwe.org/get-data/v1',
            body=exception_type("Transient request failure")
        )
        rsps.add(
            responses.POST,
            'https://studies.beiwe.org/get-data/v1',
            body=mock_zip_data_uncompressed,
            status=200,
            content_type='application/zip'
        )
        
        zf = sync.download(
            keyring,
            study_id='STUDY_ID',
            participant_ids=['USER_ID'],
            data_streams=['identifiers', 'gps'],
            time_start='2018-06-15T00:00:00',
            time_end='2018-06-17T00:00:00'
        )
        
        assert isinstance(zf, ZipFile)
        assert len(rsps.calls) == 2


# A connection that drops mid-download must be retried from scratch, not leave a truncated zip.
# This is a parametrized test: pytest runs it once for each case listed in the decorator below,
# passing that case's values in as the test function's arguments.
@pytest.mark.parametrize(
    "exception_type",
    # These errors occur after a successful response starts streaming and may be transient.
    [
        requests.exceptions.ChunkedEncodingError,
        requests.exceptions.ContentDecodingError,
    ],
)
def test_download_stream_exception_retries_and_succeeds(
    keyring: dict[str, str],
    mock_zip_data_uncompressed: bytes,
    mocker: MockerFixture,
    exception_type: type[requests.exceptions.RequestException],
):
    """Test that download retries failures while streaming response content."""
    # A retry must discard the partial response body before writing the next attempt.
    original_iterate_with_spinner = sync.iterate_with_spinner
    iterate_with_spinner = mocker.patch('mano.sync.iterate_with_spinner')
    
    def streaming_failure_then_success(resp, content, show_progress):
        if iterate_with_spinner.call_count == 1:
            raise exception_type("Transient streaming failure")
        return original_iterate_with_spinner(resp, content, show_progress)

    # this error occurs in an odd spot because iterations is linked to the spinner
    iterate_with_spinner.side_effect = streaming_failure_then_success
    
    with responses.RequestsMock() as rsps:
        rsps.add(
            responses.POST,
            'https://studies.beiwe.org/get-data/v1',
            body=mock_zip_data_uncompressed,
            status=200,
            content_type='application/zip'
        )
        rsps.add(
            responses.POST,
            'https://studies.beiwe.org/get-data/v1',
            body=mock_zip_data_uncompressed,
            status=200,
            content_type='application/zip'
        )
        
        zf = sync.download(
            keyring,
            study_id='STUDY_ID',
            participant_ids=['USER_ID'],
            data_streams=['identifiers', 'gps'],
            time_start='2018-06-15T00:00:00',
            time_end='2018-06-17T00:00:00'
        )
        
        assert isinstance(zf, ZipFile)
        assert len(rsps.calls) == 2
        assert iterate_with_spinner.call_count == 2


# Proxy and TLS errors need user action, so retrying only wastes time and hides the real problem.
# This is a parametrized test: pytest runs it once for each case listed in the decorator below,
# passing that case's values in as the test function's arguments.
@pytest.mark.parametrize(
    "exception_type",
    # Proxy and TLS failures usually require configuration changes, so retrying will not help.
    [
        requests.exceptions.ProxyError,
        requests.exceptions.SSLError,
    ],
)
def test_download_configuration_connection_error_does_not_retry(
    keyring: dict[str, str],
    exception_type: type[requests.exceptions.ConnectionError],
):
    """Test ConnectionError subclasses that normally require configuration changes."""
    with responses.RequestsMock() as rsps:
        rsps.add(
            responses.POST,
            'https://studies.beiwe.org/get-data/v1',
            body=exception_type("Non-retryable connection failure")
        )

        with pytest.raises(exception_type, match="Non-retryable connection failure"):
            sync.download(
                keyring,
                study_id='STUDY_ID',
                participant_ids=['USER_ID'],
                data_streams=['identifiers', 'gps'],
                time_start='2018-06-15T00:00:00',
                time_end='2018-06-17T00:00:00'
            )

        assert len(rsps.calls) == 1


# Server hiccups (5xx) are temporary, so they are retried before giving up.
def test_download_500_error_retries_and_succeeds(
    keyring: dict[str, str], mock_zip_data_uncompressed: bytes
):
    """Test that download retries 500-level HTTP responses."""
    with responses.RequestsMock() as rsps:
        rsps.add(
            responses.POST,
            'https://studies.beiwe.org/get-data/v1',
            status=500,
            body="Internal Server Error"
        )
        rsps.add(
            responses.POST,
            'https://studies.beiwe.org/get-data/v1',
            body=mock_zip_data_uncompressed,
            status=200,
            content_type='application/zip'
        )
        
        zf = sync.download(
            keyring,
            study_id='STUDY_ID',
            participant_ids=['USER_ID'],
            data_streams=['identifiers', 'gps'],
            time_start='2018-06-15T00:00:00',
            time_end='2018-06-17T00:00:00'
        )
        
        assert isinstance(zf, ZipFile)
        assert len(rsps.calls) == 2


# A 4xx means the request itself is wrong, so retrying cannot help and the error should surface at once.
def test_download_400_error_does_not_retry(keyring: dict[str, str]):
    """Test that download does not retry 400-level HTTP responses."""
    with responses.RequestsMock() as rsps:
        rsps.add(
            responses.POST,
            url := 'https://studies.beiwe.org/get-data/v1',
            status=400,
            body="Bad Request"
        )
        
        with pytest.raises(APIError, match=str(NOT_200_OK_ERROR(400, url))):
            sync.download(
                keyring,
                study_id='STUDY_ID',
                participant_ids=['USER_ID'],
                data_streams=['identifiers', 'gps'],
                time_start='2018-06-15T00:00:00',
                time_end='2018-06-17T00:00:00'
            )
        
        assert len(rsps.calls) == 1


# Retries must be bounded; a server that stays down gives the user a clear API error.
def test_download_repeated_500_error_raises_api_error(keyring: dict[str, str]):
    """Test that download raises after repeated 500-level HTTP responses."""
    with responses.RequestsMock() as rsps:
        for _ in range(sync.GlobalSettings.download_retry_attempts):
            rsps.add(
                responses.POST,
                url := 'https://studies.beiwe.org/get-data/v1',
                status=500,
                body="Internal Server Error"
            )
        
        with pytest.raises(APIError, match=str(NOT_200_OK_ERROR(500, url))):
            sync.download(
                keyring,
                study_id='STUDY_ID',
                participant_ids=['USER_ID'],
                data_streams=['identifiers', 'gps'],
                time_start='2018-06-15T00:00:00',
                time_end='2018-06-17T00:00:00'
            )
        
        assert len(rsps.calls) == sync.GlobalSettings.download_retry_attempts


# Retries must be bounded; a network that stays down gives the user the original connection error.
def test_download_repeated_connection_error_reraises(keyring: dict[str, str]):
    """Test that download raises after repeated connection errors."""
    with responses.RequestsMock() as rsps:
        for _ in range(sync.GlobalSettings.download_retry_attempts):
            rsps.add(
                responses.POST,
                'https://studies.beiwe.org/get-data/v1',
                body=requests.exceptions.ConnectionError("Connection refused")
            )
        
        with pytest.raises(requests.exceptions.ConnectionError, match="Connection refused"):
            sync.download(
                keyring,
                study_id='STUDY_ID',
                participant_ids=['USER_ID'],
                data_streams=['identifiers', 'gps'],
                time_start='2018-06-15T00:00:00',
                time_end='2018-06-17T00:00:00'
            )
        
        assert len(rsps.calls) == sync.GlobalSettings.download_retry_attempts


# The registry is how the server skips files we already have, so it must reach the server in the request.
def test_download_sends_registry_param(keyring: dict[str, str], mock_zip_data_uncompressed: bytes):
    """ When a registry dict is provided it should be JSON-encoded and included in the payload. """
    with responses.RequestsMock() as rsps:
        rsps.add(
            responses.POST,
            'https://studies.beiwe.org/get-data/v1',
            body=mock_zip_data_uncompressed,
            status=200,
            content_type='application/zip',
        )
        sync.download(
            keyring,
            study_id='STUDY_ID',
            registry={'some/file.csv': 'somehash'},
        )
        body = str(rsps.calls[0].request.body)
        assert 'registry=' in body
        assert 'some%2Ffile.csv' in body or 'some/file.csv' in body


# Users rely on the download speed summary in the log; it must appear when time has passed.
def test_download_logs_nonzero_elapsed_time(
    mock_download_v1_api: RequestsMock, keyring: dict[str, str], mocker: MockerFixture, caplog: pytest.LogCaptureFixture
):
    """ When the download takes measurable time, the MB/s summary line should be logged. """
    mocker.patch("mano.sync.perf_counter", side_effect=[0.0, 0.5])
    with caplog.at_level(logging.INFO, logger="mano"):
        sync.download(keyring, study_id='STUDY_ID')
    assert any("average of" in record.message for record in caplog.records)


# If the server returns something that is not a zip, the user needs an error and the bad file kept for debugging.
def test_do_download_bad_zip_raises_download_error(
        keyring: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """ A non-zip response body should raise DownloadError and leave a debug file on disk. """
    monkeypatch.chdir(tmp_path)
    with responses.RequestsMock() as rsps:
        rsps.add(
            responses.POST,
            'https://studies.beiwe.org/get-data/v1',
            body=b'this is not a zip file',
            status=200,
            content_type='application/zip',
        )
        with pytest.raises(DownloadError, match="bad zip file written to"):
            sync.download(keyring, study_id='STUDY_ID')

    debug_files = [f for f in tmp_path.iterdir() if f.name.startswith('beiwe') and f.name.endswith('.zip')]
    assert len(debug_files) == 1
    assert debug_files[0].read_bytes() == b'this is not a zip file'


#
# Test Type Validation for download
#

# keyring: dict[str, str]
# study_id: str
# participant_ids: list[str] | None = None
# data_streams: list[str] | None = None
# time_start: str | datetime | None = None
# time_end: str | datetime | None = None
# registry: dict[str, str] | None = None
# compressed: bool = False
# progress: int = 0
# user_ids: list[str] | None = None


# Wrong argument types must fail early with a clear message instead of an obscure error mid-download.
def test_download_type_validation_raises_on_bad_types(
    keyring: dict[str, str], mocker: MockerFixture
):
    mocker.patch('mano.sync._download')  # prevent actual download
    
    with pytest.raises(TypeError, match=".*keyring.*dict.*"):
        sync.download(
            keyring='not a dict',  # type: ignore
            study_id='STUDY_ID',
        )
    with pytest.raises(TypeError, match=".*study_id.*str.*"):
        sync.download(
            keyring=keyring,
            study_id=12345,  # type: ignore
        )
    with pytest.raises(TypeError, match=".*participant_ids.*list.*"):
        sync.download(
            keyring=keyring,
            study_id='STUDY_ID',
            participant_ids=12345,  # type: ignore
        )
    with pytest.raises(TypeError, match=".*data_streams.*list.*"):
        sync.download(
            keyring=keyring,
            study_id='STUDY_ID',
            data_streams='not a list',  # type: ignore
        )
    with pytest.raises(TypeError, match=".*time_start.*datetime.*"):
        sync.download(
            keyring=keyring,
            study_id='STUDY_ID',
            time_start=12345,  # type: ignore
        )
    with pytest.raises(TypeError, match=".*time_end.*datetime.*"):
        sync.download(
            keyring=keyring,
            study_id='STUDY_ID',
            time_end=12345,  # type: ignore
        )
    with pytest.raises(TypeError, match=".*registry.*dict.*"):
        sync.download(
            keyring=keyring,
            study_id='STUDY_ID',
            registry='not a dict',  # type: ignore
        )
    with pytest.raises(TypeError, match=".*compressed.*bool.*"):
        sync.download(
            keyring=keyring,
            study_id='STUDY_ID',
            compressed='not a bool',  # type: ignore
        )
    with pytest.raises(TypeError, match=".*progress.*int.*"):
        sync.download(
            keyring=keyring,
            study_id='STUDY_ID',
            progress='not an int',  # type: ignore
        )
    with pytest.raises(TypeError, match=".*user_ids.*list.*"):
        sync.download(
            keyring=keyring,
            study_id='STUDY_ID',
            user_ids=12345,  # type: ignore
        )


# Validation must not reject valid calls, including the deprecated user_ids spelling.
def test_download_type_validation_passes_on_good_types(keyring: dict[str, str], mocker: MockerFixture):
    mocker.patch('mano.sync._download')  # prevent actual download
    
    # should not raise
    sync.download(
        keyring=keyring,
        study_id='STUDY_ID',
        participant_ids=['USER_ID'],
        data_streams=['gps'],
        time_start='2018-06-15T00:00:00',
        time_end='2018-06-17T00:00:00',
        registry={'some_file': 'some_hash'},
        compressed=True,
        progress=1,
        # user_ids=['USER_ID'],
    )
    # can't have both participant_ids and user_ids
    sync.download(
        keyring=keyring,
        study_id='STUDY_ID',
        # participant_ids=['USER_ID'],
        data_streams=['gps'],
        time_start='2018-06-15T00:00:00',
        time_end='2018-06-17T00:00:00',
        registry={'some_file': 'some_hash'},
        compressed=True,
        progress=1,
        user_ids=['USER_ID'],
    )


# Callers (and the CLI) often pass IDs as a comma-separated string; it must be accepted and split.
# This is a parametrized test: pytest runs it once for each case listed in the decorator below,
# passing that case's values in as the test function's arguments.
# Checks that download() accepts participant_ids as a single string (not just a list) and splits it
# on commas before passing it on to _download(). This test runs once per row. Each row is:
#   (string passed as participant_ids, list that _download() should receive)
@pytest.mark.parametrize(
    ("participant_ids", "expected_participant_ids"),
    [
        ("USER_ID", ["USER_ID"]),                        # one ID becomes a one-item list
        ("USER_ID,user_id", ["USER_ID", "user_id"]),     # comma-separated IDs are split
    ],
    ids=["single", "comma_separated_pair"],
)
def test_download_participant_ids_string_works(
    keyring: dict[str, str],
    mocker: MockerFixture,
    participant_ids: str,
    expected_participant_ids: list[str],
):
    """Test that download accepts participant IDs as a (comma-separated) string."""
    dl = mocker.patch("mano.sync._download")
    time_start = datetime(2018, 6, 15, 0, 0, 0, tzinfo=UTC)
    time_end = datetime(2018, 6, 17, 0, 0, 0, tzinfo=UTC)
    _zf = sync.download(
        keyring,
        study_id='STUDY_ID',
        participant_ids=participant_ids,
        data_streams=['identifiers', 'gps'],
        time_start=time_start,
        time_end=time_end,
    )
    dl.assert_called_once_with(
        keyring,
        'STUDY_ID',
        False,
        ['identifiers', 'gps'],
        {},
        time_start,
        time_end,
        expected_participant_ids,
    )


# Bad values (not bad types) must fail early with a clear message, before any network call.
def test_download_non_type_error_validation(keyring: dict[str, str]):
    
    # can't have both participant_ids and user_ids
    with pytest.raises(ValueError, match=".*you cannot provide both\\.$"):
        sync.download(
            keyring=keyring,
            study_id='STUDY_ID',
            participant_ids=['USER_ID'],
            user_ids=['USER_ID'],
        )
    
    # bad data stream
    with pytest.raises(ValueError, match=".*invalid.*random_stream.*"):
        sync.download(
            keyring=keyring,
            study_id='STUDY_ID',
            participant_ids=['USER_ID'],
            data_streams=['gps', 'random_stream'],
        )
    
    # end time before start time
    with pytest.raises(sync.DownloadError, match=".*is after end_time.*"):
        sync.download(
            keyring=keyring,
            study_id='STUDY_ID',
            participant_ids=['USER_ID'],
            time_start='2018-06-17T00:00:00',
            time_end='2018-06-15T00:00:00',
        )
    
    # unparsable time_start
    with pytest.raises(UnParsableTimeError, match=".*could not parse time string.*"):
        sync.download(
            keyring=keyring,
            study_id='STUDY_ID',
            participant_ids=['USER_ID'],
            time_start='not a date',
        )
    # unparsable time_end
    with pytest.raises(UnParsableTimeError, match=".*could not parse time string.*"):
        sync.download(
            keyring=keyring,
            study_id='STUDY_ID',
            participant_ids=['USER_ID'],
            time_end='not a date',
        )

#
# test backfill function
#

# these helpers make the test code legible....
def default_backfill_kwargs(tmp_path: Path, keyring: dict[str, str]) -> dict:
    return dict(
        compressed=False,
        data_streams=['gps'],
        keyring=keyring,
        lock=[],
        output_dir=str(tmp_path),
        participant_id='6y6s1w4g',
        passphrase=None,
        study_id='STUDY_ID',
        end_date=None,
    )


def default_backfill_download_kwargs(start: datetime, end: datetime) -> dict:
    return {
        "study_id": "STUDY_ID",
        "participant_ids": ["6y6s1w4g"],
        "data_streams": ["gps"],
        "time_start": start,
        "time_end": end,
        "compressed": True,
        "registry": {},
    }


# Backfill works in fixed windows; the first window must start at the requested date and stop once caught up.
def test_backfill_calls_download_once_with_20_day_window_when_start_is_yesterday(
    mocker: MockerFixture,
    keyring: dict[str, str],
    tmp_path: Path,
    mock_zip_data_compressed: bytes,
):
    """ Test that backfill_participant calls download with correct parameters. """
    mock_download = mocker.patch(
        'mano.sync.download', return_value=ZipFile(BytesIO(mock_zip_data_compressed))
    )
    
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    yesterdt = today - timedelta(days=1)
    
    # one call to yesterday, so the next call will be the default backfill time plus 20 days, so
    # into the future, which should trigger the finish logic
    sync.backfill(
        start_date=yesterdt.date().isoformat(), **default_backfill_kwargs(tmp_path, keyring)
    )
    mock_download.assert_called_once_with(
        keyring,
        **default_backfill_download_kwargs(yesterdt, yesterdt+timedelta(days=20))
    )


# A UTC start date must not shift the download window by timezone, or days could be skipped or repeated.
def test_backfill_UTC_timezone_stripped_and_no_time_shifting(
    mocker: MockerFixture,
    keyring: dict[str, str],
    tmp_path: Path,
    mock_zip_data_compressed: bytes,
):
    mock_download = mocker.patch(
        'mano.sync.download', return_value=ZipFile(BytesIO(mock_zip_data_compressed))
    )
    
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    yesterdt_utc = today.replace(tzinfo=UTC) - timedelta(days=1)
    yesterdt_no_utc = today - timedelta(days=1)
    
    sync.backfill(
        start_date=yesterdt_utc,
        **default_backfill_kwargs(tmp_path, keyring)
    )
    mock_download.assert_called_once_with(
        keyring,
        **default_backfill_download_kwargs(yesterdt_no_utc, yesterdt_no_utc+timedelta(days=20))
    )


# Backfill must keep requesting consecutive windows until it reaches the present, with no gaps.
def test_backfill_requests_consecutive_20_day_windows_until_caught_up(
    mocker: MockerFixture,
    keyring: dict[str, str],
    tmp_path: Path,
    mock_zip_data_compressed: bytes,
):
    """ Test that backfill_participant calls download twice when needed. """
    mock_download = mocker.patch(
        'mano.sync.download', return_value=ZipFile(BytesIO(mock_zip_data_compressed))
    )
    
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    twenty_days_ago_dt = today - timedelta(days=20)
    
    sync.backfill(
        start_date=twenty_days_ago_dt.date().isoformat(),
        **default_backfill_kwargs(tmp_path, keyring)
    )
    
    # assert hits to download look good
    assert mock_download.call_count == 2
    mock_download.assert_any_call(
        keyring,
        **default_backfill_download_kwargs(twenty_days_ago_dt, twenty_days_ago_dt+timedelta(days=20))
    )
    mock_download.assert_any_call(
        keyring,
        **default_backfill_download_kwargs(twenty_days_ago_dt+timedelta(days=20), twenty_days_ago_dt+timedelta(days=40))
    )


# Running backfill when there is nothing new must not hit the server.
def test_backfill_makes_no_download_calls_when_up_to_date(
    mocker: MockerFixture,
    keyring: dict[str, str],
    tmp_path: Path,
):
    """ Test that backfill_participant makes no download calls when up to date. """
    mock_download = mocker.patch('mano.sync.download')  # intentionally missing a return_value so it errors.
    tomorrow = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    
    # set it to today so no calls are needed
    sync.backfill(
        start_date=tomorrow.date().isoformat(), **default_backfill_kwargs(tmp_path, keyring)
    )
    mock_download.assert_not_called()


# Leftover files from old versions must not change where backfill starts or linger on disk.
# This is a parametrized test: pytest runs it once for each case listed in the decorator below,
# passing that case's values in as the test function's arguments.
# Old versions of backfill wrote a `<participant>/.backfill` file holding the timestamp to resume
# from. Current backfill doesn't use that file, but leaving it on disk is misleading, so
# _backfill_participant deletes it. Backfill must also ignore the file's contents: it always starts
# from the `start_date` argument, even when the file holds a valid date.
# This test runs once per value. Each value is the text written into the old .backfill file.
@pytest.mark.parametrize(
    "old_file_contents",
    [
        "some invalid date",   # junk that can't be parsed as a date
        "YESTERDAY",           # a valid resume date (yesterday), replaced with a real date below
    ],
    ids=["junk_contents", "valid_resume_date"],
)
def test_old_backfill_tracking_file_is_deleted_and_ignored(
    mocker: MockerFixture,
    keyring: dict[str, str],
    tmp_path: Path,
    mock_zip_data_compressed: bytes,
    old_file_contents: str,
):
    mock_download = mocker.patch(
        'mano.sync.download', return_value=ZipFile(BytesIO(mock_zip_data_compressed))
    )
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    seven_days_ago = today - timedelta(days=7)
    if old_file_contents == "YESTERDAY":
        old_file_contents = yesterday.isoformat()

    # write the old tracking file where old versions of backfill put it
    backfill_file = tmp_path / '6y6s1w4g' / '.backfill'
    backfill_file.parent.mkdir(parents=True, exist_ok=True)
    backfill_file.write_text(old_file_contents)

    sync.backfill(
        start_date=seven_days_ago.date().isoformat(), **default_backfill_kwargs(tmp_path, keyring)
    )

    # the download window starts at start_date, not at anything read from the old file
    mock_download.assert_called_once_with(
        keyring,
        **default_backfill_download_kwargs(seven_days_ago, seven_days_ago + timedelta(days=20)),
    )
    assert not backfill_file.exists()


# Backfill must never rewrite files the user already has, or timestamps and downstream tools would be disturbed.
def test_backfill_does_not_overwrite_matching_files_compressed_compressed(
    mocker: MockerFixture,
    keyring: dict[str, str],
    tmp_path: Path,
    mock_zip_data_compressed: bytes,
    mock_zip_data_uncompressed: bytes,
):
    """ The backfill function needs to download _and compare hashes_ if there are file overwrites.
    This test tests when there is a mismatch between whether the files to be extracted from the zip
    file are supposed to come out as compressed (.zst), and  the existing files are compressed. """
    _test_backfill_does_not_overwrite(
        mocker, keyring, tmp_path, mock_zip_data_compressed, mock_zip_data_compressed, True
    )


# Same protection as the compressed case, for users who store their data uncompressed.
def test_backfill_does_not_overwrite_matching_files_uncompressed_uncompressed(
    mocker: MockerFixture,
    keyring: dict[str, str],
    tmp_path: Path,
    mock_zip_data_compressed: bytes,
    mock_zip_data_uncompressed: bytes,
):
    """ as test_backfill_does_not_overwrite_matching_files_compressed_compressed, but flip the
    initial data to uncompressed files, and the download with compressed=False to decompress files.
    (Note that backfill always downloads the compressed version.) """
    _test_backfill_does_not_overwrite(
        mocker, keyring, tmp_path, mock_zip_data_uncompressed, mock_zip_data_compressed, False
    )


def _test_backfill_does_not_overwrite(
    mocker: MockerFixture,
    keyring: dict[str, str],
    tmp_path: Path,
    data_to_decompress: bytes,
    mock_zip_data_compressed: bytes,
    compression_parameter: bool
):
    """ WOW FUN FACT - WANDOWS CAN'T DO FILE CREATION TIME PROPERLY SO THIS TEST GETS SLEEP STATEMENTS """
    
    target_folder = tmp_path / "target_folder"
    gps_path = target_folder / "6y6s1w4g" / "gps"
    identifiers_path = target_folder / "6y6s1w4g" / "identifiers"
    
    with ZipFile(BytesIO(data_to_decompress)) as zf:
        zf.extractall(target_folder)
    delete_file(target_folder / "registry")  # we don't want it in this current implementation
    
    # inserting sleeps for 0.02 seconds either side so that fs timestamps differ enough to be detected
    sleep(1/50)
    between_creation_and_potential_update = datetime.now().timestamp()
    sleep(1/50)
    
    # (tmp_path / "registry").
    _ = mocker.patch('mano.sync.download', return_value=ZipFile(BytesIO(mock_zip_data_compressed)))
    
    gps_list = listdir(gps_path)
    identifiers_list = listdir(identifiers_path)
    # guard: the checks below are meaningless if a data stream has no files
    assert gps_list
    assert identifiers_list
    
    original_contents = {
        folder / name: (folder / name).read_bytes()
        for folder, names in ((gps_path, gps_list), (identifiers_path, identifiers_list))
        for name in names
    }
    
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    sync.backfill(
        start_date=yesterday.date().isoformat(),
        **{
            **default_backfill_kwargs(tmp_path, keyring),
            "output_dir": str(target_folder),
            "compressed": compression_parameter,
        },
    )
    
    # file list in this case should be unchanged
    assert gps_list == listdir(gps_path)
    assert identifiers_list == listdir(identifiers_path)
    
    # This is how you test files were not modified or overwritten:
    # ctime is creation time, mtime is modified time
    for p, original_bytes in original_contents.items():
        ctime = p.stat().st_ctime
        mtime = p.stat().st_mtime
        assert ctime <= between_creation_and_potential_update, p
        assert mtime <= between_creation_and_potential_update, p
        assert p.read_bytes() == original_bytes, p




# Re-running backfill is routine, and the second run must leave the first run's files untouched.
def test_second_backfill_call_does_not_overwrite_files_from_first_call(
    mocker: MockerFixture,
    keyring: dict[str, str],
    tmp_path: Path,
    mock_zip_data_compressed: bytes,
):
    target_folder = tmp_path / "target_folder"
    yesterday = (datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)) - timedelta(days=1)
    
    m = mocker.patch('mano.sync.download')
    
    def iterate_files():
        # oh, its two layers of folders
        for folder in (target_folder).iterdir():
            if folder.is_dir():
                for subfolder in folder.iterdir():
                    if subfolder.is_dir():
                        for file in subfolder.iterdir():
                            if file.is_file():  # o hay checking if its a file makes metadata
                                yield file      # stable. obviously!  (wtf)
    
    def do_backfill():
        m.return_value = ZipFile(BytesIO(copy(mock_zip_data_compressed)))
        sync.backfill(
            start_date=yesterday.date().isoformat(),
            **{
                **default_backfill_kwargs(tmp_path, keyring),
                "output_dir": str(target_folder),
                "compressed": True,
            },
        )
        sleep(1/50)  # wandows requires sleep statements
    
    do_backfill()
    
    for file in iterate_files():  # this appears to be necessary, I assume it does a file sync?
        file.touch()              # but it probably fails on wandows and will require more check.
    
    # make a comprehensive record of the creation and modified times of the files in the tmp_folder
    file_info_1 = {}
    for file in iterate_files():
        file_info_1[file.name] = (file.stat().st_mtime, file.stat().st_ctime, file.stat().st_size, file.read_bytes())
    
    do_backfill()
    
    """
    FOR REASONS BEYOND THE KEN OF MAN, this test is somehow inconsistent based on minute changes in
    behavior of exactly how we test variables here, whether the above touch() calls are made, and
    whether the sleep statement in the do_backfill() function exists vs _unfathomably_ whether there
    is a sleep statement outside of the function.
    
    Eventually I found that reading the files several times... made the data in file_info_2 correct
    Then I found it seemed to be the formatting of these values into the strings instead of
    comparing them directly.  Sure.  Uh-hunh.  Moving on with my life.
    """
    
    file_info_2 = {}
    for file in iterate_files():
        file_info_2[file.name] = (file.stat().st_mtime, file.stat().st_ctime, file.stat().st_size, file.read_bytes())
    # file_info_3 = {}
    # for file in iterate_files():
    #     file_info_3[file.name] = (file.stat().st_mtime, file.stat().st_ctime, file.stat().st_size, file.read_bytes())
    # file_info_4 = {}
    # for file in iterate_files():
    #     file_info_4[file.name] = (file.stat().st_mtime, file.stat().st_ctime, file.stat().st_size, file.read_bytes())
    
    for file in iterate_files():
        f = file_info_1[file.name]
        f1 = f"orig mtime: {f[0]}, orig ctime: {f[1]}, orig size: {f[2]}, orig_bytes len: {len(f[3])}"
        
        f = file_info_2[file.name]
        f2 = f"orig mtime: {f[0]}, orig ctime: {f[1]}, orig size: {f[2]}, orig_bytes len: {len(f[3])}"
        
        # f = file_info_3[file.name]
        # f3 = f"orig mtime: {f[0]}, orig ctime: {f[1]}, orig size: {f[2]}, orig_bytes len: {len(f[3])}"
        
        # f = file_info_4[file.name]
        # f4 = f"orig mtime: {f[0]}, orig ctime: {f[1]}, orig size: {f[2]}, orig_bytes len: {len(f[3])}"
        
        # print(f"{file.name}:\n  {f1}\n  {f2}\n  {f3}\n  {f4}")
        assert f1 == f2  # == f3 == f4



#
# Test Type Validation for backfill
#

# keyring: dict[str, str]
# study_id: str
# participant_id: str
# output_dir: str
# start_date: str | datetime = EARLIEST_POSSIBLE_DATA_DT
# data_streams: list[str] | None = None
# lock: list[str] | None = None
# passphrase: str | None = None
# user_id: str | None = None


# Wrong argument types must fail early with a clear message instead of an obscure error mid-backfill.
def test_backfill_type_validation_raises_on_bad_types(mocker: MockerFixture):
    mocker.patch('mano.sync._download')  # prevent actual download
    start_date = datetime(2024, 7, 30)
    
    with pytest.raises(TypeError, match=".*keyring.*dict.*"):
        sync.backfill(
            keyring="not a dict",  # type: ignore
            study_id="STUDY_ID",
            participant_id="USER_ID",
            output_dir="/tmp",
            start_date=start_date,
        )
    with pytest.raises(TypeError, match=".*study_id.*str.*"):
        sync.backfill(
            keyring={},
            study_id=12345,  # type: ignore
            participant_id="USER_ID",
            output_dir="/tmp",
            start_date=start_date,
        )
    with pytest.raises(TypeError, match=".*participant_id.*str.*"):
        sync.backfill(
            keyring={},
            study_id="STUDY_ID",
            participant_id=12345,  # type: ignore
            output_dir="/tmp",
            start_date=start_date,
        )
    with pytest.raises(TypeError, match=".*output_dir.*str.*"):
        sync.backfill(
            keyring={},
            study_id="STUDY_ID",
            participant_id="USER_ID",
            output_dir=12345,  # type: ignore
            start_date=start_date,
        )
    with pytest.raises(TypeError, match=".*start_date.*datetime.*"):
        sync.backfill(
            keyring={},
            study_id="STUDY_ID",
            participant_id="USER_ID",
            output_dir="/tmp",
            start_date=12345,  # type: ignore
        )
    with pytest.raises(TypeError, match=".*end_date.*datetime.*"):
        sync.backfill(
            keyring={},
            study_id="STUDY_ID",
            participant_id="USER_ID",
            output_dir="/tmp",
            start_date=start_date,
            end_date=12345,  # type: ignore
        )
    with pytest.raises(TypeError, match=".*data_streams.*list.*"):
        sync.backfill(
            keyring={},
            study_id="STUDY_ID",
            participant_id="USER_ID",
            output_dir="/tmp",
            data_streams="not a list",  # type: ignore
            start_date=start_date,
        )
    with pytest.raises(TypeError, match=".*lock.*list.*"):
        sync.backfill(
            keyring={},
            study_id="STUDY_ID",
            participant_id="USER_ID",
            output_dir="/tmp",
            start_date=start_date,
            lock="not a list",  # type: ignore
            passphrase="aoeustaoeu"  # passphrase is required if lock is used
        )
    with pytest.raises(TypeError, match=".*passphrase.*str.*"):
        sync.backfill(
            keyring={},
            study_id="STUDY_ID",
            participant_id="USER_ID",
            output_dir="/tmp",
            start_date=start_date,
            passphrase=12345,  # type: ignore
            lock=["gps"]  # lock is required if passphrase is used
        )
    with pytest.raises(TypeError, match=".*user_id.*str.*"):
        sync.backfill(
            keyring={},
            study_id="STUDY_ID",
            participant_id="USER_ID",
            output_dir="/tmp",
            user_id=12345,  # type: ignore
            start_date=start_date,
        )
    with pytest.raises(TypeError, match=".*compressed.*bool.*"):
        sync.backfill(
            keyring={},
            study_id="STUDY_ID",
            participant_id="USER_ID",
            output_dir="/tmp",
            start_date=start_date,
            compressed="not a bool",  # type: ignore
        )


# Every documented form of start_date must be accepted so users are not forced into one format.
# This is a parametrized test: pytest runs it once for each case listed in the decorator below,
# passing that case's values in as the test function's arguments.
# Checks that backfill() accepts every supported form of start_date without raising, and goes on
# to call _backfill_participant. All values below mean June 15, 2018. This test runs once per value.
@pytest.mark.parametrize(
    "start_date",
    [
        "2018-06-15T00:00:00",    # ISO datetime string
        "2018-06-15",             # ISO date string
        date(2018, 6, 15),        # datetime.date object
        datetime(2018, 6, 15),    # datetime.datetime object
    ],
    ids=["datetime_string", "date_string", "date", "datetime"],
)
def test_backfill_type_validation_passes_on_good_types(
    keyring: dict[str, str], mocker: MockerFixture, tmp_path: Path, start_date: str | date | datetime
):
    mock_backfill_participant = mocker.patch("mano.sync._backfill_participant")  # prevent actual download
    
    # should not raise
    sync.backfill(
        keyring=keyring,
        study_id="STUDY_ID",
        participant_id="USER_ID",
        output_dir=str(tmp_path),
        start_date=start_date,
        data_streams=["gps"],
        lock=["gps"],
        passphrase="some_passphrase",
    )
    mock_backfill_participant.assert_called_once()


# Old scripts still pass user_id; the deprecated alias must keep working until it is removed.
def test_backfill_type_validation_passes_on_deprecated_user_id(
    keyring: dict[str, str], mocker: MockerFixture, tmp_path: Path
):
    mock_backfill_participant = mocker.patch("mano.sync._backfill_participant")  # prevent actual download
    
    # cannot have both participant_id and user_id
    sync.backfill(
        keyring=keyring,
        study_id="STUDY_ID",
        participant_id=None,  # type: ignore #      have to set to None, it is a positional arg
        output_dir=str(tmp_path),
        start_date="2018-06-15T00:00:00",
        data_streams=["gps"],
        lock=["gps"],
        passphrase="some_passphrase",
        user_id="USER_ID",
    )
    mock_backfill_participant.assert_called_once()


# Bad values and inconsistent options must fail early with a clear message, before anything is downloaded or written.
def test_backfill_non_type_error_validation(keyring: dict[str, str], tmp_path: Path):
    start_date = datetime(2018, 6, 15)
    # cannot have both participant_id and user_id
    with pytest.raises(ValueError, match=".*you cannot provide both\\.$"):
        sync.backfill(
            keyring=keyring,
            study_id="STUDY_ID",
            start_date=start_date,
            participant_id="USER_ID",
            output_dir=str(tmp_path),
            user_id="USER_ID",
        )
    
    # passphrase without lock
    with pytest.raises(ValueError, match=".*parameter cannot be empty if `passphrase`.*"):
        sync.backfill(
            keyring=keyring,
            study_id="STUDY_ID",
            start_date=start_date,
            participant_id="USER_ID",
            output_dir=str(tmp_path),
            passphrase="some_passphrase",
        )
    
    # lock without passphrase
    with pytest.raises(ValueError, match=".*parameter cannot be empty if `lock`.*"):
        sync.backfill(
            keyring=keyring,
            study_id="STUDY_ID",
            start_date=start_date,
            participant_id="USER_ID",
            output_dir=str(tmp_path),
            lock=["gps"],
        )
    
    # invalid data stream in lock
    with pytest.raises(ValueError, match="backfill - `lock` - invalid data streams:.*random_stream.*"):
        sync.backfill(
            keyring=keyring,
            study_id="STUDY_ID",
            start_date=start_date,
            participant_id="USER_ID",
            output_dir=str(tmp_path),
            lock=["gps", "random_stream"],
            passphrase="some_passphrase",
        )
    
    # invalid data stream in data_streams
    with pytest.raises(ValueError, match="backfill - `data_streams` - invalid data streams:.*random_stream.*"):
        sync.backfill(
            keyring=keyring,
            study_id="STUDY_ID",
            start_date=start_date,
            participant_id="USER_ID",
            output_dir=str(tmp_path),
            data_streams=["gps", "random_stream"],
        )
    
    # empty start_date string
    with pytest.raises(ValueError, match=".*`start_date` and `end_date` parameters cannot be empty.*"):
        sync.backfill(
            keyring=keyring,
            study_id="STUDY_ID",
            participant_id="USER_ID",
            output_dir=str(tmp_path),
            start_date="",
        )

    # non-string item inside data_streams
    with pytest.raises(TypeError, match="`data_streams item`.*must be a `str`"):
        sync.backfill(
            keyring=keyring,
            study_id="STUDY_ID",
            start_date=start_date,
            participant_id="USER_ID",
            output_dir=str(tmp_path),
            data_streams=["gps", 123],
        )

    # non-string item inside lock
    with pytest.raises(TypeError, match="`lock item`.*must be a `str`"):
        sync.backfill(
            keyring=keyring,
            study_id="STUDY_ID",
            start_date=start_date,
            participant_id="USER_ID",
            output_dir=str(tmp_path),
            lock=["gps", 123],
            passphrase="some_passphrase",
        )

    # Invalid dates currently raise UnParsableTimeError from validate_required_datetime.
    with pytest.raises(UnParsableTimeError, match="could not parse time string"):
        sync.backfill(
            keyring=keyring,
            study_id="STUDY_ID",
            participant_id="USER_ID",
            output_dir=str(tmp_path),
            start_date="not-a-real-date-at-all",
        )


# Normally, validate_required_datetime turns a ParserError into UnParsableTimeError.
# We mock a ParserError to testt he backup error handling code for start and end date.
def test_backfill_dead_start_date_parsererror_branch(mocker: MockerFixture, keyring: dict[str, str], tmp_path: Path):
    mocker.patch("mano.sync.validate_required_datetime", side_effect=ParserError("forced"))
    with pytest.raises(ValueError, match="could not parse"):
        sync.backfill(
            keyring=keyring,
            study_id="STUDY_ID",
            participant_id="USER_ID",
            output_dir=str(tmp_path),
            start_date="2024-01-01",
        )


# Covers a defensive branch that normal input cannot reach, so end_date still fails with a clear message.
def test_backfill_dead_end_date_parsererror_branch(mocker: MockerFixture, keyring: dict[str, str], tmp_path: Path):
    mocker.patch(
        "mano.sync.validate_required_datetime",
        side_effect=[datetime(2024, 1, 1), ParserError("forced")],
    )
    with pytest.raises(ValueError, match="could not parse"):
        sync.backfill(
            keyring=keyring,
            study_id="STUDY_ID",
            participant_id="USER_ID",
            output_dir=str(tmp_path),
            start_date="2024-01-01",
            end_date="2024-02-01",
        )


# An end date that is not after the start would produce an empty or endless backfill, so it is rejected.
def test_backfill_end_date_before_start_date_raises(
    mocker: MockerFixture, tmp_path: Path, keyring: dict[str, str]
):
    """ Test that backfill raises when end_date is before start_date. """
    mock_backfill_participant = mocker.patch('mano.sync._backfill_participant')  # prevent actual download
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    with pytest.raises(ValueError, match=".*must come after.*"):
        sync.backfill(
            keyring=keyring,
            study_id="STUDY_ID",
            participant_id="USER_ID",
            output_dir=str(tmp_path),
            start_date=today,
            end_date=yesterday,
        )
    
    # and the equality case
    with pytest.raises(ValueError, match=".*must come after.*"):
        sync.backfill(
            keyring=keyring,
            study_id="STUDY_ID",
            participant_id="USER_ID",
            output_dir=str(tmp_path),
            start_date=today,
            end_date=today,
        )
    mock_backfill_participant.assert_not_called()

#
# test backfill hashing and file management components
#

# TODO: we need to support `2024-02-16 09_00_00+00_00.csv` and `2024-02-16 09_00_00.csv` file paths
#   but always convert to +00_00


def setup_file_paths_components(tmp_path: Path) -> tuple[Path, ...]:
    """ Sets up every folder path we might need for the tests. """
    study_path = tmp_path / STUDY_ID
    participant_path = study_path / PARTICIPANT_ID
    stream_path = participant_path / DATA_STREAM_FOLDER
    fp_uncompr = stream_path / DATA_STREAM_FILE
    fp_compr = stream_path / (DATA_STREAM_FILE + ".zst")
    fp_encr = stream_path / (DATA_STREAM_FILE + ".lock")
    fp_encr_compr = stream_path / (DATA_STREAM_FILE + ".zst.lock")
    # always make the folder exist...
    stream_path.mkdir(parents=True, exist_ok=True)
    
    return study_path, participant_path, stream_path, fp_uncompr, fp_compr, fp_encr, fp_encr_compr


# A new participant with no files must give an empty registry so everything gets downloaded.
def test_generate_registry_hashes_no_files(tmp_path: Path):
    study_path, participant_path, stream_path, fp_uncompr, fp_compr, fp_encr, fp_encr_compr = \
        setup_file_paths_components(tmp_path)
    remote_hashes, local_hashes = sync.generate_registry_info(
        str(tmp_path),
        study_id=STUDY_ID,
        participant_id=PARTICIPANT_ID,
        passphrase=None,
    )
    assert remote_hashes == {}
    assert local_hashes == {}


# The server registry only knows the plain hash, so every on-disk form must match it or files get re-downloaded.
# This is a parametrized test: pytest runs it once for each case listed in the decorator below,
# passing that case's values in as the test function's arguments.
# Checks that generate_registry_info() gives the same hash no matter how a data file is stored on
# disk. The same file is written in each of its four stored forms. In every case the hash must
# match the plain file's hash (FILE_SHA1_HASH_*), because the server registry only knows that one.
# This test runs once per row. Each row is:
#   (suffix added to the file name, bytes written to the file, passphrase needed to read it)
@pytest.mark.parametrize(
    ("suffix", "content", "passphrase"),
    [
        ("", FILE_CONTENT_UNCOMPRESSED, None),                                # plain file.csv
        (".zst", FILE_CONTENT_COMPRESSED, None),                              # file.csv.zst
        (".lock", FILE_CONTENT_ENCRYPTED_UNCOMPRESSED, PASSPHRASE_STRING),    # file.csv.lock
        (".zst.lock", FILE_CONTENT_ENCRYPTED_COMPRESSED, PASSPHRASE_STRING),  # file.csv.zst.lock
    ],
    ids=["uncompressed_unencrypted", "compressed_unencrypted", "uncompressed_encrypted", "compressed_encrypted"],
)
def test_generate_registry_hashes_single_file(
    tmp_path: Path, suffix: str, content: bytes, passphrase: str | None
):
    _, _, stream_path, *_ = setup_file_paths_components(tmp_path)
    
    (stream_path / (DATA_STREAM_FILE + suffix)).write_bytes(content)
    remote_hashes, local_hashes = sync.generate_registry_info(
        str(tmp_path),
        study_id=STUDY_ID,
        participant_id=PARTICIPANT_ID,
        passphrase=passphrase,
    )
    
    # every on-disk variant of the same file must hash to the same uncompressed, unencrypted value
    assert remote_hashes == {NORMALIZED_FILE_PATH: FILE_SHA1_HASH_STRING}
    assert local_hashes == {LOCAL_PATH_REFERENCE: FILE_SHA1_HASH_BYTES}


# If one file exists in several stored forms, the registry must still list it once and not crash.
def test_generate_registry_hashes_mixed_files(tmp_path: Path):
    study_path, participant_path, stream_path, fp_uncompr, fp_compr, fp_encr, fp_encr_compr = \
        setup_file_paths_components(tmp_path)
    fp_uncompr.write_bytes(FILE_CONTENT_UNCOMPRESSED)
    fp_compr.write_bytes(FILE_CONTENT_COMPRESSED)
    fp_encr.write_bytes(FILE_CONTENT_ENCRYPTED_UNCOMPRESSED)
    fp_encr_compr.write_bytes(FILE_CONTENT_ENCRYPTED_COMPRESSED)
    remote_hashes, local_hashes = sync.generate_registry_info(
        str(tmp_path),
        study_id=STUDY_ID,
        participant_id=PARTICIPANT_ID,
        passphrase=PASSPHRASE_STRING,
    )
    
    # TODO: this should probably detect this case and emit a warning rather than overwriting...
    assert remote_hashes == {NORMALIZED_FILE_PATH: FILE_SHA1_HASH_STRING}
    assert local_hashes == {LOCAL_PATH_REFERENCE: FILE_SHA1_HASH_BYTES}


#
# test deprecated save() wrapper
#


# Old scripts call save(); it must keep forwarding to save_archive with the same arguments.
def test_save_deprecated_calls_save_archive(mocker: MockerFixture):
    mock_save_archive = mocker.patch("mano.sync.save_archive", return_value=3)
    archive = object()
    result = sync.save(archive, "USER_ID", "/tmp/out", lock=["gps"], passphrase="pw")
    assert result == 3
    mock_save_archive.assert_called_once_with(archive, "USER_ID", "/tmp/out", ["gps"], "pw")


# Old scripts pass user_id to save(); it must be treated as the participant id.
def test_save_deprecated_user_id_alias(mocker: MockerFixture):
    mock_save_archive = mocker.patch("mano.sync.save_archive", return_value=1)
    archive = object()
    sync.save(archive, "", "/tmp/out", user_id="USER_ID")
    mock_save_archive.assert_called_once_with(archive, "USER_ID", "/tmp/out", None, None)


# Giving two different participant IDs is ambiguous and must be rejected.
def test_save_deprecated_user_id_and_participant_id_raises(mocker: MockerFixture):
    mocker.patch("mano.sync.save_archive")
    with pytest.raises(ValueError, match="cannot provide both"):
        sync.save(object(), "PARTICIPANT_ID", "/tmp/out", user_id="USER_ID")


# The deprecation message must point at a function that really exists, so users can follow it.
def test_save_deprecation_message_names_existing_function():
    from mano import file_management
    from mano.messages import SYNC_SAVE_DEPRECATION_MSG
    assert "save_archive" in SYNC_SAVE_DEPRECATION_MSG
    assert "save_encrypted" not in SYNC_SAVE_DEPRECATION_MSG
    assert callable(file_management.save_archive)


#
# normalize_url tests
#


# An empty server URL would fail confusingly later, so it is rejected up front.
def test_normalize_url_empty_raises():
    with pytest.raises(ValueError, match="An empty URL was provided"):
        sync.normalize_url("   ")


# Credentials must never be sent over plain http, so http URLs are upgraded.
def test_normalize_url_forces_https():
    assert sync.normalize_url("http://studies.beiwe.org") == "https://studies.beiwe.org"


# Users commonly type a bare hostname, which must still work.
def test_normalize_url_adds_https_scheme():
    assert sync.normalize_url("studies.beiwe.org") == "https://studies.beiwe.org"


# A trailing slash would produce malformed endpoint URLs.
def test_normalize_url_strips_trailing_slashes():
    assert sync.normalize_url("https://studies.beiwe.org///") == "https://studies.beiwe.org"


#
# validate_data_streams / check_can_parse_to_datetime tests
#


# No data streams specified means all streams; that must not be treated as an error.
def test_validate_data_streams_empty_list_is_a_noop():
    assert sync.validate_data_streams([], "prefix") is None
    assert sync.validate_data_streams(None, "prefix") is None


# Time arguments are checked with this helper; it must say yes to real dates and no to junk.
def test_check_can_parse_to_datetime_true_for_date_false_for_junk():
    assert sync.check_can_parse_to_datetime("2024-01-01T00:00:00Z") is True
    assert sync.check_can_parse_to_datetime("not a date at all !!!") is False


#
# iterate_with_spinner tests
#


# Without progress display the download must still be saved fully and print nothing to the terminal.
def test_iterate_with_spinner_no_progress(monkeypatch: pytest.MonkeyPatch):
    # sync.py binds `stdout` at import time (`from sys import stdout`), so patch that reference
    # directly rather than relying on pytest's stdout-capturing fixtures.
    fake_stdout = StringIO()
    monkeypatch.setattr(sync, "stdout", fake_stdout)
    resp = mocker_response_with_chunks([b"abc", b"def"])
    buf = BytesIO()
    size_mb, t_start, t_end = sync.iterate_with_spinner(resp, buf, show_progress=False)
    assert buf.getvalue() == b"abcdef"
    assert size_mb > 0
    assert t_end >= t_start
    assert fake_stdout.getvalue() == ""


# Users watching a large download should see progress output with size info.
def test_iterate_with_spinner_shows_progress(monkeypatch: pytest.MonkeyPatch):
    fake_stdout = StringIO()
    monkeypatch.setattr(sync, "stdout", fake_stdout)
    # one chunk over the 2MB threshold to trigger the spinner rotation, plus the trailing newline
    big_chunk = b"x" * (1024 * 1024 * 3)
    resp = mocker_response_with_chunks([big_chunk])
    buf = BytesIO()
    sync.iterate_with_spinner(resp, buf, show_progress=True)
    output = fake_stdout.getvalue()
    assert "MB)" in output
    assert "\r\n" in output


def mocker_response_with_chunks(chunks: list[bytes]):
    class FakeResponse:
        def iter_content(self, chunk_size=None):
            yield from chunks
    return FakeResponse()
