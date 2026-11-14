import argparse
import getpass
import re
import sys

from ingest_iot_csv import load_password, request_opensearch
from prepare_uci_energy_dataset import SENSOR_LOCATIONS

DEFAULT_INDEX = "uci-location-readings"
LOCATION_IDS = tuple(location["id"] for location in SENSOR_LOCATIONS)
USERNAME_PATTERN = re.compile(r"[a-zA-Z0-9._-]{1,64}")


def add_user_to_role_mapping(
    url, role_name, username, admin_user, admin_password, insecure
):
    status, current = request_opensearch(
        url,
        f"/_plugins/_security/api/rolesmapping/{role_name}",
        "GET",
        admin_user,
        admin_password,
        insecure=insecure,
    )
    current_mapping = current.get(role_name, {}) if status == 200 and current else {}
    users = list(current_mapping.get("users", []))
    if username not in users:
        users.append(username)
    mapping = {
        "users": users,
        "backend_roles": current_mapping.get("backend_roles", []),
        "hosts": current_mapping.get("hosts", []),
    }
    request_opensearch(
        url,
        f"/_plugins/_security/api/rolesmapping/{role_name}",
        "PUT",
        admin_user,
        admin_password,
        mapping,
        insecure,
    )


def ensure_tenant(url, tenant_name, admin_user, admin_password, insecure):
    status, _ = request_opensearch(
        url,
        f"/_plugins/_security/api/tenants/{tenant_name}",
        "GET",
        admin_user,
        admin_password,
        insecure=insecure,
    )
    if status == 404:
        request_opensearch(
            url,
            f"/_plugins/_security/api/tenants/{tenant_name}",
            "PUT",
            admin_user,
            admin_password,
            {"description": f"Dashboards workspace for {tenant_name}"},
            insecure,
        )


def configure_user(
    url, index, username, location, user_password, admin_user, admin_password, insecure
):
    status, _ = request_opensearch(
        url, f"/{index}", "HEAD", admin_user, admin_password, insecure=insecure
    )
    if status != 200:
        raise ValueError(
            f"Index {index!r} does not exist. Import location_readings.ndjson first."
        )

    status, _ = request_opensearch(
        url,
        f"/_plugins/_security/api/internalusers/{username}",
        "GET",
        admin_user,
        admin_password,
        insecure=insecure,
    )
    if status == 200:
        raise ValueError(
            f"User {username!r} already exists; refusing to overwrite the account."
        )

    role_name = f"location_{location}_reader"
    tenant_name = f"{location}_workspace"
    ensure_tenant(url, tenant_name, admin_user, admin_password, insecure)
    role = {
        "index_permissions": [
            {
                "index_patterns": [index],
                "dls": f'{{"term":{{"location":"{location}"}}}}',
                "allowed_actions": ["read"],
            }
        ],
        "tenant_permissions": [
            {
                "tenant_patterns": ["global_tenant"],
                "allowed_actions": ["kibana_all_read"],
            },
            {
                "tenant_patterns": [tenant_name],
                "allowed_actions": ["kibana_all_write"],
            },
        ],
    }
    request_opensearch(
        url,
        f"/_plugins/_security/api/roles/{role_name}",
        "PUT",
        admin_user,
        admin_password,
        role,
        insecure,
    )

    user = {
        "password": user_password,
        "backend_roles": [],
        "attributes": {"location": location},
    }
    request_opensearch(
        url,
        f"/_plugins/_security/api/internalusers/{username}",
        "PUT",
        admin_user,
        admin_password,
        user,
        insecure,
    )
    add_user_to_role_mapping(
        url, role_name, username, admin_user, admin_password, insecure
    )
    add_user_to_role_mapping(
        url, "kibana_user", username, admin_user, admin_password, insecure
    )
    print(
        f"Created read-only user {username!r} with access to "
        f"location={location!r} in index {index!r}; Dashboards workspace "
        f"{tenant_name!r} is writable."
    )


def main():
    parser = argparse.ArgumentParser(
        description="Create an OpenSearch user restricted to one sensor location."
    )
    parser.add_argument("--username", required=True, help="New internal username")
    parser.add_argument(
        "--location", required=True, choices=LOCATION_IDS, help="Allowed location ID"
    )
    parser.add_argument(
        "--index", default=DEFAULT_INDEX, help="Location readings index"
    )
    parser.add_argument(
        "--url", default="https://localhost:9200", help="OpenSearch URL"
    )
    parser.add_argument("--admin-user", default="admin", help="Admin username")
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="Skip TLS verification for the local demo certificate only",
    )
    args = parser.parse_args()

    try:
        if not USERNAME_PATTERN.fullmatch(args.username):
            raise ValueError(
                "Username must contain 1-64 letters, digits, '.', '_' or '-'."
            )
        user_password = getpass.getpass(
            f"Set a password for {args.username} (at least 12 characters): "
        )
        confirmation = getpass.getpass("Confirm the password: ")
        if len(user_password) < 12:
            raise ValueError("The new password must be at least 12 characters.")
        if user_password != confirmation:
            raise ValueError("The passwords did not match.")

        configure_user(
            args.url,
            args.index,
            args.username,
            args.location,
            user_password,
            args.admin_user,
            load_password(),
            args.insecure,
        )
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
