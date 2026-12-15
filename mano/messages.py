from datetime import date, datetime
from typing import Any

from mano.constants import (APIError, BASE_24HR_TIME_FORMAT, BEIWE_EXTENSIONS_ORED, log,
    UnParsableTimeError)


"""
Some user messages get too fiddly to format inline with the code, and make it hard to read.
Place that code here.
"""

#
# helpers
#


def full_dt_format(dt: datetime) -> str:
    # if the time zone is not a _name_, just an offset, %Z will be empty, then we use %z.
    tz_str = dt.strftime("%Z")
    if not tz_str:
        tz_str = dt.strftime("%z")
    dt_str = dt.strftime(BASE_24HR_TIME_FORMAT)
    if tz_str:
        return f"{dt_str} ({tz_str})"
    return dt_str


#
# Mostly these are formatting functions used for log statements and error messages.
#


# Error functions that always raise an exception should log and return an exception.

def X_IS_NOT_A_Y_ERROR(x: str, T: type | str, the_object: Any, source_name: str) -> TypeError:
    """ This one raises a TypeError and logs to the error log. """
    
    if isinstance(T, type):  # T for type or title...
        T = T.__name__
    
    found_type = type(the_object)
    msg = f"The `{x}` parameter passed to {source_name} must be a `{T}`, encountered `{found_type}`."
    
    log.error(msg)
    return TypeError(msg)


def BACKFILL_UNPARSABLE_DATE_ERROR(start_date: str | datetime | date) -> ValueError:
    msg = f'Backfill received the value "{start_date}" for `start_date`, which it could not parse.'
    log.error(msg)
    return ValueError(msg)


def BACKFILL_LOCK_AND_PASSPHRASE_ERROR(parameter_a: str, parameter_b: str) -> ValueError:
    msg = f"Backfill's `{parameter_a}` parameter cannot be empty if `{parameter_b}` is provided."
    log.error(msg)
    return ValueError(msg)


def END_DATE_BEFORE_START_ERROR(start_date: datetime, end_date: datetime) -> ValueError:
    start_str = full_dt_format(start_date)
    end_str = full_dt_format(end_date)
    return ValueError(
        f"end_date ({end_str}) must come after after `start_date` ({start_str})."
    )


def NOT_200_OK_ERROR(status_code: int, url: str) -> APIError:
    msg = f"Did not receive HTTP 200 OK. Received status code: `{status_code}` - {url}"
    log.error(msg)
    return APIError(msg)


def DOWNLOAD_RETRY_STATUS_MSG(status_code: int, attempt: int, max_attempts: int) -> str:
    return f"download request failed with status code {status_code}; " \
        f"retrying attempt {attempt} of {max_attempts}"


def DOWNLOAD_RETRY_EXCEPTION_MSG(error: BaseException, attempt: int, max_attempts: int) -> str:
    return f"download request failed with {type(error).__name__}; " \
        f"retrying attempt {attempt} of {max_attempts}"


DOWNLOAD_SERVER_RESPONSE_MSG = "Server responded, downloading zip data... "


def DOWNLOAD_TIMING_MSG(downloaded_mb: float, start_time: float, end_time: float) -> str:
    elapsed_seconds = end_time - start_time
    if f"{elapsed_seconds:.2f}" == "0.00":
        return f"Download took {elapsed_seconds:.2f} seconds, no data was downloaded."

    average_mbps = downloaded_mb / elapsed_seconds
    return (
        f"Download took {elapsed_seconds:.2f} seconds "
        f"(average of {average_mbps:.2f} MB/s) for {downloaded_mb:.2f} MB."
    )


def TIME_REQUIRED_ERROR(prefix: str) -> ValueError:
    msg = f"{prefix} - a required date-time parameter was not provided."
    log.error(msg)
    return ValueError(msg)


def COULD_NOT_PARSE_TIME_ERROR(prefix: str, dt: datetime | str | None) -> ValueError:
    msg = f"{prefix} - could not parse time string `{dt}`"
    log.error(msg)
    return UnParsableTimeError(msg)


# General string formatting functions

def NO_VALID_FILES_MSG(directory_path: str, zst_only: bool):
    if zst_only:
        return f"No `.zst` files found in directory `{directory_path}` or its subdirectories."
    
    return f"No files with {BEIWE_EXTENSIONS_ORED} found in directory " \
            f"`{directory_path}` or its subdirectories."


def NO_TIME_MSG(prefix: str):
    return f"{prefix} - no datetime was provided, filter will not be applied."


def TIME_PARSED_MSG(prefix: str, time_str: str, dt: datetime):
    dt_str = full_dt_format(dt)
    return f"{prefix} - parsed time string `{time_str}` as `{dt_str}`"


def TIME_NAIVE_MSG(prefix: str):
    return f"{prefix} - Mano received a timezone-naive datetime, proceeding assuming UTC"


def TIME_NOT_UTC_MSG(prefix: str, dt: datetime, ending: str):
    dt_str = full_dt_format(dt)
    return f"{prefix} - The Beiwe platform expects times to be in the UTC timezone `{dt_str}` {ending}"


def TIME_IS_TOO_EARLY_MSG(prefix: str, dt: datetime):
    dt_str = full_dt_format(dt)
    return f"{prefix} - The provided datetime `{dt_str}` is before the earliest possible " \
            "time for any Beiwe data."


def TIME_IS_TOO_LATE_MSG(prefix: str, dt: datetime):
    dt_str = full_dt_format(dt)
    return f"{prefix} - The provided datetime `{dt_str}` is too far in the future. " \
            "This input can only send junk queries to the Beiwe Data Access API."

# SPECIFIC formatting functions


def PARSE_ERROR_NO_MATCH_MSG(expr: str, path: str):
    return f'Did not find a data type in zip archive file path: regex="{expr}", string="{path}"'


def PARSE_ERROR_TOO_MANY_MATCHES_MSG(regexpr: str, file_path: str, numgroups: int):
    return "Unexpectedly found the too many matches for the data type in a zip file path. " \
            f'(expected 1 match, found {numgroups}, regex="{regexpr}", string="{file_path})"'


def DATA_STREAM_FOLDER_MSG(funcname: str, folder_path: str):
    return f"{funcname} received a folder path: `{folder_path}`, provide only file paths."


def DATA_STREAM_REGISTRY_MSG(funcname: str, registry_path: str):
    return f"{funcname} received a registry file path: `{registry_path}`, which is not a data stream."


def DATA_STREAM_NOT_PARTICIPANT_MSG(funcname: str, file_path: str, participant_id: str):
    return f"{funcname} received the file path, `{file_path}`, which does not start with the " \
           f"specified participant id, `{participant_id}`. These paths are expected to start." \
           f"with the participant id."


def INVALID_DATA_STREAMS_MSG(invalid_streams: list[str], prefix: str):
    return f'{prefix} - invalid data streams: {", ".join(invalid_streams)}'


def BACKFILL_START_DATE_FUTURE_MSG(start_date: datetime):
    return f'Backfill received the value "{start_date}" for `start_date`, which is in the future.'


def BACKFILL_FILE_EXISTS_MSG(file_path: str):
    return f'A backfill timestamp file already exists at `{file_path}`, it will be overwritten.'


def BACKFILL_RESTARTING_WARNING(participant_id: str):
    return f"The backfill tracking file for participant `{participant_id}` indicates a prior " \
        "backfill operation did not complete. Backfill will resume from the last recorded timestamp."


def CANNOT_HASH_MSG(path: str):
    return f"Mano encountered an encrypted file ({path}) " \
           "but cannot produce a hash because no decryption key was provided."


def CANNOT_ENCRYPT_MSG(path: str):
    return f"Mano encountered a request to encrypt a file ({path}) " \
           "but cannot do so because no passphrase was provided."


def DECOMPRESS_NOT_ZST_WARNING(filename: str):
    return f"Decompression was requested but `{filename}` is not a .zst file, " \
           "it will be saved as-is without decompression."


def UNKNOWN_COMMAND_ERROR(command: str):
    return f"unknown command: `{command}`"


NO_COMMAND_ERROR = "No command was provided, run `mano --help` to see the available commands."


TOO_MANY_MULTITHREAD_ARGS = \
    "Multiple multithreading parameters (strting with `--mt`) were provided, please provide only one."


def BAD_MULTITHREADING_ERROR(arg: str) -> str:
    return f"An invalid multithreading parameter `{arg}` was provided. " \
            "Please provide a value like `--mt4` or `--mt10`."

#
# Deprecation warnings
#


PROGRESS_DEPRECATION_MSG = \
    "The `progress` parameter is deprecated and will be removed in a future release, use `debug_level` instead"

USER_ID_KEYWORD_DEPRECATION_MSG = \
    "You provided `user_id` as a keyword argument. `user_id` is a deprecated alias of " \
    "`participant_id`, and will be removed in a future release. Use `participant_id` instead."

USER_IDS_DEPRECATION_MSG = \
    "`user_ids` is a deprecated alias of `participant_ids` and will be removed in a future " \
    "release, use `participant_ids` instead."

PICK_USER_PARTICIPANT_PLURAL_MSG = \
    "`user_ids` is a deprecated alias of `participant_ids`, you cannot provide both."

PICK_USER_PARTICIPANT_SINGLE_MSG = \
    "`user_id` is a deprecated alias of `participant_id`, you cannot provide both."

SYNC_SAVE_DEPRECATION_MSG = \
    "[mano.sync].save() is a deprecated alias of [mano.file_management].save_archive() and " \
    "will be removed in a future release, use mano.file_management.save_archive"

LEGACY_CREDENTIALS_WARNING_MSG = \
    "Found BEIWE_USERNAME or BEIWE_PASSWORD in keyring. This is an unsafe legacy detail and " \
    "should be removed from your keyring. Mano no longer requires these credentials."

DOWNLOAD_COMMA_IN_PARTICIPANTS_WARNING = \
    "`participant_ids` was provided as a comma-separated string. This usage has been deprecated."

"""
~Error Code Guide~

Status codes the Beiwe data access API returns, grouped by code.

Checked against the Beiwe backend source. All endpoints take an access key and secret key. Endpoints
that take a `study_id` also check the study; the participant history endpoints check the
participant's study instead.

HTTP 400 - something about the request was malformed:
- The access key or secret key was missing or empty, or invalid base64, or malformed `study_id`
- No study id provided
- `/get-participant-table-data/v1`: `data_format` was missing or not one of json, json_table, csv.
- `/get-summary-statistics/v1`: a query filter failed validation (the response body lists errors).
- `/get-participant-*-history/v1` (upload, heartbeat, version, device status, notification):
  `participant_id` was missing or empty.
- `/get-data/v1` and `/get-data/v2`: `participant_ids` could not be parsed as a list.
- `/get-data/v1` and `/get-data/v2`: `time_start` or `time_end` was not in the expected format.
- `/get-data/v1` and `/get-data/v2`: the `registry` was not valid JSON, or not a JSON dictionary.

HTTP 403 - the credentials were understood but do not allow this (forbidden):
- The access key does not exist, or is inactive.
- It needs to be the correct pairing.
- The researcher is not authorized on the target study or participant's study.

HTTP 404 - something provided could not be found:
- No such study exists.
- A or The participant ID was not found.
- `/get-data/v1` and `/get-data/v2`: invalid data stream name.
- `/get-sycamore-analysis-output/v1`: the study has no forest tasks yet, or the output file could
  not be accessed.
- A server too old to have the endpoint
"""

def API_400_ERROR(status: int, url: str):
    return f"Bad request (400) to `{url}` - check your access_key, " \
        + "secret_key are correct and not expired, check your study _id is valid and correct"

def API_404_ERROR(status: int, url:str, study_id:str | None=None, participation_id:str | None=None):
    if study_id is not None:
        return f"Not Found (404) to `{url}` - study `{study_id}` does not exist "
    if participation_id is not None:
        return f"Not Found (404) to `{url}` - participant `{participation_id}` does not exist"
    return f"Not Found (404) to `{url}` - the provided data stream was not valid, check against the \
        values in DATA_STREAMS which is a fixed list of valid sensor/data type names"

def API_403_ERROR(status: int, url: str, study_id:str | None=None):
    if study_id is not None:
        return f"Forbidden (403) to `{url}` - study `{study_id}` may not exist or you do not have authorization for it"
