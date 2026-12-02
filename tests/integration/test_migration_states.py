"""Destination migration states exposed through the generated API clients."""

import time
import uuid
from pathlib import Path

import pytest

from ska_dlm_client.openapi.api_client import ApiClient
from ska_dlm_client.openapi.dlm_api.ingest_api import IngestApi
from ska_dlm_client.openapi.dlm_api.migration_api import MigrationApi


@pytest.mark.integration
@pytest.mark.parametrize("fails", [False, True])
def test_destination_state_lifecycle(  # pylint: disable=too-many-locals,too-many-arguments,too-many-positional-arguments
    fails,
    migration_source_storage,
    migration_denied_storage,
    ingest_configuration,
    migration_configuration,
    dlm_request_api,
    _common_dlm_endpoints,
):
    """Reservations construct, then become READY or retained IRRECONCILABLE."""
    _, destination_storage = _common_dlm_endpoints
    if fails:
        destination_storage = migration_denied_storage
    name = f"migration-state-{uuid.uuid4()}"
    source_path = Path("/dlm") / name
    source_path.write_text("migration state payload", encoding="utf-8")
    try:
        with ApiClient(ingest_configuration) as client:
            source_uid = IngestApi(client).register_data_item(
                item_name=name,
                uri=f"/{name}",
                storage_id=migration_source_storage,
                item_type="file",
                target_phase="GAS",
            )
        with ApiClient(migration_configuration) as client:
            migration_api = MigrationApi(client)
            reservation = migration_api.copy_data_item(
                uid=source_uid,
                destination_id=destination_storage,
                path=f"/{name}",
            )
            destination_uid = reservation["uid"]
            destination = dlm_request_api.query_data_item(uid=destination_uid)[0]
            assert destination["item_state"] == "CONSTRUCTING"
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                migration = migration_api.get_migration_record(
                    migration_id=reservation["migration_id"]
                )[0]
                if migration["complete"]:
                    break
                time.sleep(0.5)
            else:
                pytest.fail(f"Migration did not complete: {migration['job_status']}")
        destination = dlm_request_api.query_data_item(uid=destination_uid)[0]
        assert destination["item_state"] == ("IRRECONCILABLE" if fails else "READY")
        assert destination["deleted"] is False
        assert destination["uid_deletion"] is None
        assert migration["job_status"]["success"] is not fails
        assert dlm_request_api.query_data_item(uid=source_uid)[0]["item_state"] == "READY"
        assert source_path.read_text(encoding="utf-8") == "migration state payload"
    finally:
        source_path.unlink()
