import pytest

import mano
import mano.beiwe_api as beiwe_api


# Every name that `mano` exported on the main branch. Old user code does `from mano import <name>`,
# so dropping any of these would break it.
MAIN_BRANCH_NAMES = [
    "AmbiguousStudyIDError", "APIError", "KeyringError", "IntervalError", "LoginError",
    "ScrapeError", "StudyIDError", "StudyNameError", "StudySettingsError", "DATA_STREAMS",
    "TIME_FORMAT", "interval", "studies", "keyring", "keyring_from_env", "expand_study_id", "login",
    "device_settings", "users", "studyid", "studyname", "sync",
]

# The fetch_* functions live in mano.beiwe_api and are deliberately not exported from `mano`.
BEIWE_API_FETCH_NAMES = [
    "fetch_accessible_studies", "fetch_interventions", "fetch_participant_heartbeat_history",
    "fetch_participant_notification_history", "fetch_participant_table_data",
    "fetch_participant_table_data_csv", "fetch_participant_upload_history",
    "fetch_participant_version_history", "fetch_participants_in_study", "fetch_study_device_settings",
    "fetch_study_settings", "fetch_summary_statistics", "fetch_survey_history",
    "fetch_sycamore_analysis_output", "fetch_users_in_study",
]


# Guards backward compatibility: each name `mano` exported on main must still import from `mano`.
# Row: one main-branch name.
@pytest.mark.parametrize("name", MAIN_BRANCH_NAMES)
def test_main_branch_name_still_importable_from_mano(name):
    assert hasattr(mano, name)
    assert name in mano.__all__


# Guards the decision that fetch_* functions are only imported from mano.beiwe_api, not from `mano`.
# Row: one fetch function name.
@pytest.mark.parametrize("name", BEIWE_API_FETCH_NAMES)
def test_fetch_function_not_exported_from_mano(name):
    assert not hasattr(mano, name)
    assert name not in mano.__all__


# Guards the README: every fetch function it documents must import from mano.beiwe_api.
# Row: one fetch function name.
@pytest.mark.parametrize("name", BEIWE_API_FETCH_NAMES)
def test_fetch_function_importable_from_beiwe_api(name):
    assert callable(getattr(beiwe_api, name))
